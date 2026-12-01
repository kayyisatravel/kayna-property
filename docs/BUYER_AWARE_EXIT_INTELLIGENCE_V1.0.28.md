# Buyer-Aware Exit Intelligence — PFMS V1.0.28

## Objective

PFMS adds a compact demand-side interpretation layer without moving its core underwriting role to an external AI or a separate prompt workflow.

## Owner input contract

- Object coordinates: existing `property.latitude` and `property.longitude`.
- Nearby market listings: existing `comparables` table, with a practical target of about 10 unique properties.
- Location/facility context: optional `survey.location_context` text, kept to concise Owner observations and cited facts.
- Visible building condition: existing `survey.facade_description`, `survey.survey_notes` and survey photo archive.

No new Google Sheets worksheet/header is introduced. Location context is stored inside the existing survey JSON payload.

## Buyer-aware interpretation

Gemini receives:
- property coordinates and physical dimensions;
- Owner's location/facility/environment notes;
- visible-condition notes and survey notes;
- up to 10 valid comparable observations;
- Python's two strategy / six scenario outputs.

Gemini returns location positioning, plausible buyer segments, substitute-market interpretation and exit-strategy commentary. Claims must be separated into sourced facts, Owner statements, analytical hypotheses and unknowns. No unsupported distances, facilities, demographics, affordability or transaction prices may be invented.

## Exit strategy engine

The new `core/buyer_exit_engine.py` produces two distinct strategies:

### AS-IS

Removes refurbishment cost, unverified renovation allowance, renovation contingency, hidden-condition renovation reserve and renovation months. It retains possession/eviction cost and duration, legal delay, holding, marketing and project-level risk reserves.

### AFTER REPAIR

Uses the existing project RAB, unverified-scope allowance, contingency, hidden-condition reserve and renovation months.

Both strategies can contain:

- Fast: conservative/competitive exit price; marketing duration = 70% of Owner `selling_months` (minimum 0.5 months).
- Base: base exit price; marketing duration = Owner `selling_months`.
- Optimistic: available optimistic exit price; marketing duration = at least base + 2 months or 150% of base.

All scenario profits and ROI use `core.calculator.calculate_project`.

## Strategy-level financial diagnostics

Both strategies have their own bid reference, BEP/stress test and Monte Carlo-at-limit output. The existing full after-repair underwriting remains the primary classification path; AS-IS diagnostics are additional strategy comparisons and do not silently override Owner decision or the main decision engine.

## Model limitations

Time-to-sell duration is a planning transform of Owner input, not a fitted survival model or observed local Days-on-Market. Market prices inherit the evidence quality and condition matching of Market Engine. Monte Carlo is conditional on Owner input distributions and does not validate ARV. A lack of comparable evidence remains a visible data limitation; the system never fabricates missing values.
