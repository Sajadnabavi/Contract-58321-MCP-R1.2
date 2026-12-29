from datetime import datetime, timezone

import contract58321_football_data_live as live


KICKOFF = "2027-01-05T20:00:00Z"


def _rows(team_id, prefix, venues):
    out = []
    for i, venue in enumerate(venues):
        out.append({
            "match_id": f"{prefix}-{i}",
            "date": f"2026-12-{20-i:02d}T18:00:00+00:00",
            "team_id": str(team_id), "opponent_id": str(1000+i),
            "venue": venue, "result": "W" if i % 2 == 0 else "D",
            "goals_for": 2 if i % 2 == 0 else 1, "goals_against": 1,
            "competition_id": 2021, "duration": "REGULAR",
            "source_id": f"response-{team_id}",
        })
    return out


def test_raw_response_hash_is_not_mistaken_for_selected_window_identity(monkeypatch):
    fixture = {"matches": [{
        "id": 9001, "utcDate": KICKOFF, "status": "SCHEDULED",
        "homeTeam": {"id": 62, "name": "Everton FC"},
        "awayTeam": {"id": 65, "name": "Manchester City FC"},
    }]}
    monkeypatch.setattr(live, "_provider_get",
                        lambda *_a, **_k: (fixture, datetime.now(timezone.utc)))
    home_all = _rows(62, "h-all", ["home", "away", "home", "away", "home"])
    home_only = _rows(62, "h-home", ["home"] * 5)
    away_all = _rows(65, "a-all", ["away", "home", "away", "home", "away"])
    away_only = _rows(65, "a-away", ["away"] * 5)
    calls = []

    def fetch(team_id, _kickoff, token=None):
        calls.append(team_id)
        if team_id == 62:
            all_rows, venue_rows = home_all, home_only
            venue_key = "home_recent"
        else:
            all_rows, venue_rows = away_all, away_only
            venue_key = "away_recent"
        return {
            "source": {
                "source_id": f"provider-response-{team_id}",
                "payload_sha256": f"same-raw-response-{team_id}",
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "url": f"https://api.football-data.org/v4/teams/{team_id}/matches",
            },
            "all_recent": all_rows,
            "home_recent": venue_rows if venue_key == "home_recent" else [],
            "away_recent": venue_rows if venue_key == "away_recent" else [],
            "rejected_rows": {},
        }

    monkeypatch.setattr(live, "fetch_team_matches", fetch)
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton", away_team_name="Manchester City",
        league_shortcut="pl", season_start_year=2026,
        kickoff_utc=KICKOFF, token="test-token",
    )

    audit = result["independence_audit"]
    assert calls == [62, 65, 62, 65]
    assert audit["distinct_acquisition_ids"] is True
    assert audit["run1_run2l_home_payload_same"] is True
    assert audit["run1_run2l_away_payload_same"] is True
    assert audit["run1_run2l_home_window_rows_same"] is False
    assert audit["run1_run2l_away_window_rows_same"] is False
    assert len({x["acquisition_id"] for x in result["source_ledger"][1:]}) == 4
    assert result["sample_quality"]["status"] == "TARGET_MET"
    assert all(len(v["match_ids"]) == 5 for v in audit["window_scope_audit"].values())


def test_identical_selected_rows_are_explicitly_flagged(monkeypatch):
    rows_home = _rows(62, "same-h", ["home"] * 5)
    rows_away = _rows(65, "same-a", ["away"] * 5)
    fixture = {"matches": [{
        "id": 9001, "utcDate": KICKOFF, "status": "SCHEDULED",
        "homeTeam": {"id": 62, "name": "Everton FC"},
        "awayTeam": {"id": 65, "name": "Manchester City FC"},
    }]}
    monkeypatch.setattr(live, "_provider_get",
                        lambda *_a, **_k: (fixture, datetime.now(timezone.utc)))
    def fetch(team_id, _kickoff, token=None):
        rows = rows_home if team_id == 62 else rows_away
        return {"source": {"source_id": f"src-{team_id}",
                            "payload_sha256": f"raw-{team_id}",
                            "retrieved_at": datetime.now(timezone.utc).isoformat()},
                "all_recent": rows, "home_recent": rows if team_id == 62 else [],
                "away_recent": rows if team_id == 65 else [], "rejected_rows": {}}
    monkeypatch.setattr(live, "fetch_team_matches", fetch)
    result = live.collect_football_data_independent_windows(
        home_team_name="Everton", away_team_name="Manchester City",
        league_shortcut="pl", season_start_year=2026,
        kickoff_utc=KICKOFF, token="test-token")
    audit = result["independence_audit"]
    assert audit["run1_run2l_home_window_rows_same"] is True
    assert audit["run1_run2l_away_window_rows_same"] is True
    # Equal selected windows remain visible and are never silently called independent.
    assert audit["distinct_acquisition_ids"] is True
