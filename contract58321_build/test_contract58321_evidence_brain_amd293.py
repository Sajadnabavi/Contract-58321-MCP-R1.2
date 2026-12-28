import pytest
from datetime import datetime, timezone

from contract58321_evidence_brain import (
    EvidenceBrainError, build_evidence_brain, WINDOWS,
)


def match(mid, day, team, opponent, venue="home", gf=2, ga=1, events=None):
    return {
        "match_id": mid, "match_utc": f"2026-12-{day:02d}T18:00:00Z",
        "team_id": team, "opponent_id": opponent, "venue": venue,
        "source_id": f"provider:{mid}", "evidence_record_id": f"record:{mid}",
        "goals_for": gf, "goals_against": ga, "minutes": 90,
        "team_stats": {"shots": 12, "shots_on_target": 5, "possession_pct": 55,
                       "box_entries": 20, "big_chances": 2},
        "opponent_stats": {"shots": 7, "shots_on_target": 2},
        "events": events,
    }


def fixture():
    return {"fixture_id": "future-1", "kickoff_utc": "2026-12-28T20:00:00Z",
            "home_team_id": "H", "away_team_id": "A"}


def five(team, opp, venue="home"):
    return [match(f"{team}-{i}", 27-i, team, opp, venue=venue) for i in range(5)]


def payload():
    return {
        "run1_home_all_venue": five("H", "O1"),
        "run1_away_all_venue": five("A", "O2", "away"),
        "run2l_home_home": five("H", "O3", "home"),
        "run2l_away_away": five("A", "O4", "away"),
    }


def test_all_four_windows_preserved_and_diagnostic_only():
    result = build_evidence_brain(fixture=fixture(), windows=payload())
    assert result["status"] == "EXECUTED_DIAGNOSTIC_ONLY"
    assert set(result["windows"]) == set(WINDOWS)
    assert all(result["windows"][key]["sample_count"] == 5 for key in WINDOWS)
    assert result["release_eligible"] is False
    assert result["consumer_contract"]["four_engine_numeric_consumption"] == "NOT_EXECUTED"


def test_missing_windows_remain_unknown_not_zero():
    result = build_evidence_brain(fixture=fixture(), windows={})
    item = result["windows"]["run1_home_all_venue"]
    assert item["status"] == "UNKNOWN_NO_VERIFIED_MATCHES"
    assert item["sample_count"] == 0
    assert item["weighted_summary"]["goals_for"]["value"] is None


def test_rejects_post_kickoff_leakage():
    rows = payload()
    rows["run1_home_all_venue"][0]["match_utc"] = "2026-12-29T18:00:00Z"
    with pytest.raises(EvidenceBrainError, match="post-cutoff"):
        build_evidence_brain(fixture=fixture(), windows=rows)


def test_rejects_duplicate_match_ids():
    rows = payload()
    rows["run1_home_all_venue"][1]["match_id"] = rows["run1_home_all_venue"][0]["match_id"]
    with pytest.raises(EvidenceBrainError, match="duplicate"):
        build_evidence_brain(fixture=fixture(), windows=rows)


def test_run2l_enforces_home_away_split():
    rows = payload()
    rows["run2l_home_home"][0]["venue"] = "away"
    with pytest.raises(EvidenceBrainError, match="outside home"):
        build_evidence_brain(fixture=fixture(), windows=rows)


def test_missing_provider_stats_stay_null_and_counted():
    rows = payload()
    rows["run1_home_all_venue"][0]["team_stats"] = {}
    result = build_evidence_brain(fixture=fixture(), windows=rows)
    item = result["windows"]["run1_home_all_venue"]
    assert item["matches"][0]["team_stats_per90_or_rates"]["shots_per90"] is None
    assert item["missingness"]["shots"] == 1


def test_opponent_strength_uses_only_pre_cutoff_rows():
    league = [
        {"match_utc": "2026-12-20T12:00:00Z", "home_team_id": "O1",
         "away_team_id": "O2", "home_goals": 2, "away_goals": 0},
        {"match_utc": "2026-12-30T12:00:00Z", "home_team_id": "O1",
         "away_team_id": "O3", "home_goals": 0, "away_goals": 5},
    ]
    result = build_evidence_brain(fixture=fixture(), windows=payload(), league_rows=league)
    row = result["windows"]["run1_home_all_venue"]["matches"][0]
    assert row["opponent_strength_pre_match"]["matches"] == 1
    assert result["league_rows_used"] == 1


def test_score_state_requires_explicit_complete_event_scores():
    rows = payload()
    rows["run1_home_all_venue"][0]["events_complete"] = True
    rows["run1_home_all_venue"][0]["events"] = [
        {"minute": 30, "type": "goal", "team_id": "H", "score_home": 1}
    ]
    with pytest.raises(EvidenceBrainError, match="score_home/score_away"):
        build_evidence_brain(fixture=fixture(), windows=rows)


def test_event_timeline_derives_goal_while_trailing_and_equalizer():
    rows = payload()
    rows["run1_home_all_venue"][0]["goals_for"] = 1
    rows["run1_home_all_venue"][0]["goals_against"] = 1
    rows["run1_home_all_venue"][0]["events_complete"] = True
    rows["run1_home_all_venue"][0]["events"] = [
        {"minute": 20, "type": "goal", "team_id": "O1", "score_home": 0, "score_away": 1},
        {"minute": 70, "type": "goal", "team_id": "H", "score_home": 1, "score_away": 1},
    ]
    result = build_evidence_brain(fixture=fixture(), windows=rows)
    metrics = result["windows"]["run1_home_all_venue"]["matches"][0]["score_state"]["metrics"]
    assert metrics["goals_for_while_trailing"] == 1
    assert metrics["equalizer_goals"] == 1
    window = result["windows"]["run1_home_all_venue"]
    assert window["score_state_behavior"]["matches_with_complete_timeline"] == 1
    assert window["capability_diagnostics"]["score_creation"]["status"] == "VERIFIED_DERIVED"
    assert window["capability_diagnostics"]["lead_protection"]["status"].startswith("VERIFIED")
    assert window["capability_diagnostics"]["draw_breaking"]["goals_for_while_level"] == 0
    assert window["capability_diagnostics"]["match_control"]["status"] == "VERIFIED_DERIVED"


def test_player_rollup_uses_team_only_and_recent_minute_windows():
    row = match("p-1", 27, "H", "O1", venue="home", gf=1, ga=0)
    row["player_stats"] = [
        {"player_id": 11, "player_name": "Home Player", "team_id": "H",
         "minutes": 80, "started": True, "goals": 1, "assists": 0,
         "shots": 3, "shots_on_target": 2, "rating": "7.5", "position": "F"},
        {"player_id": 22, "player_name": "Opponent Player", "team_id": "O1",
         "minutes": 90, "started": True, "goals": 0, "assists": 0},
    ]
    result = __import__("contract58321_evidence_brain")._player_rollup(
        [row], datetime(2026, 12, 28, 20, tzinfo=timezone.utc))
    assert result["unique_players"] == 1
    player = result["players"][0]
    assert player["player_id"] == "11"
    assert player["minutes_last_7d"] == 80
    assert player["minutes_last_14d"] == 80
    assert player["goals"] == 1


def test_lineup_rollup_reports_observed_formation_and_coach_only():
    row = match("l-1", 27, "H", "O1", venue="home")
    row["lineups"] = [{
        "team_id": "H", "formation": "4-3-3",
        "coach": {"id": 7, "name": "Coach"},
        "startXI": [{"player": {"id": i}} for i in range(1, 12)],
    }]
    result = __import__("contract58321_evidence_brain")._lineup_rollup([row])
    assert result["formation_counts"] == {"4-3-3": 1}
    assert result["coach_appearance_counts"] == {"7": 1}
    assert result["status"] == "VERIFIED_DERIVED_FROM_LINEUP_RESPONSES"


def test_event_state_captures_late_substitution_and_red_card_context():
    rows = payload()
    row = rows["run1_home_all_venue"][0]
    row["goals_for"] = 1
    row["goals_against"] = 1
    row["events_complete"] = True
    row["events"] = [
        {"minute": 20, "type": "goal", "team_id": "O1", "score_home": 0, "score_away": 1},
        {"minute": 70, "type": "goal", "team_id": "H", "score_home": 1, "score_away": 1},
        {"minute": 80, "type": "subst", "team_id": "H", "score_home": 1, "score_away": 1},
        {"minute": 85, "type": "card", "detail": "Red Card", "team_id": "O1",
         "score_home": 1, "score_away": 1},
    ]
    result = build_evidence_brain(fixture=fixture(), windows=rows)
    metrics = result["windows"]["run1_home_all_venue"]["matches"][0]["score_state"]["metrics"]
    assert metrics["late_substitutions_for_75_plus"] == 1
    assert metrics["red_cards_against"] == 1



def test_explicit_t10_cutoff_rejects_matches_after_cutoff_but_before_kickoff():
    rows = payload()
    rows["run1_home_all_venue"][0]["match_utc"] = "2026-12-28T19:55:00Z"
    rows["run1_home_all_venue"].sort(key=lambda row: row["match_utc"], reverse=True)
    fx = fixture()
    fx["evidence_cutoff_utc"] = "2026-12-28T19:50:00Z"
    with pytest.raises(EvidenceBrainError, match="post-cutoff"):
        build_evidence_brain(fixture=fx, windows=rows)
