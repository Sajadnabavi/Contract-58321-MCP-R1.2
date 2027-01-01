from contract58321_evidence import EvidenceGateError, validate_match_evidence


def _manifest(count=4):
    source_id = "source-real"
    records = [
        {"record_id": "fixture-record", "source_id": source_id,
         "field": "fixture_identity", "status": "REAL", "value": "Fixture A-B",
         "consumer": "native_score_core"},
        {"record_id": "form-record", "source_id": source_id,
         "field": "team_form", "status": "REAL", "value": {"home": "WDL", "away": "DLW"},
         "consumer": "native_score_core"},
    ]

    def rows(prefix, venue):
        return [{
            "match_id": f"{prefix}-{i}", "source_id": source_id,
            "opponent": f"Opponent {i}", "result": "W",
            "venue": venue, "date": f"2026-12-{20-i:02d}T12:00:00Z",
        } for i in range(count)]

    return {
        "mode": "REAL_MATCH",
        "fixture": {
            "home": "Home FC", "away": "Away FC", "competition": "Test League",
            "venue": "Test Stadium", "kickoff_utc": "2027-01-01T20:00:00Z",
        },
        "sources": [{
            "source_id": source_id, "url": "https://www.uefa.com/",
            "retrieved_at": "2026-12-27T10:00:00Z",
            "published_at": "2026-12-27T09:00:00Z",
            "identity": "Historical match results", "definition": "Full-time results",
            "unit": "match", "payload_sha256": "a" * 64,
        }],
        "evidence_records": records,
        "recent_matches": {
            "home_team_all_venue": rows("r1h", "home"),
            "away_team_all_venue": rows("r1a", "away"),
            "home_team_home": rows("r2h", "home"),
            "away_team_away": rows("r2a", "away"),
        },
        "engine_consumers": {
            "native_score_core": ["fixture-record", "form-record"],
            "scoring_conceding_pathways": ["fixture-record", "form-record"],
            "event_player_coach_bench_runtime": ["fixture-record", "form-record"],
            "stateful_tactical_mc": ["fixture-record", "form-record"],
        },
    }


def test_each_required_window_rejects_one_to_four_matches_independently():
    import pytest
    for window in (
        "home_team_all_venue", "away_team_all_venue",
        "home_team_home", "away_team_away",
    ):
        for count in range(1, 5):
            manifest = _manifest(count=5)
            manifest["recent_matches"][window] = manifest["recent_matches"][window][:count]
            with pytest.raises(EvidenceGateError, match=f"{window}: requires at least five"):
                validate_match_evidence(manifest)


def test_five_match_windows_pass_sample_gate_and_optional_fields_stay_unknown():
    result = validate_match_evidence(_manifest(count=5))
    assert result["status"] == "EVIDENCE_METADATA_GATE_PASSED"
    assert result["sample_quality"]["actual_counts"] == {
        "run1_home_all_venue": 5, "run1_away_all_venue": 5,
        "run2l_home_home": 5, "run2l_away_away": 5,
    }
    assert result["sample_quality"]["status"] == "TARGET_MET"
    assert "lineups_availability" in result["missing_optional_fields"]
    assert "coach_tactics" in result["missing_optional_fields"]
    assert result["optional_missing_policy"].startswith("UNKNOWN_NOT_ZERO")

def test_zero_match_window_is_rejected_not_padded():
    manifest = _manifest(count=0)
    with __import__("pytest").raises(EvidenceGateError, match="at least five independently verified matches"):
        validate_match_evidence(manifest)
