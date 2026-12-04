# PFMS V1.0.30.3 — Patch Notes

## Objective
Preserve the complete source-to-decision history for each property, prevent silent duplicate Property IDs, and reliably restore Owner-entered data when a saved property is loaded.

## Implemented
1. **Property identity governance**
   - Reuses the existing Property ID when the Owner loads a saved property for correction or re-analysis.
   - Blocks creation of a second Property ID when strong identity keys match an existing asset: certificate number, exact auction URL, lot + full address, or exact name + unit-specific address.
   - Does not use a name-only match and does not auto-merge existing records.
   - Adds a stable `auction_event_id` per auction/relisting event and persists event details in `AUCTION_EVENTS`. Re-analysis of the same date/time retains the event ID; a later date creates another event under the same physical `property_id`.
   - Reports show `property_id`, `auction_event_id`, and `analysis_id` together.

2. **Immutable Unified Initial Analysis archive**
   - New `INITIAL_ANALYSIS_INTAKES` worksheet, keyed by a content-addressed `intake_id` and linked to `property_id` + `auction_event_id` + `analysis_id`.
   - A changed extraction or reviewed-input snapshot under the same Analysis ID creates a new archive ID rather than overwriting the prior version; identical saves remain idempotent.
   - Stores exact pasted source text and SHA-256, parser cache key, complete Gemini extraction, Preview for Steps 1–4, comparables, risks, BoQ, evidence, conflicts, missing/unverified data, and validation warnings.
   - Stores whether the Owner applied the extraction, apply timestamp/mode/warnings, and the Owner-reviewed operational input snapshot used for the underwriting run.
   - Prior intake versions can be selected when a property is loaded. Switching versions loads the archived source and Preview only; Step 1–4 operational fields are not replaced until the Owner explicitly clicks Apply.

3. **Form persistence and restoration**
   - Captures editable `na_*` values in the property input snapshot, including editor table rows and future compatible form fields.
   - Excludes binary uploads, widget internals, pickers, and transient action buttons.
   - Shows the saved document/photo register when a property is loaded. Original binary files are available only when they were successfully archived to Google Drive; the Streamlit uploader itself is not re-populated automatically.
   - Restores the Owner-edited facade, AI facade text separately, survey notes, location context, building age, Owner visual structure assessment, structure notes, legal verification fields, Risk Register and renovation/comparable editors.
   - Restores a location-intelligence snapshot with its engine version and timestamp; it is historical output, not independent external verification.
   - Corrects decimal restoration for old records that do not have a generic form snapshot.

4. **Risk Register persistence**
   - Adds trailing columns for exit-price discount, holding delay, impact basis and hard-stop confirmation, with full row data preserved in the payload.

## Data compatibility and limitations
- Google Sheets migration is additive. Existing `PROPERTIES`, `ANALYSIS_HISTORY`, `SURVEYS`, `COMPARABLES`, `COST_ESTIMATES` and other records are not replaced. The app creates `INITIAL_ANALYSIS_INTAKES` and `AUCTION_EVENTS` tabs and appends Risk Register columns.
- The new intake archive is written when the Owner saves the analysis. Parsing alone does not create an immutable property-linked analysis archive.
- Existing V1.0.30.2 records without a stored intake archive may retain structured applied inputs and a parser-cache entry, but the exact pasted source cannot be reconstructed if it was never persisted.
- Previously uploaded PDFs/photos appear in the archived-document register. Binary content opens only when Drive upload succeeded and a link was recorded; metadata/hash alone cannot recreate the file.
- Duplicate detection blocks a new analysis and prompts the Owner to load an existing Property ID. It intentionally does not merge two already-existing duplicate records automatically.
- Underwriting calculations remain Python-owned. Gemini is limited to extraction and narrative interpretation.

## Files changed
See `PFMS_V1.0.30.3_PATCH_MANIFEST.txt` for the exact changed-file list and SHA-256 digests.
