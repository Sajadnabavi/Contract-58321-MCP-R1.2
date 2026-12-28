import hashlib
import pytest

from contract58321_dual_run_orchestrator import (
    DualRunGateError, execute_dual_run_pipeline, _sample_gate, _validate_t10, _validate_bundle, _validate_payload,
)

KICKOFF = "2026-12-26T17:30:00Z"
T10 = "2026-12-26T17:20:00Z"
ENGINES = (
    "native_score_core", "scoring_conceding_pathways",
    "event_player_coach_bench_runtime", "stateful_tactical_mc",
)

def h(text):
    return hashlib.sha256(text.encode()).hexdigest()

def bundle(label, run2=False, count=5):
    if run2:
        home_key, away_key = "home_team_home", "away_team_away"
        home_venue, away_venue = "home", "away"
    else:
        home_key, away_key = "home_recent", "away_recent"
        home_venue, away_venue = "home", "away"
    def rows(prefix, venue):
        return [{"match_id": f"{label}-{prefix}-{i}", "source_id": f"src-{label}",
                 "evidence_record_id": f"record-{label}", "opponent": f"Opponent {i}",
                 "result": "W", "finished": True, "match_utc": f"2026-12-{20-i:02d}T12:00:00Z",
                 "venue": venue,
                 **({"team_id": 100 if venue == "home" else 200,
                     "opponent_team_id": 200 if venue == "home" else 100,
                     "events_complete": True,
                     "events": [
                         {"event_id": f"{label}-{prefix}-{i}-shot", "minute": 30,
                          "team_id": 100 if venue == "home" else 200, "type": "shot",
                          "score_home": 0, "score_away": 0, "xg": 0.1},
                         {"event_id": f"{label}-{prefix}-{i}-late-sub", "minute": 80,
                          "team_id": 100 if venue == "home" else 200, "type": "substitution",
                          "change_direction": "attacking", "score_home": 0, "score_away": 0},
                     ]} if run2 else {})} for i in range(count)]
    sources = [{"source_id": f"src-{label}", "url": "https://data.example.org/matches",
                "provider": "Example historical provider", "scope": "finished match results",
                "retrieved_at_utc": "2026-12-26T17:19:00Z",
                "payload_sha256": h(f"raw-{label}")}]
    raw_hashes = [h(f"raw-{label}")]
    record_ids = [f"record-{label}"]
    if run2:
        sources.append({"source_id": f"calibration-{label}", "url": "https://calibration.example.org/artifacts/run2l.json",
                        "provider": "Contract 58321 calibration registry",
                        "scope": "chronological calibration coefficient validation",
                        "retrieved_at_utc": "2026-12-26T17:18:00Z",
                        "payload_sha256": h(f"calibration-artifact-{label}")})
        raw_hashes.append(h(f"calibration-artifact-{label}"))
        record_ids.append(f"calibration-record-{label}")
    return {
        "acquisition_id": f"acq-{label}",
        "source_ledger": sources,
        "raw_payload_sha256": raw_hashes,
        "evidence_record_ids": record_ids,
        "t10_snapshot": {"snapshot_id": "t10-1", "captured_at": T10,
                         "captured_at_local": "2026-12-26T17:20:00+00:00",
                         "stadium_timezone": "Europe/London",
                         "source_ids": [f"src-{label}"],
                         "payload_sha256": [h(f"raw-{label}")]},
        "samples": {home_key: rows("h", home_venue), away_key: rows("a", away_venue)},
    }

def analysis(label, samples):
    ids = [match_id for group in samples.values() for match_id in group]
    return {"analysis_id": f"analysis-{label}", "used_match_ids": ids,
            "derived_feature_ids": [f"feature-{label}-attack", f"feature-{label}-defence"]}

def payload(label, seed, analysis_artifact=None):
    parameter_lineage = [{"parameter_id": f"param-{label}", "method": "test transform",
                          "consumer": "native_score_core", "evidence_status": "VERIFIED_DERIVED",
                          "value": 1.25, "evidence_record_ids": [f"record-{label}"]}]
    if label == "RUN2L" and analysis_artifact:
        for feature in analysis_artifact.get("behavioral_analysis", {}).get("features", []):
            coefficient_id = f"calibrated-{feature['name']}"
            coefficient_value = 0.01
            parameter_lineage.append({
                "parameter_id": f"param-{feature['feature_id']}",
                "feature_id": feature["feature_id"], "method": "feature multiplied by chronologically validated coefficient",
                "consumer": "stateful_tactical_mc", "evidence_status": "VERIFIED_DERIVED",
                "value": feature["value"] * coefficient_value, "coefficient_id": coefficient_id,
                "behavior_transform": {
                    "coefficient_id": coefficient_id, "coefficient_value": coefficient_value,
                    "training_cutoff_utc": "2025-12-31T23:59:59Z",
                    "holdout_start_utc": "2026-01-01T00:00:00Z",
                    "holdout_end_utc": "2026-06-30T23:59:59Z",
                    "n_train": 5000, "n_holdout": 1000,
                    "baseline_brier": 0.25, "candidate_brier": 0.24,
                    "baseline_log_loss": 0.70, "candidate_log_loss": 0.68,
                    "minimum_improvement": 0.005,
                    "target_definition": "synthetic test target",
                    "validation_model_version": "synthetic-test-v1",
                    "calibration_source_id": "calibration-RUN2L",
                    "calibration_artifact_sha256": h("calibration-artifact-RUN2L"),
                },
                "evidence_record_ids": feature["evidence_record_ids"] + ["calibration-record-RUN2L"],
                "source_ids": feature["source_ids"] + ["calibration-RUN2L"],
            })
    engines = {e: {"input": {"fixture": label}, "consumer": e} for e in ENGINES}
    if label == "RUN2L" and analysis_artifact:
        engines["stateful_tactical_mc"]["input"]["behavioral_features"] = [
            {"feature_id": feature["feature_id"],
             "parameter_id": f"param-{feature['feature_id']}",
             "coefficient_id": f"calibrated-{feature['name']}",
             "value": feature["value"] * 0.01}
            for feature in analysis_artifact.get("behavioral_analysis", {}).get("features", [])
        ]
    return {
        "model_version": "test-model-1",
        "match_scope": "90_MINUTES_PLUS_STOPPAGE",
        "engines": engines,
        "monte_carlo": {"samples": 1000, "seed": seed},
        "parameter_lineage": parameter_lineage,
    }

def run_pipeline(run2_probs=None, bad_ack=False, missing_t10=False, mistimed_t10=False, sample_counts=None):
    calls = []
    def acquire(label, fixture):
        calls.append(f"acquire:{label}")
        b = bundle(label, run2=(label == "RUN2L"), count=(sample_counts or {}).get(label, 5))
        if missing_t10:
            b.pop("t10_snapshot", None)
        if mistimed_t10:
            b["t10_snapshot"]["captured_at"] = "2026-12-26T17:19:59Z"
        return b
    def analyze(label, b, samples):
        calls.append(f"analyze:{label}")
        return analysis(label, samples)
    def build(label, b, a):
        calls.append(f"build:{label}")
        return payload(label, 1 if label == "RUN1" else 2, a)
    def simulate(label, p, manifest):
        calls.append(f"simulate:{label}")
        digest = hashlib.sha256(__import__("json").dumps(p, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str).encode()).hexdigest()
        probs = ({"1": .5, "X": .3, "2": .2} if label == "RUN1" else
                 (run2_probs or {"1": .6, "X": .25, "2": .15}))
        return {"server_run_id": f"server-{label}", "status": "COMPLETED",
                "consumed": not bad_ack, "payload_sha256": digest, "consumed_payload_sha256": digest,
                "model_version": p["model_version"], "input_manifest_sha256": hashlib.sha256(__import__("json").dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str).encode()).hexdigest(),
                "output_artifact_id": f"artifact-{label}", "probabilities": probs}
    def postmortem(frozen, ack, b):
        calls.append("postmortem")
        domains = ["scoring_pathways", "conceding_pathways", "opponent_response",
                   "lineups_availability", "player_roles_minutes", "home_away_context",
                   "score_state_transitions", "set_pieces", "keeper_finishing_variance",
                   "source_conflicts", "model_uncertainty"]
        return {"postmortem_id": "pm-1", "hypotheses": [{"domain": d, "status": "UNKNOWN"} for d in domains]}
    result = execute_dual_run_pipeline(
        fixture={"home": "Home FC", "away": "Away FC", "kickoff_utc": KICKOFF},
        acquire=acquire, analyze=analyze, build_payload=build,
        simulate_on_server=simulate, postmortem=postmortem)
    return result, calls

def test_full_order_and_independent_server_consumption():
    result, calls = run_pipeline()
    assert calls == [
        "acquire:RUN1", "analyze:RUN1", "build:RUN1", "simulate:RUN1",
        "postmortem", "acquire:RUN2L", "analyze:RUN2L", "build:RUN2L", "simulate:RUN2L",
    ]
    assert result["status"] == "DUAL_RUN_SERVER_EXECUTION_PARTIAL_TACTICAL_FEATURE_CONSUMPTION"
    assert result["run1"]["tactical_consumption"]["status"] == "NO_TACTICAL_FEATURES_AVAILABLE"
    assert result["run2l"]["tactical_consumption"]["status"] == "PARTIAL_TACTICAL_FEATURE_CONSUMPTION"
    assert result["run2l"]["behavioral_analysis"]["status"] == "VERIFIED_DERIVED"
    assert len(result["run2l"]["behavioral_feature_ids_consumed"]) >= 10
    assert result["run2l"]["pre_hard_zero_probabilities"] == {"1": .6, "X": .25, "2": .15}
    assert result["run1"]["selected_class"] == "1"
    assert result["run2l"]["conditional_probabilities"] == pytest.approx({"1": .0, "X": .625, "2": .375})
    assert result["run2l"]["removed_class"] == "1"
    assert result["double_chance_union"] == ["1", "X"]

def test_dual_run_executes_with_partial_real_windows_and_reports_uncertainty():
    result, calls = run_pipeline(sample_counts={"RUN1": 4, "RUN2L": 2})
    assert "simulate:RUN1" in calls and "simulate:RUN2L" in calls
    assert result["sample_quality"]["status"] == "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY"
    assert result["sample_quality"]["actual_counts"] == {
        "run1_home": 4, "run1_away": 4,
        "run2l_home_home": 2, "run2l_away_away": 2,
    }
    assert result["audit"]["server_acknowledgement_and_consumption_verified"] is True


def test_behavior_feature_cannot_be_passed_through_as_an_uncalibrated_effect():
    from contract58321_dual_run_orchestrator import _validate_behavioral_transform
    feature = {"feature_id": "f1", "value": 2.0}
    parameter = {"parameter_id": "p1", "value": 2.0, "coefficient_id": "raw"}
    with pytest.raises(DualRunGateError, match="without a validated coefficient"):
        _validate_behavioral_transform(feature, parameter, [])


def test_behavior_coefficient_must_improve_brier_and_log_loss_on_chronological_holdout():
    from contract58321_dual_run_orchestrator import _validate_behavioral_transform
    feature = {"feature_id": "f1", "value": 2.0}
    transform = {
        "coefficient_id": "c1", "coefficient_value": 0.1,
        "training_cutoff_utc": "2025-12-31T23:59:59Z",
        "holdout_start_utc": "2026-01-01T00:00:00Z",
        "holdout_end_utc": "2026-06-30T23:59:59Z",
        "n_train": 1000, "n_holdout": 200,
        "baseline_brier": 0.25, "candidate_brier": 0.249,
        "baseline_log_loss": 0.70, "candidate_log_loss": 0.68,
        "minimum_improvement": 0.005,
        "target_definition": "90-minute 1X2", "validation_model_version": "v1",
        "calibration_source_id": "calibration-source",
        "calibration_artifact_sha256": h("calibration-artifact"),
    }
    parameter = {"parameter_id": "p1", "value": 0.2, "coefficient_id": "c1",
                 "behavior_transform": transform}
    with pytest.raises(DualRunGateError, match="Brier improvement threshold"):
        _validate_behavioral_transform(feature, parameter, [])


def test_server_must_prove_payload_consumption():
    with pytest.raises(DualRunGateError, match="consumption"):
        run_pipeline(bad_ack=True)

def test_run2_postmortem_must_precede_second_acquisition():
    calls = []
    def acquire(label, fixture):
        calls.append(f"acquire:{label}")
        return bundle(label, run2=(label == "RUN2L"))
    def analyze(label, b, samples):
        return analysis(label, samples)
    def build(label, b, a):
        return payload(label, 11 if label == "RUN1" else 12, a)
    def simulate(label, p, manifest):
        digest = hashlib.sha256(__import__("json").dumps(p, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str).encode()).hexdigest()
        return {"server_run_id": label, "status": "COMPLETED", "consumed": True,
                "payload_sha256": digest, "consumed_payload_sha256": digest,
                "model_version": p["model_version"],
                "input_manifest_sha256": hashlib.sha256(__import__("json").dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str).encode()).hexdigest(),
                "output_artifact_id": label, "probabilities": {"1": .4, "X": .3, "2": .3}}
    def postmortem(*args):
        calls.append("postmortem")
        domains = ["scoring_pathways", "conceding_pathways", "opponent_response",
                   "lineups_availability", "player_roles_minutes", "home_away_context",
                   "score_state_transitions", "set_pieces", "keeper_finishing_variance",
                   "source_conflicts", "model_uncertainty"]
        return {"postmortem_id": "pm", "hypotheses": [{"domain": d, "status": "UNKNOWN"} for d in domains]}
    execute_dual_run_pipeline(fixture={"home":"A","away":"B","kickoff_utc":KICKOFF},
        acquire=acquire, analyze=analyze, build_payload=build,
        simulate_on_server=simulate, postmortem=postmortem)
    assert calls == ["acquire:RUN1", "postmortem", "acquire:RUN2L"]

def test_run2_cannot_reuse_run1_derived_features():
    def acquire(label, fixture): return bundle(label, run2=(label == "RUN2L"))
    def analyze(label, b, samples):
        a = analysis(label, samples)
        if label == "RUN2L":
            a["derived_feature_ids"] = ["feature-RUN1-attack", "feature-RUN2L-defence"]
        return a
    def build(label, b, a): return payload(label, 21 if label == "RUN1" else 22)
    def simulate(label, p, manifest):
        digest = hashlib.sha256(__import__("json").dumps(p, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str).encode()).hexdigest()
        return {"server_run_id": label, "status": "COMPLETED", "consumed": True,
                "payload_sha256": digest, "consumed_payload_sha256": digest,
                "model_version": p["model_version"],
                "input_manifest_sha256": hashlib.sha256(__import__("json").dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str).encode()).hexdigest(),
                "output_artifact_id": label, "probabilities": {"1": .4, "X": .3, "2": .3}}
    domains = ["scoring_pathways", "conceding_pathways", "opponent_response",
               "lineups_availability", "player_roles_minutes", "home_away_context",
               "score_state_transitions", "set_pieces", "keeper_finishing_variance",
               "source_conflicts", "model_uncertainty"]
    with pytest.raises(DualRunGateError, match="derived feature"):
        execute_dual_run_pipeline(fixture={"home":"A","away":"B","kickoff_utc":KICKOFF},
            acquire=acquire, analyze=analyze, build_payload=build, simulate_on_server=simulate,
            postmortem=lambda *args: {"postmortem_id":"pm",
                "hypotheses":[{"domain":d,"status":"UNKNOWN"} for d in domains]})

@pytest.mark.parametrize("kwargs", [{"missing_t10": True}, {"mistimed_t10": True}])
def test_missing_or_mistimed_t10_downgrades_but_does_not_stop_dual_run(kwargs):
    result, calls = run_pipeline(**kwargs)
    assert result["status"] == "DUAL_RUN_SERVER_EXECUTION_PARTIAL_TACTICAL_FEATURE_CONSUMPTION"
    assert "simulate:RUN1" in calls and "simulate:RUN2L" in calls
    assert result["run1"]["t10_status"]["status"] == "PARTIAL_T10_UNAVAILABLE"
    assert result["run2l"]["t10_status"]["status"] == "PARTIAL_T10_UNAVAILABLE"
    assert result["audit"]["t10_qualification"] == "PARTIAL_T10_UNAVAILABLE"


def test_bundle_rejects_source_retrieved_after_t10_even_before_kickoff():
    b = bundle("RUN1")
    b["source_ledger"][0]["retrieved_at_utc"] = "2026-12-26T17:25:00Z"
    with pytest.raises(DualRunGateError, match="T-10 eligibility cutoff"):
        _validate_bundle(b, "RUN1", KICKOFF)


def test_sample_gate_rejects_match_after_t10_even_if_before_kickoff():
    b = bundle("RUN1")
    b["samples"]["home_recent"][0]["match_utc"] = "2026-12-26T17:25:00Z"
    with pytest.raises(DualRunGateError, match="T-10 eligibility cutoff"):
        _sample_gate(b, "RUN1", KICKOFF)


def test_sample_gate_accepts_one_to_four_verified_matches_with_partial_quality():
    b = bundle("RUN1")
    b["samples"]["home_recent"] = b["samples"]["home_recent"][:4]
    b["samples"]["away_recent"] = b["samples"]["away_recent"][:2]
    result = _sample_gate(b, "RUN1", KICKOFF)
    assert len(result["home_recent"]) == 4
    assert len(result["away_recent"]) == 2


def test_sample_gate_rejects_empty_window_without_zero_fabrication():
    b = bundle("RUN1")
    b["samples"]["home_recent"] = []
    with pytest.raises(DualRunGateError, match="zero verified matches"):
        _sample_gate(b, "RUN1", KICKOFF)


def test_sample_gate_rejects_non_newest_first_sample_order():
    b = bundle("RUN1")
    rows = b["samples"]["home_recent"]
    rows[0], rows[1] = rows[1], rows[0]
    with pytest.raises(DualRunGateError, match="newest-first"):
        _sample_gate(b, "RUN1", KICKOFF)


def test_sample_gate_rejects_duplicate_ids_inside_first_five():
    b = bundle("RUN1")
    b["samples"]["home_recent"][4]["match_id"] = b["samples"]["home_recent"][3]["match_id"]
    with pytest.raises(DualRunGateError, match="present and distinct"):
        _sample_gate(b, "RUN1", KICKOFF)


def test_sample_gate_rejects_match_at_or_after_fixture_kickoff():
    b = bundle("RUN1")
    b["samples"]["home_recent"][0]["match_utc"] = KICKOFF
    with pytest.raises(DualRunGateError, match="T-10 eligibility cutoff"):
        _sample_gate(b, "RUN1", KICKOFF)


def test_t10_snapshot_hashes_must_match_bound_source_payloads():
    b = bundle("RUN1")
    b["t10_snapshot"]["payload_sha256"] = [h("unrelated-payload")]
    with pytest.raises(DualRunGateError, match="do not match"):
        _validate_t10(b, KICKOFF)


def test_t10_requires_correct_stadium_local_offset():
    b = bundle("RUN1")
    b["t10_snapshot"]["captured_at_local"] = "2026-12-26T17:20:00+01:00"
    with pytest.raises(DualRunGateError, match="local timestamp"):
        _validate_t10(b, KICKOFF)


def test_source_ledger_hash_must_match_raw_payload_manifest():
    b = bundle("RUN1")
    b["source_ledger"][0]["payload_sha256"] = h("different-bytes")
    with pytest.raises(DualRunGateError, match="do not exactly match"):
        _validate_bundle(b, "RUN1", KICKOFF)


def test_estimated_parameters_require_sample_size_and_uncertainty():
    p = payload("RUN1", 31)
    p["parameter_lineage"][0]["evidence_status"] = "ESTIMATED_VALID"
    with pytest.raises(DualRunGateError, match="sample_size and explicit uncertainty"):
        _validate_payload(p, "RUN1", {"record-RUN1"})

@pytest.mark.parametrize("run1_class,run2_probs,expected,cover", [
    ("1", {"1": .10, "X": .34, "2": .56}, "2", ["1", "2"]),
    ("1", {"1": .10, "X": .61, "2": .29}, "X", ["1", "X"]),
    ("X", {"1": .70, "X": .05, "2": .25}, "1", ["1", "X"]),
    ("X", {"1": .20, "X": .05, "2": .75}, "2", ["X", "2"]),
    ("2", {"1": .65, "X": .25, "2": .10}, "1", ["1", "2"]),
    ("2", {"1": .30, "X": .60, "2": .10}, "X", ["X", "2"]),
])
def test_run2l_selects_best_probability_of_two_survivors_symmetrically(run1_class, run2_probs, expected, cover):
    from contract58321_dual_run_orchestrator import _select_run2l_survivor
    selected, result = _select_run2l_survivor(run2_probs, run1_class)
    assert selected == expected
    assert result["conditional"][run1_class] == 0.0
    assert sum(result["conditional"].values()) == pytest.approx(1.0)
    assert result["audit"]["automatic_opposite_selection"] is False
    assert set(cover) == {run1_class, selected}


def test_run2l_exact_tie_prefers_draw_not_automatic_opposite():
    from contract58321_dual_run_orchestrator import _select_run2l_survivor
    selected, result = _select_run2l_survivor({"1": .2, "X": .4, "2": .4}, "1")
    assert selected == "X"
    assert result["conditional"]["X"] == pytest.approx(.5)
    assert result["conditional"]["2"] == pytest.approx(.5)


def test_run1_draw_preference_band_is_inclusive_at_three_percentage_points():
    from contract58321_dual_run_orchestrator import _select_run1_class
    assert _select_run1_class({"1": .34, "X": .32, "2": .34}) == "X"
    assert _select_run1_class({"1": .35, "X": .32, "2": .33}) == "X"


def test_run2l_rejects_zero_surviving_mass():
    from contract58321_dual_run_orchestrator import _select_run2l_survivor
    with pytest.raises(DualRunGateError, match="surviving probability mass"):
        _select_run2l_survivor({"1": 1.0, "X": 0.0, "2": 0.0}, "1")
