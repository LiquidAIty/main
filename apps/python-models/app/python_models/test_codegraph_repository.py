# Entity: CodeGraph
# Relationship: Verifies hosted source isolation and checkout-specific index selection with the structural provider disconnected.
# Entity: MCP Host
# Relationship: Tests authenticated Project injection and rejection of ambiguous CBM inventory before a Card read.
# Entity: Creative Canvas
# Relationship: Exercises Project checkout image admission with real workspace files and denied cross-Project paths.
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from mcp.types import CallToolResult, TextContent, Tool

from app import creative_canvas_operations, mcp_provider_operations as provider, team_operations
from app.application_tool_error import ApplicationToolError
from app.python_models import codegraph_changes, codegraph_repository as repository
from app.python_models import codegraph_reference_reads as reader


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    provider._invalidate_checkout_index()
    base = tmp_path / "checkouts"
    root = base / "project-a" / "workspace"
    (root / "src").mkdir(parents=True)
    (root / "src/engine.py").write_text("# Entity: Example\n# Relationship: Calculates a result.\n", encoding="utf8")
    other = base / "project-b" / "workspace"
    (other / "src").mkdir(parents=True)
    (other / "src/engine.py").write_text("private = True", encoding="utf8")
    monkeypatch.setenv("BUILDER_PROJECT_CODE_ROOT", str(base))
    scope = dict(kind="project-runtime", projectId="project-a", deckId="deck_builder", ownerUserId="one")
    monkeypatch.setattr(team_operations, "installed_project_scope", lambda: scope)
    db = MagicMock()
    cursor = db.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = ("one", "workspace")
    monkeypatch.setattr(repository.saved_cards, "connect_postgres", db)
    return root, other, scope, cursor


def request(path="src/engine.py", project="project-a"):
    return reader.read_codegraph_view(dict(projectId=project, deckId="deck_builder", cardId="builder",
                                           mode="source", filePath=path))


def test_hosted_source_authority_is_live_and_independent_of_cbm(checkout, monkeypatch):
    root, _, scope, cursor = checkout
    monkeypatch.setattr(reader, "call_graph_read_tools", lambda **kw: pytest.fail("unexpected provider call"))
    result = request()
    with pytest.raises(reader.GraphReadError, match="codegraph_checkout_unavailable"):
        reader._checkout_source_paths()
    with pytest.raises(reader.GraphReadError, match="codegraph_checkout_unavailable"):
        reader._feature_contributions(["apps/python-models/app/graph_routes.py"])
    assert result["scope"]["cbmProject"] == ""
    assert result["fileSource"]["content"] == (root / "src/engine.py").read_text()
    assert result["fileSource"]["provenance"]["project"] == "project-a"
    assert request(project="project-b")["fileSource"] is None
    assert request("apps/python-models/app/graph_routes.py")["fileSource"] is None
    for owner, folder in [("two", "workspace"), ("one", None), ("one", "../workspace"), ("one", "missing")]:
        cursor.fetchone.return_value = (owner, folder)
        assert request()["errors"][0]["code"] == "codegraph_checkout_unavailable"
    cursor.fetchone.return_value = ("one", "workspace")
    monkeypatch.setenv("BUILDER_PROJECT_CODE_ROOT", "")
    assert request()["fileSource"] is None
    monkeypatch.setenv("BUILDER_PROJECT_CODE_ROOT", str(root.parent.parent))
    scope.clear()
    assert request()["fileSource"] is None


def test_source_and_annotations_cannot_follow_cross_checkout_links(checkout):
    root, other, _, _ = checkout
    if os.name == "nt":
        # A directory junction exercises reparse-point traversal without Developer Mode.
        import _winapi
        _winapi.CreateJunction(str(other / "src"), str(root / "alias"))
        (root / "linked.py").hardlink_to(other / "src/engine.py")
    else:
        (root / "linked.py").symlink_to(other / "src/engine.py")
        (root / "alias").symlink_to(other / "src", target_is_directory=True)
    (root / "hard.py").hardlink_to(other / "src/engine.py")
    (root / "node_modules").mkdir()
    for name in (".hidden.py", "node_modules/file.js"):
        (root / name).write_text("// Entity: Excluded\n// Relationship: Must stay private.", encoding="utf8")
    paths = ["linked.py", "hard.py", "alias/engine.py", "../workspace/src/engine.py",
             "/src/engine.py", str(other / "src/engine.py"), ".hidden.py", "node_modules/file.js"]
    for name in paths:
        assert request(name)["fileSource"] is None
    entries, errors = reader._feature_contributions(paths, root)
    assert entries == [] and len(errors) == len(paths)


def test_workstation_index_uses_only_the_bound_project_checkout(checkout, monkeypatch):
    root, other, _, _ = checkout
    monkeypatch.delenv("BUILDER_PROJECT_CODE_ROOT")
    monkeypatch.setattr(repository, "_LOCAL_PROJECT_CODE_ROOT", root.parent.parent)
    assert repository.scoped() and not repository.managed()
    assert request()["fileSource"]["provenance"]["project"] == "project-a"
    assert request(project="project-b")["fileSource"] is None
    assert request(str(other / "src/engine.py"))["fileSource"] is None


def test_canvas_image_reads_only_the_current_projects_workspace(checkout):
    root, other, _, _ = checkout
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jHuoAAAAASUVORK5CYII="
    from base64 import b64decode
    (root / "image.png").write_bytes(b64decode(png))
    (other / "image.png").write_bytes(b64decode(png))
    read = creative_canvas_operations._workspace_image
    assert read("project-a", "deck_builder", "image.png") == {"mimeType": "image/png", "base64": png}
    for project, path in (("project-b", "image.png"), ("project-a", str(other / "image.png")),
                          ("project-a", "../workspace/image.png"), ("project-a", "file:///image.png")):
        with pytest.raises(ApplicationToolError):
            read(project, "deck_builder", path)
def test_native_provider_uses_separate_storage_outside_the_checkout(checkout):
    root, other, _, _ = checkout
    env = repository.provider_environment(root)
    assert env["CBM_ALLOWED_ROOT"] == str(root)
    assert env["CBM_CACHE_DIR"] != repository.provider_environment(other)["CBM_CACHE_DIR"]
    assert not Path(env["CBM_CACHE_DIR"]).is_relative_to(root.parent.parent)
    with pytest.raises(reader.GraphReadError):
        repository.provider_environment(root.parent)


def test_only_installed_view_gets_source_changes(checkout, monkeypatch):
    sent = []
    monkeypatch.setattr(codegraph_changes, "project_principal", lambda project: {"id": "one"})
    monkeypatch.setattr(codegraph_changes, "code_view_projects", lambda: ("project-a", "project-b"))
    monkeypatch.setattr(codegraph_changes, "notify_graph_changed", lambda *args: sent.append(args))
    codegraph_changes._notify_views(repository.installed_checkout()[0])
    assert sent == [("project-a", "one", "codegraph")]


def test_host_provider_binds_real_name_and_rejects_incomplete_or_ambiguous_inventory(checkout, monkeypatch):
    root, other, _, _ = checkout
    definitions = []
    monkeypatch.setattr(provider, "replace_discovered_external_operations",
                        lambda family, operations: definitions.extend(operations))
    schema = {"type": "object", "properties": {"project": {"type": "string"}, "pattern": {"type": "string"}},
              "required": ["project", "pattern"]}
    tool = Tool(name="search_code", inputSchema=schema, annotations={"readOnlyHint": True})
    provider.register_cbm_catalog(provider.namespace_provider_tools("cbm", [tool]))
    definition, = definitions
    assert definition.dispatcher_context_arguments == {"_authenticatedProjectId", "deckId"}
    assert "project" not in definition.parameters_schema["properties"]
    assert definition.parameters_schema["required"] == ["pattern"]
    calls = []
    current = {"root_path": str(root), "name": "provider-id"}
    foreign = {"root_path": str(other), "name": "foreign"}
    inventory = {"projects": [foreign, current], "offset": 0, "total": 2, "has_more": False}

    async def sdk(name, args, **kwargs):
        if name == "list_projects":
            return CallToolResult(content=[TextContent(type="text", text=json.dumps(inventory))])
        calls.append((name, args))
        return CallToolResult(content=[])

    monkeypatch.setattr(provider.mcp_cbm_provider, "call_cbm_tool", sdk)
    identity = {"_authenticatedProjectId": "project-a", "deckId": "deck_builder"}
    asyncio.run(definition.handler(pattern="Example", **identity))
    assert calls == [("search_code", {"pattern": "Example", "project": "provider-id"})]
    for arguments in [{}, {**identity, "project": "foreign"}, {**identity, "_authenticatedProjectId": "project-b"}]:
        with pytest.raises(ApplicationToolError):
            asyncio.run(definition.handler(**arguments))
    for rows, more in [([foreign], False), ([current], True), ([current, current], False),
                       ([current, {**foreign, "name": "provider-id"}], False)]:
        provider._invalidate_checkout_index()
        inventory.update(projects=rows, total=len(rows), has_more=more)
        with pytest.raises(ApplicationToolError):
            asyncio.run(definition.handler(**identity))
    assert len(calls) == 1


def test_checkout_index_lookup_budget_tolerates_slow_cbm_inventory(checkout, monkeypatch):
    root, _, _, _ = checkout
    calls = []

    async def sdk(name, args, **kwargs):
        calls.append((name, args, kwargs["request_timeout_seconds"]))
        return CallToolResult(content=[TextContent(type="text", text=json.dumps({
            "projects": [{"name": "provider-id", "root_path": str(root)}],
            "offset": 0, "total": 1, "has_more": False,
        }))])

    monkeypatch.setattr(provider.mcp_cbm_provider, "call_cbm_tool", sdk)
    assert asyncio.run(provider._checkout_index("project-a", "deck_builder")) == "provider-id"
    assert provider.CBM_CHECKOUT_INDEX_TIMEOUT_SECONDS == 5.0
    assert calls == [("list_projects", {"format": "json", "metadata_only": True},
                      provider.CBM_CHECKOUT_INDEX_TIMEOUT_SECONDS)]


def test_checkout_index_caches_bounded_resolution_and_coalesces_concurrent_reads(checkout, monkeypatch):
    root, _, _, _ = checkout
    calls = []

    async def sdk(name, args, **kwargs):
        calls.append(name)
        await asyncio.sleep(0.05)
        return CallToolResult(content=[TextContent(type="text", text=json.dumps({
            "projects": [{"name": "provider-id", "root_path": str(root)}],
            "offset": 0, "total": 1, "has_more": False,
        }))])

    monkeypatch.setattr(provider.mcp_cbm_provider, "call_cbm_tool", sdk)

    async def concurrent():
        return await asyncio.gather(
            provider._checkout_index("project-a", "deck_builder"),
            provider._checkout_index("project-a", "deck_builder"),
        )

    assert asyncio.run(concurrent()) == ["provider-id", "provider-id"]
    assert asyncio.run(provider._checkout_index("project-a", "deck_builder")) == "provider-id"
    assert calls == ["list_projects"]
    assert provider.CBM_CHECKOUT_INDEX_CACHE_TTL_SECONDS > 0

    key = next(key for key in provider._checkout_index_cache if key[0] == "project-a")
    provider._checkout_index_cache[key] = ("provider-id", 0.0)
    assert asyncio.run(provider._checkout_index("project-a", "deck_builder")) == "provider-id"
    assert calls == ["list_projects", "list_projects"]

    provider._invalidate_checkout_index("project-a", "deck_builder")
    assert provider._checkout_index_cache == {}


def test_checkout_index_failure_clears_stale_resolution(checkout, monkeypatch):
    root, _, _, _ = checkout
    calls = []

    async def fail(name, args, **kwargs):
        calls.append(name)
        return CallToolResult(is_error=True, content=[TextContent(type="text", text="unavailable")])

    async def ok(name, args, **kwargs):
        calls.append(name)
        return CallToolResult(content=[TextContent(type="text", text=json.dumps({
            "projects": [{"name": "provider-id", "root_path": str(root)}],
            "offset": 0, "total": 1, "has_more": False,
        }))])

    monkeypatch.setattr(provider.mcp_cbm_provider, "call_cbm_tool", ok)
    assert asyncio.run(provider._checkout_index("project-a", "deck_builder")) == "provider-id"
    key = next(key for key in provider._checkout_index_cache if key[0] == "project-a")
    provider._checkout_index_cache[key] = ("stale-provider", 0.0)
    monkeypatch.setattr(provider.mcp_cbm_provider, "call_cbm_tool", fail)
    with pytest.raises(ApplicationToolError, match="codegraph_checkout_index_unavailable"):
        asyncio.run(provider._checkout_index("project-a", "deck_builder"))
    assert provider._checkout_index_cache == {}
    assert calls == ["list_projects", "list_projects"]
