"""AMD387: typed provenance-preserving bridge for cross-checked goal evidence."""
from __future__ import annotations
from hashlib import sha256
import json
from typing import Any, Mapping, Sequence
from contract58321_goal_crosscheck import crosscheck_goal_sequences, GoalCrosscheckError

class GoalEvidenceBridgeError(ValueError):
    pass

def _canonical(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise GoalEvidenceBridgeError("evidence must be finite JSON-compatible data") from exc

def _sha(value: Any) -> str:
    return sha256(_canonical(value).encode("utf-8")).hexdigest()

def _goal_events(envelope: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"minute": e["minute"], "team_side": str(e["team_side"]).casefold(),
             "score_home": e["score_home"], "score_away": e["score_away"]}
            for e in envelope["events"] if str(e.get("type", "")).casefold() == "goal"]

def bridge_fixture(primary: Mapping[str, Any], secondary: Mapping[str, Any]) -> dict[str, Any]:
    """Admit only independently sourced, identity-aligned AMD384-verified goal sequences."""
    try:
        checked = crosscheck_goal_sequences(primary, secondary)
    except (GoalCrosscheckError, TypeError, KeyError) as exc:
        return {"status": "BLOCKED_INVALID_OR_INCOMPLETE_EVIDENCE",
                "release_to_features": False, "reason": str(exc), "evidence": None}
    if checked.get("status") != "REAL_VALID_CROSSCHECKED" or checked.get("release_to_engine") is not True:
        return {"status": checked.get("status", "BLOCKED_CROSSCHECK"),
                "release_to_features": False, "reason": "AMD384 cross-check did not validate",
                "crosscheck": checked, "evidence": None}
    fixture = primary["fixture"]
    events = _goal_events(primary)
    normalized = {"fixture": dict(fixture), "goal_events": events,
                  "goal_sequence_sha256": checked["goal_sequence_sha256"]}
    evidence = {
        "evidence_id": "amd387:" + _sha(normalized)[:24],
        "status": "REAL_VALID_CROSSCHECKED", "scope": "GOAL_SEQUENCE_ONLY",
        "fixture": {"kickoff_utc": fixture["kickoff_utc"], "home_name": fixture["home_name"],
                    "away_name": fixture["away_name"], "final_score": dict(fixture["final_score"])},
        "goal_events": events,
        "provider_lineage": [
            {"provider": str(x["provider"]), "origin_id": str(x["origin_id"]),
             "source_id": str(x["source_id"]), "payload_sha256": str(x["payload_sha256"]).lower(),
             "retrieved_at_utc": str(x["retrieved_at_utc"])}
            for x in (primary, secondary)],
        "crosscheck": checked, "normalized_record_sha256": _sha(normalized),
        "unknown_event_classes": ["cards", "substitutions", "shots", "lineups", "injuries", "coach", "bench"],
    }
    return {"status": "REAL_VALID_CROSSCHECKED", "release_to_features": True, "evidence": evidence}

def bridge_fixture_pairs(pairs: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]]) -> dict[str, Any]:
    if not isinstance(pairs, (list, tuple)):
        raise GoalEvidenceBridgeError("pairs must be a sequence")
    accepted, rejected, seen = [], [], set()
    for index, pair in enumerate(pairs):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            rejected.append({"index": index, "status": "BLOCKED_INVALID_PAIR"})
            continue
        result = bridge_fixture(pair[0], pair[1])
        if not result.get("release_to_features"):
            rejected.append({"index": index, **{k: v for k, v in result.items() if k != "evidence"}})
            continue
        evidence = result["evidence"]
        key = _sha(evidence["fixture"])
        if key in seen:
            rejected.append({"index": index, "status": "BLOCKED_DUPLICATE_FIXTURE"})
            continue
        seen.add(key)
        accepted.append(evidence)
    return {"status": "PARTIAL" if rejected else "COMPLETE", "accepted_count": len(accepted),
            "rejected_count": len(rejected), "validated_goal_evidence": accepted,
            "rejected_records": rejected,
            "limitations": ["Only independently cross-checked goal sequences are admitted.",
                            "This is not a complete match-event timeline."]}

def compile_goal_features(evidence_rows: Sequence[Mapping[str, Any]], minimum_matches: int = 20) -> dict[str, Any]:
    """Derive conservative match-level lead-loss/draw-after-lead rates or explicit UNKNOWN."""
    if isinstance(minimum_matches, bool) or not isinstance(minimum_matches, int) or minimum_matches < 1:
        raise GoalEvidenceBridgeError("minimum_matches must be a positive integer")
    if not isinstance(evidence_rows, (list, tuple)):
        raise GoalEvidenceBridgeError("evidence_rows must be a sequence")
    valid = [x for x in evidence_rows if isinstance(x, Mapping)
             and x.get("status") == "REAL_VALID_CROSSCHECKED"
             and x.get("scope") == "GOAL_SEQUENCE_ONLY"
             and isinstance(x.get("goal_events"), list) and isinstance(x.get("fixture"), Mapping)]
    source_ids = sorted({line.get("source_id") for row in valid
                         for line in row.get("provider_lineage", []) if line.get("source_id")})
    unknown = {"value": None, "status": "UNKNOWN", "unit": "proportion",
               "reason": "INSUFFICIENT_VALIDATED_GOAL_SEQUENCES"}
    if len(valid) < minimum_matches:
        return {"status": "UNKNOWN_INSUFFICIENT_VALIDATED_SAMPLE", "sample_size": len(valid),
                "minimum_sample": minimum_matches,
                "parameters": {"lead_lost_rate": dict(unknown), "draw_after_lead_rate": dict(unknown)},
                "source_ids": source_ids}
    lead_matches = lead_lost = draw_after_lead = 0
    for row in valid:
        previous_leader, ever_led, lost_lead = None, False, False
        for event in row["goal_events"]:
            h, a = event["score_home"], event["score_away"]
            leader = "home" if h > a else "away" if a > h else None
            if leader is not None:
                ever_led = True
            if previous_leader is not None and leader != previous_leader:
                lost_lead = True
            previous_leader = leader
        if ever_led:
            lead_matches += 1
            lead_lost += int(lost_lead)
            score = row["fixture"]["final_score"]
            draw_after_lead += int(score["home"] == score["away"])
    if lead_matches == 0:
        return {"status": "UNKNOWN_NO_OBSERVED_LEAD_STATES", "sample_size": len(valid),
                "minimum_sample": minimum_matches,
                "parameters": {"lead_lost_rate": dict(unknown), "draw_after_lead_rate": dict(unknown)},
                "source_ids": source_ids}
    return {"status": "VERIFIED_DERIVED", "sample_size": len(valid), "minimum_sample": minimum_matches,
            "parameters": {
                "lead_lost_rate": {"value": lead_lost / lead_matches, "status": "VERIFIED_DERIVED",
                                   "unit": "proportion", "numerator": lead_lost,
                                   "denominator": lead_matches,
                                   "method": "matches_with_any_lead_lost / matches_with_any_lead"},
                "draw_after_lead_rate": {"value": draw_after_lead / lead_matches,
                                         "status": "VERIFIED_DERIVED", "unit": "proportion",
                                         "numerator": draw_after_lead, "denominator": lead_matches,
                                         "method": "matches_ending_draw_after_any_lead / matches_with_any_lead"}},
            "source_ids": source_ids,
            "limitations": ["Match-level descriptive rates, not causal player/team effects.",
                            "Do not infer equalizer conversion, shot opportunities or late hazard from goals-only feeds."]}

def attach_to_typed_inputs(base_inputs: Mapping[str, Any], bridge_report: Mapping[str, Any],
                           minimum_matches: int = 20) -> dict[str, Any]:
    if not isinstance(base_inputs, Mapping) or not isinstance(bridge_report, Mapping):
        raise GoalEvidenceBridgeError("base_inputs and bridge_report must be mappings")
    out = dict(base_inputs)
    report = compile_goal_features(bridge_report.get("validated_goal_evidence", []), minimum_matches)
    out["amd387_goal_evidence_sample_size"] = float(report["sample_size"])
    for name, item in report.get("parameters", {}).items():
        value = item.get("value")
        out[f"amd387_{name}"] = (float(value) if item.get("status") == "VERIFIED_DERIVED"
                                 and isinstance(value, (int, float)) and not isinstance(value, bool) else None)
    # Full provenance remains in EvidenceBundle.payload and is covered by AMD379 Freeze.
    return out
