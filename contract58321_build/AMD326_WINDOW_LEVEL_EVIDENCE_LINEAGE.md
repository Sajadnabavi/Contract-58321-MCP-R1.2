# AMD326 — selected-window evidence lineage audit

## Purpose

AMD326 is an additive evidence-lineage correction for the AMD325 football-data.org adapter. It does not change model parameters, probabilities, Run1/Run2-L selection, four-engine authorization, draw calibration, or Double Chance release state.

## Defect addressed

The football-data.org team endpoint returns a team-history response that is reused by separate analytical scopes. The previous audit compared only the raw response payload hash when describing Run1 versus Run2-L equality. That hash identifies the provider response bytes, not the selected five-match analytical window. Equal raw response hashes can therefore coexist with different all-venue and venue-only samples. Conversely, separate request IDs alone do not prove that the selected windows differ.

## Additive correction

For each of the four requests, AMD326 now records:

- provider response source ID and raw response SHA-256 (unchanged source evidence);
- a unique acquisition ID containing fixture identity, window label, selected-window digest and attempt number;
- exact window scope description;
- SHA-256 of the canonical selected rows, independent of raw response bytes;
- the exact selected match IDs and sample count.

The independence audit preserves the prior raw-payload equality fields for compatibility and adds explicit Run1/Run2-L selected-window equality fields. It also exposes a per-window audit containing scope, match IDs, digest and sample count. A successful provider response is now distinguished from a populated five-match sample: response success is based on the request attempt status, while sample adequacy remains governed by the separate sample-quality gate.

## Safety and acceptance boundary

- Four separate requests remain required; provider/feed independence is not inferred from different acquisition IDs.
- Underlying feed provenance remains explicitly unverified.
- Match overlap between Run1 and Run2-L is not silently treated as an error: all-venue and venue-only windows can legitimately overlap. Exact selected-window equality is exposed, not concealed.
- Missing rows remain missing; no zero padding or synthetic records are introduced.
- T-10, 90-minute duration, source publication-time and stadium-local timezone gates are unchanged.
- forecast_effect remains NONE_DIAGNOSTIC_ONLY and four-engine numeric consumption remains unvalidated.
- No probability, draw pathway, coefficient, or release gate is altered.

## Tests

 test_contract58321_amd326_window_lineage.py covers both cases: identical raw response hashes with distinct selected windows, and identical selected windows that must be explicitly flagged. Existing AMD325 tests continue to cover four-request attempts, T-10, failure isolation and source limitations.

## Status

MERGED AND DEPLOYED. PR #62 was squash-merged as commit ec1ae8e6cf83ba07e8a5a2e19bee298282f32bc6. GitHub Actions run #52612975761 passed the full test suite and Docker build. Render deploy dep-dcq2060m7kps738q1p40 reached LIVE, and the application startup and /health checks returned success. This amendment closes a lineage-reporting ambiguity only; it does not complete the AMD269 system-wide remediation or authorize full Contract 58321 execution.
