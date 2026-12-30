"""AMD: mandatory no-partial-release regression tests."""
import pytest

from contract58321_dual_run_orchestrator import (
    DualRunGateError,
    _sample_gate,
    _t10_status,
)


def test_run1_four_match_window_is_rejected_before_forecast():
    bundle = {
        "source_ledger": [{"source_id": "s1"}],
        "evidence_record_ids": ["e1"],
        "samples": {"home_recent": [{}, {}, {}, {}], "away_recent": [{}, {}, {}, {}]},
    }
    with pytest.raises(DualRunGateError, match="at least five"):
        _sample_gate(bundle, "RUN1", "2026-12-31T12:00:00Z")


def test_run2l_four_match_window_is_rejected_before_forecast():
    bundle = {
        "source_ledger": [{"source_id": "s1"}],
        "evidence_record_ids": ["e1"],
        "samples": {"home_team_home": [{}, {}, {}, {}], "away_team_away": [{}, {}, {}, {}]},
    }
    with pytest.raises(DualRunGateError, match="at least five"):
        _sample_gate(bundle, "RUN2L", "2026-12-31T12:00:00Z")


def test_missing_exact_stadium_local_t10_aborts_instead_of_downgrading():
    with pytest.raises(DualRunGateError):
        _t10_status({}, "2026-12-31T12:00:00Z")
