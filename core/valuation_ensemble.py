"""Transparent valuation triangulation across evidence families.

This module intentionally reports convergence/divergence instead of silently
averaging methods with arbitrary weights. Only separately sourced methods are
eligible for a cross-check consensus.
"""
from __future__ import annotations

from statistics import median
from typing import Any

from .utils import to_float


def build_valuation_ensemble(
    market: dict[str, Any],
    property_data: dict[str, Any],
    owner_valuation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    owner_valuation = owner_valuation or {}
    methods: list[dict[str, Any]] = []

    comp_value = to_float(market.get("base_exit"))
    exit_source = str(market.get("exit_value_source") or "").strip().lower()
    if comp_value > 0 and exit_source == "owner_estimate":
        methods.append({
            "method_id": "OWNER_EXIT_ESTIMATE",
            "method": "Owner-Provided Exit Estimate",
            "value": round(comp_value),
            "evidence_family": "owner_assumption",
            "source_note": str(owner_valuation.get("basis") or "Dasar valuasi Owner belum dicatat."),
            "included_in_crosscheck": False,
            "warning": "Ini asumsi Owner karena comparable se-kondisi belum tersedia; tidak diperlakukan sebagai metode pasar independen untuk menghitung konvergensi.",
        })
    elif comp_value > 0:
        methods.append({
            "method_id": "COMPARABLE_MARKET",
            "method": "Comparable Market Model",
            "value": round(comp_value),
            "evidence_family": "market_listings_or_transactions",
            "source_note": "Comparable yang dimasukkan dan dinilai oleh Market Engine.",
            "included_in_crosscheck": True,
        })

    land_rate = to_float(owner_valuation.get("land_value_per_sqm"))
    replacement_cost = to_float(owner_valuation.get("replacement_cost_per_sqm"))
    depreciation_pct = max(0.0, min(100.0, to_float(owner_valuation.get("building_depreciation_pct", 20))))
    cost_basis = str(owner_valuation.get("cost_reference_basis") or "").strip()
    land_area = to_float(property_data.get("land_area"))
    building_area = to_float(property_data.get("building_area"))
    land_reference_area = to_float(owner_valuation.get("land_reference_area_sqm"))
    land_size_alpha = max(0.5, min(1.0, to_float(owner_valuation.get("land_size_elasticity_alpha", 0.8))))
    if land_rate > 0 and land_reference_area > 0 and replacement_cost > 0 and land_area > 0 and building_area > 0 and cost_basis:
        land_ratio = land_area / land_reference_area
        land_value = land_rate * land_reference_area * (land_ratio ** land_size_alpha)
        building_value = building_area * replacement_cost * (1.0 - depreciation_pct / 100.0)
        cost_value = max(0.0, land_value + building_value)
        methods.append({
            "method_id": "COST_RESIDUAL_CROSSCHECK",
            "method": "Land + Depreciated Replacement Cost",
            "value": round(cost_value),
            "land_component": round(land_value),
            "building_component": round(building_value),
            "land_reference_area_sqm": land_reference_area,
            "subject_land_area_sqm": land_area,
            "land_size_elasticity_alpha": land_size_alpha,
            "land_size_adjustment_method": "Power law / diminishing marginal size contribution" if land_size_alpha < 1 else "Linear (alpha = 1.0)",
            "evidence_family": "owner_cost_and_land_reference",
            "source_note": cost_basis,
            "included_in_crosscheck": True,
            "warning": "Indikasi biaya/residual; bukan appraisal. Sensitif terhadap sumber nilai tanah, luas referensi, elastisitas ukuran, biaya bangun dan depresiasi. Alpha <1 adalah asumsi diminishing return, bukan koefisien yang sudah terkalibrasi untuk wilayah tertentu.",
        })

    monthly_rent = to_float(owner_valuation.get("monthly_market_rent"))
    cap_rate = to_float(owner_valuation.get("rental_cap_rate_pct"))
    operating_expense_pct = max(0.0, min(100.0, to_float(owner_valuation.get("rental_operating_expense_pct"))))
    rental_basis = str(owner_valuation.get("rental_reference_basis") or "").strip()
    if monthly_rent > 0 and 0 < cap_rate <= 30 and rental_basis and owner_valuation.get("rental_operating_expense_pct") not in (None, ""):
        gross_annual_rent = monthly_rent * 12.0
        estimated_noi = gross_annual_rent * (1.0 - operating_expense_pct / 100.0)
        income_value = estimated_noi / (cap_rate / 100.0)
        methods.append({
            "method_id": "INCOME_CAPITALIZATION_CROSSCHECK",
            "method": "NOI Capitalization / Income Approach",
            "value": round(income_value),
            "gross_annual_rent": round(gross_annual_rent),
            "operating_expense_pct": operating_expense_pct,
            "estimated_noi": round(estimated_noi),
            "cap_rate_pct": cap_rate,
            "evidence_family": "rental_market_and_cap_rate",
            "source_note": rental_basis,
            "included_in_crosscheck": False,
            "warning": "Menggunakan NOI indikatif setelah rasio biaya operasional Owner. Nilai investasi berbasis sewa; tidak otomatis setara harga jual rumah end-user. Cap rate dan biaya operasi harus memiliki dasar lokal.",
        })

    crosscheck_methods = [m for m in methods if m.get("included_in_crosscheck")]
    values = [to_float(m.get("value")) for m in crosscheck_methods if to_float(m.get("value")) > 0]
    consensus = median(values) if len(values) >= 2 else None
    dispersion_pct = None
    if len(values) >= 2 and consensus and consensus > 0:
        dispersion_pct = (max(values) - min(values)) / consensus * 100.0
    if len(values) < 2:
        status = "SINGLE_METHOD_ONLY" if values else "NO_METHOD_AVAILABLE"
    elif dispersion_pct is not None and dispersion_pct <= 15:
        status = "CROSSCHECK_CONVERGENT"
    else:
        status = "CROSSCHECK_DIVERGENT"

    return {
        "status": status,
        "methods": methods,
        "crosscheck_method_count": len(crosscheck_methods),
        "crosscheck_median": round(consensus) if consensus is not None else None,
        "dispersion_pct": round(dispersion_pct, 1) if dispersion_pct is not None else None,
        "primary_market_value_unchanged": round(comp_value) if comp_value > 0 else None,
        "methodology_note": (
            "Metode yang berbeda ditampilkan berdampingan. Median cross-check bukan pengganti ARV utama. "
            "Nilai income capitalization dipisahkan karena mencerminkan nilai berbasis pendapatan/sewa, "
            "yang tidak selalu setara dengan harga jual end-user. Bobot tidak dibuat-buat."
        ),
    }
