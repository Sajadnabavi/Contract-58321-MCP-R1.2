"""Keyless daily CSV football evidence adapter for Contract 58321.

Source: oladeeayo/open-matchday. Free for informational/research non-commercial
use per upstream README. Daily snapshot only; no live feed, no exact T-10,
and no guarantee every competition has every enrichment column.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

import httpx

BASE = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data"
FOLDER_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _row_id(row: dict[str, str], competition_folder: str, season_code: str) -> str:
    identity = {
        "competition_folder": competition_folder, "season_code": season_code,
        "date": row.get("date"), "home": row.get("home"), "away": row.get("away"),
        "ft_home": row.get("ft_home"), "ft_away": row.get("ft_away"),
    }
    encoded = json.dumps(identity, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "derived:open-matchday:" + hashlib.sha256(encoded).hexdigest()


def _norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _norm_team(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    tokens = re.findall(r"[a-z0-9]+", text)
    generic = {"fc", "afc", "cf", "sc", "sv", "vfb", "vfl", "tsg", "fsv",
               "rb", "ac", "as", "cd", "ud", "fk"}
    tokens = [token for token in tokens if token not in generic]
    if tokens and tokens[0] in {"1", "2"}:
        tokens = tokens[1:]
    normalized = " ".join(tokens)
    aliases = {
        "man city": "manchester city", "man utd": "manchester united",
        "spurs": "tottenham", "tottenham hotspur": "tottenham",
        "wolverhampton wanderers": "wolves", "west ham united": "west ham",
        "newcastle united": "newcastle", "leeds united": "leeds",
        "brighton and hove albion": "brighton hove albion",
        "atletico de madrid": "atletico madrid",
    }
    return aliases.get(normalized, normalized)


def _num(row: dict[str, str], key: str) -> float | None:
    raw = (row.get(key) or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
        return value if value == value else None
    except (TypeError, ValueError):
        return None


def _stats(rows: list[dict[str, str]], side: str) -> dict[str, Any]:
    fields = {
        "goals_for": f"ft_{side}", "goals_against": "ft_away" if side == "home" else "ft_home",
        "shots": f"{side}_shots", "shots_on_target": f"{side}_target",
        "corners": f"{side}_corners", "fouls": f"{side}_fouls",
        "possession_pct": f"{side}_possession", "xg": f"{side}_xg",
        "xgot": f"{side}_xgot", "big_chances": f"{side}_big_chances",
        "box_shots": f"{side}_box_shots", "box_touches": f"{side}_box_touches",
        "passes": f"{side}_passes", "crosses": f"{side}_crosses",
        "yellow_cards": f"{side}_yellow", "red_cards": f"{side}_red",
    }
    out = {}
    documented = {"goals_for", "goals_against", "shots", "shots_on_target",
                   "fouls", "corners", "yellow_cards", "red_cards"}
    for name, column in fields.items():
        vals = [v for row in rows if (v := _num(row, column)) is not None]
        if name not in documented:
            out[name] = {"mean": round(sum(vals) / len(vals), 4) if vals else None,
                         "n": len(vals),
                         "status": "RAW_DIAGNOSTIC_ONLY_SCHEMA_OR_FIELD_PROVENANCE_UNVERIFIED_NOT_CONSUMED"}
            continue
        out[name] = {
            "mean": round(sum(vals) / len(vals), 4) if vals else None,
            "n": len(vals), "status": "DERIVED_FROM_SOURCE_ROWS" if vals else "UNKNOWN_MISSING_IN_SOURCE",
        }
    return out



def _team_stats(rows: list[dict[str, str]], team: str) -> dict[str, Any]:
    mapping = {
        "shots": "shots", "shots_on_target": "target", "corners": "corners",
        "fouls": "fouls", "possession_pct": "possession", "xg": "xg",
        "xgot": "xgot", "big_chances": "big_chances", "box_shots": "box_shots",
        "box_touches": "box_touches", "passes": "passes", "crosses": "crosses",
        "yellow_cards": "yellow", "red_cards": "red",
    }
    totals: dict[str, list[float]] = {label: [] for label in mapping}
    for row in rows:
        side = "home" if _norm_team(row.get("home", "")) == _norm_team(team) else "away"
        for label, suffix in mapping.items():
            value = _num(row, f"{side}_{suffix}")
            if value is not None:
                totals.setdefault(label, []).append(value)
    documented = {"shots", "shots_on_target", "corners", "fouls", "yellow_cards", "red_cards"}
    return {k: ({"mean": round(sum(v)/len(v), 4), "n": len(v), "status": "DERIVED_FROM_SOURCE_ROWS"}
                if v else {"mean": None, "n": 0, "status": "UNKNOWN_MISSING_IN_SOURCE"})
            if k in documented else
            {"mean": round(sum(v)/len(v), 4) if v else None, "n": len(v),
             "status": "RAW_DIAGNOSTIC_ONLY_SCHEMA_OR_FIELD_PROVENANCE_UNVERIFIED_NOT_CONSUMED"}
            for k, v in totals.items()}

def _summarize_team(rows: list[dict[str, str]], team: str, *, competition_folder: str, season_code: str, source_id: str, source_url: str) -> dict[str, Any]:
    played = []
    for row in rows:
        is_home = _norm_team(row.get("home", "")) == _norm_team(team)
        side = "home" if is_home else "away"
        gf, ga = _num(row, f"ft_{side}"), _num(row, "ft_away" if is_home else "ft_home")
        if gf is None or ga is None:
            continue
        result = "W" if gf > ga else "D" if gf == ga else "L"
        played.append({
            **row, "team_venue": side, "goals_for": int(gf), "goals_against": int(ga),
            "result": result, "match_id": _row_id(row, competition_folder, season_code),
            "match_id_type": "DERIVED_FROM_SOURCE_ROW_FIELDS",
            "source_id": source_id, "source_url": source_url,
            "status": "REAL_PROVIDER_DATA", "date_precision": "DAY_ONLY",
            "kickoff_utc": None, "available_at_utc": None,
            "result_publication_time_status": "UNKNOWN_NOT_EMBEDDED_IN_DAILY_CSV",
        })
    n = len(played)
    points = sum(3 if x["result"] == "W" else 1 if x["result"] == "D" else 0 for x in played)
    return {
        "team": team, "matches": played,
        "record": {"played": n, "wins": sum(x["result"] == "W" for x in played),
                   "draws": sum(x["result"] == "D" for x in played),
                   "losses": sum(x["result"] == "L" for x in played),
                   "points_per_match": round(points / n, 4) if n else None,
                   "goals_for_per_match": round(sum(x["goals_for"] for x in played) / n, 4) if n else None,
                   "goals_against_per_match": round(sum(x["goals_against"] for x in played) / n, 4) if n else None},
    }


def acquire_open_matchday_features(*, competition_folder: str, season_code: str,
                                   home_team: str, away_team: str, kickoff_utc: str,
                                   timeout_seconds: float = 20.0) -> dict[str, Any]:
    if not FOLDER_RE.fullmatch(competition_folder):
        raise ValueError("competition_folder must be a validated Open-Matchday folder slug")
    if not re.fullmatch(r"\d{4}", season_code):
        raise ValueError("season_code must be four digits, e.g. 2627")
    if not home_team.strip() or not away_team.strip() or _norm_team(home_team) == _norm_team(away_team):
        raise ValueError("distinct non-empty home and away team names are required")
    kickoff = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    if kickoff.tzinfo is None:
        raise ValueError("kickoff_utc must include an explicit timezone")
    if not 1 <= timeout_seconds <= 60:
        raise ValueError("timeout_seconds must be between 1 and 60")

    path = f"{competition_folder}/results_{season_code}.csv"
    url = f"{BASE}/{path}"
    with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
        response = client.get(url)
        retrieved = datetime.now(timezone.utc).isoformat()
        if response.status_code == 404:
            return {"status": "NOT_AVAILABLE_FOR_COMPETITION_SEASON", "source_url": url,
                    "retrieved_at_utc": retrieved, "field_coverage": "UNKNOWN_NO_CSV"}
        response.raise_for_status()
        payload_sha256 = hashlib.sha256(response.content).hexdigest()
        rows = list(csv.DictReader(io.StringIO(response.text)))

    # Date-only conservative cutoff prevents same-day post-kickoff leakage because
    # upstream documents a fixed CET-1 convention and summer-time ambiguity.
    cutoff_date = kickoff.date().isoformat()
    eligible = [r for r in rows if (r.get("date") or "") < cutoff_date
                and _num(r, "ft_home") is not None and _num(r, "ft_away") is not None]
    eligible.sort(key=lambda r: (r.get("date", ""), r.get("time", "")), reverse=True)
    home_rows = [r for r in eligible if _norm_team(r.get("home", "")) == _norm_team(home_team)]
    away_rows = [r for r in eligible if _norm_team(r.get("away", "")) == _norm_team(away_team)]
    home_all = [r for r in eligible if _norm_team(r.get("home", "")) == _norm_team(home_team)
                or _norm_team(r.get("away", "")) == _norm_team(home_team)]
    away_all = [r for r in eligible if _norm_team(r.get("home", "")) == _norm_team(away_team)
                or _norm_team(r.get("away", "")) == _norm_team(away_team)]
    h5, a5 = home_rows[:5], away_rows[:5]
    h10, a10 = home_all[:10], away_all[:10]
    provider_row_counts = {}
    for row in eligible:
        provider = (row.get("source") or "UNKNOWN").strip().casefold()
        provider_row_counts[provider] = provider_row_counts.get(provider, 0) + 1
    source_id = f"open-matchday:{competition_folder}:{season_code}:{payload_sha256[:16]}"
    home_form = _summarize_team(
        h10, home_team, competition_folder=competition_folder,
        season_code=season_code, source_id=source_id, source_url=url)
    away_form = _summarize_team(
        a10, away_team, competition_folder=competition_folder,
        season_code=season_code, source_id=source_id, source_url=url)

    def pack(row: dict[str, str], team: str) -> dict[str, Any]:
        side = "home" if _norm_team(row.get("home", "")) == _norm_team(team) else "away"
        gf = _num(row, f"ft_{side}")
        ga = _num(row, "ft_away" if side == "home" else "ft_home")
        result = "W" if gf > ga else "D" if gf == ga else "L"
        return {"date": row.get("date"), "date_precision": "DAY_ONLY",
                "kickoff_utc": None, "available_at_utc": None,
                "result_publication_time_status": "UNKNOWN_NOT_EMBEDDED_IN_DAILY_CSV",
                "time_source_raw": row.get("time"),
                "home": row.get("home"), "away": row.get("away"),
                "match_id": _row_id(row, competition_folder, season_code),
                "match_id_type": "DERIVED_FROM_SOURCE_ROW_FIELDS",
                "source_id": source_id, "source_url": url,
                "status": "REAL_PROVIDER_DATA",
                "goals_for": int(gf), "goals_against": int(ga), "result": result,
                "score": f'{row.get("ft_home")}-{row.get("ft_away")}',
                "venue_for_team": side, "result_for_team":
                    "W" if (_num(row, f"ft_{side}") or 0) > (_num(row, "ft_away" if side == "home" else "ft_home") or 0)
                    else "D" if _num(row, f"ft_{side}") == _num(row, "ft_away" if side == "home" else "ft_home")
                    else "L",
                "stats": _stats([row], side), "source": row.get("source")}

    return {
        "contract": "58321", "module": "OPEN_MATCHDAY_KEYLESS_EVIDENCE_AND_FEATURES",
        "status": "EXECUTED" if all(x >= 5 for x in (len(h10), len(a10), len(h5), len(a5)))
                  else "EXECUTED_PARTIAL_LOW_SAMPLE",
        "source": "Open-Matchday public daily CSV",
        "source_id": source_id, "source_url": url, "retrieved_at_utc": retrieved,
        "payload_sha256": payload_sha256,
        "source_refresh_claim": "DAILY_00_00_UTC_UPSTREAM_README",
        "publication_timestamp_for_this_file": "UNKNOWN_NOT_EMBEDDED_IN_CSV",
        "license_scope": "FREE_INFORMATIONAL_RESEARCH_NON_COMMERCIAL; VERIFY_UPSTREAM_TERMS",
        "identity": {"competition_folder": competition_folder, "season_code": season_code,
                     "home_team": home_team, "away_team": away_team, "kickoff_utc": kickoff.isoformat()},
        "cutoff": {"rule": "STRICTLY_BEFORE_KICKOFF_CALENDAR_DATE_UTC",
                   "same_day_policy": "SAME_DAY_MATCHES_EXCLUDED_TO_PREVENT_TIME_ZONE_LEAKAGE",
                   "precision": "DATE_ONLY_NOT_EXACT_KICKOFF_TIME"},
        "run1": {"home": home_form, "away": away_form,
                 "features": {"home": _team_stats(h10, home_team) if h10 else {},
                              "away": _team_stats(a10, away_team) if a10 else {}},
                 "status": "EXECUTED" if len(h10) >= 5 and len(a10) >= 5 else "PARTIAL"},
        "run2_l": {"home_last_5_home": [pack(r, home_team) for r in h5],
                   "away_last_5_away": [pack(r, away_team) for r in a5],
                   "home_sample_count": len(h5), "away_sample_count": len(a5),
                   "status": "EXECUTED" if len(h5) >= 5 and len(a5) >= 5
                             else "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY"},
        "sample_quality": {
            "target_per_window": 5,
            "actual_counts": {"run1_home_all": len(h10), "run1_away_all": len(a10),
                              "run2l_home_home": len(h5), "run2l_away_away": len(a5)},
            "status": "TARGET_MET" if all(x >= 5 for x in (len(h10), len(a10), len(h5), len(a5)))
                      else "PARTIAL_LOW_SAMPLE_ELEVATED_UNCERTAINTY",
            "zero_sample_policy": "UNKNOWN_NO_FORECAST",
        },
        "data_quality": {
            "missing_stats_are_null_not_zero": True,
            "opponent_quality_adjustment": "NOT_COMPUTED",
            "player_coach_availability_and_tactics": "NOT_PROVIDED_BY_THIS_DATASET",
            "exact_stadium_t10": "NOT_CAPTURED_DAILY_DATA_ONLY",
            "four_engine_numeric_consumption": "NOT_EXECUTED",
        },
        "source_ledger": [{"provider": "Open-Matchday", "source_id": source_id, "url": url,
                           "retrieved_at_utc": retrieved, "payload_sha256": payload_sha256,
                           "http_status": response.status_code,
                           "evidence_class": "REAL_PUBLIC_SOURCE_RESPONSE",
                           "source_row_count": len(rows), "eligible_pre_kickoff_row_count": len(eligible),
                           "underlying_provider_row_counts": provider_row_counts,
                           "provider_semantics": "winning_provider_label_per_row; not field-level provenance or independent copies"}],
    }


# AMD324: dynamic competition lookup and independent Run1 / Run2-L acquisitions.
LEAGUE_INDEX_URL = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/LEAGUE_INDEX.md"


def _norm_competition(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _competition_has_extra_time_risk(folder: str) -> bool:
    slug = folder.casefold()
    risky_tokens = ("cup", "copa", "coppa", "pokal", "knockout", "playoff")
    return slug.startswith("uefa_") or any(token in slug for token in risky_tokens)


def _canonical_competition_key(value: str) -> str:
    raw = _norm_competition(value)
    tokens = [token for token in raw.split()
              if not re.fullmatch(r"20\d{2}", token)]
    if "bundesliga" in tokens:
        if "austrian" in tokens:
            return "austrian bundesliga"
        if "2" in tokens:
            return "2 bundesliga"
        if "fussball" in tokens or "german" in tokens or "1" in tokens:
            return "bundesliga"
    aliases = {
        "deutsche bundesliga": "bundesliga",
        "english premier league": "premier league",
        "spanish laliga": "la liga", "italian serie a": "serie a",
        "french ligue 1": "ligue 1", "dutch eredivisie": "eredivisie",
        "portuguese primeira liga": "primeira liga",
    }
    normalized = " ".join(tokens)
    return aliases.get(normalized, normalized)


def _resolve_competition_folder(index_text: str, competition_name: str) -> str:
    wanted = _canonical_competition_key(competition_name)
    matches = []
    for line in index_text.splitlines():
        stripped = line.strip()
        if "|" not in stripped:
            continue
        cells = [x.strip().strip("`") for x in stripped.strip("|").split("|")]
        if len(cells) >= 2 and cells[0] and cells[1] and cells[0].lower() != "folder":
            if _canonical_competition_key(cells[1]) == wanted:
                matches.append(cells[0])
    if len(matches) != 1:
        raise ValueError("competition did not resolve uniquely in Open-Matchday league index")
    folder = matches[0]
    if not FOLDER_RE.fullmatch(folder):
        raise ValueError("league index returned an invalid competition folder")
    return folder


def _tag_acquisition(result: dict[str, Any], run_id: str, index_sha256: str,
                     index_retrieved_at: str) -> tuple[dict[str, Any], str]:
    payload_hash = str(result.get("payload_sha256") or "")
    acquired_at = str(result.get("retrieved_at_utc") or "")
    acquisition_hash = hashlib.sha256(
        f"{run_id}|{index_sha256}|{payload_hash}|{index_retrieved_at}|{acquired_at}".encode()
    ).hexdigest()
    acquisition_id = f"open-matchday:{run_id}:{acquisition_hash[:20]}"
    result["run_id"] = run_id
    result["acquisition_id"] = acquisition_id
    result["index_payload_sha256"] = index_sha256
    result["index_retrieved_at_utc"] = index_retrieved_at
    for team_side in ("home", "away"):
        matches = result.get("run1", {}).get(team_side, {}).get("matches", [])
        for row in matches:
            row["content_source_id"] = row.get("source_id")
            row["acquisition_id"] = acquisition_id
    for key in ("home_last_5_home", "away_last_5_away"):
        for row in result.get("run2_l", {}).get(key, []):
            row["content_source_id"] = row.get("source_id")
            row["acquisition_id"] = acquisition_id
    for entry in result.get("source_ledger", []):
        entry["acquisition_id"] = acquisition_id
        entry["run_id"] = run_id
    result["source_ledger"] = [{
        "provider": "Open-Matchday",
        "source_id": f"open-matchday:{run_id}:league-index:{index_sha256[:16]}",
        "acquisition_id": acquisition_id,
        "run_id": run_id,
        "url": LEAGUE_INDEX_URL,
        "retrieved_at_utc": index_retrieved_at,
        "payload_sha256": index_sha256,
        "evidence_class": "REAL_PUBLIC_SOURCE_RESPONSE",
    }] + result.get("source_ledger", [])
    return result, acquisition_id


def collect_open_matchday_independent_runs(*, competition_name: str,
                                           season_start_year: int,
                                           home_team: str, away_team: str,
                                           kickoff_utc: str,
                                           timeout_seconds: float = 12.0) -> dict[str, Any]:
    """Independently reacquire catalogue and result CSV for Run1 and Run2-L.

    Open-Matchday is an aggregate feed: each row's winning source label is kept.
    It is not treated as multiple independent observations, and no publication
    timestamp or xG-training eligibility is inferred from a daily CSV snapshot.
    """
    if not all(isinstance(x, str) and x.strip() for x in
               (competition_name, home_team, away_team, kickoff_utc)):
        raise ValueError("competition, teams and kickoff_utc are required")
    if _norm_competition(competition_name) == "" or _norm_team(home_team) == _norm_team(away_team):
        raise ValueError("competition and distinct team names are required")
    if isinstance(season_start_year, bool) or not isinstance(season_start_year, int) or season_start_year < 2000:
        raise ValueError("season_start_year must be an integer >= 2000")
    kickoff = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("kickoff_utc must be timezone-aware")
    if not 1 <= timeout_seconds <= 60:
        raise ValueError("timeout_seconds must be between 1 and 60")
    season_code = f"{season_start_year % 100:02d}{(season_start_year + 1) % 100:02d}"

    runs: dict[str, dict[str, Any]] = {}
    acquisition_ids = {}
    for run_id in ("RUN1", "RUN2L"):
        # A failed Run1 source cannot suppress the independent Run2-L attempt.
        index_hash = None
        index_retrieved = None
        index_ledger = []
        results_csv_request_attempted = False
        try:
            with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
                index_response = client.get(LEAGUE_INDEX_URL)
                index_response.raise_for_status()
                index_raw = index_response.content
                index_text = index_raw.decode("utf-8-sig")
                index_hash = hashlib.sha256(index_raw).hexdigest()
                index_retrieved = datetime.now(timezone.utc).isoformat()
            folder = _resolve_competition_folder(index_text, competition_name)
            index_ledger = [{
                "provider": "Open-Matchday",
                "source_id": f"open-matchday:{run_id}:league-index:{index_hash[:16]}",
                "run_id": run_id, "url": LEAGUE_INDEX_URL,
                "retrieved_at_utc": index_retrieved, "payload_sha256": index_hash,
                "evidence_class": "REAL_PUBLIC_SOURCE_RESPONSE",
            }]
            if _competition_has_extra_time_risk(folder):
                acquisition_id = f"open-matchday:{run_id}:scope-excluded:{index_hash[:16]}"
                runs[run_id] = {
                    "status": "UNSUPPORTED_COMPETITION_DURATION_SCOPE",
                    "run_id": run_id, "acquisition_id": acquisition_id,
                    "index_request_attempted": True, "results_csv_request_attempted": False,
                    "competition_name_resolved": competition_name, "competition_folder": folder,
                    "source_ledger": [{**index_ledger[0], "acquisition_id": acquisition_id}],
                    "reason": "Cup/UEFA/knockout competitions may include extra time; 90-minute-only scope is not proven.",
                }
                acquisition_ids[run_id] = acquisition_id
                continue
            results_csv_request_attempted = True
            result = acquire_open_matchday_features(
                competition_folder=folder, season_code=season_code,
                home_team=home_team, away_team=away_team,
                kickoff_utc=kickoff.isoformat(), timeout_seconds=timeout_seconds)
            result, acquisition_id = _tag_acquisition(result, run_id, index_hash, index_retrieved)
            result["competition_name_resolved"] = competition_name
            result["competition_folder"] = folder
            result["index_request_attempted"] = True
            result["results_csv_request_attempted"] = True
            runs[run_id] = result
            acquisition_ids[run_id] = acquisition_id
        except Exception as exc:
            failure_hash = hashlib.sha256(
                f"{run_id}|{type(exc).__name__}|{str(exc)}|{index_hash or ''}".encode()
            ).hexdigest()
            acquisition_id = f"open-matchday:{run_id}:failure:{failure_hash[:16]}"
            runs[run_id] = {
                "status": "SOURCE_OR_COMPETITION_RESOLUTION_FAILURE",
                "run_id": run_id, "acquisition_id": acquisition_id,
                "index_request_attempted": True,
                "results_csv_request_attempted": results_csv_request_attempted,
                "competition_name_resolved": competition_name,
                "source_ledger": [{**entry, "acquisition_id": acquisition_id}
                                  for entry in index_ledger],
                "error_type": type(exc).__name__, "reason": str(exc)[:300],
            }
            acquisition_ids[run_id] = acquisition_id

    run1 = runs["RUN1"]
    run2 = runs["RUN2L"]
    run1_ids = {
        x.get("match_id") for side in ("home", "away")
        for x in run1.get("run1", {}).get(side, {}).get("matches", [])
    }
    run2_ids = {
        x.get("match_id") for key in ("home_last_5_home", "away_last_5_away")
        for x in run2.get("run2_l", {}).get(key, [])
    }
    ledger = run1.get("source_ledger", []) + run2.get("source_ledger", [])
    return {
        "contract": "58321",
        "amendment": "AMD324",
        "module": "OPEN_MATCHDAY_INDEPENDENT_MULTI_SOURCE_ACQUISITION",
        "status": "EXECUTED" if run1.get("status") == "EXECUTED" and run2.get("status") == "EXECUTED"
                  else "EXECUTED_PARTIAL",
        "fixture": {"competition": competition_name, "season_start_year": season_start_year,
                    "season_code": season_code, "home_team": home_team,
                    "away_team": away_team, "kickoff_utc": kickoff.isoformat()},
        "run1": run1.get("run1", {}),
        "run2l": run2.get("run2_l", {}),
        "run1_acquisition": run1,
        "run2l_acquisition": run2,
        "source_ledger": ledger,
        "independence_audit": {
            "separate_catalogue_requests": all(bool(r.get("index_request_attempted")) for r in runs.values()),
            "separate_results_csv_requests": all(bool(r.get("results_csv_request_attempted")) for r in runs.values()),
            "separate_acquisition_ids": bool(acquisition_ids.get("RUN1") and acquisition_ids.get("RUN2L")) and acquisition_ids["RUN1"] != acquisition_ids["RUN2L"],
            "acquisition_ids": acquisition_ids,
            "run1_run2l_same_payload_hash": bool(run1.get("payload_sha256") and run2.get("payload_sha256")) and run1.get("payload_sha256") == run2.get("payload_sha256"),
            "shared_match_id_overlap_count": len(run1_ids & run2_ids),
            "shared_match_ids": sorted(run1_ids & run2_ids),
            "windows_blended": False,
        },
        "consumer_status": {
            "historical_results_and_stats": "ACQUIRED_DIAGNOSTIC_ONLY",
            "xg": "NOT_CONSUMED_SCHEMA_AND_FIELD_PROVENANCE_NOT_VALIDATED",
            "four_engine_numeric_consumption": "NOT_EXECUTED_UNVALIDATED",
            "chronological_training": "BLOCKED_PUBLICATION_TIME_AND_EXACT_KICKOFF_NOT_PROVEN",
            "forecast_effect": "NONE_DIAGNOSTIC_ONLY",
        },
        "limitations": [
            "The upstream daily CSV aggregates multiple providers; row-level winning provider is retained, not counted as multiple independent observations.",
            "Daily refresh claim does not prove when any individual historical result became public.",
            "Date/time fields are not a proven exact UTC kickoff; same-day historical rows are excluded by the underlying adapter.",
            "Missing fields remain UNKNOWN; xG/advanced fields are not consumed because their field-level provenance/schema is not sufficiently documented.",
            "The upstream README limits use to informational non-commercial purposes; terms must be checked before other use.",
        ],
        "billing_policy": "FREE_ONLY_NO_PAID_SERVICES_NO_PAID_CREDITS",
    }
