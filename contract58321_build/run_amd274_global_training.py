"""Run AMD274 competition-scoped historical diagnostics without promotion."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from contract58321_chronological_calibration import train_all


def main() -> None:
    root = Path(__file__).resolve().parent
    data_dir = root / "data"
    dataset_report_path = data_dir / "football_charts_global_report.json"
    dataset_report = (
        json.loads(dataset_report_path.read_text(encoding="utf-8"))
        if dataset_report_path.exists() else {}
    )
    openfootball_report_path = data_dir / "openfootball_global_report.json"
    openfootball_report = (
        json.loads(openfootball_report_path.read_text(encoding="utf-8"))
        if openfootball_report_path.exists() else {}
    )
    result = train_all(data_dir / "openligadb", target_ids)
    target_ids = {
        "ENG_L1", "ENG_L2", "ITA_SERIE_B", "ITA_SERIE_C_GROUP_A",
        "ITA_SERIE_C_GROUP_B", "POR_LIGA2", "ESP_SEGUNDA",
        "ESP_PRIMERA_RFEF_GROUP_1", "ESP_PRIMERA_RFEF_GROUP_2",
        "FRA_LIGUE2", "FRA_NATIONAL", "TUR_1_LIG",
        "BRA_SERIE_A", "BRA_SERIE_B", "EGY_PREMIER", "MAR_BOTOLA",
        "ALG_L1", "KSA_PRO", "KSA_DIV1",
    }
    models = result.get("models", {})
    output = {
        "contract": "58321",
        "amendment": "AMD274",
        "status": "HISTORICAL_DIAGNOSTICS_ONLY_NOT_RELEASE_ELIGIBLE",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_dataset": {
            "provider": "Football Charts Open Dataset",
            "doi": dataset_report.get("doi", "10.5281/zenodo.22295583"),
            "license": dataset_report.get("license", "CC-BY-4.0"),
            "source_sha256": dataset_report.get("source_sha256"),
            "attribution": "Data: Football Charts (football-charts.com), CC BY 4.0",
        },
        "target_competition_ids": sorted(target_ids),
        "acquired_competition_ids": sorted(
            set(dataset_report.get("competitions", {}).keys())
            | set(openfootball_report.get("competitions", {}).keys())
            | {key.partition(":")[0] for key in api_acquired}
        ),
        "football_charts_open_dataset": {
            "competition_count": dataset_report.get("competition_count", 0),
            "season_count": dataset_report.get("season_count", 0),
            "source_sha256": dataset_report.get("source_sha256"),
            "unmapped_target_competitions": dataset_report.get("unmapped_target_competitions", []),
        },
        "openfootball_public_domain": {
            "competition_count": openfootball_report.get("competition_count", 0),
            "season_count": openfootball_report.get("season_count", 0),
            "acquired_paths": openfootball_report.get("acquired_paths", []),
            "unmapped_target_competition_ids": openfootball_report.get("unmapped_target_competition_ids", []),
        },
        "domestic_cup_discovery": {
            competition_id: {
                "status": "HISTORICAL_RESULTS_ACQUIRED" if competition_id in openfootball_report.get("competitions", {}) else "NO_MAPPED_PUBLIC_DOMAIN_DATASET",
                "model_status": "NOT_TRAINED_CUP_COMPETITION_SCOPE",
            }
            for competition_id in sorted({
                value for value in openfootball_report.get("target_competition_ids", [])
                if value.endswith("_DOMESTIC_CUP_FAMILY")
            })
        },
        "api_discovery": {
            "provider": api_progress.get("discovery", {}).get("provider"),
            "status_by_competition": {
                key: value.get("status")
                for key, value in (api_progress.get("discovery", {}).get("competitions", {}) or {}).items()
            },
            "acquired_competition_seasons": api_acquired,
            "daily_requests_used_today": api_progress.get("daily_requests_used_today"),
            "authentication_mode": api_progress.get("authentication_mode", "NO_KEY_OR_NOT_RUN"),
        },
        "model_diagnostics": {
            competition_id: models.get(competition_id, {
                "status": "NOT_TRAINED_NO_ACQUIRED_HISTORICAL_ROWS"
            })
            for competition_id in sorted(target_ids)
        },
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
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": output["status"],
        "acquired_competitions": len(output["acquired_competition_ids"]),
        "trained_competitions": sum(
            "RUN1" in value and "RUN2L" in value
            for value in output["model_diagnostics"].values()
        ),
        "release_authorized": False,
        "report": str(target),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
