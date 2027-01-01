"""AMD377: raw evidence -> reproducible numerical parameters.

Only derives features justified by the supplied raw records. Results-only
sources never imply player, event, tactical, xG, coach or bench evidence.
Python standard library only; executable as a module or CLI.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping


VERSION = "AMD377-1.0.0"
RECENCY_DECAY = 0.85
DEFAULT_MIN_SAMPLE = 5
MAX_GOALS = 12


class EvidencePipelineError(ValueError):
    pass


@dataclass(frozen=True)
class RawSource:
    source_id: str
    provider: str
    url: str
    retrieved_at_utc: str
    payload_sha256: str
    adapter_version: str


@dataclass(frozen=True)
class Parameter:
    name: str
    value: float | int | None
    unit: str
    status: str
    method: str
    source_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    sample_size: int
    uncertainty: Mapping[str, float] | None = None
    reason: str | None = None


# Registry is intentionally explicit: every feature has a raw-data contract,
# a method and a minimum sample. Unsupported features remain UNKNOWN.
FEATURE_REGISTRY: dict[str, dict[str, Any]] = {
    "matches_played": {"raw": ["finished_match_id"], "method": "count", "minimum": 1},
    "wins": {"raw": ["final_score"], "method": "count_team_wins", "minimum": 1},
    "draws": {"raw": ["final_score"], "method": "count_equal_final_scores", "minimum": 1},
    "losses": {"raw": ["final_score"], "method": "count_team_losses", "minimum": 1},
    "points_per_match": {"raw": ["final_score"], "method": "sum(3W+1D)/n", "minimum": 5},
    "goals_for_per_match": {"raw": ["final_score"], "method": "sum(GF)/n", "minimum": 5},
    "goals_against_per_match": {"raw": ["final_score"], "method": "sum(GA)/n", "minimum": 5},
    "goal_difference_per_match": {"raw": ["final_score"], "method": "sum(GF-GA)/n", "minimum": 5},
    "win_rate": {"raw": ["final_score"], "method": "W/n + Wilson 95% interval", "minimum": 5},
    "draw_rate": {"raw": ["final_score"], "method": "D/n + Wilson 95% interval", "minimum": 5},
    "loss_rate": {"raw": ["final_score"], "method": "L/n + Wilson 95% interval", "minimum": 5},
    "clean_sheet_rate": {"raw": ["final_score"], "method": "count(GA=0)/n", "minimum": 5},
    "failed_to_score_rate": {"raw": ["final_score"], "method": "count(GF=0)/n", "minimum": 5},
    "btts_rate": {"raw": ["final_score"], "method": "count(GF>0 and GA>0)/n", "minimum": 5},
    "weighted_goals_for": {"raw": ["final_score", "match_date"], "method": "sum(w_i*GF_i)/sum(w_i), w_i=0.85^age", "minimum": 5},
    "weighted_goals_against": {"raw": ["final_score", "match_date"], "method": "sum(w_i*GA_i)/sum(w_i), w_i=0.85^age", "minimum": 5},
    "draw_after_draw": {"raw": ["chronological_final_scores"], "method": "adjacent D->D / prior D transitions", "minimum": 6},
    "xg_for": {"raw": ["team_xg"], "method": "source-backed mean xG", "minimum": 5},
    "xg_against": {"raw": ["opponent_xg"], "method": "source-backed mean xGA", "minimum": 5},
    "shot_quality": {"raw": ["shot_xg_or_location"], "method": "validated shot-level model", "minimum": 1},
    "lineup_strength": {"raw": ["confirmed_lineup", "player_ratings", "minutes"], "method": "position-aware player contribution model", "minimum": 1},
    "availability_impact": {"raw": ["injury", "suspension", "expected_minutes"], "method": "replacement-adjusted player impact", "minimum": 1},
    "coach_effect": {"raw": ["coach_identity", "dated_match_events"], "method": "hierarchical coach effect with opponent/venue controls", "minimum": 30},
    "bench_impact": {"raw": ["substitutions", "player_minutes", "post_sub_events"], "method": "counterfactual substitution impact model", "minimum": 1},
    "card_effect": {"raw": ["card_events", "event_minute", "score_state"], "method": "time-varying manpower-state model", "minimum": 1},
    "equalizer_access": {"raw": ["goal_events", "score_state_before_goal", "event_minute"], "method": "equalizer opportunities / trailing states", "minimum": 20},
    "equalizer_conversion": {"raw": ["shots", "goal_events", "score_state"], "method": "equalizer goals / validated equalizer chances", "minimum": 20},
    "lead_protection": {"raw": ["goal_events", "score_state", "event_minute"], "method": "lead-retained full-time / lead states", "minimum": 20},
    "late_equalizer_hazard": {"raw": ["goal_events", "event_minute", "score_state"], "method": "time-varying hazard model", "minimum": 30},
    "score_state_transitions": {"raw": ["chronological_goal_events"], "method": "regularized transition matrix by minute band", "minimum": 50},
    "opponent_adjusted_strength": {"raw": ["final_score", "opponent_rating"], "method": "time-decayed hierarchical/Elo model", "minimum": 20},
    "league_dna": {"raw": ["league_finished_matches"], "method": "league-level hierarchical rates", "minimum": 100},
    "weather_effect": {"raw": ["stadium_weather_at_kickoff"], "method": "matched historical regression", "minimum": 100},
    "referee_effect": {"raw": ["referee_id", "match_events"], "method": "referee-adjusted event model", "minimum": 30},
}


def _utc(value: str) -> str:
    if not isinstance(value, str):
        raise EvidencePipelineError("date must be an ISO-8601 string")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EvidencePipelineError(f"invalid ISO-8601 date: {value}") from exc
    if dt.tzinfo is None:
        raise EvidencePipelineError("timezone is mandatory; naive timestamps rejected")
    return dt.astimezone(timezone.utc).isoformat()


def _number(value: Any, label: str, integer: bool = False) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise EvidencePipelineError(f"{label}: finite numeric value required")
    if integer and (value < 0 or int(value) != value):
        raise EvidencePipelineError(f"{label}: non-negative integer required")
    return int(value) if integer else float(value)


def normalize_matches(rows: Any, source_id: str) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        raise EvidencePipelineError("matches must be a list")
    out, seen = [], set()
    for raw in rows:
        if not isinstance(raw, Mapping):
            raise EvidencePipelineError("each raw match must be an object")
        raw_match_id = raw.get("match_id")
        if raw_match_id is None:
            raise EvidencePipelineError("missing match_id")
        match_id = str(raw_match_id).strip()
        if not match_id or match_id in seen:
            raise EvidencePipelineError("missing or duplicate match_id")
        seen.add(match_id)
        if raw.get("status") not in {"FINISHED", "finished", "Finished"}:
            continue
        home_id, away_id = raw.get("home_team_id"), raw.get("away_team_id")
        if home_id is None or away_id is None or str(home_id) == str(away_id):
            raise EvidencePipelineError(f"{match_id}: invalid team IDs")
        hg = _number(raw.get("home_goals"), f"{match_id}.home_goals", True)
        ag = _number(raw.get("away_goals"), f"{match_id}.away_goals", True)
        out.append({
            "match_id": match_id, "date_utc": _utc(raw.get("date")),
            "home_team_id": str(home_id), "away_team_id": str(away_id),
            "home_goals": hg, "away_goals": ag, "source_id": source_id,
        })
    return sorted(out, key=lambda x: x["date_utc"], reverse=True)


def parse_openligadb(payload: Any) -> list[dict[str, Any]]:
    """Map OpenLigaDB getmatchdata JSON to canonical result records."""
    if not isinstance(payload, list):
        raise EvidencePipelineError("OpenLigaDB response must be a JSON list")
    result = []
    for m in payload:
        if not isinstance(m, Mapping):
            continue
        results = m.get("MatchResults") or []
        final = [r for r in results if isinstance(r, Mapping) and r.get("ResultTypeID") == 2]
        if not final:
            final = [r for r in results if isinstance(r, Mapping) and r.get("ResultTypeID") == 1]
        # A not-yet-finished fixture is still useful as a schedule record, but
        # it must carry null scores. A finished match without a final result is
        # malformed and is omitted rather than assigned a fabricated score.
        is_finished = m.get("MatchIsFinished") is True
        if not final and is_finished:
            continue
        score = final[-1] if final else None
        t1, t2 = m.get("Team1") or {}, m.get("Team2") or {}
        result.append({
            "match_id": m.get("MatchID"),
            "date": m.get("MatchDateTimeUTC"),
            "home_team_id": t1.get("TeamId"), "away_team_id": t2.get("TeamId"),
            "home_goals": score.get("PointsTeam1") if score else None,
            "away_goals": score.get("PointsTeam2") if score else None,
            "status": "FINISHED" if is_finished else "SCHEDULED",
        })
    return result


def fetch_json(url: str, timeout: float = 20.0) -> tuple[Any, bytes]:
    if not isinstance(url, str) or not url.startswith("https://"):
        raise EvidencePipelineError("only explicit HTTPS source URLs are accepted")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Contract58321-AMD377/1.0", "Accept": "application/json"
    })
    with urllib.request.urlopen(req, timeout=timeout) as response:
        if response.status != 200:
            raise EvidencePipelineError(f"source HTTP status {response.status}")
        raw = response.read()
    try:
        return json.loads(raw.decode("utf-8")), raw
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EvidencePipelineError("source did not return valid UTF-8 JSON") from exc


def acquire_openligadb(league_shortcut: str, season: int, group_order_id: int | None = None,
                        timeout: float = 20.0) -> tuple[dict[str, Any], RawSource]:
    """Fetch OpenLigaDB raw match JSON and preserve the exact response hash."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", str(league_shortcut)):
        raise EvidencePipelineError("invalid OpenLigaDB league shortcut")
    if isinstance(season, bool) or not isinstance(season, int) or not 1900 <= season <= 2100:
        raise EvidencePipelineError("season must be an integer in [1900,2100]")
    url = f"https://api.openligadb.de/getmatchdata/{league_shortcut}/{season}"
    if group_order_id is not None:
        if isinstance(group_order_id, bool) or not isinstance(group_order_id, int) or group_order_id < 0:
            raise EvidencePipelineError("group_order_id must be a non-negative integer")
        url += f"/{group_order_id}"
    raw_payload, raw_bytes = fetch_json(url, timeout)
    digest = hashlib.sha256(raw_bytes).hexdigest()
    source_id = f"openligadb:{league_shortcut}:{season}:{digest[:16]}"
    matches = parse_openligadb(raw_payload)
    if not matches:
        raise EvidencePipelineError("OpenLigaDB returned no parseable match records")
    canonical = {"matches": matches}
    source = RawSource(
        source_id, "OpenLigaDB", url, datetime.now(timezone.utc).isoformat(),
        digest, "openligadb-getmatchdata-v1"
    )
    return canonical, source


def wilson(successes: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n <= 0 or not 0 <= successes <= n:
        raise EvidencePipelineError("invalid Wilson interval counts")
    p, z2 = successes / n, z * z
    den = 1 + z2 / n
    center = p + z2 / (2 * n)
    half = z * math.sqrt((p * (1-p) + z2/(4*n))/n)
    return max(0.0, (center-half)/den), min(1.0, (center+half)/den)


def _parameter(name: str, value: float | int | None, unit: str, method: str,
               source_id: str, rows: list[dict[str, Any]], uncertainty=None,
               status: str = "VERIFIED_DERIVED", reason=None) -> dict[str, Any]:
    return asdict(Parameter(
        name, value, unit, status, method, (source_id,),
        tuple(x["match_id"] for x in rows), len(rows), uncertainty, reason
    ))


def _team_matches(matches: list[dict[str, Any]], team_id: str, venue: str) -> list[dict[str, Any]]:
    rows = []
    for m in matches:
        home = m["home_team_id"] == team_id
        away = m["away_team_id"] == team_id
        if not (home or away) or (venue == "home" and not home) or (venue == "away" and not away):
            continue
        gf, ga = (m["home_goals"], m["away_goals"]) if home else (m["away_goals"], m["home_goals"])
        rows.append({**m, "gf": gf, "ga": ga, "result": "W" if gf > ga else "D" if gf == ga else "L"})
    return rows


def _unknown_parameter_entries(derived: set[str], sample_size: int) -> dict[str, dict[str, Any]]:
    unknown = {}
    for name, spec in FEATURE_REGISTRY.items():
        if name in derived:
            continue
        required = spec["minimum"]
        unknown[name] = {
            "parameter": name, "value": None, "unit": "UNKNOWN",
            "status": "UNKNOWN", "method": spec["method"],
            "required_raw_fields": spec["raw"], "minimum_sample": required,
            "sample_size": sample_size,
            "reason": (f"INSUFFICIENT_SAMPLE:{sample_size}<{required}"
                       if sample_size < required and spec["raw"] == ["final_score"]
                       else "REQUIRED_RAW_EVIDENCE_NOT_ACQUIRED_OR_NOT_VALIDATED")
        }
    return unknown


def derive_team_features(matches: list[dict[str, Any]], team_id: str, venue: str,
                         source_id: str, minimum: int = DEFAULT_MIN_SAMPLE) -> dict[str, Any]:
    if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum < 1:
        raise EvidencePipelineError("minimum sample must be a positive integer")
    if venue not in {"all", "home", "away"}:
        raise EvidencePipelineError("venue must be all, home or away")
    rows = _team_matches(matches, team_id, venue)
    n = len(rows)
    if n < minimum:
        return {
            "team_id": team_id, "venue_scope": venue, "status": "INSUFFICIENT_SAMPLE",
            "sample_size": n, "required_sample": minimum, "parameters": {},
            "unknown": list(FEATURE_REGISTRY),
            "unknown_parameters": _unknown_parameter_entries(set(), n),
        }
    wins = sum(r["result"] == "W" for r in rows)
    draws = sum(r["result"] == "D" for r in rows)
    losses = n - wins - draws
    gf = [r["gf"] for r in rows]
    ga = [r["ga"] for r in rows]
    points = [3 if r["result"] == "W" else 1 if r["result"] == "D" else 0 for r in rows]
    weights = [RECENCY_DECAY ** age for age in range(n)]
    weight_sum = sum(weights)
    def mean_se(xs):
        if len(xs) < 2:
            return None
        mu = sum(xs)/len(xs)
        return math.sqrt(sum((x-mu)**2 for x in xs)/(len(xs)-1)/len(xs))
    params = {}
    counts = {"wins": wins, "draws": draws, "losses": losses}
    for key, count in counts.items():
        params[key] = _parameter(key, count, "matches", f"count({key})", source_id, rows)
    params["matches_played"] = _parameter("matches_played", n, "matches", "count(finished)", source_id, rows)
    params["points_per_match"] = _parameter("points_per_match", sum(points)/n, "points/match", "sum(3W+1D)/n", source_id, rows, {"standard_error": mean_se(points)})
    params["goals_for_per_match"] = _parameter("goals_for_per_match", sum(gf)/n, "goals/match", "sum(GF)/n", source_id, rows, {"standard_error": mean_se(gf)})
    params["goals_against_per_match"] = _parameter("goals_against_per_match", sum(ga)/n, "goals/match", "sum(GA)/n", source_id, rows, {"standard_error": mean_se(ga)})
    params["goal_difference_per_match"] = _parameter("goal_difference_per_match", (sum(gf)-sum(ga))/n, "goals/match", "sum(GF-GA)/n", source_id, rows)
    for name, count in (("win_rate", wins), ("draw_rate", draws), ("loss_rate", losses)):
        lo, hi = wilson(count, n)
        params[name] = _parameter(name, count/n, "proportion", f"{name} with Wilson 95% CI", source_id, rows, {"ci95_low": lo, "ci95_high": hi})
    for name, count, method in (
        ("clean_sheet_rate", sum(x == 0 for x in ga), "count(GA=0)/n"),
        ("failed_to_score_rate", sum(x == 0 for x in gf), "count(GF=0)/n"),
        ("btts_rate", sum(a > 0 and b > 0 for a,b in zip(gf,ga)), "count(GF>0 and GA>0)/n"),
    ):
        params[name] = _parameter(name, count/n, "proportion", method, source_id, rows)
    for name, values, method in (
        ("weighted_goals_for", gf, f"exponential_decay({RECENCY_DECAY})"),
        ("weighted_goals_against", ga, f"exponential_decay({RECENCY_DECAY})"),
    ):
        params[name] = _parameter(name, sum(w*x for w,x in zip(weights,values))/weight_sum, "goals/match", method, source_id, rows)
    chronological = sorted(rows, key=lambda r:r["date_utc"])
    pairs = list(zip(chronological, chronological[1:]))
    prior_draws = sum(a["result"] == "D" for a,_ in pairs)
    dd = sum(a["result"] == "D" and b["result"] == "D" for a,b in pairs)
    params["draw_after_draw"] = _parameter(
        "draw_after_draw", dd/prior_draws if prior_draws else None,
        "conditional proportion", "adjacent D->D / prior D transitions",
        source_id, rows, status="VERIFIED_DERIVED" if prior_draws else "UNKNOWN",
        reason=None if prior_draws else "No preceding draw state in observed sample"
    )
    derived_names = set(params)
    return {
        "team_id": team_id, "venue_scope": venue, "status": "DERIVED",
        "sample_size": n, "parameters": params,
        "unknown_parameters": _unknown_parameter_entries(derived_names, n),
        "limitations": [
            "Five-match estimates are noisy and descriptive; they are not calibrated forecast coefficients.",
            "draw_after_draw is a sequence descriptor, not causal in-match draw persistence.",
            "No xG, player, lineup, event, tactical, coach, bench or score-state feature is inferred from final scores."
        ]
    }


def poisson_score_matrix(home_lambda: float, away_lambda: float,
                         max_goals: int | None = None,
                         tail_tolerance: float = 1e-12) -> dict[str, Any]:
    """Independent-Poisson diagnostic with adaptive tail bound by default.

    With max_goals=None, expands both score axes until total omitted probability
    outside the square is <= tail_tolerance. Thus the draw sum includes every
    diagonal scoreline up to a mathematically bounded residual, rather than
    silently discarding high-score draws. Supplying max_goals requests an
    explicitly truncated diagnostic and never authorizes release.
    """
    for name, value in (("home_lambda", home_lambda), ("away_lambda", away_lambda)):
        if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value) or value < 0:
            raise EvidencePipelineError(f"{name} must be finite and non-negative")
    if max_goals is not None and (not isinstance(max_goals, int) or isinstance(max_goals, bool) or max_goals < 1 or max_goals > 1000):
        raise EvidencePipelineError("max_goals must be None or an integer in [1,1000]")
    if not isinstance(tail_tolerance, (int,float)) or isinstance(tail_tolerance, bool) or not math.isfinite(tail_tolerance) or not 0 < tail_tolerance < 1e-3:
        raise EvidencePipelineError("tail_tolerance must be finite and in (0,1e-3)")
    lh, la = float(home_lambda), float(away_lambda)

    def pmf(lam: float, kmax: int) -> list[float]:
        vals = [math.exp(-lam)]
        for k in range(1, kmax + 1):
            vals.append(vals[-1] * lam / k)
        return vals

    if max_goals is None:
        cutoff = max(12, int(max(lh, la) + 10 * math.sqrt(max(lh, la) + 1) + 10))
        cutoff = min(cutoff, 1000)
        while True:
            hp, ap = pmf(lh, cutoff), pmf(la, cutoff)
            retained_mass = sum(hp) * sum(ap)
            omitted_tail = max(0.0, 1.0 - retained_mass)
            if omitted_tail <= tail_tolerance:
                break
            if cutoff >= 1000:
                raise EvidencePipelineError("could not meet Poisson tail tolerance within 1000 goals")
            cutoff = min(1000, cutoff * 2)
        adaptive = True
    else:
        cutoff = max_goals
        hp, ap = pmf(lh, cutoff), pmf(la, cutoff)
        retained_mass = sum(hp) * sum(ap)
        omitted_tail = max(0.0, 1.0 - retained_mass)
        adaptive = False

    p1 = px = p2 = 0.0
    scorelines = []
    draw_scorelines = []
    for h, ph in enumerate(hp):
        for a, pa in enumerate(ap):
            prob = ph * pa
            item = {"home_goals": h, "away_goals": a, "probability": prob}
            scorelines.append(item)
            if h > a:
                p1 += prob
            elif h == a:
                px += prob
                draw_scorelines.append(item)
            else:
                p2 += prob
    return {
        "status": "DIAGNOSTIC_NOT_CALIBRATED",
        "method": "independent_poisson_adaptive_score_matrix",
        "probabilities_truncated": {"1": p1, "X": px, "2": p2},
        "draw_probability_estimate": px,
        "draw_probability_interval_due_to_tail": [px, min(1.0, px + omitted_tail)],
        "truncated_mass": p1 + px + p2,
        "omitted_tail_mass": omitted_tail,
        "tail_tolerance": tail_tolerance,
        "adaptive_cutoff": adaptive,
        "max_goals_per_team": cutoff,
        "draw_scorelines": draw_scorelines,
        "scoreline_count": len(scorelines),
        "release_authorized": False
    }

def build_report(payload: Mapping[str, Any], home_team_id: str, away_team_id: str,
                 source: RawSource, minimum: int = DEFAULT_MIN_SAMPLE) -> dict[str, Any]:
    if str(home_team_id) == str(away_team_id):
        raise EvidencePipelineError("home and away team IDs must differ")
    if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum < 1:
        raise EvidencePipelineError("minimum sample must be a positive integer")
    if not isinstance(payload, Mapping):
        raise EvidencePipelineError("payload must be a mapping")
    matches = normalize_matches(payload.get("matches"), source.source_id)
    return {
        "contract": "58321", "pipeline": VERSION,
        "source": asdict(source),
        "raw_input_sha256": hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        "accepted_finished_matches": len(matches),
        "run1": {
            "home_all_venues": derive_team_features(matches,str(home_team_id),"all",source.source_id,minimum),
            "away_all_venues": derive_team_features(matches,str(away_team_id),"all",source.source_id,minimum)
        },
        "run2l": {
            "home_home_only": derive_team_features(matches,str(home_team_id),"home",source.source_id,minimum),
            "away_away_only": derive_team_features(matches,str(away_team_id),"away",source.source_id,minimum)
        },
        "uncomputed_unknown": sorted(set(FEATURE_REGISTRY) - {
            "matches_played","wins","draws","losses","points_per_match","goals_for_per_match",
            "goals_against_per_match","goal_difference_per_match","win_rate","draw_rate",
            "loss_rate","clean_sheet_rate","failed_to_score_rate","btts_rate",
            "weighted_goals_for","weighted_goals_against","draw_after_draw"
        }),
        "release_status": "BLOCKED_NOT_A_FORECAST",
        "release_reason": "This feature layer is not the sequential four-engine coordinator and has no chronological calibration artifact."
    }


def self_test() -> None:
    raw=[]
    for i in range(1,7):
        raw += [
            {"match_id":f"h{i}","date":f"2026-12-{i:02d}T12:00:00Z","home_team_id":"H","away_team_id":f"O{i}","home_goals":2,"away_goals":1 if i%2 else 2,"status":"FINISHED"},
            {"match_id":f"a{i}","date":f"2026-11-{i:02d}T12:00:00Z","home_team_id":f"P{i}","away_team_id":"A","home_goals":0,"away_goals":1,"status":"FINISHED"}
        ]
    src=RawSource("synthetic-test","synthetic","not-a-live-source",datetime.now(timezone.utc).isoformat(),"0"*64,"test")
    rep=build_report({"matches":raw},"H","A",src)
    assert rep["run1"]["home_all_venues"]["sample_size"] == 6
    assert rep["run2l"]["home_home_only"]["sample_size"] == 6
    assert rep["run2l"]["away_away_only"]["sample_size"] == 6
    assert rep["release_status"] == "BLOCKED_NOT_A_FORECAST"
    assert abs(sum(poisson_score_matrix(1.2,0.8)["probabilities_truncated"].values()) - 1) < 1e-8
    # Fail-closed validation tests
    try:
        normalize_matches([{"match_id":"x","date":"2026-01-01T00:00:00","home_team_id":"A","away_team_id":"B","home_goals":1,"away_goals":0,"status":"FINISHED"}],"s")
    except EvidencePipelineError:
        pass
    else:
        raise AssertionError("timezone-less evidence was accepted")
    print("AMD377 SELF_TEST PASS (synthetic arithmetic/schema only; not match evidence)")


def main() -> int:
    ap=argparse.ArgumentParser(description="Contract 58321 raw evidence parameter compiler")
    ap.add_argument("--input",help="Canonical JSON with a matches array")
    ap.add_argument("--openligadb-league",help="Acquire raw match data from OpenLigaDB league shortcut")
    ap.add_argument("--openligadb-season",type=int,help="OpenLigaDB season year")
    ap.add_argument("--openligadb-group-order-id",type=int,help="Optional OpenLigaDB group/order ID")
    ap.add_argument("--home-team")
    ap.add_argument("--away-team")
    ap.add_argument("--source-id",default="user-supplied-json")
    ap.add_argument("--provider",default="USER_SUPPLIED")
    ap.add_argument("--source-url",default="UNKNOWN")
    ap.add_argument("--output")
    ap.add_argument("--minimum",type=int,default=DEFAULT_MIN_SAMPLE)
    ap.add_argument("--self-test",action="store_true")
    args=ap.parse_args()
    if args.self_test:
        self_test()
        return 0
    if not args.home_team or not args.away_team:
        ap.error("--home-team and --away-team are required")
    if args.openligadb_league:
        if args.openligadb_season is None or args.input:
            ap.error("--openligadb-season is required and --input must not be combined with --openligadb-league")
        payload, src = acquire_openligadb(args.openligadb_league, args.openligadb_season, args.openligadb_group_order_id)
    else:
        if not args.input:
            ap.error("provide --input or --openligadb-league")
        payload=json.loads(Path(args.input).read_text(encoding="utf-8"))
        digest=hashlib.sha256(Path(args.input).read_bytes()).hexdigest()
        src=RawSource(args.source_id,args.provider,args.source_url,datetime.now(timezone.utc).isoformat(),digest,"canonical-json-v1")
    report=build_report(payload,args.home_team,args.away_team,src,args.minimum)
    rendered=json.dumps(report,ensure_ascii=False,indent=2)
    if args.output:
        Path(args.output).write_text(rendered+"\n",encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
