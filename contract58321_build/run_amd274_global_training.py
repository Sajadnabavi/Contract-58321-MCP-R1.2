"""Run AMD274 competition-scoped historical diagnostics without promotion."""
from __future__ import annotations

import json
import hashlib
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from contract58321_chronological_calibration import train_all
from historical_evidence_merge import write_json


VALIDATED_RUN_STATUSES = {
    "ROLLING_ORIGIN_VALIDATED_CANDIDATE",
    "ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY",
}

# Explicit requested model scopes. A scope without source evidence stays UNKNOWN;
# it is still included in coverage diagnostics rather than silently omitted.
TARGET_COMPETITION_IDS = frozenset({
    "ENG_L1", "ENG_L2", "ITA_SERIE_B", "ITA_SERIE_C_GROUP_A", "ITA_SERIE_C_GROUP_B",
    "POR_LIGA2", "POR_LIGA3", "ESP_SEGUNDA", "ESP_PRIMERA_RFEF_GROUP_1",
    "ESP_PRIMERA_RFEF_GROUP_2", "FRA_LIGUE2", "FRA_NATIONAL", "TUR_1_LIG",
    "BRA_SERIE_A", "BRA_SERIE_B", "BRA_SERIE_C", "USA_MLS", "EGY_PREMIER",
    "MAR_BOTOLA", "ALG_L1", "KSA_PRO", "KSA_DIV1", "CMR_ELITE1",
    "NGA_PREMIER", "NGA_SECOND", "RSA_PREMIERSHIP", "CRC_PRIMERA",
    "MEX_LIGA_EXPANSION",
})


def classify_run_pair(diagnostic: dict) -> tuple[str, dict]:
    """Classify paired runs by validation outcome, not mere key presence."""
    run1 = diagnostic.get("RUN1")
    run2l = diagnostic.get("RUN2L")
    run1_status = run1.get("status") if isinstance(run1, dict) else None
    run2l_status = run2l.get("status") if isinstance(run2l, dict) else None
    run1_identity = (
        isinstance(run1, dict)
        and run1.get("run_id") == "RUN1"
        and run1.get("training_scope") == "RUN1_ALL_VENUE_LAST_5_PER_TEAM"
        and bool(run1.get("model_id"))
        and len(str(run1.get("training_sample_fingerprint") or "")) == 64
        and all(ch in "0123456789abcdef" for ch in str(run1.get("training_sample_fingerprint") or "").lower())
        and int(run1.get("training_sample_count") or 0) > 0
    )
    run2l_identity = (
        isinstance(run2l, dict)
        and run2l.get("run_id") == "RUN2L"
        and run2l.get("training_scope") == "RUN2L_INDEPENDENT_HOME_LAST_5_AND_AWAY_LAST_5"
        and bool(run2l.get("model_id"))
        and len(str(run2l.get("training_sample_fingerprint") or "")) == 64
        and all(ch in "0123456789abcdef" for ch in str(run2l.get("training_sample_fingerprint") or "").lower())
        and int(run2l.get("training_sample_count") or 0) > 0
    )
    run1_valid = run1_status in VALIDATED_RUN_STATUSES and run1_identity
    run2l_valid = run2l_status in VALIDATED_RUN_STATUSES and run2l_identity
    both_present = isinstance(run1, dict) and isinstance(run2l, dict)
    model_ids_distinct = bool(
        run1_identity and run2l_identity and run1.get("model_id") != run2l.get("model_id")
    )
    training_fingerprints_distinct = bool(
        run1_identity and run2l_identity
        and run1.get("training_sample_fingerprint") != run2l.get("training_sample_fingerprint")
    )
    independent_pair = run1_valid and run2l_valid and model_ids_distinct and training_fingerprints_distinct

    if independent_pair:
        pair_status = (
            "PAIRED_PRODUCTION_CANDIDATE"
            if run1_status == run2l_status == "ROLLING_ORIGIN_VALIDATED_CANDIDATE"
            else "PAIRED_HISTORICAL_DIAGNOSTIC_ONLY"
        )
    elif run1_valid and run2l_valid:
        pair_status = "UNVALIDATED"
    elif run1_valid or run2l_valid:
        pair_status = "PARTIAL_VALIDATION"
    elif both_present:
        pair_status = "UNVALIDATED"
    elif run1 is not None or run2l is not None:
        pair_status = "PARTIAL"
    else:
        pair_status = "NO_RUNS"

    audit = {
        "RUN1": {"present": isinstance(run1, dict), "status": run1_status,
                 "independent_identity_verified": run1_identity,
                 "training_scope": run1.get("training_scope") if isinstance(run1, dict) else None,
                 "training_sample_fingerprint": run1.get("training_sample_fingerprint") if isinstance(run1, dict) else None,
                 "rolling_origin_validated": run1_valid},
        "RUN2L": {"present": isinstance(run2l, dict), "status": run2l_status,
                  "independent_identity_verified": run2l_identity,
                  "training_scope": run2l.get("training_scope") if isinstance(run2l, dict) else None,
                  "training_sample_fingerprint": run2l.get("training_sample_fingerprint") if isinstance(run2l, dict) else None,
                  "rolling_origin_validated": run2l_valid},
        "model_ids_distinct": model_ids_distinct,
        "training_fingerprints_distinct": training_fingerprints_distinct,
        "both_runs_independently_validated": independent_pair,
        "production_candidate_pair": pair_status == "PAIRED_PRODUCTION_CANDIDATE",
    }
    return pair_status, audit


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        return {}


def main() -> None:
    root = Path(__file__).resolve().parent
    data_dir = root / "data"
    dataset_report = _read_json(data_dir / "football_charts_global_report.json")
    openfootball_report = _read_json(data_dir / "openfootball_global_report.json")
    openfootball_world_report = _read_json(data_dir / "openfootball_world_report.json")
    api_progress = _read_json(data_dir / "amd274_global_progress.json")

    target_ids = set(TARGET_COMPETITION_IDS)

    api_completed = api_progress.get("completed", {}) or {}
    api_acquired = sorted(
        key for key, state in api_completed.items()
        if state.get("status") == "ACQUIRED"
        and state.get("match_count", 0) > 0
        and Path(str(state.get("file") or "")).exists()
    )

    # Only requested league scopes are trained. Domestic cup families are
    # tracked separately and never blended into league coefficients.
    result = train_all(data_dir / "openligadb", target_ids)
    models = result.get("models", {})
    acquired_ids = (
        set(dataset_report.get("competitions", {}).keys())
        | set(openfootball_report.get("competitions", {}).keys())
        | set(openfootball_world_report.get("competitions", {}).keys())
        | {key.partition(":")[0] for key in api_acquired}
    )

    model_diagnostics = {}
    pair_counts = {key: 0 for key in ("PAIRED_PRODUCTION_CANDIDATE", "PAIRED_HISTORICAL_DIAGNOSTIC_ONLY", "PARTIAL_VALIDATION", "UNVALIDATED", "PARTIAL", "NO_RUNS")}
    for competition_id in sorted(target_ids):
        diagnostic = dict(models.get(competition_id, {
            "status": "NOT_TRAINED_NO_ACQUIRED_HISTORICAL_ROWS"
        }))
        pair_status, pair_audit = classify_run_pair(diagnostic)
        pair_counts[pair_status] += 1
        diagnostic["run_pair_status"] = pair_status
        diagnostic["run_pair_validation"] = pair_audit
        model_diagnostics[competition_id] = diagnostic

    dataset_seasons = dataset_report.get("competitions", {}) or {}
    football_json_seasons = openfootball_report.get("competitions", {}) or {}
    world_seasons = openfootball_world_report.get("competitions", {}) or {}
    api_seasons_by_competition: dict[str, list[str]] = {}
    for key in api_acquired:
        competition_id, _, season_text = key.partition(":")
        api_seasons_by_competition.setdefault(competition_id, []).append(season_text)

    coverage_by_competition = {}
    for competition_id in sorted(target_ids):
        sources = {}
        for provider, seasons in (
            ("FootballChartsOpenDataset_CC_BY_4_0", dataset_seasons.get(competition_id, {})),
            ("OpenFootballJSON_PublicDomain", football_json_seasons.get(competition_id, {})),
            ("OpenFootballWorldTXT_PublicDomain", world_seasons.get(competition_id, {})),
        ):
            if seasons:
                sources[provider] = sorted(seasons.keys())
        if api_seasons_by_competition.get(competition_id):
            sources["FootballChartsAPI_PersonalUse"] = sorted(api_seasons_by_competition[competition_id])
        coverage_by_competition[competition_id] = {
            "historical_source_status": "ACQUIRED" if sources else "NO_ACQUIRED_SOURCE_ROWS",
            "source_seasons": sources,
            "source_count": len(sources),
            "run_pair_status": model_diagnostics[competition_id]["run_pair_status"],
            "live_fixture_identity_status": "UNKNOWN_NOT_VERIFIED",
            "stadium_timezone_and_t10_status": "UNKNOWN_NOT_VERIFIED",
            "draw_pathway_calibration_status": "NOT_VALIDATED",
            "public_prediction_release": "BLOCKED",
        }

    output = {
        "contract": "58321",
        "amendment": "AMD274",
        "status": "HISTORICAL_DIAGNOSTICS_ONLY_NOT_RELEASE_ELIGIBLE",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "target_competition_ids": sorted(target_ids),
        "acquired_competition_ids": sorted(acquired_ids),
        "source_evidence": {
            "football_charts_open_dataset": {
                "provider": dataset_report.get("provider", "Football Charts Open Dataset"),
                "license": dataset_report.get("license", "CC-BY-4.0"),
                "doi": dataset_report.get("doi"),
                "source_sha256": dataset_report.get("source_sha256"),
                "competition_count": dataset_report.get("competition_count", 0),
                "season_count": dataset_report.get("season_count", 0),
                "unmapped_target_competitions": dataset_report.get("unmapped_target_competitions", []),
                "source_errors": dataset_report.get("source_errors", []),
                "attribution": "Data: Football Charts (football-charts.com), CC BY 4.0",
            },
            "openfootball_public_domain": {
                "repository": openfootball_report.get("repository", "https://github.com/openfootball/football.json"),
                "license": openfootball_report.get("license", "Public Domain"),
                "competition_count": openfootball_report.get("competition_count", 0),
                "season_count": openfootball_report.get("season_count", 0),
                "acquired_paths": openfootball_report.get("acquired_paths", []),
                "covered_by_other_sources": openfootball_report.get("covered_by_other_sources", []),
                "unmapped_target_competition_ids": openfootball_report.get("unmapped_target_competition_ids", []),
                "source_errors": openfootball_report.get("source_errors", []),
            },
            "openfootball_world_public_domain": {
                "repository": openfootball_world_report.get("repository", "https://github.com/openfootball/world"),
                "license": openfootball_world_report.get("license", "Public Domain"),
                "competition_count": openfootball_world_report.get("competition_count", 0),
                "season_count": openfootball_world_report.get("season_count", 0),
                "source_errors": openfootball_world_report.get("source_errors", []),
                "unmapped_target_competition_ids": openfootball_world_report.get("unmapped_target_competition_ids", []),
                "skipped_due_to_other_source": openfootball_world_report.get("skipped_due_to_other_source", []),
            },
            "football_charts_api_personal_use": {
                "provider": api_progress.get("discovery", {}).get("provider", "FootballChartsAPI"),
                "status_by_competition": {
                    key: value.get("status")
                    for key, value in (api_progress.get("discovery", {}).get("competitions", {}) or {}).items()
                },
                "acquired_competition_seasons": api_acquired,
                "discovery_status": api_progress.get("discovery_status", "DISCOVERY_NOT_RUN"),
                "source_error": api_progress.get("source_error"),
                "stop_reason": api_progress.get("stop_reason"),
                "daily_requests_used_today": api_progress.get("daily_requests_used_today"),
                "authentication_mode": api_progress.get("authentication_mode", "NO_KEY_OR_NOT_RUN"),
                "terms": "Personal/research use with attribution; API result payloads are not committed.",
            },
        },
        "domestic_cup_discovery": {
            competition_id: {
                "status": (
                    "HISTORICAL_RESULTS_ACQUIRED"
                    if competition_id in openfootball_report.get("competitions", {})
                    else "NO_MAPPED_PUBLIC_DOMAIN_DATASET"
                ),
                "model_status": "NOT_TRAINED_CUP_COMPETITION_SCOPE",
            }
            for competition_id in sorted({
                value for value in openfootball_report.get("target_competition_ids", [])
                if value.endswith("_DOMESTIC_CUP_FAMILY")
            })
        },
        "continental_club_competition_discovery": {
            competition_id: {
                "status": (
                    "HISTORICAL_RESULTS_ACQUIRED"
                    if (
                        competition_id in openfootball_report.get("competitions", {})
                        or competition_id in openfootball_world_report.get("competitions", {})
                    )
                    else "NO_MAPPED_PUBLIC_DOMAIN_DATASET"
                ),
                "model_status": "NOT_TRAINED_AS_DOMESTIC_LEAGUE",
            }
            for competition_id in sorted(
                set(openfootball_report.get("target_competition_ids", []))
                | set(openfootball_world_report.get("target_competition_ids", []))
            )
            if competition_id in {
                "UEFA_CHAMPIONS_LEAGUE", "CONMEBOL_LIBERTADORES",
                "CAF_CHAMPIONS_LEAGUE", "AFRICAN_FOOTBALL_LEAGUE",
                "CONCACAF_CHAMPIONS_CUP",
            }
        },
        "model_diagnostics": model_diagnostics,
        "coverage_by_competition": coverage_by_competition,
        "run_pair_integrity": pair_counts,
        "global_training_run": result,
        "release_authorized": False,
        "policy": [
            "NO_CROSS_COMPETITION_TRANSFER",
            "RUN1_AND_RUN2L_INDEPENDENT",
            "UNKNOWN_REMAINS_UNKNOWN",
            "HISTORICAL_DATA_IS_NOT_T10_FIXTURE_EVIDENCE",
            "NO_PROMOTION_OR_PUBLIC_PREDICTION_RELEASE",
        ],
    }
    target = data_dir / "amd274" / "global-training-diagnostics.json"
    if target.exists():
        previous = _read_json(target)
        previous_stamp = str(previous.get("generated_at_utc") or "legacy").replace(":", "").replace("-", "")
        history_path = data_dir / "amd274" / "history" / f"{previous_stamp}.json"
        if not history_path.exists():
            repo_root = Path(__file__).resolve().parents[1]
            try:
                source_commit = subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=repo_root, text=True
                ).strip()
            except Exception:
                source_commit = "UNKNOWN_GIT_COMMIT"
            source_sha256 = hashlib.sha256(target.read_bytes()).hexdigest()
            write_json(history_path, {
                "schema": "AMD274-DIAGNOSTIC-HISTORY-POINTER-1",
                "generated_at_utc": previous.get("generated_at_utc"),
                "source_commit": source_commit,
                "source_path": "contract58321_build/data/amd274/global-training-diagnostics.json",
                "source_file_sha256": source_sha256,
                "release_authorized": False,
                "note": "The exact prior report remains available at source_commit:source_path in Git history.",
            })
    write_json(target, output)

    print(json.dumps({
        "status": output["status"],
        "acquired_competitions": len(output["acquired_competition_ids"]),
        "run_outputs_present": sum(
            isinstance(value.get("RUN1"), dict) and isinstance(value.get("RUN2L"), dict)
            for value in output["model_diagnostics"].values()
        ),
        "trained_competitions": sum(
            value["run_pair_validation"]["both_runs_independently_validated"]
            for value in output["model_diagnostics"].values()
        ),
        "independently_validated_pairs": sum(
            value["run_pair_validation"]["both_runs_independently_validated"]
            for value in output["model_diagnostics"].values()
        ),
        "release_authorized": False,
        "report": str(target),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
