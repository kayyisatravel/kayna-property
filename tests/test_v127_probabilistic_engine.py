from __future__ import annotations

import json
from io import BytesIO

from docx import Document

from core.calculator import calculate_project
from core.probabilistic_engine import (
    _apply_reserve_utilization,
    _triangular_ppf,
    build_probabilistic_underwriting,
)
from core.valuation_ensemble import build_valuation_ensemble
from core.comparable_quality import detect_potential_duplicate_comparables
from core.underwriting import run_underwriting
from reports.report_builder import build_analysis_markdown, build_analysis_docx, build_analysis_pdf


def _inputs():
    return {
        "property": {"njop": 180_000_000, "npoptkp_eligible": False},
        "survey": {
            "possession_months": 1.0,
            "possession_cost": 5_000_000,
            "possession_risk_reserve": 5_000_000,
            "general_risk_reserve": 10_000_000,
        },
        "costs": {
            "renovation_cost": 35_000_000,
            "unverified_scope_allowance": 5_000_000,
            "renovation_contingency_pct": 15,
            "renovation_months": 2,
            "legal_delay_months": 1,
            "selling_months": 3,
            "monthly_holding_cost": 1_000_000,
            "marketing_cost": 2_000_000,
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
        "market_range_low": 400_000_000,
        "market_range_high": 600_000_000,
        "confidence": 48.0,
    }


def _settings():
    return {
        "iterations": 1000,
        "seed": 12345,
        "renovation_overrun_min_pct": 0,
        "renovation_overrun_mode_pct": 10,
        "renovation_overrun_max_pct": 40,
        "holding_min_months": 4,
        "holding_mode_months": 7,
        "holding_max_months": 15,
        "risk_reserve_use_min_pct": 0,
        "risk_reserve_use_mode_pct": 25,
        "risk_reserve_use_max_pct": 100,
    }


def test_triangular_inverse_cdf_respects_bounds_and_mode():
    assert _triangular_ppf(0, 1, 3, 5) == 1
    assert _triangular_ppf(1, 1, 3, 5) == 5
    assert 1 <= _triangular_ppf(0.5, 1, 3, 5) <= 5
    assert _triangular_ppf(0.5, 3, 3, 3) == 3


def test_monte_carlo_is_reproducible_and_returns_conditional_frequencies():
    inputs = _inputs()
    first = build_probabilistic_underwriting(
        200_000_000, _market(), inputs,
        {"cash_available_for_new_project": 200_000_000},
        {"max_bid": 300_000_000}, settings=_settings(),
        minimum_roi_pct=15, go_roi_pct=25,
    )
    second = build_probabilistic_underwriting(
        200_000_000, _market(), inputs,
        {"cash_available_for_new_project": 200_000_000},
        {"max_bid": 300_000_000}, settings=_settings(),
        minimum_roi_pct=15, go_roi_pct=25,
    )
    a = first["at_auction_limit"]
    b = second["at_auction_limit"]
    assert a["available"] is True
    assert a["iterations_completed"] == 1000
    assert a["seed"] == 12345
    assert a["simulated_frequency_loss_pct"] == b["simulated_frequency_loss_pct"]
    assert a["net_profit_stats"] == b["net_profit_stats"]
    assert a["roi_driver_rank_correlations"] == b["roi_driver_rank_correlations"]
    assert a["roi_driver_rank_correlations"]
    assert a["roi_driver_rank_correlations"][0]["absolute_strength"] >= a["roi_driver_rank_correlations"][-1]["absolute_strength"]
    assert 0 <= a["simulated_frequency_roi_at_least_minimum_pct"] <= 100
    assert 0 <= a["simulated_frequency_roi_at_least_go_pct"] <= 100
    assert 0 <= a["simulated_frequency_cash_shortfall_pct"] <= 100
    assert a["net_profit_stats"]["p10"] <= a["net_profit_stats"]["p50"] <= a["net_profit_stats"]["p90"]
    assert first["at_model_bid_ceiling"]["bid_price"] == 300_000_000
    assert "probabilitas empiris" in a["interpretation_warning"].lower()


def test_monte_carlo_missing_exit_does_not_invent_probability():
    result = build_probabilistic_underwriting(
        100_000_000, {}, _inputs(), {"cash_available_for_new_project": 100_000_000}, {}, settings=_settings()
    )
    assert result["available"] is False
    assert result["at_auction_limit"]["status"] == "NO_EXIT_VALUE"


def test_spent_reserve_moves_from_buffer_to_cost_without_double_counting_cash_requirement():
    inputs = _inputs()
    no_spend = calculate_project(200_000_000, 500_000_000, inputs)
    spent_inputs = _apply_reserve_utilization(inputs, 100)
    spent = calculate_project(200_000_000, 500_000_000, spent_inputs)
    assert round(no_spend["cash_requirement_including_reserve"]) == round(spent["cash_requirement_including_reserve"])
    assert spent["net_profit"] < no_spend["net_profit"]
    assert spent["general_risk_reserve"] + spent["possession_risk_reserve"] == 0


def test_valuation_ensemble_requires_source_basis_and_does_not_force_income_into_consensus():
    market = {"base_exit": 500_000_000}
    prop = {"land_area": 100, "building_area": 80}
    owner = {
        "land_value_per_sqm": 2_000_000,
        "land_reference_area_sqm": 90,
        "land_size_elasticity_alpha": 0.8,
        "replacement_cost_per_sqm": 3_500_000,
        "building_depreciation_pct": 20,
        "cost_reference_basis": "ZNT dan dua penawaran kontraktor terpisah",
        "monthly_market_rent": 3_000_000,
        "rental_operating_expense_pct": 25,
        "rental_cap_rate_pct": 5,
        "rental_reference_basis": "Tiga data sewa di radius lokal",
    }
    result = build_valuation_ensemble(market, prop, owner)
    assert result["status"] in {"CROSSCHECK_CONVERGENT", "CROSSCHECK_DIVERGENT"}
    assert result["crosscheck_method_count"] == 2
    assert len(result["methods"]) == 3
    cost_method = next(x for x in result["methods"] if x["method_id"] == "COST_RESIDUAL_CROSSCHECK")
    assert cost_method["land_size_elasticity_alpha"] == 0.8
    assert cost_method["land_component"] == round(2_000_000 * 90 * ((100 / 90) ** 0.8))
    income = next(x for x in result["methods"] if x["method_id"] == "INCOME_CAPITALIZATION_CROSSCHECK")
    assert income["included_in_crosscheck"] is False
    assert income["estimated_noi"] == 27_000_000
    assert income["value"] == 540_000_000



def test_owner_exit_estimate_is_not_mislabelled_or_counted_as_independent_comparable():
    result = build_valuation_ensemble(
        {"base_exit": 450_000_000, "exit_value_source": "owner_estimate"},
        {"land_area": 100, "building_area": 80},
        {"basis": "Agen lokal dan pengalaman transaksi Owner", "land_value_per_sqm": 2_000_000,
         "land_reference_area_sqm": 90, "land_size_elasticity_alpha": 0.8,
         "replacement_cost_per_sqm": 3_000_000, "building_depreciation_pct": 20,
         "cost_reference_basis": "ZNT dan quotation kontraktor"},
    )
    owner_method = next(x for x in result["methods"] if x["method_id"] == "OWNER_EXIT_ESTIMATE")
    assert owner_method["included_in_crosscheck"] is False
    assert owner_method["source_note"] == "Agen lokal dan pengalaman transaksi Owner"
    assert result["crosscheck_method_count"] == 1
    assert result["status"] == "SINGLE_METHOD_ONLY"

def test_cost_or_rental_method_not_used_without_source_basis():
    result = build_valuation_ensemble(
        {"base_exit": 400_000_000}, {"land_area": 90, "building_area": 60},
        {"land_value_per_sqm": 2_000_000, "land_reference_area_sqm": 90, "replacement_cost_per_sqm": 3_000_000,
         "monthly_market_rent": 2_000_000, "rental_operating_expense_pct": 25, "rental_cap_rate_pct": 5},
    )
    assert result["crosscheck_method_count"] == 1
    assert result["status"] == "SINGLE_METHOD_ONLY"


def test_potential_duplicate_detection_flags_but_does_not_remove_rows():
    comps = [
        {"name": "Rumah TAS 3 Blok A5 No 4", "address": "Perum TAS 3 Blok A5 No 4", "price": 450_000_000, "land_area": 90, "building_area": 60},
        {"name": "Rumah TAS 3 A5-4", "address": "Perum TAS 3 Blok A5 No 4", "price": 455_000_000, "land_area": 90, "building_area": 60},
    ]
    flags = detect_potential_duplicate_comparables(comps)
    assert len(flags) == 1
    assert flags[0]["review_required"] is True
    assert len(comps) == 2


def test_underwriting_includes_probabilistic_and_valuation_diagnostics():
    data = {
        "property": {"auction_limit": 150_000_000, "bid_increment": 1_000_000, "land_area": 90, "building_area": 60},
        "survey": {"physical_condition": "Siap Huni", "possession_months": 1, "interior_inspected": True},
        "legal": {"identity_verified": True},
        "costs": {"renovation_cost": 20_000_000, "renovation_months": 1, "selling_months": 3, "monthly_holding_cost": 1_000_000, "cost_estimates_reviewed": True},
        "comparables": [], "risk_register": [], "risk_reviewed": True,
        "owner_valuation": {"arv_estimate": 400_000_000, "basis": "Agen lokal dan transaksi sekitar"},
        "scenario_settings": {"probabilistic": _settings()},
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
    assert "probabilistic_analysis" in result
    assert result["probabilistic_analysis"]["at_auction_limit"]["status"] == "SIMULATED_NOT_CALIBRATED"
    assert "valuation_ensemble" in result


def test_memo_contains_probabilistic_disclaimer_and_valuation_crosscheck():
    inputs = _inputs()
    mc = build_probabilistic_underwriting(200_000_000, _market(), inputs,
                                         {"cash_available_for_new_project": 200_000_000}, {}, settings=_settings())
    snapshot = {
        "property_id": "P-MC", "analyzed_at": "2026-12-01T00:00:00+00:00",
        "property": {"name": "Rumah Simulasi", "lot_code": "LOT-MC", "address": "Sidoarjo", "auction_limit": 200_000_000, "land_area": 100, "building_area": 80},
        "decision": {"status": "CONDITIONAL GO", "investment_status": "CONDITIONAL GO", "bid_readiness": "NOT READY", "summary": "Simulasi uji", "blockers": [], "warnings": []},
        "market": {**_market(), "valid_count": 3, "confidence": 50, "valid": [], "potential_duplicates": []},
        "at_limit": calculate_project(200_000_000, 450_000_000, inputs),
        "bidding": {}, "calculation_inputs": inputs, "financial_stress_test": {},
        "probabilistic_analysis": mc,
        "valuation_ensemble": build_valuation_ensemble(_market(), {"land_area": 100, "building_area": 80}, {
            "land_value_per_sqm": 2_000_000, "land_reference_area_sqm": 90, "land_size_elasticity_alpha": 0.8, "replacement_cost_per_sqm": 3_500_000,
            "building_depreciation_pct": 20, "cost_reference_basis": "ZNT dan quotation kontraktor"}),
        "feasibility_scenarios": [], "costs": {"renovation_items": []}, "risk_register": [],
    }
    markdown = build_analysis_markdown(snapshot)
    assert "Simulasi Probabilistik Monte Carlo" in markdown
    assert "bukan probabilitas empiris/terkalibrasi" in markdown
    assert "Faktor sensitivitas ROI dalam simulasi" in markdown
    assert "Triangulasi Valuasi Multi-Metode" in markdown
    docx = Document(BytesIO(build_analysis_docx(snapshot)))
    content = "\n".join(p.text for p in docx.paragraphs) + "\n" + "\n".join(
        cell.text for table in docx.tables for row in table.rows for cell in row.cells
    )
    assert "Simulasi Probabilistik Monte Carlo" in content
    assert "Faktor sensitivitas ROI dalam simulasi" in content
    assert "Triangulasi Valuasi Multi-Metode" in content
    pdf = build_analysis_pdf(snapshot)
    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 5000
