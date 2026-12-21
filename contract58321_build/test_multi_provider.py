import os
import unittest
from unittest.mock import patch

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
