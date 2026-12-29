"""AMD303: independent chronological draw calibration from real event features.

Feature availability is checked against the historical fixture kickoff;
result-label availability is checked against the later forecast cutoff.
They must never share one ambiguous timestamp.
"""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json, math
from statistics import mean, pstdev
from typing import Any, Mapping, Sequence

FEATURES = (
    "home_draw_persistence", "away_draw_persistence",
    "home_equalizer_conversion", "away_equalizer_conversion",
    "home_lead_protection_rate", "away_lead_protection_rate",
)
PARAMETERS = (
    ("home", "draw_persistence", "home_leading.home"),
    ("away", "draw_persistence", "home_leading.away"),
    ("home", "equalizer_conversion", "home_trailing.home"),
    ("away", "equalizer_conversion", "home_trailing.away"),
    ("home", "lead_protection_rate", "level.home"),
    ("away", "lead_protection_rate", "level.away"),
)

class DrawCalibrationError(ValueError): pass


def _utc(v: Any) -> datetime:
    if not isinstance(v, str): raise DrawCalibrationError("timestamp must be ISO-8601")
    try: d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as e: raise DrawCalibrationError("invalid ISO-8601 timestamp") from e
    if d.tzinfo is None or d.utcoffset() is None: raise DrawCalibrationError("timezone required")
    return d.astimezone(timezone.utc)


def _solve(a, b):
    n=len(b); m=[list(map(float,row))+[float(b[i])] for i,row in enumerate(a)]
    for c in range(n):
        p=max(range(c,n),key=lambda r:abs(m[r][c]))
        if abs(m[p][c])<1e-12: raise DrawCalibrationError("singular calibration matrix")
        m[c],m[p]=m[p],m[c]; d=m[c][c]; m[c]=[x/d for x in m[c]]
        for r in range(n):
            if r!=c:
                f=m[r][c]
                if f: m[r]=[x-f*y for x,y in zip(m[r],m[c])]
    return [m[i][-1] for i in range(n)]


def _sigmoid(z):
    if z >= 0:
        e=math.exp(-min(z,700)); return 1/(1+e)
    e=math.exp(max(z,-700)); return e/(1+e)


def _fit(x, y, ridge=1.0, iterations=80):
    p=len(x[0]); beta=[0.0]*p
    for _ in range(iterations):
        probs=[_sigmoid(sum(a*b for a,b in zip(row,beta))) for row in x]
        grad=[sum(row[j]*(target-prob) for row,target,prob in zip(x,y,probs))- (ridge*beta[j] if j else 0.0) for j in range(p)]
        h=[[sum(row[i]*row[j]*prob*(1-prob) for row,prob in zip(x,probs))+(ridge if i==j and i else 0.0)
            for j in range(p)] for i in range(p)]
        step=_solve(h,grad)
        beta=[b+s for b,s in zip(beta,step)]
        if max(abs(s) for s in step)<1e-8: break
    return beta


def _metrics(rows, probs):
    brier=mean([(p-float(r["actual_draw"]))**2 for r,p in zip(rows,probs)])
    logloss=mean([-(float(r["actual_draw"])*math.log(max(p,1e-15))+
                    (1-float(r["actual_draw"]))*math.log(max(1-p,1e-15))) for r,p in zip(rows,probs)])
    return brier,logloss


def train_draw_run(rows: Sequence[Mapping[str, Any]], run_id: str, *, kickoff_utc: str,
                   min_train: int=200, min_holdout: int=100, ridge: float=1.0) -> dict[str, Any]:
    if run_id not in ("RUN1","RUN2L"): raise DrawCalibrationError("run_id must be RUN1 or RUN2L")
    cutoff=_utc(kickoff_utc); normalized=[]; seen=set()
    for raw in rows:
        required=("match_id","kickoff_utc","feature_available_at_utc","result_available_at_utc",
                  "actual_draw","features","source_ids","status")
        if not isinstance(raw,Mapping) or any(k not in raw for k in required):
            raise DrawCalibrationError("missing target, time, feature or provenance field")
        mid=str(raw["match_id"])
        when=_utc(raw["kickoff_utc"])
        feature_available=_utc(raw["feature_available_at_utc"])
        result_available=_utc(raw["result_available_at_utc"])
        if not mid or mid in seen: raise DrawCalibrationError("duplicate/empty match ID")
        if when>=cutoff:
            raise DrawCalibrationError("post-cutoff training match")
        if feature_available>when:
            raise DrawCalibrationError("draw features were not available by the historical match kickoff")
        if result_available>cutoff:
            raise DrawCalibrationError("draw result label was not available by the prediction cutoff")
        if raw["status"]!="REAL_PROVIDER_DATA" or not raw["source_ids"]:
            raise DrawCalibrationError("only source-backed real event rows are trainable")
        if not isinstance(raw["actual_draw"],bool): raise DrawCalibrationError("actual_draw must be boolean")
        features=raw["features"]
        if not isinstance(features,Mapping): raise DrawCalibrationError("features must be an object")
        vals=[]
        for key in FEATURES:
            v=features.get(key)
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v):
                raise DrawCalibrationError("all six draw features must be finite and observed")
            if key.endswith("persistence") or key.endswith("conversion") or key.endswith("protection"):
                if not 0 <= v <= 1: raise DrawCalibrationError(f"{key} must be in [0,1]")
            vals.append(float(v))
        normalized.append((when,{**dict(raw),"match_id":mid,"features":dict(zip(FEATURES,vals))}))
        seen.add(mid)
    normalized.sort(key=lambda x:x[0])
    data=[x[1] for x in normalized]
    split=int(len(data)*0.8); train,holdout=data[:split],data[split:]
    if len(train)<min_train or len(holdout)<min_holdout:
        return {"status":"BLOCKED_INSUFFICIENT_REAL_EVENT_DATA","run_id":run_id,
                "training_n":len(train),"holdout_n":len(holdout),"registry":[]}
    if len({r["match_id"] for r in train}&{r["match_id"] for r in holdout}):
        raise DrawCalibrationError("train/holdout overlap")
    means=[mean([r["features"][k] for r in train]) for k in FEATURES]
    scales=[max(pstdev([r["features"][k] for r in train]),1e-5) for k in FEATURES]
    x=[[1.0]+[(r["features"][k]-means[j])/scales[j] for j,k in enumerate(FEATURES)] for r in train]
    y=[float(r["actual_draw"]) for r in train]
    beta=_fit(x,y,ridge=ridge)
    hx=[[1.0]+[(r["features"][k]-means[j])/scales[j] for j,k in enumerate(FEATURES)] for r in holdout]
    model_probs=[_sigmoid(sum(a*b for a,b in zip(row,beta))) for row in hx]
    prevalence=mean(y); baseline_probs=[prevalence]*len(holdout)
    mb,ml=_metrics(holdout,model_probs); bb,bl=_metrics(holdout,baseline_probs)
    validation_id=sha256(json.dumps({"run":run_id,"train":[r["match_id"] for r in train],
        "holdout":[r["match_id"] for r in holdout],"metrics":[bb,mb,bl,ml]},sort_keys=True).encode()).hexdigest()
    if not (mb<bb and ml<bl):
        return {"status":"BLOCKED_DRAW_HOLDOUT_NOT_BETTER_THAN_BASELINE","run_id":run_id,
                "training_n":len(train),"holdout_n":len(holdout),"baseline_brier":bb,
                "model_brier":mb,"baseline_logloss":bl,"model_logloss":ml,
                "validation_id":validation_id,"registry":[]}
    training_end=_utc(train[-1]["kickoff_utc"]).isoformat()
    holdout_start=_utc(holdout[0]["kickoff_utc"]).isoformat()
    holdout_end=_utc(holdout[-1]["kickoff_utc"]).isoformat()
    holdout_rows=[{"match_id":r["match_id"],"kickoff_utc":r["kickoff_utc"],
        "actual_draw":r["actual_draw"],"baseline_probability":prevalence,
        "model_probability":p} for r,p in zip(holdout,model_probs)]
    payload={"schema":"AMD288_DRAW_CALIBRATION_HOLDOUT_V1","run_id":run_id,
        "validation_id":validation_id,"training_end_utc":training_end,
        "holdout_start_utc":holdout_start,"holdout_end_utc":holdout_end,"rows":holdout_rows}
    digest=sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest()
    artifact_id="AMD303-DRAW-"+validation_id[:16]
    artifact={"artifact_id":artifact_id,"run_id":run_id,"immutable":True,
              "payload_sha256":digest,"payload":payload}
    registry=[]
    for j,(side,feature,param) in enumerate(PARAMETERS):
        registry.append({"run_id":run_id,"side":side,"feature":feature,"parameter":param,
            "coefficient":beta[j+1],"center":means[j],"scale":scales[j],
            "dependency_group":f"AMD303-DRAW:{run_id}:{param}",
            "model_id":"AMD303-DRAW-MODEL-"+validation_id[:16],
            "validation_id":validation_id,"training_end_utc":training_end,
            "holdout_start_utc":holdout_start,"holdout_end_utc":holdout_end,
            "holdout_n":len(holdout),"baseline_brier":bb,"model_brier":mb,
            "baseline_logloss":bl,"model_logloss":ml,
            "validation_artifact_id":artifact_id,"validation_artifact_sha256":digest})
    return {"status":"EXECUTED_DRAW_CHRONOLOGICAL_HOLDOUT_VALIDATED","run_id":run_id,
        "training_n":len(train),"holdout_n":len(holdout),"baseline_brier":bb,"model_brier":mb,
        "baseline_logloss":bl,"model_logloss":ml,"validation_id":validation_id,
        "registry":registry,"artifact":artifact,"calibration":"independent binary draw logistic regression",
        "limitations":["Requires real complete event features and availability-before-kickoff evidence.",
                       "Binary draw calibration does not alone validate full 1/X/2 calibration."]}


def train_draw_both(rows: Mapping[str, Sequence[Mapping[str, Any]]], *, kickoff_utc: str) -> dict[str, Any]:
    a=train_draw_run(rows.get("RUN1",()),"RUN1",kickoff_utc=kickoff_utc)
    b=train_draw_run(rows.get("RUN2L",()),"RUN2L",kickoff_utc=kickoff_utc)
    return {"run1":a,"run2l":b,"independence_audit":{"separate_rows":True,"separate_fits":True,"shared_coefficients":False}}
