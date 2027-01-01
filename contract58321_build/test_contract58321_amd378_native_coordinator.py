import pytest
from datetime import datetime, timezone
from contract58321_amd378_native_coordinator import CoordinatorError, EvidenceBundle, NativeDualRunCoordinator, ENGINE_NAMES

def setup_case(consumed=True, postmortem=None):
    calls=[]
    def acquire(run):
        calls.append(run); i=len(calls)
        return EvidenceBundle(f"acq{i}", "2027-01-01T10:00:00Z" if i == 1 else "2027-01-03T10:00:00Z", f"src{i}", {"run":run,"id":i})
    def compile_inputs(bundle,run): return {"attack":1.2,"defence":0.9}
    def engine(inputs):
        return {"status":"CALIBRATED","probabilities":{"1":0.4,"X":0.3,"2":0.3},
                "consumed_input_keys":["attack"] if consumed else [],
                "lineage":{"source_ids":["source-evidence"]}}
    engines={n:{"run":engine,"required_inputs":["attack"]} for n in ENGINE_NAMES}
    return calls,NativeDualRunCoordinator(acquire,compile_inputs,engines,postmortem,clock=lambda:datetime(2027,1,2,10,5,tzinfo=timezone.utc))

def test_order_and_eight_vector_fusion():
    calls,c=setup_case(); out=c.execute()
    assert calls==["Run1","Run2-L"]
    assert out["fusion"]["vector_count"]==8
    assert out["fusion"]["status"]=="BLOCKED_CHRONOLOGICAL_CALIBRATION_MISSING_OR_MISMATCH"
    assert out["fusion"]["probabilities"] is None
    assert out["release_authorized"] is False

def test_missing_consumption_fails_closed():
    _,c=setup_case(consumed=False)
    with pytest.raises(CoordinatorError,match="not consumed"): c.execute()

def test_freeze_is_detached_from_postmortem_mutation():
    def mutate(s): s["engines"]["score_core"]["probabilities"]["1"]=0.99
    _,c=setup_case(postmortem=mutate); out=c.execute()
    import json
    frozen=json.loads(out["freeze"]["report_json"])
    assert frozen["engines"]["score_core"]["probabilities"]["1"]==0.4

def test_unknown_required_input_fails_closed():
    calls=[]
    def acquire(run):
        i=len(calls)+1; calls.append(run)
        return EvidenceBundle(f"a{i}", "2027-01-01T10:00:00Z" if i == 1 else "2027-01-03T10:00:00Z", f"s{i}", {"id":i})
    def compiler(bundle,run): return {"attack":None}
    def engine(inputs): raise AssertionError("engine must not execute")
    engines={n:{"run":engine,"required_inputs":["attack"]} for n in ENGINE_NAMES}
    with pytest.raises(CoordinatorError,match="UNKNOWN"):
        NativeDualRunCoordinator(acquire,compiler,engines,clock=lambda:datetime(2027,1,2,10,5,tzinfo=timezone.utc)).execute()

def test_run2_reused_identity_rejected():
    calls=[]
    def acquire(run):
        calls.append(run); return EvidenceBundle("same", "2027-01-01T10:00:00Z" if len(calls) == 1 else "2027-01-03T10:00:00Z", "same-source", {"id":len(calls)})
    _,c=setup_case(); c.acquire=acquire
    with pytest.raises(CoordinatorError,match="reused"): c.execute()


def test_best_effort_completes_both_runs_without_partial_fusion():
    calls=[]
    def acquire(run):
        calls.append(run); i=len(calls)
        return EvidenceBundle(f"acq{i}", "2027-01-01T10:00:00Z" if i == 1 else "2027-01-03T10:00:00Z", f"src{i}", {"run":run,"id":i})
    def compile_inputs(bundle,run): return {"attack":1.2,"defence":0.9}
    def calibrated(inputs):
        return {"status":"CALIBRATED","probabilities":{"1":0.4,"X":0.3,"2":0.3},
                "consumed_input_keys":["attack"],"lineage":{"source_ids":["source-evidence"]}}
    engines={n:{"run":calibrated,"required_inputs":["attack"]} for n in ENGINE_NAMES}
    engines["event_player_coach_bench"]={"run":calibrated,"required_inputs":["confirmed_lineup"]}
    c=NativeDualRunCoordinator(acquire,compile_inputs,engines,
        clock=lambda:datetime(2027,1,2,10,5,tzinfo=timezone.utc),execution_policy="best_effort")
    out=c.execute()
    assert calls==["Run1","Run2-L"]
    assert out["postmortem"]["executed"] is True
    assert out["fusion"]["status"]=="BLOCKED_INCOMPLETE_CALIBRATED_VECTOR_SET"
    assert out["fusion"]["vector_count"]==6
    assert out["fusion"]["probabilities"] is None
    assert out["run1"]["engines"]["event_player_coach_bench"]["status"]=="BLOCKED_MISSING_INPUTS"
    assert out["release_authorized"] is False


def test_best_effort_isolates_engine_exception_and_preserves_other_engines():
    calls=[]
    def acquire(run):
        calls.append(run); i=len(calls)
        return EvidenceBundle(f"acq{i}", "2027-01-01T10:00:00Z" if i == 1 else "2027-01-03T10:00:00Z", f"src{i}", {"run":run,"id":i})
    def compile_inputs(bundle,run): return {"attack":1.2}
    def calibrated(inputs):
        return {"status":"CALIBRATED","probabilities":{"1":0.4,"X":0.3,"2":0.3},
                "consumed_input_keys":["attack"],"lineage":{"source_ids":["source-evidence"]}}
    def broken(inputs): raise RuntimeError("engine adapter failure")
    engines={n:{"run":calibrated,"required_inputs":["attack"]} for n in ENGINE_NAMES}
    engines["stateful_monte_carlo"]={"run":broken,"required_inputs":["attack"]}
    c=NativeDualRunCoordinator(acquire,compile_inputs,engines,
        clock=lambda:datetime(2027,1,2,10,5,tzinfo=timezone.utc),execution_policy="best_effort")
    out=c.execute()
    assert calls==["Run1","Run2-L"]
    assert out["run1"]["engines"]["stateful_monte_carlo"]["status"]=="ENGINE_ERROR"
    assert out["run2l"]["engines"]["score_core"]["status"]=="CALIBRATED"
    assert out["fusion"]["probabilities"] is None


def test_amd387_numeric_features_must_be_declared_consumed_and_lineage_bound():
    calls=[]
    def acquire(run):
        calls.append(run)
        return EvidenceBundle("acq1", "2027-01-01T10:00:00Z", "src1",
                              {"amd387_goal_evidence":{"validated_goal_evidence":[]}})
    def compiler(bundle,run):
        return {"attack":1.2, "amd387_lead_lost_rate":0.4,
                "amd387_draw_after_lead_rate":0.3,
                "amd387_goal_source_ids":["ol:goal:1","api:goal:1"]}
    def engine(inputs):
        consumed=["attack","amd387_lead_lost_rate","amd387_draw_after_lead_rate"]
        return {"status":"CALIBRATED","probabilities":{"1":0.4,"X":0.3,"2":0.3},
                "consumed_input_keys":consumed,
                "lineage":{"source_ids":["src1","ol:goal:1","api:goal:1"]}}
    engines={n:{"run":engine,"required_inputs":["attack"],
                "amd387_required_inputs":["amd387_lead_lost_rate","amd387_draw_after_lead_rate"]}
             for n in ENGINE_NAMES}
    c=NativeDualRunCoordinator(acquire,compiler,engines,execution_policy="strict")
    bundle=acquire("Run1")
    out=c._engines(bundle,"Run1")
    assert all(x["status"]=="CALIBRATED" for x in out["engines"].values())
    assert all("ol:goal:1" in x["lineage"]["source_ids"] for x in out["engines"].values())


def test_amd387_engine_cannot_claim_calibration_without_provider_lineage():
    def acquire(run):
        return EvidenceBundle("acq1", "2027-01-01T10:00:00Z", "src1",
                              {"amd387_goal_evidence":{"validated_goal_evidence":[]}})
    def compiler(bundle,run):
        return {"attack":1.2, "amd387_lead_lost_rate":0.4,
                "amd387_goal_source_ids":["ol:goal:1","api:goal:1"]}
    def engine(inputs):
        return {"status":"CALIBRATED","probabilities":{"1":0.4,"X":0.3,"2":0.3},
                "consumed_input_keys":["attack","amd387_lead_lost_rate"],
                "lineage":{"source_ids":["src1"]}}
    engines={n:{"run":engine,"required_inputs":["attack"],
                "amd387_required_inputs":["amd387_lead_lost_rate"]}
             for n in ENGINE_NAMES}
    c=NativeDualRunCoordinator(acquire,compiler,engines,execution_policy="strict")
    with pytest.raises(CoordinatorError,match="provider lineage"):
        c._engines(acquire("Run1"),"Run1")
