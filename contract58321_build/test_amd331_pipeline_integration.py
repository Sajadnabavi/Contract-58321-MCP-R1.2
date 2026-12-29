from datetime import datetime, timedelta, timezone

from contract58321_amd257_pipeline import run_pipeline_by_names


KICKOFF = "2027-01-08T19:30:00+00:00"
BEFORE = "2026-12-30T00:00:00+00:00"


def _proof():
    return {
        "status": "VERIFIED_OFFICIAL_BVB_AND_BUNDESLIGA",
        "kickoff_utc": KICKOFF,
        "t10_utc": "2027-01-08T19:20:00+00:00",
        "t10_local": "2027-01-08T20:20:00+01:00",
        "timezone_id": "Europe/Berlin",
        "timezone_abbreviation": "CET",
        "stadium": "SIGNAL IDUNA PARK",
        "stadium_city": "Dortmund",
        "source_retrievals_before_t10": True,
        "source_sha256": {"bvb_news":"a"*64,"bvb_stadium":"b"*64,"bundesliga":"c"*64},
    }


def _snapshot():
    return {
        "provider": "OpenLigaDB",
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": BEFORE,
        "payload_sha256": "d"*64,
        "payload_size_bytes": 100,
        "season": 2026,
        "matches": [{
            "match_id": 901,
            "kickoff": KICKOFF,
            "timezone_id": "Europe/Berlin",
            "league": "Bundesliga",
            "home_team": {"id": 10, "name": "Borussia Dortmund"},
            "away_team": {"id": 20, "name": "1. FSV Mainz 05"},
            "finished": False,
            "full_time_score": None,
        }]
    }


def _form(snapshot, team_id, kickoff):
    venue = "home" if team_id == 10 else "away"
    rows = [{
        "goals_for": 2 if venue == "home" else 1,
        "goals_against": 1 if venue == "home" else 2,
        "venue": venue,
        "match_id": f"{team_id}-{i}",
        "date": f"2026-12-{20-i:02d}",
        "opponent": f"Opponent {i}",
        "result": "W",
        "status": "REAL_PROVIDER_DATA",
    } for i in range(1,6)]
    return {
        "team_id": team_id,
        "all_recent": rows,
        "home_recent": rows if venue == "home" else [],
        "away_recent": rows if venue == "away" else [],
        "source": {"provider":"OpenLigaDB","url":snapshot["source_url"],"retrieved_at_utc":snapshot["retrieved_at_utc"]},
    }


def test_named_pipeline_promotes_t10_only_with_official_proof_and_five_fresh_hashed_captures(monkeypatch):
    import contract58321_amd257_pipeline as pipeline

    snapshot = _snapshot()
    monkeypatch.setattr(pipeline, "fetch_league_matches", lambda *a, **k: dict(snapshot))
    monkeypatch.setattr(pipeline, "fetch_historical_league_seasons", lambda *a, **k: {
        "provider":"OpenLigaDB","status":"ACQUIRED","snapshots":[dict(snapshot)],
        "failures":[],"seasons_acquired":[2026]
    })
    monkeypatch.setattr(pipeline, "team_form", _form)
    monkeypatch.setattr(pipeline, "normalize_openligadb_matches", lambda *a, **k: [])
    monkeypatch.setattr(pipeline, "build_training_rows", lambda *a, **k: {"RUN1":[],"RUN2L":[]})
    monkeypatch.setattr(pipeline, "train_both", lambda *a, **k: {
        "run1":{"status":"BLOCKED_INSUFFICIENT_CHRONOLOGICAL_DATA","registry":[]},
        "run2l":{"status":"BLOCKED_INSUFFICIENT_CHRONOLOGICAL_DATA","registry":[]},
    })
    monkeypatch.setattr(pipeline, "execute_pair", lambda *a, **k: {
        "run1":{"selected":"1"},
        "run2l":{"distribution":{"p1":0.4,"px":0.35,"p2":0.25},
                 "hard_zero":{"selected":"X","conditional":{"1":0.0,"X":0.6,"2":0.4}}},
    })
    monkeypatch.setattr(pipeline, "monte_carlo", lambda *a, **k: {
        "counts":{"1":40,"X":35,"2":25},"attempted":100,"accepted":100,
        "rejected":0,"seed":58321,"rng":"python.random.MT19937",
    })

    result = run_pipeline_by_names(
        "Borussia Dortmund","1. FSV Mainz 05","bl1",2026,
        kickoff_utc=KICKOFF,mc_samples=100,allow_partial_non_t10=False,
        stadium_timezone_proof=_proof(),
    )

    assert result["t10_capture_manifest"]["status"] == "VERIFIED_PRE_T10"
    assert result["not_observed"]["exact_stadium_t10_capture"] == "VERIFIED_PRE_T10"
    assert result["t10_cutoff_utc"] == "2027-01-08T19:20:00+00:00"
    assert result["t10_cutoff_local"] == "2027-01-08T20:20:00+01:00"
    run_entries = [x for x in result["t10_capture_manifest"]["snapshot_manifest"] if x["run_id"] in ("RUN1","RUN2L")]
    assert len(run_entries) == 4
    assert len({x["acquisition_id"] for x in run_entries}) == 4
    assert all(x["fresh_acquisition"] and x["digest_valid"] and x["before_t10_cutoff"] for x in run_entries)
    assert result["contract_release_gate"]["status"] == "BLOCKED_PARTIAL_BASELINE"
