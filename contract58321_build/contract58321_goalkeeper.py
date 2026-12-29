"""AMD337: evidence-bound goalkeeper effects consumed by score and simulation engines.

A goalkeeper's measured performance is kept separate from team defence. The module
accepts an explicitly derived opponent-goal log-rate effect only when its source,
method, uncertainty, run identity and cutoff are supplied. It never turns UNKNOWN
metrics into zero or invents a coefficient from descriptive statistics.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from math import exp, isfinite, log
from typing import Mapping, Optional
import hashlib
import json

METRICS = (
    "shots_faced", "goals_conceded", "psxg_faced", "goals_prevented",
    "save_rate", "one_v_one_save_rate", "rebound_control_rate",
    "cross_claim_rate", "high_claim_rate", "sweeper_actions",
    "errors_leading_to_shot", "errors_leading_to_goal",
    "positioning_grade", "reaction_grade", "penalties_faced", "penalties_saved",
    "penalty_save_rate", "errors_leading_to_penalty", "crosses_faced",
    "crosses_claimed", "rebound_chances_conceded", "one_v_one_faced",
    "one_v_one_goals_conceded", "sweeper_actions_per90",
    "defensive_organization_grade",
)
EFFECTS = (
    "shot_stopping_logit_effect", "penalty_save_logit_effect",
    "error_to_shot_per90", "error_to_goal_per90",
    "goalkeeper_penalties_conceded_per90", "cross_claim_access_log_effect",
    "sweeping_access_log_effect", "organization_access_log_effect",
    "rebound_concession_per_chance",
)

RUNS = ("RUN1", "RUN2L")


class GoalkeeperEvidenceError(ValueError):
    """Raised when a goalkeeper effect lacks valid evidence or numeric lineage."""


def _utc(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise GoalkeeperEvidenceError(f"{field}: timezone-aware timestamp required")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise GoalkeeperEvidenceError(f"{field}: invalid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise GoalkeeperEvidenceError(f"{field}: timezone offset required")
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class GoalkeeperProfile:
    team: str
    keeper_id: str
    opponent_goal_log_rate_effect: float
    metrics: Mapping[str, Optional[float]]
    evidence_record_ids: tuple[str, ...]
    source_id: str
    source_url: str
    acquisition_id: str
    method: str
    retrieved_at: str
    published_asof: str
    uncertainty: float
    status: str = "VERIFIED"  # VERIFIED or ESTIMATED; UNKNOWN is not numerically consumable.
    effects: Mapping[str, float] = field(default_factory=dict)
    # Opponent attacking capabilities, independently evidenced in this run.
    opponent_exploitation: Mapping[str, float] = field(default_factory=dict)

    def validate(self, kickoff_utc: str, t_minus_minutes: int = 10) -> None:
        if self.team not in ("HOME", "AWAY"):
            raise GoalkeeperEvidenceError("team must be HOME or AWAY")
        for key in ("keeper_id", "source_id", "source_url", "acquisition_id", "method"):
            if not str(getattr(self, key)).strip():
                raise GoalkeeperEvidenceError(f"missing goalkeeper provenance: {key}")
        if self.status not in ("VERIFIED", "ESTIMATED"):
            raise GoalkeeperEvidenceError("UNKNOWN goalkeeper effect cannot be numerically consumed")
        if not self.evidence_record_ids or len(set(self.evidence_record_ids)) != len(self.evidence_record_ids):
            raise GoalkeeperEvidenceError("unique goalkeeper evidence_record_ids are required")
        if not all(isinstance(x, str) and x.strip() for x in self.evidence_record_ids):
            raise GoalkeeperEvidenceError("invalid goalkeeper evidence record ID")
        cutoff = _utc(kickoff_utc, "kickoff_utc") - timedelta(minutes=t_minus_minutes)
        if _utc(self.retrieved_at, "retrieved_at") > cutoff or _utc(self.published_asof, "published_asof") > cutoff:
            raise GoalkeeperEvidenceError("goalkeeper evidence is after T-minus cutoff")
        if (isinstance(self.opponent_goal_log_rate_effect, bool)
                or not isinstance(self.opponent_goal_log_rate_effect, (int, float))
                or not isfinite(self.opponent_goal_log_rate_effect)):
            raise GoalkeeperEvidenceError("opponent goal log-rate effect must be finite numeric")
        if isinstance(self.uncertainty, bool) or not isinstance(self.uncertainty, (int, float)) or not isfinite(self.uncertainty) or self.uncertainty < 0:
            raise GoalkeeperEvidenceError("uncertainty must be finite and >= 0")
        unknown = set(self.metrics) - set(METRICS)
        if unknown:
            raise GoalkeeperEvidenceError(f"unsupported goalkeeper metrics: {sorted(unknown)}")
        attack_keys = {"shots_on_target_per90", "long_range_shots_per90",
                       "crosses_per90", "set_piece_xg_per90", "aerial_threat_index",
                       "rebound_pressure_per90", "one_v_one_access_per90",
                       "penalty_conversion_rate"}
        if set(self.opponent_exploitation) - attack_keys:
            raise GoalkeeperEvidenceError("unsupported opponent exploitation metrics")
        for key, value in self.opponent_exploitation.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                raise GoalkeeperEvidenceError(f"invalid opponent capability: {key}")
            if key == "penalty_conversion_rate" and value > 1:
                raise GoalkeeperEvidenceError("penalty_conversion_rate must be <= 1")
        unknown_effects = set(self.effects) - set(EFFECTS)
        if unknown_effects:
            raise GoalkeeperEvidenceError(f"unsupported goalkeeper effects: {sorted(unknown_effects)}")
        for key, value in self.effects.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
                raise GoalkeeperEvidenceError(f"invalid numeric goalkeeper effect: {key}")
            if key.endswith("_per90") or key == "rebound_concession_per_chance":
                if value < 0:
                    raise GoalkeeperEvidenceError(f"{key} must be >= 0")
        for key, value in self.metrics.items():
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value)):
                raise GoalkeeperEvidenceError(f"invalid numeric goalkeeper metric: {key}")


@dataclass(frozen=True)
class GoalkeeperRun:
    run_id: str
    kickoff_utc: str
    acquisition_id: str
    home: Optional[GoalkeeperProfile]
    away: Optional[GoalkeeperProfile]

    def validate(self) -> None:
        if self.run_id not in RUNS or not self.acquisition_id.strip():
            raise GoalkeeperEvidenceError("valid run_id and acquisition_id are required")
        _utc(self.kickoff_utc, "kickoff_utc")
        for expected_team, profile in (("HOME", self.home), ("AWAY", self.away)):
            if profile is not None:
                if profile.team != expected_team:
                    raise GoalkeeperEvidenceError("goalkeeper team/profile slot mismatch")
                profile.validate(self.kickoff_utc)
                if profile.acquisition_id != self.acquisition_id:
                    raise GoalkeeperEvidenceError("profile acquisition_id must match its run acquisition")
        if self.home is None and self.away is None:
            # Both UNKNOWN is a valid, explicit state; it produces no numeric adjustment.
            return

    def fingerprint(self) -> str:
        payload = {
            "run_id": self.run_id, "kickoff_utc": self.kickoff_utc,
            "acquisition_id": self.acquisition_id,
            "home": None if self.home is None else self.home.__dict__,
            "away": None if self.away is None else self.away.__dict__,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)
        return hashlib.sha256(raw.encode()).hexdigest()


def validate_independent_runs(run1: GoalkeeperRun, run2l: GoalkeeperRun) -> dict:
    run1.validate()
    run2l.validate()
    if run1.run_id != "RUN1" or run2l.run_id != "RUN2L":
        raise GoalkeeperEvidenceError("goalkeeper runs must be supplied in RUN1, RUN2L order")
    if run1.acquisition_id == run2l.acquisition_id:
        raise GoalkeeperEvidenceError("Run1 and Run2-L goalkeeper acquisitions must be independent")
    ids1 = {x for p in (run1.home, run1.away) if p for x in p.evidence_record_ids}
    ids2 = {x for p in (run2l.home, run2l.away) if p for x in p.evidence_record_ids}
    if ids1 & ids2:
        raise GoalkeeperEvidenceError("Run1 and Run2-L goalkeeper evidence records overlap")
    return {
        "status": "INDEPENDENT_GOALKEEPER_RUNS_VERIFIED",
        "run1_fingerprint": run1.fingerprint(),
        "run2l_fingerprint": run2l.fingerprint(),
        "overlapping_evidence_record_ids": [],
    }


def _effects(run: GoalkeeperRun) -> dict:
    """Map each keeper to the opposing attack's log goal-rate effect."""
    result = {"HOME_ATTACK": [], "AWAY_ATTACK": []}
    # Home keeper controls away scoring; away keeper controls home scoring.
    for keeper, consumer in ((run.home, "AWAY_ATTACK"), (run.away, "HOME_ATTACK")):
        if keeper is not None:
            result[consumer].append({
                "key": f"goalkeeper:{keeper.team}:{keeper.keeper_id}",
                "source_id": keeper.source_id,
                "evidence_record_ids": list(keeper.evidence_record_ids),
                "status": keeper.status,
                "log_rate_effect": float(keeper.opponent_goal_log_rate_effect),
                "uncertainty": float(keeper.uncertainty),
                "metrics": dict(keeper.metrics),
                "effects": dict(keeper.effects),
                "opponent_exploitation": dict(keeper.opponent_exploitation),
                "method": keeper.method,
            })
    return result


def _penalty_goal_probability(profile: GoalkeeperProfile) -> float:
    base = 0.76
    shift = float(profile.effects.get("penalty_save_logit_effect", 0.0))
    odds = base / (1.0 - base) * exp(-shift)
    return odds / (1.0 + odds)


def _adjusted_rate(base_rate: float, profile: Optional[GoalkeeperProfile]) -> float:
    if profile is None:
        return base_rate
    rate = base_rate * exp(profile.opponent_goal_log_rate_effect)
    direct_goal_rate = float(profile.effects.get("error_to_goal_per90", 0.0))
    penalty_rate = float(profile.effects.get("goalkeeper_penalties_conceded_per90", 0.0))
    return rate + direct_goal_rate + penalty_rate * _penalty_goal_probability(profile)


def apply_goalkeeper_to_goal_rates(config, run: GoalkeeperRun):
    """Apply keeper stopping plus explicit error/penalty hazards to 90-minute goal rates."""
    run.validate()
    return replace(config,
        home_lambda=_adjusted_rate(config.home_lambda, run.away),
        away_lambda=_adjusted_rate(config.away_lambda, run.home))


def apply_goalkeeper_to_event_model(model, run: GoalkeeperRun):
    """Attach independent keeper effects to the event engine's opponent conversion hazard."""
    from dataclasses import replace
    run.validate()
    rate_effects = dict(getattr(model, "goalkeeper_log_rate_effects", None) or {})
    event_effects = dict(getattr(model, "goalkeeper_event_effects", None) or {})
    matchup_effects = dict(getattr(model, "goalkeeper_matchup_effects", None) or {})
    for keeper, opposing_attack in ((run.home, "AWAY"), (run.away, "HOME")):
        if keeper is not None:
            rate_effects[opposing_attack] = keeper.opponent_goal_log_rate_effect
            event_effects[keeper.team] = dict(keeper.effects)
            attack = keeper.opponent_exploitation
            # Only calculate a domain when BOTH keeper and opponent evidence exist.
            matched = {}
            if "shot_stopping_logit_effect" in keeper.effects and (
                "shots_on_target_per90" in attack or "long_range_shots_per90" in attack):
                shot_pressure = attack.get("shots_on_target_per90", 0.0) + attack.get("long_range_shots_per90", 0.0)
                matched["shot_logit"] = keeper.effects["shot_stopping_logit_effect"] * min(2.0, shot_pressure / 5.0)
            if "cross_claim_access_log_effect" in keeper.effects and (
                "crosses_per90" in attack or "set_piece_xg_per90" in attack):
                cross_pressure = attack.get("crosses_per90", 0.0) + 10.0 * attack.get("set_piece_xg_per90", 0.0)
                matched["cross_access_log"] = keeper.effects["cross_claim_access_log_effect"] * min(2.0, cross_pressure / 10.0)
            if "organization_access_log_effect" in keeper.effects and "aerial_threat_index" in attack:
                matched["aerial_access_log"] = keeper.effects["organization_access_log_effect"] * min(2.0, attack["aerial_threat_index"])
            if "rebound_concession_per_chance" in keeper.effects and "rebound_pressure_per90" in attack:
                matched["rebound_access_log"] = keeper.effects["rebound_concession_per_chance"] * min(2.0, attack["rebound_pressure_per90"] / 2.0)
            if "sweeping_access_log_effect" in keeper.effects and "one_v_one_access_per90" in attack:
                matched["one_v_one_logit"] = keeper.effects["sweeping_access_log_effect"] * min(2.0, attack["one_v_one_access_per90"])
            if matched:
                matchup_effects[keeper.team] = matched
    return replace(model, goalkeeper_log_rate_effects=rate_effects,
                   goalkeeper_event_effects=event_effects,
                   goalkeeper_matchup_effects=matchup_effects)


def apply_goalkeeper_to_stateful(config, run: GoalkeeperRun):
    """Copy MatchConfig with keeper effects as separate evidence-backed attack effects."""
    from dataclasses import replace
    from contract58321_stateful import Effect
    run.validate()
    additions = []
    for profile, consumer, base_rate in (
        (run.away, "HOME_ATTACK", config.home_lambda),
        (run.home, "AWAY_ATTACK", config.away_lambda),
    ):
        if profile is None:
            continue
        adjusted_rate = _adjusted_rate(base_rate, profile)
        additions.append(Effect(
            key=f"goalkeeper:{profile.team}:{profile.keeper_id}",
            log_rate_effect=log(adjusted_rate / base_rate),
            source_id=profile.source_id, evidence_status=profile.status,
            consumer=consumer, uncertainty=profile.uncertainty))
    return replace(config, effects=tuple(config.effects) + tuple(additions))


def goalkeeper_audit(run1: GoalkeeperRun, run2l: GoalkeeperRun) -> dict:
    independence = validate_independent_runs(run1, run2l)
    return {
        **independence,
        "run1": {"status": "EXECUTED" if run1.home or run1.away else "UNKNOWN_NO_VERIFIED_GOALKEEPER_DATA",
                 "effects": _effects(run1), "acquisition_id": run1.acquisition_id},
        "run2l": {"status": "EXECUTED" if run2l.home or run2l.away else "UNKNOWN_NO_VERIFIED_GOALKEEPER_DATA",
                  "effects": _effects(run2l), "acquisition_id": run2l.acquisition_id},
        "numeric_consumers": ["native_score_core", "scoring_conceding_pathways",
                             "event_player_coach_bench_runtime", "stateful_tactical_mc"],
        "calibration_status": "PROVISIONAL_EFFECT_INPUT; NO COEFFICIENT FIT CLAIM",
    }
