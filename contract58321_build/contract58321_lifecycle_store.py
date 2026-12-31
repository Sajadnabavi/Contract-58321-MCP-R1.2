"""AMD331 durable, append-only PostgreSQL lifecycle state.

Process memory and caller-supplied attestations are never authoritative. Every
transition is committed under a row lock and recorded in an append-only event
ledger. Missing PostgreSQL configuration blocks the lifecycle.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from typing import Any, Mapping


class LifecycleStoreError(RuntimeError):
    pass


STAGES = (
    "RUN1_ACQUIRED",
    "RUN1_EXECUTED",
    "RUN1_FROZEN",
    "RUN1_POSTMORTEM_COMMITTED",
    "RUN2L_ACQUIRED",
    "RUN2L_EXECUTED",
    "RELEASED",
)
NEXT = {None: STAGES[0], **{STAGES[i]: STAGES[i + 1] for i in range(len(STAGES) - 1)}}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False, default=str)


def _sha(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _dsn() -> str:
    value = os.getenv("CONTRACT58321_LIFECYCLE_DATABASE_URL") or os.getenv(
        "CONTRACT58321_ARCHIVE_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not value:
        raise LifecycleStoreError("LIFECYCLE_BLOCKED_DURABLE_POSTGRES_URL_MISSING")
    return value


def _connect():
    try:
        import psycopg
    except ImportError as exc:
        raise LifecycleStoreError("LIFECYCLE_BLOCKED_PSYCOPG_NOT_INSTALLED") from exc
    return psycopg.connect(_dsn(), connect_timeout=8)


def _verify_freeze_attestation(fixture_id: str, freeze: Mapping[str, Any]) -> None:
    secret = os.getenv("CONTRACT58321_CALIBRATION_SIGNING_SECRET", "")
    if len(secret) < 32:
        raise LifecycleStoreError("RUN1_FREEZE_BLOCKED_CALIBRATION_SIGNING_SECRET_MISSING")
    required = ("selected_class", "execution_sha256", "calibration_artifact_sha256",
                "calibration_corpus_sha256", "server_attestation_hmac")
    if any(not isinstance(freeze.get(k), str) or not freeze[k] for k in required):
        raise LifecycleStoreError("RUN1_FREEZE_BLOCKED_SERVER_ATTESTATION_FIELDS_MISSING")
    for key in ("execution_sha256", "calibration_artifact_sha256",
                "calibration_corpus_sha256", "server_attestation_hmac"):
        value = freeze[key]
        if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
            raise LifecycleStoreError(f"RUN1_FREEZE_BLOCKED_INVALID_SHA256:{key}")
    signed = {
        "fixture_id": fixture_id,
        "selected_class": freeze["selected_class"],
        "execution_sha256": freeze["execution_sha256"],
        "calibration_artifact_sha256": freeze["calibration_artifact_sha256"],
        "calibration_corpus_sha256": freeze["calibration_corpus_sha256"],
    }
    expected = hmac.new(secret.encode("utf-8"), _canonical(signed).encode("utf-8"),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, freeze["server_attestation_hmac"]):
        raise LifecycleStoreError("RUN1_FREEZE_BLOCKED_SERVER_ATTESTATION_INVALID")


def initialize() -> dict:
    ddl = """
    CREATE TABLE IF NOT EXISTS contract58321_lifecycle_state (
      fixture_id TEXT PRIMARY KEY,
      stage TEXT NOT NULL,
      state_json JSONB NOT NULL,
      state_sha256 CHAR(64) NOT NULL,
      updated_at_utc TIMESTAMPTZ NOT NULL
    );
    CREATE TABLE IF NOT EXISTS contract58321_lifecycle_events (
      event_sha256 CHAR(64) PRIMARY KEY,
      fixture_id TEXT NOT NULL,
      previous_stage TEXT,
      next_stage TEXT NOT NULL,
      payload_json JSONB NOT NULL,
      payload_sha256 CHAR(64) NOT NULL,
      created_at_utc TIMESTAMPTZ NOT NULL
    );
    CREATE INDEX IF NOT EXISTS contract58321_lifecycle_events_fixture_idx
      ON contract58321_lifecycle_events(fixture_id, created_at_utc);
    """
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)
    except LifecycleStoreError:
        raise
    except Exception as exc:
        raise LifecycleStoreError("LIFECYCLE_POSTGRES_SCHEMA_INITIALIZATION_FAILED") from exc
    return {"status": "LIFECYCLE_POSTGRES_SCHEMA_READY"}


def _verify_idempotent_replay(*, fixture_id: str, next_stage: str,
                              body: Mapping[str, Any], current_state: Mapping[str, Any],
                              event_row: tuple | None, state_sha256: str) -> dict:
    """Accept only a byte-for-byte-equivalent retry of the already committed stage."""
    mapping = {
        "RUN1_ACQUIRED": ("run1_acquisition", "acquisition"),
        "RUN1_EXECUTED": ("run1_execution", "execution"),
        "RUN1_FROZEN": ("run1_freeze", "freeze"),
        "RUN1_POSTMORTEM_COMMITTED": ("run1_postmortem", "postmortem"),
        "RUN2L_ACQUIRED": ("run2l_acquisition", "acquisition"),
        "RUN2L_EXECUTED": ("run2l_execution", "execution"),
        "RELEASED": ("release", "release"),
    }
    if next_stage not in mapping:
        raise LifecycleStoreError("LIFECYCLE_REPLAY_UNKNOWN_STAGE")
    state_key, payload_key = mapping[next_stage]
    if (not event_row or len(event_row) < 2
            or not current_state.get(state_key)
            or _sha(current_state[state_key]) != _sha(body.get(payload_key))
            or current_state.get("last_event_sha256") != str(event_row[1]).strip()):
        raise LifecycleStoreError("LIFECYCLE_REPLAY_CONFLICT_OR_EVENT_MISSING")
    return {"status": "LIFECYCLE_IDEMPOTENT_REPLAY_VERIFIED",
            "fixture_id": fixture_id, "stage": next_stage,
            "state_sha256": state_sha256, "event_sha256": str(event_row[1]).strip()}


def validate_transition(current_stage: str | None, next_stage: str,
                        payload: Mapping[str, Any], current_state: Mapping[str, Any] | None = None) -> dict:
    if next_stage not in STAGES or NEXT.get(current_stage) != next_stage:
        raise LifecycleStoreError(f"INVALID_LIFECYCLE_TRANSITION:{current_stage}->{next_stage}")
    if not isinstance(payload, Mapping):
        raise LifecycleStoreError("lifecycle transition payload must be an object")
    state = dict(current_state or {})
    body = dict(payload)
    if next_stage == "RUN1_ACQUIRED":
        acquisition = body.get("acquisition")
        if not isinstance(acquisition, Mapping) or acquisition.get("run_label") != "RUN1":
            raise LifecycleStoreError("RUN1_ACQUIRED requires a completed RUN1-only acquisition object")
        if not acquisition.get("acquisition_id") or acquisition.get("sample_target_met") is not True:
            raise LifecycleStoreError("RUN1 acquisition requires a verified five-match target in both windows")
        counts = acquisition.get("sample_counts") or {}
        if set(counts) != {"run1_home_all_venue", "run1_away_all_venue"} or any(
            isinstance(v, bool) or not isinstance(v, int) or v < 5 for v in counts.values()
        ):
            raise LifecycleStoreError("RUN1 acquisition windows do not each contain five verified matches")
    elif next_stage == "RUN1_EXECUTED":
        execution = body.get("execution")
        if not isinstance(execution, Mapping) or execution.get("status") != "FOUR_ENGINES_SINGLE_RUN_EXECUTED":
            raise LifecycleStoreError("RUN1_EXECUTED requires server-returned four-engine single-run output")
        if execution.get("run_label") != "RUN1":
            raise LifecycleStoreError("RUN1 execution label mismatch")
        if execution.get("acquisition_id") != (state.get("run1_acquisition") or {}).get("acquisition_id"):
            raise LifecycleStoreError("RUN1 execution is not bound to the persisted acquisition")
    elif next_stage == "RUN1_FROZEN":
        freeze = body.get("freeze")
        if not isinstance(freeze, Mapping) or freeze.get("scientific_fusion_status") != "CALIBRATED_AND_CHRONOLOGICALLY_VALIDATED":
            raise LifecycleStoreError("Run1 freeze requires validated chronological Scientific Fusion")
        if freeze.get("selected_class") not in {"1", "X", "2"}:
            raise LifecycleStoreError("Run1 freeze requires a fused 1/X/2 selection")
        if freeze.get("execution_sha256") != _sha(state.get("run1_execution")):
            raise LifecycleStoreError("Run1 freeze hash does not match persisted Run1 execution")
        if freeze.get("fixture_id") != body.get("fixture_id"):
            raise LifecycleStoreError("Run1 freeze fixture identity mismatch")
        _verify_freeze_attestation(str(body.get("fixture_id")), freeze)
    elif next_stage == "RUN1_POSTMORTEM_COMMITTED":
        postmortem = body.get("postmortem")
        if not isinstance(postmortem, Mapping) or not postmortem.get("postmortem_id"):
            raise LifecycleStoreError("Run1 postmortem ID is required")
        hypotheses = postmortem.get("hypotheses")
        required = {
            "scoring_pathways", "conceding_pathways", "opponent_response",
            "lineups_availability", "player_roles_minutes", "home_away_context",
            "score_state_transitions", "set_pieces", "keeper_finishing_variance",
            "source_conflicts", "model_uncertainty",
        }
        seen = {x.get("domain") for x in hypotheses if isinstance(x, Mapping)} if isinstance(hypotheses, list) else set()
        if not required.issubset(seen):
            raise LifecycleStoreError("Run1 postmortem is missing mandatory failure-review domains")
        if any(x.get("status") not in {"EVIDENCED", "ESTIMATED", "REJECTED", "UNKNOWN"}
               for x in hypotheses if isinstance(x, Mapping)):
            raise LifecycleStoreError("Run1 postmortem contains an invalid domain status")
    elif next_stage == "RUN2L_ACQUIRED":
        acquisition = body.get("acquisition")
        if not isinstance(acquisition, Mapping) or acquisition.get("run_label") != "RUN2L":
            raise LifecycleStoreError("RUN2L acquisition object is required")
        if not acquisition.get("acquisition_id") or acquisition.get("sample_target_met") is not True:
            raise LifecycleStoreError("RUN2L acquisition requires a verified five-match target in both windows")
        counts = acquisition.get("sample_counts") or {}
        if set(counts) != {"run2l_home_home", "run2l_away_away"} or any(
            isinstance(v, bool) or not isinstance(v, int) or v < 5 for v in counts.values()
        ):
            raise LifecycleStoreError("RUN2L acquisition windows do not each contain five verified matches")
    elif next_stage == "RUN2L_EXECUTED":
        execution = body.get("execution")
        if not isinstance(execution, Mapping) or execution.get("status") != "FOUR_ENGINES_SINGLE_RUN_EXECUTED":
            raise LifecycleStoreError("RUN2L_EXECUTED requires four-engine single-run output")
        if execution.get("run_label") != "RUN2L":
            raise LifecycleStoreError("RUN2L execution label mismatch")
        if execution.get("acquisition_id") != (state.get("run2l_acquisition") or {}).get("acquisition_id"):
            raise LifecycleStoreError("RUN2L execution is not bound to persisted Run2L acquisition")
    elif next_stage == "RELEASED":
        release = body.get("release")
        if not isinstance(release, Mapping) or release.get("all_release_gates_passed") is not True:
            raise LifecycleStoreError("release requires explicit success of every mandatory release gate")
        if release.get("scientific_fusion_status") != "CALIBRATED_AND_CHRONOLOGICALLY_VALIDATED":
            raise LifecycleStoreError("release requires validated Scientific Fusion")
    return {"previous_stage": current_stage, "next_stage": next_stage,
            "payload_sha256": _sha(body), "event_sha256": _sha({
                "fixture_id": body.get("fixture_id"), "previous_stage": current_stage,
                "next_stage": next_stage, "payload_sha256": _sha(body)})}


def load_state(fixture_id: str) -> dict | None:
    if not isinstance(fixture_id, str) or not fixture_id.strip():
        raise LifecycleStoreError("fixture_id is required")
    initialize()
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT stage,state_json,state_sha256 FROM contract58321_lifecycle_state WHERE fixture_id=%s",
                            (fixture_id,))
                row = cur.fetchone()
    except Exception as exc:
        raise LifecycleStoreError("LIFECYCLE_STATE_READ_FAILED") from exc
    if not row:
        return None
    state = row[1] if isinstance(row[1], dict) else json.loads(row[1])
    if _sha(state) != row[2].strip():
        raise LifecycleStoreError("LIFECYCLE_STATE_HASH_MISMATCH")
    return {"fixture_id": fixture_id, "stage": row[0], "state": state,
            "state_sha256": row[2].strip()}


def commit_stage(fixture_id: str, next_stage: str, payload: Mapping[str, Any]) -> dict:
    if not isinstance(fixture_id, str) or not fixture_id.strip():
        raise LifecycleStoreError("fixture_id is required")
    if not isinstance(payload, Mapping):
        raise LifecycleStoreError("payload must be an object")
    initialize()
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (fixture_id,))
                cur.execute("SELECT stage,state_json,state_sha256 FROM contract58321_lifecycle_state WHERE fixture_id=%s FOR UPDATE",
                            (fixture_id,))
                row = cur.fetchone()
                current_stage = row[0] if row else None
                current_state = (row[1] if isinstance(row[1], dict) else json.loads(row[1])) if row else {}
                if row and _sha(current_state) != row[2].strip():
                    raise LifecycleStoreError("LIFECYCLE_STATE_HASH_MISMATCH")
                body = dict(payload)
                if body.get("fixture_id") not in (None, fixture_id):
                    raise LifecycleStoreError("payload fixture_id does not match lifecycle key")
                body["fixture_id"] = fixture_id

                # Network retries may arrive after the original transaction committed
                # but before the caller received its response. Treat an exact replay
                # as success; never append a duplicate event or mutate an advanced state.
                if current_stage == next_stage:
                    replay_payload_sha = _sha(body)
                    cur.execute("""SELECT previous_stage,event_sha256 FROM contract58321_lifecycle_events
                        WHERE fixture_id=%s AND next_stage=%s AND payload_sha256=%s""",
                        (fixture_id, next_stage, replay_payload_sha))
                    replay = cur.fetchone()
                    return _verify_idempotent_replay(
                        fixture_id=fixture_id, next_stage=next_stage, body=body,
                        current_state=current_state, event_row=replay,
                        state_sha256=row[2].strip())

                transition = validate_transition(current_stage, next_stage, body, current_state)
                state_mapping = {
                    "RUN1_ACQUIRED": ("run1_acquisition", "acquisition"),
                    "RUN1_EXECUTED": ("run1_execution", "execution"),
                    "RUN1_FROZEN": ("run1_freeze", "freeze"),
                    "RUN1_POSTMORTEM_COMMITTED": ("run1_postmortem", "postmortem"),
                    "RUN2L_ACQUIRED": ("run2l_acquisition", "acquisition"),
                    "RUN2L_EXECUTED": ("run2l_execution", "execution"),
                    "RELEASED": ("release", "release"),
                }
                state_key, payload_key = state_mapping[next_stage]
                new_state = {**current_state, state_key: dict(body[payload_key])}
                # Store canonical, auditable state and immutable transition event.
                new_state["last_event_sha256"] = transition["event_sha256"]
                state_hash = _sha(new_state)
                cur.execute("""INSERT INTO contract58321_lifecycle_events
                    (event_sha256,fixture_id,previous_stage,next_stage,payload_json,payload_sha256,created_at_utc)
                    VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s)""",
                    (transition["event_sha256"], fixture_id, current_stage, next_stage,
                     _canonical(dict(payload)), transition["payload_sha256"], datetime.now(timezone.utc)))
                cur.execute("""INSERT INTO contract58321_lifecycle_state
                    (fixture_id,stage,state_json,state_sha256,updated_at_utc)
                    VALUES (%s,%s,%s::jsonb,%s,%s)
                    ON CONFLICT (fixture_id) DO UPDATE SET stage=EXCLUDED.stage,
                    state_json=EXCLUDED.state_json,state_sha256=EXCLUDED.state_sha256,
                    updated_at_utc=EXCLUDED.updated_at_utc""",
                    (fixture_id, next_stage, _canonical(new_state), state_hash, datetime.now(timezone.utc)))
                cur.execute("SELECT stage,state_sha256 FROM contract58321_lifecycle_state WHERE fixture_id=%s", (fixture_id,))
                verified = cur.fetchone()
                if not verified or verified[0] != next_stage or verified[1].strip() != state_hash:
                    raise LifecycleStoreError("LIFECYCLE_COMMIT_READBACK_MISMATCH")
    except LifecycleStoreError:
        raise
    except Exception as exc:
        raise LifecycleStoreError("LIFECYCLE_STAGE_COMMIT_FAILED") from exc
    return {"status": "LIFECYCLE_STAGE_COMMITTED_AND_READ_AFTER_WRITE",
            "fixture_id": fixture_id, "stage": next_stage,
            "state_sha256": state_hash, "event_sha256": transition["event_sha256"]}


def history(fixture_id: str) -> list[dict]:
    initialize()
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("""SELECT previous_stage,next_stage,payload_sha256,event_sha256,created_at_utc
                    FROM contract58321_lifecycle_events WHERE fixture_id=%s ORDER BY created_at_utc,event_sha256""",
                    (fixture_id,))
                rows = cur.fetchall()
    except Exception as exc:
        raise LifecycleStoreError("LIFECYCLE_HISTORY_READ_FAILED") from exc
    return [{"previous_stage": r[0], "next_stage": r[1], "payload_sha256": r[2].strip(),
             "event_sha256": r[3].strip(), "created_at_utc": r[4].isoformat()} for r in rows]
