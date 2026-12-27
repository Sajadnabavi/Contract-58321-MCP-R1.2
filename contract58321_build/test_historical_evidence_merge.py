from __future__ import annotations

import json

from historical_evidence_merge import merge_season_snapshot, merge_competition_report


def _match(match_id, score, finished=True, row_hash=None):
    return {
        "match_id": match_id,
        "competition_id": "ENG_L2",
        "match_date": "2025-08-01",
        "kickoff": "2025-08-01T14:00:00Z",
        "kickoff_precision": "UTC",
        "home_team": {"id": 101, "name": "Club A"},
        "away_team": {"id": 102, "name": "Club B"},
        "finished": finished,
        "full_time_score": score,
        "source_row_sha256": row_hash or match_id,
        "source_file_sha256": "file-a",
        "source_provider": "TestProvider",
    }


def test_season_snapshot_merge_preserves_old_rows_and_verified_scores(tmp_path):
    target = tmp_path / "season.json"
    target.write_text(json.dumps({
        "retrieved_at_utc": "2026-01-01T00:00:00Z",
        "source_file_sha256": "old-file",
        "matches": [
            _match("m1", {"home": 2, "away": 1}),
            {**_match("m2", {"home": 1, "away": 1}), "match_date": "2025-08-02",
             "kickoff": "2025-08-02T14:00:00Z", "home_team": {"id": 103, "name": "Club C"},
             "away_team": {"id": 104, "name": "Club D"}},
        ],
    }), encoding="utf-8")
    incoming = {
        "retrieved_at_utc": "2026-02-01T00:00:00Z",
        "source_file_sha256": "new-file",
        "matches": [
            _match("m1-new-id", {"home": 2, "away": 1}, row_hash="m1-new"),
            {**_match("m3", {"home": 0, "away": 0}), "match_date": "2025-08-03",
             "kickoff": "2025-08-03T14:00:00Z", "home_team": {"id": 105, "name": "Club E"},
             "away_team": {"id": 106, "name": "Club F"}},
        ],
    }
    merged = merge_season_snapshot(target, incoming)
    assert len(merged["matches"]) == 3
    assert merged["preserved_older_rows"] == 1
    assert merged["updated_existing_rows"] == 1
    assert merged["snapshot_match_count"] == 2
    assert merged["match_count"] == 3
    assert merged["snapshot_history"][0]["source_file_sha256"] == "old-file"


def test_incomplete_refresh_cannot_erase_previously_finished_score(tmp_path):
    target = tmp_path / "season.json"
    target.write_text(json.dumps({"matches": [
        _match("m1", {"home": 3, "away": 0}, True, "old-row")
    ]}), encoding="utf-8")
    merged = merge_season_snapshot(target, {
        "retrieved_at_utc": "2026-02-01T00:00:00Z",
        "matches": [_match("m1-new", None, False, "new-row")],
    })
    match = merged["matches"][0]
    assert match["finished"] is True
    assert match["full_time_score"] == {"home": 3, "away": 0}
    assert len(match["later_incomplete_observations"]) == 1


def test_competition_report_merge_is_additive(tmp_path):
    target = tmp_path / "report.json"
    target.write_text(json.dumps({
        "provider": "p",
        "target_competition_ids": ["A", "B"],
        "competitions": {"A": {"2024": {"status": "ACQUIRED"}}},
    }), encoding="utf-8")
    merged = merge_competition_report(target, {
        "provider": "p",
        "target_competition_ids": ["A", "B"],
        "competitions": {"A": {"2025": {"status": "ACQUIRED"}}, "B": {"2025": {"status": "ACQUIRED"}}},
    })
    assert set(merged["competitions"]) == {"A", "B"}
    assert set(merged["competitions"]["A"]) == {"2024", "2025"}
    assert merged["competition_count"] == 2
    assert merged["season_count"] == 3
