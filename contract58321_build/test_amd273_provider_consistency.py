from contract58321_chronological_calibration import _provider_consistent_rows


def _row(provider,season,mid,complete=False,timezone_verified=False,score=(2,1)):
    return {
        "match_id":mid,"season":season,"source_provider":provider,
        "timezone_verified":timezone_verified,"goal_timeline_status":"COMPLETE" if complete else "UNKNOWN",
        "finished":True,"full_time_score":{"home":score[0],"away":score[1]},
        "home_team":{"id":1,"name":"A"},"away_team":{"id":2,"name":"B"},
        "kickoff":f"{season}-08-01T00:00:00Z","goals":[],
    }


def test_complete_goal_timeline_wins_over_date_only_or_score_only_duplicates():
    rows=[
        _row("FootballChartsOpenDataset",2024,"m1",timezone_verified=True),
        _row("OpenFootballTXT",2024,"m1",complete=True),
        _row("OpenFootball",2024,"m2"),
    ]
    got=_provider_consistent_rows(rows)
    assert len(got)==2
    assert next(m for m in got if m["match_id"]=="m1")["source_provider"]=="OpenFootballTXT"


def test_native_openligadb_ids_are_used_only_when_three_seasons_are_present():
    nonnative=[_row("FootballChartsOpenDataset",2023,"a"),
               _row("FootballChartsOpenDataset",2024,"b"),
               _row("FootballChartsOpenDataset",2025,"c")]
    short_odb=[_row("OpenLigaDB",2026,"d")]
    got=_provider_consistent_rows(nonnative+short_odb)
    assert all(m["source_provider"]=="FootballChartsOpenDataset" for m in got)
    long_odb=[_row("OpenLigaDB",2021,"e"),_row("OpenLigaDB",2022,"f"),
              _row("OpenLigaDB",2023,"g"),_row("OpenLigaDB",2024,"h")]
    got=_provider_consistent_rows(nonnative+long_odb)
    assert all(m["source_provider"]=="OpenLigaDB" for m in got)
