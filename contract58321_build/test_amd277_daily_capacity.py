"""Synthetic isolation/throughput regression for the 30-fixture daily target.

This deliberately uses only deterministic local fixture records; it validates
per-request isolation and bounded workload, not upstream-provider or Render SLA.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import contract58321_amd257_pipeline as pipeline


def _snapshot(now):
    matches = []
    for fixture_index in range(30):
        home_id = 1000 + fixture_index
        away_id = 2000 + fixture_index
        for match_index in range(5):
            date = (now - timedelta(days=match_index + 1)).isoformat()
            matches.append({
                "match_id": f"h-{fixture_index}-{match_index}",
                "kickoff": date,
                "finished": True,
                "full_time_score": {"home": 1 + (match_index % 2), "away": match_index % 2},
                "home_team": {"id": home_id, "name": f"Home {fixture_index}"},
                "away_team": {"id": 50000 + fixture_index * 10 + match_index,
                              "name": f"Home opponent {fixture_index}-{match_index}"},
                "goals": [],
                "league_shortcut": "TST",
            })
            matches.append({
                "match_id": f"a-{fixture_index}-{match_index}",
                "kickoff": date,
                "finished": True,
                "full_time_score": {"home": match_index % 2, "away": 1 + (match_index % 2)},
                "home_team": {"id": 60000 + fixture_index * 10 + match_index,
                              "name": f"Away opponent {fixture_index}-{match_index}"},
                "away_team": {"id": away_id, "name": f"Away {fixture_index}"},
                "goals": [],
                "league_shortcut": "TST",
            })
    return {
        "provider": "OpenLigaDB",
        "source_url": "https://source.invalid/synthetic-capacity-fixtures",
        "retrieved_at_utc": now.isoformat(),
        "season": 2026,
        "matches": matches,
    }


def test_thirty_sequential_fixtures_keep_run_windows_independent():
    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(hours=1)).isoformat()
    snapshot = _snapshot(now)
    outputs = []

    with patch.object(pipeline, "fetch_league_matches", return_value=snapshot), \
         patch.object(pipeline, "train_both",
                      side_effect=pipeline.TrainingError("synthetic load test: no calibration registry")):
        for index in range(30):
            result = pipeline.run_pipeline(
                1000 + index, 2000 + index, kickoff,
                mc_samples=1000, provider="openligadb",
                league_shortcut="TST", season=2026,
            )
            outputs.append(result)

    assert len(outputs) == 30
    for index, result in enumerate(outputs):
        assert result["status"] == "EXECUTED_PARTIAL_RESULTS_ONLY"
        assert result["sample_quality"]["actual_counts"] == {
            "run1_home": 5, "run1_away": 5,
            "run2l_home_home": 5, "run2l_away_away": 5,
        }
        home_ids = {row["match_id"] for row in result["samples"]["run1_home_recent"]}
        away_ids = {row["match_id"] for row in result["samples"]["run1_away_recent"]}
        assert len(home_ids) == 5 and len(away_ids) == 5
        assert all(f"h-{index}-" in match_id for match_id in home_ids)
        assert all(f"a-{index}-" in match_id for match_id in away_ids)
