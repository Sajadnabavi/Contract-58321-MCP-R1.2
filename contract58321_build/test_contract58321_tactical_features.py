from contract58321_tactical_features import build_tactical_features


def _rows(side, venue, team_id, opponent_id):
    rows = []
    for i in range(5):
        rows.append({
            "match_id": f"{side}-{i}", "match_utc": f"2026-12-{20-i:02d}T12:00:00Z",
            "venue": venue, "source_id": f"src-{side}", "evidence_record_id": f"rec-{side}",
            "team_id": team_id, "opponent_team_id": opponent_id, "events_complete": True,
            "events": [
                {"event_id": f"{side}-{i}-1", "minute": 30, "team_id": team_id,
                 "type": "shot", "mechanism": "set_piece", "score_home": 0, "score_away": 0, "xg": .2},
                {"event_id": f"{side}-{i}-2", "minute": 60, "team_id": team_id,
                 "type": "box_entry", "mechanism": "counterattack", "score_home": 0, "score_away": 1},
                {"event_id": f"{side}-{i}-3", "minute": 70, "team_id": opponent_id,
                 "type": "shot", "score_home": 1, "score_away": 0},
                {"event_id": f"{side}-{i}-4", "minute": 72, "team_id": team_id,
                 "type": "goal", "score_home": 0, "score_away": 1,
                 "score_state_before": "trailing", "score_state_after": "level"},
            ],
        })
    return rows


def test_run1_extracts_both_teams_all_venue_five_match_features():
    result = build_tactical_features("RUN1", {
        "home_recent": _rows("h", "home", 1, 2),
        "away_recent": _rows("a", "away", 2, 1),
    })
    assert result["status"] == "VERIFIED_DERIVED"
    names = {x["name"] for x in result["features"]}
    assert "set_piece_attacks_per_match" in names
    assert "goals_after_trailing_per_match" in names
    assert "opponent_shots_while_leading_per_match" in names


def test_run2l_requires_venue_specific_five_match_samples():
    result = build_tactical_features("RUN2L", {
        "home_team_home": _rows("h", "home", 1, 2),
        "away_team_away": _rows("a", "away", 2, 1),
    })
    assert result["status"] == "VERIFIED_DERIVED"
    assert result["sides"]["home_team_home"]["coverage"]["sample_matches"] == 5


def test_incomplete_event_timelines_are_unknown_not_zero():
    rows = _rows("h", "home", 1, 2)
    rows[0]["events_complete"] = False
    result = build_tactical_features("RUN1", {
        "home_recent": rows, "away_recent": _rows("a", "away", 2, 1),
    })
    assert result["status"] == "PARTIAL_EVENT_COVERAGE"
    assert result["features"] == []
    assert result["missing"]["home_recent"] == ["h-0"]


def test_duplicate_or_out_of_order_matches_are_rejected():
    rows = _rows("h", "home", 1, 2)
    rows[4]["match_id"] = rows[3]["match_id"]
    import pytest
    with pytest.raises(ValueError):
        build_tactical_features("RUN1", {"home_recent": rows, "away_recent": _rows("a", "away", 2, 1)})


def test_matchup_interactions_pair_attacking_strength_with_opponent_vulnerability():
    home = _rows("h", "home", 1, 2)
    away = _rows("a", "away", 2, 1)
    for row in away:
        row["events"].append({
            "event_id": row["match_id"] + "-opp-set-piece",
            "minute": 45, "team_id": 1, "type": "shot",
            "mechanism": "set_piece", "score_home": 0, "score_away": 0,
        })
    result = build_tactical_features("RUN1", {
        "home_recent": home, "away_recent": away,
    })
    interaction = next(x for x in result["features"]
                       if x["name"] == "home_set_piece_vs_away_vulnerability")
    assert interaction["value"] > 0
    assert interaction["sample_size"] == 5
    assert len(interaction["evidence_record_ids"]) == 2


def test_direct_transition_from_lead_to_trailing_counts_as_lost_lead():
    home = _rows("h", "home", 1, 2)
    home[0]["events"].append({
        "event_id": "h-0-opponent-goal", "minute": 80, "team_id": 2,
        "type": "goal", "mechanism": "cross", "score_home": 0, "score_away": 2,
        "score_state_before": "leading", "score_state_after": "trailing",
    })
    result = build_tactical_features("RUN1", {
        "home_recent": home, "away_recent": _rows("a", "away", 2, 1),
    })
    feature = next(x for x in result["features"]
                   if x["name"] == "goals_conceded_after_leading_per_match"
                   and x["feature_id"].startswith("tactical-home-"))
    assert feature["value"] == 0.2
    lost = next(x for x in result["features"]
                if x["name"] == "lead_lost_per_match"
                and x["feature_id"].startswith("tactical-home-"))
    assert lost["value"] == 0.2


def test_substitution_and_formation_change_are_counted_in_observed_score_state():
    home = _rows("h", "home", 1, 2)
    home[0]["events"].extend([
        {"event_id":"h-0-sub", "minute":75, "team_id":1, "type":"substitution",
         "score_home":0, "score_away":1, "player_in_id":"p-in", "player_out_id":"p-out"},
        {"event_id":"h-0-shape", "minute":78, "team_id":1, "type":"formation_change",
         "score_home":0, "score_away":1, "formation_from":"4-3-3", "formation_to":"3-4-3"},
    ])
    result = build_tactical_features("RUN1", {
        "home_recent":home, "away_recent":_rows("a","away",2,1),
    })
    sub = next(x for x in result["features"]
               if x["name"]=="substitutions_while_trailing_per_match"
               and x["feature_id"].startswith("tactical-home-"))
    tactical = next(x for x in result["features"]
                    if x["name"]=="tactical_changes_while_trailing_per_match"
                    and x["feature_id"].startswith("tactical-home-"))
    assert sub["value"] == 0.2
    assert tactical["value"] == 0.2


def test_head_to_head_is_analyzed_as_separate_provenance_bearing_evidence():
    h2h = []
    for i in range(2):
        h2h.append({
            "match_id":f"h2h-{i}", "match_utc":f"2026-11-{20-i:02d}T18:00:00Z",
            "home_team_id":1 if i == 0 else 2, "away_team_id":2 if i == 0 else 1,
            "source_id":f"h2h-src-{i}", "evidence_record_id":f"h2h-rec-{i}",
            "events_complete":True, "events":[
                {"event_id":f"h2h-{i}-1", "minute":35, "team_id":1,
                 "type":"shot", "mechanism":"set_piece", "score_home":0, "score_away":0},
                {"event_id":f"h2h-{i}-2", "minute":70, "team_id":2,
                 "type":"shot", "mechanism":"counterattack", "score_home":0, "score_away":1},
            ],
        })
    result = build_tactical_features("RUN1", {
        "home_recent":_rows("h","home",1,2), "away_recent":_rows("a","away",2,1),
        "head_to_head":h2h,
    })
    assert result["status"] == "VERIFIED_DERIVED"
    assert result["head_to_head_status"] == "VERIFIED_DERIVED"
    assert any(x["feature_id"].startswith("tactical-h2h-home-") for x in result["features"])


def test_missing_head_to_head_is_explicit_unknown_not_a_zero_feature():
    result = build_tactical_features("RUN1", {
        "home_recent":_rows("h","home",1,2), "away_recent":_rows("a","away",2,1),
    })
    assert result["head_to_head_status"] == "NOT_PROVIDED"
    assert not any("h2h" in x["feature_id"] for x in result["features"])
