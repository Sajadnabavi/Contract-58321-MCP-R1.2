from datetime import datetime, timezone
import httpx

from contract58321_fixture_discovery import discover_fixture_by_names


def _transport():
    def handler(request):
        path = request.url.path
        params = dict(request.url.params)
        if path.endswith("/teams"):
            name = params["search"]
            ident = 10 if name == "Home FC" else 20
            return httpx.Response(200, json={"errors": [], "response": [
                {"team": {"id": ident, "name": name, "country": "Testland", "code": None}}
            ]})
        if path.endswith("/fixtures"):
            ident = int(params["team"])
            opponent = 20 if ident == 10 else 10
            home_id, away_id = (10, 20)
            fixture = {
                "fixture": {"id": 900, "date": "2027-01-02T18:00:00+00:00",
                            "status": {"short": "NS"}, "venue": {"name": "Test Ground"}},
                "teams": {"home": {"id": home_id, "name": "Home FC"},
                          "away": {"id": away_id, "name": "Away FC"}},
                "league": {"id": 99, "name": "Test League", "season": 2026},
            }
            return httpx.Response(200, json={"errors": [], "response": [fixture]})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def test_discovers_only_fixture_returned_by_both_team_queries():
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    with httpx.Client(transport=_transport()) as client:
        result = discover_fixture_by_names(
            "Home FC", "Away FC", api_key="test-key", client=client,
            now_utc=now, timezone_name="Europe/Amsterdam")
    assert result["status"] == "FIXTURE_DISCOVERED"
    assert result["fixture"]["fixture_id"] == 900
    assert result["fixture"]["home"]["id"] == 10
    assert result["fixture"]["away"]["id"] == 20
    assert len(result["source_ledger"]) == 4
    assert all(len(x["payload_sha256"]) == 64 for x in result["source_ledger"])


def test_missing_key_returns_unknown_without_network():
    result = discover_fixture_by_names("Home FC", "Away FC", api_key="")
    assert result["status"] == "UNKNOWN_PROVIDER_CREDENTIAL_MISSING"
    assert result["fixture"] is None


def test_rejects_naive_clock_and_same_team_names():
    try:
        discover_fixture_by_names("Home FC", "Home FC", api_key="x")
    except ValueError:
        pass
    else:
        raise AssertionError("same team must be rejected")
    try:
        discover_fixture_by_names("Home FC", "Away FC", api_key="x",
                                  now_utc=datetime(2026, 12, 28))
    except ValueError:
        pass
    else:
        raise AssertionError("naive now must be rejected")
