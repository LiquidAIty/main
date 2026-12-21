"""Focused exact-symbol read contracts for CodeGraph."""

# Entity: CodeGraph
# Relationship: This file verifies exact qualified-symbol reads preserve repository-relative source coordinates, structural predicates, Feature contributions, and grouped caller records without semantic interpretation.
# Entity: Builder Card
# Relationship: This file verifies the shared Code view is unavailable unless the persisted Builder Card grants every required read operation.
# Entity: Tool Catalog
# Relationship: This file verifies projection, File expansion, and source read each enforce the exact saved CBM grant set.
# Entity: Project Knowledge Graph
# Relationship: This file verifies one File can contribute to multiple Features and the shared workspace receives exact authorized structural expansions, pointer reads, and explicit source reads.

from __future__ import annotations

import pytest

from app.python_models import codegraph_reference_reads
from app.python_models.codegraph_reference_reads import (
    read_codegraph_exact,
    read_codegraph_view,
)


@pytest.fixture(autouse=True)
def without_owner_local_checkout(tmp_path, monkeypatch):
    """Keep development-source contract fixtures independent of installed Project folders."""
    monkeypatch.setattr(codegraph_reference_reads.repository, "_LOCAL_PROJECT_CODE_ROOT", tmp_path / "code")


def _saved_builder(*, tools: list[str]) -> dict:
    return {
        "projectId": "project-1",
        "deck": {
            "id": "deck_builder",
            "nodes": [{
                "id": "builder",
                "enabled": True,
                "runtime": {"kind": "hermes", "profile": "builder"},
                "runtimeOptions": {"tools": tools},
                "_cardRevisionId": "revision-1",
                "_cardRevision": 7,
            }],
        },
        "meta": {"deckRevision": "deck-revision-1"},
    }


def test_codegraph_exact_read_uses_official_mcp_calls_and_qualified_symbol(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed = {}

    def reader(**kwargs):
        observed.update(kwargs)
        return [
            {
                "qualified_name": "project.module.resolve_graph_pointer",
                "name": "resolve_graph_pointer",
                "label": "Function",
                "file_path": (
                    codegraph_reference_reads._REPO_ROOT / "apps/python-models/app/python_models/idf.py"
                ).as_posix(),
                "start_line": 37,
                "end_line": 78,
                "source": "def resolve_graph_pointer():\n    pass",
                "signature": "()",
                "fp": "current-fingerprint",
            },
            {"callers": [{"qualified_name": "project.module.caller"}], "callees": []},
        ]

    monkeypatch.setattr(
        codegraph_reference_reads,
        "call_graph_read_tools",
        reader,
    )
    record = read_codegraph_exact(
        "project-1",
        "deck_builder",
        "card_helper",
        "project.module.resolve_graph_pointer",
        bounded_expansion=1,
    )

    assert record is not None
    assert record["cbmQualifiedName"] == "project.module.resolve_graph_pointer"
    assert record["properties"]["file"] == "apps/python-models/app/python_models/idf.py"
    assert record["relationshipEvidence"]["callers"][0]["qualified_name"].endswith("caller")
    assert [name for name, _args in observed["calls"]] == [
        "cbm.get_code_snippet", "cbm.trace_path",
    ]
    assert all(arguments["format"] == "json" for _, arguments in observed["calls"])


def test_codegraph_exact_read_normalizes_provider_grouped_trace_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reader(**_kwargs):
        return [
            {
                "qualified_name": "project.module.resolve_graph_pointer",
                "name": "resolve_graph_pointer",
                "label": "Function",
                "file_path": "apps/python-models/app/python_models/idf.py",
                "source": "def resolve_graph_pointer():\n    pass",
            },
            {
                "callers": {
                    "cols": ["name", "hop"],
                    "groups": [{
                        "qn_prefix": "project.module",
                        "rows": [["caller", 1]],
                    }],
                },
                "callees": {"cols": ["name", "hop"], "groups": []},
            },
        ]

    monkeypatch.setattr(
        codegraph_reference_reads,
        "call_graph_read_tools",
        reader,
    )
    record = read_codegraph_exact(
        "project-1",
        "deck_builder",
        "card_helper",
        "project.module.resolve_graph_pointer",
        bounded_expansion=1,
    )

    assert record is not None
    assert record["relationshipEvidence"]["callers"] == [{
        "name": "caller",
        "hop": 1,
        "qualified_name": "project.module.caller",
    }]


def test_codegraph_projection_preserves_one_file_with_multiple_feature_memberships(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        codegraph_reference_reads.saved_cards,
        "load_deck",
        lambda *_args: _saved_builder(tools=["cbm.search_graph", "cbm.search_code", "cbm.check_index_coverage"]),
    )
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    source_file = tmp_path / "client/src/example.ts"
    source_file.parent.mkdir(parents=True)
    source_file.write_text(
        "/**\n * Entity: CodeGraph\n * Relationship: Renders exact CBM structure.\n *\n"
        " * Entity: Graph Presentation\n * Relationship: Reuses the shared renderer.\n */",
        encoding="utf-8",
    )

    def categories(**kwargs):
        operation, arguments = kwargs["calls"][0]
        if operation == "cbm.search_code":
            assert arguments["pattern"] == "Entity:"
            return [{"files": ["client/src/example.ts"], "has_more": False}]
        assert operation == "cbm.check_index_coverage"
        return [{
            "project": "C-Projects-LiquidAIty-main",
            "signal": "best_effort",
            "indexed_at": "2026-12-05T12:00:00Z",
            "metadata": {
                "generation": "2026-12-05T12:00:00Z",
                "index_mode": "moderate",
                "recorded_at": "2026-12-05T12:01:00Z",
                "generation_matches": True,
            },
            "paths": [{
                "requested_path": path,
                "path": path,
                "status": "no_recorded_issue",
                "freshness": "current",
            } for path in arguments["paths"]],
            "path_has_more": False,
            "caveat": "Best-effort signal only.",
        }]
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", categories)
    result = read_codegraph_view({
        "projectId": "project-1",
        "deckId": "deck_builder",
        "cardId": "builder",
        "mode": "projection",
    })

    assert result["status"] == "ready"
    projection = result["projection"]
    files = [node for node in projection["nodes"] if node["type"] == "File"]
    features = [node for node in projection["nodes"] if node["type"] == "Feature"]
    assert files == []  # Categories are selectors. Files load only when a category is on.
    assert len(features) == 2
    assert projection["edges"] == []
    assert all(node["properties"]["memberFilePaths"] == ["client/src/example.ts"] for node in features)
    assert result["freshness"]["status"] == "current"
    assert result["freshness"]["coverage"]["generation"] == "2026-12-05T12:00:00Z"


def test_codegraph_projection_reports_provider_generation_as_stale(monkeypatch, tmp_path):
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    source = tmp_path / "client/example.ts"
    source.parent.mkdir()
    source.write_text("// Entity: Example\n// Relationship: Explains this file.\n", encoding="utf-8")
    monkeypatch.setattr(codegraph_reference_reads.saved_cards, "load_deck",
                        lambda *_: _saved_builder(tools=["cbm.search_code", "cbm.check_index_coverage"]))

    def reader(**kwargs):
        operation, arguments = kwargs["calls"][0]
        if operation == "cbm.search_code":
            return [{"files": ["client/example.ts"], "has_more": False}]
        return [{
            "project": "C-Projects-LiquidAIty-main",
            "signal": "best_effort",
            "indexed_at": "2026-11-09T10:04:09Z",
            "metadata": {"generation": "2026-11-09T10:04:09Z", "index_mode": "full",
                         "recorded_at": "2026-11-09T10:05:36Z", "generation_matches": True},
            "paths": [{"requested_path": path, "path": path, "status": "no_recorded_issue",
                       "freshness": "metadata_changed", "recommended_action": "read_source_and_reindex"}
                      for path in arguments["paths"]],
            "path_has_more": False,
            "caveat": "Best-effort signal only.",
        }]
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", reader)

    result = read_codegraph_view({"projectId": "project-1", "deckId": "deck_builder",
                                 "cardId": "builder", "mode": "projection"})

    assert result["status"] == "partial"
    assert result["freshness"]["status"] == "stale"
    assert result["freshness"]["coverage"]["indexedAt"] == "2026-11-09T10:04:09Z"
    assert result["errors"] == []


def _coverage_page(paths, stamp="2026-12-13T00:00:00Z"):
    return {
        "project": "C-Projects-LiquidAIty-main", "signal": "best_effort", "indexed_at": stamp,
        "metadata": {"generation": stamp, "generation_matches": True, "index_mode": "full",
                     "hash_records_complete": True, "recording_status": "complete"},
        "paths": [{"path": path, "requested_path": path, "status": "no_recorded_issue",
                   "freshness": "current"} for path in paths],
        "path_total": len(paths), "path_has_more": False,
    }


@pytest.mark.parametrize(("signal", "status", "expected"), [
    ("metadata_match", "no_recorded_issue", "current"),
    ("content_match", "no_recorded_issue", "current"),
    ("metadata_changed", "coverage_unavailable", "unverified"),
    ("content_changed", "coverage_unavailable", "stale"),
    ("content_match", "partial", "partial"),
    ("not_tracked", "coverage_unavailable", "partial"),
])
def test_truncated_ignore_ledger_keeps_exact_path_evidence(monkeypatch, signal, status, expected):
    context = dict(projectId="project", cardId="builder", deckId="deck_builder", tools={"cbm.check_index_coverage"})
    result = _coverage_page(["client/entry.ts"])
    result["metadata"]["recording_status"] = "truncated"
    result["paths"][0].update(freshness=signal, status=status)
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", lambda **_: [result])
    health, error = codegraph_reference_reads._codegraph_freshness(context, ["client/entry.ts"])
    assert not error and health["status"] == expected
    assert health["coverage"]["paths"][0]["freshness"] == signal


def test_coverage_batches_exact_paths_and_separates_unrelated_changes(monkeypatch):
    context = dict(projectId="project", cardId="builder", deckId="deck_builder", tools={"cbm.check_index_coverage"})
    paths = [f"client/source{i}.ts" for i in range(109)]
    observed = []

    def read(**kwargs):
        pages = []
        for name, args in kwargs["calls"]:
            assert name == "cbm.check_index_coverage" and 0 < len(args["paths"]) <= 48
            observed.extend(args["paths"])
            page = _coverage_page(args["paths"])
            for entry in page["paths"]:
                if entry["path"] == paths[-1]:
                    entry["freshness"] = "not_tracked"
                if entry["path"] == paths[-2]:
                    entry["freshness"] = "metadata_changed"
            pages.append(page)
        return pages

    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", read)
    health, error = codegraph_reference_reads._codegraph_freshness(context, paths)
    assert not error and observed == paths and health["status"] == "partial"
    assert health["coverage"]["counts"] == {"current": 107, "not_tracked": 1, "metadata_changed": 1}
    assert codegraph_reference_reads._codegraph_freshness(context, paths[:1])[0]["status"] == "current"


@pytest.mark.parametrize("problem", ["scope", "stamp", "unknown", "incomplete", "duplicate", "mixed", "truncated", "republished"])
def test_coverage_cannot_promote_unverified_or_mixed_pages(monkeypatch, problem):
    context = dict(projectId="project", cardId="builder", deckId="deck_builder", tools={"cbm.check_index_coverage"})
    paths = [f"client/{i}.ts" for i in range(55)]

    def read(**kwargs):
        pages = [_coverage_page(args["paths"]) for _, args in kwargs["calls"]]
        if problem == "scope":
            pages[0]["project"] = "elsewhere"
        elif problem == "stamp":
            pages[0]["metadata"]["generation"] = "older"
        elif problem == "unknown":
            pages[0]["paths"][0]["freshness"] = "unknown"
        elif problem == "incomplete":
            pages[0]["metadata"]["hash_records_complete"] = False
        elif problem == "duplicate":
            pages[0]["paths"][1] = pages[0]["paths"][0]
        elif problem == "mixed":
            pages[1] = _coverage_page(kwargs["calls"][1][1]["paths"], "later")
        elif problem == "republished":
            pages[1]["metadata"]["recorded_at"] = "later"
        else:
            pages[1]["path_has_more"] = True
        return pages

    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", read)
    health, error = codegraph_reference_reads._codegraph_freshness(context, paths)
    assert error and health["status"] == "unverified"


def test_builder_sets_use_only_present_declared_members_and_do_not_imply_edit_access():
    base = "apps/python-models/app/python_models/"
    rows = [{"feature": "Trading", "filePath": base + name + ".py"} for name in
            ("forecast_components", "forecast_estimators", "trading_backtest", "trading_paper_orders")]
    rows += [{"feature": "Creative Canvas", "filePath": "client/Home.tsx"},
             {"feature": "Credentials", "filePath": "other/forecast_estimators.py"}]
    groups = codegraph_reference_reads.builder_code_sets(rows)
    assert groups["Forecast models"] == [base + "forecast_estimators.py"]
    assert groups["Agent interfaces"] == groups["Home publications"] == ["client/Home.tsx"]
    assert groups["Backtests"] == [base + "trading_backtest.py"]
    assert not any("paper_orders" in path for group in groups.values() for path in group)
    assert codegraph_reference_reads.builder_code_sets([]) == {}


def test_backtest_features_keep_source_paths_scoped_and_use_original_work_subjects(monkeypatch):
    from unittest.mock import MagicMock
    from app.python_models import postgres, quant_works

    db = MagicMock()
    cursor = db.__enter__.return_value.cursor.return_value.__enter__.return_value
    ticker = {"authority":"knowgraph", "entityId":"saved-ticker"}
    bot = {"authority":"thinkgraph", "entityId":"saved-bot"}
    cursor.fetchall.return_value = [
        ("one", "Strategy", "rule", "engine", ticker, bot, "work", "SYM", "study", "2026-01-01"),
        ("two", "Strategy", "rule", "engine", None, bot, "wrong", "SYM", "study", "2026-01-01"),
    ]
    monkeypatch.setattr(postgres, "connect_postgres", lambda **kw: db)
    monkeypatch.setattr(quant_works, "_source", lambda *args: (["present.py","missing.py"], []))
    features, more = codegraph_reference_reads._backtested_bots(
        {"projectId":"project", "deckId":"deck"}, {"present.py"})
    assert not more and len(features) == 1
    query, args = cursor.execute.call_args.args
    assert "completed" in query and args == ("project","deck",quant_works.ORIGIN)
    props = features[0]["properties"]
    assert props["memberFilePaths"] == ["present.py"]
    assert props["backtests"][0]["ticker"] == ticker and props["backtests"][0]["bot"] == bot
    assert props["backtests"][0]["work"] == "work"


def test_exact_file_membership_and_annotation_coverage_are_separate(monkeypatch, tmp_path):
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    paths = ["client/a.ts", "client/b.ts"]
    (tmp_path / "client").mkdir()
    for path in paths:
        (tmp_path / path).write_text("// Entity: Portfolio\n// Relationship: Renders a view.", encoding="utf8")
    monkeypatch.setattr(codegraph_reference_reads, "_checkout_source_paths", lambda: set(paths))
    tools = {"cbm.check_index_coverage", "cbm.search_code", "cbm.query_graph"}
    context = dict(projectId="p", deckId="deck_builder", cardId="builder", tools=tools)

    def read(**kwargs):
        operation, args = kwargs["calls"][0]
        if operation == "cbm.check_index_coverage":
            page = _coverage_page(args["paths"])
            page["paths"][0].update(status="coverage_unavailable", freshness="metadata_changed")
            return [page]
        assert operation == "cbm.query_graph" and "MATCH (a:File)" in args["query"]
        return [dict(columns=["selected"], rows=[[paths[0]]])]

    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", read)
    result = codegraph_reference_reads._read_codegraph_projection(context)
    assert result["projection"]["metadata"]["classifiedFileCount"] == 2
    assert result["freshness"]["coverage"]["indexedFileCount"] == 1
    assert result["freshness"]["status"] == "partial"
    assert [p["indexed"] for p in result["freshness"]["coverage"]["paths"]] == [True, False]
    assert result["freshness"]["coverage"]["paths"][0]["state"] == "unverified"


def test_projection_accounts_for_current_authored_files_without_claiming_cbm_edges(monkeypatch, tmp_path):
    import subprocess

    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    (tmp_path / ".git").mkdir()
    for name in ("graph.ts", "page.ts", "no-pair.ts"):
        source = tmp_path / "client" / name
        source.parent.mkdir(exist_ok=True)
        source.write_text("// Entity: Portfolio\n// Relationship: Supplies a view.\n"
                          if name != "no-pair.ts" else "export {};", encoding="utf-8")
    def listing(args, **options):
        assert "ls-files" in args and "-z" in args and options["cwd"] == tmp_path
        return subprocess.CompletedProcess(args, 0,
            b"client/graph.ts\0client/page.ts\0client/no-pair.ts\0client/vendor/bad.ts\0../bad.py\0.env\0")
    monkeypatch.setattr(subprocess, "run", listing)
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
                        lambda **_: [{"files": ["client/graph.ts"], "has_more": False}])
    payload = codegraph_reference_reads._read_codegraph_projection({
        "projectId": "project-1", "deckId": "deck_builder", "cardId": "builder", "tools": {"cbm.search_code"},
    })
    projection = payload["projection"]
    assert projection["nodes"][0]["properties"]["memberFilePaths"] == ["client/graph.ts", "client/page.ts"]
    assert projection["edges"] == []
    assert projection["metadata"]["eligibleFileCount"] == 3
    assert projection["metadata"]["classifiedFileCount"] == 2
    assert projection["metadata"]["cbmHeaderFileCount"] == 1
    assert projection["metadata"]["unclassifiedFiles"] == ["client/no-pair.ts"]
    assert payload["status"] == "partial"


def test_stale_checkout_exposes_real_categories_without_waiting_on_repository_search(monkeypatch, tmp_path):
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    path = "client/instrument.ts"
    (tmp_path / "client").mkdir()
    (tmp_path / path).write_text("// Entity: Measurement\n// Relationship: Reads observations.", encoding="utf8")
    monkeypatch.setattr(codegraph_reference_reads, "_checkout_source_paths", lambda: {path})
    monkeypatch.setattr(codegraph_reference_reads, "_codegraph_freshness",
                        lambda _, paths: ({"status": "stale", "coverage": {"generation": "previous"}}, None))
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
                        lambda **_: pytest.fail("stale source search cannot gate the authorized checkout"))
    context = {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
               "tools": {"cbm.search_code", "cbm.check_index_coverage"}}
    view = codegraph_reference_reads._read_codegraph_projection(context)
    assert view["status"] == "partial" and view["freshness"]["status"] == "stale"
    assert view["projection"]["metadata"]["cbmHeaderFileCount"] is None
    assert view["projection"]["nodes"][0]["properties"]["memberFilePaths"] == [path]
    assert view["projection"]["edges"] == []
    assert codegraph_reference_reads._read_codegraph_projection({**context, "tools": set()})["projection"] is None


def test_projection_does_not_report_ready_when_source_headers_are_unreadable(monkeypatch, tmp_path):
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    monkeypatch.setattr(codegraph_reference_reads.saved_cards, "load_deck",
                        lambda *_args: _saved_builder(tools=["cbm.search_graph", "cbm.search_code"]))
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
                        lambda **_: [{"files": ["client/file.ts"], "has_more": False}])
    result = read_codegraph_view({"projectId": "project-1", "deckId": "deck_builder",
                                 "cardId": "builder", "mode": "projection"})
    assert result["status"] == "unavailable"
    assert result["projection"]["metadata"]["classifiedFileCount"] == 0
    assert result["errors"] == [{"purpose": "feature-annotations", "operation": "source-header",
                                 "code": "codegraph_source_header_unavailable", "filePath": "client/file.ts"}]


def test_header_reads_preserve_the_line_80_boundary_and_reject_outside_paths(monkeypatch, tmp_path):
    root = tmp_path / "repo"
    source_file = root / "client/edge.ts"
    source_file.parent.mkdir(parents=True)
    source_file.write_text("\n" * 79 + "// Entity: Boundary\n// Relationship: Last eligible pair.\n"
                           "// Entity: Too late\n// Relationship: Must not enter the graph.\n", encoding="utf-8")
    (tmp_path / "outside.py").write_text("# Entity: Private\n# Relationship: Not repository source.\n", encoding="utf-8")
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", root)
    contributions, errors = codegraph_reference_reads._feature_contributions([
        "client/edge.ts", "../outside.py",
    ])
    assert [item["feature"] for item in contributions] == ["Boundary"]
    assert contributions[0]["entityLine"] == 80
    assert contributions[0]["relationshipLine"] == 81
    assert errors[0]["filePath"] == "../outside.py"


def test_categories_require_saved_cbm_grants_but_exact_file_text_is_independent(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    source = tmp_path / "client/example.ts"
    source.parent.mkdir()
    source.write_text("// Entity: Example\n// Relationship: Explains this file.\nexport const value = 1;", encoding="utf-8")
    monkeypatch.setattr(codegraph_reference_reads.saved_cards, "load_deck",
                        lambda *_: _saved_builder(tools=[]))
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
                        lambda **_: pytest.fail("annotation graph must not call CBM"))

    result = read_codegraph_view({
        "projectId": "project-1",
        "deckId": "deck_builder",
        "cardId": "builder",
        "mode": "projection",
    })

    assert result["status"] == "unavailable"
    assert result["errors"][0]["operation"] == "cbm.search_code"
    opened = read_codegraph_view({"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
                                 "mode": "source", "filePath": "client/example.ts"})
    assert opened["status"] == "ready"
    assert opened["fileSource"]["content"] == source.read_text(encoding="utf-8")
    assert opened["fileSource"]["graphSystem"] == "repository"
    assert "cbmQualifiedName" not in opened["fileSource"]


def test_category_discovery_uses_complete_cbm_pages_not_a_directory_scan(monkeypatch):
    offsets = []
    def reader(**kwargs):
        offset = kwargs["calls"][0][1]["result_offset"]
        offsets.append(offset)
        return [{"files": ["client/a.ts" if offset == 0 else "client/b.ts"],
                 "has_more": offset == 0, "next_offset": 1}]
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", reader)
    result = codegraph_reference_reads._category_source_paths(
        {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder"})
    assert result == ["client/a.ts", "client/b.ts"]
    assert offsets == [0, 1]


def test_category_discovery_includes_raw_header_matches_and_paginates_both_streams(monkeypatch):
    calls = []
    def reader(**kwargs):
        operation, params = kwargs["calls"][0]
        assert operation == "cbm.search_code" and params["raw_limit"] > 0
        calls.append((params["result_offset"], params["raw_offset"]))
        if len(calls) == 1:
            return [{"files": ["client/one.ts", "client/raw.ts"], "has_more": True,
                     "next_offset": 1, "raw_has_more": True, "raw_returned": 1, "raw_next_offset": 1}]
        if len(calls) == 2:
            return [{"files": ["client/two.ts", "client/raw.ts"], "has_more": False,
                     "raw_has_more": True, "raw_returned": 1, "raw_next_offset": 2}]
        return [{"files": ["client/two.ts", "client/third.ts", "../outside.py"],
                 "has_more": False, "raw_has_more": False}]
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", reader)
    paths = codegraph_reference_reads._category_source_paths(
        {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder"})
    assert calls == [(0, 0), (1, 1), (1, 2)]
    assert paths == ["client/one.ts", "client/raw.ts", "client/third.ts", "client/two.ts"]


def test_category_discovery_refuses_a_stalled_raw_page(monkeypatch):
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
                        lambda **_: [{"files": [], "raw_has_more": True, "raw_returned": 0}])
    with pytest.raises(codegraph_reference_reads.GraphReadError, match='cursor_not_advancing'):
        codegraph_reference_reads._category_source_paths(
            {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder"})


def _query_rows(rows, **pagination):
    return {"columns": ["selected", "neighbor", "predicate"], "rows": rows, **pagination}


def test_codegraph_file_edges_join_windows_paths_to_repository_source_ids(monkeypatch):
    root = codegraph_reference_reads._REPO_ROOT.as_posix().replace("/", "\\")
    absolute = root + r"\client\target.ts"
    monkeypatch.setattr(
        codegraph_reference_reads, "call_graph_read_tools",
        lambda **_: [_query_rows([
            [r"client\a.ts", absolute, "CALLS"],
            [r"client\\a.ts", absolute.replace("\\", "\\\\"), "IMPORTS"],
            ["client/a.ts", r"client\..\outside.ts", "CALLS"],
            ["client/a.ts", root + r"\client\..\outside.ts", "CALLS"],
            ["client/a.ts", r"Z:\foreign\client\outside.ts", "CALLS"],
            ["client/a.ts", root + r"-other\client\outside.ts", "CALLS"],
        ]), _query_rows([])],
    )
    result = codegraph_reference_reads._read_codegraph_files(
        {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
         "tools": {"cbm.query_graph"}}, ["client/a.ts"])
    assert result["status"] == "ready"
    assert result["errors"] == []
    assert {node["id"] for node in result["projection"]["nodes"]} == {
        "source-file:client/a.ts", "source-file:client/target.ts",
    }
    assert {(edge["source"], edge["predicate"], edge["target"]) for edge in result["projection"]["edges"]} == {
        ("source-file:client/a.ts", "CALLS", "source-file:client/target.ts"),
        ("source-file:client/a.ts", "IMPORTS", "source-file:client/target.ts"),
    }


def test_codegraph_file_set_uses_two_cbm_queries_not_per_file_symbol_traces(monkeypatch):
    monkeypatch.setattr(codegraph_reference_reads.saved_cards, "load_deck",
                        lambda *_: _saved_builder(tools=["cbm.query_graph"]))
    observed = []
    def reader(**kwargs):
        observed.append(kwargs)
        assert len(kwargs["calls"]) == 2
        assert kwargs["calls"][1][1]["query"].startswith("MATCH (a)<-[r:CALLS|IMPORTS]-(b)")
        for operation, arguments in kwargs["calls"]:
            assert operation == "cbm.query_graph"
            assert '"client/a.ts", "client/b.ts"' in arguments["query"]
            assert "RETURN DISTINCT" in arguments["query"]
            assert "CALLS|IMPORTS" in arguments["query"]
            assert "OPTIONAL MATCH" not in arguments["query"]
        return [
            _query_rows([["client/a.ts", "client/target.ts", "CALLS"],
                         ["client/a.ts", "client/target.ts", "IMPORTS"],
                         ["client/a.ts", "client/a.ts", "CALLS"],
                         ["client/a.ts", "<python-builtins>", "CALLS"]]),
            _query_rows([["client/b.ts", "client/caller.ts", "CALLS"]]),
        ]
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", reader)
    result = read_codegraph_view({"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
                                 "mode": "file", "filePaths": ["client/a.ts", "client/b.ts"]})
    assert result["status"] == "ready"
    assert len(observed) == 1
    assert observed[0]["concurrent"] is True
    assert observed[0]["deadline_seconds"] == 30
    assert {(edge["source"], edge["predicate"], edge["target"]) for edge in result["projection"]["edges"]} == {
        ("source-file:client/a.ts", "CALLS", "source-file:client/target.ts"),
        ("source-file:client/a.ts", "IMPORTS", "source-file:client/target.ts"),
        ("source-file:client/caller.ts", "CALLS", "source-file:client/b.ts"),
    }
    assert all(node["properties"]["recordKind"] == "file" for node in result["projection"]["nodes"])
    assert result["projection"]["metadata"]["selectedFilePaths"] == ["client/a.ts", "client/b.ts"]


def test_file_without_links_is_distinguished_from_unindexed_file(monkeypatch):
    def reader(**kwargs):
        calls = kwargs["calls"]
        if len(calls) == 2:
            return [_query_rows([]), _query_rows([])]
        assert calls[0][0] == "cbm.query_graph"
        assert calls[0][1]["query"] == (
            'MATCH (a:File) WHERE a.file_path IN ["client/a.ts", "client/missing.ts"] '
            'RETURN DISTINCT a.file_path AS selected'
        )
        return [{"columns": ["selected"], "rows": [["client/a.ts"]]}]

    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", reader)
    result = codegraph_reference_reads._read_codegraph_files(
        {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
         "tools": {"cbm.query_graph"}}, ["client/a.ts", "client/missing.ts"])
    assert result["projection"]["edges"] == []
    assert [error["filePath"] for error in result["errors"]] == ["client/missing.ts"]
    assert result["errors"][0]["code"] == "codegraph_file_not_indexed"
    files = {item["label"]: item["properties"] for item in result["projection"]["nodes"]}
    assert files["a.ts"]["structuralComplete"] is True
    assert files["missing.ts"]["structuralComplete"] is False


def test_file_query_pages_are_complete_without_a_total_neighbor_limit(monkeypatch):
    calls = []
    def reader(**kwargs):
        calls.extend(kwargs["calls"])
        if len(calls) == 2:
            return [
                _query_rows([["client/a.ts", "client/one.ts", "CALLS"]],
                            has_more=True, truncated=True, next_cursor="page-two"),
                _query_rows([["client/a.ts", "", ""]]),
            ]
        assert len(kwargs["calls"]) == 1
        assert kwargs["calls"][0][1]["cursor"] == "page-two"
        return [_query_rows([["client/a.ts", "client/two.ts", "CALLS"]])]
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools", reader)
    result = codegraph_reference_reads._read_codegraph_files(
        {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
         "tools": {"cbm.query_graph"}}, ["client/a.ts"])
    assert result["status"] == "ready" and not result["truncated"]
    assert len(result["projection"]["edges"]) == 2
    assert len(result["projection"]["nodes"]) == 3


def test_nonadvancing_query_cursor_is_incomplete_not_ready(monkeypatch):
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
        lambda **kwargs: [_query_rows([["client/a.ts", "", ""]], has_more=True, next_cursor="same")
                          for _ in kwargs["calls"]])
    result = codegraph_reference_reads._read_codegraph_files(
        {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
         "tools": {"cbm.query_graph"}}, ["client/a.ts"])
    assert result["status"] == "partial" and result["truncated"]
    assert result["errors"][0]["code"] == "codegraph_cursor_not_advancing"
    assert result["projection"]["nodes"][0]["properties"]["structuralComplete"] is False


def test_missing_indexed_file_and_failed_query_do_not_become_empty_success(monkeypatch):
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
        lambda **kwargs: [_query_rows([]), {"error": "read_timeout"}])
    result = codegraph_reference_reads._read_codegraph_files(
        {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
         "tools": {"cbm.query_graph"}}, ["client/missing.ts"])
    assert result["status"] == "partial"
    assert {error["code"] for error in result["errors"]} == {"read_timeout", "codegraph_file_lookup_unverified"}
    assert result["projection"]["nodes"][0]["properties"]["structuralComplete"] is False


def test_query_rejects_rows_outside_the_requested_file_set(monkeypatch):
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
        lambda **kwargs: [_query_rows([["client/a.ts", "", ""],
                                     ["client/unselected.ts", "client/other.ts", "CALLS"]]),
                          _query_rows([["client/a.ts", "", ""]])])
    result = codegraph_reference_reads._read_codegraph_files(
        {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
         "tools": {"cbm.query_graph"}}, ["client/a.ts"])
    assert result["status"] == "partial"
    assert result["errors"][0]["code"] == "codegraph_result_scope_invalid"
    assert result["projection"]["edges"] == []


def test_file_expansion_requires_saved_query_grant_before_provider_call(monkeypatch):
    monkeypatch.setattr(codegraph_reference_reads.saved_cards, "load_deck",
                        lambda *_: _saved_builder(tools=["cbm.search_graph", "cbm.get_code_snippet", "cbm.trace_path"]))
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
                        lambda **_: pytest.fail("ungranted query must not run"))
    result = read_codegraph_view({"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
                                 "mode": "file", "filePaths": ["client/example.ts"]})
    assert result["status"] == "unavailable"
    assert result["errors"][0]["operation"] == "cbm.query_graph"


def test_file_source_reads_repository_text_without_symbol_tools(monkeypatch, tmp_path):
    import hashlib
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    source = tmp_path / "client/src/example.ts"
    source.parent.mkdir(parents=True)
    source.write_text("export const value = 1;", encoding="utf-8")
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
                        lambda **_: pytest.fail("file text must not call a symbol reader"))
    monkeypatch.setattr(codegraph_reference_reads.saved_cards, "load_deck",
                        lambda *_: pytest.fail("file text must not load an agent"))
    result = read_codegraph_view({"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
                                 "mode": "source", "filePath": "client/src/example.ts"})
    assert result["status"] == "ready"
    assert result["fileSource"]["content"] == "export const value = 1;"
    assert result["fileSource"]["provenance"]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert result["fileSource"]["graphSystem"] == "repository"
    assert result["fileSource"]["recordKind"] == "file"
    assert result["fileSource"]["sourceReference"] == "source-file:client/src/example.ts"
    assert "cbmQualifiedName" not in result["fileSource"]
    assert result["projection"] is None


def test_joomla_build_entry_does_not_expose_arbitrary_package_files(monkeypatch, tmp_path):
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    source = tmp_path / "packages/nx-joomla/workspace/build.cjs"
    source.parent.mkdir(parents=True)
    source.write_text("// Entity: Workspace\n// Relationship: Builds the application.", encoding="utf-8")
    payload = {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder", "mode": "source"}
    assert read_codegraph_view({**payload, "filePath": "packages/nx-joomla/workspace/build.cjs"})["status"] == "ready"
    source.with_name("private.cjs").write_text("private", encoding="utf-8")
    assert read_codegraph_view({**payload, "filePath": "packages/nx-joomla/workspace/private.cjs"})["status"] == "unavailable"


def test_browser_source_refuses_symbol_selection_before_any_provider_call(monkeypatch):
    monkeypatch.setattr(codegraph_reference_reads, "call_graph_read_tools",
                        lambda **_: pytest.fail("symbol read must not run"))
    with pytest.raises(ValueError, match="codegraph_symbol_selection_not_supported"):
        read_codegraph_view({"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
                             "mode": "source", "qualifiedName": "C-Projects-LiquidAIty-main.client.example.run"})


def test_repository_source_reports_its_display_limit_and_refuses_outside_paths(monkeypatch, tmp_path):
    source = tmp_path / "client/example.ts"
    source.parent.mkdir(parents=True)
    source.write_text("0123456789abcdef", encoding="utf-8")
    monkeypatch.setattr(codegraph_reference_reads, "_REPO_ROOT", tmp_path)
    monkeypatch.setattr(codegraph_reference_reads, "_MAX_FILE_SOURCE_CHARS", 10)
    payload = {"projectId": "project-1", "deckId": "deck_builder", "cardId": "builder",
               "mode": "source", "filePath": "client/example.ts"}
    clipped = read_codegraph_view(payload)
    assert clipped["status"] == "partial"
    assert clipped["fileSource"]["content"] == "0123456789"
    assert "sha256" not in clipped["fileSource"]["provenance"]
    assert clipped["fileSource"]["truncated"] is True
    refused = read_codegraph_view({**payload, "filePath": "../outside.py"})
    assert refused["status"] == "unavailable" and refused["fileSource"] is None
