# Contract 58321 — MCP Bridge R1.2 (2026-12-21)

## Release identity

- Build: `58321-MCP-0.3.0`
- Scope: authenticated, stateless MCP/HTTP bridge for the four existing numerical engines.
- Release status: **NOT PRODUCTION-ACCEPTED**. The Render Free web service exists and its prior deployment was live; the AMD257-triggered deployment for the latest source commit is pending verification.
- Canonical prediction reference remains **R5.43** until live acceptance gates pass.

## What is implemented in this package

- FastAPI MCP JSON-RPC endpoint (`POST /mcp`) and read-only `/health` endpoint.
- Mandatory Bearer authentication on `/mcp`; startup fails closed for MCP calls if the secret is missing or shorter than 32 characters.
- Constant-time secret comparison and request-body size enforcement against the actual bytes read (not only the `Content-Length` header).
- Three tools: `contract58321_health`, `contract58321_acquire_team_form`, and `contract58321_execute_match`.
- Football-Data.org v4 results adapter. It requires `FOOTBALL_DATA_TOKEN`, is results/form-only, and does not provide lineups, player minutes, injuries, xG, event chains, tactical observations, or a genuine T−10 snapshot.
- SHA-256 bindings between each engine payload and its evidence-record IDs, plus source-ledger URL checks.
- Four numerical engine branches, Run1/Run2-L paths, Hard-Zero, score distribution QC, and stateful/event simulations. Synthetic tests validate code paths only; they are not real-match evidence or predictive validation.
- Production AMD256 tie selection now applies the <=3 percentage-point draw preference; the same frozen class is used for stateful Run2-L Hard-Zero.
- Separate validation of Run1 and Run2-L pathway evidence against their own kickoff cutoffs.
- GitHub Actions workflow for Python tests/compile and container-build verification.\n- AMD257 free-only acquisition module: fetches five recent home-team home matches and five recent away-team away matches, computes transparent result-derived form metrics, and versions JSON snapshots in GitHub. It deliberately returns PARTIAL/BLOCKED and does not create four-engine payloads from results-only data.\n- Scheduled GitHub Actions acquisition every six hours plus manual dispatch; requires the free-tier Football-Data.org token as a repository secret and fixture IDs/kickoff as repository variables.

## Verification performed in this workspace

- `python -m compileall -q .`: passed.
- `python -m unittest discover`: **107 tests passed, 0 failed**.
- Local Uvicorn HTTP smoke test: `/health` returned build `58321-MCP-0.3.0`; authenticated MCP `tools/list` returned all three tools.
- Live provider token check: `FOOTBALL_DATA_TOKEN` is not present in this workspace.
- GitHub repository access is connected and the R1.2 source, tests, audit, CI workflow, Dockerfile, and deployment blueprint have been committed. No Render deployment connection or credential is configured.

Earlier R1.1 reporting of 106 passing tests was not reliable: a fresh full-suite run exposed stale candidate/root-fix tests failing against the production AMD256 module. R1.2 corrects the production module and stateful selection; the complete suite now passes. This correction is deliberately disclosed rather than hiding the failed intermediate check.

## Hard blockers — not completed

1. No Render deployment has been created or verified.
2. GitHub source publication is complete; the remaining hosting gate is a real Render deployment and external HTTPS verification.
3. No Football-Data.org token is configured; provider acquisition therefore remains blocked.
4. No second independent provider adapter exists for lineup, availability, minutes, xG, event, coach, or tactical evidence.
5. No automated raw-data-to-feature/coefficient builder is qualified for the full four-engine inputs. The bridge currently accepts typed inputs and verifies provenance bindings; it does not prove that supplied coefficients were correctly derived from raw observations.
6. Exact T−10 evidence capture and immutable storage are not implemented.
7. Four-engine live execution against a real fixture has not passed acceptance.
8. Chronological out-of-sample calibration (Brier, Log Loss, reliability, draw coverage) is not established; cross-engine fusion remains disabled.
9. Persistent production monitoring, rate limiting, backup/replay, and alerting are not implemented.
10. A ChatGPT custom MCP connection is not active. The user's current Free plan and Android client do not provide the documented custom-MCP connection path; current OpenAI documentation restricts custom MCP connections to supported Business/Enterprise/Edu web experiences.

## AMD257 free acquisition setup\n\nIn the GitHub repository settings, configure only free-tier access:\n\n- Repository secret `FOOTBALL_DATA_TOKEN`: a token from a provider account whose free tier actually permits the required team-match endpoint. Do not put the token in source control or chat.\n- Repository variables `HOME_TEAM_ID`, `AWAY_TEAM_ID`, and `KICKOFF_UTC` (timezone-aware ISO-8601).\n- The workflow `.github/workflows/contract58321-amd257.yml` runs every six hours and can also be started manually. It commits the latest JSON snapshot under `contract58321_build/data/amd257/latest.json`.\n- If any required setting is absent, the workflow records `BLOCKED`; if results are acquired, it records `PARTIAL_RESULTS_FORM_ACQUIRED`. Neither state means the four engines executed.\n\nNo paid provider, Render plan, database, or credits are used or permitted.\n\n## Deploy locally

Run commands from the package directory:

```bash
cd contract58321_build
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export CONTRACT58321_MCP_BEARER_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn contract58321_mcp_server:app --host 0.0.0.0 --port 8000
```

Set `FOOTBALL_DATA_TOKEN` only in the hosting provider's secret manager, never in source control or chat. `/health` is intentionally honest about missing credentials and incomplete capability.

## Release policy

Do not promote this bridge to production based on unit tests, synthetic smoke tests, local HTTP, or a healthy process. Promotion requires: public deployment verification; connected ChatGPT MCP client; live provider credentials; independent source adapters; exact T−10 capture; raw-data-to-feature lineage; full Run1 and independent Run2-L four-engine execution on a real fixture; same-response output and QC; chronological holdout calibration; and operational monitoring.

## AMD263 — ChatGPT primary analyst evidence packages (additive update)

The new `contract58321_build/AMD263_CHATGPT_PRIMARY_EVIDENCE_CONTRACT.md` records the user's required data-source architecture: ChatGPT's evidence-based analysis of at least five previous matches per team is the primary analytical producer; free external APIs are supplementary sources for retrieval, cross-checking and enrichment. Run1 and Run2-L require separate packages and independent acquisition/analysis identifiers. Run1 uses at least five all-venue matches per team; Run2-L uses at least five home matches for the home team and five away matches for the away team.

A strict validator is implemented at `contract58321_build/contract58321_chatgpt_evidence.py`, with tests in `test_contract58321_chatgpt_evidence.py`. The MCP server now exposes `contract58321_execute_analyst_packages`: it validates separate RUN1/RUN2L packages, cross-checks their source/sample/evidence lineage against the REAL_MATCH manifest, verifies explicit parameter-to-engine-payload paths and values, then calls the existing four-engine executor. The response includes the numerical results returned by that server call.

The evidence gate now reports `PARTIAL_T10_UNAVAILABLE` when an exact immutable stadium-local T−10 snapshot is absent, rather than blocking all otherwise eligible analysis. A mistimed snapshot is still rejected, and source/match cutoff rules remain active.

**Live fixture acceptance remains PARTIAL / NOT VERIFIED:** no genuine fixture packages and complete typed engine payloads have yet been submitted through the new tool in a real server request. Therefore no real-match four-engine output or calibrated prediction is claimed. The user's ChatGPT client is not currently connected to this Render MCP endpoint in this chat; the protected endpoint also requires its configured bearer token. Existing AMD257 results-only output remains diagnostic, not a substitute for the complete four-engine route. Chronological calibration and release gates remain in force.


## AMD266 — Render failure isolation (additive requirement)

The normative contract is registered at `contract58321_build/AMD266_RENDER_FAILURE_ISOLATION.md`. Render is auxiliary and must not block independently executable native evidence, analysis, Run1, independent Run2-L, or downstream calculations whose own prerequisites pass. Render retries must be bounded and non-blocking. Render status and native execution status must be reported separately.

**Status: REGISTERED / NOT IMPLEMENTATION-ACCEPTED.** The current local `contract58321_engine.py` runs the numerical branches directly and has no Render request in that function. This demonstrates that the local function itself is not directly coupled to Render; it does not prove a deployed fallback controller, outage test, or real-match prediction. AMD266 acceptance requires integration into the actual execution entry point(s), CI outage simulations, and a trace proving native continuation during Render failure.


## AMD266 — Native-first execution and Render outage isolation

The fixture execution route is now native-first. The GitHub issue queue `.github/workflows/contract58321-issue-queue.yml` accepts a fixture request through a newly opened issue whose title begins `[58321]` and whose body is a JSON object with `home_team_name`, `away_team_name`, `league_shortcut`, `season`, and optional timezone-aware `kickoff_utc`. It runs the free OpenLigaDB AMD257 results-only Run1 / independent Run2-L baseline without a Render token, MCP secret, Football-Data token, or manual workflow dispatch. It posts an execution receipt and uploads the machine-readable result.

The existing Render handoff workflow has also been changed so the native OpenLigaDB execution runs first. Render is attempted only afterward as an optional comparison; missing credentials, DNS/connect errors, timeouts, authentication failures, and server errors cannot cancel the already attempted native execution.

**Forecast boundary:** the no-secret queue executes the real-results AMD257 score baseline when OpenLigaDB provides enough eligible history. It is not the full AMD263 four-engine tactical execution. It must not invent a fixture, fabricate missing player/tactical inputs, or label partial evidence as full-contract acceptance. If no fixture is supplied/resolvable or source history is insufficient, it returns an explicit unresolved/partial result instead of false probabilities.


## AMD271 — Evidence-based draw-class weighting in BOTH runs (mandatory)

The normative additive contract is registered at `contract58321_build/AMD271_DRAW_CLASS_WEIGHTING_AND_DUAL_RUN_PATHWAY.md`. Every future fixture prediction MUST independently reconstruct and numerically consume the full draw pathways in Run1 and clean-room Run2-L: draw persistence, equalizer access and conversion, lead protection, draw recovery, late equalizer hazard, score-state transitions, and the complete k-k draw-score distribution. Run2-L must rebuild its evidence, features, parameters, priors, RNG and execution identity after Run1 Freeze; it cannot inherit Run1 draw weights or intermediate state. No arbitrary draw multiplier or forced draw is permitted. Evidence, sample size, uncertainty, source lineage, engine consumption, sensitivity, and chronological calibration must be reported. Existing AMD249 and all earlier/later gates remain mandatory; missing evidence/calibration means NOT EXECUTED / UNKNOWN and no qualified Double Chance release.

**Status: NORMATIVE AMENDMENT REGISTERED; RUNTIME IMPLEMENTATION / NUMERICAL CONSUMPTION / CALIBRATION NOT YET VERIFIED.** Registration does not claim that production code or a real fixture has passed AMD271.


## AMD302 — Automatic chronological calibration and inclusive 2pp draw selection

The additive contract is registered at `contract58321_build/AMD302_AUTOMATIC_CALIBRATION_AND_DRAW_SELECTION.md`.

- All four engine branches now audit Run1 and Run2-L with the same automatic selection policy.
- If `abs(P(1)-P(X)) <= 0.02` OR `abs(P(2)-P(X)) <= 0.02`, X is selected; the boundary is inclusive.
- If `abs(P(1)-P(2)) <= 0.02`, X is selected only when a separately evidenced draw-pathway support flag is supplied.
- Run2-L reapplies the X-vs-surviving-win gate after Run1 Hard-Zero. A removed class cannot be restored.
- Statistical probability calibration uses only settled historical forecast records passed in `evidence_manifest.settled_forecast_records`. Records must include `forecast_id`, `issued_at_utc`, `engine`, `run` (RUN1 or RUN2L), `probabilities`, and `actual`. At least 30 earlier training records and 10 later holdout records are required per engine/run. Temperature scaling is fit on the earlier records and accepted only if BOTH multiclass Brier score and Log Loss improve on the later chronological holdout.
- Missing/insufficient records, invalid records, or failed holdout tests preserve raw probabilities and report NOT_STATISTICALLY_CALIBRATED / REJECTED. Match results alone are not prior forecast records and cannot be substituted for them.

**Status: SOURCE IMPLEMENTED ON AMD302 BRANCH; CI, full-suite, and live Runtime acceptance pending.** AMD257 remains a results-only partial route and explicitly reports when no settled forecast archive is available.
