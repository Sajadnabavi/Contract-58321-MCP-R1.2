import pytest

from contract58321_mcp_lifecycle import (
    LifecycleRequestError, acquire_one_run, _validate_run1_attestation,
)

FIXTURE = {
    "fixture_id": "12345", "kickoff_utc": "2027-01-10T18:00:00Z",
    "home_team_id": 10, "away_team_id": 20,
}
DOMAINS = [
    "scoring_pathways", "conceding_pathways", "opponent_response",
    "lineups_availability", "player_roles_minutes", "home_away_context",
    "score_state_transitions", "set_pieces", "keeper_finishing_variance",
    "source_conflicts", "model_uncertainty",
]
FREEZE = {
    "selected_class": "X", "payload_sha256": "a" * 64,
    "server_run_id": "run1-server", "model_version": "m1",
    "acquisition_id": "acq1", "analysis_id": "analysis1",
}
POSTMORTEM = {
    "postmortem_id": "pm1",
    "hypotheses": [{"domain": d, "status": "UNKNOWN"} for d in DOMAINS],
}


def test_run2l_rejects_missing_run1_freeze_and_postmortem():
    with pytest.raises(LifecycleRequestError, match="requires both"):
        _validate_run1_attestation(None, None)


def test_run2l_requires_all_postmortem_domains():
    bad = {"postmortem_id": "pm", "hypotheses": [{"domain": "model_uncertainty", "status": "UNKNOWN"}]}
    with pytest.raises(LifecycleRequestError, match="missing mandatory"):
        _validate_run1_attestation(FREEZE, bad)


def test_run2l_rejects_invalid_hash():
    bad = {**FREEZE, "payload_sha256": "not-a-hash"}
    with pytest.raises(LifecycleRequestError, match="SHA-256"):
        _validate_run1_attestation(bad, POSTMORTEM)


def test_run2l_blocks_caller_supplied_attestation_before_provider_call(monkeypatch):
    def forbidden_provider_call(**kwargs):
        raise AssertionError("provider must not be called for caller-attested RUN2L")
    monkeypatch.setattr("contract58321_mcp_lifecycle.acquire_professional_evidence_run",
                        forbidden_provider_call)
    with pytest.raises(LifecycleRequestError, match="server-authenticated"):
        acquire_one_run(fixture=FIXTURE, run_label="RUN2L",
                        run1_freeze=FREEZE, run1_postmortem=POSTMORTEM)


def test_run1_rejects_prior_run_attestation():
    with pytest.raises(LifecycleRequestError, match="must start without"):
        acquire_one_run(fixture=FIXTURE, run_label="RUN1",
                        run1_freeze=FREEZE, run1_postmortem=POSTMORTEM)


def test_invalid_fixture_rejected_before_provider_call():
    with pytest.raises(LifecycleRequestError, match="distinct"):
        acquire_one_run(fixture={**FIXTURE, "away_team_id": 10}, run_label="RUN1")


def test_unknown_run_label_rejected():
    with pytest.raises(LifecycleRequestError, match="RUN1 or RUN2L"):
        acquire_one_run(fixture=FIXTURE, run_label="BOTH")
