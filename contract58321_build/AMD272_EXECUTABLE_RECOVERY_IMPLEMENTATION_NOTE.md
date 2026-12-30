# AMD272 executable recovery coordinator — implementation note

This change adds a small executable coordinator for AMD272's non-blocking recovery policy. It isolates the two acquisition calls and each module consumer, validates source/evidence identity, and records execution only when input IDs, method, output, and consumer identity are all present.

## Deliberate scope boundary

The coordinator is an executable library primitive and regression-tested independently. It does **not** by itself wire every existing provider, tactical engine, calibration registry, prediction route, MCP tool, or production service to the coordinator. Those integrations still require adapter-specific wiring and real fixture evidence. It does not claim calibrated 1/X/2 probabilities or authorize Double Chance release.

## Tests

Six unit tests cover independent execution, provider outage isolation, consumer outage isolation, incomplete execution proof, acquisition-ID reuse, and evidence-ID overlap.
