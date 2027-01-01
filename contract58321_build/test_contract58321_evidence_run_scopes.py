from __future__ import annotations

import hashlib
import pytest

from contract58321_evidence import validate_match_evidence, EvidenceGateError


def _manifest(scope: str) -> dict:
    kickoff = "2027-01-06T12:00:00+00:00"
    digest = hashlib.sha256(b"real provider payload fixture").hexdigest()
    source = {
        "source_id": "provider:history",
        "url": "https://data.example-provider.org/matches",
        "retrieved_at": "2027-01-05T10:00:00+00:00",
        "published_at": "2027-01-04T10:00:00+00:00",
        "identity": "provider match history",
        "definition": "completed team match",
        "unit": "match",
        "payload_sha256": digest,
    }
    records = [
        {"record_id": "r-fixture", "source_id": source["source_id"], "field": "fixture_identity",
         "value": "fixture-1", "consumer": "native_score_core", "status": "REAL"},
        {"record_id": "r-form", "source_id": source["source_id"], "field": "team_form",
         "value": {"home": "form", "away": "form"}, "consumer": "scoring_conceding_pathways", "status": "REAL"},
    ]
    consumers = {
        "native_score_core": ["r-fixture"],
        "scoring_conceding_pathways": ["r-form"],
        "event_player_coach_bench_runtime": ["r-fixture"],
        "stateful_tactical_mc": ["r-form"],
    }
    def rows(prefix: str, venue: str):
        return [
            {"match_id": f"{prefix}-{i}", "source_id": source["source_id"],
             "opponent": f"Opponent {i}", "result": "W" if i % 2 else "D",
             "venue": venue, "date": f"2027-01-{i:02d}T12:00:00+00:00"}
            for i in range(5, 0, -1)
        ]
    recent = {}
    if scope == "RUN1":
        recent = {
            "home_team_all_venue": rows("h", "home"),
            "away_team_all_venue": rows("a", "away"),
        }
    elif scope == "RUN2L":
        recent = {
            "home_team_home": rows("hh", "home"),
            "away_team_away": rows("aa", "away"),
        }
    return {
        "mode": "REAL_MATCH",
        "fixture": {"home": "Home", "away": "Away", "competition": "League",
                    "venue": "Stadium", "kickoff_utc": kickoff},
        "sources": [source],
        "evidence_records": records,
        "recent_matches": recent,
        "engine_consumers": consumers,
    }


def test_run1_scope_does_not_require_or_expose_run2l_windows():
    result = validate_match_evidence(_manifest("RUN1"), run_scope="RUN1")
    assert result["status"] == "EVIDENCE_METADATA_GATE_PASSED"
    assert result["sample_quality"]["actual_counts"] == {
        "run1_home_all_venue": 5,
        "run1_away_all_venue": 5,
    }


def test_run2l_scope_does_not_require_or_expose_run1_windows():
    result = validate_match_evidence(_manifest("RUN2L"), run_scope="RUN2L")
    assert result["status"] == "EVIDENCE_METADATA_GATE_PASSED"
    assert result["sample_quality"]["actual_counts"] == {
        "run2l_home_home": 5,
        "run2l_away_away": 5,
    }


def test_legacy_both_scope_still_requires_all_four_windows():
    with pytest.raises(EvidenceGateError, match="home_team_all_venue"):
        validate_match_evidence(_manifest("RUN2L"))


def test_invalid_scope_is_rejected():
    with pytest.raises(EvidenceGateError, match="run_scope"):
        validate_match_evidence(_manifest("RUN1"), run_scope="RUN3")
