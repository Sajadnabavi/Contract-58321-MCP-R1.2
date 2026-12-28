import unittest
from contract58321_amd292_guards import (
    AMD292ValidationError, audit_two_runs, build_forecast_manifest,
    coverage_probabilities, draw_release_gate, opponent_adjusted_team_strength,
    validate_1x2,
)


class AMD292GuardTests(unittest.TestCase):
    def test_full_space_probabilities_and_coverages(self):
        p = {"1": 0.42, "X": 0.31, "2": 0.27}
        coverage = coverage_probabilities(p)
        self.assertAlmostEqual(coverage["1X"], 0.73)
        self.assertAlmostEqual(coverage["X2"], 0.58)
        self.assertAlmostEqual(coverage["12"], 0.69)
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


    @staticmethod
    def _behavior(value, source):
        return {"value": value, "source_id": source,
                "observed_at": "2026-12-01T12:00:00Z", "pre_match": True}

    @staticmethod
    def _lead_behavior(value, source):
        return {"value": value, "source_id": source,
                "observed_at": "2026-12-01T12:00:00Z", "pre_match": True,
                "sample_size": 6, "state_context": "while_leading",
                "standard_error": 0.05}

    def _late_draw_run(self, draw_probability=0.42, intent=0.20):
        teams = {}
        for side in ("home", "away"):
            teams[side] = {
                "draw_acceptance": self._behavior(0.82, side + "-accept"),
                "late_win_intent": self._behavior(intent, side + "-intent"),
                "late_goal_creation_hazard": self._behavior(0.40, side + "-create"),
                "late_goal_concession_hazard": self._behavior(0.35, side + "-concede"),
                "lead_possession_retention": self._lead_behavior(0.80, side + "-possession"),
                "lead_territory_control": self._lead_behavior(0.75, side + "-territory"),
                "lead_tempo_control": self._lead_behavior(0.70, side + "-tempo"),
                "lead_opponent_chance_suppression": self._lead_behavior(0.85, side + "-suppression"),
            }
        return {"draw_probability": draw_probability, "teams": teams}

    def test_high_draw_and_mutual_late_acceptance_protects_draw(self):
        from contract58321_amd292_guards import late_draw_behavior_audit
        result = late_draw_behavior_audit(self._late_draw_run())
        self.assertEqual(result["status"], "DRAW_PROTECTED_AGAINST_UNSUPPORTED_TEAM_WIN")
        self.assertFalse(result["release_team_win_as_secondary"])
        self.assertEqual(result["selection_guard"], "PRESERVE_DRAW_AS_SECONDARY")

    def test_attacking_capacity_does_not_substitute_for_late_win_intent(self):
        from contract58321_amd292_guards import late_draw_behavior_audit
        run = self._late_draw_run(intent=0.10)
        # Even with strong generic attacking capacity elsewhere, this guard
        # only consumes the explicitly evidenced late-state variables.
        result = late_draw_behavior_audit(run)
        self.assertFalse(result["release_team_win_as_secondary"])
        self.assertFalse(result["attacking_strength_used_as_late_win_intent"])

    def test_missing_late_behavior_evidence_blocks_team_win_secondary(self):
        from contract58321_amd292_guards import late_draw_behavior_audit
        result = late_draw_behavior_audit({"draw_probability": 0.42, "teams": {}})
        self.assertEqual(result["status"], "BLOCKED_MISSING_LATE_DRAW_EVIDENCE")
        self.assertFalse(result["release_team_win_as_secondary"])

    def test_run1_and_run2l_late_draw_audited_independently(self):
        from contract58321_amd292_guards import audit_late_draw_behavior_two_runs
        run1 = self._late_draw_run()
        run2 = self._late_draw_run(intent=0.95)
        for side in ("home", "away"):
            run2["teams"][side]["late_goal_creation_hazard"]["value"] = 1.0
            run2["teams"][side]["late_goal_concession_hazard"]["value"] = 1.0
        result = audit_late_draw_behavior_two_runs(run1, run2)
        self.assertTrue(result["runs_independent"])
        self.assertFalse(result["probabilities_averaged"])
        self.assertEqual(result["Run1"]["status"], "DRAW_PROTECTED_AGAINST_UNSUPPORTED_TEAM_WIN")
        self.assertNotEqual(result["Run1"]["status"], result["Run2-L"]["status"])
        self.assertFalse(result["team_win_secondary_release_allowed"])


    def test_lead_control_metrics_are_consumed_and_lineaged(self):
        from contract58321_amd292_guards import late_draw_behavior_audit
        result = late_draw_behavior_audit(self._late_draw_run())
        self.assertAlmostEqual(result["home_lead_control_index"], 0.775)
        self.assertAlmostEqual(result["away_lead_control_index"], 0.775)
        self.assertEqual(result["evidence_lineage"]["home"]["lead_possession_retention"]["source_id"],
                         "home-possession")
        self.assertEqual(result["evidence_lineage"]["away"]["lead_territory_control"]["state_context"],
                         "while_leading")
        self.assertEqual(result["lead_control_index"]["weights"]["lead_tempo_control"], 0.25)
        self.assertAlmostEqual(result["lead_control_index"]["home"]["uncertainty_upper_bound"], 0.05)
        self.assertEqual(result["lead_control_index"]["status"], "CONSUMED_WITH_COMPLETE_LINEAGE")

    def test_missing_lead_control_metadata_blocks_release(self):
        from contract58321_amd292_guards import late_draw_behavior_audit
        run = self._late_draw_run()
        del run["teams"]["away"]["lead_tempo_control"]["sample_size"]
        result = late_draw_behavior_audit(run)
        self.assertFalse(result["release_team_win_as_secondary"])
        self.assertEqual(result["status"], "BLOCKED_MISSING_OR_INVALID_LATE_DRAW_EVIDENCE")

    def test_lead_control_requires_leading_state_context(self):
        from contract58321_amd292_guards import late_draw_behavior_audit
        run = self._late_draw_run()
        run["teams"]["home"]["lead_territory_control"]["state_context"] = "level"
        result = late_draw_behavior_audit(run)
        self.assertFalse(result["release_team_win_as_secondary"])
        self.assertEqual(result["status"], "BLOCKED_MISSING_OR_INVALID_LATE_DRAW_EVIDENCE")

    def test_missing_lead_control_blocks_release(self):
        from contract58321_amd292_guards import late_draw_behavior_audit
        run = self._late_draw_run()
        del run["teams"]["home"]["lead_possession_retention"]
        result = late_draw_behavior_audit(run)
        self.assertFalse(result["release_team_win_as_secondary"])
        self.assertEqual(result["status"], "BLOCKED_MISSING_OR_INVALID_LATE_DRAW_EVIDENCE")


if __name__ == "__main__":
    unittest.main()
