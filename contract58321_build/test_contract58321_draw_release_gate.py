from contract58321_draw_release_gate import apply_draw_release_gate, BLOCKED

def test_results_only_union_is_preserved_as_diagnostic_but_not_final():
    source = {
        "forecast_classes": {
            "run1_selected_class": "1",
            "run2l_selected_class": "2",
            "double_chance_union": ["1", "2"],
            "run2l_pre_hard_zero_vector": {"1": 0.4, "X": 0.2, "2": 0.4},
        },
        "contract_release_gate": {"status": "BLOCKED_PARTIAL_BASELINE", "blocking_reasons": ["results only"]},
    }
    out = apply_draw_release_gate(source)
    fc = out["forecast_classes"]
    assert fc["candidate_union_diagnostic"] == ["1", "2"]
    assert fc["double_chance_union"] == BLOCKED
    assert fc["double_chance_release"]["authorized"] is False
    assert out["contract_release_gate"]["double_chance_authorization"] == "BLOCKED"
    assert "results only" in out["contract_release_gate"]["blocking_reasons"]

def test_guard_is_idempotent_and_does_not_replace_original_candidate():
    source = {"forecast_classes": {"double_chance_union": ["1", "2"]}}
    once = apply_draw_release_gate(source)
    twice = apply_draw_release_gate(once)
    assert twice["forecast_classes"]["candidate_union_diagnostic"] == ["1", "2"]
    assert twice["forecast_classes"]["double_chance_union"] == BLOCKED

def test_missing_candidate_still_blocks_final_coverage():
    out = apply_draw_release_gate({"forecast_classes": {}})
    assert out["forecast_classes"]["double_chance_union"] == BLOCKED
    assert out["draw_release_guard"]["authorized"] is False

def test_results_only_1x2_picks_are_diagnostic_and_final_pick_is_blocked():
    source = {"forecast_classes": {
        "run1_selected_class": "1",
        "run2l_independent_raw_selected_class": "X",
        "run2l_selected_class": "2",
    }}
    out = apply_draw_release_gate(source)
    fc = out["forecast_classes"]
    assert fc["diagnostic_run1_selected_class"] == "1"
    assert fc["diagnostic_run2l_independent_raw_selected_class"] == "X"
    assert fc["diagnostic_run2l_hard_zero_conditional_selected_class"] == "2"
    assert fc["run1_selected_class"] == BLOCKED
    assert fc["run2l_independent_raw_selected_class"] == BLOCKED
    assert fc["run2l_selected_class"] == BLOCKED
    assert fc["final_1x2"] == BLOCKED
    assert fc["one_x_two_release"]["authorized"] is False
