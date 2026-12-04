# PFMS V1.0.30.5 — Release Guide

## Upgrade
1. Back up the GitHub repository and Google Sheets database.
2. Upgrade from V1.0.30.4 using the Patch Only ZIP, preserving folder paths.
3. Do not replace `.streamlit/secrets.toml`, Gemini credentials, Google credentials, or Drive configuration.
4. Deploy to staging before production.

## ChatGPT intake workflow
1. Attach KPKNL screenshot(s), official auction attachment screenshots where available, and property photos if available to ChatGPT.
2. Enter the Owner-supplied target coordinate in the ChatGPT prompt template (decimal or DMS).
3. Use `PFMS_CHATGPT_PROMPT_TEMPLATE_V1.0.30.5.txt`. ChatGPT should browse for market/facility/price sources where available and return a readable report plus exactly one canonical JSON block.
4. Copy the entire answer (including both PFMS markers) into the PFMS Initial Analysis text field.
5. Click Parse. A canonical block is validated by local Python; no Gemini API call is made for that parse.
6. Review the Preview for Steps 1–4. Resolve conflicts and missing data. Click Apply only after review.
7. In Step 4, review each external price reference. Only explicitly changing verification status to `Terverifikasi Owner` applies a reference rate to the effective RAB, subject to required source evidence.
8. Recalculate and review totals/underwriting. Never treat a material-only SSH quote as an installed-work rate.

## Smoke tests
- Canonical valid JSON parses with no Gemini API key and shows `direct_json_validation`, `api_calls=0`.
- Malformed JSON or duplicate/missing markers fails closed without applying partial data.
- A screenshot-derived value not supported by the screenshot is null/conflict, not guessed.
- Coordinate values appear in both property and location.
- Comparable rows with no individual URL/price quote remain pending/excluded.
- External BoQ rates appear as references, not as effective unit costs.
- Owner approval applies only when required source fields exist; edits to the source invalidate approval.
- Step 1–4 Preview is reviewed before Owner applies.

## Scope / limitations
The JSON parser validates shape and internal quote/URL consistency. It does not independently open every external listing or certify the truth of a ChatGPT claim. Owner must review linked sources. Live Google Sheets, Google Drive, Gemini fallback, and Streamlit deployment are not certified by local unit tests.
