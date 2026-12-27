"""Additive-only merge helpers for historical evidence snapshots."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


def _identity(match: Mapping[str, Any], fallback: str) -> str:
    competition_id = match.get("competition_id")
    home = match.get("home_team")
    away = match.get("away_team")
    home_id = home.get("id") if isinstance(home, Mapping) else home
    away_id = away.get("id") if isinstance(away, Mapping) else away
    kickoff = str(match.get("kickoff") or "")
    match_date = str(match.get("match_date") or kickoff[:10])
    stage = str(match.get("stage") or match.get("round") or match.get("matchday") or "")
    if competition_id and match_date and home_id is not None and away_id is not None:
        instant = match_date if match.get("kickoff_precision") == "DATE_ONLY" else kickoff
        return f"{competition_id}|{instant}|{home_id}|{away_id}|{stage}"
    return fallback


def _revision_record(match: Mapping[str, Any], observed_at: str | None) -> dict[str, Any]:
    return {
        "match_id": match.get("match_id"),
        "observed_at_utc": observed_at,
        "source_provider": match.get("source_provider"),
        "source_file_sha256": match.get("source_file_sha256"),
        "source_row_sha256": match.get("source_row_sha256"),
        "finished": match.get("finished"),
        "full_time_score": match.get("full_time_score"),
        "half_time_score": match.get("half_time_score"),
    }


def merge_season_snapshot(target: Path, incoming: dict[str, Any]) -> dict[str, Any]:
    """Merge a refreshed provider snapshot without deleting previously seen matches."""
    old: dict[str, Any] = {}
    if target.exists():
        try:
            old = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}

    old_matches = old.get("matches", []) if isinstance(old.get("matches"), list) else []
    new_matches = incoming.get("matches", []) if isinstance(incoming.get("matches"), list) else []
    merged: dict[str, dict[str, Any]] = {}
    for index, match in enumerate(old_matches):
        if not isinstance(match, dict):
            continue
        fallback = str(match.get("match_id") or f"legacy:{index}")
        identity = _identity(match, fallback)
        merged[identity] = dict(match)

    incoming_ids = set()
    updated_existing_rows = 0
    conflicting_score_updates = 0
    observed_at = str(incoming.get("retrieved_at_utc") or "")
    for index, new_match in enumerate(new_matches):
        if not isinstance(new_match, dict):
            continue
        fallback = str(new_match.get("match_id") or f"incoming:{index}")
        identity = _identity(new_match, fallback)
        incoming_ids.add(identity)
        prior = merged.get(identity)
        if prior is None:
            merged[identity] = dict(new_match)
            continue

        old_score = prior.get("full_time_score")
        new_score = new_match.get("full_time_score")
        old_finished = bool(prior.get("finished")) and isinstance(old_score, dict)
        new_finished = bool(new_match.get("finished")) and isinstance(new_score, dict)
        changed = (
            prior.get("source_row_sha256") != new_match.get("source_row_sha256")
            or old_score != new_score
            or old_finished != new_finished
        )
        if changed:
            updated_existing_rows += 1
            revisions = list(prior.get("source_revisions", []))
            revisions.append(_revision_record(prior, str(old.get("retrieved_at_utc") or "")))
            if old_finished and not new_finished:
                kept = dict(prior)
                observations = list(kept.get("later_incomplete_observations", []))
                observations.append(_revision_record(new_match, observed_at))
                kept["later_incomplete_observations"] = observations
                kept["source_revisions"] = revisions
                merged[identity] = kept
                continue
            if old_finished and new_finished and old_score != new_score:
                conflicting_score_updates += 1
            replacement = dict(new_match)
            replacement["source_revisions"] = revisions
            merged[identity] = replacement

    preserved_old_rows = len(set(merged) - incoming_ids)
    merged_payload = {**old, **incoming}
    merged_payload["matches"] = sorted(
        merged.values(),
        key=lambda match: (
            str(match.get("match_date") or match.get("kickoff") or ""),
            str(match.get("match_id") or ""),
        ),
    )
    merged_payload["snapshot_match_count"] = len(new_matches)
    merged_payload["match_count"] = len(merged_payload["matches"])
    merged_payload["preserved_older_rows"] = preserved_old_rows
    merged_payload["updated_existing_rows"] = updated_existing_rows
    merged_payload["conflicting_score_updates"] = conflicting_score_updates
    history = list(old.get("snapshot_history", []))
    old_sha = old.get("source_file_sha256")
    new_sha = incoming.get("source_file_sha256")
    if old_sha and old_sha != new_sha:
        history.append({
            "retrieved_at_utc": old.get("retrieved_at_utc"),
            "source_file_sha256": old_sha,
            "match_count": len(old_matches),
        })
    merged_payload["snapshot_history"] = history
    return merged_payload


def merge_competition_report(report_path: Path, incoming: dict[str, Any]) -> dict[str, Any]:
    """Preserve previously acquired competition-season report entries additively."""
    old: dict[str, Any] = {}
    if report_path.exists():
        try:
            old = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}

    merged_competitions = {
        competition_id: dict(seasons)
        for competition_id, seasons in (old.get("competitions", {}) or {}).items()
    }
    for competition_id, seasons in (incoming.get("competitions", {}) or {}).items():
        merged_competitions.setdefault(competition_id, {}).update(seasons)

    result = {**old, **incoming}
    result["competitions"] = merged_competitions
    result["competition_count"] = len(merged_competitions)
    result["season_count"] = sum(len(seasons) for seasons in merged_competitions.values())
    for field in ("acquired_paths", "skipped_due_to_other_source", "source_competition_labels", "covered_by_other_sources"):
        if field in old or field in incoming:
            unique = {}
            for row in list(old.get(field, [])) + list(incoming.get(field, [])):
                key = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
                unique[key] = row
            result[field] = list(unique.values())
    if "source_errors" in old or "source_errors" in incoming:
        unique_errors = {}
        for row in list(old.get("source_errors", [])) + list(incoming.get("source_errors", [])):
            key = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
            unique_errors[key] = row
        result["source_errors"] = list(unique_errors.values())
    target_ids = incoming.get("target_competition_ids") or old.get("target_competition_ids")
    if target_ids:
        result["target_competition_ids"] = sorted(set(target_ids))
        covered_elsewhere = set(result.get("covered_by_other_sources", []))
        result["unmapped_target_competition_ids"] = sorted(
            set(target_ids) - set(merged_competitions) - covered_elsewhere
        )
    return result


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
