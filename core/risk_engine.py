"""Risk-register scoring and liquidity reserve aggregation."""
from __future__ import annotations
from typing import Any
from .utils import to_float, to_bool, is_blank

RESOLVED_STATES = {"resolved", "closed", "mitigated"}


def summarize_risks(risks: list[dict[str, Any]] | None) -> dict[str, Any]:
    rows = []
    total_cash_reserve = 0.0
    active_exit_discount_factor = 1.0
    total_holding_delay_months = 0.0
    quantified_rows = []
    critical_open = []
    severe_unmitigated = []
    invalid = []
    for raw in risks or []:
        row = dict(raw)
        description = str(row.get("risk_description") or row.get("description") or "").strip()
        if not description:
            continue
        if is_blank(row.get("probability_1_5")) or is_blank(row.get("impact_1_5")) or is_blank(row.get("cost_reserve")):
            invalid.append(f"Probabilitas, dampak, dan cadangan biaya wajib diisi untuk risiko: {description}")
        probability = max(1, min(5, int(to_float(row.get("probability_1_5"), 1))))
        impact = max(1, min(5, int(to_float(row.get("impact_1_5"), 1))))
        severity = probability * impact
        status = str(row.get("status") or "Open").strip()
        critical = to_bool(row.get("critical", False))
        active = status.lower() not in RESOLVED_STATES
        reserve = max(0.0, to_float(row.get("cost_reserve"), 0.0)) if active else 0.0
        discount = max(0.0, min(50.0, to_float(row.get("exit_price_discount_pct"), 0.0))) if active else 0.0
        delay = max(0.0, min(36.0, to_float(row.get("holding_delay_months"), 0.0))) if active else 0.0
        impact_basis = str(row.get("impact_basis") or "").strip()
        if active and (discount > 0 or delay > 0) and not impact_basis:
            invalid.append(
                f"Dasar dampak wajib diisi sebelum diskon exit/tambahan holding diterapkan untuk risiko: {description}"
            )
        if active and impact_basis and (discount > 0 or delay > 0):
            active_exit_discount_factor *= (1.0 - discount / 100.0)
            total_holding_delay_months += delay
            quantified_rows.append({
                "risk_description": description,
                "exit_price_discount_pct": discount,
                "holding_delay_months": delay,
                "impact_basis": impact_basis,
            })
        total_cash_reserve += reserve
        mitigation = str(row.get("mitigation") or "").strip()
        item = {
            **row,
            "risk_description": description,
            "probability_1_5": probability,
            "impact_1_5": impact,
            "severity_score": severity,
            "critical": critical,
            "hard_stop_confirmed": to_bool(row.get("hard_stop_confirmed", False)),
            "status": status,
            "cost_reserve": reserve,
            "exit_price_discount_pct": discount,
            "holding_delay_months": delay,
            "impact_basis": impact_basis,
            "mitigation": mitigation,
        }
        rows.append(item)
        if critical and status.lower() not in RESOLVED_STATES:
            critical_open.append(description)
        if severity >= 20 and not mitigation and status.lower() not in RESOLVED_STATES:
            severe_unmitigated.append(description)
    maximum = max((x["severity_score"] for x in rows), default=0)
    average = round(sum(x["severity_score"] for x in rows) / len(rows), 1) if rows else 0.0
    warnings = [f"Risiko berdampak tinggi (score ≥20) belum memiliki mitigasi: {x}" for x in severe_unmitigated]
    return {
        "items": rows,
        "count": len(rows),
        "maximum_severity": maximum,
        "average_severity": average,
        "total_cash_reserve": total_cash_reserve,
        "exit_price_discount_pct": round(min(90.0, (1.0 - active_exit_discount_factor) * 100.0), 4),
        "holding_delay_months": round(total_holding_delay_months, 2),
        "quantified_location_or_risk_impacts": quantified_rows,
        "critical_open": critical_open,
        "severe_unmitigated": severe_unmitigated,
        "invalid": invalid,
        "warnings": warnings,
    }
