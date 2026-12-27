from datetime import datetime, timedelta, timezone
import pytest

from contract58321_dna import DNAEvidenceError, build_dna_package, apply_dna_coefficients


def rows(prefix, venue="home", n=5):
    now=datetime(2026,12,27,tzinfo=timezone.utc)
    out=[]
    for i in range(n):
        gf,ga=[(2,1),(1,1),(0,1),(3,0),(0,0)][i%5]
        out.append({"match_id":f"{prefix}-{i}","date":(now-timedelta(days=i+1)).isoformat(),
                    "goals_for":gf,"goals_against":ga,"result":"W" if gf>ga else "D" if gf==ga else "L",
                    "venue":venue,"status":"REAL_PROVIDER_DATA","source_id":f"src:{prefix}:{i}"})
    return out


def package():
    league=[]
    now=datetime(2026,12,27,tzinfo=timezone.utc)
    for i in range(25):
        league.append({"match_id":f"l{i}","finished":True,
                       "kickoff":(now-timedelta(days=i+1)).isoformat(),
                       "full_time_score":{"home":i%3,"away":(i+1)%3}})
    return build_dna_package(kickoff_utc="2026-12-28T20:00:00+00:00",
        run1_home=rows("r1h"),run1_away=rows("r1a","away"),
        run2l_home_home=rows("r2h"),run2l_away_away=rows("r2a","away"),
        league_matches=league)


def test_dna_profiles_are_run_specific_and_venue_scoped():
    p=package()
    assert p["status"]=="DNA_FEATURES_DERIVED"
    assert p["run1"]["home_all_venue"]["scope"]=="HOME_ALL_VENUE"
    assert p["run2l"]["home_home_only"]["scope"]=="HOME_HOME_ONLY"
    assert p["run2l"]["away_away_only"]["scope"]=="AWAY_AWAY_ONLY"
    assert p["league"]["sample_size"]==25
    assert p["independence_audit"]["team_feature_packages_separate"] is True


def test_dna_does_not_change_lambdas_without_validated_registry():
    got=apply_dna_coefficients(package(),"RUN1",1.4,1.1,None,"2026-12-28T20:00:00+00:00")
    assert got["status"]=="BLOCKED_NO_VALIDATED_COEFFICIENTS"
    assert got["adjusted_lambda"]=={"HOME":1.4,"AWAY":1.1}
    assert got["numeric_effect_applied"] is False


def test_chronological_validated_registry_consumes_feature_numerically():
    p=package()
    record={"run_id":"RUN1","scope":"home_all_venue","feature":"draw_rate","target":"HOME",
            "coefficient":0.1,"center":0.2,"scale":0.1,"dependency_group":"home_draw_profile",
            "model_id":"frozen-model-v1","validation_id":"holdout-v1",
            "training_end_utc":"2025-01-01T00:00:00+00:00",
            "holdout_start_utc":"2025-01-02T00:00:00+00:00",
            "holdout_end_utc":"2026-12-01T00:00:00+00:00","holdout_n":500,
            "baseline_brier":0.22,"model_brier":0.20,"baseline_logloss":1.05,"model_logloss":0.98}
    got=apply_dna_coefficients(p,"RUN1",1.4,1.1,[record],"2026-12-28T20:00:00+00:00")
    assert got["status"]=="EXECUTED_VALIDATED_DNA_EFFECTS"
    assert got["numeric_effect_applied"] is True
    assert got["adjusted_lambda"]["HOME"] != 1.4


def test_registry_rejects_nonchronological_or_unvalidated_effects():
    p=package()
    record={"run_id":"RUN1","scope":"home_all_venue","feature":"draw_rate","target":"HOME",
            "coefficient":0.1,"center":0.2,"scale":0.1,"dependency_group":"x","model_id":"m","validation_id":"v",
            "training_end_utc":"2026-01-02T00:00:00+00:00","holdout_start_utc":"2026-01-01T00:00:00+00:00",
            "holdout_end_utc":"2026-12-01T00:00:00+00:00","holdout_n":500,
            "baseline_brier":0.2,"model_brier":0.21,"baseline_logloss":1.0,"model_logloss":0.9}
    with pytest.raises(DNAEvidenceError):
        apply_dna_coefficients(p,"RUN1",1.4,1.1,[record],"2026-12-28T20:00:00+00:00")


def test_dna_rejects_duplicate_match_ids_and_short_samples():
    bad=rows("dup"); bad[1]["match_id"]=bad[0]["match_id"]
    with pytest.raises(DNAEvidenceError):
        build_dna_package(kickoff_utc="2026-12-28T20:00:00+00:00",
            run1_home=bad,run1_away=rows("a"),run2l_home_home=rows("b"),run2l_away_away=rows("c","away"))
    p=build_dna_package(kickoff_utc="2026-12-28T20:00:00+00:00",
        run1_home=rows("h",n=4),run1_away=rows("a"),run2l_home_home=rows("b"),run2l_away_away=rows("c","away"))
    assert p["run1"]["home_all_venue"]["status"]=="UNKNOWN_INSUFFICIENT_SAMPLE"


def test_run2l_rejects_wrong_venue_and_post_kickoff_rows():
    wrong_venue=rows("wrong","away")
    with pytest.raises(DNAEvidenceError):
        build_dna_package(kickoff_utc="2026-12-28T20:00:00+00:00",
            run1_home=rows("h"),run1_away=rows("a","away"),
            run2l_home_home=wrong_venue,run2l_away_away=rows("b","away"))
    future=rows("future")
    future[0]["date"]="2026-12-29T00:00:00+00:00"
    with pytest.raises(DNAEvidenceError):
        build_dna_package(kickoff_utc="2026-12-28T20:00:00+00:00",
            run1_home=future,run1_away=rows("a","away"),
            run2l_home_home=rows("b"),run2l_away_away=rows("c","away"))


def test_missing_source_status_is_partial_and_cannot_drive_coefficients():
    home=rows("h")
    for row in home:
        row.pop("status",None)
        row.pop("source_id",None)
        row.pop("source_url",None)
    p=build_dna_package(kickoff_utc="2026-12-28T20:00:00+00:00",
        run1_home=home,run1_away=rows("a","away"),
        run2l_home_home=rows("b"),run2l_away_away=rows("c","away"))
    assert p["run1"]["home_all_venue"]["status"]=="PARTIAL_SOURCE_LINEAGE"
    assert p["status"]=="DNA_FEATURES_PARTIAL"
