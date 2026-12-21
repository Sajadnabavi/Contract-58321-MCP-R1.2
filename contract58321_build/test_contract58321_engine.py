import unittest
from test_contract58321_verified_execution import VerifiedExecutionTests
from contract58321_engine import execute_integrated_engines, _execute_integrated_engines_unchecked

class IntegratedEngineTests(unittest.TestCase):
    def test_four_engine_synthetic_smoke_executes_all_branches(self):
        fixture = VerifiedExecutionTests()
        out = _execute_integrated_engines_unchecked(**fixture.inputs())
        self.assertEqual(out['status'],'ALL_FOUR_ENGINES_EXECUTED_QC_PASSED')
        self.assertEqual(len(out['engines']),4)
        self.assertTrue(out['qc']['pass'])

    def test_public_entry_rejects_synthetic_before_engines(self):
        fixture = VerifiedExecutionTests()
        with self.assertRaises(ValueError):
            execute_integrated_engines(evidence_manifest=fixture.manifest(), **fixture.inputs())

if __name__ == '__main__': unittest.main()