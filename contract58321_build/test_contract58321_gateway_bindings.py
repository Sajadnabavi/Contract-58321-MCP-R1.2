import unittest
from contract58321_mcp_server import _canonical_hash, _validate_input_bindings, _validate_model_source_links
from test_contract58321_verified_execution import VerifiedExecutionTests
from dataclasses import asdict

class GatewayBindingTests(unittest.TestCase):
    def setUp(self):
        f=VerifiedExecutionTests(); x=f.inputs()
        self.payloads={
          'native_score_core':{'run1':x['native_run1'],'run2l':x['native_run2l']},
          'scoring_conceding_pathways':{'run1':{'config':x['pathway_run1'],'signals':x['pathway_run1_signals']},'run2l':{'config':x['pathway_run2l'],'signals':x['pathway_run2l_signals']}},
          'event_player_coach_bench_runtime':{'run1':x['event_run1'],'run2l':x['event_run2l']},
          'stateful_tactical_mc':{'run1':x['stateful_run1'],'run2l':x['stateful_run2l']}}
        self.manifest={'engine_consumers':{k:['a','b'] for k in self.payloads},'engine_input_bindings':{}}
        for k,v in self.payloads.items():
            self.manifest['engine_input_bindings'][k]={'run1_sha256':_canonical_hash(v['run1']),'run2l_sha256':_canonical_hash(v['run2l']),'run1_evidence_record_ids':['a'],'run2l_evidence_record_ids':['b']}
    def test_all_four_engine_payloads_are_hash_bound(self):
        _validate_input_bindings(self.manifest,self.payloads)
    def test_tampered_numeric_input_is_rejected(self):
        self.payloads['native_score_core']['run1']=type(self.payloads['native_score_core']['run1'])(1.9,1.1)
        with self.assertRaisesRegex(ValueError,'hash does not match'):
            _validate_input_bindings(self.manifest,self.payloads)
    def test_engine_must_reference_its_own_evidence_records(self):
        self.manifest['engine_input_bindings']['native_score_core']['run1_evidence_record_ids']=['not-allowed']
        with self.assertRaisesRegex(ValueError,'assigned to this consumer'):
            _validate_input_bindings(self.manifest,self.payloads)
    def test_pathway_source_must_match_source_ledger_url(self):
        sig=self.payloads['scoring_conceding_pathways']['run1']['signals'][0]
        manifest={'sources':[{'source_id':sig.source_id,'url':'https://wrong.example'}]}
        with self.assertRaisesRegex(ValueError,'not bound'):
            _validate_model_source_links(manifest,[sig],[],[])

if __name__=='__main__': unittest.main()