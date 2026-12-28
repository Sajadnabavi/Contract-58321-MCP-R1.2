import hashlib
import os
import tempfile
import unittest

from contract58321_forecast_archive import (
    ArchiveError, initialize_archive, record_forecasts, settle_forecast,
    get_settled_forecast_records, archive_summary, _connect,
)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class ForecastArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "archive.sqlite3")
        initialize_archive(self.db)
        self.fixture = {
            "fixture_id": "fixture-test-001",
            "home": "Home FC",
            "away": "Away FC",
            "kickoff_utc": "2026-12-29T19:30:00Z",
        }
        self.manifest = {
            "execution_identity": "AMD302-TEST",
            "engine_input_bindings": {
                engine: {
                    "run1_evidence_record_ids": [engine + "-r1"],
                    "run2l_evidence_record_ids": [engine + "-r2"],
                } for engine in (
                    "native_score_core", "scoring_conceding_pathways",
                    "event_player_coach_bench_runtime", "stateful_tactical_mc")
            },
        }
        self.execution = {
            "evidence_manifest_sha256": digest("manifest"),
            "engines": {
                "native_score_core": {
                    "run1": {"distribution": {"p1": .4, "px": .3, "p2": .3}},
                    "run2l": {"distribution": {"p1": .3, "px": .3, "p2": .4}},
                },
                "scoring_conceding_pathways": {
                    "run1": {"vector": {"1": .4, "X": .3, "2": .3}},
                    "run2l": {"vector": {"1": .3, "X": .3, "2": .4}},
                },
                "event_player_coach_bench_runtime": {
                    "run1": {"probabilities": {"1": .4, "X": .3, "2": .3}},
                    "run2l": {"probabilities": {"1": .3, "X": .3, "2": .4}},
                },
                "stateful_tactical_mc": {
                    "run1": {"probabilities": {"1": .4, "X": .3, "2": .3}},
                    "run2l": {"probabilities": {"1": .3, "X": .3, "2": .4}},
                },
            },
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_initialization_and_empty_status(self):
        status = initialize_archive(self.db)
        self.assertEqual(status["status"], "ARCHIVE_SCHEMA_READY")
        self.assertEqual(status["forecast_records"], 0)

    def test_archives_eight_vectors_and_only_settled_records_feed_calibration(self):
        records = record_forecasts(
            fixture=self.fixture, manifest=self.manifest,
            execution=self.execution, db_path=self.db)
        self.assertEqual(len(records), 8)
        self.assertEqual(get_settled_forecast_records(db_path=self.db), [])
        chosen = records[0]["forecast_id"]
        settled = settle_forecast(
            forecast_id=chosen, actual="1",
            settled_at_utc="2026-12-30T12:00:00Z",
            source_id="official-results-001",
            source_url="https://example.org/results/fixture-test-001",
            evidence_sha256=digest("verified-source"),
            db_path=self.db)
        self.assertEqual(settled["status"], "SETTLEMENT_ARCHIVED")
        rows = get_settled_forecast_records(db_path=self.db)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["forecast_id"], chosen)
        self.assertEqual(rows[0]["actual"], "1")
        self.assertEqual(rows[0]["engine"], records[0]["engine"])
        summary = archive_summary(self.db)
        self.assertEqual(summary["forecast_records"], 8)
        self.assertEqual(summary["verified_settlements"], 1)

    def test_duplicate_settlement_is_rejected(self):
        records = record_forecasts(
            fixture=self.fixture, manifest=self.manifest,
            execution=self.execution, db_path=self.db)
        args = dict(
            forecast_id=records[0]["forecast_id"], actual="X",
            settled_at_utc="2026-12-30T12:00:00Z",
            source_id="official-results-002",
            source_url="https://example.org/results/fixture-test-001",
            evidence_sha256=digest("source"),
            db_path=self.db)
        settle_forecast(**args)
        with self.assertRaises(Exception):
            settle_forecast(**args)

    def test_rejects_unverified_settlement(self):
        with self.assertRaises(ArchiveError):
            settle_forecast(
                forecast_id="missing", actual="1",
                settled_at_utc="2026-12-30T12:00:00Z",
                source_id="", source_url="http://insecure.example",
                evidence_sha256="bad", db_path=self.db)

    def test_forecast_rows_are_append_only(self):
        records = record_forecasts(
            fixture=self.fixture, manifest=self.manifest,
            execution=self.execution, db_path=self.db)
        conn = _connect(self.db)
        try:
            with self.assertRaises(Exception):
                conn.execute("DELETE FROM forecast_records WHERE forecast_id=?",
                             (records[0]["forecast_id"],))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
