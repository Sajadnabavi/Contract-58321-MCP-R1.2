"""AMD: full-spectrum integrity evidence acquisition and anomaly diagnostics.

This module deliberately does not infer match-fixing from market anomalies.
Only configured HTTPS providers are queried. Run1 and Run2-L make separate
requests and retain separate provenance. No forecast effect is authorized.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
import time
from typing import Any
from urllib.parse import urlparse

import httpx

SCHEMA_VERSION = "58321.integrity-evidence.v1"
MARKET_FAMILIES = {
    "1x2": "OUTCOME_MANIPULATION",
    "handicap": "OUTCOME_MANIPULATION",
    "total_goals": "GOAL_MANIPULATION",
    "team_goals": "GOAL_MANIPULATION",
    "btts": "GOAL_MANIPULATION",
    "clean_sheet": "GOAL_MANIPULATION",
    "correct_score": "GOAL_MANIPULATION",
    "half_goals": "GOAL_MANIPULATION",
    "cards": "EVENT_MANIPULATION",
    "penalties": "EVENT_MANIPULATION",
    "red_cards": "EVENT_MANIPULATION",
}
TIMEOUT = httpx.Timeout(8.0, connect=3.0)


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(raw.encode("utf-8")).hexdigest()


def _utc(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None or dt.utcoffset() is None:
            return None
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def load_provider_registry() -> list[dict[str, Any]]:
    """Read optional provider endpoints from AMD_INTEGRITY_PROVIDER_URLS JSON.

    Each entry: {provider,url,dependency_group,markets,auth_env?,auth_header?,
    source_type?}. URL must be HTTPS. Credentials are read from environment.
    """
    raw = os.getenv("AMD_INTEGRITY_PROVIDER_URLS", "[]")
    try:
        rows = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(rows, list):
        return []
    valid = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        provider, url = row.get("provider"), row.get("url")
        parsed = urlparse(url if isinstance(url, str) else "")
        if not isinstance(provider, str) or not provider.strip() or parsed.scheme != "https" or not parsed.hostname:
            continue
        if parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
            continue
        markets = row.get("markets", list(MARKET_FAMILIES))
        if not isinstance(markets, list):
            markets = []
        valid.append({
            "provider": provider.strip(), "url": url,
            "dependency_group": str(row.get("dependency_group") or provider).strip(),
            "markets": [m for m in markets if m in MARKET_FAMILIES],
            "auth_env": row.get("auth_env"), "auth_header": row.get("auth_header") or "Authorization",
            "source_type": row.get("source_type") or "ODDS",
        })
    return valid


def _extract_observations(payload: Any, provider: str, dependency_group: str,
                          retrieved_at: str, allowed_markets: list[str]) -> list[dict[str, Any]]:
    """Conservative recursive normalizer; unknown structures remain unparsed."""
    rows: list[dict[str, Any]] = []
    stack = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        market = node.get("market") or node.get("market_key") or node.get("market_type")
        outcome = node.get("outcome") or node.get("selection") or node.get("name")
        odds = node.get("odds") or node.get("price") or node.get("decimal_odds")
        stamp = _utc(node.get("timestamp") or node.get("updated_at") or node.get("commence_time"))
        market = str(market).lower() if market is not None else ""
        if market in allowed_markets and isinstance(outcome, (str, int, float)) and isinstance(odds, (int, float)) and not isinstance(odds, bool) and math.isfinite(float(odds)) and float(odds) > 1.0:
            volume = node.get("matched_volume") or node.get("volume") or node.get("matched")
            try:
                volume = float(volume) if volume is not None else None
                if volume is not None and (not math.isfinite(volume) or volume < 0):
                    volume = None
            except (TypeError, ValueError):
                volume = None
            rows.append({
                "provider": provider, "dependency_group": dependency_group,
                "market": market, "family": MARKET_FAMILIES[market],
                "outcome": str(outcome), "decimal_odds": float(odds),
                "implied_probability_raw": 1.0 / float(odds),
                "timestamp_utc": stamp, "matched_volume": volume,
                "currency": node.get("currency"), "source_record_hash": _digest(node),
            })
        for key, value in node.items():
            if isinstance(value, (dict, list)):
                stack.append(value)
    return rows


def _metrics(observations: list[dict[str, Any]], provider_ledger: list[dict[str, Any]]) -> dict[str, Any]:
    # Deduplicate syndication/republication by dependency group + exact market observation.
    unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in observations:
        key = (row["dependency_group"], row["market"], row["outcome"],
               row["decimal_odds"], row["timestamp_utc"], row["source_record_hash"])
        unique.setdefault(key, row)
    rows = list(unique.values())
    by_market: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_market[row["market"]].append(row)
    market_metrics = {}
    for market, group in by_market.items():
        prices = [r["decimal_odds"] for r in group]
        probs = [r["implied_probability_raw"] for r in group]
        volumes = [r["matched_volume"] for r in group if r["matched_volume"] is not None]
        dependency_count = len({r["dependency_group"] for r in group})
        time_points = len({r["timestamp_utc"] for r in group if r["timestamp_utc"]})
        # Descriptive anomaly diagnostics only; not a manipulation probability.
        dispersion = (max(probs) - min(probs)) if len(probs) > 1 else None
        market_metrics[market] = {
            "family": MARKET_FAMILIES[market], "observation_count": len(group),
            "independent_dependency_groups": dependency_count,
            "distinct_timestamps": time_points,
            "implied_probability_dispersion": round(dispersion, 8) if dispersion is not None else None,
            "max_observed_matched_volume": max(volumes) if volumes else None,
            "volume_coverage": "OBSERVED" if volumes else "UNKNOWN",
            "time_series_movement": "ASSESSABLE" if time_points >= 2 else "INSUFFICIENT_TIME_POINTS",
            "anomaly_diagnostic_status": "DESCRIPTIVE_ONLY_NOT_CALIBRATED",
        }
    statuses = [x["status"] for x in provider_ledger]
    return {
        "observation_count_raw": len(observations), "observation_count_deduplicated": len(rows),
        "markets_observed": sorted(market_metrics),
        "markets_not_observed": sorted(set(MARKET_FAMILIES) - set(market_metrics)),
        "market_metrics": market_metrics,
        "provider_success_count": statuses.count("SUCCEEDED"),
        "provider_failure_count": statuses.count("FAILED"),
        "provider_unavailable_count": statuses.count("UNAVAILABLE_AFTER_SEARCH"),
        "risk_scores": {
            "outcome_manipulation": None, "goal_manipulation": None, "event_manipulation": None,
            "status": "NOT_CALIBRATED_NO_GUILT_OR_RISK_PROBABILITY",
        },
    }


def acquire_integrity_evidence(*, fixture: dict[str, Any],
                               registry: list[dict[str, Any]] | None = None,
                               client_factory=httpx.Client) -> dict[str, Any]:
    """Independently query configured sources in Run1 and Run2-L."""
    fixture_id = str(fixture.get("fixture_id") or "UNKNOWN")
    kickoff = _utc(fixture.get("kickoff_utc"))
    providers = registry if registry is not None else load_provider_registry()
    runs: dict[str, Any] = {}
    for run_id in ("RUN1", "RUN2L"):
        ledger, observations = [], []
        for spec in providers:
            entry = {
                "run_id": run_id, "provider": spec["provider"],
                "dependency_group": spec["dependency_group"], "url": spec["url"],
                "source_type": spec.get("source_type", "ODDS"),
                "requested_at_utc": datetime.now(timezone.utc).isoformat(),
                "status": "UNAVAILABLE_AFTER_SEARCH",
            }
            headers = {}
            auth_env = spec.get("auth_env")
            if auth_env and os.getenv(str(auth_env)):
                headers[spec.get("auth_header") or "Authorization"] = os.getenv(str(auth_env))
            try:
                response = None
                for attempt in range(1, 3):
                    entry["attempts"] = attempt
                    try:
                        with client_factory(timeout=TIMEOUT, follow_redirects=False) as client:
                            response = client.get(spec["url"], headers=headers,
                                params={"fixture": fixture_id, "kickoff": kickoff or ""})
                        response.raise_for_status()
                        break
                    except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError):
                        if attempt == 2:
                            raise
                        time.sleep(0.15 * attempt)
                payload = response.json()
                if not isinstance(payload, (dict, list)):
                    raise ValueError("provider payload must be JSON object or array")
                entry.update({
                    "status": "SUCCEEDED", "http_status": response.status_code,
                    "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                    "raw_payload_sha256": sha256(response.content).hexdigest(),
                    "payload_shape": "OBJECT" if isinstance(payload, dict) else "ARRAY",
                })
                if spec.get("source_type", "ODDS") == "ODDS":
                    observations.extend(_extract_observations(
                        payload, spec["provider"], spec["dependency_group"],
                        entry["retrieved_at_utc"], spec.get("markets", [])))
                else:
                    # Official alerts are recorded as leads, never treated as proof.
                    entry["official_notice_lead"] = True
                    entry["notice_status"] = "UNVERIFIED_SOURCE_CONTENT_REQUIRES_REVIEW"
            except Exception as exc:
                entry.update({"status": "FAILED", "failure_type": type(exc).__name__,
                              "failure_reason": str(exc)[:240]})
            ledger.append(entry)
        runs[run_id] = {
            "provider_ledger": ledger,
            "observations": observations,
            "diagnostics": _metrics(observations, ledger),
            "independent_acquisition_id": _digest({
                "run": run_id, "fixture": fixture_id,
                "ledger": [(x["provider"], x["requested_at_utc"], x["status"]) for x in ledger],
            }),
        }
    return {
        "schema_version": SCHEMA_VERSION, "fixture_id": fixture_id,
        "kickoff_utc": kickoff, "status": "EXECUTED" if providers else "UNAVAILABLE_AFTER_SEARCH",
        "run1": runs["RUN1"], "run2l": runs["RUN2L"],
        "independence": {
            "separate_run_acquisitions": runs["RUN1"]["independent_acquisition_id"] != runs["RUN2L"]["independent_acquisition_id"],
            "shared_observations_reused": False,
        },
        "consumer_contract": {
            "diagnostic_parameters": "EXECUTED_WHERE_DATA_AVAILABLE",
            "numeric_forecast_effect": "NOT_AUTHORIZED_UNCALIBRATED",
            "calibration_registry": "MISSING",
            "out_of_sample_validation": "MISSING",
            "policy": "No directional probability adjustment without versioned, leakage-free, calibrated coefficients; undirected anomaly changes uncertainty only after validation.",
        },
        "limitations": [
            "Only HTTPS endpoints explicitly configured by operator are queried.",
            "Public and licensed providers may expose different markets and historical depth.",
            "Exchange matched volume is not total industry-wide betting volume.",
            "Anomaly diagnostics are not proof or probability of match manipulation.",
            "No access to confidential regulator or bookmaker monitoring systems is implied.",
        ],
    }
