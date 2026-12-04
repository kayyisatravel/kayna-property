"""Owner-controlled adoption of external BoQ unit-rate references.

AI/ChatGPT may provide a source lead and quoted rate, but it cannot approve a
rate for project cash-flow or underwriting. A deliberate Owner verification
status is required before a reference rate becomes the effective unit_cost.
"""
from __future__ import annotations

from typing import Any

from core.renovation_pricing import apply_regional_screening_rates

_APPROVED = "Terverifikasi Owner"
_PENDING = "Belum diperiksa"
_EXTERNAL_PREFIX = "Rujukan harga eksternal disetujui Owner:"


def _num(value: Any) -> float | None:
    try:
        if value in (None, ""):
            return None
        result = float(value)
        return result if result > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _text(value: Any) -> str:
    return str(value or "").strip()




def _unit_key(value: Any) -> str:
    text = _text(value).strip().lower().replace(" ", "")
    aliases = {
        "m²": "m2", "m^2": "m2", "meterpersegi": "m2", "m2": "m2",
        "m³": "m3", "m^3": "m3", "meterkubik": "m3", "m3": "m3",
        "meter": "m", "meterpanjang": "m'", "m": "m'", "m'": "m'",
        "ls": "ls", "lumpsum": "ls", "lump-sum": "ls",
        "bh": "unit", "buah": "unit", "pcs": "unit", "unit": "unit",
        "titik": "titik", "set": "set", "kg": "kg", "kilogram": "kg",
        "liter": "liter", "lt": "liter", "sak": "sak",
    }
    return aliases.get(text, text)


def _rate_matches_evidence(value: Any, evidence: str) -> bool:
    """Require the Owner-approved base rate to appear as an explicit Rp amount."""
    rate = _num(value)
    if rate is None:
        return False
    import re
    for match in re.findall(r"Rp\s*([0-9][0-9.,]*)", _text(evidence), flags=re.IGNORECASE):
        digits = re.sub(r"\D", "", match)
        if digits and int(digits) == int(round(rate)):
            return True
    return False


def _append_note(row: dict[str, Any], note: str) -> None:
    existing = _text(row.get("notes"))
    if note not in existing:
        row["notes"] = (existing + " | " + note).strip(" |")


def _reference_changed(previous: dict[str, Any], current: dict[str, Any]) -> bool:
    fields = (
        "reference_unit_rate_low", "reference_unit_rate", "reference_unit_rate_high", "reference_price_unit",
        "reference_price_source_type", "reference_price_document", "reference_price_year",
        "reference_price_url", "reference_price_page_or_code", "reference_price_evidence",
        "reference_price_scope", "reference_includes_material", "reference_includes_labor",
        "reference_includes_equipment",
    )
    return any(_text(previous.get(field)) != _text(current.get(field)) for field in fields)


def apply_owner_verified_reference_rates(
    edited_rows: list[dict[str, Any]],
    previous_rows: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Apply rates only after explicit Owner verification; retain reference provenance.

    A changed reference invalidates a prior approval. A manually changed effective
    rate remains a manual override and is not overwritten by the reference rate.
    """
    previous_by_code = {
        _text(row.get("item_code")): dict(row)
        for row in (previous_rows or []) if _text(row.get("item_code"))
    }
    out: list[dict[str, Any]] = []
    warnings: list[str] = []

    for original in edited_rows or []:
        row = dict(original)
        code = _text(row.get("item_code"))
        previous = previous_by_code.get(code, {})
        prior_status = _text(previous.get("reference_price_verification_status")) or _PENDING
        status = _text(row.get("reference_price_verification_status")) or _PENDING
        prior_source = _text(previous.get("price_source"))
        effective_fields = ("unit_cost_low", "unit_cost", "unit_cost_high")
        effective_changed = any(_num(row.get(k)) != _num(previous.get(k)) for k in effective_fields) if previous else False

        # An existing manual override must not be replaced on later reruns.
        if prior_source.lower().startswith("override manual pengguna"):
            out.append(row)
            continue

        # A user-edited effective cost always wins, including when the same
        # interaction also changes the verification selectbox.
        if effective_changed and status == _APPROVED and previous:
            row["price_source"] = "Override manual pengguna"
            _append_note(row, "Harga efektif diubah Owner; override manual diprioritaskan daripada referensi AI.")
            out.append(row)
            continue

        # Any modification to an approved reference invalidates that approval.
        if prior_status == _APPROVED and _reference_changed(previous, row):
            row["reference_price_verification_status"] = _PENDING
            if prior_source.startswith(_EXTERNAL_PREFIX):
                row["unit_cost_low"] = None
                row["unit_cost"] = None
                row["unit_cost_high"] = None
                row["price_source"] = "Rujukan berubah — menunggu verifikasi Owner"
            _append_note(row, "Detail referensi harga berubah; persetujuan Owner dibatalkan dan perlu diperiksa ulang.")
            warnings.append(f"{row.get('work_item') or code}: referensi berubah sehingga status verifikasi direset.")
            out.append(row)
            continue

        # Reverting approval should not silently retain an externally adopted rate.
        if prior_status == _APPROVED and status != _APPROVED and prior_source.startswith(_EXTERNAL_PREFIX):
            row["unit_cost_low"] = None
            row["unit_cost"] = None
            row["unit_cost_high"] = None
            row["price_source"] = "Referensi eksternal tidak lagi disetujui"
            row = apply_regional_screening_rates([row])[0]
            _append_note(row, "Persetujuan referensi eksternal dicabut; harga efektif kembali ke Pricebook PFMS bila tersedia.")
            out.append(row)
            continue

        if status == _APPROVED:
            rate = _num(row.get("reference_unit_rate"))
            source_type = _text(row.get("reference_price_source_type"))
            document = _text(row.get("reference_price_document"))
            evidence = _text(row.get("reference_price_evidence"))
            page_or_code = _text(row.get("reference_price_page_or_code"))
            source_url = _text(row.get("reference_price_url"))
            reference_unit = _text(row.get("reference_price_unit"))
            work_unit = _text(row.get("unit"))
            official = source_type in {"SSH resmi — material", "HSPK resmi — pekerjaan", "AHSP — analisis turunan"}
            missing = []
            if rate is None:
                missing.append("harga dasar tidak positif")
            if not reference_unit:
                missing.append("satuan harga referensi belum diisi")
            elif _unit_key(reference_unit) != _unit_key(work_unit):
                missing.append(f"satuan referensi {reference_unit} tidak sama dengan satuan BoQ {work_unit}")
            if source_type == "SSH resmi — material":
                scope_text = (" " + _text(row.get("work_item")) + " " + _text(row.get("reference_price_scope")) + " ").lower()
                if not any(token in scope_text for token in ("material", "bahan", "pengadaan")):
                    missing.append("SSH material-only tidak boleh langsung menjadi harga pekerjaan terpasang; pisahkan baris pengadaan material")
                if _text(row.get("reference_includes_material")).lower() not in {"ya", "yes", "termasuk"}:
                    missing.append("cakupan material pada SSH belum dinyatakan termasuk")
            if not source_type or source_type == "Tidak tersedia":
                missing.append("jenis sumber belum dipilih")
            if not document:
                missing.append("dokumen/penyedia sumber belum dicatat")
            if len(_text(row.get("reference_price_scope"))) < 8:
                missing.append("cakupan dan batas penggunaan harga referensi belum dijelaskan")
            for flag, label in (("reference_includes_material", "material"), ("reference_includes_labor", "upah"), ("reference_includes_equipment", "alat")):
                if _text(row.get(flag)).lower() not in {"ya", "tidak", "yes", "no"}:
                    missing.append(f"status termasuk {label} belum dinyatakan Ya/Tidak")
            if len(evidence) < 12:
                missing.append("kutipan bukti harga belum dicantumkan")
            elif rate is not None and not _rate_matches_evidence(rate, evidence):
                missing.append("nominal harga dasar tidak cocok dengan kutipan bukti Rp")
            if official and not _text(row.get("reference_price_year")):
                missing.append("tahun/periode dokumen resmi belum dicantumkan")
            if official and not source_url:
                missing.append("URL dokumen resmi belum dicantumkan")
            if official and not page_or_code:
                missing.append("halaman/kode item belum dicantumkan")
            low_candidate = _num(row.get("reference_unit_rate_low"))
            high_candidate = _num(row.get("reference_unit_rate_high"))
            if rate is not None and low_candidate is not None and low_candidate > rate:
                missing.append("harga rendah referensi lebih tinggi daripada harga dasar")
            if rate is not None and high_candidate is not None and high_candidate < rate:
                missing.append("harga atas referensi lebih rendah daripada harga dasar")
            if low_candidate is not None and high_candidate is not None and low_candidate > high_candidate:
                missing.append("rentang harga referensi terbalik")
            if missing:
                row["reference_price_verification_status"] = _PENDING
                _append_note(row, "Harga referensi belum diterapkan: " + "; ".join(missing) + ".")
                warnings.append(f"{row.get('work_item') or code}: belum dapat menerapkan harga referensi ({'; '.join(missing)}).")
                out.append(row)
                continue

            # Explicit Owner approval is the only gate that transfers an
            # external reference into the effective project cost fields.
            low = _num(row.get("reference_unit_rate_low")) or rate
            high = _num(row.get("reference_unit_rate_high")) or rate
            row["unit_cost_low"] = int(round(low))
            row["unit_cost"] = int(round(rate))
            row["unit_cost_high"] = int(round(high))
            row["price_source"] = f"{_EXTERNAL_PREFIX} {source_type}"
            _append_note(row, "Harga referensi diterapkan ke RAB setelah Owner menyatakan sumber dan scope sudah diperiksa.")
        out.append(row)

    # Approved external rates are treated like deliberate manual locks so the
    # regional catalogue cannot overwrite a price explicitly accepted by Owner.
    return apply_regional_screening_rates(out), warnings
