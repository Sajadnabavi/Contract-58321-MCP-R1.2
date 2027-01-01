from datetime import datetime, timezone, timedelta
import pytest

from contract58321_amd387_goal_evidence_bridge import (
    bridge_fixture, bridge_fixture_pairs, compile_goal_features, attach_to_typed_inputs,
)


def envelope_pair(i=0, *, conflict=False):
    kickoff = (datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)).isoformat()
    fixture = {"kickoff_utc": kickoff, "home_name": "Home FC", "away_name": "Away FC",
               "final_score": {"home": 1, "away": 1}}
    p_events = [
        {"type": "goal", "minute": 12, "team_side": "home", "score_home": 1, "score_away": 0},
        {"type": "goal", "minute": 77, "team_side": "away", "score_home": 1, "score_away": 1},
    ]
    s_events = [dict(x, minute=x["minute"] + (1 if conflict else 0)) for x in p_events]
    common = {"fixture": fixture}
    primary = {**common, "provider": "OpenLigaDB", "origin_id": "api.openligadb.de",
               "source_id": f"ol:match:{i}", "payload_sha256": f"{i+1:064x}",
               "retrieved_at_utc": "2027-01-02T10:00:00Z", "events": p_events}
    secondary = {**common, "provider": "API-Football", "origin_id": "v3.football.api-sports.io",
                 "source_id": f"api:fixture:{i}", "payload_sha256": f"{i+100:064x}",
                 "retrieved_at_utc": "2027-01-02T10:00:02Z", "events": s_events}
    return primary, secondary


def test_bridge_accepts_only_independent_identity_aligned_goal_envelopes():
    result = bridge_fixture(*envelope_pair())
    assert result["status"] == "REAL_VALID_CROSSCHECKED"
    assert result["release_to_features"] is True
    evidence = result["evidence"]
    assert evidence["scope"] == "GOAL_SEQUENCE_ONLY"
    assert len(evidence["provider_lineage"]) == 2
    assert evidence["unknown_event_classes"]


def test_bridge_rejects_conflicting_goal_timing_and_fixture_identity():
    assert bridge_fixture(*envelope_pair(conflict=True))["release_to_features"] is False
    p, s = envelope_pair()
    s["fixture"] = dict(s["fixture"], home_name="Different FC")
    assert bridge_fixture(p, s)["release_to_features"] is False


def test_bridge_pairs_deduplicates_and_preserves_rejections():
    pairs = [envelope_pair(i) for i in range(20)]
    pairs.append(envelope_pair(0))
    report = bridge_fixture_pairs(pairs)
    assert report["accepted_count"] == 20
    assert report["rejected_count"] == 1
    assert report["rejected_records"][0]["status"] == "BLOCKED_DUPLICATE_FIXTURE"


def test_goal_features_are_unknown_below_registry_minimum():
    report = compile_goal_features([bridge_fixture(*envelope_pair())["evidence"]], minimum_matches=20)
    assert report["status"] == "UNKNOWN_INSUFFICIENT_VALIDATED_SAMPLE"
    assert report["parameters"]["lead_lost_rate"]["value"] is None


def test_goal_features_are_derived_only_after_minimum_validated_sample():
    evidence = [bridge_fixture(*envelope_pair(i))["evidence"] for i in range(20)]
    report = compile_goal_features(evidence, minimum_matches=20)
    assert report["status"] == "VERIFIED_DERIVED"
    assert report["parameters"]["lead_lost_rate"]["value"] == 1.0
    assert report["parameters"]["draw_after_lead_rate"]["value"] == 1.0
    inputs = attach_to_typed_inputs({"home_attack": 1.1}, {"validated_goal_evidence": evidence})
    assert inputs["amd387_lead_lost_rate"] == 1.0
    assert inputs["amd387_draw_after_lead_rate"] == 1.0
    assert inputs["home_attack"] == 1.1


def test_non_crosschecked_rows_never_enter_feature_sample():
    evidence = [bridge_fixture(*envelope_pair(i))["evidence"] for i in range(19)]
    evidence.append({"status": "VERIFIED_DERIVED", "scope": "GOAL_SEQUENCE_ONLY",
                     "goal_events": [], "fixture": {}})
    report = compile_goal_features(evidence, minimum_matches=20)
    assert report["sample_size"] == 19
    assert report["status"] == "UNKNOWN_INSUFFICIENT_VALIDATED_SAMPLE"
