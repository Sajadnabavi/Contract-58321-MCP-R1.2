from datetime import datetime, timezone
import sqlite3

from contract58321_historical_engine import (
    append_matches, build_historical_features, open_append_only_store,
)


def match(mid, day, home, away, hg, ag, players=None):
    return {
        "match_id": mid, "kickoff": f"2026-01-{day:02d}T15:00:00Z",
        "home_team": {"id": home, "name": f"Team {home}"},
        "away_team": {"id": away, "name": f"Team {away}"},
        "finished": True, "full_time_score": {"home": hg, "away": ag},
        "players": players or {}, "provider": "unit-test",
    }


def test_h2h_is_not_required_and_opponents_are_adjusted():
    rows = [
        match("a", 1, 3, 4, 3, 0),
        match("b", 2, 1, 3, 1, 1),
        match("c", 3, 4, 2, 0, 2),
        match("d", 4, 2, 5, 0, 1),
        match("e", 5, 6, 1, 0, 2),
    ]
    out = build_historical_features(rows, 1, 2, "2026-02-01T00:00:00Z")
    assert out["coverage"]["head_to_head_required"] is False
    assert out["coverage"]["head_to_head_matches"] == 0
    assert out["teams"]["home"]["matches"] == 2
    assert out["teams"]["away"]["matches"] == 2
    assert out["teams"]["home"]["opponents"][0]["opponent_elo_before_match"] is not None


def test_future_matches_are_excluded():
    rows = [match("old", 1, 1, 3, 2, 0), match("future", 10, 1, 2, 9, 0)]
    out = build_historical_features(rows, 1, 2, "2026-01-05T00:00:00Z")
    assert out["match_count"] == 1
    assert out["coverage"]["head_to_head_matches"] == 0


def test_player_matchups_only_when_both_lineups_exist():
    players = {
        "home": [{"player_id": 11, "minutes": 90, "position": "FW"}],
        "away": [{"player_id": 22, "minutes": 70, "position": "DF"}],
    }
    out = build_historical_features(
        [match("duel", 1, 1, 2, 1, 0, players)],
        1, 2, "2026-01-03T00:00:00Z")
    home = out["player_matchups"]["home"]
    assert home["status"] == "PLAYER_LEVEL_EVIDENCE_AVAILABLE"
    assert home["players"]["11"]["opponent_players"]["22"]["overlap_minutes"] == 70


def test_archive_is_idempotent_and_append_only(tmp_path):
    db = open_append_only_store(tmp_path / "history.sqlite3")
    row = match("store", 1, 1, 2, 1, 0)
    first = append_matches(db, [row])
    second = append_matches(db, [row])
    assert first["inserted"] == 1
    assert second["unchanged_duplicates"] == 1
    try:
        db.execute("DELETE FROM match_archive")
        assert False, "deletion must be blocked"
    except sqlite3.IntegrityError:
        pass
    db.close()
