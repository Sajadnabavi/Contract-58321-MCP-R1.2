import unittest
from contract58321_amd292_guards import (
    AMD292ValidationError, audit_two_runs, build_forecast_manifest,
    coverage_probabilities, draw_release_gate, opponent_adjusted_team_strength,
    validate_1x2,
)


class AMD292GuardTests(unittest.TestCase):
    def test_full_space_probabilities_and_coverages(self):
        p = {"1": 0.42, "X": 0.31, "2": 0.27}
        self.assertEqual(coverage_probabilities(p), {"1X": 0.73, "X2": 0.58, "12": 0.69})
        with self.assertRaises(AMD292ValidationError):
            validate_1x2({"1": 0.5, "X": 0.2, "2": 0.2})

    def test_run_disagreement_is_exposed_not_averaged(self):
        result = audit_two_runs({"1": .5, "X": .2, "2": .3}, {"1": .2, "X": .25, "2": .55})
        self.assertFalse(result["top_class_agreement"])
        self.assertFalse(result["probabilities_averaged"])
        self.assertEqual(result["disagreement"]["release_action"], "REQUIRE_EVIDENCE_RECONCILIATION")

    def test_draw_gate_blocks_without_chronological_calibration(self):
        p = {"1": .4, "X": .3, "2": .3}
        result = draw_release_gate(p, p, calibration=None)
        self.assertEqual(result["status"], "BLOCKED_NOT_CALIBRATED")
        self.assertFalse(result["double_chance_12_authorized"])

    def test_draw_gate_requires_minimum_holdout(self):
        p = {"1": .4, "X": .3, "2": .3}
        c = {"chronological_holdout_id": "season-holdout", "sample_size": 80,
             "draw_brier": .19, "draw_log_loss": .58, "calibration_slope": .9}
        self.assertFalse(draw_release_gate(p, p, calibration=c)["double_chance_12_authorized"])

    def test_opponent_adjusted_venue_strength_keeps_lineage(self):
        rows = [
            {"venue": "home", "goals_for": 2, "goals_against": 1,
             "opponent_defence_index": 1.2, "opponent_attack_index": 1.1,
             "source_id": "m1", "match_date": "2026-12-01"},
            {"venue": "home", "goals_for": 1, "goals_against": 0,
             "opponent_defence_index": 1.0, "opponent_attack_index": .9,
             "source_id": "m2", "match_date": "2026-11-20"},
        ]
        result = opponent_adjusted_team_strength(rows, venue="home",
                    league_attack_baseline=1.4, league_defence_baseline=1.2)
        self.assertEqual(result["sample_size"], 2)
        self.assertEqual(result["source_ids"], ["m1", "m2"])
        self.assertFalse(result["sample_target_met"])
        self.assertFalse(result["release_eligible"])

    def test_manifest_requires_disjoint_run_evidence_and_is_deterministic(self):
        p = {"1": .4, "X": .3, "2": .3}
        args = dict(fixture_id="fixture-1", kickoff_utc="2026-12-29T20:00:00Z",
                    cutoff_utc="2026-12-29T19:50:00Z", run1=p, run2l=p,
                    evidence_ids={"Run1": ["a", "b"], "Run2-L": ["b", "c"]},
                    feature_payload={}, model_version="amd292-test")
        with self.assertRaises(AMD292ValidationError):
            build_forecast_manifest(**args)
        args["evidence_ids"] = {"Run1": ["a", "b"], "Run2-L": ["c", "d"]}
        first, second = build_forecast_manifest(**args), build_forecast_manifest(**args)
        self.assertEqual(first["sha256"], second["sha256"])


if __name__ == "__main__":
    unittest.main()
