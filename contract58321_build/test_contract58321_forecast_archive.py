import hashlib
import os
import tempfile
import unittest
from unittest.mock import patch, Mock

from contract58321_forecast_archive import (
    ArchiveError, initialize_archive, record_forecasts, verify_and_settle_forecast,
    get_settled_forecast_records, archive_summary, settle_due_forecasts, _connect,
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
            "kickoff_utc": "2099-12-29T19:30:00Z",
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
        payload = {
            "matchDateTimeUTC": "2099-12-29T19:30:00Z",
            "team1": {"teamName": "Home FC"},
            "team2": {"teamName": "Away FC"},
            "matchResults": [{"resultTypeID": 2, "resultName": "Endergebnis",
                              "pointsTeam1": 2, "pointsTeam2": 1, "resultOrderID": 1}],
        }
        raw = __import__("json").dumps(payload).encode()
        response = Mock()
        response.content = raw
        response.headers = {"content-type": "application/json"}
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        with patch("contract58321_forecast_archive.httpx.get", return_value=response):
            settled = verify_and_settle_forecast(
                forecast_id=chosen, source_id="openligadb-123",
                source_url="https://api.openligadb.de/getmatchdata/123",
                db_path=self.db)
        self.assertEqual(settled["status"], "SETTLEMENT_VERIFIED_AND_ARCHIVED")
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
        payload = {
            "matchDateTimeUTC": "2099-12-29T19:30:00Z",
            "team1": {"teamName": "Home FC"}, "team2": {"teamName": "Away FC"},
            "matchResults": [{"resultTypeID": 2, "pointsTeam1": 0, "pointsTeam2": 0}],
        }
        response = Mock()
        response.content = __import__("json").dumps(payload).encode()
        response.headers = {"content-type": "application/json"}
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        args = dict(forecast_id=records[0]["forecast_id"], source_id="openligadb-124",
                    source_url="https://api.openligadb.de/getmatchdata/124", db_path=self.db)
        with patch("contract58321_forecast_archive.httpx.get", return_value=response):
            verify_and_settle_forecast(**args)
            with self.assertRaises(Exception):
                verify_and_settle_forecast(**args)

    def test_archives_active_amd257_results_only_route(self):
        manifest = {
            "execution_identity": "AMD257-TEST",
            "run1_evidence_record_ids": ["openligadb-run1-source"],
            "run2l_evidence_record_ids": ["openligadb-run2l-source"],
        }
        execution = {
            "evidence_manifest_sha256": digest("amd257-manifest"),
            "engines": {
                "amd257_results_only": {
                    "run1": {"probabilities": {"1": .5, "X": .25, "2": .25}},
                    "run2l": {"probabilities": {"1": .2, "X": .3, "2": .5}},
                }
            },
        }
        rows = record_forecasts(
            fixture={"home_team_id": 10, "away_team_id": 20,
                     "kickoff_utc": "2099-12-29T19:30:00Z"},
            manifest=manifest, execution=execution,
            engine_names=("amd257_results_only",), db_path=self.db)
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["engine"] for row in rows}, {"amd257_results_only"})
        self.assertEqual({row["run"] for row in rows}, {"RUN1", "RUN2L"})

    def test_automatic_settlement_runs_on_next_prediction_and_groups_engine_records(self):
        fixture = {
            "fixture_id": "fixture-past-001", "home": "Home FC", "away": "Away FC",
            "kickoff_utc": "2020-01-01T19:30:00Z",
        }
        manifest = {
            "execution_identity": "AMD302-AUTO-SETTLE-TEST",
            "sources": [{"url": "https://api.openligadb.de/getmatchdata/bl1/2020"}],
            "engine_input_bindings": self.manifest["engine_input_bindings"],
        }
        with patch("contract58321_forecast_archive.utc_now",
                   return_value="2019-12-31T12:00:00Z"):
            records = record_forecasts(
                fixture=fixture, manifest=manifest,
                execution=self.execution, db_path=self.db)
        payload = {
            "matchDateTimeUTC": "2020-01-01T19:30:00Z",
            "team1": {"teamName": "Home FC"}, "team2": {"teamName": "Away FC"},
            "matchResults": [{"resultTypeID": 2, "pointsTeam1": 0, "pointsTeam2": 1}],
        }
        response = Mock()
        response.content = __import__("json").dumps(payload).encode()
        response.headers = {"content-type": "application/json"}
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        with patch("contract58321_forecast_archive.httpx.get", return_value=response) as get:
            result = settle_due_forecasts(db_path=self.db)
        self.assertEqual(result["status"], "AUTO_SETTLEMENT_ATTEMPTED")
        self.assertEqual(result["forecast_records_settled"], 8)
        self.assertEqual(get.call_count, 1)
        settled = get_settled_forecast_records(db_path=self.db)
        self.assertEqual(len(settled), 8)
        self.assertTrue(all(row["actual"] == "2" for row in settled))

    def test_rejects_untrusted_settlement_endpoint(self):
        with self.assertRaises(ArchiveError):
            verify_and_settle_forecast(
                forecast_id="missing", source_id="source",
                source_url="http://insecure.example/results",
                db_path=self.db)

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
