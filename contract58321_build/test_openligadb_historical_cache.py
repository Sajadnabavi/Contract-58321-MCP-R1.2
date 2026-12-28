from datetime import datetime, timezone
from unittest.mock import patch

import contract58321_openligadb as openligadb


def _snapshot(season):
    return {
        "provider": "OpenLigaDB",
        "source_url": f"https://api.openligadb.de/getmatchdata/cache-test/{season}",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "season": season,
        "matches": [],
    }


def test_historical_training_snapshots_are_cached_across_sequential_fixtures():
    current = _snapshot(2026)
    calls = []

    def fetch(league, season):
        calls.append(season)
        return _snapshot(season)

    with patch.object(openligadb, "fetch_league_matches", side_effect=fetch):
        first = openligadb.fetch_historical_league_seasons(
            "cache-test-2026", 2026, seasons_back=6, current_snapshot=current)
        second = openligadb.fetch_historical_league_seasons(
            "cache-test-2026", 2026, seasons_back=6, current_snapshot=current)

    assert len(calls) == 5
    assert first["cache_audit"]["cache_misses"] == [2021, 2022, 2023, 2024, 2025]
    assert second["cache_audit"]["cache_hits"] == [2021, 2022, 2023, 2024, 2025]
    assert second["seasons_acquired"] == [2021, 2022, 2023, 2024, 2025, 2026]
    assert second["snapshots"][-1]["retrieved_at_utc"] == current["retrieved_at_utc"]


def test_custom_fetcher_bypasses_cache_for_deterministic_reacquisition():
    current = _snapshot(2026)
    calls = []

    def fetch(league, season):
        calls.append(season)
        return _snapshot(season)

    result = openligadb.fetch_historical_league_seasons(
        "cache-test-custom", 2026, seasons_back=3,
        fetcher=fetch, current_snapshot=current)

    assert calls == [2024, 2025]
    assert result["cache_audit"]["enabled"] is False
    assert result["cache_audit"]["cache_hits"] == []

def test_thirty_sequential_fixtures_share_historical_training_cache_without_sharing_fixture_snapshots():
    calls = []

    def fetch(league, season):
        calls.append(season)
        return _snapshot(season)

    with patch.object(openligadb, "fetch_league_matches", side_effect=fetch):
        results = []
        for fixture_index in range(30):
            # Each fixture supplies its own freshly acquired current-season snapshot.
            current = _snapshot(2026)
            result = openligadb.fetch_historical_league_seasons(
                "cache-test-30-fixtures", 2026, seasons_back=6,
                current_snapshot=current)
            results.append(result)

    assert len(results) == 30
    assert len(calls) == 5
    assert results[0]["cache_audit"]["cache_misses"] == [2021, 2022, 2023, 2024, 2025]
    assert all(result["cache_audit"]["cache_hits"] == [2021, 2022, 2023, 2024, 2025]
               for result in results[1:])
    assert len({result["snapshots"][-1]["retrieved_at_utc"] for result in results}) == 30
