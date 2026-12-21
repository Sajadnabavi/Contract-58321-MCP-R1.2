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

if __name__=='__main__': unittest.main()