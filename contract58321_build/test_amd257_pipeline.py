from contract58321_amd257_pipeline import _rate, _expected_goals


def rows(gf, ga):
    return [{"goals_for": a, "goals_against": b} for a, b in zip(gf, ga)]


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


def test_rate_requires_five_matches():
    try:
        _rate([1, 0, 1, 2])
    except ValueError as exc:
        assert "five" in str(exc)
    else:
        raise AssertionError("four matches must not be accepted")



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
        "run1": {"selected": "1"},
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

    with patch.object(pipeline, "datetime", FrozenDateTime), \
         patch.object(pipeline, "fetch_league_matches", return_value=snapshot), \
         patch.object(pipeline, "team_form", side_effect=fake_form), \
         patch.object(pipeline, "execute_pair", return_value=fake_pair), \
         patch.object(pipeline, "monte_carlo", return_value=fake_mc):
        got = pipeline.run_pipeline(10, 20, kickoff, mc_samples=100,
                                    provider="openligadb", league_shortcut="bl1", season=2026)

    assert got["status"] == "EXECUTED_ESTIMATED_RESULTS_ONLY"
    assert got["sources"][0]["provider"] == "OpenLigaDB"
    assert len(got["samples"]["run2l_home_home"]) == 5
    assert len(got["samples"]["run2l_away_away"]) == 5
    assert got["monte_carlo"]["run2l"]["hard_zero_removed_class"] == "1"
    assert got["forecast_classes"]["run1_selected_class"] == "1"
    assert got["forecast_classes"]["run2l_pre_hard_zero_vector"] == {"p1": 0.45, "px": 0.35, "p2": 0.20}
    assert got["forecast_classes"]["run2l_conditional_vector"] == {"1": 0.0, "X": 0.6363636364, "2": 0.3636363636}
    assert got["forecast_classes"]["run2l_selected_class"] == "X"
    assert got["forecast_classes"]["double_chance_union"] == ["1", "X"]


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
                                  provider="openligadb", league_shortcut="bl1", season=2026)
        except ProviderError as exc:
            assert "strict capture window" in str(exc)
        else:
            raise AssertionError("stale non-T-10 snapshot must be rejected")
