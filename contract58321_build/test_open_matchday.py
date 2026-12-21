import unittest
from unittest.mock import patch
import httpx

from contract58321_open_matchday import acquire_open_matchday_features


CSV = """date,time,home,away,ft_home,ft_away,home_shots,away_shots,home_xg,away_xg,source
2026-08-01,15:00,Arsenal,Everton,2,0,12,4,1.8,0.2,feed-a
2026-08-02,15:00,Arsenal,Leeds,1,1,10,8,1.2,0.9,feed-a
2026-08-03,15:00,Arsenal,Spurs,0,1,8,10,0.6,1.1,feed-a
2026-08-04,15:00,Arsenal,Chelsea,3,1,15,9,2.1,1.0,feed-a
2026-08-05,15:00,Arsenal,Fulham,2,2,11,11,1.4,1.3,feed-a
2026-08-01,15:00,Brighton,Liverpool,0,1,6,12,0.3,1.5,feed-b
2026-08-02,15:00,Newcastle,Liverpool,1,2,7,14,0.7,1.9,feed-b
2026-08-03,15:00,West Ham,Liverpool,2,2,9,9,1.0,1.1,feed-b
2026-08-04,15:00,Burnley,Liverpool,0,3,5,16,0.2,2.2,feed-b
2026-08-05,15:00,Forest,Liverpool,1,1,8,10,0.8,1.0,feed-b
2026-08-06,15:00,Arsenal,Liverpool,1,0,13,7,1.4,0.5,feed-a
2026-08-07,15:00,Liverpool,Arsenal,0,0,9,8,0.7,0.8,feed-b
"""


class OpenMatchdayTests(unittest.TestCase):
    def test_builds_five_home_and_five_away_samples_and_keeps_nulls(self):
        class FakeClient:
            def __init__(self, *args, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url):
                self.url = url
                return httpx.Response(200, text=CSV, request=httpx.Request("GET", url))
        with patch("contract58321_open_matchday.httpx.Client", return_value=FakeClient()):
            result = acquire_open_matchday_features(
                competition_folder="ENG_1_premier-league", season_code="2627",
                home_team="Arsenal", away_team="Liverpool",
                kickoff_utc="2026-08-10T18:00:00Z")
        self.assertEqual(result["status"], "EXECUTED")
        self.assertEqual(result["run2_l"]["home_sample_count"], 5)
        self.assertEqual(result["run2_l"]["away_sample_count"], 5)
        self.assertEqual(result["run1"]["features"]["home"]["xg"]["mean"], 1.3286)
        self.assertEqual(result["run1"]["features"]["away"]["xg"]["mean"], 1.2714)
        self.assertEqual(result["data_quality"]["exact_stadium_t10"], "NOT_CAPTURED_DAILY_DATA_ONLY")
        self.assertTrue(all(x["date"] < "2026-08-10" for x in result["run2_l"]["home_last_5_home"]))

    def test_rejects_timezone_naive_kickoff_and_unsafe_folder(self):
        with self.assertRaises(ValueError):
            acquire_open_matchday_features(
                competition_folder="../private", season_code="2627",
                home_team="Arsenal", away_team="Liverpool",
                kickoff_utc="2026-08-10T18:00:00")
        with self.assertRaises(ValueError):
            acquire_open_matchday_features(
                competition_folder="ENG_1_premier-league", season_code="2627",
                home_team="Arsenal", away_team="Liverpool",
                kickoff_utc="2026-08-10T18:00:00")

    def test_missing_competition_is_not_silently_zeroed(self):
        class FakeClient:
            def __init__(self, *args, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url):
                return httpx.Response(404, request=httpx.Request("GET", url))
        with patch("contract58321_open_matchday.httpx.Client", return_value=FakeClient()):
            result = acquire_open_matchday_features(
                competition_folder="XYZ_9_unknown", season_code="2627",
                home_team="A", away_team="B", kickoff_utc="2026-08-10T18:00:00Z")
        self.assertEqual(result["status"], "NOT_AVAILABLE_FOR_COMPETITION_SEASON")
        self.assertEqual(result["field_coverage"], "UNKNOWN_NO_CSV")


if __name__ == "__main__":
    unittest.main()
