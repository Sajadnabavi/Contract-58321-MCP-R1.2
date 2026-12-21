import unittest
from contract58321_stateful import *

class StatefulTests(unittest.TestCase):
    def test_deterministic_reproducibility(self):
        c=MatchConfig(1.3,1.1,seed=77,simulations=2000)
        self.assertEqual(run_stateful_mc(c),run_stateful_mc(c))
    def test_effect_must_have_provenance(self):
        with self.assertRaises(ValueError):
            MatchConfig(1.2,1.0,effects=(Effect('press',.1,'','VERIFIED','HOME_ATTACK'),)).validate()
        with self.assertRaises(ValueError):
            MatchConfig(1.2,1.0,effects=(Effect('press',.1,'src','UNKNOWN','HOME_ATTACK'),)).validate()
    def test_effect_is_consumed_by_correct_team(self):
        base=MatchConfig(1.2,1.2,seed=2,simulations=5000)
        boosted=MatchConfig(1.2,1.2,seed=2,simulations=5000,
            effects=(Effect('verified_home_creation',.7,'source-A','VERIFIED','HOME_ATTACK',
                validation_model_id='stateful-v1',validation_id='holdout-01',
                validation_training_end_utc='2026-01-01T00:00:00Z',
                validation_holdout_start_utc='2026-02-01T00:00:00Z',validation_holdout_n=500,
                validation_baseline_brier=.24,validation_model_brier=.22,
                validation_baseline_logloss=.90,validation_model_logloss=.85),))
        a,b=run_stateful_mc(base),run_stateful_mc(boosted)
        self.assertGreater(b['probabilities']['1'],a['probabilities']['1'])
        self.assertEqual(b['consumed_effects'][0]['consumer'],'HOME_ATTACK')
    def test_nonzero_state_effect_requires_validation(self):
        with self.assertRaisesRegex(ValueError,'state effect home_leading'):
            MatchConfig(1.0,1.0,state_effects={'home_leading':(.1,0),'home_trailing':(0,0),'level':(0,0)}).validate()

    def test_substitution_intervention_is_applied(self):
        c=MatchConfig(1.0,1.0,seed=3,simulations=1000,
            interventions=(Intervention(60,'HOME','documented attacking sub',.4,0,'VERIFIED','match-report-1',
                validation_model_id='sub-impact-v1',validation_id='holdout-02',
                validation_training_end_utc='2026-01-01T00:00:00Z',
                validation_holdout_start_utc='2026-02-01T00:00:00Z',validation_holdout_n=500,
                validation_baseline_brier=.24,validation_model_brier=.22,
                validation_baseline_logloss=.90,validation_model_logloss=.85),))
        r=run_stateful_mc(c)
        self.assertEqual(r['interventions'][0]['minute'],60)
    def test_run2l_full_three_class_before_removal(self):
        r=run2l_three_class_then_hard_zero({'1':.4,'X':.3,'2':.3},'1')
        self.assertEqual(r['unconditional_three_class'],{'1':.4,'X':.3,'2':.3})
        self.assertEqual(r['conditional_after_hard_zero'],{'1':0.0,'X':.5,'2':.5})
    def test_all_three_hard_zero_removals(self):
        for x in CLASSES:
            r=run2l_three_class_then_hard_zero({'1':.2,'X':.5,'2':.3},x)
            self.assertEqual(r['conditional_after_hard_zero'][x],0.0)
            self.assertAlmostEqual(sum(r['conditional_after_hard_zero'].values()),1.0)

    def test_draw_challenge_restores_excluded_draw(self):
        r = draw_pathway_coverage_guard('1', {'1': .42, 'X': .25, '2': .33}, .20, 'threshold-study-01', 'validation-report-01')
        self.assertEqual(r['run2l_selected_class'], '2')
        self.assertTrue(r['draw_was_excluded_by_two_pick_cover'])
        self.assertTrue(r['draw_restored_by_challenge'])
        self.assertIn('X', r['final_covered_classes'])

    def test_draw_challenge_does_not_add_draw_without_threshold(self):
        r = draw_pathway_coverage_guard('1', {'1': .50, 'X': .20, '2': .30}, .25, 'threshold-study-01', 'validation-report-01')
        self.assertFalse(r['draw_restored_by_challenge'])
        self.assertNotIn('X', r['final_covered_classes'])

    def test_draw_guard_requires_explicit_threshold(self):
        with self.assertRaises(TypeError):
            draw_pathway_coverage_guard('1', {'1': .4, 'X': .3, '2': .3})
        with self.assertRaises(ValueError):
            draw_pathway_coverage_guard('1', {'1': .4, 'X': .3, '2': .3}, 1.2, 'src', 'validation')

    def test_draw_guard_requires_complete_unconditional_vector(self):
        with self.assertRaises(ValueError):
            draw_pathway_coverage_guard('1', {'1': .6, '2': .4}, .25, 'src', 'validation')

    def test_draw_guard_all_three_run1_removals(self):
        for removed in CLASSES:
            r = draw_pathway_coverage_guard(removed, {'1': .25, 'X': .50, '2': .25}, .40, 'src', 'validation')
            self.assertIn('X', r['final_covered_classes'])
            self.assertEqual(r['run2l_conditional_after_hard_zero'][removed], 0.0)


    def test_draw_threshold_requires_provenance(self):
        with self.assertRaises(ValueError):
            draw_pathway_coverage_guard('1', {'1': .4, 'X': .3, '2': .3}, .25, '', 'validation')

    def test_stateful_path_diagnostics_are_reported(self):
        r = run_stateful_mc(MatchConfig(1.4, 1.2, seed=13, simulations=500))
        for key in ('home_comeback_to_win', 'away_comeback_to_win',
                    'equalizer_goal_after_home_lead', 'equalizer_goal_after_away_lead',
                    'draw_persisted_after_equalizer', 'home_lead_retained_to_full_time',
                    'away_lead_retained_to_full_time', 'lead_lost_to_draw_or_defeat'):
            self.assertIn(key, r['state_path_rates'])
            self.assertGreaterEqual(r['state_path_rates'][key], 0.0)
            self.assertLessEqual(r['state_path_rates'][key], 1.0)

    def test_invalid_rate_fails_closed(self):
        with self.assertRaises(ValueError): run_stateful_mc(MatchConfig(-1,1))

if __name__=='__main__': unittest.main()