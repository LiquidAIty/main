"""Bounded, on-demand retrieval through the existing Project authorities."""
# Entity: Project Knowledge Graph
# Relationship: Retrieves scoped Project evidence, Works, graph neighborhoods, open research and visual attention over existing Entities.
# Entity: Jev Decisions
# Relationship: Uses the selected graph provider to choose among retrieved Entity identities for display without inserting them into Main's prompt.

from __future__ import annotations

import asyncio
import json
from itertools import zip_longest
from time import perf_counter
from typing import Any

from app import mcp_auth, mcp_graphiti_provider as graphiti
from app.application_tool_error import ApplicationToolError
from app.python_models.document_tool_operations import read_document_passage, search_documents
from app.python_models.engraphis import SERVICE_LOCK, exact_think_entity_ids, get_service, project_principal, validated_think_metadata
from app.python_models.engraphis_operations import inspect_scoped_memory
from app.python_models.operation_definition import OperationDefinition


TOOL = "project.retrieve"
MAX_RESULT_BYTES = 2500


def _short(value: Any, length: int = 160) -> str:
    return " ".join(str(value or "").split())[:length]


def _think_row(memory: Any, *, length: int) -> dict | None:
    body = validated_think_metadata(memory)
    if body is None:
        return None
    return {"type": "THINK", "id": memory.id, "entity": _short(body["entity"], 100),
            "snippet": _short(body["summary"], length),
            "source": "Engraphis",
            "provenance": {key: value for key, value in
                           (memory.metadata.get("thinkgraph_origin", {}).get("source_pair", {})
                            or memory.metadata.get("thinkgraph_origin", {}).get("worker_completion", {})).items()
                           if key in {"cardId", "taskId", "runId", "completionId", "conversationId"}}}


def _find_thinks(project: str, query: str, limit: int) -> list[dict]:
    from engraphis.service_context import bind_service

    service = get_service(project)
    with SERVICE_LOCK, bind_service(service, principal=project_principal(project)):
        recall = service.recall(query, workspace=project, k=limit * 3, token_budget=900,
                                record_receipt=False, reinforce=False)
        if not recall.get("semantic_support") or recall.get("degraded_mode"):
            raise RuntimeError("thinkgraph_semantic_search_unavailable")
        matches = []
        for chunk in recall["memories"]:
            identifier = chunk.get("memory_id") or chunk.get("id")
            memory = service.store.get_memory(identifier) if identifier else None
            if memory is not None and (row := _think_row(memory, length=180)) is not None:
                matches.append(row)
        matches = list({row["id"]: row for row in matches}.values())[:limit]
        workspace = service.store.conn.execute("SELECT id FROM workspaces WHERE name=?", (project,)).fetchone()
        if workspace is not None:
            owners = exact_think_entity_ids(service.store, workspace_id=workspace["id"],
                                            memory_ids=[row["id"] for row in matches])
            for row in matches:
                if row["id"] in owners:
                    row["entityId"] = owners[row["id"]]
        return matches


def _exact_think(project: str, identifier: str) -> dict:
    service = get_service(project)
    with SERVICE_LOCK:
        result = inspect_scoped_memory(service, project, identifier)
        memory = service.store.get_memory(result["memory"]["id"])
        row = _think_row(memory, length=700)
        if row is None:
            raise LookupError("project_think_not_found")
        if owner := exact_think_entity_ids(service.store, workspace_id=memory.workspace_id,
                                           memory_ids=[memory.id]).get(memory.id):
            row["entityId"] = owner
        thought = validated_think_metadata(memory)
        if thought.get("researchState"):
            row.update(question=_short(thought["researchQuestion"], 450), state=thought["researchState"],
                       version=thought["researchRequestVersion"],
                       linkedKnowIds=thought.get("researchedByKnowIds", [])[:5])
        return row


async def _know_payload(project: str, operation: str, **arguments: Any) -> dict:
    await graphiti.ensure_graphiti_service()
    response = await graphiti.call_graphiti_tool(operation, {"group_id": f"liquidaity-{project}", **arguments})
    structured = getattr(response, "structuredContent", None)
    if isinstance(structured, dict):
        data = structured.get("result", structured)
    else:
        content = getattr(response, "content", response[0] if isinstance(response, tuple) else response)
        data = json.loads(next(item.text for item in content if item.type == "text"))
    if not isinstance(data, dict) or data.get("error"):
        raise LookupError("project_know_read_unavailable")
    return data


def _know_row(know: dict, *, length: int) -> dict:
    citation = know.get("citation") or {}
    return {"type": "KNOW", "id": know["uuid"], "entityId": know["entity_uuid"],
            "title": _short(know.get("name"), 90), "snippet": _short(know["observation"], length),
            "source": _short(citation.get("title"), 90),
            "url": str(citation.get("url") or "")[:300]}


async def read_visual_attention(project: str, query: str) -> dict:
    """Run the bounded Jev Choice for display without changing model input or graph data."""
    import os
    import httpx
    from .jev_inference import DecisionError, JEV_ENDPOINT, JEV_MODEL, LUNA_MODEL, graph_model, luna_choice
    from .jev_validation import validate_rounded_choice_winner, validate_rounded_probability_distribution

    try:
        model = graph_model()
    except DecisionError as error:
        return {"status": "unavailable", "entities": [], "reason": str(error)}
    if model == JEV_MODEL:
        api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not api_key:
            return {"status": "unavailable", "entities": []}

    async def knows():
        result = await graphiti.visual_attention_knows(project, query, 8)
        return [_know_row(item, length=180) for item in result]

    outcomes = await asyncio.gather(
        asyncio.wait_for(asyncio.to_thread(_find_thinks, project, query, 8), 12),
        asyncio.wait_for(knows(), 12), return_exceptions=True,
    )
    options = {}
    for authority, rows in zip(("thinkgraph", "knowgraph"), outcomes, strict=True):
        if isinstance(rows, BaseException):
            continue
        for row in rows:
            identifier = row.get("entityId")
            if isinstance(identifier, str) and identifier:
                options.setdefault((authority, identifier), {"authority": authority, "nativeId": identifier,
                    "title": row.get("entity") or row.get("title"), "evidence": []})["evidence"].append(row["snippet"])
    if not options:
        return {"status": "unavailable" if any(isinstance(item, BaseException) for item in outcomes) else "empty", "entities": []}
    choices = {f"entity_{index}": option for index, option in enumerate(options.values())}
    criteria = {key: "This existing Entity directly helps explain the current subject." for key in choices}
    criteria["none"] = "No supplied Entity directly helps, or the message has no substantive intellectual subject."
    body = {"model": model, "state": {"message": query, "canonical_entity_options": choices},
            "questions": {"attention": {"type": "choice", "criteria": criteria, "instructions": (
                "Choose the most useful supplied Entity for understanding this message, or none. "
                "Return a complete probability distribution over the exact supplied choice IDs.")}}}
    try:
        if model == LUNA_MODEL:
            response = await asyncio.to_thread(luna_choice, body, timeout=20)
        else:
            async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                result = await client.post(JEV_ENDPOINT, json=body, headers={"Authorization": f"Bearer {api_key}"})
                result.raise_for_status()
            response = result.json()
        answer = response["answers"]["attention"]
        if answer["type"] != "choice":
            raise ValueError("attention answer type")
        winner = answer["choice"]
        probabilities = validate_rounded_probability_distribution(answer["probabilities"], criteria)
        validate_rounded_choice_winner(winner, probabilities)
    except DecisionError as error:
        return {"status": "unavailable", "entities": [], "model": model, "reason": str(error)}
    except (httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError):
        return {"status": "unavailable", "entities": []}

    entities, mass = [], 0.0
    if winner != "none":
        for key in sorted(choices, key=lambda item: (item != winner, -probabilities[item], item)):
            probability = probabilities[key]
            if not probability or len(entities) >= 3 or mass >= 0.80:
                break
            candidate = choices[key]
            entities.append({"authority": candidate["authority"], "nativeId": candidate["nativeId"], "probability": probability})
            mass += probability
    return {"status": "matched" if entities else "empty", "entities": entities,
            "model": response.get("model") or model, "provider": response.get("provider") or "openrouter"}


def _passage_row(record: dict, *, length: int) -> dict:
    source = record["document"]
    return {"type": "PASSAGE", "id": record["chunk_id"], "documentId": source["document_id"],
            "source": _short(source["source_name"], 100), "url": str(source.get("source_url") or "")[:300],
            "page": record["page_number"], "snippet": record["text"][:length]}


def _think_neighborhood(project: str, entity: str) -> list[dict]:
    from .thinkgraph_projection import projection

    with SERVICE_LOCK:
        result = projection(project, entity)
    return _incident_rows(entity, result["nodes"], result["edges"], "THINK", "source", "target", "predicate")


def _know_neighborhood(project: str, entity: str) -> list[dict]:
    from .knowgraph_projection_reads import read_knowgraph_neighborhood

    result = read_knowgraph_neighborhood(project, entity, 6)
    return _incident_rows(entity, result["nodes"], result["relationships"], "KNOW", "from", "to", "type")


def _incident_rows(entity, nodes, edges, kind, source_key, target_key, relation_key):
    by_id = {node["id"]: node for node in nodes}
    rows = []
    seen = set()
    for edge in edges:
        source, target = edge[source_key], edge[target_key]
        if edge["id"] in seen or entity not in (source, target):
            continue
        seen.add(edge["id"])
        related_id = target if source == entity else source
        related = by_id.get(related_id, {})
        row = {"id": edge["id"], "from": source, "to": target, "relatedEntityId": related_id,
               "relatedEntity": _short(related.get("label"), 70), "relation": _short(edge.get(relation_key), 100)}
        for record in (related.get("properties") or {}).get("supportingRecords", []):
            if str(record.get("authority", "")).upper() == kind + "GRAPH" and isinstance(record.get("id"), str) and record["id"]:
                # This record belongs to the neighbor. It is not evidence that the edge was derived from it.
                row["relatedReference"] = {"type": kind, "id": record["id"]}
                break
        rows.append(row)
        if len(rows) == 3:
            break
    return rows


def _research_requests(project: str, limit: int) -> list[dict]:
    from engraphis.service_context import bind_service

    service = get_service(project)
    with SERVICE_LOCK, bind_service(service, principal=project_principal(project)):
        rows = service.store.conn.execute(
            "SELECT m.id, m.workspace_id FROM memories m JOIN workspaces w ON w.id=m.workspace_id "
            "WHERE w.name=? AND m.claim_kind='think' AND m.valid_to IS NULL AND m.expired_at IS NULL "
            "AND json_extract(m.metadata,'$.structured_extraction.think.researchState') "
            "IN ('research','working','blocked','inconclusive') ORDER BY m.ingested_at DESC,m.id LIMIT ?",
            (project, limit),
        ).fetchall()
        owners = exact_think_entity_ids(service.store, workspace_id=rows[0]["workspace_id"],
                                        memory_ids=[row["id"] for row in rows]) if rows else {}
        results = []
        for item in rows:
            request = service.read_think_research(item["id"], workspace=project)
            memory = service.store.get_memory(item["id"])
            row = _think_row(memory, length=110)
            if row is not None:
                if entity := owners.get(row["id"]):
                    row["entityId"] = entity
                results.append({**row, "question": _short(request["researchQuestion"], 240),
                                "state": request["researchState"], "version": request["researchRequestVersion"],
                                "linkedKnowIds": request.get("researchedByKnowIds", [])[:5]})
        return results


async def retrieve_project_context(*, query: str | None = None, reference: dict | None = None,
                                   research: bool = False, neighborhood: bool = False,
                                   limit: int = 4, projectId: str) -> dict:
    if sum((bool(query and query.strip()), reference is not None, research is True)) != 1:
        raise ApplicationToolError("project_retrieval_select_one_mode: use query alone for search, reference alone for an exact read, or research=true alone for Main's review queue")
    if type(limit) is not int or not 1 <= limit <= 5:
        raise ApplicationToolError("project_retrieval_limit_must_be_between_1_and_5")
    if neighborhood and (not reference or reference.get("type") not in {"THINK", "KNOW"}):
        raise ApplicationToolError("project_neighborhood_requires_exact_graph_reference")
    started = perf_counter()
    status: dict[str, str] = {}
    principal = mcp_auth.internal_mcp_principal() or {}
    scope = mcp_auth.authenticated_project_context() or {}
    card_request = principal.get("kind") in {"card-runtime", "graph-read"} or bool(scope.get("callerCardId"))
    if not research and card_request and (scope.get("projectId") or principal.get("projectId")) != projectId:
        raise PermissionError("Project context requires the authenticated Project")
    if research:
        principal = mcp_auth.internal_mcp_principal() or {}
        project = mcp_auth.authenticated_project_context() or {}
        main_runtime = principal.get("kind") == "card-runtime" and principal.get("profile") == "main"
        thinkgraph_memory_review = (
            principal.get("kind") == "card-runtime" and principal.get("profile") == "thinkgraph"
        )
        if (project.get("projectId") != projectId
                or not (main_runtime or thinkgraph_memory_review
                        or project.get(mcp_auth.PROJECT_CONTEXT_MAIN_ENTRY_FIELD) is True)):
            raise PermissionError("Project research review belongs to Main")
        rows = await asyncio.to_thread(_research_requests, projectId, limit)
    elif reference is not None:
        identifier, kind = reference["id"], reference["type"]
        if kind == "ENTITY_WORKS":
            from .worker_records import worker_work_page
            card, deck = scope.get("callerCardId"), scope.get("deckId")
            if principal.get("kind") != "card-runtime" or scope.get("projectId") != projectId or not card or not deck:
                raise PermissionError("Subject Works require an authenticated Project Card")
            offset = reference.get("offset", 0)
            member = {"authority": reference.get("authority"), "id": identifier}
            grants = scope.get("grantedTools") or []
            shared = "agentgraph.read" in grants and "worker.read" not in grants
            if shared:
                from .agentgraph_records import read_subject_work
                publications = await asyncio.to_thread(read_subject_work, projectId, deck, member,
                                                       reader=card, offset=offset)
                entries = [{"ownerCardId": work["card_id"], "recordId": work["record_id"],
                            "title": _short(work.get("title"), 90), "recordedAt": work["created_at"],
                            "reference": {"type": "PUBLISHED_WORK", "id": work["record_id"]}}
                           for work in publications["works"]]
                more = publications["nextOffset"] is not None
            else:
                page = await asyncio.to_thread(worker_work_page, projectId, deck, reader=card, subject=member,
                                              offset=offset, limit=limit)
                entries = [{key: entry[key] for key in ("ownerCardId", "recordId", "version", "title", "recordedAt")}
                           for entry in page["records"]]
                more = page["nextOffset"] is not None
            records = []
            row = {"type": kind, "id": identifier, "authority": member["authority"], "records": records,
                   "source": "publications" if shared else "worker"}
            for entry in entries[:limit]:
                records.append(entry)
                next_page = offset + len(records)
                row["nextReference"] = {**reference, "offset": next_page}
                if len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_RESULT_BYTES:
                    records.pop()
                    if not records:
                        raise ApplicationToolError("project_subject_page_exceeds_budget_use_worker_read")
                    break
            if len(records) == len(entries) and not more:
                row.pop("nextReference", None)
            else:
                row["nextReference"] = {**reference, "offset": offset + len(records)}
        elif kind in {"WORK", "PUBLISHED_WORK"}:
            from .agentgraph_records import read_owned_work, read as read_publication

            principal = mcp_auth.internal_mcp_principal() or {}
            scope = mcp_auth.authenticated_project_context() or {}
            card, deck = scope.get("callerCardId"), scope.get("deckId")
            if principal.get("kind") != "card-runtime":
                # Published records also require the verified OAuth owner AND the active stack binding.
                if kind != "PUBLISHED_WORK" or "agentgraph.read" not in scope.get("grantedTools", []):
                    raise PermissionError("Private Work lookup requires the authoring Card")
                from app.team_operations import require_operator
                operator, *_ = await asyncio.to_thread(require_operator)
                if operator != scope:
                    raise PermissionError("Published Work requires the verified Project owner")
            if scope.get("projectId") != projectId or not card or not deck or card == "card_magentic":
                raise PermissionError("Work lookup requires an authenticated Card in this Project")
            offset = reference.get("offset", 0)
            if type(offset) is not int or offset < 0:
                raise ApplicationToolError("project_work_offset_invalid")
            if kind == "PUBLISHED_WORK":
                # The existing reader checks the receiving Card's agentgraph.read
                # grant. Only a published record is addressable, never a peer's task.
                publication = await asyncio.to_thread(read_publication, project=projectId,
                                                       deck=deck, card=card, record_id=identifier)
                record = publication["record"]
                if record["record_kind"] in {"capability_request", "knowgraph_finding", "knowgraph_validation"}:
                    raise ApplicationToolError("project_reference_is_not_a_work")
                work = {"cardId": record["card_id"], "title": (record.get("details") or {}).get("title"),
                        "content": record["content"], "resultKind": "publication"}
            else:
                work = await asyncio.to_thread(read_owned_work, projectId, deck, card, identifier)
            body = work["content"]
            end = min(len(body), offset + 256)
            row = {"type": kind, "id": identifier, "title": _short(work.get("title"), 90),
                   "authorCardId": work.get("cardId", card), "content": body[offset:end], "offset": offset,
                   "nextOffset": end if end < len(body) else None, "resultKind": work["resultKind"]}
            if end < len(body):
                row["nextReference"] = {"type": kind, "id": identifier, "offset": end}
            if kind == "PUBLISHED_WORK":
                row.update(recordKind=record["record_kind"], publishedAt=record.get("created_at"),
                           evidenceAt=record.get("event_at"), verification=record.get("verification"),
                           sourceReferenceCount=len(record.get("source_references") or []),
                           hasLinks=bool(publication.get("links")))
        elif kind == "THINK":
            row = await asyncio.to_thread(_exact_think, projectId, identifier)
        elif kind == "KNOW":
            row = _know_row((await _know_payload(projectId, "get_know", uuid=identifier))["know"],
                            length=340 if neighborhood else 700)
        else:
            record = await read_document_passage(identifier, contextChars=0, projectId=projectId)
            row = _passage_row(record.get("passage", record), length=700)
        if neighborhood:
            status["NEIGHBORHOOD"] = "unlinked"
            if entity := row.get("entityId"):
                read_neighbors = _think_neighborhood if kind == "THINK" else _know_neighborhood
                try:
                    related = await asyncio.wait_for(asyncio.to_thread(read_neighbors, projectId, entity), 6)
                except TimeoutError:
                    status["NEIGHBORHOOD"] = "timeout"
                except Exception:
                    status["NEIGHBORHOOD"] = "unavailable"
                else:
                    row["relationships"] = related
                    while related and len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_RESULT_BYTES:
                        related.pop()
                    status["NEIGHBORHOOD"] = "ok" if related else "empty"
        rows = [row]
    else:
        async def knows():
            result = await _know_payload(projectId, "search_knows", query=query, max_knows=limit)
            status["KNOW"] = result.get("retrieval", {}).get("status", "ok")
            return [_know_row(item, length=180) for item in result["knows"]]

        async def passages():
            result = await search_documents(query, limit, projectId=projectId)
            return [_passage_row(item, length=180) for item in result["matches"]]

        outcomes = await asyncio.gather(
            asyncio.wait_for(asyncio.to_thread(_find_thinks, projectId, query, limit), 15),
            asyncio.wait_for(knows(), 15), asyncio.wait_for(passages(), 15), return_exceptions=True)
        ranked = []
        for kind, outcome in zip(("THINK", "KNOW", "PASSAGE"), outcomes, strict=True):
            if isinstance(outcome, asyncio.TimeoutError):
                status[kind] = "timeout"
                ranked.append([])
            elif isinstance(outcome, BaseException):
                status[kind] = "unavailable"
                ranked.append([])
            else:
                status.setdefault(kind, "ok" if outcome else "empty")
                ranked.append(outcome)
        rows = [item for group in zip_longest(*ranked) for item in group if item is not None]
    results = []
    used = 0
    seen = set()
    for row in rows:
        identity = (row["type"], row["id"])
        size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if identity not in seen and used + size <= MAX_RESULT_BYTES:
            results.append(row)
            used += size
            seen.add(identity)
        if len(results) == limit:
            break
    unavailable = any(value in {"unavailable", "timeout"} for value in status.values())
    return {"status": "partial" if unavailable else "matched" if results else "no_match",
            "results": results, "providers": status, "resultBytes": used,
            "elapsedMs": round((perf_counter() - started) * 1000)}


def project_context_operation_definitions() -> list[OperationDefinition]:
    return [OperationDefinition(
        canonical_id=TOOL, title="Retrieve bounded Project context",
        description=(
            "Choose exactly one input. Use query for search, reference for an exact Think, Know, passage or Work, "
            "or research=true alone for Main's or ThinkGraph's open research review. Never combine query and research=true. "
            "Work text is paged with nextOffset. Published Work requires the existing AgentGraph read grant "
            "and returns author, evidence time and verification status. Use agentgraph.read with the same "
            "record to reopen its source references and links. With an exact Think or Know, neighborhood=true "
            "returns supported directed relationships and distinguishes an empty neighborhood from a timed-out, "
            "unavailable or unlinked read. Main and ThinkGraph can review open research with research=true. No writes or external research."
            " Use ENTITY_WORKS with a provider Entity ID and authority. With worker.read, reopen each roster record "
            "by ownerCardId, recordId and version. Otherwise agentgraph.read lists shared Entity publications. "
            "Reopen their PUBLISHED_WORK references here. Use nextReference to continue the listing."
        ),
        parameters_schema={"type": "object", "additionalProperties": False, "properties": {
            "query": {"type": "string", "minLength": 1, "maxLength": 800},
            "reference": {"type": "object", "required": ["type", "id"], "additionalProperties": False,
                          "properties": {"type": {"enum": ["THINK", "KNOW", "PASSAGE", "WORK", "PUBLISHED_WORK", "ENTITY_WORKS"],
                                                  "description": "WORK reopens your own original. PUBLISHED_WORK reads a shared Project publication with your existing agentgraph.read grant."},
                                         "id": {"type": "string", "minLength": 1, "maxLength": 200},
                                         "authority": {"enum": ["thinkgraph", "knowgraph"]},
                                         "offset": {"type": "integer", "minimum": 0}}},
            "research": {"type": "boolean", "default": False},
            "neighborhood": {"type": "boolean", "default": False},
            "limit": {"type": "integer", "minimum": 1, "maximum": 5, "default": 4},
        }},
        handler=retrieve_project_context, access="read", available=True, grant_eligible=True,
        namespace="project", external_source_id="python_runtime",
        publishers=frozenset({"internal-plugin"}), output_schema={"type": "object"},
        annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
        dispatcher_context_arguments=frozenset({"projectId"}),
    )]
