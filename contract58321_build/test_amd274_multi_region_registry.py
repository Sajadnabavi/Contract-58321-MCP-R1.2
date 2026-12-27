import json
from pathlib import Path


def test_amd274_registry_has_unique_requested_competitions_and_explicit_statuses():
    path=Path(__file__).parent/"data"/"multi_region_competition_registry.json"
    data=json.loads(path.read_text(encoding="utf-8"))
    rows=data["competitions"]
    ids=[x["competition_id"] for x in rows]
    assert len(ids)==len(set(ids))
    assert len(rows)==data["competition_count"]
    assert all(x["acquisition_status"]=="DISCOVERY_REQUIRED" for x in rows)
    assert all(x["historical_data_status"]=="NOT_VERIFIED" for x in rows)
    assert all(x["live_fixture_status"]=="NOT_VERIFIED" for x in rows)
    assert all(x["model_status"]=="NOT_TRAINED" for x in rows)


def test_amd274_has_all_requested_divisions_and_competitions():
    path=Path(__file__).parent/"data"/"multi_region_competition_registry.json"
    rows={x["competition_id"]:x for x in json.loads(path.read_text(encoding="utf-8"))["competitions"]}
    required={
      "ENG-L2","ENG-L3","ITA-B","ITA-C","POR-L2","POR-L3","ESP-L2","ESP-L3",
      "FRA-L2","FRA-L3","TUR-L2","BRA-A","BRA-B","BRA-C","USA-MLS","USA-USL","USA-USL1",
      "CRC-1","CHI-1","MEX-1","PAR-1","URU-1","ARG-1","ARG-2","ARG-RES",
      "UEFA-NATIONAL","FIFA-NATIONAL","KSA-1","UAE-1","QAT-1","IRN-1","JAM-1",
      "EGY-1","MAR-1","BOL-1","ALG-1","ECU-1","COL-1","CMR-1","PER-1","JOR-1",
      "RSA-1","NGA-1","BRA-U20","ENG-U21","USA-CAN","UEFA-UCL","UEFA-UEL",
      "UEFA-UECL","UEFA-ALL-CUPS","REQUESTED-ALL-CUPS","CONMEBOL-LIB",
      "CONMEBOL-SUD","CONCACAF-CC"
    }
    assert required <= set(rows)
    assert rows["ENG-L2"]["name"]=="EFL Championship"
    assert rows["ENG-L3"]["name"]=="EFL League One"
    assert rows["FIFA-NATIONAL"]["competition_type"]=="NATIONAL_TEAMS"
    assert rows["UEFA-ALL-CUPS"]["competition_type"]=="DOMESTIC_CUPS"


def test_amd274_global_discovery_is_competition_namespaced_and_rate_limited():
    from multi_region_competition_sources import discover, _normalize
    catalog={"competitions":[
      {"competition_id":"BRA-A","name":"Brazil A","region":"Brazil",
       "competition_type":"DOMESTIC_LEAGUE","provider_aliases":["Serie A"]},
      {"competition_id":"BRA-B","name":"Brazil B","region":"Brazil",
       "competition_type":"DOMESTIC_LEAGUE","provider_aliases":["Serie B"]},
    ]}
    payload={"leagues":[
      {"league":"bsa","name":"Serie A","country":"Brazil","type":"league","seasons":["2025"]},
      {"league":"bsb","name":"Serie B","country":"Brazil","type":"league","seasons":["2025"]},
      {"league":"ita","name":"Serie A","country":"Italy","type":"league","seasons":["2025"]},
    ]}
    got=discover(catalog,payload)
    assert got["competitions"]["BRA-A"]["status"]=="UNIQUE_CANDIDATE"
    assert got["competitions"]["BRA-B"]["status"]=="UNIQUE_CANDIDATE"
    assert got["daily_no_key_request_limit"]==25
    comp=catalog["competitions"][0]
    entry=got["competitions"]["BRA-A"]["candidates"][0]
    # Local date/time fields are deliberately insufficient: they do not prove
    # a UTC instant and must remain rejected rather than fabricated.
    local_only=_normalize({"matches":[{"homeTeam":"A","awayTeam":"B","score":"2:1",
      "date":"2025-02-01","time":"19:00"}]},comp,entry,"2025")
    assert local_only["match_count"]==0
    assert local_only["rejected_rows"]["missing_or_invalid_kickoff"]==1

    verified=_normalize({"matches":[{"homeTeam":"A","awayTeam":"B","score":"2:1",
      "kickoff_utc":"2025-02-01T19:00:00Z"}]},comp,entry,"2025")
    assert verified["matches"][0]["competition_id"]=="BRA-A"
    assert verified["matches"][0]["match_id"].startswith("amd274:bra-a:")
    other=_normalize({"matches":[{"homeTeam":"A","awayTeam":"B","score":"2:1",
      "kickoff_utc":"2025-02-01T19:00:00Z"}]},catalog["competitions"][1],entry,"2025")
    assert verified["matches"][0]["home_team"]["id"] != other["matches"][0]["home_team"]["id"]
