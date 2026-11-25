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
    assert "card_magentic" not in definition.grant_profiles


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
