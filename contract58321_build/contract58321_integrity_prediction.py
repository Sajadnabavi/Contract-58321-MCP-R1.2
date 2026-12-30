"""Native AMD257 prediction wrapper with AMD full-spectrum integrity evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from contract58321_amd257_pipeline import run_pipeline_by_names
from contract58321_integrity_evidence import acquire_integrity_evidence
from contract58321_numerical_verification import build_run_certificate


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home-team-name", required=True)
    parser.add_argument("--away-team-name", required=True)
    parser.add_argument("--league-shortcut", required=True)
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--kickoff-utc")
    parser.add_argument("--mc-samples", type=int, default=1_000_000)
    parser.add_argument("--output", default="contract58321_build/data/amd257/prediction.json")
    args = parser.parse_args()

    result = run_pipeline_by_names(
        args.home_team_name, args.away_team_name, args.league_shortcut,
        args.season, kickoff_utc=args.kickoff_utc, mc_samples=args.mc_samples,
    )
    fixture = result.get("fixture") or {}
    integrity_fixture = {
        "fixture_id": str(fixture.get("match_id") or
                          f"{fixture.get('home_team_id','UNKNOWN')}-{fixture.get('away_team_id','UNKNOWN')}-{fixture.get('kickoff_utc','UNKNOWN')}"),
        "kickoff_utc": fixture.get("kickoff_utc") or args.kickoff_utc,
    }
    try:
        integrity = acquire_integrity_evidence(fixture=integrity_fixture)
    except Exception as exc:
        integrity = {
            "schema_version": "58321.integrity-evidence.v1",
            "status": "COLLECTOR_FAILURE",
            "failure_type": type(exc).__name__,
            "failure_reason": str(exc)[:300],
            "consumer_contract": {"numeric_forecast_effect": "NONE"},
        }
    result["amd_integrity_evidence"] = integrity

    # Fail-closed until native pipeline emits complete, independently verifiable
    # numerical calculation records and evidence-backed test/task ledgers.
    invae_expected_tasks = ["raw_input_provenance", "independent_recomputation",
                            "reference_comparison", "run_specific_lineage"]
    invae = {
        "run1": build_run_certificate(
            run_id="RUN1", calculation_records=[],
            expected_tasks=invae_expected_tasks, task_records=[], test_records=[]),
        "run2l": build_run_certificate(
            run_id="RUN2L", calculation_records=[],
            expected_tasks=invae_expected_tasks, task_records=[], test_records=[]),
        "policy": "BLOCK_FORECAST_CONSUMPTION_UNTIL_BOTH_RUN_CERTIFICATES_PASS",
    }
    invae["status"] = ("PASS" if invae["run1"]["status"] == "PASS"
                       and invae["run2l"]["status"] == "PASS" else "BLOCKED")
    result["amd_invae_verification"] = invae
    result["contract_release_gate"] = {
        **(result.get("contract_release_gate") or {}),
        "amd_integrity_evidence": (
            "DIAGNOSTIC_ACQUISITION_EXECUTED_NOT_CALIBRATED"
            if integrity.get("status") == "EXECUTED"
            else "UNAVAILABLE_OR_FAILED_NOT_RELEASE_VALIDATED"
        ),
        "amd_integrity_numeric_consumer": "BLOCKED_MISSING_CALIBRATION_AND_OUT_OF_SAMPLE_VALIDATION",
        "amd_invae_numerical_verification": invae["status"],
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result.get("status"),
        "integrity_status": integrity.get("status"),
        "output": str(output),
    }))
    return 0 if result.get("status") else 2


if __name__ == "__main__":
    raise SystemExit(main())
