"""Freeze only paired, statistically improved rolling-origin candidates.

This promotion creates a results-only diagnostic registry. It never authorizes
the contract's public final 1X2 or Double Chance output.
"""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

CLASSES=("1","X","2")


def _eligible(model: Mapping[str, Any]) -> bool:
    if model.get("status") != "ROLLING_ORIGIN_VALIDATED_CANDIDATE":
        return False
    if model.get("live_identity_verified") is not True:
        return False
    if not model.get("training_end_utc") or not model.get("validation_end_utc"):
        return False
    if model["training_end_utc"] >= model["validation_end_utc"]:
        return False
    keys=model.get("feature_keys") or []
    coeff=model.get("coefficients") or {}
    if not keys or set(coeff) != set(CLASSES):
        return False
    if any(set(coeff[c]) != set(keys) | {"__intercept__"} for c in CLASSES):
        return False
    metrics=model.get("model_holdout") or {}
    baseline=model.get("baseline_holdout") or {}
    ci=model.get("bootstrap_delta") or {}
    if metrics.get("n",0) < 250:
        return False
    if not (metrics.get("brier",1) < baseline.get("brier",0)
            and metrics.get("log_loss",99) < baseline.get("log_loss",0)):
        return False
    if not (ci.get("brier_delta_95pct",[0,0])[1] < 0
            and ci.get("log_loss_delta_95pct",[0,0])[1] < 0):
        return False
    return True


def promote(candidate: Mapping[str, Any], source_sha: str = "") -> dict[str, Any]:
    eligible={}
    for league, runs in (candidate.get("models") or {}).items():
        if all(run in runs and _eligible(runs[run]) for run in ("RUN1","RUN2L")):
            eligible[league]={run:runs[run] for run in ("RUN1","RUN2L")}
    return {
        "amendment":"AMD272",
        "registry_status":"PAIRED_ROLLING_ORIGIN_RESULTS_ONLY_DIAGNOSTIC",
        "provider":"OpenLigaDB",
        "billing":"FREE_ONLY",
        "source_commit":source_sha or None,
        "generated_at_utc":datetime.now(timezone.utc).isoformat(),
        "models":eligible,
        "accepted_leagues":sorted(eligible),
        "release_authorized":False,
        "release_policy":"This registry can generate candidate probabilities for diagnostic inspection only. Final contract 1X2 and Double Chance remain BLOCKED until an untouched future holdout, complete draw chance/time-in-state evidence, lineup/player/coach inputs, and full acceptance are satisfied.",
    }


def main() -> int:
    p=argparse.ArgumentParser()
    p.add_argument("--input",required=True)
    p.add_argument("--output",required=True)
    p.add_argument("--source-sha",default="")
    p.add_argument("--github-output",default="")
    a=p.parse_args()
    candidate=json.loads(Path(a.input).read_text(encoding="utf-8"))
    result=promote(candidate,a.source_sha)
    promoted=bool(result["accepted_leagues"])
    out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    if a.github_output:
        with open(a.github_output,"a",encoding="utf-8") as f:
            f.write(f"promoted={'true' if promoted else 'false'}\n")
            f.write("registry_written=true\n")
    print(json.dumps({"promoted":promoted,"accepted_leagues":result["accepted_leagues"]}))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
