"""AMD378: native fail-closed dual-run orchestration for Contract 58321."""
from __future__ import annotations
import hashlib, json, math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping
from contract58321_amd379_freeze_boundary import freeze_run1, validate_run2l_after_freeze

ENGINE_NAMES=("score_core","pathway","event_player_coach_bench","stateful_monte_carlo")
OUTCOMES=("1","X","2")
class CoordinatorError(ValueError): pass
@dataclass(frozen=True)
class EvidenceBundle:
    acquisition_id:str
    acquired_at_utc:str
    source_id:str
    payload:Mapping[str,Any]
@dataclass(frozen=True)
class RunSnapshot:
    run_name:str
    acquisition_id:str
    source_id:str
    acquired_at_utc:str
    payload_sha256:str
    report_json:str
    report_sha256:str

def _utc(v):
    if not isinstance(v,str): raise CoordinatorError("acquisition timestamp must be ISO-8601")
    try: d=datetime.fromisoformat(v.replace("Z","+00:00"))
    except ValueError as e: raise CoordinatorError("invalid acquisition timestamp") from e
    if d.tzinfo is None: raise CoordinatorError("acquisition timestamp must be timezone-aware")
    return d.astimezone(timezone.utc)
def _canonical(v):
    try: return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
    except (TypeError,ValueError) as e: raise CoordinatorError("data must be finite JSON-compatible") from e
def _digest(v): return hashlib.sha256(_canonical(v).encode()).hexdigest()
def _validate_bundle(b,n):
    if not isinstance(b,EvidenceBundle): raise CoordinatorError(f"{n}: provider must return EvidenceBundle")
    if not b.acquisition_id or not b.source_id: raise CoordinatorError(f"{n}: acquisition and source IDs mandatory")
    _utc(b.acquired_at_utc)
    if not isinstance(b.payload,Mapping): raise CoordinatorError(f"{n}: payload must be mapping")
    _canonical(b.payload)
def _num(v,label):
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(float(v)):
        raise CoordinatorError(f"{label}: required finite numeric input missing or UNKNOWN")
    return float(v)
def _vector(r,name,run,required,inputs):
    if not isinstance(r,Mapping) or r.get("status")!="CALIBRATED":
        raise CoordinatorError(f"{run}/{name}: output is not calibrated")
    p=r.get("probabilities")
    if not isinstance(p,Mapping) or set(p)!=set(OUTCOMES): raise CoordinatorError(f"{run}/{name}: exactly 1/X/2 required")
    p={k:_num(p[k],f"{run}/{name}/{k}") for k in OUTCOMES}
    if any(v<0 or v>1 for v in p.values()) or abs(sum(p.values())-1)>1e-9:
        raise CoordinatorError(f"{run}/{name}: probabilities must be in [0,1] and sum to 1")
    c=r.get("consumed_input_keys")
    if not isinstance(c,(list,tuple,set)): raise CoordinatorError(f"{run}/{name}: consumption audit mandatory")
    c=set(c)
    if not required.issubset(c): raise CoordinatorError(f"{run}/{name}: required inputs not consumed: {sorted(required-c)}")
    if not c.issubset(set(inputs)): raise CoordinatorError(f"{run}/{name}: claimed absent input consumption")
    lin=r.get("lineage")
    if not isinstance(lin,Mapping) or not lin.get("source_ids"): raise CoordinatorError(f"{run}/{name}: source lineage mandatory")
    return p

def compile_amd377_inputs(bundle,run_name,home_team_id,away_team_id,minimum_sample=5):
    """Compile four evidence windows into numeric inputs; preserve missing features as UNKNOWN."""
    try:
        from contract58321_amd377_parameter_pipeline import normalize_matches, derive_team_features
    except ImportError as exc:
        raise CoordinatorError("AMD377 parameter pipeline is not importable beside AMD378") from exc
    if run_name not in {"Run1","Run2-L"}: raise CoordinatorError("run_name must be Run1 or Run2-L")
    matches=normalize_matches(bundle.payload.get("matches"),bundle.source_id)
    hs,ascope=("all","all") if run_name=="Run1" else ("home","away")
    windows={"home":derive_team_features(matches,str(home_team_id),hs,bundle.source_id,minimum_sample),
             "away":derive_team_features(matches,str(away_team_id),ascope,bundle.source_id,minimum_sample)}
    inputs={}
    for side,w in windows.items():
        inputs[f"{side}_sample_size"]=float(w["sample_size"])
        inputs[f"{side}_venue_scope_code"]=0.0 if w["venue_scope"]=="all" else 1.0 if w["venue_scope"]=="home" else 2.0
        for name,param in w.get("parameters",{}).items():
            value=param.get("value")
            if value is not None and param.get("status") in {"REAL","DIRECT_VERIFIED","VERIFIED_DERIVED"}:
                inputs[f"{side}_{name}"]=_num(value,f"{side}_{name}")
    # AMD387: attach only validated goal-sequence-derived numeric features.
    # Full dual-provider provenance remains in bundle.payload and is frozen by AMD379.
    try:
        from contract58321_amd387_goal_evidence_bridge import attach_to_typed_inputs
    except ImportError as exc:
        raise CoordinatorError("AMD387 goal-evidence bridge is not importable beside AMD378") from exc
    goal_report=bundle.payload.get("amd387_goal_evidence")
    if goal_report is None:
        named_audit=bundle.payload.get("amd386_goal_sequence_crosscheck", {})
        goal_report=(named_audit.get("amd387_goal_evidence")
                     if isinstance(named_audit, Mapping) else None)
    if goal_report is None:
        goal_report={"status":"UNKNOWN_NO_AMD387_ENVELOPES","validated_goal_evidence":[]}
    if not isinstance(goal_report, Mapping):
        raise CoordinatorError("AMD387 evidence payload must be a mapping; malformed evidence is not a default")
    inputs=attach_to_typed_inputs(inputs, goal_report, minimum_matches=20)
    return inputs

class NativeDualRunCoordinator:
    """Run1 -> immutable Freeze -> Postmortem -> fresh independent Run2-L."""
    def __init__(self,acquire:Callable[[str],EvidenceBundle],compile_inputs:Callable[[EvidenceBundle,str],Mapping[str,Any]],engines:Mapping[str,Mapping[str,Any]],postmortem=None,clock:Callable[[],datetime]|None=None,execution_policy:str="strict"):
        if execution_policy not in {"strict","best_effort"}: raise CoordinatorError("execution_policy must be strict or best_effort")
        self.acquire,self.compile_inputs,self.engines=acquire,compile_inputs,engines
        self.postmortem=postmortem or (lambda frozen:None)
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        self.execution_policy=execution_policy
    def _engines(self,b,run):
        inputs=self.compile_inputs(b,run)
        if not isinstance(inputs,Mapping):
            raise CoordinatorError(f"{run}: typed input compiler must return a mapping")
        outs={}
        for name in ENGINE_NAMES:
            spec=self.engines.get(name)
            if not isinstance(spec,Mapping) or not callable(spec.get("run")):
                if self.execution_policy=="strict": raise CoordinatorError(f"{run}: missing engine {name}")
                outs[name]={"status":"BLOCKED_ENGINE_NOT_REGISTERED","required_inputs":list(spec.get("required_inputs",())) if isinstance(spec,Mapping) else [],"missing_inputs":[],"consumed_input_keys":[],"lineage":{"source_ids":[b.source_id]}}
                continue
            req=set(spec.get("required_inputs",()))
            goal_report=b.payload.get("amd387_goal_evidence")
            if goal_report is None:
                named_audit=b.payload.get("amd386_goal_sequence_crosscheck", {})
                goal_report=(named_audit.get("amd387_goal_evidence")
                             if isinstance(named_audit, Mapping) else None)
            amd387_source_ids=list(inputs.get("amd387_goal_source_ids", []))
            if not isinstance(amd387_source_ids, list) or any(not isinstance(x, str) or not x for x in amd387_source_ids):
                raise CoordinatorError(f"{run}: AMD387 validated source lineage is malformed")
            # When validated AMD387 features exist, every engine must explicitly
            # declare which of them it consumes. Otherwise the engine is not
            # allowed to claim a calibrated vector on an unconsumed evidence set.
            amd387_available={k for k,v in inputs.items()
                              if k.startswith("amd387_") and k != "amd387_goal_evidence_sample_size"
                              and isinstance(v,(int,float)) and not isinstance(v,bool)
                              and math.isfinite(float(v))}
            if amd387_available:
                declared=set(spec.get("amd387_required_inputs",()))
                if not declared or not declared.issubset(amd387_available):
                    message=f"{run}/{name}: validated AMD387 features not declared for numeric consumption: {sorted(amd387_available-declared)}"
                    if self.execution_policy=="strict": raise CoordinatorError(message)
                    outs[name]={"status":"BLOCKED_AMD387_NOT_CONSUMED","required_inputs":sorted(req),
                                "missing_inputs":sorted(amd387_available-declared),
                                "consumed_input_keys":[],"lineage":{"source_ids":[b.source_id]}}
                    continue
                req |= declared
            if not req:
                if self.execution_policy=="strict": raise CoordinatorError(f"{run}/{name}: required input schema empty")
                outs[name]={"status":"BLOCKED_EMPTY_INPUT_SCHEMA","required_inputs":[],"missing_inputs":[],"consumed_input_keys":[],"lineage":{"source_ids":[b.source_id]}}
                continue
            missing=sorted(k for k in req if k not in inputs or inputs[k] is None or isinstance(inputs[k],bool) or not isinstance(inputs[k],(int,float)) or not math.isfinite(float(inputs[k])))
            if missing:
                if self.execution_policy=="strict":
                    label="UNKNOWN" if any(k in inputs and inputs[k] is None for k in missing) else "absent"
                    raise CoordinatorError(f"{run}/{name}: required input {missing[0]} {label}")
                outs[name]={"status":"BLOCKED_MISSING_INPUTS","required_inputs":sorted(req),"missing_inputs":missing,"consumed_input_keys":[],"lineage":{"source_ids":[b.source_id]}}
                continue
            try:
                r=spec["run"](dict(inputs))
            except Exception as exc:
                if self.execution_policy=="strict": raise
                outs[name]={"status":"ENGINE_ERROR","required_inputs":sorted(req),"missing_inputs":[],"consumed_input_keys":[],"lineage":{"source_ids":[b.source_id]},"error_type":type(exc).__name__,"error":str(exc)}
                continue
            if not isinstance(r,Mapping):
                if self.execution_policy=="strict": raise CoordinatorError(f"{run}/{name}: engine result must be a mapping")
                outs[name]={"status":"ENGINE_OUTPUT_REJECTED","required_inputs":sorted(req),"missing_inputs":[],"consumed_input_keys":[],"lineage":{"source_ids":[b.source_id]},"error":"non-mapping result"}
                continue
            if r.get("status")!="CALIBRATED":
                if self.execution_policy=="strict": _vector(r,name,run,req,inputs)
                outs[name]={"status":str(r.get("status","UNSPECIFIED")),"required_inputs":sorted(req),"missing_inputs":[],"consumed_input_keys":list(r.get("consumed_input_keys",[])),"lineage":dict(r.get("lineage",{"source_ids":[b.source_id]})),"diagnostics":r.get("diagnostics")}
                continue
            try:
                probs=_vector(r,name,run,req,inputs)
                engine_lineage=dict(r["lineage"])
                consumed=set(r["consumed_input_keys"])
                consumed_amd387={k for k in req if k.startswith("amd387_")}
                if consumed_amd387 and not set(amd387_source_ids).issubset(set(engine_lineage.get("source_ids", []))):
                    raise CoordinatorError(f"{run}/{name}: AMD387 provider lineage missing from engine output")
                outs[name]={"probabilities":probs,"consumed_input_keys":sorted(consumed),"lineage":engine_lineage,"status":"CALIBRATED","required_inputs":sorted(req),"missing_inputs":[]}
            except Exception as exc:
                if self.execution_policy=="strict": raise
                outs[name]={"status":"ENGINE_OUTPUT_REJECTED","required_inputs":sorted(req),"missing_inputs":[],"consumed_input_keys":list(r.get("consumed_input_keys",[])),"lineage":dict(r.get("lineage",{"source_ids":[b.source_id]})),"error_type":type(exc).__name__,"error":str(exc)}
        goal_report=b.payload.get("amd387_goal_evidence")
        if goal_report is None:
            named_audit=b.payload.get("amd386_goal_sequence_crosscheck", {})
            goal_report=(named_audit.get("amd387_goal_evidence")
                         if isinstance(named_audit, Mapping) else None)
        validated_goal_rows=(goal_report.get("validated_goal_evidence", [])
                             if isinstance(goal_report, Mapping) else [])
        goal_lineage=sorted({line.get("source_id") for row in validated_goal_rows
                             for line in row.get("provider_lineage", [])
                             if isinstance(line,Mapping) and line.get("source_id")})
        return {"run_name":run,"acquisition_id":b.acquisition_id,"source_id":b.source_id,
                "acquired_at_utc":b.acquired_at_utc,"payload_sha256":_digest(b.payload),
                "typed_inputs":dict(inputs),"evidence_lineage":{"amd387_goal_source_ids":goal_lineage,
                "amd387_goal_evidence_count":len(validated_goal_rows)},"engines":outs}
    def execute(self):
        b1=self.acquire("Run1"); _validate_bundle(b1,"Run1"); r1=self._engines(b1,"Run1")
        boundary=freeze_run1(
            r1, acquisition_id=b1.acquisition_id, source_id=b1.source_id,
            acquired_at_utc=b1.acquired_at_utc,
            frozen_at_utc=self.clock().astimezone(timezone.utc).isoformat(),
            evidence_payload=b1.payload,
        )
        snap=RunSnapshot("Run1",b1.acquisition_id,b1.source_id,b1.acquired_at_utc,
                         r1["payload_sha256"],boundary.report_json,boundary.report_sha256)
        pm=self.postmortem(json.loads(snap.report_json))
        boundary.verify()
        b2=self.acquire("Run2-L"); _validate_bundle(b2,"Run2-L")
        try:
            validate_run2l_after_freeze(
                boundary, acquisition_id=b2.acquisition_id, source_id=b2.source_id,
                acquired_at_utc=b2.acquired_at_utc, evidence_payload=b2.payload,
            )
        except Exception as exc:
            # Keep the coordinator's public error contract stable while preserving
            # the specific FreezeBoundary failure as the chained cause.
            raise CoordinatorError(str(exc)) from exc
        r2=self._engines(b2,"Run2-L")
        r1vec={n:r1["engines"][n]["probabilities"] for n in ENGINE_NAMES if r1["engines"][n].get("status")=="CALIBRATED" and "probabilities" in r1["engines"][n]}
        r2vec={n:r2["engines"][n]["probabilities"] for n in ENGINE_NAMES if r2["engines"][n].get("status")=="CALIBRATED" and "probabilities" in r2["engines"][n]}
        vec=list(r1vec.values())+list(r2vec.values())
        complete=len(r1vec)==4 and len(r2vec)==4
        if complete:
            # AMD340 requires the chronological holdout calibration artifact.
            # An equal-weight mean is diagnostic only and is never a substitute.
            m1={k:sum(v[k] for v in r1vec.values())/4 for k in OUTCOMES}
            m2={k:sum(v[k] for v in r2vec.values())/4 for k in OUTCOMES}
            gap=max(abs(m1[k]-m2[k]) for k in OUTCOMES)
            gate=gap<=.02+1e-12
            cal1=b1.payload.get("amd340_calibration")
            cal2=b2.payload.get("amd340_calibration")
            if not isinstance(cal1,Mapping) or not isinstance(cal2,Mapping) or _digest(cal1)!=_digest(cal2):
                fusion={"status":"BLOCKED_CHRONOLOGICAL_CALIBRATION_MISSING_OR_MISMATCH",
                        "method":"NO_UNCALIBRATED_OR_EQUAL_WEIGHT_FUSION","vector_count":8,
                        "probabilities":None,"run1_mean":m1,"run2l_mean":m2,
                        "max_run_gap_percentage_points":gap*100,"two_pp_gate_passed":False}
                gate=False
            else:
                engine_map={"native_score_core":"score_core",
                            "scoring_conceding_pathways":"pathway",
                            "event_player_coach_bench_runtime":"event_player_coach_bench",
                            "stateful_tactical_mc":"stateful_monte_carlo"}
                vectors={}
                for target,source in engine_map.items():
                    vectors[f"{target}:run1"]=r1vec[source]
                    vectors[f"{target}:run2l"]=r2vec[source]
                try:
                    from contract58321_amd371_fusion import fuse_eight_vectors
                    calibrated=fuse_eight_vectors(vectors,dict(cal1))
                    raw=calibrated["probabilities"]
                    fused={"1":raw["p1"],"X":raw["px"],"2":raw["p2"]}
                    fusion={"status":calibrated["status"] if gate else "BLOCKED_RUN1_RUN2L_DISAGREEMENT",
                            "method":"AMD340_CHRONOLOGICAL_EIGHT_VECTOR_CALIBRATION",
                            "vector_count":8,"probabilities":fused,"run1_mean":m1,"run2l_mean":m2,
                            "max_run_gap_percentage_points":gap*100,"two_pp_gate_passed":gate,
                            "calibration_id":calibrated["calibration_id"],
                            "holdout_matches":calibrated["holdout_matches"],
                            "fusion_input_sha256":calibrated["fusion_input_sha256"],
                            "double_chance":calibrated["double_chance"]}
                except Exception as exc:
                    fusion={"status":"BLOCKED_CALIBRATION_OR_FUSION_VALIDATION",
                            "method":"NO_PARTIAL_FUSION","vector_count":8,"probabilities":None,
                            "run1_mean":m1,"run2l_mean":m2,
                            "max_run_gap_percentage_points":gap*100,"two_pp_gate_passed":False,
                            "error_type":type(exc).__name__,"error":str(exc)}
                    gate=False
        else:
            gap=None; gate=False
            fusion={"status":"BLOCKED_INCOMPLETE_CALIBRATED_VECTOR_SET","method":"NO_PARTIAL_FUSION","vector_count":len(vec),"required_vector_count":8,"run1_calibrated_vectors":len(r1vec),"run2l_calibrated_vectors":len(r2vec),"probabilities":None,"missing_run1_engines":[n for n in ENGINE_NAMES if n not in r1vec],"missing_run2l_engines":[n for n in ENGINE_NAMES if n not in r2vec],"two_pp_gate_passed":False}
        return {"contract":"58321","coordinator":"AMD378-AMD380-1.1.0","execution_policy":self.execution_policy,"run1":r1,
                "freeze":{"sha256":snap.report_sha256,"payload_sha256":snap.payload_sha256,
                          "acquisition_id":snap.acquisition_id,"source_id":snap.source_id,"report_json":snap.report_json},
                "postmortem":{"executed":True,"result":pm},"run2l":r2,
                "fusion":fusion,
                "release_status":"ELIGIBLE_FOR_DOWNSTREAM_GATES" if gate else "BLOCKED_INCOMPLETE_OR_RUN_DISAGREEMENT",
                "release_authorized":False,
                "release_reason":"Eight calibrated vectors, chronological calibration, T-10, lineup/evidence gates and contract release authorization are independently required."}
