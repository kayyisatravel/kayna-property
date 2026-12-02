"""Deterministic extraction of Owner-reported location context for underwriting.

This module does not geocode, verify third-party facts, score a neighbourhood, or
invent price/time multipliers. It extracts reviewable signals from the existing
Owner note and links potential location risks to the editable Risk Register.
Numeric exit discounts and holding delays are used only when the Owner enters
those values against a risk with a written impact basis.
"""
from __future__ import annotations

import re
from typing import Any

from .utils import to_float


RISK_RULES: tuple[dict[str, Any], ...] = (
    {
        "id": "FLOOD_DRAINAGE",
        "title": "Banjir, genangan, rob, atau drainase",
        "category": "Lingkungan",
        "priority": "HIGH",
        "patterns": (
            r"\bbanjir\w*\b", r"\bgenangan\w*\b", r"\brob\b",
            r"\bterendam\w*\b", r"\bair (?:masuk|meluap|menggenang)\b",
            r"\bbekas (?:banjir|air|genangan)\b",
            r"\b(?:drainase|afvoer|saluran air)\b.{0,45}\b(?:buruk|tersumbat|dangkal|sempit|meluap|kurang|tidak lancar|bermasalah|perlu diperiksa|perlu dicek)\b",
        ),
        "aliases": ("banjir", "genangan", "rob", "afvoer", "drainase", "saluran air", "terendam"),
        "suggested_risk": "Riwayat banjir/genangan/rob atau masalah drainase lingkungan",
        "mitigation": "Verifikasi riwayat kejadian kepada beberapa warga/RT; periksa elevasi lantai dan jalan, drainase, bekas air, serta dokumentasi saat/ setelah hujan deras.",
    },
    {
        "id": "HEAVY_TRAFFIC",
        "title": "Truk besar, kemacetan, atau bottleneck",
        "category": "Pasar/Lokasi",
        "priority": "MEDIUM",
        "patterns": (r"\btruk(?:\s+besar)?\b", r"\bkendaraan berat\b", r"\bbottleneck\b", r"\bmacet\w*\b", r"\bkemacetan\w*\b", r"\bantrean kendaraan\b"),
        "aliases": ("truk", "kendaraan berat", "bottleneck", "macet", "kemacetan", "antrean kendaraan"),
        "suggested_risk": "Lalu lintas kendaraan berat/kemacetan memengaruhi kenyamanan akses",
        "mitigation": "Uji akses pada jam sibuk dan jam normal; catat frekuensi truk, kebisingan, keselamatan, dan alternatif akses.",
    },
    {
        "id": "ACCESS_CONSTRAINT",
        "title": "Keterbatasan akses jalan atau parkir",
        "category": "Pasar/Lokasi",
        "priority": "MEDIUM",
        "patterns": (r"\bgang\b", r"\bjalan sempit\b", r"\bakses terbatas\b", r"\bakses sulit\b", r"\bjalan rusak\b", r"\bparkir terbatas\b", r"\bhanya (?:cukup )?satu mobil\b", r"\btidak bisa papasan\b", r"\btidak ada akses\b"),
        "aliases": ("gang", "jalan sempit", "akses terbatas", "akses sulit", "jalan rusak", "parkir terbatas", "satu mobil"),
        "suggested_risk": "Akses jalan/parkir membatasi segmen calon pembeli",
        "mitigation": "Ukur lebar jalan efektif, uji papasan kendaraan, parkir, akses darurat, dan bandingkan dengan rumah substitusi.",
    },
)

FACILITY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("transportasi", ("tol", "pintu tol", "gerbang tol", "stasiun", "halte", "terminal", "angkutan umum", "bypass")),
    ("pendidikan", ("sekolah", "sd ", "smp", "sma", "smk", "kampus", "universitas")),
    ("kesehatan", ("rumah sakit", "rsud", "klinik", "puskesmas", "apotek")),
    ("perdagangan", ("pasar", "minimarket", "indomaret", "alfamart", "supermarket", "mall", "mal", "pusat belanja")),
    ("sosial_keagamaan", ("masjid", "musala", "mushola", "tempat ibadah")),
    ("industri_logistik", ("kawasan industri", "pergudangan", "gudang", "logistik", "pabrik", "kawasan pergudangan")),
)

BUYER_SIGNAL_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("pekerja_industri_logistik", ("pekerja industri", "karyawan pabrik", "buruh pabrik", "pekerja logistik", "karyawan logistik", "karyawan kawasan industri")),
    ("keluarga_pembeli_pertama", ("keluarga muda", "keluarga pembeli pertama", "pembeli rumah pertama", "first home", "first-time buyer", "rumah pertama")),
    ("komuter", ("komuter", "pekerja komuter", "akses ke surabaya", "akses ke kota")),
)

INFRASTRUCTURE_PATTERNS = (
    r"\bpeninggian jalan\b", r"\bpelebaran jalan\b", r"\bpembangunan jalan\b",
    r"\bjalan baru\b", r"\bbypass\b", r"\bproyek infrastruktur\b",
    r"\bpembangunan (?:tol|stasiun|jembatan)\b", r"\bperbaikan jalan\b",
)

AREA_CHARACTER_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("urban", ("perkotaan", "pusat kota", "urban")),
    ("peri_urban_suburban", ("suburban", "peri-urban", "pinggiran kota", "kawasan pinggiran")),
    ("rural_village", ("perdesaan", "pedesaan", "perkampungan", "area persawahan", "kawasan sawah", "sawah")),
    ("residential_cluster", ("perumahan", "cluster", "kompleks perumahan", "perumahan tertata")),
    ("industrial_logistics", ("kawasan industri", "pergudangan", "kawasan logistik", "zona industri")),
    ("mixed_use", ("campuran perumahan", "mixed use", "mixed", "campuran komersial", "campuran kawasan", "campuran")),
)

_DISTANCE_RE = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?)\s*(?P<unit>kilometer|kilometre|km|meter|metre|m)\b",
    re.IGNORECASE,
)
_TIME_RE = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?)\s*(?P<unit>menit|min|jam|hours?|hrs?)\b",
    re.IGNORECASE,
)


def _segments(note: str) -> list[str]:
    raw = str(note or "").replace("\r", "\n")
    parts = re.split(r"[\n;]+|(?<=[!?])\s+|(?<=[a-zA-Z)])\.\s+", raw)
    return [re.sub(r"\s+", " ", item).strip(" \t-•") for item in parts if item.strip(" \t-•")]



def _parse_numeric_range(raw: str) -> tuple[float, float]:
    parts = re.split(r"\s*[-–]\s*", str(raw).strip())
    values = [float(item.replace(",", ".")) for item in parts if item]
    if not values:
        return 0.0, 0.0
    if len(values) == 1:
        return values[0], values[0]
    return min(values[0], values[1]), max(values[0], values[1])


def _nearby_proximity_metrics(note: str, start: int, end: int, radius: int = 90) -> list[dict[str, Any]]:
    """Read explicit distances/times after a facility name, bounded by the next facility."""
    left = max(0, start - 20)
    right = min(len(note), end + radius)
    # Do not attribute the following facility's distance/time to this one.
    next_facility_positions = []
    for _, terms in FACILITY_RULES:
        for term in terms:
            match = re.search(re.escape(term), note[end:right], flags=re.IGNORECASE)
            if match:
                next_facility_positions.append(end + match.start())
    if next_facility_positions:
        right = min(right, min(next_facility_positions))
    # A clause boundary closes the evidence window (decimal commas are safe).
    for match in re.finditer(r"[;\n.!?]", note[end:right]):
        right = min(right, end + match.start())
        break
    context = note[left:right]
    search_start = end - left
    search_text = context[search_start:]
    candidates: list[tuple[int, dict[str, Any]]] = []
    for kind, regex in (("distance", _DISTANCE_RE), ("travel_time", _TIME_RE)):
        for match in regex.finditer(search_text):
            value_low, value_high = _parse_numeric_range(match.group("value"))
            unit = match.group("unit").lower()
            if kind == "distance":
                normalized_factor = 1000.0 if unit.startswith("k") else 1.0
                normalized_unit = "meter"
                normalized_key = "normalized_m"
            else:
                normalized_factor = 60.0 if unit.startswith(("j", "h")) else 1.0
                normalized_unit = "minute"
                normalized_key = "normalized_minutes"
            payload = {
                "type": kind,
                "raw": match.group(0),
                "value_low": value_low,
                "value_high": value_high,
                "unit": unit,
                "normalized_unit": normalized_unit,
                "association_status": "ADJACENT_OWNER_NOTE_TEXT_NOT_ROUTE_VERIFIED",
            }
            payload[f"{normalized_key}_low"] = round(value_low * normalized_factor, 2)
            payload[f"{normalized_key}_high"] = round(value_high * normalized_factor, 2)
            candidates.append((match.start(), payload))
    chosen: list[dict[str, Any]] = []
    for kind in ("distance", "travel_time"):
        same_kind = [(position, item) for position, item in candidates if item["type"] == kind]
        if same_kind:
            chosen.append(min(same_kind, key=lambda item: item[0])[1])
    return chosen


def _facility_mentions(note: str) -> list[dict[str, Any]]:
    facilities: list[dict[str, Any]] = []
    for category, terms in FACILITY_RULES:
        mentions: list[dict[str, Any]] = []
        matches = []
        for term in terms:
            for match in re.finditer(re.escape(term), note, flags=re.IGNORECASE):
                matches.append((term, match))
        for term, match in matches:
            if any(
                other_match.start() <= match.start() and other_match.end() >= match.end()
                and len(other_term) > len(term)
                for other_term, other_match in matches
            ):
                continue
            for_match_start, for_match_end = match.start(), match.end()
            left = max(0, for_match_start - 75)
            right = min(len(note), for_match_end + 75)
            mentions.append({
                    "term": term,
                    "source_snippet": re.sub(r"\s+", " ", note[left:right]).strip(),
                    "proximity_metrics": _nearby_proximity_metrics(note, for_match_start, for_match_end),
                })
        if mentions:
            unique: list[dict[str, Any]] = []
            seen: set[tuple[str, str]] = set()
            for item in mentions:
                identity = (item["term"], item["source_snippet"])
                if identity not in seen:
                    seen.add(identity)
                    unique.append(item)
            facilities.append({
                "category": category,
                "mentioned_terms": list(dict.fromkeys(x["term"] for x in unique)),
                "mentions": unique[:20],
                "proximity_evidence": [
                    {"term": x["term"], **metric}
                    for x in unique for metric in x["proximity_metrics"]
                ],
                "evidence_status": "OWNER_NOTE_ONLY",
            })
    return facilities


def _area_character_signals(segments: list[str]) -> list[dict[str, Any]]:
    signals: list[dict[str, Any]] = []
    for characteristic, terms in AREA_CHARACTER_RULES:
        statements = [
            segment for segment in segments
            if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", segment, flags=re.IGNORECASE) for term in terms)
        ]
        if statements:
            signals.append({
                "characteristic": characteristic,
                "matched_terms": [term for term in terms if any(term in x.lower() for x in statements)],
                "owner_statements": list(dict.fromkeys(statements))[:5],
                "evidence_status": "OWNER_CLASSIFICATION_OR_OBSERVATION_NOT_INDEPENDENTLY_VERIFIED",
            })
    return signals


def _extract_owner_market_tier(note: str) -> str | None:
    match = re.search(
        r"\b(?:tier|kelas|klasifikasi)\s*(?:kawasan|lokasi|pasar)?\s*[:=–-]\s*([^;\n.!?]+)",
        str(note or ""), flags=re.IGNORECASE,
    )
    return match.group(1).strip(" .,:;-")[:120] if match else None

def _is_explicitly_negated(segment: str, match_start: int) -> bool:
    prefix = segment[max(0, match_start - 48):match_start].lower()
    # "tidak diketahui" is uncertainty, not evidence that the risk is absent.
    if re.search(r"\b(?:tidak diketahui|belum diketahui|belum terverifikasi|tidak ada data)\b", prefix):
        return False
    return bool(re.search(
        r"\b(?:tidak pernah(?: terjadi| ditemukan)?|belum pernah(?: terjadi| ditemukan)?|bebas(?: dari)?|"
        r"tidak ada(?: riwayat)?|belum ada(?: riwayat)?|tidak terdapat|"
        r"tidak terdampak|tidak ditemukan|bukan|nihil|tanpa riwayat)\b\s*$",
        prefix,
    ))


def _matched_segments(patterns: tuple[str, ...], segments: list[str]) -> list[str]:
    matches: list[str] = []
    for segment in segments:
        for pattern in patterns:
            found = re.search(pattern, segment, flags=re.IGNORECASE)
            if found and not _is_explicitly_negated(segment, found.start()):
                matches.append(segment)
                break
    return list(dict.fromkeys(matches))


def _verification_label(segment: str) -> str:
    lowered = segment.lower()
    if any(x in lowered for x in ("belum terverifikasi", "perlu diverifikasi", "katanya", "informasi warga", "menurut warga", "dengar dari")):
        return "OWNER_REPORTED_UNVERIFIED"
    if any(x in lowered for x in ("saya lihat", "saat survei", "hasil survei", "terlihat langsung", "sudah berlangsung")):
        return "OWNER_OBSERVED"
    if any(x in lowered for x in ("dokumen resmi", "surat resmi", "sumber resmi", "url:", "http://", "https://", "pemda", "dinas perhubungan", "bina marga")):
        return "OWNER_CITES_SOURCE_NOT_INDEPENDENTLY_CHECKED"
    return "OWNER_REPORTED_UNVERIFIED"


def _find_linked_risk(rule: dict[str, Any], risks: list[dict[str, Any]]) -> tuple[int | None, dict[str, Any] | None]:
    aliases = tuple(x.lower() for x in rule["aliases"])
    for index, risk in enumerate(risks):
        desc = str(risk.get("risk_description") or risk.get("description") or "").lower()
        if desc and any(alias in desc for alias in aliases):
            return index + 1, risk
    return None, None


def extract_owner_location_intelligence(
    note: str,
    risk_register: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Extract location flags/facilities/persona signals without fabricating facts."""
    text = str(note or "").strip()
    segments = _segments(text)
    risks = list(risk_register or [])
    findings: list[dict[str, Any]] = []

    for rule in RISK_RULES:
        matched = _matched_segments(rule["patterns"], segments)
        if not matched:
            continue
        link_index, linked = _find_linked_risk(rule, risks)
        status = str((linked or {}).get("status") or "Open").strip().lower()
        resolved = status in {"resolved", "closed", "mitigated"}
        discount = max(0.0, min(50.0, to_float((linked or {}).get("exit_price_discount_pct")))) if linked else 0.0
        delay = max(0.0, min(36.0, to_float((linked or {}).get("holding_delay_months")))) if linked else 0.0
        basis = str((linked or {}).get("impact_basis") or "").strip() if linked else ""
        if resolved:
            impact_status = "RESOLVED_OR_MITIGATED"
        elif link_index is None:
            impact_status = "NOT_LINKED_TO_RISK_REGISTER"
        elif (discount > 0 or delay > 0) and not basis:
            impact_status = "QUANTIFICATION_MISSING_BASIS"
        elif discount > 0 or delay > 0:
            impact_status = "QUANTIFIED_WITH_OWNER_BASIS"
        elif basis:
            impact_status = "QUALITATIVE_ONLY_WITH_OWNER_BASIS"
        else:
            impact_status = "IMPACT_NOT_ASSESSED"

        requires_review = not resolved and (link_index is None or impact_status in {"QUANTIFICATION_MISSING_BASIS", "IMPACT_NOT_ASSESSED"})
        findings.append({
            "id": rule["id"],
            "title": rule["title"],
            "category": rule["category"],
            "priority": rule["priority"],
            "matched_owner_statements": matched[:6],
            "source_status": "OWNER_NOTE_ONLY",
            "verification_labels": list(dict.fromkeys(_verification_label(x) for x in matched)),
            "linked_risk_register_row": link_index,
            "linked_risk_description": (linked or {}).get("risk_description") if linked else None,
            "risk_status": (linked or {}).get("status") if linked else None,
            "exit_price_discount_pct": discount,
            "holding_delay_months": delay,
            "impact_basis": basis,
            "impact_status": impact_status,
            "requires_owner_review": requires_review,
            "suggested_risk_description": rule["suggested_risk"],
            "mitigation_guidance": rule["mitigation"],
        })

    lowered = text.lower()
    facilities = _facility_mentions(text)
    area_character_signals = _area_character_signals(segments)
    owner_market_tier = _extract_owner_market_tier(text)

    buyer_signals: list[dict[str, Any]] = []
    for persona, terms in BUYER_SIGNAL_RULES:
        found = [term for term in terms if term in lowered]
        if found:
            buyer_signals.append({"persona": persona, "mentioned_terms": found, "status": "OWNER_HYPOTHESIS_NOT_DEMAND_PROOF"})

    catalyst_segments = _matched_segments(INFRASTRUCTURE_PATTERNS, segments)
    infrastructure_catalysts = [
        {"statement": item, "source_status": _verification_label(item),
         "requires_source_check": _verification_label(item) != "OWNER_CITES_SOURCE_NOT_INDEPENDENTLY_CHECKED"}
        for item in catalyst_segments[:8]
    ]
    environmental_terms = [term for term in ("sawah", "pergudangan", "permukiman", "desa", "kawasan industri", "tambak", "perumahan") if term in lowered]

    unlinked_or_unassessed = [row for row in findings if row.get("requires_owner_review")]
    return {
        "status": "REVIEW_REQUIRED" if unlinked_or_unassessed else "EXTRACTED",
        "source": "survey.location_context (Owner-provided free text)",
        "owner_note_present": bool(text),
        "findings": findings,
        "unreviewed_findings": unlinked_or_unassessed,
        "facility_mentions": facilities,
        "area_character_signals": area_character_signals,
        "owner_market_tier": owner_market_tier,
        "owner_market_tier_evidence_status": "OWNER_CLASSIFICATION_NOT_INDEPENDENTLY_VERIFIED" if owner_market_tier else None,
        "buyer_persona_signals": buyer_signals,
        "environmental_context_terms": environmental_terms,
        "infrastructure_catalysts": infrastructure_catalysts,
        "numeric_price_or_dom_inference": False,
        "limitations": [
            "Ekstraksi deterministik dari catatan Owner; bukan verifikasi lapangan atau sumber pihak ketiga.",
            "Fasilitas dan persona adalah sinyal konteks, bukan bukti permintaan atau premium harga.",
            "Tidak ada diskon harga atau tambahan waktu otomatis dari teks bebas; kuantifikasi hanya berasal dari Risk Register yang diisi Owner beserta dasar dampaknya.",
        ],
    }


def apply_owner_risk_exit_adjustment(market: dict[str, Any], discount_pct: float) -> dict[str, Any]:
    """Apply the Owner-quantified, basis-backed active risk discount to exit indications.

    Raw market outputs are retained in ``pre_risk_adjustment`` for audit. Only
    published valuation fields consumed by underwriting are adjusted.
    """
    result = dict(market or {})
    discount = max(0.0, min(90.0, to_float(discount_pct)))
    factor = 1.0 - discount / 100.0
    numeric_keys = (
        "base_exit", "conservative_exit", "optimistic_exit", "market_range_low",
        "market_range_high", "comparable_base_exit",
    )
    summary_keys = (
        "value", "indicative_value", "conservative_value", "indicative_conservative_value",
        "optimistic_value", "market_range_low", "market_range_high",
    )
    before = {key: result.get(key) for key in numeric_keys if result.get(key) is not None}
    for key in ("fmv_as_is", "arv_after_repair", "land_exit_value", "as_is_market_detail"):
        value = result.get(key)
        if isinstance(value, dict):
            before[key] = dict(value)
    for key in numeric_keys:
        value = result.get(key)
        if value not in (None, "") and to_float(value) > 0:
            result[key] = round(to_float(value) * factor)
    for summary_key in ("fmv_as_is", "arv_after_repair", "land_exit_value"):
        summary = result.get(summary_key)
        if isinstance(summary, dict):
            updated = dict(summary)
            for key in summary_keys:
                value = updated.get(key)
                if value not in (None, "") and to_float(value) > 0:
                    updated[key] = round(to_float(value) * factor)
            result[summary_key] = updated
    detail = result.get("as_is_market_detail")
    if isinstance(detail, dict):
        updated = dict(detail)
        for key in ("base_exit", "conservative_exit", "optimistic_exit", "market_range_low", "market_range_high"):
            value = updated.get(key)
            if value not in (None, "") and to_float(value) > 0:
                updated[key] = round(to_float(value) * factor)
        result["as_is_market_detail"] = updated
    result["pre_risk_adjustment"] = before
    result["risk_register_exit_adjustment"] = {
        "applied": discount > 0,
        "discount_pct": round(discount, 4),
        "factor": round(factor, 6),
        "basis": "Owner-quantified Risk Register entries with a non-empty impact basis",
        "not_a_market_calibration": True,
    }
    if discount > 0:
        result.setdefault("quality_notes", []).append(
            f"Nilai exit setelah penyesuaian risiko Owner: diskon gabungan {discount:.2f}% diterapkan secara multiplikatif dari Risk Register yang memiliki dasar dampak. Nilai pasar mentah tersedia pada pre_risk_adjustment."
        )
    return result
