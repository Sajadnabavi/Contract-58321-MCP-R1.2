"""AMD261: bind every numeric engine input to traceable evidence records.

The validator checks that caller-supplied numerical values exactly match parameter
records in the accepted evidence manifest. It does not authenticate publishers;
that remains an external source-authenticity boundary.
"""
from __future__ import annotations

from dataclasses import is_dataclass
from math import isclose, isfinite
from typing import Any, Mapping, Sequence


class ParameterLineageError(ValueError):
    pass


def _add(out: dict, path: str, value: Any, consumer: str, unit: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(float(value)):
        raise ParameterLineageError(f"{path}: engine parameter must be finite numeric")
    if path in out:
        raise ParameterLineageError(f"duplicate engine parameter path: {path}")
    out[path] = {"value": float(value), "consumer": consumer, "unit": unit}


def collect_engine_parameters(*, native_run1, native_run2l,
        pathway_run1, pathway_run1_signals: Sequence,
        pathway_run2l, pathway_run2l_signals: Sequence,
        event_run1, event_run2l, stateful_run1, stateful_run2l) -> dict:
    """Collect all numeric match-driving inputs (not seeds or simulation controls)."""
    out = {}
    for run_name, cfg in (("native_run1", native_run1), ("native_run2l", native_run2l)):
        for side in ("home", "away"):
            _add(out, f"{run_name}.{side}_lambda", getattr(cfg, f"{side}_lambda"),
                 "native_score_core", "goals_per_match")
    for run_name, cfg, signals in (
        ("pathway_run1", pathway_run1, pathway_run1_signals),
        ("pathway_run2l", pathway_run2l, pathway_run2l_signals)):
        for side in ("home", "away"):
            _add(out, f"{run_name}.{side}_lambda", getattr(cfg, f"{side}_lambda"),
                 "scoring_conceding_pathways", "goals_per_match")
        for i, signal in enumerate(signals):
            _add(out, f"{run_name}_signals[{i}].log_rate_effect", signal.log_rate_effect,
                 "scoring_conceding_pathways", "log_goal_rate")
            _add(out, f"{run_name}_signals[{i}].uncertainty", signal.uncertainty,
                 "scoring_conceding_pathways", "log_goal_rate_sd")
    for run_name, model in (("event_run1", event_run1), ("event_run2l", event_run2l)):
        for team_name in ("home", "away"):
            team = getattr(model, team_name)
            for field_name in ("access_per90", "chance_quality", "conversion_multiplier", "prevention"):
                ev = getattr(team, field_name)
                _add(out, f"{run_name}.{team_name}.{field_name}.value", ev.value,
                     "event_player_coach_bench_runtime", ev.unit)
                _add(out, f"{run_name}.{team_name}.{field_name}.uncertainty", ev.uncertainty,
                     "event_player_coach_bench_runtime", ev.unit)
        for i, intervention in enumerate(model.interventions):
            for field_name, unit in (("access_log_multiplier", "log_multiplier"),
                                     ("conversion_log_multiplier", "log_multiplier"),
                                     ("prevention_delta", "suppression_fraction"),
                                     ("uncertainty", "effect_sd")):
                _add(out, f"{run_name}.interventions[{i}].{field_name}",
                     getattr(intervention, field_name),
                     "event_player_coach_bench_runtime", unit)
        for state, pair in model.state_access_log_effects.items():
            _add(out, f"{run_name}.state_access_log_effects.{state}.home", pair[0],
                 "event_player_coach_bench_runtime", "log_access_rate")
            _add(out, f"{run_name}.state_access_log_effects.{state}.away", pair[1],
                 "event_player_coach_bench_runtime", "log_access_rate")
    for run_name, cfg in (("stateful_run1", stateful_run1), ("stateful_run2l", stateful_run2l)):
        _add(out, f"{run_name}.home_lambda90", cfg.home_lambda90,
             "stateful_tactical_mc", "goals_per_90")
        _add(out, f"{run_name}.away_lambda90", cfg.away_lambda90,
             "stateful_tactical_mc", "goals_per_90")
        for i, effect in enumerate(cfg.effects):
            _add(out, f"{run_name}.effects[{i}].log_rate_effect", effect.log_rate_effect,
                 "stateful_tactical_mc", "log_goal_rate")
            _add(out, f"{run_name}.effects[{i}].uncertainty", effect.uncertainty,
                 "stateful_tactical_mc", "log_goal_rate_sd")
        for i, intervention in enumerate(cfg.interventions):
            _add(out, f"{run_name}.interventions[{i}].home_log_rate_delta", intervention.home_log_rate_delta,
                 "stateful_tactical_mc", "log_goal_rate")
            _add(out, f"{run_name}.interventions[{i}].away_log_rate_delta", intervention.away_log_rate_delta,
                 "stateful_tactical_mc", "log_goal_rate")
        for state, pair in cfg.state_effects.items():
            _add(out, f"{run_name}.state_effects.{state}.home", pair[0],
                 "stateful_tactical_mc", "log_goal_rate")
            _add(out, f"{run_name}.state_effects.{state}.away", pair[1],
                 "stateful_tactical_mc", "log_goal_rate")
    return out


def validate_engine_parameter_lineage(manifest: Mapping[str, Any], engine_parameters: Mapping[str, Mapping]) -> dict:
    bindings = manifest.get("parameter_bindings")
    if not isinstance(bindings, list) or not bindings:
        raise ParameterLineageError("parameter_bindings is required; numeric engine inputs are not evidence-bound")
    records = {str(r.get("record_id")): r for r in manifest.get("evidence_records", [])}
    seen = {}
    referenced = {}
    dependency_groups = {}
    for i, binding in enumerate(bindings):
        path = str(binding.get("parameter_path", "")).strip()
        if not path or path in seen:
            raise ParameterLineageError(f"parameter_bindings[{i}]: missing or duplicate parameter_path")
        if path not in engine_parameters:
            raise ParameterLineageError(f"parameter binding references unknown/unconsumed input: {path}")
        expected = engine_parameters[path]
        value = binding.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(float(value)):
            raise ParameterLineageError(f"{path}: bound value must be finite numeric")
        if not isclose(float(value), expected["value"], rel_tol=1e-12, abs_tol=1e-12):
            raise ParameterLineageError(f"{path}: bound value does not equal the actual engine input")
        if binding.get("consumer") != expected["consumer"]:
            raise ParameterLineageError(f"{path}: consumer mismatch; expected {expected['consumer']}")
        for key in ("unit", "transformation", "dependency_group"):
            if not str(binding.get(key, "")).strip():
                raise ParameterLineageError(f"{path}: {key} is required")
        if binding["unit"] != expected["unit"]:
            raise ParameterLineageError(f"{path}: unit mismatch; expected {expected['unit']}")
        uncertainty = binding.get("uncertainty")
        if isinstance(uncertainty, bool) or not isinstance(uncertainty, (int, float)) or not isfinite(float(uncertainty)) or uncertainty < 0:
            raise ParameterLineageError(f"{path}: uncertainty must be finite and nonnegative")
        ids = binding.get("evidence_record_ids")
        if not isinstance(ids, list) or not ids:
            raise ParameterLineageError(f"{path}: at least one evidence_record_id is required")
        matching = []
        for rid in ids:
            record = records.get(str(rid))
            if record is None:
                raise ParameterLineageError(f"{path}: unresolved evidence record {rid}")
            if record.get("status") not in {"REAL", "VERIFIED_DERIVED", "ESTIMATED_VALID"}:
                raise ParameterLineageError(f"{path}: evidence record {rid} has ineligible status")
            if record.get("field") == path and record.get("consumer") == expected["consumer"]:
                rv = record.get("value")
                if isinstance(rv, (int, float)) and not isinstance(rv, bool) and isfinite(float(rv)) and isclose(float(rv), expected["value"], rel_tol=1e-12, abs_tol=1e-12):
                    matching.append(str(rid))
        if not matching:
            raise ParameterLineageError(f"{path}: no referenced evidence record exactly binds field, consumer and numeric value")
        seen[path] = binding
        dependency_groups[path] = str(binding["dependency_group"])
        for rid in ids:
            referenced.setdefault(str(rid), []).append(path)
    missing = sorted(set(engine_parameters) - set(seen))
    extra = sorted(set(seen) - set(engine_parameters))
    if missing or extra:
        raise ParameterLineageError(f"parameter coverage mismatch; missing={missing}; extra={extra}")
    # Reuse of one evidence record is visible; it is not misrepresented as independent.
    shared = {rid: paths for rid, paths in referenced.items() if len(paths) > 1}
    run1 = {rid for rid, paths in referenced.items() if any("run1" in p.lower() for p in paths)}
    run2l = {rid for rid, paths in referenced.items() if any("run2l" in p.lower() for p in paths)}
    cross_run_overlap = sorted(run1 & run2l)
    run1_groups = {group for path, group in dependency_groups.items() if "run1" in path.lower()}
    run2l_groups = {group for path, group in dependency_groups.items() if "run2l" in path.lower()}
    cross_dependency_overlap = sorted(run1_groups & run2l_groups)
    return {
        "status": "PARAMETER_LINEAGE_BOUND" if not cross_run_overlap else "PARAMETER_LINEAGE_BOUND_RUN2L_DEPENDENT",
        "parameter_count": len(seen),
        "evidence_record_count": len(referenced),
        "shared_record_reuse": shared,
        "run1_run2l_record_overlap": cross_run_overlap,
        "run1_run2l_dependency_group_overlap": cross_dependency_overlap,
        "run1_run2l_independence": "NO_SHARED_RECORD_OR_DEPENDENCY_OVERLAP_DETECTED" if not cross_run_overlap and not cross_dependency_overlap else "NOT_INDEPENDENT",
        "publisher_authenticity": "NOT_CRYPTOGRAPHICALLY_AUTHENTICATED",
    }
