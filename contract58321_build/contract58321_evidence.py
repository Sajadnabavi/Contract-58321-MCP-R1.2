"""Contract 58321 AMD255: strict real-match evidence and consumer gate.

This module validates provenance metadata supplied by the acquisition workflow.
It does not fetch sources and cannot independently authenticate their truth.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re

HASH_RE = re.compile(r"^[0-9a-f]{64}$")
REQUIRED_CONSUMERS = {
    "native_score_core", "scoring_conceding_pathways",
    "event_player_coach_bench_runtime", "stateful_tactical_mc",
}
# A forecast cannot be released unless every contract context domain is
# represented by traceable evidence and consumed downstream. Missing domains
# remain UNKNOWN during acquisition/recovery; they are never silently zeroed.
MANDATORY_CONTEXT_FIELDS = {
    "lineups_availability", "player_roles_minutes",
    "coach_tactics", "match_state_pathways",
}
REQUIRED_FIELDS = {"fixture_identity", "team_form"} | MANDATORY_CONTEXT_FIELDS

class EvidenceGateError(ValueError):
    pass

def _dt(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise EvidenceGateError(f"{field}: missing timezone-aware ISO-8601 timestamp")
    try:
        out = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EvidenceGateError(f"{field}: invalid ISO-8601 timestamp") from exc
    if out.tzinfo is None or out.utcoffset() is None:
        raise EvidenceGateError(f"{field}: timezone offset required")
    return out.astimezone(timezone.utc)

def validate_match_evidence(manifest: dict[str, Any]) -> dict[str, Any]:
    """Fail closed unless required real-match evidence/provenance is represented."""
    if not isinstance(manifest, dict) or manifest.get("mode") != "REAL_MATCH":
        raise EvidenceGateError("manifest mode must be REAL_MATCH; synthetic fixtures cannot pass")
    fixture = manifest.get("fixture") or {}
    if not all(str(fixture.get(k, "")).strip() for k in ("home", "away", "competition", "venue")):
        raise EvidenceGateError("fixture identity incomplete")
    kickoff = _dt(fixture.get("kickoff_utc"), "fixture.kickoff_utc")
    cutoff = kickoff - timedelta(minutes=10)

    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        raise EvidenceGateError("no source ledger")
    source_by_id = {}
    for i, source in enumerate(sources):
        sid = str(source.get("source_id", "")).strip()
        if not sid or sid in source_by_id:
            raise EvidenceGateError(f"sources[{i}]: missing/duplicate source_id")
        url = str(source.get("url", ""))
        if not url.startswith(("https://", "http://")):
            raise EvidenceGateError(f"source {sid}: verifiable URL required")
        # Reserved/example domains are documentation placeholders, never live evidence.
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").lower()
        if (host.endswith((".example", ".invalid", ".test")) or host in {"example.com", "example.org", "example.net", "localhost"}):
            raise EvidenceGateError(f"source {sid}: reserved/example host cannot authenticate real-match evidence")
        retrieved = _dt(source.get("retrieved_at"), f"source {sid}.retrieved_at")
        published = _dt(source.get("published_at"), f"source {sid}.published_at")
        if retrieved > cutoff or published > cutoff:
            raise EvidenceGateError(f"source {sid}: post-T-10 information is ineligible")
        if not source.get("identity") or not source.get("definition") or not source.get("unit"):
            raise EvidenceGateError(f"source {sid}: identity, definition and unit required")
        if not HASH_RE.fullmatch(str(source.get("payload_sha256", ""))):
            raise EvidenceGateError(f"source {sid}: raw payload SHA-256 is required")
        source_by_id[sid] = source

    records = manifest.get("evidence_records")
    if not isinstance(records, list) or not records:
        raise EvidenceGateError("no evidence records")
    seen_fields = set()
    record_ids = set()
    for i, record in enumerate(records):
        rid = str(record.get("record_id", "")).strip()
        if not rid or rid in record_ids:
            raise EvidenceGateError(f"evidence_records[{i}]: missing/duplicate record_id")
        record_ids.add(rid)
        sid = record.get("source_id")
        if sid not in source_by_id:
            raise EvidenceGateError(f"record {rid}: unknown source_id")
        status = record.get("status")
        if status not in {"REAL", "VERIFIED_DERIVED", "ESTIMATED_VALID"}:
            raise EvidenceGateError(f"record {rid}: only REAL/VERIFIED_DERIVED/ESTIMATED_VALID evidence can pass")
        if record.get("value") is None or not str(record.get("consumer", "")).strip():
            raise EvidenceGateError(f"record {rid}: value and consumer required")
        if status == "ESTIMATED_VALID":
            estimate = record.get("estimate") or {}
            required_estimate = ("method", "sample_size", "evidence_record_ids", "uncertainty", "validation")
            if any(k not in estimate or estimate[k] in (None, "", [], {}) for k in required_estimate):
                raise EvidenceGateError(f"record {rid}: estimated input lacks method/sample/evidence/uncertainty/validation")
            if not isinstance(estimate["sample_size"], int) or estimate["sample_size"] < 1:
                raise EvidenceGateError(f"record {rid}: estimate sample_size must be positive integer")
            if not isinstance(estimate["evidence_record_ids"], list) or not estimate["evidence_record_ids"]:
                raise EvidenceGateError(f"record {rid}: estimate must reference real evidence records")
            validation = estimate["validation"]
            if not isinstance(validation, dict) or validation.get("passed") is not True:
                raise EvidenceGateError(f"record {rid}: estimate validation has not passed")
            if not isinstance(estimate["uncertainty"], (int, float, dict)):
                raise EvidenceGateError(f"record {rid}: uncertainty must be numeric or structured")
        seen_fields.add(record.get("field"))
    for record in records:
        if record.get("status") == "ESTIMATED_VALID":
            refs = record["estimate"]["evidence_record_ids"]
            if any(ref not in record_ids or ref == record.get("record_id") for ref in refs):
                raise EvidenceGateError(f"record {record['record_id']}: estimate evidence references must resolve to other records")
            if any(next(r for r in records if r.get("record_id") == ref).get("status") not in {"REAL", "VERIFIED_DERIVED"} for ref in refs):
                raise EvidenceGateError(f"record {record['record_id']}: estimate base evidence must be REAL/VERIFIED_DERIVED")
    missing = REQUIRED_FIELDS - seen_fields
    if missing:
        raise EvidenceGateError(f"missing required evidence fields: {sorted(missing)}")

    samples = manifest.get("recent_matches") or {}

    # Require explicit acquisition-lineage metadata. This validator cannot
    # authenticate caller-supplied IDs; server-side lifecycle state must do that.
    # Four API requests require distinct IDs; the results-only fallback requires
    # two separately fetched snapshots and may never replay a cached Run1 snapshot.
    independence = manifest.get("run_independence")
    if not isinstance(independence, dict) or independence.get("run2l_not_derived_from_run1") is not True:
        raise EvidenceGateError("Run1/Run2-L independence after Run1 freeze is not proven")
    acquisition_ids = independence.get("acquisition_ids")
    required_acquisition_keys = (
        "run1_home_all_venue", "run1_away_all_venue",
        "run2l_home_home", "run2l_away_away",
    )
    if not isinstance(acquisition_ids, dict) or any(
        not isinstance(acquisition_ids.get(key), str) or not acquisition_ids[key].strip()
        for key in required_acquisition_keys
    ):
        raise EvidenceGateError("four acquisition IDs are required to prove Run1/Run2-L independence")
    run1_ids = {acquisition_ids[key] for key in required_acquisition_keys[:2]}
    run2l_ids = {acquisition_ids[key] for key in required_acquisition_keys[2:]}
    all_acquisition_ids = run1_ids | run2l_ids
    independence_status = independence.get("status")
    api_four_request_proof = (
        independence_status == "FOUR_SEPARATE_API_HISTORY_REQUESTS_VERIFIED"
        and len(all_acquisition_ids) == 4
    )
    two_fresh_snapshot_proof = (
        independence_status == "TWO_FRESH_OPENLIGADB_RUN_SNAPSHOTS_VERIFIED"
        and independence.get("fallback_run_snapshots_separate") is True
        and independence.get("cached_snapshot_replay_used") is False
        and len(run1_ids) == 1 and len(run2l_ids) == 1
        and run1_ids.isdisjoint(run2l_ids)
    )
    if not (api_four_request_proof or two_fresh_snapshot_proof):
        raise EvidenceGateError("Run1/Run2-L acquisition independence or fresh snapshot proof failed")

    def validate_recent_sample(name: str, entries: Any, expected_venue: str | None = None) -> None:
        if not isinstance(entries, list) or len(entries) < 5:
            actual = len(entries) if isinstance(entries, list) else 0
            raise EvidenceGateError(
                f"{name}: requires at least five verified distinct matches; found {actual}; forecast execution blocked"
            )
        ids, dates = [], []
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise EvidenceGateError(f"{name}[{index}]: match record must be an object")
            match_id = str(entry.get("match_id", "")).strip()
            if not match_id or match_id in ids:
                raise EvidenceGateError(f"{name}: match IDs must be present and distinct")
            ids.append(match_id)
            source_id = entry.get("source_id")
            if source_id not in source_by_id or not str(entry.get("opponent", "")).strip():
                raise EvidenceGateError(f"{name}:{match_id}: source/opponent identity is missing")
            if entry.get("result") not in {"W", "D", "L"}:
                raise EvidenceGateError(f"{name}:{match_id}: result must be W/D/L")
            venue = entry.get("venue")
            if venue not in {"home", "away"} or (expected_venue and venue != expected_venue):
                raise EvidenceGateError(f"{name}:{match_id}: venue does not match the sample definition")
            match_date = _dt(entry.get("date") or entry.get("kickoff_utc"), f"{name}:{match_id}.date")
            if match_date >= kickoff:
                raise EvidenceGateError(f"{name}:{match_id}: match must precede the target fixture")
            dates.append(match_date)
        if dates != sorted(dates, reverse=True):
            raise EvidenceGateError(f"{name}: records must be ordered newest-first")

    # At least five verified records are mandatory in every independent window.
    # Run2-L is venue-specific; no partial window may enter forecast execution.
    validate_recent_sample("home_team_all_venue", samples.get("home_team_all_venue"))
    validate_recent_sample("away_team_all_venue", samples.get("away_team_all_venue"))
    validate_recent_sample("home_team_home", samples.get("home_team_home"), "home")
    validate_recent_sample("away_team_away", samples.get("away_team_away"), "away")

    # Exact immutable stadium-local T-10 is a hard release prerequisite.
    # Absence is an aborted forecast execution, never a partial prediction.
    t10 = manifest.get("t10_snapshot")
    if not isinstance(t10, dict):
        raise EvidenceGateError("exact stadium-local T-10 snapshot is mandatory; forecast execution blocked")
    captured = _dt(t10.get("captured_at"), "t10_snapshot.captured_at")
    if captured != cutoff:
        raise EvidenceGateError("supplied T-10 snapshot is mistimed; forecast execution blocked")
    timezone_name = str(t10.get("timezone", "")).strip()
    if not timezone_name or not t10.get("snapshot_id"):
        raise EvidenceGateError("supplied T-10 snapshot requires stadium timezone and snapshot_id")
    try:
        stadium_zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise EvidenceGateError("T-10 stadium timezone must be a valid IANA timezone") from exc
    local_text = t10.get("captured_at_local")
    local_captured = _dt(local_text, "t10_snapshot.captured_at_local")
    expected_local = cutoff.astimezone(stadium_zone)
    parsed_local = datetime.fromisoformat(str(local_text).replace("Z", "+00:00"))
    if (local_captured != cutoff
            or parsed_local.replace(tzinfo=None) != expected_local.replace(tzinfo=None)
            or parsed_local.utcoffset() != expected_local.utcoffset()):
        raise EvidenceGateError("T-10 local timestamp/offset does not match kickoff minus ten minutes in the stadium timezone")
    snapshot_sources = set(t10.get("source_ids", []))
    if not snapshot_sources or not snapshot_sources.issubset(source_by_id):
        raise EvidenceGateError("T-10 snapshot source references invalid")
    snapshot_hashes = t10.get("payload_sha256")
    expected_hashes = {source_by_id[sid]["payload_sha256"] for sid in snapshot_sources}
    if not isinstance(snapshot_hashes, list) or not snapshot_hashes or not all(HASH_RE.fullmatch(str(x)) for x in snapshot_hashes):
        raise EvidenceGateError("T-10 snapshot must retain raw payload SHA-256 values")
    if set(snapshot_hashes) != expected_hashes:
        raise EvidenceGateError("T-10 snapshot payload hashes do not match its source ledger entries")
    t10_status = "VERIFIED_EXACT_T10"
    t10_reason = None

    consumers = manifest.get("engine_consumers") or {}
    missing_consumers = REQUIRED_CONSUMERS - set(consumers)
    if missing_consumers:
        raise EvidenceGateError(f"missing four-engine evidence consumers: {sorted(missing_consumers)}")
    for consumer in REQUIRED_CONSUMERS:
        ids = consumers.get(consumer)
        if not isinstance(ids, list) or not ids or not set(ids).issubset(record_ids):
            raise EvidenceGateError(f"{consumer}: must reference valid evidence record_ids")

    sample_counts = {
        "run1_home_all_venue": len(samples.get("home_team_all_venue", [])),
        "run1_away_all_venue": len(samples.get("away_team_all_venue", [])),
        "run2l_home_home": len(samples.get("home_team_home", [])),
        "run2l_away_away": len(samples.get("away_team_away", [])),
    }
    sample_target_met = all(count >= 5 for count in sample_counts.values())
    missing_optional_fields = sorted(MANDATORY_CONTEXT_FIELDS - seen_fields)
    if not sample_target_met:
        raise EvidenceGateError("all four independent sample windows require at least five verified matches")
    if missing_optional_fields:
        raise EvidenceGateError(f"missing mandatory context evidence fields: {missing_optional_fields}")
    return {
        "status": "EVIDENCE_METADATA_GATE_PASSED",
        "sample_quality": {
            "minimum_per_window": 5,
            "actual_counts": sample_counts,
            "status": "TARGET_MET",
            "zero_or_subfive_sample_policy": "UNKNOWN_NO_FORECAST",
        },
        "missing_mandatory_context_fields": [],
        "missing_optional_fields": [],
        "optional_missing_policy": "No mandatory context field may be omitted at forecast release; UNKNOWN is not converted to zero.",
        "fixture": fixture,
        "kickoff_utc": kickoff.isoformat(),
        "t10_cutoff_utc": cutoff.isoformat(),
        "t10_status": t10_status,
        "t10_reason": t10_reason,
        "source_count": len(source_by_id),
        "evidence_record_count": len(record_ids),
        "run1_home_all_venue_sample_count": len(samples.get("home_team_all_venue", [])),
        "run1_away_all_venue_sample_count": len(samples.get("away_team_all_venue", [])),
        "run2l_home_home_sample_count": len(samples.get("home_team_home", [])),
        "run2l_away_away_sample_count": len(samples.get("away_team_away", [])),
        "engine_consumers": sorted(REQUIRED_CONSUMERS),
        "run_independence_status": "CALLER_SUPPLIED_METADATA_ONLY_NOT_SERVER_AUTHENTICATED",
        "authentication_limit": "Metadata/provenance consistency checked; source truth, acquisition order and fetched payloads require server-authenticated lifecycle verification.",
    }