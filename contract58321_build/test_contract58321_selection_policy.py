import unittest
from contract58321_selection_policy import select_primary, select_survivor, calibration_readiness, calibrate_current_vector


class AMD302SelectionPolicyTests(unittest.TestCase):
    def test_draw_wins_when_within_two_pp_of_home_win(self):
        self.assertEqual(select_primary({"1": .36, "X": .375, "2": .265})["selected"], "X")

    def test_draw_wins_when_within_two_pp_of_away_win(self):
        self.assertEqual(select_primary({"1": .25, "X": .31, "2": .44})["selected"], "X")

    def test_exact_two_percentage_point_boundary_is_inclusive(self):
        self.assertEqual(select_primary({"1": .40, "X": .42, "2": .18})["selected"], "X")

    def test_close_home_away_requires_draw_pathway_support(self):
        vector = {"1": .39, "X": .20, "2": .41}
        self.assertEqual(select_primary(vector)["selected"], "2")
        self.assertEqual(select_primary(vector, draw_pathway_supported=True)["selected"], "X")

    def test_second_pick_reapplies_draw_gate_after_hard_zero(self):
        result = select_survivor({"1": .35, "X": .34, "2": .31}, "2")
        self.assertEqual(result["selected"], "X")
        self.assertEqual(result["conditional"]["2"], 0.0)

    def test_second_pick_cannot_restore_removed_draw(self):
        result = select_survivor({"1": .39, "X": .20, "2": .41}, "X")
        self.assertIn(result["selected"], ("1", "2"))
        self.assertEqual(result["conditional"]["X"], 0.0)

    def test_no_holdout_is_explicitly_not_calibrated(self):
        self.assertEqual(calibration_readiness({})["status"], "NOT_STATISTICALLY_CALIBRATED")

    def test_insufficient_settled_forecasts_preserve_raw_probabilities(self):
        raw = {"1": .40, "X": .30, "2": .30}
        result = calibrate_current_vector(raw, [])
        self.assertEqual(result["status"], "NOT_STATISTICALLY_CALIBRATED")
        self.assertEqual(result["probabilities"], raw)
        self.assertTrue(result["raw_probabilities_preserved"])


if __name__ == "__main__":
    unittest.main()
