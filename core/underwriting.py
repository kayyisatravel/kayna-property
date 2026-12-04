from __future__ import annotations
from typing import Any
from .market_engine import assess_comparables
from .calculator import calculate_project
from .maximum_bid import build_bid_tiers, calculate_rule_of_thumb_mao
from .decision_engine import evaluate_decision
from .liquidity import evaluate_funding
from .risk_engine import summarize_risks
from .feasibility import build_feasibility_scenarios
from .stress_test import build_financial_stress_test
from .probabilistic_engine import build_probabilistic_underwriting
from .valuation_ensemble import build_valuation_ensemble
from .buyer_exit_engine import build_as_is_calculation_inputs, build_buyer_aware_exit_analysis
from .comparable_quality import detect_potential_duplicate_comparables
from .location_intelligence import extract_owner_location_intelligence, apply_owner_risk_exit_adjustment
from .renovation_engine import rab_item_is_in_scope
from .utils import to_float


def _subject_condition_bucket(physical_condition: Any, property_type: Any = "") -> str | None:
    """Map survey wording to the comparable-engine's controlled condition buckets."""
    text = str(physical_condition or "").strip().lower()
    property_kind = str(property_type or "").strip().lower()
    if "tanah kosong" in property_kind or "hitung tanah" in text:
        return "Hitung Tanah"
    if "siap huni" in text or "kosmetik" in text:
        # Cosmetic-only work is grouped with ready-to-move stock for market
        # matching; medium/heavy/light renovation remains in the renovation bucket.
        return "Siap Huni"
    if any(token in text for token in ("renovasi", "butuh perbaikan", "perlu perbaikan")):
        return "Butuh Renovasi"
    return None


def _market_estimate_summary(result: dict[str, Any], condition_bucket: str | None, owner_value: float | None = None) -> dict[str, Any]:
    count = int(to_float(result.get("valuation_comparable_count")))
    confidence = to_float(result.get("confidence"))
    sample_value = result.get("base_exit")
    sample_conservative = result.get("conservative_exit")
    has_owner_value = owner_value is not None and to_float(owner_value) > 0
    indicative_value = sample_value if sample_value is not None else (to_float(owner_value) if has_owner_value else None)
    indicative_conservative = sample_conservative if sample_conservative is not None else (to_float(owner_value) * 0.95 if has_owner_value else None)
    validated = count >= 3 and confidence >= 45 and not has_owner_value
    return {
        "condition_bucket": condition_bucket,
        "value": indicative_value if validated else None,
        "indicative_value": indicative_value,
        "conservative_value": indicative_conservative if validated else None,
        "indicative_conservative_value": indicative_conservative,
        "optimistic_value": result.get("optimistic_exit") if sample_value is not None else (to_float(owner_value) * 1.05 if has_owner_value else None),
        "market_range_low": result.get("market_range_low"),
        "market_range_high": result.get("market_range_high"),
        "comparable_count": count,
        "go_grade_count": int(to_float(result.get("go_grade_count"))),
        "confidence": confidence,
        "status": "VALIDATED" if validated else "OWNER_INPUT" if has_owner_value and count == 0 else "PROVISIONAL" if count > 0 or has_owner_value else "NO_DATA",
        "valuation_mode": result.get("valuation_mode"),
        "source": "Owner estimate" if has_owner_value and count == 0 else "Condition-matched comparables",
        "sample_is_sufficient_for_conditional": count >= 3 and confidence >= 45,
    }


def run_underwriting(data: dict[str, Any], liquidity: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    prop = data.get("property", {}); survey = data.get("survey", {}); legal = data.get("legal", {}); costs = data.get("costs", {})
    comparables = list(data.get("comparables", []) or [])
    current_condition = _subject_condition_bucket(survey.get("physical_condition"), prop.get("property_type"))
    is_land_only = current_condition == "Hitung Tanah" or str(prop.get("property_type") or "").strip().lower() == "tanah kosong"
    exit_condition = "Hitung Tanah" if is_land_only else "Siap Huni"

    # Repair underwriting requires a priced, quantified, Owner-approved scope.
    # A zero/blank rate is incomplete (not zero cost), and a BoQ containing only
    # unconfirmed conditional rows cannot support a REPAIR MAO.
    renovation_rows = [r for r in (costs.get("renovation_items") or []) if isinstance(r, dict) and str(r.get("work_item") or "").strip()]
    in_scope_renovation_rows = [r for r in renovation_rows if rab_item_is_in_scope(r)]
    in_scope_rab_unpriced = [
        str(r.get("work_item") or r.get("item_code") or "Pekerjaan dalam anggaran")
        for r in in_scope_renovation_rows
        if to_float(r.get("quantity")) <= 0 or to_float(r.get("unit_cost")) <= 0
    ]
    pending_scope_rows = [
        r for r in renovation_rows
        if str(r.get("priority") or "").strip().lower() in {"bersyarat", "conditional", "belum dikonfirmasi"}
    ]
    no_approved_scope = bool(renovation_rows) and not in_scope_renovation_rows
    missing_required_scope = not renovation_rows and current_condition == "Butuh Renovasi" and not is_land_only
    summary_rab_incomplete = costs.get("renovation_rab_complete") is False and bool(renovation_rows)
    repair_costs_incomplete = bool(
        in_scope_rab_unpriced or no_approved_scope or missing_required_scope or summary_rab_incomplete
    )
    repair_cost_gate_reason = ""
    if in_scope_rab_unpriced:
        has_unpriced_mandatory = any(
            str(row.get("priority") or "").strip().lower() == "wajib"
            and (to_float(row.get("quantity")) <= 0 or to_float(row.get("unit_cost")) <= 0)
            for row in in_scope_renovation_rows
        )
        label = "RAB wajib belum lengkap" if has_unpriced_mandatory else "RAB belum lengkap"
        repair_cost_gate_reason = label + "; volume dan harga satuan semua item dalam lingkup wajib memiliki nilai positif: " + "; ".join(in_scope_rab_unpriced[:6])
    elif no_approved_scope:
        repair_cost_gate_reason = "Belum ada scope renovasi yang disetujui masuk baseline; seluruh baris BoQ masih bersyarat atau dikecualikan."
    elif summary_rab_incomplete:
        repair_cost_gate_reason = "Ringkasan BoQ menyatakan RAB belum lengkap; subtotal parsial tidak boleh dipakai untuk MAO REPAIR."
    elif missing_required_scope:
        repair_cost_gate_reason = "Kondisi objek memerlukan renovasi, tetapi belum ada BoQ/RAB yang disusun."
    market_kwargs = (
        to_float(rules.get("negotiation_discount_pct", 10)),
        to_float(rules.get("quick_sale_discount_pct", 5)),
        to_float(rules.get("njop_market_weight_pct", 10)),
    )

    # The financial exit model is based on comparable properties in the intended
    # post-renovation condition (normally Siap Huni). Current/as-is value is
    # calculated separately from comparables matching the surveyed condition.
    exit_comparables = [
        row for row in comparables
        if str(row.get("condition") or "").strip().lower() == exit_condition.lower()
    ]
    market_subject_exit = {
        **prop,
        "access": survey.get("access"),
        "physical_condition": "Hitung tanah" if is_land_only else "Siap huni",
    }
    market_condition_matched = assess_comparables(exit_comparables, market_subject_exit, *market_kwargs)
    mixed_pool_diagnostic = assess_comparables(comparables, market_subject_exit, *market_kwargs) if comparables else None
    owner_valuation = data.get("owner_valuation", {}) or {}
    owner_arv = to_float(owner_valuation.get("arv_estimate")) or None
    owner_fmv = to_float(owner_valuation.get("fmv_as_is_estimate")) or None
    # Never silently mix unlike condition buckets into the post-renovation exit.
    # A small matched sample remains visible as provisional; if none exists, an
    # explicit Owner estimate may be used and is clearly labelled as such.
    if int(to_float(market_condition_matched.get("valuation_comparable_count"))) > 0:
        market = dict(market_condition_matched)
        exit_value_source = "condition_matched_comparables"
    elif owner_arv:
        market = dict(market_condition_matched)
        market.update({
            "base_exit": round(owner_arv),
            "conservative_exit": round(owner_arv * (1 - to_float(rules.get("quick_sale_discount_pct", 5)) / 100)),
            "optimistic_exit": round(owner_arv * 1.05),
            "market_range_low": round(owner_arv * 0.80),
            "market_range_high": round(owner_arv * 1.10),
            "confidence": min(35.0, to_float(market_condition_matched.get("confidence"))),
            "estimate_label": "Estimasi ARV dari Owner — belum diverifikasi pembanding",
        })
        exit_value_source = "owner_estimate"
    else:
        market = dict(market_condition_matched)
        exit_value_source = "unavailable"
    if mixed_pool_diagnostic:
        market["mixed_pool_diagnostic"] = {
            "base_exit": mixed_pool_diagnostic.get("base_exit"),
            "conservative_exit": mixed_pool_diagnostic.get("conservative_exit"),
            "valid_count": mixed_pool_diagnostic.get("valuation_comparable_count"),
            "confidence": mixed_pool_diagnostic.get("confidence"),
            "note": "Diagnostik gabungan seluruh bucket saja; tidak digunakan sebagai ARV/MAO karena kondisi exit tidak seragam.",
        }

    as_is_comparables = [
        row for row in comparables
        if current_condition and str(row.get("condition") or "").strip().lower() == current_condition.lower()
    ]
    if current_condition == exit_condition:
        # Use the explicit condition-matched assessment, not `market`, which
        # may be a mixed-condition fallback used only for partial diagnostics.
        market_as_is = market_condition_matched
    elif current_condition:
        market_subject_as_is = {
            **prop,
            "access": survey.get("access"),
            "physical_condition": current_condition,
        }
        market_as_is = assess_comparables(as_is_comparables, market_subject_as_is, *market_kwargs)
    else:
        market_as_is = {
            "base_exit": None, "conservative_exit": None,
            "valuation_comparable_count": 0, "go_grade_count": 0,
            "confidence": 0, "status": "INSUFFICIENT_DATA",
            "valuation_mode": None,
        }

    market["comparable_pool_count"] = len(comparables)
    market["potential_duplicates"] = detect_potential_duplicate_comparables(comparables)
    market["arv_condition_bucket"] = exit_condition
    market["arv_condition_comparable_count"] = int(to_float(market_condition_matched.get("valuation_comparable_count")))
    market["arv_condition_confidence"] = to_float(market_condition_matched.get("confidence"))
    market["arv_after_repair"] = (
        None if is_land_only else _market_estimate_summary(
            market_condition_matched, exit_condition,
            owner_arv if int(to_float(market_condition_matched.get("valuation_comparable_count"))) == 0 else None,
        )
    )
    market["land_exit_value"] = (
        _market_estimate_summary(
            market_condition_matched, exit_condition,
            owner_arv if int(to_float(market_condition_matched.get("valuation_comparable_count"))) == 0 else None,
        ) if is_land_only else None
    )
    market["fmv_as_is"] = _market_estimate_summary(
        market_as_is, current_condition,
        owner_fmv if int(to_float(market_as_is.get("valuation_comparable_count"))) == 0 else None,
    )
    market["as_is_market_detail"] = {
        "base_exit": market_as_is.get("base_exit"),
        "conservative_exit": market_as_is.get("conservative_exit"),
        "optimistic_exit": market_as_is.get("optimistic_exit"),
        "market_range_low": market_as_is.get("market_range_low"),
        "market_range_high": market_as_is.get("market_range_high"),
        "valuation_comparable_count": market_as_is.get("valuation_comparable_count", 0),
        "confidence": market_as_is.get("confidence", 0),
    }
    market["exit_value_source"] = exit_value_source
    market["owner_arv_estimate"] = owner_arv
    market["valuation_is_provisional"] = (
        int(to_float(market_condition_matched.get("valuation_comparable_count"))) < 3
        or to_float(market_condition_matched.get("confidence")) < 45
        or exit_value_source == "owner_estimate"
    )
    market["limit_to_fmv_as_is_pct"] = None
    fmv_summary = market.get("fmv_as_is") or {}
    fmv_as_is_value = to_float(fmv_summary.get("value") or fmv_summary.get("indicative_value"))
    auction_limit = to_float(prop.get("auction_limit"))
    if fmv_as_is_value > 0 and auction_limit > 0:
        market["limit_to_fmv_as_is_pct"] = round(auction_limit / fmv_as_is_value * 100, 1)
    # Final GO-grade status is based only on condition-matched exit comparables.
    matched_go_grade = int(to_float(market_condition_matched.get("go_grade_count")))
    matched_confidence = to_float(market_condition_matched.get("confidence"))
    market["go_grade_count"] = matched_go_grade
    market["confidence"] = matched_confidence
    market["confidence_band"] = "Baik" if matched_confidence >= 70 else "Cukup" if matched_confidence >= 55 else "Rendah"
    market["status"] = (
        "READY"
        if market["arv_condition_comparable_count"] >= 5 and matched_go_grade >= 5 and matched_confidence >= 55
        else "PRELIMINARY"
    )
    condition_note = (
        f"ARV exit memakai {len(exit_comparables)} listing dengan kondisi '{exit_condition}'. "
        f"FMV as-is memakai {len(as_is_comparables)} listing dengan kondisi '{current_condition or 'belum terklasifikasi'}'."
    )
    market.setdefault("quality_notes", []).append(condition_note)
    if len(exit_comparables) != len(comparables):
        market["quality_notes"].append(
            f"{len(comparables) - len(exit_comparables)} listing di luar bucket kondisi exit tidak dicampurkan ke ARV setelah renovasi."
        )
    risk_summary = summarize_risks(data.get("risk_register", []))
    location_intelligence = extract_owner_location_intelligence(
        survey.get("location_context", ""), data.get("risk_register", [])
    )
    # Risk discount is applied only when the Owner entered an explicit percentage
    # and a written basis on an active Risk Register item. Free text never creates
    # an automatic property-price haircut.
    market = apply_owner_risk_exit_adjustment(
        market, risk_summary.get("exit_price_discount_pct", 0.0)
    )
    # For the same property, an indicated post-repair value below AS-IS value is
    # a valuation-basis conflict, not a valid REPAIR return assumption.
    fmv_as_is_value = to_float((market.get("fmv_as_is") or {}).get("indicative_value") or (market.get("fmv_as_is") or {}).get("value"))
    arv_after_repair_value = to_float((market.get("arv_after_repair") or {}).get("indicative_value") or (market.get("arv_after_repair") or {}).get("value"))
    exit_value_hierarchy_inconsistent = bool(fmv_as_is_value > 0 and arv_after_repair_value > 0 and arv_after_repair_value + 1 < fmv_as_is_value)
    if exit_value_hierarchy_inconsistent:
        repair_costs_incomplete = True
        hierarchy_reason = (
            f"Konflik valuasi: ARV setelah perbaikan Rp{arv_after_repair_value:,.0f} lebih rendah daripada "
            f"FMV AS-IS Rp{fmv_as_is_value:,.0f}. Rekonsiliasi pool pembanding dan kondisi exit sebelum menghitung MAO REPAIR."
        )
        repair_cost_gate_reason = "; ".join(x for x in (repair_cost_gate_reason, hierarchy_reason) if x)
        market.setdefault("quality_notes", []).append(hierarchy_reason)
    # Recompute price-to-FMV after the explicit risk adjustment so the market
    # diagnostic agrees with the valuation actually used by the bid analysis.
    adjusted_fmv_summary = market.get("fmv_as_is") or {}
    adjusted_fmv_value = to_float(adjusted_fmv_summary.get("value") or adjusted_fmv_summary.get("indicative_value"))
    auction_limit_for_fmv = to_float(prop.get("auction_limit"))
    market["limit_to_fmv_as_is_pct"] = (
        round(auction_limit_for_fmv / adjusted_fmv_value * 100, 1)
        if adjusted_fmv_value > 0 and auction_limit_for_fmv > 0 else None
    )
    survey_for_calculation = {
        **survey,
        "general_risk_reserve": risk_summary["total_cash_reserve"],
        "risk_register_holding_delay_months": risk_summary.get("holding_delay_months", 0.0),
    }
    calculation_inputs = {
        "property": prop, "survey": survey_for_calculation, "legal": legal,
        "costs": costs, "rules": rules, "finance": liquidity,
        "location_intelligence": location_intelligence,
    }
    limit = to_float(prop.get("auction_limit")); increment = to_float(prop.get("bid_increment")) or None
    cash_available = to_float(liquidity.get("cash_available_for_new_project"))
    conservative_exit = market.get("conservative_exit")
    base_exit = market.get("base_exit")
    # Keep acquisition/cash needs visible, but suppress profit/ROI when the
    # repair scope is incomplete. Otherwise a partial RAB would inflate MAO.
    underwriting_exit = None if repair_costs_incomplete else conservative_exit
    underwriting_base_exit = None if repair_costs_incomplete else base_exit
    at_limit = calculate_project(limit, underwriting_exit, calculation_inputs) if limit > 0 else {}
    tiers = build_bid_tiers(
        limit, increment, to_float(underwriting_exit), to_float(underwriting_base_exit),
        calculation_inputs, None,
        to_float(rules.get("minimum_roi_pct", 20)),
        to_float(rules.get("mid_roi_pct", 30)),
        to_float(prop.get("risk_adjusted_ceiling")) or None,
        to_float(rules.get("bid_simulation_step", 1_000)),
        optimistic_exit=market.get("optimistic_exit"),
        minimum_net_profit=to_float(rules.get("minimum_net_profit", 50_000_000)),
        maximum_holding_days=to_float(rules.get("maximum_holding_days", 180)),
        conditional_maximum_holding_days=to_float(rules.get("conditional_maximum_holding_days", 365)),
        go_minimum_roi_pct=to_float(rules.get("go_minimum_roi_pct", 25)),
    )
    funding = evaluate_funding(to_float(at_limit.get("cash_requirement_including_reserve")), to_float(prop.get("deposit_amount")), liquidity)
    market_exit_valid = (not repair_costs_incomplete) and bool(conservative_exit and to_float(conservative_exit) > 0) and (
        int(to_float(market.get("arv_condition_comparable_count"))) >= 1 or exit_value_source == "owner_estimate"
    )
    market_exit_strong = (not repair_costs_incomplete) and (
        int(to_float(market.get("arv_condition_comparable_count"))) >= 3
        and to_float(market.get("arv_condition_confidence")) >= 45
    )
    # Do not classify an opportunity as structurally uneconomic from a
    # mixed-condition/low-sample proxy. Zero-bid economics are a hard stop only
    # when the exit valuation itself has adequate condition-matched evidence.
    no_bid_case = calculate_project(0.0, conservative_exit, calculation_inputs) if conservative_exit and market_exit_strong else {}
    # Pass the exact rules snapshot into the decision engine. Previously these
    # thresholds silently fell back to defaults because `rules` was omitted.
    decision_inputs = {
        **data,
        "rules": rules,
        "risk_summary": risk_summary,
        "location_intelligence": location_intelligence,
        "finance": {**liquidity, "cash_confirmed": bool(liquidity.get("cash_confirmed"))},
    }
    decision = evaluate_decision(decision_inputs, market, tiers, at_limit, no_bid_case=no_bid_case)
    if repair_costs_incomplete and repair_cost_gate_reason:
        decision.setdefault("conditions", []).append(repair_cost_gate_reason)
        decision.setdefault("warnings", []).append("Harga pasar dapat dilihat sebagai indikasi, tetapi profit, ROI dan ceiling REPAIR tidak dihitung sampai RAB lengkap.")
        readiness = decision.setdefault("bid_readiness_issues", [])
        readiness.append({"category": "COST", "message": repair_cost_gate_reason})
        decision["bid_readiness"] = "NOT READY — COST"
        decision["bid_readiness_ready"] = False
        if decision.get("status") != "DO NOT BID":
            decision["status"] = decision["investment_status"] = "HOLD"
            decision["summary"] = "Biaya renovasi belum dapat dipertanggungjawabkan; keputusan perlu ditahan sampai RAB lengkap dan diverifikasi."
    arv_summary = market.get("arv_after_repair") or {}
    if is_land_only:
        # Land-only exits use the condition-matched land valuation, not a house ARV.
        quick_sale_value_for_mao = conservative_exit if market_exit_valid else None
    else:
        quick_sale_value_for_mao = arv_summary.get("indicative_conservative_value") if not repair_costs_incomplete else None
    mao_rule_of_thumb = calculate_rule_of_thumb_mao(
        to_float(quick_sale_value_for_mao), calculation_inputs,
        to_float(rules.get("mao_rule_of_thumb_pct", 70.0)),
    )
    # Keep calculated ceilings visible for screening, but explicitly mark them
    # provisional whenever core evidence/costs have not been reviewed. A partial
    # RAB can understate capital and overstate ROI even though the decision gate
    # correctly prevents a final GO.
    provisional_reasons: list[str] = []
    if market.get("status") != "READY":
        provisional_reasons.append("data pasar belum memenuhi standar GO-grade")
    elif to_float(market.get("confidence")) < 70:
        provisional_reasons.append("confidence pasar masih di bawah rekomendasi kualitas 70/100")
    if not bool(costs.get("cost_estimates_reviewed", False)):
        provisional_reasons.append("estimasi biaya belum dikonfirmasi pengguna")
    required_rab_unpriced = [
        str(r.get("work_item") or r.get("item_code") or "Pekerjaan wajib")
        for r in in_scope_renovation_rows
        if str(r.get("priority") or "").strip().lower() == "wajib"
        and (to_float(r.get("quantity")) <= 0 or to_float(r.get("unit_cost")) <= 0)
    ]
    if repair_costs_incomplete:
        provisional_reasons.append(repair_cost_gate_reason or "RAB renovasi belum lengkap; MAO REPAIR dinonaktifkan sampai biaya diverifikasi.")
    if not bool(data.get("risk_reviewed", False)):
        provisional_reasons.append("risk register belum ditinjau pengguna")
    if not bool(legal.get("identity_verified", False)):
        provisional_reasons.append("identitas objek/legalitas belum diverifikasi")
    if not bool(legal.get("tax_rules_verified", False)):
        provisional_reasons.append("tarif pajak/biaya transaksi belum diverifikasi")
    if not tiers.get("increment_confirmed"):
        provisional_reasons.append("kelipatan bid resmi belum dikonfirmasi")
    tiers["provisional"] = bool(provisional_reasons)
    tiers["provisional_reasons"] = provisional_reasons
    tiers["required_rab_unpriced"] = required_rab_unpriced
    tiers["in_scope_rab_unpriced"] = in_scope_rab_unpriced
    tiers["repair_costs_incomplete"] = repair_costs_incomplete
    tiers["repair_cost_gate_reason"] = repair_cost_gate_reason
    tiers["exit_value_hierarchy_inconsistent"] = exit_value_hierarchy_inconsistent
    # Suitability index is a transparent screening index, not probability of profit.
    roi = to_float(at_limit.get("roi_pct"), -100)
    financial_score = max(0, min(100, (roi / max(1, to_float(rules.get("minimum_roi_pct", 25)) * 1.5)) * 100))
    market_score = to_float(market.get("confidence"))
    legal_score = 100 if legal.get("identity_verified") and not legal.get("dispute_detected") else 25
    survey_score = 100 if survey.get("survey_status") and survey.get("survey_status") != "Belum Survei" else 10
    funding_score = 100 if funding.get("full_project_funded") else max(0, min(100, cash_available / max(1, to_float(at_limit.get("capital_before_sale"))) * 100))
    risk_score_pct = max(0.0, 100.0 - 4.0 * to_float(risk_summary.get("maximum_severity")))
    index = round(0.25 * financial_score + 0.15 * market_score + 0.15 * legal_score + 0.10 * survey_score + 0.20 * funding_score + 0.15 * risk_score_pct, 1)
    mao_full_cost = tiers.get("max_bid") if market_exit_valid else None
    if mao_full_cost is None and market_exit_valid:
        mao_full_cost = tiers.get("max_simulated_ceiling") or tiers.get("max_economic_ceiling")
    mao_go_full_cost = tiers.get("go_bid") if market_exit_valid else None
    if mao_go_full_cost is None and market_exit_valid:
        mao_go_full_cost = tiers.get("go_simulated_ceiling") or tiers.get("go_economic_ceiling")
    mao_target_roi_bid = tiers.get("mid_bid") if market_exit_valid else None
    if mao_target_roi_bid is None and market_exit_valid:
        mao_target_roi_bid = tiers.get("mid_simulated_ceiling") or tiers.get("mid_economic_ceiling")
    decision["mao_full_cost"] = mao_full_cost
    decision["mao_go_full_cost"] = mao_go_full_cost
    decision["mao_rule_of_thumb"] = mao_rule_of_thumb.get("mao")
    scenario_settings = data.get("scenario_settings", {}) or {}
    feasibility_scenarios = build_feasibility_scenarios(
        limit, None if repair_costs_incomplete else conservative_exit,
        None if repair_costs_incomplete else base_exit, calculation_inputs,
        stress_holding_months=to_float(scenario_settings.get("stress_holding_months", 12), 12),
        stress_sale_discount_pct=to_float(scenario_settings.get("stress_sale_discount_pct", 10), 10),
        stress_extra_cost=to_float(scenario_settings.get("stress_extra_cost", 0)),
    )
    financial_stress_test = ( {"available": False, "status": "RAB_INCOMPLETE", "reason": repair_cost_gate_reason, "scenarios": []}
        if repair_costs_incomplete else build_financial_stress_test(
        limit, conservative_exit, base_exit, calculation_inputs,
        minimum_roi_pct=to_float(rules.get("minimum_roi_pct", 15), 15),
        go_roi_pct=to_float(rules.get("go_minimum_roi_pct", 25), 25),
        stress_holding_months=to_float(scenario_settings.get("stress_holding_months", 12), 12),
        stress_sale_discount_pct=to_float(scenario_settings.get("stress_sale_discount_pct", 10), 10),
        stress_renovation_overrun_pct=to_float(scenario_settings.get("stress_renovation_overrun_pct", 50), 50),
        stress_extra_cost=to_float(scenario_settings.get("stress_extra_cost", 0)),
        extreme_holding_months=to_float(scenario_settings.get("extreme_holding_months", 18), 18),
        extreme_sale_discount_pct=to_float(scenario_settings.get("extreme_sale_discount_pct", 20), 20),
    ))
    buyer_exit_analysis = build_buyer_aware_exit_analysis(market, calculation_inputs)
    probabilistic_analysis = ({"available": False, "status": "RAB_INCOMPLETE", "reason": repair_cost_gate_reason}
        if repair_costs_incomplete else build_probabilistic_underwriting(
        limit, market, calculation_inputs, liquidity, tiers,
        settings=scenario_settings.get("probabilistic", {}) or {},
        minimum_roi_pct=to_float(rules.get("conditional_minimum_roi_pct", 15), 15),
        go_roi_pct=to_float(rules.get("go_minimum_roi_pct", 25), 25),
    )) if limit > 0 else {"available": False, "status": "NO_BID_PRICE", "reason": "Nilai limit belum tersedia."}
    # V1.0.28: give AS-IS its own bid reference, BEP and conditional Monte Carlo.
    # AFTER-REPAIR reuses the established primary underwriting outputs.
    if buyer_exit_analysis.get("after_repair") and not repair_costs_incomplete:
        buyer_exit_analysis["after_repair"]["bid_reference"] = {
            "max_bid_roi_floor": tiers.get("max_bid"),
            "go_bid_roi_floor": tiers.get("go_bid"),
            "target_roi_bid": tiers.get("mid_bid"),
            "walk_away_from": tiers.get("walk_away_from"),
        }
        buyer_exit_analysis["after_repair"]["financial_stress_test"] = financial_stress_test
        buyer_exit_analysis["after_repair"]["monte_carlo_at_auction_limit"] = (probabilistic_analysis.get("at_auction_limit") or {})
    if buyer_exit_analysis.get("as_is", {}).get("available") and limit > 0:
        as_is_inputs = build_as_is_calculation_inputs(calculation_inputs)
        as_is_summary = market.get("fmv_as_is") or {}
        as_is_base = to_float(as_is_summary.get("indicative_value")) or None
        as_is_fast = to_float(as_is_summary.get("indicative_conservative_value")) or None
        as_is_optimistic = to_float(as_is_summary.get("optimistic_value")) or None
        as_is_market_for_mc = {
            "base_exit": as_is_base,
            "conservative_exit": as_is_fast,
            "optimistic_exit": as_is_optimistic,
            "market_range_low": to_float(as_is_summary.get("market_range_low")) or as_is_fast,
            "market_range_high": to_float(as_is_summary.get("market_range_high")) or as_is_optimistic,
            "confidence": to_float(as_is_summary.get("confidence")),
        }
        buyer_exit_analysis["as_is"]["financial_stress_test"] = build_financial_stress_test(
            limit, as_is_fast, as_is_base, as_is_inputs,
            minimum_roi_pct=to_float(rules.get("minimum_roi_pct", 15), 15),
            go_roi_pct=to_float(rules.get("go_minimum_roi_pct", 25), 25),
            stress_holding_months=to_float(scenario_settings.get("stress_holding_months", 12), 12),
            stress_sale_discount_pct=to_float(scenario_settings.get("stress_sale_discount_pct", 10), 10),
            stress_renovation_overrun_pct=0,
            stress_extra_cost=to_float(scenario_settings.get("stress_extra_cost", 0)),
            extreme_holding_months=to_float(scenario_settings.get("extreme_holding_months", 18), 18),
            extreme_sale_discount_pct=to_float(scenario_settings.get("extreme_sale_discount_pct", 20), 20),
        )
        as_is_tiers = build_bid_tiers(
            limit, increment, to_float(as_is_fast), to_float(as_is_base),
            as_is_inputs, None,
            to_float(rules.get("minimum_roi_pct", 15)),
            to_float(rules.get("mid_roi_pct", 30)),
            to_float(prop.get("risk_adjusted_ceiling")) or None,
            to_float(rules.get("bid_simulation_step", 1_000)),
            optimistic_exit=as_is_optimistic,
            minimum_net_profit=to_float(rules.get("minimum_net_profit", 50_000_000)),
            maximum_holding_days=to_float(rules.get("maximum_holding_days", 180)),
            conditional_maximum_holding_days=to_float(rules.get("conditional_maximum_holding_days", 365)),
            go_minimum_roi_pct=to_float(rules.get("go_minimum_roi_pct", 25)),
        )
        buyer_exit_analysis["as_is"]["bid_reference"] = {
            "max_bid_roi_floor": as_is_tiers.get("max_bid"),
            "go_bid_roi_floor": as_is_tiers.get("go_bid"),
            "target_roi_bid": as_is_tiers.get("mid_bid"),
            "walk_away_from": as_is_tiers.get("walk_away_from"),
        }
        buyer_exit_analysis["as_is"]["monte_carlo_at_auction_limit"] = build_probabilistic_underwriting(
            limit, as_is_market_for_mc, as_is_inputs, liquidity, {},
            settings=scenario_settings.get("probabilistic", {}) or {},
            minimum_roi_pct=to_float(rules.get("conditional_minimum_roi_pct", 15), 15),
            go_roi_pct=to_float(rules.get("go_minimum_roi_pct", 25), 25),
        ).get("at_auction_limit", {})
    valuation_ensemble = build_valuation_ensemble(market, prop, owner_valuation)
    return {
        "market": market,
        "at_limit": at_limit,
        "bidding": tiers,
        "funding": funding,
        "risk_summary": risk_summary,
        "risk_register": risk_summary["items"],
        "location_intelligence": location_intelligence,
        "decision": decision,
        "eligibility_index_pct": index,
        "calculation_inputs": calculation_inputs,
        "feasibility_scenarios": feasibility_scenarios,
        "financial_stress_test": financial_stress_test,
        "probabilistic_analysis": probabilistic_analysis,
        "valuation_ensemble": valuation_ensemble,
        "buyer_exit_analysis": buyer_exit_analysis,
        "mao": {
            "rule_of_thumb": mao_rule_of_thumb,
            "is_provisional": bool(market.get("valuation_is_provisional") or not costs.get("cost_estimates_reviewed", False) or repair_costs_incomplete),
            "repair_costs_incomplete": repair_costs_incomplete,
            "repair_cost_gate_reason": repair_cost_gate_reason,
            "exit_value_hierarchy_inconsistent": exit_value_hierarchy_inconsistent,
            "full_cost": mao_full_cost,
            "go_full_cost": mao_go_full_cost,
            "target_roi_bid": mao_target_roi_bid,
            "full_cost_roi_floor_pct": to_float(rules.get("minimum_roi_pct", 15.0)),
            "go_roi_floor_pct": to_float(rules.get("go_minimum_roi_pct", 25.0)),
            "full_cost_minimum_profit": to_float(rules.get("minimum_net_profit", 50_000_000.0)),
        },
    }
