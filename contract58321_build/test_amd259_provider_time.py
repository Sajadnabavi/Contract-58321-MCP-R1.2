import json
from unittest.mock import patch

from contract58321_openligadb import (
    _parse_provider_kickoff, fetch_league_matches, team_form,
)


class FakeResponse:
    status = 200
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self):
        return json.dumps([{
            "matchID": 91,
            "matchDateTimeUTC": "2026-11-01T15:00:00",
            "leagueName": "Bundesliga",
            "leagueShortcut": "bl1",
            "leagueSeason": 2026,
            "team1": {"teamId": 10, "teamName": "Home FC"},
            "team2": {"teamId": 20, "teamName": "Away FC"},
            "matchIsFinished": True,
            "matchResults": [{"resultTypeID": 2, "resultOrderID": 2,
                              "pointsTeam1": 2, "pointsTeam2": 1}],
        }]).encode()


def test_naive_explicit_utc_field_is_normalized_as_utc():
    value, source, status = _parse_provider_kickoff({
        "matchDateTimeUTC": "2026-11-01T15:00:00",
        "matchDateTime": "2026-11-01T16:00:00",
        "timeZoneID": "Europe/Amsterdam",
    })
    assert value == "2026-11-01T15:00:00+00:00"
    assert source == "matchDateTimeUTC"
    assert status == "UTC_FIELD"


def test_local_fallback_requires_real_iana_timezone():
    value, source, status = _parse_provider_kickoff({
        "matchDateTime": "2026-11-01T16:00:00",
        "timeZoneID": "Europe/Amsterdam",
    })
    assert value == "2026-11-01T15:00:00+00:00"
    assert source == "matchDateTime"
    assert status == "IANA_TIMEZONE_RESOLVED"


def test_local_fallback_does_not_guess_unknown_timezone():
    value, _, status = _parse_provider_kickoff({
        "matchDateTime": "2026-11-01T16:00:00",
        "timeZoneID": "W. Europe Standard Time",
    })
    assert value is None
    assert status == "UNRESOLVED_TIMEZONE"


def test_ambiguous_dst_wall_time_is_not_silently_assigned():
    value, _, status = _parse_provider_kickoff({
        "matchDateTime": "2026-10-25T02:30:00",
        "timeZoneID": "Europe/Amsterdam",
    })
    assert value is None
    assert status == "AMBIGUOUS_LOCAL_TIME"


def test_fetch_normalizes_provider_utc_naive_value_and_form_consumes_it():
    with patch("urllib.request.urlopen", return_value=FakeResponse()):
        snapshot = fetch_league_matches("bl1", 2026)
    row = snapshot["matches"][0]
    assert row["kickoff"] == "2026-11-01T15:00:00+00:00"
    assert row["kickoff_timezone_status"] == "UTC_FIELD"
    assert snapshot["attribution"].startswith("Data from OpenLigaDB")
    home = team_form(snapshot, 10, "2026-12-01T00:00:00Z")
    assert len(home["all_recent"]) == 1
    assert home["all_recent"][0]["goals_for"] == 2


def test_team_form_reports_unresolved_kickoff_instead_of_silent_date_guess():
    snapshot = {
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": "2026-11-30T00:00:00+00:00",
        "datetime_normalization_status": "PARTIAL_UNRESOLVED_PROVIDER_TIMES",
        "matches": [{
            "match_id": 92, "kickoff": None, "finished": True,
            "full_time_score": {"home": 1, "away": 0},
            "home_team": {"id": 10, "name": "Home FC"},
            "away_team": {"id": 20, "name": "Away FC"},
        }],
    }
    got = team_form(snapshot, 10, "2026-12-01T00:00:00Z")
    assert got["all_recent"] == []
    assert got["unresolved_kickoff_count"] == 1
    assert got["datetime_normalization_status"] == "PARTIAL_UNRESOLVED_PROVIDER_TIMES"
