from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from contract58321_draw_state import DrawStateError
from contract58321_draw_state_bridge import build_dual_run_draw_configs


def _rows(prefix, venue):
    now = datetime(2026, 12, 27, tzinfo=timezone.utc)
    team, opponent = (10, 20) if venue == "home" else (20, 10)
    out = []
    for i in range(5):
        mid = f"{prefix}-{i}"
        out.append({
            "match_id": mid,
            "match_utc": (now - timedelta(days=i + 1)).isoformat(),
            "source_id": f"src-{mid}",
            "source_url": f"https://provider.test/{mid}",
            "evidence_record_id": f"rec-{mid}",
            "team_id": team,
            "opponent_team_id": opponent,
            "team_is_home": venue == "home",
            "venue": venue,
            "events_complete": True,
            "match_duration_minutes": 95,
            "events": [
                {"event_id": f"{mid}-1", "minute": 10, "type": "goal", "team_id": opponent,
                 "score_state_before": "level", "score_state_after": "trailing"},
                {"event_id": f"{mid}-2", "minute": 30, "type": "shot", "team_id": team,
                 "score_state_before": "trailing"},
                {"event_id": f"{mid}-3", "minute": 80, "type": "goal", "team_id": team,
                 "score_state_before": "trailing", "score_state_after": "level"},
                {"event_id": f"{mid}-4", "minute": 85, "type": "goal", "team_id": team,
                 "score_state_before": "level", "score_state_after": "leading"},
                {"event_id": f"{mid}-5", "minute": 90, "type": "goal", "team_id": opponent,
                 "score_state_before": "leading", "score_state_after": "level"},
            ],
        })
    return out


def _calibration_payload(run):
    rows = [{
        "match_id": f"{run}-holdout-{i}",
        "kickoff_utc": (datetime(2025, 1, 2, tzinfo=timezone.utc) + timedelta(days=i)).isoformat(),
        "actual_draw": i % 2 == 0,
        "baseline_probability": 0.2,
        "model_probability": 0.5,
    } for i in range(100)]
    return {
        "schema": "AMD288_DRAW_CALIBRATION_HOLDOUT_V1",
        "run_id": run,
        "validation_id": f"holdout-{run}",
        "training_end_utc": "2025-01-01T00:00:00+00:00",
        "holdout_start_utc": rows[0]["kickoff_utc"],
        "holdout_end_utc": rows[-1]["kickoff_utc"],
        "rows": rows,
    }


def _registry(run_id):
    base = {
        "run_id": run_id, "feature": "draw_persistence", "coefficient": 0.01,
        "center": 0.5, "scale": 0.1, "model_id": "frozen-state-model",
        "validation_id": f"holdout-{run_id}",
        "validation_artifact_id": f"artifact-{run_id}",
        "validation_artifact_sha256": hashlib.sha256(json.dumps(_calibration_payload(run_id), sort_keys=True, separators=(",", ":"), default=str, allow_nan=False).encode()).hexdigest(),
        "training_end_utc": "2025-01-01T00:00:00+00:00",
        "holdout_start_utc": "2025-01-02T00:00:00+00:00",
        "holdout_end_utc": "2025-04-11T00:00:00+00:00",
        "holdout_n": 100, "baseline_brier": 0.34, "model_brier": 0.25,
        "baseline_logloss": 0.916290731874155, "model_logloss": 0.6931471805599453,
    }
    parameters = (
        "home_leading.home", "home_leading.away", "home_trailing.home",
        "home_trailing.away", "level.home", "level.away",
    )
    return [
        {**base, "side": "home" if key.endswith(".home") else "away",
         "parameter": key, "dependency_group": f"{run_id}-{key}"}
        for key in parameters
    ]


def _inputs():
    groups = {
        "run1_home": _rows("r1h", "home"),
        "run1_away": _rows("r1a", "away"),
        "run2l_home_home": _rows("r2h", "home"),
        "run2l_away_away": _rows("r2a", "away"),
    }
    sources, records = [], []
    for rows in groups.values():
        for row in rows:
            sources.append({"source_id": row["source_id"], "url": row["source_url"]})
            records.append({"record_id": row["evidence_record_id"], "source_id": row["source_id"], "match_id": row["match_id"]})
    import hashlib, json
    artifacts = []
    for run in ("RUN1", "RUN2L"):
        payload = _calibration_payload(run)
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False).encode()).hexdigest()
        artifacts.append({"artifact_id": f"artifact-{run}", "payload_sha256": digest,
                          "run_id": run, "immutable": True, "payload": payload})
    return groups, {"fixture": {"kickoff_utc": "2026-12-28T20:00:00+00:00"},
                    "sources": sources, "evidence_records": records,
                    "calibration_artifacts": artifacts}


def test_bridge_builds_two_independent_configs_only_after_validated_registries():
    groups, manifest = _inputs()
    got = build_dual_run_draw_configs(
        kickoff_utc="2026-12-28T20:00:00+00:00", evidence_manifest=manifest,
        run1_registry=_registry("RUN1"), run2l_registry=_registry("RUN2L"),
        run1_home_lambda=1.4, run1_away_lambda=1.1,
        run2l_home_lambda=1.3, run2l_away_lambda=1.2,
        simulations=1000, **groups,
    )
    assert got["status"] == "BOTH_RUNS_DRAW_STATE_CONFIGS_BUILT_AND_LINEAGE_VALIDATED"
    assert got["run1"]["config"]["state_effects"] != got["run2l"]["config"]["state_effects"] or (
        got["run1"]["registry_fingerprint"] != got["run2l"]["registry_fingerprint"])
    assert got["run1"]["numeric_effect_applied"] is True
    assert got["run2l"]["numeric_effect_applied"] is True
    assert got["independence_audit"]["team_feature_packages_separate"] is True
    assert got["independence_audit"]["run2l_venue_scopes_verified"] == {"home": True, "away": True}


def test_bridge_rejects_missing_or_mismatched_evidence_lineage():
    groups, manifest = _inputs()
    manifest["sources"].pop()
    with pytest.raises(DrawStateError, match="absent from evidence manifest"):
        build_dual_run_draw_configs(
            kickoff_utc="2026-12-28T20:00:00+00:00", evidence_manifest=manifest,
            run1_registry=_registry("RUN1"), run2l_registry=_registry("RUN2L"),
            run1_home_lambda=1.4, run1_away_lambda=1.1,
            run2l_home_lambda=1.3, run2l_away_lambda=1.2, simulations=1000, **groups,
        )


def test_bridge_fails_closed_when_either_run_lacks_a_full_registry():
    groups, manifest = _inputs()
    with pytest.raises(DrawStateError, match="RUN2L requires its own"):
        build_dual_run_draw_configs(
            kickoff_utc="2026-12-28T20:00:00+00:00", evidence_manifest=manifest,
            run1_registry=_registry("RUN1"), run2l_registry=None,
            run1_home_lambda=1.4, run1_away_lambda=1.1,
            run2l_home_lambda=1.3, run2l_away_lambda=1.2, simulations=1000, **groups,
        )


def test_bridge_rejects_manifest_fixture_mismatch():
    groups, manifest = _inputs()
    manifest["fixture"]["kickoff_utc"] = "2026-12-28T19:00:00+00:00"
    with pytest.raises(DrawStateError, match="does not match"):
        build_dual_run_draw_configs(
            kickoff_utc="2026-12-28T20:00:00+00:00", evidence_manifest=manifest,
            run1_registry=_registry("RUN1"), run2l_registry=_registry("RUN2L"),
            run1_home_lambda=1.4, run1_away_lambda=1.1,
            run2l_home_lambda=1.3, run2l_away_lambda=1.2, simulations=1000, **groups,
        )

def test_bridge_recomputes_holdout_metrics_and_rejects_forged_registry_values():
    groups, manifest = _inputs()
    forged = _registry("RUN1")
    forged[0]["model_brier"] = 0.01
    with pytest.raises(DrawStateError, match="does not match recomputed holdout rows"):
        build_dual_run_draw_configs(
            kickoff_utc="2026-12-28T20:00:00+00:00", evidence_manifest=manifest,
            run1_registry=forged, run2l_registry=_registry("RUN2L"),
            run1_home_lambda=1.4, run1_away_lambda=1.1,
            run2l_home_lambda=1.3, run2l_away_lambda=1.2, simulations=1000, **groups,
        )


def test_bridge_rejects_tampered_calibration_payload_even_when_registry_hash_matches_ledger():
    groups, manifest = _inputs()
    manifest["calibration_artifacts"][0]["payload"]["rows"][0]["model_probability"] = 0.01
    with pytest.raises(DrawStateError, match="payload SHA-256 mismatch"):
        build_dual_run_draw_configs(
            kickoff_utc="2026-12-28T20:00:00+00:00", evidence_manifest=manifest,
            run1_registry=_registry("RUN1"), run2l_registry=_registry("RUN2L"),
            run1_home_lambda=1.4, run1_away_lambda=1.1,
            run2l_home_lambda=1.3, run2l_away_lambda=1.2, simulations=1000, **groups,
        )

