import unittest
from contract58321_amd257_pipeline import run_pipeline


class AMD257PartialCaptureTests(unittest.TestCase):
    def _snapshot(self, retrieved_at):
        rows = []
        for i in range(6):
            rows.append({
                "match_id": i + 1,
                "kickoff": f"2026-12-{10-i:02d}T12:00:00Z",
                "home_team": {"id": 1, "name": "Home"},
                "away_team": {"id": 2, "name": "Away"},
                "finished": True,
                "full_time_score": {"home": 2 if i % 2 == 0 else 1, "away": 1},
            })
        return {
            "provider": "OpenLigaDB",
            "source_url": "https://api.openligadb.de/getmatchdata/test/2026",
            "retrieved_at_utc": retrieved_at,
            "license": "ODbL",
            "season": 2026,
            "league_shortcut": "test",
            "matches": rows,
        }

    def test_shared_snapshot_cannot_qualify_as_independent_run_acquisition(self):
        result = run_pipeline(
            1, 2, "2026-12-22T20:00:00Z",
            mc_samples=1000, provider="openligadb", league_shortcut="test",
            season=2026, snapshot_override=self._snapshot("2026-12-22T19:00:00+00:00"),
        )
        self.assertEqual(result["status"], "PARTIAL_EVIDENCE_UNRESOLVED")
        self.assertEqual(
            result["amd370_independence_audit"]["status"],
            "BLOCKED_INDEPENDENCE_NOT_PROVEN",
        )
        self.assertEqual(result["native_execution"]["status"], "NOT_EXECUTED_MISSING_VERIFIED_INPUTS")

    def test_strict_mode_still_rejects_non_t10_snapshot(self):
        with self.assertRaises(Exception):
            run_pipeline(
                1, 2, "2026-12-22T20:00:00Z",
                mc_samples=1000, provider="openligadb", league_shortcut="test",
                season=2026, snapshot_override=self._snapshot("2026-12-22T19:00:00+00:00"),
                allow_partial_non_t10=False,
            )

    def test_partial_mode_rejects_post_kickoff_capture(self):
        with self.assertRaises(Exception):
            run_pipeline(
                1, 2, "2026-12-22T20:00:00Z",
                mc_samples=1000, provider="openligadb", league_shortcut="test",
                season=2026, snapshot_override=self._snapshot("2026-12-22T20:00:01+00:00"),
                allow_partial_non_t10=True,
            )


if __name__ == "__main__":
    unittest.main()
