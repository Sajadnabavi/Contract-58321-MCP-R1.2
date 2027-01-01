import unittest
from contract58321_amd373_double_chance_validation import evaluate_double_chance

class DoubleChanceGateTests(unittest.TestCase):
    def test_equal_probabilities_are_only_two_thirds(self):
        v={"method":"CHRONOLOGICAL_ROLLING_ORIGIN_TOP_TWO","no_leakage":True,
           "holdout_matches":500,"covered_matches":490,"validation_id":"test"}
        r=evaluate_double_chance({"1":1/3,"X":1/3,"2":1/3},v)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertAlmostEqual(r["predicted_coverage"],2/3)

    def test_candidate_passes_only_with_strong_holdout(self):
        v={"method":"CHRONOLOGICAL_ROLLING_ORIGIN_TOP_TWO","no_leakage":True,
           "holdout_matches":500,"covered_matches":470,"validation_id":"test"}
        r=evaluate_double_chance({"1":.52,"X":.36,"2":.12},v)
        self.assertEqual(r["status"],"VALIDATED_TOP_TWO_CANDIDATE")
        self.assertEqual(set(r["selected_outcomes"]),{"1","X"})
        self.assertGreater(r["holdout_wilson_95_lower_bound"],.85)

    def test_conditional_probabilities_are_not_forced_to_fifty_fifty(self):
        v={"method":"CHRONOLOGICAL_ROLLING_ORIGIN_TOP_TWO","no_leakage":True,
           "holdout_matches":500,"covered_matches":470,"validation_id":"test"}
        r=evaluate_double_chance({"1":.50,"X":.30,"2":.20},v)
        conditional=r["conditional_probabilities_after_exclusion"]
        self.assertAlmostEqual(conditional["X"],.60)
        self.assertAlmostEqual(conditional["2"],.40)
        self.assertAlmostEqual(sum(conditional.values()),1.0)

    def test_weak_holdout_is_blocked(self):
        v={"method":"CHRONOLOGICAL_ROLLING_ORIGIN_TOP_TWO","no_leakage":True,
           "holdout_matches":200,"covered_matches":170,"validation_id":"test"}
        r=evaluate_double_chance({"1":.52,"X":.36,"2":.12},v)
        self.assertEqual(r["status"],"BLOCKED")

if __name__ == "__main__":
    unittest.main()
