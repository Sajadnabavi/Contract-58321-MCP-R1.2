import json
from pathlib import Path

from european_league_sources import normalize_openfootball, acquire_all


def test_catalog_contains_all_55_uefa_associations():
    root=Path(__file__).parent/"data"/"uefa_top_flights.json"
    data=json.loads(root.read_text(encoding="utf-8"))
    assert data["association_count"] == 55
    assert len(data["associations"]) == 55
    assert len({x["association_code"] for x in data["associations"]}) == 55
    liechtenstein=next(x for x in data["associations"] if x["association_code"]=="LI")
    assert liechtenstein["competition"] is None


def test_openfootball_normalization_is_deterministic_and_never_t10():
    payload={"name":"Belgium First Division A","matches":[
        {"date":"2025-08-01","team1":"Club A","team2":"Club B","score":{"ft":[2,1]}},
        {"date":"2025-08-02","team1":"Club C","team2":"Club D","score":{}},
    ]}
    one=normalize_openfootball(payload,"be","be",2025,"https://source.example/be.1.json")
    two=normalize_openfootball(payload,"be","be",2025,"https://source.example/be.1.json")
    assert one["matches"] == two["matches"]
    assert one["matches"][0]["finished"] is True
    assert one["matches"][0]["full_time_score"] == {"home":2,"away":1}
    assert one["matches"][1]["finished"] is False
    assert all(m["t10_eligible"] is False for m in one["matches"])
    assert all(m["timezone_verified"] is False for m in one["matches"])
    assert all(m["kickoff_precision"] == "DATE_ONLY" for m in one["matches"])


def test_openfootball_normalizer_rejects_bad_rows_without_fabrication():
    payload={"matches":[
        {"date":"not-a-date","team1":"A","team2":"B","score":{"ft":[1,0]}},
        {"date":"2025-08-01","team1":"A","team2":"A","score":{"ft":[1,0]}},
        {"date":"2025-08-02","team1":"C","team2":"D","score":{"ft":["x",0]}},
    ]}
    got=normalize_openfootball(payload,"xx","xx",2025,"https://source.example")
    assert len(got["matches"]) == 1
    assert got["matches"][0]["finished"] is False
    assert got["matches"][0]["full_time_score"] is None



def test_training_discovers_every_local_league_and_blocks_openfootball_live_identity(tmp_path, monkeypatch):
    import contract58321_chronological_calibration as trainer

    root=tmp_path/"data"
    odb=root/"openligadb"
    eu=root/"european_leagues"
    fc=root/"football_charts"
    odb.mkdir(parents=True)
    eu.mkdir(parents=True)
    fc.mkdir(parents=True)
    def snapshot(provider, mid):
        return {"provider":provider,"matches":[{
            "match_id":mid,"kickoff":"2025-08-01T00:00:00Z","season":2025,
            "finished":True,"full_time_score":{"home":1,"away":0},
            "home_team":{"id":1,"name":"A"},"away_team":{"id":2,"name":"B"},
            "goals":[],"source_provider":provider,
        }]}
    (odb/"PL-2025.json").write_text(json.dumps(snapshot("OpenLigaDB","pl1")),encoding="utf-8")
    (eu/"de-2025.json").write_text(json.dumps(snapshot("OpenFootball","de1")),encoding="utf-8")
    (fc/"at-2025.json").write_text(json.dumps(snapshot("FootballChartsOpenDataset","at1")),encoding="utf-8")
    monkeypatch.setattr(trainer,"build_examples",lambda matches,run_id: [])
    monkeypatch.setattr(trainer,"_train",lambda examples,league,run_id: {"status":"BLOCKED_TEST"})
    got=trainer.train_all(odb)
    assert set(got["models"])=={"PL","at","de"}
    assert got["models"]["PL"]["RUN1"]["live_identity_verified"] is True
    assert got["models"]["de"]["RUN1"]["live_identity_verified"] is False
    assert got["models"]["at"]["RUN1"]["live_identity_verified"] is False



def test_openfootball_legacy_score_array_is_full_time_result():
    payload={"matches":[{"date":"2024-08-01","team1":"A","team2":"B","score":[3,2]}]}
    got=normalize_openfootball(payload,"xx","xx",2024,"https://source.example")
    assert got["matches"][0]["finished"] is True
    assert got["matches"][0]["full_time_score"] == {"home":3,"away":2}



def test_openligadb_alias_discovery_does_not_match_womens_or_foreign_leagues(monkeypatch):
    import european_league_sources as sources
    monkeypatch.setattr(sources,"_get_json",lambda url:[
        {"sport":{"sportName":"Fußball"},"leagueName":"Damallsvenskan","leagueShortcut":"DALL","leagueSeason":2026},
        {"sport":{"sportName":"Fußball"},"leagueName":"Allsvenskan","leagueShortcut":"SE1","leagueSeason":2026},
        {"sport":{"sportName":"Fußball"},"leagueName":"Suisse Super League 22/23","leagueShortcut":"ssl2223","leagueSeason":2022},
    ])
    catalog={"associations":[
        {"association_code":"SE","openligadb_aliases":["Allsvenskan"]},
        {"association_code":"GR","openligadb_aliases":["Super League Greece"]},
    ]}
    got=sources.discover_openligadb(catalog)["association_candidates"]
    assert [x["league_shortcut"] for x in got["SE"]]==["SE1"]
    assert got["GR"]==[]
