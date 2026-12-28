# AMD296 — Acceptance hardening and execution boundary

## Implemented
- Corrected a duplicate Python unittest method name in the AMD293/294 candidate branch. Python class definition semantics silently replaced the first method with the second; the two tests now have distinct names so both execute.
- Preserved both test bodies and their assertions; no behavior or evidence policy was weakened.
- Base is the exact AMD295-tested head `d1841c90547305ceb9a4c94685e8b7cf9858f407`.

## Verified upstream CI
AMD295 head completed GitHub Actions run 1586 successfully:
- compileall
- full pytest suite: 353 passed
- container build

AMD296 must obtain its own CI result before acceptance.

## Remaining production acceptance gates (not claimable from repository unit tests)
1. Live, independently acquired Run1 and Run2-L windows for a named real fixture, with four acquisition identities and actual source payload hashes.
2. Fixture-specific four-engine input compilation and exact source-to-consumer bindings. Existing `execute_integrated_engines` is a strict typed boundary; the current AMD293/294 acquisition output is diagnostic and does not yet construct its full typed input set.
3. Event/player/coach/bench state features must remain UNKNOWN where their provider endpoints do not supply them; no results-only OpenLigaDB values may be promoted into event-state facts.
4. Independent historical coefficient training for both runs must have adequate real chronological samples and beat both baseline Brier and LogLoss on untouched holdout. The current pipeline has this fail-closed attempt but may return BLOCKED.
5. Exact stadium-local T−10 snapshot capture requires a scheduled capture at the actual fixture cutoff with IANA timezone and immutable raw payload hashes. On-demand post-cutoff retrieval cannot prove it.
6. Calibration, draw behavior, sensitivity/ablation, and final Double Chance gates remain closed until the above are proven.

## Execution decision
No fabricated fixture, source payload, player status, tactical effect, coefficient, or forecast is introduced by this amendment. This is test hardening, not release authorization. No automatic merge is permitted based on green CI alone.
