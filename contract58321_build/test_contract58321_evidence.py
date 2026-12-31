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
        "run_independence": {
            "status": "FOUR_SEPARATE_API_HISTORY_REQUESTS_VERIFIED",
            "run2l_not_derived_from_run1": True,
            "acquisition_ids": {
                "run1_home_all_venue": "acq-r1-home",
                "run1_away_all_venue": "acq-r1-away",
                "run2l_home_home": "acq-r2-home",
                "run2l_away_away": "acq-r2-away",
            },
        },
        "engine_consumers": {
            "native_score_core": ["fixture-record", "form-record"],
            "scoring_conceding_pathways": ["fixture-record", "form-record"],
            "event_player_coach_bench_runtime": ["fixture-record", "form-record"],
            "stateful_tactical_mc": ["fixture-record", "form-record"],
        },
    }


def test_one_to_four_real_matches_are_rejected_for_forecast_execution():
    manifest = _manifest(count=3)
    for index, field in enumerate(("lineups_availability", "player_roles_minutes",
                                   "coach_tactics", "match_state_pathways"), start=2):
        manifest["evidence_records"].append({
            "record_id": f"context-{index}", "source_id": "source-real",
            "field": field, "status": "REAL", "value": {"observed": True},
            "consumer": "event_player_coach_bench_runtime",
        })
    with __import__("pytest").raises(EvidenceGateError, match="at least five"):
        validate_match_evidence(manifest)


def test_five_real_matches_and_all_mandatory_context_fields_are_required():
    manifest = _manifest(count=5)
    for index, field in enumerate(("lineups_availability", "player_roles_minutes",
                                   "coach_tactics", "match_state_pathways"), start=2):
        manifest["evidence_records"].append({
            "record_id": f"context-{index}", "source_id": "source-real",
            "field": field, "status": "REAL", "value": {"observed": True},
            "consumer": "event_player_coach_bench_runtime",
        })
    cutoff = "2027-01-01T19:50:00Z"
    manifest["t10_snapshot"] = {
        "captured_at": cutoff, "captured_at_local": "2027-01-01T20:50:00+01:00",
        "timezone": "Europe/Amsterdam", "snapshot_id": "t10-fixture",
        "source_ids": ["source-real"], "payload_sha256": ["a" * 64],
    }
    result = validate_match_evidence(manifest)
    assert result["status"] == "EVIDENCE_METADATA_GATE_PASSED"
    assert result["sample_quality"]["status"] == "TARGET_MET"
    assert result["t10_status"] == "VERIFIED_EXACT_T10"
    assert result["run_independence_status"] == "CALLER_SUPPLIED_METADATA_ONLY_NOT_SERVER_AUTHENTICATED"


def test_missing_exact_t10_is_rejected():
    manifest = _manifest(count=5)
    for index, field in enumerate(("lineups_availability", "player_roles_minutes",
                                   "coach_tactics", "match_state_pathways"), start=2):
        manifest["evidence_records"].append({
            "record_id": f"context-{index}", "source_id": "source-real",
            "field": field, "status": "REAL", "value": {"observed": True},
            "consumer": "event_player_coach_bench_runtime",
        })
    with __import__("pytest").raises(EvidenceGateError, match="T-10 snapshot is mandatory"):
        validate_match_evidence(manifest)


def test_run2l_reuse_of_run1_acquisition_is_rejected():
    manifest = _manifest(count=5)
    for index, field in enumerate(("lineups_availability", "player_roles_minutes",
                                   "coach_tactics", "match_state_pathways"), start=2):
        manifest["evidence_records"].append({
            "record_id": f"context-{index}", "source_id": "source-real",
            "field": field, "status": "REAL", "value": {"observed": True},
            "consumer": "event_player_coach_bench_runtime",
        })
    manifest["t10_snapshot"] = {
        "captured_at": "2027-01-01T19:50:00Z",
        "captured_at_local": "2027-01-01T20:50:00+01:00",
        "timezone": "Europe/Amsterdam", "snapshot_id": "t10-fixture",
        "source_ids": ["source-real"], "payload_sha256": ["a" * 64],
    }
    manifest["run_independence"]["acquisition_ids"]["run2l_away_away"] = "acq-r1-home"
    with __import__("pytest").raises(EvidenceGateError, match="independence"):
        validate_match_evidence(manifest)


def test_run2l_requires_explicit_independent_acquisition_proof():
    manifest = _manifest(count=5)
    for index, field in enumerate(("lineups_availability", "player_roles_minutes",
                                   "coach_tactics", "match_state_pathways"), start=2):
        manifest["evidence_records"].append({
            "record_id": f"context-{index}", "source_id": "source-real",
            "field": field, "status": "REAL", "value": {"observed": True},
            "consumer": "event_player_coach_bench_runtime",
        })
    manifest["t10_snapshot"] = {
        "captured_at": "2027-01-01T19:50:00Z",
        "captured_at_local": "2027-01-01T20:50:00+01:00",
        "timezone": "Europe/Amsterdam", "snapshot_id": "t10-fixture",
        "source_ids": ["source-real"], "payload_sha256": ["a" * 64],
    }
    manifest.pop("run_independence")
    with __import__("pytest").raises(EvidenceGateError, match="independence"):
        validate_match_evidence(manifest)


def test_zero_match_window_is_rejected_not_padded():
    manifest = _manifest(count=0)
    for index, field in enumerate(("lineups_availability", "player_roles_minutes",
                                   "coach_tactics", "match_state_pathways"), start=2):
        manifest["evidence_records"].append({
            "record_id": f"context-{index}", "source_id": "source-real",
            "field": field, "status": "REAL", "value": {"observed": True},
            "consumer": "event_player_coach_bench_runtime",
        })
    with __import__("pytest").raises(EvidenceGateError, match="at least five"):
        validate_match_evidence(manifest)
