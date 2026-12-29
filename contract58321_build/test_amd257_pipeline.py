from contract58321_amd257_pipeline import _rate, _expected_goals


def rows(gf, ga):
    return [{"goals_for": a, "goals_against": b} for a, b in zip(gf, ga)]



def test_football_data_independent_retry_uses_bounded_backoff_and_preserves_attempts():
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline
    from contract58321_football_data_adapter import ProviderError

    good = {"team_id": 57, "source": {"source_id": "capture-3"},
            "all_recent": [], "home_recent": [], "away_recent": []}
    ledger = []
    with patch.object(pipeline, "fetch_team_matches",
                      side_effect=[ProviderError("HTTP 429", retry_after_seconds=7), ProviderError("HTTP 503"), good]) as fetch, \
         patch.object(pipeline.time, "sleep") as sleep:
        result = pipeline._fetch_football_data_independently(
            "RUN1", 57, "2027-01-01T20:00:00Z", "test-token", ledger, attempts=3)
    assert result is good
    assert fetch.call_count == 3
    assert [entry["attempt"] for entry in ledger] == [1, 2, 3]
    assert [entry["status"] for entry in ledger] == ["FAILED", "FAILED", "SUCCEEDED"]
    assert sleep.call_args_list[0].args == (7.0,)
    assert sleep.call_args_list[1].args == (4,)

def test_gamma_poisson_rate_is_explicit_estimate():
    got = _rate([1, 0, 2, 1, 1])
    assert got["status"] == "ESTIMATED"
    assert got["sample_size"] == 5
    assert got["value"] == (5.5 / 5.5)
    assert "Gamma-Poisson" in got["method"]


def test_expected_goals_combines_attack_and_concession():
    attack = rows([2, 1, 1, 2, 1], [0, 1, 0, 1, 1])
    defense = rows([0, 1, 2, 1, 0], [1, 2, 1, 2, 1])
    got = _expected_goals(attack, defense)
    assert got["status"] == "ESTIMATED"
    assert got["lambda"] > 0
    assert got["attack_component"]["sample_size"] == 5


def test_rate_accepts_four_verified_matches_with_explicit_uncertainty():
    got = _rate([1, 0, 1, 2])
    assert got["status"] == "ESTIMATED"
    assert got["sample_size"] == 4
    assert got["minimum_sample_target"] == 5
    assert got["sample_target_met"] is False
    assert got["low_sample_warning"]
    assert got["posterior_variance"] > 0


def test_rate_rejects_empty_sample_instead_of_fabricating_zero():
    try:
        _rate([])
    except ValueError as exc:
        assert "no verified match records" in str(exc)
    else:
        raise AssertionError("an empty evidence sample must remain UNKNOWN/error")



def test_run2l_monte_carlo_applies_frozen_run1_hard_zero():
    from contract58321_amd257_pipeline import _hard_zero_mc

    raw = {
        "counts": {"1": 40, "X": 30, "2": 30},
        "attempted": 100,
        "accepted": 100,
        "rejected": 0,
        "seed": 58322,
        "rng": "python.random.MT19937",
    }
    got = _hard_zero_mc(raw, "1")
    assert got["hard_zero_removed_class"] == "1"
    assert got["retained_attempts"] == 60
    assert got["conditional_counts"] == {"1": 0, "X": 30, "2": 30}
    assert got["conditional_probabilities"] == {"1": 0.0, "X": 0.5, "2": 0.5}
    assert got["conditional_selected_class"] == "X"


def test_openligadb_is_consumed_by_run1_and_run2l_before_cutoff():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline

    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(minutes=10)).isoformat()
    snapshot = {
        "provider": "OpenLigaDB",
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": now.isoformat(),
        "match_count": 20,
        "matches": [],
    }

    def form(team_id, venue):
        rows = [
            {"goals_for": 2 if venue == "home" else 1,
             "goals_against": 1 if venue == "home" else 2,
             "venue": venue, "match_id": i, "date": (now - timedelta(days=i)).isoformat(),
             "opponent": f"Opponent {i}", "result": "W", "status": "REAL_PROVIDER_DATA"}
            for i in range(1, 7)
        ]
        return {
            "team_id": team_id,
            "all_recent": rows,
            "home_recent": rows if venue == "home" else [],
            "away_recent": rows if venue == "away" else [],
            "source": {"provider": "OpenLigaDB", "url": snapshot["source_url"],
                       "retrieved_at_utc": snapshot["retrieved_at_utc"]},
            "status": "PARTIAL_RESULTS_ONLY",
        }

    def fake_form(snap, team_id, kickoff_utc):
        return form(team_id, "home" if team_id == 10 else "away")

    fake_pair = {
        "run1": {"distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20}, "selected": "1"},
        "run2l": {"distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20},
                  "hard_zero": {"selected": "X", "conditional": {"1": 0.0, "X": 0.6363636364, "2": 0.3636363636}}}
    }
    fake_mc = {"counts": {"1": 40, "X": 30, "2": 30}, "attempted": 100,
               "accepted": 100, "rejected": 0, "seed": 58321,
               "rng": "python.random.MT19937"}
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)

    with patch.object(pipeline, "datetime", FrozenDateTime), patch.object(pipeline, "fetch_league_matches", return_value=snapshot), patch.object(pipeline, "team_form", side_effect=lambda snap, tid, ko: form(tid, "home" if tid==10 else "away")), patch.object(pipeline, "execute_pair", return_value=fake_pair), patch.object(pipeline, "monte_carlo", return_value=fake_mc):
        got = pipeline.run_pipeline(10, 20, kickoff, mc_samples=100,
                                    provider="openligadb", league_shortcut="bl1", season=2026)

    assert got["status"] == "EXECUTED_PARTIAL_RESULTS_ONLY"
    assert got["not_observed"]["t10_capture_gate"] == "NOT_CAPTURED_PARTIAL_PRE_T10"
    assert got["contract_release_gate"]["status"] == "BLOCKED_DRAW_RELEASE_GUARD"
    assert got["contract_release_gate"]["double_chance_authorization"] == "BLOCKED"
    assert got["forecast_classes"]["double_chance_union"] == "BLOCKED_NOT_CALIBRATED"
    assert got["forecast_classes"]["candidate_union_diagnostic"] in (["1", "X"], ["1", "2"], ["X", "2"])
    assert got["sources"][0]["provider"] == "OpenLigaDB"
    assert len(got["samples"]["run1_home_recent"]) == 5
    assert len(got["samples"]["run1_away_recent"]) == 5
    assert len(got["samples"]["run2l_home_home"]) == 5
    assert len(got["samples"]["run2l_away_away"]) == 5
    assert got["monte_carlo"]["run2l"]["hard_zero_removed_class"] == "1"
    assert got["forecast_classes"]["run1_selected_class"] == "1"
    assert got["forecast_classes"]["run2l_pre_hard_zero_vector"] == {"p1": 0.45, "px": 0.35, "p2": 0.20}
    import math
    conditional = got["forecast_classes"]["run2l_conditional_vector"]
    assert conditional["1"] == 0.0
    assert math.isclose(conditional["X"], 0.6363636364, rel_tol=0.0, abs_tol=1e-10)
    assert math.isclose(conditional["2"], 0.3636363636, rel_tol=0.0, abs_tol=1e-10)
    assert got["forecast_classes"]["run2l_selected_class"] == "X"
    assert got["forecast_classes"]["candidate_union_diagnostic"] == ["1", "X"]
    assert got["contract_release_gate"]["status"] == "BLOCKED_DRAW_RELEASE_GUARD"
    assert got["amd269_dna"]["run1_numeric_mapping"]["status"] == "BLOCKED_NO_VALIDATED_COEFFICIENTS"
    assert got["amd269_dna"]["run2l_numeric_mapping"]["status"] == "BLOCKED_NO_VALIDATED_COEFFICIENTS"
    assert got["amd270_draw_state"]["status"] == "NOT_EXECUTED_MISSING_COMPLETE_EVENT_TIMELINES"
    assert got["amd270_draw_state"]["forecast_effect_status"] == "NOT_APPLIED"


def test_openligadb_rejects_snapshot_outside_strict_t10_window():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline
    from contract58321_football_data_adapter import ProviderError

    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(minutes=10)).isoformat()
    stale = {"retrieved_at_utc": (now - timedelta(seconds=10)).isoformat()}
    with patch.object(pipeline, "datetime") as clock, \
         patch.object(pipeline, "fetch_league_matches", return_value=stale):
        clock.now.return_value = now
        clock.fromisoformat = datetime.fromisoformat
        clock.fromtimestamp = datetime.fromtimestamp
        try:
            pipeline.run_pipeline(10, 20, kickoff, mc_samples=100,
                                  provider="openligadb", league_shortcut="bl1", season=2026,
                                  allow_partial_non_t10=False)
        except ProviderError as exc:
            assert "strict capture window" in str(exc)
        else:
            raise AssertionError("stale non-T-10 snapshot must be rejected")


def test_empty_kickoff_is_normalized_to_fixture_auto_resolution():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline

    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(hours=2)).isoformat()
    snapshot = {
        "provider": "OpenLigaDB",
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": (now - timedelta(hours=1)).isoformat(),
        "matches": [{
            "match_id": 901, "kickoff": kickoff, "finished": False,
            "home_team": {"id": 10, "name": "Home FC"},
            "away_team": {"id": 20, "name": "Away FC"},
            "league": "Bundesliga", "timezone_id": "Europe/Berlin",
        }],
    }
    form_home = [{"goals_for": 2, "goals_against": 1, "match_id": i,
                  "venue": "home", "date": (now-timedelta(days=i)).isoformat(),
                  "opponent": f"Opponent {i}"} for i in range(1, 7)]
    form_away = [{"goals_for": 1, "goals_against": 2, "match_id": i+10,
                  "venue": "away", "date": (now-timedelta(days=i)).isoformat(),
                  "opponent": f"Opponent {i}"} for i in range(1, 7)]
    def fake_form(snap, team_id, ko):
        rows = form_home if team_id == 10 else form_away
        return {"team_id": team_id, "all_recent": rows,
                "home_recent": rows if team_id == 10 else [],
                "away_recent": rows if team_id == 20 else [],
                "source": {"provider": "OpenLigaDB", "url": snap["source_url"],
                           "retrieved_at_utc": snap["retrieved_at_utc"]}}
    fake_pair = {"run1": {"distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20}, "selected": "1"}, "run2l": {"distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20}, "hard_zero": {"selected": "X", "conditional": {"1": 0.0, "X": 0.6363636364, "2": 0.3636363636}}}}
    fake_mc = {"counts": {"1": 40, "X": 30, "2": 30}, "attempted": 100,
               "accepted": 100, "rejected": 0, "seed": 58321,
               "rng": "python.random.MT19937"}
    with patch.object(pipeline, "fetch_league_matches", return_value=snapshot) as direct_fetch, \
         patch.object(pipeline, "fetch_historical_league_seasons",
                    return_value={"provider": "OpenLigaDB", "status": "ACQUIRED",
                                  "snapshots": [snapshot], "failures": [],
                                  "seasons_acquired": [2026]}) as historical_fetch, \
         patch.object(pipeline, "resolve_team_names", return_value={
             "home_team": {"id": 10, "name": "Home FC"},
             "away_team": {"id": 20, "name": "Away FC"}}), \
         patch.object(pipeline, "team_form", side_effect=fake_form), \
         patch.object(pipeline, "execute_pair", return_value=fake_pair), \
         patch.object(pipeline, "monte_carlo", return_value=fake_mc):
        got = pipeline.run_pipeline_by_names("Home FC", "Away FC", "bl1", 2026,
                                             kickoff_utc="", mc_samples=100)
    assert direct_fetch.call_count == 1  # name resolution snapshot is passed into the isolated run
    historical_fetch.assert_called_once()
    assert got["amd277_historical_reconstruction"]["status"] == "NOT_REQUIRED_DIRECT_WINDOWS_SUFFICIENT"
    assert got["fixture"]["match_id"] == 901
    assert got["fixture"]["competition"] == "Bundesliga"


def test_historical_calibration_fetch_runs_after_direct_samples_and_does_not_replace_them():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline

    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(minutes=20)).isoformat()
    snapshot = {
        "provider": "OpenLigaDB", "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": now.isoformat(), "season": 2026, "matches": [],
    }
    older = dict(snapshot, season=2025,
                 source_url="https://api.openligadb.de/getmatchdata/bl1/2025")
    events = []

    def form(team_id, venue):
        events.append("direct_form")
        rows = [{
            "goals_for": 2 if venue == "home" else 1,
            "goals_against": 1 if venue == "home" else 2,
            "venue": venue, "match_id": f"{team_id}-{i}",
            "date": (now - timedelta(days=i)).isoformat(),
            "opponent": f"Opponent {i}", "result": "W", "status": "REAL_PROVIDER_DATA",
        } for i in range(1, 7)]
        return {"team_id": team_id, "all_recent": rows,
                "home_recent": rows if venue == "home" else [],
                "away_recent": rows if venue == "away" else [],
                "source": {"provider": "OpenLigaDB", "url": snapshot["source_url"],
                           "retrieved_at_utc": snapshot["retrieved_at_utc"]}}

    def fetch_history(*args, **kwargs):
        events.append("historical_training_fetch")
        return {"provider": "OpenLigaDB", "status": "ACQUIRED",
                "snapshots": [snapshot, older], "failures": [],
                "seasons_acquired": [2026, 2025]}

    fake_pair = {
        "run1": {"distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20}, "selected": "1"},
        "run2l": {"distribution": {"p1": .45, "px": .35, "p2": .20},
                  "hard_zero": {"selected": "X",
                                "conditional": {"1": 0.0, "X": .6363636364, "2": .3636363636}}},
    }
    fake_mc = {"counts": {"1": 40, "X": 30, "2": 30}, "attempted": 100,
               "accepted": 100, "rejected": 0, "seed": 58321,
               "rng": "python.random.MT19937"}
    with patch.object(pipeline, "fetch_historical_league_seasons", side_effect=fetch_history), \
         patch.object(pipeline, "team_form", side_effect=lambda snap, tid, ko: form(tid, "home" if tid == 10 else "away")), \
         patch.object(pipeline, "normalize_openligadb_matches", return_value=[]), \
         patch.object(pipeline, "build_training_rows", return_value={"RUN1": [], "RUN2L": []}), \
         patch.object(pipeline, "train_both", return_value={
             "run1": {"status": "BLOCKED_INSUFFICIENT_CHRONOLOGICAL_DATA", "registry": []},
             "run2l": {"status": "BLOCKED_INSUFFICIENT_CHRONOLOGICAL_DATA", "registry": []}}), \
         patch.object(pipeline, "execute_pair", return_value=fake_pair), \
         patch.object(pipeline, "monte_carlo", return_value=fake_mc):
        result = pipeline.run_pipeline(
            10, 20, kickoff, mc_samples=100, provider="openligadb",
            league_shortcut="bl1", season=2026, snapshot_override=snapshot,
            historical_training_fetch=True,
        )

    assert events == ["direct_form", "direct_form", "direct_form", "direct_form", "historical_training_fetch"]
    assert result["amd277_historical_reconstruction"]["status"] == "NOT_REQUIRED_DIRECT_WINDOWS_SUFFICIENT"
    assert result["amd271_training_acquisition"]["purpose"] == "CALIBRATION_TRAINING_ONLY_NOT_FIXTURE_SAMPLE_RECONSTRUCTION"
    assert result["amd271_training_acquisition"]["seasons_acquired"] == [2026, 2025]
    assert len(result["samples"]["run1_home_recent"]) == 5
    assert len(result["samples"]["run1_away_recent"]) == 5
    assert len(result["samples"]["run2l_home_home"]) == 5
    assert len(result["samples"]["run2l_away_away"]) == 5


def test_supplied_kickoff_must_match_exact_fixture_identity():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline
    from contract58321_football_data_adapter import ProviderError

    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(hours=2)).isoformat()
    snapshot = {
        "provider": "OpenLigaDB",
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": (now - timedelta(hours=1)).isoformat(),
        "matches": [{
            "match_id": 902, "kickoff": kickoff, "finished": False,
            "home_team": {"id": 10, "name": "Home FC"},
            "away_team": {"id": 99, "name": "Different Away"},
        }],
    }
    with patch.object(pipeline, "fetch_league_matches", return_value=snapshot), \
         patch.object(pipeline, "resolve_team_names", return_value={
             "home_team": {"id": 10, "name": "Home FC"},
             "away_team": {"id": 20, "name": "Away FC"}}):
        try:
            pipeline.run_pipeline_by_names("Home FC", "Away FC", "bl1", 2026,
                                           kickoff_utc=kickoff, mc_samples=100)
        except ProviderError as exc:
            assert "does not uniquely match" in str(exc)
        else:
            raise AssertionError("a kickoff for a different away team must be rejected")


def test_football_data_provider_returns_explicit_partial_status_without_unbound_t10():
    from datetime import datetime, timezone
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline

    kickoff = "2027-01-10T20:00:00+00:00"
    retrieved = "2027-01-10T18:00:00+00:00"
    rows = [{"goals_for": 2, "goals_against": 1, "match_id": i,
             "venue": "home", "date": f"2027-01-0{i}T12:00:00+00:00",
             "opponent": f"Opponent {i}"} for i in range(6, 0, -1)]
    away_rows = [{"goals_for": 1, "goals_against": 2, "match_id": i+10,
                  "venue": "away", "date": f"2027-01-0{i}T12:00:00+00:00",
                  "opponent": f"Opponent {i}"} for i in range(6, 0, -1)]
    def team_payload(team_id, selected):
        return {"all_recent": selected, "home_recent": selected if team_id == 10 else [],
                "away_recent": selected if team_id == 20 else [],
                "source": {"source_id": f"fd-{team_id}", "url": f"https://api.football-data.org/v4/teams/{team_id}/matches",
                           "retrieved_at": retrieved}}
    fake_pair = {"run1": {"distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20}, "selected": "1"}, "run2l": {"distribution": {"p1": 0.45, "px": 0.35, "p2": 0.20}, "hard_zero": {"selected": "X", "conditional": {"1": 0.0, "X": 0.6363636364, "2": 0.3636363636}}}}
    fake_mc = {"counts": {"1": 40, "X": 30, "2": 30}, "attempted": 100,
               "accepted": 100, "rejected": 0, "seed": 58321,
               "rng": "python.random.MT19937"}
    with patch.object(pipeline, "fetch_team_matches", side_effect=lambda tid, *a, **k:
                      team_payload(tid, rows if tid == 10 else away_rows)), \
         patch.object(pipeline, "execute_pair", return_value=fake_pair), \
         patch.object(pipeline, "monte_carlo", return_value=fake_mc):
        got = pipeline.run_pipeline(10, 20, kickoff, token="test-token",
                                    provider="football-data", mc_samples=100)
    assert got["status"] == "EXECUTED_PARTIAL_RESULTS_ONLY"
    assert got["not_observed"]["t10_capture_gate"] == "NOT_CAPTURED_PARTIAL_PRE_T10"
    assert got["retrieved_at_utc"] == retrieved


def test_openligadb_response_after_t10_is_rejected_even_when_before_kickoff():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline
    from contract58321_football_data_adapter import ProviderError

    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(minutes=10)).isoformat()
    after_cutoff = now + timedelta(seconds=2)
    snapshot = {"provider":"OpenLigaDB","source_url":"https://api.openligadb.de/getmatchdata/bl1/2026",
                "retrieved_at_utc":after_cutoff.isoformat(),"match_count":0,"matches":[]}
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)
    with patch.object(pipeline, "datetime", FrozenDateTime), patch.object(pipeline, "fetch_league_matches", return_value=snapshot):
        try:
            pipeline.run_pipeline(10,20,kickoff,mc_samples=100,provider="openligadb",
                                  league_shortcut="bl1",season=2026)
        except ProviderError as exc:
            assert "after the T-10 eligibility cutoff" in str(exc)
        else:
            raise AssertionError("post-T10 data must not enter even a partial forecast")


def test_openligadb_fetch_timestamp_exactly_at_t10_is_not_a_stadium_t10_snapshot():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    import contract58321_amd257_pipeline as pipeline

    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = (now + timedelta(minutes=10)).isoformat()
    snapshot = {
        "provider": "OpenLigaDB",
        "source_url": "https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc": now.isoformat(),
        "match_count": 20,
        "matches": [],
    }
    def form(team_id, venue):
        rows = [{"goals_for": 1, "goals_against": 1, "venue": venue,
                 "match_id": f"{team_id}-{i}", "date": (now-timedelta(days=i)).isoformat(),
                 "opponent": f"Opponent {i}", "result": "D", "status": "REAL_PROVIDER_DATA"}
                for i in range(5)]
        return {"team_id": team_id, "all_recent": rows, "home_recent": rows if venue=="home" else [],
                "away_recent": rows if venue=="away" else [], "source": {"provider":"OpenLigaDB",
                "url":snapshot["source_url"], "retrieved_at_utc":snapshot["retrieved_at_utc"]}}
    fake_pair = {"run1":{"distribution":{"p1":.3,"px":.4,"p2":.3},"selected":"X"},"run2l":{"distribution":{"p1":.3,"px":.4,"p2":.3},
                 "hard_zero":{"selected":"1","conditional":{"1":.5,"X":0.0,"2":.5}}}}
    fake_mc = {"counts":{"1":50,"X":0,"2":50},"attempted":100,"accepted":100,
               "rejected":0,"seed":58321,"rng":"python.random.MT19937"}
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)
    with patch.object(pipeline, "datetime", FrozenDateTime), patch.object(pipeline, "fetch_league_matches", return_value=snapshot), patch.object(pipeline, "team_form", side_effect=lambda snap, tid, ko: form(tid, "home" if tid==10 else "away")), patch.object(pipeline, "execute_pair", return_value=fake_pair), patch.object(pipeline, "monte_carlo", return_value=fake_mc):
        got = pipeline.run_pipeline(10,20,kickoff,mc_samples=100,provider="openligadb",
                                    league_shortcut="bl1",season=2026)
    assert got["status"] == "EXECUTED_PARTIAL_RESULTS_ONLY"
    assert got["not_observed"]["t10_capture_gate"] == "NOT_CAPTURED_PARTIAL_PRE_T10"
