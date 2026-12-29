import os
import unittest
from unittest.mock import patch
import httpx

from contract58321_multi_provider import acquire_multi_provider_match_evidence


class MultiProviderTests(unittest.TestCase):
    def test_missing_keys_are_explicit_and_no_fake_data(self):
        with patch.dict(os.environ, {}, clear=True):
            result = acquire_multi_provider_match_evidence(
                api_football_fixture_id=123, home_team_id=1, away_team_id=2,
                season=2026, pitchapi_match_id="m_abcdef")
        self.assertEqual(result["status"], "NOT_CONNECTED_NO_PROVIDER_CREDENTIALS")
        self.assertEqual(result["field_coverage"]["shots_and_xg"], "UNKNOWN")
        self.assertEqual(result["consumer_status"]["four_engine_numeric_consumption"], "NOT_EXECUTED")
        self.assertEqual(result["source_ledger"], [])

    def test_api_football_and_pitchapi_capture_source_ledger(self):
        class FakeClient:
            def __init__(self, *args, **kwargs): self.calls = []
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url, headers=None, params=None):
                self.calls.append((url, headers, params))
                request = httpx.Request("GET", url)
                return httpx.Response(200, json={"response": []}, request=request)
        fake = FakeClient()
        with patch.dict(os.environ, {"API_FOOTBALL_KEY":"fake-test-key","PITCHAPI_API_KEY":"fake-pitch-key"}, clear=True):
            with patch("contract58321_multi_provider.httpx.Client", return_value=fake):
                result = acquire_multi_provider_match_evidence(
                    api_football_fixture_id=123, home_team_id=1, away_team_id=2,
                    season=2026, pitchapi_match_id="m_abcdef")
        self.assertEqual(result["status"], "EXECUTED_PARTIAL")
        self.assertEqual(len(result["providers"]["api_football"]["source_ledger"]), 9)
        self.assertEqual(len(result["providers"]["pitchapi"]["source_ledger"]), 6)
        self.assertEqual(len(result["source_ledger"]), 15)
        self.assertTrue(all(x["evidence_class"] == "REAL_PROVIDER_RESPONSE" for x in result["source_ledger"]))
        self.assertTrue(all(len(x.get("payload_sha256", "")) == 64 for x in result["source_ledger"]))
        self.assertEqual(result["consumer_status"]["four_engine_numeric_consumption"], "NOT_EXECUTED")
        self.assertNotIn("fake-test-key", str(result))
        self.assertNotIn("fake-pitch-key", str(result))

    def test_api_error_envelope_is_not_mislabeled_as_retrieved(self):
        class ErrorClient:
            def __init__(self, *args, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url, headers=None, params=None):
                request = httpx.Request("GET", url)
                if url.endswith("/fixtures"):
                    return httpx.Response(200, json={"errors": {"token": "invalid"}}, request=request)
                return httpx.Response(200, json={"response": []}, request=request)
        with patch.dict(os.environ, {"API_FOOTBALL_KEY":"fake-test-key"}, clear=True):
            with patch("contract58321_multi_provider.httpx.Client", return_value=ErrorClient()):
                result = acquire_multi_provider_match_evidence(
                    api_football_fixture_id=123, home_team_id=1, away_team_id=2,
                    season=2026)
        api = result["providers"]["api_football"]
        self.assertEqual(api["field_status"]["fixture"], "UNAVAILABLE_OR_ERROR")
        self.assertEqual(api["data"]["fixture"]["reason"], "PROVIDER_RESPONSE_REPORTED_ERRORS")
        self.assertFalse(any(x["source_id"] == "api-football:fixture:123"
                             for x in api["source_ledger"]))

    def test_statsbomb_open_data_checks_competition_season_identity(self):
        class FakeClient:
            def __init__(self, *args, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url, headers=None, params=None):
                if "/matches/43/106.json" in url:
                    body = [{"match_id":123,"home_team":{"home_team_name":"Home"},"away_team":{"away_team_name":"Away"}}]
                elif "/events/123.json" in url:
                    body = [{"id":"event-1","type":{"name":"Shot"}}]
                elif "/lineups/123.json" in url:
                    body = [{"team_id":1,"lineup":[]} ]
                else:
                    body = [{"competition_id":43,"season_id":106}]
                request = httpx.Request("GET", url)
                return httpx.Response(200, json=body, request=request)
        with patch.dict(os.environ, {"API_FOOTBALL_KEY":"fake-test-key"}, clear=True):
            with patch("contract58321_multi_provider.httpx.Client", return_value=FakeClient()):
                result = acquire_multi_provider_match_evidence(
                    api_football_fixture_id=123, home_team_id=1, away_team_id=2,
                    season=2026, statsbomb_competition_id=43,
                    statsbomb_season_id=106, statsbomb_match_id=123)
        sb = result["providers"]["statsbomb_open_data"]
        self.assertEqual(sb["field_status"]["match_identity_check"], "VERIFIED_IN_SPECIFIED_COMPETITION_SEASON")
        self.assertEqual(sb["field_status"]["events"], "RETRIEVED")
        self.assertEqual(sb["temporal_scope"], "HISTORICAL_ONLY_SELECTED_COMPETITIONS_NOT_LIVE_OR_COMPLETE_LEAGUE_COVERAGE")
        self.assertIn("StatsBomb", result["statsbomb_attribution_required"])

    def test_rejects_same_home_and_away_team(self):
        with self.assertRaises(ValueError):
            acquire_multi_provider_match_evidence(
                api_football_fixture_id=123, home_team_id=1, away_team_id=1, season=2026)

    def test_rejects_nonpositive_ids(self):
        with self.assertRaises(ValueError):
            acquire_multi_provider_match_evidence(
                api_football_fixture_id=0, home_team_id=1, away_team_id=2, season=2026)



    def test_api_football_can_be_skipped_after_quota_exhaustion_while_other_sources_continue(self):
        class FakeClient:
            def __init__(self, *args, **kwargs): self.calls = []
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url, headers=None, params=None):
                self.calls.append(url)
                request = httpx.Request("GET", url)
                return httpx.Response(200, json={"response": []}, request=request)
        fake = FakeClient()
        with patch.dict(os.environ, {"API_FOOTBALL_KEY":"fake-api-key",
                                     "PITCHAPI_API_KEY":"fake-pitch-key"}, clear=True):
            with patch("contract58321_multi_provider.httpx.Client", return_value=fake):
                result = acquire_multi_provider_match_evidence(
                    api_football_fixture_id=123, home_team_id=1, away_team_id=2,
                    season=2026, pitchapi_match_id="m_abcdef",
                    api_football_enabled=False)
        self.assertEqual(result["providers"]["api_football"]["status"],
                         "SKIPPED_AFTER_API_FOOTBALL_RATE_LIMIT")
        self.assertEqual(len(result["providers"]["api_football"]["source_ledger"]), 0)
        self.assertEqual(len(result["providers"]["pitchapi"]["source_ledger"]), 6)
        self.assertFalse(any("api-sports.io" in url for url in fake.calls))



    def test_quota_exhaustion_keeps_non_api_football_provider_path_available(self):
        class FakeClient:
            def __init__(self, *args, **kwargs): self.calls = []
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url, headers=None, params=None):
                self.calls.append(url)
                request = httpx.Request("GET", url)
                return httpx.Response(200, json={"response": []}, request=request)
        fake = FakeClient()
        with patch.dict(os.environ, {"API_FOOTBALL_KEY":"fake-api-key",
                                     "PITCHAPI_API_KEY":"fake-pitch-key"}, clear=True):
            with patch("contract58321_multi_provider.httpx.Client", return_value=fake):
                result = acquire_multi_provider_match_evidence(
                    api_football_fixture_id=123, home_team_id=1, away_team_id=2,
                    season=2026, pitchapi_match_id="m_abcdef",
                    api_football_enabled=False)
        self.assertEqual(result["providers"]["api_football"]["status"],
                         "SKIPPED_AFTER_API_FOOTBALL_RATE_LIMIT")
        self.assertEqual(len(result["providers"]["api_football"]["source_ledger"]), 0)
        self.assertEqual(len(result["providers"]["pitchapi"]["source_ledger"]), 6)
        self.assertFalse(any("api-sports.io" in url for url in fake.calls))



class PitchAPIStandaloneTests(unittest.TestCase):
    def test_pitchapi_runs_without_api_football_and_keeps_missing_key_explicit(self):
        from contract58321_multi_provider import acquire_pitchapi_match_evidence
        with patch.dict(os.environ, {}, clear=True):
            result = acquire_pitchapi_match_evidence(match_id="pitch-match-1")
        self.assertEqual(result["status"], "NOT_CONNECTED_KEY_REQUIRED")
        self.assertEqual(result["provider"], "PitchAPI")
        self.assertEqual(result["source_ledger"], [])
        self.assertEqual(result["consumer_status"]["four_engine_numeric_consumption"], "NOT_EXECUTED")
        self.assertEqual(result["forecast_effect"], "NONE_DIAGNOSTIC_ONLY")

    def test_pitchapi_standalone_records_six_source_payloads_without_logging_key(self):
        from contract58321_multi_provider import acquire_pitchapi_match_evidence
        class FakeClient:
            def __init__(self, *args, **kwargs): self.calls = []
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url, headers=None, params=None):
                self.calls.append((url, headers))
                request = httpx.Request("GET", url)
                return httpx.Response(200, json={"data": []}, request=request)
        fake = FakeClient()
        with patch.dict(os.environ, {"PITCHAPI_API_KEY":"fake-pitch-key"}, clear=True):
            with patch("contract58321_multi_provider.httpx.Client", return_value=fake):
                result = acquire_pitchapi_match_evidence(match_id="pitch-match-1")
        self.assertEqual(result["status"], "RETRIEVED")
        self.assertEqual(len(result["source_ledger"]), 6)
        self.assertTrue(all(len(x["payload_sha256"]) == 64 for x in result["source_ledger"]))
        self.assertNotIn("fake-pitch-key", str(result))
        self.assertEqual(result["forecast_effect"], "NONE_DIAGNOSTIC_ONLY")


if __name__ == "__main__":
    unittest.main()
