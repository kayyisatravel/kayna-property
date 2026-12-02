"""Reproducible Monte Carlo underwriting for property-flip projects.

The engine reports simulated frequencies conditional on Owner-defined ranges.
It deliberately does not describe them as calibrated real-world probabilities
until Kayna has enough local out-of-sample project outcomes to validate them.
"""
from __future__ import annotations

from copy import deepcopy
from random import Random
from typing import Any

from .calculator import calculate_project
from .utils import to_float


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _ordered_triplet(low: Any, mode: Any, high: Any, *, floor: float = 0.0) -> tuple[float, float, float]:
    values = sorted([max(floor, to_float(low)), max(floor, to_float(mode)), max(floor, to_float(high))])
    return values[0], values[1], values[2]


def _triangular_ppf(u: float, low: float, mode: float, high: float) -> float:
    """Inverse CDF for triangular distribution, including degenerate ranges."""
    low, mode, high = _ordered_triplet(low, mode, high)
    if high <= low:
        return low
    u = _clamp(float(u), 0.0, 1.0)
    split = (mode - low) / (high - low)
    if u < split:
        return low + ((u * (high - low) * (mode - low)) ** 0.5)
    return high - (((1.0 - u) * (high - low) * (high - mode)) ** 0.5)


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = _clamp(percentile, 0.0, 100.0) / 100.0 * (len(ordered) - 1)
    lower = int(position)
    upper = min(len(ordered) - 1, lower + 1)
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _fixed_holding_months(inputs: dict[str, Any]) -> float:
    survey = inputs.get("survey", {}) or {}
    costs = inputs.get("costs", {}) or {}
    return max(0.0, to_float(survey.get("possession_months")) + to_float(survey.get("risk_register_holding_delay_months", survey.get("location_risk_delay_months"))) + sum(
        to_float(costs.get(k)) for k in ("legal_delay_months", "renovation_months")
    ))


def _with_total_holding(inputs: dict[str, Any], total_months: float) -> dict[str, Any]:
    cloned = deepcopy(inputs)
    costs = cloned.setdefault("costs", {})
    fixed = _fixed_holding_months(cloned)
    costs["selling_months"] = max(0.0, float(total_months) - fixed)
    return cloned


def _apply_renovation_overrun(inputs: dict[str, Any], overrun_pct: float) -> dict[str, Any]:
    cloned = deepcopy(inputs)
    factor = 1.0 + max(0.0, float(overrun_pct)) / 100.0
    costs = cloned.setdefault("costs", {})
    costs["renovation_cost"] = max(0.0, to_float(costs.get("renovation_cost"))) * factor
    costs["unverified_scope_allowance"] = max(0.0, to_float(costs.get("unverified_scope_allowance"))) * factor
    # calculate_project recomputes percentage contingency and hidden reserve
    # from the sampled base cost; explicit reserve amounts remain fixed.
    return cloned


def _apply_reserve_utilization(inputs: dict[str, Any], utilization_pct: float) -> dict[str, Any]:
    """Treat the sampled amount as reserve actually spent, not a second reserve.

    A spent reserve moves from the cash buffer into actual project cost. The
    remaining unspent reserve is reduced by the same amount, preventing the
    simulation from double counting it in the cash requirement.
    """
    cloned = deepcopy(inputs)
    survey = cloned.setdefault("survey", {})
    costs = cloned.setdefault("costs", {})
    possession_reserve = max(0.0, to_float(survey.get("possession_risk_reserve")))
    general_reserve = max(0.0, to_float(survey.get("general_risk_reserve")))
    total_reserve = possession_reserve + general_reserve
    spend = total_reserve * _clamp(to_float(utilization_pct), 0.0, 100.0) / 100.0
    remaining = max(0.0, total_reserve - spend)
    if total_reserve > 0:
        survey["possession_risk_reserve"] = remaining * possession_reserve / total_reserve
        survey["general_risk_reserve"] = remaining * general_reserve / total_reserve
    costs["other_presale_cost"] = max(0.0, to_float(costs.get("other_presale_cost"))) + spend
    return cloned


def _rankdata(values: list[float]) -> list[float]:
    """Return average ranks (1-based) for Spearman correlation, including ties."""
    indexed = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i + 1
        while j < len(indexed) and indexed[j][1] == indexed[i][1]:
            j += 1
        average_rank = ((i + 1) + j) / 2.0
        for k in range(i, j):
            ranks[indexed[k][0]] = average_rank
        i = j
    return ranks


def _spearman_correlation(left: list[float], right: list[float]) -> float | None:
    """Spearman rank correlation for simulation sensitivity, not causal inference."""
    if len(left) != len(right) or len(left) < 3:
        return None
    x = _rankdata(left)
    y = _rankdata(right)
    mean_x = sum(x) / len(x)
    mean_y = sum(y) / len(y)
    cov = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y))
    var_x = sum((a - mean_x) ** 2 for a in x)
    var_y = sum((b - mean_y) ** 2 for b in y)
    if var_x <= 0 or var_y <= 0:
        return None
    return max(-1.0, min(1.0, cov / (var_x * var_y) ** 0.5))


def _summarize(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "p10": None, "p50": None, "p90": None}
    return {
        "mean": sum(values) / len(values),
        "p10": _percentile(values, 10),
        "p50": _percentile(values, 50),
        "p90": _percentile(values, 90),
    }


def _simulate_one_bid(
    bid_price: float,
    market: dict[str, Any],
    calculation_inputs: dict[str, Any],
    *,
    settings: dict[str, Any],
    iterations: int,
    seed: int,
    cash_available: float | None,
    minimum_roi_pct: float,
    go_roi_pct: float,
) -> dict[str, Any]:
    base_exit = to_float(market.get("base_exit"))
    low_exit = to_float(market.get("market_range_low"), to_float(market.get("conservative_exit")))
    high_exit = to_float(market.get("market_range_high"), to_float(market.get("optimistic_exit")))
    if base_exit <= 0:
        return {"available": False, "status": "NO_EXIT_VALUE", "reason": "Belum ada nilai exit yang dapat dijadikan distribusi simulasi."}
    if low_exit <= 0:
        low_exit = to_float(market.get("conservative_exit"), base_exit * 0.8) or base_exit * 0.8
    if high_exit <= 0:
        high_exit = to_float(market.get("optimistic_exit"), base_exit * 1.1) or base_exit * 1.1
    exit_low, exit_mode, exit_high = _ordered_triplet(low_exit, base_exit, high_exit)

    overrun_low, overrun_mode, overrun_high = _ordered_triplet(
        settings.get("renovation_overrun_min_pct", 0),
        settings.get("renovation_overrun_mode_pct", 10),
        settings.get("renovation_overrun_max_pct", 40),
    )
    fixed_months = _fixed_holding_months(calculation_inputs)
    base_holding = fixed_months + to_float((calculation_inputs.get("costs") or {}).get("selling_months"))
    hold_low_default = max(fixed_months, base_holding * 0.75)
    hold_mode_default = max(fixed_months, base_holding)
    hold_high_default = max(hold_mode_default, base_holding + 6.0)
    hold_low, hold_mode, hold_high = _ordered_triplet(
        settings.get("holding_min_months", hold_low_default),
        settings.get("holding_mode_months", hold_mode_default),
        settings.get("holding_max_months", hold_high_default),
    )
    reserve_low, reserve_mode, reserve_high = _ordered_triplet(
        settings.get("risk_reserve_use_min_pct", 0),
        settings.get("risk_reserve_use_mode_pct", 25),
        settings.get("risk_reserve_use_max_pct", 100),
    )

    rng = Random(int(seed))
    exits: list[float] = []
    profits: list[float] = []
    rois: list[float] = []
    cash_requirements: list[float] = []
    holding_months: list[float] = []
    overruns: list[float] = []
    reserve_uses: list[float] = []
    loss_count = minimum_roi_count = go_roi_count = cash_shortfall_count = 0
    total_reserve = (
        max(0.0, to_float((calculation_inputs.get("survey") or {}).get("possession_risk_reserve")))
        + max(0.0, to_float((calculation_inputs.get("survey") or {}).get("general_risk_reserve")))
    )

    for _ in range(max(100, int(iterations))):
        market_stress = rng.random()
        execution_stress = rng.random()
        # Shared latent stress factors induce plausible dependence:
        # weaker market -> lower exit and longer sale duration;
        # execution problems -> higher renovation overrun and longer duration.
        exit_u = 1.0 - _clamp(0.75 * market_stress + 0.25 * rng.random(), 0.0, 1.0)
        hold_u = _clamp(0.60 * market_stress + 0.40 * execution_stress, 0.0, 1.0)
        overrun_u = _clamp(0.75 * execution_stress + 0.25 * rng.random(), 0.0, 1.0)
        reserve_u = _clamp(0.70 * execution_stress + 0.30 * rng.random(), 0.0, 1.0)

        exit_price = _triangular_ppf(exit_u, exit_low, exit_mode, exit_high)
        holding = _triangular_ppf(hold_u, hold_low, hold_mode, hold_high)
        overrun = _triangular_ppf(overrun_u, overrun_low, overrun_mode, overrun_high)
        reserve_use = _triangular_ppf(reserve_u, reserve_low, reserve_mode, reserve_high)

        case_inputs = _apply_renovation_overrun(calculation_inputs, overrun)
        case_inputs = _with_total_holding(case_inputs, holding)
        case_inputs = _apply_reserve_utilization(case_inputs, reserve_use)
        result = calculate_project(float(bid_price), exit_price, case_inputs)
        profit = to_float(result.get("net_profit"))
        roi_value = result.get("roi_pct")
        if roi_value is None:
            continue
        roi = to_float(roi_value)
        cash_req = to_float(result.get("cash_requirement_including_reserve"))
        actual_holding = to_float(result.get("holding_months"))
        exits.append(exit_price)
        profits.append(profit)
        rois.append(roi)
        cash_requirements.append(cash_req)
        holding_months.append(actual_holding)
        overruns.append(overrun)
        reserve_uses.append(reserve_use)
        loss_count += int(profit < 0)
        minimum_roi_count += int(roi >= minimum_roi_pct)
        go_roi_count += int(roi >= go_roi_pct)
        if cash_available is not None:
            cash_shortfall_count += int(cash_req > cash_available)

    n = len(rois)
    if n == 0:
        return {"available": False, "status": "NO_VALID_SAMPLES", "reason": "Tidak ada hasil simulasi finansial yang valid."}
    reserve_base = total_reserve
    sensitivity_inputs = [
        ("Harga exit", exits),
        ("Overrun renovasi", overruns),
        ("Holding period", holding_months),
        ("Pemakaian cadangan", reserve_uses),
    ]
    driver_correlations = []
    for label, values in sensitivity_inputs:
        rho = _spearman_correlation(values, rois)
        if rho is not None:
            driver_correlations.append({
                "driver": label,
                "spearman_rho_with_roi": round(rho, 3),
                "direction": "positif" if rho > 0 else "negatif" if rho < 0 else "netral",
                "absolute_strength": round(abs(rho), 3),
                "interpretation": "Korelasi sensitivitas di dalam simulasi; bukan hubungan kausal atau korelasi historis pasar.",
            })
    driver_correlations.sort(key=lambda row: row["absolute_strength"], reverse=True)
    return {
        "available": True,
        "status": "SIMULATED_NOT_CALIBRATED",
        "bid_price": round(float(bid_price)),
        "iterations_requested": int(iterations),
        "iterations_completed": n,
        "seed": int(seed),
        "distribution": "Triangular(minimum, most_likely, maximum)",
        "exit_range": {"minimum": round(exit_low), "most_likely": round(exit_mode), "maximum": round(exit_high)},
        "renovation_overrun_range_pct": {"minimum": overrun_low, "most_likely": overrun_mode, "maximum": overrun_high},
        "holding_range_months": {"minimum": hold_low, "most_likely": hold_mode, "maximum": hold_high},
        "risk_reserve_use_range_pct": {"minimum": reserve_low, "most_likely": reserve_mode, "maximum": reserve_high},
        "market_confidence_score": to_float(market.get("confidence")),
        "exit_price_stats": _summarize(exits),
        "net_profit_stats": _summarize(profits),
        "roi_stats_pct": _summarize(rois),
        "cash_requirement_stats": _summarize(cash_requirements),
        "holding_months_stats": _summarize(holding_months),
        "renovation_overrun_stats_pct": _summarize(overruns),
        "reserve_use_stats_pct": _summarize(reserve_uses),
        "roi_driver_rank_correlations": driver_correlations,
        "simulated_frequency_loss_pct": round(loss_count / n * 100, 2),
        "simulated_frequency_roi_at_least_minimum_pct": round(minimum_roi_count / n * 100, 2),
        "simulated_frequency_roi_at_least_go_pct": round(go_roi_count / n * 100, 2),
        "simulated_frequency_cash_shortfall_pct": round(cash_shortfall_count / n * 100, 2) if cash_available is not None else None,
        "cash_available_reference": round(cash_available) if cash_available is not None else None,
        "risk_reserve_before_simulation": round(reserve_base),
        "correlation_assumptions": [
            "Tekanan pasar yang lebih tinggi dikaitkan dengan exit price yang lebih rendah dan holding yang lebih panjang.",
            "Tekanan eksekusi yang lebih tinggi dikaitkan dengan overrun renovasi dan holding yang lebih panjang.",
            "Hubungan ini adalah asumsi skenario, bukan korelasi empiris Kayna yang sudah terkalibrasi.",
        ],
        "interpretation_warning": (
            "Persentase adalah frekuensi hasil di dalam simulasi berdasarkan rentang dan hubungan input yang dipilih. "
            "Bukan probabilitas empiris/terkalibrasi bahwa proyek nyata pasti untung atau rugi. "
            "Akurasi bergantung pada mutu rentang input, bukti pasar, dan asumsi korelasi."
        ),
    }


def build_probabilistic_underwriting(
    bid_price: float,
    market: dict[str, Any],
    calculation_inputs: dict[str, Any],
    liquidity: dict[str, Any],
    bidding: dict[str, Any],
    *,
    settings: dict[str, Any] | None = None,
    minimum_roi_pct: float = 15.0,
    go_roi_pct: float = 25.0,
) -> dict[str, Any]:
    """Run reproducible Monte Carlo at auction limit and model bid ceiling."""
    settings = dict(settings or {})
    iterations = int(_clamp(to_float(settings.get("iterations", 5000), 5000), 1000, 20000))
    seed = int(to_float(settings.get("seed", 20261201), 20261201))
    cash_available_raw = liquidity.get("cash_available_for_new_project_at_auction")
    if cash_available_raw in (None, ""):
        cash_available_raw = liquidity.get("cash_available_for_new_project")
    cash_available = to_float(cash_available_raw) if cash_available_raw not in (None, "") else None
    at_limit = _simulate_one_bid(
        bid_price, market, calculation_inputs, settings=settings, iterations=iterations, seed=seed,
        cash_available=cash_available, minimum_roi_pct=minimum_roi_pct, go_roi_pct=go_roi_pct,
    )
    ceiling_bid = to_float(bidding.get("max_bid"))
    at_ceiling = None
    if ceiling_bid > max(0.0, to_float(bid_price)):
        at_ceiling = _simulate_one_bid(
            ceiling_bid, market, calculation_inputs, settings=settings, iterations=iterations,
            seed=seed + 1, cash_available=cash_available, minimum_roi_pct=minimum_roi_pct,
            go_roi_pct=go_roi_pct,
        )
    return {
        "available": bool(at_limit.get("available")),
        "method": "Monte Carlo triangular with shared market/execution stress factors",
        "calibration_status": "NOT_CALIBRATED_TO_KAYNA_CLOSED_PROJECT_OUTCOMES",
        "iterations": iterations,
        "seed": seed,
        "at_auction_limit": at_limit,
        "at_model_bid_ceiling": at_ceiling,
        "assumptions": {
            "renovation_overrun_min_pct": settings.get("renovation_overrun_min_pct", 0),
            "renovation_overrun_mode_pct": settings.get("renovation_overrun_mode_pct", 10),
            "renovation_overrun_max_pct": settings.get("renovation_overrun_max_pct", 40),
            "holding_min_months": settings.get("holding_min_months"),
            "holding_mode_months": settings.get("holding_mode_months"),
            "holding_max_months": settings.get("holding_max_months"),
            "risk_reserve_use_min_pct": settings.get("risk_reserve_use_min_pct", 0),
            "risk_reserve_use_mode_pct": settings.get("risk_reserve_use_mode_pct", 25),
            "risk_reserve_use_max_pct": settings.get("risk_reserve_use_max_pct", 100),
        },
        "important_limitations": [
            "Rentang harga exit berasal dari model pasar saat ini dan dapat memiliki confidence rendah.",
            "Distribusi triangular adalah asumsi transparan, bukan distribusi empiris dari histori transaksi Kayna.",
            "Hubungan antarvariabel memakai shared stress factor sederhana; bukan korelasi statistik yang diestimasi dari histori.",
            "Bayesian posterior, Kalman trend, dan conformal prediction belum diaktifkan karena histori outcome lokal belum cukup untuk kalibrasi.",
        ],
    }
