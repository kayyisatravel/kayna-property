# PFMS V1.0.30 — Design Notes

## Architecture

`Owner narrative → Gemini structured extraction → Python normalization/evidence checks → review preview → Step 1–4 editors → Python underwriting`

## Separation of responsibilities

- **Gemini** extracts what is explicitly present in submitted text and returns a schema-constrained draft.
- **Python** validates numbers and units against evidence quotes, normalizes currencies/dates, classifies fields, rejects unsupported URL mappings, applies deterministic Pricebook rates, and merges rows.
- **Owner** reviews conflicts, approves whether to fill blanks or replace existing draft fields, verifies site/legal/occupancy details, and makes the final investment decision.

## Evidence constraints

- Reported asking prices are never promoted to verified transactions.
- Comparable rows need row-level quote and exact matching price before entering the validated editor.
- A source URL must be present in the submitted report, be within 300 characters of the exact row evidence, and have a domain consistent with the named platform. Otherwise URL mapping is manual.
- Facility distance and travel time are parsed from values attached to their own units. The source quote must support the same value; no route verification is implied.
- Risk severity remains qualitative unless the report supplies explicitly labeled numeric probability/impact and documented numeric financial/time effects.
- Occupancy, title validation, SKPT, disputes, and structural safety are not auto-confirmed.
- Owner/analyzer AS-IS and AFTER-REPAIR price ranges are stored as valuation guidance and do not overwrite Python FMV/ARV calculation outputs.

## Cache / privacy

- Cache key: SHA-256 over parser schema version, model and normalized report text hash.
- Up to 10 most recent extraction results are retained in session state.
- Permanent cache is stored in existing `DOCUMENTS` fields with extraction JSON and document hash.
- Raw narrative text is not persisted by this feature; structured extraction and field evidence quotes are persisted. Users should still avoid pasting unnecessary sensitive identifiers.
- Session cache entries are invalidated by schema/model changes through the cache key.

## Quota handling

One logical structured extraction call is made per cache miss. The shared Gemini client may retry transient failures up to two times (three attempts maximum); quota/rate-limit 429 is not retried. Usage metadata is shown only when returned by the API. Cache hits do not call Gemini.

## Storage / compatibility

- No Google Sheets schema/header changes.
- No new table or field in normalized sheet schemas; uses existing `DOCUMENTS.extraction_json` and existing property payload.
- No third-party dependency added.
- Existing official auction document parser and manual Step 1–4 editors remain available.
