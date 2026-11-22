# Entity: AgentGraph
# Relationship: Projects authenticated Hermes delivery and task observations into the existing Run and Card relationships.
"""Passive, Project-scoped projection of Hermes execution metadata."""

from datetime import datetime, timezone
from hashlib import sha256
import re
from typing import Any

from psycopg.rows import dict_row

from app.python_models import agentgraph_query, saved_cards
from app.python_models.agentgraph_topology import connected_agent_targets
from app.python_models.postgres import connect_postgres
from app.python_models.saved_card_contract import CardDomainError


_PROFILE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_DELIVERY = re.compile(r"[a-f0-9]{64}")
_REF = re.compile(r"[A-Za-z0-9_.:-]{1,180}")
_TASK = re.compile(r"t_[a-f0-9]{8}")
_DECK = "deck_builder"
_ASSIGNMENT = """
MATCH (source:Card {projectId: $projectId, deckId: $deckId, cardId: $sender})
MATCH (target:Card {projectId: $projectId, deckId: $deckId, cardId: $recipient})
MERGE (run:Run {projectId: $projectId, deckId: $deckId, runId: $runId})
SET run.state = $state, run.correlationId = $deliveryId,
    run.conversationId = coalesce($sourceSession, run.conversationId, $session),
    run.hermesRunId = coalesce($admission, run.hermesRunId),
    run.hermesDeliveryId = $deliveryId,
    run.hermesTargetSessionId = coalesce($session, run.hermesTargetSessionId),
    run.hermesRootId = coalesce($rootTaskId, run.hermesRootId),
    run.acceptedAt = coalesce(run.acceptedAt, $acceptedAt), run.finishedAt = $finishedAt,
    run.acceptedAtSource = coalesce(run.acceptedAtSource, $acceptedAtSource),
    run.finishedAtSource = coalesce(run.finishedAtSource, $finishedAtSource)
MERGE (run)-[:EXECUTED_BY]->(target)
MERGE (source)-[edge:ASSIGNED_TO {runId: $runId}]->(target)
SET edge.deliveryId = $deliveryId,
    edge.sourceSessionId = coalesce($sourceSession, edge.sourceSessionId),
    edge.sourceToolCallId = coalesce($toolCall, edge.sourceToolCallId),
    edge.targetSessionId = coalesce($session, edge.targetSessionId),
    edge.targetAdmissionId = coalesce($admission, edge.targetAdmissionId)
RETURN run.runId AS id
"""


def _ref(value: Any, pattern: re.Pattern[str], name: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise CardDomainError(f"invalid_hermes_observation_{name}")
    return value


def _lock_native_root(cursor: Any, scope: dict[str, Any]) -> None:
    identity = f"{scope['projectId']}\0{_DECK}\0{scope['rootTaskId']}"
    cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (sha256(identity.encode()).hexdigest(),))


def _link_native_root(cursor: Any, scope: dict[str, Any]) -> None:
    agentgraph_query.execute_fixed_agentgraph_query(cursor, """
        MATCH (delivery:Run {projectId: $projectId, deckId: $deckId, hermesRootId: $rootTaskId})
          -[:EXECUTED_BY]->(card:Card)
        MATCH (root:Run {projectId: $projectId, deckId: $deckId, hermesTaskId: $rootTaskId})
          -[:EXECUTED_BY]->(card)
        WHERE delivery.hermesDeliveryId IS NOT NULL
          AND root.conversationId = delivery.hermesTargetSessionId
        MERGE (delivery)-[:CHILD_RUN]->(root)
        RETURN root.runId AS id
        """, scope, "id agtype")


def _kanban_delivery_project(cursor: Any, root_task: str, root_session: str) -> str:
    rows = agentgraph_query.execute_fixed_agentgraph_query(cursor, """
        MATCH (delivery:Run {deckId: $deckId, hermesRootId: $rootTaskId})
        WHERE delivery.hermesDeliveryId IS NOT NULL
          AND delivery.state = 'completed'
          AND delivery.hermesTargetSessionId = $rootSessionId
        RETURN DISTINCT delivery.projectId AS project
        LIMIT 2
        """, {"deckId": _DECK, "rootTaskId": root_task, "rootSessionId": root_session}, "project agtype")
    if not rows:
        raise CardDomainError("hermes_task_root_delivery_pending")
    if len(rows) != 1:
        raise CardDomainError("hermes_task_root_project_ambiguous")
    return _ref(rows[0].get("project"), _REF, "project")


def observe_bot_delivery(payload: dict[str, Any]) -> dict[str, Any]:
    project_ref = _ref(payload.get("projectId"), _REF, "project")
    delivery = _ref(payload.get("deliveryId"), _DELIVERY, "delivery")
    sender = _ref(payload.get("senderProfile"), _PROFILE, "sender")
    recipient = _ref(payload.get("targetProfile"), _PROFILE, "target")
    state = payload.get("state")
    if state == "pending":
        source_session = _ref(payload.get("sourceSessionId"), _REF, "source_session")
        tool_call = _ref(payload.get("toolCallId"), _REF, "tool_call")
        session = admission = None
    elif state in ("completed", "failed", "cancelled"):
        session = _ref(payload.get("sessionId"), _REF, "session")
        admission = _ref(payload.get("admissionId"), _REF, "admission")
        source_session = tool_call = None
    else:
        raise CardDomainError("invalid_hermes_observation_state")
    accepted = _native_time(payload["acceptedAt"]) if payload.get("acceptedAt") is not None else None
    finished = _native_time(payload["finishedAt"]) if payload.get("finishedAt") is not None else None
    if finished and (state == "pending" or (accepted and finished < accepted)):
        raise CardDomainError("invalid_hermes_delivery_time_order")
    root_task = _ref(payload["rootTaskId"], _TASK, "task") if state == "completed" and payload.get("rootTaskId") else None

    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("LOAD 'age'")
        cursor.execute("SET LOCAL search_path=ag_catalog,public")
        deck = saved_cards.load_saved_deck_with_cursor(cursor, project_ref, _DECK, include_internal=True)
        project = deck["projectId"]
        cards = {node["id"]: node for node in deck["deck"]["nodes"] if node.get("enabled") is not False}
        senders = [card for card in cards.values() if (card.get("runtime") or {}).get("profile") == sender
                   and card["runtime"].get("kind") == "hermes"]
        if len(senders) != 1:
            raise CardDomainError("hermes_observation_sender_unavailable")
        sender_id = senders[0]["id"]
        # Hermes already authorized this local delivery against the sender's
        # published Bot roster. The graph only resolves both saved identities.
        matches = [card for card in cards.values() if (card.get("runtime") or {}).get("profile") == recipient
                   and card["runtime"].get("kind") == "hermes"]
        if len(matches) != 1 or not matches[0].get("_cardRevisionId"):
            raise CardDomainError("hermes_observation_target_unavailable")
        target = matches[0]
        run_id = "hermes-delivery:" + sha256(f"{project}\0{_DECK}\0{delivery}".encode()).hexdigest()
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (run_id,))
        scope = {"projectId": project, "deckId": _DECK, "runId": run_id, "deliveryId": delivery,
                 "sender": sender_id, "recipient": target["id"], "rootTaskId": root_task}
        if state != "pending" and not agentgraph_query.execute_fixed_agentgraph_query(cursor, """
            MATCH (source:Card {projectId: $projectId, deckId: $deckId, cardId: $sender})
              -[edge:ASSIGNED_TO {runId: $runId, deliveryId: $deliveryId}]->
              (target:Card {projectId: $projectId, deckId: $deckId, cardId: $recipient})
            WHERE edge.sourceToolCallId IS NOT NULL
            RETURN edge.runId AS id
            """, scope, "id agtype"):
            return {"ok": True, "runId": run_id, "state": "unlinked"}
        if root_task:
            _lock_native_root(cursor, scope)
        cursor.execute("""
            INSERT INTO ag_catalog.agent_runs AS current
                (run_id, project_id, deck_id, target_card_revision_id, runtime_kind, runtime_mode, correlation_id,
                 hermes_session_ref, provider_turn_ref, state, finished_at)
            VALUES (%s, %s, %s, %s, 'hermes', %s, %s, %s, %s, %s, %s)
            ON CONFLICT (run_id) DO UPDATE SET
                state = CASE WHEN current.state IN ('pending', 'running') THEN EXCLUDED.state ELSE current.state END,
                hermes_session_ref = COALESCE(current.hermes_session_ref, EXCLUDED.hermes_session_ref),
                provider_turn_ref = COALESCE(current.provider_turn_ref, EXCLUDED.provider_turn_ref),
                finished_at = COALESCE(current.finished_at, EXCLUDED.finished_at)
            RETURNING state, finished_at, hermes_session_ref, provider_turn_ref
            """, (run_id, project, _DECK, target["_cardRevisionId"], target["runtime"]["mode"],
                   run_id, session, admission, state, finished))
        run = cursor.fetchone()
        records = agentgraph_query.execute_fixed_agentgraph_query(cursor, _ASSIGNMENT, {
            **scope, "state": run["state"],
            "sourceSession": source_session, "toolCall": tool_call,
            "session": run["hermes_session_ref"], "admission": run["provider_turn_ref"],
            "acceptedAt": accepted.isoformat() if accepted else None,
            "acceptedAtSource": "hermes_mailbox_admission" if accepted else None,
            "finishedAt": run["finished_at"].isoformat() if run["finished_at"] else None,
            "finishedAtSource": "hermes_mailbox_settlement" if finished else None,
        }, "id agtype")
        if len(records) != 1:
            raise CardDomainError("hermes_observation_graph_projection_failed")
        if root_task:
            _link_native_root(cursor, scope)
    return {"ok": True, "runId": run_id, "state": run["state"]}


def _native_time(value: Any) -> datetime:
    try:
        if type(value) in (int, float) and value > 0:
            return datetime.fromtimestamp(value, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        pass
    raise CardDomainError("invalid_hermes_observation_timestamp")


def observe_kanban_completion(payload: dict[str, Any]) -> dict[str, Any]:
    board = _ref(payload.get("board"), _REF, "board")
    attempt = payload.get("attemptId")
    lineage = payload.get("lineage")
    if (type(attempt) is not int or attempt < 1 or not isinstance(lineage, list)
            or not 1 <= len(lineage) <= 8 or not all(isinstance(task, dict) for task in lineage)):
        raise CardDomainError("invalid_hermes_task_lineage")
    finished = _native_time(payload.get("finishedAt"))
    started = _native_time(payload["startedAt"]) if payload.get("startedAt") is not None else None
    if started and finished < started:
        raise CardDomainError("invalid_hermes_task_time_order")
    ids = [_ref(task.get("taskId"), _TASK, "task") for task in lineage]
    profiles = [_ref(task.get("profile"), _PROFILE, "profile") for task in lineage]
    if len(set(ids)) != len(ids) or lineage[0].get("workflow") not in ("auto-team-v1", "liquidaity-magnetic-v1"):
        raise CardDomainError("invalid_hermes_task_root")
    root_session = _ref(lineage[0].get("sessionId"), _REF, "session") if len(ids) > 1 else None

    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("LOAD 'age'")
        cursor.execute("SET LOCAL search_path=ag_catalog,public")
        # Descendants inherit the Project of the exact Bot delivery that
        # admitted the root, even when their saved profile has no Project default.
        project_ref = (_kanban_delivery_project(cursor, ids[0], root_session) if root_session else
                       _ref(payload.get("projectId"), _REF, "project"))
        deck = saved_cards.load_saved_deck_with_cursor(cursor, project_ref, _DECK, include_internal=True)
        project = deck["projectId"]
        cards = {node["id"]: node for node in deck["deck"]["nodes"] if node.get("enabled") is not False}
        task_cards = []
        for profile in profiles:
            matches = [card for card in cards.values() if (card.get("runtime") or {}).get("profile") == profile]
            if len(matches) != 1 or not matches[0].get("_cardRevisionId"):
                raise CardDomainError("hermes_task_card_unavailable")
            task_cards.append(matches[0])
        root_card = task_cards[0]
        if (lineage[0]["workflow"] == "auto-team-v1" and root_card["id"] != "card_team"
                or lineage[0]["workflow"] == "liquidaity-magnetic-v1"
                and (root_card.get("runtime") or {}).get("mode") != "magentic_one"):
            raise CardDomainError("hermes_task_root_card_mismatch")
        for index in range(1, len(task_cards)):
            source, target = task_cards[index - 1], task_cards[index]
            if lineage[index - 1].get("workflow") == "liquidaity-magnetic-v1":
                targets = connected_agent_targets(source["id"], cards, deck["deck"]["edges"],
                                                  edge_type="magentic_option", strict=False)
                if target["id"] not in {item["cardId"] for item in targets}:
                    raise CardDomainError("hermes_task_outside_saved_roster")
            elif source["id"] != target["id"]:
                raise CardDomainError("hermes_task_profile_scope_mismatch")

        runs = ["hermes-task:" + sha256(f"{project}\0{_DECK}\0{board}\0{task_id}".encode()).hexdigest()
                for task_id in ids]
        root_scope = {"projectId": project, "deckId": _DECK, "rootTaskId": ids[0]}
        _lock_native_root(cursor, root_scope)
        for index, (task, card, run_id) in enumerate(zip(lineage, task_cards, runs)):
            session = _ref(task["sessionId"], _REF, "session") if task.get("sessionId") else None
            created = _native_time(task.get("createdAt"))
            complete = index == len(lineage) - 1
            cursor.execute("""
                INSERT INTO ag_catalog.agent_runs AS current
                    (run_id, project_id, deck_id, target_card_revision_id, runtime_kind, runtime_mode, correlation_id,
                     hermes_session_ref, provider_turn_ref, state, started_at, finished_at, created_at)
                VALUES (%s, %s, %s, %s, 'hermes', %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO UPDATE SET
                    state = CASE WHEN current.finished_at IS NULL THEN EXCLUDED.state ELSE current.state END,
                    provider_turn_ref = COALESCE(current.provider_turn_ref, EXCLUDED.provider_turn_ref),
                    started_at = COALESCE(current.started_at, EXCLUDED.started_at),
                    finished_at = COALESCE(current.finished_at, EXCLUDED.finished_at)
                RETURNING state, started_at, finished_at, provider_turn_ref
                """, (run_id, project, _DECK, card["_cardRevisionId"], card["runtime"]["mode"], run_id, session,
                       str(attempt) if complete else None, "completed" if complete else "pending",
                       started if complete else None, finished if complete else None, created))
            stored = cursor.fetchone()
            scope = {"projectId": project, "deckId": _DECK, "cardId": card["id"], "runId": run_id,
                     "rootRunId": runs[0], "rootTaskId": ids[0], "taskId": ids[index], "session": session,
                     "board": board, "attempt": stored["provider_turn_ref"], "state": stored["state"],
                     "createdAt": created.isoformat(),
                     "startedAt": stored["started_at"].isoformat() if stored["started_at"] else None,
                     "finishedAt": stored["finished_at"].isoformat() if stored["finished_at"] else None}
            if not agentgraph_query.execute_fixed_agentgraph_query(cursor, """
                MATCH (card:Card {projectId: $projectId, deckId: $deckId, cardId: $cardId})
                MERGE (run:Run {projectId: $projectId, deckId: $deckId, runId: $runId})
                SET run.state = $state, run.rootRunId = $rootRunId, run.hermesRootId = $rootTaskId,
                    run.hermesTaskId = $taskId, run.hermesRunId = $attempt, run.hermesBoard = $board,
                    run.conversationId = $session, run.acceptedAt = $createdAt,
                    run.startedAt = $startedAt, run.finishedAt = $finishedAt
                MERGE (run)-[:EXECUTED_BY]->(card)
                RETURN run.runId AS id
                """, scope, "id agtype"):
                raise CardDomainError("hermes_task_graph_projection_failed")
            if index and not agentgraph_query.execute_fixed_agentgraph_query(cursor, """
                MATCH (parent:Run {projectId: $projectId, deckId: $deckId, runId: $parentId})
                  -[:EXECUTED_BY]->(source:Card)
                MATCH (child:Run {projectId: $projectId, deckId: $deckId, runId: $runId})
                  -[:EXECUTED_BY]->(target:Card)
                MERGE (parent)-[:CHILD_RUN]->(child)
                MERGE (source)-[assignment:ASSIGNED_TO {runId: $runId}]->(target)
                SET assignment.hermesTaskId = $taskId, assignment.hermesRootId = $rootTaskId
                RETURN child.runId AS id
                """, {**scope, "parentId": runs[index - 1]}, "id agtype"):
                raise CardDomainError("hermes_task_lineage_projection_failed")
        _link_native_root(cursor, root_scope)
    return {"ok": True, "runId": runs[-1], "state": "completed"}
