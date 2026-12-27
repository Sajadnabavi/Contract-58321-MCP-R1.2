"""Verify every promoted league's paired candidate through the native pipeline."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from contract58321_amd257_pipeline import run_pipeline


def _snapshot_path(repo_root: Path, league: str) -> Path | None:
    roots=[repo_root/"data"/"openligadb",repo_root/"data"/"european_leagues"]
    for root in roots:
        path=root/f"{league}-2026.json"
        if path.exists():
            return path
    return None


def verify_one(repo_root: Path, registry: dict, league: str) -> dict:
    snapshot_path=_snapshot_path(repo_root,league)
    if snapshot_path is None:
        raise RuntimeError(f"{league}:NO_CURRENT_SEASON_OPENLIGADB_SNAPSHOT")
    snapshot=json.loads(snapshot_path.read_text(encoding="utf-8"))
    run_models=registry["models"][league]
    validation_end=max(run_models[r]["validation_end_utc"] for r in ("RUN1","RUN2L"))
    candidates=[]
    for m in snapshot.get("matches",[]):
        if m.get("finished") or not m.get("kickoff"):
            continue
        if m["kickoff"] > validation_end:
            candidates.append(m)
    candidates.sort(key=lambda m:m["kickoff"])
    if not candidates:
        raise RuntimeError(f"{league}:NO_FUTURE_FIXTURE_AFTER_VALIDATION_WINDOW")
    fixture=candidates[0]
    result=run_pipeline(
        fixture["home_team"]["id"], fixture["away_team"]["id"], fixture["kickoff"],
        mc_samples=1000, provider="openligadb", league_shortcut=league,
        season=int(fixture.get("season") or 2026),
        snapshot_override=snapshot, allow_partial_non_t10=True,
    )
    amd=result.get("amd272_strength_draw") or {}
    run1=amd.get("run1_calibrated_results_only_candidate") or {}
    run2=amd.get("run2l_calibrated_results_only_candidate") or {}
    for run_id, candidate in (("RUN1",run1),("RUN2L",run2)):
        if candidate.get("status") != "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE":
            raise RuntimeError(f"{league}:{run_id}_CANDIDATE_NOT_EXECUTED:{candidate}")
        if abs(sum(candidate["probabilities"].values())-1.0)>1e-10:
            raise RuntimeError(f"{league}:{run_id}_PROBABILITIES_NOT_NORMALIZED")
        if candidate.get("release_authorized") is not False:
            raise RuntimeError(f"{league}:{run_id}_INCORRECT_RELEASE_AUTHORIZATION")
    fc=result.get("forecast_classes") or {}
    if fc.get("final_1x2") != "BLOCKED_NOT_CALIBRATED":
        raise RuntimeError(f"{league}:FINAL_1X2_RELEASE_GATE_DID_NOT_REMAIN_BLOCKED")
    if fc.get("double_chance_union") != "BLOCKED_NOT_CALIBRATED":
        raise RuntimeError(f"{league}:DOUBLE_CHANCE_RELEASE_GATE_DID_NOT_REMAIN_BLOCKED")
    return {
        "status":"PAIRED_ROLLING_ORIGIN_CANDIDATE_CONSUMER_VERIFIED",
        "league":league,"pipeline_status":result.get("status"),
        "fixture":{"match_id":fixture.get("match_id"),"kickoff":fixture["kickoff"],
                   "home":fixture["home_team"]["name"],"away":fixture["away_team"]["name"]},
        "validation_end_utc":validation_end,
        "run1":run1,"run2l":run2,
        "final_1x2_release":fc.get("final_1x2"),
        "double_chance_release":fc.get("double_chance_union"),
        "final_contract_release_authorized":False,
    }


def verify(repo_root: Path, league: str = "all") -> dict:
    registry_path=repo_root/"data"/"amd272"/"calibration-candidate.json"
    registry=json.loads(registry_path.read_text(encoding="utf-8"))
    leagues=registry.get("accepted_leagues") or []
    if league != "all":
        leagues=[league] if league in leagues else []
    if not leagues:
        raise RuntimeError("NO_ACCEPTED_LEAGUES_TO_VERIFY")
    verified={}
    failures={}
    for code in leagues:
        try:
            verified[code]=verify_one(repo_root,registry,code)
        except Exception as exc:
            failures[code]=str(exc)
    return {
        "status":"ALL_PROMOTED_LEAGUES_VERIFIED" if not failures else "PROMOTED_LEAGUE_VERIFICATION_INCOMPLETE",
        "accepted_league_count":len(leagues),
        "verified_league_count":len(verified),
        "verified":verified,"failures":failures,
        "final_contract_release_authorized":False,
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--repo-root",default="contract58321_build")
    p.add_argument("--league",default="all")
    p.add_argument("--output",default="")
    a=p.parse_args()
    result=verify(Path(a.repo_root),a.league)
    raw=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:
        Path(a.output).write_text(raw+"\n",encoding="utf-8")
    print(raw)
    return 0 if result["status"]=="ALL_PROMOTED_LEAGUES_VERIFIED" else 1


if __name__=="__main__":
    raise SystemExit(main())
