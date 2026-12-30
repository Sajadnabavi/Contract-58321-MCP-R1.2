"""AMD361 regression tests: Run2-L complementary output must compare only X vs 2."""
import pytest

from contract58321_dual_run_orchestrator import (
    DualRunGateError,
    _select_run2l_survivor,
)


def test_run2l_always_removes_home_win_and_selects_away_when_conditional_mass_is_larger():
    selected, result = _select_run2l_survivor({"1": 0.417, "X": 0.2625, "2": 0.3205})
    assert selected == "2"
    assert result["conditional"] == pytest.approx({"1": 0.0, "X": 0.4502572899, "2": 0.5497427101})
    assert result["audit"]["removed_home_win_class"] == "1"
    assert result["audit"]["retained_classes"] == ["X", "2"]


def test_run2l_selects_draw_when_draw_is_larger_after_home_win_removal():
    selected, result = _select_run2l_survivor({"1": 0.60, "X": 0.25, "2": 0.15})
    assert selected == "X"
    assert result["conditional"]["X"] == pytest.approx(0.625)
    assert result["conditional"]["2"] == pytest.approx(0.375)


def test_exact_x2_tie_breaks_to_draw_without_changing_probabilities():
    selected, result = _select_run2l_survivor({"1": 0.2, "X": 0.4, "2": 0.4})
    assert selected == "X"
    assert result["conditional"]["X"] == pytest.approx(0.5)
    assert result["conditional"]["2"] == pytest.approx(0.5)


def test_run2l_rejects_any_attempt_to_remove_a_class_other_than_home_win():
    with pytest.raises(DualRunGateError, match="must hard-zero home-win class"):
        _select_run2l_survivor({"1": 0.3, "X": 0.3, "2": 0.4}, "X")


def test_run2l_rejects_zero_surviving_x2_mass():
    with pytest.raises(DualRunGateError, match="no surviving X/2 probability mass"):
        _select_run2l_survivor({"1": 1.0, "X": 0.0, "2": 0.0})
