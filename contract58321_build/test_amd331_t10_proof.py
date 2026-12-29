from datetime import datetime, timezone
from unittest.mock import patch

from contract58321_amd331_t10_proof import (
    collect_official_stadium_t10_proof,
    validate_t10_capture_manifest,
)


KICKOFF = "2027-01-08T19:30:00+00:00"
CUTOFF = "2027-01-08T19:20:00+00:00"
BEFORE = "2026-12-30T00:00:00+00:00"


def _proof():
    return {
        "status": "VERIFIED_OFFICIAL_BVB_AND_BUNDESLIGA",
        "kickoff_utc": KICKOFF,
        "t10_utc": CUTOFF,
        "t10_local": "2027-01-08T20:20:00+01:00",
        "timezone_id": "Europe/Berlin",
        "timezone_abbreviation": "CET",
        "stadium": "SIGNAL IDUNA PARK",
        "stadium_city": "Dortmund",
        "source_retrievals_before_t10": True,
        "source_sha256": {"bvb_news": "a"*64, "bvb_stadium": "b"*64, "bundesliga": "c"*64},
    }


def _snapshots():
    rows = [{
        "run_id": "FIXTURE_RESOLUTION",
        "acquisition_id": "FIXTURE_RESOLUTION:1",
        "acquisition_status": "FIXTURE_RESOLUTION_HTTP",
        "retrieved_at_utc": BEFORE,
        "payload_sha256": "d"*64,
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
    }]
    for run_id, team_id in (("RUN1",10),("RUN1",20),("RUN2L",10),("RUN2L",20)):
        rows.append({
            "run_id": run_id,
            "acquisition_id": f"{run_id}:{team_id}",
            "acquisition_status": "FRESH_HTTP",
            "retrieved_at_utc": BEFORE,
            "payload_sha256": (str(team_id)*64)[:64],
            "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        })
    return rows


def test_t10_manifest_accepts_official_timezone_and_five_immutable_captures():
    result = validate_t10_capture_manifest(_proof(), KICKOFF, _snapshots())
    assert result["status"] == "VERIFIED_PRE_T10"
    assert result["independent_run_ids_unique"] is True
    assert result["snapshots_eligible"] is True
    assert result["cutoff_utc"] == CUTOFF


def test_t10_manifest_rejects_missing_hash_and_cached_fallback():
    rows = _snapshots()
    rows[2]["payload_sha256"] = ""
    rows[3]["acquisition_status"] = "CACHED_FALLBACK"
    result = validate_t10_capture_manifest(_proof(), KICKOFF, rows)
    assert result["status"] == "NOT_CAPTURED_PARTIAL_PRE_T10"
    assert result["snapshots_eligible"] is False


def test_t10_manifest_rejects_post_cutoff_capture_and_duplicate_run_identity():
    rows = _snapshots()
    rows[1]["retrieved_at_utc"] = "2027-01-08T19:20:01+00:00"
    rows[2]["acquisition_id"] = rows[1]["acquisition_id"]
    result = validate_t10_capture_manifest(_proof(), KICKOFF, rows)
    assert result["status"] == "NOT_CAPTURED_PARTIAL_PRE_T10"
    assert result["independent_run_ids_unique"] is False


def test_t10_manifest_rejects_missing_official_timezone_proof():
    result = validate_t10_capture_manifest(None, KICKOFF, _snapshots())
    assert result["status"] == "BLOCKED_OFFICIAL_STADIUM_TIMEZONE_PROOF"


def test_official_bvb_and_bundesliga_sources_prove_local_t10():
    news = (
        "Friday evening, January 8, 2027, with a home game against FSV Mainz 05 "
        "(8:30 p.m.). Included are the four Bundesliga home games against "
        "Augsburg, Mainz, Freiburg, and Hoffenheim at SIGNAL IDUNA PARK."
    )
    stadium = "SIGNAL IDUNA PARK is located in Dortmund."
    league = "08-Jan-2027 20:30 19:30 Borussia Dortmund 1. FSV Mainz 05"
    metas = [
        {"url":"https://www.bvb.de/news","http_status":200,"retrieved_at_utc":BEFORE,"bytes":100,"sha256":"a"*64},
        {"url":"https://www.bvb.de/stadium","http_status":200,"retrieved_at_utc":BEFORE,"bytes":100,"sha256":"b"*64},
        {"url":"https://products.bundesliga.com/fixtures","http_status":200,"retrieved_at_utc":BEFORE,"bytes":100,"sha256":"c"*64},
    ]
    with patch(
        "contract58321_amd331_t10_proof._fetch_page",
        side_effect=[(news,metas[0]),(stadium,metas[1]),(league,metas[2])]
    ):
        proof = collect_official_stadium_t10_proof(
            "Borussia Dortmund","1. FSV Mainz 05",KICKOFF,"bl1"
        )
    assert proof["status"] == "VERIFIED_OFFICIAL_BVB_AND_BUNDESLIGA"
    assert proof["kickoff_local"] == "2027-01-08T20:30:00+01:00"
    assert proof["t10_local"] == "2027-01-08T20:20:00+01:00"
    assert proof["t10_utc"] == CUTOFF
    assert proof["source_retrievals_before_t10"] is True


def test_official_t10_proof_does_not_guess_unsupported_fixture_or_timezone():
    with patch("contract58321_amd331_t10_proof._fetch_page") as fetch:
        proof = collect_official_stadium_t10_proof(
            "Home FC","Away FC","2027-01-08T19:30:00+00:00","bl1"
        )
    assert proof["status"] == "UNKNOWN_OFFICIAL_PROOF_NOT_SUPPORTED_FOR_FIXTURE"
    fetch.assert_not_called()
