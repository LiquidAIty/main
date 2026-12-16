"""The displayed map is bounded navigation context, never a second graph."""
# Entity: Project Knowledge Graph
# Relationship: Tests visible-source filtering, exact provider pointers, empty relationship context, and exclusion of hidden record bodies.
# Entity: CodeGraph
# Relationship: Verifies a late category restore cannot undo a newer visibility or selection change.

from __future__ import annotations

import asyncio
import copy
import json

import pytest
from app.python_models import project_entity_map as maps
from app import graph_routes


@pytest.fixture(autouse=True)
def clear_view():
    maps._VISIBLE_MAPS.clear()
    yield
    maps._VISIBLE_MAPS.clear()


def test_reconnect_loses_to_a_newer_clear_even_when_no_categories_are_selected():
    configure = maps.configure_project_code_selection
    fresh = configure("project-one", {})
    assert fresh["revision"] == 0
    current = configure("project-one", {"visible": False, "selectionId": fresh["selectionId"]})
    old = configure("project-one", {"selectionId": fresh["selectionId"], "visible": True, "enable": [],
                                    "categories": [{"id": "a", "label": "Old"}]})
    assert old["selectionId"] == current["selectionId"]
    assert old["reason"] == "selection_changed"
    assert not old["visible"] and old["categories"] == []


def view():
    return {
        "schemaVersion": "project-entity-map", "projectId": "project-one",
        "sources": {"thinkgraph": True, "knowgraph": True, "codegraph": False},
        "entities": [
            {"id": "rocket", "name": "Rocket Lab", "providers": [
                {"authority": "thinkgraph", "id": "think-rocket"},
                {"authority": "knowgraph", "id": "know-rocket"}]},
            {"id": "electron", "name": "Electron", "providers": [
                {"authority": "thinkgraph", "id": "think-electron"}]},
        ],
        "relationships": [],
    }


def test_map_retains_displayed_identity_without_visual_relationship_context():
    snapshot = view()
    maps.publish_project_entity_map("project-one", snapshot)
    result = maps.build_project_entity_map("project-one")
    assert result == snapshot
    assert result["relationships"] == []
    assert "distribution" not in json.dumps(result)
    snapshot["entities"].clear()
    assert len(maps.build_project_entity_map("project-one")["entities"]) == 2
    result["entities"].clear()
    assert len(maps.build_project_entity_map("project-one")["entities"]) == 2


def test_agent_opens_the_project_directory_without_a_view_and_honors_a_later_clear(monkeypatch):
    from . import canonical_entity_directory
    directory = {"projectId":"project-one","complete":True,"entities":[
        {"canonicalName":"Silver","engraphisEntityId":"s","graphitiEntityId":"k"}]}
    calls = []
    def read(project):
        calls.append(project)
        return directory
    monkeypatch.setattr(canonical_entity_directory,"build_canonical_entity_directory",read)
    maps.configure_project_code_selection("project-one", {})
    result = maps.open_project_entity_map("project-one",include_open_node=True)
    assert result["openNode"] is None and result["relationships"] == []
    assert result["entities"][0]["providers"] == [{"authority":"thinkgraph","id":"s"},{"authority":"knowgraph","id":"k"}]
    assert maps.open_project_entity_map("project-one")["entities"] == result["entities"]
    assert calls == ["project-one"]
    maps.publish_project_entity_map("project-one",maps.empty_project_entity_map("project-one"))
    maps.remember_entity_directory("project-one",directory)
    assert not maps.open_project_entity_map("project-one")["entities"]
    assert not maps.build_project_entity_map("other")["entities"]


def test_all_off_and_no_view_are_valid_empty_maps():
    empty = maps.empty_project_entity_map("project-one")
    assert maps.publish_project_entity_map("project-one", empty)["ok"]
    assert maps.build_project_entity_map("project-one")["entities"] == []
    assert maps.build_project_entity_map("other-project")["relationships"] == []


@pytest.mark.parametrize("field", ["body", "citation", "openNode", "source", "toolGrants"])
def test_shared_map_rejects_details_and_authorization_fields(field):
    snapshot = view()
    snapshot[field] = "must not enter shared context"
    with pytest.raises(ValueError, match="fields_invalid"):
        maps.publish_project_entity_map("project-one", snapshot)


def test_hidden_authority_and_visual_edges_are_rejected_without_replacing_view():
    snapshot = view()
    maps.publish_project_entity_map("project-one", snapshot)
    bad = copy.deepcopy(snapshot)
    bad["sources"]["knowgraph"] = False
    with pytest.raises(ValueError, match="pointer_invalid"):
        maps.publish_project_entity_map("project-one", bad)
    bad = copy.deepcopy(snapshot)
    bad["relationships"] = [{"id": "edge", "source": "rocket", "target": "electron",
                              "authority": "thinkgraph", "label": "OPERATES", "probability": 0.9}]
    with pytest.raises(ValueError, match="relationships_must_be_empty"):
        maps.publish_project_entity_map("project-one", bad)
    assert maps.build_project_entity_map("project-one")["entities"] == snapshot["entities"]


def test_scope_and_duplicate_identity_are_rejected():
    with pytest.raises(ValueError, match="scope_invalid"):
        maps.publish_project_entity_map("different-project", view())
    snapshot = view()
    snapshot["entities"].append(copy.deepcopy(snapshot["entities"][0]))
    with pytest.raises(ValueError, match="entity_invalid"):
        maps.publish_project_entity_map("project-one", snapshot)


def test_routes_publish_and_read_the_same_display_context():
    snapshot = view()
    assert asyncio.run(graph_routes.project_entity_map_view({"projectId": "project-one", "map": snapshot}))["ok"]
    result = asyncio.run(graph_routes.project_entity_map_read({"projectId": "project-one"}))
    assert result["ok"] is True
    assert result["projectId"] == "project-one"
    assert result["map"] == snapshot
    assert set(result) == {"ok", "projectId", "map", "openNode"}


def test_publication_keeps_displayed_detail_without_requerying_provider(monkeypatch):
    from app.python_models import thinkgraph_projection
    monkeypatch.setattr(thinkgraph_projection, "projection", lambda *_: pytest.fail("Map context must not query a provider"))
    snapshot = view()
    selected = {"id": "think-rocket", "name": "Rocket Lab", "authority": "thinkgraph",
                "thinks": [{"id": "selected-think", "text": "Already displayed provider detail"}]}
    maps.publish_project_entity_map("project-one", snapshot, selected)
    snapshot["entities"].clear()
    selected["thinks"][0]["text"] = "Later Inspector change"
    for profile in ("main", "builder", "thinkgraph", "knowgraph"):
        result = asyncio.run(graph_routes.project_entity_map_read({"projectId": "project-one", "profile": profile}))
        assert result["map"] == view()
        if profile == "main":
            assert result["openNode"]["thinks"] == [{"id": "selected-think", "text": "Already displayed provider detail"}]
        else:
            assert result["openNode"] is None
    assert maps.build_project_entity_map("other-project", include_open_node=True)["openNode"] is None


def test_closing_node_removes_detail_and_empty_map_remains_valid():
    selected = {"id": "think-rocket", "name": "Rocket Lab", "authority": "thinkgraph", "thinks": []}
    maps.publish_project_entity_map("project-one", view(), selected)
    maps.publish_project_entity_map("project-one", view())
    result = maps.build_project_entity_map("project-one", include_open_node=True)
    assert result["openNode"] is None
    maps.publish_project_entity_map("project-one", maps.empty_project_entity_map("project-one"))
    assert maps.build_project_entity_map("project-one")["entities"] == []


def test_delayed_previous_selection_cannot_clear_the_new_inspector():
    initial = maps.configure_project_code_selection("project-one", {})
    current = maps.configure_project_code_selection("project-one", {
        "selectionId": initial["selectionId"], "visible": False,
    })
    selected = {"id": "think-rocket", "name": "Rocket Lab", "authority": "thinkgraph", "thinks": []}
    maps.publish_project_entity_map("project-one", view(), selected, current["selectionId"])
    stale = maps.publish_project_entity_map("project-one", view(), None, initial["selectionId"])
    assert stale["reason"] == "selection_changed"
    assert maps.build_project_entity_map("project-one", include_open_node=True)["openNode"] == selected


def test_startup_notification_is_scoped_and_backend_absence_is_nonfatal(monkeypatch):
    from app import backend_operation_transport, main
    calls = []

    def offline(method, path, payload, **options):
        calls.append((method, path, payload, options))
        raise ConnectionError("offline")

    monkeypatch.setattr(backend_operation_transport, "request_backend_json", offline)
    main._announce_graph_ready()
    assert calls == [("POST", "/api/mcp/graph-ready", {}, {"require_internal_secret": True, "timeout_seconds": 3})]


def test_selected_node_must_belong_to_displayed_map():
    with pytest.raises(ValueError, match="selection_not_visible"):
        maps.publish_project_entity_map("project-one", view(), {
            "id": "foreign-entity", "name": "Other", "authority": "thinkgraph", "thinks": [],
        })
