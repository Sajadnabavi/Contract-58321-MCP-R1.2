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
    stats: dict[str, dict[str, float]] = {}
    for m in matches:
        if not m.get("finished") or not m.get("full_time_score") or not m.get("kickoff"):
            continue
        try:
            when = _utc(m["kickoff"])
            if when >= cutoff:
                continue
            h = m["home_team"]; a = m["away_team"]; s = m["full_time_score"]
            hid, aid = str(h["id"]), str(a["id"])
            hg, ag = int(s["home"]), int(s["away"])
            if min(hg, ag) < 0:
                continue
        except (KeyError, TypeError, ValueError):
            continue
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
        # Mid-rank empirical percentile, deterministic under ties.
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
        "method": "Empirical mid-rank percentile of points per match from completed league matches strictly before each cutoff; no future table leakage.",
        "source_match_ids": sorted(str(m.get("match_id")) for m in matches
                                   if m.get("finished") and m.get("full_time_score") and m.get("kickoff")
                                   and _utc(m["kickoff"]) < cutoff),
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
