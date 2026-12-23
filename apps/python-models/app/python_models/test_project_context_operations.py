"""Scope, type and output-bound regressions for Project context."""
# Entity: Project Knowledge Graph
# Relationship: Checks distinct evidence types, bounded snippets, authenticated scope and Main-only research review.

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from app.python_models import project_context_operations as context


def test_project_search_preserves_scope_and_compacts_all_three_sources(monkeypatch):
    think = {"type": "THINK", "id": "memory", "entity": "Battery storage", "snippet": "Hypothesis."}
    find = Mock(return_value=[think] * 5)
    monkeypatch.setattr(context, "_find_thinks", find)
    know = AsyncMock(return_value={"knows": [{"uuid": "know", "entity_uuid": "entity",
        "observation": "Observed costs.", "citation": {"title": "Report", "url": "https://example.test/a"}}]})
    monkeypatch.setattr(context, "_know_payload", know)
    passage = AsyncMock(return_value={"matches": [{"chunk_id": "chunk", "page_number": 4, "text": "x" * 5000,
        "document": {"document_id": "document", "source_name": "Report"}}]})
    monkeypatch.setattr(context, "search_documents", passage)

    result = asyncio.run(context.retrieve_project_context(query="costs", projectId="project"))
    assert [item["type"] for item in result["results"]] == ["THINK", "KNOW", "PASSAGE"]
    assert len(result["results"][-1]["snippet"]) == 180
    assert result["resultBytes"] < context.MAX_RESULT_BYTES
    find.assert_called_once_with("project", "costs", 4)
    know.assert_awaited_once_with("project", "search_knows", query="costs", max_knows=4)
    passage.assert_awaited_once_with("costs", 4, projectId="project")


def test_only_main_can_review_open_research():
    with pytest.raises(PermissionError, match="research review belongs to Main"):
        asyncio.run(context.retrieve_project_context(research=True, projectId="project"))
    definition, = context.project_context_operation_definitions()
    assert definition.annotations["readOnlyHint"]
    assert definition.access == "read" and definition.grant_eligible
    assert not definition.grant_profiles


@pytest.mark.parametrize("winner, distribution, expected", [
    ("entity_0", {"entity_0": 0.82, "entity_1": 0.11, "none": 0.07}, ["tg"]),
    ("none", {"entity_0": 0.10, "entity_1": 0.10, "none": 0.80}, []),
    ("unknown", {"entity_0": 0.82, "entity_1": 0.11, "none": 0.07}, []),
])
def test_visual_attention_keeps_only_exact_provider_entities(monkeypatch, winner, distribution, expected):
    import httpx

    monkeypatch.setenv("JEV_LANGUAGE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-key")
    think = {"entityId": "tg", "entity": "Storage", "snippet": "Capacity estimate."}
    find = Mock(return_value=[think, think, {"snippet": "Unattached."}])
    know = AsyncMock(return_value=[{"uuid": "know", "entity_uuid": "kg", "observation": "Measured capacity."}])
    monkeypatch.setattr(context, "_find_thinks", find)
    monkeypatch.setattr(context.graphiti, "visual_attention_knows", know)
    response = Mock()
    response.json.return_value = {"answers": {"attention": {"type": "choice", "choice": winner, "probabilities": distribution}}}
    client = AsyncMock()
    client.__aenter__.return_value.post = AsyncMock(return_value=response)
    monkeypatch.setattr(httpx, "AsyncClient", Mock(return_value=client))

    result = asyncio.run(context.read_visual_attention("exact-project", "What is our capacity?"))
    assert [item["nativeId"] for item in result["entities"]] == expected
    assert result["status"] == ("unavailable" if winner == "unknown" else "matched" if expected else "empty")
    find.assert_called_once_with("exact-project", "What is our capacity?", 8)
    know.assert_awaited_once_with("exact-project", "What is our capacity?", 8)
    candidates = client.__aenter__.return_value.post.await_args.kwargs["json"]["state"]["canonical_entity_options"]
    assert len(candidates) == 2


def test_owned_work_retrieval_preserves_text_and_binds_saved_card_scope(monkeypatch):
    from . import agentgraph_records

    body = "First line.\n\n" + "Evidence " * 60
    read = Mock(return_value={"content": body, "resultKind": "report", "title": "Evidence"})
    monkeypatch.setattr(agentgraph_records, "read_owned_work", read)
    monkeypatch.setattr(context.mcp_auth, "internal_mcp_principal", lambda: {"kind": "card-runtime"})
    monkeypatch.setattr(context.mcp_auth, "authenticated_project_context",
                        lambda: {"projectId": "p", "deckId": "d", "callerCardId": "worker"})
    reference = {"type": "WORK", "id": "retained", "offset": 2}
    result = asyncio.run(context.retrieve_project_context(reference=reference, projectId="p"))
    read.assert_called_once_with("p", "d", "worker", "retained")
    assert result["results"][0]["content"] == body[2:258]
    assert result["results"][0]["nextOffset"] == 258
    with pytest.raises(PermissionError):
        asyncio.run(context.retrieve_project_context(reference=reference, projectId="other"))
    read.assert_called_once()


def test_published_work_uses_receivers_grant_and_retains_producer(monkeypatch):
    from . import agentgraph_records as records

    monkeypatch.setattr(context.mcp_auth, "internal_mcp_principal", lambda: {"kind": "card-runtime"})
    monkeypatch.setattr(context.mcp_auth, "authenticated_project_context",
                        lambda: {"projectId": "p", "deckId": "d", "callerCardId": "reader"})
    lookup = Mock(return_value={
        "record": {"card_id": "producer", "record_kind": "report", "content": "line one\nline two",
                   "event_at": "2026-11-24T12:00:00+00:00", "source_references": ["source-a"],
                   "verification": "attributed_publication_not_independent_verification"},
        "links": [{"source_id": "other", "target_id": "publication"}],
    })
    monkeypatch.setattr(records, "read", lookup)
    reference = {"type": "PUBLISHED_WORK", "id": "publication"}
    result = asyncio.run(context.retrieve_project_context(reference=reference, projectId="p"))
    lookup.assert_called_once_with(project="p", deck="d", card="reader", record_id="publication")
    assert result["results"][0]["authorCardId"] == "producer"
    assert result["results"][0]["content"] == "line one\nline two"
    assert result["results"][0]["evidenceAt"] == "2026-11-24T12:00:00+00:00"
    assert result["results"][0]["sourceReferenceCount"] == 1
    assert result["results"][0]["hasLinks"] is True
    assert result["results"][0]["verification"] == "attributed_publication_not_independent_verification"
    lookup.side_effect = context.ApplicationToolError("agentgraph_saved_card_grant_required")
    with pytest.raises(context.ApplicationToolError, match="grant_required"):
        asyncio.run(context.retrieve_project_context(reference=reference, projectId="p"))


def test_subject_reader_preserves_pinned_original_and_authorized_cursor(monkeypatch):
    from app.python_models import worker_records
    monkeypatch.setattr(context.mcp_auth, "internal_mcp_principal", lambda: {"kind":"card-runtime"})
    monkeypatch.setattr(context.mcp_auth, "authenticated_project_context",
                        lambda: {"projectId":"p","deckId":"deck","callerCardId":"consumer"})
    entry = {"recordId":"record","ownerCardId":"author","version":2,"title":"Balance study","recordedAt":"2025-01-01"}
    lookup = Mock(return_value={"records":[entry],"nextOffset":3})
    monkeypatch.setattr(worker_records, "worker_work_page", lookup)
    reference = {"type":"ENTITY_WORKS","id":"entity","authority":"knowgraph","offset":2}
    result = asyncio.run(context.retrieve_project_context(reference=reference, limit=1, projectId="p"))
    lookup.assert_called_once_with("p","deck",subject={"id":"entity","authority":"knowgraph"},reader="consumer",offset=2,limit=1)
    assert result["results"][0]["records"] == [entry]
    assert result["results"][0]["nextReference"] == {**reference,"offset":3}
    with pytest.raises(PermissionError):
        asyncio.run(context.retrieve_project_context(reference=reference,projectId="another"))


def test_entity_publications_open_without_worker_table_access(monkeypatch):
    from . import agentgraph_records, worker_records
    scope = {"projectId":"p", "deckId":"d", "callerCardId":"designer",
             "grantedTools":["project.retrieve", "agentgraph.read"]}
    monkeypatch.setattr(context.mcp_auth, "internal_mcp_principal", lambda: {"kind":"card-runtime"})
    monkeypatch.setattr(context.mcp_auth, "authenticated_project_context", lambda: scope)
    workers = Mock(side_effect=AssertionError("private worker access"))
    monkeypatch.setattr(worker_records, "worker_work_page", workers)
    publications = Mock(return_value={"works":[dict(card_id="owner", record_id=str(i), title="Report",
                                                   created_at="2026-12-16") for i in range(3)], "nextOffset":None})
    monkeypatch.setattr(agentgraph_records, "read_subject_work", publications)
    ref = {"type":"ENTITY_WORKS", "authority":"thinkgraph", "id":"entity"}
    result = asyncio.run(context.retrieve_project_context(projectId="p", reference=ref, limit=2))
    publications.assert_called_once_with("p","d",{"authority":"thinkgraph","id":"entity"},reader="designer",offset=0)
    row, = result["results"]
    assert row["source"] == "publications" and row["nextReference"] == {**ref,"offset":2}
    assert row["records"][0]["reference"] == {"type":"PUBLISHED_WORK","id":"0"}
    assert row["records"][0]["ownerCardId"] == "owner"
    publications.side_effect = context.ApplicationToolError("agentgraph_saved_card_grant_required")
    with pytest.raises(context.ApplicationToolError, match="grant_required"):
        asyncio.run(context.retrieve_project_context(reference=ref,projectId="p"))
    with pytest.raises(PermissionError):
        asyncio.run(context.retrieve_project_context(reference=ref,projectId="other"))
    workers.assert_not_called()


def test_exact_know_can_include_existing_directed_neighborhood(monkeypatch):
    know = AsyncMock(return_value={"know": {"uuid": "know", "entity_uuid": "entity", "observation": "Observed."}})
    related = [{"id": "edge", "from": "neighbor", "to": "entity", "relation": "SUPPORTS"}]
    lookup = Mock(return_value=related)
    monkeypatch.setattr(context, "_know_payload", know)
    monkeypatch.setattr(context, "_know_neighborhood", lookup)
    result = asyncio.run(context.retrieve_project_context(reference={"type": "KNOW", "id": "know"},
                                                         neighborhood=True, projectId="project"))
    know.assert_awaited_once_with("project", "get_know", uuid="know")
    lookup.assert_called_once_with("project", "entity")
    assert result["results"][0]["relationships"] == related
    assert result["resultBytes"] <= context.MAX_RESULT_BYTES
    with pytest.raises(context.ApplicationToolError, match="project_neighborhood_requires_exact_graph_reference"):
        asyncio.run(context.retrieve_project_context(query="cost", neighborhood=True, projectId="project"))


def test_exact_think_neighborhood_requires_a_persisted_entity(monkeypatch):
    think = {"type": "THINK", "id": "memory", "entityId": "canonical", "snippet": "Hypothesis."}
    monkeypatch.setattr(context, "_exact_think", Mock(return_value=think))
    lookup = Mock(return_value=[{"id": "edge", "from": "canonical", "to": "neighbor"}])
    monkeypatch.setattr(context, "_think_neighborhood", lookup)
    reference = {"type": "THINK", "id": "memory"}
    result = asyncio.run(context.retrieve_project_context(reference=reference, neighborhood=True, projectId="project"))
    lookup.assert_called_once_with("project", "canonical")
    assert result["results"][0]["relationships"][0]["id"] == "edge"
    del think["entityId"]
    lookup.reset_mock()
    result = asyncio.run(context.retrieve_project_context(reference=reference, neighborhood=True, projectId="project"))
    lookup.assert_not_called()
    assert result["providers"]["NEIGHBORHOOD"] == "unlinked"


def test_know_read_survives_neighborhood_timeout(monkeypatch):
    monkeypatch.setattr(context, "_know_payload",
                        AsyncMock(return_value={"know": {"uuid": "k", "entity_uuid": "e", "observation": "Evidence."}}))
    monkeypatch.setattr(context, "_know_neighborhood", Mock(side_effect=TimeoutError))
    result = asyncio.run(context.retrieve_project_context(reference={"type": "KNOW", "id": "k"},
                                                         neighborhood=True, projectId="p"))
    assert result["status"] == "partial"
    assert result["providers"]["NEIGHBORHOOD"] == "timeout"
    assert result["results"][0]["snippet"] == "Evidence."


def test_main_research_review_uses_authenticated_role_and_project(monkeypatch):
    monkeypatch.setattr(context.mcp_auth, "internal_mcp_principal",
                        lambda: {"kind": "card-runtime", "profile": "main"})
    monkeypatch.setattr(context.mcp_auth, "authenticated_project_context", lambda: {"projectId": "project"})
    lookup = Mock(return_value=[{"type": "THINK", "id": "memory", "question": "What changed?"}])
    monkeypatch.setattr(context, "_research_requests", lookup)
    result = asyncio.run(context.retrieve_project_context(research=True, limit=3, projectId="project"))
    assert result["results"][0]["id"] == "memory"
    lookup.assert_called_once_with("project", 3)
    with pytest.raises(PermissionError, match="research review belongs to Main"):
        asyncio.run(context.retrieve_project_context(research=True, projectId="other"))


def test_thinkgraph_can_review_its_own_open_research(monkeypatch):
    monkeypatch.setattr(context.mcp_auth, "internal_mcp_principal",
                        lambda: {"kind": "card-runtime", "profile": "thinkgraph"})
    monkeypatch.setattr(context.mcp_auth, "authenticated_project_context", lambda: {"projectId": "project"})
    lookup = Mock(return_value=[{"type": "THINK", "id": "memory", "question": "What changed?"}])
    monkeypatch.setattr(context, "_research_requests", lookup)
    result = asyncio.run(context.retrieve_project_context(research=True, limit=3, projectId="project"))
    assert result["results"][0]["id"] == "memory"
    lookup.assert_called_once_with("project", 3)


def test_neighborhood_keeps_edge_and_neighbor_evidence_distinct():
    nodes = [{"id": "neighbor", "label": "Grid storage", "properties": {"supportingRecords": [
        {"id": "other-authority", "authority": "thinkgraph"}, {"id": "know-record", "authority": "knowgraph"},
    ]}}]
    edges = [{"id": "edge", "from": "neighbor", "to": "center", "type": "SUPPORTS"}]
    assert context._incident_rows("center", nodes, edges, "KNOW", "from", "to", "type") == [{
        "id": "edge", "from": "neighbor", "to": "center", "relatedEntityId": "neighbor",
        "relatedEntity": "Grid storage", "relation": "SUPPORTS", "relatedReference": {"type": "KNOW", "id": "know-record"},
    }]
