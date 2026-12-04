# PFMS V1.0.30.5 — ChatGPT Direct Intake & Price Reference Sync

V1.0.30.5 upgrades the initial-analysis intake so that ChatGPT can produce a canonical JSON block which Python validates directly. When the marker pair `<<<PFMS_V1.0.30.5_DATA_START>>>` / `<<<PFMS_V1.0.30.5_DATA_END>>>` is present, the parser validates the JSON locally and does not invoke Gemini. The existing Gemini narrative fallback remains available for legacy workflows when no canonical block is present.

## Main changes
- Added canonical ChatGPT structured-payload detection, JSON validation, parser cache namespace, and direct mapping into the existing Step 1–4 flow.
- Added auction bid method and payment-deadline mapping.
- Expanded survey schema for building age, visual structure assessment, interior notes, utility status, flood history, occupancy claim, and inspection source. AI does not confirm structural clearance.
- Expanded BoQ schema/editor with external unit-rate reference fields, including a separate source-price unit, source document/year/URL/page-code/evidence, scope, and included material/labor/equipment flags.
- External rates remain reference-only by default. An Owner action (`Terverifikasi Owner`) is required before a rate can become an effective RAB unit cost. The source rate must match the BoQ unit, the cited Rp amount must match the reference base rate, material/labor/equipment inclusion must be explicit, and official rates need year/document/URL/page-code. SSH material-only references cannot be applied directly as installed-work rates. Changed references invalidate previous approval; manual cost overrides remain protected.
- Reports show external reference data and its Owner verification status separately from effective unit costs.
- Added ChatGPT prompt template for screenshot-first KPKNL analysis and coordinate-based research, with an exact JSON contract for PFMS.

## Financial governance
ChatGPT must not calculate or set effective `unit_cost`, approve official rates, set hard-stop confirmation, or decide GO/NO-GO. Python remains the source of truth for pricing, RAB totals, capital, ROI, stress tests, Monte Carlo, and MAO. Owner remains the final decision maker.

## Compatibility
- Upgrade target: V1.0.30.4.
- Existing Google Sheets tabs/headers remain in place; no new sheet migration is required by V1.0.30.5.
- Legacy narrative-only input may still use the Gemini fallback when credentials are available.
- Canonical ChatGPT JSON bypasses Gemini and is validated directly by Python.
