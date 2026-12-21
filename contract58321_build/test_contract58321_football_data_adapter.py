import os, unittest
from unittest.mock import patch
from contract58321_football_data_adapter import fetch_team_matches, ProviderError

class ProviderAdapterTests(unittest.TestCase):
    def test_missing_token_fails_closed(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(ProviderError): fetch_team_matches(57,'2027-01-01T20:00:00Z')
    def test_post_t10_acquisition_is_blocked(self):
        with patch.dict(os.environ,{'FOOTBALL_DATA_TOKEN':'fake'}):
            with self.assertRaises(ProviderError): fetch_team_matches(57,'2026-12-21T12:00:00Z')
    def test_team_id_validation(self):
        with self.assertRaises(ValueError): fetch_team_matches(0,'2027-01-01T20:00:00Z',token='fake')

if __name__=='__main__': unittest.main()