from run_amd274_global_training import classify_run_pair


def run(status):
    return {"status": status}


def test_two_present_but_blocked_runs_are_not_reported_as_paired():
    status, audit = classify_run_pair({
        "RUN1": run("BLOCKED_ROLLING_ORIGIN_METRICS_NOT_CONFIDENTLY_BETTER"),
        "RUN2L": run("BLOCKED_INSUFFICIENT_ROLLING_ORIGIN_HOLDOUT"),
    })
    assert status == "UNVALIDATED"
    assert audit["both_runs_independently_validated"] is False


def test_two_historical_diagnostics_form_only_a_historical_pair():
    status, audit = classify_run_pair({
        "RUN1": run("ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY"),
        "RUN2L": run("ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY"),
    })
    assert status == "PAIRED_HISTORICAL_DIAGNOSTIC_ONLY"
    assert audit["both_runs_independently_validated"] is True
    assert audit["production_candidate_pair"] is False


def test_two_candidates_form_a_candidate_pair_but_not_release_authorization():
    status, audit = classify_run_pair({
        "RUN1": run("ROLLING_ORIGIN_VALIDATED_CANDIDATE"),
        "RUN2L": run("ROLLING_ORIGIN_VALIDATED_CANDIDATE"),
    })
    assert status == "PAIRED_PRODUCTION_CANDIDATE"
    assert audit["production_candidate_pair"] is True


def test_one_valid_run_is_partial_validation():
    status, audit = classify_run_pair({
        "RUN1": run("ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY"),
        "RUN2L": run("BLOCKED_INSUFFICIENT_ROLLING_ORIGIN_HOLDOUT"),
    })
    assert status == "PARTIAL_VALIDATION"
    assert audit["both_runs_independently_validated"] is False


def test_missing_runs_are_not_silently_defaulted_to_a_pair():
    assert classify_run_pair({})[0] == "NO_RUNS"
    assert classify_run_pair({"RUN1": run("BLOCKED")})[0] == "PARTIAL"
