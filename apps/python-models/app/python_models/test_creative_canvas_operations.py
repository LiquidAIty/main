# Entity: Creative Canvas
# Relationship: Tests Builder starter delivery, authenticated source selection and market publication actions without a live Project.
import asyncio
import json
from uuid import uuid4

import pytest

from app import creative_canvas_operations as canvas
from app.application_tool_error import ApplicationToolError
from app.python_models import codegraph_reference_reads


def read(**opts):
    return asyncio.run(canvas.creative_canvas_read(projectId="p", deckId="d", _callerCardId="builder", **opts))


def test_starters_require_authorized_read_and_fixed_name(monkeypatch):
    monkeypatch.setattr(canvas, "request_backend_json", lambda *a, **kw: {"ok": False, "error": "denied"})
    with pytest.raises(ApplicationToolError, match="denied"):
        read(starter="AgentView.tsx")
    with pytest.raises(ApplicationToolError, match="starter_invalid"):
        read(starter="../private")
    with pytest.raises(ApplicationToolError, match="main_read_options_unavailable"):
        asyncio.run(canvas.creative_canvas_read(
            projectId="p", deckId="d", _callerCardId="main", starter="AgentView.tsx",
        ))
    with pytest.raises(ApplicationToolError, match="denied"):
        asyncio.run(canvas.creative_canvas_read(projectId="p", deckId="d", _callerCardId="card_main_chat"))
    with pytest.raises(ApplicationToolError, match="builder_context"):
        asyncio.run(canvas.creative_canvas_edit(
            projectId="p", deckId="d", _callerCardId="main", action="delete",
            expectedRevision=1, type="frame", id="frame",
        ))


def test_starters_and_project_source_groups(monkeypatch):
    monkeypatch.setattr(canvas, "request_backend_json", lambda *a, **kw: {"ok": True, "layout": {}})
    def project(request):
        assert request == {"projectId":"p", "deckId":"d", "cardId":"builder", "mode":"projection"}
        return {"status":"partial", "projection":{"metadata":{"builderCodeSets":{"Agent code":["module.py"]}}}}
    monkeypatch.setattr(codegraph_reference_reads, "read_codegraph_view", project)
    reply = read(includeCodeSets=True)
    assert reply["codeSets"] == {"status":"partial", "access":"reference", "groups":{"Agent code":["module.py"]}, "errors":[]}
    assert "AgentView" in read(starter="AgentView.tsx")["starter"]["source"]
    from runpy import run_path
    research = run_path(str(canvas._STARTER_ROOT / "research.py"))
    assert research["walk_forward"]([(1, 10), (2, 12), (3, 90)], warmup=2)[0]["forecast"] == 11
    book = dict(candidateBookId=str(uuid4()), horizon=5, timeframe="1Day", candidates=[
        dict(symbol="SYM", cutoff="2025-01-03", history=[{"close":10}, {"close":9}])])
    story = run_path(str(canvas._STARTER_ROOT / "market_story.py"))
    actions = list(story["report"](book, "SYM", "Headline", "Change", "Risk", x=0, y=0))
    assert len([args for _, args in actions if "frame" in args]) == 3
    assert [args["object"]["bookId"] for _, args in actions if args.get("action") == "place_book"] == [book["candidateBookId"]]
    assert any("<polyline" in args.get("text", "") for _, args in actions)
    assert json.loads(actions[-1][1]["text"])["nodes"][0] == "SYM"
    available = {op.canonical_id: op for op in canvas.creative_canvas_operation_definitions(frozenset({"external-mcp"}))}
    for name, args in actions:
        if name == "creative_canvas.edit":
            assert args["action"] in available[name].parameters_schema["properties"]["action"]["enum"]


def test_builder_edit_schema_exposes_slide_reorder_delete_and_text_restyling():
    operation, = [op for op in canvas.creative_canvas_operation_definitions(frozenset({"external-mcp"}))
                  if op.canonical_id == "creative_canvas.edit"]
    properties = operation.parameters_schema["properties"]
    assert {"transform", "reorder_frame", "delete"} <= set(properties["action"]["enum"])
    assert set(properties["type"]["enum"]) == {"frame", "object", "wire"}
    assert properties["index"]["type"] == "integer"


def test_canvas_read_exposes_preview_asset_and_page_discovery(monkeypatch):
    captured = {}

    def backend(method, path, payload, **kwargs):
        captured.update(method=method, path=path, payload=payload, kwargs=kwargs)
        return {"ok": True, "revision": 4, "layout": {"frames": [], "objects": [], "wires": []},
                "assets": [{"objectId": "logo", "mediaName": "Canvas-a-logo.png", "frameId": "cover"}],
                "pages": ["cover"], "content": {"text": "Hello", "baseRevision": 2},
                "previewHtml": "<p>Hello</p>"}

    monkeypatch.setattr(canvas, "request_backend_json", backend)
    reply = read(pageKey="cover", preview=True)
    assert reply["previewHtml"] == "<p>Hello</p>"
    assert reply["assets"][0]["mediaName"] == "Canvas-a-logo.png"
    assert captured["payload"]["operation"] == "creative_canvas.read"
    assert captured["payload"]["arguments"] == {"pageKey": "cover", "preview": True}
    operation, = [op for op in canvas.creative_canvas_operation_definitions(frozenset({"external-mcp"}))
                  if op.canonical_id == "creative_canvas.read"]
    assert operation.parameters_schema["properties"]["preview"]["type"] == "boolean"
    assert operation.grant_profiles == frozenset({"builder", "main"})
    writes = {op.canonical_id: op for op in canvas.creative_canvas_operation_definitions(
        frozenset({"external-mcp"})) if op.access == "write"}
    assert all(op.grant_profiles == frozenset({"builder"}) for op in writes.values())
