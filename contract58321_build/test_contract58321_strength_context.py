import pytest

from contract58321_strength_context import reconcile_strength_context, StrengthContextError


def rows(prefix, gf, ga):
    return [{"match_id": f"{prefix}-{i}", "source_id": f"provider:{prefix}:{i}",
             "goals_for": a, "goals_against": b} for i, (a, b) in enumerate(zip(gf, ga))]


def test_strength_context_keeps_runs_independent_and_flags_weaker_selected_team():
    strong = rows("h", [2, 2, 1, 3, 2], [0, 1, 0, 1, 1])
    weak = rows("a", [0, 1, 0, 1, 0], [2, 2, 1, 2, 3])
    out = reconcile_strength_context(
        run1_home=strong, run1_away=weak,
        run2l_home=weak, run2l_away=strong,
        run1_selected="2", run2l_selected="1")
    assert out["runs_independent"] is True
    assert out["probabilities_or_lambdas_changed"] is False
    assert out["run1"]["candidate_is_weaker_on_both_recent_points_and_goal_difference"] is True
    assert out["run2l"]["candidate_is_weaker_on_both_recent_points_and_goal_difference"] is True
    assert out["run1"]["home"]["match_ids"] != out["run2l"]["home"]["match_ids"]
    assert out["status"] == "BLOCKED_UNVERIFIED_STRENGTH_CONTEXT"


def test_strength_context_does_not_invent_strength_when_sample_is_short():
    five = rows("h", [1, 1, 0, 2, 1], [0, 1, 0, 1, 1])
    four = rows("a", [1, 0, 2, 1], [1, 1, 0, 2])
    out = reconcile_strength_context(
        run1_home=five, run1_away=four, run2l_home=five, run2l_away=four,
        run1_selected="1", run2l_selected="2")
    assert out["run1"]["away"]["status"] == "BLOCKED_INSUFFICIENT_SAMPLE"
    assert out["run1"]["home_minus_away_recent_form"] is None
    assert out["run1"]["candidate_is_weaker_on_both_recent_points_and_goal_difference"] is None


def test_strength_context_rejects_invalid_selected_class():
    five = rows("x", [1, 1, 0, 2, 1], [0, 1, 0, 1, 1])
    with pytest.raises(StrengthContextError):
        reconcile_strength_context(
            run1_home=five, run1_away=five, run2l_home=five, run2l_away=five,
            run1_selected="D", run2l_selected="X")
