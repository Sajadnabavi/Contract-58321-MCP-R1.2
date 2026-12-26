import unittest
from test_contract58321_verified_execution import VerifiedExecutionTests
from contract58321_engine import (execute_integrated_engines, _execute_integrated_engines_unchecked,
    _engine_payloads, _validate_engine_input_bindings)

class IntegratedEngineTests(unittest.TestCase):
    def test_four_engine_synthetic_smoke_executes_all_branches(self):
        fixture = VerifiedExecutionTests()
        out = _execute_integrated_engines_unchecked(**fixture.inputs())
        self.assertEqual(out['status'],'ALL_FOUR_ENGINES_EXECUTED_QC_PASSED')
        self.assertEqual(len(out['engines']),4)
        self.assertTrue(out['qc']['pass'])

    def test_public_engine_boundary_rejects_missing_payload_bindings(self):
        fixture = VerifiedExecutionTests()
        inputs = fixture.inputs()
        payloads = _engine_payloads(**inputs)
        manifest = {
            "engine_consumers": {
                "native_score_core":["rec-a","rec-b"],
                "scoring_conceding_pathways":["rec-a","rec-b"],
                "event_player_coach_bench_runtime":["rec-a","rec-b"],
                "stateful_tactical_mc":["rec-a","rec-b"],
            }
        }
        with self.assertRaisesRegex(ValueError, "engine_input_bindings"):
            _validate_engine_input_bindings(manifest, payloads)

    def test_public_engine_boundary_rejects_tampered_numeric_payload_hash(self):
        fixture = VerifiedExecutionTests()
        inputs = fixture.inputs()
        payloads = _engine_payloads(**inputs)
        manifest = {"engine_consumers": {}, "engine_input_bindings": {}}
        for name, pair in payloads.items():
            manifest["engine_consumers"][name] = ["rec-a","rec-b"]
            manifest["engine_input_bindings"][name] = {
                "run1_sha256":"0"*64, "run2l_sha256":"0"*64,
                "run1_evidence_record_ids":["rec-a"], "run2l_evidence_record_ids":["rec-b"],
            }
        with self.assertRaisesRegex(ValueError, "payload hash"):
            _validate_engine_input_bindings(manifest, payloads)

    def test_public_entry_rejects_synthetic_before_engines(self):
        fixture = VerifiedExecutionTests()
        with self.assertRaises(ValueError):
            execute_integrated_engines(evidence_manifest=fixture.manifest(), **fixture.inputs())

if __name__ == '__main__': unittest.main()