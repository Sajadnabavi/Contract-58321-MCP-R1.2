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
