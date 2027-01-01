import unittest, os
from unittest.mock import patch
from fastapi.testclient import TestClient
from contract58321_mcp_server import app, _health, execute_tool, _history_windows_target_met, _build_acquired_tactical_diagnostics, _attach_acquired_evidence_diagnostics, _safe_professional_acquisition, _safe_multi_provider_acquisition

class MCPBridgeTests(unittest.TestCase):
    def test_execute_tool_forwards_fusion_calibration_to_engine_boundary(self):
        calibration = {"calibration_id": "fixture-calibration"}
        fake = object()
        with patch("contract58321_mcp_server._run_config", return_value=fake), \
             patch("contract58321_mcp_server._pathway_signal", return_value=fake), \
             patch("contract58321_mcp_server._event_model", return_value=fake), \
             patch("contract58321_mcp_server._match_config", return_value=fake), \
             patch("contract58321_mcp_server._validate_input_bindings"), \
             patch("contract58321_mcp_server._validate_model_source_links"), \
             patch("contract58321_mcp_server.execute_integrated_engines", return_value={"status": "TEST_ONLY"}) as engine:
            args = {
                "evidence_manifest": {},
                "native_run1": {}, "native_run2l": {},
                "pathway_run1": {}, "pathway_run1_signals": [{}],
                "pathway_run2l": {}, "pathway_run2l_signals": [{}],
                "event_run1": {}, "event_run2l": {},
                "stateful_run1": {}, "stateful_run2l": {},
                "fusion_calibration": calibration,
            }
            self.assertEqual(execute_tool(args), {"status": "TEST_ONLY"})
            self.assertIs(engine.call_args.kwargs["fusion_calibration"], calibration)

    def test_execute_tool_rejects_unknown_fields_even_with_optional_calibration(self):
        args = {
            "evidence_manifest": {},
            "native_run1": {}, "native_run2l": {},
            "pathway_run1": {}, "pathway_run1_signals": [],
            "pathway_run2l": {}, "pathway_run2l_signals": [],
            "event_run1": {}, "event_run2l": {},
            "stateful_run1": {}, "stateful_run2l": {},
            "fusion_calibration": {},
            "unexpected": True,
        }
        with self.assertRaisesRegex(ValueError, "optional fields"):
            execute_tool(args)

    def setUp(self):
        self.old_token=os.environ.get("CONTRACT58321_MCP_BEARER_TOKEN")
        os.environ["CONTRACT58321_MCP_BEARER_TOKEN"]="test-secret-token-that-is-at-least-32-bytes-long"
        self.client=TestClient(app)
    def tearDown(self):
        if self.old_token is None: os.environ.pop("CONTRACT58321_MCP_BEARER_TOKEN",None)
        else: os.environ["CONTRACT58321_MCP_BEARER_TOKEN"]=self.old_token
    def post(self, payload, token="test-secret-token-that-is-at-least-32-bytes-long"):
        headers={"Authorization":f"Bearer {token}"} if token else {}
        return self.client.post('/mcp',json=payload,headers=headers)
    def test_mcp_rejects_missing_or_invalid_bearer(self):
        payload={'jsonrpc':'2.0','id':1,'method':'tools/list','params':{}}
        self.assertEqual(self.client.post('/mcp',json=payload).status_code,401)
        self.assertEqual(self.post(payload,token="wrong-token").status_code,401)
    def test_mcp_body_limit(self):
        payload={'jsonrpc':'2.0','id':1,'method':'tools/list','params':{}}
        r=self.client.post('/mcp',json=payload,headers={"Authorization":"Bearer test-secret-token-that-is-at-least-32-bytes-long","Content-Length":str(2*1024*1024+1)})
        self.assertEqual(r.status_code,413)
    def test_actual_oversized_body_is_rejected_even_without_content_length(self):
        body = b"{" + (b" " * (2 * 1024 * 1024)) + b"}"
        r = self.client.post('/mcp', content=body, headers={"Authorization":"Bearer test-secret-token-that-is-at-least-32-bytes-long", "Content-Type":"application/json", "Transfer-Encoding":"chunked"})
        self.assertEqual(r.status_code, 413)
    def test_mcp_fails_closed_when_server_secret_is_unconfigured(self):
        os.environ.pop("CONTRACT58321_MCP_BEARER_TOKEN",None)
        payload={'jsonrpc':'2.0','id':1,'method':'tools/list','params':{}}
        r=self.client.post('/mcp',json=payload)
        self.assertEqual(r.status_code,503)
    def test_health_is_explicit_about_missing_live_adapter(self):
        r=self.client.get('/health'); self.assertEqual(r.status_code,200)
        d=r.json(); self.assertEqual(len(d['engines']),4)
        self.assertIn('RESULTS_ONLY',d['live_data_adapter'])
        self.assertTrue(d['fail_closed'])
        self.assertEqual(d['daily_fixture_capacity_target'], 30)
        self.assertIn('SYNTHETIC_30_SEQUENTIAL_FIXTURES_PASS', d['daily_fixture_capacity_validation'])
        self.assertIn('LIVE_PROVIDER_AND_DEPLOYMENT_LOAD_NOT_VERIFIED', d['daily_fixture_capacity_validation'])
        self.assertIn('ISOLATED_ANALYZER_ONLY', d['run2l_behavior_engine'])
        self.assertEqual(d['amd263_dual_run_orchestrator'],'ANALYST_PACKAGE_VALIDATION_AND_FOUR_ENGINE_EXECUTION_TOOL_REGISTERED; SOURCE_TO_FIXTURE_DISCOVERY_AND_MULTI_PROVIDER_ACQUISITION_ADDED; AUTOMATED_SOURCE_TO_FOUR_ENGINE_ORCHESTRATION_NOT_IMPLEMENTED')
        self.assertIn('ACQUIRED_RUN1_RUN2L_TACTICAL_AND_RUN2L_BEHAVIOR_DIAGNOSTICS_AUTO_EXECUTED', d['four_engine_feature_builder'])
        self.assertEqual(d['production_prediction_route'],'AMD257_RESULTS_ONLY; FOUR_ENGINE_REAL_FIXTURE_ACCEPTANCE_NOT_PASSED')
        self.assertEqual(d['version'], '58321-MCP-0.4.4')
        self.assertIn('FOUR_TYPED_ENGINES_EXECUTE_IN_PROCESS_PER_RUN', d['amd375_native_run_execution'])
        self.assertIn('ONE_RUN_PER_INVOCATION', d['amd337_independent_acquisition'])
        self.assertIn('AMD293_294_ACQUISITION_PLUS_AMD297_299_AUTOMATIC_TACTICAL_DIAGNOSTICS', d['professional_evidence_brain'])
        self.assertIn('NONEMPTY_ERRORS_ENVELOPES_REJECTED_EVEN_ON_HTTP_200', d['provider_response_integrity'])
        self.assertIn('OPENLIGADB_IF_EXPLICIT_SHORTCUT', d['history_recovery_order'])
        self.assertIn('AMD285_ORDERED_AS_FINAL_RESULTS_ONLY_STAGE', d['history_reconstruction_fallback'])
    def test_initialize_and_tool_discovery(self):
        r=self.post({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}})
        self.assertEqual(r.status_code,200); self.assertIn('tools',r.json()['result']['capabilities'])
        r=self.post({'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}})
        self.assertEqual(len(r.json()['result']['tools']),24)
        tool_names = [x['name'] for x in r.json()['result']['tools']]
        self.assertIn('contract58321_discover_and_acquire_match', tool_names)
        self.assertIn('contract58321_acquire_independent_run', tool_names)
        self.assertIn('contract58321_execute_native_run', tool_names)
        self.assertIn('contract58321_acquire_professional_evidence', [x['name'] for x in r.json()['result']['tools']])
        self.assertIn('contract58321_acquire_openligadb_league', [x['name'] for x in r.json()['result']['tools']])
        self.assertIn('contract58321_execute_analyst_packages', [x['name'] for x in r.json()['result']['tools']])
        self.assertIn('contract58321_execute_amd257_prediction', [x['name'] for x in r.json()['result']['tools']])
        self.assertIn('contract58321_execute_amd257_by_team_names', [x['name'] for x in r.json()['result']['tools']])
        self.assertIn('contract58321_build_free_match_features', [x['name'] for x in r.json()['result']['tools']])
        self.assertIn('contract58321_acquire_multi_provider_match_evidence', [x['name'] for x in r.json()['result']['tools']])
        self.assertIn('contract58321_acquire_open_matchday_features', [x['name'] for x in r.json()['result']['tools']])
        matchday_tool = next(x for x in r.json()['result']['tools']
                             if x['name'] == 'contract58321_acquire_open_matchday_features')
        self.assertIn('league_code', matchday_tool['inputSchema']['properties'])
        self.assertIn('anyOf', matchday_tool['inputSchema'])
        self.assertIn('contract58321_analyze_run2l_behavior', [x['name'] for x in r.json()['result']['tools']])
        self.assertIn('contract58321_build_dual_run_tactical_features', [x['name'] for x in r.json()['result']['tools']])
        direct = next(x for x in r.json()['result']['tools'] if x['name'] == 'contract58321_execute_match')
        self.assertIn('fusion_calibration', direct['inputSchema']['properties'])
        self.assertNotIn('fusion_calibration', direct['inputSchema']['required'])
    def test_open_matchday_tool_resolves_league_code_alias(self):
        with patch("contract58321_mcp_server.acquire_open_matchday_features",
                   return_value={"status": "EXECUTED_PARTIAL_LOW_SAMPLE"}) as acquire:
            r = self.post({"jsonrpc":"2.0","id":13,"method":"tools/call","params":{
                "name":"contract58321_acquire_open_matchday_features",
                "arguments":{"league_code":"ita_serie_c_group_a","season_code":"2627",
                             "home_team":"Team A","away_team":"Team B",
                             "kickoff_utc":"2026-12-30T20:00:00Z"}
            }})
        self.assertFalse(r.json()["result"]["isError"])
        result = r.json()["result"]["structuredContent"]
        self.assertEqual(result["competition_resolution"]["competition_folder"],
                         "ITA_3_serie-c-group-a")
        acquire.assert_called_once_with(
            competition_folder="ITA_3_serie-c-group-a", season_code="2627",
            home_team="Team A", away_team="Team B",
            kickoff_utc="2026-12-30T20:00:00Z", timeout_seconds=20.0)

    def test_professional_evidence_tool_keeps_missing_sources_unknown(self):
        with patch.dict(os.environ, {"API_FOOTBALL_KEY": ""}):
            r = self.post({"jsonrpc":"2.0","id":31,"method":"tools/call","params":{
                "name":"contract58321_acquire_professional_evidence",
                "arguments":{"fixture_id":"fixture-1","kickoff_utc":"2026-12-30T20:00:00Z",
                             "home_team_id":10,"away_team_id":20}
            }})
        self.assertFalse(r.json()["result"]["isError"])
        result = r.json()["result"]["structuredContent"]
        self.assertEqual(result["status"], "NO_VERIFIED_HISTORY")
        self.assertFalse(result["release_eligible"])
        self.assertEqual(result["features"]["windows"]["run1_home_all_venue"]["status"],
                         "UNKNOWN_NO_VERIFIED_MATCHES")


    def test_acquired_results_only_windows_do_not_fabricate_tactical_or_behavioral_features(self):
        def rows(prefix, team, opponent, venue):
            return [{
                "match_id": f"{prefix}-{i}",
                "match_utc": f"2026-12-{20-i:02d}T12:00:00Z",
                "team_id": str(team), "opponent_id": str(opponent),
                "venue": venue, "source_id": f"src-{prefix}-{i}",
                "evidence_record_id": f"ev-{prefix}-{i}",
                "events": None, "events_complete": False,
            } for i in range(5)]
        history = {"windows": {
            "run1_home_all_venue": {"matches": rows("r1h", 1, 2, "away")},
            "run1_away_all_venue": {"matches": rows("r1a", 2, 1, "home")},
            "run2l_home_home": {"matches": rows("r2h", 1, 2, "home")},
            "run2l_away_away": {"matches": rows("r2a", 2, 1, "away")},
        }}
        result = _build_acquired_tactical_diagnostics(history)
        self.assertEqual(result["status"], "PARTIAL_EVENT_OR_SCORE_STATE_COVERAGE")
        self.assertEqual(result["window_counts"]["run2l_home_home"], 5)
        self.assertEqual(result["forecast_effect_status"],
                         "DESCRIPTIVE_ONLY_NOT_NUMERICALLY_CONSUMED")
        self.assertFalse(result["release_eligible"])
        self.assertEqual(result["run2l_behavior"]["status"], "PARTIAL_EVENT_COVERAGE")

    def test_acquired_tactical_diagnostics_rejects_missing_windows_without_padding(self):
        result = _build_acquired_tactical_diagnostics({"windows": {
            "run1_home_all_venue": {"matches": []},
            "run1_away_all_venue": {"matches": []},
            "run2l_home_home": {"matches": []},
            "run2l_away_away": {"matches": []},
        }})
        self.assertEqual(result["status"], "PARTIAL_INSUFFICIENT_FIVE_MATCH_WINDOWS")
        self.assertEqual(result["window_counts"]["run1_home_all_venue"], 0)
        self.assertEqual(result["forecast_effect_status"], "NOT_CONSUMED")


    def test_provider_exception_becomes_explicit_partial_result_and_detects_quota(self):
        with patch("contract58321_mcp_server.acquire_professional_evidence",
                   side_effect=RuntimeError("HTTP 429: API request quota exceeded")):
            result = _safe_professional_acquisition(
                fixture={"kickoff_utc": "2026-12-29T18:00:00+00:00"},
                season=2026, timeout_seconds=5)
        self.assertEqual(result["status"], "PROFESSIONAL_ACQUISITION_FAILED")
        self.assertTrue(result["api_football_rate_limit_detected"])
        self.assertFalse(result["release_eligible"])

    def test_optional_multi_provider_exception_does_not_abort_history(self):
        with patch("contract58321_mcp_server.acquire_multi_provider_match_evidence",
                   side_effect=RuntimeError("provider unavailable")):
            result = _safe_multi_provider_acquisition(home_team_id=1, away_team_id=2)
        self.assertEqual(result["status"], "MULTI_PROVIDER_ENRICHMENT_FAILED")
        self.assertFalse(result["release_eligible"])

    def test_unified_recovery_selects_legacy_without_blending_when_professional_windows_incomplete(self):
        keys = ("run1_home_all_venue", "run1_away_all_venue",
                "run2l_home_home", "run2l_away_away")
        legacy = {"windows": {
            key: {"count": 5, "acquisition_id": f"legacy-{i}", "matches": [{
                "match_id": f"{key}-{n}", "match_utc": f"2026-12-{20-n:02d}T12:00:00+00:00",
                "team_id": str(i+1), "venue": "home" if key in
                ("run1_home_all_venue", "run2l_home_home") else "away",
                "source_id": f"source-{key}", "goals_for": 1, "goals_against": 0,
            } for n in range(5)]}
            for i, key in enumerate(keys)},
            "run1_run2l_independence": "FOUR_SEPARATE_PROVIDER_ACQUISITIONS_VERIFIED"}
        with patch("contract58321_mcp_server.acquire_independent_recent_windows",
                   return_value=legacy) as acquire:
            result = _attach_acquired_evidence_diagnostics(
                {"windows": {}, "api_football_rate_limit_detected": False},
                home_team_id=10, away_team_id=20,
                kickoff_utc="2026-12-29T18:00:00+00:00")
        acquire.assert_called_once()
        self.assertEqual(result["history_window_selection"]["selected_for_tactical_diagnostics"],
                         "AMD283_LEGACY_INDEPENDENT_RECOVERY")
        self.assertFalse(result["history_window_selection"]["windows_blended"])
        self.assertEqual(result["automated_tactical_diagnostics"]["status"],
                         "PARTIAL_EVENT_OR_SCORE_STATE_COVERAGE")

    def test_unified_recovery_never_retries_legacy_after_quota_exhaustion(self):
        with patch("contract58321_mcp_server.acquire_independent_recent_windows") as acquire:
            result = _attach_acquired_evidence_diagnostics(
                {"windows": {}, "api_football_rate_limit_detected": True},
                home_team_id=10, away_team_id=20,
                kickoff_utc="2026-12-29T18:00:00+00:00")
        acquire.assert_not_called()
        self.assertEqual(result["history_window_selection"]["selected_for_tactical_diagnostics"],
                         "NO_COMPLETE_FOUR_WINDOW_SOURCE")

    def test_legacy_history_fallback_requires_four_distinct_acquisition_ids(self):
        keys = ("run1_home_all_venue", "run1_away_all_venue",
                "run2l_home_home", "run2l_away_away")
        windows = {key: {"count": 5, "acquisition_id": f"acq-{i}", "matches": []}
                   for i, key in enumerate(keys)}
        package = {
            "windows": windows,
            "run1_run2l_independence": "FOUR_SEPARATE_PROVIDER_ACQUISITIONS_VERIFIED",
        }
        self.assertTrue(_history_windows_target_met(package))
        windows["run2l_away_away"]["acquisition_id"] = "acq-0"
        self.assertFalse(_history_windows_target_met(package))

    def test_legacy_score_only_fallback_keeps_tactical_features_partial(self):
        keys = ("run1_home_all_venue", "run1_away_all_venue",
                "run2l_home_home", "run2l_away_away")
        windows = {}
        for index, key in enumerate(keys):
            venue = "home" if key in ("run1_home_all_venue", "run2l_home_home") else "away"
            rows = [{
                "match_id": f"{key}-{n}",
                "match_utc": f"2026-12-{20-n:02d}T12:00:00+00:00",
                "team_id": str(index + 1), "opponent_id": str(index + 10),
                "venue": venue, "source_id": f"source-{key}",
                "goals_for": 1, "goals_against": 0,
            } for n in range(5)]
            windows[key] = {"count": 5, "matches": rows}
        package = {"windows": windows,
                   "run1_run2l_independence": "FOUR_SEPARATE_PROVIDER_ACQUISITIONS_VERIFIED"}
        result = _build_acquired_tactical_diagnostics(package)
        self.assertEqual(result["status"], "PARTIAL_EVENT_OR_SCORE_STATE_COVERAGE")
        self.assertEqual(result["forecast_effect_status"],
                         "DESCRIPTIVE_ONLY_NOT_NUMERICALLY_CONSUMED")
        self.assertFalse(result["release_eligible"])

    def test_history_target_requires_independent_run2l(self):
        history = {"windows": {
            "run1_home_all_venue": {"sample_count": 5},
            "run1_away_all_venue": {"sample_count": 5},
            "run2l_home_home": {"sample_count": 5},
            "run2l_away_away": {"sample_count": 5},
        }, "run_independence": {
            "status": "FOUR_SEPARATE_API_HISTORY_REQUESTS_VERIFIED",
            "run2l_not_derived_from_run1": False,
            "acquisition_ids": {
                "run1_home_all_venue": "r1-home", "run1_away_all_venue": "r1-away",
                "run2l_home_home": "r2-home", "run2l_away_away": "r2-away",
            },
        }}
        self.assertFalse(_history_windows_target_met(history))
        history["run_independence"]["run2l_not_derived_from_run1"] = True
        self.assertTrue(_history_windows_target_met(history))
        history["run_independence"]["acquisition_ids"]["run2l_away_away"] = "r1-home"
        self.assertFalse(_history_windows_target_met(history))

    def test_health_tool_call(self):
        r=self.post({'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'contract58321_health','arguments':{}}})
        self.assertFalse(r.json()['result']['isError'])
    def test_run2l_behavior_tool_executes_from_five_plus_five_event_rows(self):
        def rows(side, prefix):
            team_id, opponent_id = (1, 2) if side == "home" else (2, 1)
            return [{
                "match_id": f"{prefix}-{i}", "match_utc": f"2026-12-{20-i:02d}T12:00:00Z",
                "venue": side, "team_id": team_id, "source_id": f"src-{prefix}-{i}",
                "opponent_team_id": opponent_id, "evidence_record_id": f"ev-{prefix}-{i}",
                "events_complete": True,
                "events": [{"event_id": f"{prefix}-{i}-shot", "minute": 30,
                            "team_id": team_id, "type": "shot",
                            "score_home": 0, "score_away": 0, "xg": 0.1}],
            } for i in range(5)]
        r = self.post({"jsonrpc":"2.0","id":9,"method":"tools/call","params":{
            "name":"contract58321_analyze_run2l_behavior",
            "arguments":{"home_team_home":rows("home","H"),"away_team_away":rows("away","A")}
        }})
        self.assertFalse(r.json()["result"]["isError"])
        result = r.json()["result"]["structuredContent"]
        self.assertEqual(result["status"], "VERIFIED_DERIVED")
        self.assertEqual(result["match_count"], {"home_team_home":5,"away_team_away":5})
    def test_dual_run_tactical_tool_executes_both_independent_samples(self):
        def rows(side, prefix, team_id, opponent_id, venue):
            return [{
                "match_id":f"{prefix}-{i}", "match_utc":f"2026-12-{20-i:02d}T12:00:00Z",
                "venue":venue, "source_id":f"src-{prefix}-{i}",
                "evidence_record_id":f"rec-{prefix}-{i}",
                "team_id":team_id, "opponent_team_id":opponent_id,
                "events_complete":True, "events":[{
                    "event_id":f"{prefix}-{i}-shot", "minute":30,
                    "team_id":team_id, "type":"shot", "mechanism":"set_piece",
                    "score_home":0, "score_away":0,
                }],
            } for i in range(5)]
        args = {
            "run1_samples":{
                "home_recent":rows("home","H",1,2,"away"),
                "away_recent":rows("away","A",2,1,"home"),
            },
            "run2l_samples":{
                "home_team_home":rows("home","HH",1,2,"home"),
                "away_team_away":rows("away","AA",2,1,"away"),
            },
        }
        r = self.post({"jsonrpc":"2.0","id":11,"method":"tools/call","params":{
            "name":"contract58321_build_dual_run_tactical_features","arguments":args
        }})
        self.assertFalse(r.json()["result"]["isError"])
        result = r.json()["result"]["structuredContent"]
        self.assertEqual(result["status"],"BOTH_RUNS_TACTICAL_ANALYSIS_EXECUTED")
        self.assertEqual(result["run1"]["status"],"VERIFIED_DERIVED")
        self.assertEqual(result["run2l"]["status"],"VERIFIED_DERIVED")
        self.assertIn("DESCRIPTIVE_ONLY",result["forecast_effect_status"])

    def test_bad_execute_payload_is_blocked_before_engine_run(self):
        r=self.post({'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'contract58321_execute_match','arguments':{}}})
        self.assertIn('error',r.json())

    def test_amd328_blocks_analyst_package_forecast_bypass(self):
        r=self.post({'jsonrpc':'2.0','id':41,'method':'tools/call','params':{'name':'contract58321_execute_analyst_packages','arguments':{}}})
        self.assertIn('error',r.json())

    def test_amd328_blocks_amd257_name_forecast_bypass(self):
        r=self.post({'jsonrpc':'2.0','id':42,'method':'tools/call','params':{'name':'contract58321_execute_amd257_by_team_names','arguments':{}}})
        self.assertIn('error',r.json())

    def test_amd328_blocks_amd257_id_forecast_bypass(self):
        r=self.post({'jsonrpc':'2.0','id':43,'method':'tools/call','params':{'name':'contract58321_execute_amd257_prediction','arguments':{}}})
        self.assertIn('error',r.json())
    def test_unknown_method(self):
        r=self.post({'jsonrpc':'2.0','id':5,'method':'not-a-method','params':{}})
        self.assertEqual(r.json()['error']['code'],-32601)


    def test_discover_and_acquire_runs_four_independent_history_requests(self):
        fixture = {
            "fixture_id": 1234, "kickoff_utc": "2027-01-05T20:00:00Z",
            "home": {"id": 10, "name": "Home FC"},
            "away": {"id": 20, "name": "Away FC"},
            "competition": {"season": 2026},
        }
        history = {
            "status": "EXECUTED", "run1_run2l_independence": "FOUR_SEPARATE_PROVIDER_HISTORY_REQUESTS_OR_TWO_RUN_SNAPSHOTS",
            "windows": {
                "run1_home_all_venue": {"sample_count": 5},
                "run1_away_all_venue": {"sample_count": 5},
                "run2l_home_home": {"sample_count": 5},
                "run2l_away_away": {"sample_count": 5},
            },
            "features": {"consumer_contract": {"four_engine_numeric_consumption": "NOT_EXECUTED"}},
            "run_independence": {
                "status": "FOUR_SEPARATE_API_HISTORY_REQUESTS_VERIFIED",
                "run2l_not_derived_from_run1": True,
                "acquisition_ids": {
                    "run1_home_all_venue": "r1-home", "run1_away_all_venue": "r1-away",
                    "run2l_home_home": "r2-home", "run2l_away_away": "r2-away",
                },
            },
            "api_football_rate_limit_detected": True,
            "fallback": {"status": "EXECUTED", "windows": {
                "run1_home_all_venue": {"sample_count": 5},
                "run1_away_all_venue": {"sample_count": 5},
                "run2l_home_home": {"sample_count": 5},
                "run2l_away_away": {"sample_count": 5},
            }},
        }
        with patch("contract58321_mcp_server.discover_fixture_by_names",
                   return_value={"status":"FIXTURE_DISCOVERED","fixture":fixture}), \
             patch("contract58321_mcp_server.acquire_professional_evidence",
                   return_value=history) as acquire_history, \
             patch("contract58321_mcp_server.acquire_multi_provider_match_evidence",
                   return_value={"status":"EXECUTED_PARTIAL"}) as acquire_match:
            response = self.post({"jsonrpc":"2.0","id":22,"method":"tools/call","params":{
                "name":"contract58321_discover_and_acquire_match",
                "arguments":{"home_team_name":"Home FC","away_team_name":"Away FC",
                             "timezone_name":"Europe/Amsterdam","timeout_seconds":12}
            }})
        self.assertFalse(response.json()["result"]["isError"])
        result = response.json()["result"]["structuredContent"]
        self.assertEqual(result["independent_recent_history"]["run1_run2l_independence"],
                         "FOUR_SEPARATE_PROVIDER_HISTORY_REQUESTS_OR_TWO_RUN_SNAPSHOTS")
        self.assertEqual(result["four_engine_execution"],
                         "NOT_EXECUTED_AUTOMATED_FEATURE_TO_ENGINE_INPUT_BUILDER_NOT_YET_QUALIFIED")
        self.assertEqual(result["openligadb_results_fallback"]["status"], "EXECUTED")
        acquire_history.assert_called_once_with(
            fixture={
                "fixture_id": "1234", "kickoff_utc": "2027-01-05T20:00:00Z",
                "home_team_id": 10, "away_team_id": 20,
                "home_team_name": "Home FC", "away_team_name": "Away FC",
                "league_shortcut": None, "season": 2026,
            },
            season=2026, timeout_seconds=12.0)
        acquire_match.assert_called_once_with(
            api_football_fixture_id=1234, home_team_id=10, away_team_id=20,
            season=2026, timeout_seconds=12.0, api_football_enabled=False)


    def test_historical_xg_collector_is_registered_and_returns_independent_runs(self):
        expected = {
            "status": "EXECUTED_PARTIAL",
            "amendment": "AMD305",
            "independence_audit": {"separate_catalogue_fetches": True},
            "consumer_status": {"four_engine_numeric_consumption": "NOT_EXECUTED_AMD306_REQUIRED"},
        }
        with patch("contract58321_mcp_server.collect_historical_xg_windows",
                   return_value=expected) as collector:
            r = self.post({"jsonrpc":"2.0","id":91,"method":"tools/call","params":{
                "name":"contract58321_collect_historical_xg",
                "arguments":{"home_team_name":"Home FC","away_team_name":"Away FC",
                             "kickoff_utc":"2026-12-30T20:00:00Z",
                             "competition_name":"Test League","season_name":"2025"}
            }})
        self.assertEqual(r.status_code, 200)
        result = r.json()["result"]["structuredContent"]
        self.assertEqual(result["amendment"], "AMD305")
        self.assertEqual(result["independence_audit"]["separate_catalogue_fetches"], True)
        collector.assert_called_once()

    def test_independent_run_acquisition_dispatches_to_single_run_adapter(self):
        fixture = {"kickoff_utc": "2027-01-02T18:00:00Z", "home_team_id": 10, "away_team_id": 20}
        expected = {"run_label": "RUN1", "status": "ACQUIRED_TARGET_MET"}
        with patch("contract58321_mcp_server.acquire_professional_evidence_run", return_value=expected) as acquire:
            r = self.post({"jsonrpc":"2.0","id":51,"method":"tools/call","params":{
                "name":"contract58321_acquire_independent_run",
                "arguments":{"run_label":"RUN1","fixture":fixture,"season":2026,"timeout_seconds":12}
            }})
        self.assertFalse(r.json()["result"]["isError"])
        self.assertEqual(r.json()["result"]["structuredContent"], expected)
        acquire.assert_called_once_with(fixture=fixture, run_label="RUN1", season=2026, timeout_seconds=12.0)

    def test_native_run_dispatches_to_local_four_engine_executor(self):
        expected = {"status":"FOUR_NATIVE_ENGINES_EXECUTED","run_label":"RUN1"}
        with (
            patch("contract58321_mcp_server._run_config", side_effect=["native", "pathway"]),
            patch("contract58321_mcp_server._pathway_signal", return_value="signal"),
            patch("contract58321_mcp_server._event_model", return_value="event"),
            patch("contract58321_mcp_server._match_config", return_value="stateful"),
            patch("contract58321_mcp_server.execute_four_engines_for_run", return_value=expected) as runner,
        ):
            r = self.post({"jsonrpc":"2.0","id":52,"method":"tools/call","params":{
                "name":"contract58321_execute_native_run",
                "arguments":{"run_label":"RUN1","evidence_manifest":{"mode":"REAL_MATCH"},
                             "native_config":{},"pathway_config":{},"pathway_signals":[{}],
                             "event_model":{},"stateful_config":{},"numeric_parameter_lineage":[{},{}]}
            }})
        self.assertFalse(r.json()["result"]["isError"])
        self.assertEqual(r.json()["result"]["structuredContent"], expected)
        self.assertEqual(runner.call_args.kwargs["run_label"], "RUN1")
        self.assertEqual(runner.call_args.kwargs["native_config"], "native")
        self.assertEqual(runner.call_args.kwargs["pathway_config"], "pathway")
        self.assertEqual(runner.call_args.kwargs["event_model"], "event")
        self.assertEqual(runner.call_args.kwargs["stateful_config"], "stateful")

if __name__=='__main__': unittest.main()
