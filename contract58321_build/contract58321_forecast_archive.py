"""Append-only forecast/result archive for AMD302 chronological calibration.

The archive stores immutable forecast snapshots and separately verified settlements.
SQLite is used to keep the runtime dependency-free. Durability depends on the DB path
being backed by persistent storage (Render disk or an external durable volume).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from urllib.parse import urlparse
import httpx
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

CLASSES = ("1", "X", "2")
ENGINES = (
    "native_score_core",
    "scoring_conceding_pathways",
    "event_player_coach_bench_runtime",
    "stateful_tactical_mc",
    "amd257_results_only",
)


class ArchiveError(ValueError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _aware(value: str, field: str) -> datetime:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ArchiveError(f"{field} must be ISO-8601") from exc
    if dt.tzinfo is None:
        raise ArchiveError(f"{field} must include timezone")
    return dt.astimezone(timezone.utc)


def _vector(value: Mapping[str, Any]) -> dict[str, float]:
    if not isinstance(value, Mapping) or set(value) != set(CLASSES):
        raise ArchiveError("probabilities must contain exactly 1, X, 2")
    result = {key: float(value[key]) for key in CLASSES}
    if any(not (0.0 <= item <= 1.0) for item in result.values()):
        raise ArchiveError("probabilities must be finite values in [0,1]")
    if any(item != item or item in (float("inf"), float("-inf")) for item in result.values()):
        raise ArchiveError("probabilities must be finite")
    if abs(sum(result.values()) - 1.0) > 1e-6:
        raise ArchiveError("probabilities must sum to one")
    return result


def _connect(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or os.getenv(
        "CONTRACT58321_ARCHIVE_DB_PATH",
        "/var/data/contract58321_forecast_archive.sqlite3",
    )
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    return conn


@contextmanager
def _db(db_path: str | None = None):
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize_archive(db_path: str | None = None) -> dict:
    with _db(db_path) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS forecast_records (
            forecast_id TEXT PRIMARY KEY,
            issued_at_utc TEXT NOT NULL,
            fixture_id TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            kickoff_utc TEXT NOT NULL,
            engine TEXT NOT NULL,
            run TEXT NOT NULL CHECK(run IN ('RUN1','RUN2L')),
            probabilities_json TEXT NOT NULL,
            evidence_manifest_sha256 TEXT NOT NULL,
            engine_output_sha256 TEXT NOT NULL,
            model_revision TEXT NOT NULL,
            evidence_record_ids_json TEXT NOT NULL,
            settlement_lookup_url TEXT,
            created_at_utc TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_forecast_engine_run_time
            ON forecast_records(engine, run, issued_at_utc);
        CREATE TABLE IF NOT EXISTS forecast_settlements (
            settlement_id TEXT PRIMARY KEY,
            forecast_id TEXT NOT NULL UNIQUE REFERENCES forecast_records(forecast_id),
            actual TEXT NOT NULL CHECK(actual IN ('1','X','2')),
            settled_at_utc TEXT NOT NULL,
            source_id TEXT NOT NULL,
            source_url TEXT NOT NULL,
            evidence_sha256 TEXT NOT NULL,
            verification_status TEXT NOT NULL CHECK(verification_status='VERIFIED'),
            created_at_utc TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_settlement_forecast
            ON forecast_settlements(forecast_id);
        CREATE TRIGGER IF NOT EXISTS forecast_records_no_update
            BEFORE UPDATE ON forecast_records BEGIN
                SELECT RAISE(ABORT, 'forecast records are append-only');
            END;
        CREATE TRIGGER IF NOT EXISTS forecast_records_no_delete
            BEFORE DELETE ON forecast_records BEGIN
                SELECT RAISE(ABORT, 'forecast records are append-only');
            END;
        CREATE TRIGGER IF NOT EXISTS settlements_no_update
            BEFORE UPDATE ON forecast_settlements BEGIN
                SELECT RAISE(ABORT, 'settlements are append-only');
            END;
        CREATE TRIGGER IF NOT EXISTS settlements_no_delete
            BEFORE DELETE ON forecast_settlements BEGIN
                SELECT RAISE(ABORT, 'settlements are append-only');
            END;
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(forecast_records)").fetchall()}
        if "settlement_lookup_url" not in columns:
            conn.execute("ALTER TABLE forecast_records ADD COLUMN settlement_lookup_url TEXT")
        count = conn.execute("SELECT COUNT(*) FROM forecast_records").fetchone()[0]
        settled = conn.execute("SELECT COUNT(*) FROM forecast_settlements").fetchone()[0]
    return {
        "status": "ARCHIVE_SCHEMA_READY",
        "forecast_records": count,
        "verified_settlements": settled,
        "backend": "SQLITE_APPEND_ONLY",
        "durability": (
            "PERSISTENT_STORAGE_DECLARED_BY_OPERATOR"
            if os.getenv("CONTRACT58321_ARCHIVE_DURABLE") == "1"
            else "NOT_GUARANTEED_UNTIL_DB_PATH_IS_ON_PERSISTENT_STORAGE"
        ),
        "db_path_configured": bool(db_path or os.getenv("CONTRACT58321_ARCHIVE_DB_PATH")),
    }


def record_forecasts(*, fixture: Mapping[str, Any], manifest: Mapping[str, Any],
                     execution: Mapping[str, Any], engine_names: tuple[str, ...] = ENGINES[:4],
                     db_path: str | None = None) -> list[dict]:
    initialize_archive(db_path)
    engines = execution.get("engines")
    if not isinstance(engines, Mapping):
        raise ArchiveError("execution result has no engine outputs")
    home_value = fixture.get("home") or fixture.get("home_team_name") or fixture.get("home_team_id")
    away_value = fixture.get("away") or fixture.get("away_team_name") or fixture.get("away_team_id")
    if isinstance(home_value, Mapping): home_value = home_value.get("name") or home_value.get("id")
    if isinstance(away_value, Mapping): away_value = away_value.get("name") or away_value.get("id")
    home = str(home_value or "")
    away = str(away_value or "")
    fixture_id = str(fixture.get("fixture_id") or fixture.get("id") or fixture.get("match_id") or
                     "internal:" + hashlib.sha256(json.dumps(
                         {"home": home, "away": away,
                          "kickoff_utc": fixture.get("kickoff_utc")},
                         sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:20])
    kickoff = str(fixture.get("kickoff_utc") or "")
    if not all((fixture_id, home, away, kickoff)):
        raise ArchiveError("fixture_id, home, away and kickoff_utc are required for archival")
    kickoff_dt = _aware(kickoff, "kickoff_utc")
    created = utc_now()
    if _aware(created, "issued_at_utc") >= kickoff_dt:
        raise ArchiveError("post-kickoff outputs cannot enter the pre-match calibration archive")
    evidence_hash = str(execution.get("evidence_manifest_sha256") or "")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", evidence_hash):
        raise ArchiveError("execution must include a SHA-256 evidence manifest fingerprint")
    revision = str(manifest.get("execution_identity") or manifest.get("model_revision") or "UNSPECIFIED")
    lookup_url = manifest.get("settlement_lookup_url")
    if not lookup_url:
        source_rows = manifest.get("sources", [])
        if not isinstance(source_rows, list):
            source_rows = []
        for source in source_rows:
            candidate = (source.get("url") or source.get("source_url")) if isinstance(source, Mapping) else None
            if isinstance(candidate, str) and candidate.startswith("https://api.openligadb.de/getmatchdata/"):
                lookup_url = candidate
                break
    rows = []
    for engine in engine_names:
        output = engines.get(engine)
        if not isinstance(output, Mapping):
            raise ArchiveError(f"missing engine output: {engine}")
        for run, key in (("RUN1", "run1"), ("RUN2L", "run2l")):
            branch = output.get(key)
            if not isinstance(branch, Mapping):
                raise ArchiveError(f"{engine} missing {run} output")
            if engine == "native_score_core":
                d = branch.get("distribution", {})
                vector = {"1": d.get("p1"), "X": d.get("px"), "2": d.get("p2")}
            elif engine == "scoring_conceding_pathways":
                vector = branch.get("vector")
            else:
                vector = branch.get("probabilities")
            probs = _vector(vector)
            record_id = str(uuid.uuid4())
            output_hash = hashlib.sha256(json.dumps(
                branch, sort_keys=True, separators=(",", ":"), default=str,
                allow_nan=False).encode("utf-8")).hexdigest()
            binding = (manifest.get("engine_input_bindings") or {}).get(engine, {})
            id_key = "run1_evidence_record_ids" if run == "RUN1" else "run2l_evidence_record_ids"
            evidence_ids = binding.get(id_key, [])
            if not evidence_ids:
                evidence_ids = manifest.get(id_key, [])
            if not isinstance(evidence_ids, list) or not evidence_ids:
                raise ArchiveError(f"{engine} {run} missing evidence record IDs")
            rows.append((
                record_id, created, fixture_id, home, away, kickoff, engine, run,
                json.dumps(probs, sort_keys=True), evidence_hash, output_hash, revision,
                json.dumps(sorted(set(str(x) for x in evidence_ids))), lookup_url, created,
            ))
    with _db(db_path) as conn:
        conn.executemany("""
            INSERT INTO forecast_records (
                forecast_id,issued_at_utc,fixture_id,home_team,away_team,kickoff_utc,
                engine,run,probabilities_json,evidence_manifest_sha256,
                engine_output_sha256,model_revision,evidence_record_ids_json,settlement_lookup_url,created_at_utc
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, rows)
    return [{"forecast_id": row[0], "engine": row[6], "run": row[7]} for row in rows]


def verify_and_settle_forecast(*, forecast_id: str, source_id: str,
                                source_url: str, db_path: str | None = None) -> dict:
    """Fetch an OpenLigaDB result directly, verify fixture identity and final score,
    hash the exact response bytes, then append a verified settlement.
    """
    parsed = urlparse(source_url)
    if parsed.scheme != "https" or parsed.hostname != "api.openligadb.de":
        raise ArchiveError("only direct HTTPS api.openligadb.de result endpoints are currently supported")
    if not parsed.path.startswith("/getmatchdata/"):
        raise ArchiveError("source_url must be an OpenLigaDB getmatchdata endpoint")
    if not source_id:
        raise ArchiveError("source_id is required")
    with _db(db_path) as conn:
        forecast = conn.execute(
            "SELECT * FROM forecast_records WHERE forecast_id=?", (forecast_id,)
        ).fetchone()
    if not forecast:
        raise ArchiveError("unknown forecast_id")
    try:
        response = httpx.get(source_url, timeout=15.0, follow_redirects=False,
                             headers={"Accept": "application/json"})
        response.raise_for_status()
        if len(response.content) > 2 * 1024 * 1024:
            raise ArchiveError("source response exceeds 2 MiB")
        content_type = response.headers.get("content-type", "").lower()
        if "json" not in content_type:
            raise ArchiveError("source endpoint did not return JSON")
        payload = response.json()
    except ArchiveError:
        raise
    except Exception as exc:
        raise ArchiveError(f"OpenLigaDB source fetch failed: {type(exc).__name__}") from exc
    candidates = payload if isinstance(payload, list) else [payload]
    home_norm = " ".join(forecast["home_team"].casefold().split())
    away_norm = " ".join(forecast["away_team"].casefold().split())
    selected = None
    for match in candidates:
        if not isinstance(match, dict):
            continue
        team1_obj = match.get("team1") or {}
        team2_obj = match.get("team2") or {}
        team1 = " ".join(str(team1_obj.get("teamName", "")).casefold().split())
        team2 = " ".join(str(team2_obj.get("teamName", "")).casefold().split())
        home_matches = team1 == home_norm or str(team1_obj.get("teamId", "")) == forecast["home_team"]
        away_matches = team2 == away_norm or str(team2_obj.get("teamId", "")) == forecast["away_team"]
        if home_matches and away_matches:
            selected = match
            break
    if selected is None:
        raise ArchiveError("source response teams do not match the archived home/away fixture")
    try:
        source_kickoff = _aware(selected["matchDateTimeUTC"], "source matchDateTimeUTC")
        fixture_kickoff = _aware(forecast["kickoff_utc"], "archived kickoff_utc")
        if abs((source_kickoff - fixture_kickoff).total_seconds()) > 36 * 3600:
            raise ArchiveError("source match date does not match archived fixture")
    except (KeyError, TypeError) as exc:
        raise ArchiveError("source response has no valid matchDateTimeUTC") from exc
    results = selected.get("matchResults")
    if not isinstance(results, list):
        raise ArchiveError("source response has no matchResults list")
    finals = [row for row in results if isinstance(row, dict)
              and (row.get("resultTypeID") == 2
                   or str(row.get("resultName", "")).strip().casefold() in
                      ("endergebnis", "final result", "full time"))]
    if not finals:
        raise ArchiveError("source response has no explicit final-result record")
    final = max(finals, key=lambda row: int(row.get("resultOrderID", 0) or 0))
    try:
        home_goals = int(final["pointsTeam1"])
        away_goals = int(final["pointsTeam2"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ArchiveError("final score is missing or invalid") from exc
    actual = "1" if home_goals > away_goals else "2" if away_goals > home_goals else "X"
    evidence_sha256 = hashlib.sha256(response.content).hexdigest()
    settled_at = utc_now()
    settlement_id = str(uuid.uuid4())
    with _db(db_path) as conn:
        conn.execute("""
            INSERT INTO forecast_settlements (
                settlement_id,forecast_id,actual,settled_at_utc,source_id,
                source_url,evidence_sha256,verification_status,created_at_utc
            ) VALUES (?,?,?,?,?,?,?,'VERIFIED',?)
        """, (settlement_id, forecast_id, actual, settled_at, source_id,
              source_url, evidence_sha256, settled_at))
    return {
        "status": "SETTLEMENT_VERIFIED_AND_ARCHIVED",
        "settlement_id": settlement_id,
        "forecast_id": forecast_id,
        "actual": actual,
        "score": {"home": home_goals, "away": away_goals},
        "verification_status": "VERIFIED",
        "provider": "OpenLigaDB",
        "source_url": source_url,
        "evidence_sha256": evidence_sha256,
    }


def settle_due_forecasts(*, limit: int = 1000, db_path: str | None = None) -> dict:
    """Automatically settle overdue archived fixtures from their captured OpenLigaDB source URL.

    One provider response is fetched per fixture and reused for every engine/run
    record belonging to that same fixture. Unsupported providers remain pending.
    """
    initialize_archive(db_path)
    if limit < 1 or limit > 10000:
        raise ArchiveError("limit must be in [1,10000]")
    now = utc_now()
    with _db(db_path) as conn:
        rows = conn.execute("""
            SELECT f.forecast_id,f.fixture_id,f.home_team,f.away_team,
                   f.kickoff_utc,f.settlement_lookup_url
            FROM forecast_records f
            LEFT JOIN forecast_settlements s ON s.forecast_id=f.forecast_id
            WHERE s.forecast_id IS NULL
              AND f.kickoff_utc < ?
              AND f.settlement_lookup_url LIKE 'https://api.openligadb.de/getmatchdata/%'
            ORDER BY f.kickoff_utc ASC,f.issued_at_utc ASC
            LIMIT ?
        """, (now, limit)).fetchall()
    groups = {}
    for row in rows:
        key = (row["fixture_id"], row["settlement_lookup_url"])
        groups.setdefault(key, []).append(row)
    settled_records = 0
    unresolved = []
    for (fixture_id, source_url), fixture_rows in groups.items():
        first = fixture_rows[0]
        source_id = "auto-openligadb:" + hashlib.sha256(source_url.encode("utf-8")).hexdigest()[:20]
        try:
            verified = verify_and_settle_forecast(
                forecast_id=first["forecast_id"], source_id=source_id,
                source_url=source_url, db_path=db_path)
            settled_records += 1
            if len(fixture_rows) > 1:
                settled_at = verified.get("settled_at_utc") or utc_now()
                with _db(db_path) as conn:
                    for row in fixture_rows[1:]:
                        conn.execute("""
                            INSERT INTO forecast_settlements (
                                settlement_id,forecast_id,actual,settled_at_utc,source_id,
                                source_url,evidence_sha256,verification_status,created_at_utc
                            ) VALUES (?,?,?,?,?,?,?,'VERIFIED',?)
                        """, (str(uuid.uuid4()), row["forecast_id"], verified["actual"],
                              settled_at, source_id, source_url, verified["evidence_sha256"],
                              settled_at))
                settled_records += len(fixture_rows) - 1
        except Exception as exc:
            unresolved.append({
                "fixture_id": fixture_id,
                "source_url": source_url,
                "forecast_records_pending": len(fixture_rows),
                "reason": type(exc).__name__,
            })
    return {
        "status": "AUTO_SETTLEMENT_ATTEMPTED",
        "overdue_records_scanned": len(rows),
        "fixtures_checked": len(groups),
        "forecast_records_settled": settled_records,
        "fixtures_unresolved": len(unresolved),
        "unresolved": unresolved[:50],
        "provider_scope": "OPENLIGADB_ONLY",
        "trigger": "ON_NEXT_PREDICTION_OR_EXPLICIT_ARCHIVE_CHECK",
    }


def get_settled_forecast_records(*, engine: str | None = None, run: str | None = None,
                                 limit: int = 5000, db_path: str | None = None) -> list[dict]:
    initialize_archive(db_path)
    if limit < 1 or limit > 50000:
        raise ArchiveError("limit must be in [1,50000]")
    clauses, params = [], []
    if engine is not None:
        if engine not in ENGINES:
            raise ArchiveError("unknown engine")
        clauses.append("f.engine=?"); params.append(engine)
    if run is not None:
        normalized = run.upper().replace("-", "")
        if normalized not in ("RUN1", "RUN2L"):
            raise ArchiveError("run must be RUN1 or RUN2L")
        clauses.append("f.run=?"); params.append(normalized)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    query = f"""
        WITH settled_ranked AS (
            SELECT f.forecast_id,f.fixture_id,f.issued_at_utc,f.engine,f.run,
                   f.probabilities_json,s.actual,s.settled_at_utc,s.source_id,
                   s.source_url,s.evidence_sha256,
                   ROW_NUMBER() OVER (
                       PARTITION BY f.fixture_id,f.engine,f.run
                       ORDER BY f.issued_at_utc DESC,f.forecast_id DESC
                   ) AS fixture_revision_rank
            FROM forecast_records f
            JOIN forecast_settlements s ON s.forecast_id=f.forecast_id
            {where}
        )
        SELECT forecast_id,issued_at_utc,engine,run,probabilities_json,
               actual,settled_at_utc,source_id,source_url,evidence_sha256
        FROM settled_ranked
        WHERE fixture_revision_rank=1
        ORDER BY issued_at_utc ASC LIMIT ?
    """
    params.append(limit)
    with _connect(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [{
        "forecast_id": row["forecast_id"],
        "issued_at_utc": row["issued_at_utc"],
        "engine": row["engine"],
        "run": row["run"],
        "probabilities": json.loads(row["probabilities_json"]),
        "actual": row["actual"],
        "settled_at_utc": row["settled_at_utc"],
        "settlement_source_id": row["source_id"],
        "settlement_source_url": row["source_url"],
        "settlement_evidence_sha256": row["evidence_sha256"],
    } for row in rows]


def archive_summary(db_path: str | None = None) -> dict:
    initialize_archive(db_path)
    with _connect(db_path) as conn:
        forecasts = conn.execute("SELECT COUNT(*) FROM forecast_records").fetchone()[0]
        settled = conn.execute("SELECT COUNT(*) FROM forecast_settlements").fetchone()[0]
        per_group = conn.execute("""
            SELECT f.engine,f.run,COUNT(*) AS forecasts,COUNT(DISTINCT CASE WHEN s.forecast_id IS NOT NULL THEN f.fixture_id END) AS settled
            FROM forecast_records f LEFT JOIN forecast_settlements s
              ON s.forecast_id=f.forecast_id
            GROUP BY f.engine,f.run ORDER BY f.engine,f.run
        """).fetchall()
    return {
        "status": "ARCHIVE_READY",
        "forecast_records": forecasts,
        "verified_settlements": settled,
        "unsettled_forecasts": forecasts - settled,
        "groups": [dict(row) for row in per_group],
        "minimum_per_engine_run_for_calibration": {"training": 30, "holdout": 10},
        "calibration_ready_groups": sum(1 for row in per_group if row["settled"] >= 40),
        "durability": (
            "PERSISTENT_STORAGE_DECLARED_BY_OPERATOR"
            if os.getenv("CONTRACT58321_ARCHIVE_DURABLE") == "1"
            else "NOT_GUARANTEED_UNTIL_DB_PATH_IS_ON_PERSISTENT_STORAGE"
        ),
    }
