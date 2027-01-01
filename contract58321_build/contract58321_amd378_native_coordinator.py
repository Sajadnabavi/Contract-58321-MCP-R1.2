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
    return inputs

class NativeDualRunCoordinator:
    """Run1 -> immutable Freeze -> Postmortem -> fresh independent Run2-L."""
    def __init__(self,acquire:Callable[[str],EvidenceBundle],compile_inputs:Callable[[EvidenceBundle,str],Mapping[str,Any]],engines:Mapping[str,Mapping[str,Any]],postmortem=None,clock:Callable[[],datetime]|None=None):
        self.acquire,self.compile_inputs,self.engines=acquire,compile_inputs,engines
        self.postmortem=postmortem or (lambda frozen:None)
        self.clock=clock or (lambda:datetime.now(timezone.utc))
    def _engines(self,b,run):
        inputs=self.compile_inputs(b,run)
        if not isinstance(inputs,Mapping) or not inputs: raise CoordinatorError(f"{run}: typed input compiler returned no inputs")
        outs={}
        for name in ENGINE_NAMES:
            spec=self.engines.get(name)
            if not isinstance(spec,Mapping) or not callable(spec.get("run")): raise CoordinatorError(f"{run}: missing engine {name}")
            req=set(spec.get("required_inputs",()))
            if not req: raise CoordinatorError(f"{run}/{name}: required input schema empty")
            for k in req:
                if k not in inputs: raise CoordinatorError(f"{run}/{name}: required input {k} absent")
                _num(inputs[k],f"{run}/{name}/{k}")
            r=spec["run"](dict(inputs)); probs=_vector(r,name,run,req,inputs)
            outs[name]={"probabilities":probs,"consumed_input_keys":sorted(r["consumed_input_keys"]),"lineage":dict(r["lineage"]),"status":r["status"]}
        return {"run_name":run,"acquisition_id":b.acquisition_id,"source_id":b.source_id,"acquired_at_utc":b.acquired_at_utc,"payload_sha256":_digest(b.payload),"typed_inputs":dict(inputs),"engines":outs}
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
        vec=[r1["engines"][n]["probabilities"] for n in ENGINE_NAMES]+[r2["engines"][n]["probabilities"] for n in ENGINE_NAMES]
        fused={k:sum(v[k] for v in vec)/8 for k in OUTCOMES}
        m1={k:sum(r1["engines"][n]["probabilities"][k] for n in ENGINE_NAMES)/4 for k in OUTCOMES}
        m2={k:sum(r2["engines"][n]["probabilities"][k] for n in ENGINE_NAMES)/4 for k in OUTCOMES}
        gap=max(abs(m1[k]-m2[k]) for k in OUTCOMES); gate=gap<=.02+1e-12
        return {"contract":"58321","coordinator":"AMD378-1.0.0","run1":r1,
                "freeze":{"sha256":snap.report_sha256,"payload_sha256":snap.payload_sha256,
                          "acquisition_id":snap.acquisition_id,"source_id":snap.source_id,"report_json":snap.report_json},
                "postmortem":{"executed":True,"result":pm},"run2l":r2,
                "fusion":{"method":"equal_weight_mean_of_eight_engine_vectors","vector_count":8,
                          "probabilities":fused,"run1_mean":m1,"run2l_mean":m2,
                          "max_run_gap_percentage_points":gap*100,"two_pp_gate_passed":gate},
                "release_status":"ELIGIBLE_FOR_DOWNSTREAM_GATES" if gate else "BLOCKED_RUN_DISAGREEMENT",
                "release_authorized":False,
                "release_reason":"Coordinator does not replace chronological calibration, T-10, lineup/evidence gates or contract release authorization."}
