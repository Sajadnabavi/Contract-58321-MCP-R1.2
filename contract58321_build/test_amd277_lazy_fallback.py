from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import contract58321_amd257_pipeline as pipeline


def _rows(prefix, venue, count=5):
    now = datetime.now(timezone.utc)
    return [{
        "match_id": f"{prefix}-{i}",
        "date": (now - timedelta(days=i + 1)).isoformat(),
        "venue": venue,
        "opponent": f"Opponent {i}",
        "goals_for": 1 + (i % 2),
        "goals_against": i % 2,
        "result": "W",
        "status": "REAL_PROVIDER_DATA",
    } for i in range(count)]


def test_historical_reconstruction_is_requested_only_after_direct_windows_are_short():
    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(minutes=30)).isoformat()
    snapshot = {
        "provider": "OpenLigaDB",
        "source_url": "https://api.openligadb.de/getmatchdata/test/2026",
        "retrieved_at_utc": now.isoformat(),
        "season": 2026,
        "matches": [],
    }
    direct_short = {
        "all_recent": _rows("direct", "home", 2),
        "home_recent": _rows("direct-home", "home", 2),
        "away_recent": [],
        "source": {"provider": "OpenLigaDB", "url": snapshot["source_url"],
                   "retrieved_at_utc": snapshot["retrieved_at_utc"]},
    }
    direct_away_short = {
        "all_recent": _rows("direct-away", "away", 2),
        "home_recent": [],
        "away_recent": _rows("direct-away-only", "away", 2),
        "source": direct_short["source"],
    }
    historical = dict(snapshot, season=2025,
                      source_url="https://api.openligadb.de/getmatchdata/test/2025")
    rebuilt = {
        "status": "EXECUTED_HISTORICAL_RECONSTRUCTION",
        "run1": {"home": _rows("r1h", "home"), "away": _rows("r1a", "away")},
        "run2l": {"home_home": _rows("r2h", "home"), "away_away": _rows("r2a", "away")},
        "consumed_match_ids": [f"r-{i}" for i in range(5)],
    }
    fake_pair = {
        "run1": {"distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20}, "selected": "1"},
        "run2l": {
            "distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20},
            "hard_zero": {"selected": "X",
                          "conditional": {"1": 0.0, "X": 0.6363636364, "2": 0.3636363636}},
        },
    }
    fake_mc = {"counts": {"1": 40, "X": 30, "2": 30}, "attempted": 100,
               "accepted": 100, "rejected": 0, "seed": 58321,
               "rng": "python.random.MT19937"}

    with patch.object(pipeline, "fetch_league_matches", return_value=snapshot), \
         patch.object(pipeline, "team_form",
                      side_effect=[direct_short, direct_away_short,
                                   direct_short, direct_away_short]), \
         patch.object(pipeline, "fetch_historical_league_seasons",
                      return_value={"provider": "OpenLigaDB", "status": "ACQUIRED",
                                    "snapshots": [snapshot, historical],
                                    "failures": [], "seasons_acquired": [2026, 2025]}) as fetch_history, \
         patch.object(pipeline, "reconstruct_from_historical_snapshots",
                      return_value=rebuilt) as reconstruct, \
         patch.object(pipeline, "execute_pair", return_value=fake_pair), \
         patch.object(pipeline, "monte_carlo", return_value=fake_mc):
        result = pipeline.run_pipeline(
            1, 2, kickoff, mc_samples=100, provider="openligadb",
            league_shortcut="test", season=2026,
        )

    fetch_history.assert_called_once()
    reconstruct.assert_called_once()
    assert result["amd277_historical_reconstruction"]["status"] == "EXECUTED_HISTORICAL_RECONSTRUCTION"
    assert result["status"] == "PARTIAL_EVIDENCE_UNRESOLVED"
    assert result["amd370_independence_audit"]["status"] == "BLOCKED_SHARED_HISTORICAL_RECONSTRUCTION"
    assert result["native_execution"]["status"] == "NOT_EXECUTED_MISSING_VERIFIED_INPUTS"
