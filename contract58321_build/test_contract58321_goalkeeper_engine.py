import unittest
from test_contract58321_verified_execution import VerifiedExecutionTests
from test_contract58321_goalkeeper import pair
from contract58321_engine import _execute_integrated_engines_unchecked

class GoalkeeperEngineIntegrationTests(unittest.TestCase):
    def test_goalkeeper_effects_are_consumed_by_native_pathway_and_stateful(self):
        fixture = VerifiedExecutionTests()
        run1, run2l = pair()
        out = _execute_integrated_engines_unchecked(
            **fixture.inputs(), goalkeeper_run1=run1, goalkeeper_run2l=run2l)
        self.assertEqual(out["goalkeeper_layer"]["status"], "INDEPENDENT_GOALKEEPER_RUNS_VERIFIED")
        self.assertEqual(out["goalkeeper_layer"]["numeric_consumers"],
            ["native_score_core", "scoring_conceding_pathways",
             "event_player_coach_bench_runtime", "stateful_tactical_mc"])
        self.assertEqual(out["engines"]["native_score_core"]["run1"]["manifest"]["config"]["home_lambda"],
            fixture.inputs()["native_run1"].home_lambda * __import__("math").exp(.06))
        consumed = out["engines"]["stateful_tactical_mc"]["run1"]["consumed_effects"]
        self.assertEqual(sum(x["key"].startswith("goalkeeper:") for x in consumed), 2)
        self.assertIn("run1", out["engines"]["scoring_conceding_pathways"])
        event_effects = out["engines"]["event_player_coach_bench_runtime"]["run1"]["input_profile"]["goalkeeper_log_rate_effects"]
        self.assertAlmostEqual(event_effects["AWAY"], -.12)
        self.assertAlmostEqual(event_effects["HOME"], .06)
        detailed = out["engines"]["event_player_coach_bench_runtime"]["run1"]["input_profile"]["goalkeeper_event_effects"]
        self.assertLess(detailed["HOME"]["shot_stopping_logit_effect"], 0)
        self.assertGreater(detailed["HOME"]["penalty_save_logit_effect"], 0)
        self.assertGreater(detailed["HOME"]["error_to_goal_per90"], 0)

    def test_one_run_only_is_rejected(self):
        fixture = VerifiedExecutionTests()
        run1, _ = pair()
        with self.assertRaisesRegex(ValueError, "both independent"):
            _execute_integrated_engines_unchecked(**fixture.inputs(), goalkeeper_run1=run1)

if __name__ == "__main__":
    unittest.main()
