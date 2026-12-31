from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib
import numpy as np
import pytest

from contract58321_fusion import (
    ENGINE_NAMES, FusionBlocked, fit_fusion_calibration, fuse_decisions, fuse_run1_decision,
)

MODEL_SHA256 = {name: hashlib.sha256(("engine-" + name).encode()).hexdigest()
                 for name in ENGINE_NAMES}


def _row(i, day, actual, probs):
    return {
        "match_id": f"m-{i}",
        "kickoff_utc": (datetime(2024,1,1,tzinfo=timezone.utc)+timedelta(days=day)).isoformat(),
        "actual_class": actual,
        "out_of_fold": True,
        "evidence_class": "REAL",
        "evidence_sha256": hashlib.sha256(f"evidence-{i}".encode()).hexdigest(),
        "engine_model_sha256": dict(MODEL_SHA256),
        "engine_probabilities": {name: probs[j] for j,name in enumerate(ENGINE_NAMES)},
    }


def _corpora():
    def make_rows(n, seed, day_offset, id_offset):
        rng=np.random.default_rng(seed)
        rows=[]
        for i in range(n):
            latent=rng.dirichlet([3.0,3.0,3.0])
            actual=int(rng.choice(3,p=latent))
            probs=[]
            for _ in range(4):
                p=rng.dirichlet(np.maximum(latent*25.0,0.2))
                probs.append({k:float(p[z]) for z,k in enumerate(("1","X","2"))})
            rows.append(_row(id_offset+i,day_offset+i,("1","X","2")[actual],probs))
        return rows
    return make_rows(400,11,0,0),make_rows(900,21,500,1000)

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
        fuse_decisions(engine_outputs=outputs,calibration_artifact=artifact,current_engine_sha256=MODEL_SHA256)



def test_fusion_rejects_stale_engine_source_identity():
    train,hold=_corpora()
    artifact=fit_fusion_calibration(calibration_rows=train,holdout_rows=hold)
    outputs={name:{"run1":{"1":0.78,"X":0.12,"2":0.10},
                   "run2l":{"1":0.30,"X":0.42,"2":0.28}} for name in ENGINE_NAMES}
    stale=dict(MODEL_SHA256); stale[ENGINE_NAMES[0]]="0"*64
    with pytest.raises(FusionBlocked,match="source SHA-256"):
        fuse_decisions(engine_outputs=outputs,calibration_artifact=artifact,
                       current_engine_sha256=stale)


def test_run2l_hard_zeroes_home_and_run1_class():
    train,hold=_corpora()
    artifact=fit_fusion_calibration(calibration_rows=train,holdout_rows=hold)
    outputs={name:{"run1":{"1":0.78,"X":0.12,"2":0.10},
                   "run2l":{"1":0.30,"X":0.42,"2":0.28}} for name in ENGINE_NAMES}
    result=fuse_decisions(engine_outputs=outputs,calibration_artifact=artifact,current_engine_sha256=MODEL_SHA256)
    assert result["run1"]["selected"]=="1"
    assert result["run2l"]["probabilities_after_hard_zero"]["1"]==0
    assert abs(result["run2l"]["probabilities_after_hard_zero"]["X"]-0.60)<1e-8
    assert abs(result["run2l"]["probabilities_after_hard_zero"]["2"]-0.40)<1e-8

def test_run1_only_fusion_produces_pre_run2l_freeze_candidate():
    train, hold = _corpora()
    artifact = fit_fusion_calibration(calibration_rows=train, holdout_rows=hold)
    outputs = {name: {"1": 0.78, "X": 0.12, "2": 0.10} for name in ENGINE_NAMES}
    result = fuse_run1_decision(
        engine_outputs=outputs, calibration_artifact=artifact,
        current_engine_sha256=MODEL_SHA256)
    assert result["status"] == "RUN1_CALIBRATED_DECISION_READY_FOR_SIGNED_FREEZE"
    assert result["selected"] == "1"
    assert result["top_margin"] > 0.02
    assert result["freeze_authorized"] is False
