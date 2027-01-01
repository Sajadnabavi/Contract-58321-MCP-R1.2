import contract58321_evidence_acquisition as acquisition


class FakeClient:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


def _result():
    return {
        "status": "REAL_VALID_CROSSCHECKED",
        "release_to_engine": True,
        "events_complete": False,
        "primary_source_id": "openligadb:match:77:goal-events",
        "primary_payload_sha256": "a" * 64,
        "primary_provider_retrieved_at_utc": "2027-01-02T10:00:00+00:00",
        "primary_payload_hash_kind": "RAW_HTTP_RESPONSE_SHA256",
        "fixture_resolution": {
            "status": "RESOLVED_UNIQUE",
            "origin_id": "v3.football.api-sports.io",
            "lookup_payload_sha256": "b" * 64,
            "lookup_retrieved_at_utc": "2027-01-02T10:00:01+00:00",
        },
        "secondary_source_id": "api-football:fixture:99:goal-events",
        "secondary_payload_sha256": "c" * 64,
        "secondary_record_sha256": "d" * 64,
        "secondary_origin_id": "v3.football.api-sports.io",
        "secondary_provider_retrieved_at_utc": "2027-01-02T10:00:02+00:00",
    }


def test_amd386_runs_amd384_385_and_emits_secondary_source_ledger_rows(monkeypatch):
    monkeypatch.setattr(acquisition.httpx, "Client", FakeClient)
    calls = []
    def fake_crosscheck(client, **kwargs):
        calls.append(kwargs)
        return _result()
    monkeypatch.setattr(acquisition, "crosscheck_openligadb_match", fake_crosscheck)
    got = acquisition._crosscheck_openligadb_history_match(
        raw_match={"match_id": 77}, snapshot={
            "retrieved_at_utc": "2027-01-02T10:00:00+00:00",
            "payload_sha256": "a" * 64,
        }, api_key="configured-secret", api_base_url="https://v3.football.api-sports.io",
    )
    assert got["status"] == "REAL_VALID_CROSSCHECKED"
    assert got["release_to_engine"] is True
    assert got["events_complete"] is False
    assert len(got["source_ledger"]) == 2
    assert {row["provider"] for row in got["source_ledger"]} == {"API-Football"}
    assert {row["feature"] for row in got["source_ledger"]} == {"fixture_identity", "goal_events"}
    assert calls[0]["openligadb_match"]["retrieved_at_utc"] == "2027-01-02T10:00:00+00:00"


def test_amd386_without_api_key_never_claims_independent_crosscheck(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("provider must not be called without a credential")
    monkeypatch.setattr(acquisition, "crosscheck_openligadb_match", forbidden)
    got = acquisition._crosscheck_openligadb_history_match(
        raw_match={"match_id": 77}, snapshot={"retrieved_at_utc": "2027-01-02T10:00:00+00:00"},
        api_key="", api_base_url="https://v3.football.api-sports.io",
    )
    assert got["status"] == "NOT_RUN_API_FOOTBALL_CREDENTIAL_UNAVAILABLE"
    assert got["release_to_engine"] is False
    assert got["source_ledger"] == []


def test_amd386_provider_failure_is_fail_closed(monkeypatch):
    monkeypatch.setattr(acquisition.httpx, "Client", FakeClient)
    def fail(*args, **kwargs):
        raise RuntimeError("private provider detail")
    monkeypatch.setattr(acquisition, "crosscheck_openligadb_match", fail)
    got = acquisition._crosscheck_openligadb_history_match(
        raw_match={"match_id": 77}, snapshot={
            "retrieved_at_utc": "2027-01-02T10:00:00+00:00",
            "payload_sha256": "a" * 64,
        }, api_key="configured-secret", api_base_url="https://v3.football.api-sports.io",
    )
    assert got["status"] == "CROSSCHECK_FAILED_CLOSED"
    assert got["release_to_engine"] is False
    assert got["source_ledger"] == []
    assert "private provider detail" not in repr(got)

def test_amd386_attempts_openligadb_crosscheck_even_when_api_football_has_five_matches(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "configured-secret")
    monkeypatch.setenv("API_FOOTBALL_BASE_URL", "https://v3.football.api-sports.io")
    monkeypatch.setattr(acquisition.httpx, "Client", FakeClient)
    monkeypatch.setattr(
        acquisition, "_acquire_window",
        lambda *args, window_name, **kwargs: {
            "window": window_name, "selected_provider": "API-Football",
            "sample_count": 5, "matches": [], "source_ledger": [],
            "acquisition_id": f"api:{window_name}",
        },
    )
    calls = []
    def openligadb_run(*, fixture, run_label):
        calls.append((fixture, run_label))
        return {
            "status": "EXECUTED_PARTIAL_RESULTS_ONLY",
            "windows": {
                "run1_home_all_venue": {"sample_count": 1, "matches": [],
                    "source_ledger": [{"source_id": "ol:home", "payload_sha256": "a" * 64}]},
                "run1_away_all_venue": {"sample_count": 1, "matches": [],
                    "source_ledger": [{"source_id": "ol:away", "payload_sha256": "b" * 64}]},
            },
        }
    monkeypatch.setattr(acquisition, "_openligadb_run", openligadb_run)
    fixture = {
        "fixture_id": "fixture-1", "kickoff_utc": "2027-01-03T15:00:00+00:00",
        "home_team_id": 1, "away_team_id": 2,
        "home_team_name": "Home FC", "away_team_name": "Away FC",
        "league_shortcut": "bl1", "season": 2026,
    }
    got = acquisition.acquire_professional_evidence_run(fixture=fixture, run_label="RUN1")
    assert len(calls) == 1
    assert calls[0][1] == "RUN1"
    assert got["sample_target_met"] is True
    assert got["windows"]["run1_home_all_venue"]["selected_provider"] == "API-Football"
    assert got["windows"]["run1_home_all_venue"]["alternate_provider_evidence"]["provider"] == "OpenLigaDB"
