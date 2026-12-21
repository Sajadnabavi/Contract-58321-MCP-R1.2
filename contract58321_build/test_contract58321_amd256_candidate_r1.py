import unittest
from datetime import datetime, timedelta, timezone
from contract58321_amd256 import validate_sample, execute_dual_sample_flow, assemble_same_response, AMD256GateError

KICK='2026-12-22T20:00:00Z'
def sample(kind):
    base=datetime(2026,12,22,tzinfo=timezone.utc)
    out={'home_team':'A','away_team':'B'}
    for side in ('home_team','away_team'):
        rows=[]
        for i in range(5):
            venue=('home' if side=='home_team' else 'away') if kind=='run2l' else ('home' if i%2==0 else 'away')
            rows.append({'match_id':f'{kind}-{side}-{i}','date':(base-timedelta(days=i+1)).isoformat(),
                         'venue':venue,'opponent':f'O{i}','result':'W','source_id':'src1'})
        out[side]=rows
    return out

class AMD256Tests(unittest.TestCase):
    def test_run1_accepts_mixed_venues_without_five_venue_split(self):
        x=validate_sample(sample('run1'),kind='run1',kickoff_utc=KICK)
        self.assertEqual(x['counts'],{'home_team':5,'away_team':5})
    def test_run2l_enforces_venue_split(self):
        s=sample('run2l'); s['home_team'][0]['venue']='away'
        with self.assertRaises(AMD256GateError): validate_sample(s,kind='run2l',kickoff_utc=KICK)
    def test_same_response_union_and_only_one_hard_zero(self):
        a=validate_sample(sample('run1'),kind='run1',kickoff_utc=KICK)
        b=validate_sample(sample('run2l'),kind='run2l',kickoff_utc=KICK)
        out=assemble_same_response({'1':.6,'X':.2,'2':.2},{'1':.4,'X':.4,'2':.2},run1_sample=a,run2l_sample=b,run1_engine_status='EXECUTED_QC_PASSED',run2l_engine_status='EXECUTED_QC_PASSED')
        self.assertEqual(out['run1']['selected'],'1'); self.assertEqual(out['run2l']['conditional']['1'],0)
        self.assertEqual(out['combined_union']['selection'],'1X'); self.assertEqual(out['combined_union']['excluded_class'],'2')
    def test_run2l_runs_after_run1_freeze(self):
        seen=[]
        def r1(data): seen.append(('r1',data['fingerprint'])); return {'status':'EXECUTED_QC_PASSED','probabilities':{'1':.5,'X':.3,'2':.2}}
        def r2(data,frozen): seen.append(('r2',frozen,data['fingerprint'])); return {'status':'EXECUTED_QC_PASSED','probabilities':{'1':.3,'X':.5,'2':.2}}
        out=execute_dual_sample_flow(run1_sample=sample('run1'),run2l_sample=sample('run2l'),kickoff_utc=KICK,run1_executor=r1,run2l_executor=r2)
        self.assertEqual(seen[0][0],'r1'); self.assertEqual(seen[1][0],'r2'); self.assertEqual(seen[1][1],'1')
        self.assertEqual(out['combined_union']['selection'],'1X')
    def test_no_union_if_either_engine_blocked(self):
        a=validate_sample(sample('run1'),kind='run1',kickoff_utc=KICK); b=validate_sample(sample('run2l'),kind='run2l',kickoff_utc=KICK)
        with self.assertRaises(AMD256GateError): assemble_same_response({'1':.5,'X':.3,'2':.2},{'1':.2,'X':.5,'2':.3},run1_sample=a,run2l_sample=b,run1_engine_status='BLOCKED',run2l_engine_status='EXECUTED_QC_PASSED')
    def test_post_kickoff_records_rejected(self):
        s=sample('run1'); s['home_team'][0]['date']='2026-12-23T00:00:00Z'
        with self.assertRaises(AMD256GateError): validate_sample(s,kind='run1',kickoff_utc=KICK)


    def test_run1_three_percentage_point_band_prefers_draw(self):
        from contract58321_amd256 import select_run1_class
        self.assertEqual(select_run1_class({'1':.34,'X':.33,'2':.33}), 'X')
        self.assertEqual(select_run1_class({'1':.40,'X':.35,'2':.25}), '1')
        self.assertEqual(select_run1_class({'1':.343,'X':.333,'2':.324}), 'X')

    def test_dual_sample_flow_freezes_draw_when_within_tie_band(self):
        seen=[]
        def r1(data):
            return {'status':'EXECUTED_QC_PASSED','probabilities':{'1':.34,'X':.33,'2':.33}}
        def r2(data,frozen):
            seen.append(frozen)
            return {'status':'EXECUTED_QC_PASSED','probabilities':{'1':.4,'X':.35,'2':.25}}
        execute_dual_sample_flow(run1_sample=sample('run1'),run2l_sample=sample('run2l'),kickoff_utc=KICK,
                                 run1_executor=r1,run2l_executor=r2)
        self.assertEqual(seen,['X'])

if __name__=='__main__': unittest.main()