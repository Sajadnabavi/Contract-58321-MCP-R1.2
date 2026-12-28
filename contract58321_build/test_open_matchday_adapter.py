import hashlib
from unittest.mock import MagicMock, patch

import contract58321_open_matchday as open_matchday


def _csv(rows):
    header = "date,time,home,away,ft_home,ft_away,source\n"
    return (header + "".join(
        f"{r['date']},{r['time']},{r['home']},{r['away']},{r['ft_home']},{r['ft_away']},espn\n"
        for r in rows
    )).encode("utf-8")


def test_open_matchday_emits_source_bound_derived_match_ids_and_payload_hash():
    rows = []
    for i in range(5):
        day = 20 - i
        rows.append({"date": f"2026-12-{day:02d}", "time": "20:00",
                     "home": "Home FC", "away": f"Opponent H{i}",
                     "ft_home": "2", "ft_away": "1"})
        rows.append({"date": f"2026-12-{day:02d}", "time": "18:00",
                     "home": f"Opponent A{i}", "away": "Away FC",
                     "ft_home": "0", "ft_away": "1"})
    payload = _csv(rows)
    response = MagicMock(status_code=200, content=payload, text=payload.decode("utf-8"))
    client = MagicMock()
    client.get.return_value = response

    with patch.object(open_matchday.httpx, "Client") as client_class:
        client_class.return_value.__enter__.return_value = client
        result = open_matchday.acquire_open_matchday_features(
            competition_folder="ITA_3_serie-c-group-a", season_code="2627",
            home_team="Home FC", away_team="Away FC",
            kickoff_utc="2027-01-01T20:00:00Z")

    assert result["status"] == "EXECUTED"
    assert result["payload_sha256"] == hashlib.sha256(payload).hexdigest()
    assert result["source_ledger"][0]["payload_sha256"] == result["payload_sha256"]
    assert result["sample_quality"]["actual_counts"] == {
        "run1_home_all": 5, "run1_away_all": 5,
        "run2l_home_home": 5, "run2l_away_away": 5,
    }
    home_match = result["run1"]["home"]["matches"][0]
    assert home_match["match_id"].startswith("derived:open-matchday:")
    assert home_match["match_id_type"] == "DERIVED_FROM_SOURCE_ROW_FIELDS"
    assert home_match["source_id"] == result["source_id"]
    assert home_match["date_precision"] == "DAY_ONLY"
    run2_match = result["run2_l"]["home_last_5_home"][0]
    assert run2_match["match_id"] == home_match["match_id"]
    assert run2_match["status"] == "REAL_PROVIDER_DATA"
