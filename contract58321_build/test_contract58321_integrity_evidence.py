import json

import contract58321_integrity_evidence as integrity


class FakeResponse:
    status_code = 200
    content = b'{"markets":[{"market":"total_goals","outcome":"over_2.5","odds":1.9,"timestamp":"2026-12-29T10:00:00Z","matched_volume":1200},{"market":"1x2","outcome":"home","odds":2.1,"timestamp":"2026-12-29T10:00:00Z"}]}'

    def raise_for_status(self):
        return None

    def json(self):
        return json.loads(self.content)


class FakeClient:
    calls = []

    def __init__(self, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, headers=None, params=None):
        self.calls.append((url, params))
        return FakeResponse()


def test_independent_run_acquisition_and_diagnostics_without_forecast_effect():
    FakeClient.calls = []
    result = integrity.acquire_integrity_evidence(
        fixture={"fixture_id": "match-1", "kickoff_utc": "2026-12-29T19:00:00Z"},
        registry=[{
            "provider": "test-provider", "url": "https://provider.example/odds",
            "dependency_group": "exchange-a", "markets": ["1x2", "total_goals"],
            "source_type": "ODDS",
        }],
        client_factory=FakeClient,
    )
    assert result["status"] == "EXECUTED"
    assert result["independence"]["separate_run_acquisitions"] is True
    assert result["independence"]["shared_observations_reused"] is False
    assert len(FakeClient.calls) == 2
    assert "total_goals" in result["run1"]["diagnostics"]["markets_observed"]
    assert result["run1"]["diagnostics"]["market_metrics"]["total_goals"]["max_observed_matched_volume"] == 1200
    assert result["consumer_contract"]["numeric_forecast_effect"] == "NOT_AUTHORIZED_UNCALIBRATED"
    assert result["run1"]["diagnostics"]["risk_scores"]["status"].startswith("NOT_CALIBRATED")


def test_missing_provider_is_unknown_not_clean_market():
    result = integrity.acquire_integrity_evidence(
        fixture={"fixture_id": "match-2", "kickoff_utc": "2026-12-29T19:00:00Z"},
        registry=[],
        client_factory=FakeClient,
    )
    assert result["status"] == "UNAVAILABLE_AFTER_SEARCH"
    assert result["run1"]["diagnostics"]["markets_not_observed"]
    assert result["run1"]["diagnostics"]["risk_scores"]["outcome_manipulation"] is None


def test_provider_registry_rejects_non_https_and_unknown_markets(monkeypatch):
    monkeypatch.setenv("AMD_INTEGRITY_PROVIDER_URLS", json.dumps([
        {"provider": "bad", "url": "http://insecure.example", "markets": ["1x2"]},
        {"provider": "good", "url": "https://secure.example", "markets": ["unknown", "btts"]},
    ]))
    rows = integrity.load_provider_registry()
    assert len(rows) == 1
    assert rows[0]["provider"] == "good"
    assert rows[0]["markets"] == ["btts"]


def test_dependency_groups_prevent_republication_double_count():
    ledger = [{"status": "SUCCEEDED"}, {"status": "SUCCEEDED"}]
    row = {
        "dependency_group": "same-origin", "market": "1x2", "outcome": "home",
        "decimal_odds": 2.0, "timestamp_utc": "2026-12-29T10:00:00+00:00",
        "source_record_hash": "same-hash", "implied_probability_raw": 0.5,
        "matched_volume": None, "provider": "mirror",
    }
    metrics = integrity._metrics([row, dict(row, provider="republisher")], ledger)
    assert metrics["observation_count_raw"] == 2
    assert metrics["observation_count_deduplicated"] == 1
