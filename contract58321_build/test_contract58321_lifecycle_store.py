import unittest
from contract58321_lifecycle_store import LifecycleStoreError, _sha, validate_transition


DOMAINS = (
    "scoring_pathways", "conceding_pathways", "opponent_response",
    "lineups_availability", "player_roles_minutes", "home_away_context",
    "score_state_transitions", "set_pieces", "keeper_finishing_variance",
    "source_conflicts", "model_uncertainty",
)


class LifecycleStoreTests(unittest.TestCase):
    def test_strict_order_and_server_derived_freeze_hash(self):
        state = {}
        acq = {"run_label": "RUN1", "acquisition_id": "acq-r1"}
        validate_transition(None, "RUN1_ACQUIRED", {"acquisition": acq}, state)
        state["run1_acquisition"] = acq
        execution = {"status": "FOUR_ENGINES_SINGLE_RUN_EXECUTED",
                     "run_label": "RUN1", "acquisition_id": "acq-r1"}
        validate_transition("RUN1_ACQUIRED", "RUN1_EXECUTED", {"execution": execution}, state)
        state["run1_execution"] = execution
        freeze = {"scientific_fusion_status": "CALIBRATED_AND_CHRONOLOGICALLY_VALIDATED",
                  "selected_class": "X", "execution_sha256": _sha(execution)}
        validate_transition("RUN1_EXECUTED", "RUN1_FROZEN", {"freeze": freeze}, state)
        state["run1_freeze"] = freeze
        postmortem = {"postmortem_id": "pm-1",
                      "hypotheses": [{"domain": d, "status": "UNKNOWN"} for d in DOMAINS]}
        validate_transition("RUN1_FROZEN", "RUN1_POSTMORTEM_COMMITTED",
                            {"postmortem": postmortem}, state)
        state["run1_postmortem"] = postmortem
        run2 = {"run_label": "RUN2L", "acquisition_id": "acq-r2"}
        validate_transition("RUN1_POSTMORTEM_COMMITTED", "RUN2L_ACQUIRED",
                            {"acquisition": run2}, state)

    def test_run2l_before_server_postmortem_is_blocked(self):
        with self.assertRaisesRegex(LifecycleStoreError, "INVALID_LIFECYCLE_TRANSITION"):
            validate_transition("RUN1_EXECUTED", "RUN2L_ACQUIRED",
                                {"acquisition": {"run_label": "RUN2L", "acquisition_id": "r2"}},
                                {"run1_execution": {}})

    def test_freeze_rejects_missing_or_uncalibrated_fusion(self):
        state = {"run1_execution": {"status": "FOUR_ENGINES_SINGLE_RUN_EXECUTED"}}
        with self.assertRaisesRegex(LifecycleStoreError, "validated chronological"):
            validate_transition("RUN1_EXECUTED", "RUN1_FROZEN",
                                {"freeze": {"selected_class": "1", "execution_sha256": _sha(state["run1_execution"])}},
                                state)

    def test_postmortem_requires_every_review_domain(self):
        state = {"run1_freeze": {"selected_class": "1"}}
        with self.assertRaisesRegex(LifecycleStoreError, "missing mandatory"):
            validate_transition("RUN1_FROZEN", "RUN1_POSTMORTEM_COMMITTED",
                                {"postmortem": {"postmortem_id": "pm", "hypotheses": []}}, state)

    def test_release_requires_all_gates_and_calibrated_fusion(self):
        with self.assertRaisesRegex(LifecycleStoreError, "every mandatory"):
            validate_transition("RUN2L_EXECUTED", "RELEASED",
                                {"release": {"all_release_gates_passed": False}}, {})
        with self.assertRaisesRegex(LifecycleStoreError, "validated Scientific Fusion"):
            validate_transition("RUN2L_EXECUTED", "RELEASED",
                                {"release": {"all_release_gates_passed": True}}, {})


if __name__ == "__main__":
    unittest.main()
