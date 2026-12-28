from contract58321_mcp_server import _resolve_final_reconstruction_target


def test_final_fallback_resolves_registered_league_and_verified_season():
    target = _resolve_final_reconstruction_target(
        {"league_code": "ita_serie_c_group_a"},
        {"competition": {"season": 2026}},
    )
    assert target["competition_folder"] == "ITA_3_serie-c-group-a"
    assert target["season_code"] == "2026"
    assert target["resolution"]["status"] == "RESOLVED"


def test_final_fallback_accepts_explicit_folder_without_fuzzy_guessing():
    target = _resolve_final_reconstruction_target(
        {"competition_folder": "ENG_2_championship"},
        {"competition": {"season": 2025}},
    )
    assert target["competition_folder"] == "ENG_2_championship"
    assert target["season_code"] == "2025"
    assert target["resolution"]["status"] == "DIRECT_FOLDER_ACCEPTED"


def test_unmapped_league_stays_unavailable_instead_of_guessing():
    target = _resolve_final_reconstruction_target(
        {"league_code": "bra_serie_c"},
        {"competition": {"season": 2026}},
    )
    assert target["competition_folder"] is None
    assert target["season_code"] == "2026"
    assert target["resolution"]["status"] == "NOT_COVERED_BY_PROVIDER"


def test_missing_mapping_and_season_are_explicit():
    target = _resolve_final_reconstruction_target({}, {})
    assert target["competition_folder"] is None
    assert target["season_code"] is None
    assert target["resolution"]["status"] == "EXPLICIT_MAPPING_NOT_SUPPLIED"

from contract58321_mcp_server import _history_windows_target_met


def test_primary_history_only_skips_fallback_when_all_four_windows_have_five_rows():
    keys = ("run1_home_all_venue", "run1_away_all_venue",
            "run2l_home_home", "run2l_away_away")
    complete = {
        "windows": {key: {"count": 5} for key in keys},
        "run_independence": {
            "status": "FOUR_SEPARATE_API_HISTORY_REQUESTS_VERIFIED",
            "run2l_not_derived_from_run1": True,
            "acquisition_ids": {
                "run1_home_all_venue": "r1-home", "run1_away_all_venue": "r1-away",
                "run2l_home_home": "r2-home", "run2l_away_away": "r2-away",
            },
        },
    }
    assert _history_windows_target_met(complete) is True
    complete["windows"]["run2l_away_away"]["count"] = 4
    assert _history_windows_target_met(complete) is False


def test_unknown_or_missing_history_windows_do_not_satisfy_target():
    assert _history_windows_target_met({}) is False
    assert _history_windows_target_met({"windows": {
        "run1_home_all_venue": {"count": 5},
        "run1_away_all_venue": {"count": 5},
        "run2l_home_home": {"count": 5},
        "run2l_away_away": {"count": None},
    }}) is False
