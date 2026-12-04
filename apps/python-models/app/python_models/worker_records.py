# Entity: Worker Records
# Relationship: Provisions worker tables, appends exact result versions and enforces the saved roster for original and subject-index reads.

import hashlib
import json
from uuid import UUID, uuid4

from psycopg import Error as PostgresError, sql
from psycopg.rows import dict_row

from app.application_tool_error import ApplicationToolError
from app.builder_worker_policy import PROTECTED_SYSTEM_CARD_IDS, PROTECTED_SYSTEM_PROFILES
from app.python_models.postgres import connect_postgres
from app.python_models.saved_card_contract import CardDomainError, card_is_enabled, card_runtime, is_magnetic_runtime


# These saved identities already own compatible records in their domain tables.
_TRADING = {
    ("card_13fba035c83b4823", "signal-analyst"): ("analyst", "trading_forecasts"),
    ("card_assist_gjt2ed", "agent-gjt2ed"): ("designer", "trading_proposals"),
    ("card_bear_f4262e1a", "bear"): ("hedger", "trading_proposals"),
    ("card_da2591b04e8e41e7", "quant-analyst"): ("quant", "trading_assessments"),
    ("card_trading_workbench", "trading"): ("trader", "trading_lifecycle_runs"),
}
_SCHEMA = "ag_catalog"
_RECORD_ID_COLUMNS = {"worker": ("record_id", "version", "workflow_id"), "analyst": ("forecast_id",),
    "designer": ("proposal_id", "work_stage", "workflow_id"), "hedger": ("proposal_id", "work_stage", "workflow_id"),
    "quant": ("assessment_id", "workflow_id"), "trader": ("lifecycle_run_id", "workflow_id")}


def eligible_workers(nodes, edges):
    cards = {node["id"]: card_runtime(node) for node in nodes if card_is_enabled(node)}
    magnetic = {card for card, runtime in cards.items() if is_magnetic_runtime(runtime)}
    workers = {}
    for edge in edges:
        if edge.get("edgeType") != "magentic_option" or edge.get("enabled") is False:
            continue
        a, b = edge["source"], edge["target"]
        if (a in magnetic) == (b in magnetic):
            continue
        master, worker = (a, b) if a in magnetic else (b, a)
        runtime = cards.get(worker, {})
        profile = runtime.get("profile")
        if (worker not in PROTECTED_SYSTEM_CARD_IDS and profile not in PROTECTED_SYSTEM_PROFILES
                and profile and runtime.get("kind") == "hermes" and runtime.get("mode") == "delegate"):
            workers[worker] = (master, profile)
    return workers


def _physical_name(project, deck, card):
    identity = json.dumps([project, deck, card], separators=(",", ":")).encode()
    return "worker_" + hashlib.sha256(identity).hexdigest()[:40]


def _provision(cursor, table, project, deck, card):
    relation = sql.Identifier(_SCHEMA, table)
    cursor.execute(sql.SQL("""CREATE TABLE IF NOT EXISTS {} (
      record_id UUID NOT NULL, version INTEGER NOT NULL CHECK (version > 0),
      project_id UUID NOT NULL CHECK (project_id = {}::uuid),
      deck_id TEXT NOT NULL CHECK (deck_id = {}),
      card_id TEXT NOT NULL CHECK (card_id = {}),
      card_revision_id UUID NOT NULL,
      workflow_id UUID NOT NULL, record_type TEXT NOT NULL CHECK (length(record_type) BETWEEN 1 AND 80),
      status TEXT NOT NULL CHECK (status IN ('working', 'completed', 'failed')),
      source_card_id TEXT, source_record_id UUID, source_version INTEGER,
      source_execution JSONB NOT NULL CHECK (jsonb_typeof(source_execution) = 'object'),
      payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object' AND octet_length(payload::text) <= 32768),
      operation_key TEXT NOT NULL UNIQUE,
      created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      PRIMARY KEY (record_id, version),
      CHECK ((source_card_id IS NULL AND source_record_id IS NULL AND source_version IS NULL)
          OR (source_card_id IS NOT NULL AND source_record_id IS NOT NULL AND source_version IS NOT NULL AND source_version > 0))
    )""").format(relation, sql.Literal(project), sql.Literal(deck), sql.Literal(card)))
    cursor.execute(sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {} (workflow_id, updated_at DESC)")
                   .format(sql.Identifier(table + "_workflow"), relation))


def sync_worker_tables(cursor, project, deck, nodes, edges):
    """Run inside the existing save transaction, with the deck's write lock held."""
    workers = eligible_workers(nodes, edges)
    cursor.execute("""SELECT card_id, table_name::text, storage_kind, magnetic_card_id, active
        FROM ag_catalog.worker_work_ownership WHERE project_id=%s AND deck_id=%s""", (project, deck))
    saved = {row["card_id"]: row for row in cursor.fetchall()}
    for card, (master, profile) in workers.items():
        kind, table = _TRADING.get((card, profile), ("worker", _physical_name(project, deck, card)))
        previous = saved.get(card)
        if previous and (previous["table_name"], previous["storage_kind"]) != (table, kind):
            raise CardDomainError("worker_storage_identity_conflict")
        if kind == "worker" and previous is None:
            _provision(cursor, table, project, deck, card)
        fields = ["project_id", "deck_id", "card_id", *_RECORD_ID_COLUMNS[kind]]
        cursor.execute("""SELECT count(*)=%s AS ready FROM pg_catalog.pg_attribute a
            JOIN pg_catalog.pg_class t ON t.oid=a.attrelid AND t.relkind IN ('r','p')
            WHERE t.oid=to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped AND a.attname=ANY(%s::name[])""",
            (len(fields), f"{_SCHEMA}.{table}", fields))
        if not cursor.fetchone()["ready"]:
            raise CardDomainError("worker_storage_unavailable")
        if previous is None or previous["magnetic_card_id"] != master or not previous["active"]:
            cursor.execute("""INSERT INTO ag_catalog.worker_work_ownership
                (project_id,deck_id,card_id,magnetic_card_id,table_name,storage_kind,schema_version)
                VALUES (%s,%s,%s,%s,%s,%s,1) ON CONFLICT (project_id,deck_id,card_id)
                DO UPDATE SET active=true, magnetic_card_id=EXCLUDED.magnetic_card_id""",
                (project, deck, card, master, table, kind))
    disconnected = [card for card, row in saved.items() if row["active"] and card not in workers]
    if disconnected:
        cursor.execute("""UPDATE ag_catalog.worker_work_ownership SET active=false
            WHERE project_id=%s AND deck_id=%s AND card_id=ANY(%s)""", (project, deck, disconnected))


def _ownership(cursor, project, deck, card, *, operation=None, magnetic=None):
    cursor.execute("""SELECT w.table_name::text, w.storage_kind, w.magnetic_card_id, w.active,
            r.runtime_profile, r.revision_id
        FROM ag_catalog.worker_work_ownership w
        JOIN ag_catalog.agent_cards c USING (project_id,deck_id,card_id)
        JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
        WHERE w.project_id=%s AND w.deck_id=%s AND w.card_id=%s
          AND (%s::text IS NULL OR w.magnetic_card_id=%s)
          AND (%s::text IS NULL OR
            (w.active AND r.enabled AND r.runtime_kind='hermes' AND r.runtime_mode='delegate'
             AND EXISTS (SELECT 1 FROM ag_catalog.deck_card_memberships m WHERE m.project_id=w.project_id
                         AND m.deck_id=w.deck_id AND m.card_id=w.card_id)
             AND EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants g WHERE g.revision_id=r.revision_id
                         AND g.grant_kind='tool' AND g.grant_id=%s)))""",
        (project, deck, card, magnetic, magnetic, operation, operation))
    owner = cursor.fetchone()
    if not owner:
        raise ApplicationToolError("worker_storage_scope_unavailable")
    return owner


def _relation(owner, project, deck, card):
    expected = _physical_name(project, deck, card)
    if owner["storage_kind"] != "worker" or owner["table_name"] != expected:
        raise ApplicationToolError("use_the_saved_worker_domain_tool")
    return sql.Identifier(_SCHEMA, expected)


def _id(value):
    try:
        return str(UUID(value))
    except (TypeError, ValueError, AttributeError):
        raise ApplicationToolError("worker_record_identity_invalid") from None


def _record(cursor, relation, record, version=None):
    cursor.execute(sql.SQL("""SELECT record_id,version,card_id,card_revision_id,workflow_id,record_type,status,
        source_card_id,source_record_id,source_version,source_execution,payload,created_at,updated_at
        FROM {} WHERE record_id=%s AND (%s::integer IS NULL OR version=%s) ORDER BY version DESC LIMIT 1""")
        .format(relation), (_id(record), version, version))
    row = cursor.fetchone()
    if row is None:
        raise ApplicationToolError("worker_record_not_found")
    return row


def read_worker_record(project, deck, card, record, *, owner_card=None, version=None):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        caller = _ownership(cursor, project, deck, card, operation="worker.read")
        owner_card = owner_card or card
        owner = _ownership(cursor, project, deck, owner_card, magnetic=caller["magnetic_card_id"])
        return _record(cursor, _relation(owner, project, deck, owner_card), record, version)


def write_worker_record(project, deck, card, execution, workflow, record_type, status, payload, *,
                        record=None, previous_version=None, source_card=None, source_record=None, source_version=None,
                        subject=None):
    workflow = _id(workflow)
    if not isinstance(record_type, str) or not record_type.strip() or len(record_type) > 80:
        raise ApplicationToolError("worker_record_type_invalid")
    if not isinstance(payload, dict) or status not in {"working", "completed", "failed"}:
        raise ApplicationToolError("worker_record_payload_invalid")
    if (bool(record) != bool(previous_version) or bool(source_card) != bool(source_record)
            or bool(source_record) != bool(source_version)
            or any(type(value) is not int or value < 1 for value in (previous_version, source_version) if value is not None)):
        raise ApplicationToolError("worker_record_lineage_invalid")
    if source_record:
        source_record = _id(source_record)
    try:
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        raise ApplicationToolError("worker_record_payload_invalid") from None
    if len(body.encode()) > 32768:
        raise ApplicationToolError("worker_record_payload_too_large")
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        owner = _ownership(cursor, project, deck, card, operation="worker.write")
        table = _relation(owner, project, deck, card)
        if (not isinstance(execution, dict) or execution.get("runtime") != "hermes"
                or execution.get("profile") != owner["runtime_profile"]
                or not all(execution.get(key) for key in ("sessionId", "turnId", "toolCallId"))):
            raise ApplicationToolError("worker_execution_reference_invalid")
        from .worker_artifacts import index_worker_version, subject_members, version_subjects
        members = subject_members(project, subject) if subject is not None else []
        operation_key = hashlib.sha256(json.dumps(execution, sort_keys=True).encode()).hexdigest()
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (owner["table_name"],))
        cursor.execute(sql.SQL("SELECT record_id,version FROM {} WHERE operation_key=%s").format(table), (operation_key,))
        prior = cursor.fetchone()
        if prior:
            saved = _record(cursor, table, str(prior["record_id"]), prior["version"])
            if (str(saved["workflow_id"]) != workflow or saved["payload"] != payload or saved["status"] != status
                    or saved["record_type"] != record_type or (record and str(saved["record_id"]) != _id(record))
                    or saved["source_card_id"] != source_card
                    or saved["source_version"] != source_version
                    or saved["version"] != (previous_version or 0) + 1
                    or (str(saved["source_record_id"]) if saved["source_record_id"] else None) != source_record):
                raise ApplicationToolError("worker_record_retry_conflict")
            if subject:
                indexed = version_subjects(cursor, project, deck, card, saved)
                if not any(member in indexed for member in members):
                    raise ApplicationToolError("worker_record_retry_conflict")
            return saved
        created_at = None
        if record:
            latest = _record(cursor, table, record)
            if (latest["version"] != previous_version or str(latest["workflow_id"]) != workflow
                    or latest["record_type"] != record_type):
                raise ApplicationToolError("worker_record_revision_conflict")
            created_at = latest["created_at"]
        if source_record:
            source = _ownership(cursor, project, deck, source_card, magnetic=owner["magnetic_card_id"])
            upstream = _record(cursor, _relation(source, project, deck, source_card), source_record, source_version)
            if str(upstream["workflow_id"]) != workflow:
                raise ApplicationToolError("worker_record_source_workflow_mismatch")
            source_version = upstream["version"]
        identifier, version = _id(record) if record else str(uuid4()), (previous_version or 0) + 1
        cursor.execute(sql.SQL("""INSERT INTO {} (record_id,version,project_id,deck_id,card_id,card_revision_id,
            workflow_id,record_type,status,source_card_id,source_record_id,source_version,source_execution,
            payload,operation_key,created_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,COALESCE(%s,NOW()))""").format(table),
            (identifier,version,project,deck,card,owner["revision_id"],workflow,record_type,status,source_card,
             source_record,source_version,json.dumps(execution),body,operation_key,created_at))
        saved = _record(cursor, table, identifier, version)
        try:
            with connection.transaction():
                index_worker_version(cursor, project, deck, card, saved, subject)
        except (PostgresError, ApplicationToolError):
            if subject is not None:
                raise
            saved["indexStatus"] = "unavailable"
        return saved


def worker_work_page(project, deck, *, subject=None, card=None, offset=0, limit=12, reader=None):
    from .worker_artifacts import indexed_versions, subject_members
    if bool(card) == bool(subject) or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 40:
        raise ApplicationToolError("worker_work_page_invalid")
    with connect_postgres(autocommit=False) as conn, conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        roster = None
        if reader:
            caller = _ownership(cursor, project, deck, reader, operation="worker.read")
            cursor.execute("""SELECT card_id FROM ag_catalog.worker_work_ownership
                WHERE project_id=%s AND deck_id=%s AND magnetic_card_id=%s AND storage_kind='worker'""",
                (project, deck, caller["magnetic_card_id"]))
            roster = [row["card_id"] for row in cursor.fetchall()]
            if not roster:
                return {"records": [], "nextOffset": None}
        members = subject_members(project, subject) if subject else []
        rows = indexed_versions(cursor, project, deck, members, offset, limit + 1, card=card, roster=roster)
        return {"records": rows[:limit], "nextOffset": offset + limit if len(rows) > limit else None}


def inspect_worker_version(project, deck, card, record, version):
    """HTTP callers establish Project ownership before using this reader."""
    if type(version) is not int or version < 1:
        raise ApplicationToolError("worker_record_version_invalid")
    with connect_postgres(autocommit=False) as conn, conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        table = _relation(_ownership(cursor, project, deck, card), project, deck, card)
        return _record(cursor, table, record, version)
