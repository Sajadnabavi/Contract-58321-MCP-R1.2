from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from multi_region_competition_sources import (
    _normalize, _score, _queue_sort_key, PRIORITY_COMPETITION_IDS, acquire_batch, discover,
)


def test_discovery_requires_exact_name_and_country():
    catalog = {"competitions": [
        {"competition_id": "ITA-B", "name": "Serie B", "region": "Italy",
         "competition_type": "DOMESTIC_LEAGUE", "provider_aliases": ["Serie B"]},
    ]}
    payload = {"leagues": [
        {"league": 1, "name": "Serie B", "country": "Italy", "seasons": [2025]},
        {"league": 2, "name": "Serie B", "country": "Brazil", "seasons": [2025]},
        {"league": 3, "name": "Serie B", "seasons": [2025]},
    ]}
    result = discover(catalog, payload)["competitions"]["ITA-B"]
    assert result["status"] == "UNIQUE_CANDIDATE"
    assert result["candidates"][0]["league"] == 1


def test_discovery_preserves_ambiguity_instead_of_guessing():
    catalog = {"competitions": [
        {"competition_id": "ENG-L2", "name": "League Two", "region": "England",
         "competition_type": "DOMESTIC_LEAGUE", "provider_aliases": ["League Two"]},
    ]}
    payload = {"leagues": [
        {"league": 1, "name": "League Two", "country": "England", "seasons": ["2025-2026"]},
        {"league": 2, "name": "League Two", "country": "England", "seasons": [2024]},
    ]}
    result = discover(catalog, payload)["competitions"]["ENG-L2"]
    assert result["status"] == "AMBIGUOUS_CANDIDATES"
    assert len(result["candidates"]) == 2


def test_score_parser_rejects_negative_and_unknown():
    assert _score({"home": 2, "away": 1}) == {"home": 2, "away": 1}
    assert _score("2-0") == {"home": 2, "away": 0}
    assert _score("-1:0") is None
    assert _score("unknown") is None


def test_normalization_does_not_promote_synthetic_identity_or_timezone():
    competition = {"competition_id": "ITA-B", "name": "Serie B",
                   "competition_type": "DOMESTIC_LEAGUE"}
    entry = {"league": 17, "name": "Serie B", "url": "https://provider.example/serie-b"}
    payload = {"matches": [
        {"id": 99, "kickoff_utc": "2025-08-01T18:30:00Z",
         "homeTeam": "Club A", "awayTeam": "Club B", "score": "2:1",
         "ht_result": "1:0", "first_goal_time": 12},
        {"date": "2025-08-02", "time": "18:30", "homeTeam": "Club C",
         "awayTeam": "Club D", "score": "0:0"},
    ]}
    got = _normalize(payload, competition, entry, "2025-2026")
    assert got["match_count"] == 1
    assert got["rejected_rows"]["missing_or_invalid_kickoff"] == 1
    first = got["matches"][0]
    assert first["source_match_id"] == "99"
    assert first["provider_season"] == "2025-2026"
    assert first["team_identity_status"].startswith("NAME_DERIVED")
    assert first["stadium_timezone_verified"] is False
    assert first["t10_eligible"] is False
    assert first["source_license"].startswith("PERSONAL_RESEARCH_USE")
    assert first["half_time_score"] == {"home": 1, "away": 0}
    assert first["first_goal_minute"] == 12
    assert first["goal_timeline_status"] == "PARTIAL_FIRST_GOAL_ONLY"
    assert first["source_attribution"] == "Data by football-charts.com"
    assert first["kickoff"].endswith("+00:00")
    assert got["source_terms_status"].startswith("PERSONAL_RESEARCH_ONLY")


def test_failed_acquisition_is_retryable_and_daily_limit_persists(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    progress_path = tmp_path / "progress.json"
    catalog_path.write_text(json.dumps({"competitions": [
        {"competition_id": "ENG-L2", "name": "League Two", "region": "England",
         "competition_type": "DOMESTIC_LEAGUE", "provider_aliases": ["League Two"]},
    ]}), encoding="utf-8")
    payload = {"leagues": [
        {"league": 1, "name": "League Two", "country": "England", "seasons": ["2025-2026"]},
    ]}
    with patch("multi_region_competition_sources._get", side_effect=[payload, RuntimeError("offline")]):
        result = acquire_batch(catalog_path, tmp_path, progress_path, budget=1)
    assert result["attempted"][0]["status"] == "ERROR"
    saved = json.loads(progress_path.read_text(encoding="utf-8"))
    assert saved["completed"]["ENG-L2:2025-2026"]["status"] == "ACQUISITION_ERROR_RETRY_PENDING"
    assert saved["daily_requests_used_today"] == 2



def test_successful_autumn_spring_acquisition_uses_full_season_and_clears_pending(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    progress_path = tmp_path / "progress.json"
    catalog_path.write_text(json.dumps({"competitions": [
        {"competition_id": "ENG-L2", "name": "League Two", "region": "England",
         "competition_type": "DOMESTIC_LEAGUE", "provider_aliases": ["League Two"]},
    ]}), encoding="utf-8")
    league_payload = {"leagues": [
        {"league": "eng2", "name": "League Two", "country": "England",
         "seasons": ["2025-2026"]},
    ]}
    results_payload = {"matches": [
        {"id": 7, "kickoff_utc": "2025-08-01T14:00:00Z",
         "homeTeam": "Club A", "awayTeam": "Club B", "score": "1:0"},
    ], "attribution": "Data by football-charts.com"}
    with patch("multi_region_competition_sources._get", side_effect=[league_payload, results_payload]) as mocked_get:
        with patch("multi_region_competition_sources.time.sleep"):
            result = acquire_batch(catalog_path, tmp_path, progress_path, budget=1)
    assert mocked_get.call_args_list[1].args[0].endswith("season=2025-2026")
    assert result["attempted"][0]["status"] == "ACQUIRED"
    assert result["pending_count"] == 0
    saved = json.loads(progress_path.read_text(encoding="utf-8"))
    assert saved["completed"]["ENG-L2:2025-2026"]["status"] == "ACQUIRED"



def test_api_rate_limit_stops_batch_after_first_limited_result(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    progress_path = tmp_path / "progress.json"
    catalog_path.write_text(json.dumps({"competitions": [
        {"competition_id": "ENG-L2", "name": "League Two", "region": "England",
         "competition_type": "DOMESTIC_LEAGUE", "provider_aliases": ["League Two"]},
    ]}), encoding="utf-8")
    league_payload = {"leagues": [
        {"league": "eng2", "name": "League Two", "country": "England",
         "seasons": ["2025-2026", "2024-2025", "2023-2024"]},
    ]}
    with patch("multi_region_competition_sources._get", side_effect=[league_payload, RuntimeError("HTTP_429:rate limited")]) as mocked_get:
        with patch("multi_region_competition_sources.time.sleep"):
            result = acquire_batch(catalog_path, tmp_path, progress_path, budget=5)
    assert mocked_get.call_count == 2
    assert result["status"] == "PROVIDER_RATE_LIMITED_RETRY_PENDING"
    assert result["pending_count"] == 3
    saved = json.loads(progress_path.read_text(encoding="utf-8"))
    assert saved["daily_requests_used_today"] == 2
    assert saved["stop_reason"] == "PROVIDER_RATE_LIMITED_RETRY_PENDING"


def test_api_budget_prioritizes_requested_lower_tier_competitions_before_optional_scopes():
    rows = [
        ("ALG_L1", {}, "2026-2027", "ALG_L1:2026-2027"),
        ("BRA_SERIE_A", {}, "2025-2026", "BRA_SERIE_A:2025-2026"),
        ("ENG_L1", {}, "2025-2026", "ENG_L1:2025-2026"),
        ("ENG_L1", {}, "2026-2027", "ENG_L1:2026-2027"),
        ("USA_MLS", {}, "2026", "USA_MLS:2026"),
    ]
    ordered = sorted(rows, key=_queue_sort_key)
    assert [row[0] for row in ordered] == ["ENG_L1", "ENG_L1", "BRA_SERIE_A", "USA_MLS", "ALG_L1"]
    assert ordered[0][2] == "2026-2027"
    assert ordered[1][2] == "2025-2026"
    assert PRIORITY_COMPETITION_IDS.index("USA_MLS") < len(PRIORITY_COMPETITION_IDS)
