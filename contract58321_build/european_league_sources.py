"""AMD273 multi-source European top-flight discovery and historical ingestion.

OpenFootball is CC0 and is used only for historical result training. Its date-only
records are NEVER treated as T-10/live fixture evidence. OpenLigaDB discovery is
reported as unverified until the competition identity and coverage are validated.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.error
import urllib.request
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

OPENFOOTBALL_RAW = "https://raw.githubusercontent.com/openfootball/football.json/master"
OPENFOOTBALL_API = "https://api.github.com/repos/openfootball/football.json/contents"
OPENLIGADB_AVAILABLE = "https://api.openligadb.de/getavailableleagues"


class SourceError(RuntimeError):
    pass


def _get_json(url: str, timeout: int = 25) -> Any:
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "Contract58321-AMD273-EuropeanCoverage/1.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.status != 200:
                raise SourceError(f"HTTP_{response.status}:{url}")
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise SourceError(f"HTTP_{exc.code}:{url}") from exc
    except urllib.error.URLError as exc:
        raise SourceError(f"NETWORK:{exc.reason}:{url}") from exc


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def _team_id(country_code: str, team_name: str) -> int:
    digest = hashlib.sha256(
        f"{country_code}:{_slug(team_name)}".encode("utf-8")
    ).hexdigest()
    return int(digest[:15], 16) + 1


def _season_dir(start_year: int) -> str:
    return f"{start_year}-{str((start_year + 1) % 100).zfill(2)}"


def normalize_openfootball(payload: Mapping[str, Any], country_code: str,
                            league_slug: str, season: int,
                            source_url: str) -> dict[str, Any]:
    matches = []
    for row in payload.get("matches", []):
        date = str(row.get("date") or "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            continue
        home = str(row.get("team1") or "").strip()
        away = str(row.get("team2") or "").strip()
        if not home or not away or _slug(home) == _slug(away):
            continue
        raw_score = row.get("score")
        if isinstance(raw_score, Mapping):
            ft = raw_score.get("ft")
        elif isinstance(raw_score, list):
            # Legacy OpenFootball datasets encode full time directly as [home, away].
            ft = raw_score
        else:
            ft = None
        score = None
        if isinstance(ft, list) and len(ft) == 2:
            try:
                hg, ag = int(ft[0]), int(ft[1])
                if min(hg, ag) >= 0:
                    score = {"home": hg, "away": ag}
            except (TypeError, ValueError):
                pass
        pair = f"{date}|{_slug(home)}|{_slug(away)}"
        mid = hashlib.sha256(
            f"{country_code.lower()}|{season}|{date}|{_slug(home)}|{_slug(away)}".encode("utf-8")
        ).hexdigest()[:24]
        matches.append({
            "match_id": f"europe:{country_code.lower()}:{season}:{mid}",
            "kickoff": f"{date}T00:00:00Z",
            "kickoff_precision": "DATE_ONLY",
            "timezone_verified": False,
            "t10_eligible": False,
            "league": payload.get("name") or league_slug,
            "league_shortcut": league_slug,
            "season": season,
            "home_team": {"id": _team_id(country_code, home), "name": home},
            "away_team": {"id": _team_id(country_code, away), "name": away},
            "finished": score is not None,
            "full_time_score": score,
            "goals": [],
            "source_status": "REAL_PROVIDER_DATA",
            "source_provider": "OpenFootball",
            "source_license": "CC0-1.0",
            "source_url": source_url,
            "round": row.get("round"),
            "source_time_precision": "DATE_ONLY_NO_STADIUM_TIMEZONE",
        })
    return {
        "provider": "OpenFootball",
        "league_shortcut": league_slug,
        "season": season,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_url": source_url,
        "license": "CC0-1.0",
        "auth": "NONE",
        "match_count": len(matches),
        "matches": matches,
        "t10_eligible": False,
        "limitations": [
            "Volunteer-maintained dataset; per-season completeness must be measured",
            "Kickoff often date-only; no stadium timezone proof; not T-10 eligible",
            "No reliable goal event timelines, xG, lineups, player absences or coach data",
        ],
    }


def discover_openfootball_files(season: int) -> set[str]:
    path = f"{OPENFOOTBALL_API}/{_season_dir(season)}"
    payload = _get_json(path)
    if not isinstance(payload, list):
        return set()
    return {str(x.get("name")) for x in payload if x.get("type") == "file"}


def fetch_openfootball(catalog_row: Mapping[str, Any], season: int) -> dict[str, Any] | None:
    code = catalog_row.get("openfootball_code")
    if not code:
        return None
    filename = f"{code}.1.json"
    url = f"{OPENFOOTBALL_RAW}/{_season_dir(season)}/{filename}"
    payload = _get_json(url)
    if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
        return None
    return normalize_openfootball(
        payload, str(catalog_row["association_code"]).lower(),
        str(catalog_row["association_code"]).lower(), season, url,
    )


def discover_openligadb(catalog: Mapping[str, Any]) -> dict[str, Any]:
    payload = _get_json(OPENLIGADB_AVAILABLE)
    if not isinstance(payload, list):
        raise SourceError("OPENLIGADB_AVAILABLE_LEAGUES_INVALID")
    rows = [x for x in payload if str((x.get("sport") or {}).get("sportName", "")).casefold()
            in ("fußball", "fussball", "football")]
    output = {}
    for country in catalog.get("associations", []):
        code = country["association_code"]
        aliases = [_slug(x) for x in country.get("openligadb_aliases", [])]
        candidates = []
        for item in rows:
            name = _slug(str(item.get("leagueName") or ""))
            shortcut = str(item.get("leagueShortcut") or "")
            season = str(item.get("leagueSeason") or "")
            if aliases and any(alias and (name == alias or name.startswith(alias + '-')) for alias in aliases):
                candidates.append({
                    "league_id": item.get("leagueId"),
                    "league_name": item.get("leagueName"),
                    "league_shortcut": shortcut,
                    "season": season,
                    "match_endpoint": f"{'https://api.openligadb.de/getmatchdata'}/{shortcut}/{season}",
                    "status": "UNVERIFIED_DISCOVERY_CANDIDATE",
                })
        # Keep distinct competition-season candidates; no automatic identity assertion.
        unique = {(str(x["league_shortcut"]), str(x["season"]), str(x["league_name"])): x
                  for x in candidates}
        output[code] = sorted(unique.values(), key=lambda x: (x["season"], x["league_name"]))
    return {
        "provider": "OpenLigaDB",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "catalogue_entries_scanned": len(rows),
        "association_candidates": output,
        "policy": "Candidates require manual/independent identity validation and completeness checks; discovery is not verified coverage.",
    }


def acquire_openligadb_history(catalog: Mapping[str, Any], output_dir: Path,
                               seasons: range, discovery: Mapping[str, Any]) -> dict[str, Any]:
    """Acquire alias-matched national top-flight seasons; preserve unresolved as unknown."""
    from contract58321_openligadb import fetch_league_matches

    candidates=discovery.get("association_candidates") or {}
    owners: dict[tuple[str,str], set[str]] = {}
    selected: dict[str, dict[int, dict[str, Any]]] = {}
    for row in catalog.get("associations", []):
        code=row["association_code"]
        selected[code]={}
        for item in candidates.get(code, []):
            try:
                season=int(item.get("season"))
            except (TypeError,ValueError):
                continue
            if season not in seasons:
                continue
            selected[code].setdefault(season,item)
            if selected[code][season] != item:
                # A second distinct competition candidate makes this season ambiguous.
                selected[code][season]={"_ambiguous":True}
            shortcut=str(item.get("league_shortcut") or "")
            if shortcut:
                owners.setdefault((shortcut,str(season)),set()).add(code)
    results={}
    for code, by_season in selected.items():
        results[code]={}
        for season,item in sorted(by_season.items()):
            if item.get("_ambiguous"):
                results[code][str(season)]={"status":"BLOCKED_AMBIGUOUS_COMPETITION_MATCH"}
                continue
            shortcut=str(item.get("league_shortcut") or "")
            if not shortcut or len(shortcut)>32 or not all(ch.isalnum() or ch in "_-" for ch in shortcut):
                results[code][str(season)]={"status":"BLOCKED_UNSAFE_OR_UNSUPPORTED_SHORTCUT"}
                continue
            if owners.get((shortcut,str(season)),set()) != {code}:
                results[code][str(season)]={"status":"BLOCKED_SHORTCUT_COLLISION",
                                            "other_associations":sorted(owners.get((shortcut,str(season)),set()))}
                continue
            try:
                snapshot=fetch_league_matches(shortcut,season)
                # Retain exact provider team IDs; this data can be joined to the same
                # OpenLigaDB competition at live lookup, unlike OpenFootball IDs.
                for match in snapshot.get("matches",[]):
                    match["association_code"]=code
                    match["source_provider"]="OpenLigaDB"
                    match["source_license"]="ODbL-1.0"
                snapshot["association_code"]=code
                snapshot["source_provider"]="OpenLigaDB"
                target=output_dir/f"{shortcut}-{season}.json"
                target.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n",
                                  encoding="utf-8")
                results[code][str(season)]={
                    "status":"ACQUIRED_UNVERIFIED_COMPETITION_IDENTITY",
                    "match_count":snapshot.get("match_count",0),
                    "completed_count":sum(1 for m in snapshot.get("matches",[]) if m.get("finished")),
                    "league_shortcut":shortcut,"league_name":item.get("league_name"),
                    "file":target.name,
                }
            except Exception as exc:
                results[code][str(season)]={"status":"ACQUISITION_ERROR","reason":str(exc)}
            time.sleep(0.12)
    return results


def acquire_all(catalog_path: Path, output_dir: Path,
                seasons: range = range(2021, 2027)) -> dict[str, Any]:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    output_dir.mkdir(parents=True, exist_ok=True)
    by_season: dict[int, set[str]] = {}
    source_errors = []
    results = {}
    for season in seasons:
        try:
            by_season[season] = discover_openfootball_files(season)
        except SourceError as exc:
            by_season[season] = set()
            source_errors.append({"provider":"OpenFootball","season":season,"error":str(exc)})
    for row in catalog["associations"]:
        code = row["association_code"]
        result = {"country": row["country"], "competition": row.get("competition"),
                  "openfootball": {}, "openligadb": "DISCOVERY_PENDING"}
        if row.get("competition") is None:
            result["status"] = "NO_DOMESTIC_TOP_FLIGHT"
            results[code] = result
            continue
        if code == "RU":
            result["participation_status"] = "UEFA_CLUB_COMPETITIONS_SUSPENDED"
        if row.get("openfootball_code"):
            for season in seasons:
                filename = f'{row["openfootball_code"]}.1.json'
                if filename not in by_season[season]:
                    result["openfootball"][str(season)] = {"status": "NOT_PUBLISHED"}
                    continue
                try:
                    snapshot = fetch_openfootball(row, season)
                    if snapshot is None:
                        result["openfootball"][str(season)] = {"status": "NOT_PUBLISHED"}
                        continue
                    target = output_dir / f'{code.lower()}-{season}.json'
                    target.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
                    result["openfootball"][str(season)] = {
                        "status": "ACQUIRED",
                        "match_count": snapshot["match_count"],
                        "completed_count": sum(1 for m in snapshot["matches"] if m["finished"]),
                        "file": target.name,
                        "license": "CC0-1.0",
                    }
                except SourceError as exc:
                    result["openfootball"][str(season)] = {"status": "ERROR", "reason": str(exc)}
        else:
            result["openfootball"] = {"status": "NO_MAPPED_OPENFOOTBALL_COMPETITION"}
        results[code] = result
    try:
        odb = discover_openligadb(catalog)
        odb_acquired = acquire_openligadb_history(catalog, output_dir, seasons, odb)
    except SourceError as exc:
        odb = {"provider":"OpenLigaDB","retrieved_at_utc":datetime.now(timezone.utc).isoformat(),
               "catalogue_entries_scanned":0,"association_candidates":{},
               "error":str(exc),"policy":"Provider unavailable; no coverage inferred."}
        odb_acquired = {row["association_code"]:{} for row in catalog.get("associations",[])};
        source_errors.append({"provider":"OpenLigaDB","error":str(exc)})
    try:
        from openfootball_europe_txt import acquire as acquire_openfootball_txt
        oft_report=acquire_openfootball_txt(output_dir.parent/"openfootball_europe")
    except Exception as exc:
        oft_report={"leagues":{},"leagues_acquired":0}
        source_errors.append({"provider":"OpenFootballEuropeTXT","error":str(exc)})
    try:
        from football_charts_open_dataset import acquire as acquire_football_charts
        fc_report=acquire_football_charts(None,output_dir.parent/"football_charts")
    except Exception as exc:
        fc_report={"leagues":{},"top_flight_leagues_acquired":0}
        source_errors.append({"provider":"FootballChartsOpenDataset","error":str(exc)})
    api_progress_path=output_dir.parent/"football_charts_api_progress.json"
    try:
        api_progress=json.loads(api_progress_path.read_text(encoding="utf-8")) if api_progress_path.exists() else {}
    except (OSError,json.JSONDecodeError):
        api_progress={}
    api_completed=api_progress.get("completed",{})
    for code, result in results.items():
        candidates = odb["association_candidates"].get(code, [])
        result["openligadb_acquired"] = odb_acquired.get(code, {})
        result["openligadb"] = {
            "status": "UNVERIFIED_CANDIDATES_FOUND" if candidates else "NO_CANDIDATE_FOUND",
            "candidates": candidates,
        }
        result["openfootball_txt"] = oft_report.get("leagues",{}).get(code,{})
        result["football_charts"] = fc_report.get("leagues",{}).get(code.lower(),{})
        result["football_charts_api"] = api_completed.get(code,{})
        of_count = sum(v.get("status") == "ACQUIRED" for v in result["openfootball"].values()
                       if isinstance(v, dict))
        odb_count = sum(v.get("status") == "ACQUIRED_UNVERIFIED_COMPETITION_IDENTITY"
                        for v in result.get("openligadb_acquired", {}).values())
        oft_count = len(result["openfootball_txt"])
        fc_count = len(result["football_charts"])
        api_count = 1 if result["football_charts_api"].get("status") == "ACQUIRED" else 0
        result["openfootball_seasons_acquired"] = of_count
        result["openfootball_txt_seasons_acquired"] = oft_count
        result["openligadb_seasons_acquired"] = odb_count
        result["football_charts_seasons_acquired"] = fc_count
        result["football_charts_api_seasons_acquired"] = api_count
        result["data_status"] = (
            "HISTORICAL_RESULTS_ACQUIRED_IDENTITY_OR_QUALITY_REVIEW_PENDING" if of_count or odb_count or oft_count or fc_count or api_count else
            "DISCOVERY_ONLY_NO_HISTORICAL_DATA_ACQUIRED"
        )
        result["model_status"] = "NOT_TRAINED"
    report = {
        "amendment": "AMD273",
        "scope": catalog["scope"],
        "association_count": len(results),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources": ["OpenFootball JSON historical results", "OpenFootball Europe/World Football.TXT public-domain results and available goal-scorer timelines",
                    "OpenLigaDB free discovery", "Football Charts CC BY 4.0 open historical results and goal minutes",
                    "Football Charts no-key current-season personal/research API"],
        "source_errors": source_errors,
        "billing": "FREE_ONLY",
        "associations": results,
        "global_release_authorized": False,
        "policy": "No league is considered supported until data identity, history depth, chronological training, paired Run1/Run2-L holdout and independent live-fixture evidence all pass.",
    }
    return report


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", default="contract58321_build/data/uefa_top_flights.json")
    p.add_argument("--output-dir", default="contract58321_build/data/european_leagues")
    p.add_argument("--report", default="contract58321_build/data/european_coverage_report.json")
    p.add_argument("--start-season", type=int, default=2021)
    p.add_argument("--end-season", type=int, default=2026)
    args = p.parse_args()
    report = acquire_all(Path(args.catalog), Path(args.output_dir),
                         range(args.start_season, args.end_season + 1))
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "association_count": report["association_count"],
        "historical_leagues_with_any_source": sum(
            1 for x in report["associations"].values()
            if x.get("openfootball_seasons_acquired", 0) > 0 or
               x.get("openfootball_txt_seasons_acquired", 0) > 0 or
               x.get("openligadb_seasons_acquired", 0) > 0 or
               x.get("football_charts_seasons_acquired", 0) > 0 or
               x.get("football_charts_api_seasons_acquired", 0) > 0),
        "global_release_authorized": False,
        "report": str(out),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
