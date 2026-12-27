"""AMD269 league/team DNA: provenance-first features and fail-closed coefficient gate.

This module computes descriptive DNA from completed pre-kickoff results. It does
not pretend these summaries are calibrated forecast effects. A numerical effect
is permitted only through an explicitly versioned chronological holdout registry.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from statistics import mean, pstdev
from typing import Any, Mapping, Sequence

CLASSES = ("1", "X", "2")


class DNAEvidenceError(ValueError):
    pass


def _dt(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise DNAEvidenceError("timestamp must be ISO-8601")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DNAEvidenceError("invalid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise DNAEvidenceError("timestamp must be timezone-aware")
    return dt.astimezone(timezone.utc)


def _fingerprint(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _team_profile(rows: Sequence[Mapping[str, Any]], run_id: str, scope: str, kickoff_utc: str) -> dict[str, Any]:
    if len(rows) < 5:
        return {"status": "UNKNOWN_INSUFFICIENT_SAMPLE", "required": 5, "observed": len(rows),
                "features": {}, "match_ids": []}
    chosen = list(rows[:])
    kickoff = _dt(kickoff_utc)
    ids = [str(x.get("match_id", "")).strip() for x in chosen]
    if any(not x for x in ids) or len(set(ids)) != len(ids):
        raise DNAEvidenceError(f"{run_id}/{scope}: distinct non-empty match IDs required")
    gf, ga, draws, wins, losses = [], [], 0, 0, 0
    sources = []
    dates = []
    lineage_complete = True
    for row in chosen:
        when = _dt(row.get("date") or row.get("kickoff"))
        if when >= kickoff:
            raise DNAEvidenceError(f"{run_id}/{scope}: post-kickoff match is ineligible")
        dates.append(when)
        if scope == "HOME_HOME_ONLY" and str(row.get("venue", "")).lower() != "home":
            raise DNAEvidenceError("Run2-L home DNA must contain home matches only")
        if scope == "AWAY_AWAY_ONLY" and str(row.get("venue", "")).lower() != "away":
            raise DNAEvidenceError("Run2-L away DNA must contain away matches only")
        if row.get("status") not in ("REAL_PROVIDER_DATA", "VERIFIED", "VERIFIED_DERIVED"):
            lineage_complete = False
        try:
            a, b = int(row["goals_for"]), int(row["goals_against"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DNAEvidenceError(f"{run_id}/{scope}: invalid final score") from exc
        if a < 0 or b < 0:
            raise DNAEvidenceError("negative score is invalid")
        gf.append(a); ga.append(b)
        wins += a > b; draws += a == b; losses += a < b
        source = row.get("source_id")
        if not source and row.get("source_url") and row.get("match_id") is not None:
            host = str(row["source_url"]).split("/")[2] if "://" in str(row["source_url"]) else "unknown-provider"
            source = f"{host}:{row['match_id']}"
        if source:
            sources.append(str(source))
        else:
            lineage_complete = False
    if dates != sorted(dates, reverse=True) or len(set(dates)) != len(dates):
        raise DNAEvidenceError(f"{run_id}/{scope}: sample must be newest-first with distinct timestamps")
    n = len(chosen)
    metrics = {
        "wins_rate": wins / n, "draw_rate": draws / n, "losses_rate": losses / n,
        "points_per_match": (3 * wins + draws) / n,
        "goals_for_per_match": mean(gf), "goals_against_per_match": mean(ga),
        "goal_difference_per_match": mean([a-b for a,b in zip(gf,ga)]),
        "total_goals_per_match": mean([a+b for a,b in zip(gf,ga)]),
        "low_score_rate_0_0_or_1_1": sum((a,b) in ((0,0),(1,1)) for a,b in zip(gf,ga)) / n,
        "scoring_variability_sd": pstdev(gf),
        "conceding_variability_sd": pstdev(ga),
    }
    return {
        "status": "VERIFIED_DERIVED" if lineage_complete else "PARTIAL_SOURCE_LINEAGE",
        "run_id": run_id, "scope": scope, "sample_size": n, "match_ids": ids,
        "source_ids": sorted(set(sources)), "features": {k: round(float(v), 8) for k,v in metrics.items()},
        "method": "Counts and per-match rates from completed full-time results; no score or event imputation.",
        "uncertainty": "Descriptive finite-sample rates; no calibrated forecast interval.",
        "opponent_strength_adjustment": "UNKNOWN_NOT_AVAILABLE_IN_RESULTS_ONLY_SAMPLE",
        "coach_regime_adjustment": "UNKNOWN",
        "lineup_player_availability_adjustment": "UNKNOWN",
        "fingerprint": _fingerprint({"run_id":run_id,"scope":scope,"match_ids":ids,"features":metrics}),
    }


def _league_profile(snapshot_matches: Sequence[Mapping[str, Any]], kickoff_utc: str) -> dict[str, Any]:
    cutoff = _dt(kickoff_utc)
    rows = []
    seen = set()
    for match in snapshot_matches:
        if not isinstance(match, Mapping) or not match.get("finished") or not match.get("full_time_score"):
            continue
        mid = str(match.get("match_id", "")).strip()
        if not mid or mid in seen:
            continue
        try:
            when = _dt(match.get("kickoff"))
            h = int(match["full_time_score"]["home"]); a = int(match["full_time_score"]["away"])
        except (KeyError, TypeError, ValueError, DNAEvidenceError):
            continue
        if when >= cutoff or min(h,a) < 0:
            continue
        seen.add(mid); rows.append((mid,h,a))
    if len(rows) < 20:
        return {"status":"UNKNOWN_INSUFFICIENT_LEAGUE_SAMPLE","required":20,"observed":len(rows),
                "features":{},"match_ids":[x[0] for x in rows]}
    n=len(rows); home_w=sum(h>a for _,h,a in rows); draws=sum(h==a for _,h,a in rows); away_w=sum(h<a for _,h,a in rows)
    features={
        "home_win_rate":home_w/n,"draw_rate":draws/n,"away_win_rate":away_w/n,
        "home_goals_per_match":mean([h for _,h,a in rows]),
        "away_goals_per_match":mean([a for _,h,a in rows]),
        "total_goals_per_match":mean([h+a for _,h,a in rows]),
        "low_score_rate_0_0_or_1_1":sum((h,a) in ((0,0),(1,1)) for _,h,a in rows)/n,
    }
    return {"status":"VERIFIED_DERIVED","sample_size":n,"match_ids":[x[0] for x in rows],
            "features":{k:round(float(v),8) for k,v in features.items()},
            "method":"Completed league-season full-time results strictly before fixture kickoff.",
            "uncertainty":"Descriptive sample rates; no calibrated forecast interval.",
            "fingerprint":_fingerprint(rows)}


def build_dna_package(*, kickoff_utc: str, run1_home: Sequence[Mapping[str, Any]],
                      run1_away: Sequence[Mapping[str, Any]],
                      run2l_home_home: Sequence[Mapping[str, Any]],
                      run2l_away_away: Sequence[Mapping[str, Any]],
                      league_matches: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    _dt(kickoff_utc)
    run1 = {
        "home_all_venue": _team_profile(run1_home, "RUN1", "HOME_ALL_VENUE", kickoff_utc),
        "away_all_venue": _team_profile(run1_away, "RUN1", "AWAY_ALL_VENUE", kickoff_utc),
    }
    run2 = {
        "home_home_only": _team_profile(run2l_home_home, "RUN2L", "HOME_HOME_ONLY", kickoff_utc),
        "away_away_only": _team_profile(run2l_away_away, "RUN2L", "AWAY_AWAY_ONLY", kickoff_utc),
    }
    # The same immutable league snapshot is context; team feature/parameter packages remain run-specific.
    league = _league_profile(league_matches, kickoff_utc)
    all_profiles = [*run1.values(), *run2.values()]
    complete = all(x["status"] in ("VERIFIED_DERIVED","DERIVED_WITH_SOURCE_STATUS_REVIEW") for x in all_profiles)
    return {
        "amendment":"AMD269", "status":"DNA_FEATURES_DERIVED" if complete else "DNA_FEATURES_PARTIAL",
        "league":league, "run1":run1, "run2l":run2,
        "independence_audit":{
            "run1_match_ids":sorted(set(run1["home_all_venue"]["match_ids"]) | set(run1["away_all_venue"]["match_ids"])),
            "run2l_match_ids":sorted(set(run2["home_home_only"]["match_ids"]) | set(run2["away_away_only"]["match_ids"])),
            "team_feature_packages_separate":True,
            "overlap_between_run1_and_run2l_match_ids":sorted(
                (set(run1["home_all_venue"]["match_ids"]) | set(run1["away_all_venue"]["match_ids"])) &
                (set(run2["home_home_only"]["match_ids"]) | set(run2["away_away_only"]["match_ids"]))),
            "shared_league_context_is_immutable_source_context":True,
        },
        "no_double_counting_policy":"No DNA feature is added to goal rates without a unique dependency group in a validated coefficient registry.",
        "forecast_effect_status":"NOT_APPLIED_NO_VALIDATED_CHRONOLOGICAL_COEFFICIENT_REGISTRY",
    }


def apply_dna_coefficients(package: Mapping[str, Any], run_id: str,
                           home_lambda: float, away_lambda: float,
                           registry: Sequence[Mapping[str, Any]] | None,
                           kickoff_utc: str) -> dict[str, Any]:
    """Apply only fully specified coefficients with chronological holdout evidence.

    Registry records require: run_id, scope, feature, target, coefficient, center,
    scale, dependency_group, model_id, validation_id, training_end_utc,
    holdout_start_utc, holdout_end_utc, holdout_n, and strictly improved Brier
    AND LogLoss. This metadata gate is necessary, not a substitute for auditing
    the underlying frozen evaluation artifact.
    """
    if not (math.isfinite(home_lambda) and home_lambda > 0 and math.isfinite(away_lambda) and away_lambda > 0):
        raise DNAEvidenceError("base lambdas must be finite and positive")
    if run_id not in ("RUN1","RUN2L"):
        raise DNAEvidenceError("run_id must be RUN1 or RUN2L")
    if not registry:
        return {"status":"BLOCKED_NO_VALIDATED_COEFFICIENTS","base_lambda":{"HOME":home_lambda,"AWAY":away_lambda},
                "adjusted_lambda":{"HOME":home_lambda,"AWAY":away_lambda},"effects":[],"numeric_effect_applied":False}
    scopes = package["run1"] if run_id=="RUN1" else package["run2l"]
    seen=set(); deltas={"HOME":0.0,"AWAY":0.0}; effects=[]
    kickoff=_dt(kickoff_utc)
    for record in registry:
        required=("run_id","scope","feature","target","coefficient","center","scale","dependency_group",
                  "model_id","validation_id","training_end_utc","holdout_start_utc","holdout_end_utc",
                  "holdout_n","baseline_brier","model_brier","baseline_logloss","model_logloss")
        if any(k not in record for k in required):
            raise DNAEvidenceError("coefficient registry record missing required validation/provenance fields")
        if record["run_id"] != run_id or record["scope"] not in scopes:
            raise DNAEvidenceError("coefficient registry scope/run mismatch")
        profile=scopes[record["scope"]]
        if profile.get("status") != "VERIFIED_DERIVED":
            raise DNAEvidenceError("coefficient cannot consume DNA profile with incomplete source lineage")
        if record["feature"] not in profile["features"]:
            raise DNAEvidenceError("coefficient references absent feature")
        target=record["target"]
        if target not in ("HOME","AWAY"):
            raise DNAEvidenceError("coefficient target must be HOME/AWAY")
        vals=[float(record[k]) for k in ("coefficient","center","scale","baseline_brier","model_brier","baseline_logloss","model_logloss")]
        coef,center,scale,bb,mb,bl,ml=vals
        if not all(math.isfinite(x) for x in vals) or scale <= 0 or min(bb,mb,bl,ml) < 0:
            raise DNAEvidenceError("invalid coefficient or validation metric")
        train_end=_dt(record["training_end_utc"]); holdout_start=_dt(record["holdout_start_utc"]); holdout_end=_dt(record["holdout_end_utc"])
        if not train_end < holdout_start <= holdout_end < kickoff:
            raise DNAEvidenceError("coefficient validation is not chronological and pre-fixture")
        if int(record["holdout_n"]) < 100 or not record["model_id"] or not record["validation_id"]:
            raise DNAEvidenceError("coefficient validation sample/identity is insufficient")
        if not (mb < bb and ml < bl):
            raise DNAEvidenceError("coefficient rejected: holdout must beat baseline Brier and LogLoss")
        dep=(target,str(record["dependency_group"]))
        if dep in seen:
            raise DNAEvidenceError("duplicate dependency group would double-count DNA evidence")
        seen.add(dep)
        z=(float(profile["features"][record["feature"]])-center)/scale
        effect=coef*z
        deltas[target]+=effect
        effects.append({"run_id":run_id,"scope":record["scope"],"feature":record["feature"],
                        "target":target,"z_score":z,"coefficient":coef,"log_rate_effect":effect,
                        "model_id":record["model_id"],"validation_id":record["validation_id"],
                        "holdout_n":int(record["holdout_n"]),"dependency_group":str(record["dependency_group"]),
                        "numeric_consumer":"HOME/AWAY_LAMBDA"})
    adjusted={"HOME":home_lambda*math.exp(deltas["HOME"]),"AWAY":away_lambda*math.exp(deltas["AWAY"])}
    if not all(math.isfinite(v) and v>0 for v in adjusted.values()):
        raise DNAEvidenceError("DNA-adjusted lambda invalid")
    return {"status":"EXECUTED_VALIDATED_DNA_EFFECTS","base_lambda":{"HOME":home_lambda,"AWAY":away_lambda},
            "log_rate_delta":deltas,"adjusted_lambda":adjusted,"effects":effects,"numeric_effect_applied":bool(effects)}
