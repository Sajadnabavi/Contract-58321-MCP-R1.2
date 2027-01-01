"""AMD384: strict cross-provider goal-sequence comparison.

This module compares already-acquired provider envelopes. It does not fetch
sources, infer team identity, or promote a goals-only feed to a full timeline.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
import unicodedata
from typing import Any, Mapping


class GoalCrosscheckError(ValueError):
    pass


def _utc(value: Any) -> datetime:
    if not isinstance(value, str):
        raise GoalCrosscheckError("retrieved/kickoff timestamps must be ISO-8601 strings")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise GoalCrosscheckError("invalid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise GoalCrosscheckError("timezone-aware timestamps are mandatory")
    return parsed


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GoalCrosscheckError("canonical team names are mandatory for cross-provider identity")
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _validate_envelope(envelope: Mapping[str, Any]) -> tuple[str, str, str]:
    required = ("provider", "origin_id", "source_id", "payload_sha256", "retrieved_at_utc", "fixture", "events")
    missing = [key for key in required if envelope.get(key) in (None, "")]
    if missing:
        raise GoalCrosscheckError("missing provenance fields: " + ",".join(missing))
    provider, origin, source = (str(envelope[k]).strip() for k in ("provider", "origin_id", "source_id"))
    if not provider or not origin or not source:
        raise GoalCrosscheckError("provider, origin_id and source_id must be non-empty")
    digest = str(envelope["payload_sha256"]).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise GoalCrosscheckError("payload_sha256 must be a 64-character SHA-256 digest")
    _utc(envelope["retrieved_at_utc"])
    if not isinstance(envelope["fixture"], Mapping) or not isinstance(envelope["events"], list):
        raise GoalCrosscheckError("fixture must be an object and events must be a list")
    return provider, origin, source


def _fixture_key(fixture: Mapping[str, Any]) -> tuple[Any, ...]:
    kickoff = _utc(fixture.get("kickoff_utc")).isoformat()
    home, away = _name(fixture.get("home_name")), _name(fixture.get("away_name"))
    score = fixture.get("final_score")
    if not isinstance(score, Mapping):
        raise GoalCrosscheckError("verified final_score object is required")
    h, a = score.get("home"), score.get("away")
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (h, a)):
        raise GoalCrosscheckError("final score must contain non-negative integers")
    return kickoff, home, away, h, a


def _goal_sequence(events: list[Any]) -> list[tuple[int, str, int, int]]:
    normalized = []
    for event in events:
        if not isinstance(event, Mapping):
            raise GoalCrosscheckError("each event must be an object")
        if str(event.get("type", "")).casefold() != "goal":
            continue
        minute = event.get("minute")
        side = str(event.get("team_side", "")).casefold()
        h, a = event.get("score_home"), event.get("score_away")
        if isinstance(minute, bool) or not isinstance(minute, int) or not 0 <= minute <= 130:
            raise GoalCrosscheckError("goal minute must be an integer from 0 to 130")
        if side not in {"home", "away"}:
            raise GoalCrosscheckError("goal event must identify team_side as home or away")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (h, a)):
            raise GoalCrosscheckError("goal event must carry integer score transition")
        normalized.append((minute, side, h, a))
    if normalized != sorted(normalized, key=lambda x: x[0]):
        raise GoalCrosscheckError("goal events must be chronological")
    previous = (0, 0)
    for _, side, h, a in normalized:
        dh, da = h - previous[0], a - previous[1]
        if dh < 0 or da < 0 or dh + da != 1:
            raise GoalCrosscheckError("goal sequence must increment exactly one side per goal")
        if (side == "home" and (dh, da) != (1, 0)) or (side == "away" and (dh, da) != (0, 1)):
            raise GoalCrosscheckError("goal scorer side disagrees with score transition")
        previous = (h, a)
    return normalized


def crosscheck_goal_sequences(primary: Mapping[str, Any], secondary: Mapping[str, Any],
                              *, minute_tolerance: int = 2) -> dict[str, Any]:
    """Cross-check two independent, identity-aligned goal feeds without full-timeline promotion."""
    if not isinstance(primary, Mapping) or not isinstance(secondary, Mapping):
        raise GoalCrosscheckError("both provider envelopes must be mappings")
    p_provider, p_origin, p_source = _validate_envelope(primary)
    s_provider, s_origin, s_source = _validate_envelope(secondary)
    if p_provider.casefold() == s_provider.casefold() or p_origin.casefold() == s_origin.casefold():
        raise GoalCrosscheckError("cross-check requires distinct providers and independent origins")
    if p_source == s_source:
        raise GoalCrosscheckError("source IDs must be distinct")
    if isinstance(minute_tolerance, bool) or not isinstance(minute_tolerance, int) or not 0 <= minute_tolerance <= 5:
        raise GoalCrosscheckError("minute_tolerance must be an integer from 0 to 5")
    if _fixture_key(primary["fixture"]) != _fixture_key(secondary["fixture"]):
        return {
            "status": "FIXTURE_IDENTITY_CONFLICT", "release_to_engine": False,
            "source_ids": [p_source, s_source], "comparison": None,
            "events_complete": False,
        }
    p_events = _goal_sequence(primary["events"])
    s_events = _goal_sequence(secondary["events"])
    final = primary["fixture"]["final_score"]
    expected = (final["home"], final["away"])
    p_final = (p_events[-1][2], p_events[-1][3]) if p_events else (0, 0)
    s_final = (s_events[-1][2], s_events[-1][3]) if s_events else (0, 0)
    if p_final != expected or s_final != expected or len(p_events) != len(s_events):
        return {
            "status": "CONFLICT_UNRESOLVED", "release_to_engine": False,
            "source_ids": [p_source, s_source],
            "comparison": {"primary_goal_count": len(p_events), "secondary_goal_count": len(s_events),
                           "verified_final_score": expected, "primary_final_score": p_final,
                           "secondary_final_score": s_final},
            "events_complete": False,
        }
    deltas = []
    for left, right in zip(p_events, s_events):
        if left[1:] != right[1:]:
            return {
                "status": "CONFLICT_UNRESOLVED", "release_to_engine": False,
                "source_ids": [p_source, s_source],
                "comparison": {"primary_event": left, "secondary_event": right},
                "events_complete": False,
            }
        deltas.append(abs(left[0] - right[0]))
    if any(delta > minute_tolerance for delta in deltas):
        return {
            "status": "CONFLICT_UNRESOLVED", "release_to_engine": False,
            "source_ids": [p_source, s_source],
            "comparison": {"minute_deltas": deltas, "minute_tolerance": minute_tolerance},
            "events_complete": False,
        }
    return {
        "status": "REAL_VALID_CROSSCHECKED", "release_to_engine": True,
        "source_ids": [p_source, s_source],
        "provider_origins": [{"provider": p_provider, "origin_id": p_origin},
                             {"provider": s_provider, "origin_id": s_origin}],
        "goal_sequence_sha256": _digest(p_events),
        "comparison": {"goal_count": len(p_events), "minute_deltas": deltas,
                       "minute_tolerance": minute_tolerance, "final_score": expected},
        "events_complete": False,
        "scope": "GOAL_SEQUENCE_ONLY; cards, substitutions, shots and all other event classes remain UNKNOWN",
    }
