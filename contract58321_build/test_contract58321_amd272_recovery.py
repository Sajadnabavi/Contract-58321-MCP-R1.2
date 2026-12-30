import unittest
from hashlib import sha256

from contract58321_amd272_recovery import Stage, execute_non_blocking_recovery


def package(run, records=None):
    records = records or [run + "-e1"]
    return {"acquisition_id": run + "-acq", "evidence_record_ids": records,
            "source_ledger": [{"source_id": run + "-src", "source_key": "provider/" + run, "payload_sha256": sha256((run + "-payload").encode()).hexdigest()}],
            "samples": {"matches": [run + "-m1"]}}


def consumer(evidence):
    rid = evidence["evidence_record_ids"][0]
    return {"input_ids": [rid], "method": "test-derived", "output": {"value": 7},
            "consumer_id": "test-consumer"}


class AMD272RecoveryTests(unittest.TestCase):
    def test_both_runs_and_all_modules_execute_independently(self):
        calls = []
        def r1():
            calls.append("r1")
            return package("r1")
        def r2():
            calls.append("r2")
            return package("r2")
        out = execute_non_blocking_recovery(r1, r2, [Stage("score", consumer), Stage("draw", consumer)])
        self.assertEqual(calls, ["r1", "r2"])
        self.assertEqual(out["status"], "EXECUTED")
        self.assertEqual(out["counts"]["RUN1"]["executed"], 2)
        self.assertEqual(out["counts"]["RUN2L"]["executed"], 2)
        self.assertNotEqual(out["run_acquisition"]["RUN1"]["payload_sha256"],
                            out["run_acquisition"]["RUN2L"]["payload_sha256"])

    def test_one_run_outage_does_not_stop_other_run(self):
        def fail():
            raise TimeoutError("provider timeout")
        out = execute_non_blocking_recovery(fail, lambda: package("r2"), [Stage("score", consumer)])
        self.assertEqual(out["status"], "PARTIAL")
        self.assertEqual(out["module_execution"]["RUN1"]["score"]["status"], "NOT_EXECUTED")
        self.assertEqual(out["module_execution"]["RUN2L"]["score"]["status"], "EXECUTED")

    def test_one_consumer_failure_does_not_stop_other_consumers(self):
        def bad(_):
            raise RuntimeError("consumer failed")
        out = execute_non_blocking_recovery(lambda: package("r1"), lambda: package("r2"),
                                            [Stage("bad", bad), Stage("good", consumer)])
        self.assertEqual(out["module_execution"]["RUN1"]["bad"]["status"], "UNAVAILABLE")
        self.assertEqual(out["module_execution"]["RUN1"]["good"]["status"], "EXECUTED")
        self.assertEqual(out["module_execution"]["RUN2L"]["good"]["status"], "EXECUTED")

    def test_missing_execution_proof_is_not_executed(self):
        def incomplete(_):
            return {"input_ids": ["r1-e1"], "method": "x", "output": {"x": 1}}
        out = execute_non_blocking_recovery(lambda: package("r1"), lambda: package("r2"),
                                            [Stage("score", incomplete)])
        self.assertEqual(out["module_execution"]["RUN1"]["score"]["status"], "PARTIAL")

    def test_run_id_reuse_invalidates_both_without_cross_run_fabrication(self):
        same = lambda: {"acquisition_id": "same", "evidence_record_ids": ["e1"],
                        "source_ledger": [{"source_id": "s1", "source_key": "provider/same", "payload_sha256": "b" * 64}], "samples": {}}
        out = execute_non_blocking_recovery(same, same, [Stage("score", consumer)])
        self.assertEqual(out["run_acquisition"]["RUN1"]["status"], "INVALID")
        self.assertEqual(out["run_acquisition"]["RUN2L"]["status"], "INVALID")

    def test_evidence_record_overlap_invalidates_both_runs(self):
        out = execute_non_blocking_recovery(lambda: package("r1", ["shared"]),
                                            lambda: package("r2", ["shared"]), [Stage("score", consumer)])
        self.assertEqual(out["run_acquisition"]["RUN1"]["status"], "INVALID")
        self.assertEqual(out["run_acquisition"]["RUN2L"]["status"], "INVALID")

    def test_identical_source_endpoint_payload_across_runs_is_rejected(self):
        def make(run):
            return {"acquisition_id": run + "-acq", "evidence_record_ids": [run + "-e1"],
                    "source_ledger": [{"source_id": run + "-source",
                                       "url": "https://provider.example/results/season",
                                       "payload_sha256": "a" * 64}],
                    "samples": {"matches": [run + "-match"]}}
        out = execute_non_blocking_recovery(lambda: make("r1"), lambda: make("r2"),
                                            [Stage("score", consumer)])
        self.assertEqual(out["run_acquisition"]["RUN1"]["status"], "INVALID")
        self.assertEqual(out["run_acquisition"]["RUN2L"]["status"], "INVALID")
        self.assertIn("identical source endpoint payload fingerprints",
                      out["run_acquisition"]["RUN1"]["reason"])

    def test_invalid_payload_hash_is_rejected(self):
        def malformed(run):
            return {"acquisition_id": run + "-acq", "evidence_record_ids": [run + "-e1"],
                    "source_ledger": [{"source_id": run + "-source",
                                       "url": "https://provider.example/" + run,
                                       "payload_sha256": "not-a-sha256"}],
                    "samples": {}}
        out = execute_non_blocking_recovery(lambda: malformed("r1"), lambda: package("r2"),
                                            [Stage("score", consumer)])
        self.assertEqual(out["run_acquisition"]["RUN1"]["status"], "UNAVAILABLE")

    def test_url_query_order_does_not_hide_identical_payload_reuse(self):
        def make(run, url):
            return {"acquisition_id": run + "-acq", "evidence_record_ids": [run + "-e1"],
                    "source_ledger": [{"source_id": run + "-source", "url": url,
                                       "payload_sha256": "c" * 64}],
                    "samples": {"matches": [run + "-match"]}}
        out = execute_non_blocking_recovery(
            lambda: make("r1", "HTTPS://Provider.Example/results?season=2026&league=PL"),
            lambda: make("r2", "https://provider.example/results?league=PL&season=2026"),
            [Stage("score", consumer)])
        self.assertEqual(out["run_acquisition"]["RUN1"]["status"], "INVALID")
        self.assertEqual(out["run_acquisition"]["RUN2L"]["status"], "INVALID")


if __name__ == "__main__":
    unittest.main()
