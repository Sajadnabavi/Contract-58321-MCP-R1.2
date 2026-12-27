"""Build the AMD274 provider-discovery registry from the canonical catalog."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from contract58321_competition_catalog import COMPETITIONS


def build_source_registry() -> dict[str, Any]:
    rows = []
    for item in COMPETITIONS:
        aliases = []
        for value in (item.canonical_name, *item.aliases):
            if value and value not in aliases:
                aliases.append(value)
        tier = f"TIER_{item.tier}" if item.tier is not None and item.tier > 0 else item.age_group
        rows.append({
            "competition_id": item.competition_id,
            "name": item.canonical_name,
            "region": item.country or item.region,
            "competition_type": item.competition_type,
            "gender": item.gender,
            "age_group": item.age_group,
            "tier_or_level": tier,
            "provider_aliases": aliases,
            "acquisition_status": "DISCOVERY_REQUIRED",
            "historical_data_status": "NOT_VERIFIED",
            "team_identity_status": "NOT_VERIFIED",
            "fixture_identity_status": "NOT_VERIFIED",
            "run1_status": "NOT_VALIDATED",
            "run2l_status": "NOT_VALIDATED",
            "model_status": "NOT_TRAINED",
        })
    return {
        "schema": "AMD274-CANONICAL-PROVIDER-DISCOVERY-REGISTRY-1",
        "source_catalog_amendment": "AMD274",
        "competition_count": len(rows),
        "competitions": rows,
        "policy": {
            "catalog_is_not_coverage": True,
            "exact_name_and_country_match_required": True,
            "unknown_is_not_zero": True,
            "synthetic_team_keys_are_not_canonical": True,
            "historical_rows_are_not_t10_evidence": True,
            "no_prediction_release_without_paired_run_validation": True,
        },
    }


if __name__ == "__main__":
    import json
    from pathlib import Path
    output = Path("contract58321_build/data/amd274_source_registry.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(build_source_registry(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"generated {output} with {len(COMPETITIONS)} competition scopes")
