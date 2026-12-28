import unittest
from contract58321_advanced_math import posterior_predictive_team_diagnostic


class AdvancedMathTests(unittest.TestCase):
    def test_reproducible_and_full_probability_vector(self):
        args = ([1, 2, 0, 3, 1], [0, 1, 1, 2, 0])
        a = posterior_predictive_team_diagnostic(*args, simulations=5000, seed=19)
        b = posterior_predictive_team_diagnostic(*args, simulations=5000, seed=19)
        self.assertEqual(a, b)
        self.assertAlmostEqual(sum(a["diagnostic_1x2"].values()), 1.0, places=12)
        self.assertEqual(a["monte_carlo"]["attempted"], 5000)
        self.assertFalse(a["forecast_release_eligible"])

    def test_parameter_uncertainty_is_reported(self):
        r = posterior_predictive_team_diagnostic([1, 1, 2, 0, 1], [0, 0, 1, 1, 2], simulations=5000)
        for side in ("home_scoring_rate", "away_scoring_rate"):
            p = r["posterior"][side]
            self.assertGreater(p["variance"], 0)
            self.assertEqual(len(p["mc_interval_90"]), 2)
            self.assertLessEqual(p["mc_interval_90"][0], p["mc_interval_90"][1])

    def test_no_empty_or_invalid_samples(self):
        with self.assertRaises(ValueError):
            posterior_predictive_team_diagnostic([], [1, 2])
        with self.assertRaises(ValueError):
            posterior_predictive_team_diagnostic([1, -1], [1, 2])
        with self.assertRaises(ValueError):
            posterior_predictive_team_diagnostic([1], [2], simulations=10)

    def test_zero_goal_samples_are_not_zero_rate_defaults(self):
        r = posterior_predictive_team_diagnostic([0, 0, 0, 0, 0], [0, 0, 0, 0, 0], simulations=5000)
        self.assertGreater(r["posterior"]["home_scoring_rate"]["mean"], 0)
        self.assertGreater(r["posterior"]["away_scoring_rate"]["mean"], 0)
        self.assertEqual(r["training_sample"]["home_goals"], 0)


if __name__ == "__main__":
    unittest.main()
