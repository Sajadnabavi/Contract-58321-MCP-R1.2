import unittest
from contract58321_resilience import execute_resilient_dual_run

def valid(payload): return isinstance(payload, dict) and payload.get("valid") is True
def estimate(run_id, _events):
    return {"value": {"run": run_id}, "method": "historical-evidence-reconstruction", "evidence_ids": [run_id + "-match-1"], "sample_size": 5, "uncertainty": {"interval": [0.2, 0.8]}, "validation": {"passed": True}}

class ResilienceTests(unittest.TestCase):
    def test_route_failure_does_not_stop_other_run(self):
        def down(): raise TimeoutError("provider down")
        r = execute_resilient_dual_run(run1_routes=[("primary", down)], run2l_routes=[("independent", lambda: {"valid": True})], validator=valid)
        self.assertEqual(r.run1.status, "UNRESOLVED")
        self.assertEqual(r.run2l.status, "REAL_EVIDENCE")
        self.assertFalse(r.release_to_prediction)

    def test_both_runs_reconstruct_independently(self):
        r = execute_resilient_dual_run(run1_routes=[("r1", lambda: None)], run2l_routes=[("r2", lambda: None)], validator=valid, estimator=estimate)
        self.assertEqual(r.run1.estimate["value"]["run"], "RUN1")
        self.assertEqual(r.run2l.estimate["value"]["run"], "RUN2L")
        self.assertEqual(r.status, "BOTH_RUNS_SUPPORTED_WITH_ESTIMATION")
        self.assertTrue(r.release_to_prediction)

    def test_invalid_estimate_is_rejected(self):
        r = execute_resilient_dual_run(run1_routes=[("r1", lambda: None)], run2l_routes=[("r2", lambda: None)], validator=valid, estimator=lambda *_: {"value": 0})
        self.assertEqual(r.run1.status, "UNRESOLVED")
        self.assertFalse(r.release_to_prediction)

    def test_estimator_exception_is_isolated(self):
        calls = []
        def flaky(run_id, events):
            calls.append(run_id)
            if run_id == "RUN1": raise RuntimeError("reconstruction failed")
            return estimate(run_id, events)
        r = execute_resilient_dual_run(run1_routes=[("r1", lambda: None)], run2l_routes=[("r2", lambda: None)], validator=valid, estimator=flaky)
        self.assertEqual(calls, ["RUN1", "RUN2L"])
        self.assertEqual(r.run1.status, "UNRESOLVED")
        self.assertEqual(r.run2l.status, "EVIDENCE_BASED_ESTIMATE")

    def test_consistency_exception_does_not_erase_runs(self):
        def broken(*_): raise ValueError("qc failure")
        r = execute_resilient_dual_run(run1_routes=[("r1", lambda: {"valid": True})], run2l_routes=[("r2", lambda: {"valid": True})], validator=valid, consistency_check=broken)
        self.assertEqual(r.run1.status, "REAL_EVIDENCE")
        self.assertEqual(r.consistency["status"], "CHECK_ERROR")

if __name__ == "__main__": unittest.main()