import unittest
from contract58321_recovery import recover_until_valid

class RecoveryTests(unittest.TestCase):
    def test_escalates_routes_then_returns_real_valid(self):
        calls=[]
        def bad(): calls.append('official'); return None
        def good(): calls.append('independent'); return {'verified':True}
        out=recover_until_valid(acquisition_routes=[('official',bad),('independent',good)],validator=lambda x: bool(x.get('verified')),max_rounds=10)
        self.assertEqual(out.status,'REAL_VALID'); self.assertTrue(out.release_to_engine)
        self.assertEqual(calls,['official','independent']); self.assertEqual(out.rounds_executed,1)

    def test_estimate_requires_traceable_evidence_and_uncertainty(self):
        estimator=lambda attempts:{'value':1.2,'method':'opponent-adjusted rolling model','evidence_ids':['e1','e2'],'sample_size':10,'uncertainty':{'ci':[1.0,1.4]},'validation':{'passed':True}}
        out=recover_until_valid(acquisition_routes=[('source',lambda:None)],validator=bool,estimator=estimator,max_rounds=2)
        self.assertEqual(out.status,'ESTIMATED_VALID'); self.assertTrue(out.release_to_engine)

    def test_unresolved_never_released(self):
        estimator=lambda attempts:{'value':0.0,'method':'guess','evidence_ids':[],'sample_size':0,'uncertainty':{},'validation':{'passed':False}}
        out=recover_until_valid(acquisition_routes=[('source',lambda:None)],validator=bool,estimator=estimator,max_rounds=10)
        self.assertEqual(out.status,'UNRESOLVED'); self.assertFalse(out.release_to_engine)
        self.assertEqual(out.rounds_executed,10)

    def test_route_exception_is_logged_not_converted_to_value(self):
        out=recover_until_valid(acquisition_routes=[('broken',lambda:1/0)],validator=bool,max_rounds=1)
        self.assertEqual(out.status,'UNRESOLVED'); self.assertEqual(out.attempts[0].status,'ROUTE_ERROR')


    def test_feature_recovery_crosschecks_independent_sources(self):
        sleeps=[]
        def route(provider, origin, value):
            return lambda: {"value":value,"provider":provider,"origin_id":origin,
                "source_id":provider+"-match-1","retrieved_at_utc":"2027-01-02T10:00:00Z",
                "payload_sha256":"a"*64}
        from contract58321_recovery import recover_feature_until_valid
        out=recover_feature_until_valid(feature="goals_for",acquisition_routes=[
            ("provider-a","origin-a",route("provider-a","origin-a",2)),
            ("provider-b","origin-b",route("provider-b","origin-b",2))],
            validator=lambda x:isinstance(x,int),max_rounds=3,sleeper=sleeps.append)
        self.assertEqual(out.status,"REAL_VALID_CROSSCHECKED")
        self.assertEqual(out.valid_source_ids,("provider-a-match-1","provider-b-match-1"))
        self.assertTrue(out.release_to_engine)
        self.assertEqual(sleeps,[])

    def test_feature_recovery_conflict_never_averages_or_releases(self):
        from contract58321_recovery import recover_feature_until_valid
        def route(provider, origin, value):
            return lambda: {"value":value,"provider":provider,"origin_id":origin,
                "source_id":provider+"-match-1","retrieved_at_utc":"2027-01-02T10:00:00Z",
                "payload_sha256":"b"*64}
        out=recover_feature_until_valid(feature="goals_for",acquisition_routes=[
            ("provider-a","origin-a",route("provider-a","origin-a",2)),
            ("provider-b","origin-b",route("provider-b","origin-b",3))],
            validator=lambda x:isinstance(x,int),max_rounds=2,sleeper=lambda _:None)
        self.assertEqual(out.status,"CONFLICT_UNRESOLVED")
        self.assertIsNone(out.value)
        self.assertFalse(out.release_to_engine)

    def test_feature_unknown_only_after_all_routes_and_rounds(self):
        from contract58321_recovery import recover_feature_until_valid
        calls=[]
        def empty(name):
            def run():
                calls.append(name)
                return None
            return run
        out=recover_feature_until_valid(feature="xg_for",acquisition_routes=[
            ("provider-a","origin-a",empty("a")),("provider-b","origin-b",empty("b"))],
            validator=bool,max_rounds=3,sleeper=lambda _:None)
        self.assertEqual(out.status,"UNKNOWN_FINAL_AFTER_EXHAUSTIVE_RECOVERY")
        self.assertEqual(calls,["a","b","a","b","a","b"])
        self.assertEqual(out.rounds_executed,3)
        self.assertFalse(out.release_to_engine)

    def test_feature_route_duplicate_origin_is_rejected(self):
        from contract58321_recovery import recover_feature_until_valid, RecoveryContractError
        with self.assertRaises(RecoveryContractError):
            recover_feature_until_valid(feature="lineup",acquisition_routes=[
                ("provider-a","same-origin",lambda:None),("provider-b","same-origin",lambda:None)],
                validator=bool,max_rounds=1,sleeper=lambda _:None)

    def test_feature_recovery_matrix_isolates_unknown_features(self):
        from contract58321_recovery import recover_feature_matrix
        def envelope(provider,origin,source,value):
            return lambda:{"value":value,"provider":provider,"origin_id":origin,"source_id":source,
                "retrieved_at_utc":"2027-01-02T10:00:00Z","payload_sha256":"c"*64}
        result=recover_feature_matrix(feature_routes={
            "goals_for":[("a","origin-a",envelope("a","origin-a","a1",2)),("b","origin-b",envelope("b","origin-b","b1",2))],
            "xg_for":[("a","origin-c",lambda:None),("b","origin-d",lambda:None)]},
            validators={"goals_for":lambda x:isinstance(x,int),"xg_for":bool},max_rounds=1,sleeper=lambda _:None)
        self.assertEqual(result["goals_for"].status,"REAL_VALID_CROSSCHECKED")
        self.assertEqual(result["xg_for"].status,"UNKNOWN_FINAL_AFTER_EXHAUSTIVE_RECOVERY")


    def test_feature_recovery_rejects_malformed_payload_hash(self):
        from contract58321_recovery import recover_feature_until_valid
        out=recover_feature_until_valid(feature="lineup",acquisition_routes=[
            ("provider-a","origin-a",lambda:{"value":["XI"],"provider":"provider-a","origin_id":"origin-a",
                "source_id":"src-a","retrieved_at_utc":"2027-01-02T10:00:00Z","payload_sha256":"not-a-sha256"})],
            validator=bool,max_rounds=1,minimum_valid_sources=1,sleeper=lambda _:None)
        self.assertEqual(out.status,"UNKNOWN_FINAL_AFTER_EXHAUSTIVE_RECOVERY")
        self.assertEqual(out.attempts[0].status,"INVALID_PROVENANCE")
        self.assertFalse(out.release_to_engine)

if __name__=='__main__': unittest.main()
