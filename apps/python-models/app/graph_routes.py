"""ThinkGraph, KnowGraph, and Jev route owners."""
# Graph + less = more: less code that does the same work as more code is more useful.
# Entity names the feature; Relationship explains why this file belongs and what it contributes.
# Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
# Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
# Entity: Project Knowledge Graph
# Relationship: This file mounts the established Python-rails graph read and settlement routes without combining graph writers.
# Entity: ThinkGraph
# Relationship: Exposes Engraphis reads, authenticated completed-pair intake, preparation, and settlement routes.
# Entity: AgentGraph
# Relationship: Receives authenticated Hermes observations and exposes scoped Work reads and owner-confirmed research selections.
# Entity: Authentication
# Relationship: Checks the signed runtime against the installed Project, deck and current database owner before accepting graph observations.
# Entity: KnowGraph
# Relationship: This file exposes Graphiti reads and bounded Jev fact classification while Graphiti remains writer.
# Entity: CodeGraph
# Relationship: This file exposes the fixed saved-Builder CodeGraph read route and forwards validation failures without raw provider access.
# Entity: Jev Decisions
# Relationship: Exposes relationship-vocabulary and transient visual attention reads with explicit unavailable results.
# Entity: WorldView
# Relationship: Accepts internal Project-scoped observation reads for the existing globe and delegates to the WorldView data handler.

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from typing import Any

graph_settlement_router = APIRouter()
graph_read_router = APIRouter()


@graph_read_router.get('/worldview/observations')
async def worldview_observations(projectId: str, source: str,
                                 secret: str = Header('', alias='X-LiquidAIty-Internal-MCP-Secret')):
    import secrets
    from app.mcp_auth import INTERNAL_MCP_SECRET
    from app.application_tool_error import ApplicationToolError
    from app.main_worldview_operations import read_worldview_observations
    if len(INTERNAL_MCP_SECRET) < 32 or not secrets.compare_digest(secret.encode(), INTERNAL_MCP_SECRET.encode()):
        raise HTTPException(status_code=403, detail="worldview_unauthorized")
    try:
        return await read_worldview_observations(projectId, source)
    except ApplicationToolError as error:
        raise HTTPException(status_code=503, detail="worldview_observations_unavailable") from error


@graph_read_router.get('/knowgraph/sites')
def knowgraph_sites(projectId: str, siteId: str | None = None, query: str | None = None, checkSources: bool = False):
    from app.python_models.knowgraph_geospatial import read_site_observations, check_site_sources
    from app.python_models.graph_read_contract import GraphReadError
    try:
        result = read_site_observations(projectId, site_id=siteId, query=query)
        if checkSources and siteId and result['sites']:
            site = result['sites'][0]
            site['sourceChecks'] = check_site_sources(site)
        return result
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except GraphReadError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


def _observed_project(payload: dict[str, Any], secret: str, authorization: str) -> tuple[str, str]:
    import secrets
    from app.mcp_auth import INTERNAL_MCP_SECRET, verify_project_runtime_bearer
    from app.python_models.agentgraph_observations import _DECK
    from app.team_operations import installed_project_scope

    if len(INTERNAL_MCP_SECRET) < 32 or not secrets.compare_digest(secret.encode(), INTERNAL_MCP_SECRET.encode()):
        raise HTTPException(status_code=403, detail="hermes_observation_unauthorized")
    scope = verify_project_runtime_bearer(authorization)
    if (not scope or scope["deckId"] != _DECK or scope != installed_project_scope()
            or payload.get("projectId", scope["projectId"]) != scope["projectId"]):
        raise HTTPException(status_code=403, detail="hermes_observation_project_scope_required")
    from psycopg import OperationalError
    from app.python_models.engraphis import project_principal

    # A signed binding can outlive a transfer. Check ownership on every attempt.
    try:
        owner = project_principal(scope["projectId"])["id"]
    except ValueError:
        raise HTTPException(status_code=403, detail="hermes_observation_project_scope_required") from None
    except OperationalError:
        raise HTTPException(status_code=503, detail="hermes_observation_owner_unavailable") from None
    if scope["ownerUserId"] != owner:
        raise HTTPException(status_code=403, detail="hermes_observation_project_scope_required")
    return scope["projectId"], owner


@graph_settlement_router.post("/agentgraph/hermes-observation")
async def hermes_observation(payload: dict[str, Any], background_tasks: BackgroundTasks,
                             secret: str = Header(default="", alias="X-LiquidAIty-Internal-MCP-Secret"),
                             authorization: str = Header(default="")):
    import asyncio
    from app.python_models.agentgraph_observations import observe_turn
    from app.python_models.saved_card_contract import CardDomainError

    project, owner = await asyncio.to_thread(_observed_project, payload, secret, authorization)
    if payload.get("kind") not in {"turn", "files", "knowledge"}:
        raise HTTPException(status_code=400, detail="unsupported_hermes_observation_kind")
    try:
        observation = {**payload, "projectId": project}
        result = await asyncio.to_thread(observe_turn, observation, owner_id=owner)
        from app.backend_operation_transport import notify_graph_changed
        background_tasks.add_task(notify_graph_changed, project, owner, "agentgraph")
        return result
    except CardDomainError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@graph_settlement_router.post("/knowgraph/jev/classify")
async def knowgraph_jev_classify(payload: dict[str, Any]):
    """Derive Jev Choice metadata for selected Graphiti facts."""
    from app.python_models.knowgraph_jev import (
        KnowGraphJevError,
        classify_knowgraph_facts,
    )
    from app.python_models.thinkgraph_relationship_settlement import relationship_semantics
    from app.python_models.thinkgraph_relationship_vocabulary import (
        ThinkGraphIntakeError,
        promote_project_relationship_label,
        read_project_relationship_vocabulary,
    )
    import asyncio

    project = str(payload.get("projectId") or "")
    facts = payload.get("facts")
    if (
        not project
        or not isinstance(facts, list)
        or any(not isinstance(item, dict) for item in facts)
    ):
        raise HTTPException(status_code=400, detail="knowgraph_jev_facts_invalid")
    try:
        before = await asyncio.to_thread(
            read_project_relationship_vocabulary,
            project,
        )
        vocabulary = tuple(str(value) for value in before["labels"])
        results = await asyncio.to_thread(
            lambda: classify_knowgraph_facts(
                facts,
                relationship_vocabulary=vocabulary,
            )
        )
        closeness_by_fact = {fact.get("graphitiFactUuid"): fact.get("llm_closeness") for fact in facts}
        for result in results:
            if result.get("status") != "success":
                continue
            result.update(relationship_semantics(
                closeness_by_fact.get(result.get("graphitiFactUuid")), result["label_confidence"],
            ))
            winner = str(result.get("winner") or "")
            candidate = str(result.get("novel_relationship_candidate") or "")
            if not candidate or winner != candidate:
                result["vocabulary_promotion"] = "not_promoted"
                continue
            try:
                promoted = await asyncio.to_thread(
                    promote_project_relationship_label,
                    project,
                    winner,
                )
            except ThinkGraphIntakeError as error:
                result.update({
                    "status": "error",
                    "failure_reason": str(error),
                    "vocabulary_promotion": "failed",
                })
                continue
            result.update({
                "vocabulary_promotion": (
                    "promoted" if promoted["promoted"]
                    else "reused_concurrent"
                ),
                "vocabulary_after_hash": promoted["hash"],
                "vocabulary_after_count": promoted["count"],
            })
        after = await asyncio.to_thread(
            read_project_relationship_vocabulary,
            project,
        )
        for result in results:
            if result.get("status") == "success":
                result["vocabulary_after_hash"] = after["hash"]
                result["vocabulary_after_count"] = after["count"]
        unfinished_fact_uuids = [
            str(result.get("graphitiFactUuid") or "")
            for result in results
            if result.get("status") == "unfinished"
        ]
        return {
            "results": results,
            "attemptedFactUuids": [
                str(result.get("graphitiFactUuid") or "")
                for result in results
                if result.get("status") != "unfinished"
            ],
            "unfinishedFactUuids": unfinished_fact_uuids,
            "relationshipVocabulary": {
                "before": before,
                "after": after,
                "added": [
                    label for label in after["labels"]
                    if label not in before["labels"]
                ],
            },
        }
    except KnowGraphJevError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except (ThinkGraphIntakeError, RuntimeError, ValueError) as err:
        raise HTTPException(status_code=502, detail=str(err)) from err


@graph_settlement_router.post("/graph/relationship-vocabulary/read")
async def graph_relationship_vocabulary_read(payload: dict[str, Any]):
    """Return one project's vocabulary for existing graph-writer prompts."""
    from app.python_models.thinkgraph_relationship_vocabulary import (
        ThinkGraphIntakeError,
        read_project_relationship_vocabulary,
    )
    import asyncio

    project = str(payload.get("projectId") or "")
    if not project:
        raise HTTPException(
            status_code=400,
            detail="project_relationship_vocabulary_project_invalid",
        )
    try:
        return await asyncio.to_thread(
            read_project_relationship_vocabulary,
            project,
        )
    except (ThinkGraphIntakeError, RuntimeError, ValueError) as err:
        raise HTTPException(status_code=502, detail=str(err)) from err


@graph_settlement_router.post("/thinkgraph/operation")
async def thinkgraph_operation(payload: dict[str, Any]):
    from app.python_models.engraphis_operations import invoke_tool, private_operation
    import asyncio
    try:
        project = str(payload.get("projectId") or "")
        operation = str(payload.get("operation") or "")
        arguments = payload.get("arguments") or {}
        if operation.startswith("engraphis_"):
            return await invoke_tool(project, operation, arguments)
        return await asyncio.to_thread(private_operation, project, operation, arguments)
    except (RuntimeError, ValueError, KeyError) as err:
        raise HTTPException(status_code=409, detail=str(err)) from err


@graph_settlement_router.post("/thinkgraph/completed-pair/prepare")
async def thinkgraph_completed_pair_prepare(payload: dict[str, Any]):
    """Prepare one completed Main pair for its saved ThinkGraph Card pass."""
    from app.python_models.thinkgraph_completed_pair_preparation import (
        prepare_completed_pair,
    )
    from app.python_models.thinkgraph_relationship_vocabulary import ThinkGraphIntakeError
    import asyncio
    try:
        return await asyncio.to_thread(prepare_completed_pair, payload)
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except (ThinkGraphIntakeError, RuntimeError) as err:
        raise HTTPException(status_code=502, detail=str(err)) from err


@graph_read_router.get("/thinkgraph/capture")
def read_think_capture(projectId: str, sessionId: str):
    from app.python_models.conversations import automatic_think_capture
    return {"sessionId": sessionId, "enabled": automatic_think_capture(projectId, sessionId)}


@graph_settlement_router.put("/thinkgraph/capture")
def set_think_capture(payload: dict[str, Any]):
    from app.python_models.conversations import automatic_think_capture
    if set(payload) != {"projectId", "sessionId", "enabled"} or type(payload["enabled"]) is not bool:
        raise HTTPException(status_code=400, detail="Exact session and capture setting required")
    return {"sessionId": payload["sessionId"], "enabled": automatic_think_capture(
        payload["projectId"], payload["sessionId"], enabled=payload["enabled"])}


@graph_settlement_router.post("/thinkgraph/completed-pair/process")
async def thinkgraph_completed_turn_process(payload: dict[str, Any],
                                            secret: str = Header(default="", alias="X-LiquidAIty-Internal-MCP-Secret"),
                                            authorization: str = Header(default="")):
    from app.python_models.thinkgraph_automatic import process_completed_turn
    import asyncio
    project, _ = await asyncio.to_thread(_observed_project, payload, secret, authorization)
    try:
        return await asyncio.to_thread(
            process_completed_turn, project,
            str(payload["profile"]), str(payload["sessionId"]),
            str(payload["turnId"]), payload["userMessage"],
            payload["assistantResponse"], str(payload["completedAt"]),
        )
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except RuntimeError as err:
        raise HTTPException(status_code=502, detail=str(err)) from err


@graph_read_router.post("/project/visual-attention")
async def project_visual_attention(payload: dict[str, Any]):
    from app.python_models.project_context_operations import read_visual_attention

    project, query = payload.get("projectId"), payload.get("query")
    if not isinstance(project, str) or not project or not isinstance(query, str) or not 0 < len(query.strip()) <= 800:
        raise HTTPException(status_code=400, detail="visual_attention_query_invalid")
    return await read_visual_attention(project, query.strip())


@graph_read_router.post("/project/entity-map/read")
async def project_entity_map_read(payload: dict[str, Any]):
    import asyncio
    from app.python_models.project_entity_map import open_project_entity_map
    entity_map = await asyncio.to_thread(open_project_entity_map, str(payload["projectId"]),
                                         include_open_node=payload.get("profile") == "main")
    open_node = entity_map.pop("openNode", None)
    return {"ok": True, "projectId": entity_map["projectId"],
            "map": entity_map, "openNode": open_node}


@graph_read_router.post("/project/entity-map/view")
async def project_entity_map_view(payload: dict[str, Any]):
    from app.python_models.project_entity_map import publish_project_entity_map
    try:
        return publish_project_entity_map(str(payload["projectId"]), payload["map"], payload.get("openNode"), payload.get('selectionId'))
    except (ValueError, KeyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@graph_read_router.post('/project/entity-map/code-selection')
async def project_code_selection(payload: dict[str, Any]):
    from app.python_models.project_entity_map import configure_project_code_selection
    try:
        return configure_project_code_selection(str(payload['projectId']), payload)
    except (ValueError, KeyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@graph_settlement_router.post("/thinkgraph/completed-pair/settle")
async def thinkgraph_completed_pair_settle(payload: dict[str, Any]):
    """Persist the saved Card's structured facts through Engraphis."""
    from app.python_models.thinkgraph_completed_pair_settlement import (
        settle_completed_pair,
    )
    from app.python_models.thinkgraph_relationship_vocabulary import ThinkGraphIntakeError
    import asyncio
    try:
        return await asyncio.to_thread(settle_completed_pair, payload)
    except (ValueError, KeyError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except (ThinkGraphIntakeError, RuntimeError) as err:
        raise HTTPException(status_code=502, detail=str(err)) from err

@graph_read_router.get("/thinkgraph/projection")
def thinkgraph_projection(
    projectId: str,
):
    """Read the Engraphis projection for the selected project."""
    from app.python_models.thinkgraph_projection import projection

    project_id = str(projectId or "").strip()
    if not project_id:
        raise HTTPException(status_code=400, detail="projectId required")
    try:
        # The route keeps its stable transport contract. Engraphis owns the
        # bounded live topology; historical/type filtering is not fabricated.
        return projection(project_id)
    except Exception as err:
        raise HTTPException(status_code=500, detail=str(err)) from err


@graph_read_router.get("/agentgraph/card-missions")
def agentgraph_card_missions(projectId: str, cardId: str):
    from app.python_models.agentgraph_inspection import read_card_mission_roots

    return {"projectId": projectId, "cardId": cardId,
            "rootIds": read_card_mission_roots(projectId, "deck_builder", cardId)}


@graph_settlement_router.put("/agentgraph/research-selection")
def research_selection(payload: dict[str, Any], secret: str = Header("", alias="X-LiquidAIty-Internal-MCP-Secret")):
    import secrets
    from app.mcp_auth import INTERNAL_MCP_SECRET
    from app.application_tool_error import ApplicationToolError
    from app.python_models.engraphis import project_principal
    from app.python_models.quant_work_view import select_work
    if len(INTERNAL_MCP_SECRET) < 32 or not secrets.compare_digest(secret.encode(), INTERNAL_MCP_SECRET.encode()):
        raise HTTPException(status_code=403, detail="project_owner_required")
    if set(payload) != {"projectId","ownerUserId","workId","selected"} or type(payload["selected"]) is not bool:
        raise HTTPException(status_code=400, detail="exact_work_required")
    project = payload["projectId"]
    try:
        if project_principal(project)["id"] != payload["ownerUserId"]:
            raise HTTPException(status_code=403, detail="project_owner_required")
        return select_work(project, "deck_builder", payload["workId"], payload["selected"])
    except (ValueError, ApplicationToolError) as error:
        raise HTTPException(status_code=404, detail="work_unavailable") from error


@graph_read_router.get("/agentgraph/card-work")
def agentgraph_card_work(projectId: str, cardId: str | None = None, runId: str | None = None, view: str | None = None,
                         authority: str | None = None, entityId: str | None = None, offset: int = 0,
                         recordId: str | None = None, version: int | None = None, page: int = 0,
                         cohort: str = "", study: str = "", family: str = "", metric: str = "realized",
                         top: str = "10", through: str | None = None):
    from app.application_tool_error import ApplicationToolError
    from app.python_models.agentgraph_records import read_card_work, read_card_work_counts, read_original_run_work, read_validated_finding
    from app.python_models.worker_records import inspect_worker_version, worker_work_page

    try:
        if view == "backtests" and authority in {"thinkgraph","knowgraph"} and entityId and not any((cardId,runId,recordId,page,offset)) and version is None:
            from app.python_models.quant_work_view import backtest_view
            subject = {"authority":authority, "id":entityId}
            return {"projectId":projectId, "subject":subject, **backtest_view(
                projectId, "deck_builder", subject, cohort=cohort, study=study, family=family,
                metric=metric, top=top, through=through)}
        if view == 'subject-publications' and authority in {'thinkgraph', 'knowgraph'} and entityId and not any((cardId, runId, recordId, page)) and version is None:
            from app.python_models.agentgraph_records import read_subject_work

            subject = {'authority': authority, 'id': entityId}
            return {'projectId': projectId, 'subject': subject,
                    **read_subject_work(projectId, 'deck_builder', subject, offset=offset)}
        if view == 'domain' and not runId and not page and version is None and bool(cardId) != bool(entityId):
            from app.python_models.agentgraph_records import domain_works
            from app.python_models.worker_artifacts import subject_members
            entity = None
            if entityId:
                if recordId:
                    raise HTTPException(status_code=400, detail="Use the original author for an exact read")
                members = subject_members(projectId, {"authority":authority,"id":entityId})
                entity = next((item["id"] for item in members if item["authority"] == "knowgraph"), None)
                if entity is None:
                    return {"projectId":projectId, "records":[], "nextOffset":None}
            return {"projectId":projectId, **domain_works(projectId,"deck_builder",card=cardId,entity=entity,
                                                         record=recordId,offset=offset)}
        if page < 0 or (page and (not cardId or runId or view is not None)):
            raise HTTPException(status_code=400, detail="Invalid Card Work page.")
        if view == 'finding' and cardId and recordId and not any((authority, entityId, offset, runId, version)):
            return {"projectId": projectId, "cardId": cardId,
                    "finding": read_validated_finding(projectId, "deck_builder", cardId, recordId)}
        if view == 'originals' and not runId and not recordId and version is None:
            if bool(authority) != bool(entityId) or bool(cardId) == bool(entityId) or offset < 0:
                raise HTTPException(status_code=400, detail="Select one Card or provider Entity.")
            subject = {"authority": authority, "id": entityId} if entityId else None
            page = worker_work_page(projectId, "deck_builder", card=cardId, subject=subject, offset=offset)
            return {"projectId": projectId, "cardId": cardId, "subject": subject, **page}
        if view == 'record' and cardId and recordId and version and not any((runId, authority, entityId, offset)):
            return {"projectId": projectId, "cardId": cardId,
                    "record": inspect_worker_version(projectId, "deck_builder", cardId, recordId, version)}
        if any((authority, entityId, recordId, offset)) or version is not None:
            raise HTTPException(status_code=400, detail="Invalid original Work reference.")
        if view == 'activity' and cardId is None and runId is None:
            from app.python_models.worker_artifacts import contribution_activity
            return {"projectId": projectId, **contribution_activity(projectId, "deck_builder")}
        if view == 'counts' and cardId is None and runId is None:
            return {"projectId": projectId, "workCounts": read_card_work_counts(projectId, "deck_builder")}
        if view is not None:
            raise HTTPException(status_code=400, detail="Invalid Card Work view.")
        if runId and not cardId:
            return {"projectId": projectId, **read_original_run_work(projectId, "deck_builder", runId)}
        if not cardId or runId:
            raise HTTPException(status_code=400, detail="An exact Card or Work run is required.")
        records = read_card_work(projectId, "deck_builder", cardId, page=page)
    except ApplicationToolError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"projectId": projectId, "cardId": cardId, **records}


@graph_settlement_router.post("/knowgraph/remove-entity")
async def knowgraph_remove_entity(payload: dict[str, Any]):
    from app.mcp_graphiti_provider import remove_empty_knowgraph_entity
    if set(payload) != {"projectId", "entityId", "confirmed"}:
        raise HTTPException(status_code=400, detail="exact_entity_and_confirmation_required")
    try:
        return await remove_empty_knowgraph_entity(projectId=payload["projectId"], entity_uuid=payload["entityId"], confirmed=payload["confirmed"])
    except (ValueError, TypeError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@graph_read_router.get("/knowgraph/projection")
def knowgraph_projection_read(projectId: str, limit: int = 200, complete: bool = False):
    """Read the full scene or a bounded projection for one canonical Project."""

    from app.python_models.graph_read_contract import GraphReadError
    from app.python_models.knowgraph_projection_reads import (
        read_knowgraph_projection,
    )

    try:
        return read_knowgraph_projection(projectId, None if complete else limit)
    except (GraphReadError, ValueError) as err:
        raise HTTPException(status_code=409, detail=str(err)) from err


@graph_read_router.get("/knowgraph/record")
def knowgraph_record(projectId: str, knowId: str):
    from app.python_models.knowgraph_exact_reads import read_knowgraph_exact
    from app.python_models.knowgraph_know_contract import know_from_properties
    record = read_knowgraph_exact(projectId, "graphitiEpisodeId", knowId)
    if record is None:
        raise HTTPException(404, "Know not found in this Project")
    props = record["properties"]
    know = know_from_properties(props)
    if know is None:
        raise HTTPException(404, "Sourced Know unavailable")
    return {"id": knowId, "graphitiEpisodeId": knowId, "ownerEntityId": props["entity_uuid"],
            "graphitiEntityId": props["entity_uuid"], "title": record["title"],
            "ingestedAt": props.get("created_at"), "validFrom": props.get("valid_at"), **know}


@graph_read_router.get("/knowgraph/neighborhood")
def knowgraph_neighborhood_read(
    projectId: str,
    nodeId: str,
    limit: int = 50,
):
    """Read one bounded one-hop Graphiti neighborhood."""

    from app.python_models.graph_read_contract import GraphReadError
    from app.python_models.knowgraph_projection_reads import (
        read_knowgraph_neighborhood,
    )

    try:
        return read_knowgraph_neighborhood(projectId, nodeId, limit)
    except (GraphReadError, ValueError) as err:
        raise HTTPException(status_code=409, detail=str(err)) from err


@graph_read_router.get("/thinkgraph/neighborhood")
def thinkgraph_neighborhood(projectId: str, canonicalId: str):
    """Read one exact Engraphis memory and its Engraphis neighborhood."""
    from app.python_models.thinkgraph_projection import projection

    project_id = str(projectId or "").strip()
    canonical_id = str(canonicalId or "").strip()
    if not project_id or not canonical_id:
        raise HTTPException(status_code=400, detail="projectId and canonicalId required")
    try:
        return projection(project_id, canonical_id)
    except Exception as err:
        raise HTTPException(status_code=500, detail=str(err)) from err


@graph_read_router.post("/codegraph/read")
def codegraph_read(payload: dict[str, Any]):
    """Read one bounded CodeGraph view through the persisted Builder grants."""

    from app.python_models import codegraph_repository
    from app.python_models.codegraph_reference_reads import read_codegraph_view
    from app.python_models.graph_read_contract import GraphReadError

    try:
        if not codegraph_repository.scoped() and payload.get("developerSourceAccess") is not True:
            raise HTTPException(status_code=403, detail="codegraph_project_checkout_required")
        return read_codegraph_view(payload)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except GraphReadError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
