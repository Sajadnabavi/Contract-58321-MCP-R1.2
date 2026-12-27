from __future__ import annotations

from build_multi_region_registry import build_source_registry


def test_source_registry_is_derived_from_canonical_scope_without_status_promotion():
    registry = build_source_registry()
    by_id = {row["competition_id"]: row for row in registry["competitions"]}
    assert registry["competition_count"] == len(by_id)
    assert by_id["ENG_L2"]["name"] == "English League Two"
    assert by_id["ENG_L2"]["tier_or_level"] == "TIER_4"
    assert by_id["USA_USL_LEAGUE_ONE"]["name"] == "USL League One"
    assert by_id["USA_USL_LEAGUE_TWO"]["name"] == "USL League Two"
    assert by_id["BRA_U20"]["age_group"] == "U20"
    assert by_id["UEFA_NATIONAL_TEAMS"]["competition_type"] == "NATIONAL_TEAMS"
    assert by_id["ENG_DOMESTIC_CUP_FAMILY"]["competition_type"] == "DOMESTIC_CUP_FAMILY"
    assert all(row["historical_data_status"] == "NOT_VERIFIED" for row in by_id.values())
    assert all(row["run1_status"] == "NOT_VALIDATED" for row in by_id.values())
    assert all(row["run2l_status"] == "NOT_VALIDATED" for row in by_id.values())
