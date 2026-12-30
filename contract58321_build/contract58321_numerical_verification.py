"""Independent Numerical Verification & Anti-Evasion Engine (INVAE).

Fail-closed, auditable verification primitives for Contract 58321.
This module verifies supplied calculation records; it never trusts a producer's
self-reported PASS without independently supplied recomputation/reference data.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math
from typing import Any

SCHEMA_VERSION = "58321.invae.v1"
ALLOWED_STATES = {"PASS", "FAIL", "BLOCKED", "UNKNOWN"}
REQUIRED_TEST_CLASSES = {
    "GOLDEN_REFERENCE", "PROPERTY_BASED", "BOUNDARY", "METAMORPHIC",
    "SENSITIVITY", "NUMERICAL_STABILITY", "REGRESSION", "MUTATION",
    "FAULT_INJECTION",
}


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False, default=str)


def digest(value: Any) -> str:
    return sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _numeric_leaves(value: Any, prefix: str = "$") -> dict[str, float]:
    if _finite_number(value):
        return {prefix: float(value)}
    if isinstance(value, dict):
        out = {}
        for key in sorted(value):
            out.update(_numeric_leaves(value[key], f"{prefix}.{key}"))
        return out
    if isinstance(value, list):
        out = {}
        for index, item in enumerate(value):
            out.update(_numeric_leaves(item, f"{prefix}[{index}]"))
        return out
    return {}


def verify_calculation(record: dict[str, Any]) -> dict[str, Any]:
    """Compare producer output with independently recomputed and optional reference outputs."""
    required = ("calculation_id", "raw_inputs", "input_units", "source_manifest",
                "formula", "formula_version", "code_version", "independent_method",
                "independent_code_version", "parameters", "primary_output",
                "independent_output", "reference_output")
    missing = [key for key in required if key not in record or record[key] is None]
    if missing:
        return {"schema_version": SCHEMA_VERSION, "status": "BLOCKED",
                "reason": "MISSING_REQUIRED_CALCULATION_EVIDENCE", "missing_fields": missing}
    if not isinstance(record["source_manifest"], list) or not record["source_manifest"]:
        return {"schema_version": SCHEMA_VERSION, "status": "BLOCKED",
                "reason": "EMPTY_SOURCE_MANIFEST"}
    for source in record["source_manifest"]:
        if not isinstance(source, dict) or not all(source.get(key) for key in
                ("source_id", "sha256", "retrieved_at")):
            return {"schema_version": SCHEMA_VERSION, "status": "BLOCKED",
                    "reason": "INCOMPLETE_SOURCE_PROVENANCE"}
    if not isinstance(record["input_units"], dict) or not record["input_units"]:
        return {"schema_version": SCHEMA_VERSION, "status": "BLOCKED",
                "reason": "MISSING_INPUT_UNITS"}
    if not isinstance(record["formula"], str) or not record["formula"].strip():
        return {"schema_version": SCHEMA_VERSION, "status": "BLOCKED", "reason": "EMPTY_FORMULA"}
    if not all(isinstance(record[key], str) and record[key].strip() for key in
               ("formula_version", "code_version", "independent_method", "independent_code_version")):
        return {"schema_version": SCHEMA_VERSION, "status": "BLOCKED", "reason": "UNVERSIONED_METHOD"}
    try:
        input_hash = digest(record["raw_inputs"])
        primary = _numeric_leaves(record["primary_output"])
        independent = _numeric_leaves(record["independent_output"])
        reference = _numeric_leaves(record["reference_output"])
    except (TypeError, ValueError):
        return {"schema_version": SCHEMA_VERSION, "status": "FAIL", "reason": "NON_CANONICAL_OR_NONFINITE_INPUT"}
    if not primary or primary.keys() != independent.keys():
        return {"schema_version": SCHEMA_VERSION, "status": "FAIL",
                "reason": "OUTPUT_SHAPE_OR_NUMERIC_CONTENT_MISMATCH"}
    if not reference or reference.keys() != primary.keys():
        return {"schema_version": SCHEMA_VERSION, "status": "FAIL",
                "reason": "REFERENCE_SHAPE_MISMATCH"}
    atol = record.get("absolute_tolerance", 1e-10)
    rtol = record.get("relative_tolerance", 1e-8)
    if not _finite_number(atol) or not _finite_number(rtol) or atol < 0 or rtol < 0:
        return {"schema_version": SCHEMA_VERSION, "status": "FAIL", "reason": "INVALID_TOLERANCE"}
    comparisons = {}
    for key, actual in primary.items():
        expected = independent[key]
        limit = float(atol) + float(rtol) * abs(expected)
        comparisons[key] = {"primary": actual, "independent": expected,
                            "absolute_error": abs(actual - expected), "allowed_error": limit,
                            "independent_match": abs(actual - expected) <= limit}
        if reference is not None:
            ref = reference[key]
            comparisons[key]["reference"] = ref
            comparisons[key]["reference_match"] = abs(actual - ref) <= float(atol) + float(rtol) * abs(ref)
    independent_ok = all(row["independent_match"] for row in comparisons.values())
    reference_ok = all(row["reference_match"] for row in comparisons.values())
    status = "PASS" if independent_ok and reference_ok else "FAIL"
    return {
        "schema_version": SCHEMA_VERSION, "status": status,
        "calculation_id": str(record["calculation_id"]),
        "input_sha256": input_hash, "method_sha256": digest({
            "formula": record["formula"], "formula_version": record["formula_version"],
            "code_version": record["code_version"], "independent_method": record["independent_method"],\n            "independent_code_version": record["independent_code_version"], "parameters": record["parameters"],
            "input_units": record["input_units"],
        }),
        "independent_recomputation_present": True,
        "reference_comparison_present": True,
        "comparisons": comparisons,
        "reason": "INDEPENDENT_AND_REFERENCE_CHECKS_PASSED" if status == "PASS" else "NUMERICAL_MISMATCH",
    }


def audit_expected_tasks(expected_tasks: list[str], task_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Reject omitted, skipped, silent, or unsupported task completion claims."""
    by_id = {}
    duplicates = []
    for row in task_records:
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            continue
        if task_id in by_id:
            duplicates.append(task_id)
        by_id[task_id] = row
    missing = sorted(set(expected_tasks) - set(by_id))
    unexpected = sorted(set(by_id) - set(expected_tasks))
    violations = []
    normalized = {}
    for task_id in expected_tasks:
        row = by_id.get(task_id)
        if row is None:
            normalized[task_id] = "UNKNOWN"
            continue
        state = row.get("status")
        attempts = row.get("attempts")
        evidence = row.get("evidence")
        if state not in ALLOWED_STATES:
            violations.append({"task_id": task_id, "reason": "INVALID_OR_SILENT_STATUS"})
        elif state == "PASS" and (not isinstance(attempts, int) or attempts < 1 or
                                  not isinstance(evidence, list) or not evidence):
            violations.append({"task_id": task_id, "reason": "UNSUPPORTED_PASS_CLAIM"})
        elif state in {"FAIL", "BLOCKED"} and (not isinstance(attempts, int) or attempts < 1 or
                                                not row.get("reason") or
                                                not isinstance(evidence, list) or not evidence):
            violations.append({"task_id": task_id, "reason": "UNSUPPORTED_FAILURE_OR_BLOCK"})
        normalized[task_id] = state if state in ALLOWED_STATES else "UNKNOWN"
    if duplicates:
        violations.append({"reason": "DUPLICATE_TASK_RECORDS", "task_ids": sorted(set(duplicates))})
    status = "PASS" if not missing and not unexpected and not violations and all(
        state == "PASS" for state in normalized.values()) else "FAIL"
    return {"schema_version": SCHEMA_VERSION, "status": status,
            "expected_task_count": len(expected_tasks), "task_states": normalized,
            "missing_task_ids": missing, "unexpected_task_ids": unexpected,
            "violations": violations,
            "policy": "OMITTED_SKIPPED_UNKNOWN_OR_UNSUPPORTED_TASKS_NEVER_PASS"}


def audit_test_evidence(test_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Require evidence for each mandatory verification family."""
    by_class = {row.get("test_class"): row for row in test_records if isinstance(row, dict)}
    missing = sorted(REQUIRED_TEST_CLASSES - set(by_class))
    failures = []
    for test_class in sorted(REQUIRED_TEST_CLASSES & set(by_class)):
        row = by_class[test_class]
        if row.get("status") != "PASS" or not row.get("evidence_ref") or not row.get("executed_at"):
            failures.append({"test_class": test_class, "reason": "MISSING_EXECUTION_OR_EVIDENCE"})
    return {"schema_version": SCHEMA_VERSION,
            "status": "PASS" if not missing and not failures else "BLOCKED",
            "missing_test_classes": missing, "failures": failures,
            "required_test_classes": sorted(REQUIRED_TEST_CLASSES)}


def build_run_certificate(*, run_id: str, calculation_records: list[dict[str, Any]],
                          expected_tasks: list[str], task_records: list[dict[str, Any]],
                          test_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Produce a separate fail-closed certificate for one run only."""
    calculations = [verify_calculation(row) for row in calculation_records]
    tasks = audit_expected_tasks(expected_tasks, task_records)
    tests = audit_test_evidence(test_records)
    complete = bool(calculations) and all(x["status"] == "PASS" for x in calculations)
    status = "PASS" if complete and tasks["status"] == "PASS" and tests["status"] == "PASS" else "BLOCKED"
    payload = {"schema_version": SCHEMA_VERSION, "run_id": run_id, "status": status,
               "calculations": calculations, "task_audit": tasks, "test_audit": tests,
               "forecast_consumer_authorized": status == "PASS"}
    payload["certificate_sha256"] = digest(payload)
    return payload
