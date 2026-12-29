"""Append-only forecast/settlement archive with PostgreSQL durability verification."""
from __future__ import annotations
import hashlib, json, os
from datetime import datetime, timezone
from typing import Any, Mapping


class ArchiveError(RuntimeError): pass


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False, default=str)


def _dsn() -> str:
    value=os.getenv("CONTRACT58321_ARCHIVE_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not value: raise ArchiveError("DURABLE_ARCHIVE_BLOCKED_DATABASE_URL_MISSING")
    return value


def _connect():
    try:
        import psycopg
    except ImportError as exc:
        raise ArchiveError("DURABLE_ARCHIVE_BLOCKED_PSYcopg_NOT_INSTALLED") from exc
    return psycopg.connect(_dsn(), connect_timeout=8)


def initialize() -> dict[str, Any]:
    ddl = """
    CREATE TABLE IF NOT EXISTS contract58321_forecasts (
      forecast_id TEXT PRIMARY KEY, created_at_utc TIMESTAMPTZ NOT NULL,
      fixture JSONB NOT NULL, run1 JSONB NOT NULL, run2l JSONB NOT NULL,
      manifest_sha256 CHAR(64) NOT NULL, payload_sha256 CHAR(64) NOT NULL
    );
    CREATE TABLE IF NOT EXISTS contract58321_settlements (
      forecast_id TEXT PRIMARY KEY REFERENCES contract58321_forecasts(forecast_id),
      settled_at_utc TIMESTAMPTZ NOT NULL, actual_home_goals INTEGER NOT NULL,
      actual_away_goals INTEGER NOT NULL, actual_class TEXT NOT NULL,
      settlement_sha256 CHAR(64) NOT NULL
    );
    CREATE TABLE IF NOT EXISTS contract58321_archive_probes (
      probe_id TEXT PRIMARY KEY, created_at_utc TIMESTAMPTZ NOT NULL
    );
    """
    with _connect() as conn:
        with conn.cursor() as cur: cur.execute(ddl)
    return {"status":"ARCHIVE_SCHEMA_READY","backend":"POSTGRESQL"}


def write_forecast(forecast_id: str, fixture: Mapping[str, Any], run1: Mapping[str, Any],
                   run2l: Mapping[str, Any], manifest: Mapping[str, Any]) -> dict[str, Any]:
    if not forecast_id or not isinstance(fixture,Mapping) or not isinstance(run1,Mapping) or not isinstance(run2l,Mapping) or not isinstance(manifest,Mapping):
        raise ArchiveError("forecast ID and complete fixture/run/manifest objects required")
    payload={"fixture":fixture,"run1":run1,"run2l":run2l}
    payload_hash=hashlib.sha256(_canonical(payload).encode()).hexdigest()
    manifest_hash=hashlib.sha256(_canonical(manifest).encode()).hexdigest()
    initialize()
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("""INSERT INTO contract58321_forecasts
                    (forecast_id,created_at_utc,fixture,run1,run2l,manifest_sha256,payload_sha256)
                    VALUES (%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s)
                    ON CONFLICT (forecast_id) DO NOTHING""",
                    (forecast_id,datetime.now(timezone.utc),_canonical(fixture),_canonical(run1),
                     _canonical(run2l),manifest_hash,payload_hash))
                cur.execute("SELECT payload_sha256,manifest_sha256 FROM contract58321_forecasts WHERE forecast_id=%s",(forecast_id,))
                row=cur.fetchone()
                if not row or row[0].strip()!=payload_hash or row[1].strip()!=manifest_hash:
                    raise ArchiveError("forecast ID collision or immutable archive mismatch")
    except ArchiveError: raise
    except Exception as exc: raise ArchiveError("forecast archive write/read verification failed") from exc
    return {"status":"FORECAST_ARCHIVED_AND_READ_BACK","forecast_id":forecast_id,
            "payload_sha256":payload_hash,"manifest_sha256":manifest_hash,"backend":"POSTGRESQL"}


def settle_forecast(forecast_id: str, home_goals: int, away_goals: int) -> dict[str, Any]:
    if any(isinstance(x,bool) or not isinstance(x,int) or x<0 for x in (home_goals,away_goals)):
        raise ArchiveError("settlement scores must be non-negative integers")
    actual="1" if home_goals>away_goals else "2" if home_goals<away_goals else "X"
    body={"forecast_id":forecast_id,"home_goals":home_goals,"away_goals":away_goals,"actual_class":actual}
    digest=hashlib.sha256(_canonical(body).encode()).hexdigest()
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("""INSERT INTO contract58321_settlements
                    (forecast_id,settled_at_utc,actual_home_goals,actual_away_goals,actual_class,settlement_sha256)
                    VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (forecast_id) DO NOTHING""",
                    (forecast_id,datetime.now(timezone.utc),home_goals,away_goals,actual,digest))
                cur.execute("SELECT settlement_sha256 FROM contract58321_settlements WHERE forecast_id=%s",(forecast_id,))
                row=cur.fetchone()
                if not row or row[0].strip()!=digest:
                    raise ArchiveError("settlement is immutable; conflicting repeat settlement rejected")
    except ArchiveError: raise
    except Exception as exc: raise ArchiveError("settlement write/read verification failed") from exc
    return {"status":"SETTLEMENT_ARCHIVED_AND_READ_BACK","forecast_id":forecast_id,
            "actual_class":actual,"settlement_sha256":digest,"backend":"POSTGRESQL"}


def durability_probe() -> dict[str, Any]:
    """Read-after-write on two independent connections; deployment restart needs external probe."""
    initialize()
    probe_id="probe-"+hashlib.sha256(os.urandom(32)).hexdigest()[:20]
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO contract58321_archive_probes(probe_id,created_at_utc) VALUES (%s,%s)",
                        (probe_id,datetime.now(timezone.utc)))
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT probe_id FROM contract58321_archive_probes WHERE probe_id=%s",(probe_id,))
            found=cur.fetchone()
    if not found: raise ArchiveError("cross-connection archive read-back failed")
    return {"status":"CROSS_CONNECTION_READBACK_VERIFIED","probe_id":probe_id,
            "restart_survival":"NOT_PROVEN_UNTIL_EXTERNAL_RESTART_CHECK"}


def _add_probe_table():
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS contract58321_archive_probes
                (probe_id TEXT PRIMARY KEY, created_at_utc TIMESTAMPTZ NOT NULL)""")
