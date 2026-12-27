"""AMD272 opponent-strength ratings reconstructed strictly as-of each prior kickoff.

Ratings are empirical league percentiles of pre-match points-per-game. They are
descriptive evidence, not calibrated goal-rate coefficients. Teams with fewer
than five prior completed league matches remain UNKNOWN.
"""
from __future__ import annotations
from datetime import datetime, timezone
from statistics import mean
from typing import Any, Mapping, Sequence


def _utc(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timezone-aware match timestamp required")
    return dt.astimezone(timezone.utc)


def asof_team_table(matches: Sequence[Mapping[str, Any]], cutoff_utc: str,
                    minimum_matches: int = 5) -> dict[str, Any]:
    cutoff = _utc(cutoff_utc)
    # Deduplicate before accumulating team statistics. Conflicting copies of
    # the same fixture are excluded as a group rather than double-counted or
    # arbitrarily selecting one score.
    grouped: dict[str, tuple[dict[str, Any], tuple[int, int]]] = {}
    conflicts: set[str] = set()
    for m in matches:
        if not m.get("finished") or not m.get("full_time_score") or not m.get("kickoff"):
            continue
        try:
            when = _utc(m["kickoff"])
            if when >= cutoff:
                continue
            h = m["home_team"]; a = m["away_team"]; score = m["full_time_score"]
            hid, aid = str(h["id"]), str(a["id"])
            raw_h, raw_a = score["home"], score["away"]
            if isinstance(raw_h, bool) or isinstance(raw_a, bool):
                continue
            hg, ag = int(raw_h), int(raw_a)
            if (str(raw_h).strip() not in {str(hg), f"{hg}.0"} or
                str(raw_a).strip() not in {str(ag), f"{ag}.0"} or min(hg, ag) < 0):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        key = str(m.get("match_id") or (
            f"{m.get('competition_id')}|{when.isoformat()}|{hid}|{aid}"
        ))
        previous = grouped.get(key)
        if previous is not None:
            if previous[1] != (hg, ag) or str(previous[0].get("home_team", {}).get("id")) != hid or str(previous[0].get("away_team", {}).get("id")) != aid:
                conflicts.add(key)
            continue
        grouped[key] = (dict(m), (hg, ag))

    stats: dict[str, dict[str, float]] = {}
    observed_match_ids: set[str] = set()
    for key, (m, score) in grouped.items():
        if key in conflicts:
            continue
        hid, aid = str(m["home_team"]["id"]), str(m["away_team"]["id"])
        hg, ag = score
        if m.get("match_id") is not None:
            observed_match_ids.add(str(m["match_id"]))
        for tid in (hid, aid):
            stats.setdefault(tid, {"played": 0, "points": 0, "gf": 0, "ga": 0})
        stats[hid]["played"] += 1; stats[aid]["played"] += 1
        stats[hid]["gf"] += hg; stats[hid]["ga"] += ag
        stats[aid]["gf"] += ag; stats[aid]["ga"] += hg
        if hg > ag: stats[hid]["points"] += 3
        elif hg < ag: stats[aid]["points"] += 3
        else: stats[hid]["points"] += 1; stats[aid]["points"] += 1
    eligible = {tid: v for tid, v in stats.items() if v["played"] >= minimum_matches}
    ppg = {tid: v["points"] / v["played"] for tid, v in eligible.items()}
    ordered = sorted(ppg.items(), key=lambda x: (x[1], x[0]))
    ratings = {}
    n = len(ordered)
    for i, (tid, value) in enumerate(ordered):
        ties = [j for j, (_, v) in enumerate(ordered) if v == value]
        rank = (ties[0] + ties[-1]) / 2
        ratings[tid] = {
            "rating": (rank / (n - 1)) if n > 1 else 0.5,
            "points_per_match": value,
            "played": int(eligible[tid]["played"]),
            "goal_difference_per_match": (eligible[tid]["gf"] - eligible[tid]["ga"]) / eligible[tid]["played"],
        }
    return {
        "status": "VERIFIED_DERIVED" if ratings else "UNKNOWN_INSUFFICIENT_PRIOR_LEAGUE_DATA",
        "cutoff_utc": cutoff.isoformat(),
        "minimum_prior_matches": minimum_matches,
        "eligible_team_count": len(ratings),
        "ratings": ratings,
        "source_match_ids": sorted(observed_match_ids),
        "conflicting_duplicate_match_ids_excluded": sorted(conflicts),
        "method": "Empirical mid-rank percentile of completed, deduplicated league matches strictly before each cutoff; conflicting duplicate IDs and invalid scores are excluded; no future table leakage.",
    }


def attach_opponent_strength(snapshot: Mapping[str, Any],
                              rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    enriched = []
    matches = snapshot.get("matches", [])
    for row in rows:
        item = dict(row)
        oid = item.get("opponent_id")
        if oid is None or not item.get("date"):
            item["opponent_strength"] = None
            item["opponent_strength_status"] = "UNKNOWN_OPPONENT_ID_OR_DATE"
            enriched.append(item)
            continue
        table = asof_team_table(matches, item["date"])
        rating = table["ratings"].get(str(oid))
        if rating is None:
            item["opponent_strength"] = None
            item["opponent_strength_status"] = "UNKNOWN_INSUFFICIENT_OPPONENT_HISTORY"
        else:
            item["opponent_strength"] = rating["rating"]
            item["opponent_strength_status"] = "VERIFIED_DERIVED_ASOF_LEAGUE_PERCENTILE"
            item["opponent_strength_points_per_match"] = rating["points_per_match"]
            item["opponent_strength_prior_matches"] = rating["played"]
            item["opponent_strength_source_match_ids"] = table["source_match_ids"]
        enriched.append(item)
    return enriched


def strength_sample_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    known = [float(r["opponent_strength"]) for r in rows if r.get("opponent_strength") is not None]
    return {
        "status": "VERIFIED_DERIVED" if len(known) >= 5 else "PARTIAL_UNKNOWN",
        "sample_size": len(rows),
        "known_opponent_ratings": len(known),
        "unknown_opponent_ratings": len(rows) - len(known),
        "mean_opponent_strength": mean(known) if known else None,
        "ratings": [r.get("opponent_strength") for r in rows],
        "forecast_effect": "NOT_APPLIED_NO_CHRONOLOGICALLY_VALIDATED_COEFFICIENTS",
    }

def team_form_strength_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if not n:
        return {"status":"UNKNOWN_NO_MATCH_SAMPLE","sample_size":0}
    points = [3 if int(r["goals_for"]) > int(r["goals_against"]) else
              1 if int(r["goals_for"]) == int(r["goals_against"]) else 0 for r in rows]
    gd = [int(r["goals_for"]) - int(r["goals_against"]) for r in rows]
    gf = [int(r["goals_for"]) for r in rows]
    ga = [int(r["goals_against"]) for r in rows]
    return {
        "status":"VERIFIED_DERIVED_RESULTS_ONLY",
        "sample_size":n,
        "match_ids":[str(r.get("match_id")) for r in rows],
        "points_per_match":sum(points)/n,
        "goal_difference_per_match":sum(gd)/n,
        "goals_for_per_match":sum(gf)/n,
        "goals_against_per_match":sum(ga)/n,
        "draw_rate":sum(int(r["goals_for"]) == int(r["goals_against"]) for r in rows)/n,
        "opponent_adjusted_form":"UNKNOWN_UNTIL_ALL_OPPONENT_RATINGS_AND_VALIDATED_COEFFICIENTS_EXIST",
        "forecast_effect":"NOT_APPLIED",
    }


def asof_league_context(matches: Sequence[Mapping[str, Any]], cutoff_utc: str,
                        minimum_matches: int = 20) -> dict[str, Any]:
    cutoff = _utc(cutoff_utc)
    eligible = []
    for m in matches:
        if not m.get("finished") or not m.get("full_time_score") or not m.get("kickoff"):
            continue
        try:
            if _utc(m["kickoff"]) >= cutoff:
                continue
            h, a = int(m["full_time_score"]["home"]), int(m["full_time_score"]["away"])
        except (KeyError, TypeError, ValueError):
            continue
        if min(h, a) < 0:
            continue
        eligible.append((str(m.get("match_id")), h, a))
    if len(eligible) < minimum_matches:
        return {"status":"UNKNOWN_INSUFFICIENT_PRIOR_LEAGUE_MATCHES",
                "observed_matches":len(eligible),"required_matches":minimum_matches,
                "home_advantage_ratio":None,"home_win_rate":None,"away_win_rate":None}
    n=len(eligible)
    home_goals=sum(x[1] for x in eligible)
    away_goals=sum(x[2] for x in eligible)
    home_w=sum(x[1]>x[2] for x in eligible)
    draws=sum(x[1]==x[2] for x in eligible)
    away_w=sum(x[1]<x[2] for x in eligible)
    return {
        "status":"VERIFIED_DERIVED",
        "sample_size":n,
        "source_match_ids":[x[0] for x in eligible],
        "home_goals_per_match":home_goals/n,
        "away_goals_per_match":away_goals/n,
        "home_advantage_ratio":(home_goals/away_goals) if away_goals else None,
        "home_win_rate":home_w/n,
        "draw_rate":draws/n,
        "away_win_rate":away_w/n,
        "method":"Empirical league home/away scoring and result rates from completed matches strictly before fixture kickoff.",
        "forecast_effect":"NOT_APPLIED_NO_CHRONOLOGICALLY_VALIDATED_HOME_ADVANTAGE_COEFFICIENT",
    }
