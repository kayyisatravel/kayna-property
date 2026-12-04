from __future__ import annotations

from copy import deepcopy

from core.calculator import calculate_project
from core.location_intelligence import (
    apply_owner_risk_exit_adjustment,
    extract_owner_location_intelligence,
)
from core.risk_engine import summarize_risks
from core.underwriting import run_underwriting
from reports.report_builder import build_analysis_docx, build_analysis_markdown, build_analysis_pdf
from io import BytesIO
from docx import Document


def _risk(description="Banjir/genangan lingkungan", **overrides):
    row = {
        "category": "Lingkungan",
        "risk_description": description,
        "probability_1_5": 3,
        "impact_1_5": 4,
        "cost_reserve": 10_000_000,
        "exit_price_discount_pct": 10,
        "holding_delay_months": 2,
        "impact_basis": "Catatan kejadian warga dan verifikasi elevasi lingkungan; angka merupakan asumsi Owner untuk stress underwriting.",
        "critical": False,
        "hard_stop_confirmed": False,
        "mitigation": "Periksa riwayat kejadian, elevasi lantai/jalan, drainase, dan dokumentasi hujan.",
        "status": "Open",
    }
    row.update(overrides)
    return row


def _underwriting_data(risks=None):
    return {
        "property": {
            "lot_code": "LOC-TEST", "address": "Sidoarjo", "auction_limit": 150_000_000,
            "bid_increment": 1_000_000, "land_area": 90, "building_area": 60,
        },
        "survey": {
            "survey_status": "Sudah Survei", "physical_condition": "Renovasi ringan",
            "possession_months": 1, "interior_inspected": True,
            "location_context": "Tier: suburban/economic. Riwayat banjir/genangan di lingkungan; truk besar melewati jalan utama. Dekat sekolah, pasar, dan kawasan industri. Gerbang tol Krian 4 km / 8 menit; stasiun Tarik 6,5 km; pasar desa 900 m; rumah sakit 7 km. Ada proyek peninggian jalan yang menurut warga sedang berjalan.",
        },
        "legal": {"identity_verified": True, "tax_rules_verified": True},
        "costs": {
            "renovation_cost": 20_000_000, "renovation_months": 1, "selling_months": 3,
            "monthly_holding_cost": 1_000_000, "cost_estimates_reviewed": True,
            "renovation_items": [{"work_item": "Pengecatan ulang dinding eksterior fasad depan", "priority": "Wajib", "quantity": 20, "unit_cost": 85_000}],
        },
        "comparables": [
            {"name": "Comp as-is", "price": 370_000_000, "land_area": 90, "building_area": 60,
             "condition": "Butuh Renovasi", "source_platforms": "Portal", "market_segment": "Secondary / resale"},
            {"name": "Comp repair 1", "price": 450_000_000, "land_area": 90, "building_area": 60,
             "condition": "Siap Huni", "source_platforms": "Portal", "market_segment": "Secondary / resale"},
            {"name": "Comp repair 2", "price": 460_000_000, "land_area": 90, "building_area": 65,
             "condition": "Siap Huni", "source_platforms": "Portal", "market_segment": "Secondary / resale"},
        ],
        "risk_register": list(risks or []), "risk_reviewed": True,
        "owner_valuation": {}, "scenario_settings": {"probabilistic": {"iterations": 500, "seed": 123}},
    }


def _rules():
    return {
        "minimum_roi_pct": 15, "mid_roi_pct": 30, "go_minimum_roi_pct": 25,
        "minimum_net_profit": 50_000_000, "buyer_auction_fee_pct": 2,
        "bphtb_rate_pct": 5, "npoptkp": 80_000_000,
        "seller_final_tax_pct": 2.5, "seller_agent_pct": 2.5,
        "seller_ajb_ppat_pct": 1, "seller_misc_fixed": 1_000_000,
        "negotiation_discount_pct": 10, "quick_sale_discount_pct": 5,
        "monthly_holding_cost": 1_000_000, "maximum_holding_days": 180,
        "conditional_maximum_holding_days": 365,
    }


def _liquidity():
    return {"cash_available_for_new_project": 500_000_000,
            "cash_available_for_new_project_at_auction": 500_000_000,
            "cash_confirmed": True}


def test_location_intelligence_extracts_owner_risks_facilities_personas_and_catalysts():
    note = (
        "Riwayat banjir/genangan 10–60 cm pada 2025 dan drainase perlu diperiksa. "
        "Truk besar dan bottleneck terjadi pada jam sibuk. Dekat sekolah, pasar, rumah sakit, stasiun dan tol. "
        "Target pembeli pekerja industri/logistik dan keluarga pembeli rumah pertama. "
        "Proyek peninggian jalan sedang berjalan menurut warga."
    )
    result = extract_owner_location_intelligence(note, [])
    ids = {row["id"] for row in result["findings"]}
    assert ids == {"FLOOD_DRAINAGE", "HEAVY_TRAFFIC"}
    assert {x["category"] for x in result["facility_mentions"]} >= {"transportasi", "pendidikan", "kesehatan", "perdagangan"}
    assert {x["persona"] for x in result["buyer_persona_signals"]} == {"pekerja_industri_logistik", "keluarga_pembeli_pertama"}
    assert result["infrastructure_catalysts"]
    assert result["numeric_price_or_dom_inference"] is False


def test_location_intelligence_extracts_owner_tier_area_character_and_adjacent_facility_proximity():
    note = (
        "Tier: suburban/economic. Kawasan mixed antara perumahan, sawah dan pergudangan. "
        "Gerbang tol Krian 4 km / 8 menit; stasiun Tarik 6,5 km; pasar desa 900 m; rumah sakit 7 km."
    )
    result = extract_owner_location_intelligence(note, [])
    assert result["owner_market_tier"] == "suburban/economic"
    areas = {x["characteristic"] for x in result["area_character_signals"]}
    assert {"peri_urban_suburban", "rural_village", "residential_cluster", "industrial_logistics", "mixed_use"} <= areas
    proximity = {
        (item["term"], item["raw"])
        for facility in result["facility_mentions"]
        for item in facility["proximity_evidence"]
    }
    assert ("gerbang tol", "4 km") in proximity
    assert ("gerbang tol", "8 menit") in proximity
    assert ("stasiun", "6,5 km") in proximity
    assert ("pasar", "900 m") in proximity
    assert ("rumah sakit", "7 km") in proximity
    assert not any(term == "stasiun" and raw == "4 km" for term, raw in proximity)


def test_location_intelligence_does_not_flag_explicitly_negated_flood_but_keeps_unknown_as_risk():
    no_flood = extract_owner_location_intelligence("Tidak pernah terjadi banjir di blok ini; tidak ada riwayat banjir di blok sebelah.", [])
    unknown = extract_owner_location_intelligence("Tidak diketahui apakah pernah terjadi banjir di area ini.", [])
    assert not no_flood["findings"]
    assert any(x["id"] == "FLOOD_DRAINAGE" for x in unknown["findings"])


def test_location_flag_links_to_existing_risk_register_and_requires_written_impact_assessment():
    linked = extract_owner_location_intelligence(
        "Ada riwayat banjir dan genangan pada musim hujan.", [_risk()]
    )
    finding = linked["findings"][0]
    assert finding["linked_risk_register_row"] == 1
    assert finding["impact_status"] == "QUANTIFIED_WITH_OWNER_BASIS"
    assert finding["requires_owner_review"] is False
    unlinked = extract_owner_location_intelligence(
        "Ada riwayat banjir dan genangan pada musim hujan.", []
    )
    assert unlinked["findings"][0]["requires_owner_review"] is True


def test_risk_engine_compounds_discounts_and_sums_explicit_holding_delays():
    summary = summarize_risks([
        _risk(exit_price_discount_pct=10, holding_delay_months=2),
        _risk("Akses jalan/parkir membatasi pembeli", exit_price_discount_pct=20, holding_delay_months=1),
        _risk("Risiko selesai", status="Resolved", exit_price_discount_pct=40, holding_delay_months=10),
    ])
    assert summary["exit_price_discount_pct"] == 28.0  # 1 - (0.9 × 0.8)
    assert summary["holding_delay_months"] == 3.0
    assert summary["total_cash_reserve"] == 20_000_000
    assert len(summary["quantified_location_or_risk_impacts"]) == 2


def test_risk_engine_rejects_numeric_impact_without_written_basis():
    row = _risk(impact_basis="", exit_price_discount_pct=12, holding_delay_months=2)
    summary = summarize_risks([row])
    assert summary["exit_price_discount_pct"] == 0
    assert summary["holding_delay_months"] == 0
    assert any("Dasar dampak wajib" in message for message in summary["invalid"])


def test_calculator_adds_risk_delay_to_duration_and_holding_cost():
    inputs = {
        "property": {}, "survey": {"location_risk_delay_months": 2},
        "costs": {"selling_months": 3, "monthly_holding_cost": 1_000_000},
        "rules": {},
    }
    result = calculate_project(100_000_000, 300_000_000, inputs)
    assert result["holding_months"] == 5
    assert result["projected_holding_days"] == 150
    assert result["holding_cost"] == 5_000_000
    assert result["location_risk_delay_months"] == 2


def test_risk_exit_adjustment_keeps_raw_values_and_adjusts_as_is_and_arv_consistently():
    market = {
        "base_exit": 500_000_000, "conservative_exit": 450_000_000,
        "optimistic_exit": 550_000_000,
        "fmv_as_is": {"indicative_value": 400_000_000, "indicative_conservative_value": 360_000_000},
        "arv_after_repair": {"indicative_value": 500_000_000, "indicative_conservative_value": 450_000_000},
        "as_is_market_detail": {"base_exit": 400_000_000}, "quality_notes": [],
    }
    result = apply_owner_risk_exit_adjustment(market, 10)
    assert result["pre_risk_adjustment"]["base_exit"] == 500_000_000
    assert result["pre_risk_adjustment"]["fmv_as_is"]["indicative_value"] == 400_000_000
    assert result["pre_risk_adjustment"]["arv_after_repair"]["indicative_value"] == 500_000_000
    assert result["base_exit"] == 450_000_000
    assert result["fmv_as_is"]["indicative_value"] == 360_000_000
    assert result["arv_after_repair"]["indicative_conservative_value"] == 405_000_000
    assert result["as_is_market_detail"]["base_exit"] == 360_000_000


def test_underwriting_integrates_location_risk_to_exit_holding_cost_buyer_exit_and_bid_ceiling():
    baseline = run_underwriting(_underwriting_data([]), _liquidity(), _rules())
    adjusted = run_underwriting(_underwriting_data([_risk()]), _liquidity(), _rules())

    assert adjusted["location_intelligence"]["findings"]
    assert adjusted["risk_summary"]["exit_price_discount_pct"] == 10
    assert adjusted["market"]["base_exit"] < baseline["market"]["base_exit"]
    assert adjusted["market"]["pre_risk_adjustment"]["base_exit"] == baseline["market"]["base_exit"]
    adjusted_fmv = adjusted["market"]["fmv_as_is"].get("value") or adjusted["market"]["fmv_as_is"].get("indicative_value")
    assert adjusted["market"]["limit_to_fmv_as_is_pct"] == round(150_000_000 / adjusted_fmv * 100, 1)
    assert adjusted["at_limit"]["holding_months"] == baseline["at_limit"]["holding_months"] + 2
    assert adjusted["at_limit"]["holding_cost"] == baseline["at_limit"]["holding_cost"] + 2_000_000
    assert adjusted["buyer_exit_analysis"]["after_repair"]["scenarios"][1]["exit_price"] < baseline["buyer_exit_analysis"]["after_repair"]["scenarios"][1]["exit_price"]
    assert adjusted["buyer_exit_analysis"]["after_repair"]["scenarios"][1]["total_holding_months"] == baseline["buyer_exit_analysis"]["after_repair"]["scenarios"][1]["total_holding_months"] + 2
    if adjusted["bidding"].get("max_bid") is not None and baseline["bidding"].get("max_bid") is not None:
        assert adjusted["bidding"]["max_bid"] <= baseline["bidding"]["max_bid"]


def test_unlinked_location_risk_blocks_bid_readiness_without_inventing_price_discount():
    result = run_underwriting(_underwriting_data([]), _liquidity(), _rules())
    assert result["market"]["risk_register_exit_adjustment"]["applied"] is False
    assert result["risk_summary"]["exit_price_discount_pct"] == 0
    assert any(x["category"] == "LOCATION" for x in result["decision"]["bid_readiness_issues"])
    assert result["decision"]["status"] != "DO NOT BID"


def test_quantification_without_basis_blocks_readiness_and_is_not_applied_to_price():
    result = run_underwriting(
        _underwriting_data([_risk(impact_basis="")]), _liquidity(), _rules()
    )
    assert result["risk_summary"]["exit_price_discount_pct"] == 0
    assert any(x["category"] == "RISK QUANTIFICATION" for x in result["decision"]["bid_readiness_issues"])


def test_report_surfaces_location_findings_and_risk_impact_inputs():
    result = run_underwriting(_underwriting_data([_risk()]), _liquidity(), _rules())
    snapshot = {
        "property": _underwriting_data([_risk()])["property"],
        "survey": _underwriting_data([_risk()])["survey"],
        "market": result["market"], "decision": result["decision"],
        "bidding": result["bidding"], "risk_summary": result["risk_summary"],
        "risk_register": result["risk_register"],
        "location_intelligence": result["location_intelligence"],
        "buyer_exit_analysis": result["buyer_exit_analysis"],
        "at_limit": result["at_limit"], "costs": {"renovation_items": []},
    }
    report = build_analysis_markdown(snapshot)
    assert "Location Intelligence dari Catatan Owner" in report
    assert "Diskon exit" in report
    assert "Tambahan holding" in report
    assert "proyek peninggian jalan" in report.lower()
    assert "Tier/positioning menurut Owner" in report
    assert "gerbang tol 4 km" in report.lower()
    doc = Document(BytesIO(build_analysis_docx(snapshot)))
    doc_text = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
        cell.text for table in doc.tables for row in table.rows for cell in row.cells
    )
    assert "Location Intelligence dari Catatan Owner" in doc_text
    assert "gerbang tol 4 km" in doc_text.lower()
    assert "Sebelum risiko" in doc_text
    pdf_bytes = build_analysis_pdf(snapshot)
    assert pdf_bytes[:5] == b"%PDF-"
    from pypdf import PdfReader
    pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf_bytes)).pages)
    assert "gerbang tol 4 km" in pdf_text.lower()
    assert "Harga exit mentah sebelum diskon risiko" in pdf_text
