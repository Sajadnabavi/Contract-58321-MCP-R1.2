"""Optional football-data.org v4 adapter for provenance-aware 90-minute form.

Results-only provider. Four separate calls are required by the AMD257 caller:
Run1 home/away all-venue and independently reacquired Run2-L home/away venue
windows. This adapter never supplies xG, shot events, lineups, player minutes,
injuries or coach/tactical facts.
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from typing import Any

BASE = "https://api.football-data.org/v4"


class ProviderError(RuntimeError):
    def __init__(self, message: str, *, retry_after_seconds: int | None = None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def _utc(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("kickoff/date must be timezone-aware ISO-8601") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("kickoff/date must include timezone")
    return dt.astimezone(timezone.utc)


def _get(url: str, token: str, timeout: int = 20):
    req = urllib.request.Request(
        url, headers={"X-Auth-Token": token, "User-Agent": "Contract58321/0.2"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.status != 200:
                raise ProviderError(f"provider HTTP {response.status}")
            raw = response.read()
            # Capture only after the complete body has arrived.
            retrieved_at = datetime.now(timezone.utc)
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
                raise ProviderError("football-data.org returned an invalid matches envelope")
            return payload, retrieved_at
    except urllib.error.HTTPError as exc:
        retry_after = None
        if exc.code == 429:
            try:
                retry_after = max(1, int(exc.headers.get("Retry-After", "5")))
            except (TypeError, ValueError, AttributeError):
                retry_after = 10
        raise ProviderError(
            f"football-data.org HTTP {exc.code}; check token, plan and rate limit",
            retry_after_seconds=retry_after,
        ) from exc
    except urllib.error.URLError as exc:
        raise ProviderError(f"football-data.org network error: {exc.reason}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderError("football-data.org returned invalid JSON") from exc


def fetch_team_matches(
    team_id: int,
    kickoff_utc: str,
    *,
    token: str | None = None,
    limit: int = 50,
):
    token = (token or os.getenv("FOOTBALL_DATA_TOKEN", "")).strip()
    if not token:
        raise ProviderError("FOOTBALL_DATA_TOKEN is not configured")
    if not isinstance(team_id, int) or isinstance(team_id, bool) or team_id < 1:
        raise ValueError("team_id must be a positive integer")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 10 <= limit <= 100:
        raise ValueError("limit must be between 10 and 100")

    kickoff = _utc(kickoff_utc)
    cutoff = kickoff - timedelta(minutes=10)
    url = f"{BASE}/teams/{team_id}/matches?status=FINISHED&limit={limit}"
    payload, retrieved = _get(url, token)
    raw_digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    if retrieved.tzinfo is None or retrieved.utcoffset() is None:
        raise ProviderError("provider response completion timestamp must be timezone-aware")
    retrieved = retrieved.astimezone(timezone.utc)
    if retrieved > cutoff:
        raise ProviderError(
            "completed acquisition is later than fixture T-10 cutoff; post-cutoff response blocked"
        )

    acquisition_fingerprint = hashlib.sha256(
        f"{team_id}|{raw_digest}|{retrieved.isoformat()}".encode("utf-8")
    ).hexdigest()[:16]
    source_id = f"football-data-team-{team_id}-{acquisition_fingerprint}"
    rows: list[dict[str, Any]] = []
    rejected = {"non_regular_duration": 0, "missing_or_invalid_score": 0,
                "after_cutoff_or_bad_date": 0, "identity_mismatch": 0}
    for match in payload["matches"]:
        if not isinstance(match, dict):
            continue
        if match.get("status") != "FINISHED":
            continue
        try:
            played = _utc(match["utcDate"])
        except (KeyError, TypeError, ValueError):
            rejected["after_cutoff_or_bad_date"] += 1
            continue
        if played >= cutoff:
            rejected["after_cutoff_or_bad_date"] += 1
            continue

        score_obj = match.get("score") or {}
        # Contract 58321 is 90 minutes plus stoppage only. Never accept AET/PEN.
        if score_obj.get("duration") != "REGULAR":
            rejected["non_regular_duration"] += 1
            continue
        full_time = score_obj.get("fullTime") or {}
        hg = full_time.get("home", full_time.get("homeTeam"))
        ag = full_time.get("away", full_time.get("awayTeam"))
        if (not isinstance(hg, int) or isinstance(hg, bool) or hg < 0
                or not isinstance(ag, int) or isinstance(ag, bool) or ag < 0):
            rejected["missing_or_invalid_score"] += 1
            continue

        home = match.get("homeTeam") or {}
        away = match.get("awayTeam") or {}
        if not isinstance(home, dict) or not isinstance(away, dict):
            rejected["identity_mismatch"] += 1
            continue
        if home.get("id") != team_id and away.get("id") != team_id:
            rejected["identity_mismatch"] += 1
            continue
        is_home = home.get("id") == team_id
        opponent = away if is_home else home
        gf, ga = (hg, ag) if is_home else (ag, hg)
        result = "W" if gf > ga else "D" if gf == ga else "L"
        competition = match.get("competition") or {}
        rows.append({
            "match_id": str(match.get("id")),
            "date": played.isoformat(),
            "team_id": str(team_id),
            "opponent_id": str(opponent.get("id")) if opponent.get("id") is not None else None,
            "venue": "home" if is_home else "away",
            "opponent": opponent.get("name"),
            "result": result,
            "goals_for": gf,
            "goals_against": ga,
            "competition_id": competition.get("id"),
            "competition": competition.get("name"),
            "duration": "REGULAR",
            "source_id": source_id,
            "status": "REAL_PROVIDER_DATA",
        })

    rows.sort(key=lambda row: row["date"], reverse=True)
    source = {
        "source_id": source_id,
        "evidence_record_id": f"{source_id}:response",
        "url": url,
        "retrieved_at": retrieved.isoformat(),
        "payload_sha256": raw_digest,
        "provider": "football-data.org v4",
        "http_status": 200,
        "response_match_count": len(payload["matches"]),
        "eligible_regular_match_count": len(rows),
        "scope": "finished 90-minute match results only",
    }
    return {
        "team_id": team_id,
        "source": source,
        "all_recent": rows[:10],
        "home_recent": [row for row in rows if row["venue"] == "home"][:5],
        "away_recent": [row for row in rows if row["venue"] == "away"][:5],
        "rejected_rows": rejected,
        "limitations": [
            "No shot-level xG, event timeline, lineups, player minutes, injuries or coach/tactical facts",
            "Does not create an exact stadium-local T-10 snapshot",
            "Coverage depends on competition and provider plan",
            "Provider response completion must be before kickoff-minus-10",
        ],
    }


def acquire_run2l_samples(
    home_team_id: int,
    away_team_id: int,
    kickoff_utc: str,
    token: str | None = None,
):
    """Two independent team requests for Run2-L venue-only windows."""
    home = fetch_team_matches(home_team_id, kickoff_utc, token=token)
    away = fetch_team_matches(away_team_id, kickoff_utc, token=token)
    home_rows = list(home.get("home_recent") or [])
    away_rows = list(away.get("away_recent") or [])
    counts = {"home_team_home": len(home_rows), "away_team_away": len(away_rows)}
    target_met = all(count >= 5 for count in counts.values())
    any_rows = any(count > 0 for count in counts.values())
    return {
        "status": "EXECUTED" if target_met else (
            "PARTIAL_LOW_SAMPLE" if any_rows else "UNKNOWN_NO_ELIGIBLE_MATCHES"
        ),
        "home_team_home": home_rows,
        "away_team_away": away_rows,
        "sample_quality": {
            "target_per_window": 5,
            "actual_counts": counts,
            "status": "TARGET_MET" if target_met else "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY",
            "zero_sample_policy": "UNKNOWN_NO_FORECAST",
        },
        "sources": [home["source"], away["source"]],
        "limitations": home["limitations"],
        "policy": "No match rows are padded; 1–4 real matches remain PARTIAL and empty windows remain UNKNOWN.",
    }
