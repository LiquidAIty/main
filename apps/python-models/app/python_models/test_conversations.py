"""Real disposable Engraphis storage checks; no product conversations or agent runs."""
# Graph + less = more: less code that does the same work as more code is more useful.
# Entity names the feature; Relationship explains why this file belongs and what it contributes.
# Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
# Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
# Entity: Main Chat
# Relationship: Verifies exact message storage, transactions, deduplication, isolation and persistent readback.
# Entity: ThinkGraph
# Relationship: Verifies explicit stored-pair preparation and settlement preserve source chunks, same-pass research indication, exact Think attachment, and historical metadata without agent delivery.
# Entity: Jev Decisions
# Relationship: Checks the shared Entity list and yes/no decision before automatic ThinkGraph delivery.
# Entity: Personal Context
# Relationship: Verifies direct private-context quotation and ownership constraints remain separate from Entities and the completed-pair Think flow.

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from engraphis.service import MemoryService

from app.python_models import conversations
from app.python_models import engraphis, engraphis_operations
from app.python_models import thinkgraph_completed_pair_settlement as settlement
from app.python_models import thinkgraph_completed_pair_preparation as preparation


@pytest.fixture
def archive(tmp_path, monkeypatch):
    path = tmp_path / "engraphis.sqlite"
    service = MemoryService.create(str(path))
    for module in (conversations, engraphis, engraphis_operations, preparation, settlement):
        monkeypatch.setattr(module, "get_service", lambda _project: service)
    for module in (engraphis, engraphis_operations):
        monkeypatch.setattr(module, "project_principal", lambda _project: {"id": "owner-one"})
    yield service, path
    service.close()


def call(action, project="project-one", conversation="chat-one", **arguments):
    return conversations.conversation_operation(project, action, {"conversationId": conversation, **arguments})


def user(text="  Exact question α.\n", **extra):
    return {"role": "user", "content": text, "speaker": {"kind": "user", "label": "You"},
            "providerContinuationRef": "session-one", **extra}


def reply(**extra):
    return {"role": "assistant", "content": "Exact answer.", "providerMessageId": "hermes:main:row:5",
            "speaker": {"kind": "card", "label": "Main", "cardId": "main", "profile": "main"},
            "providerContinuationRef": "session-one", "linkedEvidenceIds": ["source-one"], **extra}


def test_full_conversation_exact_readback_reopen_and_no_memories(archive, monkeypatch):
    service, path = archive
    question = call("append", messages=[user(messageId=f"msg_{uuid4()}")])[0]
    answer = call("reply", message=reply())["message"]
    followup = call("append", messages=[user("Next question.")])[0]
    assert question["content"] == "  Exact question α.\n"
    assert answer["visibleActivities"][0]["profile"] == "main"
    assert answer["linkedEvidenceIds"] == ["source-one"]
    expected = [question, answer, followup]
    assert call("read") == expected
    assert [item["seq"] for item in expected] == [1, 2, 3]
    assert service.store.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0
    assert service.store.conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 0
    service.close()
    reopened = MemoryService.create(str(path))
    monkeypatch.setattr(conversations, "get_service", lambda _project: reopened)
    try:
        assert call("read") == expected
    finally:
        reopened.close()


def test_concurrent_duplicate_replies_and_scope_isolation(archive):
    call("append", messages=[user()])
    with ThreadPoolExecutor(max_workers=4) as executor:
        receipts = list(executor.map(lambda _: call("reply", message=reply()), range(8)))
    assert sum(item["inserted"] for item in receipts) == 1
    assert len(call("read")) == 2
    assert call("read", project="project-two") == []


def test_hook_pair_reuses_saved_thinkgraph_process_without_main_database(archive, monkeypatch):
    from app.python_models import thinkgraph_automatic as automatic
    received = []
    def process(project, arguments, saved):
        received.append((project, arguments, saved))
        return {"status": "completed", "thinkMemoryIds": []}
    monkeypatch.setattr(automatic, "_automatic_run", process)
    args = ("project-one", "main", "session-one", "turn-one",
            "Kronos forecasts prices.", "Forecasts need out-of-sample testing.",
            "2026-11-06T18:00:00.000Z")
    result = automatic.process_completed_turn(*args)
    assert result["ok"] is True
    saved = received[0][2]
    assert [item["content"] for item in saved] == [
        "Kronos forecasts prices.", "Forecasts need out-of-sample testing.",
    ]
    assert all(item["hermesSource"] == {
        "profile": "main", "turnId": "turn-one", "hook": "post_llm_call",
    } for item in saved)
    automatic.process_completed_turn(*args)
    assert len(call("read", conversation="session-one")) == 2
    with pytest.raises(automatic.AutomaticThinkGraphError, match="thinkgraph_producer_ineligible"):
        automatic.process_completed_turn(args[0], "thinkgraph", *args[2:])
    assert call("read", conversation="chat-two") == []


def test_magnetic_direct_turn_does_not_enter_think_capture(archive, monkeypatch):
    from app.python_models import saved_cards, thinkgraph_automatic as automatic

    monkeypatch.setattr(saved_cards, "load_deck", lambda *_: {"deck": {"nodes": [
        {"id": "main", "runtime": {"kind": "hermes", "mode": "main", "profile": "main"}},
        {"id": "card_magentic", "runtime": {"kind": "hermes", "mode": "magentic_one", "profile": "card_magentic"}},
    ], "edges": []}})
    result = automatic.process_completed_turn("project-one", "card_magentic", "session-one", "turn-one",
        "Coordinate the mission.", "The mission has been coordinated.", "2026-11-06T18:00:00.000Z")
    assert result["status"] == "skipped"
    assert result["thinkMemoryIds"] == []
    assert call("read", conversation="session-one") == []


def test_failed_batch_rolls_back_sequence_and_content(archive):
    call("append", messages=[user()])
    with pytest.raises(ValueError, match="message_id_invalid"):
        call("append", messages=[user("Must roll back."), user(messageId="invalid")])
    assert len(call("read")) == 1
    assert call("append", messages=[user("Next valid message.")])[0]["seq"] == 2


def test_hook_pair_keeps_exact_turn_identity_and_excludes_the_next_question(archive):
    first = conversations.record_hook_pair("project-one", profile="main", session_id="chat",
        turn_id="first", user_message="Compare forecasts and backtests.",
        assistant_response="Both need a cost-aware evaluation.", completed_at="2026-11-06T18:00:00.000Z")
    conversations.record_hook_pair("project-one", profile="main", session_id="chat",
        turn_id="next", user_message="A different question.", assistant_response="A different answer.",
        completed_at="2026-11-06T18:01:00.000Z")
    pair = conversations.read_pair("project-one", "chat", [first[0]["messageId"]], first[1]["messageId"])
    assert pair["userMessage"] == "Compare forecasts and backtests."
    assert pair["mainResponse"] == "Both need a cost-aware evaluation."
    with pytest.raises(ValueError, match="hermes_pair_content_changed"):
        conversations.record_hook_pair("project-one", profile="main", session_id="chat",
            turn_id="first", user_message="Changed question.", assistant_response="Changed answer.",
            completed_at="2026-11-06T18:00:00.000Z")
    assert len(call("read", conversation="chat")) == 4


@pytest.mark.parametrize("status", ["queued", "settled", None])
def test_thinkgraph_rpc_timeout_reconciles_only_the_original_receipt(tmp_path, monkeypatch, status):
    import sys
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock
    from app.python_models import thinkgraph_automatic as automatic

    delivery_id = "e" * 64
    result = {"admission_id": "original", "session_id": "session", "status": "settled"}
    deliver = Mock(side_effect=TimeoutError)
    read = Mock(return_value={**result, "status": status} if status else None)
    wait = Mock(return_value=result)
    relay = SimpleNamespace(authority_delivery=deliver, read_delivery_result=read, await_delivery=wait)
    monkeypatch.setitem(sys.modules, "tools.bot_live_delivery", relay)
    monkeypatch.setitem(sys.modules, "persistence_assembly", SimpleNamespace(
        open_persistence_reader=lambda home: nullcontext(None)))
    monkeypatch.setitem(sys.modules, "gateway.session_results", SimpleNamespace(
        admission_result=lambda store, key: {"result": {"completed": True, "final_response": "Done",
                                                       "model": "fixture", "provider": "fixture"}}))
    payload = {"profileHome": str(tmp_path), "deliveryId": delivery_id, "profile": "thinkgraph",
               "message": "one completed pair", "timeoutSeconds": 15}
    if status:
        assert automatic._bridge_deliver(payload)["admissionId"] == "original"
    else:
        with pytest.raises(automatic.AutomaticThinkGraphError, match="thinkgraph_delivery_unconfirmed"):
            automatic._bridge_deliver(payload)
    deliver.assert_called_once()
    read.assert_called_once_with(tmp_path.resolve(), delivery_id)
    if status == "queued":
        wait.assert_called_once_with(tmp_path.resolve(), delivery_id, 15)
    else:
        wait.assert_not_called()


@pytest.mark.parametrize("answer,expected", [("yes","yes"),("no","no"),("unknown","unavailable")])
def test_jev_uses_the_agent_entity_map_and_only_the_completed_pair(monkeypatch,answer,expected):
    import httpx
    from . import project_entity_map, thinkgraph_automatic as automatic
    entities = [{"name":name,"id":str(i),"providers":[{"authority":"thinkgraph","id":str(i)}]}
                for i,name in enumerate(["Silver"] + [f"Subject {i}" for i in range(9)])]
    def shared(project):
        assert project == "project"
        return {"entities":entities}
    def decide(_client,url,*,headers,json):
        assert json["state"] == {"entities":entities,"user":"Hello","main":"Silver"}
        assert set(json["questions"]["capture"]["criteria"]) == {"yes","no"}
        values = {"yes":0.9,"no":0.1} if answer=="yes" else {"yes":0.1,"no":0.9}
        return httpx.Response(200,request=httpx.Request("POST",url),json={"answers":{"capture":{
            "type":"choice","choice":answer,"probabilities":values}}})
    monkeypatch.setattr(project_entity_map,"open_project_entity_map",shared)
    monkeypatch.setattr(httpx.Client,"post",decide)
    monkeypatch.setenv("OPENROUTER_API_KEY","fixture")
    pair = {"userMessage":"Hello","mainResponse":"Silver","conversationId":"private"}
    assert automatic._project_subject_choice("project",pair) == expected
    entities.pop()
    assert automatic._project_subject_choice("project",pair) == "below_entity_minimum"
    entities.clear()
    assert automatic._project_subject_choice("project",pair) == "below_entity_minimum"


@pytest.mark.parametrize("decision", ["yes", "unavailable", "below_entity_minimum"])
def test_automatic_delivery_uses_chunks_of_the_exact_completed_pair(archive, monkeypatch, decision):
    from app.python_models import thinkgraph_automatic as automatic
    monkeypatch.setattr(automatic, "_project_subject_choice", lambda *_: decision)

    monkeypatch.setattr(automatic, "_saved_authority", lambda _project, saved: {
        "users": [saved[0]], "assistant": saved[1], "thinkGraphProfile": "thinkgraph", "projectName": "Silver recovery",
    })
    monkeypatch.setattr(automatic, "_profile_home", lambda profile: profile)
    deliveries = []

    def deliver(payload, *, timeout):
        deliveries.append(payload)
        return {"admissionId": "fixture-admission"}

    monkeypatch.setattr(automatic, "_bridge_request", deliver)
    conversations.record_hook_pair("project-one", profile="main", session_id="chat", turn_id="first",
        user_message="Unrelated question.", assistant_response="Unrelated answer.",
        completed_at="2026-11-06T18:00:00.000Z")
    result = automatic.process_completed_turn("project-one", "main", "chat", "second",
        "What improved recovered silver?", "Compare recovered ounces per tonne.", "2026-11-06T18:01:00.000Z")
    message = deliveries[0]["message"]
    assert result["operation"] == "no_write"
    assert "USER [msg_" in message and "MAIN [msg_" in message
    assert "What improved recovered silver?" in message
    assert 'Current Project name (data): "Silver recovery"' in message
    assert "make zero Thinks" in message
    assert "Compare recovered ounces per tonne." in message
    assert "Unrelated" not in message


def test_subject_decision_precedes_preparation_and_delivery(archive, monkeypatch):
    from app.python_models import thinkgraph_automatic as automatic
    monkeypatch.setattr(automatic, "_saved_authority", lambda project, saved: {
        "users": [saved[0]], "assistant": saved[1], "thinkGraphProfile": "thinkgraph", "projectName": "Silver"})
    def choose(project, pair):
        assert (project,pair["userMessage"],pair["mainResponse"]) == ("project-one","Hello","Hi")
        return "no"
    monkeypatch.setattr(automatic, "_project_subject_choice", choose)
    monkeypatch.setattr(conversations, "register_source_pair", lambda *_: pytest.fail("prepared skipped pair"))
    monkeypatch.setattr(automatic, "_bridge_request", lambda *_a,**_k: pytest.fail("delivered skipped pair"))
    result = automatic.process_completed_turn("project-one", "main", "chat", "hello", "Hello", "Hi",
                                               "2026-11-06T18:01:00.000Z")
    assert result["ok"] and result["reason"] == "no_project_subject" and not result["changed"]


def test_historical_worker_pair_stays_readable_without_another_automatic_write(archive, monkeypatch):
    from app.python_models import thinkgraph_automatic as automatic

    deliveries = []
    monkeypatch.setattr(automatic, "_profile_home", lambda profile: profile)
    monkeypatch.setattr(automatic, "_bridge_request", lambda payload, **kwargs:
        deliveries.append(payload) or {"admissionId": "exact-worker-fixture"})
    pair = conversations.record_hook_pair("project-one", profile="analyst", session_id="worker-session",
        turn_id="worker:run:7", user_message="Check the filing's stated measure.",
        assistant_response="Use the reported operating measure.", completed_at="2026-11-06T18:00:00.000Z",
        producer={"kind": "card", "label": "Analyst", "cardId": "card-analyst", "profile": "analyst"},
        worker_origin={"source": {"cardId": "card-analyst", "taskId": "t_exact"}, "recordIds": [], "artifacts": []})
    request_ids, response_id = [pair[0]["messageId"]], pair[1]["messageId"]
    result = automatic._run_completed_pair("project-one", "worker-session", request_ids, response_id, "thinkgraph")
    assert result["status"] == "skipped"
    assert deliveries == []
    stored = conversations.read_pair("project-one", "worker-session", request_ids, response_id)
    assert stored["workerOrigin"]["source"] == {"cardId": "card-analyst", "taskId": "t_exact"}


def test_duplicate_message_identity_is_rejected_across_conversations(archive):
    identifier = f"msg_{uuid4()}"
    call("append", messages=[user(messageId=identifier)])
    with pytest.raises(ValueError, match="message_id_duplicate"):
        call("append", conversation="chat-two", messages=[user(messageId=identifier)])
    assert call("read", conversation="chat-two") == []


def test_exact_status_settlement_preserves_other_fields(archive):
    saved = call("append", messages=[user(status="pending", providerMessageId="submission-one")])[0]
    with pytest.raises(ValueError, match="settlement_mismatch"):
        call("settle", messageId=saved["messageId"], providerMessageId="wrong", status="complete")
    completed = call("settle", messageId=saved["messageId"], providerMessageId="submission-one", status="complete")
    assert completed == {**saved, "status": "complete", "completedAt": completed["completedAt"]}
    assert completed["completedAt"]
    assert call("read") == [completed]


def test_no_old_conversation_import_or_seeding(archive):
    with pytest.raises(ValueError, match="operation_invalid"):
        call("import", messages=[user("Old test conversation.")])
    with pytest.raises(ValueError, match="history_import_disabled"):
        call("append", messages=[user()], seedMessages=[user("Old test conversation.")])
    assert call("read") == []


def test_explicit_pair_is_not_inferred_from_latest_messages(archive):
    question = call("append", messages=[user("First question.")])[0]
    answer = call("reply", message=reply())["message"]
    call("append", messages=[user("Later unrelated question.")])
    pair = conversations.read_pair("project-one", "chat-one", [question["messageId"]], answer["messageId"])
    assert pair["userMessage"] == "First question."
    assert pair["mainResponse"] == answer["content"]
    with pytest.raises(ValueError, match="source_mismatch"):
        conversations.read_pair("project-two", "chat-one", [question["messageId"]], answer["messageId"])
    with pytest.raises(ValueError, match="source_mismatch"):
        conversations.read_pair("project-one", "chat-one", [answer["messageId"]], question["messageId"])


def test_pair_rejects_wrong_session_and_reordered_sources(archive):
    first, second = call("append", messages=[user("First"), user("Second")])
    other = call("append", messages=[user("Other session", providerContinuationRef="other")])[0]
    answer = call("reply", message=reply())["message"]
    with pytest.raises(ValueError, match="order_invalid"):
        conversations.read_pair("project-one", "chat-one", [second["messageId"], first["messageId"]], answer["messageId"])
    with pytest.raises(ValueError, match="source_mismatch"):
        conversations.read_pair("project-one", "chat-one", [other["messageId"]], answer["messageId"])


def test_stored_pair_reuses_preparation_without_tool_or_graph_write(archive, monkeypatch):
    from app.python_models import engraphis_operations as operations
    from app.python_models import thinkgraph_completed_pair_preparation as preparation
    service, _ = archive
    monkeypatch.setattr(preparation, "get_service", lambda _project: service)
    question = call("append", messages=[user()])[0]
    answer = call("reply", message=reply())["message"]
    prepared = operations.private_operation("project-one", "prepare_conversation_pair", {
        "conversationId": "chat-one", "userMessageIds": [question["messageId"]],
        "assistantMessageId": answer["messageId"],
    })
    assert prepared["source"]["mainResponse"] == answer["content"]
    assert prepared["preparation"]["structuredExtractionRequired"] is True
    assert prepared["preparation"]["revisionChanged"] is False
    assert "facts" in prepared["preparation"]["enrichmentSchema"]["properties"]
    assert service.store.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0
    chunks = conversations.source_chunks("project-one", prepared["source"]["sourceReferences"])
    assert len(chunks) == 2
    import json
    sent = json.loads(prepared["preparation"]["enrichmentPrompt"].split("\nTEXT:\n", 1)[1])
    assert [item["id"] for item in sent] == [chunk["id"] for chunk in chunks]
    assert [item["role"] for item in sent] == ["user", "assistant"]
    assert "USER:\n" not in prepared["preparation"]["enrichmentPrompt"]
    assert service.store.conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 0


def test_source_index_is_repeatable_and_preserves_canonical_messages(archive):
    service, _ = archive
    question = call("append", messages=[user()])[0]
    answer = call("reply", message=reply())["message"]
    source = conversations.read_pair("project-one", "chat-one", [question["messageId"]], answer["messageId"])
    reference = preparation.pair_reference(source)
    conversations.register_source_pair("project-one", reference, source["sourceReferences"][0])
    before = call("read")
    first = conversations.index_source_exchanges("project-one", "chat-one")
    second = conversations.index_source_exchanges("project-one", "chat-one")
    assert first["indexed"] == 2
    assert second["indexed"] == 0 and second["existing"] == 2
    assert call("read") == before
    assert len(service.store.list_entities()) == 0
    memory_id = service.store.conn.execute("SELECT id FROM memories WHERE claim_kind='conversation_source'").fetchone()[0]
    loaded = conversations.read_source_exchanges("project-one", memory_id, include_exchange=True)
    assert loaded["sources"][0]["messages"] == before
    with pytest.raises(ValueError, match="source_memory_not_in_project"):
        conversations.read_source_exchanges("project-two", memory_id)




@pytest.mark.parametrize("index_failure", [False, True])
def test_research_indication_settles_with_chunks_without_private_classification_or_duplicate_nodes(archive, monkeypatch, index_failure):
    service, _ = archive
    question = call("append", messages=[user("I like space stocks. What funding is committed?")])[0]
    answer = call("reply", message=reply())["message"]
    source = conversations.read_pair("project-one", "chat-one", [question["messageId"]], answer["messageId"])
    chunks = conversations.source_chunks("project-one", source["sourceReferences"], prepare=True)
    user_chunk = chunks[0]["id"]
    payload = {**source, "pairReference": preparation.pair_reference(source), "cardRun": {
        "runId": "test-saved-card-result", "cardId": "card_thinkgraph", "revisionId": "test-revision",
        "profile": "thinkgraph", "hermesSessionId": "session-one", "resolvedProvider": "test",
        "resolvedModel": "mechanics-only",
    }, "structuredOutput": {"facts": [{"content": "Funding is unresolved.", "title": "Funding",
        "entity": "Space stocks", "entities": ["Space stocks"], "relations": [],
        "think": {"summary": "Funding is unresolved.", "detail": "Committed funding would clarify the dilution concern.",
                  "sourceChunkIds": [user_chunk], "researchRequested": True}}]}}
    if index_failure:
        from .thinkgraph_relationship_vocabulary import ThinkGraphIntakeError
        with monkeypatch.context() as patch:
            def unavailable(*args):
                raise RuntimeError("embedding unavailable")
            patch.setattr(conversations, "index_source_chunks", unavailable)
            with pytest.raises(ThinkGraphIntakeError, match="thinkgraph_source_index_failed"):
                settlement.settle_completed_pair(payload)
        assert service.store.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0
        assert len(service.store.list_entities()) == 0
        assert conversations.source_chunks("project-one", source["sourceReferences"]) == chunks
        assert call("read") == [question, answer]
    first = settlement.settle_completed_pair(payload)
    assert len(first["thinkMemoryIds"]) == 1
    assert service.store.conn.execute("SELECT count(*) FROM memories WHERE mtype='semantic'").fetchone()[0] == 0
    assert len(service.store.list_entities()) == 1
    memory = service.store.get_memory(first["thinkMemoryIds"][0])
    assert memory.metadata["structured_extraction"]["think"]["researchRequested"] is True
    assert first["thinks"][0]["researchRequested"] is True
    attached = engraphis.read_entity_thinks("project-one", first["thinks"][0]["engraphisEntityId"])
    assert attached[0]["researchRequested"] is True
    assert attached[0]["detail"] == "Committed funding would clarify the dilution concern."
    assert memory.metadata["thinkgraph_origin"]["source_chunks"] == [{"id": user_chunk, "sha256": chunks[0]["sha256"]}]
    assert first["sourceIndex"]["indexed"] == 2
    excerpts = conversations.read_source_exchanges("project-one", memory.id)["sources"][0]
    assert "messages" not in excerpts
    assert [item["id"] for item in excerpts["chunks"]] == [user_chunk]
    assert excerpts["chunks"][0]["content"] == chunks[0]["content"]
    before = service.store.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    assert settlement.settle_completed_pair(payload)["intakeOperation"] == "noop"
    assert service.store.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == before


def test_prepared_chunks_preserve_coverage_occurrences_and_are_not_rechunked(archive, monkeypatch):
    from engraphis.backends.extractor import ChunkingExtractor
    service, _ = archive
    sentences = [f"Item {index} retains its original causal condition and uncertainty in this source." for index in range(120)]
    text = "# Funding\n\n" + " ".join(sentences) + "\n\n```python\nprint('original code')\n```\n"
    first, second = call("append", messages=[user(text), user(text)])
    answer = call("reply", message=reply())["message"]
    source = conversations.read_pair("project-one", "chat-one", [first["messageId"], second["messageId"]], answer["messageId"])
    before = call("read")
    chunks = conversations.source_chunks("project-one", source["sourceReferences"], prepare=True)
    first_chunks = [chunk for chunk in chunks if chunk["messageId"] == first["messageId"]]
    assert len(first_chunks) > 2
    assert all(any(sentence in chunk["content"] for chunk in first_chunks) for sentence in sentences)
    assert any(sum(sentence in chunk["content"] for chunk in first_chunks) > 1 for sentence in sentences)
    assert any(chunk["heading"] == "Funding" for chunk in first_chunks)
    assert any("```python\nprint('original code')\n```" in chunk["content"] for chunk in first_chunks)
    assert all(chunk["metadata"]["chunking"]["target_tokens"] == 256 for chunk in chunks)
    assert call("read") == before
    assert service.store.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0
    monkeypatch.setattr(ChunkingExtractor, "extract", lambda *args, **kwargs: pytest.fail("second chunking pass"))
    assert conversations.source_chunks("project-one", source["sourceReferences"], prepare=True) == chunks
    indexed = conversations.index_source_chunks("project-one", chunks)
    assert indexed["indexed"] == len(chunks)
    assert conversations.index_source_chunks("project-one", chunks)["existing"] == len(chunks)
    assert len({chunk["id"] for chunk in chunks}) == len(chunks)
    assert call("read") == before


def test_source_citations_reject_foreign_missing_duplicate_and_preserve_speakers():
    from app.python_models.thinkgraph_completed_pair_extraction import validate_source_chunks
    from app.python_models.thinkgraph_relationship_vocabulary import ThinkGraphIntakeError
    chunks = [{"id": "user:0", "role": "user", "content": "An explicit preference."},
              {"id": "main:0", "role": "assistant", "content": "Assistant inference."}]
    for ids in ([], ["foreign:0"], ["user:0", "user:0"]):
        with pytest.raises(ThinkGraphIntakeError, match="source_chunk_reference_invalid"):
            validate_source_chunks({"facts": [{"think": {"sourceChunkIds": ids}}]}, chunks)
    validate_source_chunks({"facts": [{"think": {"sourceChunkIds": ["user:0", "main:0"],
        "researchRequested": True}}]}, chunks)
    assert [chunk["role"] for chunk in chunks] == ["user", "assistant"]


def test_optional_research_indication_is_strict_and_has_no_separate_classification():
    from copy import deepcopy
    from pydantic import ValidationError
    from app.python_models.thinkgraph_completed_pair_extraction import ThinkGraphStructuredOutput, llm_structured_contract
    value = {"facts": [{
        "content": "The funding uncertainty matters.", "title": "Funding", "entity": "Company",
        "entities": ["Company"], "relations": [], "think": {"summary": "The funding uncertainty matters.",
        "sourceChunkIds": ["user:0"]},
    }]}
    assert ThinkGraphStructuredOutput.model_validate(value).facts[0].think.researchRequested is False
    value["facts"][0]["think"]["researchRequested"] = True
    assert ThinkGraphStructuredOutput.model_validate(value).facts[0].think.researchRequested is True
    for invalid in ("true", 1, None):
        malformed = deepcopy(value)
        malformed["facts"][0]["think"]["researchRequested"] = invalid
        with pytest.raises(ValidationError):
            ThinkGraphStructuredOutput.model_validate(malformed)
    with pytest.raises(ValidationError):
        ThinkGraphStructuredOutput.model_validate({**value, "personalContext": []})
    malformed = deepcopy(value)
    malformed["facts"][0]["think"]["research"] = {"question": "What funding?", "why": "Dilution."}
    with pytest.raises(ValidationError):
        ThinkGraphStructuredOutput.model_validate(malformed)
    schema, prompt = llm_structured_contract("USER: x MAIN: y", {})
    assert set(schema["properties"]) == {"facts"}
    assert "research" not in schema["$defs"]["ThinkGraphThink"]["properties"]
    assert "PrivateUserContext" not in schema["$defs"]
    assert "strongest research candidate first" in prompt


def test_historical_research_metadata_remains_readable():
    from types import SimpleNamespace
    legacy = {"summary": "Funding uncertainty matters.", "entity": "Company", "relationships": [],
              "research": {"question": "What funding is committed?", "why": "Dilution uncertainty."}}
    metadata = {"thinkgraph_origin": {"authority": "thinkgraph"}, "structured_extraction": {"think": legacy}}
    memory = SimpleNamespace(mtype="episodic", metadata=metadata)
    assert engraphis.validated_think_metadata(memory)["summary"] == legacy["summary"]
    assert "researchRequested" not in engraphis.validated_think_metadata(memory)
    assert memory.metadata["structured_extraction"]["think"]["research"] == legacy["research"]
