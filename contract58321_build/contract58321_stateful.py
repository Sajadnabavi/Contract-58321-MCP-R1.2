"""Contract 58321 bounded stateful tactical simulator.

This is a scenario/hazard engine, not a source-data crawler or empirically fitted
football model. All team/player/coach/matchup effects are explicit caller inputs;
no default tactical coefficients are invented.
"""
from __future__ import annotations
from dataclasses import dataclass
from math import exp, isfinite, sqrt
from typing import Dict, List, Mapping, Optional, Tuple
import random

CLASSES = ("1", "X", "2")

@dataclass(frozen=True)
class Effect:
    key: str
    log_rate_effect: float
    source_id: str
    evidence_status: str  # VERIFIED, ESTIMATED, UNKNOWN
    consumer: str         # HOME_ATTACK or AWAY_ATTACK
    uncertainty: float = 0.0

    def validate(self):
        if not self.key or not self.source_id or self.consumer not in ("HOME_ATTACK", "AWAY_ATTACK"):
            raise ValueError("effect requires key, source_id and valid consumer")
        if self.evidence_status not in ("VERIFIED", "ESTIMATED"):
            raise ValueError("UNKNOWN effects cannot be numerically consumed")
        if not isfinite(self.log_rate_effect) or not isfinite(self.uncertainty) or self.uncertainty < 0:
            raise ValueError("effect and uncertainty must be finite; uncertainty >= 0")

@dataclass(frozen=True)
class Intervention:
    minute: int
    team: str
    label: str
    home_log_rate_delta: float = 0.0
    away_log_rate_delta: float = 0.0
    evidence_status: str = "VERIFIED"
    source_id: str = ""

@dataclass(frozen=True)
class MatchConfig:
    home_lambda90: float
    away_lambda90: float
    seed: int = 58321
    simulations: int = 20000
    max_minute: int = 90
    effects: Tuple[Effect, ...] = ()
    interventions: Tuple[Intervention, ...] = ()
    # State-specific log-rate effects, separately for both teams.
    # Keys: home_leading, home_trailing, level; values (home_delta, away_delta).
    state_effects: Mapping[str, Tuple[float, float]] | None = None
    # Provenance is mandatory for each score-state effect; numeric zero is not an implicit prior.
    state_effects_source_ids: Mapping[str, Tuple[str, ...]] | None = None

    def validate(self):
        if not (isfinite(self.home_lambda90) and self.home_lambda90 > 0 and isfinite(self.away_lambda90) and self.away_lambda90 > 0):
            raise ValueError("baseline scoring rates must be finite and positive")
        if self.simulations < 1 or not 1 <= self.max_minute <= 120:
            raise ValueError("invalid simulations or match horizon")
        for e in self.effects: e.validate()
        for i in self.interventions:
            if not 1 <= i.minute <= self.max_minute or i.team not in ("HOME", "AWAY"):
                raise ValueError("invalid intervention minute/team")
            if i.evidence_status not in ("VERIFIED", "ESTIMATED") or not i.source_id:
                raise ValueError("intervention requires evidence status and source_id")
            if not all(isfinite(x) for x in (i.home_log_rate_delta, i.away_log_rate_delta)):
                raise ValueError("invalid intervention effect")
        required_states = ("home_leading", "home_trailing", "level")
        if not isinstance(self.state_effects, Mapping) or set(self.state_effects) != set(required_states):
            raise ValueError("all three score-state effects must be explicitly supplied; silent zero defaults are forbidden")
        if not isinstance(self.state_effects_source_ids, Mapping) or set(self.state_effects_source_ids) != set(required_states):
            raise ValueError("each score-state effect requires its own source_id")
        for k in required_states:
            pair = self.state_effects[k]
            if not isinstance(pair, (tuple, list)) or len(pair) != 2 or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x) for x in pair):
                raise ValueError(f"{k}: state effects must be explicit finite HOME/AWAY pairs")
            source_ids = self.state_effects_source_ids[k]
            if not isinstance(source_ids, (tuple, list)) or not source_ids or any(not isinstance(x, str) or not x.strip() for x in source_ids):
                raise ValueError(f"{k}: one or more state effect source_ids are mandatory")


def _base_effects(cfg: MatchConfig):
    h = sum(e.log_rate_effect for e in cfg.effects if e.consumer == "HOME_ATTACK")
    a = sum(e.log_rate_effect for e in cfg.effects if e.consumer == "AWAY_ATTACK")
    return h, a


def simulate_one(cfg: MatchConfig, rng: random.Random) -> dict:
    cfg.validate()
    hscore = ascore = 0
    hbase, abase = _base_effects(cfg)
    interventions = {}
    for x in cfg.interventions: interventions.setdefault(x.minute, []).append(x)
    trajectories = []
    for minute in range(1, cfg.max_minute + 1):
        for x in interventions.get(minute, []):
            hbase += x.home_log_rate_delta
            abase += x.away_log_rate_delta
        if hscore > ascore: state = "home_leading"
        elif hscore < ascore: state = "home_trailing"
        else: state = "level"
        hs, aws = cfg.state_effects[state]
        # Per-minute event hazards. Effects are transparent log-rate multipliers.
        hr = cfg.home_lambda90 / 90.0 * exp(hbase + hs)
        ar = cfg.away_lambda90 / 90.0 * exp(abase + aws)
        if rng.random() < 1.0 - exp(-hr): hscore += 1
        if rng.random() < 1.0 - exp(-ar): ascore += 1
        trajectories.append((minute, hscore, ascore, state))
    cls = "1" if hscore > ascore else "X" if hscore == ascore else "2"
    return {"home_goals": hscore, "away_goals": ascore, "class": cls,
            "trajectory": trajectories}


def run_stateful_mc(cfg: MatchConfig) -> dict:
    cfg.validate()
    rng = random.Random(cfg.seed)
    counts = {c: 0 for c in CLASSES}
    score_counts: Dict[str, int] = {}
    state_counts = {"home_lead_at_any_point": 0, "away_lead_at_any_point": 0,
                    "level_at_full_time": 0, "home_comeback_to_draw": 0,
                    "away_comeback_to_draw": 0,
                    "home_comeback_to_win": 0, "away_comeback_to_win": 0,
                    "equalizer_goal_after_home_lead": 0,
                    "equalizer_goal_after_away_lead": 0,
                    "draw_persisted_after_equalizer": 0,
                    "home_lead_retained_to_full_time": 0,
                    "away_lead_retained_to_full_time": 0,
                    "lead_lost_to_draw_or_defeat": 0}
    for _ in range(cfg.simulations):
        r = simulate_one(cfg, rng)
        counts[r["class"]] += 1
        key = f'{r["home_goals"]}-{r["away_goals"]}'
        score_counts[key] = score_counts.get(key, 0) + 1
        traj = r["trajectory"]
        had_home_lead = any(h > a for _,h,a,_ in traj)
        had_away_lead = any(a > h for _,h,a,_ in traj)
        had_home_trailing = any(h < a for _,h,a,_ in traj)
        had_away_trailing = any(a < h for _,h,a,_ in traj)
        state_counts["home_lead_at_any_point"] += int(had_home_lead)
        state_counts["away_lead_at_any_point"] += int(had_away_lead)
        state_counts["level_at_full_time"] += int(r["class"] == "X")
        if had_home_lead and r["class"] == "X": state_counts["home_comeback_to_draw"] += 1
        if had_away_lead and r["class"] == "X": state_counts["away_comeback_to_draw"] += 1
        if had_home_trailing and r["class"] == "1": state_counts["home_comeback_to_win"] += 1
        if had_away_trailing and r["class"] == "2": state_counts["away_comeback_to_win"] += 1
        previous = (0, 0)
        equalized_after_home_lead = False
        equalized_after_away_lead = False
        for _, h, a, _ in traj:
            ph, pa = previous
            if ph > pa and h == a and a > pa:
                equalized_after_home_lead = True
            if pa > ph and h == a and h > ph:
                equalized_after_away_lead = True
            previous = (h, a)
        state_counts["equalizer_goal_after_home_lead"] += int(equalized_after_home_lead)
        state_counts["equalizer_goal_after_away_lead"] += int(equalized_after_away_lead)
        state_counts["draw_persisted_after_equalizer"] += int((equalized_after_home_lead or equalized_after_away_lead) and r["class"] == "X")
        if had_home_lead and r["class"] == "1": state_counts["home_lead_retained_to_full_time"] += 1
        if had_away_lead and r["class"] == "2": state_counts["away_lead_retained_to_full_time"] += 1
        if (had_home_lead and r["class"] != "1") or (had_away_lead and r["class"] != "2"):
            state_counts["lead_lost_to_draw_or_defeat"] += 1
    probs = {c: counts[c] / cfg.simulations for c in CLASSES}
    mcse = {c: sqrt(probs[c] * (1-probs[c]) / cfg.simulations) for c in CLASSES}
    return {"seed": cfg.seed, "rng": "python.random.MT19937", "attempted": cfg.simulations,
            "accepted": cfg.simulations, "rejected": 0, "counts": counts,
            "probabilities": probs, "mcse": mcse,
            "scoreline_probabilities": {k:v/cfg.simulations for k,v in sorted(score_counts.items())},
            "state_path_rates": {k:v/cfg.simulations for k,v in state_counts.items()},
            "consumed_state_effects": {k: {"home_log_rate_effect": cfg.state_effects[k][0],
                "away_log_rate_effect": cfg.state_effects[k][1],
                "source_ids": list(cfg.state_effects_source_ids[k])} for k in ("home_leading", "home_trailing", "level")},
            "consumed_effects": [{"key":e.key,"source_id":e.source_id,"status":e.evidence_status,
                                  "consumer":e.consumer,"log_rate_effect":e.log_rate_effect,
                                  "uncertainty":e.uncertainty} for e in cfg.effects],
            "interventions": [{"minute":i.minute,"team":i.team,"label":i.label,"source_id":i.source_id,
                               "status":i.evidence_status,"home_delta":i.home_log_rate_delta,
                               "away_delta":i.away_log_rate_delta} for i in cfg.interventions],
            "scope": "STATEFUL_HAZARD_SCENARIO_ENGINE_NOT_EMPIRICALLY_CALIBRATED"}


def draw_pathway_coverage_guard(run1_class: str, run2l_unconditional: Mapping[str, float],
                               draw_challenge_threshold: float,
                               threshold_source_id: str,
                               threshold_validation_id: str) -> dict:
    """Audit final 1X2 coverage before treating Run1/Run2-L as a two-class cover.

    The threshold must be externally pre-registered/calibrated; this function
    deliberately has no default and never invents a draw bonus. Run2-L must be
    supplied as its independent *pre-Hard-Zero unconditional* three-class vector.
    """
    if run1_class not in CLASSES or set(run2l_unconditional) != set(CLASSES):
        raise ValueError("valid Run1 class and complete independent Run2-L 1/X/2 vector required")
    if not threshold_source_id or not threshold_validation_id:
        raise ValueError("threshold requires source and validation record identifiers")
    if not isfinite(draw_challenge_threshold) or not 0 <= draw_challenge_threshold <= 1:
        raise ValueError("draw challenge threshold must be explicit and in [0,1]")
    vals = {k: float(v) for k, v in run2l_unconditional.items()}
    if any(not isfinite(v) or v < 0 for v in vals.values()) or sum(vals.values()) <= 0:
        raise ValueError("invalid Run2-L unconditional vector")
    total = sum(vals.values())
    probs = {k: v / total for k, v in vals.items()}
    run2l = run2l_three_class_then_hard_zero(probs, run1_class)
    run2l_class = run2l["selected"]
    covered = {run1_class, run2l_class}
    draw_challenged = probs["X"] >= draw_challenge_threshold
    if draw_challenged:
        covered.add("X")
    return {
        "status": "DRAW_CHALLENGE_TRIGGERED" if draw_challenged else "THRESHOLD_NOT_REACHED",
        "run1_class": run1_class,
        "run2l_independent_unconditional": probs,
        "run2l_conditional_after_hard_zero": run2l["conditional_after_hard_zero"],
        "run2l_selected_class": run2l_class,
        "draw_probability_pre_hard_zero": probs["X"],
        "draw_challenge_threshold": draw_challenge_threshold,
        "threshold_source_id": threshold_source_id,
        "threshold_validation_id": threshold_validation_id,
        "final_covered_classes": [c for c in CLASSES if c in covered],
        "draw_was_excluded_by_two_pick_cover": "X" not in {run1_class, run2l_class},
        "draw_restored_by_challenge": draw_challenged and "X" not in {run1_class, run2l_class},
        "threshold_calibration_status": "CALLER_MUST_SUPPLY_PRE_REGISTERED_VALIDATED_THRESHOLD",
        "scope": "COVERAGE_GUARD_NOT_A_CALIBRATED_PREDICTION"
    }


def run2l_three_class_then_hard_zero(unconditional: Mapping[str,float], run1_class: str) -> dict:
    if run1_class not in CLASSES or set(unconditional) != set(CLASSES):
        raise ValueError("complete unconditional 1/X/2 vector and valid Run1 class required")
    vals = {k:float(v) for k,v in unconditional.items()}
    if any(not isfinite(v) or v < 0 for v in vals.values()) or sum(vals.values()) <= 0:
        raise ValueError("invalid unconditional probabilities")
    total = sum(vals.values())
    pre = {k:v/total for k,v in vals.items()}
    survivors = [k for k in CLASSES if k != run1_class]
    denom = sum(pre[k] for k in survivors)
    if denom <= 0: raise ValueError("zero surviving mass")
    conditional = {k:(pre[k]/denom if k in survivors else 0.0) for k in CLASSES}
    return {"unconditional_three_class":pre,"removed_class":run1_class,
            "surviving_mass_before_normalization":denom,"conditional_after_hard_zero":conditional,
            "selected":max(survivors,key=lambda k:(conditional[k], k == "X")),
            "selection_tie_break":"EXACT_TIE_PREFERS_DRAW_WHEN_RETAINED"}