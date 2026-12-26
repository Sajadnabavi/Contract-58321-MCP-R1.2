import unittest
from contract58321_native import RunConfig
from contract58321_pathways import (PathwaySignal, apply_pathway_signals,
    execute_pathway_pair, SCORING_STAGES, CONCEDING_STAGES)

def full_signals(prefix, shift=0.0):
    rows=[]
    for team in ('HOME','AWAY'):
        for stage in SCORING_STAGES:
            rows.append(PathwaySignal(team,'SCORING',stage,'verified_attack_route',0.01+shift,
                f'{prefix}-S-{team}-{stage}',f'https://example.invalid/{prefix}', '2026-12-20T10:00:00Z',
                '2026-12-20T09:00:00Z',True,'VERIFIED','illustrative test log-rate estimate',0.02,
                f'{prefix}-S-{team}-{stage}', 'coef-v1', 'holdout-v1', '2026-12-01T00:00:00Z', '2026-12-15T00:00:00Z', 100, 0.21, 0.19, 0.95, 0.91))
        for stage in CONCEDING_STAGES:
            # Positive values mean this team's concession route increases opponent scoring;
            # PREVENTION is negative when the team suppresses opponent scoring.
            effect = -0.005 if stage == 'PREVENTION' else 0.008
            rows.append(PathwaySignal(team,'CONCEDING',stage,'verified_defensive_route',effect+shift,
                f'{prefix}-C-{team}-{stage}',f'https://example.invalid/{prefix}', '2026-12-20T10:00:00Z',
                '2026-12-20T09:00:00Z',True,'VERIFIED','illustrative test log-rate estimate',0.02,
                f'{prefix}-C-{team}-{stage}', 'coef-v1', 'holdout-v1', '2026-12-01T00:00:00Z', '2026-12-15T00:00:00Z', 100, 0.21, 0.19, 0.95, 0.91))
    return rows

class PathwayTests(unittest.TestCase):
    def test_symmetric_pathways_feed_both_lambdas(self):
        rows=full_signals('A')
        out=apply_pathway_signals(1.2,1.0,rows)
        self.assertGreater(out['adjusted_lambda']['HOME'],1.2)
        self.assertGreater(out['adjusted_lambda']['AWAY'],1.0)
        self.assertTrue(out['coverage']['all_four_team_pathways_complete'])
        self.assertEqual(len(out['target_contributions']['HOME']),7)
        self.assertEqual(len(out['target_contributions']['AWAY']),7)

    def test_missing_path_stages_remain_partial_not_zero_filled(self):
        out=apply_pathway_signals(1.2,1.0,full_signals('A')[:2])
        self.assertFalse(out['coverage']['all_four_team_pathways_complete'])
        self.assertTrue(out['unknown_effects_not_imputed'])

    def test_unknown_or_post_cutoff_evidence_fails_closed(self):
        x=full_signals('A')[0]
        with self.assertRaises(ValueError):
            apply_pathway_signals(1.2,1.0,[PathwaySignal(**{**x.__dict__,'evidence_status':'UNKNOWN'})])
        with self.assertRaises(ValueError):
            apply_pathway_signals(1.2,1.0,[PathwaySignal(**{**x.__dict__,'cutoff_eligible':False})])

    def test_dependent_duplicate_cannot_be_double_counted(self):
        x=full_signals('A')[0]
        y=PathwaySignal(**{**x.__dict__,'mechanism':'renamed_duplicate','source_id':'other-id'})
        with self.assertRaises(ValueError): apply_pathway_signals(1.2,1.0,[x,y])

    def test_both_runs_construct_full_vectors_before_hard_zero(self):
        a,b=full_signals('R1'),full_signals('R2',0.002)
        out=execute_pathway_pair(RunConfig(1.2,1.0,max_goals=15,kickoff_utc='2026-12-21T20:00:00Z'),a,
                                 RunConfig(1.1,1.15,max_goals=15,kickoff_utc='2026-12-21T20:00:00Z'),b)
        self.assertEqual(set(out['run2l']['vector']),{'1','X','2'})
        self.assertEqual(out['run2l']['hard_zero']['conditional'][out['run1']['selected']],0.0)
        self.assertAlmostEqual(sum(out['run2l']['hard_zero']['conditional'].values()),1.0)
        self.assertEqual(out['independence_audit']['status'],'SEPARATE_INPUTS_NO_OVERLAP_DETECTED')
        self.assertEqual(len(out['run2l']['two_survivor_pathways']),2)

    def test_exact_run2l_survivor_tie_prefers_draw_when_retained(self):
        from contract58321_pathways import run2_hard_zero_from_vector
        result = run2_hard_zero_from_vector({"1": .2, "X": .4, "2": .4}, "1")
        self.assertEqual(result["selected"], "X")
        self.assertEqual(result["selection_tie_break"], "EXACT_TIE_PREFERS_DRAW_WHEN_RETAINED")

    def test_dependency_reuse_across_different_stages_is_rejected(self):
        rows=full_signals('A')
        first=rows[0]
        second=rows[1]
        rows[1]=PathwaySignal(**{**second.__dict__,'dependency_group':first.dependency_group})
        with self.assertRaises(ValueError):
            apply_pathway_signals(1.2,1.0,rows)

    def test_real_tminus10_timestamp_is_checked_not_boolean_only(self):
        x=full_signals('A')[0]
        late=PathwaySignal(**{**x.__dict__,'retrieved_at':'2026-12-21T19:51:00Z'})
        with self.assertRaises(ValueError):
            apply_pathway_signals(1.2,1.0,[late],kickoff_utc='2026-12-21T20:00:00Z')

    def test_nonzero_effect_without_validated_mapping_is_blocked(self):
        x=full_signals('A')[0]
        bad=PathwaySignal(**{**x.__dict__,'effect_validation_id':''})
        with self.assertRaises(ValueError):
            apply_pathway_signals(1.2,1.0,[bad])

    def test_uncertainty_is_propagated_conservatively(self):
        out=apply_pathway_signals(1.2,1.0,full_signals('A'))
        self.assertGreater(out['conservative_log_rate_uncertainty']['HOME'],0)
        lo,hi=out['adjusted_lambda_uncertainty_interval']['HOME']
        self.assertLess(lo,out['adjusted_lambda']['HOME'])
        self.assertGreater(hi,out['adjusted_lambda']['HOME'])

    def test_shared_sources_prevent_independence_claim(self):
        a=full_signals('SAME')
        b=full_signals('SAME',0.001)
        out=execute_pathway_pair(RunConfig(1.2,1.0,kickoff_utc='2026-12-21T20:00:00Z'),a,RunConfig(1.1,1.15,kickoff_utc='2026-12-21T20:00:00Z'),b)
        self.assertIn('PARTIAL',out['independence_audit']['status'])

if __name__=='__main__': unittest.main()