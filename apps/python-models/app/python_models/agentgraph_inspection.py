"""Read-only saved-deck and AGE AgentGraph inspection."""
# Entity: AgentGraph
# Relationship: Reads Project-scoped topology, native mission discovery, Run telemetry and publication provenance from AGE.
# Entity: Card Topology
# Relationship: This file projects the current saved Card roster and orange or blue relationship records into the AgentGraph inspector response.
# Entity: Run Ledger
# Relationship: This file exposes bounded retained Run identity, lifecycle, lineage, assignments, and artifacts while excluding raw model input and transcript content.

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from app.python_models import agentgraph_query, saved_cards
from app.python_models.postgres import connect_postgres
from app.python_models.saved_card_contract import (
    CardDomainError,
    card_runtime,
    required_text,
)

def _validated_inspection_scope(payload: dict[str, Any]) -> dict[str, Any]:
    project_ref = required_text(payload.get("projectId"), "project_id")
    deck_id = required_text(payload.get("deckId"), "deck_id")
    run_id = str(payload.get("runId") or "").strip()
    card_id = str(payload.get("cardId") or "").strip()
    conversation_id = str(payload.get("conversationId") or "").strip()
    project_wide = payload.get("projectWide") is True
    raw_limit = payload.get("limit", 20)
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 50:
        raise CardDomainError("agentgraph_limit_invalid")
    return {"projectRef": project_ref, "deckId": deck_id, "runId": run_id,
            "cardId": card_id, "conversationId": conversation_id,
            "projectWide": project_wide, "limit": raw_limit,
            "edgeLimit": min(1000, raw_limit * 20)}


def _base_age_run_projection(
    cursor: Any, *, project_id: str, deck_id: str, owner_scope: str,
    run_id: str, card_id: str, conversation_id: str, limit: int,
) -> dict[str, dict[str, Any]]:
    run_filter = " ".join(
        clause for enabled, clause in (
            (bool(run_id), "AND run.runId = $runId"),
            (bool(card_id), "AND card.cardId = $cardId"),
            (bool(conversation_id), "AND run.conversationId = $conversationId"),
        ) if enabled
    )
    run_rows = agentgraph_query.execute_fixed_agentgraph_query(
        cursor,
        f"""
        MATCH (run:Run {{{owner_scope}}})
              -[:EXECUTED_BY]->
              (card:Card {{{owner_scope}}})
        WHERE coalesce(run.state, '') <> 'pending' {run_filter}
        RETURN properties(run), card.cardId
        ORDER BY coalesce(run.acceptedAt, run.startedAt) DESC, run.runId DESC
        LIMIT {limit}
        """,
        {"projectId": project_id, "deckId": deck_id, "runId": run_id,
         "cardId": card_id, "conversationId": conversation_id},
        "run agtype, card_id agtype",
    )
    runs: dict[str, dict[str, Any]] = {}
    for row in run_rows:
        properties = row.get("run") if isinstance(row.get("run"), dict) else {}
        current_run_id = str(properties.get("runId") or "")
        if not current_run_id:
            continue
        runs[current_run_id] = {
            "runId": current_run_id,
            "correlationId": str(properties.get("correlationId") or "") or None,
            "state": str(properties.get("state") or "") or None,
            "projectId": project_id,
            "deckId": str(properties.get("deckId") or deck_id),
            "conversationId": str(properties.get("conversationId") or "") or None,
            "rootRunId": str(properties.get("rootRunId") or "") or None,
            "startedAt": str(properties.get("startedAt") or "") or None,
            "acceptedAt": str(properties.get("acceptedAt") or "") or None,
            "finishedAt": str(properties.get("finishedAt") or "") or None,
            "preparationStartedAt": (
                str(properties.get("preparationStartedAt") or "") or None
            ),
            "preparationEndedAt": (
                str(properties.get("preparationEndedAt") or "") or None
            ),
            "preparationElapsedMs": properties.get("preparationElapsedMs"),
            "preparationState": (
                str(properties.get("preparationState") or "") or None
            ),
            "preparationError": (
                str(properties.get("preparationError") or "") or None
            ),
            "hermesRootId": str(properties.get("hermesRootId") or "") or None,
            **{key: str(properties[key]) for key in ("hermesTaskId", "hermesDeliveryId", "hermesTargetSessionId",
                                                    "acceptedAtSource", "finishedAtSource")
               if properties.get(key)},
            "hermesRunId": str(properties.get("hermesRunId") or "") or None,
            "cardId": str(row.get("card_id") or ""),
            "assignedFromCardIds": [],
            "parentRunIds": [],
            "childRunIds": [],
            "artifacts": [],
        }

    return runs


def _apply_age_run_telemetry(
    cursor: Any, runs: dict[str, dict[str, Any]], *, project_id: str,
    deck_id: str, owner_scope: str, edge_limit: int,
) -> None:
    run_ids = list(runs)
    if run_ids:
        telemetry_queries = {
            "assignments": (
                """
                MATCH (sender:Card {projectId: $projectId, deckId: $deckId})
                      -[edge:ASSIGNED_TO]->
                      (target:Card {projectId: $projectId, deckId: $deckId})
                WHERE edge.runId IN $runIds
                RETURN edge.runId, sender.cardId, target.cardId
                """,
                "run_id agtype, sender_card_id agtype, target_card_id agtype",
            ),
            "lineage": (
                """
                MATCH (parent:Run {projectId: $projectId, deckId: $deckId})
                      -[:CHILD_RUN]->
                      (child:Run {projectId: $projectId, deckId: $deckId})
                WHERE (parent.runId IN $runIds OR child.runId IN $runIds)
                  AND coalesce(parent.state, '') <> 'pending'
                  AND coalesce(child.state, '') <> 'pending'
                RETURN parent.runId, child.runId
                """,
                "parent_run_id agtype, child_run_id agtype",
            ),
            "artifacts": (
                """
                MATCH (run:Run {projectId: $projectId, deckId: $deckId})
                      -[:PRODUCED_ARTIFACT]->(artifact:Artifact)
                WHERE run.runId IN $runIds
                RETURN run.runId, properties(artifact)
                """,
                "run_id agtype, artifact agtype",
            ),
        }
        telemetry = {
            name: agentgraph_query.execute_fixed_agentgraph_query(
                cursor,
                query.replace("projectId: $projectId, deckId: $deckId", owner_scope)
                + f"\nLIMIT {edge_limit}",
                {
                    "projectId": project_id,
                    "deckId": deck_id,
                    "runIds": run_ids,
                },
                columns,
            )
            for name, (query, columns) in telemetry_queries.items()
        }
        for row in telemetry["assignments"]:
            item = runs.get(str(row.get("run_id") or ""))
            if item is not None:
                item["assignedFromCardIds"].append(
                    str(row.get("sender_card_id") or "")
                )
        for row in telemetry["lineage"]:
            parent_id = str(row.get("parent_run_id") or "")
            child_id = str(row.get("child_run_id") or "")
            if child_id in runs and parent_id:
                runs[child_id]["parentRunIds"].append(parent_id)
            if parent_id in runs and child_id:
                runs[parent_id]["childRunIds"].append(child_id)
        for row in telemetry["artifacts"]:
            item = runs.get(str(row.get("run_id") or ""))
            artifact = row.get("artifact")
            if item is not None and isinstance(artifact, dict):
                item["artifacts"].append({
                    "artifactId": str(artifact.get("artifactId") or ""),
                    "artifactKind": str(artifact.get("artifactKind") or ""),
                    "locator": str(artifact.get("locator") or "")[:2048],
                    "contentSha256": (
                        str(artifact.get("contentSha256") or "") or None
                    ),
                    "sizeBytes": artifact.get("sizeBytes"),
                })



def _saved_deck_inspection_projection(
    *, loaded: dict[str, Any], project_id: str, deck_id: str,
    project_wide: bool, conversation_id: str, card_id: str, run_id: str,
    runs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    deck = loaded["deck"]
    cards = [
        {
            "cardId": str(card.get("id") or ""),
            "title": str(card.get("title") or ""),
            "runtime": card_runtime(card),
            "enabled": card.get("enabled") is not False
            and (card.get("runtimeOptions") or {}).get("enabled") is not False,
        }
        for card in deck["nodes"]
    ]
    relationships = [
        {
            "id": str(edge.get("id") or ""),
            "source": str(edge.get("source") or ""),
            "target": str(edge.get("target") or ""),
            "edgeType": str(edge.get("edgeType") or ""),
            "enabled": edge.get("enabled") is not False,
        }
        for edge in deck["edges"]
    ]
    return {
        "ok": True,
        "authority": "postgresql-age-agentgraph",
        "projectId": project_id,
        "deckId": deck_id,
        "scope": {
            "readScope": "project" if project_wide else "project-deck",
            "projectWideRequested": project_wide,
            "conversationId": conversation_id,
            "cardId": card_id or None,
            "runId": run_id or None,
            "conversationFilterAvailable": True,
        },
        "cards": cards,
        "relationships": relationships,
        "runs": list(runs.values()),
        "telemetry": {
            "runIdentity": True,
            "artifacts": True,
            "rawIdfStored": False,
        },
    }



def _record_references(cursor, *, project_id: str, deck_id: str, card_id: str, limit: int):
    """Metadata only: record bodies still require the separate saved read grant."""
    return agentgraph_query.execute_fixed_agentgraph_query(cursor, '''
        MATCH (author:Card {projectId:$projectId, deckId:$deckId})-[edge]->(record)
        WHERE type(edge)='AUTHORED' AND record.projectId=$projectId AND record.deckId=$deckId
          AND record.recordId IS NOT NULL AND ($cardId='' OR author.cardId=$cardId)
        RETURN record.recordId AS id,record.kind AS kind,author.cardId AS author,
               record.createdAt AS created,record.eventAt AS event
        ORDER BY record.createdAt DESC,record.recordId LIMIT $limit''',
        {'projectId': project_id, 'deckId': deck_id, 'cardId': card_id, 'limit': limit},
        'id agtype,kind agtype,author agtype,created agtype,event agtype')


def read_card_mission_roots(project: str, deck: str, card: str, *, root_id: str = "", history: bool = False) -> list[str]:
    """Limit the native ledger view to admissions observed for this saved Project Card."""
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        agentgraph_query.prepare_agentgraph(cursor)
        scope = {"projectId": project, "deckId": deck, "cardId": card, "rootId": root_id}
        rows = agentgraph_query.execute_fixed_agentgraph_query(cursor, """
            MATCH (t:NativeReference {projectId:$projectId,deckId:$deckId,cardId:$cardId,authority:'hermes'})
            WHERE t.hermesRootId IS NOT NULL AND t.admissionCallId IS NOT NULL
              AND ($rootId='' OR t.hermesRootId=$rootId)
            RETURN t.hermesRootId ORDER BY t.acceptedAt DESC
            """ + ("" if history else " LIMIT 50"), scope, "id agtype")
        rows += agentgraph_query.execute_fixed_agentgraph_query(cursor, """
            MATCH (run:Run {projectId:$projectId, deckId:$deckId})-[:EXECUTED_BY]->
                (:Card {projectId:$projectId, deckId:$deckId, cardId:$cardId})
            WHERE run.hermesRootId IS NOT NULL AND
                ($rootId='' OR run.hermesRootId=$rootId) AND
                (run.hermesDeliveryId IS NOT NULL OR run.hermesTaskId=run.hermesRootId)
            RETURN run.hermesRootId AS id
            ORDER BY coalesce(run.acceptedAt, run.startedAt) DESC
            """ + ("" if history else " LIMIT 100"), scope, "id agtype")
    ids = list(dict.fromkeys(str(row["id"]) for row in rows if row.get("id")))
    return ids if history else ids[:50]


def inspect_agentgraph(payload: dict[str, Any]) -> dict[str, Any]:
    """Read bounded current Card authority and identity-only AGE telemetry."""
    scope = _validated_inspection_scope(payload)
    if "missions" in payload or "taskResult" in payload:
        from .magnetic_deliverable import inspect_missions
        return inspect_missions(scope["projectRef"], scope["deckId"], payload, outcomes_only=True)
    deck_id = scope["deckId"]
    with connect_postgres(autocommit=False) as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            loaded = saved_cards.load_saved_deck_with_cursor(cursor, scope["projectRef"], deck_id)
            project_id = loaded["projectId"]
            owner_scope = "projectId: $projectId" + ("" if scope["projectWide"] else ", deckId: $deckId")
            runs = _base_age_run_projection(
                cursor, project_id=project_id, deck_id=deck_id, owner_scope=owner_scope,
                run_id=scope["runId"], card_id=scope["cardId"],
                conversation_id=scope["conversationId"], limit=scope["limit"],
            )
            _apply_age_run_telemetry(
                cursor, runs, project_id=project_id, deck_id=deck_id,
                owner_scope=owner_scope, edge_limit=scope["edgeLimit"],
            )
            records = _record_references(cursor, project_id=project_id, deck_id=deck_id,
                card_id=scope["cardId"], limit=scope["limit"]) if scope["projectWide"] else []
    result = _saved_deck_inspection_projection(
        loaded=loaded, project_id=project_id, deck_id=deck_id,
        project_wide=scope["projectWide"], conversation_id=scope["conversationId"],
        card_id=scope["cardId"], run_id=scope["runId"], runs=runs,
    )
    result["recordReferences"] = records
    return result
