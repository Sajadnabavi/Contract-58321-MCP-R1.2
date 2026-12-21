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
