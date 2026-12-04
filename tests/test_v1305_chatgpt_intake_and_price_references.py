from __future__ import annotations

import json

import pandas as pd
import pytest

from core.editor_normalization import RENOVATION_EDITOR_COLUMNS, normalize_renovation_editor_frame
from core.initial_analysis_mapping import build_initial_analysis_patch
from core.renovation_reference_rates import apply_owner_verified_reference_rates
from services.initial_analysis_parser import (
    CHATGPT_DATA_END,
    CHATGPT_DATA_START,
    InitialAnalysisExtraction,
    PARSER_SCHEMA_VERSION,
    has_chatgpt_structured_payload,
    initial_analysis_cache_key,
    parse_initial_analysis_report,
)


def _valid_payload() -> dict:
    return {
        "property": {
            "name": "Jade Sudimoro H1-35",
            "address": "Perumahan Jade Sudimoro Blok H1-35, Sidoarjo",
            "auction_office": "KPKNL Sidoarjo",
            "auction_date": "2026-12-23",
            "auction_time": "10:30 WIB",
            "auction_limit": 130000000,
            "deposit_amount": 26000000,
            "deposit_deadline": "2026-12-22",
            "lot_code": "JYH7X4",
            "certificate_type": "SHGB",
            "certificate_no": "649",
            "land_area": 72,
            "latitude": -7.478411,
            "longitude": 112.6668211,
        },
        "survey": {
            "facade_description": "Pagar besi dan kanopi terlihat pada foto KPKNL.",
            "building_age_years": 8,
            "structure_assessment_notes": "Usia bangunan menurut keterangan listing; bukan pemeriksaan struktur.",
            "interior_notes": "Interior hanya tampak sebagian pada foto.",
            "utility_status": "Belum diperiksa.",
            "flood_history": "Belum ada data riwayat banjir yang dapat diverifikasi.",
            "occupancy_status_claim": "Status penghuni belum terkonfirmasi.",
            "inspection_source": "Screenshot lelang dan foto yang ditampilkan.",
        },
        "location": {"latitude": -7.478411, "longitude": 112.6668211, "facilities": []},
        "risks": [],
        "comparables": [],
        "boq": [
            {
                "work_item": "Pengecatan ulang dinding eksterior fasad depan dua lapis",
                "subcategory": "Pengecatan",
                "quantity": 38,
                "unit": "m2",
                "quantity_basis": "Estimasi bidang dari foto; ukur ulang di lapangan.",
                "priority": "Disarankan",
                "evidence_basis": "Fakta visual",
                "reference_unit_rate": 92000,
                "reference_price_unit": "kg",
                "reference_price_source_type": "SSH resmi — material",
                "reference_price_document": "Perbup Kabupaten Sidoarjo No. 27 Tahun 2025 — SSH TA 2026",
                "reference_price_year": "2026",
                "reference_price_url": "https://example.go.id/ssh-sidoarjo-2026",
                "reference_price_page_or_code": "Lampiran, kode CAT-01",
                "reference_price_evidence": "Harga cat eksterior per kilogram sebesar Rp92.000 pada lampiran SSH TA 2026.",
                "reference_price_scope": "Harga material saja; belum termasuk tenaga dan alat.",
                "reference_includes_material": "Ya",
                "reference_includes_labor": "Tidak",
                "reference_includes_equipment": "Tidak",
            }
        ],
        "buyer_demand": {},
        "valuation_guidance": {},
        "evidence": [],
        "conflicts": [],
        "missing_or_unverified": ["LB belum diketahui."],
        "general_notes": ["Data awal dari screenshot KPKNL; perlu verifikasi Owner."]
    }


def _wrap(payload: dict, narrative: str = "Laporan analisa awal objek untuk pengujian PFMS V1.0.30.5.") -> str:
    return (
        narrative + "\n\n" + CHATGPT_DATA_START + "\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n" + CHATGPT_DATA_END
    )


def test_chatgpt_payload_is_detected_and_directly_parsed_without_api_key(monkeypatch):
    payload = _valid_payload()
    text = _wrap(payload)
    assert has_chatgpt_structured_payload(text)
    assert PARSER_SCHEMA_VERSION == "INITIAL_ANALYSIS_V1.0.30.5"

    def should_not_call(*args, **kwargs):
        raise AssertionError("Gemini fallback must not run for canonical ChatGPT JSON.")

    monkeypatch.setattr("services.initial_analysis_parser._client_call", should_not_call)
    parsed = parse_initial_analysis_report("", text, "unused-model")
    assert parsed["model"] == "ChatGPT structured payload V1.0.30.5"
    assert parsed["usage"]["api_calls"] == 0
    assert parsed["property"]["lot_code"] == "JYH7X4"
    assert parsed["counts"]["boq_items"] == 1


def test_direct_payload_bad_json_fails_closed():
    bad = "x" * 160 + "\n" + CHATGPT_DATA_START + "\n{broken json}\n" + CHATGPT_DATA_END
    with pytest.raises(ValueError, match="JSON ChatGPT tidak valid"):
        parse_initial_analysis_report("", bad, "unused")


def test_chatgpt_direct_payload_cache_key_uses_direct_parser_namespace():
    text = _wrap(_valid_payload())
    key_direct = initial_analysis_cache_key(text, "gemini-model-a")
    key_other_gemini = initial_analysis_cache_key(text, "gemini-model-b")
    assert key_direct == key_other_gemini
    assert len(key_direct) == 64


def test_reference_rate_is_preserved_but_not_applied_by_ai_extraction():
    text = _wrap(_valid_payload())
    parsed = parse_initial_analysis_report("", text, "unused")
    row = parsed["boq"][0]
    assert row["reference_unit_rate"] == 92000
    assert row["reference_price_source_type"] == "SSH resmi — material"
    assert row["reference_price_verification_status"] == "Belum diperiksa"
    # Python screening Pricebook may set a separate effective rate, but the AI
    # reference itself must not be silently copied into unit_cost.
    assert row["unit_cost"] != 92000


def test_renovation_editor_keeps_reference_fields_and_defaults_owner_status():
    frame = normalize_renovation_editor_frame([{
        "item_code": "INITIAL_BOQ_001", "work_item": "Pengecatan eksterior",
        "reference_unit_rate": 92000,
        "reference_price_unit": "kg",
        "reference_price_source_type": "SSH resmi — material",
    }])
    assert list(frame.columns) == RENOVATION_EDITOR_COLUMNS
    assert frame.loc[0, "reference_unit_rate"] == 92000
    assert frame.loc[0, "reference_price_verification_status"] == "Belum diperiksa"


def test_owner_approval_applies_external_reference_only_with_required_evidence():
    rows = [{
        "item_code": "INITIAL_BOQ_001", "work_item": "Pengadaan material waterproofing membrane", "unit": "m2",
        "quantity": 12, "unit_cost": None, "unit_cost_low": None, "unit_cost_high": None,
        "price_source": "Belum tercakup pricebook — perlu override/quotation",
        "reference_unit_rate_low": 85000, "reference_unit_rate": 95000, "reference_unit_rate_high": 110000,
        "reference_price_unit": "m2",
        "reference_price_source_type": "SSH resmi — material",
        "reference_price_document": "SSH Sidoarjo TA 2026",
        "reference_price_year": "2026",
        "reference_price_scope": "Harga material saja untuk baris pengadaan; upah dan alat di BoQ terpisah.",
        "reference_includes_material": "Ya", "reference_includes_labor": "Tidak", "reference_includes_equipment": "Tidak",
        "reference_price_url": "https://example.go.id/ssh",
        "reference_price_page_or_code": "Lampiran B kode 123",
        "reference_price_evidence": "SSH menetapkan material waterproofing Rp95.000 per m2.",
        "reference_price_verification_status": "Terverifikasi Owner",
    }]
    out, warnings = apply_owner_verified_reference_rates(rows, [{**rows[0], "reference_price_verification_status": "Belum diperiksa", "unit_cost": None}])
    assert not warnings
    assert out[0]["unit_cost"] == 95000
    assert out[0]["price_source"].startswith("Rujukan harga eksternal disetujui Owner:")


def test_official_reference_without_url_or_code_is_not_applied():
    row = {
        "item_code": "INITIAL_BOQ_002", "work_item": "Item custom", "unit": "unit", "quantity": 1,
        "unit_cost": None, "unit_cost_low": None, "unit_cost_high": None,
        "reference_unit_rate": 95000, "reference_price_unit": "m2", "reference_price_scope": "Pekerjaan terpasang sesuai lampiran HSPK", "reference_price_year": "2026", "reference_price_source_type": "HSPK resmi — pekerjaan",
        "reference_price_document": "HSPK Sidoarjo TA 2026",
        "reference_price_evidence": "HSPK mencantumkan pekerjaan ini sebesar Rp95.000 per unit.",
        "reference_price_verification_status": "Terverifikasi Owner",
    }
    out, warnings = apply_owner_verified_reference_rates([row], [{**row, "reference_price_verification_status": "Belum diperiksa"}])
    assert out[0]["unit_cost"] is None
    assert out[0]["reference_price_verification_status"] == "Belum diperiksa"
    assert warnings and "URL dokumen resmi" in warnings[0]


def test_changing_approved_reference_invalidates_prior_approval():
    previous = {
        "item_code": "INITIAL_BOQ_003", "work_item": "Custom paint", "unit": "m2", "quantity": 10,
        "unit_cost": 100000, "unit_cost_low": 90000, "unit_cost_high": 110000,
        "price_source": "Rujukan harga eksternal disetujui Owner: SSH resmi — material",
        "reference_unit_rate": 100000, "reference_price_unit": "kg", "reference_price_source_type": "SSH resmi — material",
        "reference_price_document": "SSH 2026", "reference_price_year": "2026", "reference_price_scope": "Harga material untuk satuan kg", "reference_includes_material": "Ya", "reference_price_url": "https://example.go.id/ssh",
        "reference_price_page_or_code": "A-1", "reference_price_evidence": "Harga cat eksterior Rp100.000 per m2.",
        "reference_price_verification_status": "Terverifikasi Owner",
    }
    edited = dict(previous, reference_unit_rate=120000)
    out, warnings = apply_owner_verified_reference_rates([edited], [previous])
    assert out[0]["reference_price_verification_status"] == "Belum diperiksa"
    assert warnings


def test_mapper_puts_survey_notes_and_age_into_operational_fields_without_structural_clearance():
    parsed = {
        "property": {},
        "survey": {
            "building_age_years": 9,
            "structure_assessment_notes": "Retak rambut tampak pada foto; perlu inspeksi teknis.",
            "interior_notes": "Interior hanya terlihat sebagian.",
            "utility_status": "Listrik dan air belum diuji.",
            "flood_history": "Riwayat genangan belum diketahui.",
            "occupancy_status_claim": "Status penghuni belum dikonfirmasi.",
        },
        "location": {}, "buyer_demand": {}, "valuation_guidance": {},
        "comparables": [], "comparable_candidates": [], "risks": [], "boq": [],
        "general_notes": [], "unmapped_comparables": [], "evidence": [],
        "conflicts": [], "missing_or_unverified": [], "validation_warnings": [],
        "schema_version": PARSER_SCHEMA_VERSION,
    }
    patch = build_initial_analysis_patch(parsed, {"na_structure_verified_safe": False, "na_owner_assessed_structure_safe": False})
    assert patch["na_building_age_years"] == 9
    assert "Retak rambut" in patch["na_structure_assessment_notes"]
    assert "Kondisi utilitas" in patch["na_survey_notes"]
    assert "Riwayat banjir/genangan" in patch["na_survey_notes"]
    assert patch.get("na_structure_verified_safe") is None
    assert patch.get("na_owner_assessed_structure_safe") is None


def test_chatgpt_comparable_url_quote_and_platform_are_attributed_as_one_row():
    payload = _valid_payload()
    payload["comparables"] = [{
        "name": "Jade Sudimoro D1-11",
        "complex_name": "Jade Sudimoro",
        "price": 305000000,
        "land_area": 78,
        "building_area": 65,
        "condition": "Siap Huni",
        "market_segment": "Secondary / resale",
        "price_type": "Asking aktif",
        "source_platforms": ["99.co"],
        "source_url": "https://www.99.co/id/property/jade-d1-11",
        "source_evidence": "99.co Jade Sudimoro D1-11 harga penawaran Rp305.000.000 LT 78 m2 LB 65 m2",
    }]
    parsed = parse_initial_analysis_report("", _wrap(payload), "unused")
    assert parsed["counts"]["comparables"] == 1
    assert parsed["comparables"][0]["source_url"].endswith("jade-d1-11")


def test_facility_and_risk_keep_source_urls_in_location_and_risk_evidence():
    payload = _valid_payload()
    facility_url = "https://example.go.id/pasar-tulangan"
    risk_url = "https://example.go.id/banjir-tulangan"
    payload["location"]["facilities"] = [{
        "category": "perdagangan",
        "name": "Pasar Tulangan Baru",
        "distance_m": 1200,
        "distance_text": "Jarak rute jalan 1.200 meter",
        "duration_minutes": 4,
        "travel_mode": "mobil",
        "source_url": facility_url,
        "evidence_quote": "Pasar Tulangan Baru berjarak rute jalan 1.200 meter dan ditempuh 4 menit dengan mobil.",
    }]
    payload["risks"] = [{
        "category": "banjir",
        "title": "Risiko genangan lokal",
        "description": "Kawasan memerlukan verifikasi drainase.",
        "reported_severity": "Sedang",
        "probability_1_5": 3,
        "impact_1_5": 4,
        "cost_reserve": 5000000,
        "exit_price_discount_pct": 5,
        "holding_delay_months": 2,
        "source_url": risk_url,
        "evidence_quote": "Probabilitas 3/5; Dampak 4/5; Cadangan Rp5.000.000; Diskon exit 5%; Tambahan holding 2 bulan.",
    }]
    parsed = parse_initial_analysis_report("", _wrap(payload), "unused")
    assert parsed["location"]["facilities"][0]["source_url"] == facility_url
    assert risk_url in parsed["risks"][0]["impact_basis"]


def test_owner_approval_rejects_reference_rate_when_quote_amount_does_not_match():
    row = {
        "item_code": "INITIAL_BOQ_004", "work_item": "CUSTOM PACKAGE XYZ NONCATALOG", "unit": "m2", "quantity": 10,
        "unit_cost": None, "unit_cost_low": None, "unit_cost_high": None,
        "reference_unit_rate": 95000, "reference_price_unit": "m2", "reference_price_scope": "Pekerjaan waterproofing terpasang termasuk material, upah dan alat.", "reference_includes_material": "Ya", "reference_includes_labor": "Ya", "reference_includes_equipment": "Ya", "reference_price_source_type": "Quotation kontraktor",
        "reference_price_document": "Penawaran Kontraktor A tanggal 4 Desember 2026",
        "reference_price_evidence": "Penawaran mencantumkan harga Rp85.000 per m2 untuk waterproofing.",
        "reference_price_verification_status": "Terverifikasi Owner",
    }
    previous = dict(row, reference_price_verification_status="Belum diperiksa", unit_cost=None)
    out, warnings = apply_owner_verified_reference_rates([row], [previous])
    assert out[0]["unit_cost"] != 95000
    assert out[0]["reference_price_verification_status"] == "Belum diperiksa"
    assert not str(out[0].get("price_source") or "").startswith("Rujukan harga eksternal disetujui Owner:")
    assert any("nominal harga dasar" in item for item in warnings)



def test_owner_approval_rejects_reference_when_source_unit_differs_from_boq_unit():
    row = {
        "item_code": "INITIAL_BOQ_005", "work_item": "CUSTOM INSTALLATION SERVICE XYZ", "unit": "m2", "quantity": 12,
        "unit_cost": None, "unit_cost_low": None, "unit_cost_high": None,
        "reference_unit_rate": 95000, "reference_price_unit": "kg",
        "reference_price_source_type": "Quotation kontraktor",
        "reference_price_document": "Penawaran Kontraktor B 4 Desember 2026",
        "reference_price_scope": "Harga bahan coating per kilogram, tidak termasuk pekerjaan terpasang.",
        "reference_price_evidence": "Penawaran menyebut harga coating Rp95.000 per kg untuk material coating.",
        "reference_price_verification_status": "Terverifikasi Owner",
    }
    previous = dict(row, reference_price_verification_status="Belum diperiksa", unit_cost=None)
    out, warnings = apply_owner_verified_reference_rates([row], [previous])
    assert out[0]["reference_price_verification_status"] == "Belum diperiksa"
    assert not str(out[0].get("price_source") or "").startswith("Rujukan harga eksternal disetujui Owner:")
    assert any("satuan referensi kg tidak sama" in item for item in warnings)
