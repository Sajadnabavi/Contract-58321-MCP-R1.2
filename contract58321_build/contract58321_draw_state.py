"""AMD270: event-timeline draw-state metrics and fail-closed stateful parameter adapter.

Requires complete, source-linked event timelines. Final scores alone cannot be
used to infer equalizer access, conversion, draw persistence or lead protection.
"""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json, math
from statistics import mean
from typing import Any, Mapping, Sequence

class DrawStateError(ValueError):
    pass

ATTACK_TYPES={"shot","shot_on_target","big_chance","box_entry"}
STATES=("level","leading","trailing")
PARAMETERS=("home_leading.home","home_leading.away","home_trailing.home",
            "home_trailing.away","level.home","level.away")


def _utc(v):
    if not isinstance(v,str): raise DrawStateError("match_utc must be timezone-aware ISO-8601")
    try: d=datetime.fromisoformat(v.replace("Z","+00:00"))
    except ValueError as e: raise DrawStateError("invalid match_utc") from e
    if d.tzinfo is None or d.utcoffset() is None: raise DrawStateError("match_utc must be timezone-aware")
    return d.astimezone(timezone.utc)


def _state(score_home,score_away,team_is_home):
    own,opp=(score_home,score_away) if team_is_home else (score_away,score_home)
    return "leading" if own>opp else "trailing" if own<opp else "level"


def _one_match(row):
    required=("match_id","match_utc","source_id","evidence_record_id","team_id","opponent_team_id",
              "team_is_home","venue","events_complete","match_duration_minutes","events")
    if any(k not in row for k in required): raise DrawStateError("event match row missing mandatory provenance/identity fields")
    if row["events_complete"] is not True: raise DrawStateError("complete event timeline is mandatory")
    if row["team_id"] is None or row["opponent_team_id"] is None or row["team_id"]==row["opponent_team_id"]:
        raise DrawStateError("distinct team and opponent IDs required")
    if not isinstance(row["team_is_home"],bool): raise DrawStateError("team_is_home must be boolean")
    duration=float(row["match_duration_minutes"])
    if not math.isfinite(duration) or not 90<=duration<=130: raise DrawStateError("explicit match duration must be in [90,130]")
    _utc(row["match_utc"])
    events=row["events"]
    if not isinstance(events,list) or not events: raise DrawStateError("complete event list required")
    if any(not isinstance(ev,Mapping) for ev in events): raise DrawStateError("malformed event")
    event_ids=[str(ev.get("event_id","")) for ev in events]
    if any(not event_id for event_id in event_ids) or len(set(event_ids))!=len(event_ids):
        raise DrawStateError("every event requires a unique non-empty event_id")
    try:
        ordered=sorted(events,key=lambda e:(float(e.get("minute",-1)),str(e.get("event_id",""))))
    except (TypeError,ValueError,OverflowError) as exc:
        raise DrawStateError("event ordering fields are invalid") from exc
    if events!=ordered: raise DrawStateError("events must be supplied in chronological order")
    segments={"level":0.0,"leading":0.0,"trailing":0.0}
    attacks={"level":0,"leading":0,"trailing":0}
    trailing_episodes=lead_episodes=lead_losses=equalizers=late_equalizers=recovered_episodes=0
    late_trailing_minutes=0.0
    state="level"; last_minute=0.0; had_trailing=False; had_lead=False
    transitions=[]
    for ev in events:
        if not isinstance(ev,Mapping): raise DrawStateError("malformed event")
        minute=ev.get("minute")
        if isinstance(minute,bool) or not isinstance(minute,(int,float)) or not math.isfinite(float(minute)) or not 0<=minute<=duration:
            raise DrawStateError("event minute outside explicit match duration")
        if float(minute)<last_minute:
            raise DrawStateError("event timestamps must be non-decreasing")
        typ=str(ev.get("type","")).lower()
        actor="team" if ev.get("team_id")==row["team_id"] else "opponent" if ev.get("team_id")==row["opponent_team_id"] else None
        before=ev.get("score_state_before")
        if before not in STATES: raise DrawStateError("every recognized event requires score_state_before")
        if before!=state: raise DrawStateError("event score-state sequence conflicts with preceding goal transitions")
        segments[state]+=float(minute)-last_minute
        if state=="trailing" and minute>75: late_trailing_minutes+=float(minute)-max(last_minute,75.0)
        if typ in ATTACK_TYPES and actor=="team":
            attacks[state]+=1
            if state=="trailing": had_trailing=True
        if typ=="goal":
            after=ev.get("score_state_after")
            if after not in STATES: raise DrawStateError("goal event requires score_state_after")
            if actor is None:
                raise DrawStateError("goal scorer must match the team or opponent identity")
            # A goal changes the score state deterministically. Do not trust
            # provider-supplied before/after labels unless the scoring side
            # makes that exact transition possible.
            expected_after = (
                ("leading" if actor=="team" else "trailing") if before=="level"
                else ("leading" if actor=="team" else "level") if before=="leading"
                else ("level" if actor=="team" else "trailing")
            )
            if after!=expected_after:
                raise DrawStateError("goal score_state_after is inconsistent with scorer and prior state")
            if actor=="team" and before=="trailing" and after=="level":
                equalizers+=1
                recovered_episodes+=1
                if minute>=75: late_equalizers+=1
            if before!="trailing" and after=="trailing": trailing_episodes+=1
            if before!="leading" and after=="leading": lead_episodes+=1;had_lead=True
            if before=="leading" and after!="leading": lead_losses+=1
            transitions.append({"minute":float(minute),"before":before,"after":after,"actor":actor})
            state=after
            last_minute=float(minute)
        # Event timestamps advance exposure even when the score does not change.
        last_minute=float(minute)
    segments[state]+=duration-last_minute
    if state=="trailing" and duration>75: late_trailing_minutes+=duration-max(last_minute,75.0)
    # A trailing episode that starts at 0-0 is not counted; it starts on the first transition to trailing.
    total_trailing=segments["trailing"]
    total_attacks=sum(attacks.values())
    return {
        "draw_persistence":segments["level"]/duration,
        "equalizer_access_per_90_trailing_minutes":attacks["trailing"]*90/total_trailing if total_trailing>0 else None,
        "equalizer_conversion":equalizers/attacks["trailing"] if attacks["trailing"]>0 else None,
        "lead_protection_rate":max(0,lead_episodes-lead_losses)/lead_episodes if lead_episodes>0 else None,
        "draw_recovery_per_trailing_episode":recovered_episodes/trailing_episodes if trailing_episodes>0 else None,
        "late_equalizer_hazard_per_90_trailing_minutes":late_equalizers*90/late_trailing_minutes if late_trailing_minutes>0 else None,
        "score_state_transitions":transitions,
        "state_minutes":segments,"attacks_by_state":attacks,
        "lead_episodes":lead_episodes,"lead_losses":lead_losses,
        "trailing_episodes":trailing_episodes,"equalizers":equalizers,"recovered_trailing_episodes":recovered_episodes,
        "late_equalizers":late_equalizers,"match_duration_minutes":duration,
        "sample_id":str(row["match_id"]),"source_id":str(row["source_id"]),
        "evidence_record_id":str(row["evidence_record_id"]),
    }


def _profile(rows:Sequence[Mapping[str,Any]],run_id:str,side:str,venue:str,kickoff_utc:str):
    if not isinstance(rows,(list,tuple)) or len(rows)<5: return {"status":"UNKNOWN_INSUFFICIENT_SAMPLE","required":5,"observed":len(rows),"features":{}}
    chosen=list(rows[:5]); ids=[str(x.get("match_id","")) for x in chosen]
    if any(not x for x in ids) or len(set(ids))!=5: raise DrawStateError("five distinct match IDs required")
    dates=[_utc(x.get("match_utc")) for x in chosen]
    kickoff=_utc(kickoff_utc)
    if any(d>=kickoff for d in dates): raise DrawStateError("post-kickoff event evidence is ineligible")
    if dates!=sorted(dates,reverse=True): raise DrawStateError("five event matches must be newest-first")
    if any(x.get("venue")!=venue for x in chosen) if venue!="all" else any(x.get("venue") not in ("home","away") for x in chosen):
        raise DrawStateError(f"{run_id}/{side}: venue scope contamination")
    matches=[_one_match(x) for x in chosen]
    keys=("draw_persistence","equalizer_access_per_90_trailing_minutes","equalizer_conversion",
          "lead_protection_rate","draw_recovery_per_trailing_episode","late_equalizer_hazard_per_90_trailing_minutes")
    features={}
    for key in keys:
        values=[m[key] for m in matches if m[key] is not None]
        features[key]={"value":mean(values) if values else None,"observed_matches":len(values),
                       "required_matches":5,"status":"VERIFIED_DERIVED" if len(values)==5 else "UNKNOWN_INSUFFICIENT_DENOMINATOR",
                       "method":"Mean of per-match event-derived rate; no missing-denominator imputation."}
    payload={"run":run_id,"side":side,"ids":ids,"matches":matches}
    return {"status":"VERIFIED_DERIVED_DESCRIPTIVE" if all(v["status"]=="VERIFIED_DERIVED" for v in features.values()) else "PARTIAL_UNKNOWN_DENOMINATOR",
            "run_id":run_id,"side":side,"venue_scope":venue,"sample_size":5,"match_ids":ids,
            "source_ids":sorted({m["source_id"] for m in matches}),
            "evidence_record_ids":sorted({m["evidence_record_id"] for m in matches}),
            "features":features,"match_metrics":matches,
            "fingerprint":sha256(json.dumps(payload,sort_keys=True,default=str).encode()).hexdigest(),
            "uncertainty":"Five-match descriptive event sample; not a calibrated forecast interval."}


def build_draw_state_package(*,kickoff_utc:str,run1_home:Sequence[Mapping[str,Any]],run1_away:Sequence[Mapping[str,Any]],
                             run2l_home_home:Sequence[Mapping[str,Any]],run2l_away_away:Sequence[Mapping[str,Any]]):
    profiles={
        "run1":{"home":_profile(run1_home,"RUN1","HOME","all",kickoff_utc),"away":_profile(run1_away,"RUN1","AWAY","all",kickoff_utc)},
        "run2l":{"home":_profile(run2l_home_home,"RUN2L","HOME","home",kickoff_utc),"away":_profile(run2l_away_away,"RUN2L","AWAY","away",kickoff_utc)},
    }
    complete=all(p["status"]=="VERIFIED_DERIVED_DESCRIPTIVE" for run in profiles.values() for p in run.values())
    return {"module":"AMD270_DRAW_STATE_NUMERICAL_FEATURES","status":"VERIFIED_DERIVED_DESCRIPTIVE" if complete else "PARTIAL",
            **profiles,"forecast_effect_status":"NOT_APPLIED_NO_VALIDATED_STATEFUL_COEFFICIENT_REGISTRY",
            "numeric_consumer":"contract58321_stateful.MatchConfig.state_effects",
            "probability_override":False}


def apply_draw_state_registry(package:Mapping[str,Any],run_id:str,registry:Sequence[Mapping[str,Any]]|None,
                              kickoff_utc:str):
    """Build MatchConfig.state_effects only from complete, chronological validated coefficients."""
    run_key={"RUN1":"run1","RUN2L":"run2l"}.get(run_id)
    if not run_key: raise DrawStateError("run_id must be RUN1 or RUN2L")
    if not registry: return {"status":"BLOCKED_NO_VALIDATED_DRAW_COEFFICIENTS","state_effects":None,"numeric_effect_applied":False}
    profiles=package[run_key]; seen=set(); result={k:[0.0,0.0] for k in ("home_leading","home_trailing","level")}
    required={"home_leading.home","home_leading.away","home_trailing.home","home_trailing.away","level.home","level.away"}
    consumed=set(); kickoff=_utc(kickoff_utc)
    state_sources={k:{"home":tuple(profiles["home"]["source_ids"]),"away":tuple(profiles["away"]["source_ids"])}
                   for k in ("home_leading","home_trailing","level")}
    for r in registry:
        fields=("run_id","side","feature","parameter","coefficient","center","scale","dependency_group","model_id","validation_id",
                "training_end_utc","holdout_start_utc","holdout_end_utc","holdout_n","baseline_brier","model_brier","baseline_logloss","model_logloss")
        if any(k not in r for k in fields): raise DrawStateError("draw coefficient registry missing required fields")
        if r["run_id"]!=run_id or r["side"] not in profiles: raise DrawStateError("draw registry run/side mismatch")
        if r["parameter"] not in required: raise DrawStateError("unsupported stateful consumer parameter")
        expected_side="home" if r["parameter"].endswith(".home") else "away"
        if r["side"]!=expected_side: raise DrawStateError("stateful consumer target must use the matching team's independent event profile")
        p=profiles[r["side"]]
        if p["status"]!="VERIFIED_DERIVED_DESCRIPTIVE": raise DrawStateError("draw coefficient cannot consume incomplete event profile")
        feature=p["features"].get(r["feature"])
        if not feature or feature["status"]!="VERIFIED_DERIVED" or feature["value"] is None: raise DrawStateError("draw feature is unknown or incomplete")
        vals=[float(r[k]) for k in ("coefficient","center","scale","baseline_brier","model_brier","baseline_logloss","model_logloss")]
        coef,center,scale,bb,mb,bl,ml=vals
        if not all(math.isfinite(x) for x in vals) or scale<=0 or min(bb,mb,bl,ml)<0: raise DrawStateError("invalid draw coefficient/metrics")
        train,hs,he=map(_utc,(r["training_end_utc"],r["holdout_start_utc"],r["holdout_end_utc"]))
        if not train<hs<=he<kickoff or int(r["holdout_n"])<100 or not r["model_id"] or not r["validation_id"]:
            raise DrawStateError("draw coefficient lacks chronological holdout/sample provenance")
        if not(mb<bb and ml<bl): raise DrawStateError("draw coefficient did not beat Brier and LogLoss baselines")
        dep=(r["side"],r["dependency_group"])
        if dep in seen: raise DrawStateError("duplicate draw dependency group would be reused across state parameters")
        seen.add(dep); consumed.add(r["parameter"])
        state,team=r["parameter"].split(".")
        result[state][0 if team=="home" else 1]+=coef*(float(feature["value"])-center)/scale
    if consumed!=required: return {"status":"BLOCKED_INCOMPLETE_STATE_PARAMETER_REGISTRY","state_effects":None,
                                   "missing_parameters":sorted(required-consumed),"numeric_effect_applied":False}
    return {"status":"EXECUTED_VALIDATED_DRAW_STATE_EFFECTS",
            "state_effects":{k:tuple(v) for k,v in result.items()},
            "state_effects_source_ids":{k:tuple(dict.fromkeys((*state_sources[k]["home"],*state_sources[k]["away"]))) for k in state_sources},
            "numeric_effect_applied":True,"consumer":"contract58321_stateful.MatchConfig.state_effects",
            "validated_parameters":sorted(consumed)}


def build_stateful_match_config(*,package:Mapping[str,Any],run_id:str,registry:Sequence[Mapping[str,Any]]|None,
                                kickoff_utc:str,home_lambda90:float,away_lambda90:float,
                                seed:int,simulations:int):
    """Bind validated draw parameters to the actual stateful MatchConfig consumer.

    Returns config=None unless the complete six-parameter registry passes validation.
    """
    gate=apply_draw_state_registry(package,run_id,registry,kickoff_utc)
    if gate["status"]!="EXECUTED_VALIDATED_DRAW_STATE_EFFECTS":
        return {"status":gate["status"],"config":None,"numeric_consumer":"NOT_EXECUTED",
                "numeric_effect_applied":False,"gate":gate}
    from contract58321_stateful import MatchConfig
    cfg=MatchConfig(home_lambda90=home_lambda90,away_lambda90=away_lambda90,
                   seed=seed,simulations=simulations,state_effects=gate["state_effects"],
                   state_effects_source_ids=gate["state_effects_source_ids"])
    cfg.validate()
    return {"status":"EXECUTED_VALIDATED_DRAW_STATE_EFFECTS",
            "config":cfg,"numeric_consumer":"contract58321_stateful.MatchConfig.state_effects",
            "numeric_effect_applied":True,"consumed_state_effects":gate["state_effects"],
            "consumed_state_effect_source_ids":gate["state_effects_source_ids"],
            "run_id":run_id}
