"""Free, unauthenticated OpenLigaDB results/fixtures adapter.

Scope is limited to leagues exposed by OpenLigaDB. Community-maintained results
are labelled REAL_PROVIDER_DATA, never treated as official or as T-10 captures.
"""
from __future__ import annotations
import json
import hashlib
import urllib.request
import urllib.error
from datetime import datetime, timezone
from threading import RLock
from typing import Any

BASE = "https://api.openligadb.de"

# Process-local cache is only for historical calibration/reconstruction snapshots.
# Fixture Run1/Run2-L direct acquisitions remain separate and are never served here.
_HISTORICAL_SNAPSHOT_CACHE: dict[tuple[str, int], tuple[datetime, dict[str, Any]]] = {}
_HISTORICAL_SNAPSHOT_CACHE_LOCK = RLock()

class OpenLigaDBError(RuntimeError):
    pass

def fetch_league_matches(league: str, season: int, timeout: int = 20) -> dict[str, Any]:
    if not isinstance(league, str) or not league.strip():
        raise ValueError("league shortcut is required")
    if not isinstance(season, int) or season < 2000:
        raise ValueError("season must be a valid starting year")
    url = f"{BASE}/getmatchdata/{league.strip()}/{season}"
    request = urllib.request.Request(url, headers={"Accept":"application/json",
        "User-Agent":"Contract58321-Free-Results-Adapter/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise OpenLigaDBError(f"OpenLigaDB HTTP {response.status}")
            raw = response.read()
            raw_payload_sha256 = hashlib.sha256(raw).hexdigest()
            # Timestamp the completed response capture, not the pre-request moment.
            retrieved = datetime.now(timezone.utc).isoformat()
            payload = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise OpenLigaDBError(f"OpenLigaDB HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise OpenLigaDBError(f"OpenLigaDB network error: {exc.reason}") from exc
    if not isinstance(payload, list):
        raise OpenLigaDBError("unexpected response: expected a match list")
    matches=[]
    for item in payload:
        t1=item.get("team1") or {}
        t2=item.get("team2") or {}
        results=item.get("matchResults") or []
        final=[r for r in results if r.get("resultTypeID")==2]
        score=max(final,key=lambda r:r.get("resultOrderID",0)) if final else None
        matches.append({
            "match_id":item.get("matchID"),
            "kickoff":item.get("matchDateTimeUTC") or item.get("matchDateTime"),
            "timezone_id":item.get("timeZoneID"),
            "league":item.get("leagueName"),
            "league_shortcut":item.get("leagueShortcut") or league,
            "season":item.get("leagueSeason") or season,
            "group":(item.get("group") or {}).get("groupName"),
            "home_team":{"id":t1.get("teamId"),"name":t1.get("teamName")},
            "away_team":{"id":t2.get("teamId"),"name":t2.get("teamName")},
            "finished":bool(item.get("matchIsFinished")),
            "full_time_score":({"home":score.get("pointsTeam1"),"away":score.get("pointsTeam2")}
                               if score else None),
            "goals":item.get("goals") or [],
            "source_status":"REAL_PROVIDER_DATA",
            "source_last_updated":item.get("lastUpdateDateTime")
        })
    return {
        "provider":"OpenLigaDB",
        "source_url":url,
        "retrieved_at_utc":retrieved,
        "license":"ODbL",
        "auth":"NONE",
        "season":season,
        "league_shortcut":league,
        "match_count":len(matches),
        "payload_sha256":raw_payload_sha256,
        "payload_hash_kind":"RAW_HTTP_RESPONSE_SHA256",
        "matches":matches,
        "limitations":[
            "Community-maintained coverage; verify competition completeness and result quality",
            "No guarantee of lineups, player minutes, injuries, xG, coach or tactical-event data",
            "Retrieval timestamp is not an exact stadium T-10 snapshot",
            "Do not infer missing scores or player-level facts"
        ]
    }

def team_form(snapshot: dict[str, Any], team_id: int, kickoff_utc: str) -> dict[str, Any]:
    from datetime import datetime
    kickoff=datetime.fromisoformat(kickoff_utc.replace("Z","+00:00"))
    if kickoff.tzinfo is None:
        raise ValueError("kickoff_utc must be timezone-aware")
    rows=[]
    for m in snapshot["matches"]:
        if not m.get("finished") or not m.get("full_time_score") or not m.get("kickoff"):
            continue
        dt=datetime.fromisoformat(m["kickoff"].replace("Z","+00:00"))
        if dt.tzinfo is None or dt >= kickoff:
            continue
        h=m["home_team"]; a=m["away_team"]; s=m["full_time_score"]
        if h["id"]==team_id:
            venue="home"; gf,ga=s["home"],s["away"]; opponent=a["name"]; opponent_id=a["id"]
        elif a["id"]==team_id:
            venue="away"; gf,ga=s["away"],s["home"]; opponent=h["name"]; opponent_id=h["id"]
        else:
            continue
        if gf is None or ga is None: continue
        rows.append({"match_id":m["match_id"],"date":dt.astimezone(timezone.utc).isoformat(),
            "venue":venue,"opponent":opponent,"opponent_id":opponent_id,"goals_for":gf,"goals_against":ga,
            "home_team_id":h["id"],"away_team_id":a["id"],"team_id":team_id,
            "full_time_score":{"home":s["home"],"away":s["away"]},
            "goal_events":list(m.get("goals") or []),
            "result":"W" if gf>ga else "D" if gf==ga else "L","status":"REAL_PROVIDER_DATA",
            "source_url":snapshot["source_url"]})
    rows.sort(key=lambda x:x["date"],reverse=True)
    return {"team_id":team_id,"all_recent":rows[:10],
        "home_recent":[x for x in rows if x["venue"]=="home"][:5],
        "away_recent":[x for x in rows if x["venue"]=="away"][:5],
        "source":{"provider":"OpenLigaDB","url":snapshot["source_url"],
                  "retrieved_at_utc":snapshot["retrieved_at_utc"]},
        "status":"PARTIAL_RESULTS_ONLY"}

def normalize_goal_events(match: dict[str, Any]) -> dict[str, Any]:
    """Normalize OpenLigaDB goal feed without mislabelling it as a full event log."""
    if not isinstance(match, dict):
        raise OpenLigaDBError("goal-event match must be an object")
    home_id, away_id = match.get("home_team_id"), match.get("away_team_id")
    score = match.get("full_time_score") or {}
    goals = match.get("goal_events")
    if home_id is None or away_id is None or home_id == away_id or not isinstance(goals, list):
        return {"status":"UNKNOWN_INVALID_GOAL_FEED","complete":False,"events":[],"reason":"team identity or goal list missing"}
    final_home, final_away = score.get("home"), score.get("away")
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (final_home, final_away)):
        return {"status":"UNKNOWN_INVALID_FINAL_SCORE","complete":False,"events":[],"reason":"final score is not a non-negative integer pair"}
    ordered = sorted(enumerate(goals), key=lambda pair: (
        pair[1].get("matchMinute") if isinstance(pair[1], dict) and isinstance(pair[1].get("matchMinute"), int) else 10**9,
        pair[0]))
    previous_home = previous_away = 0
    events = []
    for _, item in ordered:
        if not isinstance(item, dict):
            return {"status":"GOAL_SEQUENCE_UNRECONCILED","complete":False,"events":events,"reason":"goal item is not an object"}
        minute = item.get("matchMinute")
        h, a, scorer = item.get("scoreTeam1"), item.get("scoreTeam2"), item.get("scoringTeamId")
        if (isinstance(minute, bool) or not isinstance(minute, int) or not 0 <= minute <= 130
                or any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (h, a))
                or str(scorer) not in {str(home_id), str(away_id)}):
            return {"status":"GOAL_SEQUENCE_UNRECONCILED","complete":False,"events":events,"reason":"invalid minute, score progression or scoring team"}
        dh, da = h-previous_home, a-previous_away
        if dh < 0 or da < 0 or dh+da != 1:
            return {"status":"GOAL_SEQUENCE_UNRECONCILED","complete":False,"events":events,"reason":"each goal must increment exactly one side"}
        expected_scorer = str(home_id) if dh == 1 else str(away_id)
        if str(scorer) != expected_scorer:
            return {"status":"GOAL_SEQUENCE_UNRECONCILED","complete":False,"events":events,"reason":"scoring team disagrees with score progression"}
        detail_parts=[]
        if item.get("isPenalty") is True: detail_parts.append("penalty")
        if item.get("isOwnGoal") is True: detail_parts.append("own goal")
        if item.get("comment"): detail_parts.append(str(item["comment"]))
        events.append({"minute":minute,"type":"goal","team_id":str(scorer),
            "score_home":h,"score_away":a,"player_id":item.get("goalGetterID"),
            "player_name":item.get("goalGetterName"),"detail":"; ".join(detail_parts)})
        previous_home, previous_away = h, a
    if (previous_home, previous_away) != (final_home, final_away):
        return {"status":"GOAL_SEQUENCE_UNRECONCILED","complete":False,"events":events,"reason":"goal sequence does not reconcile to final score"}
    return {"status":"GOAL_SEQUENCE_COMPLETE","complete":True,"events":events,
            "limitation":"Goals-only feed; cards, substitutions, shots and other match events are not represented."}


def resolve_team_names(snapshot: dict[str, Any], home_name: str, away_name: str) -> dict[str, Any]:
    """Resolve user-supplied team names against the exact league-season snapshot.

    Matching is case-insensitive after whitespace normalization. Ambiguous or
    absent names fail closed; no guessed team IDs are emitted.
    """
    def norm(value: str) -> str:
        return " ".join(value.casefold().split())
    if not isinstance(home_name, str) or not home_name.strip() or not isinstance(away_name, str) or not away_name.strip():
        raise ValueError("both home_name and away_name are required")
    teams = {}
    for match in snapshot.get("matches", []):
        for side in ("home_team", "away_team"):
            team = match.get(side) or {}
            if team.get("id") is not None and team.get("name"):
                teams.setdefault(norm(team["name"]), {})[str(team["id"])] = {
                    "id": int(team["id"]), "name": team["name"]}
    def resolve(name: str) -> dict[str, Any]:
        hits = teams.get(norm(name), {})
        if len(hits) != 1:
            candidates = [v for group in teams.values() for v in group.values()
                          if norm(name) in norm(v["name"]) or norm(v["name"]) in norm(name)]
            raise OpenLigaDBError(json.dumps({"reason": "TEAM_NAME_NOT_UNIQUE_OR_NOT_FOUND",
                "input": name, "exact_matches": list(hits.values()),
                "possible_candidates": candidates[:10]}, ensure_ascii=False))
        return next(iter(hits.values()))
    home, away = resolve(home_name), resolve(away_name)
    if home["id"] == away["id"]:
        raise OpenLigaDBError("home and away names resolve to the same team")
    return {"home_team": home, "away_team": away,
            "source_url": snapshot.get("source_url"),
            "retrieved_at_utc": snapshot.get("retrieved_at_utc"),
            "status": "RESOLVED_FROM_MATCH_SNAPSHOT"}



def fetch_historical_league_seasons(
    league: str,
    current_season: int,
    *,
    seasons_back: int = 6,
    fetcher=None,
    current_snapshot: dict[str, Any] | None = None,
    cache_ttl_seconds: int = 21600,
) -> dict[str, Any]:
    """Acquire historical seasons with provenance-preserving process cache.

    The current fixture snapshot may be supplied by the direct acquisition path.
    Older seasons are cached for six hours by default to avoid re-downloading the
    same calibration data for every fixture in a daily batch. Cached snapshots
    retain their original retrieval timestamp and are still cutoff-filtered by
    the caller. A custom fetcher bypasses the cache for deterministic tests.
    """
    if not isinstance(seasons_back, int) or not 1 <= seasons_back <= 12:
        raise ValueError("seasons_back must be between 1 and 12")
    if not isinstance(cache_ttl_seconds, int) or cache_ttl_seconds < 1:
        raise ValueError("cache_ttl_seconds must be a positive integer")
    snapshots = []
    failures = []
    cache_hits = []
    cache_misses = []
    requested = list(range(current_season - seasons_back + 1, current_season + 1))
    acquire = fetcher or fetch_league_matches

    for season in requested:
        try:
            if current_snapshot is not None and season == current_season:
                snapshot = dict(current_snapshot)
                snapshot.setdefault("season", season)
                snapshot_source = "DIRECT_CURRENT_SNAPSHOT"
            elif fetcher is None:
                key = (league.strip(), season)
                now = datetime.now(timezone.utc)
                cached = None
                with _HISTORICAL_SNAPSHOT_CACHE_LOCK:
                    cached = _HISTORICAL_SNAPSHOT_CACHE.get(key)
                if cached is not None:
                    cached_at, cached_snapshot = cached
                    age = (now - cached_at).total_seconds()
                    if 0 <= age <= cache_ttl_seconds:
                        snapshot = dict(cached_snapshot)
                        cache_hits.append(season)
                        snapshot_source = "PROCESS_CACHE"
                    else:
                        cached = None
                if cached is None:
                    snapshot = dict(acquire(league, season))
                    snapshot.setdefault("season", season)
                    stored_at = datetime.now(timezone.utc)
                    with _HISTORICAL_SNAPSHOT_CACHE_LOCK:
                        _HISTORICAL_SNAPSHOT_CACHE[key] = (stored_at, dict(snapshot))
                    cache_misses.append(season)
                    snapshot_source = "LIVE_PROVIDER_FETCH"
            else:
                snapshot = dict(acquire(league, season))
                snapshot.setdefault("season", season)
                snapshot_source = "CUSTOM_FETCHER"

            snapshot.setdefault("season", season)
            snapshots.append(snapshot)
        except (OpenLigaDBError, ValueError) as exc:
            failures.append({"season": season, "status": "UNAVAILABLE", "reason": str(exc)})

    return {
        "provider": "OpenLigaDB",
        "status": "ACQUIRED" if snapshots else "NOT_ACQUIRED",
        "snapshots": snapshots,
        "failures": failures,
        "seasons_requested": requested,
        "seasons_acquired": [x["season"] for x in snapshots],
        "dependency_policy": "All seasons share OpenLigaDB dependency group; they are not independent providers.",
        "cache_audit": {
            "enabled": fetcher is None,
            "ttl_seconds": cache_ttl_seconds,
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
            "current_season_reused_from_direct_capture": current_snapshot is not None,
        },
    }
