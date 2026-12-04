"""Map unified initial-report extraction into the existing PFMS Step 1-4 editors.

The mapper is deliberately conservative: it fills blank fields by default,
never confirms legal/occupancy/structural facts, and keeps analyst valuation
ranges as Owner reference inputs rather than final Python FMV/ARV outputs.
"""
from __future__ import annotations

from datetime import date
from math import isfinite
from typing import Any

import pandas as pd

from core.editor_normalization import (
    COMPARABLE_EDITOR_COLUMNS, RISK_EDITOR_COLUMNS, RENOVATION_EDITOR_COLUMNS,
    normalize_comparable_editor_frame, normalize_risk_editor_frame, normalize_renovation_editor_frame,
)
from core.renovation_engine import summarize_rab_totals


PROPERTY_FIELD_MAP = {
    "lot_code": "na_lot_code", "name": "na_name", "complex_name": "na_complex",
    "address": "na_address", "district": "na_district", "province": "na_province",
    "auction_office": "na_office", "seller": "na_seller", "auction_type": "na_auction_type",
    "bid_method": "na_bid_method", "auction_date": "na_auction_date", "auction_time": "na_auction_time",
    "auction_url": "na_auction_url", "auction_limit": "na_limit", "deposit_amount": "na_deposit",
    "bid_increment": "na_increment", "deposit_deadline": "na_deposit_deadline", "payment_deadline": "na_payment_deadline",
    "certificate_type": "na_certificate", "certificate_no": "na_certificate_no",
    "rights_expiry": "na_rights_expiry", "land_area": "na_land", "building_area": "na_building",
    "njop": "na_njop", "bedrooms": "na_bedrooms", "bathrooms": "na_bathrooms",
    "property_type": "na_property_type", "floor_count": "na_floor_count",
    "latitude": "na_latitude", "longitude": "na_longitude",
}


def _empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _has_value(value: Any) -> bool:
    return not _empty(value) and value != 0


def _normalise_auction_type(value: Any) -> str:
    text = str(value or "").strip().lower()
    if "hak tanggungan" in text:
        return "Eksekusi Hak Tanggungan"
    if "pengadilan" in text:
        return "Eksekusi Pengadilan"
    if "ayda" in text:
        return "AYDA"
    if "sukarela" in text:
        return "Lelang sukarela"
    if "lelang" in text:
        return "Lainnya"
    return ""


def _normalise_certificate(value: Any) -> str:
    text = str(value or "").strip().upper().replace(" ", "")
    if text in {"SHM", "SHM/HAKMILIK"}:
        return "SHM"
    if "SHGB" in text or "HGB" in text:
        return "SHGB/HGB"
    if text:
        return "Hak lain"
    return ""


def _normalise_property_type(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    if "ruko" in text:
        return "Ruko"
    if "tanah" in text and "rumah" not in text:
        return "Tanah kosong"
    if "2 lantai" in text or "dua lantai" in text:
        return "Rumah 2 lantai"
    if "1 lantai" in text or "satu lantai" in text:
        return "Rumah 1 lantai"
    if "cluster" in text or "modern" in text:
        return "Cluster/modern"
    if "besar" in text:
        return "Rumah besar"
    if "kecil" in text or "standar" in text:
        return "Rumah kecil/standar"
    return "Lainnya"


def _normalise_physical_condition(value: Any) -> str:
    text = str(value or "").strip().lower()
    if "hitung tanah" in text or "tanah kosong" in text:
        return "Hitung tanah"
    if "berat" in text:
        return "Renovasi berat"
    if "sedang" in text:
        return "Renovasi sedang"
    if "ringan" in text:
        return "Renovasi ringan"
    if "kosmetik" in text or "penyegaran" in text:
        return "Renovasi kosmetik"
    if "siap huni" in text or "siap dihuni" in text:
        return "Siap huni"
    return ""


def _normalise_renovation_category(value: Any) -> str:
    text = str(value or "").strip().lower()
    if "berat" in text:
        return "Renovasi Berat"
    if "sedang" in text:
        return "Renovasi Sedang"
    if "ringan" in text:
        return "Renovasi Ringan"
    if "kosmetik" in text:
        return "Renovasi Kosmetik"
    if "hitung tanah" in text:
        return "Hitung Tanah"
    return "Auto sesuai kondisi umum"


def _midpoint(low: Any, high: Any) -> float | None:
    try:
        if low is not None and high is not None:
            return (float(low) + float(high)) / 2
        if low is not None:
            return float(low)
        if high is not None:
            return float(high)
    except (TypeError, ValueError):
        return None
    return None


def _safe_number(value: Any) -> float:
    try:
        number = float(value)
        return number if isfinite(number) else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _frame_records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, pd.DataFrame):
        rows = value.to_dict(orient="records")
    elif isinstance(value, list):
        rows = [dict(x) for x in value if isinstance(x, dict)]
    else:
        rows = []
    return [r for r in rows if any(_has_value(v) for v in r.values())]


def _merge_rows(existing: list[dict[str, Any]], incoming: list[dict[str, Any]], kind: str, overwrite: bool) -> list[dict[str, Any]]:
    if overwrite:
        return [dict(x) for x in incoming]
    if not existing:
        return [dict(x) for x in incoming]
    result = [dict(x) for x in existing]
    if kind == "comparable":
        seen = {
            (str(r.get("source_url") or "").strip().lower(), str(r.get("name") or "").strip().lower(), int(_safe_number(r.get("price"))))
            for r in result
        }
        for row in incoming:
            key = (str(row.get("source_url") or "").strip().lower(), str(row.get("name") or "").strip().lower(), int(_safe_number(row.get("price"))))
            if key not in seen:
                result.append(dict(row)); seen.add(key)
    elif kind == "risk":
        seen = {(str(r.get("category") or "").lower(), str(r.get("risk_description") or "").lower()) for r in result}
        for row in incoming:
            key = (str(row.get("category") or "").lower(), str(row.get("risk_description") or "").lower())
            if key not in seen:
                result.append(dict(row)); seen.add(key)
    else:
        seen = {(str(r.get("work_item") or "").lower(), str(r.get("unit") or "").lower(), _safe_number(r.get("quantity"))) for r in result}
        for row in incoming:
            key = (str(row.get("work_item") or "").lower(), str(row.get("unit") or "").lower(), _safe_number(row.get("quantity")))
            if key not in seen:
                result.append(dict(row)); seen.add(key)
    return result


def _build_location_context(location: dict[str, Any], buyer_demand: dict[str, Any] | None = None) -> str:
    lines = []
    tier = str(location.get("area_tier") or "").strip()
    character = str(location.get("area_character") or "").strip()
    rationale = str(location.get("tier_rationale") or "").strip()
    notes = str(location.get("location_notes") or "").strip()
    if tier:
        lines.append(f"Tier kawasan menurut laporan awal: {tier}.")
    if character:
        lines.append(f"Karakter kawasan: {character}.")
    if rationale:
        lines.append(f"Dasar klasifikasi: {rationale}")
    if notes:
        lines.append(notes)
    facilities = location.get("facilities") or []
    if facilities:
        lines.append("Fasilitas dan akses yang disebut dalam laporan (belum diverifikasi rute):")
        for item in facilities:
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            parts = [name]
            distance_text = str(item.get("distance_text") or "").strip()
            distance_m = item.get("distance_m")
            if distance_text:
                parts.append(distance_text)
            elif distance_m is not None:
                parts.append(f"{float(distance_m):g} meter")
            if item.get("duration_minutes") is not None:
                parts.append(f"{float(item['duration_minutes']):g} menit")
            if item.get("travel_mode"):
                parts.append(str(item["travel_mode"]))
            if item.get("source_url"):
                parts.append("Sumber: " + str(item["source_url"]))
            lines.append("- " + " — ".join(parts))
    catalysts = [str(x).strip() for x in location.get("infrastructure_catalysts") or [] if str(x).strip()]
    if catalysts:
        lines.append("Katalis infrastruktur yang disebut: " + "; ".join(catalysts))
    demand = buyer_demand or {}
    for label, key in (
        ("Persona pembeli yang disebut", "primary_personas"),
        ("Motivasi pembelian", "buying_motivations"),
        ("Key selling points", "key_selling_points"),
        ("Positioning pasar", "positioning_notes"),
        ("Catatan kemampuan bayar", "affordability_notes"),
        ("Keberatan calon pembeli", "buyer_objections"),
    ):
        values = [str(x).strip() for x in demand.get(key) or [] if str(x).strip()]
        if values:
            lines.append(label + ": " + "; ".join(values))
    if lines:
        lines.append("Sumber: hasil parsing laporan awal Owner/analis; bukan verifikasi independen atau pengukuran rute PFMS.")
    return "\n".join(lines).strip()


def _build_boq_description(rows: list[dict[str, Any]], survey: dict[str, Any]) -> str:
    if not rows:
        return ""
    lines = ["BoQ hasil ekstraksi laporan analisa awal. Periksa volume, satuan, dan harga sebelum menyetujui RAB.", "| Kelompok | Item Pekerjaan | Estimasi Volume | Satuan | Dasar Volume |", "|---|---|---:|---|---|"]
    for row in rows:
        qty = row.get("quantity")
        qty_text = "" if qty is None else f"{qty:g}"
        lines.append(f"| {row.get('subcategory') or ''} | {row.get('work_item') or ''} | {qty_text} | {row.get('unit') or ''} | {row.get('quantity_basis') or ''} |")
    days_low, days_high = survey.get("renovation_days_min"), survey.get("renovation_days_max")
    if days_low is not None or days_high is not None:
        lines.append(f"\nDurasi renovasi menurut laporan: {days_low if days_low is not None else '—'}–{days_high if days_high is not None else '—'} hari kerja; bukan durasi total proyek.")
    lines.append("Harga satuan berasal dari Pricebook Python bila tersedia. Item yang tidak tercakup tetap kosong hingga ada quotation/override.")
    return "\n".join(lines)


def build_initial_analysis_patch(parsed: dict[str, Any], current_state: dict[str, Any] | None = None, *, overwrite: bool = False) -> dict[str, Any]:
    """Create a conservative patch for session state; does not mutate input state."""
    state = dict(current_state or {})
    prop = parsed.get("property") or {}
    survey = parsed.get("survey") or {}
    location = parsed.get("location") or {}
    patch: dict[str, Any] = {}
    warnings: list[str] = []

    for source_key, state_key in PROPERTY_FIELD_MAP.items():
        value = prop.get(source_key)
        if value is None or value == "":
            continue
        if source_key == "auction_type":
            value = _normalise_auction_type(value) or value
        elif source_key == "certificate_type":
            value = _normalise_certificate(value)
        elif source_key == "property_type":
            value = _normalise_property_type(value) or value
        if not overwrite and _has_value(state.get(state_key)):
            continue
        patch[state_key] = value

    # Ranges stay documented; midpoint is only an editable screen value.
    for label, low_key, high_key, source_key, state_key in (
        ("LT", "land_area_low", "land_area_high", "land_area", "na_land"),
        ("LB", "building_area_low", "building_area_high", "building_area", "na_building"),
    ):
        if prop.get(source_key) is None:
            mid = _midpoint(prop.get(low_key), prop.get(high_key))
            if mid is not None and (overwrite or not _has_value(state.get(state_key))):
                patch[state_key] = mid
                warnings.append(f"{label} diisi dengan midpoint rentang laporan; periksa catatan estimasi sebelum analisis.")

    # Do not convert an inferred occupancy impression into a confirmed survey status.
    if survey.get("physical_condition"):
        mapped = _normalise_physical_condition(survey.get("physical_condition"))
        if mapped and (overwrite or not _has_value(state.get("na_physical_condition"))):
            patch["na_physical_condition"] = mapped
    if survey.get("access"):
        access = str(survey.get("access")).lower()
        mapped = "2 Mobil" if "2 mobil" in access or "dua mobil" in access else ("1 Mobil" if "1 mobil" in access else ("Gang" if "gang" in access else ""))
        if mapped and (overwrite or not _has_value(state.get("na_access"))):
            patch["na_access"] = mapped
    road_width = survey.get("road_width_m")
    if road_width is None:
        road_width = _midpoint(survey.get("road_width_min_m"), survey.get("road_width_max_m"))
    if road_width is not None and (overwrite or not _has_value(state.get("na_road_width"))):
        patch["na_road_width"] = float(road_width)
        if survey.get("road_width_min_m") is not None or survey.get("road_width_max_m") is not None:
            warnings.append("Lebar jalan diisi nilai tengah rentang laporan; pertahankan rentang asli dalam catatan survei.")
    if survey.get("renovation_category"):
        cat = _normalise_renovation_category(survey.get("renovation_category"))
        if overwrite or not _has_value(state.get("na_renovation_category")):
            patch["na_renovation_category"] = cat
    building_age = survey.get("building_age_years")
    if building_age is not None and (overwrite or not _has_value(state.get("na_building_age_years"))):
        try:
            age_value = float(building_age)
            if isfinite(age_value) and age_value >= 0:
                patch["na_building_age_years"] = age_value
        except (TypeError, ValueError):
            warnings.append("Usia bangunan tidak berupa angka yang valid; perlu verifikasi Owner.")
    structure_note = str(survey.get("structure_assessment_notes") or "").strip()
    if structure_note and (overwrite or not _has_value(state.get("na_structure_assessment_notes"))):
        patch["na_structure_assessment_notes"] = structure_note
    # AI observation must never tick Owner/engine structural-verification flags.
    if survey.get("interior_inspected") is True and (overwrite or not state.get("na_interior_inspected")):
        patch["na_interior_inspected"] = True
    # Structural safety and legal verification flags are intentionally never set
    # by the parser, even when the source says the building "looks safe".

    facade = [str(x).strip() for x in survey.get("facade_findings") or [] if str(x).strip()]
    facade_text = str(survey.get("facade_description") or "").strip()
    if facade:
        facade_text = (facade_text + "\n" + "\n".join(f"- {x}" for x in facade)).strip()
    if facade_text and (overwrite or not _has_value(state.get("na_facade_manual"))):
        patch["na_facade_manual"] = facade_text
        patch["na_facade_ai"] = facade_text
    survey_notes = [str(survey.get("survey_notes") or "").strip()]
    for label, key in (
        ("Catatan interior", "interior_notes"),
        ("Kondisi utilitas", "utility_status"),
        ("Riwayat banjir/genangan", "flood_history"),
        ("Klaim status penghuni", "occupancy_status_claim"),
        ("Sumber pemeriksaan", "inspection_source"),
    ):
        value = str(survey.get(key) or "").strip()
        if value:
            survey_notes.append(f"{label}: {value}")
    road_low, road_high = survey.get("road_width_min_m"), survey.get("road_width_max_m")
    if road_low is not None or road_high is not None:
        survey_notes.append(
            f"Lebar jalan menurut rentang laporan: {road_low if road_low is not None else '—'}–{road_high if road_high is not None else '—'} m. "
            + (f"Nilai tengah {road_width:g} m digunakan untuk input tunggal." if road_width is not None else "Verifikasi pengukuran lapangan diperlukan.")
        )
    if survey.get("occupancy_evidence"):
        survey_notes.append("Indikasi penguasaan (BELUM KONFIRMASI STATUS HUNIAN): " + str(survey["occupancy_evidence"]))
    survey_note_text = "\n".join(x for x in survey_notes if x)
    if survey_note_text and (overwrite or not _has_value(state.get("na_survey_notes"))):
        patch["na_survey_notes"] = survey_note_text
    buyer_demand = parsed.get("buyer_demand") or {}
    location_context = _build_location_context(location, buyer_demand)
    existing_location_context = str(state.get("na_location_context") or "").strip()
    buyer_context_lines = []
    for label, key in (
        ("Persona pembeli yang disebut", "primary_personas"),
        ("Motivasi pembelian", "buying_motivations"),
        ("Key selling points", "key_selling_points"),
        ("Positioning pasar", "positioning_notes"),
        ("Catatan kemampuan bayar", "affordability_notes"),
        ("Keberatan calon pembeli", "buyer_objections"),
    ):
        values = [str(x).strip() for x in buyer_demand.get(key) or [] if str(x).strip()]
        if values:
            buyer_context_lines.append(label + ": " + "; ".join(values))
    buyer_context = "\n".join(buyer_context_lines)
    if overwrite:
        if location_context:
            patch["na_location_context"] = location_context
    elif not existing_location_context:
        if location_context:
            patch["na_location_context"] = location_context
    elif buyer_context and "Persona pembeli yang disebut:" not in existing_location_context:
        patch["na_location_context"] = (existing_location_context + "\n\n" + buyer_context).strip()

    # Owner-estimated exit ranges are retained as analyst guidance. A midpoint is
    # placed into the existing Owner reference input (never Python FMV/ARV output).
    guidance = parsed.get("valuation_guidance") or {}
    for low_key, high_key, target_key, label in (
        ("as_is_low", "as_is_high", "na_owner_fmv_as_is", "AS-IS"),
        ("after_repair_low", "after_repair_high", "na_owner_arv", "AFTER REPAIR"),
    ):
        low, high = guidance.get(low_key), guidance.get(high_key)
        midpoint = _midpoint(low, high)
        if midpoint is not None and (overwrite or not _has_value(state.get(target_key))):
            patch[target_key] = int(round(midpoint))
            warnings.append(f"Rentang rekomendasi analis {label} diprefill dengan midpoint sebagai referensi Owner, bukan hasil FMV/ARV final PFMS.")
    valuation_basis = str(guidance.get("source_basis") or "").strip()
    valuation_note = str(guidance.get("note") or "").strip()
    range_parts = []
    for low_key, high_key, label in (("as_is_low", "as_is_high", "AS-IS"), ("after_repair_low", "after_repair_high", "AFTER REPAIR")):
        lo, hi = guidance.get(low_key), guidance.get(high_key)
        if lo is not None or hi is not None:
            range_parts.append(f"{label}: Rp{lo if lo is not None else '—'}–Rp{hi if hi is not None else '—'}")
    basis_text = " | ".join(x for x in ["Rentang dalam laporan awal: " + "; ".join(range_parts) if range_parts else "", valuation_basis, valuation_note] if x)
    if basis_text and (overwrite or not _has_value(state.get("na_owner_valuation_basis"))):
        patch["na_owner_valuation_basis"] = basis_text

    # Merge editor rows unless Owner explicitly selects replacement.
    existing_comps = _frame_records(state.get("na_comparables_editor")) or _frame_records(state.get("na_comparables_current"))
    # Map every extracted candidate to the existing editor. Rows not backed by
    # a locally linked listing URL remain visible but are flagged for review
    # and excluded from Market Engine until Owner verifies them.
    incoming_comps = parsed.get("comparable_candidates") or parsed.get("comparables") or []
    comp_rows = _merge_rows(existing_comps, incoming_comps, "comparable", overwrite)
    if incoming_comps:
        patch["na_comparables_editor"] = normalize_comparable_editor_frame(pd.DataFrame(comp_rows, columns=COMPARABLE_EDITOR_COLUMNS))
        patch["na_comparables_current"] = comp_rows
        patch["na_comparable_parse_notes"] = list(parsed.get("general_notes") or [])
        patch["na_comparable_parse_summary"] = {
            "count": len(incoming_comps),
            "validated_count": len(parsed.get("comparables") or []),
            "pending_review_count": len(parsed.get("unmapped_comparables") or []),
            "captured_at": date.today().isoformat(),
            "source": "Unified Initial Analysis V1.0.30.2",
        }

    existing_risks = _frame_records(state.get("na_risk_editor"))
    incoming_risks = parsed.get("risks") or []
    risk_rows = _merge_rows(existing_risks, incoming_risks, "risk", overwrite)
    if incoming_risks:
        patch["na_risk_editor"] = normalize_risk_editor_frame(pd.DataFrame(risk_rows, columns=RISK_EDITOR_COLUMNS))
        patch["na_risk_reviewed"] = False
        patch["na_risk_reviewed_signature"] = ""

    existing_boq = _frame_records(state.get("na_renovation_items_editor")) or _frame_records(state.get("na_renovation_items_current"))
    incoming_boq = parsed.get("boq") or []
    boq_rows = _merge_rows(existing_boq, incoming_boq, "boq", overwrite)
    if incoming_boq:
        boq_frame = normalize_renovation_editor_frame(pd.DataFrame(boq_rows, columns=RENOVATION_EDITOR_COLUMNS))
        patch["na_renovation_items_editor"] = boq_frame
        patch["na_renovation_items_current"] = boq_frame.to_dict(orient="records")
        patch["na_rab_condition_description"] = _build_boq_description(incoming_boq, survey)
        category = _normalise_renovation_category(survey.get("renovation_category"))
        if category and (overwrite or not _has_value(state.get("na_renovation_category"))):
            patch["na_renovation_category"] = category
        summary = summarize_rab_totals(boq_frame.to_dict(orient="records"))
        patch["na_rab_estimate"] = {
            **summary,
            "category": category or "Auto sesuai kondisi umum",
            "category_basis": "Diekstrak dari laporan analisa awal; tinjau klasifikasi Owner.",
            "editor_rows": boq_frame.to_dict(orient="records"),
            "assumptions": ["Harga efektif proyek hanya berasal dari Pricebook Python atau override yang disetujui Owner.", "Harga referensi dari ChatGPT disimpan terpisah dan tidak menjadi unit_cost sebelum Owner mengubah status menjadi Terverifikasi Owner."],
            "reference_rate_pending_count": sum(1 for r in boq_frame.to_dict(orient="records") if r.get("reference_unit_rate") and r.get("reference_price_verification_status") != "Terverifikasi Owner"),
            "items_to_inspect": [str(r.get("work_item")) for r in boq_rows if not r.get("unit_cost") or not r.get("quantity")],
            "source": "Unified Initial Analysis BoQ; satu sumber data untuk editor dan underwriting.",
            "overall_note": "Draft BoQ hasil ekstraksi laporan awal. Volume dan scope wajib ditinjau; bukan pengukuran kontraktor. Item tanpa label prioritas eksplisit diberi default Disarankan agar tidak hilang dari baseline biaya.",
            "pricing_basis_disclosure": "Harga satuan merupakan katalog screening PFMS berversi, bukan quotation kontraktor atau HSPK resmi.",
            "estimation_basis": "Hasil ekstraksi laporan Owner/analis dengan normalisasi Python dan Pricebook regional. Semua baris tetap draft sampai ditinjau.",
        }
        patch["na_costs_reviewed"] = False
        patch["na_costs_reviewed_signature"] = ""
        month_hint = parsed.get("renovation_months_hint")
        if month_hint is not None and (overwrite or not _has_value(state.get("na_renovation_months"))):
            patch["na_renovation_months"] = month_hint

    # Do not infer occupancy from visual language. Belum Survei is the safe default.
    if not _has_value(state.get("na_survey_status")):
        patch["na_survey_status"] = "Belum Survei"
    patch["na_initial_analysis_meta"] = {
        "schema_version": parsed.get("schema_version"),
        "model": parsed.get("model"),
        "source_hash": parsed.get("source_hash"),
        "parsed_at": parsed.get("parsed_at"),
        "usage": parsed.get("usage") or {},
        "counts": parsed.get("counts") or {},
        "property": parsed.get("property") or {},
        "survey": parsed.get("survey") or {},
        "buyer_demand": buyer_demand,
        "unmapped_comparables": parsed.get("unmapped_comparables") or [],
        "conflicts": parsed.get("conflicts") or [],
        "missing_or_unverified": parsed.get("missing_or_unverified") or [],
        "validation_warnings": parsed.get("validation_warnings") or [],
        "evidence": parsed.get("evidence") or [],
        "location": parsed.get("location") or {},
        "valuation_guidance": parsed.get("valuation_guidance") or {},
        "general_notes": parsed.get("general_notes") or [],
    }
    patch["na_initial_analysis_applied"] = True
    patch["na_analysis_step"] = 1
    patch["na_costs_reviewed"] = False if incoming_boq else state.get("na_costs_reviewed", False)
    patch["na_risk_reviewed"] = False if incoming_risks else state.get("na_risk_reviewed", False)
    patch["_initial_analysis_apply_warnings"] = warnings
    return patch


def apply_initial_analysis_patch(session_state: Any, patch: dict[str, Any]) -> None:
    """Apply a prepared patch and invalidate only affected Streamlit editor widgets."""
    for key, value in patch.items():
        if key == "_initial_analysis_apply_warnings":
            continue
        session_state[key] = value
    if "na_auction_date" in patch:
        session_state.pop("na_auction_date_picker", None)
        session_state["na_auction_date_user_edited"] = False
    if "na_deposit_deadline" in patch:
        session_state.pop("na_deposit_deadline_picker", None)
        session_state["na_deposit_deadline_user_edited"] = False
    if "na_comparables_editor" in patch:
        session_state.pop("na_comparables_editor_widget", None)
        session_state.pop("na_comparables_editor_widget_v2", None)
    if "na_risk_editor" in patch:
        for key in ("na_risk_editor_widget", "na_risk_editor_widget_v103", "na_risk_editor_widget_v104"):
            session_state.pop(key, None)
    if "na_renovation_items_editor" in patch:
        for key in ("na_renovation_items_widget", "na_renovation_items_widget_v103", "na_renovation_items_widget_v104", "na_renovation_items_widget_v105"):
            session_state.pop(key, None)
