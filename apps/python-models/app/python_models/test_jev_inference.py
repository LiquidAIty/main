"""Graph decisions must never silently switch account or graph authority."""
# Entity: Jev Decisions
# Relationship: Verifies account-only graph routing, strict choices, bounded correction, identity and failure handling.
# Entity: Project Knowledge Graph
# Relationship: Checks visual attention against scoped Graphiti candidates and excludes foreign Entities and paid reranking.

import asyncio
from contextlib import nullcontext
import json
from time import monotonic
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app import mcp_auth, mcp_graphiti_provider as graphiti
from app.python_models import jev_inference as inference, knowgraph_jev as know
from app.python_models import project_context_operations as context
from app.python_models import thinkgraph_relationship_classification as think
from app.python_models.jev_edge_ontology import SHARED_JEV_RELATIONSHIPS


@pytest.fixture
def account(monkeypatch):
    monkeypatch.setenv("JEV_LANGUAGE_PROVIDER", "chatgpt-account")
    monkeypatch.setenv("OPENROUTER_API_KEY", "unused-test-key")
    monkeypatch.setattr(think.httpx, "Client", Mock(side_effect=AssertionError("paid request")))
    monkeypatch.setattr(think.httpx, "AsyncClient", Mock(side_effect=AssertionError("paid request")))


def test_production_and_account_selection_are_reversible(monkeypatch):
    monkeypatch.delenv("JEV_LANGUAGE_PROVIDER", raising=False)
    assert inference.graph_model() == "typesafe/jev-1.13"
    monkeypatch.setenv("JEV_LANGUAGE_PROVIDER", "chatgpt-account")
    assert inference.graph_model() == "gpt-6-luna"
    monkeypatch.setenv("JEV_LANGUAGE_PROVIDER", "openrouter")
    assert inference.graph_model() == "typesafe/jev-1.13"
    for invalid in ("", "automatic", "openai-api"):
        monkeypatch.setenv("JEV_LANGUAGE_PROVIDER", invalid)
        with pytest.raises(inference.DecisionError):
            inference.graph_model()


def _response(answer):
    return nullcontext(SimpleNamespace(get_final_response=lambda: SimpleNamespace(
        model="gpt-6-luna", id="r", status="completed", output_text=json.dumps(answer), usage=None)))


@pytest.mark.parametrize("invalid", [
    {"choice": "foreign"}, {"confidence": True}, {"confidence": 1.1},
    {"probabilities": {"A": .9, "B": .11}}, {"probabilities": {"A": .1, "B": .9}},
    {"probabilities": {"A": 1, "B": 0, "extra": 0}}, {"probabilities": {"A": 1}},
    {"probabilities": {"A": True, "B": False}}, {"field": "not supplied"},
])
def test_account_corrects_once_and_validates_exact_ids(invalid):
    good = {"choice": "A", "confidence": .72, "probabilities": {"A": .9, "B": .1}}
    spec = {"instructions": "Choose one.", "criteria": {"A": "a", "B": "b"}}
    client = Mock()
    invalid = _response({**good, **invalid})
    client.responses.stream.side_effect = [invalid, _response(good)]
    result = inference._classify(client, "attention", spec, {"message": "evidence"}, monotonic() + 10)
    assert result["answers"]["attention"] == {"type": "choice", **good}
    assert client.responses.stream.call_count == 2
    sent = client.responses.stream.call_args.kwargs
    assert sent["model"] == "gpt-6-luna" and sent["reasoning"] == {"effort": "medium"}
    assert sent["store"] is False and sent["text"]["format"]["strict"] is True
    assert json.loads(sent["input"][0]["content"])["evidence"] == {"message": "evidence"}
    client.responses.stream.reset_mock()
    client.responses.stream.side_effect = [invalid, invalid]
    with pytest.raises(inference.DecisionError, match="response_invalid"):
        inference._classify(client, "relationship", spec, {}, monotonic() + 10)
    assert client.responses.stream.call_count == 2


def _choice(body, *, timeout):
    name, = body["questions"]
    keys = body["questions"][name]["criteria"]
    winner = "entity_0" if name == "attention" else "CONSTRAINS"
    return {"provider": "openai-codex", "model": "gpt-6-luna",
            "answers": {name: {"type": "choice", "choice": winner, "confidence": .88,
                               "probabilities": {k: float(k == winner) for k in keys}}}}


def _fact():
    return {"graphitiFactUuid": "f", "graphitiRelation": "RELATED_TO",
            "sourceEntity": {"name": "Limit", "uuid": "x"}, "targetEntity": {"name": "Flow", "uuid": "y"},
            "fact": "The limit bounds flow."}


def _think():
    return think.classify_relationship("Limit", "Flow", {"userMessage": "Limit flow.", "mainResponse": "OK"},
        "Flow is capped.", {}, "The limit bounds flow.", relationship_vocabulary=SHARED_JEV_RELATIONSHIPS)


def test_both_graphs_keep_identity_direction_and_separate_confidence(account, monkeypatch):
    classify = Mock(side_effect=_choice)
    for module in (think, know):
        monkeypatch.setattr(module, "luna_choice", classify)
    monkeypatch.delenv("OPENROUTER_API_KEY")
    decision = _think()
    fact, = know.classify_knowgraph_facts([_fact()])
    for item in (decision, fact):
        assert item["requested_model"] == item["resolved_model"] == "gpt-6-luna"
        assert item["provider"] == "openai-codex" and item["winner"] == "CONSTRAINS"
        assert item["label_confidence"] == 1
    assert decision["confidence"] == fact["provider_confidence"] == .88
    assert fact["graphitiFactUuid"] == "f"
    before, after = [call.args[0]["state"] for call in classify.call_args_list]
    assert before["source_node_a"] == after["source_entity_a"]["name"] == "Limit"
    assert before["target_node_b"] == after["target_entity_b"]["name"] == "Flow"


def test_account_failure_does_not_fall_through_to_paid_provider(account, monkeypatch):
    fail = Mock(side_effect=inference.DecisionError("jev_account_sign_in_required"))
    for module in (think, know, inference):
        monkeypatch.setattr(module, "luna_choice", fail)
    with pytest.raises(think.JevRelationshipError, match="sign_in_required"):
        _think()
    fact, = know.classify_knowgraph_facts([_fact()])
    assert fact["failure_reason"] == "jev_account_sign_in_required" and "winner" not in fact
    monkeypatch.setattr(context, "_find_thinks", lambda *a: [{"entityId": "x", "snippet": "flow"}])
    monkeypatch.setattr(graphiti, "visual_attention_knows", AsyncMock(return_value=[]))
    attention = asyncio.run(context.read_visual_attention("p", "flow"))
    assert attention["reason"] == "jev_account_sign_in_required" and attention["entities"] == []
    assert fail.call_count == 3


def test_visual_attention_reads_only_owned_group_without_mcp_impersonation(account, monkeypatch):
    from graphiti_core.knows import KnowNode
    match = SimpleNamespace(group_id="liquidaity-p", uuid="f", entity_uuid="y", content="flow")
    search = AsyncMock(return_value=[SimpleNamespace(group_id="liquidaity-other"), match])
    monkeypatch.setattr(KnowNode, "search", search)
    rank = AsyncMock()
    provider = SimpleNamespace(graphiti_client=SimpleNamespace(driver=object(), cross_encoder=SimpleNamespace(rank=rank)),
        _know_result=lambda node: {"uuid": node.uuid, "observation": node.content, "entity_uuid": node.entity_uuid})
    monkeypatch.setattr(graphiti, "ensure_graphiti_service", AsyncMock())
    monkeypatch.setattr(graphiti, "_GRAPHITI_MODULE", provider)
    monkeypatch.setattr(context, "_find_thinks", lambda *a: [])
    monkeypatch.setattr(inference, "luna_choice", _choice)
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: None)
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: None)
    result = asyncio.run(context.read_visual_attention("p", "flow"))
    assert result["entities"] == [{"authority": "knowgraph", "nativeId": "y", "probability": 1}]
    assert search.await_args.kwargs == {"group_id": "liquidaity-p", "limit": 8}
    args = {"group_id": "liquidaity-p", "query": "flow"}
    with pytest.raises(PermissionError):
        asyncio.run(graphiti.call_graphiti_tool("search_knows", args))
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: {"projectId": "p"})
    search.return_value = [match]
    read = asyncio.run(graphiti.call_graphiti_tool("search_knows", args))
    assert read.structured_content["result"]["retrieval"]["reason"] == "external_reranker_disabled"
    rank.assert_not_awaited()
