# PFMS V1.0.30.3 — Release & Upgrade Guide

## Upgrade from V1.0.30.2
1. Back up the GitHub repository and Google Sheets workbook.
2. Upload the contents of `PFMS_V1.0.30.3_PATCH_ONLY.zip` while preserving relative folders, or replace the source tree with the full-source ZIP.
3. Do not upload or overwrite `.streamlit/secrets.toml`, service-account credentials, or local `.env` files.
4. Deploy and allow the app to initialize the additive Google Sheets schema. It creates `INITIAL_ANALYSIS_INTAKES` and `AUCTION_EVENTS`, and appends the four new Risk Register columns. Existing data rows are not deleted or re-keyed.
5. Confirm the app displays V1.0.30.3.

## Staging smoke test
1. Load an existing saved property. Confirm its Property ID remains unchanged.
2. Verify auction/legal, possession, interior, access, physical condition, facade AI text, Owner-edited facade text, survey notes, structure fields, and location context are restored. Open the saved document/photo register and confirm Drive links where available.
3. Verify Comparable, Risk Register, and BoQ tables contain their saved rows and edits. Check Risk Register discount, holding delay, impact basis and hard-stop fields.
4. Open the Unified Initial Analysis expander. Confirm exact source text and Preview are loaded for the latest linked intake. Switch to an earlier archived intake; confirm that only the source/Preview changes. Confirm Step 1–4 values do not change until Apply is clicked.
5. Save the analysis. Confirm a new `analysis_id` and content-addressed `intake_id` are written while the original `property_id` is retained. Confirm an `auction_event_id` is created when auction date or URL is available.
6. Re-run analysis for the same auction date/time; confirm the `auction_event_id` stays the same while `analysis_id` changes. Change the auction date for a later relisting; confirm a new `auction_event_id` is recorded under the same `property_id`.
7. Start a new object with the same certificate number, exact auction URL, or matching unit/address. Confirm PFMS blocks a new analysis and prompts the Owner to load the existing Property ID.
8. Test a different house in the same complex. Confirm name/complex similarity alone does not trigger a duplicate block.
9. Check the `INITIAL_ANALYSIS_INTAKES` sheet and `AUCTION_EVENTS` sheet for source hash, model/schema, apply status, payload and links to property/analysis IDs.

## Important migration note
Existing properties and historical analyses are not auto-rewritten. Original binary documents/photos are listed in the document register but can only be opened if they were successfully stored in Drive; setting `DRIVE_FOLDER_ID` is required for new uploads to be archived there. V1.0.30.2 records without a linked `INITIAL_ANALYSIS_INTAKES` row can still load their structured inputs, but exact source text/Preview can only be restored if it was persisted elsewhere. Do not delete or merge duplicate Property IDs manually; reconcile related histories and child records first.

## External integration checks
Local tests do not prove live Gemini, Google Sheets permissions, or Streamlit deployment behavior. Validate those in staging using your deployed secrets and workbook before production use.
