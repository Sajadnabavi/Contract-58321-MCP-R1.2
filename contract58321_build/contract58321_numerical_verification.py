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
            "code_version": record["code_version"], "independent_method": record["independent_method"],
            "independent_code_version": record["independent_code_version"], "parameters": record["parameters"],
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


def _independent_rate(goals: list[int], field: str) -> float:
    from decimal import Decimal, ROUND_HALF_EVEN
    if not goals:
        raise ValueError("empty goal window")
    total = sum(int(row[field]) for row in goals)
    n = len(goals)
    value = (Decimal(total) + Decimal("0.5")) / (Decimal(n) + Decimal("0.5"))
    return float(value.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN))


def _reference_rate(goals: list[int], field: str) -> float:
    from fractions import Fraction
    if not goals:
        raise ValueError("empty goal window")
    total = sum(int(row[field]) for row in goals)
    exact = Fraction(2 * total + 1, 2 * len(goals) + 1)
    return round(float(exact), 8)


def _validated_goal_rows(rows: list[dict[str, Any]]) -> bool:
    return bool(rows) and all(
        isinstance(row, dict)
        and isinstance(row.get("goals_for"), int) and not isinstance(row.get("goals_for"), bool)
        and isinstance(row.get("goals_against"), int) and not isinstance(row.get("goals_against"), bool)
        and row["goals_for"] >= 0 and row["goals_against"] >= 0
        for row in rows
    )


def verify_expected_goal_rates(*, run_id: str, home_attack: list[dict[str, Any]],
                               home_defence: list[dict[str, Any]],
                               away_attack: list[dict[str, Any]],
                               away_defence: list[dict[str, Any]],
                               primary_home: dict[str, Any], primary_away: dict[str, Any],
                               source_manifest: list[dict[str, Any]],
                               tolerance: float = 1e-8) -> dict[str, Any]:
    """Independently verify both team goal-rate estimates from raw match windows."""
    windows = {"home_attack": home_attack, "home_defence": home_defence,
               "away_attack": away_attack, "away_defence": away_defence}
    if not all(_validated_goal_rows(rows) for rows in windows.values()):
        return {"run_id": run_id, "status": "BLOCKED",
                "reason": "RAW_GOAL_WINDOWS_MISSING_OR_INVALID",
                "window_counts": {key: len(rows) for key, rows in windows.items()}}
    if not source_manifest or any(not all(row.get(k) for k in
            ("source_id", "sha256", "retrieved_at")) for row in source_manifest):
        return {"run_id": run_id, "status": "BLOCKED", "reason": "SOURCE_PROVENANCE_INCOMPLETE"}
    try:
        # Distinct implementation A: Decimal posterior arithmetic.
        ha = _independent_rate(home_attack, "goals_for")
        hc = _independent_rate(home_defence, "goals_against")
        aa = _independent_rate(away_attack, "goals_for")
        ac = _independent_rate(away_defence, "goals_against")
        independent = {"home_lambda": round(math.sqrt(ha * hc), 8),
                       "away_lambda": round(math.sqrt(aa * ac), 8)}
        # Distinct implementation B: exact rational posterior means before float conversion.
        hra = _reference_rate(home_attack, "goals_for")
        hrc = _reference_rate(home_defence, "goals_against")
        ara = _reference_rate(away_attack, "goals_for")
        arc = _reference_rate(away_defence, "goals_against")
        reference = {"home_lambda": round(math.sqrt(hra * hrc), 8),
                     "away_lambda": round(math.sqrt(ara * arc), 8)}
        primary = {"home_lambda": float(primary_home["lambda"]),
                   "away_lambda": float(primary_away["lambda"])}
        for key in ("home_lambda", "away_lambda"):
            for value in (primary[key], independent[key], reference[key]):
                if not math.isfinite(value) or value <= 0:
                    raise ValueError("nonfinite or nonpositive expected-goal rate")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        return {"run_id": run_id, "status": "FAIL",
                "reason": "GOAL_RATE_RECOMPUTATION_FAILED", "detail": str(exc)[:240]}
    comparisons = {}
    for key in primary:
        comparisons[key] = {
            "producer": primary[key], "decimal_independent": independent[key],
            "rational_reference": reference[key],
            "producer_vs_independent_error": abs(primary[key] - independent[key]),
            "producer_vs_reference_error": abs(primary[key] - reference[key]),
        }
    passed = all(row["producer_vs_independent_error"] <= tolerance and
                 row["producer_vs_reference_error"] <= tolerance
                 for row in comparisons.values())
    return {"run_id": run_id, "status": "PASS" if passed else "FAIL",
            "method": "Gamma-Poisson posterior mean + geometric attack/concession blend",
            "independent_method": "Decimal recomputation from raw windows",
            "reference_method": "Fraction exact posterior means + independent square root",
            "window_counts": {key: len(rows) for key, rows in windows.items()},
            "raw_window_sha256": {key: digest(rows) for key, rows in windows.items()},
            "source_manifest": source_manifest, "comparisons": comparisons,
            "expected_total_goals": primary["home_lambda"] + primary["away_lambda"],
            "tolerance": tolerance,
            "forecast_goal_rate_consumption_authorized": passed}


def _poisson_series(lam: float, tolerance: float) -> list[float]:
    if not math.isfinite(lam) or lam <= 0:
        raise ValueError("lambda must be finite and positive")
    probability = math.exp(-lam)
    values = [probability]
    cumulative = probability
    k = 0
    while 1.0 - cumulative > tolerance:
        k += 1
        probability *= lam / k
        values.append(probability)
        cumulative += probability
        if k > 10000:
            raise ArithmeticError("Poisson reference series did not converge")
    return values


def verify_score_distribution(*, run_id: str, distribution: dict[str, Any],
                              tolerance: float = 2e-8,
                              tail_tolerance: float = 1e-11) -> dict[str, Any]:
    """Recompute every displayed score cell and 1X2 masses without SciPy/Skellam."""
    try:
        lh, la = float(distribution["lambda_home"]), float(distribution["lambda_away"])
        grid = distribution["grid"]
        hp = _poisson_series(lh, tail_tolerance / 2)
        ap = _poisson_series(la, tail_tolerance / 2)
        primary_vector = {"1": float(distribution["p1"]),
                          "X": float(distribution["px"]),
                          "2": float(distribution["p2"])}
        if not isinstance(grid, dict) or not grid:
            raise ValueError("empty score grid")
        cell_checks = {}
        for score, value in grid.items():
            h, a = (int(part) for part in score.split("-", 1))
            independent = (hp[h] if h < len(hp) else 0.0) * (ap[a] if a < len(ap) else 0.0)
            cell_checks[score] = abs(float(value) - independent)
        support = min(len(hp), len(ap))
        p1 = px = p2 = 0.0
        for h in range(support):
            for a in range(support):
                mass = hp[h] * ap[a]
                if h > a: p1 += mass
                elif h == a: px += mass
                else: p2 += mass
        total = p1 + px + p2
        if total <= 0 or not math.isfinite(total):
            raise ArithmeticError("reference 1X2 mass invalid")
        reference_vector = {"1": p1 / total, "X": px / total, "2": p2 / total}
        vector_errors = {key: abs(primary_vector[key] - reference_vector[key])
                         for key in primary_vector}
        grid_mass = sum(float(value) for value in grid.values())
        tail = float(distribution["tail_mass"])
        tail_error = abs((grid_mass + tail) - 1.0)
        passed = (max(cell_checks.values(), default=float("inf")) <= tolerance
                  and max(vector_errors.values()) <= tolerance
                  and tail_error <= tolerance
                  and all(math.isfinite(x) and x >= 0 for x in primary_vector.values())
                  and abs(sum(primary_vector.values()) - 1.0) <= tolerance)
        return {"run_id": run_id, "status": "PASS" if passed else "FAIL",
                "independent_method": "direct Poisson recurrence and double-sum score aggregation",
                "producer_method": "SciPy Poisson/Skellam native score core",
                "score_cells_checked": len(cell_checks),
                "maximum_score_cell_absolute_error": max(cell_checks.values(), default=None),
                "producer_1x2": primary_vector, "independent_1x2": reference_vector,
                "1x2_absolute_errors": vector_errors,
                "grid_mass": grid_mass, "reported_tail_mass": tail,
                "grid_plus_tail_error": tail_error,
                "expected_home_goals": lh, "expected_away_goals": la,
                "expected_total_goals": lh + la,
                "forecast_score_distribution_authorized": passed}
    except (KeyError, TypeError, ValueError, OverflowError, ArithmeticError) as exc:
        return {"run_id": run_id, "status": "FAIL",
                "reason": "SCORE_DISTRIBUTION_RECOMPUTATION_FAILED",
                "detail": str(exc)[:240]}
