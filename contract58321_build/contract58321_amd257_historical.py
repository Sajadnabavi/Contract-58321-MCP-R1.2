"""AMD257 historical-match intelligence and parameter engineering.

Consumes provenance-bearing match observations; never fetches or invents facts.
Metrics are descriptive estimates, not calibrated match probabilities.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from math import sqrt
from statistics import mean, pstdev
from typing import Any


class HistoricalEvidenceError(ValueError):
    """Raised when a historical observation cannot be safely admitted."""


NUMERIC_FIELDS = (
    "goals_for", "goals_against", "shots", "shots_on_target", "xg_for",
    "xg_against", "dangerous_attacks", "corners", "fouls", "yellow_cards",
    "red_cards", "big_chances_for", "big_chances_against",
)


def _utc(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception as exc:
        raise HistoricalEvidenceError("timestamps must be ISO-8601") from exc
    if dt.tzinfo is None:
        raise HistoricalEvidenceError("timestamps must include a timezone")
    return dt.astimezone(timezone.utc)


def _finite_nonnegative(value: Any, label: str, *, optional: bool = True):
    if value is None and optional:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise HistoricalEvidenceError(f"{label} must be a non-negative number or null")
    if value < 0 or value != value or value == float("inf"):
        raise HistoricalEvidenceError(f"{label} must be finite and non-negative")


@dataclass(frozen=True)
class HistoricalMatch:
    match_id: str
    kickoff_utc: str
    team_id: str
    opponent_id: str
    venue: str
    source_id: str
    source_url: str
    retrieved_at_utc: str
    published_at_utc: str
    goals_for: float
    goals_against: float
    opponent_strength: float
    minutes: float = 90.0
    shots: float | None = None
    shots_on_target: float | None = None
    xg_for: float | None = None
    xg_against: float | None = None
    dangerous_attacks: float | None = None
    corners: float | None = None
    fouls: float | None = None
    yellow_cards: float | None = None
    red_cards: float | None = None
    big_chances_for: float | None = None
    big_chances_against: float | None = None
    coach_id: str | None = None
    tactical_regime_id: str | None = None
    players: tuple[dict, ...] = ()
    events: tuple[dict, ...] = ()

    def validate(self, team_id: str, cutoff_utc: str, source_ledger: dict):
        if not self.match_id or not self.team_id or not self.opponent_id:
            raise HistoricalEvidenceError("match and team identities are required")
        if self.team_id != team_id:
            raise HistoricalEvidenceError("observation belongs to a different team")
        if self.venue not in ("HOME", "AWAY"):
            raise HistoricalEvidenceError("venue must be HOME or AWAY")
        kickoff, cutoff = _utc(self.kickoff_utc), _utc(cutoff_utc)
        retrieved, published = _utc(self.retrieved_at_utc), _utc(self.published_at_utc)
        if kickoff >= cutoff:
            raise HistoricalEvidenceError("post-cutoff or future match is ineligible")
        if retrieved > cutoff or published > cutoff:
            raise HistoricalEvidenceError("post-cutoff source evidence is ineligible")
        source = source_ledger.get(self.source_id)
        if not source or source.get("url") != self.source_url:
            raise HistoricalEvidenceError("source URL is not bound to the source ledger")
        if not self.source_url.startswith("https://"):
            raise HistoricalEvidenceError("source URL must use HTTPS")
        _finite_nonnegative(self.minutes, "minutes", optional=False)
        if self.minutes <= 0 or self.minutes > 130:
            raise HistoricalEvidenceError("minutes must be within (0, 130]")
        _finite_nonnegative(self.opponent_strength, "opponent_strength", optional=False)
        if self.opponent_strength > 1:
            raise HistoricalEvidenceError("opponent_strength must be in [0, 1]")
        for name in NUMERIC_FIELDS:
            _finite_nonnegative(getattr(self, name), name)
        if self.shots is not None and self.shots_on_target is not None and self.shots_on_target > self.shots:
            raise HistoricalEvidenceError("shots_on_target cannot exceed shots")
        for player in self.players:
            if not isinstance(player, dict) or not player.get("player_id"):
                raise HistoricalEvidenceError("player rows require player_id")
            _finite_nonnegative(player.get("minutes"), "player.minutes")
        for event in self.events:
            if not isinstance(event, dict) or not event.get("type"):
                raise HistoricalEvidenceError("event rows require a type")
            if "minute" in event:
                _finite_nonnegative(event["minute"], "event.minute")
                if event["minute"] > 130:
                    raise HistoricalEvidenceError("event minute exceeds 130")


def _feature(values: list[float], eligible: int, total: int) -> dict:
    if not values:
        return {"value": None, "status": "UNKNOWN", "n": 0, "coverage": 0.0, "standard_error": None}
    avg = mean(values)
    se = (pstdev(values) / sqrt(len(values))) if len(values) > 1 else None
    return {"value": round(avg, 6), "status": "ESTIMATED" if len(values) < 10 else "EVIDENCE_DERIVED",
            "n": len(values), "eligible_n": eligible, "coverage": round(len(values) / max(total, 1), 4),
            "standard_error": round(se, 6) if se is not None else None}


def _per90(match: HistoricalMatch, field: str):
    value = getattr(match, field)
    return None if value is None else value * 90.0 / match.minutes


def _state_metrics(matches: list[HistoricalMatch]) -> dict:
    counts = defaultdict(int)
    for m in matches:
        events = sorted(m.events, key=lambda x: x.get("minute", 0))
        score = 0
        fell_behind = False
        equalized = False
        took_lead_after_trailing = False
        for e in events:
            typ = e["type"].upper()
            if typ == "GOAL_FOR":
                score += 1
                if fell_behind and not equalized:
                    equalized = True
                    counts["comeback_to_draw_access"] += 1
                elif fell_behind and equalized:
                    took_lead_after_trailing = True
                    counts["comeback_to_win_access"] += 1
            elif typ == "GOAL_AGAINST":
                score -= 1
                if score < 0:
                    fell_behind = True
                    counts["fell_behind"] += 1
                if score == 0 and fell_behind:
                    counts["conceded_equalizer"] += 1
            elif typ == "LEAD_LOST":
                counts["lead_lost"] += 1
            elif typ == "LEAD_RETAINED":
                counts["lead_retained"] += 1
        if fell_behind and equalized and m.goals_for == m.goals_against:
            counts["comeback_to_draw_converted"] += 1
        if fell_behind and took_lead_after_trailing and m.goals_for > m.goals_against:
            counts["comeback_to_win_converted"] += 1
    return {k: {"count": v, "rate_per_match": round(v / len(matches), 6) if matches else None}
            for k, v in sorted(counts.items())}


def analyze_historical_matches(*, team_id: str, venue: str, cutoff_utc: str,
                                matches: list[dict], source_ledger: list[dict],
                                minimum_matches: int = 5) -> dict:
    """Validate and transform a team/venue history into auditable features."""
    if venue not in ("HOME", "AWAY"):
        raise HistoricalEvidenceError("venue must be HOME or AWAY")
    if minimum_matches < 1:
        raise HistoricalEvidenceError("minimum_matches must be positive")
    ledger = {s.get("source_id"): s for s in source_ledger if s.get("source_id")}
    admitted = []
    seen = set()
    for raw in matches:
        if not isinstance(raw, dict):
            raise HistoricalEvidenceError("each match must be an object")
        item = dict(raw)
        item["players"] = tuple(item.get("players", ()))
        item["events"] = tuple(item.get("events", ()))
        m = HistoricalMatch(**item)
        m.validate(team_id, cutoff_utc, ledger)
        if m.venue == venue:
            if m.match_id in seen:
                raise HistoricalEvidenceError("duplicate match_id")
            seen.add(m.match_id)
            admitted.append(m)
    admitted.sort(key=lambda x: _utc(x.kickoff_utc), reverse=True)
    total = len(admitted)
    features = {}
    for field in ("goals_for", "goals_against", "shots", "shots_on_target", "xg_for",
                  "xg_against", "dangerous_attacks", "corners", "fouls", "yellow_cards",
                  "red_cards", "big_chances_for", "big_chances_against"):
        values = [_per90(m, field) for m in admitted if getattr(m, field) is not None]
        features[field + "_per90"] = _feature(values, total, total)
    # Opponent-quality adjustment is transparent and bounded; no opaque fitted coefficient.
    adjusted = []
    for m in admitted:
        factor = 1.0 + (0.5 - m.opponent_strength) * 0.5
        adjusted.append(m.goals_for * factor * 90.0 / m.minutes)
    features["opponent_adjusted_goals_for_per90"] = _feature(adjusted, total, total)
    # Player-level exposure and production remain separate from team-level aggregates.
    player_rows = defaultdict(lambda: {"minutes": 0.0, "appearances": 0, "goals": 0.0, "assists": 0.0})
    for m in admitted:
        for p in m.players:
            row = player_rows[p["player_id"]]
            row["minutes"] += float(p.get("minutes") or 0)
            row["appearances"] += 1
            row["goals"] += float(p.get("goals") or 0)
            row["assists"] += float(p.get("assists") or 0)
    regimes = defaultdict(int)
    coaches = defaultdict(int)
    for m in admitted:
        if m.tactical_regime_id: regimes[m.tactical_regime_id] += 1
        if m.coach_id: coaches[m.coach_id] += 1
    return {
        "module": "AMD257",
        "status": "EXECUTED" if total >= minimum_matches else "PARTIAL",
        "team_id": team_id, "venue": venue, "cutoff_utc": _utc(cutoff_utc).isoformat(),
        "matches_used": total, "minimum_matches": minimum_matches,
        "match_ids": [m.match_id for m in admitted],
        "features": features,
        "match_state": _state_metrics(admitted),
        "players": {k: v for k, v in sorted(player_rows.items())},
        "coach_regimes": {"coaches": dict(coaches), "tactical_regimes": dict(regimes)},
        "limitations": [
            "Descriptive historical features only; not calibrated 1X2 probabilities.",
            "Missing provider fields remain UNKNOWN and are excluded from feature denominators.",
            "Opponent adjustment is a transparent heuristic, not a fitted strength model.",
            "Player and event metrics reflect only explicitly supplied source observations."
        ],
        "lineage": {"source_ids": sorted({m.source_id for m in admitted}),
                    "retrieval_times_utc": sorted({m.retrieved_at_utc for m in admitted}),
                    "publication_times_utc": sorted({m.published_at_utc for m in admitted})}
    }
