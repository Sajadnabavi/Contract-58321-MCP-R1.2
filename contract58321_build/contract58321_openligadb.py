"""Free, unauthenticated OpenLigaDB results/fixtures adapter.

Scope is limited to leagues exposed by OpenLigaDB. Community-maintained results
are labelled REAL_PROVIDER_DATA, never treated as official or as T-10 captures.
"""
from __future__ import annotations
import json
import urllib.request
import urllib.error
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BASE = "https://api.openligadb.de"

class OpenLigaDBError(RuntimeError):
    pass

def _parse_provider_kickoff(item: dict[str, Any]) -> tuple[str | None, str, str]:
    """Normalize provider kickoff without guessing the timezone of a naive local time."""
    utc_value = item.get("matchDateTimeUTC")
    if utc_value:
        dt = datetime.fromisoformat(str(utc_value).replace("Z", "+00:00"))
        if dt.tzinfo is None or dt.utcoffset() is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(), "matchDateTimeUTC", "UTC_FIELD"
    local_value = item.get("matchDateTime")
    if not local_value:
        return None, "MISSING", "UNKNOWN"
    dt = datetime.fromisoformat(str(local_value).replace("Z", "+00:00"))
    if dt.tzinfo is not None and dt.utcoffset() is not None:
        return dt.astimezone(timezone.utc).isoformat(), "matchDateTime", "EXPLICIT_OFFSET"
    tz_name = item.get("timeZoneID")
    if not tz_name:
        return None, "matchDateTime", "UNRESOLVED_TIMEZONE"
    try:
        zone = ZoneInfo(str(tz_name))
    except ZoneInfoNotFoundError:
        return None, "matchDateTime", "UNRESOLVED_TIMEZONE"
    first = dt.replace(tzinfo=zone, fold=0)
    second = dt.replace(tzinfo=zone, fold=1)
    if first.utcoffset() != second.utcoffset():
        return None, "matchDateTime", "AMBIGUOUS_LOCAL_TIME"
    roundtrip = first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
    if roundtrip != dt:
        return None, "matchDateTime", "NONEXISTENT_LOCAL_TIME"
    return first.astimezone(timezone.utc).isoformat(), "matchDateTime", "IANA_TIMEZONE_RESOLVED"


def parse_normalized_kickoff(value: str) -> datetime:
    """Parse only normalized timezone-aware UTC kickoff values."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise OpenLigaDBError("normalized kickoff must be timezone-aware")
    return dt.astimezone(timezone.utc)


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
    datetime_issues=[]
    for item in payload:
        t1=item.get("team1") or {}
        t2=item.get("team2") or {}
        kickoff, kickoff_source_field, kickoff_timezone_status = _parse_provider_kickoff(item)
        if kickoff is None:
            datetime_issues.append({"match_id": item.get("matchID"),
                                    "status": kickoff_timezone_status,
                                    "source_field": kickoff_source_field,
                                    "timezone_id": item.get("timeZoneID")})
        results=item.get("matchResults") or []
        final=[r for r in results if r.get("resultTypeID")==2]
        score=max(final,key=lambda r:r.get("resultOrderID",0)) if final else None
        matches.append({
            "match_id":item.get("matchID"),
            "kickoff":kickoff,
            "kickoff_source_field":kickoff_source_field,
            "kickoff_timezone_status":kickoff_timezone_status,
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
        "attribution":"Data from OpenLigaDB (www.openligadb.de), licensed under ODbL 1.0.",
        "license":"ODbL",
        "auth":"NONE",
        "season":season,
        "league_shortcut":league,
        "match_count":len(matches),
        "matches":matches,
        "datetime_issues":datetime_issues,
        "datetime_normalization_status":"COMPLETE" if not datetime_issues else "PARTIAL_UNRESOLVED_PROVIDER_TIMES",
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
    unresolved_kickoff_count = 0
    for m in snapshot["matches"]:
        if not m.get("finished") or not m.get("full_time_score"):
            continue
        if not m.get("kickoff"):
            unresolved_kickoff_count += 1
            continue
        dt=parse_normalized_kickoff(m["kickoff"])
        if dt >= kickoff:
            continue
        h=m["home_team"]; a=m["away_team"]; s=m["full_time_score"]
        if h["id"]==team_id:
            venue="home"; gf,ga=s["home"],s["away"]; opponent=a["name"]
        elif a["id"]==team_id:
            venue="away"; gf,ga=s["away"],s["home"]; opponent=h["name"]
        else:
            continue
        if gf is None or ga is None: continue
        rows.append({"match_id":m["match_id"],"date":dt.astimezone(timezone.utc).isoformat(),
            "venue":venue,"opponent":opponent,"goals_for":gf,"goals_against":ga,
            "result":"W" if gf>ga else "D" if gf==ga else "L","status":"REAL_PROVIDER_DATA",
            "source_url":snapshot["source_url"]})
    rows.sort(key=lambda x:x["date"],reverse=True)
    return {"team_id":team_id,"all_recent":rows[:10],
        "home_recent":[x for x in rows if x["venue"]=="home"][:5],
        "away_recent":[x for x in rows if x["venue"]=="away"][:5],
        "source":{"provider":"OpenLigaDB","url":snapshot["source_url"],
                  "retrieved_at_utc":snapshot["retrieved_at_utc"]},
        "status":"PARTIAL_RESULTS_ONLY",
        "unresolved_kickoff_count":unresolved_kickoff_count,
        "datetime_normalization_status":snapshot.get("datetime_normalization_status","UNKNOWN")}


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
