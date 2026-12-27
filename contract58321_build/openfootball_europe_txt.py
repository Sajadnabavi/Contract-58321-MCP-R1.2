"""Import public-domain OpenFootball Europe/World Football.TXT league files.

Only the catalogued men's senior top division is accepted. Dates are stored at
day precision because source-local kickoff times do not carry a verified
stadium timezone. Goal-side event timelines are emitted only when scorer
minutes reconcile exactly with the full-time score.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import urllib.request
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

EUROPE_ZIP="https://codeload.github.com/openfootball/europe/zip/refs/heads/master"
WORLD_RAW="https://raw.githubusercontent.com/openfootball/world/master/"
LICENSE="Public Domain"

DIR_CODES={
"albania":"AL","andorra":"AD","armenia":"AM","azerbaijan":"AZ","belarus":"BY",
"bulgaria":"BG","croatia":"HR","cyprus":"CY","czech-republic":"CZ",
"denmark":"DK","estonia":"EE","faroe-islands":"FO","finland":"FI","france":"FR",
"georgia":"GE","gibraltar":"GI","greece":"GR","hungary":"HU","iceland":"IS",
"ireland":"IE","kosovo":"XK","latvia":"LV","lithuania":"LT",
"luxembourg":"LU","malta":"MT","moldova":"MD","montenegro":"ME","netherlands":"NL",
"north-macedonia":"MK","northern-ireland":"XI","norway":"NO","poland":"PL",
"portugal":"PT","romania":"RO","russia":"RU","san-marino":"SM","scotland":"SC",
"serbia":"RS","slovakia":"SK","slovenia":"SI","sweden":"SE","switzerland":"CH",
"turkey":"TR","ukraine":"UA","wales":"WA",
}
WORLD_FILES={
"IL":[
"middle-east/israel/2023-24_il1.txt",
"middle-east/israel/2024-25_il1.txt",
],
"KZ":[
"asia/kazakhstan/2023_kz1.txt",
"asia/kazakhstan/2024_kz1.txt",
"asia/kazakhstan/2025_kz1.txt",
],
}
MONTHS={m.lower():i for i,m in enumerate(
    ("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"),1)}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+","-",value.casefold()).strip("-")


def _team_id(code: str,name: str) -> int:
    digest=hashlib.sha256(f"{code.lower()}:{_slug(name)}".encode("utf-8")).hexdigest()
    return int(digest[:15],16)+1


def _match_id(code: str,season: int,match_date: str,home: str,away: str) -> str:
    raw=f"{code.lower()}|{season}|{match_date}|{_slug(home)}|{_slug(away)}"
    digest=hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"europe:{code.lower()}:{season}:{digest}"


def _date_line(line: str,season: int,calendar_year: bool) -> str | None:
    value=line.strip()
    iso=re.match(r"^(20\d{2})-(\d{1,2})-(\d{1,2})$",value)
    if iso:
        try: return date(int(iso.group(1)),int(iso.group(2)),int(iso.group(3))).isoformat()
        except ValueError: return None
    m=re.match(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+([A-Za-z]{3})\s+(\d{1,2})(?:\s+(20\d{2}))?(?:\s+.*)?$",value)
    if not m:
        return None
    month=MONTHS.get(m.group(1).lower())
    if not month:
        return None
    year=int(m.group(3)) if m.group(3) else (
        season if calendar_year or month>=7 else season+1
    )
    try: return date(year,month,int(m.group(2))).isoformat()
    except ValueError: return None


def _parse_match_line(line: str) -> tuple[str,str,dict[str,int]|None,dict[str,int]|None,str|None] | None:
    raw=line.strip()
    if not raw or raw.startswith(("#","=","▪","(")):
        return None
    time_match=re.match(r"^(\d{1,2}:\d{2})\s+(.*)$",raw)
    local_time=time_match.group(1) if time_match else None
    body=time_match.group(2) if time_match else raw
    # Common Football.TXT format: Home v Away 2-1 (1-0).
    if re.search(r"\s+v\s+",body):
        home,tail=re.split(r"\s+v\s+",body,maxsplit=1)
        score_match=re.search(
            r"\s+(\d+)\s*[-–:]\s*(\d+)(?:\s+\((\d+)\s*[-–:]\s*(\d+)\))?\s*$",tail
        )
        if score_match:
            away=tail[:score_match.start()].strip()
            ft={"home":int(score_match.group(1)),"away":int(score_match.group(2))}
            ht=({"home":int(score_match.group(3)),"away":int(score_match.group(4))}
                if score_match.group(3) is not None else None)
        else:
            away=tail.strip(); ft=None; ht=None
        if home.strip() and away:
            return home.strip(),away,ft,ht,local_time
        return None
    # Alternate format: Home 2-1 (1-0) Away or Home 2-1 Away.
    score_match=re.match(
        r"^(.*?)\s+(\d+)\s*[-–:]\s*(\d+)(?:\s+\((\d+)\s*[-–:]\s*(\d+)\))?\s+(.+?)\s*$",body
    )
    if score_match:
        home=score_match.group(1).strip()
        away=score_match.group(6).strip()
        ft={"home":int(score_match.group(2)),"away":int(score_match.group(3))}
        ht=({"home":int(score_match.group(4)),"away":int(score_match.group(5))}
            if score_match.group(4) is not None else None)
        if home and away:
            return home,away,ft,ht,local_time
    return None


def _goal_events(scorer_text: str,ft: dict[str,int]) -> tuple[list[dict[str,int]],str]:
    text=scorer_text.strip()
    if not text or text[0] not in "([": 
        return [],"UNKNOWN_INCOMPLETE"
    closing=")" if text[0]=="(" else "]"
    if closing not in text:
        return [],"UNKNOWN_INCOMPLETE"
    text=text[1:text.rfind(closing)]
    parts=text.split(";",1)
    def minutes(part: str) -> list[int]:
        found=[]
        for m in re.finditer(r"(?<!\d)(\d{1,3})(?:\s*\+\s*(\d{1,2}))?\s*['′’]",part):
            found.append(int(m.group(1))+int(m.group(2) or 0))
        return found
    if len(parts)==2:
        home_minutes=minutes(parts[0]); away_minutes=minutes(parts[1])
    elif ft["away"]==0 and ft["home"]>0:
        home_minutes=minutes(parts[0]); away_minutes=[]
    elif ft["home"]==0 and ft["away"]>0:
        home_minutes=[]; away_minutes=minutes(parts[0])
    else:
        return [],"UNKNOWN_SIDE_ATTRIBUTION"
    if len(home_minutes)!=ft["home"] or len(away_minutes)!=ft["away"]:
        return [],"UNKNOWN_SCORE_MINUTE_MISMATCH"
    events=sorted([(m,"home") for m in home_minutes]+[(m,"away") for m in away_minutes],
                  key=lambda x:x[0])
    if len({m for m,_ in events})!=len(events):
        return [],"UNKNOWN_SAME_MINUTE_ORDER"
    h=a=0; output=[]
    for minute,side in events:
        if side=="home": h+=1
        else: a+=1
        output.append({"matchMinute":minute,"scoreTeam1":h,"scoreTeam2":a})
    if (h,a)!=(ft["home"],ft["away"]):
        return [],"UNKNOWN_FINAL_SCORE_MISMATCH"
    return output,"COMPLETE"


def parse_football_txt(content: str,association_code: str,season_text: str,
                       source_url: str,league_name: str="") -> dict[str,Any]:
    sm=re.match(r"(20\d{2})",season_text)
    if not sm:
        raise ValueError(f"unrecognized season: {season_text}")
    season=int(sm.group(1))
    calendar_year="-" not in season_text
    current_date=None
    current_local_time=None
    current_stage=None
    matches=[]
    pending=None
    def flush():
        nonlocal pending
        if pending is None:
            return
        ft=pending["full_time_score"]
        goals=[]; status="UNKNOWN_NO_SCORER_TIMELINE"
        if ft == {"home":0,"away":0}:
            goals,status=[],"COMPLETE"
        elif ft is not None and pending["scorer_text"]:
            goals,status=_goal_events(" ".join(pending["scorer_text"]),ft)
        pending["goals"]=goals
        pending["goal_timeline_status"]=status
        pending["goal_minutes"]=[g["matchMinute"] for g in goals]
        matches.append(pending)
        pending=None
    for raw in content.splitlines():
        line=raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("="):
            if "|" in line:
                league_name=line.split("|",1)[1].strip()
            continue
        if line.startswith(("▪","•")) or re.match(r"^(?:Matchday|Round|Stage)\s+",line,re.I):
            current_stage=line.lstrip("▪• ").strip()
            continue
        parsed_date=_date_line(line,season,calendar_year)
        if parsed_date:
            flush(); current_date=parsed_date
            tm=re.search(r"\b(\d{1,2}:\d{2})\b",line)
            current_local_time=tm.group(1) if tm else None
            continue
        if line.startswith(("(","[")) and pending is not None:
            pending["scorer_text"].append(line)
            continue
        parsed=_parse_match_line(raw)
        if parsed:
            flush()
            if current_date is None:
                continue
            home,away,ft,ht,local_time=parsed
            local_time=local_time or current_local_time
            pending={
                "match_id":_match_id(association_code,season,current_date,home,away),
                "kickoff":f"{current_date}T00:00:00Z",
                "kickoff_precision":"DATE_ONLY",
                "timezone_verified":False,
                "t10_eligible":False,
                "local_kickoff_time":local_time,
                "league":league_name or association_code,
                "league_shortcut":association_code.lower(),
                "association_code":association_code,
                "season":season,
                "home_team":{"id":_team_id(association_code,home),"name":home},
                "away_team":{"id":_team_id(association_code,away),"name":away},
                "finished":ft is not None,
                "full_time_score":ft,
                "half_time_score":ht,
                "goals":[],
                "goal_minutes":[],
                "goal_timeline_status":"UNKNOWN_NO_SCORER_TIMELINE",
                "scorer_text":[],
                "stage":current_stage,
                "source_status":"REAL_PROVIDER_DATA",
                "source_provider":"OpenFootballTXT",
                "source_license":LICENSE,
                "source_url":source_url,
            }
    flush()
    for match in matches:
        match.pop("scorer_text",None)
    return {
        "provider":"OpenFootballTXT","association_code":association_code,
        "season":season,"league":league_name or association_code,
        "retrieved_at_utc":datetime.now(timezone.utc).isoformat(),
        "source_url":source_url,"license":LICENSE,
        "match_count":len(matches),
        "completed_count":sum(1 for m in matches if m["finished"]),
        "goal_timeline_complete_count":sum(1 for m in matches if m["goal_timeline_status"]=="COMPLETE"),
        "matches":matches,
        "limitations":["Kickoff time is local source time and timezone is not verified; chronology is day-level only.",
                       "Goal events are used only when scorer minutes reconcile exactly with full-time score.",
                       "No shot/chance denominators, xG, lineups, player absences or coach event data."],
    }


def acquire(output_dir: Path) -> dict[str,Any]:
    request=urllib.request.Request(EUROPE_ZIP,headers={"User-Agent":"Contract58321-AMD273/1.0"})
    with urllib.request.urlopen(request,timeout=90) as response:
        archive=zipfile.ZipFile(io.BytesIO(response.read()))
    selected={}
    for name in archive.namelist():
        if not name.endswith(".txt"):
            continue
        parts=name.split("/")
        if len(parts)<3:
            continue
        directory=parts[1]
        code=DIR_CODES.get(directory)
        filename=parts[-1]
        m=re.fullmatch(r"(20\d{2}(?:-\d{2})?)_([a-z0-9]+1)(-full)?\.txt",filename,re.I)
        if not code or not m:
            continue
        season_text=m.group(1)
        year=int(season_text[:4])
        if not 2021<=year<=2026:
            continue
        key=(code,year)
        priority=2 if m.group(3) else 1
        old=selected.get(key)
        if old is None or priority>old[0]:
            selected[key]=(priority,name,season_text,code)
    # Israel and Kazakhstan are in OpenFootball's public-domain world archive.
    world_paths=[p for ps in WORLD_FILES.values() for p in ps]
    world_payload={}
    for path in world_paths:
        url=WORLD_RAW+path
        req=urllib.request.Request(url,headers={"User-Agent":"Contract58321-AMD273/1.0"})
        try:
            with urllib.request.urlopen(req,timeout=45) as response:
                world_payload[path]=response.read().decode("utf-8")
        except Exception:
            continue
    for code,paths in WORLD_FILES.items():
        for path in paths:
            content=world_payload.get(path)
            if content is None:
                continue
            filename=path.rsplit("/",1)[-1]
            m=re.fullmatch(r"(20\d{2}(?:-\d{2})?)_[a-z0-9]+1\.txt",filename,re.I)
            if not m:
                continue
            season_text=m.group(1); year=int(season_text[:4])
            selected[(code,year)]=(3,path,season_text,code)
    output_dir.mkdir(parents=True,exist_ok=True)
    report={}
    for (code,year),(priority,path,season_text,_) in sorted(selected.items()):
        if path in world_payload:
            content=world_payload[path]
            url=WORLD_RAW+path
        else:
            content=archive.read(path).decode("utf-8-sig")
            url=f"https://raw.githubusercontent.com/openfootball/europe/master/{path.split('/',1)[1]}"
        league_name=""
        parsed=parse_football_txt(content,code,season_text,url,league_name)
        source_sha256=hashlib.sha256(content.encode("utf-8")).hexdigest()
        parsed["source_sha256"]=source_sha256
        target=output_dir/f"{code.lower()}-{year}.json"
        target.write_text(json.dumps(parsed,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        report.setdefault(code,{})[str(year)]={
            "status":"ACQUIRED","match_count":parsed["match_count"],
            "completed_count":parsed["completed_count"],
            "goal_timeline_complete_count":parsed["goal_timeline_complete_count"],
            "source_sha256":source_sha256,
            "file":target.name,"source_path":path,
        }
    return {
        "provider":"OpenFootball Europe/World Football.TXT",
        "license":LICENSE,"source_repositories":["openfootball/europe","openfootball/world"],
        "leagues_acquired":len(report),
        "season_count":sum(len(v) for v in report.values()),
        "leagues":report,
        "limitations":["Historical source dates are day-level unless timezone verified separately.",
                       "Goal-side timeline coverage is reported per league-season; missing timelines remain UNKNOWN."],
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output-dir",default="contract58321_build/data/openfootball_europe")
    p.add_argument("--report",default="contract58321_build/data/openfootball_europe_report.json")
    a=p.parse_args()
    result=acquire(Path(a.output_dir))
    out=Path(a.report);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"leagues_acquired":result["leagues_acquired"],
                      "season_count":result["season_count"],"report":str(out)}))


if __name__=="__main__":
    main()
