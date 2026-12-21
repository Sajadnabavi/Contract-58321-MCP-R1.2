import unittest

from contract58321_lineage import (
    collect_engine_parameters, validate_engine_parameter_lineage, ParameterLineageError,
)
from test_contract58321_verified_execution import VerifiedExecutionTests


def make_manifest(parameters):
    records = []
    bindings = []
    for i, (path, item) in enumerate(parameters.items()):
        rid = f"parameter-record-{i}"
        records.append({
            "record_id": rid, "source_id": "source-A", "field": path,
            "status": "REAL", "value": item["value"], "consumer": item["consumer"],
        })
        bindings.append({
            "parameter_path": path, "value": item["value"], "consumer": item["consumer"],
            "unit": item["unit"], "transformation": "direct evidence mapping",
            "uncertainty": 0.0, "dependency_group": f"dep-{path}",
            "evidence_record_ids": [rid],
        })
    return {"evidence_records": records, "parameter_bindings": bindings}


class ParameterLineageTests(unittest.TestCase):
    def setUp(self):
        self.inputs = VerifiedExecutionTests().inputs()
        self.parameters = collect_engine_parameters(**self.inputs)

    def test_every_engine_numeric_input_is_bound_to_matching_evidence_record(self):
        manifest = make_manifest(self.parameters)
        got = validate_engine_parameter_lineage(manifest, self.parameters)
        self.assertEqual(got["status"], "PARAMETER_LINEAGE_BOUND")
        self.assertEqual(got["parameter_count"], len(self.parameters))
        self.assertEqual(got["run1_run2l_independence"],
                         "NO_SHARED_RECORD_OR_DEPENDENCY_OVERLAP_DETECTED")

    def test_parameter_value_must_equal_actual_engine_input(self):
        manifest = make_manifest(self.parameters)
        manifest["parameter_bindings"][0]["value"] += 0.01
        with self.assertRaisesRegex(ParameterLineageError, "does not equal"):
            validate_engine_parameter_lineage(manifest, self.parameters)

    def test_every_numeric_input_requires_a_binding(self):
        manifest = make_manifest(self.parameters)
        manifest["parameter_bindings"].pop()
        with self.assertRaisesRegex(ParameterLineageError, "coverage mismatch"):
            validate_engine_parameter_lineage(manifest, self.parameters)

    def test_evidence_record_must_resolve_and_match_path_and_consumer(self):
        manifest = make_manifest(self.parameters)
        manifest["parameter_bindings"][0]["evidence_record_ids"] = ["missing"]
        with self.assertRaisesRegex(ParameterLineageError, "unresolved evidence"):
            validate_engine_parameter_lineage(manifest, self.parameters)

    def test_run1_run2l_shared_dependency_group_is_not_independent(self):
        manifest = make_manifest(self.parameters)
        run1_index = next(i for i, b in enumerate(manifest["parameter_bindings"])
                          if b["parameter_path"] == "native_run1.home_lambda")
        run2_index = next(i for i, b in enumerate(manifest["parameter_bindings"])
                          if b["parameter_path"] == "native_run2l.home_lambda")
        manifest["parameter_bindings"][run1_index]["dependency_group"] = "shared-feed"
        manifest["parameter_bindings"][run2_index]["dependency_group"] = "shared-feed"
        got = validate_engine_parameter_lineage(manifest, self.parameters)
        self.assertEqual(got["run1_run2l_independence"], "NOT_INDEPENDENT")
        self.assertIn("shared-feed", got["run1_run2l_dependency_group_overlap"])


if __name__ == "__main__":
    unittest.main()
