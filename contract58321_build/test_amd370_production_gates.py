"""AMD370 production-path gate regression tests."""
import unittest

from contract58321_amd257_pipeline import (
    _amd370_five_match_window_audit,
    _amd370_independence_audit,
    _rate,
)


class AMD370ProductionGateTests(unittest.TestCase):
    def test_each_of_four_windows_must_have_five_records(self):
        valid = [[{"id": i} for i in range(5)] for _ in range(4)]
        self.assertEqual(
            _amd370_five_match_window_audit(*valid)["status"],
            "FOUR_WINDOWS_AT_LEAST_FIVE",
        )
        for index in range(4):
            for count in range(5):
                windows = [list(x) for x in valid]
                windows[index] = windows[index][:count]
                with self.subTest(window=index, count=count):
                    result = _amd370_five_match_window_audit(*windows)
                    self.assertEqual(result["status"], "BLOCKED_INSUFFICIENT_WINDOW")
                    self.assertFalse(result["padding"])
                    self.assertFalse(result["cross_run_reuse"])

    def test_rate_estimator_has_defence_in_depth(self):
        for count in range(5):
            with self.subTest(count=count):
                with self.assertRaisesRegex(ValueError, "AMD370 blocked"):
                    _rate([1] * count)
        self.assertEqual(_rate([1] * 5)["sample_size"], 5)

    def test_four_distinct_successful_acquisitions_are_required(self):
        ledger = []
        for run_id, team_id in (
            ("RUN1", 10), ("RUN1", 20), ("RUN2L", 10), ("RUN2L", 20)
        ):
            ledger.append({
                "run_id": run_id, "team_id": team_id,
                "route": "OpenLigaDB_fresh_independent_request",
                "status": "SUCCEEDED", "acquisition_id": f"{run_id}-{team_id}",
            })
        self.assertEqual(
            _amd370_independence_audit("openligadb", ledger, 10, 20)["status"],
            "FOUR_INDEPENDENT_ACQUISITIONS_VERIFIED",
        )
        ledger[-1]["acquisition_id"] = ledger[0]["acquisition_id"]
        self.assertEqual(
            _amd370_independence_audit("openligadb", ledger, 10, 20)["status"],
            "BLOCKED_INDEPENDENCE_NOT_PROVEN",
        )

    def test_shared_snapshot_fallback_cannot_prove_independence(self):
        ledger = [{
            "run_id": run_id, "team_id": team_id,
            "route": "caller_supplied_snapshot_revalidation",
            "status": "VERIFIED_INPUT_NOT_INDEPENDENT_LIVE_CAPTURE",
            "acquisition_id": f"{run_id}-{team_id}",
        } for run_id, team_id in (
            ("RUN1", 10), ("RUN1", 20), ("RUN2L", 10), ("RUN2L", 20)
        )]
        self.assertEqual(
            _amd370_independence_audit("openligadb", ledger, 10, 20)["status"],
            "BLOCKED_INDEPENDENCE_NOT_PROVEN",
        )


if __name__ == "__main__":
    unittest.main()
