"""AMD379: immutable Run1 freeze boundary and post-freeze Run2-L validation.

This module hardens temporal/provenance boundaries. It does not claim that
Run2-L's football matches must be disjoint from Run1: venue-specific windows
may legitimately overlap in match identity while acquisition must be fresh.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping


class FreezeBoundaryError(ValueError):
    pass


def _utc(value: str) -> datetime:
    if not isinstance(value, str):
        raise FreezeBoundaryError("timestamp must be ISO-8601")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FreezeBoundaryError("invalid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise FreezeBoundaryError("timezone-aware timestamp required")
    return parsed.astimezone(timezone.utc)


def canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise FreezeBoundaryError("freeze payload must be finite JSON data") from exc


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class FreezeBoundary:
    run1_acquisition_id: str
    run1_source_id: str
    run1_acquired_at_utc: str
    frozen_at_utc: str
    report_json: str
    report_sha256: str
    evidence_payload_sha256: str

    def verify(self) -> None:
        if sha256_text(self.report_json) != self.report_sha256:
            raise FreezeBoundaryError("Run1 frozen report hash mismatch")
        _utc(self.run1_acquired_at_utc)
        _utc(self.frozen_at_utc)
        if _utc(self.frozen_at_utc) < _utc(self.run1_acquired_at_utc):
            raise FreezeBoundaryError("freeze timestamp precedes Run1 acquisition")
        try:
            json.loads(self.report_json)
        except json.JSONDecodeError as exc:
            raise FreezeBoundaryError("frozen report is not valid JSON") from exc
        if not self.run1_acquisition_id or not self.run1_source_id:
            raise FreezeBoundaryError("Run1 provenance identity is mandatory")


def freeze_run1(report: Mapping[str, Any], *, acquisition_id: str,
                source_id: str, acquired_at_utc: str,
                frozen_at_utc: str, evidence_payload: Mapping[str, Any]) -> FreezeBoundary:
    if not isinstance(report, Mapping) or not isinstance(evidence_payload, Mapping):
        raise FreezeBoundaryError("report and evidence payload must be mappings")
    report_json = canonical_json(report)
    boundary = FreezeBoundary(
        run1_acquisition_id=acquisition_id,
        run1_source_id=source_id,
        run1_acquired_at_utc=acquired_at_utc,
        frozen_at_utc=frozen_at_utc,
        report_json=report_json,
        report_sha256=sha256_text(report_json),
        evidence_payload_sha256=sha256_text(canonical_json(evidence_payload)),
    )
    boundary.verify()
    return boundary


def validate_run2l_after_freeze(boundary: FreezeBoundary, *,
                                acquisition_id: str, source_id: str,
                                acquired_at_utc: str,
                                evidence_payload: Mapping[str, Any]) -> None:
    """Require a genuinely new acquisition initiated after immutable Freeze."""
    boundary.verify()
    if not acquisition_id or not source_id:
        raise FreezeBoundaryError("Run2-L acquisition/source identity is mandatory")
    if acquisition_id == boundary.run1_acquisition_id:
        raise FreezeBoundaryError("Run2-L reused Run1 acquisition identity")
    if source_id == boundary.run1_source_id:
        raise FreezeBoundaryError("Run2-L reused Run1 source identity")
    acquired = _utc(acquired_at_utc)
    if acquired <= _utc(boundary.frozen_at_utc):
        raise FreezeBoundaryError("Run2-L evidence was not acquired after Run1 Freeze")
    if not isinstance(evidence_payload, Mapping):
        raise FreezeBoundaryError("Run2-L evidence payload must be a mapping")
    canonical_json(evidence_payload)
