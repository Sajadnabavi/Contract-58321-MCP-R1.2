# Contract 58321 R1.2 — Implementation and Release Audit

Date: 2026-12-21
Build: `58321-MCP-0.3.0`
Production promotion: **BLOCKED**

## New corrections in R1.2

1. Re-ran the complete suite rather than trusting the prior reported count. The fresh R1.1 run found a real regression: production `contract58321_amd256.py` did not export `select_run1_class`, and candidate tests showed the <=3pp draw preference was not applied in the production module. Root-fix tests also failed to import that function.
2. Promoted the candidate AMD256 implementation into the production module, so the tie-band rule and frozen Run1 class are applied in the production orchestration path.
3. Updated stateful Run1 to use the same contract selector before Run2-L Hard-Zero; it no longer uses a raw `max()` tie-break that could conflict with the draw preference.
4. Corrected pathway signal cutoff validation to validate Run1 signals against the Run1 kickoff and Run2-L signals against the Run2-L kickoff explicitly.
5. Enforced MCP request-body size on bytes actually read, closing the case where a chunked request could bypass a `Content-Length`-only check.
6. Added health diagnostics for missing Football-Data token, missing T−10 capture, and missing raw-data feature builder.
7. Added GitHub Actions test/compile/container-build workflow and `.dockerignore`.

## Verification

- Python compile: PASS.
- Unit tests: **107 PASS / 0 FAIL**.
- Local Uvicorn: PASS.
- `/health`: build `58321-MCP-0.3.0`, MCP authentication configured in test process, provider token `MISSING`.
- Authenticated `tools/list`: 3 tools returned.
- Deployment credentials checked by environment-variable names only: no Render, GitHub, or Football-Data credential was available.

## Interpretation

The 107 tests include synthetic four-engine execution tests and fail-closed/provenance checks. They do not prove live data ingestion, predictive skill, four-engine empirical calibration, deployment, or ChatGPT connection. The R1.1 count of 106/106 previously reported was inaccurate because a clean re-run found the failures described above; R1.2 fixes them and reruns the full suite successfully.

## Remaining external / empirical gates

- Render project/service creation and deployment.
- GitHub repository publication and CI execution on hosted runner.
- Football-Data token and provider access.
- Independent providers for lineups, injuries, minutes, xG/events, coaches and tactics.
- Verified exact T−10 capture.
- Raw-data-to-feature-to-coefficient lineage for every engine input.
- Real-fixture full Run1 + independent Run2-L acceptance.
- Chronological out-of-sample calibration and registered fusion validation.
- Production rate limiting, persistent audit storage, monitoring, alerts and recovery.
- ChatGPT custom MCP connection under an eligible plan/client.

R5.43 remains the production reference. R1.2 is a corrected integration candidate, not an activated production system.