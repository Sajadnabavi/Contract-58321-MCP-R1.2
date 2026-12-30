import unittest

from contract58321_probability_contract import aggregate_joint_score_grid


class UnifiedProbabilityContractTests(unittest.TestCase):
    def test_exact_score_and_class_are_derived_from_same_grid(self):
        grid = {
            "0-0": 0.05, "1-1": 0.10, "2-2": 0.04,
            "1-0": 0.12, "2-0": 0.08, "2-1": 0.10,
            "0-1": 0.09, "0-2": 0.07, "1-2": 0.10,
            "3-1": 0.06, "1-3": 0.08, "3-3": 0.04, "4-4": 0.06,
        }
        out = aggregate_joint_score_grid(grid, tail_mass=0.01, max_tail_mass=0.02)
        self.assertEqual(out["top_exact_score"], "1-1")
        self.assertEqual(out["top_aggregated_class"], "1")
        self.assertAlmostEqual(sum(out["vector"].values()), 1.0)
        self.assertEqual(out["absolute_class_probability_error_bound"], 0.01)

    def test_draw_aggregates_all_k_k_cells(self):
        grid = {"0-0": 0.10, "1-1": 0.20, "2-2": 0.15,
                "1-0": 0.20, "0-1": 0.15, "2-1": 0.10, "1-2": 0.09}
        out = aggregate_joint_score_grid(grid, tail_mass=0.01, max_tail_mass=0.02)
        self.assertAlmostEqual(out["vector"]["X"], (0.10 + 0.20 + 0.15) / 0.99)

    def test_rejects_tail_above_tolerance(self):
        with self.assertRaisesRegex(ValueError, "tail exceeds"):
            aggregate_joint_score_grid({"0-0": 0.8, "1-0": 0.1}, tail_mass=0.1)

    def test_rejects_invalid_mass(self):
        with self.assertRaises(ValueError):
            aggregate_joint_score_grid({"0-0": 0.7}, tail_mass=0.1)

    def test_rejects_negative_or_nonfinite_cells(self):
        for bad in (-0.1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                aggregate_joint_score_grid({"0-0": bad}, tail_mass=0.0)


if __name__ == "__main__":
    unittest.main()
