from __future__ import annotations

from openfootball_global_dataset import FILE_COMPETITIONS, normalize_file, _season_start, acquire


def test_openfootball_file_codes_map_to_canonical_global_competitions():
    assert FILE_COMPETITIONS["en.3.json"] == "ENG_L1"
    assert FILE_COMPETITIONS["en.4.json"] == "ENG_L2"
    assert FILE_COMPETITIONS["it.2.json"] == "ITA_SERIE_B"
    assert FILE_COMPETITIONS["es.2.json"] == "ESP_SEGUNDA"
    assert FILE_COMPETITIONS["fr.2.json"] == "FRA_LIGUE2"
    assert FILE_COMPETITIONS["ar.1.json"] == "ARG_PRIMERA"
    assert FILE_COMPETITIONS["br.2.json"] == "BRA_SERIE_B"
    assert FILE_COMPETITIONS["mls.json"] == "USA_MLS"
    assert FILE_COMPETITIONS["uefa.cl.json"] == "UEFA_CHAMPIONS_LEAGUE"
    assert FILE_COMPETITIONS["copa.l.json"] == "CONMEBOL_LIBERTADORES"
    assert FILE_COMPETITIONS["at.cup.json"] == "AUT_DOMESTIC_CUP_FAMILY"
    assert FILE_COMPETITIONS["de.cup.json"] == "GER_DOMESTIC_CUP_FAMILY"


def test_normalization_preserves_public_domain_scores_and_date_only_limits():
    payload = {"name": "League Two 2025/26", "matches": [
        {"date": "2025-08-01", "team1": "Club A", "team2": "Club B",
         "score": {"ft": [2, 1], "ht": [1, 0]}, "round": "Matchday 1"},
        {"date": "2025-08-08", "team1": "Club C", "team2": "Club D", "score": {}},
    ]}
    got = normalize_file(
        payload, "2025-26/en.4.json", "ENG_L2", "2025-26",
        "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.4.json",
        "a" * 64,
    )
    assert got["match_count"] == 2
    assert got["finished_count"] == 1
    match = got["matches"][0]
    assert match["full_time_score"] == {"home": 2, "away": 1}
    assert match["half_time_score"] == {"home": 1, "away": 0}
    assert match["kickoff_precision"] == "DATE_ONLY"
    assert match["timezone_verified"] is False
    assert match["t10_eligible"] is False
    assert match["goal_timeline_status"] == "UNKNOWN_NO_GOAL_MINUTES"
    assert match["score_state_events_status"] == "UNKNOWN_NO_GOAL_SIDE_OR_MINUTE_DATA"
    assert match["source_license"] == "Public Domain"
    assert match["source_file_sha256"] == "a" * 64



def test_season_parser_and_source_precedence_prevent_duplicate_season_downloads(tmp_path):
    import json
    from unittest.mock import patch

    assert _season_start("2025-26") == 2025
    assert _season_start("2025") == 2025
    assert _season_start("unknown") is None

    dataset_report = tmp_path / "dataset-report.json"
    api_progress = tmp_path / "api-progress.json"
    dataset_report.write_text(json.dumps({
        "competitions": {"ENG_L2": {"2025": {"match_count": 400}}}
    }), encoding="utf-8")
    api_progress.write_text(json.dumps({
        "completed": {"ENG_L2:2024-25": {"status": "ACQUIRED", "match_count": 380}}
    }), encoding="utf-8")
    tree = {"tree": [
        {"type": "blob", "path": "2025-26/en.4.json"},
        {"type": "blob", "path": "2024-25/en.4.json"},
    ]}
    with patch("openfootball_global_dataset._get_bytes", return_value=json.dumps(tree).encode("utf-8")):
        report = acquire(tmp_path / "out", dataset_report, api_progress)
    assert report["competition_count"] == 0
    assert report["covered_by_other_sources"] == ["ENG_L2"]
    assert report["unmapped_target_competition_ids"] == sorted(
        set(FILE_COMPETITIONS.values()) - {"ENG_L2"}
    )
