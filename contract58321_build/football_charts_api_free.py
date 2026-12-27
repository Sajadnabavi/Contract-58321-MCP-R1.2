"""Incremental, no-key Football Charts API acquisition for UEFA top flights.

The public no-key REST allowance is 25 requests/day per IP. This script uses
one request to enumerate leagues and at most 24 result requests per run, so
coverage can expand without a paid key or a rate-limit bypass.
"""
from __future__ import annotations
import argparse, hashlib, json, re, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

BASE="https://api.football-charts.com/api/v1"
ATTRIBUTION="Data by football-charts.com"
LICENSE="FREE_PERSONAL_RESEARCH_ATTRIBUTION"
ALIASES={
"AL":["Kategoria Superiore"],"AD":["Primera Divisio"],"AM":["Premier League"],
"AT":["Bundesliga"],"AZ":["Premier League"],"BY":["Premier League"],
"BE":["Jupiler Pro League"],"BA":["Premijer Liga","Premier League of Bosnia and Herzegovina"],"BG":["Parva liga"],
"HR":["HNL"],"CY":["First Division"],"CZ":["Chance Liga"],"DK":["Superliga"],
"EN":["Premier League"],"EE":["Meistriliiga"],"FO":["Premier League"],
"FI":["Veikkausliiga"],"FR":["Ligue 1"],"GE":["Erovnuli Liga"],"DE":["Bundesliga"],
"GI":["Gibraltar Football League"],"GR":["Super League"],"HU":["NB I."],
"IS":["Besta deild karla"],"IL":["Premier League"],"IT":["Serie A"],
"KZ":["Premier League"],"XK":["Superliga"],"LV":["Virsliga"],"LI":[],
"LT":["A Lyga"],"LU":["National Division"],"MT":["Premier League"],
"MD":["Super Liga"],"ME":["First League"],"NL":["Eredivisie"],
"MK":["First League"],"XI":["NIFL Premiership"],"NO":["Eliteserien"],
"PL":["Ekstraklasa"],"PT":["Liga Portugal"],"IE":["Premier Division"],
"RO":["Liga 1"],"RU":["Premier League"],"SM":["Campionato Sammarinese"],
"SC":["Premiership"],"RS":["Serbia"],"SK":["First League"],"SI":["Prva liga"],
"ES":["La Liga"],"SE":["Allsvenskan"],"CH":["Super League"],
"TR":["Super Lig"],"UA":["Premier League"],"WA":["Cymru Premier"],
}
COUNTRY_ALIASES={
    "Czechia":["Czech Republic","Czechia"],
    "Türkiye":["Turkey","Türkiye"],
    "Republic of Ireland":["Ireland","Republic of Ireland"],
    "Bosnia and Herzegovina":["Bosnia and Herzegovina","Bosnia-Herzegovina","Bosnia"],
    "North Macedonia":["North Macedonia","Macedonia"],
}


def _get_json(url: str, timeout: int=30) -> Any:
    req=urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":"Contract58321-AMD273/1.0"})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP_{exc.code}:{url}") from exc


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+","-",value.casefold()).strip("-")


def _team_id(code: str,name: str) -> int:
    digest=hashlib.sha256(f"{code.lower()}:{_slug(name)}".encode("utf-8")).hexdigest()
    return int(digest[:15],16)+1


def _score(value: Any) -> dict[str,int] | None:
    if not value:
        return None
    m=re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*",str(value))
    return {"home":int(m.group(1)),"away":int(m.group(2))} if m else None


def normalize_results(payload: Mapping[str,Any], association_code: str,
                      league_code: str, season: str) -> dict[str,Any]:
    rows=[]
    for item in payload.get("matches",[]):
        home=str(item.get("homeTeam") or item.get("home_team") or "").strip()
        away=str(item.get("awayTeam") or item.get("away_team") or "").strip()
        ft=_score(item.get("score"))
        if not home or not away or ft is None:
            continue
        kickoff=str(item.get("kickoff_utc") or "").strip()
        date=str(item.get("date") or item.get("match_date") or kickoff[:10])
        if not kickoff:
            tm=str(item.get("time") or "").strip()
            if date and re.fullmatch(r"\d{2}:\d{2}(:\d{2})?",tm):
                kickoff=f"{date}T{tm if len(tm)==8 else tm+':00'}Z"
        if not kickoff:
            continue
        try:
            dt=datetime.fromisoformat(kickoff.replace("Z","+00:00"))
            if dt.tzinfo is None:
                continue
            kickoff=dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
        start=re.match(r"(20\d{2})",season)
        if not start:
            continue
        season_year=int(start.group(1))
        raw=f"{association_code.lower()}|{season_year}|{date}|{_slug(home)}|{_slug(away)}"
        mid=hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
        ht=_score(item.get("ht_result"))
        goals=item.get("goal_minutes")
        goal_minutes=[]
        if isinstance(goals,list):
            for minute in goals:
                try: goal_minutes.append(int(float(minute)))
                except (TypeError,ValueError): goal_minutes=[]; break
        rows.append({
            "match_id":f"europe:{association_code.lower()}:{season_year}:{mid}",
            "kickoff":kickoff,"kickoff_precision":"UTC","timezone_verified":True,
            "t10_eligible":False,"league":payload.get("league") or league_code,
            "league_shortcut":league_code,"association_code":association_code,
            "season":season_year,"home_team":{"id":_team_id(association_code,home),"name":home},
            "away_team":{"id":_team_id(association_code,away),"name":away},
            "finished":True,"full_time_score":ft,"half_time_score":ht,"goals":[],
            "goal_minutes":goal_minutes,"first_goal_minute":item.get("first_goal_time"),
            "source_provider":"FootballChartsAPI","source_license":LICENSE,
            "source_url":payload.get("source_url") or f"{BASE}/leagues/{league_code}/results/?season={season}",
            "stage":item.get("stage"),
        })
    # Exclude duplicate IDs with contradictory results.
    unique={}; conflicts=set()
    for row in rows:
        prior=unique.get(row["match_id"])
        if prior is None: unique[row["match_id"]]=row
        elif prior["full_time_score"] != row["full_time_score"]: conflicts.add(row["match_id"])
    matches=[m for k,m in unique.items() if k not in conflicts]
    matches.sort(key=lambda m:(m["kickoff"],m["match_id"]))
    return {"provider":"FootballChartsAPI","league_shortcut":league_code,
            "association_code":association_code,"season":int(re.match(r"(20\d{2})",season).group(1)),
            "retrieved_at_utc":datetime.now(timezone.utc).isoformat(),
            "attribution":ATTRIBUTION,"license":LICENSE,"match_count":len(matches),
            "duplicate_conflicts_excluded":len(conflicts),"matches":matches,
            "t10_eligible":False}


def discover(catalog: Mapping[str,Any]) -> dict[str,Any]:
    payload=_get_json(f"{BASE}/leagues/")
    available=[x for x in payload.get("leagues",[]) if x.get("type","league")=="league"]
    result={}
    for association in catalog.get("associations",[]):
        code=association["association_code"]
        country_names=COUNTRY_ALIASES.get(association["country"],[association["country"]])
        aliases=[_slug(x) for x in ALIASES.get(code,[])]
        found=[]
        for item in available:
            if str(item.get("country") or "").casefold() not in {x.casefold() for x in country_names}:
                continue
            name=_slug(str(item.get("name") or ""))
            if aliases and any(a==name for a in aliases):
                seasons=item.get("seasons") or []
                if seasons:
                    found.append({"league":item.get("league"),"name":item.get("name"),
                                  "country":item.get("country"),"seasons":seasons,
                                  "url":item.get("url")})
        result[code]=found
    return {"provider":"FootballChartsAPI","available_league_count":len(available),
            "associations":result,"daily_no_key_request_limit":25,
            "policy":"No key, no paid plan; at most 24 results calls per batch after this catalogue request."}


def acquire_batch(catalog_path: Path,data_dir: Path,progress_path: Path,budget: int=24) -> dict[str,Any]:
    catalog=json.loads(catalog_path.read_text(encoding="utf-8"))
    discovery=discover(catalog)
    progress=json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.exists() else {"completed":{}}
    completed=progress.setdefault("completed",{})
    errors=progress.setdefault("errors",{})
    target_dir=data_dir/"football_charts_api"
    target_dir.mkdir(parents=True,exist_ok=True)
    queue=[]
    for code,entries in discovery["associations"].items():
        if not entries or code in completed:
            continue
        if len(entries)>1:
            completed[code]={"status":"BLOCKED_AMBIGUOUS_API_LEAGUE","candidates":entries}
            continue
        entry=entries[0]
        season=str(entry["seasons"][0])
        queue.append((code,entry,season))
    queue.sort(key=lambda x:x[0])
    attempted=[]
    for index,(code,entry,season) in enumerate(queue[:max(0,min(DAILY_LIMIT-1,budget))]):
        url=f"{BASE}/leagues/{entry['league']}/results/?season={season}"
        try:
            payload=_get_json(url)
            snapshot=normalize_results(payload,code,str(entry["league"]),season)
            target=target_dir/f"{code.lower()}-{snapshot['season']}.json"
            target.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            completed[code]={"status":"ACQUIRED","season":season,
                             "match_count":snapshot["match_count"],"file":str(target)}
            errors.pop(code,None)
            attempted.append({"association":code,"status":"ACQUIRED","match_count":snapshot["match_count"]})
        except Exception as exc:
            if "HTTP_429" in str(exc):
                attempted.append({"association":code,"status":"RATE_LIMIT_REACHED","reason":str(exc)})
                break
            errors[code]={"status":"ACQUISITION_ERROR","reason":str(exc)}
            attempted.append({"association":code,"status":"ERROR_RETRY_PENDING","reason":str(exc)})
        time.sleep(3.1)
    progress["completed"]=completed
    progress["discovery"]=discovery
    progress["auth_mode"]="FREE_KEY_200_PER_DAY" if API_KEY else "NO_KEY_25_PER_DAY"
    progress["daily_limit"]=DAILY_LIMIT
    progress["updated_at_utc"]=datetime.now(timezone.utc).isoformat()
    progress["pending_count"]=sum(1 for code,entries in discovery["associations"].items()
                                  if entries and code not in completed)
    progress_path.parent.mkdir(parents=True,exist_ok=True)
    progress_path.write_text(json.dumps(progress,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return {"discovery":discovery,"attempted":attempted,"completed_count":len(completed),
            "pending_count":progress["pending_count"],"progress_file":str(progress_path)}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--catalog",default="contract58321_build/data/uefa_top_flights.json")
    p.add_argument("--data-dir",default="contract58321_build/data")
    p.add_argument("--progress",default="contract58321_build/data/football_charts_api_progress.json")
    p.add_argument("--budget",type=int,default=200)
    a=p.parse_args()
    result=acquire_batch(Path(a.catalog),Path(a.data_dir),Path(a.progress),a.budget)
    print(json.dumps({"available_league_count":result["discovery"]["available_league_count"],
                      "matched_associations":[code for code,items in result["discovery"]["associations"].items() if items],
                      "auth_mode":"FREE_KEY_200_PER_DAY" if API_KEY else "NO_KEY_25_PER_DAY",
                      "daily_limit":DAILY_LIMIT,
                      "attempted":result["attempted"],"completed_count":result["completed_count"],
                      "pending_count":result["pending_count"]},ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
