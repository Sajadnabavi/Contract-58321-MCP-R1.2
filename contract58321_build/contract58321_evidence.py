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
# Core identity/form are mandatory. Player, lineup, coach and event-state
# evidence are optional inputs: if absent they remain UNKNOWN and must not
# become synthetic zeroes or prevent an otherwise valid partial forecast.
REQUIRED_FIELDS = {"fixture_identity", "team_form"}
OPTIONAL_FIELDS = {
    "lineups_availability", "player_roles_minutes",
    "coach_tactics", "match_state_pathways",
}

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

def validate_match_evidence(manifest: dict[str, Any], run_scope: str = "BOTH") -> dict[str, Any]:
    """Validate one immutable run scope or the complete four-window manifest.

    RUN1 validates only its two all-venue windows; RUN2L validates only its
    independently reacquired home-only/away-only windows. BOTH retains the
    legacy complete-manifest contract. This prevents Run1 from needing or
    seeing Run2-L evidence before its freeze/postmortem.
    """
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

    if run_scope not in {"RUN1", "RUN2L", "BOTH"}:
        raise EvidenceGateError("run_scope must be RUN1, RUN2L or BOTH")
    samples = manifest.get("recent_matches") or {}

    def validate_recent_sample(name: str, entries: Any, expected_venue: str | None = None) -> None:
        if not isinstance(entries, list) or len(entries) < 5:
            actual = len(entries) if isinstance(entries, list) else 0
            raise EvidenceGateError(
                f"{name}: requires at least five independently verified matches; "
                f"received {actual}. Window is BLOCKED/UNKNOWN; do not pad, "
                "reuse another run's sample, or release a Contract-qualified forecast"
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

    # A run sees only its own two windows. BOTH is retained for existing
    # callers that explicitly validate a complete four-window package.
    if run_scope in {"RUN1", "BOTH"}:
        validate_recent_sample("home_team_all_venue", samples.get("home_team_all_venue"))
        validate_recent_sample("away_team_all_venue", samples.get("away_team_all_venue"))
    if run_scope in {"RUN2L", "BOTH"}:
        validate_recent_sample("home_team_home", samples.get("home_team_home"), "home")
        validate_recent_sample("away_team_away", samples.get("away_team_away"), "away")

    # Exact T-10 is a qualification status, not a global kill-switch. The
    # contract permits a PARTIAL forecast when an exact immutable stadium-local
    # snapshot cannot be proven. All ordinary source records remain cutoff-gated.
    t10 = manifest.get("t10_snapshot")
    t10_status = "PARTIAL_T10_UNAVAILABLE"
    t10_reason = "No exact stadium-local T-10 snapshot supplied"
    if t10 is not None:
        captured = _dt(t10.get("captured_at"), "t10_snapshot.captured_at")
        if captured != cutoff:
            raise EvidenceGateError("supplied T-10 snapshot is mistimed; omit it and report PARTIAL rather than relabel it")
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

    sample_counts = {}
    if run_scope in {"RUN1", "BOTH"}:
        sample_counts.update({
            "run1_home_all_venue": len(samples.get("home_team_all_venue", [])),
            "run1_away_all_venue": len(samples.get("away_team_all_venue", [])),
        })
    if run_scope in {"RUN2L", "BOTH"}:
        sample_counts.update({
            "run2l_home_home": len(samples.get("home_team_home", [])),
            "run2l_away_away": len(samples.get("away_team_away", [])),
        })
    sample_target_met = bool(sample_counts) and all(count >= 5 for count in sample_counts.values())
    missing_optional_fields = sorted(OPTIONAL_FIELDS - seen_fields)
    return {
        "status": "EVIDENCE_METADATA_GATE_PASSED" if sample_target_met else "EVIDENCE_METADATA_GATE_PARTIAL_LOW_SAMPLE",
        "sample_quality": {
            "target_per_window": 5,
            "actual_counts": sample_counts,
            "status": "TARGET_MET" if sample_target_met else "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY",
            "zero_sample_policy": "UNKNOWN_NO_FORECAST",
        },
        "missing_optional_fields": missing_optional_fields,
        "optional_missing_policy": "UNKNOWN_NOT_ZERO; missing player/lineup/coach/event-state data do not block baseline execution but cannot be consumed as numeric effects.",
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
        "authentication_limit": "Metadata/provenance consistency checked; source truth and fetched payloads require external verification.",
    }