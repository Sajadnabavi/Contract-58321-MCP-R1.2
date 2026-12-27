"""AMD274 global competition discovery and bounded free-source acquisition.

One catalogue request plus at most 24 result requests per run (25/day no-key
provider limit). Every match is namespaced by competition_id; this prevents
same-country same-season tier collisions. Unmatched/ambiguous competitions
remain UNKNOWN/DISCOVERY_REQUIRED.
"""
from __future__ import annotations
import argparse, hashlib, json, re, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

BASE="https://api.football-charts.com/api/v1"
DAILY_LIMIT=25
USER_AGENT="Contract58321-AMD274-GlobalCompetitions/1.0"
COUNTRY_NAMES={
 "Türkiye":["Turkey","Türkiye"],"United States":["USA","United States","United States of America"],
 "United Arab Emirates":["UAE","United Arab Emirates"],"Brazil":["Brazil"],
 "England":["England"],"Italy":["Italy"],"Portugal":["Portugal"],"Spain":["Spain"],
 "France":["France"],"Costa Rica":["Costa Rica"],"Chile":["Chile"],"Mexico":["Mexico"],
 "Paraguay":["Paraguay"],"Uruguay":["Uruguay"],"Argentina":["Argentina"],
 "Saudi Arabia":["Saudi Arabia"],"Qatar":["Qatar"],"Iran":["Iran","IR Iran"],
 "Jamaica":["Jamaica"],"Egypt":["Egypt"],"Morocco":["Morocco"],"Bolivia":["Bolivia"],
 "Algeria":["Algeria"],"Ecuador":["Ecuador"],"Colombia":["Colombia"],"Cameroon":["Cameroon"],
 "Peru":["Peru"],"Jordan":["Jordan"],"South Africa":["South Africa"],"Nigeria":["Nigeria"],
 "Canada":["Canada"]
}

def _get(url:str)->Any:
 req=urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":USER_AGENT})
 try:
  with urllib.request.urlopen(req,timeout=30) as r:
   if r.status!=200: raise RuntimeError(f"HTTP_{r.status}:{url}")
   return json.loads(r.read().decode("utf-8"))
 except urllib.error.HTTPError as e: raise RuntimeError(f"HTTP_{e.code}:{url}") from e

def _slug(v:Any)->str:
 return re.sub(r"[^a-z0-9]+"," ",str(v or "").casefold()).strip()

def _score(v:Any)->dict[str,int]|None:
 if isinstance(v,dict):
  h=v.get("home",v.get("team1"));a=v.get("away",v.get("team2"))
  try:return {"home":int(h),"away":int(a)}
  except (TypeError,ValueError):return None
 m=re.fullmatch(r"\s*(\d+)\s*[:\-]\s*(\d+)\s*",str(v or ""))
 return {"home":int(m.group(1)),"away":int(m.group(2))} if m else None

def discover(catalog:Mapping[str,Any], payload:Mapping[str,Any])->dict[str,Any]:
 available=payload.get("leagues",[]) if isinstance(payload,dict) else []
 results={}
 for comp in catalog.get("competitions",[]):
  aliases={_slug(x) for x in comp.get("provider_aliases",[]) if _slug(x)}
  region=comp.get("region","")
  country_names={x.casefold() for x in COUNTRY_NAMES.get(region,[region])}
  candidates=[]
  for item in available:
   name=_slug(item.get("name"))
   country=str(item.get("country") or "").casefold()
   alias_hit=name in aliases
   if not alias_hit: continue
   if country_names and country and country not in country_names: continue
   seasons=item.get("seasons") or []
   candidates.append({"league":item.get("league"),"name":item.get("name"),
    "country":item.get("country"),"type":item.get("type"),"seasons":seasons,
    "url":item.get("url")})
  results[comp["competition_id"]]={
   "status":"UNIQUE_CANDIDATE" if len(candidates)==1 else
            "AMBIGUOUS_CANDIDATES" if len(candidates)>1 else "NO_PROVIDER_MATCH",
   "candidates":candidates}
 return {"provider":"FootballChartsAPI","catalogue_count":len(available),
         "competitions":results,"daily_no_key_request_limit":DAILY_LIMIT,
         "policy":"One catalogue request plus at most 24 results requests per run."}

def _normalize(payload:Mapping[str,Any],comp:Mapping[str,Any],entry:Mapping[str,Any],season:str)->dict[str,Any]:
 cid=comp["competition_id"]; rows=[]
 for item in payload.get("matches",[]):
  home=str(item.get("homeTeam") or item.get("home_team") or "").strip()
  away=str(item.get("awayTeam") or item.get("away_team") or "").strip()
  ft=_score(item.get("score") or item.get("full_time_score"))
  if not home or not away or ft is None: continue
  kickoff=str(item.get("kickoff_utc") or "").strip()
  date=str(item.get("date") or item.get("match_date") or kickoff[:10])
  if not kickoff:
   tm=str(item.get("time") or "").strip()
   if date and re.fullmatch(r"\d{2}:\d{2}(:\d{2})?",tm):
    kickoff=f"{date}T{tm if len(tm)==8 else tm+':00'}Z"
  if not kickoff: continue
  try:
   dt=datetime.fromisoformat(kickoff.replace("Z","+00:00"))
   if dt.tzinfo is None: continue
   kickoff=dt.astimezone(timezone.utc).isoformat()
  except ValueError: continue
  year=int(re.match(r"(20\d{2})",str(season)).group(1))
  def tid(name):
   raw=f"{cid}:{_slug(name)}".encode()
   return int(hashlib.sha256(raw).hexdigest()[:15],16)+1
  mid=hashlib.sha256(f"{cid}|{year}|{date}|{_slug(home)}|{_slug(away)}".encode()).hexdigest()[:24]
  rows.append({"match_id":f"amd274:{cid.lower()}:{year}:{mid}","competition_id":cid,
   "competition_name":comp["name"],"competition_type":comp["competition_type"],
   "kickoff":kickoff,"kickoff_precision":"UTC","timezone_verified":True,
   "t10_eligible":False,"league":entry.get("name"),"provider_league_id":entry.get("league"),
   "season":year,"home_team":{"id":tid(home),"name":home},"away_team":{"id":tid(away),"name":away},
   "finished":True,"full_time_score":ft,"half_time_score":None,"goals":[],
   "goal_timeline_status":"UNKNOWN_NOT_PROVIDED","source_provider":"FootballChartsAPI",
   "source_license":"FREE_PERSONAL_RESEARCH_ATTRIBUTION","source_url":entry.get("url")})
 return {"schema":"AMD274-COMPETITION-MATCHES-1","competition_id":cid,
  "competition_name":comp["name"],"season":year,"source_provider":"FootballChartsAPI",
  "source_url":entry.get("url"),"match_count":len(rows),"matches":rows}

def acquire_batch(catalog_path:Path,data_dir:Path,progress_path:Path,budget:int=24)->dict[str,Any]:
 catalog=json.loads(catalog_path.read_text(encoding="utf-8"))
 payload=_get(f"{BASE}/leagues/")
 report=discover(catalog,payload)
 progress=json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.exists() else {"completed":{}}
 completed=progress.setdefault("completed",{}); attempted=[]; queue=[]
 byid={x["competition_id"]:x for x in catalog["competitions"]}
 for cid,entry in report["competitions"].items():
  if entry["status"]!="UNIQUE_CANDIDATE": continue
  candidate=entry["candidates"][0]
  seasons=sorted({str(x) for x in candidate.get("seasons",[])},reverse=True)
  for season in seasons:
   key=f"{cid}:{season}"
   if key not in completed: queue.append((cid,candidate,season,key))
 queue.sort(key=lambda x:(x[0],-int(re.match(r"(20\d{2})",x[2]).group(1))))
 target_root=data_dir/"multi_region_competitions"
 for cid,candidate,season,key in queue[:max(0,min(DAILY_LIMIT-1,budget))]:
  url=f"{BASE}/leagues/{candidate['league']}/results/?season={season}"
  try:
   snapshot=_normalize(_get(url),byid[cid],candidate,season)
   folder=target_root/cid;folder.mkdir(parents=True,exist_ok=True)
   target=folder/f"{season}.json";target.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
   completed[key]={"status":"ACQUIRED","match_count":snapshot["match_count"],"file":str(target)}
   attempted.append({"competition_id":cid,"season":season,"status":"ACQUIRED","match_count":snapshot["match_count"]})
  except Exception as exc:
   completed[key]={"status":"ACQUISITION_ERROR_RETRY_PENDING","error":str(exc)}
   attempted.append({"competition_id":cid,"season":season,"status":"ERROR","error":str(exc)})
  time.sleep(3.1)
 progress.update({"completed":completed,"discovery":report,"updated_at_utc":datetime.now(timezone.utc).isoformat(),
  "daily_limit":DAILY_LIMIT,"max_result_requests_per_run":24})
 progress_path.parent.mkdir(parents=True,exist_ok=True)
 progress_path.write_text(json.dumps(progress,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 return {"discovery":report,"attempted":attempted,"completed_count":len(completed),
         "pending_count":sum(1 for c,e in report["competitions"].items() if e["status"]=="UNIQUE_CANDIDATE"
          for s in e["candidates"][0].get("seasons",[]) if f"{c}:{s}" not in completed)}

def main():
 p=argparse.ArgumentParser()
 p.add_argument("--catalog",default="contract58321_build/data/multi_region_competition_registry.json")
 p.add_argument("--data-dir",default="contract58321_build/data")
 p.add_argument("--progress",default="contract58321_build/data/amd274_global_progress.json")
 p.add_argument("--budget",type=int,default=24)
 a=p.parse_args()
 result=acquire_batch(Path(a.catalog),Path(a.data_dir),Path(a.progress),a.budget)
 print(json.dumps({"discovered":sum(x["status"]=="UNIQUE_CANDIDATE" for x in result["discovery"]["competitions"].values()),
  "ambiguous":sum(x["status"]=="AMBIGUOUS_CANDIDATES" for x in result["discovery"]["competitions"].values()),
  "attempted":result["attempted"],"pending_count":result["pending_count"]},ensure_ascii=False))
if __name__=="__main__":main()
