import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from dataclasses import replace
from contract58321_native import RunConfig
from contract58321_stateful import MatchConfig
from contract58321_engine import execute_verified_match, execute_integrated_engines, _execute_integrated_engines_unchecked
from test_contract58321_pathways import full_signals
from test_contract58321_runtime import model

class VerifiedExecutionTests(unittest.TestCase):
    def manifest(self):
        kickoff=datetime(2026,12,22,20,0,tzinfo=timezone.utc); cutoff=kickoff-timedelta(minutes=10)
        source={"source_id":"test-source","url":"https://www.uefa.com/match-centre/test-fixture","retrieved_at":(cutoff-timedelta(minutes=1)).isoformat(),"published_at":(cutoff-timedelta(minutes=2)).isoformat(),"identity":"synthetic test source descriptor","definition":"fixture and match performance records","unit":"match","payload_sha256":__import__("hashlib").sha256(b"test-source-payload").hexdigest()}
        fields=["fixture_identity","team_form","lineups_availability","player_roles_minutes","coach_tactics","match_state_pathways"]
        records=[{"record_id":f"rec-{i}","source_id":"test-source","field":f,"status":"REAL","value":{"fixture":"A-B","verified":True},"consumer":"execution"} for i,f in enumerate(fields)]
        return {"mode":"SYNTHETIC_TEST_ONLY","fixture":{"home":"A","away":"B","competition":"League","venue":"Stadium","kickoff_utc":kickoff.isoformat()},"sources":[source],"evidence_records":records,"recent_matches":{
            "home_team_all_venue":[{"match_id":f"RH{i}","source_id":"test-source","opponent":f"RHO{i}","result":"W","venue":"away","date":(cutoff-timedelta(days=i+1)).isoformat()} for i in range(5)],
            "away_team_all_venue":[{"match_id":f"RA{i}","source_id":"test-source","opponent":f"RAO{i}","result":"D","venue":"home","date":(cutoff-timedelta(days=i+1)).isoformat()} for i in range(5)],
            "home_team_home":[{"match_id":f"H{i}","source_id":"test-source","opponent":f"OH{i}","result":"W","venue":"home","date":(cutoff-timedelta(days=i+1)).isoformat()} for i in range(5)],
            "away_team_away":[{"match_id":f"A{i}","source_id":"test-source","opponent":f"OA{i}","result":"D","venue":"away","date":(cutoff-timedelta(days=i+1)).isoformat()} for i in range(5)]},"t10_snapshot":{"captured_at":cutoff.isoformat(),"captured_at_local":cutoff.isoformat(),"timezone":"UTC","snapshot_id":"snap-A-B","source_ids":["test-source"],"payload_sha256":[__import__("hashlib").sha256(b"test-source-payload").hexdigest()]},"engine_consumers":{"native_score_core":["rec-0","rec-1"],"scoring_conceding_pathways":["rec-1","rec-2"],"event_player_coach_bench_runtime":["rec-3","rec-4"],"stateful_tactical_mc":["rec-4","rec-5"]}}
    def inputs(self):
        return dict(native_run1=RunConfig(1.4,1.1,max_goals=3,samples=1000),native_run2l=RunConfig(1.3,1.2,max_goals=3,samples=1000,seed=2),pathway_run1=RunConfig(1.4,1.1,max_goals=3,kickoff_utc='2026-12-22T20:00:00Z'),pathway_run1_signals=full_signals('TEST-R1'),pathway_run2l=RunConfig(1.3,1.2,max_goals=3,kickoff_utc='2026-12-22T20:00:00Z'),pathway_run2l_signals=full_signals('TEST-R2L',0.001),event_run1=model(seed=10),event_run2l=model(seed=11,home_access=13,away_access=12),stateful_run1=MatchConfig(1.4,1.1,seed=12,simulations=1000),stateful_run2l=MatchConfig(1.3,1.2,seed=13,simulations=1000))

    def test_synthetic_smoke_executes_four_engines_without_real_evidence_claim(self):
        out=_execute_integrated_engines_unchecked(**self.inputs())
        self.assertTrue(out['qc']['pass'])
        self.assertEqual(len(out['engines']),4)
        self.assertTrue(all(x['status']=='EXECUTED' for x in out['engines'].values()))
        self.assertIn('not proof of fresh sequential evidence acquisition',out['note'])
        order=out['execution_order']
        self.assertLess(order.index('RUN1_STATEFUL_TACTICAL_MC_EXECUTED'),
                        order.index('RUN1_FREEZE_CREATED_BEFORE_ANY_RUN2L_ENGINE_CALL'))
        self.assertLess(order.index('RUN1_FREEZE_CREATED_BEFORE_ANY_RUN2L_ENGINE_CALL'),
                        order.index('RUN2L_NATIVE_SCORE_CORE_EXECUTED'))
        self.assertEqual(out['run1_freeze']['status'],
                         'RUN1_ALL_FOUR_ENGINE_OUTPUTS_QC_PASSED_FROZEN')
        self.assertEqual(len(out['engines']),4)

    def test_engine_qc_uses_real_distribution_validator_result(self):
        failed = {"pass": False, "checks": {"forced_failure": False}}
        with patch("contract58321_engine.validate_distribution", return_value=failed):
            with self.assertRaisesRegex(ArithmeticError, "integrated engine QC failed"):
                _execute_integrated_engines_unchecked(**self.inputs())

    def test_probability_vector_qc_rejects_nonfinite_and_incomplete_vectors(self):
        from contract58321_engine import _probability_vector_valid
        self.assertFalse(_probability_vector_valid({"1": 0.4, "X": float("nan"), "2": 0.6}))
        self.assertFalse(_probability_vector_valid({"1": 0.5, "X": 0.5}))
        self.assertFalse(_probability_vector_valid({"1": 0.5, "X": 0.5, "2": 0.1}))
        self.assertTrue(_probability_vector_valid({"1": 0.4, "X": 0.3, "2": 0.3}))

    def test_public_wrapper_rejects_synthetic_fixture(self):
        with self.assertRaises(ValueError): execute_verified_match(evidence_manifest=self.manifest(),**self.inputs())

    def test_real_engine_evidence_gate_requires_both_run1_all_venue_samples(self):
        from contract58321_evidence import validate_match_evidence, EvidenceGateError
        m = self.manifest()
        m["mode"] = "REAL_MATCH"
        m["recent_matches"].pop("home_team_all_venue")
        with self.assertRaisesRegex(EvidenceGateError, "home_team_all_venue"):
            validate_match_evidence(m)

    def test_real_engine_evidence_gate_rejects_run1_sample_at_or_after_fixture(self):
        from contract58321_evidence import validate_match_evidence, EvidenceGateError
        m = self.manifest()
        m["mode"] = "REAL_MATCH"
        m["recent_matches"]["away_team_all_venue"][0]["date"] = m["fixture"]["kickoff_utc"]
        with self.assertRaisesRegex(EvidenceGateError, "must precede"):
            validate_match_evidence(m)

    def test_real_engine_evidence_gate_rejects_unsorted_run1_recent_matches(self):
        from contract58321_evidence import validate_match_evidence, EvidenceGateError
        m = self.manifest()
        m["mode"] = "REAL_MATCH"
        rows = m["recent_matches"]["home_team_all_venue"]
        rows[0], rows[1] = rows[1], rows[0]
        with self.assertRaisesRegex(EvidenceGateError, "newest-first"):
            validate_match_evidence(m)

    def test_real_engine_evidence_gate_allows_partial_when_exact_t10_is_absent(self):
        from contract58321_evidence import validate_match_evidence
        m = self.manifest()
        m["mode"] = "REAL_MATCH"
        m.pop("t10_snapshot")
        result = validate_match_evidence(m)
        self.assertEqual(result["t10_status"], "PARTIAL_T10_UNAVAILABLE")
        self.assertIn("No exact", result["t10_reason"])

    def test_real_engine_evidence_gate_rejects_t10_local_offset_mismatch(self):
        from contract58321_evidence import validate_match_evidence, EvidenceGateError
        m = self.manifest()
        m["mode"] = "REAL_MATCH"
        m["t10_snapshot"]["timezone"] = "Europe/London"
        m["t10_snapshot"]["captured_at_local"] = "2026-12-22T19:50:00+01:00"
        with self.assertRaisesRegex(EvidenceGateError, "local timestamp/offset"):
            validate_match_evidence(m)

    def test_real_engine_evidence_gate_requires_raw_source_payload_hash(self):
        from contract58321_evidence import validate_match_evidence, EvidenceGateError
        m = self.manifest()
        m["mode"] = "REAL_MATCH"
        m["sources"][0].pop("payload_sha256")
        with self.assertRaisesRegex(EvidenceGateError, "raw payload SHA-256"):
            validate_match_evidence(m)

    def test_reserved_example_host_rejected_even_when_mode_claims_real(self):
        from contract58321_evidence import validate_match_evidence, EvidenceGateError
        m=self.manifest(); m['mode']='REAL_MATCH'; m['sources'][0]['url']='https://league.example/match-centre'
        with self.assertRaises(EvidenceGateError): validate_match_evidence(m)

    def test_invalid_numeric_payload_blocked_before_engine_call(self):
        inputs=self.inputs(); inputs['native_run1']=replace(inputs['native_run1'],home_lambda=float('nan'))
        with patch('contract58321_engine.validate_match_evidence', return_value={'status':'TEST_ONLY'}):
            with self.assertRaises(ValueError): execute_integrated_engines(evidence_manifest=self.manifest(),**inputs)

    def test_estimate_metadata_schema_requires_traceable_base_and_uncertainty(self):
        from contract58321_evidence import validate_match_evidence, EvidenceGateError
        # Schema-only test fixture. It is not a real match or a source-authenticity claim.
        m=self.manifest(); m['mode']='REAL_MATCH'
        m['evidence_records'][0]['status']='ESTIMATED_VALID'
        m['evidence_records'][0]['estimate']={'method':'opponent-adjusted rolling estimator','sample_size':10,'evidence_record_ids':['rec-1','rec-2'],'uncertainty':{'ci':[0.8,1.2]},'validation':{'passed':True}}
        self.assertEqual(validate_match_evidence(m)['status'],'EVIDENCE_METADATA_GATE_PASSED')
        m['evidence_records'][0]['estimate']['evidence_record_ids']=[]
        with self.assertRaises(EvidenceGateError): validate_match_evidence(m)

if __name__ == '__main__': unittest.main()