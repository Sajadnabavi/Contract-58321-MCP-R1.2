import unittest
import urllib.error
from unittest.mock import patch

from contract58321_statsbomb_open_data import (
    StatsBombOpenDataError, _clock_seconds, _get_json, extract_match_features,
    fetch_historical_match_bundle, resolve_historical_fixture,
)


MATCH = {
    "match_id": 7001, "match_date": "2024-04-06", "kick_off": "15:30:00.000",
    "competition": {"competition_id": 9, "competition_name": "1. Bundesliga"},
    "season": {"season_id": 281, "season_name": "2023/2024"},
    "home_team": {"home_team_id": 10, "home_team_name": "Home FC",
                  "managers": [{"id": 101, "name": "Coach Home"}]},
    "away_team": {"away_team_id": 20, "away_team_name": "Away FC",
                  "managers": [{"id": 202, "name": "Coach Away"}]},
    "stadium": {"name": "Example Stadium"}, "match_week": 28,
}


class _FakeResponse:
    status = 200
    def __init__(self, body=b'{"ok": true}'):
        self.body = body
    def read(self):
        return self.body
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


class StatsBombAdapterTests(unittest.TestCase):
    def test_transient_503_retries_and_records_attempt_count(self):
        error = urllib.error.HTTPError("https://example.test/data.json", 503, "busy", {}, None)
        with patch("urllib.request.urlopen", side_effect=[error, _FakeResponse()]) as mocked, \
             patch("time.sleep"):
            result = _get_json("competitions.json", timeout=1, max_attempts=3)
        self.assertEqual(result["payload"], {"ok": True})
        self.assertEqual(result["source"]["attempt_count"], 2)
        self.assertEqual(mocked.call_count, 2)

    def test_persistent_503_stops_after_bounded_attempts(self):
        errors = [urllib.error.HTTPError("https://example.test/data.json", 503, "busy", {}, None)
                  for _ in range(3)]
        with patch("urllib.request.urlopen", side_effect=errors) as mocked, patch("time.sleep"):
            with self.assertRaisesRegex(StatsBombOpenDataError, "attempts=3"):
                _get_json("competitions.json", timeout=1, max_attempts=3)
        self.assertEqual(mocked.call_count, 3)

    def test_exact_historical_fixture_resolution(self):
        got = resolve_historical_fixture([MATCH], "Home FC", "Away FC", "2024-04-06")
        self.assertEqual(got["match_id"], 7001)

    def test_ambiguous_historical_fixture_fails_closed(self):
        with self.assertRaises(StatsBombOpenDataError):
            resolve_historical_fixture([MATCH, dict(MATCH)], "Home FC", "Away FC")

    def test_event_lineup_features_and_coach_identity_are_derived(self):
        events = [
            {"type": {"name": "Starting XI"}, "team": {"id": 10}, "minute": 0, "second": 0,
             "tactics": {"formation": 3511, "lineup": [{
                 "player": {"id": 1, "name": "Striker"},
                 "position": {"name": "Center Forward"}, "jersey_number": 9}]}},
            {"type": {"name": "Shot"}, "team": {"id": 10},
             "player": {"id": 1, "name": "Striker"}, "minute": 30, "second": 0,
             "shot": {"statsbomb_xg": 0.42, "outcome": {"name": "Goal"}}},
            {"type": {"name": "Pass"}, "team": {"id": 10},
             "player": {"id": 1, "name": "Striker"}, "minute": 31, "second": 0,
             "pass": {"cross": True}},
            {"type": {"name": "Pressure"}, "team": {"id": 20},
             "player": {"id": 2, "name": "Pressing Mid"}, "minute": 32, "second": 0},
            {"type": {"name": "Interception"}, "team": {"id": 20},
             "player": {"id": 2, "name": "Pressing Mid"}, "minute": 33, "second": 0},
            {"type": {"name": "Foul Committed"}, "team": {"id": 20},
             "player": {"id": 2, "name": "Pressing Mid"}, "minute": 34, "second": 0,
             "foul_committed": {"card": {"name": "Yellow Card"}}},
        ]
        lineups = [
            {"team_id": 10, "team_name": "Home FC", "lineup": [{
                "player_id": 1, "player_name": "Striker", "jersey_number": 9,
                "positions": [{"from": "00:00", "to": "90:00", "position": "Center Forward",
                              "start_reason": "Starting XI", "end_reason": "Final Whistle"}],
                "cards": []}, {
                "player_id": 3, "player_name": "Impact Substitute", "jersey_number": 19,
                "positions": [{"from": "60:00", "to": "90:00", "position": "Forward",
                              "start_reason": "Substitution - On (Tactical)", "end_reason": "Final Whistle"}],
                "cards": []}]},
            {"team_id": 20, "team_name": "Away FC", "lineup": [{
                "player_id": 2, "player_name": "Pressing Mid", "jersey_number": 8,
                "positions": [{"from": "00:00", "to": "90:00", "position": "Midfielder",
                              "start_reason": "Starting XI", "end_reason": "Final Whistle"}],
                "cards": []}]},
        ]
        got = extract_match_features(MATCH, events, lineups,
                                     event_source={"source_id": "events-7001"},
                                     lineup_source={"source_id": "lineups-7001"})
        home = got["team_features"]["10"]
        away = got["team_features"]["20"]
        self.assertEqual(home["shots"], 1)
        self.assertAlmostEqual(home["xg"], 0.42)
        self.assertEqual(home["shot_event_goals"], 1)
        self.assertEqual(home["crosses"], 1)
        self.assertEqual(away["pressures"], 1)
        self.assertEqual(away["interceptions"], 1)
        self.assertEqual(away["cards"], 1)
        self.assertEqual(got["player_features"][0]["minutes_derived"], 90.0)
        self.assertTrue(got["player_features"][0]["started"])
        away_player = next(p for p in got["player_features"] if p["player_id"] == 2)
        self.assertEqual(away_player["card_events"], 1)
        substitute = next(p for p in got["player_features"] if p["player_id"] == 3)
        self.assertEqual(substitute["bench_status"], "SUBSTITUTE_USED")
        self.assertEqual(substitute["minutes_derived"], 30.0)
        self.assertEqual(substitute["substitution_on_seconds"], [3600])
        self.assertEqual(got["fixture"]["home_manager"][0]["name"], "Coach Home")
        self.assertEqual(got["tactical_shape_events"][0]["formation"], 3511)
        self.assertEqual(got["tactical_shape_events"][0]["lineup_roles"][0]["position"], "Center Forward")
        self.assertTrue(got["historical_only"])
        self.assertIn("never use as a current or probable lineup", " ".join(got["limitations"]).lower())

    def test_missing_xg_is_unknown_not_zero(self):
        got = extract_match_features(MATCH, [], [
            {"team_id": 10, "team_name": "Home FC", "lineup": []},
            {"team_id": 20, "team_name": "Away FC", "lineup": []},
        ])
        self.assertIsNone(got["team_features"]["10"]["xg"])
        self.assertIsNone(got["team_features"]["10"]["shots"])
        self.assertIsNone(got["team_features"]["10"]["xg_observed_shots"])
        self.assertEqual(got["event_coverage_status"], "UNKNOWN_NO_EVENT_ROWS")

    def test_shot_without_xg_does_not_become_zero_xg(self):
        got = extract_match_features(MATCH, [
            {"type": {"name": "Shot"}, "team": {"id": 10}, "minute": 30,
             "shot": {"outcome": {"name": "Saved"}}}
        ], [])
        self.assertEqual(got["team_features"]["10"]["shots"], 1)
        self.assertIsNone(got["team_features"]["10"]["xg"])
        self.assertEqual(got["team_features"]["10"]["xg_observed_shots"], 0)

    def test_open_position_interval_without_observed_match_end_has_unknown_minutes(self):
        got = extract_match_features(MATCH, [], [
            {"team_id": 10, "team_name": "Home FC", "lineup": [{
                "player_id": 99, "player_name": "Unknown End", "positions": [{
                    "from": "00:00", "to": None, "position": "Forward",
                    "start_reason": "Starting XI", "end_reason": "Final Whistle"}]}]},
            {"team_id": 20, "team_name": "Away FC", "lineup": []},
        ])
        self.assertIsNone(got["player_features"][0]["minutes_derived"])
        self.assertEqual(got["player_features"][0]["minutes_status"], "UNKNOWN_MATCH_END_TIME")

    def test_open_interval_uses_explicit_half_end_event_not_last_event_time(self):
        got = extract_match_features(MATCH, [
            {"type": {"name": "Pass"}, "team": {"id": 10}, "minute": 30, "second": 0},
            {"type": {"name": "Half End"}, "team": {"id": 10}, "minute": 90, "second": 0},
        ], [
            {"team_id": 10, "team_name": "Home FC", "lineup": [{
                "player_id": 99, "player_name": "Full Match", "positions": [{
                    "from": "00:00", "to": None, "position": "Forward",
                    "start_reason": "Starting XI", "end_reason": "Final Whistle"}]}]},
            {"team_id": 20, "team_name": "Away FC", "lineup": []},
        ])
        self.assertEqual(got["player_features"][0]["minutes_derived"], 90.0)
        self.assertEqual(got["match_end_seconds_observed"], 5400)

    def test_absent_player_positions_are_not_silently_zero_minutes_or_unused(self):
        got = extract_match_features(MATCH, [{"type": {"name": "Pass"}, "team": {"id": 10}, "minute": 1}],
            [{"team_id": 10, "team_name": "Home FC", "lineup": [{
                "player_id": 77, "player_name": "Unresolved Squad Member", "positions": []}]},
             {"team_id": 20, "team_name": "Away FC", "lineup": []}])
        player = got["player_features"][0]
        self.assertIsNone(player["minutes_derived"])
        self.assertIsNone(player["started"])
        self.assertEqual(player["bench_status"], "NO_POSITION_INTERVALS_REPORTED")

    def test_missing_position_start_time_does_not_assume_zero(self):
        got = extract_match_features(MATCH, [
            {"type": {"name": "Half End"}, "team": {"id": 10}, "minute": 90, "second": 0}
        ], [
            {"team_id": 10, "team_name": "Home FC", "lineup": [{
                "player_id": 98, "player_name": "Missing Start", "positions": [{
                    "from": None, "to": "90:00", "position": "Forward",
                    "start_reason": "Starting XI", "end_reason": "Final Whistle"}]}]},
            {"team_id": 20, "team_name": "Away FC", "lineup": []},
        ])
        self.assertIsNone(got["player_features"][0]["minutes_derived"])
        self.assertEqual(got["player_features"][0]["minutes_status"], "UNKNOWN_POSITION_START")

    def test_red_card_caps_open_player_interval_at_observed_dismissal_time(self):
        got = extract_match_features(MATCH, [], [
            {"team_id": 10, "team_name": "Home FC", "lineup": [{
                "player_id": 55, "player_name": "Dismissed Player",
                "cards": [{"time": "47:30", "card_type": "Second Yellow"}],
                "positions": [{"from": "00:00", "to": None, "position": "Wing Back",
                               "start_reason": "Starting XI", "end_reason": "Final Whistle"}]}]},
            {"team_id": 20, "team_name": "Away FC", "lineup": []},
        ])
        player = got["player_features"][0]
        self.assertEqual(player["minutes_derived"], 47.5)
        self.assertTrue(player["dismissed"])
        self.assertEqual(player["dismissal_time_seconds"], 2850)
        self.assertTrue(player["minutes_capped_at_dismissal"])
        self.assertEqual(player["minutes_status"], "DERIVED_WITH_DISMISSAL_CAP")

    def test_post_dismissal_position_records_are_flagged_not_counted(self):
        got = extract_match_features(MATCH, [], [
            {"team_id": 10, "team_name": "Home FC", "lineup": [{
                "player_id": 56, "player_name": "Conflicting Dismissed Player",
                "cards": [{"time": "47:30", "card_type": "Second Yellow"}],
                "positions": [
                    {"from": "00:00", "to": "47:30", "position": "Wing Back",
                     "start_reason": "Starting XI", "end_reason": "Second Yellow"},
                    {"from": "65:26", "to": "90:00", "position": "Forward",
                     "start_reason": "Tactical Shift", "end_reason": "Final Whistle"}]}]},
            {"team_id": 20, "team_name": "Away FC", "lineup": []},
        ])
        player = got["player_features"][0]
        self.assertIsNone(player["minutes_derived"])
        self.assertEqual(player["minutes_status"], "CONFLICTING_POST_DISMISSAL_POSITION_INTERVALS")

    def test_position_clock_parser_is_strict(self):
        self.assertEqual(_clock_seconds("65:26", 0), 3926)
        with self.assertRaises(StatsBombOpenDataError):
            _clock_seconds("65m26s", 0)

    def test_bundle_fetches_only_one_match_events_and_lineups(self):
        season = {"matches": [MATCH], "source": {"source_id": "season-9-281"},
                  "status": "REAL_PROVIDER_DATA_HISTORICAL_ONLY"}
        events = [{"type": {"name": "Shot"}, "team": {"id": 10}, "minute": 1,
                   "shot": {"statsbomb_xg": 0.1, "outcome": {"name": "Saved"}}}]
        lineups = [
            {"team_id": 10, "team_name": "Home FC", "lineup": []},
            {"team_id": 20, "team_name": "Away FC", "lineup": []},
        ]
        def fake(path):
            if path == "matches/9/281.json":
                return {"payload": season["matches"], "source": season["source"]}
            if path == "events/7001.json":
                return {"payload": events, "source": {"source_id": "events-7001"}}
            if path == "lineups/7001.json":
                return {"payload": lineups, "source": {"source_id": "lineups-7001"}}
            raise AssertionError(path)
        with patch("contract58321_statsbomb_open_data._get_json", side_effect=fake):
            got = fetch_historical_match_bundle(9, 281, "Home FC", "Away FC", "2024-04-06")
        self.assertEqual(got["fixture"]["match_id"], 7001)
        self.assertEqual(len(got["sources"]), 3)
        self.assertEqual(got["status"], "EXECUTED_HISTORICAL_EVENT_AND_LINEUP_FEATURES")


if __name__ == "__main__":
    unittest.main()
