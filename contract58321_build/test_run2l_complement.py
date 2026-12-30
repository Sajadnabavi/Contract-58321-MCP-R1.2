"""AMD361 regression tests: Output 2 excludes Run1's selected class."""
import pytest

from contract58321_dual_run_orchestrator import (
    DualRunGateError,
    _select_run2l_survivor,
)


def test_run1_draw_means_run2l_compares_home_and_away_only():
    selected, result = _select_run2l_survivor({"1": 0.50, "X": 0.20, "2": 0.30}, "X")
    assert selected == "1"
    assert result["conditional"] == pytest.approx({"1": 0.625, "X": 0.0, "2": 0.375})
    assert result["audit"]["removed_run1_class"] == "X"
    assert result["audit"]["retained_classes"] == ["1", "2"]


def test_run1_home_win_means_run2l_compares_draw_and_away_only():
    selected, result = _select_run2l_survivor({"1": 0.417, "X": 0.2625, "2": 0.3205}, "1")
    assert selected == "2"
    assert result["conditional"] == pytest.approx({"1": 0.0, "X": 0.4502572899, "2": 0.5497427101})
    assert result["audit"]["retained_classes"] == ["X", "2"]


def test_run1_away_win_means_run2l_compares_home_and_draw_only():
    selected, result = _select_run2l_survivor({"1": 0.25, "X": 0.45, "2": 0.30}, "2")
    assert selected == "X"
    assert result["conditional"] == pytest.approx({"1": 0.3571428571, "X": 0.6428571429, "2": 0.0})
    assert result["audit"]["removed_run1_class"] == "2"
    assert result["audit"]["retained_classes"] == ["1", "X"]


def test_exact_tie_breaks_to_draw_when_draw_is_one_of_the_survivors():
    selected, result = _select_run2l_survivor({"1": 0.2, "X": 0.4, "2": 0.4}, "1")
    assert selected == "X"
    assert result["conditional"]["X"] == pytest.approx(0.5)
    assert result["conditional"]["2"] == pytest.approx(0.5)


def test_invalid_removed_class_is_rejected():
    with pytest.raises(DualRunGateError, match="Run1 selected class is invalid"):
        _select_run2l_survivor({"1": 0.3, "X": 0.3, "2": 0.4}, "invalid")


def test_zero_surviving_mass_fails_closed():
    with pytest.raises(DualRunGateError, match="no surviving probability mass"):
        _select_run2l_survivor({"1": 0.0, "X": 0.0, "2": 1.0}, "2")
