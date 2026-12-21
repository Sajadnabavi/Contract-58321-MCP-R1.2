import unittest
from contract58321_amd256 import select_run1_class, hard_zero
from contract58321_engine import _execute_integrated_engines_unchecked
from test_contract58321_verified_execution import VerifiedExecutionTests

class RootFixTests(unittest.TestCase):
    def test_production_amd256_applies_three_pp_draw_preference(self):
        self.assertEqual(select_run1_class({'1':.34,'X':.33,'2':.33}),'X')
        self.assertEqual(select_run1_class({'1':.40,'X':.35,'2':.25}),'1')
    def test_hard_zero_removes_only_frozen_class(self):
        out=hard_zero({'1':.4,'X':.35,'2':.25},'X')
        self.assertEqual(out['conditional']['X'],0)
        self.assertAlmostEqual(out['conditional']['1']+out['conditional']['2'],1)
    def test_integrated_engine_marks_all_four_branches_executed(self):
        fixture=VerifiedExecutionTests()
        out=_execute_integrated_engines_unchecked(**fixture.inputs())
        self.assertEqual(set(out['engines']),{'native_score_core','scoring_conceding_pathways','event_player_coach_bench_runtime','stateful_tactical_mc'})
        self.assertEqual(out['status'],'ALL_FOUR_ENGINES_EXECUTED_QC_PASSED')
        self.assertTrue(out['qc']['pass'])
    def test_stateful_run1_reports_frozen_selection_and_hard_zero(self):
        fixture=VerifiedExecutionTests()
        out=_execute_integrated_engines_unchecked(**fixture.inputs())
        r1=out['engines']['stateful_tactical_mc']['run1']['selected']
        self.assertIn(r1,('1','X','2'))
        self.assertEqual(out['engines']['stateful_tactical_mc']['run2l_hard_zero']['conditional_after_hard_zero'][r1],0)

if __name__=='__main__': unittest.main()