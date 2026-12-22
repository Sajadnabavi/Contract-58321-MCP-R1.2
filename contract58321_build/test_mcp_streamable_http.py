from fastapi.testclient import TestClient

import contract58321_mcp_server as server


def test_mcp_notification_returns_empty_202(monkeypatch):
    monkeypatch.setenv("CONTRACT58321_MCP_BEARER_TOKEN", "t" * 48)
    client = TestClient(server.app)

    response = client.post(
        "/mcp",
        headers={
            "Authorization": "Bearer " + "t" * 48,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )

    assert response.status_code == 202
    assert response.content == b""


def test_mcp_notification_without_id_returns_empty_202(monkeypatch):
    monkeypatch.setenv("CONTRACT58321_MCP_BEARER_TOKEN", "t" * 48)
    client = TestClient(server.app)

    response = client.post(
        "/mcp",
        headers={
            "Authorization": "Bearer " + "t" * 48,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "method": "ping"},
    )

    assert response.status_code == 202
    assert response.content == b""


def test_mcp_rejects_missing_bearer_token(monkeypatch):
    monkeypatch.delenv("CONTRACT58321_MCP_BEARER_TOKEN", raising=False)
    client = TestClient(server.app)

    response = client.post(
        "/mcp",
        headers={"Content-Type": "application/json"},
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )

    assert response.status_code == 503
    assert response.json()["error"] == "MCP authentication is not configured; service is fail-closed"
