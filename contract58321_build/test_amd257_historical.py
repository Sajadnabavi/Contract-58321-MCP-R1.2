import unittest
from contract58321_amd257_historical import analyze_historical_matches, HistoricalEvidenceError

class AMD257Tests(unittest.TestCase):
    def setUp(self):
        self.cutoff = "2026-12-01T00:00:00Z"
        self.ledger = [{"source_id":"src1","url":"https://data.example/matches"}]
        self.matches = []
        for i in range(5):
            self.matches.append({
                "match_id":f"m{i}", "kickoff_utc":f"2026-11-{20-i:02d}T12:00:00Z",
                "team_id":"T1", "opponent_id":f"O{i}", "venue":"HOME",
                "source_id":"src1", "source_url":"https://data.example/matches",
                "retrieved_at_utc":"2026-11-25T00:00:00Z",
                "published_at_utc":"2026-11-25T00:00:00Z",
                "goals_for":2, "goals_against":1, "opponent_strength":0.6,
                "shots":10, "shots_on_target":4, "xg_for":1.4,
                "players":[{"player_id":"p1","minutes":90,"goals":1}],
                "events":[{"type":"GOAL_FOR","minute":10},{"type":"GOAL_AGAINST","minute":20},
                          {"type":"GOAL_FOR","minute":70}]
            })

    def run_analysis(self, matches=None, **kw):
        args={"team_id":"T1","venue":"HOME","cutoff_utc":self.cutoff,
              "source_ledger":self.ledger,"matches":self.matches if matches is None else matches}
        args.update(kw)
        return analyze_historical_matches(**args)

    def test_derives_per90_and_player_exposure(self):
        out=self.run_analysis()
        self.assertEqual(out["status"],"EXECUTED")
        self.assertEqual(out["matches_used"],5)
        self.assertEqual(out["features"]["goals_for_per90"]["value"],2.0)
        self.assertEqual(out["players"]["p1"]["minutes"],450.0)

    def test_missing_fields_remain_unknown(self):
        rows=[dict(x, shots=None, shots_on_target=None) for x in self.matches]
        out=self.run_analysis(rows)
        self.assertEqual(out["features"]["shots_per90"]["status"],"UNKNOWN")
        self.assertIsNone(out["features"]["shots_per90"]["value"])

    def test_post_cutoff_match_rejected(self):
        rows=[dict(x) for x in self.matches]
        rows[0]["kickoff_utc"]="2026-12-02T00:00:00Z"
        with self.assertRaises(HistoricalEvidenceError):
            self.run_analysis(rows)

    def test_unbound_source_rejected(self):
        rows=[dict(x) for x in self.matches]
        rows[0]["source_url"]="https://evil.example/data"
        with self.assertRaises(HistoricalEvidenceError):
            self.run_analysis(rows)

    def test_duplicate_match_rejected(self):
        with self.assertRaises(HistoricalEvidenceError):
            self.run_analysis(self.matches+[dict(self.matches[0])])

    def test_insufficient_sample_is_partial(self):
        out=self.run_analysis(self.matches[:2])
        self.assertEqual(out["status"],"PARTIAL")
        self.assertEqual(out["matches_used"],2)

if __name__ == "__main__":
    unittest.main()
