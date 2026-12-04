"""Immutable archive records for the unified initial-analysis intake."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def build_initial_analysis_intake_record(
    *,
    property_id: str,
    analysis_id: str,
    auction_event_id: str = "",
    created_at: str,
    session_state: Any,
    owner_reviewed_inputs: dict[str, Any],
) -> dict[str, Any] | None:
    """Build one append-only source/AI/Owner snapshot linked to an analysis.

    The exact pasted source, complete extraction, preview, and final reviewed
    inputs are kept together. Operational underwriting continues to use the
    separate Python-built ``owner_reviewed_inputs`` snapshot.
    """
    raw_text = str(session_state.get("na_initial_analysis_raw") or "")
    parsed = session_state.get("na_initial_analysis_parsed")
    parsed = parsed if isinstance(parsed, dict) else {}
    if not raw_text.strip() and not parsed:
        return None

    raw_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest() if raw_text else ""
    parsed_hash = str(parsed.get("source_hash") or "")
    source_hash = parsed_hash or raw_hash
    meta = session_state.get("na_initial_analysis_meta")
    meta = meta if isinstance(meta, dict) else {}
    payload = {
        "record_contract": "KAYNA_INITIAL_ANALYSIS_INTAKE_V1",
        "source": {
            "source_type": "owner_pasted_narrative",
            "raw_text": raw_text,
            "raw_text_sha256": raw_hash,
            "parser_cache_key": str(session_state.get("na_initial_analysis_cache_key") or ""),
        },
        "ai_extraction": parsed or None,
        "preview_snapshot": {
            "property": parsed.get("property", {}),
            "survey": parsed.get("survey", {}),
            "location": parsed.get("location", {}),
            "risks": parsed.get("risks", []),
            "comparable_candidates": parsed.get("comparable_candidates") or parsed.get("comparables", []),
            "unmapped_comparables": parsed.get("unmapped_comparables", []),
            "boq": parsed.get("boq", []),
            "valuation_guidance": parsed.get("valuation_guidance", {}),
            "buyer_demand": parsed.get("buyer_demand", {}),
            "evidence": parsed.get("evidence", []),
            "conflicts": parsed.get("conflicts", []),
            "missing_or_unverified": parsed.get("missing_or_unverified", []),
            "validation_warnings": parsed.get("validation_warnings", []),
            "general_notes": parsed.get("general_notes", []),
        },
        "owner_application": {
            "applied": bool(session_state.get("na_initial_analysis_applied", False)),
            "applied_at": str(session_state.get("na_initial_analysis_applied_at") or ""),
            "apply_mode": str(session_state.get("na_initial_analysis_apply_mode") or ""),
            "apply_warnings": session_state.get("na_initial_analysis_apply_warnings") or [],
            "meta_snapshot": meta,
            "reviewed_operational_inputs": owner_reviewed_inputs,
        },
    }
    # Content-address the intake to keep repeated identical saves idempotent
    # while preserving a new immutable version if source, extraction, or
    # Owner-reviewed operational inputs change under the same Analysis ID.
    intake_fingerprint = json.dumps(
        {
            "property_id": str(property_id or ""),
            "auction_event_id": str(auction_event_id or ""),
            "analysis_id": str(analysis_id or ""),
            "payload": payload,
        },
        ensure_ascii=False,
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )
    intake_suffix = hashlib.sha256(intake_fingerprint.encode("utf-8")).hexdigest()[:12].upper()
    return {
        "intake_id": f"INT-{intake_suffix}",
        "property_id": str(property_id or ""),
        "analysis_id": str(analysis_id or ""),
        "auction_event_id": str(auction_event_id or ""),
        "created_at": str(created_at or ""),
        "source_hash": source_hash,
        "schema_version": str(parsed.get("schema_version") or meta.get("schema_version") or ""),
        "model": str(parsed.get("model") or meta.get("model") or ""),
        "apply_status": "APPLIED" if bool(session_state.get("na_initial_analysis_applied", False)) else "NOT_APPLIED",
        "apply_mode": str(session_state.get("na_initial_analysis_apply_mode") or ""),
        "payload": payload,
    }
