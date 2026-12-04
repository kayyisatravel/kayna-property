from __future__ import annotations

import pandas as pd
import pytest

import services.initial_analysis_parser as parser
from services.initial_analysis_parser import InitialAnalysisExtraction, PARSER_SCHEMA_VERSION
from core.initial_analysis_mapping import build_initial_analysis_patch, apply_initial_analysis_patch


def _payload():
    return {
        "property": {
            "lot_code": "PQZCP2", "name": "Jade Sudimoro H1-35", "complex_name": "Jade Sudimoro",
            "address": "Perumahan Jade Sudimoro Blok H1-35", "district": "Desa Sudimoro, Kecamatan Tulangan, Kabupaten Sidoarjo",
            "province": "Jawa Timur", "auction_office": "KPKNL Sidoarjo", "seller": "BRI KC Surabaya Diponegoro",
            "auction_type": "Eksekusi Hak Tanggungan", "auction_date": "2026-12-23", "auction_limit": 130000000,
            "deposit_amount": 26000000, "certificate_type": "SHGB", "certificate_no": "649",
            "land_area": 72, "building_area_low": 36, "building_area_high": 40,
            "bedrooms": 2, "bathrooms": 1, "property_type": "Rumah 1 lantai", "floor_count": 1,
        },
        "survey": {
            "physical_condition": "Renovasi kosmetik ringan-sedang", "facade_description": "Cat kusam dan pagar berkarat ringan",
            "facade_findings": ["Dinding lembap/lumut ringan", "Kanopi terpasang"],
            "occupancy_evidence": "Rumah diduga kosong 6–12 bulan dari observasi visual, perlu konfirmasi RT/RW.",
            "road_width_min_m": 6, "road_width_max_m": 7, "access": "2 mobil",
            "renovation_category": "Renovasi Ringan", "renovation_days_min": 6, "renovation_days_max": 8,
        },
        "location": {
            "area_tier": "Tier 3 (Sub-urban / Ekonomis Berkembang)",
            "area_character": "Kawasan perumahan menengah-bawah, okupansi tinggi",
            "tier_rationale": "Jarak dari pusat kota sekitar 8–9 km.",
            "facilities": [
                {"category": "Transportasi", "name": "Gerbang Tol Sidoarjo", "distance_m": 8000, "distance_text": "8,0 km", "duration_minutes": 20, "evidence_quote": "Berjarak 8,0 km (±20 menit berkendara)"},
                {"category": "Kesehatan", "name": "RSU Aisyiyah Siti Fatimah", "distance_m": 1700, "distance_text": "±1,7 km", "duration_minutes": 3},
            ],
            "infrastructure_catalysts": ["Peningkatan fasilitas internal perumahan"],
        },
        "risks": [
            {"category": "Lingkungan", "title": "Banjir / genangan lokal", "description": "Potensi genangan pada akses desa saat hujan deras.", "reported_severity": "SEDANG", "mitigation": "Periksa elevasi lantai dan drainase."},
            {"category": "Akses", "title": "Kemacetan koridor", "description": "Bottleneck pada jam sibuk.", "reported_severity": "SEDANG", "mitigation": "Periksa rute alternatif."},
            {"category": "Penguasaan", "title": "Status pengosongan", "description": "Indikasi rumah kosong dari foto, belum dikonfirmasi.", "reported_severity": "RENDAH–SEDANG", "mitigation": "Konfirmasi RT/RW dan kreditur."},
        ],
        "comparables": [
            {"source_index": 1, "name": "Jade Sudimoro standar", "complex_name": "Jade Sudimoro", "price": 295000000,
             "land_area": 72, "building_area": 40, "bedrooms": 2, "bathrooms": 1,
             "condition": "Siap Huni", "market_segment": "Secondary / resale", "price_type": "Asking aktif",
             "source_platforms": ["Pinhome"], "source_evidence": "Harga Penawaran Rp 295.000.000", "source_url": "https://example.com/listing/295"},
            {"source_index": 2, "name": "Jade Sudimoro lelang kompetitor", "price": 305000000,
             "land_area": 78, "building_area": 65, "condition": "Siap Huni", "market_segment": "Secondary / resale",
             "price_type": "Asking aktif", "source_platforms": ["99.co"], "source_url": "https://example.com/listing/305"},
        ],
        "boq": [
            {"work_item": "Pengecatan ulang dinding eksterior fasad depan", "subcategory": "Finishing", "quantity": 38, "unit": "m²", "quantity_basis": "Estimasi volume dari laporan", "priority": "Wajib", "evidence_basis": "Deskripsi pengguna"},
            {"work_item": "Pembersihan umum area luar & dalam", "subcategory": "Persiapan", "quantity": 1, "unit": "Ls", "quantity_basis": "Lump sum", "priority": "Wajib"},
        ],
        "buyer_demand": {
            "primary_personas": ["Keluarga muda lokal"],
            "buying_motivations": ["Rumah siap huni dengan cicilan terjangkau"],
            "key_selling_points": ["Dekat rumah sakit dan pasar"],
            "positioning_notes": ["Harga kompetitif di bawah listing sekunder"],
            "affordability_notes": ["Penghasilan gabungan Rp7–12 juta per bulan"],
            "buyer_objections": ["Akses ke pusat kota lebih jauh"],
        },
        "valuation_guidance": {
            "as_is_low": 255000000, "as_is_high": 280000000,
            "after_repair_low": 340000000, "after_repair_high": 375000000,
            "source_basis": "Rekomendasi analis awal berdasarkan pembanding asking.",
        },
        "evidence": [
            {"field_path": "property.auction_limit", "quote": "Limit Lelang Rp 130.000.000", "classification": "Cited source", "confidence": "High"},
        ],
        "conflicts": ["LB objek utama dinyatakan estimasi 36–40 m²; belum pengukuran."],
        "missing_or_unverified": ["Status hunian perlu konfirmasi RT/RW.", "SKPT belum diperiksa."],
        "general_notes": ["Asking listing bukan harga transaksi."],
    }


def test_parser_makes_one_structured_api_call_and_reports_usage(monkeypatch):
    raw_json = InitialAnalysisExtraction.model_validate(_payload()).model_dump_json()
    calls = []

    def fake_call(api_key, model, prompt, **kwargs):
        calls.append((api_key, model, kwargs.get("max_output_tokens"), kwargs.get("schema")))
        return {"text": raw_json, "finish_reason": "STOP", "prompt_tokens": 7400, "output_tokens": 3100}

    monkeypatch.setattr(parser, "_client_call", fake_call)
    result = parser.parse_initial_analysis_report("key", "Laporan lengkap berisi data properti yang cukup panjang. " * 8 + "Limit Lelang Rp 130.000.000", "gemini-test")
    assert len(calls) == 1
    assert calls[0][2] == 16000
    assert calls[0][3] is InitialAnalysisExtraction
    assert result["schema_version"] == PARSER_SCHEMA_VERSION
    assert result["usage"]["api_calls"] == 1
    assert result["usage"]["prompt_tokens"] == 7400


def test_parser_result_keeps_source_hash_and_evidence_but_not_raw_report_text(monkeypatch):
    raw_json = InitialAnalysisExtraction.model_validate(_payload()).model_dump_json()
    source_text = "SANGAT-RAHASIA alamat lengkap dan informasi sensitif laporan awal. " * 4 + "Limit Lelang Rp 130.000.000"
    monkeypatch.setattr(parser, "_client_call", lambda *a, **k: {
        "text": raw_json, "finish_reason": "STOP", "prompt_tokens": 100, "output_tokens": 100, "attempts": 1,
    })
    result = parser.parse_initial_analysis_report("key", source_text, "gemini-test")
    assert result["source_hash"]
    assert "report_preview" not in result
    assert source_text not in str(result)


def test_normalization_keeps_unverified_prices_as_asking_and_filters_unknown_urls():
    payload = _payload()
    payload["comparables"][0]["source_url"] = "https://not-in-source.example/listing"
    payload["comparables"][0]["source_evidence"] = "Pinhome - Jade Sudimoro standar, harga penawaran Rp295 juta."
    source = "Pinhome - Jade Sudimoro standar, harga penawaran Rp295 juta."
    result = parser.normalize_initial_analysis(payload, source, model="test")
    candidate = result["comparable_candidates"][0]
    assert result["comparables"] == []
    assert candidate["price_type"] == "Asking aktif"
    assert candidate["price"] == 295000000
    assert candidate["source_url"] == ""
    assert candidate["source_url_scope"] == "Perlu verifikasi"
    assert candidate["source_verification_status"] == "PENDING_SOURCE_REVIEW"
    assert candidate["ai_exclude_from_primary"] is True
    assert any("URL hasil ekstraksi" in x for x in result["validation_warnings"])


def test_risk_severity_label_does_not_create_numeric_score_or_monetary_adjustment():
    result = parser.normalize_initial_analysis(_payload(), "Laporan: risiko banjir tingkat SEDANG.", model="test")
    risk = result["risks"][0]
    assert "SEDANG" in risk["risk_description"]
    assert risk["probability_1_5"] is None
    assert risk["impact_1_5"] is None
    assert risk["cost_reserve"] is None
    assert risk["exit_price_discount_pct"] is None
    assert risk["holding_delay_months"] is None


def test_mapping_prefills_four_steps_but_does_not_confirm_occupancy_legal_or_structure():
    payload = _payload()
    payload["comparables"][0]["source_evidence"] = "Pinhome Jade Sudimoro standar harga penawaran Rp295 juta."
    payload["comparables"][1]["source_evidence"] = "99.co Jade Sudimoro lelang kompetitor harga penawaran Rp305 juta."
    source = "Laporan limit Rp130 juta. Pinhome Jade Sudimoro standar harga penawaran Rp295 juta. 99.co Jade Sudimoro lelang kompetitor harga penawaran Rp305 juta. Fasilitas jalan 8 km dan laporan BoQ."
    parsed = parser.normalize_initial_analysis(payload, source, model="test")
    patch = build_initial_analysis_patch(parsed, {}, overwrite=False)
    assert patch["na_lot_code"] == "PQZCP2"
    assert patch["na_limit"] == 130000000
    assert patch["na_building"] == 38
    assert patch["na_survey_status"] == "Belum Survei"
    assert patch.get("na_legal_verified", False) is False
    assert patch.get("na_skpt_verified", False) is False
    assert patch.get("na_structure_verified_safe", False) is False
    assert patch["na_road_width"] == 6.5
    assert patch["na_owner_fmv_as_is"] == 267500000
    assert patch["na_owner_arv"] == 357500000
    assert len(patch["na_comparables_current"]) == 2
    assert all(bool(row.get("ai_exclude_from_primary")) for row in patch["na_comparables_current"])
    assert patch["na_comparable_parse_summary"]["pending_review_count"] == 2
    assert len(patch["na_risk_editor"]) == 3
    assert len(patch["na_renovation_items_current"]) == 2
    assert "Tier 3" in patch["na_location_context"]
    assert "BELUM KONFIRMASI STATUS HUNIAN" in patch["na_survey_notes"]
    assert patch["na_costs_reviewed"] is False
    assert patch["na_risk_reviewed"] is False


def test_mapping_fills_blanks_by_default_and_only_overwrites_when_requested():
    payload = _payload()
    payload["comparables"][0]["source_evidence"] = "Pinhome Jade Sudimoro standar harga penawaran Rp295 juta."
    payload["comparables"][1]["source_evidence"] = "99.co Jade Sudimoro lelang kompetitor harga penawaran Rp305 juta."
    source = "Pinhome Jade Sudimoro standar harga penawaran Rp295 juta. 99.co Jade Sudimoro lelang kompetitor harga penawaran Rp305 juta."
    parsed = parser.normalize_initial_analysis(payload, source, model="test")
    current = {
        "na_name": "Nama yang sudah dimasukkan manual",
        "na_limit": 111000000,
        "na_legal_verified": False,
        "na_comparables_editor": pd.DataFrame([{
            "name": "Existing comp", "price": 200000000, "land_area": 60, "building_area": 36,
        }]),
    }
    safe_patch = build_initial_analysis_patch(parsed, current, overwrite=False)
    assert "na_name" not in safe_patch
    assert "na_limit" not in safe_patch
    assert len(safe_patch["na_comparables_editor"]) == 3
    replace_patch = build_initial_analysis_patch(parsed, current, overwrite=True)
    assert replace_patch["na_name"] == "Jade Sudimoro H1-35"
    assert replace_patch["na_limit"] == 130000000
    assert len(replace_patch["na_comparables_editor"]) == 2
    assert "na_legal_verified" not in replace_patch


def test_apply_patch_invalidates_only_related_widget_state():
    state = {
        "na_comparables_editor_widget_v2": {"old": True},
        "na_risk_editor_widget_v104": {"old": True},
        "na_renovation_items_widget_v105": {"old": True},
        "unrelated_key": "keep",
    }
    apply_initial_analysis_patch(state, {"na_name": "Object", "na_comparables_editor": pd.DataFrame(), "na_risk_editor": pd.DataFrame(), "na_renovation_items_editor": pd.DataFrame()})
    assert state["na_name"] == "Object"
    assert "na_comparables_editor_widget_v2" not in state
    assert "na_risk_editor_widget_v104" not in state
    assert "na_renovation_items_widget_v105" not in state
    assert state["unrelated_key"] == "keep"


def test_distance_and_duration_are_extracted_from_their_own_units_not_averaged():
    assert parser._distance_from_text("Berjarak 8,0 km (±20 menit berkendara)") == 8000
    assert parser._duration_from_text("Berjarak 8,0 km (±20 menit berkendara)") == 20
    assert parser._distance_from_text("6–7 meter") == 6.5


def test_facility_numeric_claim_must_match_source_quote():
    source = "Gerbang Tol Sidoarjo berjarak 8,0 km (±20 menit berkendara)."
    facility = parser._normalise_facility({
        "name": "Gerbang Tol Sidoarjo", "distance_m": 14000, "duration_minutes": 20,
        "evidence_quote": "Gerbang Tol Sidoarjo berjarak 8,0 km (±20 menit berkendara).",
    }, source)
    assert facility["distance_m"] is None
    assert facility["duration_minutes"] == 20
    assert "matching source evidence" in facility["verification_status"]


def test_supported_facility_quote_keeps_distance_and_duration_without_calling_them_route_verified():
    source = "Gerbang Tol Sidoarjo berjarak 8,0 km (±20 menit berkendara)."
    facility = parser._normalise_facility({
        "name": "Gerbang Tol Sidoarjo", "distance_m": 8000, "duration_minutes": 20,
        "evidence_quote": source,
    }, source)
    assert facility["distance_m"] == 8000
    assert facility["duration_minutes"] == 20
    assert "not independently verified" in facility["verification_status"]


def test_invalid_date_warning_does_not_overwrite_other_validation_warnings():
    payload = _payload()
    payload["property"]["rights_expiry"] = "tahun 2030"
    payload["evidence"] = [{"field_path": "missing", "quote": "kalimat yang tidak ada di sumber sama sekali"}]
    result = parser.normalize_initial_analysis(payload, "Dokumen tentang objek lelang yang tidak memuat kutipan evidence tersebut.", model="test")
    assert any("rights_expiry" in warning for warning in result["validation_warnings"])
    assert any("Evidence missing" in warning for warning in result["validation_warnings"])


def test_reversed_property_and_valuation_ranges_are_flagged_not_midpointed():
    payload = _payload()
    payload["property"]["building_area_low"] = 50
    payload["property"]["building_area_high"] = 36
    payload["valuation_guidance"]["as_is_low"] = 300000000
    payload["valuation_guidance"]["as_is_high"] = 250000000
    result = parser.normalize_initial_analysis(payload, "Laporan awal untuk objek properti.", model="test")
    assert result["property"]["building_area_low"] is None
    assert result["property"]["building_area_high"] is None
    assert result["valuation_guidance"]["as_is_low"] is None
    assert result["valuation_guidance"]["as_is_high"] is None
    assert any("LB tidak konsisten" in conflict for conflict in result["conflicts"])
    assert any("AS-IS terbalik" in conflict for conflict in result["conflicts"])


def test_comparable_url_requires_price_platform_and_listing_evidence_together():
    url = "https://pinhome.id/listing/jade-sudimoro-72"
    source = f"Pinhome - Jade Sudimoro LT 72 m2 harga penawaran Rp 295.000.000. {url}"
    payload = _payload()
    payload["comparables"] = [{
        "name": "Jade Sudimoro", "complex_name": "Jade Sudimoro", "price": 295000000,
        "land_area": 72, "building_area": 40, "market_segment": "Secondary",
        "source_platforms": ["Pinhome"], "source_url": url,
        "source_evidence": "Pinhome - Jade Sudimoro LT 72 m2 harga penawaran Rp 295.000.000",
    }]
    result = parser.normalize_initial_analysis(payload, source, model="test")
    assert result["comparables"][0]["source_url"] == url
    payload["comparables"][0]["source_platforms"] = ["Facebook"]
    result = parser.normalize_initial_analysis(payload, source, model="test")
    assert result["comparables"] == []
    assert result["comparable_candidates"][0]["source_url"] == ""
    assert result["comparable_candidates"][0]["ai_exclude_from_primary"] is True


def test_comparable_url_is_not_attributed_from_unrelated_url_elsewhere_in_report():
    url = "https://pinhome.id/listing/jade-sudimoro-72"
    evidence = "Pinhome - Jade Sudimoro LT 72 m2 harga penawaran Rp 295.000.000"
    source = evidence + ". " + ("Bagian lain laporan dan referensi umum. " * 12) + url
    payload = _payload()
    payload["comparables"] = [{
        "name": "Jade Sudimoro", "complex_name": "Jade Sudimoro", "price": 295000000,
        "land_area": 72, "building_area": 40, "market_segment": "Secondary",
        "source_platforms": ["Pinhome"], "source_url": url, "source_evidence": evidence,
    }]
    result = parser.normalize_initial_analysis(payload, source, model="test")
    assert result["comparables"] == []
    candidate = result["comparable_candidates"][0]
    assert candidate["price"] == 295000000
    assert candidate["source_url"] == ""
    assert "URL tidak dipetakan otomatis" in candidate["notes"]
    assert candidate["ai_exclude_from_primary"] is True


def test_comparable_url_domain_must_match_the_claimed_platform():
    url = "https://facebook.com/listing/jade-sudimoro"
    evidence = "Pinhome - Jade Sudimoro LT 72 m2 harga penawaran Rp 295.000.000"
    source = evidence + " " + url
    payload = _payload()
    payload["comparables"] = [{
        "name": "Jade Sudimoro", "complex_name": "Jade Sudimoro", "price": 295000000,
        "land_area": 72, "building_area": 40, "market_segment": "Secondary",
        "source_platforms": ["Pinhome"], "source_url": url, "source_evidence": evidence,
    }]
    result = parser.normalize_initial_analysis(payload, source, model="test")
    assert result["comparables"] == []
    assert result["comparable_candidates"][0]["source_url"] == ""
    assert result["comparable_candidates"][0]["source_verification_status"] == "PENDING_SOURCE_REVIEW"


def test_pricebook_sets_known_boq_rates_and_keeps_source_basis_detail():
    payload = _payload()
    payload["boq"] = [{
        "work_item": "Pengecatan ulang dinding eksterior fasad depan",
        "quantity": 38, "unit": "m²", "evidence_basis": "Estimasi volume menurut analis",
    }]
    result = parser.normalize_initial_analysis(payload, "Laporan awal menjelaskan estimasi BoQ pengecatan dinding eksterior.", model="test")
    row = result["boq"][0]
    assert row["unit_cost"] == 85000
    assert row["evidence_basis"] == "Asumsi kuantitas"
    assert "Estimasi volume menurut analis" in row["notes"]
    assert row["price_source"].startswith("Katalog screening regional PFMS")


def test_cache_key_is_stable_but_changes_for_model_or_schema():
    key = parser.initial_analysis_cache_key(" laporan sama ", "gemini-test")
    assert key == parser.initial_analysis_cache_key("laporan sama", "gemini-test")
    assert key != parser.initial_analysis_cache_key("laporan sama", "gemini-other")
    assert len(key) == 64


def test_merge_existing_rows_handles_empty_numeric_cells_without_nan_errors():
    payload = _payload()
    payload["comparables"][0]["source_evidence"] = "Pinhome Jade Sudimoro standar harga penawaran Rp295 juta."
    payload["comparables"][1]["source_evidence"] = "99.co Jade Sudimoro lelang kompetitor harga penawaran Rp305 juta."
    source = "Pinhome Jade Sudimoro standar harga penawaran Rp295 juta. 99.co Jade Sudimoro lelang kompetitor harga penawaran Rp305 juta."
    parsed = parser.normalize_initial_analysis(payload, source, model="test")
    existing = {
        "na_comparables_editor": pd.DataFrame([{"name": "Existing comp", "price": float("nan"), "land_area": float("nan")}]),
        "na_renovation_items_editor": pd.DataFrame([{"work_item": "Item lama", "quantity": float("nan"), "unit": "m²"}]),
    }
    patch = build_initial_analysis_patch(parsed, existing, overwrite=False)
    assert len(patch["na_comparables_current"]) == 3
    assert len(patch["na_renovation_items_current"]) == 3


def test_numeric_risk_effects_require_matching_labeled_source_quote():
    payload = _payload()
    payload["risks"] = [{
        "title": "Risiko genangan", "reported_severity": "SEDANG",
        "probability_1_5": 4, "impact_1_5": 3, "cost_reserve": 20000000,
        "exit_price_discount_pct": 5, "holding_delay_months": 2,
        "evidence_quote": "Risiko genangan tingkat SEDANG.",
    }]
    result = parser.normalize_initial_analysis(payload, "Risiko genangan tingkat SEDANG.", model="test")
    risk = result["risks"][0]
    assert risk["probability_1_5"] is None
    assert risk["impact_1_5"] is None
    assert risk["cost_reserve"] is None
    assert risk["exit_price_discount_pct"] is None
    assert risk["holding_delay_months"] is None
    assert risk["numeric_claims_supported"] is False
    assert any("Dampak numerik risiko" in warning for warning in result["validation_warnings"])


def test_explicit_numeric_risk_effects_are_retained_when_quote_has_labeled_values():
    quote = "Probabilitas 4/5, dampak 3/5, cadangan Rp20 juta, diskon exit 5%, tambahan holding 2 bulan."
    payload = _payload()
    payload["risks"] = [{
        "title": "Risiko genangan", "probability_1_5": 4, "impact_1_5": 3,
        "cost_reserve": 20000000, "exit_price_discount_pct": 5,
        "holding_delay_months": 2, "evidence_quote": quote,
    }]
    result = parser.normalize_initial_analysis(payload, quote, model="test")
    risk = result["risks"][0]
    assert risk["probability_1_5"] == 4
    assert risk["impact_1_5"] == 3
    assert risk["cost_reserve"] == 20000000
    assert risk["exit_price_discount_pct"] == 5
    assert risk["holding_delay_months"] == 2
    assert risk["numeric_claims_supported"] is True


def test_buyer_demand_is_preserved_in_existing_location_context_without_overwrite():
    parsed = parser.normalize_initial_analysis(_payload(), "Laporan testing.", model="test")
    patch = build_initial_analysis_patch(parsed, {"na_location_context": "Catatan lokasi lama dari Owner."}, overwrite=False)
    context = patch["na_location_context"]
    assert context.startswith("Catatan lokasi lama dari Owner.")
    assert "Persona pembeli yang disebut: Keluarga muda lokal" in context
    assert "Key selling points: Dekat rumah sakit dan pasar" in context
    assert patch["na_initial_analysis_meta"]["buyer_demand"]["primary_personas"] == ["Keluarga muda lokal"]


def test_comparable_without_price_quote_is_held_for_manual_review():
    payload = _payload()
    payload["comparables"] = [{
        "name": "Listing without price evidence", "price": 300000000, "land_area": 72,
        "market_segment": "Secondary / resale", "source_evidence": "Listing rumah di area sekitar.",
    }]
    result = parser.normalize_initial_analysis(payload, "Laporan menyebut listing rumah di area sekitar tetapi tidak mencantumkan nominal yang diminta.", model="test")
    assert result["comparables"] == []
    assert result["counts"]["comparables_unmapped"] == 1
    assert result["unmapped_comparables"][0]["price_candidate"] == 300000000


def _walk_schema(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk_schema(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk_schema(value)


def test_unified_parser_schema_avoids_gemini_unsupported_exclusive_minimum():
    schema = InitialAnalysisExtraction.model_json_schema()
    keys = {key for node in _walk_schema(schema) for key in node.keys()}
    assert "exclusiveMinimum" not in keys
    # Gemini accepts the non-exclusive lower-bound schema keyword already used
    # by other fields in the application. Strict positivity is enforced locally.
    assert "minimum" in keys


def test_unified_parser_still_rejects_zero_for_strictly_positive_fields():
    payload = _payload()
    payload["property"]["land_area"] = 0
    with pytest.raises(Exception, match="lebih besar dari nol"):
        InitialAnalysisExtraction.model_validate(payload)

    payload = _payload()
    payload["comparables"][0]["price"] = 0
    with pytest.raises(Exception, match="lebih besar dari nol"):
        InitialAnalysisExtraction.model_validate(payload)

    payload = _payload()
    payload["comparables"][0]["building_area"] = 0
    with pytest.raises(Exception, match="lebih besar dari nol"):
        InitialAnalysisExtraction.model_validate(payload)


def test_ten_comparable_candidates_are_retained_pending_when_individual_urls_are_not_linked():
    payload = _payload()
    payload["comparables"] = [
        {"name": f"Jade Sudimoro listing {i}", "complex_name": "Jade Sudimoro", "price": 290000000 + i * 1000000,
         "land_area": 72, "building_area": 40, "condition": "Siap Huni", "price_type": "Asking aktif",
         "source_platforms": ["Pinhome"], "source_url": f"https://pinhome.id/listing/{i}",
         "source_evidence": f"Kandidat listing Jade Sudimoro {i}, harga penawaran Rp {290000000 + i * 1000000:,}."}
        for i in range(1, 11)
    ]
    source = "Laporan properti dan daftar listing untuk proses screening."  # no per-row quote/URL binding
    result = parser.normalize_initial_analysis(payload, source, model="test")
    assert len(result["comparable_candidates"]) == 10
    assert len(result["unmapped_comparables"]) == 10
    assert result["comparables"] == []
    assert all(row["ai_exclude_from_primary"] for row in result["comparable_candidates"])
    assert all(row["price"] for row in result["comparable_candidates"])


def test_unrecognised_boq_priority_defaults_to_recommended_but_explicit_conditional_stays_conditional():
    payload = _payload()
    payload["boq"] = [
        {"work_item": "Pengecatan ulang dinding eksterior fasad depan", "quantity": 10, "unit": "m²", "priority": "priority utama"},
        {"work_item": "Pekerjaan rangka atap perlu pemeriksaan", "quantity": 1, "unit": "ls", "priority": "Bersyarat"},
    ]
    result = parser.normalize_initial_analysis(payload, "Laporan BoQ untuk rumah.", model="test")
    assert result["boq"][0]["priority"] == "Disarankan"
    assert result["boq"][0]["unit_cost"] == 85000
    assert result["boq"][1]["priority"] == "Bersyarat"


def test_twelve_line_boq_keeps_priced_subtotal_and_lists_four_unpriced_items():
    from core.renovation_engine import summarize_rab_totals
    payload = _payload()
    matched = [
        ("Pengecatan ulang dinding eksterior fasad depan", 38, "m²"),
        ("Pembersihan dan pengangkutan puing area kerja", 1, "ls"),
        ("Pengecatan dinding interior rumah", 20, "m²"),
        ("Penggantian plafon PVC dan rangka hollow", 12, "m²"),
        ("Pemasangan keramik lantai teras", 8, "m²"),
        ("Pengecatan pagar besi depan", 6, "m²"),
        ("Servis sanitair kamar mandi", 1, "ls"),
        ("Pemeriksaan instalasi listrik titik rumah", 1, "titik"),
    ]
    unknown = [
        ("Perbaikan struktur balok utama sesuai hasil engineer", 1, "ls"),
        ("Penggantian kusen custom ukuran nonstandar", 2, "set"),
        ("Pekerjaan waterproofing khusus area tersembunyi", 1, "paket"),
        ("Pekerjaan custom lainnya sesuai temuan lapangan", 1, "ls"),
    ]
    payload["boq"] = [
        {"work_item": name, "quantity": qty, "unit": unit}
        for name, qty, unit in matched + unknown
    ]
    result = parser.normalize_initial_analysis(payload, "Laporan memuat daftar BoQ untuk renovasi.", model="test")
    summary = summarize_rab_totals(result["boq"])
    assert len(result["boq"]) == 12
    assert summary["priced_item_count"] == 8
    assert summary["unpriced_item_count"] == 4
    assert summary["subtotal_conservative_priced_items"] > 0
    assert summary["total_conservative_complete"] is False


def test_inverted_boq_quantity_range_is_cleared_with_warning_without_parser_crash():
    payload = _payload()
    payload["boq"] = [{
        "work_item": "Pengecatan dinding eksterior",
        "quantity": None,
        "quantity_low": 12,
        "quantity_high": 4,
        "unit": "m²",
        "priority": "Wajib",
    }]
    result = parser.normalize_initial_analysis(payload, "Laporan BoQ dengan rentang volume yang perlu diverifikasi.", model="test")
    row = result["boq"][0]
    assert row["quantity_low"] is None
    assert row["quantity_high"] is None
    assert "terbalik" in row["notes"].lower()
