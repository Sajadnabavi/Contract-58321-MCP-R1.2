"""Explicit aliases for the public Open-Matchday competition registry.

Aliases are intentionally explicit: ambiguous labels are not guessed.
"""
from __future__ import annotations

import re
from typing import Any

FOLDER_RE = re.compile(r"^[A-Z0-9]+_[A-Z0-9]+_[a-z0-9-]+$")

OPEN_MATCHDAY_FOLDERS = {
    # England
    "eng_premier": "ENG_1_premier-league",
    "eng_championship": "ENG_2_championship",
    "eng_league_one": "ENG_3_league-one",
    "eng_league_two": "ENG_4_league-two",
    "eng_third_tier": "ENG_3_league-one",
    "eng_fourth_tier": "ENG_4_league-two",
    "eng_fifth_tier": "ENG_5_national-league",
    "eng_national_league": "ENG_5_national-league",
    # Spain
    "esp_la_liga": "ESP_1_la-liga",
    "esp_segunda": "ESP_2_segunda-division",
    "esp_primera_federacion_group_1": "ESP_3_primera-federacion-group-1",
    "esp_primera_federacion_group_2": "ESP_3_primera-federacion-group-2",
    "esp_segunda_federacion_group_1": "ESP_4_segunda-federacion-group-1",
    "esp_segunda_federacion_group_2": "ESP_4_segunda-federacion-group-2",
    "esp_segunda_federacion_group_3": "ESP_4_segunda-federacion-group-3",
    "esp_segunda_federacion_group_4": "ESP_4_segunda-federacion-group-4",
    "esp_segunda_federacion_group_5": "ESP_4_segunda-federacion-group-5",
    # Italy
    "ita_serie_a": "ITA_1_serie-a",
    "ita_serie_b": "ITA_2_serie-b",
    "ita_serie_c_group_a": "ITA_3_serie-c-group-a",
    "ita_serie_c_group_b": "ITA_3_serie-c-group-b",
    "ita_serie_c_group_c": "ITA_3_serie-c-group-c",
    # Portugal
    "por_primeira_liga": "POR_1_primeira-liga",
    "por_liga_2": "POR_2_liga-portugal-2",
    "por_liga_3": "POR_3_liga-3",
    # France
    "fra_ligue_1": "FRA_1_ligue-1",
    "fra_ligue_2": "FRA_2_ligue-2",
    "fra_ligue_3": "FRA_3_ligue-3",
    # Turkey
    "tur_super_lig": "TUR_1_super-lig",
    "tur_1_lig": "TUR_2_1-lig",
    # Brazil (Serie C is not listed by this provider)
    "bra_serie_a": "BRA_1_serie-a",
    "bra_serie_b": "BRA_2_serie-b",
    # United States
    "usa_mls": "USA_1_mls",
    # Germany
    "ger_bundesliga": "GER_1_bundesliga",
    "ger_2_bundesliga": "GER_2_2-bundesliga",
    "ger_3_liga": "GER_3_3-liga",
    # Other supported top divisions
    "ned_eredivisie": "NED_1_eredivisie",
    "bel_pro_league": "BEL_1_pro-league",
    "sco_premiership": "SCO_1_premiership",
}


def resolve_open_matchday_folder(league_code: str) -> dict[str, Any]:
    """Resolve an explicit league alias or a syntactically valid folder name."""
    if not isinstance(league_code, str) or not league_code.strip():
        return {"status": "UNKNOWN_LEAGUE_CODE", "competition_folder": None}
    key = league_code.strip().lower()
    if key in OPEN_MATCHDAY_FOLDERS:
        return {
            "status": "RESOLVED",
            "league_code": key,
            "competition_folder": OPEN_MATCHDAY_FOLDERS[key],
            "provider": "Open-Matchday",
        }
    if FOLDER_RE.fullmatch(league_code.strip()):
        return {
            "status": "DIRECT_FOLDER_ACCEPTED",
            "league_code": key,
            "competition_folder": league_code.strip(),
            "provider": "Open-Matchday",
        }
    if key in {"bra_serie_c", "brazil_serie_c", "br3"}:
        return {
            "status": "NOT_COVERED_BY_PROVIDER",
            "league_code": key,
            "competition_folder": None,
            "reason": "Open-Matchday registry does not currently list Brazil Serie C.",
        }
    return {
        "status": "UNKNOWN_LEAGUE_CODE",
        "league_code": key,
        "competition_folder": None,
        "known_aliases": sorted(OPEN_MATCHDAY_FOLDERS),
    }
