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
        self.assertEqual(result["consumer_status"]["four_engine_numeric_consumption"], "NOT_EXECUTED")
        self.assertNotIn("fake-test-key", str(result))
        self.assertNotIn("fake-pitch-key", str(result))

    def test_rejects_same_home_and_away_team(self):
        with self.assertRaises(ValueError):
            acquire_multi_provider_match_evidence(
                api_football_fixture_id=123, home_team_id=1, away_team_id=1, season=2026)

    def test_rejects_nonpositive_ids(self):
        with self.assertRaises(ValueError):
            acquire_multi_provider_match_evidence(
                api_football_fixture_id=0, home_team_id=1, away_team_id=2, season=2026)


if __name__ == "__main__":
    unittest.main()
