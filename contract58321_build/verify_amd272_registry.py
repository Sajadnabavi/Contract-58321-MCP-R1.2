"""Exercise the frozen paired AMD272 registry against a real future fixture."""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from pathlib import Path

from contract58321_amd257_pipeline import run_pipeline


def verify(repo_root: Path, league: str = "bl1") -> dict:
    data_dir=repo_root/"data"/"openligadb"
    snapshot_path=data_dir/f"{league}-2026.json"
    snapshot=json.loads(snapshot_path.read_text(encoding="utf-8"))
    registry=json.loads((repo_root/"data"/"amd272"/"calibration-candidate.json").read_text(encoding="utf-8"))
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
        raise RuntimeError("NO_FUTURE_FIXTURE_AFTER_VALIDATION_WINDOW")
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
            raise RuntimeError(f"{run_id}_CANDIDATE_NOT_EXECUTED:{candidate}")
        if abs(sum(candidate["probabilities"].values())-1.0)>1e-10:
            raise RuntimeError(f"{run_id}_PROBABILITIES_NOT_NORMALIZED")
        if candidate.get("release_authorized") is not False:
            raise RuntimeError(f"{run_id}_INCORRECT_RELEASE_AUTHORIZATION")
    fc=result.get("forecast_classes") or {}
    if fc.get("final_1x2") != "BLOCKED_NOT_CALIBRATED":
        raise RuntimeError("FINAL_1X2_RELEASE_GATE_DID_NOT_REMAIN_BLOCKED")
    if fc.get("double_chance_union") != "BLOCKED_NOT_CALIBRATED":
        raise RuntimeError("DOUBLE_CHANCE_RELEASE_GATE_DID_NOT_REMAIN_BLOCKED")
    return {
        "status":"PAIRED_ROLLING_ORIGIN_CANDIDATE_CONSUMER_VERIFIED",
        "pipeline_status":result.get("status"),
        "league":league,
        "fixture":{"match_id":fixture.get("match_id"),"kickoff":fixture["kickoff"],
                   "home":fixture["home_team"]["name"],"away":fixture["away_team"]["name"]},
        "validation_end_utc":validation_end,
        "run1":run1,"run2l":run2,
        "final_1x2_release":fc.get("final_1x2"),
        "double_chance_release":fc.get("double_chance_union"),
        "final_contract_release_authorized":False,
    }

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--repo-root",default="contract58321_build")
    p.add_argument("--output",default="")
    a=p.parse_args()
    result=verify(Path(a.repo_root))
    raw=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:
        Path(a.output).write_text(raw+"\n",encoding="utf-8")
    print(raw)


if __name__=="__main__":
    main()
