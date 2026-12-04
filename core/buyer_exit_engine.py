"""Buyer-aware, dual-strategy exit analysis for PFMS.

The engine calculates AS-IS and AFTER-REPAIR scenarios from already-available
condition-matched market indications. It does not invent market prices or
empirical days-on-market. Marketing durations are explicit planning assumptions
anchored to the Owner's existing selling_months input.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from .calculator import calculate_project
from .renovation_engine import rab_item_is_in_scope
from .utils import to_float


def _positive(value: Any) -> float | None:
    number = to_float(value)
    return number if number > 0 else None


def _scenario_prices(summary: dict[str, Any], fallback: dict[str, Any] | None = None) -> tuple[float | None, float | None, float | None]:
    """Return fast/base/upside prices without fabricating a missing valuation."""
    fallback = fallback or {}
    base = _positive(summary.get("indicative_value")) or _positive(summary.get("value")) or _positive(fallback.get("base_exit"))
    fast = (
        _positive(summary.get("indicative_conservative_value"))
        or _positive(summary.get("conservative_value"))
        or _positive(fallback.get("conservative_exit"))
    )
    upside = _positive(summary.get("optimistic_value")) or _positive(fallback.get("optimistic_exit"))
    if base is None:
        return None, None, None
    if fast is None:
        fast = base * 0.95
    if upside is None:
        # A missing optimistic value is not automatically extrapolated. The
        # three-point exit table remains unavailable until a basis exists.
        return fast, base, None
    return min(fast, base), base, max(upside, base)


def _with_sale_months(inputs: dict[str, Any], selling_months: float) -> dict[str, Any]:
    cloned = deepcopy(inputs)
    costs = cloned.setdefault("costs", {})
    costs["selling_months"] = max(0.0, float(selling_months))
    return cloned


def build_as_is_calculation_inputs(calculation_inputs: dict[str, Any]) -> dict[str, Any]:
    """Build an as-is cost case by removing optional refurbishment scope only.

    Possession, legal delay, transaction costs, marketing, holding costs and
    risk reserves remain. This avoids charging the as-is strategy for works it
    does not undertake while retaining real acquisition/execution frictions.
    """
    cloned = deepcopy(calculation_inputs)
    costs = cloned.setdefault("costs", {})
    costs.update({
        "renovation_cost": 0.0,
        "unverified_scope_allowance": 0.0,
        "renovation_contingency_pct": 0.0,
        "hidden_condition_reserve_pct": 0.0,
        "hidden_condition_reserve_amount": 0.0,
        "renovation_months": 0.0,
        "renovation_items": [],
    })
    return cloned


def _make_strategy(
    *,
    strategy_id: str,
    strategy_label: str,
    price_summary: dict[str, Any],
    fallback_market: dict[str, Any] | None,
    base_inputs: dict[str, Any],
    renovation_scope: str,
) -> dict[str, Any]:
    fast_price, base_price, upside_price = _scenario_prices(price_summary, fallback_market)
    if base_price is None:
        return {
            "strategy_id": strategy_id,
            "strategy": strategy_label,
            "available": False,
            "status": "NO_CONDITION_MATCHED_EXIT_VALUE",
            "reason": "Belum ada indikasi harga yang sesuai untuk kondisi exit ini. PFMS tidak membuat harga pengganti.",
            "scenarios": [],
        }

    costs = base_inputs.get("costs", {}) or {}
    survey = base_inputs.get("survey", {}) or {}
    fixed_months = (
        to_float(survey.get("possession_months"))
        + to_float(survey.get("risk_register_holding_delay_months", survey.get("location_risk_delay_months")))
        + to_float(costs.get("legal_delay_months"))
        + to_float(costs.get("renovation_months"))
    )
    base_sale_months = max(0.5, to_float(costs.get("selling_months"), 3.0) or 3.0)
    # Price/time trade-off: fast sale accepts the conservative price; the
    # optimistic price is paired with a longer marketing horizon. These are
    # planning assumptions, not observed local time-to-sale statistics.
    sale_time = {
        "FAST": max(0.5, base_sale_months * 0.70),
        "BASE": base_sale_months,
        "OPTIMISTIC": max(base_sale_months + 2.0, base_sale_months * 1.50),
    }
    price_map = {
        "FAST": fast_price,
        "BASE": base_price,
        "OPTIMISTIC": upside_price,
    }
    labels = {
        "FAST": "Cepat / harga kompetitif",
        "BASE": "Dasar / harga pasar indikatif",
        "OPTIMISTIC": "Optimistis / menunggu buyer khusus",
    }
    scenarios: list[dict[str, Any]] = []
    for key in ("FAST", "BASE", "OPTIMISTIC"):
        price = price_map[key]
        if price is None:
            scenarios.append({
                "scenario_id": key,
                "scenario": labels[key],
                "available": False,
                "reason": "Nilai optimistis tidak tersedia dari sumber valuasi; tidak diekstrapolasi otomatis.",
            })
            continue
        scenario_inputs = _with_sale_months(base_inputs, sale_time[key])
        total_holding_months = fixed_months + sale_time[key]
        result = calculate_project(
            to_float((base_inputs.get("property") or {}).get("auction_limit")),
            price,
            scenario_inputs,
        )
        scenarios.append({
            "scenario_id": key,
            "scenario": labels[key],
            "available": True,
            "exit_price": round(price),
            "marketing_months_assumption": round(sale_time[key], 2),
            "total_holding_months": round(total_holding_months, 2),
            "holding_assumption_label": "Asumsi perencanaan dari selling_months Owner; bukan data DOM empiris.",
            "renovation_budget": round(
                to_float(result.get("renovation_cost"))
                + to_float(result.get("renovation_contingency"))
                + to_float(result.get("hidden_condition_reserve"))
            ),
            "total_capital_before_sale": result.get("capital_before_sale"),
            "cash_requirement_including_reserve": result.get("cash_requirement_including_reserve"),
            "selling_cost": result.get("selling_cost"),
            "net_profit": result.get("net_profit"),
            "roi_pct": result.get("roi_pct"),
            "net_proceeds": result.get("net_proceeds"),
            "buyer_segment_hypothesis": "Belum ditentukan; perlu interpretasi Buyer Intelligence dari konteks lokasi, listing substitusi, dan kondisi fisik.",
            "assumption": f"{renovation_scope}; harga berasal dari indikasi pasar kondisi yang sesuai. Durasi adalah asumsi, bukan forecast empiris.",
        })
    return {
        "strategy_id": strategy_id,
        "strategy": strategy_label,
        "available": any(row.get("available") for row in scenarios),
        "status": "INDICATIVE_PLANNING_SCENARIOS",
        "price_source": price_summary.get("source") or "Condition-matched market/Owner indication",
        "evidence_status": price_summary.get("status") or "PROVISIONAL",
        "provisional": str(price_summary.get("status") or "PROVISIONAL") != "VALIDATED",
        "comparable_count": price_summary.get("comparable_count"),
        "confidence": price_summary.get("confidence"),
        "renovation_scope": renovation_scope,
        "time_to_sell_basis": "Owner selling_months dengan skenario cepat 70% dan optimistis minimal +2 bulan atau 150%; belum dikalibrasi dari histori closing Kayna.",
        "scenarios": scenarios,
    }


def _repair_scope_gate(costs: dict[str, Any], survey: dict[str, Any] | None = None) -> str:
    rows = [r for r in (costs.get("renovation_items") or []) if isinstance(r, dict) and str(r.get("work_item") or "").strip()]
    in_scope = [r for r in rows if rab_item_is_in_scope(r)]
    unpriced = [
        str(r.get("work_item") or r.get("item_code") or "Pekerjaan dalam anggaran")
        for r in in_scope
        if to_float(r.get("quantity")) <= 0 or to_float(r.get("unit_cost")) <= 0
    ]
    conditional = [r for r in rows if str(r.get("priority") or "").strip().lower() in {"bersyarat", "conditional", "belum dikonfirmasi"}]
    if unpriced:
        return "REPAIR ditahan: volume atau harga satuan belum lengkap untuk " + "; ".join(unpriced[:6])
    if conditional and not in_scope:
        return "REPAIR ditahan: semua item BoQ masih bersyarat/belum dikonfirmasi; belum ada baseline scope yang disetujui."
    survey = survey or {}
    if not rows and "renovasi" in str(survey.get("physical_condition") or "").lower():
        return "REPAIR ditahan: kondisi objek menunjukkan kebutuhan renovasi, tetapi belum ada BoQ/RAB."
    if costs.get("renovation_rab_complete") is False and rows:
        return "REPAIR ditahan: ringkasan BoQ menyatakan RAB belum lengkap."
    if rows and not in_scope:
        return "REPAIR ditahan: belum ada baris BoQ yang disetujui sebagai baseline scope."
    return ""


def build_buyer_aware_exit_analysis(
    market: dict[str, Any],
    calculation_inputs: dict[str, Any],
) -> dict[str, Any]:
    """Build six exit cases: three AS-IS and three AFTER-REPAIR.

    The function consumes FMV as-is and ARV after-repair outputs from the
    existing Market Engine. It does not use facilities/AI prose as a numeric
    price multiplier. Gemini interprets buyer/location context separately.
    """
    as_is_summary = market.get("fmv_as_is") or {}
    after_summary = market.get("arv_after_repair") or {}
    as_is_inputs = build_as_is_calculation_inputs(calculation_inputs)
    as_is = _make_strategy(
        strategy_id="AS_IS",
        strategy_label="Jual apa adanya (AS-IS)",
        price_summary=as_is_summary,
        fallback_market=market.get("as_is_market_detail") or {},
        base_inputs=as_is_inputs,
        renovation_scope="Tanpa renovasi; hanya biaya penguasaan, legal, pemasaran, holding dan biaya minimum yang telah diinput.",
    )
    after_repair = _make_strategy(
        strategy_id="AFTER_REPAIR",
        strategy_label="Renovasi sesuai RAB (AFTER REPAIR)",
        price_summary=after_summary,
        fallback_market=market,
        base_inputs=calculation_inputs,
        renovation_scope="Menggunakan RAB, allowance, contingency dan cadangan kondisi sesuai input Owner.",
    )
    repair_gate_reason = _repair_scope_gate(calculation_inputs.get("costs", {}) or {}, calculation_inputs.get("survey", {}) or {})
    if repair_gate_reason:
        after_repair = {
            "strategy_id": "AFTER_REPAIR", "strategy": "Renovasi sesuai RAB (AFTER REPAIR)",
            "available": False, "status": "RAB_INCOMPLETE", "reason": repair_gate_reason,
            "scenarios": [], "comparable_count": after_summary.get("comparable_count"),
            "evidence_status": after_summary.get("status") or "PROVISIONAL",
        }
    else:
        as_is_fast, as_is_base, _ = _scenario_prices(as_is_summary, market.get("as_is_market_detail") or {})
        _, repair_base, _ = _scenario_prices(after_summary, market)
        if as_is_base is not None and repair_base is not None and repair_base + 1 < as_is_base:
            after_repair = {
                "strategy_id": "AFTER_REPAIR", "strategy": "Renovasi sesuai RAB (AFTER REPAIR)",
                "available": False, "status": "EXIT_VALUE_HIERARCHY_REVIEW",
                "reason": (
                    f"ARV indikatif setelah perbaikan (Rp{repair_base:,.0f}) lebih rendah daripada FMV AS-IS "
                    f"(Rp{as_is_base:,.0f}). Periksa kembali pool pembanding/kondisi exit dan dasar valuasi; "
                    "PFMS tidak menghitung profit/MAO REPAIR dari dua basis yang bertentangan."
                ), "scenarios": [], "comparable_count": after_summary.get("comparable_count"),
                "evidence_status": after_summary.get("status") or "PROVISIONAL",
            }
    output = {
        "status": "AVAILABLE" if as_is.get("available") or after_repair.get("available") else "NO_EXIT_DATA",
        "as_is": as_is,
        "after_repair": after_repair,
        "scenario_count": sum(len(x.get("scenarios", [])) for x in (as_is, after_repair)),
        "important_limitations": [
            "Harga skenario berasal dari indikasi condition-matched Market Engine atau estimasi Owner yang dilabeli provisional.",
            "Waktu pemasaran dihitung dari asumsi selling_months Owner, bukan statistik Days on Market lokal.",
            "Buyer persona dan substitusi lokasi merupakan interpretasi AI atas bukti yang diberikan, bukan fakta demografi terverifikasi.",
            "Strategi AS-IS menghapus RAB renovasi dan contingency renovasi, tetapi mempertahankan biaya penguasaan, legal, holding, marketing, dan cadangan risiko proyek.",
        ],
    }
    return output
