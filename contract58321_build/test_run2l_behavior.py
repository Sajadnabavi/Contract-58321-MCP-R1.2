import unittest
from contract58321_run2l_behavior import build_run2l_behavior_features


def make_rows(side, base):
    rows = []
    for i in range(5):
        home_side = side == "home"
        own_before = 0 if i % 2 == 0 else 1
        opp_before = 1 if i % 2 == 0 else 0
        events = [
            {"event_id": f"{base}-{i}-1", "minute": 10, "team_id": 1 if home_side else 2,
             "type": "shot", "score_home": own_before if home_side else opp_before,
             "score_away": opp_before if home_side else own_before, "xg": 0.12},
            {"event_id": f"{base}-{i}-2", "minute": 50, "team_id": 1 if home_side else 2,
             "type": "goal", "score_home": 1, "score_away": 1,
             "score_state_before": "trailing", "score_state_after": "level"},
            {"event_id": f"{base}-{i}-3", "minute": 80, "team_id": 1 if home_side else 2,
             "type": "substitution", "change_direction": "attacking",
             "score_home": 1, "score_away": 1},
            {"event_id": f"{base}-{i}-4", "minute": 88, "team_id": 1 if home_side else 2,
             "type": "big_chance", "score_home": 1, "score_away": 1},
        ]
        rows.append({"match_id": f"{base}-{i}", "match_utc": f"2026-12-{20-i:02d}T12:00:00Z",
                     "venue": side, "team_id": 1 if home_side else 2,
                     "opponent_team_id": 2 if home_side else 1, "source_id": f"src-{base}-{i}",
                     "evidence_record_id": f"ev-{base}-{i}",
                     "events_complete": True, "events": events})
    return rows


class Run2LBehaviorTests(unittest.TestCase):
    def test_builds_distinct_home_and_away_features_from_5_plus_5(self):
        out = build_run2l_behavior_features(make_rows("home", "H"), make_rows("away", "A"))
        self.assertEqual(out["status"], "VERIFIED_DERIVED")
        self.assertEqual(out["match_count"], {"home_team_home": 5, "away_team_away": 5})
        self.assertEqual(len(out["features"]), 22)
        self.assertTrue(all(x["sample_size"] == 5 for x in out["features"]))
        self.assertIn("equalizers_after_trailing_per_match", {x["name"] for x in out["features"]})
        self.assertIn("attacks_after_equalizer_per_match", {x["name"] for x in out["features"]})
        self.assertIn("defensive_actions_while_level_per_match", {x["name"] for x in out["features"]})
        self.assertEqual(len({x["feature_id"] for x in out["features"]}), len(out["features"]))

    def test_missing_event_timeline_does_not_become_zero(self):
        rows = make_rows("home", "H")
        rows[0]["events_complete"] = False
        out = build_run2l_behavior_features(rows, make_rows("away", "A"))
        self.assertEqual(out["status"], "PARTIAL_EVENT_COVERAGE")
        self.assertEqual(out["features"], [])

    def test_wrong_venue_is_rejected(self):
        rows = make_rows("home", "H")
        rows[0]["venue"] = "away"
        with self.assertRaises(ValueError):
            build_run2l_behavior_features(rows, make_rows("away", "A"))

    def test_possession_is_not_used_as_behavioral_evidence(self):
        rows = make_rows("home", "H")
        for row in rows:
            row["possession"] = 80
        out = build_run2l_behavior_features(rows, make_rows("away", "A"))
        self.assertEqual(out["status"], "VERIFIED_DERIVED")
        self.assertNotIn("possession", str(out["features"]))


if __name__ == "__main__":
    unittest.main()
