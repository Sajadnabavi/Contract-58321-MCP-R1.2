from contract58321_open_matchday_registry import resolve_open_matchday_folder


def test_requested_lower_league_aliases_resolve_to_published_competition_folders():
    expected = {
        "eng_third_tier": "ENG_3_league-one",
        "eng_fourth_tier": "ENG_4_league-two",
        "eng_fifth_tier": "ENG_5_national-league",
        "ita_serie_c_group_a": "ITA_3_serie-c-group-a",
        "ita_serie_c_group_b": "ITA_3_serie-c-group-b",
        "ita_serie_c_group_c": "ITA_3_serie-c-group-c",
        "por_liga_2": "POR_2_liga-portugal-2",
        "por_liga_3": "POR_3_liga-3",
        "esp_segunda": "ESP_2_segunda-division",
        "esp_primera_federacion_group_1": "ESP_3_primera-federacion-group-1",
        "fra_ligue_2": "FRA_2_ligue-2",
        "fra_ligue_3": "FRA_3_ligue-3",
        "tur_1_lig": "TUR_2_1-lig",
        "bra_serie_a": "BRA_1_serie-a",
        "bra_serie_b": "BRA_2_serie-b",
        "usa_mls": "USA_1_mls",
    }
    for alias, folder in expected.items():
        result = resolve_open_matchday_folder(alias)
        assert result["status"] == "RESOLVED"
        assert result["competition_folder"] == folder


def test_brazil_serie_c_is_reported_as_unavailable_not_mapped_to_another_tier():
    result = resolve_open_matchday_folder("bra_serie_c")
    assert result["status"] == "NOT_COVERED_BY_PROVIDER"
    assert result["competition_folder"] is None


def test_unknown_or_ambiguous_league_is_not_guessed():
    result = resolve_open_matchday_folder("italy-third-division")
    assert result["status"] == "UNKNOWN_LEAGUE_CODE"
    assert result["competition_folder"] is None


def test_explicit_folder_name_is_accepted():
    result = resolve_open_matchday_folder("ITA_3_serie-c-group-a")
    assert result["status"] == "DIRECT_FOLDER_ACCEPTED"
    assert result["competition_folder"] == "ITA_3_serie-c-group-a"
