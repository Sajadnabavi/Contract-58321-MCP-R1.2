from datetime import datetime, timezone
import pytest

from contract58321_free_feature_builder import _metrics, _utc, FeatureBuildError


def sample_rows(n=5):
    return [{"result": "W" if i % 2 == 0 else "D",
             "goals_for": 2 if i % 2 == 0 else 1,
             "goals_against": 0 if i % 2 == 0 else 1} for i in range(n)]


def test_metrics_are_derived_and_estimates_labelled():
    result = _metrics(sample_rows())
    assert result["sample_size"] == 5
    assert result["status"] == "VERIFIED_DERIVED_FROM_REAL_PROVIDER_RESULTS"
    assert result["estimated_scoring_rate"]["status"] == "ESTIMATED"
    assert result["estimated_conceding_rate"]["method"].startswith("Gamma-Poisson")


def test_metrics_accept_short_real_sample_as_partial_with_uncertainty():
    result = _metrics(sample_rows(4))
    assert result["sample_size"] == 4
    assert result["status"] == "ESTIMATED_PARTIAL_LOW_SAMPLE"
    assert result["sample_target_met"] is False
    assert result["low_sample_warning"]
    assert result["posterior_variance"]["scoring"] > 0


def test_metrics_keep_empty_sample_unknown_not_zero():
    result = _metrics([])
    assert result["status"] == "UNKNOWN_NO_VERIFIED_MATCHES"
    assert result["sample_size"] == 0
    assert result["metrics"] is None


def test_kickoff_requires_timezone():
    with pytest.raises(FeatureBuildError):
        _utc("2026-12-22T20:00:00")


def test_kickoff_normalizes_to_utc():
    assert _utc("2026-12-22T21:00:00+01:00") == datetime(2026, 12, 22, 20, tzinfo=timezone.utc)
