from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import contract58321_open_matchday as adapter


INDEX = """# League index
Folder | League | Country | Sources
--- | --- | --- | ---
`GER_1_bundesliga` | Bundesliga | Germany | OpenLigaDB + ESPN
"""


def _csv_payload():
    lines = [
        "date,time,home,away,ft_home,ft_away,ft_result,home_shots,away_shots,home_target,away_target,home_fouls,away_fouls,home_corners,away_corners,home_yellow,away_yellow,home_red,away_red,goal_minutes,source"
    ]
    for i in range(5):
        day = 10 + i
        lines.append(
            f"2026-12-{day:02d},20:00,Home FC,Opponent H{i},2,1,H,12,8,5,3,9,10,6,3,1,2,0,0,\"12,65\",espn"
        )
        lines.append(
            f"2026-12-{day:02d},18:00,Opponent A{i},Away FC,0,0,D,7,9,2,4,11,8,2,7,2,1,0,0,,fixturedl"
        )
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


class _Response:
    def __init__(self, content, status=200):
        self.content = content
        self.text = content.decode("utf-8")
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Client:
    responses = []

    def __init__(self, *args, **kwargs):
        self.response = self.responses.pop(0)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url):
        return self.response


def test_independent_run1_and_run2l_reacquire_index_and_csv(monkeypatch):
    payload = _csv_payload()
    _Client.responses = [
        _Response(INDEX.encode("utf-8")), _Response(payload),
        _Response(INDEX.encode("utf-8")), _Response(payload),
    ]
    monkeypatch.setattr(adapter.httpx, "Client", _Client)
    result = adapter.collect_open_matchday_independent_runs(
        competition_name="Bundesliga", season_start_year=2026,
        home_team="Home FC", away_team="Away FC",
        kickoff_utc="2027-01-05T20:00:00Z",
    )
    assert result["status"] == "EXECUTED"
    audit = result["independence_audit"]
    assert audit["separate_catalogue_requests"] is True
    assert audit["separate_results_csv_requests"] is True
    assert audit["separate_acquisition_ids"] is True
    assert audit["run1_run2l_same_payload_hash"] is True
    assert audit["shared_match_id_overlap_count"] == 10
    assert result["run1"]["home"]["record"]["played"] == 5
    assert result["run1"]["away"]["record"]["played"] == 5
    assert result["run1_acquisition"]["source_ledger"][-1]["underlying_provider_row_counts"] == {
        "espn": 5, "fixturedl": 5}
    assert all(x["source"] == "espn" for x in result["run1"]["home"]["matches"])
    assert all(x["source"] == "fixturedl" for x in result["run1"]["away"]["matches"])
    assert result["run2l"]["home_sample_count"] == 5
    assert result["run2l"]["away_sample_count"] == 5
    assert result["run1_acquisition"]["acquisition_id"] != result["run2l_acquisition"]["acquisition_id"]
    assert all(x["available_at_utc"] is None for x in result["run2l"]["home_last_5_home"])
    assert all(x["acquisition_id"] == result["run1_acquisition"]["acquisition_id"]
               for x in result["run1"]["home"]["matches"])
    assert all(x["acquisition_id"] == result["run2l_acquisition"]["acquisition_id"]
               for x in result["run2l"]["away_last_5_away"])
    assert all(x["source_id"].startswith("open-matchday:") for x in result["source_ledger"])
    assert result["consumer_status"]["four_engine_numeric_consumption"] == "NOT_EXECUTED_UNVALIDATED"


def test_open_matchday_never_uses_undocumented_xg_as_validated_feature():
    stats = adapter._stats([{"home_xg": "1.25", "home_shots": "10"}], "home")
    assert stats["shots"]["mean"] == 10
    assert stats["xg"]["mean"] == 1.25
    assert stats["xg"]["status"] == "RAW_DIAGNOSTIC_ONLY_SCHEMA_OR_FIELD_PROVENANCE_UNVERIFIED_NOT_CONSUMED"



def test_cup_and_uefa_competitions_are_excluded_without_90_minute_proof():
    assert adapter._competition_has_extra_time_risk("UEFA_1_champions-league")
    assert adapter._competition_has_extra_time_risk("ENG_1_fa-cup")
    assert adapter._competition_has_extra_time_risk("GER_1_dfb-pokal")
    assert not adapter._competition_has_extra_time_risk("GER_1_bundesliga")



def test_competition_aliases_resolve_without_guessing_an_unlisted_league():
    assert adapter._resolve_competition_folder(INDEX, "1. Bundesliga") == "GER_1_bundesliga"
    assert adapter._resolve_competition_folder(INDEX, "German Bundesliga") == "GER_1_bundesliga"
    assert adapter._resolve_competition_folder(
        INDEX, "1. Fußball-Bundesliga 2026/2027") == "GER_1_bundesliga"



def test_run1_source_failure_does_not_prevent_independent_run2l_attempt(monkeypatch):
    payload = _csv_payload()
    _Client.responses = [
        _Response(b"unavailable", status=503),
        _Response(INDEX.encode("utf-8")),
        _Response(payload),
    ]
    monkeypatch.setattr(adapter.httpx, "Client", _Client)
    result = adapter.collect_open_matchday_independent_runs(
        competition_name="Bundesliga", season_start_year=2026,
        home_team="Home FC", away_team="Away FC",
        kickoff_utc="2027-01-05T20:00:00Z",
    )
    assert result["status"] == "EXECUTED_PARTIAL"
    assert result["run1_acquisition"]["status"] == "SOURCE_OR_COMPETITION_RESOLUTION_FAILURE"
    assert result["run1_acquisition"]["index_request_attempted"] is True
    assert result["run2l_acquisition"]["status"] == "EXECUTED"
    assert result["run2l_acquisition"]["results_csv_request_attempted"] is True
    assert result["independence_audit"]["separate_catalogue_requests"] is True
    assert result["independence_audit"]["separate_acquisition_ids"] is True
    assert result["independence_audit"]["separate_results_csv_requests"] is False



def test_competition_index_parser_accepts_pipe_wrapped_markdown_rows():
    piped = """# League index
| Folder | League | Country |
| --- | --- | --- |
| `GER_1_bundesliga` | Bundesliga | Germany |
"""
    assert adapter._resolve_competition_folder(piped, "Bundesliga") == "GER_1_bundesliga"



def test_team_identity_normalization_handles_common_provider_name_variants():
    assert adapter._norm_team("Everton FC") == adapter._norm_team("Everton")
    assert adapter._norm_team("Manchester City FC") == adapter._norm_team("Manchester City")
    assert adapter._norm_team("1. FSV Mainz 05") == adapter._norm_team("Mainz 05")
    assert adapter._norm_team("FC Bayern München") == adapter._norm_team("Bayern München")
    assert adapter._norm_team("Wolverhampton Wanderers FC") == adapter._norm_team("Wolves")



def test_collector_matches_provider_team_suffix_variants_without_fuzzy_guessing(monkeypatch):
    epl_index = """# League index
Folder | League | Country | Sources
--- | --- | --- | ---
`ENG_1_premier-league` | Premier League | England | ESPN + fd.co.uk
"""
    payload = _csv_payload().replace(b"Home FC", b"Everton").replace(
        b"Away FC", b"Manchester City")
    _Client.responses = [
        _Response(epl_index.encode("utf-8")), _Response(payload),
        _Response(epl_index.encode("utf-8")), _Response(payload),
    ]
    monkeypatch.setattr(adapter.httpx, "Client", _Client)
    result = adapter.collect_open_matchday_independent_runs(
        competition_name="Premier League", season_start_year=2026,
        home_team="Everton FC", away_team="Manchester City FC",
        kickoff_utc="2027-01-05T20:00:00Z",
    )
    assert result["run1"]["home"]["record"]["played"] == 5
    assert result["run1"]["away"]["record"]["played"] == 5
    assert result["run2l"]["home_sample_count"] == 5
    assert result["run2l"]["away_sample_count"] == 5
