"""Potential duplicate listing detection; flags only, never auto-deletes data."""
from __future__ import annotations

import re
from typing import Any

from .utils import to_float, normalize_text


def _tokens(value: Any) -> set[str]:
    text = normalize_text(value)
    words = {x for x in re.split(r"[^a-z0-9]+", text) if len(x) > 1}
    stop = {"perum", "perumahan", "rumah", "dijual", "jl", "jalan", "blok", "no", "nomor", "sidoarjo", "kabupaten"}
    return words - stop


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, len(a | b))


def _relative_gap(a: float, b: float) -> float:
    if a <= 0 or b <= 0:
        return 1.0
    return abs(a - b) / max(a, b)


def _distance_km(a: dict[str, Any], b: dict[str, Any]) -> float | None:
    try:
        lat1, lon1 = float(a.get("latitude")), float(a.get("longitude"))
        lat2, lon2 = float(b.get("latitude")), float(b.get("longitude"))
    except (TypeError, ValueError):
        return None
    from math import asin, cos, radians, sin, sqrt
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    hav = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(max(0.0, min(1.0, hav))))


def detect_potential_duplicate_comparables(comparables: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    rows = [dict(x) for x in (comparables or []) if isinstance(x, dict)]
    flagged: list[dict[str, Any]] = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a, b = rows[i], rows[j]
            reasons: list[str] = []
            id_a = normalize_text(a.get("underlying_property_id"))
            id_b = normalize_text(b.get("underlying_property_id"))
            if id_a and id_b and id_a == id_b:
                reasons.append("underlying_property_id sama")
            url_a, url_b = normalize_text(a.get("source_url")), normalize_text(b.get("source_url"))
            if url_a and url_b and url_a == url_b:
                reasons.append("URL listing sama")
            name_similarity = _jaccard(_tokens(a.get("name")), _tokens(b.get("name")))
            address_similarity = _jaccard(_tokens(a.get("address")), _tokens(b.get("address")))
            distance = _distance_km(a, b)
            land_gap = _relative_gap(to_float(a.get("land_area")), to_float(b.get("land_area")))
            building_gap = _relative_gap(to_float(a.get("building_area")), to_float(b.get("building_area")))
            price_gap = _relative_gap(to_float(a.get("price")), to_float(b.get("price")))
            same_dimensions = land_gap <= 0.05 and (building_gap <= 0.10 or to_float(a.get("building_area")) <= 0 or to_float(b.get("building_area")) <= 0)
            similar_price = price_gap <= 0.12
            if address_similarity >= 0.75 and same_dimensions and similar_price:
                reasons.append("alamat dan dimensi sangat mirip, harga berdekatan")
            elif distance is not None and distance <= 0.10 and same_dimensions and similar_price:
                reasons.append("koordinat ≤100 m, dimensi dan harga berdekatan")
            elif name_similarity >= 0.85 and same_dimensions and similar_price:
                reasons.append("nama dan karakteristik listing sangat mirip")
            if reasons:
                flagged.append({
                    "row_a": i + 1,
                    "row_b": j + 1,
                    "name_a": str(a.get("name") or f"Listing {i + 1}"),
                    "name_b": str(b.get("name") or f"Listing {j + 1}"),
                    "reasons": reasons,
                    "distance_km": round(distance, 3) if distance is not None else None,
                    "review_required": True,
                    "note": "Kandidat duplikat; jangan dihapus otomatis. Owner perlu memeriksa foto, alamat, nomor rumah, atau agen.",
                })
    return flagged
