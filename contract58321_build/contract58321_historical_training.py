"""AMD271: learn independent Run1/Run2-L goal-rate coefficients from real historical results.

The module accepts normalized, provenance-bearing completed fixtures. It constructs
strictly pre-match team-DNA features, fits ridge models on an earlier chronological
period, evaluates the resulting 1/X/2 distribution on a later holdout, and emits
AMD269-compatible coefficient records only when both Brier and LogLoss beat the
training-period constant-rate baseline. It never treats synthetic fixtures as data.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from statistics import mean, pstdev
from typing import Any, Mapping, Sequence

FEATURES = (
    "wins_rate", "draw_rate", "losses_rate", "points_per_match",
    "goals_for_per_match", "goals_against_per_match",
    "goal_difference_per_match", "total_goals_per_match",
    "low_score_rate_0_0_or_1_1", "scoring_variability_sd",
    "conceding_variability_sd",
)
RUN_SCOPES = {
    "RUN1": ("home_all_venue", "away_all_venue"),
    "RUN2L": ("home_home_only", "away_away_only"),
}
MIN_HOLDOUT = 100
MIN_TRAIN = 200


class TrainingError(ValueError):
    pass


def _utc(value: Any) -> datetime:
    if not isinstance(value, str):
        raise TrainingError("timestamp must be ISO-8601")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TrainingError("invalid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise TrainingError("timestamp must be timezone-aware")
    return dt.astimezone(timezone.utc)


def _fingerprint(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _profile(history: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    if len(history) < 5:
        raise TrainingError("at least five prior matches are required for every profile")
    gf = [int(x["goals_for"]) for x in history]
    ga = [int(x["goals_against"]) for x in history]
    if any(x < 0 for x in gf + ga):
        raise TrainingError("negative score in historical source data")
    n = len(history)
    wins = sum(a > b for a, b in zip(gf, ga))
    draws = sum(a == b for a, b in zip(gf, ga))
    losses = sum(a < b for a, b in zip(gf, ga))
    return {
        "wins_rate": wins / n, "draw_rate": draws / n, "losses_rate": losses / n,
        "points_per_match": (3 * wins + draws) / n,
        "goals_for_per_match": mean(gf), "goals_against_per_match": mean(ga),
        "goal_difference_per_match": mean([a-b for a,b in zip(gf,ga)]),
        "total_goals_per_match": mean([a+b for a,b in zip(gf,ga)]),
        "low_score_rate_0_0_or_1_1": sum((a,b) in ((0,0),(1,1)) for a,b in zip(gf,ga))/n,
        "scoring_variability_sd": pstdev(gf),
        "conceding_variability_sd": pstdev(ga),
    }


def normalize_openligadb_matches(payload: Mapping[str, Any], *, source_url: str,
                                  retrieved_at_utc: str, dependency_group: str) -> list[dict[str, Any]]:
    """Normalize OpenLigaDB-style getmatchdata records; skip unfinished/ambiguous scores."""
    _utc(retrieved_at_utc)
    if not source_url.startswith("https://") or not dependency_group:
        raise TrainingError("source URL and dependency group are mandatory")
    raw_matches = payload.get("matches", payload if isinstance(payload, list) else None)
    if not isinstance(raw_matches, list):
        raise TrainingError("expected a list of provider matches")
    out = []
    for m in raw_matches:
        if not isinstance(m, Mapping):
            continue
        mid = m.get("matchID", m.get("match_id"))
        date = m.get("matchDateTimeUTC", m.get("kickoff"))
        home = m.get("team1", m.get("home_team", {})) or {}
        away = m.get("team2", m.get("away_team", {})) or {}
        hid = home.get("teamId", home.get("id")) if isinstance(home, Mapping) else None
        aid = away.get("teamId", away.get("id")) if isinstance(away, Mapping) else None
        results = m.get("matchResults", [])
        score = m.get("full_time_score")
        if not score and isinstance(results, list):
            candidates = [x for x in results if x.get("resultTypeID") == 2 or str(x.get("resultName", "")).lower() in ("endresult", "endergebnis", "final result", "fulltime")]
            if candidates:
                score = {"home": candidates[-1].get("pointsTeam1"), "away": candidates[-1].get("pointsTeam2")}
        if not mid or not date or not hid or not aid or hid == aid or not isinstance(score, Mapping):
            continue
        try:
            hg, ag = int(score["home"]), int(score["away"])
            when = _utc(date)
        except (KeyError, TypeError, ValueError, TrainingError):
            continue
        if min(hg, ag) < 0:
            continue
        finished = m.get("finished", m.get("matchIsFinished", True))
        if finished is not True:
            continue
        out.append({
            "match_id": str(mid), "kickoff_utc": when.isoformat(),
            "home_team_id": str(hid), "away_team_id": str(aid),
            "home_goals": hg, "away_goals": ag,
            "source_url": source_url, "retrieved_at_utc": retrieved_at_utc,
            "dependency_group": dependency_group,
            "source_id": f"openligadb:{dependency_group}:{mid}",
            "status": "REAL_PROVIDER_DATA",
            # OpenLigaDB exposes retrieval time but not first-publication time.
            # Never substitute retrieval time for historical feature/label availability.
            "feature_available_at_utc": None,
            "result_available_at_utc": None,
            "availability_status": "UNKNOWN_PROVIDER_DOES_NOT_EXPOSE_FIRST_PUBLICATION_TIMESTAMP",
        })
    return out


def build_training_rows(matches: Sequence[Mapping[str, Any]], *, max_history: int = 10) -> dict[str, list[dict[str, Any]]]:
    """Build past-only examples only when historical feature and label availability are proven.

    retrieved_at_utc is an audit timestamp for this acquisition, not proof that
    the provider first exposed a match result before a later historical kickoff.
    """
    if max_history < 5:
        raise TrainingError("max_history must be at least five")
    normalized = []
    seen = set()
    for row in matches:
        required = ("match_id", "kickoff_utc", "home_team_id", "away_team_id",
                    "home_goals", "away_goals", "source_url", "retrieved_at_utc",
                    "feature_available_at_utc", "result_available_at_utc",
                    "dependency_group", "source_id", "status")
        if any(k not in row for k in required):
            raise TrainingError("historical row missing identity, score, availability, or source lineage")
        when = _utc(row["kickoff_utc"])
        if row.get("feature_available_at_utc") is None or row.get("result_available_at_utc") is None:
            raise TrainingError(
                "first feature/result publication timestamps are UNKNOWN; retrieval time cannot substitute"
            )
        feature_available = _utc(row["feature_available_at_utc"])
        result_available = _utc(row["result_available_at_utc"])
        if feature_available < when or result_available < when:
            raise TrainingError("historical feature/result availability cannot precede its fixture kickoff")
        _utc(row["retrieved_at_utc"])
        mid = str(row["match_id"])
        if mid in seen:
            raise TrainingError("duplicate match ID; resolve provider overlap before training")
        if row["status"] != "REAL_PROVIDER_DATA" or not str(row["source_url"]).startswith("https://"):
            raise TrainingError("only provenance-bearing real provider records are trainable")
        if not row["dependency_group"] or not row["source_id"]:
            raise TrainingError("source dependency lineage is mandatory")
        hg, ag = int(row["home_goals"]), int(row["away_goals"])
        if min(hg, ag) < 0 or str(row["home_team_id"]) == str(row["away_team_id"]):
            raise TrainingError("invalid fixture identity or score")
        seen.add(mid)
        normalized.append((when, {
            **row, "match_id": mid, "home_goals": hg, "away_goals": ag,
            "home_team_id": str(row["home_team_id"]), "away_team_id": str(row["away_team_id"]),
            "feature_available_at_utc": feature_available.isoformat(),
            "result_available_at_utc": result_available.isoformat(),
        }))
    normalized.sort(key=lambda x: (x[0], x[1]["match_id"]))
    history: dict[str, list[dict[str, Any]]] = {}
    out = {"RUN1": [], "RUN2L": []}
    for when, match in normalized:
        home_id, away_id = match["home_team_id"], match["away_team_id"]
        home_all = [x for x in history.get(home_id, [])
                    if _utc(x["feature_available_at_utc"]) <= when]
        away_all = [x for x in history.get(away_id, [])
                    if _utc(x["feature_available_at_utc"]) <= when]
        home_home = [x for x in home_all if x["venue"] == "home"]
        away_away = [x for x in away_all if x["venue"] == "away"]

        def append_example(run_id: str, home_rows: list[dict[str, Any]],
                           away_rows: list[dict[str, Any]], home_scope: str,
                           away_scope: str) -> None:
            selected_home = home_rows[-max_history:]
            selected_away = away_rows[-max_history:]
            feature_ids = [x["match_id"] for x in selected_home + selected_away]
            feature_sources = [x["source_id"] for x in selected_home + selected_away]
            feature_availability_records = [{
                "match_id": x["match_id"],
                "source_id": x["source_id"],
                "feature_available_at_utc": x["feature_available_at_utc"],
            } for x in selected_home + selected_away]
            feature_available = max(
                [_utc(x["feature_available_at_utc"]) for x in selected_home + selected_away]
            ).isoformat()
            if _utc(feature_available) > when:
                raise TrainingError("internal temporal leakage: selected feature became available after kickoff")
            out[run_id].append({
                "match_id": match["match_id"], "kickoff_utc": when.isoformat(),
                "feature_available_at_utc": feature_available,
                "result_available_at_utc": match["result_available_at_utc"],
                "scope_features": {
                    home_scope: _profile(selected_home),
                    away_scope: _profile(selected_away),
                },
                "feature_match_ids": feature_ids,
                "feature_source_ids": feature_sources,
                "feature_availability_records": feature_availability_records,
                "home_goals": match["home_goals"], "away_goals": match["away_goals"],
                "source_url": match["source_url"],
                "source_id": match["source_id"], "dependency_group": match["dependency_group"],
            })

        if len(home_all) >= 5 and len(away_all) >= 5:
            append_example("RUN1", home_all, away_all, "home_all_venue", "away_all_venue")
        if len(home_home) >= 5 and len(away_away) >= 5:
            append_example("RUN2L", home_home, away_away, "home_home_only", "away_away_only")

        history.setdefault(home_id, []).append({
            "match_id": match["match_id"], "venue": "home",
            "goals_for": match["home_goals"], "goals_against": match["away_goals"],
            "feature_available_at_utc": match["feature_available_at_utc"],
            "source_id": match["source_id"],
        })
        history.setdefault(away_id, []).append({
            "match_id": match["match_id"], "venue": "away",
            "goals_for": match["away_goals"], "goals_against": match["home_goals"],
            "feature_available_at_utc": match["feature_available_at_utc"],
            "source_id": match["source_id"],
        })
    return out

def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Gaussian elimination with pivoting for the small regularized normal equations."""
    a = [list(map(float, row)) + [float(vector[i])] for i, row in enumerate(matrix)]
    n = len(vector)
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            raise TrainingError("singular ridge system")
        a[col], a[pivot] = a[pivot], a[col]
        scale = a[col][col]
        a[col] = [v / scale for v in a[col]]
        for r in range(n):
            if r == col:
                continue
            factor = a[r][col]
            if factor:
                a[r] = [x - factor*y for x,y in zip(a[r],a[col])]
    return [a[i][-1] for i in range(n)]


def _fit_ridge(rows: Sequence[Mapping[str, Any]], scopes: tuple[str, str], target: str,
               ridge: float = 10.0) -> dict[str, Any]:
    names = [(scope, feature) for scope in scopes for feature in FEATURES]
    raw = [[float(row["scope_features"][scope][feature]) for scope,feature in names] for row in rows]
    means = [mean([x[j] for x in raw]) for j in range(len(names))]
    scales = [max(pstdev([x[j] for x in raw]), 1e-6) for j in range(len(names))]
    x = [[1.0] + [(v-means[j])/scales[j] for j,v in enumerate(values)] for values in raw]
    y = [math.log1p(float(row[target])) for row in rows]
    p = len(x[0])
    gram = [[sum(v[i]*v[j] for v in x) + (ridge if i == j and i else 0.0)
             for j in range(p)] for i in range(p)]
    rhs = [sum(v[i]*z for v,z in zip(x,y)) for i in range(p)]
    beta = _solve(gram, rhs)
    return {"names": names, "means": means, "scales": scales, "beta": beta,
            "ridge": ridge, "train_n": len(rows)}


def _predict(model: Mapping[str, Any], row: Mapping[str, Any]) -> float:
    values = [float(row["scope_features"][scope][feature]) for scope,feature in model["names"]]
    z = model["beta"][0] + sum(model["beta"][i+1] * (v-model["means"][i])/model["scales"][i]
                              for i,v in enumerate(values))
    return max(0.05, min(5.0, math.expm1(z)))


def _class_probs(lh: float, la: float) -> dict[str, float]:
    # Independent Poisson score space; tail is bounded at 12 and normalized only
    # after checking the omitted mass. Expand when tail is material.
    limit = 12
    while True:
        ph = [math.exp(-lh) * lh**k / math.factorial(k) for k in range(limit+1)]
        pa = [math.exp(-la) * la**k / math.factorial(k) for k in range(limit+1)]
        tail = max(0.0, 1.0-sum(ph)) + max(0.0, 1.0-sum(pa))
        if tail <= 1e-10 or limit >= 40:
            break
        limit *= 2
    probs = {"1": 0.0, "X": 0.0, "2": 0.0}
    for h,p_h in enumerate(ph):
        for a,p_a in enumerate(pa):
            probs["1" if h>a else "2" if h<a else "X"] += p_h*p_a
    total = sum(probs.values())
    return {k:v/total for k,v in probs.items()}


def _metrics(rows: Sequence[Mapping[str, Any]], home_model: Mapping[str, Any] | None,
             away_model: Mapping[str, Any] | None, baseline: tuple[float,float]) -> tuple[float,float]:
    brier, logloss = [], []
    for row in rows:
        lh = _predict(home_model,row) if home_model else baseline[0]
        la = _predict(away_model,row) if away_model else baseline[1]
        p = _class_probs(lh,la)
        actual = "1" if row["home_goals"] > row["away_goals"] else "2" if row["home_goals"] < row["away_goals"] else "X"
        brier.append(sum((p[k]-(1.0 if k==actual else 0.0))**2 for k in ("1","X","2")))
        logloss.append(-math.log(max(p[actual],1e-15)))
    return mean(brier), mean(logloss)


def train_run(rows: Sequence[Mapping[str, Any]], run_id: str, *, kickoff_utc: str,
              ridge: float = 10.0) -> dict[str, Any]:
    """Fit independent models only after both feature and result availability pass."""
    if run_id not in RUN_SCOPES:
        raise TrainingError("run_id must be RUN1 or RUN2L")
    cutoff = _utc(kickoff_utc)
    normalized = []
    seen = set()
    for raw in rows:
        if not isinstance(raw, Mapping):
            raise TrainingError("training example must be a mapping")
        required = ("match_id", "kickoff_utc", "feature_available_at_utc",
                    "result_available_at_utc", "home_goals", "away_goals",
                    "scope_features", "source_url", "source_id", "dependency_group",
                    "feature_match_ids", "feature_source_ids", "feature_availability_records")
        if any(k not in raw for k in required):
            raise TrainingError("training example missing temporal availability or lineage")
        when = _utc(raw["kickoff_utc"])
        feature_available = _utc(raw["feature_available_at_utc"])
        result_available = _utc(raw["result_available_at_utc"])
        if feature_available > when:
            raise TrainingError("historical feature was not available by that fixture kickoff")
        if result_available < when:
            raise TrainingError("historical result availability timestamp precedes its fixture kickoff")
        if result_available > cutoff:
            raise TrainingError("historical result label was not available by the prediction cutoff")
        mid = str(raw["match_id"]).strip()
        if not mid or mid in seen:
            raise TrainingError("training examples contain duplicate or empty match IDs")
        if (not raw.get("source_id") or not raw.get("dependency_group")
                or not isinstance(raw.get("source_url"), str)
                or not raw["source_url"].startswith("https://")):
            raise TrainingError("training example source lineage is mandatory")
        feature_ids = raw["feature_match_ids"]
        feature_sources = raw["feature_source_ids"]
        availability_records = raw["feature_availability_records"]
        if (not isinstance(feature_ids, list) or not feature_ids
                or not isinstance(feature_sources, list) or len(feature_sources) != len(feature_ids)
                or not isinstance(availability_records, list) or len(availability_records) != len(feature_ids)):
            raise TrainingError("every rolling feature must retain its match/source/availability lineage")
        if str(raw["match_id"]) in {str(x) for x in feature_ids}:
            raise TrainingError("target match cannot appear in its own historical feature window")
        for record in availability_records:
            if not isinstance(record, Mapping) or not record.get("match_id") or not record.get("source_id"):
                raise TrainingError("feature availability record lacks match/source identity")
            if _utc(record.get("feature_available_at_utc")) > when:
                raise TrainingError("a rolling feature source became available after the historical kickoff")
        if when >= cutoff:
            raise TrainingError("post-fixture training example is forbidden")
        normalized.append((when, {**dict(raw), "match_id": mid}))
        seen.add(mid)
    ordered = [row for _, row in sorted(normalized, key=lambda x: (x[0], x[1]["match_id"]))]
    split = int(len(ordered)*0.8)
    train, holdout = ordered[:split], ordered[split:]
    if len(train) < MIN_TRAIN or len(holdout) < MIN_HOLDOUT:
        return {"status":"BLOCKED_INSUFFICIENT_CHRONOLOGICAL_DATA","run_id":run_id,
                "observed":len(ordered),"training_n":len(train),"holdout_n":len(holdout),
                "required_training_n":MIN_TRAIN,"required_holdout_n":MIN_HOLDOUT,"registry":[]}
    scopes = RUN_SCOPES[run_id]
    home_model = _fit_ridge(train, scopes, "home_goals", ridge)
    away_model = _fit_ridge(train, scopes, "away_goals", ridge)
    baseline = (mean([x["home_goals"] for x in train]), mean([x["away_goals"] for x in train]))
    baseline_metrics = _metrics(holdout,None,None,baseline)
    model_metrics = _metrics(holdout,home_model,away_model,baseline)
    validation_id = _fingerprint({
        "run_id":run_id,
        "train_ids":[x["match_id"] for x in train],
        "holdout_ids":[x["match_id"] for x in holdout],
        "feature_availability":[x["feature_availability_records"] for x in ordered],
        "result_availability":[x["result_available_at_utc"] for x in ordered],
        "model_metrics":model_metrics,"baseline_metrics":baseline_metrics,
    })
    if not (model_metrics[0] < baseline_metrics[0] and model_metrics[1] < baseline_metrics[1]):
        return {"status":"BLOCKED_HOLDOUT_NOT_BETTER_THAN_BASELINE","run_id":run_id,
                "training_n":len(train),"holdout_n":len(holdout),
                "baseline_brier":baseline_metrics[0],"model_brier":model_metrics[0],
                "baseline_logloss":baseline_metrics[1],"model_logloss":model_metrics[1],
                "validation_id":validation_id,"registry":[]}
    train_end = _utc(train[-1]["kickoff_utc"]).isoformat()
    holdout_start = _utc(holdout[0]["kickoff_utc"]).isoformat()
    holdout_end = _utc(holdout[-1]["kickoff_utc"]).isoformat()
    registry = []
    for target, model in (("HOME",home_model),("AWAY",away_model)):
        for i,(scope,feature) in enumerate(model["names"]):
            registry.append({
                "run_id":run_id,"scope":scope,"feature":feature,"target":target,
                "coefficient":model["beta"][i+1],"center":model["means"][i],"scale":model["scales"][i],
                "dependency_group":f"{run_id}:{target}:{scope}:{feature}",
                "model_id":f"AMD271-{run_id}-RIDGE-{_fingerprint(model)[:12]}",
                "validation_id":validation_id,"training_end_utc":train_end,
                "holdout_start_utc":holdout_start,"holdout_end_utc":holdout_end,
                "holdout_n":len(holdout),"baseline_brier":baseline_metrics[0],
                "model_brier":model_metrics[0],"baseline_logloss":baseline_metrics[1],
                "model_logloss":model_metrics[1],
                "feature_availability_max_utc":max(x["feature_available_at_utc"] for x in ordered),
                "result_availability_max_utc":max(x["result_available_at_utc"] for x in ordered),
            })
    return {"status":"EXECUTED_VALIDATED_COEFFICIENT_TRAINING","run_id":run_id,
            "training_n":len(train),"holdout_n":len(holdout),
            "training_start_utc":_utc(train[0]["kickoff_utc"]).isoformat(),
            "training_end_utc":train_end,"holdout_start_utc":holdout_start,"holdout_end_utc":holdout_end,
            "baseline_brier":baseline_metrics[0],"model_brier":model_metrics[0],
            "baseline_logloss":baseline_metrics[1],"model_logloss":model_metrics[1],
            "validation_id":validation_id,"registry":registry,
            "data_fingerprint":_fingerprint([x["match_id"] for x in ordered]),
            "temporal_audit":{
                "feature_availability_checked_for_every_row":True,
                "result_availability_checked_for_every_row":True,
                "retrieval_time_used_as_publication_time":False,
                "max_feature_available_at_utc":max(x["feature_available_at_utc"] for x in ordered),
                "max_result_available_at_utc":max(x["result_available_at_utc"] for x in ordered),
            },
            "method":"Ridge regression of log1p full-time goals on rolling team DNA with explicit pre-kickoff feature-availability proofs; chronological 80/20 holdout; independent Poisson score-space evaluation.",
            "limitations":["No event-state or player/coach features are inferred from final scores.",
                           "Provider independence must be resolved before normalization.",
                           "A passing historical holdout does not prove deployment or fixture-specific source capture."]}

def train_both(training_rows: Mapping[str, Sequence[Mapping[str, Any]]], *, kickoff_utc: str) -> dict[str, Any]:
    """Run independent training chains; no fitted object or coefficient crosses runs."""
    run1 = train_run(training_rows.get("RUN1",()),"RUN1",kickoff_utc=kickoff_utc)
    run2 = train_run(training_rows.get("RUN2L",()),"RUN2L",kickoff_utc=kickoff_utc)
    return {"amendment":"AMD271","run1":run1,"run2l":run2,
            "independence_audit":{"separate_training_rows":True,"separate_fits":True,
                                  "shared_coefficients":False}}
