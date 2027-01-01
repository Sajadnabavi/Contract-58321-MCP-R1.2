"""Tests for the AMD263 ChatGPT analyst package contract."""
import unittest
from contract58321_chatgpt_evidence import (
    AnalystPackageError, validate_analyst_package, validate_independent_pair,
    validate_package_engine_bindings as validate_engine_parameter_bindings_for_test,
)

FIXTURE = {"home": "Home FC", "away": "Away FC", "kickoff_utc": "2027-01-01T20:00:00Z"}
HASH = "a" * 64


def package(run, prefix, sample_count=5):
    keys = ("home_recent", "away_recent") if run == "RUN1" else ("home_team_home", "away_team_away")
    records = [f"{prefix}-e{i}" for i in range(sample_count * 2)]
    samples = {}
    idx = 0
    for key in keys:
        venue = "home" if key in ("home_recent", "home_team_home") else "away"
        rows = []
        for n in range(sample_count):
            rows.append({
                "match_id": f"{prefix}-{key}-{n}",
                "match_utc": f"2026-12-{20-n:02d}T12:00:00Z",
                "finished": True, "venue": venue, "opponent": f"Opponent {n}", "result": "W", "source_id": f"{prefix}-src",
                "evidence_record_id": records[idx],
            })
            idx += 1
        samples[key] = rows
    return {
        "contract": "58321", "producer": "CHATGPT_ANALYST", "run_label": run,
        "package_id": f"{prefix}-package", "acquisition_id": f"{prefix}-acq",
        "analysis_id": f"{prefix}-analysis", "fixture": FIXTURE,
        "source_ledger": [{"source_id": f"{prefix}-src", "url": "https://www.uefa.com/match-centre/test-fixture",
                           "retrieved_at_utc": "2026-12-27T00:00:00Z", "published_at_utc": "2026-12-26T00:00:00Z", "provider": "test-provider", "identity": "test source", "definition": "test records", "unit": "match", "payload_sha256": HASH}],
        "raw_payload_sha256": [HASH], "evidence_record_ids": records,
        "samples": samples,
        "analysis": {"used_match_ids": [x["match_id"] for rows in samples.values() for x in rows],
                     "derived_feature_ids": [f"{prefix}-feature"]},
        "parameters": [{"parameter_id": f"{prefix}-param", "feature_id": f"{prefix}-feature",
                        "status": "ESTIMATED", "value": 1.25, "method": "documented test estimate",
                        "consumption": "DESCRIPTIVE_ONLY", "sample_size": sample_count, "uncertainty": {"range": [1.0, 1.5]},
                        "evidence_record_ids": records[:5]}],
    }


class AnalystPackageTests(unittest.TestCase):
    def test_run1_and_run2l_validate_independently(self):
        result = validate_independent_pair(package("RUN1", "r1"), package("RUN2L", "r2"), FIXTURE)
        self.assertEqual(result["status"], "BOTH_ANALYST_PACKAGES_VALIDATED")
        self.assertEqual(result["server_consumption"], "NOT_YET_PROVEN")

    def test_engine_parameter_binding_checks_actual_payload_value(self):
        p = package("RUN1", "r1")
        p["parameters"][0]["consumption"] = "ENGINE_INPUT"
        p["parameters"][0]["engine_bindings"] = [{
            "engine": "native_score_core", "run_label": "RUN1",
            "payload_path": ["home_lambda"], "bound_value": 1.25,
            "transformation": "documented estimator-to-rate transform"
        }]
        payloads = {name: {"run1": {}, "run2l": {}} for name in (
            "native_score_core", "scoring_conceding_pathways",
            "event_player_coach_bench_runtime", "stateful_tactical_mc")}
        payloads["native_score_core"]["run1"] = {"home_lambda": 1.25}
        result = validate_engine_parameter_bindings_for_test(p, payloads)
        self.assertEqual(result["binding_count"], 1)
        payloads["native_score_core"]["run1"]["home_lambda"] = 1.5
        with self.assertRaises(AnalystPackageError):
            validate_engine_parameter_bindings_for_test(p, payloads)

    def test_unknown_must_not_be_zero(self):
        p = package("RUN1", "r1")
        p["parameters"][0].update(status="UNKNOWN", value=0)
        with self.assertRaises(AnalystPackageError):
            validate_analyst_package(p, "RUN1", FIXTURE)


    def test_each_analyst_window_rejects_one_to_four_matches(self):
        for run, keys in (
            ("RUN1", ("home_recent", "away_recent")),
            ("RUN2L", ("home_team_home", "away_team_away")),
        ):
            for key in keys:
                for count in range(1, 5):
                    candidate = package(run, f"{run}-{key}-{count}", sample_count=5)
                    candidate["samples"][key] = candidate["samples"][key][:count]
                    with self.subTest(run=run, key=key, count=count):
                        with self.assertRaisesRegex(AnalystPackageError, "at least five"):
                            validate_analyst_package(candidate, run, FIXTURE)

    def test_pair_rejects_partial_run_even_when_other_run_is_complete(self):
        r1 = package("RUN1", "r1-partial", sample_count=4)
        r2 = package("RUN2L", "r2-complete", sample_count=5)
        with self.assertRaisesRegex(AnalystPackageError, "at least five"):
            validate_independent_pair(r1, r2, FIXTURE)

    def test_empty_analyst_sample_remains_unknown_and_is_rejected(self):
        p = package("RUN1", "r1-empty", sample_count=0)
        with self.assertRaises(AnalystPackageError, msg="empty sample must not be padded"):
            validate_analyst_package(p, "RUN1", FIXTURE)

    def test_run2l_wrong_venue_rejected(self):
        p = package("RUN2L", "r2")
        p["samples"]["home_team_home"][0]["venue"] = "away"
        with self.assertRaises(AnalystPackageError):
            validate_analyst_package(p, "RUN2L", FIXTURE)

    def test_duplicate_run_ids_rejected(self):
        r1, r2 = package("RUN1", "same"), package("RUN2L", "same")
        with self.assertRaises(AnalystPackageError):
            validate_independent_pair(r1, r2, FIXTURE)


if __name__ == "__main__":
    unittest.main()
