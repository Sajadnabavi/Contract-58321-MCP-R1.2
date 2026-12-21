import unittest
from contract58321_runtime import *

KO='2026-12-21T20:00:00Z'
def ev(key,val,unit,team,dep=None):
    return EvidenceValue(key,val,unit,f'{team}-{key}',f'https://example.org/{team}/{key}',
        '2026-12-21T19:40:00Z','2026-12-21T19:30:00Z','documented transformation',dep or f'{team}-{key}',team,'VERIFIED',0.01)
def profile(team,access,quality,conv,prev):
    return TeamPathway(team,ev('access',access,'events/90',team),ev('quality',quality,'goal-probability/chance',team),
        ev('conversion',conv,'multiplier',team),ev('prevention',prev,'suppression-fraction',team))
def model(seed=1, home_access=14, away_access=11, interventions=()):
    return EventModel(KO,profile('HOME',home_access,.12,1.0,.08),profile('AWAY',away_access,.10,1.0,.12),
        max_minute=90,simulations=2000,seed=seed,
        state_access_log_effects={'LEVEL':(0,0),'HOME_LEADING':(-.1,.12),'HOME_TRAILING':(.12,-.1)},
        interventions=interventions)

class RuntimeTests(unittest.TestCase):
    def test_tminus10_rejects_late_evidence(self):
        x=ev('late',1,'x','HOME')
        x=EvidenceValue(**{**x.__dict__,'retrieved_at':'2026-12-21T19:51:00Z'})
        with self.assertRaises(ValueError): x.validate(KO)
    def test_pathway_value_bounds(self):
        p=profile('HOME',14,1.2,1,.1)
        with self.assertRaises(ValueError): p.validate(KO)
    def test_event_mc_reproducible(self):
        a=simulate_event_pathway(model(seed=44)); b=simulate_event_pathway(model(seed=44))
        self.assertEqual(a['probabilities'],b['probabilities'])
        self.assertAlmostEqual(sum(a['probabilities'].values()),1)
    def test_player_coach_sub_effect_requires_source_and_identity(self):
        i=TacticalIntervention('PLAYER','player-9','HOME','striker',60,90,.1,.05,0,
            'src','https://example.org','2026-12-21T19:40:00Z','2026-12-21T19:30:00Z','role matchup','player9','VERIFIED',0.0,'opponent-fullback-3','winger-vs-fullback',
            effect_model_id='role-matchup-v1',effect_validation_id='holdout-01',
            validation_training_end_utc='2026-01-01T00:00:00Z',validation_holdout_start_utc='2026-02-01T00:00:00Z',
            validation_holdout_n=500,validation_baseline_brier=.24,validation_model_brier=.22,
            validation_baseline_logloss=.90,validation_model_logloss=.85)
        out=simulate_event_pathway(model(interventions=(i,)))
        self.assertEqual(out['status'],'EXECUTED_EVENT_PATHWAY_MC')
    def test_nonzero_tactical_effect_requires_chronological_validation(self):
        i=TacticalIntervention('COACH','coach-1','HOME','pressing',50,90,.1,0,0,
            'src','https://example.org','2026-12-21T19:40:00Z','2026-12-21T19:30:00Z','measured effect','coach1')
        with self.assertRaisesRegex(ValueError,'validated coefficient'):
            i.validate(KO,90)

    def test_player_matchup_requires_opponent_identity(self):
        i=TacticalIntervention('PLAYER','player-9','HOME','striker',60,90,.1,.05,0,
            'src','https://example.org','2026-12-21T19:40:00Z','2026-12-21T19:30:00Z','role matchup','player9')
        with self.assertRaises(ValueError): i.validate(KO,90)
    def test_post_cutoff_substitution_rejected(self):
        i=TacticalIntervention('BENCH_SUBSTITUTION','sub-1','AWAY','winger',65,90,.1,.1,0,
            'src','https://example.org','2026-12-21T19:55:00Z','2026-12-21T19:30:00Z','estimated impact','sub1','ESTIMATED')
        with self.assertRaises(ValueError): simulate_event_pathway(model(interventions=(i,)))
    def test_run2_hard_zero_after_full_vector(self):
        r=execute_event_run2l(model(1),model(2,13,12))
        self.assertEqual(set(r['run2l']['pre_hard_zero']),set(CLASSES))
        self.assertEqual(r['run2l']['conditional_after_hard_zero'][r['run1']['selected']],0)
        self.assertAlmostEqual(sum(r['run2l']['conditional_after_hard_zero'].values()),1)
    def test_calibration_metrics(self):
        x=evaluate_calibration([{'probabilities':{'1':.6,'X':.2,'2':.2},'actual':'1'},
                                {'probabilities':{'1':.2,'X':.6,'2':.2},'actual':'X'}])
        self.assertEqual(x['n'],2); self.assertIn('brier_1x2',x)
    def test_empty_calibration_is_not_executed(self):
        self.assertEqual(evaluate_calibration([])['status'],'NOT_EXECUTED')
    def test_contract_tie_band_prefers_draw(self):
        self.assertEqual(select_run1_class({'1':.34,'X':.33,'2':.33}),'X')
    def test_same_dependency_across_pathway_stages_rejected(self):
        p=profile('HOME',14,.12,1,.08)
        q=TeamPathway('HOME',p.access_per90,p.chance_quality,p.conversion_multiplier,
            EvidenceValue(**{**p.prevention.__dict__,'dependency_group':p.access_per90.dependency_group}))
        with self.assertRaises(ValueError): q.validate(KO)
    def test_run2_independence_checks_source_overlap(self):
        a=model(1); b=model(2)
        # Reuse source IDs/dependency groups while changing run seed: not an independent evidence set.
        b=EventModel(KO,a.home,a.away,90,2000,2,a.state_access_log_effects,())
        out=execute_event_run2l(a,b)
        self.assertEqual(out['independence_audit']['status'],'SHARED_EVIDENCE; INDEPENDENCE NOT VERIFIED')

if __name__=='__main__': unittest.main()