"""Contract 58321 AMD250: evidence-gated scoring/conceding pathway engine.

This is a bounded numerical adapter around contract58321_native.py. It consumes
explicit, pre-match, source-backed log-goal-rate effects; it does not crawl sources,
fit coefficients, or invent missing effects. Missing stages stay UNKNOWN and block
full-pathway qualification.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Dict, Iterable, Mapping, Sequence
from math import isfinite, sqrt, exp
from datetime import datetime, timedelta, timezone
import hashlib, json
from contract58321_selection_policy import select_survivor

from contract58321_native import RunConfig, score_distribution, select_run1, run2_hard_zero, validate_distribution

CLASSES = ("1", "X", "2")
SCORING_STAGES = ("ACCESS", "CHANCE_QUALITY", "CONVERSION")
CONCEDING_STAGES = ("ACCESS_ALLOWED", "CHANCE_QUALITY_ALLOWED", "CONVERSION_ALLOWED", "PREVENTION")

@dataclass(frozen=True)
class PathwaySignal:
    team: str                       # HOME or AWAY: team whose pathway is described
    pathway: str                    # SCORING or CONCEDING
    stage: str                      # stage from the corresponding tuple above
    mechanism: str                  # e.g. transition, cross, set_piece, central_combination
    log_rate_effect: float          # signed effect on OPPONENT/OWN scoring log-rate per mapping below
    source_id: str
    source_url: str
    retrieved_at: str
    published_asof: str
    cutoff_eligible: bool           # must be true for pre-match forecast consumption
    evidence_status: str            # VERIFIED or ESTIMATED
    method: str                     # explicit transformation/estimation method
    uncertainty: float              # SD/range proxy in log-rate units; not silently discarded
    dependency_group: str           # common source/shot/event family to prevent double counting
    effect_model_id: str = ""       # registered mapping from observed metric to log-goal-rate effect
    effect_validation_id: str = ""  # chronological holdout validation for that mapping
    validation_training_end_utc: str = ""
    validation_holdout_start_utc: str = ""
    validation_holdout_n: int = 0
    validation_baseline_brier: float = float("nan")
    validation_model_brier: float = float("nan")
    validation_baseline_logloss: float = float("nan")
    validation_model_logloss: float = float("nan")

    def validate(self, kickoff_utc: str | None = None, t_minus_minutes: int = 10):
        if self.team not in ("HOME", "AWAY"):
            raise ValueError("team must be HOME or AWAY")
        if self.pathway not in ("SCORING", "CONCEDING"):
            raise ValueError("pathway must be SCORING or CONCEDING")
        allowed = SCORING_STAGES if self.pathway == "SCORING" else CONCEDING_STAGES
        if self.stage not in allowed:
            raise ValueError(f"invalid {self.pathway} stage: {self.stage}")
        for name in ("mechanism", "source_id", "source_url", "retrieved_at", "published_asof", "method", "dependency_group"):
            if not str(getattr(self, name)).strip():
                raise ValueError(f"{name} is required")
        if not self.cutoff_eligible:
            raise ValueError("post-cutoff/ineligible evidence cannot be consumed")
        # A caller-supplied boolean is not proof of T-10 eligibility. Verify both
        # retrieval and publication timestamps against the fixture's actual cutoff.
        def parse_utc(value):
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                raise ValueError("evidence timestamps must include timezone")
            return dt.astimezone(timezone.utc)
        retrieved, published = parse_utc(self.retrieved_at), parse_utc(self.published_asof)
        if kickoff_utc is not None:
            kickoff = parse_utc(kickoff_utc)
            cutoff = kickoff - timedelta(minutes=t_minus_minutes)
            if retrieved > cutoff or published > cutoff:
                raise ValueError("pathway evidence is later than T-10 cutoff")
        if self.evidence_status not in ("VERIFIED", "ESTIMATED"):
            raise ValueError("UNKNOWN evidence cannot be numerically consumed")
        if not isfinite(self.log_rate_effect) or not isfinite(self.uncertainty) or self.uncertainty < 0:
            raise ValueError("effect and uncertainty must be finite; uncertainty >= 0")
        if abs(self.log_rate_effect) > 0:
            if not self.effect_model_id.strip() or not self.effect_validation_id.strip():
                raise ValueError("non-zero tactical effect requires registered coefficient model and chronological validation IDs")
            if not self.validation_training_end_utc or not self.validation_holdout_start_utc or self.validation_holdout_n < 1:
                raise ValueError("coefficient validation requires chronological holdout dates and non-empty holdout")
            training_end = parse_utc(self.validation_training_end_utc)
            holdout_start = parse_utc(self.validation_holdout_start_utc)
            if holdout_start <= training_end:
                raise ValueError("coefficient validation holdout must begin after training period")
            metrics = (self.validation_baseline_brier, self.validation_model_brier,
                       self.validation_baseline_logloss, self.validation_model_logloss)
            if not all(isfinite(x) and x >= 0 for x in metrics):
                raise ValueError("coefficient validation metrics must be finite and nonnegative")
            if not (self.validation_model_brier < self.validation_baseline_brier and
                    self.validation_model_logloss < self.validation_baseline_logloss):
                raise ValueError("coefficient effects blocked: holdout has not beaten both baseline Brier and Log Loss")

    @property
    def target_scoring_team(self) -> str:
        # A team's own scoring pathway affects its scoring rate. A team's conceding
        # pathway affects the opponent's scoring rate. Positive = more goals for target.
        if self.pathway == "SCORING":
            return self.team
        return "AWAY" if self.team == "HOME" else "HOME"


def _audit_pathways(signals: Sequence[PathwaySignal]) -> dict:
    expected = {
        "HOME_SCORING": set(SCORING_STAGES), "AWAY_SCORING": set(SCORING_STAGES),
        "HOME_CONCEDING": set(CONCEDING_STAGES), "AWAY_CONCEDING": set(CONCEDING_STAGES),
    }
    seen = {k:set() for k in expected}
    for s in signals:
        key = f"{s.team}_{s.pathway}"
        seen[key].add(s.stage)
    ledger = {}
    for key, stages in expected.items():
        missing = sorted(stages - seen[key])
        ledger[key] = {"present_stages": sorted(seen[key]), "missing_stages": missing,
                       "status": "EXECUTED" if not missing else "PARTIAL / UNKNOWN_STAGES"}
    return {"pathway_coverage": ledger,
            "all_four_team_pathways_complete": all(not x["missing_stages"] for x in ledger.values()),
            "missing_stages_are_not_imputed": True}


def apply_pathway_signals(home_lambda: float, away_lambda: float,
                          signals: Sequence[PathwaySignal], kickoff_utc: str | None = None) -> dict:
    if not (isfinite(home_lambda) and home_lambda > 0 and isfinite(away_lambda) and away_lambda > 0):
        raise ValueError("base lambdas must be finite and positive")
    groups = set()
    for s in signals:
        s.validate(kickoff_utc)
        # Dependency is global across stages for a target scoring team. A single
        # shot/event feed cannot be re-labelled as ACCESS + QUALITY + CONVERSION.
        key = (s.target_scoring_team, s.dependency_group)
        if key in groups:
            raise ValueError(f"duplicate/dependent evidence would be double-counted: {key}")
        groups.add(key)
    contributions = {"HOME": [], "AWAY": []}
    for s in signals:
        contributions[s.target_scoring_team].append(s)
    h_delta = sum(s.log_rate_effect for s in contributions["HOME"])
    a_delta = sum(s.log_rate_effect for s in contributions["AWAY"])
    # Without a validated covariance model, use a conservative sum of standard
    # uncertainties rather than pretending all signals are independent.
    h_unc = sum(s.uncertainty for s in contributions["HOME"])
    a_unc = sum(s.uncertainty for s in contributions["AWAY"])
    adjusted_h, adjusted_a = home_lambda * exp(h_delta), away_lambda * exp(a_delta)
    if not (isfinite(adjusted_h) and adjusted_h > 0 and isfinite(adjusted_a) and adjusted_a > 0):
        raise ValueError("pathway-adjusted lambdas invalid")
    return {
        "base_lambda": {"HOME": home_lambda, "AWAY": away_lambda},
        "log_rate_delta": {"HOME": h_delta, "AWAY": a_delta},
        "adjusted_lambda": {"HOME": adjusted_h, "AWAY": adjusted_a},
        "target_contributions": {team: [asdict(s) | {"target_scoring_team": s.target_scoring_team} for s in rows]
                                 for team, rows in contributions.items()},
        "coverage": _audit_pathways(signals),
        "unknown_effects_not_imputed": True,
        "uncertainty_components": {team: [s.uncertainty for s in rows] for team, rows in contributions.items()},
        "conservative_log_rate_uncertainty": {"HOME": h_unc, "AWAY": a_unc},
        "adjusted_lambda_uncertainty_interval": {
            "HOME": [home_lambda * exp(h_delta-h_unc), home_lambda * exp(h_delta+h_unc)],
            "AWAY": [away_lambda * exp(a_delta-a_unc), away_lambda * exp(a_delta+a_unc)]},
        "uncertainty_propagation": "CONSERVATIVE_ABSOLUTE_SUM; NOT A CALIBRATED PREDICTION INTERVAL",
        "numeric_consumer": "HOME/AWAY EXPECTED-GOAL RATE -> EXACT-SCORE GSD -> 1X2 AGGREGATION",
    }


def _class_pathway_review(signals: Sequence[PathwaySignal], vector: Mapping[str, float]) -> dict:
    """Expose the causal scoring/conceding matchup for each terminal 1/X/2 class.

    This is a pathway matchup ledger, not a calibrated event-time transition model.
    Lead retention, equalizer timing and substitutions remain explicitly unmodelled.
    """
    def rows(team, pathway):
        return [asdict(x) | {"target_scoring_team": x.target_scoring_team}
                for x in signals if x.team == team and x.pathway == pathway]
    home_score, away_score = rows("HOME", "SCORING"), rows("AWAY", "SCORING")
    home_concede, away_concede = rows("HOME", "CONCEDING"), rows("AWAY", "CONCEDING")
    def route(team_scoring, opponent_conceding):
        return {"scoring_team_pathway": team_scoring, "opponent_conceding_pathway": opponent_conceding,
                "status": "EVIDENCE_BACKED_MATCHUP_PRESENT" if team_scoring and opponent_conceding else "PARTIAL / UNKNOWN",
                "missing_components_are_not_imputed": True}
    return {
        "1": {"probability": vector["1"], "primary_win_route": route(home_score, away_concede),
              "opponent_counter_route": route(away_score, home_concede),
              "lead_retention": "NOT MODELED BY THIS PATHWAY ADAPTER"},
        "X": {"probability": vector["X"],
              "home_equalizer_and_scoring_route": route(home_score, away_concede),
              "away_equalizer_and_scoring_route": route(away_score, home_concede),
              "equalizer_access_vs_conversion_and_draw_persistence": "NOT SEPARATELY MODELED BY THIS PATHWAY ADAPTER"},
        "2": {"probability": vector["2"], "primary_win_route": route(away_score, home_concede),
              "opponent_counter_route": route(home_score, away_concede),
              "lead_retention": "NOT MODELED BY THIS PATHWAY ADAPTER"},
    }

def _run(run_id: str, config: RunConfig, signals: Sequence[PathwaySignal]) -> dict:
    if not run_id:
        raise ValueError("run_id required")
    kickoff_utc = getattr(config, "kickoff_utc", None)
    if not kickoff_utc:
        raise ValueError("fixture kickoff_utc is mandatory for T-10 evidence validation")
    applied = apply_pathway_signals(config.home_lambda, config.away_lambda, signals, kickoff_utc)
    lh, la = applied["adjusted_lambda"]["HOME"], applied["adjusted_lambda"]["AWAY"]
    dist = score_distribution(lh, la, config.max_goals, config.tail_tolerance)
    payload = {"run_id": run_id, "config": asdict(config), "pathway_signals": [asdict(x) for x in signals],
               "adjusted_lambdas": [lh, la], "vector": dist.vector(), "grid": dist.grid}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return {"run_id": run_id, "pathway_application": applied,
            "distribution": asdict(dist), "vector": dist.vector(),
            "selected": select_run1(dist), "class_pathway_review": _class_pathway_review(signals, dist.vector()), "qc": validate_distribution(dist),
            "manifest": {"fingerprint": fingerprint, "signal_source_ids": sorted({s.source_id for s in signals}),
                         "dependency_groups": sorted({s.dependency_group for s in signals})},
            "qualification": "EXECUTED_BASELINE_PLUS_EVIDENCED_PATHWAYS" if applied["coverage"]["all_four_team_pathways_complete"] else "PARTIAL_PATHWAY_COVERAGE"}


def execute_pathway_pair(run1_config: RunConfig, run1_signals: Sequence[PathwaySignal],
                         run2_config: RunConfig, run2_signals: Sequence[PathwaySignal]) -> dict:
    """Run1 + separately reconstructed Run2-L. Hard-Zero occurs only after Run2's full vector."""
    r1 = _run("RUN1", run1_config, run1_signals)
    r2 = _run("RUN2L_PRE_HARD_ZERO", run2_config, run2_signals)
    # Adaptive support is expanded upstream; tail is a reported numerical residual,
    # not a decision-release stop gate. Full-space 1X2 vectors are validated separately.
    for result in (r1, r2):
        vec = result["vector"]
        if any((not isfinite(float(v)) or float(v) < 0) for v in vec.values()) or abs(sum(vec.values())-1.0) > 1e-10:
            raise ArithmeticError("full-space 1X2 vector failed numerical integrity")
    hz = run2_hard_zero_from_vector(r2["vector"], r1["selected"])
    overlap_sources = sorted(set(r1["manifest"]["signal_source_ids"]) & set(r2["manifest"]["signal_source_ids"]))
    overlap_groups = sorted(set(r1["manifest"]["dependency_groups"]) & set(r2["manifest"]["dependency_groups"]))
    independent = not overlap_sources and not overlap_groups and r1["manifest"]["fingerprint"] != r2["manifest"]["fingerprint"]
    complete = (r1["qualification"].startswith("EXECUTED") and r2["qualification"].startswith("EXECUTED") and independent)
    return {"run1": r1,
            "run2l": {**r2, "hard_zero": hz,
                      "two_survivor_pathways": {c: {"probability_conditional": hz["conditional"][c],
                                                     "unconditional_pathway_review": r2["class_pathway_review"][c],
                                                     "status": "PATHWAY_MATCHUP_REVIEWED; STATEFUL_TERMINAL_CAUSALITY_PARTIAL"}
                                                for c in CLASSES if c != r1["selected"]}},
            "independence_audit": {"status": "SEPARATE_INPUTS_NO_OVERLAP_DETECTED" if independent else "PARTIAL / INDEPENDENCE_NOT_VERIFIED",
                                   "overlapping_source_ids": overlap_sources,
                                   "overlapping_dependency_groups": overlap_groups},
            "release_status": "PATHWAY_PAIR_EXECUTED" if complete else "PARTIAL / NOT_QUALIFIED_AS_FULL_PATHWAY_PAIR",
            "important_limit": "Distinct inputs and fingerprints do not establish statistical independence or predictive calibration."}


def run2_hard_zero_from_vector(vector: Mapping[str, float], removed_class: str) -> dict:
    from contract58321_native import Distribution, run2_hard_zero
    if set(vector) != set(CLASSES):
        raise ValueError("complete 1/X/2 vector required")
    vals = [float(vector[c]) for c in CLASSES]
    if any(not isfinite(x) or x < 0 for x in vals) or sum(vals) <= 0:
        raise ValueError("invalid Run2-L vector")
    total = sum(vals)
    normalized = {c: float(vector[c]) / total for c in CLASSES}
    # A minimal Distribution wrapper is unnecessary; preserve exact operation semantics.
    retained = [c for c in CLASSES if c != removed_class]
    if removed_class not in CLASSES:
        raise ValueError("invalid removed class")
    denominator = sum(normalized[c] for c in retained)
    if denominator <= 0:
        raise ValueError("zero retained mass")
    conditional = {c: (normalized[c] / denominator if c in retained else 0.0) for c in CLASSES}
    policy = select_survivor(normalized, removed_class)
    return {"pre_hard_zero": normalized, "removed_class": removed_class,
            "denominator": denominator, "conditional": conditional,
            "selected": policy["selected"], "selection_policy": policy,
            "selection_tie_break": "EXACT_TIE_PREFERS_DRAW_WHEN_RETAINED",
            "selection_policy_id": "AMD302_DRAW_SELECTION_2PP_V1"}