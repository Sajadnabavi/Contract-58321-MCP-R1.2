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
        with patch.dict(os.environ, {"FOOTBALL_DATA_TOKEN":"fake"}), patch("contract58321_football_data_adapter._get", return_value=(payload, cutoff + timedelta(seconds=1))):
            with self.assertRaisesRegex(ProviderError, "completed acquisition"):
                fetch_team_matches(57, kickoff)

    def test_source_retrieval_timestamp_is_response_completion_time(self):
        kickoff = "2027-01-01T20:10:00Z"
        completed = datetime(2027,1,1,19,59,59,tzinfo=timezone.utc)
        payload = {"matches":[]}
        with patch.dict(os.environ, {"FOOTBALL_DATA_TOKEN":"fake"}), patch("contract58321_football_data_adapter._get", return_value=(payload, completed)):
            result = fetch_team_matches(57, kickoff)
        self.assertEqual(result["source"]["retrieved_at"], completed.isoformat())

    def test_team_id_validation(self):
        with self.assertRaises(ValueError): fetch_team_matches(0,'2027-01-01T20:00:00Z',token='fake')

    def test_only_90_minute_regular_matches_are_consumed_and_payload_is_hashed(self):
        kickoff = "2027-01-01T20:10:00Z"
        completed = datetime(2026,12,29,14,0,tzinfo=timezone.utc)
        payload = {"matches": [
            {"id": 101, "status": "FINISHED", "utcDate": "2026-12-20T15:00:00Z",
             "homeTeam": {"id": 57, "name": "Home FC"},
             "awayTeam": {"id": 88, "name": "Opponent A"},
             "score": {"duration": "REGULAR", "fullTime": {"home": 2, "away": 1}},
             "competition": {"id": 2021, "name": "Premier League"}},
            {"id": 102, "status": "FINISHED", "utcDate": "2026-12-18T15:00:00Z",
             "homeTeam": {"id": 88, "name": "Opponent B"},
             "awayTeam": {"id": 57, "name": "Home FC"},
             "score": {"duration": "EXTRA_TIME", "fullTime": {"home": 1, "away": 2}},
             "competition": {"id": 2021, "name": "Premier League"}},
        ]}
        with patch.dict(os.environ, {"FOOTBALL_DATA_TOKEN":"fake"}), patch("contract58321_football_data_adapter._get", return_value=(payload, completed)):
            result = fetch_team_matches(57, kickoff)
        self.assertEqual([x["match_id"] for x in result["all_recent"]], ["101"])
        self.assertEqual(result["all_recent"][0]["opponent_id"], "88")
        self.assertEqual(result["all_recent"][0]["duration"], "REGULAR")
        self.assertEqual(len(result["source"]["payload_sha256"]), 64)
        self.assertEqual(result["source"]["eligible_regular_match_count"], 1)
        self.assertEqual(result["rejected_rows"]["non_regular_duration"], 1)

    def test_missing_duration_is_not_silently_assumed_to_be_regular(self):
        kickoff = "2027-01-01T20:10:00Z"
        completed = datetime(2026,12,29,14,0,tzinfo=timezone.utc)
        payload = {"matches": [{
            "id": 103, "status": "FINISHED", "utcDate": "2026-12-20T15:00:00Z",
            "homeTeam": {"id": 57, "name": "Home FC"},
            "awayTeam": {"id": 88, "name": "Opponent"},
            "score": {"fullTime": {"home": 1, "away": 0}},
        }]}
        with patch.dict(os.environ, {"FOOTBALL_DATA_TOKEN":"fake"}), \
             patch("contract58321_football_data_adapter._get", return_value=(payload, completed)):
            result = fetch_team_matches(57, kickoff)
        self.assertEqual(result["all_recent"], [])
        self.assertEqual(result["rejected_rows"]["non_regular_duration"], 1)


    def test_independent_acquisitions_get_distinct_evidence_ids_even_for_identical_payloads(self):
        kickoff = "2027-01-01T20:10:00Z"
        payload = {"matches": [{
            "id": 101, "status": "FINISHED", "utcDate": "2026-12-20T15:00:00Z",
            "homeTeam": {"id": 57, "name": "Home FC"},
            "awayTeam": {"id": 88, "name": "Opponent"},
            "score": {"duration": "REGULAR", "fullTime": {"home": 2, "away": 1}},
        }]}
        first = datetime(2026,12,29,14,0,tzinfo=timezone.utc)
        second = datetime(2026,12,29,14,0,1,tzinfo=timezone.utc)
        with patch.dict(os.environ, {"FOOTBALL_DATA_TOKEN":"fake"}), \
             patch("contract58321_football_data_adapter._get", side_effect=[(payload, first), (payload, second)]):
            run1 = fetch_team_matches(57, kickoff)
            run2l = fetch_team_matches(57, kickoff)
        self.assertNotEqual(run1["source"]["source_id"], run2l["source"]["source_id"])
        self.assertNotEqual(run1["all_recent"][0]["source_id"], run2l["all_recent"][0]["source_id"])
        self.assertEqual(run1["source"]["payload_sha256"], run2l["source"]["payload_sha256"])


    def test_http_429_retry_after_is_preserved(self):
        from email.message import Message
        from urllib.error import HTTPError
        from contract58321_football_data_adapter import _get
        headers = Message()
        headers["Retry-After"] = "23"
        error = HTTPError("https://api.football-data.org/v4", 429, "rate limited", headers, None)
        with patch("contract58321_football_data_adapter.urllib.request.urlopen", side_effect=error):
            try:
                _get("https://api.football-data.org/v4/teams/57/matches", "fake")
            except ProviderError as exc:
                self.assertEqual(exc.retry_after_seconds, 23)
            else:
                self.fail("HTTP 429 must fail closed with Retry-After preserved")

if __name__=='__main__': unittest.main()