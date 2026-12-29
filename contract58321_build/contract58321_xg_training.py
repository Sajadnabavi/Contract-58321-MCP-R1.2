"""AMD303: source- and availability-gated chronological xG training."""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json, math
from statistics import mean, pstdev
from typing import Any, Mapping, Sequence

RUN_SCOPES={"RUN1":("home_all_venue","away_all_venue"),
            "RUN2L":("home_home_only","away_away_only")}
FEATURES=("xg_for_per_match","xg_against_per_match",
          "shots_for_per_match","shots_against_per_match")
MIN_TRAIN, MIN_HOLDOUT = 200, 100


class XGTrainingError(ValueError):
    pass


def _utc(v: Any) -> datetime:
    if not isinstance(v,str):
        raise XGTrainingError("timestamp must be ISO-8601")
    try: d=datetime.fromisoformat(v.replace("Z","+00:00"))
    except ValueError as e: raise XGTrainingError("invalid ISO-8601 timestamp") from e
    if d.tzinfo is None or d.utcoffset() is None:
        raise XGTrainingError("timestamp must include timezone")
    return d.astimezone(timezone.utc)


def _num(v: Any, name: str) -> float:
    if isinstance(v,bool):
        raise XGTrainingError(name+" must be finite and non-negative")
    try: x=float(v)
    except (TypeError,ValueError) as e: raise XGTrainingError(name+" must be numeric") from e
    if not math.isfinite(x) or x<0: raise XGTrainingError(name+" must be finite and non-negative")
    return x


def _hash(v: Any) -> str:
    return sha256(json.dumps(v,sort_keys=True,separators=(",",":"),default=str,
                             allow_nan=False).encode()).hexdigest()


def _profile(rows: Sequence[Mapping[str,Any]]) -> dict[str,float]:
    if len(rows)<5: raise XGTrainingError("five prior matches required per profile")
    return {
        "xg_for_per_match":mean([x["xg_for"] for x in rows]),
        "xg_against_per_match":mean([x["xg_against"] for x in rows]),
        "shots_for_per_match":mean([x["shots_for"] for x in rows]),
        "shots_against_per_match":mean([x["shots_against"] for x in rows]),
    }


def build_xg_training_rows(matches: Sequence[Mapping[str,Any]], *, max_history: int=10):
    """Past-only xG features and separately cutoff-gated result labels.

    xg_available_at_utc governs whether a historical performance feature was
    observable before a later match kickoff. result_available_at_utc governs
    whether that match's target score may enter a training set for the forecast
    cutoff. These timestamps are not interchangeable.
    """
    if max_history<5: raise XGTrainingError("max_history must be at least five")
    required=("match_id","kickoff_utc","home_team_id","away_team_id","home_goals","away_goals",
              "xg_home","xg_away","shots_home","shots_away","xg_available_at_utc",
              "result_available_at_utc","source_url","source_id","dependency_group","xg_provider","xg_definition","status")
    normalized=[]; seen=set()
    for raw in matches:
        if not isinstance(raw,Mapping) or any(k not in raw for k in required):
            raise XGTrainingError("missing score, xG, availability or source-lineage field")
        when=_utc(raw["kickoff_utc"])
        xg_available=_utc(raw["xg_available_at_utc"])
        result_available=_utc(raw["result_available_at_utc"])
        mid=str(raw["match_id"]).strip(); h=str(raw["home_team_id"]).strip(); a=str(raw["away_team_id"]).strip()
        if not mid or mid in seen or not h or not a or h==a:
            raise XGTrainingError("duplicate or invalid match identity")
        if raw["status"]!="REAL_PROVIDER_DATA":
            raise XGTrainingError("only real provider xG rows are trainable")
        if not str(raw["source_url"]).startswith("https://") or not raw["source_id"] or not raw["dependency_group"]:
            raise XGTrainingError("source URL, ID and dependency group required")
        if not str(raw["xg_provider"]).strip() or not str(raw["xg_definition"]).strip():
            raise XGTrainingError("provider and xG definition/version required")
        hg,ag=int(raw["home_goals"]),int(raw["away_goals"])
        if hg<0 or ag<0: raise XGTrainingError("negative score")
        r=dict(raw); r.update(match_id=mid,kickoff_utc=when.isoformat(),
            xg_available_at_utc=xg_available.isoformat(),
            result_available_at_utc=result_available.isoformat(),
            home_team_id=h,away_team_id=a,
            home_goals=hg,away_goals=ag,
            xg_home=_num(raw["xg_home"],"xg_home"),xg_away=_num(raw["xg_away"],"xg_away"),
            shots_home=_num(raw["shots_home"],"shots_home"),shots_away=_num(raw["shots_away"],"shots_away"))
        normalized.append((when,r)); seen.add(mid)
    normalized.sort(key=lambda z:(z[0],z[1]["match_id"]))
    history={}; out={"RUN1":[],"RUN2L":[]}
    for when,m in normalized:
        hid,aid=m["home_team_id"],m["away_team_id"]
        ha,aa=history.get(hid,[]),history.get(aid,[])
        hh=[x for x in ha if x["venue"]=="home"]
        aa_venue=[x for x in aa if x["venue"]=="away"]
        def eligible(xs): return [x for x in xs if _utc(x["xg_available_at_utc"])<=when]
        ha,aa,hh,aa_venue=map(eligible,(ha,aa,hh,aa_venue))
        base={"match_id":m["match_id"],"kickoff_utc":when.isoformat(),
              "home_goals":m["home_goals"],"away_goals":m["away_goals"],
              "result_available_at_utc":m["result_available_at_utc"],
              "target_source_id":m["source_id"]}
        if len(ha)>=5 and len(aa)>=5:
            hs,as_=ha[-max_history:],aa[-max_history:]
            out["RUN1"].append({**base,"scope_features":{
                "home_all_venue":_profile(hs),"away_all_venue":_profile(as_)},
                "feature_match_ids":{"home":[x["match_id"] for x in hs],"away":[x["match_id"] for x in as_]}})
        if len(hh)>=5 and len(aa_venue)>=5:
            hs,as_=hh[-max_history:],aa_venue[-max_history:]
            out["RUN2L"].append({**base,"scope_features":{
                "home_home_only":_profile(hs),"away_away_only":_profile(as_)},
                "feature_match_ids":{"home":[x["match_id"] for x in hs],"away":[x["match_id"] for x in as_]}})
        history.setdefault(hid,[]).append({"match_id":m["match_id"],"venue":"home",
            "xg_available_at_utc":m["xg_available_at_utc"],"xg_for":m["xg_home"],"xg_against":m["xg_away"],
            "shots_for":m["shots_home"],"shots_against":m["shots_away"]})
        history.setdefault(aid,[]).append({"match_id":m["match_id"],"venue":"away",
            "xg_available_at_utc":m["xg_available_at_utc"],"xg_for":m["xg_away"],"xg_against":m["xg_home"],
            "shots_for":m["shots_away"],"shots_against":m["shots_home"]})
    return out


def _solve(a,b):
    a=[list(map(float,r))+[float(b[i])] for i,r in enumerate(a)]; n=len(b)
    for c in range(n):
        p=max(range(c,n),key=lambda r:abs(a[r][c]))
        if abs(a[p][c])<1e-12: raise XGTrainingError("singular ridge matrix")
        a[c],a[p]=a[p],a[c]; s=a[c][c]; a[c]=[v/s for v in a[c]]
        for r in range(n):
            if r!=c:
                f=a[r][c]
                if f: a[r]=[x-f*y for x,y in zip(a[r],a[c])]
    return [a[i][-1] for i in range(n)]


def _fit(rows,scopes,target,ridge):
    names=[(s,f) for s in scopes for f in FEATURES]
    raw=[[float(r["scope_features"][s][f]) for s,f in names] for r in rows]
    means=[mean([r[j] for r in raw]) for j in range(len(names))]
    scales=[max(pstdev([r[j] for r in raw]),1e-6) for j in range(len(names))]
    x=[[1.0]+[(v-means[j])/scales[j] for j,v in enumerate(r)] for r in raw]
    y=[math.log1p(float(r[target])) for r in rows]; p=len(x[0])
    gram=[[sum(v[i]*v[j] for v in x)+(ridge if i==j and i else 0.0)
           for j in range(p)] for i in range(p)]
    rhs=[sum(v[i]*z for v,z in zip(x,y)) for i in range(p)]
    return {"names":names,"means":means,"scales":scales,"beta":_solve(gram,rhs),"ridge":ridge}


def _predict(model,row):
    vals=[float(row["scope_features"][s][f]) for s,f in model["names"]]
    z=model["beta"][0]+sum(model["beta"][i+1]*(v-model["means"][i])/model["scales"][i]
                           for i,v in enumerate(vals))
    return max(0.05,min(5.0,math.expm1(z)))


def _probs(lh,la):
    def pmf(l):
        p=[math.exp(-l)]
        for k in range(1,81):
            p.append(p[-1]*l/k)
            if k>l and 1.0-sum(p)<1e-14: break
        return p
    hp,ap=pmf(lh),pmf(la); out={"1":0.0,"X":0.0,"2":0.0}
    for h,ph in enumerate(hp):
        for a,pa in enumerate(ap): out["1" if h>a else "2" if h<a else "X"]+=ph*pa
    total=sum(out.values())
    if not math.isfinite(total) or total<=0: raise ArithmeticError("invalid Poisson distribution")
    return {k:v/total for k,v in out.items()}


def _metrics(rows,hm,am,baseline):
    bs=[]; ll=[]
    for r in rows:
        p=_probs(_predict(hm,r) if hm else baseline[0],
                 _predict(am,r) if am else baseline[1])
        actual="1" if r["home_goals"]>r["away_goals"] else "2" if r["home_goals"]<r["away_goals"] else "X"
        bs.append(sum((p[c]-(c==actual))**2 for c in ("1","X","2")))
        ll.append(-math.log(max(p[actual],1e-15)))
    return mean(bs),mean(ll)


def train_xg_run(rows,run_id,*,kickoff_utc,ridge=10.0,min_train=MIN_TRAIN,min_holdout=MIN_HOLDOUT):
    if run_id not in RUN_SCOPES: raise XGTrainingError("run_id must be RUN1 or RUN2L")
    cutoff=_utc(kickoff_utc); ordered=sorted(rows,key=lambda x:_utc(x["kickoff_utc"]))
    if len({str(x["match_id"]) for x in ordered})!=len(ordered): raise XGTrainingError("duplicate training IDs")
    for row in ordered:
        if not isinstance(row,Mapping) or not row.get("result_available_at_utc"):
            raise XGTrainingError("every training target requires result_available_at_utc")
        match_time=_utc(row["kickoff_utc"])
        label_available=_utc(row["result_available_at_utc"])
        if match_time>=cutoff: raise XGTrainingError("post-fixture training row")
        if label_available>cutoff:
            raise XGTrainingError("training target result was not available by the prediction cutoff")
    if ridge<0 or min_train<1 or min_holdout<1: raise XGTrainingError("invalid training controls")
    split=int(len(ordered)*0.8); train,holdout=ordered[:split],ordered[split:]
    if len(train)<min_train or len(holdout)<min_holdout:
        return {"status":"BLOCKED_INSUFFICIENT_CHRONOLOGICAL_XG_DATA","run_id":run_id,
                "training_n":len(train),"holdout_n":len(holdout),"registry":[]}
    scopes=RUN_SCOPES[run_id]
    hm=_fit(train,scopes,"home_goals",ridge); am=_fit(train,scopes,"away_goals",ridge)
    baseline=(mean([r["home_goals"] for r in train]),mean([r["away_goals"] for r in train]))
    bb,bl=_metrics(holdout,None,None,baseline); mb,ml=_metrics(holdout,hm,am,baseline)
    vid=_hash({"run":run_id,"train":[r["match_id"] for r in train],
               "holdout":[r["match_id"] for r in holdout],"model":[mb,ml],"baseline":[bb,bl]})
    if not (mb<bb and ml<bl):
        return {"status":"BLOCKED_XG_HOLDOUT_NOT_BETTER_THAN_RESULTS_BASELINE","run_id":run_id,
                "training_n":len(train),"holdout_n":len(holdout),"baseline_brier":bb,
                "model_brier":mb,"baseline_logloss":bl,"model_logloss":ml,
                "validation_id":vid,"registry":[]}
    registry=[]
    training_ids=[str(r["match_id"]) for r in train]
    holdout_ids=[str(r["match_id"]) for r in holdout]
    all_ids=training_ids+holdout_ids
    source_ids=[str(r.get("target_source_id","")) for r in ordered]
    if any(not x for x in source_ids):
        raise XGTrainingError("every training and holdout row must retain a source record ID")
    data_fingerprint=_hash(all_ids)
    source_fingerprint=_hash(source_ids)
    training_start=_utc(train[0]["kickoff_utc"]).isoformat()
    training_end=_utc(train[-1]["kickoff_utc"]).isoformat()
    holdout_start=_utc(holdout[0]["kickoff_utc"]).isoformat()
    holdout_end=_utc(holdout[-1]["kickoff_utc"]).isoformat()
    for target,model in (("HOME",hm),("AWAY",am)):
        model_sha256=_hash(model)
        model_id="AMD303-XG-"+model_sha256[:16]
        proof={
            "run":run_id,"train":training_ids,"holdout":holdout_ids,
            "model":[mb,ml],"baseline":[bb,bl],
        }
        if _hash(proof)!=vid:
            raise XGTrainingError("internal validation proof fingerprint mismatch")
        common={"validation_id":vid,"model_id":model_id,"model_sha256":model_sha256,
            "ridge":ridge,"training_n":len(train),"holdout_n":len(holdout),
            "training_match_ids":training_ids,"holdout_match_ids":holdout_ids,
            "training_start_utc":training_start,"training_end_utc":training_end,
            "holdout_start_utc":holdout_start,"holdout_end_utc":holdout_end,
            "data_fingerprint":data_fingerprint,"source_fingerprint":source_fingerprint,
            "source_record_ids":source_ids,"baseline_brier":bb,"model_brier":mb,
            "baseline_logloss":bl,"model_logloss":ml,"registry_status":"VALIDATED_HOLDOUT"}
        for i,(scope,feature) in enumerate(model["names"]):
            registry.append({"run_id":run_id,"target":target,"scope":scope,"feature":feature,
                "coefficient":model["beta"][i+1],"center":model["means"][i],"scale":model["scales"][i],**common})
        registry.append({"run_id":run_id,"target":target,"scope":"GLOBAL","feature":"__INTERCEPT__",
            "coefficient":model["beta"][0],"center":0.0,"scale":1.0,**common})
    return {"status":"EXECUTED_XG_CHRONOLOGICAL_HOLDOUT_VALIDATED","run_id":run_id,
            "training_n":len(train),"holdout_n":len(holdout),"baseline_brier":bb,
            "model_brier":mb,"baseline_logloss":bl,"model_logloss":ml,
            "validation_id":vid,"registry":registry,
            "data_fingerprint":data_fingerprint,"source_fingerprint":source_fingerprint,
            "method":"Past-only xG/shots profiles; independent home/away ridge models; chronological 80/20 holdout; multiclass Poisson Brier and LogLoss.",
            "limitations":["Provider xG definitions require normalization.","Historical availability must be evidenced.",
                           "This model does not infer player/event/tactical effects.",
                           "Holdout success does not prove fixture execution or deployment."]}


def train_xg_both(rows,*,kickoff_utc,ridge=10.0):
    a=train_xg_run(rows.get("RUN1",()),"RUN1",kickoff_utc=kickoff_utc,ridge=ridge)
    b=train_xg_run(rows.get("RUN2L",()),"RUN2L",kickoff_utc=kickoff_utc,ridge=ridge)
    return {"amendment":"AMD303","run1":a,"run2l":b,
            "independence_audit":{"separate_training_rows":True,"separate_fits":True,"shared_coefficients":False}}
