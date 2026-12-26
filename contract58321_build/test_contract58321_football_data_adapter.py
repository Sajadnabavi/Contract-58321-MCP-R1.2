import os, unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from contract58321_football_data_adapter import fetch_team_matches, ProviderError

class ProviderAdapterTests(unittest.TestCase):
    def test_missing_token_fails_closed(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(ProviderError): fetch_team_matches(57,'2027-01-01T20:00:00Z')
    def test_post_t10_acquisition_is_blocked(self):
        with patch.dict(os.environ,{'FOOTBALL_DATA_TOKEN':'fake'}):
            with self.assertRaises(ProviderError): fetch_team_matches(57,'2026-12-21T12:00:00Z')
    def test_completed_response_after_t10_is_rejected_even_if_request_started_before_cutoff(self):
        kickoff = "2027-01-01T20:10:00Z"
        cutoff = datetime(2027,1,1,20,0,tzinfo=timezone.utc)
        payload = {"matches":[]}
        with patch.dict(os.environ, {"FOOTBALL_DATA_TOKEN":"fake"}), \\
             patch("contract58321_football_data_adapter._get",
                   return_value=(payload, cutoff + timedelta(seconds=1))):
            with self.assertRaisesRegex(ProviderError, "completed acquisition"):
                fetch_team_matches(57, kickoff)

    def test_source_retrieval_timestamp_is_response_completion_time(self):
        kickoff = "2027-01-01T20:10:00Z"
        completed = datetime(2027,1,1,19,59,59,tzinfo=timezone.utc)
        payload = {"matches":[]}
        with patch.dict(os.environ, {"FOOTBALL_DATA_TOKEN":"fake"}), \\
             patch("contract58321_football_data_adapter._get",
                   return_value=(payload, completed)):
            result = fetch_team_matches(57, kickoff)
        self.assertEqual(result["source"]["retrieved_at"], completed.isoformat())

    def test_team_id_validation(self):
        with self.assertRaises(ValueError): fetch_team_matches(0,'2027-01-01T20:00:00Z',token='fake')

if __name__=='__main__': unittest.main()