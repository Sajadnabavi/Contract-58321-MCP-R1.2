import json
from unittest.mock import patch
from contract58321_openligadb import fetch_league_matches, team_form

class FakeResponse:
    status=200
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def read(self):
        return json.dumps([{
            "matchID":1,"matchDateTimeUTC":"2026-11-01T15:00:00Z",
            "leagueName":"Bundesliga","leagueShortcut":"bl1","leagueSeason":2026,
            "team1":{"teamId":10,"teamName":"Home FC"},
            "team2":{"teamId":20,"teamName":"Away FC"},
            "matchIsFinished":True,"matchResults":[
                {"resultTypeID":2,"resultOrderID":2,"pointsTeam1":2,"pointsTeam2":1}],
            "goals":[],"lastUpdateDateTime":"2026-11-01T17:00:00Z"
        }]).encode()

def test_fetch_maps_provider_results_without_claiming_t10():
    with patch("urllib.request.urlopen",return_value=FakeResponse()):
        got=fetch_league_matches("bl1",2026)
    assert got["auth"]=="NONE"
    assert got["match_count"]==1
    assert len(got["payload_sha256"]) == 64
    assert got["payload_hash_kind"] == "RAW_HTTP_RESPONSE_SHA256"
    assert got["matches"][0]["full_time_score"]=={"home":2,"away":1}
    assert any("T-10" in x for x in got["limitations"])

def test_team_form_venue_split_and_cutoff():
    snapshot={"source_url":"https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc":"2026-12-01T00:00:00+00:00","matches":[{
            "match_id":1,"kickoff":"2026-11-01T15:00:00Z","finished":True,
            "full_time_score":{"home":2,"away":1},
            "goals":[{"goalID":1,"scoreTeam1":1,"scoreTeam2":0,"matchMinute":25,"goalGetterID":100,"goalGetterName":"Player H","scoringTeamId":10,"isPenalty":False,"isOwnGoal":False},
                     {"goalID":2,"scoreTeam1":2,"scoreTeam2":1,"matchMinute":70,"goalGetterID":200,"goalGetterName":"Player A","scoringTeamId":20,"isPenalty":False,"isOwnGoal":False}],
            "home_team":{"id":10,"name":"Home FC"},"away_team":{"id":20,"name":"Away FC"}}]}
    home=team_form(snapshot,10,"2026-12-01T00:00:00Z")
    away=team_form(snapshot,20,"2026-12-01T00:00:00Z")
    assert home["home_recent"][0]["goals_for"]==2
    assert away["away_recent"][0]["goals_for"]==1
    assert len(home["all_recent"][0]["goal_events"]) == 2
    assert home["all_recent"][0]["home_team_id"] == 10
    assert home["status"]=="PARTIAL_RESULTS_ONLY"


def test_resolve_team_names_requires_unique_exact_match():
    from contract58321_openligadb import resolve_team_names, OpenLigaDBError
    snapshot = {"source_url":"https://api.openligadb.de/getmatchdata/bl1/2026",
        "retrieved_at_utc":"2026-12-21T10:00:00+00:00",
        "matches":[
            {"home_team":{"id":1,"name":"FC Example"},"away_team":{"id":2,"name":"United FC"}},
            {"home_team":{"id":3,"name":"Other"},"away_team":{"id":1,"name":"FC Example"}}
        ]}
    got=resolve_team_names(snapshot," fc example ","UNITED FC")
    assert got["home_team"]["id"] == 1
    assert got["away_team"]["id"] == 2
    try:
        resolve_team_names(snapshot,"FC","United FC")
    except OpenLigaDBError as exc:
        assert "TEAM_NAME_NOT_UNIQUE_OR_NOT_FOUND" in str(exc)
    else:
        raise AssertionError("partial/ambiguous team names must not be guessed")


def test_goal_sequence_normalization_reconciles_score_and_keeps_goal_only_scope():
    from contract58321_openligadb import normalize_goal_events
    got=normalize_goal_events({
        "home_team_id":10,"away_team_id":20,"full_time_score":{"home":2,"away":1},
        "goal_events":[
            {"scoreTeam1":1,"scoreTeam2":0,"matchMinute":25,"scoringTeamId":10,
             "goalGetterID":100,"goalGetterName":"Player H","isPenalty":False,"isOwnGoal":False},
            {"scoreTeam1":1,"scoreTeam2":1,"matchMinute":50,"scoringTeamId":20,
             "goalGetterID":200,"goalGetterName":"Player A","isPenalty":False,"isOwnGoal":False},
            {"scoreTeam1":2,"scoreTeam2":1,"matchMinute":88,"scoringTeamId":10,
             "goalGetterID":101,"goalGetterName":"Player H2","isPenalty":True,"isOwnGoal":False},
        ]})
    assert got["status"] == "GOAL_SEQUENCE_COMPLETE"
    assert got["complete"] is True
    assert got["events"][-1]["score_home"] == 2
    assert got["events"][-1]["detail"] == "penalty"
    assert "Goals-only feed" in got["limitation"]


def test_goal_sequence_mismatch_is_not_marked_complete():
    from contract58321_openligadb import normalize_goal_events
    got=normalize_goal_events({
        "home_team_id":10,"away_team_id":20,"full_time_score":{"home":2,"away":0},
        "goal_events":[{"scoreTeam1":1,"scoreTeam2":0,"matchMinute":25,"scoringTeamId":10}]})
    assert got["status"] == "GOAL_SEQUENCE_UNRECONCILED"
    assert got["complete"] is False
