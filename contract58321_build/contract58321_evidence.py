"""Contract 58321 AMD255: strict real-match evidence and consumer gate.

This module validates provenance metadata supplied by the acquisition workflow.
It does not fetch sources and cannot independently authenticate their truth.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from typing import Any

REQUIRED_CONSUMERS = {
    "native_score_core", "scoring_conceding_pathways",
    "event_player_coach_bench_runtime", "stateful_tactical_mc",
}
REQUIRED_FIELDS = {
    "fixture_identity", "team_form", "lineups_availability",
    "player_roles_minutes", "coach_tactics", "match_state_pathways",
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
    home_samples = samples.get("home_team_home", [])
    away_samples = samples.get("away_team_away", [])
    if len({x.get("match_id") for x in home_samples if x.get("match_id")}) < 5:
        raise EvidenceGateError("fewer than five distinct recent home-team home matches")
    if len({x.get("match_id") for x in away_samples if x.get("match_id")}) < 5:
        raise EvidenceGateError("fewer than five distinct recent away-team away matches")
    for side, entries in (("home_team_home", home_samples), ("away_team_away", away_samples)):
        for entry in entries:
            if entry.get("source_id") not in source_by_id or not entry.get("opponent") or entry.get("result") is None:
                raise EvidenceGateError(f"{side}: match entry lacks source/opponent/result")

    t10 = manifest.get("t10_snapshot") or {}
    captured = _dt(t10.get("captured_at"), "t10_snapshot.captured_at")
    if captured != cutoff:
        raise EvidenceGateError("T-10 snapshot must be timestamped at exactly kickoff minus ten minutes")
    if not t10.get("timezone") or not t10.get("snapshot_id"):
        raise EvidenceGateError("T-10 snapshot requires stadium timezone and snapshot_id")
    snapshot_sources = set(t10.get("source_ids", []))
    if not snapshot_sources or not snapshot_sources.issubset(source_by_id):
        raise EvidenceGateError("T-10 snapshot source references invalid")

    consumers = manifest.get("engine_consumers") or {}
    missing_consumers = REQUIRED_CONSUMERS - set(consumers)
    if missing_consumers:
        raise EvidenceGateError(f"missing four-engine evidence consumers: {sorted(missing_consumers)}")
    for consumer in REQUIRED_CONSUMERS:
        ids = consumers.get(consumer)
        if not isinstance(ids, list) or not ids or not set(ids).issubset(record_ids):
            raise EvidenceGateError(f"{consumer}: must reference valid evidence record_ids")

    return {
        "status": "EVIDENCE_METADATA_GATE_PASSED",
        "fixture": fixture,
        "kickoff_utc": kickoff.isoformat(),
        "t10_cutoff_utc": cutoff.isoformat(),
        "source_count": len(source_by_id),
        "evidence_record_count": len(record_ids),
        "home_home_sample_count": len(home_samples),
        "away_away_sample_count": len(away_samples),
        "engine_consumers": sorted(REQUIRED_CONSUMERS),
        "authentication_limit": "Metadata/provenance consistency checked; source truth and fetched payloads require external verification.",
    }