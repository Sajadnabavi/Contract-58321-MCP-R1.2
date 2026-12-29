import unittest
from datetime import datetime, timezone
import httpx

from contract58321_amd305_historical_xg import (
    HistoricalXGError, _shot_summary, collect_historical_xg_windows
)


class ShotSummaryTests(unittest.TestCase):
    def test_sums_team_shot_xg_and_keeps_counts(self):
        events = [
            {"type":{"name":"Shot"},"team":{"name":"Home FC"},"shot":{"statsbomb_xg":0.2}},
            {"type":{"name":"Shot"},"team":{"name":"Away FC"},"shot":{"statsbomb_xg":0.1}},
            {"type":{"name":"Pass"},"team":{"name":"Home FC"},"pass":{}},
        ]
        result = _shot_summary(events, "Home FC", "Away FC")
        self.assertEqual(result["xg_for"], 0.2)
        self.assertEqual(result["xg_against"], 0.1)
        self.assertEqual(result["shots_for"], 1)
        self.assertEqual(result["status"], "VERIFIED_SHOT_XG")

    def test_missing_shot_xg_is_not_zero_filled(self):
        events = [{"type":{"name":"Shot"},"team":{"name":"Home FC"},"shot":{}}]
        result = _shot_summary(events, "Home FC", "Away FC")
        self.assertIsNone(result["xg_for"])
        self.assertEqual(result["status"], "PARTIAL_SHOT_XG_COVERAGE")

    def test_invalid_xg_is_rejected_as_unknown(self):
        events = [{"type":{"name":"Shot"},"team":{"name":"Home FC"},"shot":{"statsbomb_xg":1.5}}]
        result = _shot_summary(events, "Home FC", "Away FC")
        self.assertIsNone(result["xg_for"])


class HistoricalCollectorTests(unittest.TestCase):
    def test_run1_and_run2l_are_separately_reacquired_and_venue_filtered(self):
        calls = []
        catalogue = [
            {"competition_id": 11, "season_id": 22,
             "competition_name": "Test League", "season_name": "2025"},
        ]
        matches = []
        event_teams = {}
        for i in range(1, 11):
            if i <= 5:
                home_name, away_name = "Home FC", f"Opponent {i}"
            else:
                home_name, away_name = f"Opponent {i}", "Away FC"
            event_teams[i] = (home_name, away_name)
            matches.append({
                "match_id": i, "match_date": f"2025-{(i-1)//5+1:02d}-{i:02d}",
                "home_team":{"home_team_name":home_name},
                "away_team":{"away_team_name":away_name},
                "home_score":1, "away_score":0,
            })
        def handler(request):
            calls.append(request.url.path)
            if request.url.host == "api.github.com":
                payload = [{"commit":{"committer":{"date":"2024-12-01T00:00:00Z"}}}]
            elif request.url.path.endswith("competitions.json"):
                payload = catalogue
            elif request.url.path.endswith("matches/11/22.json"):
                payload = matches
            elif "/events/" in request.url.path:
                match_id = int(request.url.path.rsplit("/", 1)[-1].removesuffix(".json"))
                home_name, away_name = event_teams[match_id]
                payload = [
                    {"type":{"name":"Shot"},"team":{"name":home_name},"shot":{"statsbomb_xg":0.2}},
                    {"type":{"name":"Shot"},"team":{"name":away_name},"shot":{"statsbomb_xg":0.1}},
                ]
            else:
                return httpx.Response(404, json={"error":"not found"})
            import json
            return httpx.Response(200, content=json.dumps(payload).encode(),
                                  headers={"content-type":"application/json"})
        original = httpx.Client
        class MockClient:
            def __init__(self, *args, **kwargs):
                self.client = original(transport=httpx.MockTransport(handler))
            def __enter__(self): return self.client
            def __exit__(self, *args): self.client.close()
        import contract58321_amd305_historical_xg as mod
        old = mod.httpx.Client
        mod.httpx.Client = MockClient
        try:
            result = collect_historical_xg_windows(
                home_team_name="Home FC", away_team_name="Away FC",
                kickoff_utc="2026-01-01T12:00:00Z",
                competition_name="Test League", season_name="2025",
                max_matches=5, timeout_seconds=5)
        finally:
            mod.httpx.Client = old
        self.assertTrue(result["independence_audit"]["separate_catalogue_fetches"])
        self.assertEqual(calls.count("/hudl/open-data/master/data/competitions.json"), 2)
        self.assertEqual(result["run1"]["windows"]["run1_home_all_venue"]["sample_count"], 5)
        self.assertEqual(result["run1"]["windows"]["run1_away_all_venue"]["sample_count"], 5)
        self.assertEqual(result["run2l"]["windows"]["run2l_home_home"]["sample_count"], 5)
        self.assertEqual(result["run2l"]["windows"]["run2l_away_away"]["sample_count"], 5)
        self.assertTrue(all(x["opponent_name"] != "Away FC"
                            for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["opponent_name"] != "Home FC"
                            for x in result["run1"]["windows"]["run1_away_all_venue"]["matches"]))
        self.assertTrue(all(x["xg_for"] == 0.2 for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["xg_for"] == 0.1 for x in result["run2l"]["windows"]["run2l_away_away"]["matches"]))
        self.assertTrue(all(x["xg_available_at_utc"] is None
                            for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["event_commit_metadata_timestamp_utc"] == "2024-12-01T00:00:00+00:00"
                            for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["available_at_utc"] is None
                            for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["result_available_at_utc"] is None
                            for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["publication_status"] == "UNKNOWN_GITHUB_COMMIT_METADATA_IS_NOT_SERVER_PUBLICATION_TIME"
                            for x in result["run2l"]["windows"]["run2l_away_away"]["matches"]))

    def test_naive_kickoff_is_rejected(self):
        with self.assertRaises(HistoricalXGError):
            collect_historical_xg_windows(
                home_team_name="A", away_team_name="B",
                kickoff_utc="2026-01-01T12:00:00",
                competition_name="Test League", season_name="2025")


if __name__ == "__main__":
    unittest.main()
