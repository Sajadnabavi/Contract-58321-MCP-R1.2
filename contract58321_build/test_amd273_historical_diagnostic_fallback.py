import numpy as np

import contract58321_chronological_calibration as trainer


def test_three_season_european_history_gets_historical_diagnostic_not_false_release(monkeypatch):
    examples=[]
    for season,count in ((2023,100),(2024,100),(2025,250)):
        for i in range(count):
            examples.append({
                "season":season,
                "kickoff":f"{season}-08-{(i%28)+1:02d}T12:00:00Z",
                "label":0,
                "features":{key:0.0 for key in trainer.FEATURE_KEYS},
            })
    coef=np.zeros((3,len(trainer.FEATURE_KEYS)+1),dtype=float)
    imputation={key:0.0 for key in trainer.FEATURE_KEYS}
    monkeypatch.setattr(trainer,"_select_model",
        lambda train,valid:(coef,0.1,1.0,np.array([0.4,0.3,0.3]),np.zeros(3),imputation))
    monkeypatch.setattr(trainer,"_probs",
        lambda x,c,t,b:np.tile(np.array([0.8,0.1,0.1]),(len(x),1)))
    monkeypatch.setattr(trainer,"_metrics",
        lambda y,p:({"brier":0.50,"log_loss":0.80} if p[:,0].mean()>0.6
                    else {"brier":0.65,"log_loss":1.10}))
    monkeypatch.setattr(trainer,"_bootstrap_delta",
        lambda *args,**kwargs:{"brier_delta_95pct":[-0.2,-0.05],
                               "log_loss_delta_95pct":[-0.3,-0.05]})
    result=trainer._train(examples,"at","RUN1")
    assert result["status"]=="ROLLING_ORIGIN_VALIDATED_HISTORICAL_DIAGNOSTIC_ONLY"
    assert result["production_training_seasons"]==[2023]
    assert result["production_validation_season"]==2024
    assert result["chronology"]["historical_diagnostic_only"] is True
    assert result["release_authorized"] is False
    assert result["release_reason"].startswith("Historical rolling-origin diagnostic only")
