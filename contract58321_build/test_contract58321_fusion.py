from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import numpy as np
import pytest

from contract58321_fusion import (
    ENGINE_NAMES, FusionBlocked, fit_fusion_calibration, fuse_decisions,
)


def _row(i, day, actual, probs):
    return {
        "match_id": f"m-{i}",
        "kickoff_utc": (datetime(2024,1,1,tzinfo=timezone.utc)+timedelta(days=day)).isoformat(),
        "actual_class": actual,
        "out_of_fold": True,
        "evidence_class": "REAL",
        "evidence_sha256": hashlib.sha256(f"evidence-{i}".encode()).hexdigest(),
        "engine_probabilities": {name: probs[j] for j,name in enumerate(ENGINE_NAMES)},
    }


def _corpora():
    rng=np.random.default_rng(42)
    train=[]; hold=[]
    for i in range(180):
        actual=("1","X","2")[i%3]
        probs=[]
        for _ in range(4):
            alpha=[3.0,3.0,3.0]
            alpha[("1","X","2").index(actual)]=12.0
            p=rng.dirichlet(alpha)
            probs.append({k:float(p[z]) for z,k in enumerate(("1","X","2"))})
        train.append(_row(i,i,actual,probs))
    for i in range(600):
        actual=("1","X","2")[i%3]
        probs=[]
        for _ in range(4):
            alpha=[3.0,3.0,3.0]
            alpha[("1","X","2").index(actual)]=12.0
            p=rng.dirichlet(alpha)
            probs.append({k:float(p[z]) for z,k in enumerate(("1","X","2"))})
        hold.append(_row(1000+i,200+i,actual,probs))
    return train,hold

def test_fusion_calibration_uses_later_holdout_and_all_four_engines():
    train,hold=_corpora()
    artifact=fit_fusion_calibration(calibration_rows=train,holdout_rows=hold)
    assert artifact["status"]=="CALIBRATED_AND_CHRONOLOGICALLY_VALIDATED"
    assert set(artifact["weights"])==set(ENGINE_NAMES)
    assert abs(sum(artifact["weights"].values())-1)<1e-8


def test_calibration_rejects_nonchronological_or_overlapping_corpus():
    train,hold=_corpora()
    early = dict(hold[0])
    early["match_id"] = "early-holdout"
    early["kickoff_utc"] = (datetime(2024,2,1,tzinfo=timezone.utc)).isoformat()
    with pytest.raises(FusionBlocked,match="strictly later"):
        fit_fusion_calibration(calibration_rows=train,holdout_rows=[early,*hold[1:]])


def test_calibration_rejects_non_oof_predictions():
    train,hold=_corpora(); train[0]["out_of_fold"]=False
    with pytest.raises(FusionBlocked,match="out-of-fold"):
        fit_fusion_calibration(calibration_rows=train,holdout_rows=hold)


def test_run1_close_margin_requires_recovery():
    train,hold=_corpora()
    artifact=fit_fusion_calibration(calibration_rows=train,holdout_rows=hold)
    outputs={name:{"run1":{"1":0.40,"X":0.39,"2":0.21},
                   "run2l":{"1":0.25,"X":0.40,"2":0.35}} for name in ENGINE_NAMES}
    with pytest.raises(FusionBlocked,match="margin"):
        fuse_decisions(engine_outputs=outputs,calibration_artifact=artifact)


def test_run2l_hard_zeroes_home_and_run1_class():
    train,hold=_corpora()
    artifact=fit_fusion_calibration(calibration_rows=train,holdout_rows=hold)
    outputs={name:{"run1":{"1":0.78,"X":0.12,"2":0.10},
                   "run2l":{"1":0.30,"X":0.42,"2":0.28}} for name in ENGINE_NAMES}
    result=fuse_decisions(engine_outputs=outputs,calibration_artifact=artifact)
    assert result["run1"]["selected"]=="1"
    assert result["run2l"]["probabilities_after_hard_zero"]["1"]==0
    assert result["run2l"]["probabilities_after_hard_zero"]["X"]==1
    assert result["run2l"]["probabilities_after_hard_zero"]["2"]==0
