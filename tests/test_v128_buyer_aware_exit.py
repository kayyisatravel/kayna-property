from __future__ import annotations

import json
from io import BytesIO

from docx import Document

from core.buyer_exit_engine import build_buyer_aware_exit_analysis
from core.form_state import form_state_from_input_data
from core.underwriting import run_underwriting
from reports.report_builder import build_analysis_markdown, build_analysis_docx, build_analysis_pdf


def _calculation_inputs():
    return {
        "property": {"auction_limit": 200_000_000, "njop": 180_000_000, "land_area": 120, "building_area": 80, "npoptkp_eligible": False},
        "survey": {"possession_months": 1, "possession_cost": 5_000_000, "possession_risk_reserve": 3_000_000, "general_risk_reserve": 7_000_000, "interior_inspected": False},
        "costs": {
            "renovation_cost": 40_000_000,
            "unverified_scope_allowance": 5_000_000,
            "renovation_contingency_pct": 15,
            "hidden_condition_reserve_amount": 4_000_000,
            "renovation_months": 2,
            "legal_delay_months": 1,
            "selling_months": 4,
            "monthly_holding_cost": 1_000_000,
            "marketing_cost": 1_500_000,
            "other_presale_cost": 1_000_000,
        },
        "rules": {
            "buyer_auction_fee_pct": 2,
            "bphtb_rate_pct": 5,
            "npoptkp": 80_000_000,
            "bphtb_basis_mode": "max_bid_or_njop",
            "seller_final_tax_pct": 2.5,
            "seller_agent_pct": 2.5,
            "seller_ajb_ppat_pct": 1,
            "seller_misc_fixed": 5_000_000,
        },
    }


def _market():
    return {
        "base_exit": 500_000_000,
        "conservative_exit": 450_000_000,
        "optimistic_exit": 550_000_000,
        "fmv_as_is": {
            "value": 390_000_000,
            "indicative_value": 390_000_000,
            "indicative_conservative_value": 360_000_000,
            "optimistic_value": 420_000_000,
            "comparable_count": 4,
            "confidence": 52,
            "source": "Condition-matched comparables",
        },
        "arv_after_repair": {
            "value": 500_000_000,
            "indicative_value": 500_000_000,
            "indicative_conservative_value": 450_000_000,
            "optimistic_value": 550_000_000,
            "comparable_count": 5,
            "confidence": 61,
            "source": "Condition-matched comparables",
        },
        "as_is_market_detail": {"base_exit": 390_000_000, "conservative_exit": 360_000_000, "optimistic_exit": 420_000_000},
    }


def test_buyer_exit_engine_creates_six_cases_and_pairs_higher_price_with_longer_marketing():
    result = build_buyer_aware_exit_analysis(_market(), _calculation_inputs())
    assert result["status"] == "AVAILABLE"
    assert result["scenario_count"] == 6
    as_is = result["as_is"]["scenarios"]
    after = result["after_repair"]["scenarios"]
    assert [x["scenario_id"] for x in as_is] == ["FAST", "BASE", "OPTIMISTIC"]
    assert [x["scenario_id"] for x in after] == ["FAST", "BASE", "OPTIMISTIC"]
    assert as_is[0]["exit_price"] < as_is[1]["exit_price"] < as_is[2]["exit_price"]
    assert as_is[0]["marketing_months_assumption"] < as_is[1]["marketing_months_assumption"] < as_is[2]["marketing_months_assumption"]
    assert after[0]["exit_price"] < after[1]["exit_price"] < after[2]["exit_price"]
    assert after[0]["marketing_months_assumption"] < after[1]["marketing_months_assumption"] < after[2]["marketing_months_assumption"]
    assert all("bukan forecast" not in x.get("holding_assumption_label", "") for x in after)


def test_as_is_strategy_does_not_charge_renovation_but_keeps_possession_and_holding():
    result = build_buyer_aware_exit_analysis(_market(), _calculation_inputs())
    as_is_base = result["as_is"]["scenarios"][1]
    after_base = result["after_repair"]["scenarios"][1]
    assert as_is_base["renovation_budget"] == 0
    assert after_base["renovation_budget"] > 0
    assert as_is_base["total_capital_before_sale"] < after_base["total_capital_before_sale"]
    assert as_is_base["total_holding_months"] < after_base["total_holding_months"]


def test_missing_as_is_or_arv_does_not_invent_exit_prices():
    market = {"fmv_as_is": {"status": "NO_DATA", "indicative_value": None}, "arv_after_repair": {"status": "NO_DATA", "indicative_value": None}}
    result = build_buyer_aware_exit_analysis(market, _calculation_inputs())
    assert result["status"] == "NO_EXIT_DATA"
    assert result["as_is"]["available"] is False
    assert result["after_repair"]["available"] is False
    assert result["as_is"]["scenarios"] == []


def test_optimistic_exit_is_not_fabricated_when_model_has_only_base_and_fast_value():
    market = {
        "fmv_as_is": {"indicative_value": 390_000_000, "indicative_conservative_value": 360_000_000, "source": "Owner"},
        "arv_after_repair": {"indicative_value": 500_000_000, "indicative_conservative_value": 450_000_000, "source": "Owner"},
    }
    result = build_buyer_aware_exit_analysis(market, _calculation_inputs())
    assert result["as_is"]["scenarios"][2]["available"] is False
    assert result["after_repair"]["scenarios"][2]["available"] is False


def test_form_restore_includes_compact_location_context_without_breaking_legacy_data():
    restored = form_state_from_input_data({"survey": {"location_context": "Sekolah, pasar, jalan utama, rawan macet."}})
    assert restored["na_location_context"] == "Sekolah, pasar, jalan utama, rawan macet."
    legacy = form_state_from_input_data({"survey": {"survey_notes": "Catatan lama"}})
    assert legacy["na_location_context"] == ""
    assert legacy["na_survey_notes"] == "Catatan lama"


def test_underwriting_returns_buyer_exit_analysis_and_keeps_location_notes():
    data = {
        "property": {"auction_limit": 150_000_000, "bid_increment": 1_000_000, "land_area": 90, "building_area": 60},
        "survey": {"physical_condition": "Renovasi ringan", "possession_months": 1, "interior_inspected": True, "location_context": "Dekat sekolah dan pasar; akses sering macet saat jam sibuk."},
        "legal": {"identity_verified": True},
        "costs": {"renovation_cost": 20_000_000, "renovation_months": 1, "selling_months": 3, "monthly_holding_cost": 1_000_000, "cost_estimates_reviewed": True,
                   "renovation_items": [{"work_item": "Pengecatan ulang dinding eksterior fasad depan", "priority": "Wajib", "quantity": 40, "unit_cost": 85_000}]},
        "comparables": [
            {"name": "Comp as-is", "price": 370_000_000, "land_area": 90, "building_area": 60, "condition": "Butuh Renovasi", "source_platforms": "Portal", "market_segment": "Secondary / resale"},
            {"name": "Comp repair 1", "price": 450_000_000, "land_area": 90, "building_area": 60, "condition": "Siap Huni", "source_platforms": "Portal", "market_segment": "Secondary / resale"},
            {"name": "Comp repair 2", "price": 460_000_000, "land_area": 90, "building_area": 65, "condition": "Siap Huni", "source_platforms": "Portal", "market_segment": "Secondary / resale"},
        ],
        "risk_register": [], "risk_reviewed": True,
        "owner_valuation": {},
        "scenario_settings": {"probabilistic": {"iterations": 1000, "seed": 123}},
    }
    liquidity = {"cash_available_for_new_project": 500_000_000, "cash_available_for_new_project_at_auction": 500_000_000, "cash_confirmed": True}
    rules = {
        "minimum_roi_pct": 15, "go_minimum_roi_pct": 25, "minimum_net_profit": 50_000_000,
        "buyer_auction_fee_pct": 2, "bphtb_rate_pct": 5, "npoptkp": 80_000_000,
        "seller_final_tax_pct": 2.5, "seller_agent_pct": 2.5, "seller_ajb_ppat_pct": 1,
        "seller_misc_fixed": 1_000_000, "negotiation_discount_pct": 10, "quick_sale_discount_pct": 5,
        "monthly_holding_cost": 1_000_000,
    }
    result = run_underwriting(data, liquidity, rules)
    assert "buyer_exit_analysis" in result
    assert result["buyer_exit_analysis"]["scenario_count"] >= 3
    assert result["market"]["fmv_as_is"]["indicative_value"] is not None
    as_is = result["buyer_exit_analysis"]["as_is"]
    assert "financial_stress_test" in as_is
    assert "bid_reference" in as_is
    assert "monte_carlo_at_auction_limit" in as_is
    assert result["buyer_exit_analysis"]["as_is"]["monte_carlo_at_auction_limit"].get("available") is True
    assert result["buyer_exit_analysis"]["after_repair"]["available"] is True
    assert result["buyer_exit_analysis"]["after_repair"]["monte_carlo_at_auction_limit"].get("available") is True
    assert result["buyer_exit_analysis"]["after_repair"]["financial_stress_test"].get("available") is True
    assert result["buyer_exit_analysis"]["after_repair"]["bid_reference"].get("max_bid_roi_floor") is not None

    # Numeric zero is not a valid quote: do not compute REPAIR profit/ROI/MAO
    # from a partial RAB, while preserving the independent AS-IS route.
    data["costs"]["renovation_items"][0]["unit_cost"] = 0
    incomplete = run_underwriting(data, liquidity, rules)
    assert incomplete["mao"]["repair_costs_incomplete"] is True
    assert incomplete["at_limit"]["net_profit"] is None
    assert incomplete["at_limit"]["roi_pct"] is None
    assert incomplete["mao"]["full_cost"] is None
    assert incomplete["buyer_exit_analysis"]["after_repair"]["status"] == "RAB_INCOMPLETE"
    assert incomplete["buyer_exit_analysis"]["after_repair"]["scenarios"] == []
    assert incomplete["buyer_exit_analysis"]["as_is"]["available"] is True
    assert incomplete["buyer_exit_analysis"]["as_is"]["monte_carlo_at_auction_limit"].get("available") is True


def _memo_snapshot():
    calc = _calculation_inputs()
    exit_analysis = build_buyer_aware_exit_analysis(_market(), calc)
    return {
        "property_id": "P-V128",
        "analyzed_at": "2026-12-01T09:00:00+07:00",
        "property": {"name": "Rumah Buyer Aware", "lot_code": "L-128", "address": "Sidoarjo", "auction_limit": 200_000_000, "land_area": 120, "building_area": 80},
        "decision": {"status": "CONDITIONAL GO", "investment_status": "CONDITIONAL GO", "bid_readiness": "NOT READY — CASH", "summary": "Uji memo.", "blockers": [], "warnings": []},
        "market": _market(),
        "buyer_exit_analysis": exit_analysis,
        "at_limit": {}, "calculation_inputs": calc,
        "financial_stress_test": {"available": False, "reason": "Belum tersedia"},
        "feasibility_scenarios": [], "ai_feasibility_brief": {
            "executive_summary": "Ringkasan", "financial_assessment": "Finansial", "location_positioning": "Kawasan menengah", "buyer_segments": ["Keluarga lokal"], "substitution_analysis": "Bandingkan alternatif kawasan", "exit_strategy_recommendation": "Pilih light repair bila uplift menutup biaya.", "market_assessment": "Pasar", "execution_assessment": "Eksekusi", "reference_recommendation": "REVIEW", "recommendation_rationale": "Uji"
        },
        "portfolio_context": {}, "bidding": {}, "costs": {"renovation_items": []}, "risk_register": [],
    }


def test_memo_markdown_docx_pdf_include_buyer_aware_exit_and_ai_sections():
    snapshot = _memo_snapshot()
    markdown = build_analysis_markdown(snapshot)
    assert "Strategi Exit Berbasis Kondisi Pembeli" in markdown
    assert "AS-IS" in markdown
    assert "REPAIR" in markdown
    assert "Keluarga lokal" in markdown
    assert "Waktu pemasaran" in markdown
    doc = Document(BytesIO(build_analysis_docx(snapshot)))
    all_text = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
    assert "AS-IS" in all_text
    assert "REPAIR" in all_text
    assert "Kawasan menengah" in all_text
    pdf = build_analysis_pdf(snapshot)
    assert pdf[:5] == b"%PDF-"
    assert len(pdf) > 5_000


def test_gemini_prompt_receives_location_context_and_buyer_exit_scenarios(monkeypatch):
    import services.gemini_parser as gp
    captured = {}
    fake = {
        "executive_summary": "Analisis buyer aware.",
        "financial_assessment": "Gunakan angka Python.",
        "location_positioning": "Kawasan yang dicatat Owner memiliki positioning menengah.",
        "buyer_segments": ["Keluarga lokal"],
        "substitution_analysis": "Belum ada data substitusi yang memadai.",
        "market_assessment": "Data listing terbatas.",
        "exit_strategy_recommendation": "Bandingkan AS-IS dan after repair.",
        "execution_assessment": "Periksa kesiapan.",
        "reference_recommendation": "REVIEW",
        "recommendation_rationale": "Uji prompt.",
    }
    def fake_call(api_key, model, prompt, schema=None, max_output_tokens=0):
        captured["prompt"] = prompt
        return json.dumps(fake)
    monkeypatch.setattr(gp, "_client_call", fake_call)
    gp.build_ai_feasibility_brief("x", "flash", {
        "property": {"name": "Rumah Uji", "land_area": 120, "building_area": 80, "auction_limit": 200_000_000},
        "survey": {"location_context": "Dekat pasar dan sekolah; jalan macet saat pagi.", "facade_description": "Cat mengelupas pada fasad."},
        "market": {"valid": [{"name": "Comp", "price": 400_000_000, "land_area": 90, "building_area": 60}], "confidence": 40},
        "buyer_exit_analysis": _memo_snapshot()["buyer_exit_analysis"],
        "at_limit": {"roi_pct": 20, "net_profit": 30_000_000}, "decision": {},
    })
    prompt = captured["prompt"]
    assert "buyer_location_intelligence" in prompt
    assert "Dekat pasar dan sekolah" in prompt
    assert "buyer_aware_exit_scenarios_python" in prompt
    assert "Jangan menyimpulkan rumah di lokasi pinggiran bernilai tinggi" in prompt


def test_repair_is_blocked_when_survey_says_renovation_but_no_boq_exists():
    calculation = _calculation_inputs()
    calculation["survey"]["physical_condition"] = "Renovasi ringan"
    result = build_buyer_aware_exit_analysis(_market(), calculation)
    assert result["as_is"]["available"] is True
    assert result["after_repair"]["available"] is False
    assert result["after_repair"]["status"] == "RAB_INCOMPLETE"
    assert "belum ada BoQ/RAB" in result["after_repair"]["reason"]


def test_repair_is_blocked_when_arv_is_below_fmv_as_is():
    market = _market()
    market["fmv_as_is"]["indicative_value"] = 525_000_000
    market["fmv_as_is"]["value"] = 525_000_000
    market["arv_after_repair"]["indicative_value"] = 500_000_000
    market["arv_after_repair"]["value"] = 500_000_000
    result = build_buyer_aware_exit_analysis(market, _calculation_inputs())
    assert result["as_is"]["available"] is True
    assert result["after_repair"]["available"] is False
    assert result["after_repair"]["status"] == "EXIT_VALUE_HIERARCHY_REVIEW"
    assert result["after_repair"]["scenarios"] == []
    assert "lebih rendah daripada FMV AS-IS" in result["after_repair"]["reason"]
