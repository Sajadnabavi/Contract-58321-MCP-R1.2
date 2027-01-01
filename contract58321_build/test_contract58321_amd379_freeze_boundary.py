import pytest
from contract58321_amd379_freeze_boundary import (
    FreezeBoundaryError, freeze_run1, validate_run2l_after_freeze,
)


def boundary():
    return freeze_run1(
        {"run1": {"probabilities": {"1": 0.4, "X": 0.3, "2": 0.3}}},
        acquisition_id="r1-acq", source_id="provider-fetch-1",
        acquired_at_utc="2027-01-02T10:00:00Z",
        frozen_at_utc="2027-01-02T10:05:00Z",
        evidence_payload={"match_ids": ["m1", "m2"]},
    )


def test_run2_must_be_acquired_after_freeze():
    validate_run2l_after_freeze(
        boundary(), acquisition_id="r2-acq", source_id="provider-fetch-2",
        acquired_at_utc="2027-01-02T10:06:00Z",
        evidence_payload={"match_ids": ["m1", "m3"]},
    )


@pytest.mark.parametrize("timestamp", [
    "2027-01-02T10:00:00Z", "2027-01-02T10:04:59Z",
])
def test_pre_freeze_or_run1_time_is_rejected(timestamp):
    with pytest.raises(FreezeBoundaryError, match="after Run1 Freeze"):
        validate_run2l_after_freeze(
            boundary(), acquisition_id="r2-acq", source_id="provider-fetch-2",
            acquired_at_utc=timestamp, evidence_payload={"matches": []},
        )


def test_reused_acquisition_or_source_is_rejected():
    with pytest.raises(FreezeBoundaryError, match="reused Run1 acquisition"):
        validate_run2l_after_freeze(
            boundary(), acquisition_id="r1-acq", source_id="provider-fetch-2",
            acquired_at_utc="2027-01-02T10:06:00Z", evidence_payload={},
        )
    with pytest.raises(FreezeBoundaryError, match="reused Run1 source"):
        validate_run2l_after_freeze(
            boundary(), acquisition_id="r2-acq", source_id="provider-fetch-1",
            acquired_at_utc="2027-01-02T10:06:00Z", evidence_payload={},
        )


def test_frozen_report_mutation_is_detected():
    frozen = boundary()
    tampered = type(frozen)(**{**frozen.__dict__, "report_json": '{"tampered":true}'})
    with pytest.raises(FreezeBoundaryError, match="hash mismatch"):
        tampered.verify()


def test_match_overlap_is_not_mistaken_for_acquisition_reuse():
    # Venue-specific Run2-L samples may legitimately contain some Run1 match IDs.
    validate_run2l_after_freeze(
        boundary(), acquisition_id="r2-acq", source_id="provider-fetch-2",
        acquired_at_utc="2027-01-02T10:06:00Z",
        evidence_payload={"match_ids": ["m1", "m2"]},
    )


def test_naive_timestamp_is_rejected():
    with pytest.raises(FreezeBoundaryError, match="timezone-aware"):
        freeze_run1({}, acquisition_id="a", source_id="s",
                    acquired_at_utc="2027-01-02T10:00:00",
                    frozen_at_utc="2027-01-02T10:05:00Z", evidence_payload={})
