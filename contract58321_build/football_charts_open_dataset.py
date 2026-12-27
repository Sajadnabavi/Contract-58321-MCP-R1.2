"""Import the public CC BY 4.0 Football Charts open results dataset.

The fixed Zenodo snapshot covers 92 leagues (2023-2026). Only explicit
country/competition top-flight mappings are imported; lower tiers are not
silently relabelled as national first divisions.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

DATA_URL = "https://zenodo.org/records/23348754/files/football_charts_matches.csv?download=1"
DATASET_PAGE = "https://www.football-charts.com/dataset"
LICENSE = "CC-BY-4.0"

# Exact source league names observed in the published 92-league data dictionary.
TOP_FLIGHTS = {
    ("Austria", "Bundesliga"): "AT",
    ("Azerbaijan", "Premier League"): "AZ",
    ("Belgium", "Jupiler Pro League"): "BE",
    ("Bulgaria", "Parva liga"): "BG",
    ("Czech Republic", "Chance Liga"): "CZ",
    ("Denmark", "Superliga"): "DK",
    ("England", "Premier League"): "EN",
    ("Estonia", "Meistriliiga"): "EE",
    ("Finland", "Veikkausliiga"): "FI",
    ("France", "Ligue 1"): "FR",
    ("Germany", "Bundesliga"): "DE",
    ("Greece", "Super League"): "GR",
    ("Hungary", "NB I."): "HU",
    ("Ireland", "Premier Division"): "IE",
    ("Italy", "Serie A"): "IT",
    ("Latvia", "Virsliga"): "LV",
    ("Lithuania", "A Lyga"): "LT",
    ("Netherlands", "Eredivisie"): "NL",
    ("Norway", "Eliteserien"): "NO",
    ("Poland", "Ekstraklasa"): "PL",
    ("Portugal", "Liga Portugal"): "PT",
    ("Romania", "Liga 1"): "RO",
    ("Russia", "Premier League"): "RU",
    ("Scotland", "Premiership"): "SC",
    ("Serbia", "Serbia"): "RS",
    ("Slovenia", "Prva liga"): "SI",
    ("Spain", "La Liga"): "ES",
    ("Sweden", "Allsvenskan"): "SE",
    ("Switzerland", "Super League"): "CH",
    ("Turkey", "Super Lig"): "TR",
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def _team_id(country_code: str, team: str) -> int:
    digest=hashlib.sha256(f"{country_code.lower()}:{_slug(team)}".encode("utf-8")).hexdigest()
    return int(digest[:15],16)+1


def _score(value: str | None) -> dict[str, int] | None:
    if not value:
        return None
    match=re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*",str(value))
    if not match:
        return None
    return {"home":int(match.group(1)),"away":int(match.group(2))}


def _match_id(code: str, season: int, date: str, home: str, away: str) -> str:
    raw=f"{code.lower()}|{season}|{date}|{_slug(home)}|{_slug(away)}"
    digest=hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"europe:{code.lower()}:{season}:{digest}"


def normalize_rows(rows: list[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    by_league: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        key=(str(row.get("country") or "").strip(),str(row.get("league_name") or "").strip())
        code=TOP_FLIGHTS.get(key)
        if not code:
            continue
        home=str(row.get("home_team") or "").strip()
        away=str(row.get("away_team") or "").strip()
        kickoff=str(row.get("kickoff_utc") or "").strip()
        date=str(row.get("match_date") or "").strip()
        season_text=str(row.get("season") or "").strip()
        season_match=re.match(r"(20\d{2})",season_text)
        if not home or not away or not kickoff or not season_match:
            continue
        try:
            dt=datetime.fromisoformat(kickoff.replace("Z","+00:00"))
            if dt.tzinfo is None:
                continue
            kickoff_utc=dt.astimezone(timezone.utc).isoformat()
            ft=_score(str(row.get("ft_result") or ""))
            if ft is None:
                hg,ag=row.get("home_goals"),row.get("away_goals")
                if hg in (None,"") or ag in (None,""):
                    continue
                ft={"home":int(hg),"away":int(ag)}
            ht=_score(str(row.get("ht_result") or ""))
        except (ValueError,TypeError):
            continue
        season=int(season_match.group(1))
        minutes=str(row.get("all_goal_times") or "").strip()
        goal_minutes=[]
        if minutes:
            for item in minutes.split(","):
                try:
                    goal_minutes.append(int(float(item.strip())))
                except (ValueError,TypeError):
                    goal_minutes=[]
                    break
        match={
            "match_id":_match_id(code,season,date or kickoff_utc[:10],home,away),
            "kickoff":kickoff_utc,
            "kickoff_precision":"UTC",
            "timezone_verified":True,
            "t10_eligible":False,
            "league":str(row.get("league_name")),
            "league_shortcut":code.lower(),
            "association_code":code,
            "season":season,
            "home_team":{"id":_team_id(code,home),"name":home},
            "away_team":{"id":_team_id(code,away),"name":away},
            "finished":True,
            "full_time_score":ft,
            "half_time_score":ht,
            "goals":[],
            "goal_minutes":goal_minutes,
            "first_goal_minute":row.get("first_goal_time") or None,
            "source_status":"REAL_PROVIDER_DATA",
            "source_provider":"FootballChartsOpenDataset",
            "source_license":LICENSE,
            "source_url":DATASET_PAGE,
        }
        by_league.setdefault(code.lower(),[]).append(match)
    output={}
    for code,raw_matches in by_league.items():
        unique={}
        conflicts=set()
        for match in raw_matches:
            mid=match["match_id"]
            prior=unique.get(mid)
            if prior is None:
                unique[mid]=match
            elif prior["full_time_score"] != match["full_time_score"]:
                conflicts.add(mid)
            elif (match.get("half_time_score") is not None and prior.get("half_time_score") is None) or (
                len(match.get("goal_minutes") or []) > len(prior.get("goal_minutes") or [])
            ):
                unique[mid]=match
        matches=[m for mid,m in unique.items() if mid not in conflicts]
        matches.sort(key=lambda m:(m["kickoff"],m["match_id"]))
        output[code]={
            "provider":"Football Charts Open Dataset",
            "duplicate_conflict_rows_excluded":len(conflicts),
            "association_code":code.upper(),
            "retrieved_at_utc":datetime.now(timezone.utc).isoformat(),
            "license":LICENSE,
            "source_url":DATASET_PAGE,
            "doi":"10.5281/zenodo.23348754",
            "match_count":len(matches),
            "matches":matches,
            "limitations":[
                "Historical snapshot only; no upcoming fixtures or live T-10 capture",
                "Goal minutes are present but goal-side attribution is not; score-state event metrics remain UNKNOWN",
                "No xG, shot denominators, player lineups, absences or coach event data in this open file",
            ],
        }
    return output


def acquire(input_csv: Path | None, output_dir: Path) -> dict[str, Any]:
    if input_csv:
        handle=input_csv.open("r",encoding="utf-8-sig",newline="")
        close=True
    else:
        request=urllib.request.Request(DATA_URL,headers={"User-Agent":"Contract58321-AMD273/1.0"})
        handle=urllib.request.urlopen(request,timeout=60)
        close=True
    try:
        reader=csv.DictReader((line.decode("utf-8") if isinstance(line,bytes) else line) for line in handle)
        rows=list(reader)
    finally:
        if close:
            handle.close()
    datasets=normalize_rows(rows)
    output_dir.mkdir(parents=True,exist_ok=True)
    summary={}
    for code,payload in datasets.items():
        for season in sorted({int(m["season"]) for m in payload["matches"]}):
            matches=[m for m in payload["matches"] if int(m["season"])==season]
            # One file per league-season, shared schema with other source adapters.
            snapshot=dict(payload)
            snapshot["season"]=season
            snapshot["match_count"]=len(matches)
            snapshot["matches"]=matches
            target=output_dir/f"{code}-{season}.json"
            target.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            summary.setdefault(code,{})[str(season)]={"status":"ACQUIRED","match_count":len(matches),"file":target.name}
    return {
        "provider":"Football Charts Open Dataset",
        "license":LICENSE,
        "doi":"10.5281/zenodo.23348754",
        "url":DATA_URL,
        "top_flight_leagues_acquired":len(summary),
        "leagues":summary,
        "limitations":[
            "Three most recent completed seasons in version 2026.10 (2023-2026)",
            "CC BY 4.0 attribution required",
            "No live fixtures, no T-10 capture, no goal-side event sequence or player/lineup data",
        ],
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input-csv",default="")
    p.add_argument("--output-dir",default="contract58321_build/data/football_charts")
    p.add_argument("--report",default="contract58321_build/data/football_charts_dataset_report.json")
    a=p.parse_args()
    result=acquire(Path(a.input_csv) if a.input_csv else None,Path(a.output_dir))
    out=Path(a.report);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"top_flight_leagues_acquired":result["top_flight_leagues_acquired"],
                      "report":str(out)},ensure_ascii=False))


if __name__=="__main__":
    main()
