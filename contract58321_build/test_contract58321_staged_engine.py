import unittest
from dataclasses import replace

from contract58321_native import RunConfig
from contract58321_stateful import MatchConfig
from contract58321_staged_engine import (
    StagedExecutionBlocked, canonical_sha256, execute_single_run,
)
from test_contract58321_pathways import full_signals
from test_contract58321_runtime import model


KO = "2026-12-21T20:00:00Z"


class StagedEngineTests(unittest.TestCase):
    def _fixture(self, run_label="RUN1", selected=None):
        native = RunConfig(1.35, 1.05, max_goals=8, samples=2000, seed=58321, kickoff_utc=KO)
        pathway = RunConfig(1.30, 1.10, max_goals=8, samples=2000, seed=58322, kickoff_utc=KO)
        signals = full_signals("STAGED-" + run_label, 0.001 if run_label == "RUN2L" else 0.0)
        event = model(seed=58323 if run_label == "RUN1" else 58324)
        stateful = MatchConfig(1.3, 1.1, seed=58325 if run_label == "RUN1" else 58326, simulations=2000)
        sources = {}
        for signal in signals:
            sources[signal.source_id] = signal.source_url
        for profile in (event.home, event.away):
            for value in (profile.access_per90, profile.chance_quality,
                          profile.conversion_multiplier, profile.prevention):
                sources[value.source_id] = value.source_url
        records = []
        for i, (sid, url) in enumerate(sources.items()):
            records.append({
                "record_id": f"record-{i}", "source_id": sid,
                "status": "VERIFIED_DERIVED", "value": {"source_bound": True},
                "consumer": "staged_engine",
            })
        engine_ids = {
            "native_score_core": [records[0]["record_id"]],
            "scoring_conceding_pathways": [r["record_id"] for r in records if r["source_id"].startswith("STAGED-")],
            "event_player_coach_bench_runtime": [r["record_id"] for r in records if r["source_id"].startswith(("HOME-", "AWAY-"))],
            "stateful_tactical_mc": [records[0]["record_id"]],
        }
        payloads = {
            "native_score_core": native,
            "scoring_conceding_pathways": {"config": pathway, "signals": list(signals)},
            "event_player_coach_bench_runtime": event,
            "stateful_tactical_mc": stateful,
        }
        manifest = {
            "mode": "REAL_MATCH",
            "run_label": run_label,
            "fixture": {"home": "Home FC", "away": "Away FC", "competition": "Test League",
                        "venue": "Test Ground", "kickoff_utc": KO},
            "acquisition": {
                "acquisition_id": "acq-" + run_label,
                "run_label": run_label,
                "sample_target_met": True,
                "sample_counts": {
                    ("run1_home_all_venue" if run_label == "RUN1" else "run2l_home_home"): 5,
                    ("run1_away_all_venue" if run_label == "RUN1" else "run2l_away_away"): 5,
                },
                "windows": {
                    ("run1_home_all_venue" if run_label == "RUN1" else "run2l_home_home"): {
                        "sample_count": 5, "sample_target_met": True,
                        "matches": [{"match_id": f"h-{i}", "match_utc": f"2026-12-{20-i:02d}T18:00:00Z",
                                     "venue": "home" if run_label == "RUN2L" else "away"} for i in range(5)]
                    },
                    ("run1_away_all_venue" if run_label == "RUN1" else "run2l_away_away"): {
                        "sample_count": 5, "sample_target_met": True,
                        "matches": [{"match_id": f"a-{i}", "match_utc": f"2026-12-{20-i:02d}T17:00:00Z",
                                     "venue": "away"} for i in range(5)]
                    },
                },
            },
            "sources": [{"source_id": sid, "url": url} for sid, url in sources.items()],
            "evidence_records": records,
            "engine_consumers": engine_ids,
            "engine_input_bindings": {
                name: {"payload_sha256": canonical_sha256(payloads[name]),
                       "evidence_record_ids": engine_ids[name]}
                for name in payloads
            },
        }
        return manifest, native, pathway, signals, event, stateful

    def test_run1_executes_four_engines_without_run2l_payload(self):
        manifest, native, pathway, signals, event, stateful = self._fixture("RUN1")
        out = execute_single_run(
            run_label="RUN1", evidence_manifest=manifest,
            native_config=native, pathway_config=pathway, pathway_signals=signals,
            event_model=event, stateful_config=stateful,
        )
        self.assertEqual(out["status"], "FOUR_ENGINES_SINGLE_RUN_EXECUTED")
        self.assertEqual(out["run_label"], "RUN1")
        self.assertEqual(set(out["engine_probability_outputs"]), {
            "native_score_core", "scoring_conceding_pathways",
            "event_player_coach_bench_runtime", "stateful_tactical_mc",
        })
        self.assertIn(out["run1_selected_class"], {"1", "X", "2"})
        self.assertEqual(out["prediction_release"], "BLOCKED_UNTIL_BOTH_RUNS_FUSED_CALIBRATED_AND_ALL_RELEASE_GATES_PASS")

    def test_run2l_hard_zeroes_home_win_and_run1_class_after_full_vectors(self):
        manifest, native, pathway, signals, event, stateful = self._fixture("RUN2L", selected="X")
        out = execute_single_run(
            run_label="RUN2L", evidence_manifest=manifest,
            native_config=native, pathway_config=pathway, pathway_signals=signals,
            event_model=event, stateful_config=stateful, run1_selected_class="X",
        )
        for choice in out["run2l_conditional_choices"].values():
            self.assertEqual(choice["conditional"]["1"], 0.0)
            self.assertEqual(choice["conditional"]["X"], 0.0)
            self.assertEqual(choice["selected"], "2")
            self.assertAlmostEqual(sum(choice["conditional"].values()), 1.0)

    def test_run2l_without_server_supplied_run1_class_is_blocked(self):
        manifest, native, pathway, signals, event, stateful = self._fixture("RUN2L")
        with self.assertRaisesRegex(StagedExecutionBlocked, "server-authenticated Run1"):
            execute_single_run(
                run_label="RUN2L", evidence_manifest=manifest,
                native_config=native, pathway_config=pathway, pathway_signals=signals,
                event_model=event, stateful_config=stateful,
            )

    def test_wrong_acquisition_run_label_is_blocked(self):
        manifest, native, pathway, signals, event, stateful = self._fixture("RUN1")
        manifest["run_label"] = "RUN2L"
        with self.assertRaisesRegex(StagedExecutionBlocked, "run_label mismatch"):
            execute_single_run(
                run_label="RUN1", evidence_manifest=manifest,
                native_config=native, pathway_config=pathway, pathway_signals=signals,
                event_model=event, stateful_config=stateful,
            )


if __name__ == "__main__":
    unittest.main()
