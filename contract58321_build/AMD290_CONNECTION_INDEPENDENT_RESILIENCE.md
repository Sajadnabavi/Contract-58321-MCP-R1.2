# AMD290 — Connection-Independent Resilience

Additive contract amendment: zero-deletion, zero-skip, zero-fabrication, zero-silent-default, full-inheritance.

1. Provider/API/network failures are scoped to one acquisition route and must not terminate other routes or either prediction run.
2. Run1 and Run2-L are invoked independently. Run2-L does not receive Run1 evidence or derived probabilities.
3. All configured direct and alternate acquisition routes run before evidence reconstruction. Reconstruction is the final fallback.
4. Reconstructed values require method, non-empty evidence IDs, positive sample size, uncertainty, and passing validation. Missing evidence is never zero or a silent default.
5. Return per-run status, route event ledger, errors, uncertainty, and optional cross-run consistency diagnostics.
6. If either run is unresolved, mark the result partial and do not release it as a complete dual-run prediction.
7. A successful resilience gate does not bypass calibration, DNA consumption, draw pathways, evidence lineage, strength/context, or Double Chance gates.
8. Render and GitHub Actions remain auxiliary; their failures are separately observable and cannot gate native execution.

## Integration boundary

contract58321_resilience.py supplies the independent orchestration primitive. Actual native pipeline callers must wire the production acquisition adapters and domain validators. This module does not claim that a real provider was contacted or that a real match prediction was generated.

## Verification

test_contract58321_resilience.py covers route isolation, independent reconstruction, estimate rejection, estimator failure isolation, and consistency-check failure isolation.