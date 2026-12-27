"""Exercise the frozen paired AMD272 registry against a real future fixture."""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from pathlib import Path

from contract58321_chronological_calibration import (
    load_history_matches, build_fixture_features, predict_candidate,
)


def verify(repo_root: Path, league: str = "bl1") -> dict:
    data_dir=repo_root/"data"/"openligadb"
    snapshot_path=data_dir/f"{league}-2026.json"
    snapshot=json.loads(snapshot_path.read_text(encoding="utf-8"))
    registry=json.loads((data_dir/"amd272"/"calibration-candidate.json").read_text(encoding="utf-8"))
    run_models=registry["models"][league]
    validation_end=max(run_models[r]["validation_end_utc"] for r in ("RUN1","RUN2L"))
    matches=load_history_matches(data_dir,league,snapshot)
    candidates=[]
    for m in snapshot.get("matches",[]):
        if m.get("finished") or not m.get("kickoff"):
            continue
        if m["kickoff"] <= validation_end:
            continue
        candidates.append(m)
    candidates.sort(key=lambda m:m["kickoff"])
    if not candidates:
        raise RuntimeError("NO_FUTURE_FIXTURE_AFTER_VALIDATION_WINDOW")
    fixture=candidates[0]
    home_id=fixture["home_team"]["id"]; away_id=fixture["away_team"]["id"]
    kickoff=fixture["kickoff"]
    results={}
    for run_id in ("RUN1","RUN2L"):
        features=build_fixture_features(matches,home_id,away_id,kickoff,
                                         int(fixture.get("season") or 2026),run_id)
        if features is None:
            raise RuntimeError(f"{run_id}_FEATURES_UNAVAILABLE_FOR_FIXTURE")
        result=predict_candidate(registry,league,run_id,features,kickoff)
        if result.get("status") != "EXECUTED_ROLLING_ORIGIN_RESULTS_ONLY_CANDIDATE":
            raise RuntimeError(f"{run_id}_CANDIDATE_NOT_EXECUTED:{result}")
        if abs(sum(result["probabilities"].values())-1.0)>1e-10:
            raise RuntimeError(f"{run_id}_PROBABILITIES_NOT_NORMALIZED")
        if result.get("release_authorized") is not False:
            raise RuntimeError(f"{run_id}_INCORRECT_RELEASE_AUTHORIZATION")
        results[run_id]=result
    return {
        "status":"PAIRED_ROLLING_ORIGIN_CANDIDATE_CONSUMER_VERIFIED",
        "league":league,
        "fixture":{"match_id":fixture.get("match_id"),"kickoff":kickoff,
                   "home":fixture["home_team"]["name"],"away":fixture["away_team"]["name"]},
        "validation_end_utc":validation_end,
        "run1":results["RUN1"],"run2l":results["RUN2L"],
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
