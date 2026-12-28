import json
import unittest
from datetime import datetime, timezone
import httpx

from contract58321_independent_history import acquire_independent_recent_windows


class IndependentHistoryTests(unittest.TestCase):
    def _client(self, calls):
        def handler(request):
            params = dict(request.url.params)
            calls.append(params)
            team_id = int(params["team"])
            last = int(params["last"])
            venue = "home" if len(calls) == 3 else "away" if len(calls) == 4 else None
            rows = []
            for i in range(8):
                is_home = (i % 2 == 0)
                if venue == "home" and not is_home:
                    continue
                if venue == "away" and is_home:
                    continue
                opponent_id = 900 + i
                home_id, away_id = (team_id, opponent_id) if is_home else (opponent_id, team_id)
                home_name, away_name = (f"Team {team_id}", f"Opponent {i}") if is_home else (f"Opponent {i}", f"Team {team_id}")
                rows.append({
                    "fixture": {"id": team_id * 1000 + i, "date": f"2026-12-{20-i:02d}T12:00:00+00:00",
                                "status": {"short": "FT"}},
                    "teams": {"home": {"id": home_id, "name": home_name},
                              "away": {"id": away_id, "name": away_name}},
                    "goals": {"home": 2, "away": 1},
                })
            return httpx.Response(200, json={"response": rows[:last], "errors": []}, request=request)
        return httpx.Client(transport=httpx.MockTransport(handler))

    def test_four_separate_requests_and_venue_specific_windows(self):
        calls = []
        client = self._client(calls)
        try:
            result = acquire_independent_recent_windows(
                home_team_id=10, away_team_id=20,
                kickoff_utc="2027-01-05T20:00:00Z",
                api_key="test-key", client=client)
        finally:
            client.close()
        self.assertEqual(len(calls), 4)
        self.assertEqual(result["run1_run2l_independence"],
                         "FOUR_SEPARATE_PROVIDER_ACQUISITIONS_VERIFIED")
        self.assertEqual(result["windows"]["run1_home_all_venue"]["count"], 5)
        self.assertEqual(result["windows"]["run2l_home_home"]["count"], 4)
        self.assertTrue(all(x["venue"] == "home" for x in
                            result["windows"]["run2l_home_home"]["matches"]))
        self.assertTrue(all(x["venue"] == "away" for x in
                            result["windows"]["run2l_away_away"]["matches"]))
        self.assertEqual(result["consumer_status"]["four_engine_numeric_consumption"], "NOT_EXECUTED")
        self.assertEqual(len(result["source_ledger"]), 4)
        self.assertTrue(all(len(x["payload_sha256"]) == 64 for x in result["source_ledger"]))

    def test_empty_window_remains_unknown_not_zero_filled(self):
        def handler(request):
            return httpx.Response(200, json={"response": [], "errors": []}, request=request)
        client = httpx.Client(transport=httpx.MockTransport(handler))
        try:
            result = acquire_independent_recent_windows(
                home_team_id=1, away_team_id=2,
                kickoff_utc="2027-01-05T20:00:00Z", api_key="test-key", client=client)
        finally:
            client.close()
        self.assertEqual(result["status"], "PARTIAL_OR_UNKNOWN")
        for window in result["windows"].values():
            self.assertEqual(window["count"], 0)
            self.assertEqual(window["sample_quality"], "UNKNOWN")
            self.assertEqual(window["matches"], [])

    def test_rejects_non_regulation_and_after_t10_rows(self):
        def handler(request):
            team_id = int(request.url.params["team"])
            rows = [
                {"fixture":{"id":1,"date":"2027-01-05T19:55:00Z","status":{"short":"FT"}},
                 "teams":{"home":{"id":team_id,"name":"T"},"away":{"id":99,"name":"O"}},
                 "goals":{"home":1,"away":0}},
                {"fixture":{"id":2,"date":"2027-01-04T19:55:00Z","status":{"short":"AET"}},
                 "teams":{"home":{"id":team_id,"name":"T"},"away":{"id":98,"name":"O"}},
                 "goals":{"home":2,"away":1}},
                {"fixture":{"id":3,"date":"2027-01-03T19:55:00Z","status":{"short":"FT"}},
                 "teams":{"home":{"id":team_id,"name":"T"},"away":{"id":97,"name":"O"}},
                 "goals":{"home":None,"away":None}},
            ]
            return httpx.Response(200, json={"response":rows,"errors":[]}, request=request)
        client = httpx.Client(transport=httpx.MockTransport(handler))
        try:
            result = acquire_independent_recent_windows(
                home_team_id=1, away_team_id=2,
                kickoff_utc="2027-01-05T20:00:00Z", api_key="test-key", client=client)
        finally:
            client.close()
        self.assertTrue(all(w["count"] == 0 for w in result["windows"].values()))

    def test_missing_credential_returns_unknown(self):
        result = acquire_independent_recent_windows(
            home_team_id=1, away_team_id=2,
            kickoff_utc="2027-01-05T20:00:00Z", api_key="")
        self.assertEqual(result["status"], "UNKNOWN_PROVIDER_CREDENTIAL_MISSING")
        self.assertEqual(result["windows"], {})


if __name__ == "__main__":
    unittest.main()
