"""Optional football-data.org v4 adapter for historical team match results.

This adapter is deliberately narrow: it fetches match identity/date/venue/result
for form samples. It does NOT supply lineups, player minutes, xG, tactical events,
coach regimes, injuries or a valid exact T-10 snapshot. A token is required.
"""
from __future__ import annotations
import os, json, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta

BASE="https://api.football-data.org/v4"
class ProviderError(RuntimeError): pass

def _utc(s):
    d=datetime.fromisoformat(s.replace('Z','+00:00'))
    if d.tzinfo is None: raise ValueError('kickoff must be timezone-aware ISO-8601')
    return d.astimezone(timezone.utc)

def _get(url, token, timeout=20):
    req=urllib.request.Request(url,headers={"X-Auth-Token":token,"User-Agent":"Contract58321/0.1"})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as response:
            if response.status != 200: raise ProviderError(f'provider HTTP {response.status}')
            raw = response.read()
            # Record completed acquisition, not request-start time. The cutoff
            # must be checked after the full response has arrived.
            retrieved_at = datetime.now(timezone.utc)
            return json.loads(raw.decode('utf-8')), retrieved_at
    except urllib.error.HTTPError as e:
        raise ProviderError(f'football-data.org HTTP {e.code}; check token, plan and rate limit') from e
    except urllib.error.URLError as e:
        raise ProviderError(f'football-data.org network error: {e.reason}') from e

def fetch_team_matches(team_id: int, kickoff_utc: str, *, token: str|None=None, limit: int=50):
    token=token or os.getenv('FOOTBALL_DATA_TOKEN')
    if not token: raise ProviderError('FOOTBALL_DATA_TOKEN is not configured')
    if not isinstance(team_id,int) or team_id<1: raise ValueError('team_id must be a positive integer')
    if not 10<=limit<=100: raise ValueError('limit must be between 10 and 100')
    kickoff=_utc(kickoff_utc); cutoff=kickoff-timedelta(minutes=10)
    url=f'{BASE}/teams/{team_id}/matches?status=FINISHED&limit={limit}'
    payload,retrieved=_get(url,token)
    if retrieved.tzinfo is None or retrieved.utcoffset() is None:
        raise ProviderError("provider response completion timestamp must be timezone-aware")
    retrieved=retrieved.astimezone(timezone.utc)
    if retrieved>cutoff:
        raise ProviderError('completed acquisition is later than fixture T-10 cutoff; post-cutoff response blocked')
    rows=[]
    for m in payload.get('matches',[]):
        dt=_utc(m['utcDate'])
        if dt>=cutoff: continue
        home=m.get('homeTeam',{}); away=m.get('awayTeam',{})
        if home.get('id')!=team_id and away.get('id')!=team_id: continue
        score=m.get('score',{}).get('fullTime',{})
        hg,ag=score.get('home'),score.get('away')
        if hg is None or ag is None: continue
        is_home=home.get('id')==team_id
        gf,ga=(hg,ag) if is_home else (ag,hg)
        result='W' if gf>ga else 'D' if gf==ga else 'L'
        rows.append({"match_id":str(m['id']),"date":dt.isoformat(),"venue":"home" if is_home else "away",
          "opponent":(away if is_home else home).get('name'),"result":result,"goals_for":gf,"goals_against":ga,
          "competition":m.get('competition',{}).get('name'),"source_id":f"football-data-team-{team_id}","status":"REAL"})
    rows.sort(key=lambda x:x['date'],reverse=True)
    return {"team_id":team_id,"source":{"source_id":f"football-data-team-{team_id}","url":url,
      "retrieved_at":retrieved.isoformat(),"provider":"football-data.org v4","scope":"finished match results only"},
      "all_recent":rows[:10],"home_recent":[x for x in rows if x['venue']=='home'][:5],
      "away_recent":[x for x in rows if x['venue']=='away'][:5],
      "limitations":["No player/lineup/injury/coach/tactical-event/xG data","Does not create an exact T-10 snapshot","Coverage depends on competition and provider plan"]}

def acquire_run2l_samples(home_team_id:int, away_team_id:int, kickoff_utc:str, token:str|None=None):
    """Acquire independent venue-specific windows; low samples are partial, never padded."""
    h=fetch_team_matches(home_team_id,kickoff_utc,token=token)
    a=fetch_team_matches(away_team_id,kickoff_utc,token=token)
    home_rows=list(h.get('home_recent') or [])
    away_rows=list(a.get('away_recent') or [])
    counts={"home_team_home":len(home_rows),"away_team_away":len(away_rows)}
    target_met=all(v>=5 for v in counts.values())
    any_rows=any(v>0 for v in counts.values())
    return {
      "status":"EXECUTED" if target_met else ("PARTIAL_LOW_SAMPLE" if any_rows else "UNKNOWN_NO_ELIGIBLE_MATCHES"),
      "home_team_home":home_rows,"away_team_away":away_rows,
      "sample_quality":{"target_per_window":5,"actual_counts":counts,
                        "status":"TARGET_MET" if target_met else "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY",
                        "zero_sample_policy":"UNKNOWN_NO_FORECAST"},
      "sources":[h['source'],a['source']],
      "limitations":h['limitations'],
      "policy":"No match rows are padded; 1–4 real matches remain PARTIAL and empty windows remain UNKNOWN."
    }
