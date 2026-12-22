"""AMD258 historical/dynamic opponent-adjustment engine for Contract 58321.

Consumes only timestamped, source-backed match records. Two years is a maximum
lookback, not a required H2H sample. No H2H is needed: opponent strength is
reconstructed chronologically from each opponent's own prior results.
Player matchup evidence is used only when both sides' player records exist.
Unknown lineup/coach continuity stays UNKNOWN and is never imputed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1
LOOKBACK_DAYS = 730
HALF_LIFE_DAYS = 180.0
INITIAL_ELO = 1500.0
ELO_K = 20.0


class HistoricalEvidenceError(ValueError):
    pass


def _dt(value: str) -> datetime:
    try:
        out = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise HistoricalEvidenceError("kickoff must be ISO-8601") from exc
    if out.tzinfo is None or out.utcoffset() is None:
        raise HistoricalEvidenceError("kickoff must include timezone")
    return out.astimezone(timezone.utc)


def _identity(row: dict[str, Any]) -> str:
    if row.get("source_id"):
        return str(row["source_id"])
    if row.get("match_id") is not None:
        return f"{row.get('provider', 'unknown')}:{row['match_id']}"
    raw = json.dumps(row, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


def normalize_match(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize supported OpenLigaDB/football-data-like canonical records."""
    kickoff = _dt(row.get("kickoff") or row.get("kickoff_utc") or row.get("date") or row.get("utcDate"))
    home = row.get("home_team") or row.get("homeTeam") or {}
    away = row.get("away_team") or row.get("awayTeam") or {}
    score = row.get("full_time_score") or {}
    if not score:
        ft = (row.get("score") or {}).get("fullTime") or {}
        score = {"home": ft.get("home"), "away": ft.get("away")}
    if not score:
        score = {"home": row.get("home_goals"), "away": row.get("away_goals")}
    try:
        hid = int(home.get("id") or home.get("team_id") or row.get("home_team_id"))
        aid = int(away.get("id") or away.get("team_id") or row.get("away_team_id"))
        hg, ag = int(score["home"]), int(score["away"])
    except (TypeError, ValueError, KeyError) as exc:
        raise HistoricalEvidenceError("match requires team IDs and a verified full-time score") from exc
    if hid == aid or min(hg, ag) < 0:
        raise HistoricalEvidenceError("invalid teams or score")
    if row.get("finished") is False or row.get("status") in {"SCHEDULED", "LIVE", "IN_PLAY"}:
        raise HistoricalEvidenceError("unfinished match cannot enter historical strength")
    return {
        "source_id": _identity(row), "match_id": str(row.get("match_id") or row.get("id") or ""),
        "kickoff_utc": kickoff.isoformat(), "home_team_id": hid, "away_team_id": aid,
        "home_team_name": home.get("name") or row.get("home_team_name"),
        "away_team_name": away.get("name") or row.get("away_team_name"),
        "home_goals": hg, "away_goals": ag,
        "provider": row.get("provider") or row.get("source_provider") or "UNSPECIFIED",
        "season": row.get("season") or row.get("leagueSeason"),
        "league_shortcut": row.get("league_shortcut") or row.get("leagueShortcut"),
        "source_url": row.get("source_url") or row.get("url"),
        "evidence_class": row.get("evidence_class") or row.get("status") or "REAL_PROVIDER_DATA",
        "players": row.get("players") or row.get("lineups") or {},
        "coach_ids": row.get("coach_ids") or {},
    }


def open_append_only_store(path: str | os.PathLike[str]) -> sqlite3.Connection:
    """Open an append-only SQLite archive. Durability requires persistent storage."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(p))
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
      CREATE TABLE IF NOT EXISTS match_archive(
        source_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL,
        payload_sha256 TEXT NOT NULL, inserted_at_utc TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS feature_archive(
        feature_id TEXT PRIMARY KEY, fixture_key TEXT NOT NULL,
        payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
        inserted_at_utc TEXT NOT NULL);
      CREATE TRIGGER IF NOT EXISTS match_archive_no_update
      BEFORE UPDATE ON match_archive BEGIN SELECT RAISE(ABORT, 'append-only archive'); END;
      CREATE TRIGGER IF NOT EXISTS match_archive_no_delete
      BEFORE DELETE ON match_archive BEGIN SELECT RAISE(ABORT, 'append-only archive'); END;
      CREATE TRIGGER IF NOT EXISTS feature_archive_no_update
      BEFORE UPDATE ON feature_archive BEGIN SELECT RAISE(ABORT, 'append-only archive'); END;
      CREATE TRIGGER IF NOT EXISTS feature_archive_no_delete
      BEFORE DELETE ON feature_archive BEGIN SELECT RAISE(ABORT, 'append-only archive'); END;
    """)
    db.commit()
    return db


def load_archived_matches(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """Read immutable archived match versions for local historical reconstruction."""
    rows = db.execute("SELECT payload_json FROM match_archive ORDER BY inserted_at_utc, source_id").fetchall()
    return [json.loads(row[0]) for row in rows]


def append_matches(db: sqlite3.Connection, rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    inserted = duplicates = 0
    now = datetime.now(timezone.utc).isoformat()
    for raw in rows:
        item = normalize_match(raw)
        payload = json.dumps(item, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        cur = db.execute(
            "INSERT OR IGNORE INTO match_archive(source_id,payload_json,payload_sha256,inserted_at_utc) VALUES(?,?,?,?)",
            (item["source_id"], payload, digest, now))
        if cur.rowcount: inserted += 1
        else:
            old = db.execute("SELECT payload_sha256 FROM match_archive WHERE source_id=?",
                             (item["source_id"],)).fetchone()
            if old and old[0] != digest:
                # A changed provider record is preserved as a new version, not overwritten.
                version_id = item["source_id"] + ":revision:" + digest[:16]
                item["source_id"] = version_id
                revised = json.dumps(item, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                revised_digest = hashlib.sha256(revised.encode()).hexdigest()
                db.execute("INSERT OR IGNORE INTO match_archive VALUES(?,?,?,?)",
                           (version_id, revised, revised_digest, now))
                inserted += 1
            else:
                duplicates += 1
    db.commit()
    return {"inserted": inserted, "unchanged_duplicates": duplicates}


def _elo_history(rows: list[dict[str, Any]]) -> tuple[dict[str, float], dict[str, float], dict[str, tuple[float, float]]]:
    ratings: dict[int, float] = {}
    attack: dict[int, float] = {}
    opponent_rating_at_match: dict[str, tuple[float, float]] = {}
    for m in sorted(rows, key=lambda x: (x["kickoff_utc"], x["source_id"])):
        h, a = m["home_team_id"], m["away_team_id"]
        rh, ra = ratings.get(h, INITIAL_ELO), ratings.get(a, INITIAL_ELO)
        ah, aa = attack.get(h, 1.0), attack.get(a, 1.0)
        opponent_rating_at_match[m["source_id"]] = (ra, rh)
        expected_h = 1.0 / (1.0 + 10.0 ** ((ra - rh - 55.0) / 400.0))
        actual_h = 1.0 if m["home_goals"] > m["away_goals"] else 0.5 if m["home_goals"] == m["away_goals"] else 0.0
        margin = min(2.5, 1.0 + 0.18 * abs(m["home_goals"] - m["away_goals"]))
        delta = ELO_K * margin * (actual_h - expected_h)
        ratings[h], ratings[a] = rh + delta, ra - delta
        # Attack proxy is smoothed and remains distinct from overall Elo strength.
        attack[h] = 0.8 * ah + 0.2 * (0.65 + 0.35 * m["home_goals"] / max(0.5, (m["away_goals"] + 1)))
        attack[a] = 0.8 * aa + 0.2 * (0.65 + 0.35 * m["away_goals"] / max(0.5, (m["home_goals"] + 1)))
    return ({str(k): round(v, 4) for k, v in ratings.items()},
            {str(k): round(v, 6) for k, v in attack.items()}, opponent_rating_at_match)


def _player_matchups(rows: list[dict[str, Any]], team_id: int) -> dict[str, Any]:
    appearances: dict[str, dict[str, Any]] = {}
    duels: dict[str, dict[str, Any]] = {}
    observed_matches = 0
    for m in rows:
        players = m.get("players") or {}
        home = players.get("home") or players.get(str(m["home_team_id"])) or []
        away = players.get("away") or players.get(str(m["away_team_id"])) or []
        if not home or not away:
            continue
        observed_matches += 1
        own, opp = (home, away) if team_id == m["home_team_id"] else (away, home) if team_id == m["away_team_id"] else ([], [])
        if not own:
            continue
        for p in own:
            pid = str(p.get("player_id") or p.get("id") or "")
            if not pid: continue
            rec = appearances.setdefault(pid, {"matches": 0, "minutes": 0.0, "positions": {}, "opponent_players": {}})
            rec["matches"] += 1
            mins = float(p.get("minutes") or 0)
            rec["minutes"] += mins
            pos = str(p.get("position") or "UNKNOWN")
            rec["positions"][pos] = rec["positions"].get(pos, 0) + 1
            for q in opp:
                qid = str(q.get("player_id") or q.get("id") or "")
                if not qid: continue
                overlap = min(mins, float(q.get("minutes") or 0))
                if overlap <= 0: continue
                duel = rec["opponent_players"].setdefault(qid, {"matches": 0, "overlap_minutes": 0.0})
                duel["matches"] += 1
                duel["overlap_minutes"] += overlap
    return {
        "status": "PLAYER_LEVEL_EVIDENCE_AVAILABLE" if observed_matches else "UNKNOWN_NO_LINEUP_PLAYER_RECORDS",
        "matches_with_both_lineups": observed_matches,
        "players": appearances,
        "interpretation": "co-presence/minute overlap only; performance impact requires player event/stat records and validation"
    }


def build_historical_features(matches: Iterable[dict[str, Any]], home_team_id: int,
                              away_team_id: int, kickoff_utc: str,
                              lookback_days: int = LOOKBACK_DAYS) -> dict[str, Any]:
    kickoff = _dt(kickoff_utc)
    if home_team_id == away_team_id:
        raise HistoricalEvidenceError("fixture teams must differ")
    cutoff = kickoff - timedelta(days=min(max(int(lookback_days), 1), LOOKBACK_DAYS))
    normalized = []
    for raw in matches:
        try:
            m = normalize_match(raw)
        except HistoricalEvidenceError:
            continue
        dt = _dt(m["kickoff_utc"])
        if cutoff <= dt < kickoff:
            normalized.append(m)
    normalized.sort(key=lambda x: (x["kickoff_utc"], x["source_id"]))
    ratings, attacks, opponent_at_match = _elo_history(normalized)
    result: dict[str, Any] = {
        "engine": "AMD258_HISTORICAL_DYNAMIC_OPPONENT_AND_PLAYER_CONTEXT",
        "status": "EXECUTED_WITH_EVIDENCE" if normalized else "UNKNOWN_NO_HISTORICAL_MATCH_RECORDS",
        "lookback_days": LOOKBACK_DAYS, "actual_lookback_start_utc": cutoff.isoformat(),
        "kickoff_utc": kickoff.isoformat(), "match_count": len(normalized),
        "teams": {}, "method": {
            "opponent_strength": "chronological Elo reconstructed using only matches before each historical match",
            "recency": f"exponential decay with {HALF_LIFE_DAYS:g}-day half-life",
            "score_adjustment": "opponent Elo proxy; shrinkage toward neutral when sample is sparse",
            "h2h_required": False, "unknowns_never_zero": True
        },
        "player_matchups": {}
    }
    for tid, label in ((home_team_id, "home"), (away_team_id, "away")):
        team_rows = [m for m in normalized if tid in (m["home_team_id"], m["away_team_id"])]
        weighted = {"adjusted_goals_for": 0.0, "adjusted_goals_against": 0.0, "weight": 0.0}
        raw_for = raw_against = 0.0
        opponent_rows = []
        for m in team_rows:
            is_home = tid == m["home_team_id"]
            gf, ga = (m["home_goals"], m["away_goals"]) if is_home else (m["away_goals"], m["home_goals"])
            opponent_id = m["away_team_id"] if is_home else m["home_team_id"]
            opp_elo = opponent_at_match[m["source_id"]][0 if is_home else 1]
            # Positive opponent Elo means a stronger-than-neutral opponent.
            strength = 10.0 ** ((opp_elo - INITIAL_ELO) / 400.0)
            strength = min(2.5, max(0.4, strength))
            w = math.exp(-math.log(2) * (_dt(kickoff.isoformat()) - _dt(m["kickoff_utc"])).total_seconds() / (HALF_LIFE_DAYS * 86400))
            weighted["adjusted_goals_for"] += (gf * strength) * w
            weighted["adjusted_goals_against"] += (ga / strength) * w
            weighted["weight"] += w
            raw_for += gf; raw_against += ga
            opponent_rows.append({"match_id": m["match_id"], "opponent_team_id": opponent_id,
                "opponent_elo_before_match": round(opp_elo, 3), "opponent_strength_multiplier": round(strength, 5),
                "weight": round(w, 6), "goals_for": gf, "goals_against": ga,
                "adjusted_goals_for": round(gf * strength, 5),
                "adjusted_goals_against": round(ga / strength, 5)})
        n = len(team_rows)
        weight = weighted["weight"]
        # Prior contributes neutral 1 goal per match; avoids overreacting to tiny samples.
        denom = weight + 3.0
        result["teams"][label] = {
            "team_id": tid, "matches": n, "raw_goals_for_per_match": round(raw_for / n, 5) if n else None,
            "raw_goals_against_per_match": round(raw_against / n, 5) if n else None,
            "opponent_adjusted_attack_index": round((weighted["adjusted_goals_for"] + 3.0) / denom, 5) if n else None,
            "opponent_adjusted_defence_concession_index": round((weighted["adjusted_goals_against"] + 3.0) / denom, 5) if n else None,
            "current_elo": ratings.get(str(tid)), "attack_strength_proxy": attacks.get(str(tid)),
            "opponents": opponent_rows,
            "status": "ESTIMATED_FROM_REAL_MATCH_RESULTS" if n else "UNKNOWN",
            "player_data": _player_matchups(team_rows, tid)
        }
        result["player_matchups"][label] = result["teams"][label]["player_data"]
    result["coverage"] = {
        "two_year_sample_count": len(normalized),
        "home_team_matches": result["teams"]["home"]["matches"],
        "away_team_matches": result["teams"]["away"]["matches"],
        "head_to_head_matches": sum(1 for m in normalized if
            {m["home_team_id"], m["away_team_id"]} == {home_team_id, away_team_id}),
        "head_to_head_required": False,
        "player_level_observed": any(x["status"] == "PLAYER_LEVEL_EVIDENCE_AVAILABLE"
            for x in result["player_matchups"].values()),
        "coach_regime_continuity": "UNKNOWN_UNLESS_TIMESTAMPED_COACH_IDS_SUPPLIED"
    }
    return result


def persist_feature(db: sqlite3.Connection, fixture_key: str, features: dict[str, Any]) -> str:
    payload = json.dumps(features, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    feature_id = f"{fixture_key}:{digest}"
    db.execute("INSERT OR IGNORE INTO feature_archive VALUES(?,?,?,?,?)",
               (feature_id, fixture_key, payload, digest, datetime.now(timezone.utc).isoformat()))
    db.commit()
    return feature_id
