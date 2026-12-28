import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import contract58321_amd257_pipeline as pipeline


class AMD290PipelineIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.cutoff = datetime(2026, 12, 30, tzinfo=timezone.utc).timestamp()
        self.cached = {
            "provider": "OpenLigaDB",
            "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
            "retrieved_at_utc": "2026-12-27T10:00:00+00:00",
            "season": 2026,
            "matches": [],
        }

    def test_openligadb_independent_route_uses_live_capture(self):
        ledger = []
        fresh = dict(self.cached, retrieved_at_utc="2026-12-28T10:00:00+00:00")
        with patch.object(pipeline, "fetch_league_matches", return_value=fresh):
            out = pipeline._acquire_independent_openligadb_snapshot(
                run_id="RUN2L", team_id=7, league_shortcut="bl1", season=2026,
                cutoff_epoch=self.cutoff, fallback_snapshot=self.cached,
                route_ledger=ledger)
        self.assertEqual(out["retrieved_at_utc"], fresh["retrieved_at_utc"])
        self.assertEqual(ledger[0]["run_id"], "RUN2L")
        self.assertEqual(ledger[0]["status"], "SUCCEEDED")

    def test_openligadb_failure_uses_only_revalidated_cached_capture(self):
        ledger = []
        with patch.object(pipeline, "fetch_league_matches", side_effect=TimeoutError("offline")):
            out = pipeline._acquire_independent_openligadb_snapshot(
                run_id="RUN1", team_id=3, league_shortcut="bl1", season=2026,
                cutoff_epoch=self.cutoff, fallback_snapshot=self.cached,
                route_ledger=ledger)
        self.assertEqual(out["source_url"], self.cached["source_url"])
        self.assertEqual(ledger[0]["status"], "FAILED")
        self.assertEqual(ledger[1]["status"], "VERIFIED_CACHED_REUSE_NOT_INDEPENDENT_LIVE_CAPTURE")

    def test_post_cutoff_cached_snapshot_is_rejected(self):
        ledger = []
        late = dict(self.cached, retrieved_at_utc="2026-12-31T00:00:00+00:00")
        with patch.object(pipeline, "fetch_league_matches", side_effect=ConnectionError("offline")):
            out = pipeline._acquire_independent_openligadb_snapshot(
                run_id="RUN2L", team_id=4, league_shortcut="bl1", season=2026,
                cutoff_epoch=self.cutoff, fallback_snapshot=late,
                route_ledger=ledger)
        self.assertIsNone(out)
        self.assertEqual(ledger[0]["status"], "FAILED")
        self.assertEqual(ledger[-1]["status"], "UNRESOLVED_NO_ELIGIBLE_EVIDENCE")

    def test_football_data_retry_failure_is_scoped_to_one_run_and_team(self):
        ledger = []
        with patch.object(pipeline, "fetch_team_matches", side_effect=TimeoutError("offline")) as mocked:
            out = pipeline._fetch_football_data_independently(
                "RUN2L", 9, "2027-01-02T15:00:00+00:00", "token", ledger, attempts=3)
        self.assertIsNone(out)
        self.assertEqual(mocked.call_count, 3)
        self.assertEqual(len(ledger), 3)
        self.assertTrue(all(x["run_id"] == "RUN2L" for x in ledger))
        self.assertTrue(all(x["status"] == "FAILED" for x in ledger))


    def test_one_run_route_exhaustion_returns_none_without_throwing_global_stop(self):
        ledger = []
        with patch.object(pipeline, "fetch_league_matches", side_effect=TimeoutError("offline")):
            out = pipeline._acquire_independent_openligadb_snapshot(
                run_id="RUN1", team_id=5, league_shortcut="bl1", season=2026,
                cutoff_epoch=self.cutoff, fallback_snapshot=None,
                route_ledger=ledger)
        self.assertIsNone(out)
        self.assertEqual(ledger[-1]["status"], "UNRESOLVED_NO_ELIGIBLE_EVIDENCE")
        # Caller can still proceed to invoke the other three independent routes.

    def test_unresolved_artifact_never_releases_forecast(self):
        out = pipeline._unresolved_acquisition_result(
            home_team_id=1, away_team_id=2, kickoff_utc="2027-01-02T15:00:00+00:00",
            provider="openligadb", reason="all routes unavailable")
        self.assertEqual(out["status"], "PARTIAL_EVIDENCE_UNRESOLVED")
        self.assertEqual(out["forecast_classes"]["authorization"], "BLOCKED_NO_VERIFIED_EVIDENCE")
        self.assertEqual(out["native_execution"]["status"], "NOT_EXECUTED_MISSING_VERIFIED_INPUTS")


if __name__ == "__main__":
    unittest.main()
