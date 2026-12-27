import unittest
from contract58321_strength_draw_audit import (
    StrengthDrawError, build_run_profile, CalibrationRegistry,
    calibrated_probabilities,
)

KICK = "2026-12-28T12:00:00Z"

def rows(prefix, venue="HOME", gf=2, ga=0, opp=0.6):
    return [{
        "match_id": f"{prefix}{i}", "date": f"2026-12-{20-i:02d}T12:00:00Z",
        "venue": venue, "goals_for": gf, "goals_against": ga,
        "opponent_strength": opp, "source_id": f"src:{prefix}{i}",
    } for i in range(5)]

class TestStrengthDrawAudit(unittest.TestCase):
    def test_run1_and_run2l_require_different_venue_contracts(self):
        r1 = build_run_profile(run_id="RUN1", kickoff_utc=KICK,
                               home_rows=rows("h"), away_rows=rows("a", "AWAY"))
        self.assertEqual(r1["forecast_status"],
                         "BLOCKED_NO_CHRONOLOGICALLY_VALIDATED_STRENGTH_DRAW_COEFFICIENTS")
        # These are valid venue-specific Run2-L samples: home side at home,
        # away side away. A separate invalid-scope case is tested below.
        r2 = build_run_profile(run_id="RUN2L", kickoff_utc=KICK,
                               home_rows=rows("h", "HOME"), away_rows=rows("a", "AWAY"))
        self.assertEqual(r2["home"]["scope"], "HOME_ONLY")
        with self.assertRaises(StrengthDrawError):
            build_run_profile(run_id="RUN2L", kickoff_utc=KICK,
                               home_rows=rows("h", "AWAY"), away_rows=rows("a", "AWAY"))

    def test_run2l_accepts_home_home_and_away_away_only(self):
        out = build_run_profile(run_id="RUN2L", kickoff_utc=KICK,
                                home_rows=rows("h", "HOME"),
                                away_rows=rows("a", "AWAY"))
        self.assertEqual(out["home"]["scope"], "HOME_ONLY")
        self.assertEqual(out["away"]["scope"], "AWAY_ONLY")

    def test_draw_pathways_not_fabricated_from_scores(self):
        out = build_run_profile(run_id="RUN1", kickoff_utc=KICK,
                                home_rows=rows("h", gf=1, ga=1),
                                away_rows=rows("a", "AWAY", gf=0, ga=0))
        self.assertEqual(out["draw_diagnostics"]["score_state_transitions"],
                         "UNKNOWN_NO_EVENT_TIMELINES")
        self.assertEqual(out["draw_diagnostics"]["full_k_k_scoreline_distribution"],
                         "NOT_ESTIMABLE_FROM_FINAL_RESULTS_ONLY")

    def test_invalid_or_nonchronological_registry_fails_closed(self):
        reg = CalibrationRegistry("test", "2026-01-01T00:00:00Z",
            "2025-01-01T00:00:00Z", 100, .6, .5, 1.0, .9,
            {"1":{"x":1}, "X":{"x":1}, "2":{"x":1}})
        with self.assertRaises(StrengthDrawError):
            calibrated_probabilities({"x":1}, reg)

    def test_valid_registry_consumes_all_three_classes(self):
        reg = CalibrationRegistry("test", "2025-01-01T00:00:00Z",
            "2025-02-01T00:00:00Z", 100, .6, .5, 1.0, .9,
            {"1":{"x":1}, "X":{"x":2}, "2":{"x":-1}})
        out = calibrated_probabilities({"x":.2}, reg)
        self.assertAlmostEqual(sum(out["probabilities"].values()), 1.0)
        self.assertGreater(out["probabilities"]["X"], 0)

if __name__ == "__main__":
    unittest.main()
