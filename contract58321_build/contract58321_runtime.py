"""Contract 58321 AMD251 bounded evidence-gated event-pathway runtime.

This module simulates chance-access -> chance-quality -> conversion against
opponent prevention, with minute-aware state and sourced player/coach/bench
interventions. It does not acquire evidence, fit coefficients, or make synthetic
inputs into match facts. Every consumed value must be supplied with provenance.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from math import exp, isfinite, log, sqrt
from typing import Mapping, Sequence, Optional
import hashlib, json, random

CLASSES = ("1", "X", "2")
TEAMS = ("HOME", "AWAY")
STATES = ("LEVEL", "HOME_LEADING", "HOME_TRAILING")


def _dt(value: str) -> datetime:
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("timestamps must include timezone")
    return d.astimezone(timezone.utc)


@dataclass(frozen=True)
class EvidenceValue:
    key: str
    value: float
    unit: str
    source_id: str
    source_url: str
    retrieved_at: str
    published_asof: str
    method: str
    dependency_group: str
    subject_id: str
    status: str = "VERIFIED"  # VERIFIED or ESTIMATED
    uncertainty: float = 0.0

    def validate(self, kickoff_utc: str, t_minus_minutes: int = 10):
        if self.status not in ("VERIFIED", "ESTIMATED"):
            raise ValueError("only VERIFIED/ESTIMATED evidence can be consumed")
        for k in ("key", "unit", "source_id", "source_url", "method", "dependency_group", "subject_id"):
            if not str(getattr(self, k)).strip():
                raise ValueError(f"missing provenance field: {k}")
        ko = _dt(kickoff_utc)
        cutoff = ko - timedelta(minutes=t_minus_minutes)
        if _dt(self.retrieved_at) > cutoff or _dt(self.published_asof) > cutoff:
            raise ValueError("evidence is after T-minus cutoff")
        if not isfinite(self.value) or not isfinite(self.uncertainty) or self.uncertainty < 0:
            raise ValueError("invalid evidence value/uncertainty")
        return cutoff.isoformat()


@dataclass(frozen=True)
class TeamPathway:
    team: str
    access_per90: EvidenceValue
    chance_quality: EvidenceValue       # per-chance baseline goal probability (xG-like)
    conversion_multiplier: EvidenceValue # relative finishing multiplier, not raw goal rate
    prevention: EvidenceValue           # fraction of opponent chance probability suppressed [0,1)

    def validate(self, kickoff_utc: str):
        if self.team not in TEAMS:
            raise ValueError("team must be HOME or AWAY")
        for x in (self.access_per90, self.chance_quality, self.conversion_multiplier, self.prevention):
            x.validate(kickoff_utc)
        if self.access_per90.value < 0:
            raise ValueError("access_per90 must be >= 0")
        if not 0 <= self.chance_quality.value <= 1:
            raise ValueError("chance_quality must be in [0,1]")
        if self.conversion_multiplier.value <= 0:
            raise ValueError("conversion_multiplier must be > 0")
        if not 0 <= self.prevention.value < 1:
            raise ValueError("prevention must be in [0,1)")
        deps = [x.dependency_group for x in (self.access_per90, self.chance_quality,
                self.conversion_multiplier, self.prevention)]
        if len(deps) != len(set(deps)):
            raise ValueError("same evidence dependency group cannot be reused across pathway stages")


@dataclass(frozen=True)
class TacticalIntervention:
    actor_type: str       # PLAYER, COACH, BENCH_SUBSTITUTION
    actor_id: str
    team: str
    role_or_function: str
    starts_minute: int
    ends_minute: int
    access_log_multiplier: float
    conversion_log_multiplier: float
    prevention_delta: float
    source_id: str
    source_url: str
    retrieved_at: str
    published_asof: str
    method: str
    dependency_group: str
    status: str = "VERIFIED"
    uncertainty: float = 0.0
    opponent_actor_id: str = ""
    matchup_id: str = ""
    effect_model_id: str = ""
    effect_validation_id: str = ""
    validation_training_end_utc: str = ""
    validation_holdout_start_utc: str = ""
    validation_holdout_n: int = 0
    validation_baseline_brier: float = float("nan")
    validation_model_brier: float = float("nan")
    validation_baseline_logloss: float = float("nan")
    validation_model_logloss: float = float("nan")

    def validate(self, kickoff_utc: str, max_minute: int):
        if self.actor_type not in ("PLAYER", "COACH", "BENCH_SUBSTITUTION"):
            raise ValueError("invalid actor_type")
        if self.team not in TEAMS or not self.actor_id.strip() or not self.role_or_function.strip():
            raise ValueError("actor identity/team/role required")
        if self.actor_type == "PLAYER" and (not self.opponent_actor_id.strip() or not self.matchup_id.strip()):
            raise ValueError("player matchup requires named opposing player and matchup_id")
        if not 1 <= self.starts_minute <= self.ends_minute <= max_minute:
            raise ValueError("invalid intervention minute interval")
        ev = EvidenceValue("intervention", self.access_log_multiplier, "log_multiplier", self.source_id,
                          self.source_url, self.retrieved_at, self.published_asof, self.method,
                          self.dependency_group, self.actor_id, self.status, self.uncertainty)
        ev.validate(kickoff_utc)
        if not all(isfinite(x) for x in (self.access_log_multiplier, self.conversion_log_multiplier,
                                         self.prevention_delta, self.uncertainty)) or self.uncertainty < 0:
            raise ValueError("invalid intervention effect")
        if any(x != 0.0 for x in (self.access_log_multiplier, self.conversion_log_multiplier,
                                  self.prevention_delta)):
            if not self.effect_model_id.strip() or not self.effect_validation_id.strip():
                raise ValueError("non-zero tactical intervention requires validated coefficient model and validation IDs")
            if not self.validation_training_end_utc or not self.validation_holdout_start_utc or self.validation_holdout_n < 1:
                raise ValueError("tactical coefficient requires chronological holdout dates and positive holdout sample")
            training_end, holdout_start = _dt(self.validation_training_end_utc), _dt(self.validation_holdout_start_utc)
            if holdout_start <= training_end:
                raise ValueError("tactical coefficient holdout must begin after training cutoff")
            metrics = (self.validation_baseline_brier, self.validation_model_brier,
                       self.validation_baseline_logloss, self.validation_model_logloss)
            if not all(isfinite(x) and x >= 0 for x in metrics):
                raise ValueError("tactical coefficient validation metrics must be finite and nonnegative")
            if not (self.validation_model_brier < self.validation_baseline_brier and
                    self.validation_model_logloss < self.validation_baseline_logloss):
                raise ValueError("tactical coefficient blocked: holdout did not beat baseline Brier and Log Loss")


@dataclass(frozen=True)
class EventModel:
    kickoff_utc: str
    home: TeamPathway
    away: TeamPathway
    max_minute: int = 90
    simulations: int = 100_000
    seed: int = 58321
    state_access_log_effects: Mapping[str, tuple[float, float]] = None
    interventions: tuple[TacticalIntervention, ...] = ()

    def validate(self):
        _dt(self.kickoff_utc)
        if self.home.team != "HOME" or self.away.team != "AWAY":
            raise ValueError("home/away pathway identity mismatch")
        self.home.validate(self.kickoff_utc); self.away.validate(self.kickoff_utc)
        if not 1 <= self.max_minute <= 120 or self.simulations < 1:
            raise ValueError("invalid horizon/simulation count")
        if self.state_access_log_effects is None:
            raise ValueError("state effects must be explicit; no silent defaults")
        if set(self.state_access_log_effects) != set(STATES):
            raise ValueError("all three match states must be specified")
        for pair in self.state_access_log_effects.values():
            if len(pair) != 2 or not all(isfinite(v) for v in pair):
                raise ValueError("state effects must be finite HOME/AWAY pairs")
        seen = set()
        for i in self.interventions:
            i.validate(self.kickoff_utc, self.max_minute)
            if i.dependency_group in seen:
                raise ValueError("duplicate intervention dependency group")
            seen.add(i.dependency_group)


def _poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0: return 0
    limit = exp(-lam); k = 0; p = 1.0
    while p > limit:
        k += 1; p *= rng.random()
    return k - 1


def _profile_dict(p: TeamPathway):
    return {k: asdict(getattr(p, k)) for k in ("access_per90", "chance_quality", "conversion_multiplier", "prevention")}


def simulate_event_pathway(model: EventModel) -> dict:
    model.validate()
    rng = random.Random(model.seed)
    profiles = {"HOME": model.home, "AWAY": model.away}
    active = {m: [] for m in range(1, model.max_minute + 1)}
    for i in model.interventions:
        for m in range(i.starts_minute, i.ends_minute + 1): active[m].append(i)
    goals = {c: 0 for c in CLASSES}; score_counts = {}; access_counts = {t: 0 for t in TEAMS}
    goal_times = {t: [] for t in TEAMS}; state_counts = {"home_lead_any":0,"away_lead_any":0,
        "home_comeback_draw":0,"away_comeback_draw":0,"home_comeback_win":0,"away_comeback_win":0,
        "home_lead_retained":0,"away_lead_retained":0,"equalizer_after_home_lead":0,
        "equalizer_after_away_lead":0,"draw_after_equalizer":0}
    for _ in range(model.simulations):
        score = {"HOME":0,"AWAY":0}; had_hlead=False; had_alead=False; had_htrail=False; had_atrail=False
        eq_h=eq_a=False
        for minute in range(1, model.max_minute + 1):
            previous_score = dict(score)
            if score["HOME"] > score["AWAY"]: state="HOME_LEADING"
            elif score["HOME"] < score["AWAY"]: state="HOME_TRAILING"
            else: state="LEVEL"
            sh, sa = model.state_access_log_effects[state]
            for team in TEAMS:
                prof = profiles[team]
                access_mult = exp(sh if team=="HOME" else sa)
                conv_mult = 1.0
                own_prevention_delta = 0.0
                for it in active[minute]:
                    if it.team == team:
                        access_mult *= exp(it.access_log_multiplier)
                        conv_mult *= exp(it.conversion_log_multiplier)
                        own_prevention_delta += it.prevention_delta
                # The opposing team's prevention affects this team's chance conversion.
                opp = "AWAY" if team=="HOME" else "HOME"
                opp_prevention = max(0.0, min(0.95, profiles[opp].prevention.value +
                    sum(it.prevention_delta for it in active[minute] if it.team==opp)))
                n = _poisson(rng, prof.access_per90.value / 90.0 * access_mult)
                access_counts[team] += n
                p_goal = min(0.95, max(0.0, prof.chance_quality.value *
                    prof.conversion_multiplier.value * conv_mult * (1.0 - opp_prevention)))
                for _chance in range(n):
                    if rng.random() < p_goal:
                        score[team] += 1; goal_times[team].append(minute)
            had_hlead |= score["HOME"] > score["AWAY"]
            had_alead |= score["AWAY"] > score["HOME"]
            had_htrail |= score["HOME"] < score["AWAY"]
            had_atrail |= score["HOME"] > score["AWAY"]
            if previous_score["HOME"] > previous_score["AWAY"] and score["HOME"] == score["AWAY"] and score["AWAY"] > previous_score["AWAY"]:
                eq_h = True
            if previous_score["AWAY"] > previous_score["HOME"] and score["HOME"] == score["AWAY"] and score["HOME"] > previous_score["HOME"]:
                eq_a = True
        cls = "1" if score["HOME"]>score["AWAY"] else "X" if score["HOME"]==score["AWAY"] else "2"
        goals[cls] += 1; k=f'{score["HOME"]}-{score["AWAY"]}'; score_counts[k]=score_counts.get(k,0)+1
        state_counts["home_lead_any"] += int(had_hlead); state_counts["away_lead_any"] += int(had_alead)
        state_counts["home_comeback_draw"] += int(had_hlead and cls=="X")
        state_counts["away_comeback_draw"] += int(had_alead and cls=="X")
        state_counts["home_comeback_win"] += int(had_htrail and cls=="1")
        state_counts["away_comeback_win"] += int(had_atrail and cls=="2")
        state_counts["home_lead_retained"] += int(had_hlead and cls=="1")
        state_counts["away_lead_retained"] += int(had_alead and cls=="2")
        state_counts["equalizer_after_home_lead"] += int(eq_h)
        state_counts["equalizer_after_away_lead"] += int(eq_a)
        state_counts["draw_after_equalizer"] += int((eq_h or eq_a) and cls=="X")
    probs={c:goals[c]/model.simulations for c in CLASSES}
    mcse={c:sqrt(probs[c]*(1-probs[c])/model.simulations) for c in CLASSES}
    score_probs={k:v/model.simulations for k,v in sorted(score_counts.items())}
    payload={"kickoff":model.kickoff_utc,"home":_profile_dict(model.home),"away":_profile_dict(model.away),
             "interventions":[asdict(x) for x in model.interventions],"state":dict(model.state_access_log_effects),
             "seed":model.seed,"simulations":model.simulations}
    fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    return {"status":"EXECUTED_EVENT_PATHWAY_MC","scope":"ACCESS_TO_CHANCE_TO_CONVERSION_WITH_OPPONENT_PREVENTION",
        "probabilities":probs,"mcse":mcse,"attempted":model.simulations,"accepted":model.simulations,
        "rejected":0,"seed":model.seed,"rng":"python.random.MT19937","scoreline_probabilities":score_probs,
        "access_events_per_simulation":{"HOME":access_counts["HOME"]/model.simulations,
                                         "AWAY":access_counts["AWAY"]/model.simulations},
        "state_path_rates":{k:v/model.simulations for k,v in state_counts.items()},
        "goal_time_means":{"HOME":sum(goal_times["HOME"])/len(goal_times["HOME"]) if goal_times["HOME"] else None,
                           "AWAY":sum(goal_times["AWAY"])/len(goal_times["AWAY"]) if goal_times["AWAY"] else None},
        "input_fingerprint":fingerprint,"input_profile":payload,
        "qualification":"SOURCED_INPUTS_REQUIRED; NOT_EMPIRICALLY_CALIBRATED"}


def select_run1_class(probabilities: Mapping[str, float], tie_band: float = 0.03) -> str:
    if set(probabilities) != set(CLASSES):
        raise ValueError("complete 1/X/2 vector required")
    vals={c:float(probabilities[c]) for c in CLASSES}
    if any(not isfinite(v) or v < 0 for v in vals.values()) or abs(sum(vals.values())-1)>1e-6:
        raise ValueError("probabilities must be finite, nonnegative and sum to one")
    if max(vals.values())-min(vals.values()) <= tie_band:
        return "X"
    return max(CLASSES,key=lambda c:vals[c])


def execute_event_run2l(run1_model: EventModel, run2_model: EventModel) -> dict:
    r1=simulate_event_pathway(run1_model); r2=simulate_event_pathway(run2_model)
    if r1["input_fingerprint"] == r2["input_fingerprint"]:
        independent=False
    else: independent=True
    p1 = r1["probabilities"]
    removed = select_run1_class(p1)
    raw=r2["probabilities"]; retained=[c for c in CLASSES if c!=removed]
    denom=sum(raw[c] for c in retained)
    cond={c:(raw[c]/denom if c in retained else 0.0) for c in CLASSES}
    def model_evidence(m):
        rows=[]
        for p in (m.home,m.away): rows.extend((p.access_per90,p.chance_quality,p.conversion_multiplier,p.prevention))
        return rows
    r1_sources={x.source_id for x in model_evidence(run1_model)} | {x.source_id for x in run1_model.interventions}
    r2_sources={x.source_id for x in model_evidence(run2_model)} | {x.source_id for x in run2_model.interventions}
    r1_deps={x.dependency_group for x in model_evidence(run1_model)} | {x.dependency_group for x in run1_model.interventions}
    r2_deps={x.dependency_group for x in model_evidence(run2_model)} | {x.dependency_group for x in run2_model.interventions}
    source_overlap=sorted(r1_sources & r2_sources); dependency_overlap=sorted(r1_deps & r2_deps)
    return {"run1":{**r1,"selected":removed},"run2l":{**r2,"pre_hard_zero":raw,
        "removed_run1_class":removed,"conditional_after_hard_zero":cond,
        "selected_survivor":max(retained,key=lambda c:cond[c]),
        "survivor_reviews":{c:{"unconditional_probability":raw[c],"conditional_probability":cond[c],
            "pathway_profile":r2["input_profile"],"state_path_rates":r2["state_path_rates"]} for c in retained}},
        "independence_audit":{"fingerprint_differs":independent,"overlapping_source_ids":source_overlap,
            "overlapping_dependency_groups":dependency_overlap,
            "status":"NO_OVERLAP_DETECTED; STATISTICAL INDEPENDENCE STILL NOT PROVEN" if not source_overlap and not dependency_overlap else "SHARED_EVIDENCE; INDEPENDENCE NOT VERIFIED"},
        "independence_status":"DIFFERENT_INPUT_FINGERPRINTS_ONLY; STATISTICAL INDEPENDENCE NOT PROVEN" if independent else "IDENTICAL_INPUTS; NOT INDEPENDENT",
        "release_status":"PARTIAL_UNTIL_EVIDENCE_AND_CALIBRATION_GATES_PASS"}


def evaluate_calibration(records: Sequence[Mapping], bins: int = 10) -> dict:
    """Evaluate frozen 1X2 forecasts against settled outcomes; no tuning is performed."""
    if bins < 2: raise ValueError("bins must be >=2")
    if not records: return {"status":"NOT_EXECUTED","reason":"no settled forecast records"}
    brier=0.0; logloss=0.0; correct=0; rel={c:[] for c in CLASSES}
    for r in records:
        p=r["probabilities"]; y=r["actual"]
        if y not in CLASSES or set(p)!=set(CLASSES): raise ValueError("invalid forecast record")
        vals=[float(p[c]) for c in CLASSES]
        if any(not isfinite(v) or v<0 or v>1 for v in vals) or abs(sum(vals)-1)>1e-6:
            raise ValueError("probabilities must be in [0,1] and sum to 1")
        brier += sum((p[c]-(1.0 if c==y else 0.0))**2 for c in CLASSES)
        logloss -= log(max(1e-15,p[y])); correct += int(max(CLASSES,key=lambda c:p[c])==y)
        for c in CLASSES:
            idx=min(bins-1,int(p[c]*bins)); rel[c].append((p[c],1.0 if c==y else 0.0,idx))
    n=len(records); reliability={}
    for c,rows in rel.items():
        out=[]
        for b in range(bins):
            group=[x for x in rows if x[2]==b]
            if group: out.append({"bin":b,"n":len(group),"mean_probability":sum(x[0] for x in group)/len(group),
                                 "observed_frequency":sum(x[1] for x in group)/len(group)})
        reliability[c]=out
    return {"status":"EXECUTED_RETROSPECTIVE_CALIBRATION_METRICS","n":n,"brier_1x2":brier/n,
        "log_loss":logloss/n,"accuracy":correct/n,"reliability_bins":reliability,
        "warning":"Descriptive only; report chronological holdout and uncertainty before claiming improvement."}