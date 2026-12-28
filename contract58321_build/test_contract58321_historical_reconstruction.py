import unittest
from contract58321_historical_reconstruction import reconstruct_from_historical_snapshots
from contract58321_amd257_pipeline import _rate


def match(mid, date, home_id, away_id, hg, ag):
    return {
        "match_id": mid, "kickoff": date, "finished": True,
        "full_time_score": {"home": hg, "away": ag},
        "home_team": {"id": home_id, "name": f"Team {home_id}"},
        "away_team": {"id": away_id, "name": f"Team {away_id}"},
        "goals": [], "league_shortcut": "TST",
    }


class HistoricalReconstructionTests(unittest.TestCase):
    def test_last_resort_rebuilds_independent_all_venue_and_venue_windows(self):
        rows = []
        for i in range(1, 8):
            day = f"2026-0{(i % 9) + 1}-01T12:00:00Z"
            rows.append(match(f"h{i}", day, 1, 3, i % 3, 1))
            rows.append(match(f"a{i}", day, 4, 2, 0, i % 3))
        snapshots = [{
            "season": 2026, "source_url": f"https://source.test/{i}",
            "retrieved_at_utc": "2026-12-01T00:00:00Z",
            "matches": rows[i:i+4],
        } for i in range(0, len(rows), 4)]
        out = reconstruct_from_historical_snapshots(
            snapshots, home_team_id=1, away_team_id=2,
            kickoff_utc="2027-01-01T00:00:00Z",
        )
        self.assertEqual(out["status"], "EXECUTED_HISTORICAL_RECONSTRUCTION")
        self.assertGreaterEqual(len(out["run1"]["home"]), 5)
        self.assertGreaterEqual(len(out["run1"]["away"]), 5)
        self.assertEqual(len(out["run2l"]["home_home"]), 5)
        self.assertEqual(len(out["run2l"]["away_away"]), 5)
        self.assertTrue(all(x["evidence_class"] == "VERIFIED_DERIVED_FROM_REAL_MATCH"
                            for x in out["run2l"]["home_home"]))
        self.assertTrue(out["consumed_match_ids"])

    def test_low_sample_is_consumable_and_explicitly_flagged(self):
        rate = _rate([2, 1])
        self.assertEqual(rate["sample_size"], 2)
        self.assertFalse(rate["sample_target_met"])
        self.assertIsNotNone(rate["low_sample_warning"])
        self.assertGreater(rate["posterior_variance"], 0)

    def test_empty_goal_sample_remains_unknown_not_zero(self):
        with self.assertRaises(ValueError):
            _rate([])

    def test_empty_history_does_not_fabricate_rows(self):
        out = reconstruct_from_historical_snapshots(
            [], home_team_id=1, away_team_id=2,
            kickoff_utc="2027-01-01T00:00:00Z",
        )
        self.assertEqual(out["status"], "NO_HISTORICAL_RECORDS")
        self.assertEqual(out["run1"]["home"], [])
        self.assertEqual(out["consumed_match_ids"], [])


if __name__ == "__main__":
    unittest.main()
