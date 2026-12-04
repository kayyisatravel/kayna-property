"""Conservative duplicate detection for physical-property identity."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit


def _normalise_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def _normalise_code(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").strip().lower())


def _normalise_url(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
        if not parsed.scheme or not parsed.netloc:
            return _normalise_text(raw)
        path = parsed.path.rstrip("/")
        return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, "", ""))
    except Exception:
        return _normalise_text(raw)


def _payload(row: dict[str, Any]) -> dict[str, Any]:
    value = row.get("payload") or row.get("payload_json") or {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            value = {}
    return value if isinstance(value, dict) else {}


def _property_data(row: dict[str, Any]) -> dict[str, Any]:
    payload = _payload(row)
    input_data = payload.get("input_data") if isinstance(payload.get("input_data"), dict) else {}
    latest = payload.get("latest_analysis") if isinstance(payload.get("latest_analysis"), dict) else {}
    return (
        input_data.get("property") if isinstance(input_data.get("property"), dict)
        else latest.get("property") if isinstance(latest.get("property"), dict)
        else payload.get("property") if isinstance(payload.get("property"), dict)
        else {}
    )


def property_identity_match(candidate: dict[str, Any], existing: dict[str, Any]) -> dict[str, str] | None:
    """Return a match only on strong identifying evidence, never name alone."""
    old = _property_data(existing)
    old = {**existing, **old}

    candidate_certificate = _normalise_code(candidate.get("certificate_no"))
    old_certificate = _normalise_code(old.get("certificate_no"))
    candidate_certificate_type = _normalise_text(candidate.get("certificate_type"))
    old_certificate_type = _normalise_text(old.get("certificate_type"))
    if candidate_certificate and old_certificate and candidate_certificate == old_certificate:
        if not candidate_certificate_type or not old_certificate_type or candidate_certificate_type == old_certificate_type:
            return {"match_basis": "Nomor sertifikat cocok", "match_strength": "HIGH"}

    candidate_url = _normalise_url(candidate.get("auction_url"))
    old_url = _normalise_url(old.get("auction_url"))
    if candidate_url and old_url and candidate_url == old_url:
        return {"match_basis": "URL lelang objek cocok", "match_strength": "HIGH"}

    candidate_lot = _normalise_code(candidate.get("lot_code"))
    old_lot = _normalise_code(old.get("lot_code") or existing.get("lot_code"))
    candidate_address = _normalise_text(candidate.get("address"))
    old_address = _normalise_text(old.get("address") or existing.get("address"))
    if candidate_lot and old_lot and candidate_lot == old_lot and candidate_address and old_address and candidate_address == old_address:
        return {"match_basis": "Kode lot dan alamat lengkap cocok", "match_strength": "HIGH"}

    # Some auction inputs do not have a separate lot_code field. A complete,
    # identical, unit-specific address (contains digits) plus the exact object
    # name is a conservative fallback. Name alone or housing-complex alone is
    # intentionally insufficient because multiple houses share those labels.
    candidate_name = _normalise_text(candidate.get("name"))
    old_name = _normalise_text(old.get("name") or existing.get("name"))
    address_has_unit_number = bool(re.search(r"\d", candidate_address))
    if (
        candidate_address
        and old_address
        and candidate_address == old_address
        and address_has_unit_number
        and candidate_name
        and old_name
        and candidate_name == old_name
    ):
        return {"match_basis": "Alamat spesifik dan nama unit cocok", "match_strength": "HIGH"}

    return None


def find_property_identity_matches(candidate: dict[str, Any], properties: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Find potential existing physical assets using high-confidence keys."""
    matches: list[dict[str, Any]] = []
    for row in properties or []:
        if not isinstance(row, dict):
            continue
        match = property_identity_match(candidate, row)
        if match:
            matches.append({
                "property_id": str(row.get("property_id") or ""),
                "name": str(row.get("name") or _property_data(row).get("name") or ""),
                "lot_code": str(row.get("lot_code") or _property_data(row).get("lot_code") or ""),
                "address": str(row.get("address") or _property_data(row).get("address") or ""),
                "decision_status": str(row.get("decision_status") or ""),
                **match,
            })
    matches.sort(key=lambda item: (item.get("match_strength") != "HIGH", item.get("property_id", "")))
    return matches


def build_auction_event_id(property_id: str, property_data: dict[str, Any] | None) -> str:
    """Build a stable ID for one auction event of a physical property.

    Re-analysing the same auction date/office/seller retains its event ID even
    when the analysis or asking limit changes. A later auction date creates a
    new event. If date is missing, an exact auction URL is the fallback key.
    Without either, return an empty ID rather than inventing event identity.
    """
    data = property_data or {}
    pid = str(property_id or "").strip()
    auction_date = str(data.get("auction_date") or "").strip()[:10]
    auction_time = _normalise_text(data.get("auction_time"))
    auction_url = _normalise_url(data.get("auction_url"))
    if not pid:
        return ""
    if auction_date:
        # Office/seller text can be corrected without creating a new event.
        # Date + time identifies the event; a different relisting date is new.
        identity = "|".join((pid, auction_date, auction_time))
    elif auction_url:
        identity = "|".join((pid, auction_url))
    else:
        return ""
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16].upper()
    return f"AUC-{digest}"
