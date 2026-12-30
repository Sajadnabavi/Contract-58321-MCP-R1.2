import contract58321_numerical_verification as invae


def _calculation(**overrides):
    record = {
        "calculation_id": "calc-1", "raw_inputs": {"goals_for": 8, "matches": 5},
        "input_units": {"goals_for": "goals", "matches": "matches"},
        "source_manifest": [{"source_id": "source-a", "sha256": "abc", "retrieved_at": "2026-12-30T00:00:00Z"}],
        "formula": "goals_for / matches", "formula_version": "1.0", "code_version": "abc123",
        "independent_method": "separate arithmetic implementation", "independent_code_version": "ind-1",
        "parameters": {}, "primary_output": {"rate": 1.6},
        "independent_output": {"rate": 1.6}, "reference_output": {"rate": 1.6},
    }
    record.update(overrides)
    return record


def test_independent_recomputation_and_reference_pass():
    result = invae.verify_calculation(_calculation())
    assert result["status"] == "PASS"
    assert result["independent_recomputation_present"]
    assert result["reference_comparison_present"]
    assert len(result["input_sha256"]) == 64


def test_numerical_disagreement_fails():
    result = invae.verify_calculation(_calculation(independent_output={"rate": 1.9}))
    assert result["status"] == "FAIL"
    assert result["reason"] == "NUMERICAL_MISMATCH"


def test_missing_provenance_blocks():
    result = invae.verify_calculation(_calculation(source_manifest=[]))
    assert result["status"] == "BLOCKED"


def test_nonfinite_values_fail_closed():
    result = invae.verify_calculation(_calculation(primary_output={"rate": float("nan")}))
    assert result["status"] == "FAIL"


def test_omitted_task_cannot_be_passed():
    result = invae.audit_expected_tasks(["fetch-source", "recompute"], [
        {"task_id": "fetch-source", "status": "PASS", "attempts": 1, "evidence": ["log:1"]}
    ])
    assert result["status"] == "FAIL"
    assert result["missing_task_ids"] == ["recompute"]


def test_unsupported_pass_claim_is_rejected():
    result = invae.audit_expected_tasks(["calc"], [
        {"task_id": "calc", "status": "PASS", "attempts": 0, "evidence": []}
    ])
    assert result["status"] == "FAIL"
    assert result["violations"][0]["reason"] == "UNSUPPORTED_PASS_CLAIM"


def test_blocked_task_requires_attempt_and_evidence():
    result = invae.audit_expected_tasks(["provider"], [
        {"task_id": "provider", "status": "BLOCKED", "attempts": 0, "reason": "timeout", "evidence": []}
    ])
    assert result["status"] == "FAIL"


def test_mandatory_test_classes_are_not_assumed_passed():
    result = invae.audit_test_evidence([])
    assert result["status"] == "BLOCKED"
    assert len(result["missing_test_classes"]) == len(invae.REQUIRED_TEST_CLASSES)


def test_run_certificate_is_fail_closed_without_test_evidence():
    result = invae.build_run_certificate(
        run_id="RUN1", calculation_records=[_calculation()],
        expected_tasks=["calc"], task_records=[
            {"task_id": "calc", "status": "PASS", "attempts": 1, "evidence": ["record:calc-1"]}
        ], test_records=[])
    assert result["status"] == "BLOCKED"
    assert result["forecast_consumer_authorized"] is False



def _goal_rows(goals_for, goals_against):
    return [{"goals_for": gf, "goals_against": ga}
            for gf, ga in zip(goals_for, goals_against)]


def test_goal_rate_verification_checks_both_teams_and_both_windows():
    home = _goal_rows([2, 1, 3, 0, 2], [0, 1, 1, 2, 0])
    away = _goal_rows([1, 0, 2, 1, 1], [2, 2, 1, 0, 3])
    primary_home = {"lambda": round((((sum(x["goals_for"] for x in home) + .5) / 5.5) *
                                      ((sum(x["goals_against"] for x in away) + .5) / 5.5)) ** .5, 8)}
    primary_away = {"lambda": round((((sum(x["goals_for"] for x in away) + .5) / 5.5) *
                                      ((sum(x["goals_against"] for x in home) + .5) / 5.5)) ** .5, 8)}
    manifest = [{"source_id": "provider://matches", "sha256": "a" * 64,
                 "retrieved_at": "2026-12-30T00:00:00Z"}]
    result = invae.verify_expected_goal_rates(
        run_id="RUN1", home_attack=home, home_defence=away,
        away_attack=away, away_defence=home,
        primary_home=primary_home, primary_away=primary_away,
        source_manifest=manifest)
    assert result["status"] == "PASS"
    assert result["forecast_goal_rate_consumption_authorized"] is True


def test_goal_rate_verification_detects_wrong_goal_magnitude():
    home = _goal_rows([4, 3, 5, 4, 4], [0, 1, 0, 1, 0])
    away = _goal_rows([0, 1, 0, 0, 1], [3, 4, 2, 4, 3])
    manifest = [{"source_id": "provider://matches", "sha256": "b" * 64,
                 "retrieved_at": "2026-12-30T00:00:00Z"}]
    result = invae.verify_expected_goal_rates(
        run_id="RUN2L", home_attack=home, home_defence=away,
        away_attack=away, away_defence=home,
        primary_home={"lambda": 5.0}, primary_away={"lambda": 0.1},
        source_manifest=manifest)
    assert result["status"] == "FAIL"
    assert result["forecast_goal_rate_consumption_authorized"] is False


def test_goal_rate_verification_blocks_without_source_provenance():
    rows = _goal_rows([1, 2, 0, 1, 2], [0, 1, 2, 0, 1])
    result = invae.verify_expected_goal_rates(
        run_id="RUN1", home_attack=rows, home_defence=rows,
        away_attack=rows, away_defence=rows,
        primary_home={"lambda": 1.0}, primary_away={"lambda": 1.0},
        source_manifest=[])
    assert result["status"] == "BLOCKED"


def test_score_distribution_verification_detects_bad_scoreline_mass():
    import math
    from math import factorial
    lh, la, support = 1.2, 0.9, 18
    grid = {}
    for h in range(support + 1):
        for a in range(support + 1):
            grid[f"{h}-{a}"] = (math.exp(-lh) * lh ** h / factorial(h)) * (
                math.exp(-la) * la ** a / factorial(a))
    mass = {"1": 0.0, "X": 0.0, "2": 0.0}
    for key, value in grid.items():
        h, a = map(int, key.split("-"))
        mass["1" if h > a else "X" if h == a else "2"] += value
    total = sum(mass.values())
    result = invae.verify_score_distribution(run_id="RUN1", distribution={
        "lambda_home": lh, "lambda_away": la, "grid": grid,
        "tail_mass": 1.0 - sum(grid.values()),
        "p1": mass["1"] / total, "px": mass["X"] / total, "p2": mass["2"] / total,
    })
    assert result["status"] == "PASS"
    broken = dict(grid)
    broken["3-0"] *= 1.5
    failed = invae.verify_score_distribution(run_id="RUN1", distribution={
        "lambda_home": lh, "lambda_away": la, "grid": broken,
        "tail_mass": 1.0 - sum(broken.values()),
        "p1": mass["1"] / total, "px": mass["X"] / total, "p2": mass["2"] / total,
    })
    assert failed["status"] == "FAIL"
