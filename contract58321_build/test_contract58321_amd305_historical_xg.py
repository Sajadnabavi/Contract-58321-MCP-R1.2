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
        for i in range(1, 13):
            matches.append({
                "match_id": i, "match_date": f"2025-0{(i%9)+1}-01",
                "home_team":{"home_team_name":"Home FC"},
                "away_team":{"away_team_name":"Away FC"},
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
                payload = [
                    {"type":{"name":"Shot"},"team":{"name":"Home FC"},"shot":{"statsbomb_xg":0.2}},
                    {"type":{"name":"Shot"},"team":{"name":"Away FC"},"shot":{"statsbomb_xg":0.1}},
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
        self.assertEqual(calls.count("/statsbomb/open-data/master/data/competitions.json"), 2)
        self.assertEqual(result["run1"]["windows"]["run1_home_all_venue"]["sample_count"], 5)
        self.assertEqual(result["run2l"]["windows"]["run2l_home_home"]["sample_count"], 5)
        self.assertTrue(all(x["xg_for"] == 0.2 for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["xg_for"] == 0.1 for x in result["run2l"]["windows"]["run2l_away_away"]["matches"]))
        self.assertTrue(all(x["xg_available_at_utc"] == "2024-12-01T00:00:00+00:00"
                            for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["available_at_utc"] is None
                            for x in result["run1"]["windows"]["run1_home_all_venue"]["matches"]))
        self.assertTrue(all(x["publication_status"] == "GITHUB_FIRST_COMMIT_TIMESTAMP_VERIFIED"
                            for x in result["run2l"]["windows"]["run2l_away_away"]["matches"]))

    def test_naive_kickoff_is_rejected(self):
        with self.assertRaises(HistoricalXGError):
            collect_historical_xg_windows(
                home_team_name="A", away_team_name="B",
                kickoff_utc="2026-01-01T12:00:00",
                competition_name="Test League", season_name="2025")


if __name__ == "__main__":
    unittest.main()
