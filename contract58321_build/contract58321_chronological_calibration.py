"""AMD272 chronological 1X2 calibration from six seasons of OpenLigaDB.

Separate Run1 all-venue and Run2-L home/away feature streams are constructed
without same-kickoff or future-result leakage. This produces a results-only
candidate registry; it never authorizes release of the full contract model.
"""
from __future__ import annotations
import argparse, hashlib, json, math, re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from scipy.optimize import minimize

CLASSES = ("1", "X", "2")
OPTIONAL_FEATURE_KEYS = tuple(
    f"{side}_{key}" for side in ("home", "away") for key in (
        "recent_opponent_ppg", "equalizers_per_match", "late_equalizers_per_match",
        "lead_protection_rate", "lead_opportunities_per_match",
        "equalizer_recovery_rate", "trailing_episodes_per_match",
        "equalized_episodes_per_match", "score_state_transitions_per_match",
        "draw_time_fraction", "lead_time_fraction", "trailing_time_fraction",
        "late_trailing_minutes_per_match", "draw_recovery_per_match",
        "lead_loss_events_per_match", "late_equalizer_hazard",
        "season_ppg", "season_goal_difference"
    )
) + ("league_home_goal_ratio", "league_home_win_rate", "league_draw_rate")
FEATURE_KEYS = tuple(
    [f"{side}_{key}" for side in ("home", "away") for key in (
        "recent_ppg", "recent_goal_difference", "recent_goals_for",
        "recent_goals_against", "recent_draw_rate", "recent_opponent_ppg",
        "opponent_strength_coverage", "equalizers_per_match",
        "late_equalizers_per_match", "lead_protection_rate",
        "lead_opportunities_per_match", "equalizer_recovery_rate",
        "trailing_episodes_per_match", "equalized_episodes_per_match",
        "score_state_transitions_per_match",
        "draw_time_fraction", "lead_time_fraction", "trailing_time_fraction",
        "late_trailing_minutes_per_match", "draw_recovery_per_match",
        "lead_loss_events_per_match", "late_equalizer_hazard",
        "goal_timeline_coverage", "season_ppg", "season_goal_difference",
        "season_matches"
    )] + [
        "league_home_goal_ratio", "league_home_win_rate",
        "league_draw_rate", "league_context_coverage"
    ] + [f"{key}__missing" for key in OPTIONAL_FEATURE_KEYS]
)


def _dt(value: Any) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("all match times must be timezone-aware")
    return dt.astimezone(timezone.utc)


def _valid_score(match: Mapping[str, Any]) -> tuple[int, int] | None:
    score = match.get("full_time_score")
    if not match.get("finished") or not isinstance(score, Mapping):
        return None
    try:
        raw_h, raw_a = score["home"], score["away"]
        if isinstance(raw_h, bool) or isinstance(raw_a, bool):
            return None
        h, a = int(raw_h), int(raw_a)
        if str(raw_h).strip() not in {str(h), f"{h}.0"} or str(raw_a).strip() not in {str(a), f"{a}.0"}:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return (h, a) if min(h, a) >= 0 else None


def _event_metrics(row: Mapping[str, Any]) -> dict[str, float] | None:
    events = row.get("goals")
    if not isinstance(events, list) or len(events) != int(row["gf"]) + int(row["ga"]):
        return None
    previous = (0, 0)
    transitions = equalizers = late = 0
    lead_losses = 0
    lead_opportunities = lead_protected = 0
    lead_active = False
    trailing_episodes = equalized_episodes = 0
    trailing_active = False
    draw_minutes = lead_minutes = trailing_minutes = late_trailing_minutes = 0.0
    cursor = 0.0
    previous_minute = -1
    for event in events:
        try:
            h, a = int(event["scoreTeam1"]), int(event["scoreTeam2"])
            minute = int(event["matchMinute"])
        except (KeyError, TypeError, ValueError):
            return None
        if min(h, a, minute) < 0 or h + a != previous[0] + previous[1] + 1:
            return None
        if minute < previous_minute or minute > 130:
            return None
        old = previous[0] - previous[1] if row["venue"] == "home" else previous[1] - previous[0]
        new = h - a if row["venue"] == "home" else a - h
        # Accumulate score-state exposure to regulation time. Stoppage goals
        # are retained for hazard counts; the exposure clock is capped at 90.
        end = min(float(minute), 90.0)
        if end > cursor:
            if old == 0:
                draw_minutes += end - cursor
            elif old > 0:
                lead_minutes += end - cursor
            else:
                trailing_minutes += end - cursor
            late_start = max(cursor, 75.0)
            if old < 0 and end > late_start:
                late_trailing_minutes += end - late_start
        transitions += old != new
        if old <= 0 and new > 0:
            lead_opportunities += 1
            lead_active = True
        if old > 0 and new <= 0:
            lead_losses += 1
            lead_active = False
        if old >= 0 and new < 0:
            trailing_episodes += 1
            trailing_active = True
        if old < 0 and new == 0:
            equalizers += 1
            late += minute >= 75
            if trailing_active:
                equalized_episodes += 1
                trailing_active = False
        previous = (h, a)
        cursor = max(cursor, end)
        previous_minute = minute
    if cursor < 90.0:
        final_diff = (previous[0] - previous[1] if row["venue"] == "home"
                      else previous[1] - previous[0])
        if final_diff == 0:
            draw_minutes += 90.0 - cursor
        elif final_diff > 0:
            lead_minutes += 90.0 - cursor
        else:
            trailing_minutes += 90.0 - cursor
            late_trailing_minutes += max(0.0,90.0-max(cursor,75.0))
    expected = (int(row["gf"]), int(row["ga"])) if row["venue"] == "home" else (int(row["ga"]), int(row["gf"]))
    if previous != expected:
        return None
    final_diff = expected[0] - expected[1]
    if lead_active and final_diff > 0:
        lead_protected += 1
    return {
        "equalizers": float(equalizers),
        "late_equalizers": float(late),
        "lead_opportunity": float(lead_opportunities),
        "lead_protected": float(lead_protected),
        "trailing_episodes": float(trailing_episodes),
        "equalized_episodes": float(equalized_episodes),
        "transitions": float(transitions),
        "draw_time_fraction": draw_minutes / 90.0,
        "lead_time_fraction": lead_minutes / 90.0,
        "trailing_time_fraction": trailing_minutes / 90.0,
        "late_trailing_minutes": late_trailing_minutes,
        "draw_recovery": float(equalizers),
        "lead_loss_events": float(lead_losses),
        "late_equalizer_hazard": float(late / late_trailing_minutes) if late_trailing_minutes > 0 else 0.0,
    }

def _team_row(match: Mapping[str, Any], side: str) -> dict[str, Any]:
    score = _valid_score(match)
    if score is None:
        raise ValueError("team history row requires a completed score")
    home = side == "home"
    opponent = (match.get("away_team") or {}) if home else (match.get("home_team") or {})
    return {
        "match_id": str(match.get("match_id")),
        "kickoff": match["kickoff"],
        "venue": "home" if home else "away",
        "gf": score[0] if home else score[1],
        "ga": score[1] if home else score[0],
        "opponent_id": str(opponent.get("id")) if opponent.get("id") is not None else None,
        "goals": match.get("goals") or [],
    }


def _outcome(h: int, a: int) -> int:
    return 0 if h > a else 1 if h == a else 2


def _team_features(rows: Sequence[Mapping[str, Any]], season_rows: Sequence[Mapping[str, Any]],
                   all_stats: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    n = len(rows)
    points = [3 if r["gf"] > r["ga"] else 1 if r["gf"] == r["ga"] else 0 for r in rows]
    draws = sum(r["gf"] == r["ga"] for r in rows)
    known_opp = [all_stats[str(r["opponent_id"])]["points"] / all_stats[str(r["opponent_id"])]["played"]
                 for r in rows if str(r["opponent_id"]) in all_stats and all_stats[str(r["opponent_id"])]["played"] >= 5]
    events = [_event_metrics(r) for r in rows]
    valid_events = [e for e in events if e is not None]
    event_n = len(valid_events)
    lead_n = sum(e["lead_opportunity"] for e in valid_events)
    season_n = len(season_rows)
    season_points = [3 if r["gf"] > r["ga"] else 1 if r["gf"] == r["ga"] else 0 for r in season_rows]
    season_gd = [r["gf"] - r["ga"] for r in season_rows]
    return {
        "recent_ppg": float(np.mean(points)),
        "recent_goal_difference": float(np.mean([r["gf"] - r["ga"] for r in rows])),
        "recent_goals_for": float(np.mean([r["gf"] for r in rows])),
        "recent_goals_against": float(np.mean([r["ga"] for r in rows])),
        "recent_draw_rate": draws / n,
        "recent_opponent_ppg": float(np.mean(known_opp)) if known_opp else None,
        "opponent_strength_coverage": len(known_opp) / n,
        "equalizers_per_match": sum(e["equalizers"] for e in valid_events) / event_n if event_n else None,
        "late_equalizers_per_match": sum(e["late_equalizers"] for e in valid_events) / event_n if event_n else None,
        "lead_protection_rate": (sum(e["lead_protected"] for e in valid_events) / lead_n) if lead_n else None,
        "lead_opportunities_per_match": lead_n / event_n if event_n else None,
        "equalizer_recovery_rate": (
            sum(e["equalized_episodes"] for e in valid_events) /
            sum(e["trailing_episodes"] for e in valid_events)
            if sum(e["trailing_episodes"] for e in valid_events) else None
        ),
        "trailing_episodes_per_match": sum(e["trailing_episodes"] for e in valid_events) / event_n if event_n else None,
        "equalized_episodes_per_match": sum(e["equalized_episodes"] for e in valid_events) / event_n if event_n else None,
        "score_state_transitions_per_match": sum(e["transitions"] for e in valid_events) / event_n if event_n else None,
        "draw_time_fraction": sum(e["draw_time_fraction"] for e in valid_events) / event_n if event_n else None,
        "lead_time_fraction": sum(e["lead_time_fraction"] for e in valid_events) / event_n if event_n else None,
        "trailing_time_fraction": sum(e["trailing_time_fraction"] for e in valid_events) / event_n if event_n else None,
        "late_trailing_minutes_per_match": sum(e["late_trailing_minutes"] for e in valid_events) / event_n if event_n else None,
        "draw_recovery_per_match": sum(e["draw_recovery"] for e in valid_events) / event_n if event_n else None,
        "lead_loss_events_per_match": sum(e["lead_loss_events"] for e in valid_events) / event_n if event_n else None,
        "late_equalizer_hazard": (sum(e["late_equalizers"] for e in valid_events) / sum(e["late_trailing_minutes"] for e in valid_events)) if event_n and sum(e["late_trailing_minutes"] for e in valid_events) > 0 else None,
        "goal_timeline_coverage": event_n / n,
        "season_ppg": float(np.mean(season_points)) if season_n else None,
        "season_goal_difference": float(np.mean(season_gd)) if season_n else None,
        "season_matches": float(season_n),
    }


def _features(histories: Mapping[str, list[dict[str, Any]]],
              season_histories: Mapping[str, list[dict[str, Any]]],
              stats: Mapping[str, Mapping[str, float]],
              league_state: Mapping[str, float],
              home_id: str, away_id: str, season: int, run_id: str) -> dict[str, float] | None:
    hh = histories.get(home_id, [])
    ah = histories.get(away_id, [])
    if run_id == "RUN1":
        hrows, arows = hh[-5:], ah[-5:]
    else:
        hrows = [r for r in hh if r["venue"] == "home"][-5:]
        arows = [r for r in ah if r["venue"] == "away"][-5:]
    if len(hrows) < 5 or len(arows) < 5:
        return None
    hs = [r for r in season_histories.get(str(season) + ":" + home_id, [])]
    ass = [r for r in season_histories.get(str(season) + ":" + away_id, [])]
    hf = _team_features(hrows, hs, stats)
    af = _team_features(arows, ass, stats)
    out = {f"home_{k}":v for k,v in hf.items()}
    out.update({f"away_{k}":v for k,v in af.items()})
    out.update({
        "league_home_goal_ratio": league_state["home_goals"] / league_state["away_goals"] if league_state["away_goals"] > 0 else None,
        "league_home_win_rate": league_state["home_wins"] / league_state["played"] if league_state["played"] > 0 else None,
        "league_draw_rate": league_state["draws"] / league_state["played"] if league_state["played"] > 0 else None,
        "league_context_coverage": min(1.0, league_state["played"] / 20.0),
    })
    # Missing values remain null in the source feature vector. A paired
    # missingness indicator lets the training-only imputer distinguish an
    # unknown value from an observed numeric zero.
    for key in OPTIONAL_FEATURE_KEYS:
        out[f"{key}__missing"] = 1.0 if out.get(key) is None else 0.0
    return out


def _source_data_dirs(data_dir: Path) -> list[Path]:
    candidates=[data_dir, data_dir.parent/"european_leagues",
                data_dir.parent/"openligadb", data_dir.parent/"openfootball",
                data_dir.parent/"football_charts", data_dir.parent/"football_charts_api",
                data_dir.parent/"openfootball_europe",
                data_dir.parent/"football_charts_global",
                data_dir.parent/"openfootball_global",
                data_dir.parent/"openfootball_world",
                data_dir.parent/"multi_region_competitions"]
    return list(dict.fromkeys(p for p in candidates if p.exists()))


def _cross_source_match_key(match: Mapping[str, Any]) -> str:
    competition_id = match.get("competition_id")
    kickoff = match.get("kickoff")
    home_id = (match.get("home_team") or {}).get("id")
    away_id = (match.get("away_team") or {}).get("id")
    if competition_id and kickoff and home_id is not None and away_id is not None:
        match_date = str(match.get("match_date") or kickoff)[:10]
        disambiguated = match.get("_amd274_disambiguated_kickoff")
        if disambiguated:
            return f"competition:{competition_id}|{match_date}|{home_id}|{away_id}|{disambiguated}"
        return f"competition:{competition_id}|{match_date}|{home_id}|{away_id}"
    return str(match.get("match_id") or "")


def _provider_consistent_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    providers={str(m.get("source_provider") or m.get("provider") or "OpenLigaDB") for m in rows}
    odb_rows=[dict(m) for m in rows
              if str(m.get("source_provider") or m.get("provider") or "OpenLigaDB")=="OpenLigaDB"]
    non_odb=[dict(m) for m in rows
             if str(m.get("source_provider") or m.get("provider") or "OpenLigaDB")!="OpenLigaDB"]
    odb_seasons={int(m.get("season") or m.get("leagueSeason") or 0) for m in odb_rows}
    # Native provider IDs are preferred only when the same provider supplies
    # at least three seasons and a substantial result sample. Otherwise use
    # stable name-derived IDs from the public cross-provider history.
    if odb_rows and (not non_odb or (len(odb_seasons)>=3 and len(odb_rows)>=300)):
        return odb_rows
    source_rows=non_odb if non_odb else odb_rows
    by_id: dict[str,list[dict[str,Any]]] = defaultdict(list)
    for match in source_rows:
        mid=_cross_source_match_key(match)
        if mid:
            by_id[mid].append(match)
    selected=[]
    def quality(m):
        provider=str(m.get("source_provider") or m.get("provider") or "OpenLigaDB")
        event_complete=m.get("goal_timeline_status")=="COMPLETE"
        has_goal_minutes=isinstance(m.get("goal_minutes"),list) and len(m.get("goal_minutes"))>0
        priority={"FootballChartsAPI":55,"FootballChartsOpenDataset":50,
                  "Football Charts Open Dataset":50,"OpenFootballJSON":45,"OpenFootballWorldTXT":45,
                  "OpenFootballTXT":40,"OpenFootball":30,"OpenLigaDB":20}.get(provider,10)
        exact_kickoff = bool(m.get("kickoff")) and m.get("kickoff_precision") != "DATE_ONLY"
        return (20 if m.get("finished") else 0)+(100 if event_complete else 0)+(10 if has_goal_minutes else 0)+(5 if exact_kickoff else 0)+priority+int(bool(m.get("timezone_verified")))
    def choose(group):
        scores={(str((m.get("full_time_score") or {}).get("home")),
                 str((m.get("full_time_score") or {}).get("away")))
                for m in group if m.get("finished")}
        if len(scores)>1:
            return None
        return max(group,key=quality)
    for mid,group in by_id.items():
        exact_times={
            str(m.get("kickoff")) for m in group
            if m.get("kickoff") and m.get("kickoff_precision") != "DATE_ONLY"
        }
        if len(exact_times)>1:
            # Several exact kickoffs on the same day may be separate fixtures.
            # Keep each exact instant separately and do not guess which one the
            # date-only record represents.
            for instant in sorted(exact_times):
                exact_group=[m for m in group if str(m.get("kickoff"))==instant]
                chosen=choose(exact_group)
                if chosen is not None:
                    chosen=dict(chosen)
                    chosen["_amd274_disambiguated_kickoff"]=instant
                    selected.append(chosen)
            continue
        chosen=choose(group)
        if chosen is not None:
            selected.append(chosen)
    return selected

def _load_matches(data_dir: Path, league: str) -> list[dict[str, Any]]:
    rows=[]
    for root in _source_data_dirs(data_dir):
        for season in range(2021, 2027):
            path = root / f"{league}-{season}.json"
            if path.exists():
                payload=json.loads(path.read_text(encoding="utf-8"))
                rows.extend(payload.get("matches",[]))
        nested = root / league
        if nested.is_dir():
            for path in nested.glob("*.json"):
                try:
                    payload=json.loads(path.read_text(encoding="utf-8"))
                except (OSError,ValueError):
                    continue
                if payload.get("competition_id") == league:
                    rows.extend(payload.get("matches",[]))
    chosen=_provider_consistent_rows(rows)
    matches={}
    for match in chosen:
        mid=_cross_source_match_key(match)
        if mid:
            old=matches.get(mid)
            if old is None or (match.get("timezone_verified") and not old.get("timezone_verified")):
                matches[mid]=match
    return sorted(matches.values(), key=lambda m: (_dt(m["kickoff"]), str(m.get("match_id"))))

def build_examples(matches: Sequence[Mapping[str, Any]], run_id: str) -> list[dict[str, Any]]:
    histories: dict[str, list[dict[str, Any]]] = defaultdict(list)
    season_histories: dict[str, list[dict[str, Any]]] = defaultdict(list)
    stats: dict[str, dict[str, float]] = defaultdict(lambda: {"played":0.0,"points":0.0,"gf":0.0,"ga":0.0})
    league_state = {"played":0.0,"home_goals":0.0,"away_goals":0.0,"home_wins":0.0,"draws":0.0}
    prepared = []
    for m in matches:
        score = _valid_score(m)
        if score is None or not m.get("kickoff"):
            continue
        try:
            when = _dt(m["kickoff"])
            hid = str(m["home_team"]["id"]); aid = str(m["away_team"]["id"])
            season = int(m.get("season") or m.get("leagueSeason") or when.year)
        except (KeyError, TypeError, ValueError):
            continue
        prepared.append((when, season, hid, aid, score[0], score[1], m))
    prepared.sort(key=lambda x:x[0])
    examples = []
    i = 0
    while i < len(prepared):
        when = prepared[i][0]
        group = []
        while i < len(prepared) and prepared[i][0] == when:
            group.append(prepared[i]); i += 1
        # Construct every same-kickoff fixture from the same pre-kickoff state.
        group_examples = []
        for _, season, hid, aid, hg, ag, match in group:
            features = _features(histories, season_histories, stats, league_state,
                                 hid, aid, season, run_id)
            if features is not None:
                group_examples.append({
                    "kickoff": when.isoformat(), "season": season,
                    "features": features, "label": _outcome(hg, ag),
                    "match_id": str(match.get("match_id")),
                })
        examples.extend(group_examples)
        # Only after all same-time fixtures are featured do results enter history.
        for _, season, hid, aid, hg, ag, match in group:
            hr = _team_row(match, "home"); ar = _team_row(match, "away")
            histories[hid].append(hr); histories[aid].append(ar)
            season_histories[str(season)+":"+hid].append(hr)
            season_histories[str(season)+":"+aid].append(ar)
            stats[hid]["played"] += 1; stats[aid]["played"] += 1
            stats[hid]["gf"] += hg; stats[hid]["ga"] += ag
            stats[aid]["gf"] += ag; stats[aid]["ga"] += hg
            if hg > ag: stats[hid]["points"] += 3; league_state["home_wins"] += 1
            elif hg < ag: stats[aid]["points"] += 3
            else:
                stats[hid]["points"] += 1; stats[aid]["points"] += 1
                league_state["draws"] += 1
            league_state["played"] += 1
            league_state["home_goals"] += hg; league_state["away_goals"] += ag
    return examples


def _softmax(z: np.ndarray) -> np.ndarray:
    z = z - np.max(z, axis=1, keepdims=True)
    e = np.exp(z)
    return e / np.sum(e, axis=1, keepdims=True)


def _fit(x: np.ndarray, y: np.ndarray, reg: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mu = x.mean(axis=0)
    sd = x.std(axis=0)
    sd[sd < 1e-8] = 1.0
    xs = (x - mu) / sd
    xb = np.column_stack([np.ones(len(xs)), xs])
    n, d = xb.shape
    def objective(flat):
        w = flat.reshape(3, d)
        z = xb @ w.T
        p = _softmax(z)
        loss = -np.mean(np.log(np.clip(p[np.arange(n), y], 1e-12, 1.0)))
        loss += 0.5 * reg * np.sum(w[:,1:] ** 2)
        one = np.zeros_like(p); one[np.arange(n), y] = 1.0
        grad = ((p-one).T @ xb) / n
        grad[:,1:] += reg * w[:,1:]
        return loss, grad.ravel()
    result = minimize(objective, np.zeros(3*d), jac=True, method="L-BFGS-B",
                      options={"maxiter":1200,"ftol":1e-11})
    gradient_norm = float(np.max(np.abs(result.jac))) if result.jac is not None and np.all(np.isfinite(result.jac)) else float("inf")
    if (not np.isfinite(result.fun) or not np.all(np.isfinite(result.x))
            or (not result.success and gradient_norm > 1e-6)):
        raise RuntimeError(f"multinomial logistic optimizer failed: {result.message}; gradient_inf_norm={gradient_norm}")
    w = result.x.reshape(3,d)
    # Convert standardized coefficients to raw feature-space coefficients.
    raw = w[:,1:] / sd
    intercept = w[:,0] - np.sum(w[:,1:] * mu / sd, axis=1)
    return np.column_stack([intercept, raw]), mu, sd


def _probs(x: np.ndarray, coefficients: np.ndarray, temperature: float = 1.0,
           calibration_bias: np.ndarray | None = None) -> np.ndarray:
    z = np.column_stack([np.ones(len(x)), x]) @ coefficients.T
    if calibration_bias is not None:
        z = z / temperature + calibration_bias.reshape(1,3)
        return _softmax(z)
    return _softmax(z / temperature)


def _metrics(y: np.ndarray, p: np.ndarray) -> dict[str, Any]:
    one = np.eye(3)[y]
    return {
        "n": int(len(y)),
        "brier": float(np.mean(np.sum((p-one)**2, axis=1))),
        "log_loss": float(-np.mean(np.log(np.clip(p[np.arange(len(y)), y],1e-12,1.0)))),
        "accuracy": float(np.mean(np.argmax(p,axis=1)==y)),
        "classwise_reliability": {
            CLASSES[k]: [
                {"lower":b/10,"upper":(b+1)/10,
                 "n":int(np.sum((p[:,k]>=b/10)&(p[:,k]<(b+1)/10))),
                 "mean_probability":float(np.mean(p[(p[:,k]>=b/10)&(p[:,k]<(b+1)/10),k])) if np.any((p[:,k]>=b/10)&(p[:,k]<(b+1)/10)) else None,
                 "observed_rate":float(np.mean(y[(p[:,k]>=b/10)&(p[:,k]<(b+1)/10)]==k)) if np.any((p[:,k]>=b/10)&(p[:,k]<(b+1)/10)) else None}
                for b in range(10)
            ] for k in range(3)
        }
    }


def _bootstrap_delta(y: np.ndarray, model: np.ndarray, baseline: np.ndarray,
                     seed: int = 58321, reps: int = 500) -> dict[str, Any]:
    rng=np.random.default_rng(seed)
    n=len(y); deltas=[]
    one=np.eye(3)[y]
    for _ in range(reps):
        ix=rng.integers(0,n,n)
        pm=model[ix]; pb=baseline[ix]; yy=y[ix]; oo=one[ix]
        bm=np.mean(np.sum((pm-oo)**2,axis=1))-np.mean(np.sum((pb-oo)**2,axis=1))
        lm=-np.mean(np.log(np.clip(pm[np.arange(n),yy],1e-12,1)) )
        lb=-np.mean(np.log(np.clip(pb[np.arange(n),yy],1e-12,1)) )
        deltas.append((bm,lm-lb))
    a=np.asarray(deltas)
    return {"brier_delta_95pct":[float(x) for x in np.quantile(a[:,0],[.025,.975])],
            "log_loss_delta_95pct":[float(x) for x in np.quantile(a[:,1],[.025,.975])],
            "replicates":reps,"seed":seed}


def _feature_matrix(examples: Sequence[Mapping[str, Any]],
                    keys: Sequence[str],
                    imputation_values: Mapping[str, float] | None = None
                    ) -> tuple[np.ndarray, dict[str, float]]:
    """Build a finite matrix while preserving missingness as a separate feature.

    Imputation is learned from the training partition only and reused unchanged
    for validation, holdout and live inference. None remains None in the source
    feature package; it is never rewritten as an observed zero.
    """
    raw = np.empty((len(examples), len(keys)), dtype=float)
    for i, example in enumerate(examples):
        features = example["features"]
        for j, key in enumerate(keys):
            value = features.get(key)
            if value is None:
                raw[i, j] = np.nan
            else:
                if isinstance(value, bool):
                    raise ValueError(f"boolean model feature is invalid: {key}")
                numeric = float(value)
                if not np.isfinite(numeric):
                    raise ValueError(f"non-finite model feature: {key}")
                raw[i, j] = numeric
    if imputation_values is None:
        fill = {}
        for j, key in enumerate(keys):
            observed = raw[np.isfinite(raw[:, j]), j]
            # A feature entirely absent in the training partition has no
            # learned numeric effect; its missingness indicator remains 1.
            fill[key] = float(np.median(observed)) if len(observed) else 0.0
    else:
        if set(imputation_values) != set(keys):
            raise ValueError("imputation schema does not match model feature schema")
        fill = {key: float(imputation_values[key]) for key in keys}
        if not all(np.isfinite(value) for value in fill.values()):
            raise ValueError("imputation values must be finite")
    for j, key in enumerate(keys):
        missing = ~np.isfinite(raw[:, j])
        if np.any(missing):
            raw[missing, j] = fill[key]
    return raw, fill


def _select_model(train: Sequence[Mapping[str, Any]],
                  valid: Sequence[Mapping[str, Any]]) -> tuple[np.ndarray, float, float, np.ndarray, np.ndarray, dict[str, float]]:
    xtr, imputation_values = _feature_matrix(train, FEATURE_KEYS)
    ytr=np.asarray([e["label"] for e in train],dtype=int)
    xv, _ = _feature_matrix(valid, FEATURE_KEYS, imputation_values)
    yv=np.asarray([e["label"] for e in valid],dtype=int)
    candidates=[]
    one=np.zeros((len(yv),3)); one[np.arange(len(yv)),yv]=1.0
    for reg in (0.001,0.01,0.1,1.0,10.0):
        coef,_,_=_fit(xtr,ytr,reg)
        z=np.column_stack([np.ones(len(xv)),xv]) @ coef.T
        def calibration_objective(parameters):
            log_temperature=float(parameters[0])
            temperature=float(np.exp(log_temperature))
            bias=parameters[1:]
            calibrated=z/temperature+bias.reshape(1,3)
            probabilities=_softmax(calibrated)
            loss=-np.mean(np.log(np.clip(probabilities[np.arange(len(yv)),yv],1e-12,1.0)))
            loss += 0.05*np.sum(bias**2)
            residual=probabilities-one
            gradient_log_temperature=float(np.mean(np.sum(residual*(-z/temperature),axis=1)))
            gradient_bias=np.mean(residual,axis=0)+0.1*bias
            return loss,np.concatenate(([gradient_log_temperature],gradient_bias))
        fitted=minimize(
            calibration_objective,np.zeros(4),jac=True,method="L-BFGS-B",
            bounds=[(math.log(0.6),math.log(2.0)),(None,None),(None,None),(None,None)],
            options={"maxiter":1000,"ftol":1e-12,"gtol":1e-8,"maxls":50},
        )
        gradient_norm=float(np.max(np.abs(fitted.jac))) if fitted.jac is not None and np.all(np.isfinite(fitted.jac)) else float("inf")
        if (not np.isfinite(fitted.fun) or not np.all(np.isfinite(fitted.x))
                or (not fitted.success and gradient_norm > 1e-6)):
            raise RuntimeError(f"joint validation calibration optimizer failed: {fitted.message}; gradient_inf_norm={gradient_norm}")
        temp=float(np.exp(fitted.x[0])); bias=fitted.x[1:]
        pv=_softmax(z/temp+bias.reshape(1,3))
        val_loss=_metrics(yv,pv)["log_loss"]
        candidates.append((val_loss,reg,temp,coef,bias))
    _,reg,temp,coef,bias=min(candidates,key=lambda x:x[0])
    return coef,reg,temp,np.bincount(ytr,minlength=3)/len(ytr),bias,imputation_values


def _train(examples: Sequence[Mapping[str, Any]], league: str, run_id: str) -> dict[str, Any]:
    folds=[]
    pooled_y=[]; pooled_model=[]; pooled_baseline=[]
    for holdout_season in (2024,2025,2026):
        train=[e for e in examples if 2021 <= e["season"] <= holdout_season-2]
        valid=[e for e in examples if e["season"] == holdout_season-1]
        hold=[e for e in examples if e["season"] == holdout_season]
        if min(len(train),len(valid),len(hold)) < 100:
            continue
        coef,reg,temp,base_freq,bias,imputation_values=_select_model(train,valid)
        xh,_=_feature_matrix(hold,FEATURE_KEYS,imputation_values)
        yh=np.asarray([e["label"] for e in hold],dtype=int)
        ph=_probs(xh,coef,temp,bias)
        pbase=np.tile(base_freq,(len(yh),1))
        mm=_metrics(yh,ph); bm=_metrics(yh,pbase)
        coeff_map={}
        for i,cls in enumerate(CLASSES):
            coeff_map[cls]={"__intercept__":float(coef[i,0]/temp+bias[i])}
            for j,key in enumerate(FEATURE_KEYS):
                coeff_map[cls][key]=float(coef[i,j+1]/temp)
        folds.append({
            "holdout_season":holdout_season,
            "train_seasons":sorted({int(e["season"]) for e in train}),
            "validation_season":holdout_season-1,
            "counts":{"train":len(train),"validation":len(valid),"holdout":len(hold)},
            "regularization":reg,"temperature":temp,"validation_class_bias":bias.tolist(),
            "feature_imputation_values":imputation_values,
            "baseline":bm,"model":mm,"coefficients":coeff_map,
            "training_end_utc":max(e["kickoff"] for e in train),
            "validation_start_utc":min(e["kickoff"] for e in valid),
            "validation_end_utc":max(e["kickoff"] for e in valid),
            "holdout_start_utc":min(e["kickoff"] for e in hold),
            "holdout_end_utc":max(e["kickoff"] for e in hold),
        })
        pooled_y.extend(yh.tolist())
        pooled_model.extend(ph.tolist())
        pooled_baseline.extend(pbase.tolist())
    training_scope = (
        "RUN1_ALL_VENUE_LAST_5_PER_TEAM"
        if run_id == "RUN1" else
        "RUN2L_INDEPENDENT_HOME_LAST_5_AND_AWAY_LAST_5"
    )
    sample_payload = {
        "run_id": run_id, "training_scope": training_scope,
        "examples": [{
        "match_id": str(e.get("match_id")), "kickoff": e["kickoff"],
        "season": int(e["season"]), "label": int(e["label"]),
        "features": e["features"],
    } for e in examples]}
    training_sample_fingerprint = hashlib.sha256(
        json.dumps(sample_payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    if not folds or len(pooled_y)<250:
        return {"status":"BLOCKED_INSUFFICIENT_ROLLING_ORIGIN_HOLDOUT",
                "run_id":run_id,"training_scope":training_scope,
                "training_sample_fingerprint":training_sample_fingerprint,
                "training_sample_count":len(examples),
                "folds":folds,"holdout_n":len(pooled_y)}
    yh=np.asarray(pooled_y,dtype=int)
    ph=np.asarray(pooled_model,dtype=float)
    pb=np.asarray(pooled_baseline,dtype=float)
    mm=_metrics(yh,ph); bm=_metrics(yh,pb)
    ci=_bootstrap_delta(yh,ph,pb,seed=58321+len(yh),reps=2000)
    rolling_accepted=(mm["brier"]<bm["brier"] and mm["log_loss"]<bm["log_loss"]
                      and ci["brier_delta_95pct"][1]<0
                      and ci["log_loss_delta_95pct"][1]<0)
    production_train=[e for e in examples if 2021 <= e["season"] <= 2025]
    production_valid=[e for e in examples if e["season"] == 2026]
    production_ready=min(len(production_train),len(production_valid)) >= 100
    historical_only=False
    final_coeff_map=None
    if production_ready:
        coef,reg,temp,base_freq,bias,imputation_values=_select_model(production_train,production_valid)
        training_end=max(e["kickoff"] for e in production_train)
        validation_start=min(e["kickoff"] for e in production_valid)
        validation_end=max(e["kickoff"] for e in production_valid)
        training_seasons=sorted({int(e["season"]) for e in production_train})
        validation_season=2026
        candidate_status="ROLLING_ORIGIN_VALIDATED_CANDIDATE" if rolling_accepted else "BLOCKED_ROLLING_ORIGIN_METRICS_NOT_CONFIDENTLY_BETTER"
        production_train_count=len(production_train)
        production_valid_count=len(production_valid)
    elif rolling_accepted:
        # Keep a rigorously evaluated historical fold as diagnostic only. It
        # is not promoted or used as a live model without a later untouched
        # season and provider-native fixture identity.
        latest=max(folds,key=lambda f:f["holdout_season"])
        final_coeff_map=latest["coefficients"]
        imputation_values=latest["feature_imputation_values"]
        reg=latest["regularization"]; temp=latest["temperature"]
        training_end=latest["training_end_utc"]
        validation_start=latest["validation_start_utc"]
        validation_end=latest["validation_end_utc"]
        training_seasons=latest["train_seasons"]
        validation_season=latest["validation_season"]
        candidate_status="ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY"
        production_train_count=latest["counts"]["train"]
        production_valid_count=latest["counts"]["validation"]
        historical_only=True
    else:
        return {"status":"BLOCKED_ROLLING_ORIGIN_METRICS_NOT_CONFIDENTLY_BETTER",
                "run_id":run_id,"training_scope":training_scope,
                "training_sample_fingerprint":training_sample_fingerprint,
                "training_sample_count":len(examples),
                "folds":folds,"rolling_holdout":{"baseline":bm,"model":mm,"bootstrap_delta":ci},
                "release_authorized":False}
    if final_coeff_map is None:
        final_coeff_map={}
        for i,cls in enumerate(CLASSES):
            final_coeff_map[cls]={"__intercept__":float(coef[i,0]/temp+bias[i])}
            for j,key in enumerate(FEATURE_KEYS):
                final_coeff_map[cls][key]=float(coef[i,j+1]/temp)
    return {
        "status":candidate_status,
        "league":league,"run_id":run_id,"training_scope":training_scope,
        "training_sample_fingerprint":training_sample_fingerprint,
        "training_sample_count":len(examples),
        "model_id":f"AMD273-{league}-{run_id}-rolling-origin-v4",
        "training_end_utc":training_end,
        "validation_start_utc":validation_start,
        "validation_end_utc":validation_end,
        "production_training_seasons":training_seasons,
        "production_validation_season":validation_season,
        "counts":{"production_train":production_train_count,
                  "production_validation":production_valid_count,
                  "rolling_holdout":len(yh)},
        "regularization":reg,"temperature":temp,
        "feature_keys":list(FEATURE_KEYS),
        "feature_imputation_values":imputation_values,
        "baseline_holdout":bm,"model_holdout":mm,
        "bootstrap_delta":ci,"rolling_folds":folds,
        "coefficients":final_coeff_map,
        "chronology":{
            "folds":[{"train_seasons":f["train_seasons"],
                      "validation":f["validation_season"],
                      "untouched_holdout":f["holdout_season"]} for f in folds],
            "production_model_training_seasons":training_seasons,
            "production_temperature_validation":validation_season,
            "same_kickoff_grouped_before_state_update":True,
            "future_results_used_for_features":False,
            "historical_diagnostic_only":historical_only,
        },
        "missingness_policy":"Optional opponent, score-event, denominator-dependent behavior, and season-context values remain null in source feature packages and carry dedicated missingness indicators. The model matrix learns median imputations from the training partition only and freezes them for validation, holdout and live inference; missing is never reported as observed zero.",
        "draw_feature_scope":{
            "consumed":["recent_draw_rate","equalizers_per_match","late_equalizers_per_match",
                        "lead_protection_rate","lead_opportunities_per_match",
                        "equalizer_recovery_rate","trailing_episodes_per_match",
                        "equalized_episodes_per_match","score_state_transitions_per_match","draw_time_fraction",
                        "lead_time_fraction","trailing_time_fraction",
                        "late_trailing_minutes_per_match","draw_recovery_per_match",
                        "lead_loss_events_per_match","late_equalizer_hazard"],
            "unknown":["equalizer_chance_access","equalizer_conversion",
                       "exact_stoppage_adjusted_draw_time","late_equalizer_exposure_beyond_regulation",
                       "lineup_player_coach_effects"],
        },
        "release_authorized":False,
        "release_reason":(
            "Historical rolling-origin diagnostic only; no later untouched season and no provider-native live fixture identity."
            if historical_only else
            "Rolling-origin results-only candidate only; it has no untouched future holdout after the production 2026 validation window, and chance denominators, time-in-state hazard exposure, and verified lineup/player/coach inputs remain outside this dataset."
        ),
    }

def train_all(data_dir: Path, selected_leagues: set[str] | None = None) -> dict[str, Any]:
    roots=_source_data_dirs(data_dir)
    leagues=set()
    for root in roots:
        for path in root.glob("*-20[2][1-6].json"):
            match=re.fullmatch(r"(.+)-(20[2][1-6])\.json",path.name)
            if match:
                leagues.add(match.group(1))
        for path in root.glob("*/*.json"):
            try:
                payload=json.loads(path.read_text(encoding="utf-8"))
            except (OSError,ValueError):
                continue
            competition_id=payload.get("competition_id")
            if competition_id and payload.get("matches"):
                leagues.add(str(competition_id))
    result={"amendment":"AMD272/AMD273","provider":"MULTI_SOURCE_FREE_HISTORICAL_RESULTS",
            "billing":"FREE_ONLY","data_window":[2021,2026],
            "data_directories":[str(p) for p in roots],"models":{}}
    for league in sorted(leagues):
        if selected_leagues is not None and league not in selected_leagues:
            continue
        matches=_load_matches(data_dir,league)
        if not matches:
            continue
        result["models"][league]={}
        for run_id in ("RUN1","RUN2L"):
            examples=build_examples(matches,run_id)
            result["models"][league][run_id]=_train(examples,league,run_id)
            result["models"][league][run_id]["examples_total"]=len(examples)
            providers=sorted({
                str(m.get("source_provider") or m.get("provider") or "OpenLigaDB")
                for m in matches
            })
            result["models"][league][run_id]["source_providers"]=providers
            result["models"][league][run_id]["live_identity_verified"]=(
                providers == ["OpenLigaDB"] and
                all(m.get("home_team",{}).get("id") is not None and
                    m.get("away_team",{}).get("id") is not None for m in matches)
            )
            result["models"][league][run_id]["live_fixture_identity_policy"]=(
                "OPENLIGADB_NATIVE_TEAM_IDS" if result["models"][league][run_id]["live_identity_verified"]
                else "HISTORICAL_ONLY_CROSS_PROVIDER_OR_NONLIVE_IDENTITY_NOT_VERIFIED"
            )
    result["release_authorized"]=False
    result["policy"]="No cross-league transfer. Each league requires its own paired Run1/Run2-L rolling-origin validation, and historical date-only sources cannot satisfy T-10/live-fixture evidence."
    return result


def build_fixture_features(matches: Sequence[Mapping[str, Any]], home_team_id: int | str,
                            away_team_id: int | str, kickoff_utc: str,
                            season: int, run_id: str) -> dict[str, float] | None:
    """Build live fixture features with the same strict pre-kickoff engine."""
    cutoff=_dt(kickoff_utc)
    histories: dict[str,list[dict[str,Any]]] = defaultdict(list)
    season_histories: dict[str,list[dict[str,Any]]] = defaultdict(list)
    stats: dict[str,dict[str,float]] = defaultdict(lambda:{"played":0.0,"points":0.0,"gf":0.0,"ga":0.0})
    league_state={"played":0.0,"home_goals":0.0,"away_goals":0.0,"home_wins":0.0,"draws":0.0}
    prepared=[]
    for m in matches:
        score=_valid_score(m)
        if score is None or not m.get("kickoff"):
            continue
        try:
            when=_dt(m["kickoff"])
            if when >= cutoff:
                continue
            hid=str(m["home_team"]["id"]); aid=str(m["away_team"]["id"])
            sy=int(m.get("season") or m.get("leagueSeason") or when.year)
        except (KeyError,TypeError,ValueError):
            continue
        prepared.append((when,sy,hid,aid,score[0],score[1],m))
    prepared.sort(key=lambda x:x[0])
    i=0
    while i<len(prepared):
        when=prepared[i][0]; group=[]
        while i<len(prepared) and prepared[i][0]==when:
            group.append(prepared[i]); i+=1
        for _,sy,hid,aid,hg,ag,m in group:
            hr=_team_row(m,"home"); ar=_team_row(m,"away")
            histories[hid].append(hr); histories[aid].append(ar)
            season_histories[str(sy)+":"+hid].append(hr)
            season_histories[str(sy)+":"+aid].append(ar)
            stats[hid]["played"]+=1; stats[aid]["played"]+=1
            stats[hid]["gf"]+=hg; stats[hid]["ga"]+=ag
            stats[aid]["gf"]+=ag; stats[aid]["ga"]+=hg
            if hg>ag: stats[hid]["points"]+=3; league_state["home_wins"]+=1
            elif hg<ag: stats[aid]["points"]+=3
            else:
                stats[hid]["points"]+=1; stats[aid]["points"]+=1; league_state["draws"]+=1
            league_state["played"]+=1
            league_state["home_goals"]+=hg; league_state["away_goals"]+=ag
    return _features(histories,season_histories,stats,league_state,
                     str(home_team_id),str(away_team_id),season,run_id)


def predict_candidate(registry: Mapping[str, Any], league: str, run_id: str,
                      features: Mapping[str, float], kickoff_utc: str) -> dict[str, Any]:
    """Apply a frozen results-only candidate only after its untouched holdout ends."""
    cutoff=_dt(kickoff_utc)
    model=(registry.get("models") or {}).get(league,{}).get(run_id,{})
    if model.get("status") != "ROLLING_ORIGIN_VALIDATED_CANDIDATE":
        return {"status":"BLOCKED_NO_ACCEPTED_CHRONOLOGICAL_CANDIDATE",
                "model_status":model.get("status","MISSING")}
    if _dt(model["validation_end_utc"]) >= cutoff:
        return {"status":"BLOCKED_VALIDATION_WINDOW_NOT_BEFORE_FIXTURE",
                "validation_end_utc":model["validation_end_utc"]}
    keys=model.get("feature_keys") or list(FEATURE_KEYS)
    if set(keys) != set(FEATURE_KEYS) or any(k not in features for k in keys):
        return {"status":"BLOCKED_FEATURE_SCHEMA_MISMATCH"}
    imputation_values=model.get("feature_imputation_values")
    if not isinstance(imputation_values, Mapping) or set(imputation_values) != set(keys):
        return {"status":"BLOCKED_FEATURE_IMPUTATION_SCHEMA_MISMATCH"}
    for key in OPTIONAL_FEATURE_KEYS:
        value=features.get(key)
        missing_flag=features.get(f"{key}__missing")
        if missing_flag not in (0, 0.0, 1, 1.0) or bool(missing_flag) != (value is None):
            return {"status":"BLOCKED_INCONSISTENT_MISSINGNESS_FLAG","feature":key}
    model_features={}
    try:
        for key in keys:
            value=features[key]
            if isinstance(value, bool):
                return {"status":"BLOCKED_INVALID_FEATURE_VALUE","feature":key}
            model_features[key]=(float(imputation_values[key]) if value is None else float(value))
            if not np.isfinite(model_features[key]):
                return {"status":"BLOCKED_NONFINITE_FEATURE_VALUE","feature":key}
    except (TypeError,ValueError):
        return {"status":"BLOCKED_INVALID_FEATURE_VALUE"}
    coeff=model.get("coefficients") or {}
    logits={}
    for cls in CLASSES:
        mapping=coeff.get(cls) or {}
        if set(mapping) != set(keys) | {"__intercept__"}:
            return {"status":"BLOCKED_COEFFICIENT_SCHEMA_MISMATCH"}
        logits[cls]=float(mapping["__intercept__"])+sum(
            float(mapping[k])*model_features[k] for k in keys)
    peak=max(logits.values())
    expv={k:math.exp(v-peak) for k,v in logits.items()}
    total=sum(expv.values())
    probs={k:expv[k]/total for k in CLASSES}
    return {
        "status":"EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE",
        "model_id":model["model_id"],"run_id":run_id,"league":league,
        "probabilities":probs,"selected_class":max(CLASSES,key=lambda k:probs[k]),
        "training_end_utc":model["training_end_utc"],
        "validation_end_utc":model["validation_end_utc"],
        "rolling_holdout_metrics":model["model_holdout"],
        "holdout_metrics":model["model_holdout"],
        "release_authorized":False,
        "release_reason":model.get("release_reason"),
    }


def load_history_matches(data_dir: Path, league: str,
                         current_snapshot: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Merge archived seasons with the just-fetched snapshot; current data wins on duplicate IDs."""
    rows=[]
    roots=_source_data_dirs(data_dir)
    for root in roots:
        for season in range(2021,2027):
            path=root/f"{league}-{season}.json"
            if path.exists():
                payload=json.loads(path.read_text(encoding="utf-8"))
                rows.extend(payload.get("matches",[]))
        nested=root/league
        if nested.is_dir():
            for path in nested.glob("*.json"):
                try:
                    payload=json.loads(path.read_text(encoding="utf-8"))
                except (OSError,ValueError):
                    continue
                if payload.get("competition_id")==league:
                    rows.extend(payload.get("matches",[]))
    matches={}
    for match in _provider_consistent_rows(rows):
        mid=_cross_source_match_key(match)
        if mid:
            old=matches.get(mid)
            if old is None or (match.get("timezone_verified") and not old.get("timezone_verified")):
                matches[mid]=match
    if current_snapshot:
        for m in current_snapshot.get("matches",[]):
            mid=_cross_source_match_key(m)
            if mid:
                matches[mid]=m
    return sorted(matches.values(),key=lambda m:(_dt(m["kickoff"]),str(m.get("match_id"))))


def main() -> int:
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="contract58321_build/data/openligadb")
    p.add_argument("--output",default="contract58321_build/data/amd272/calibration-candidate.json")
    a=p.parse_args()
    result=train_all(Path(a.data_dir))
    out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":"COMPLETED_DIAGNOSTIC_TRAINING",
                      "output":str(out),
                      "models":{lg:{run:val.get("status") for run,val in runs.items()}
                                for lg,runs in result["models"].items()}},ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
