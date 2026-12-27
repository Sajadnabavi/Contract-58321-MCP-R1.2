from __future__ import annotations

from openfootball_world_competitions import CODE_TO_COMPETITION, normalize_txt


def test_world_source_codes_cover_requested_african_and_regional_competitions():
    assert CODE_TO_COMPETITION["cm1"] == "CMR_ELITE1"
    assert CODE_TO_COMPETITION["ng1"] == "NGA_PREMIER"
    assert CODE_TO_COMPETITION["ng2"] == "NGA_SECOND"
    assert CODE_TO_COMPETITION["za1"] == "RSA_PREMIERSHIP"
    assert CODE_TO_COMPETITION["cr1"] == "CRC_PRIMERA"
    assert CODE_TO_COMPETITION["mx2expansion"] == "MEX_LIGA_EXPANSION"
    assert CODE_TO_COMPETITION["cafcl"] == "CAF_CHAMPIONS_LEAGUE"
    assert CODE_TO_COMPETITION["afl"] == "AFRICAN_FOOTBALL_LEAGUE"
    assert CODE_TO_COMPETITION["concacafcl"] == "CONCACAF_CHAMPIONS_CUP"


def test_world_txt_import_retains_scorer_event_evidence_and_day_level_limit():
    content = """= Nigeria Premier Football League
▪ Matchday 1
2024-08-01
Club A 2-1 (1-0) Club B
(12' A. Player, 88' A. Player; 55' B. Player)
"""
    result = normalize_txt(
        content, "africa/nigeria/2024-25_ng1.txt", "NGA_PREMIER", "ng1",
        "2024-25", "https://raw.githubusercontent.com/openfootball/world/master/africa/nigeria/2024-25_ng1.txt",
        "c" * 64,
    )
    match = result["matches"][0]
    assert match["competition_id"] == "NGA_PREMIER"
    assert match["kickoff_precision"] == "DATE_ONLY"
    assert match["t10_eligible"] is False
    assert match["source_provider"] == "OpenFootballWorldTXT"
    assert match["source_license"] == "Public Domain"
    assert match["source_file_sha256"] == "c" * 64
    assert match["team_identity_status"].startswith("COMPETITION_SCOPED")
    assert match["goal_timeline_status"] == "COMPLETE"
    assert match["goal_minutes"] == [12, 55, 88]
    assert result["match_count"] == 1
