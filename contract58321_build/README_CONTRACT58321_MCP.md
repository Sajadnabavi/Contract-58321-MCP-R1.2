# Contract 58321 — MCP Bridge R1.2 (2026-12-21)

## Release identity

- Build: `58321-MCP-0.3.3`
- Scope: authenticated, stateless MCP/HTTP bridge for the four existing numerical engines.
- Hosting status: **BASE MCP SERVICE DEPLOYED ON RENDER FREE**; complete prediction-system production acceptance is still pending.
- Canonical prediction reference remains **R5.43** until live acceptance gates pass.

## What is implemented in this package

- FastAPI MCP JSON-RPC endpoint (`POST /mcp`) and read-only `/health` endpoint.
- Mandatory Bearer authentication on `/mcp`; startup fails closed for MCP calls if the secret is missing or shorter than 32 characters.
- Constant-time secret comparison and request-body size enforcement against the actual bytes read (not only the `Content-Length` header).
- MCP tool registry includes health, evidence acquisition, AMD257 execution, OpenLigaDB retrieval, the additive free results-only feature builder (`contract58321_build_free_match_features`), and the optional multi-provider evidence collector (`contract58321_acquire_multi_provider_match_evidence`).
- Football-Data.org v4 results adapter. It requires `FOOTBALL_DATA_TOKEN` and is results/form-only.
- Optional API-Football free-tier adapter (`API_FOOTBALL_KEY`): fixture identity, lineups/bench, events/substitutions, match statistics, injuries/sidelined, player-season statistics, and coach identity. Official free tier advertises 100 requests/day; actual league/season endpoint coverage must be verified per response.
- Optional PitchAPI free-tier adapter (`PITCHAPI_API_KEY`): match, lineups with confirmed/predicted flag, shot-level xG/xGOT, events, player minutes/statistics, and advanced metrics. Its provider claims must be checked against response coverage and independent evidence before model use.
- No-key StatsBomb Open Data adapter: retrieves competition catalogue, season match list, match events and lineups from the public StatsBomb GitHub dataset. It validates that the match ID belongs to the supplied competition/season and labels the data historical-only, selected-competition coverage. StatsBomb attribution is required; this is not a live fixture feed.
- Multi-provider acquisition stores per-field status, request URL/parameters, retrieval timestamp and provider source ledger. Missing keys or unsupported fields remain UNKNOWN; this is acquisition only and does not yet convert raw payloads into four-engine numeric inputs.
- SHA-256 bindings between each engine payload and its evidence-record IDs, plus source-ledger URL checks.
- Four numerical engine branches, Run1/Run2-L paths, Hard-Zero, score distribution QC, and stateful/event simulations. Synthetic tests validate code paths only; they are not real-match evidence or predictive validation.
- Production AMD256 tie selection now applies the <=3 percentage-point draw preference; the same frozen class is used for stateful Run2-L Hard-Zero.
- Separate validation of Run1 and Run2-L pathway evidence against their own kickoff cutoffs.
- GitHub Actions workflow for Python tests/compile and container-build verification.

## Verification performed in this workspace

- `python -m compileall -q .`: passed.
- `python -m unittest discover`: **107 tests passed, 0 failed**.
- Local Uvicorn HTTP smoke test: `/health` returned build `58321-MCP-0.3.1`; authenticated MCP tool discovery was verified by CI (current registry: eight tools).
- Current Render environment-variable names include `CONTRACT58321_MCP_BEARER_TOKEN` and `API_FOOTBALL_KEY`; `PITCHAPI_API_KEY` and `FOOTBALL_DATA_TOKEN` are absent. Secret values were not read or exposed.
- Render auto-deploy is connected to GitHub `main`. The latest code commit `c9bae148e4fec43109aa36c961dbf2681970ce64` reached status `live`; Render health-check logs recorded repeated `GET /health` 200 responses.
- Latest GitHub CI on that commit completed successfully: **133 tests passed**, compileall passed, and the container image build passed.

Earlier R1.1 reporting of 106 passing tests was not reliable: a fresh full-suite run exposed stale candidate/root-fix tests failing against the production AMD256 module. R1.2 corrects the production module and stateful selection; the complete suite now passes. This correction is deliberately disclosed rather than hiding the failed intermediate check.

## Hard blockers — not completed

1. Base Render Free service is deployed and the latest commit is live; health-check requests returned HTTP 200.
2. The public HTTPS health URL could not be independently read by the web retrieval client in this audit, although Render's own health-check logs confirm 200 responses.
3. `FOOTBALL_DATA_TOKEN` is absent; the Football-Data.org adapter remains unavailable. The free OpenLigaDB path does not require this token.
4. `API_FOOTBALL_KEY` is configured in Render and was injected into GitHub Actions. The prior live acquisition attempt failed because the hard-coded test fixture ID `1643514` did not resolve to exactly one fixture; this was not a missing-secret error. No successful live evidence payload has yet been verified. `PITCHAPI_API_KEY` is absent. StatsBomb Open Data remains historical-only.
5. No automated raw-data-to-feature/coefficient builder is qualified for the full four-engine inputs. The bridge currently accepts typed inputs and verifies provenance bindings; it does not prove that supplied coefficients were correctly derived from raw observations.
6. Exact T−10 evidence capture and immutable storage are not implemented.
7. Four-engine live execution against a real fixture has not passed acceptance.
8. Chronological out-of-sample calibration (Brier, Log Loss, reliability, draw coverage) is not established; cross-engine fusion remains disabled.
9. Persistent production monitoring, rate limiting, backup/replay, and alerting are not implemented.
10. A ChatGPT custom MCP connection is not active. The current Free plan and Android client do not provide the documented custom-MCP connection path; this is a platform entitlement limitation, not a server-code defect.

## Deploy locally

Run commands from the package directory:

```bash
cd contract58321_build
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export CONTRACT58321_MCP_BEARER_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uvicorn contract58321_mcp_server:app --host 0.0.0.0 --port 8000
```

Set `API_FOOTBALL_KEY`, `PITCHAPI_API_KEY`, and/or `FOOTBALL_DATA_TOKEN` only in the hosting provider's secret manager, never in source control or chat. `/health` is intentionally honest about missing credentials and incomplete capability.

## Release policy

Do not promote this bridge to production based on unit tests, synthetic smoke tests, local HTTP, or a healthy process. Promotion requires: public deployment verification; connected ChatGPT MCP client; live provider credentials; independent source adapters; exact T−10 capture; raw-data-to-feature lineage; full Run1 and independent Run2-L four-engine execution on a real fixture; same-response output and QC; chronological holdout calibration; and operational monitoring.

## AMD257 estimated prediction pipeline (additive, 2026-12-21)

- Added `contract58321_amd257.py` for free-tier historical results acquisition and transparent form metrics.
- Added `contract58321_amd257_pipeline.py` to derive explicitly labelled estimated goal rates with a Gamma-Poisson shrinkage estimator, build separate Run1 and venue-specific Run2-L parameters, execute the native 1X2 score-distribution engine, apply Run2-L Hard-Zero, and run independent 1,000,000-sample Monte Carlo diagnostics.
- Run1 uses each team's recent all-venue results; Run2-L requires at least five eligible home matches for the home team and five eligible away matches for the away team.
- These are results-only estimates. They do not establish xG/chance quality, player availability/minutes, lineups, coach/tactical effects, set pieces, event chains, or opponent-strength adjustment. Those fields remain explicitly UNKNOWN/NOT_CAPTURED.
- Added `.github/workflows/contract58321-amd257.yml` for free scheduled/manual form acquisition and `.github/workflows/contract58321-amd257-prediction.yml` for manual exact-T−10 estimated prediction execution.
- Prediction workflow requires `FOOTBALL_DATA_TOKEN` as a GitHub Actions secret and `HOME_TEAM_ID`, `AWAY_TEAM_ID`, `KICKOFF_UTC` as repository variables. Configure them in GitHub Settings; never place tokens in chat or source code.
- The OpenLigaDB path requires no provider token. A new on-demand GitHub Actions runner accepts team names and an optional UTC kickoff, executes independent Run1 and Run2-L score-baseline calculations with 1,000,000 Monte Carlo samples, and publishes the result on a separate `contract58321-results` branch. It has not yet been run against a user-requested fixture.
- A pre-kickoff snapshot outside the exact T−10 ±2-second window executes the results-only estimate by default and is labelled `EXECUTED_PARTIAL_RESULTS_ONLY`; it is never relabelled as T−10. Strict T−10-only behavior is available only through the explicit `--strict-t10` option.
- Four-engine full tactical execution, exact T−10 raw-source capture, and out-of-sample calibration remain unaccepted gates.
- All components remain subject to `FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS`.


## Free OpenLigaDB feature-builder update (additive, 2026-12-21)

- Added `contract58321_free_feature_builder.py` and an authenticated MCP tool `contract58321_build_free_match_features`.
- The tool resolves the exact home/away club names from a selected OpenLigaDB league-season snapshot, then returns up to ten recent all-venue matches per team for Run1 and requires five home matches for the home club plus five away matches for the away club for Run2-L.
- It computes transparent W/D/L, points, goals-for/against, goal difference, draw, clean-sheet and failed-to-score rates, plus explicitly `ESTIMATED` Gamma-Poisson scoring/conceding rates. Each match retains match ID, date, opponent, venue and source URL.
- No Football-Data token is needed for this new acquisition path. OpenLigaDB is community-maintained and only covers supported competitions; absent or ambiguous clubs and insufficient samples fail closed.
- The builder is a real results-only feature acquisition step. It does **not** claim that the four-engine tactical execution has been completed: player/coach/lineup/xG/tactical/event-chain features remain `UNKNOWN`, and the four engine consumer flags explicitly remain `NOT_EXECUTED` until a validated raw-evidence-to-engine adapter is implemented.
- Retrieval time is not an exact stadium T-10 capture. This feature builder therefore labels T-10 as `NOT_T10_SNAPSHOT`; it does not bypass the strict T-10 gate.
- Added unit tests for sample-size enforcement, timezone validation, and estimated-rate provenance. GitHub Actions CI and Render auto-deploy are triggered by the repository commits; final acceptance depends on the resulting CI and live deployment checks.
- Billing remains `FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS`.


## Multi-provider evidence acquisition (additive, 2026-12-22)

- Added `contract58321_multi_provider.py`, an authenticated MCP tool `contract58321_acquire_multi_provider_match_evidence`, and mocked tests.
- API-Football integration requests fixture, lineups/bench, events/substitutions, match statistics, injuries/sidelined, player-season statistics and coach identity. The provider's published Free tier is $0 with 100 requests/day and lists these endpoint families; each actual response still requires coverage/plan validation.
- PitchAPI integration requests match data, lineups, shots/xG, events, player statistics/minutes and advanced metrics. Its public docs describe a free key, 15,000 requests/day and current plus previous season access; it is treated as a candidate provider until actual match payloads and coverage are independently checked.
- The adapters use `API_FOOTBALL_KEY` and `PITCHAPI_API_KEY` secrets, never print credentials, never put them in source control, and return explicit per-field unavailable statuses. HTTP 401/403/404/429 and provider errors do not become zero-valued features.
- The Render service has `API_FOOTBALL_KEY` configured. The GitHub Actions secret was also present in the prior workflow run (credential value remained masked). The first acquisition attempt used a fixture ID that returned no unique fixture, so the adapter is connected but **successful live field retrieval is not yet verified**. Do not claim real player, injury, lineup, statistics or coach data until a successful provider response has been fetched and validated.
- Raw acquisition does not automatically imply a valid feature or coefficient. Numeric four-engine consumption remains `NOT_EXECUTED` until source fields, units, player/team identity, sample rules, timestamps, conflict resolution, missingness and transformations have been independently validated.
- The API-Football free plan limit is 100 requests/day; implement caching and bounded polling before any production capture schedule. No paid upgrade or paid usage is permitted.
- T-10 is not implemented by this on-demand collector. Exact event-specific T-10 capture and immutable storage remain a separate acceptance gate.
- All work remains `FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS`.


### StatsBomb historical open-data adapter (additive, 2026-12-22)

- Added a no-key connector for the public StatsBomb Open Data GitHub repository: competition catalogue, competition-season match list, event feed and lineups.
- The adapter verifies the supplied match ID appears in the supplied competition/season before accepting event and lineup payloads. Identity mismatch rejects those payloads.
- It is explicitly historical-only and selected-competition coverage. It can supply historical shot/event detail (including provider-supplied xG fields where present), set-piece/event patterns and historical lineups; it cannot supply current injuries, current squad availability, current coach status or live T-10 snapshots.
- StatsBomb requires attribution when data or analysis is shared. See the upstream open-data repository and its terms.


## Keyless Open-Matchday multi-league source (additive, 2026-12-22)

- Added `contract58321_open_matchday.py` and authenticated MCP tool `contract58321_acquire_open_matchday_features`.
- Source: `https://github.com/oladeeayo/open-matchday`; daily CSV snapshots with fixtures/results and available match-level statistics for a large set of competitions. The upstream README describes 147 competitions, 2026/27 season files, daily refresh, no API key and no signup.
- The adapter retrieves a league-season CSV directly, filters strictly before the kickoff calendar date (conservative date-only cutoff to avoid same-day leakage), resolves team rows, derives per-team form and documented match-stat summaries, and separately enforces the Run2-L five-home/five-away sample requirement. Undocumented advanced fields (including xG) are retained as RAW_DIAGNOSTIC_ONLY with explicit schema/provenance uncertainty and are not consumed.
- Missing CSV columns remain null/UNKNOWN; missing competitions and insufficient samples are explicit. Source retrieval time is recorded, but CSV publication time is not embedded and the daily refresh is not a T-10 snapshot.
- Important: upstream describes the data as free for informational/research non-commercial use. Use only within those terms; do not treat it as a commercial redistribution licence. Credit the source and verify its current terms before public distribution.
- This is a keyless acquisition path and can supplement/replace results-only OpenLigaDB where its coverage exists. It does not provide verified current lineups, injury status, coach tenure/tactics or minute-by-minute live evidence.
- Raw data and derived summary are not automatically four-engine numeric inputs. Full feature validation, opponent-quality adjustment, tactical feature derivation and Run1/Run2-L four-engine consumption remain separate acceptance gates.


## On-demand results runner (additive, 2026-12-22)

- Added `.github/workflows/contract58321-on-demand-results.yml` and the `contract58321-requests` branch as an assistant-operated request queue. A request file at `requests/current.json` on that branch triggers the run; no manual Actions button is required.
- The workflow resolves exact team names from the selected OpenLigaDB league-season snapshot, executes independent Run1 and venue-specific Run2-L calculations, applies Run2-L Hard-Zero after the Run1 freeze, and records the full probability vectors, score distributions and Monte Carlo diagnostics.
- Output is published on the separate `contract58321-results` branch, so prediction requests do not redeploy the Render MCP service.
- This runner is a results-only baseline. It does not claim that raw API-Football player/coach evidence has been converted into validated four-engine numeric inputs. The complete four-engine tactical execution remains a separate acceptance gate.
- No paid services, credits, or plan upgrades are used.


## Full-system engineering audit (additive, 2026-12-26)

- Added SYSTEM_AUDIT_2026-12-26.md with verified P0/P1/P2 defects, release classification and remediation order.
- Run2-L exact-survivor ties are now deterministic and consistent across native, stateful, pathway and event-runtime branches: prefer X only when X is one of the two retained classes and the conditional probabilities are exactly equal. This tie-break does not override a larger probability.
- Added regression coverage for native, stateful and pathway tie behavior, plus a zero-surviving-mass guard in event runtime.
- Health now explicitly reports that AMD263's dual-run orchestrator module is present but is not registered as a callable MCP tool; the deployed bridge's automated forecast route remains AMD257 results-only. It also distinguishes payload hash/evidence-ID binding from a qualified raw-data-to-parameter derivation pipeline.
- The latest code commits trigger GitHub CI and Render auto-deploy. Do not treat this release as accepted until the resulting CI passes and the new deployment is live.
- Full four-engine real-fixture execution, exact stadium T-10 capture, qualified raw-to-feature lineage, chronological calibration, and durable operational monitoring remain unaccepted gates.


## AMD324 — independent Open-Matchday source acquisition (additive, 2026-12-29)

- The normal named-fixture prediction path now invokes the keyless Open-Matchday adapter after the existing AMD305 StatsBomb collection.
- Open-Matchday competition folders are resolved from its live `LEAGUE_INDEX.md`; Run1 and Run2-L independently reacquire the index and results CSV in separate requests and receive distinct acquisition IDs.
- Run1 preserves each team's recent all-venue result rows; Run2-L separately preserves home-team home-only and away-team away-only rows. Shared immutable match IDs are audited and windows are never blended.
- Competition lookup supports the live upstream markdown index and explicit season-qualified league aliases; team matching uses conservative club-prefix/suffix normalization and explicit aliases only (no fuzzy team-name guessing).
- Each aggregate row retains its winning upstream provider label (`openligadb`, `fixturedl`, `espn`, `fd.co.uk`, or `soccerway`). These labels are not counted as five separate observations, and the aggregate does not establish field-level provenance for every statistic.
- Missing fields remain UNKNOWN. The adapter only derives documented results/statistics; undocumented advanced fields (including xG/xGOT) are retained as unvalidated/NOT_CONSUMED and cannot enter model training.
- Same-day historical rows are excluded because the upstream time convention is not exact UTC. The CSV's daily refresh claim is not an individual result-publication timestamp; `available_at_utc` remains null and chronological xG training remains blocked.
- Cup, UEFA and knockout competition feeds are excluded when 90-minute-only score scope cannot be proven; extra-time scores are never silently admitted.
- Open-Matchday is free for informational/research non-commercial use per its upstream README; respect the upstream terms. No paid API or service is required.
- Push CI exercises the actual adapter against live Bundesliga and Premier League fixtures, including independent Run1/Run2-L requests and row-level provider counts.
- The adapter is diagnostic only: it does not alter 1/X/2 probabilities, draw calibration, four-engine coefficients or forecast authorization. A source outage is isolated from the native results-only baseline.

## AMD324 — correction to AMD305 availability semantics

- GitHub commit metadata for StatsBomb event files is stored only as `event_commit_metadata_timestamp_utc`; it is never labelled as xG availability or server-side publication time.
- `xg_available_at_utc` and `published_at_utc` remain null unless a separately trusted publication timestamp is proven.
- The AMD305 regression test now enforces this fail-closed behavior.


## AMD325 — optional football-data.org runtime acquisition (additive, 2026-12-29)

- The named-fixture prediction path now attempts the free-tier football-data.org v4 provider when `FOOTBALL_DATA_TOKEN` is configured; absent credentials produce `NOT_CONFIGURED` without stopping other sources.
- Competition codes are resolved from the OpenLigaDB shortcut (e.g. `bl1` → `BL1`, `pl` → `PL`). The provider's own season schedule must identify exactly one fixture with matching normalized home/away names and kickoff within 90 seconds; no fuzzy fixture selection is used.
- The fixture schedule request and all four team-history requests must complete before kickoff-minus-10 UTC. 429 responses may be retried up to the configured maximum (default 3); retries that would cross T-10 are blocked.
- Four independent acquisitions are made: Run1 home all-venue, Run1 away all-venue, Run2-L home-only, Run2-L away-only. Each source response, payload hash, acquisition ID, sample count and failure is retained independently; one failed window does not suppress the other three.
- Only completed `REGULAR` 90-minute results are accepted. AET/PEN, invalid scores, missing dates and post-cutoff matches are rejected. The adapter returns 5-row windows without padding.
- Historical result publication timestamps are not supplied by this provider; `available_at_utc` remains null and chronological xG training remains blocked. Stadium-local timezone proof is also UNKNOWN; the report explicitly labels the gate UTC-only.
- This is results-only diagnostic evidence. It does not change 1/X/2 probabilities, draw calibration, four-engine coefficients or forecast authorization. It supplies no xG, shot events, lineups, player minutes, injuries, coach or tactical facts.
- The source is optional and quota-limited. It is a distinct provider endpoint from OpenLigaDB, but underlying upstream data provenance is not verified; do not treat it as proven independent underlying evidence. No paid plan or paid credits are used or required; respect the provider's free-tier terms.
