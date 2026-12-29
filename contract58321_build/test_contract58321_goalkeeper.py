import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from contract58321_native import RunConfig, score_distribution
from contract58321_stateful import MatchConfig, run_stateful_mc
from contract58321_goalkeeper import (
    GoalkeeperProfile, GoalkeeperRun, GoalkeeperEvidenceError,
    apply_goalkeeper_to_goal_rates, apply_goalkeeper_to_event_model, apply_goalkeeper_to_stateful,
    validate_independent_runs, goalkeeper_audit,
)

KO = "2026-12-30T20:00:00Z"
CUTOFF = "2026-12-30T19:50:00Z"

def profile(team, run, keeper, effect):
    return GoalkeeperProfile(
        team=team, keeper_id=keeper, opponent_goal_log_rate_effect=effect,
        metrics={"shots_faced": 24, "goals_conceded": 5, "psxg_faced": 6.2,
                 "goals_prevented": 1.2, "save_rate": .79, "one_v_one_save_rate": .5},
        evidence_record_ids=(f"{run}-{team}-match-1", f"{run}-{team}-match-2"),
        source_id=f"source-{run}-{team}", source_url="https://www.uefa.com/",
        acquisition_id=f"acq-{run}", method="source-backed goalkeeper event aggregation",
        retrieved_at=CUTOFF, published_asof=CUTOFF, uncertainty=.08, status="ESTIMATED",
        effects={
            "shot_stopping_logit_effect": -.25 if team == "HOME" else .08,
            "penalty_save_logit_effect": .35 if team == "HOME" else -.10,
            "error_to_shot_per90": .04, "error_to_goal_per90": .006,
            "goalkeeper_penalties_conceded_per90": .004,
            "cross_claim_access_log_effect": -.06 if team == "HOME" else -.01,
            "sweeping_access_log_effect": -.04,
            "organization_access_log_effect": -.03,
            "rebound_concession_per_chance": .08 if team == "HOME" else .14,
        },
        opponent_exploitation={
            "shots_on_target_per90": 5.2,
            "long_range_shots_per90": 1.8,
            "crosses_per90": 18.0,
            "set_piece_xg_per90": .24,
            "aerial_threat_index": .75,
            "rebound_pressure_per90": 2.1,
            "one_v_one_access_per90": .8,
            "penalty_conversion_rate": .78,
        })

def pair():
    return (GoalkeeperRun("RUN1", KO, "acq-RUN1", profile("HOME","RUN1","keeper-h1",-.12),
                          profile("AWAY","RUN1","keeper-a1",.06)),
            GoalkeeperRun("RUN2L", KO, "acq-RUN2L", profile("HOME","RUN2L","keeper-h2",-.08),
                          profile("AWAY","RUN2L","keeper-a2",.03)))

class GoalkeeperTests(unittest.TestCase):
    def test_independent_run_acquisitions_and_records(self):
        qc=validate_independent_runs(*pair())
        self.assertEqual(qc["status"],"INDEPENDENT_GOALKEEPER_RUNS_VERIFIED")
        self.assertNotEqual(qc["run1_fingerprint"],qc["run2l_fingerprint"])

    def test_keeper_effect_changes_native_lambdas_and_1x2(self):
        r1,r2=pair()
        base=RunConfig(1.35,1.15,max_goals=3)
        adjusted=apply_goalkeeper_to_goal_rates(base,r1)
        self.assertNotEqual(base.home_lambda,adjusted.home_lambda)
        self.assertNotEqual(base.away_lambda,adjusted.away_lambda)
        before=score_distribution(base.home_lambda,base.away_lambda)
        after=score_distribution(adjusted.home_lambda,adjusted.away_lambda)
        self.assertGreater(sum(abs(before.vector()[k]-after.vector()[k]) for k in ("1","X","2")),1e-8)

    def test_event_adapter_preserves_distinct_keeper_mechanisms(self):
        from test_contract58321_verified_execution import VerifiedExecutionTests
        r1, _ = pair()
        model = VerifiedExecutionTests().inputs()["event_run1"]
        adjusted = apply_goalkeeper_to_event_model(model, r1)
        home_keeper = adjusted.goalkeeper_event_effects["HOME"]
        away_keeper = adjusted.goalkeeper_event_effects["AWAY"]
        self.assertLess(home_keeper["shot_stopping_logit_effect"], 0)
        self.assertGreater(home_keeper["penalty_save_logit_effect"], 0)
        self.assertGreater(home_keeper["error_to_goal_per90"], 0)
        self.assertIn("organization_access_log_effect", home_keeper)
        self.assertIn("rebound_concession_per_chance", home_keeper)
        self.assertNotEqual(home_keeper, away_keeper)
        matchup = adjusted.goalkeeper_matchup_effects["HOME"]
        self.assertIn("shot_logit", matchup)
        self.assertIn("cross_access_log", matchup)
        self.assertIn("aerial_access_log", matchup)
        self.assertIn("one_v_one_logit", matchup)
        self.assertGreater(matchup["shot_logit"], -0.25)

    def test_keeper_effect_reaches_stateful_monte_carlo(self):
        r1,_=pair()
        cfg=MatchConfig(1.35,1.15,seed=8,simulations=12000)
        adjusted=apply_goalkeeper_to_stateful(cfg,r1)
        self.assertEqual(len(adjusted.effects),2)
        out=run_stateful_mc(adjusted)
        self.assertEqual(len(out["consumed_effects"]),2)
        self.assertTrue(all(x["key"].startswith("goalkeeper:") for x in out["consumed_effects"]))

    def test_unknown_not_coerced_to_zero(self):
        run=GoalkeeperRun("RUN1",KO,"acq-RUN1",None,None)
        run.validate()
        with self.assertRaises(GoalkeeperEvidenceError):
            profile("HOME","RUN1","k",0).__class__(
                team="HOME", keeper_id="k", opponent_goal_log_rate_effect=0,
                metrics={}, evidence_record_ids=("r",), source_id="s", source_url="https://example.org",
                acquisition_id="acq-RUN1", method="unknown", retrieved_at=CUTOFF,
                published_asof=CUTOFF, uncertainty=0, status="UNKNOWN").validate(KO)

    def test_run_overlap_rejected(self):
        a,b=pair()
        bad=replace(b, home=replace(b.home,evidence_record_ids=a.home.evidence_record_ids))
        with self.assertRaisesRegex(GoalkeeperEvidenceError,"overlap"):
            validate_independent_runs(a,bad)

    def test_post_t10_evidence_rejected(self):
        a,b=pair()
        bad=replace(a.home,retrieved_at="2026-12-30T19:51:00Z")
        with self.assertRaisesRegex(GoalkeeperEvidenceError,"T-minus"):
            replace(a,home=bad).validate()

    def test_missing_keeper_is_explicit_unknown(self):
        a=GoalkeeperRun("RUN1",KO,"acq-RUN1",None,None)
        b=GoalkeeperRun("RUN2L",KO,"acq-RUN2L",None,None)
        out=goalkeeper_audit(a,b)
        self.assertEqual(out["run1"]["status"],"UNKNOWN_NO_VERIFIED_GOALKEEPER_DATA")
        self.assertIsNone(a.home)

if __name__ == "__main__":
    unittest.main()
