# AMD302 — Mandatory automatic recalibration audit and draw-aware selection

Status: SOURCE IMPLEMENTED / CI AND FULL PYTEST PASSED ON 610f4239c88a771a161c53270d62228ec86673ef / MERGE, LIVE DEPLOYMENT AND PERSISTENT STORAGE PENDING

## Scope
This amendment is additive. It does not delete or weaken prior AMD requirements, engine gates, evidence lineage, Run1/Run2-L independence, or the Double Chance lock.

## Mandatory automatic selection policy
After a complete 1/X/2 vector is validated:
1. If |P(1)-P(X)| <= 0.02, select X.
2. If |P(2)-P(X)| <= 0.02, select X.
3. The 2pp boundary is inclusive.
4. If |P(1)-P(2)| <= 0.02, select X only when `evidence_manifest.draw_pathway_support.RUN1` has `status=VERIFIED` and non-empty `evidence_record_ids`.
5. The same draw-vs-surviving-win rule is reapplied to Run2-L after hard-zeroing the Run1 class. A hard-zeroed class cannot be restored as the second pick.

## Calibration policy
Every execution must emit a calibration-readiness audit. Every four-engine execution automatically attempts multiclass temperature scaling separately for each engine and each run, using `evidence_manifest.settled_forecast_records`. Each record must contain `forecast_id`, timezone-aware `issued_at_utc`, `engine`, `run` (`RUN1` or `RUN2L`), a complete 1/X/2 `probabilities` vector, and settled `actual` class. The close-1-vs-2 draw preference additionally requires `evidence_manifest.draw_pathway_support.RUN1 = {status: VERIFIED, evidence_record_ids: [...non-empty...]}`. At least 30 earlier training records and 10 later holdout records are required for each engine/run. Temperature is fitted only on the earlier chronological records and is accepted only when BOTH multiclass Brier score and Log Loss improve on the later holdout. The fitted temperature is then applied to the current vector before the AMD302 selection gates. If records are absent, insufficient, malformed, or fail holdout, raw probabilities are preserved and status is explicitly NOT_STATISTICALLY_CALIBRATED / REJECTED. Match results without archived prior forecast probabilities are not calibration records. No synthetic outcomes or coefficients are fabricated.

## Audit fields
Selection returns policy ID, normalized vector, absolute gaps, inclusive boundary, draw-support flag, reason, and selected class. Per-engine/run calibration audit reports training/holdout counts, temperature, Brier and Log Loss comparison, whether calibration was accepted, and whether raw probabilities were preserved.

## Acceptance boundary
Source changes are not production acceptance. Required: unit tests, full existing suite, CI, real evidence packages for both runs, four-engine consumption, chronological calibration fitting/validation, and live runtime verification. Do not claim the prediction is statistically calibrated merely because the selection rule ran.


## AMD302 forecast archive

The service now maintains an append-only SQLite archive:
- Every accepted four-engine execution writes eight probability records: four engines × RUN1/RUN2L.
- The active AMD257 results-only route writes two records: RUN1 and RUN2L. Each record stores the exact issued probability vector, fixture key, kickoff, model revision, evidence-manifest fingerprint, engine-output fingerprint, and run-specific evidence IDs.
- The next prediction loads only records with a separately verified settlement, then attempts temperature calibration independently for each engine/run. A minimum of 30 chronological training records plus 10 later holdout records is required per engine/run; both Brier and Log Loss must improve on holdout.
- Settlements are not caller-entered scores. On the next prediction execution, the service automatically checks overdue forecasts with an archived OpenLigaDB `getmatchdata` lookup URL, verifies home/away identity and kickoff, requires an explicit final-result record, computes the response SHA-256, and appends the derived 1/X/2 result. One result response is reused for every engine/run record for the same fixture. Duplicate settlement is rejected.
- The explicit settlement MCP tool remains available for a one-off verification. Automatic settlement currently supports OpenLigaDB only; other provider sources remain pending rather than being guessed.
- MCP tools: `contract58321_forecast_archive_status` and `contract58321_settle_forecast_result`.

Database path: `/var/data/contract58321_forecast_archive.sqlite3`.

**Important durability boundary:** the Render service is currently on the free plan and no persistent disk is declared here. The archive is operational within the running container but can be lost on restart/redeploy. Do not set `CONTRACT58321_ARCHIVE_DURABLE=1` or claim durable production archiving until a persistent disk or managed database is explicitly provisioned and verified. This patch does not change the service plan or incur storage charges.

The archive schema, source verification, duplicate-settlement guard, and fail-closed calibration feed are covered by `test_contract58321_forecast_archive.py`.


## Verification record

- GitHub CI run `52407525234`: container build and full pytest suite passed after automatic overdue settlement was added.
- AMD302 archive workflow run `52407525235`: compileall, complete test suite, archive/regression tests, and archive schema smoke test passed.
- Tested source commit: `7032c762b8977c7e6c0f41da855878b7c05158a8`. Subsequent changes only clarify the automatic settlement trigger and update this documentation.
- The PR remains open and unmerged. Render deployment and durable storage are not yet verified.
