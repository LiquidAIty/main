"""CBM file-edge queries and exact symbol reads for CodeGraph."""
# Entity: CodeGraph
# Relationship: Reconciles the authorized checkout's annotations and exact source fingerprints with per-file CBM coverage, callers and dependencies.
# Entity: Builder Card
# Relationship: Groups authorized source references for Builder using the saved Card identity, revision, deck and exact CBM grants.
# Entity: Automated Trading Bots
# Relationship: Connects completed Project backtest Works to ticker and bot provider IDs and available current implementation paths.
# Entity: Tool Catalog
# Relationship: This file checks each required CBM operation against Builder's saved tool ceiling before opening the authenticated graph-read session.
# Entity: Project Knowledge Graph
# Relationship: This file projects source categories, exact symbols, Files, and structural edges for the shared graph workspace and MCP pointer reads without replacing CBM as structural authority.

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from io import BytesIO, TextIOWrapper
from itertools import islice
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.python_models import codegraph_repository as repository, saved_cards
from app.python_models.graph_read_contract import (
    GRAPH_RECORD_BODY_LIMIT,
    MAX_GRAPH_READ_RESULTS,
    GraphReadError,
    utc_now_text,
)
from app.python_models.graph_read_client import call_graph_read_tools


_REPO_ROOT = Path(__file__).resolve().parents[4]
_CODEGRAPH_PROJECT = "C-Projects-LiquidAIty-main"
_CODEGRAPH_DECK_ID = "deck_builder"
_CODEGRAPH_CARD_ID = "builder"
_CBM_PAGE_SIZE = 200
_MAX_FILE_SOURCE_CHARS = 256_000
_EXCLUDED_SOURCE_PARTS = frozenset({
    ".git", ".nx", ".pytest_cache", ".venv", "__pycache__", "dist",
    "node_modules", "vendor", "venv",
})
_FEATURE_ENTITY = re.compile(
    r"^\s*(?:#|//|\*)\s*Entity:\s*(.+?)\s*(?:\*/)?$",
)
_FEATURE_RELATIONSHIP = re.compile(
    r"^\s*(?:#|//|\*)\s*Relationship:\s*(.+?)\s*(?:\*/)?$",
)


def _provider_scope(context: dict[str, Any] | None = None) -> dict[str, str]:
    # An explicitly bound local developer checkout uses the canonical CBM project.
    if context and repository.developer_checkout(context.get("projectId"), context.get("deckId")):
        return {"project": _CODEGRAPH_PROJECT}
    # The hosted MCP adapter resolves the actual CBM name on its trusted connection.
    return {} if repository.scoped() else {"project": _CODEGRAPH_PROJECT}


def read_codegraph_exact(
    project_id: str,
    deck_id: str,
    card_id: str,
    requested_qualified_name: str,
    *,
    bounded_expansion: int = 0,
    result_limit: int = MAX_GRAPH_READ_RESULTS,
    include_tests: bool = False,
) -> dict[str, Any] | None:
    """Read one qualified current symbol through the official MCP/CBM seam."""

    if bounded_expansion < 0 or bounded_expansion > 3:
        raise GraphReadError("graph_read_expansion_invalid")
    if result_limit < 1 or result_limit > MAX_GRAPH_READ_RESULTS:
        raise GraphReadError("graph_read_result_limit_invalid")
    if not project_id or not deck_id or not card_id:
        raise GraphReadError("codegraph_context_missing")
    root = repository.installed_checkout(project_id, deck_id)[1] if repository.scoped() else _REPO_ROOT
    context = {"projectId": project_id, "deckId": deck_id}
    calls: list[tuple[str, dict[str, Any]]] = [
        ("cbm.get_code_snippet", {
            **_provider_scope(context),
            "qualified_name": requested_qualified_name,
            "include_neighbors": False,
            "format": "json",
        }),
    ]
    if bounded_expansion:
        calls.append(("cbm.trace_path", {
            **_provider_scope(context),
            "function_name": requested_qualified_name,
            "direction": "both",
            "depth": bounded_expansion,
            "mode": "calls",
            "include_tests": include_tests,
            "limit": result_limit,
            "format": "json",
        }))
    try:
        results = call_graph_read_tools(
            project_id=project_id,
            deck_id=deck_id,
            card_id=card_id,
            calls=calls,
        )
    except Exception as error:
        raise GraphReadError("codegraph_read_failed") from error
    if len(results) != len(calls):
        raise GraphReadError("codegraph_result_invalid")
    snippet = results[0]
    qualified_name = str(snippet.get("qualified_name") or "").strip()
    source = str(snippet.get("source") or "")
    if qualified_name != requested_qualified_name or not source.strip():
        return None
    file_path = _repository_path(str(snippet.get("file_path") or ""), root)
    if not file_path:
        raise GraphReadError("codegraph_result_scope_invalid")
    project = project_id if repository.scoped() else _CODEGRAPH_PROJECT
    relationships = results[1] if len(results) > 1 else {}
    evidence = {
        key: _codegraph_trace_records(relationships.get(key))
        for key in ("callers", "callees")
        if _codegraph_trace_records(relationships.get(key))
    }
    return {
        "graphSystem": "cbm",
        "cbmQualifiedName": qualified_name,
        "recordKind": "symbol",
        "type": str(snippet.get("label") or "Symbol"),
        "title": str(snippet.get("name") or qualified_name.rsplit(".", 1)[-1]),
        "content": source[:GRAPH_RECORD_BODY_LIMIT],
        "properties": {
            "project": project,
            "file": file_path,
            "startLine": snippet.get("start_line"),
            "endLine": snippet.get("end_line"),
            "signature": snippet.get("signature"),
            "fingerprint": snippet.get("fp"),
        },
        "relationshipEvidence": evidence,
        "provenance": {
            "project": project,
            **({} if repository.scoped() else {"repositoryRoot": root.as_posix()}),
            "qualifiedSymbol": qualified_name,
        },
        "asOf": utc_now_text(),
        "readOperation": "cbm.get_code_snippet",
        "truncated": bool(relationships.get("truncated") is True),
    }


def _codegraph_trace_records(value: Any) -> list[dict[str, Any]]:
    """Normalize CBM JSON trace rows without interpreting their meaning."""

    if isinstance(value, list):
        return [dict(item) for item in value if isinstance(item, dict)]
    if not isinstance(value, dict):
        return []
    columns = value.get("cols")
    groups = value.get("groups")
    if not isinstance(columns, list) or not isinstance(groups, list):
        return []
    records: list[dict[str, Any]] = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        prefix = str(group.get("qn_prefix") or "").strip()
        rows = group.get("rows")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, list) or len(row) != len(columns):
                continue
            record = {str(columns[index]): item for index, item in enumerate(row)}
            name = str(record.get("name") or "").strip()
            if name:
                record["qualified_name"] = f"{prefix}.{name}" if prefix else name
            records.append(record)
    return records


def read_codegraph_view(payload: dict[str, Any]) -> dict[str, Any]:
    """Read one fixed-purpose browser CodeGraph view through saved Builder grants."""

    if not isinstance(payload, dict):
        raise ValueError("codegraph_read_payload_invalid")
    project_id = str(payload.get("projectId") or "").strip()
    deck_id = str(payload.get("deckId") or "").strip()
    card_id = str(payload.get("cardId") or "").strip()
    mode = str(payload.get("mode") or "").strip()
    if not project_id:
        raise ValueError("codegraph_project_required")
    if deck_id != _CODEGRAPH_DECK_ID or card_id != _CODEGRAPH_CARD_ID:
        raise ValueError("codegraph_saved_scope_invalid")
    if mode not in {"projection", "file", "source"}:
        raise ValueError("codegraph_read_mode_invalid")

    context = {"projectId": project_id, "deckId": deck_id, "cardId": card_id}
    if repository.scoped():
        try:
            _, context["checkout"] = repository.installed_checkout(project_id, deck_id)
        except GraphReadError as error:
            return _provider_failure(context, mode=mode, operation="repository", code=str(error))
    if mode == "projection":
        context.update(_saved_builder_context(project_id, deck_id, card_id))
        return _read_codegraph_projection(context)
    if "qualifiedName" in payload:
        raise ValueError("codegraph_symbol_selection_not_supported")
    file_path = str(payload.get("filePath") or "").strip()
    if mode == "source":
        return _read_codegraph_file_source(context, file_path)
    file_paths = payload.get("filePaths")
    if file_path or not isinstance(file_paths, list) or not file_paths \
            or any(not isinstance(path, str) or not path.strip() for path in file_paths):
        raise ValueError("codegraph_file_paths_required")
    context.update(_saved_builder_context(project_id, deck_id, card_id))
    return _read_codegraph_files(context, file_paths)


def _saved_builder_context(
    project_id: str,
    deck_id: str,
    card_id: str,
) -> dict[str, Any]:
    try:
        loaded = saved_cards.load_deck(project_id, deck_id)
    except Exception as error:
        raise GraphReadError("codegraph_saved_deck_unavailable") from error
    deck = loaded.get("deck")
    if not isinstance(deck, dict):
        raise GraphReadError("codegraph_saved_deck_invalid")
    cards = [
        card for card in deck.get("nodes") or []
        if isinstance(card, dict)
        and card.get("id") == card_id
        and card.get("enabled") is not False
        and isinstance(card.get("runtime"), dict)
        and card["runtime"].get("kind") == "hermes"
        and card["runtime"].get("profile") == "builder"
    ]
    if len(cards) != 1:
        raise GraphReadError("codegraph_saved_builder_unavailable")
    card = cards[0]
    runtime_options = card.get("runtimeOptions")
    tools = {
        str(value).strip() for value in (
            runtime_options.get("tools") if isinstance(runtime_options, dict) else []
        ) or []
        if isinstance(value, str) and value.strip()
    }
    meta = loaded.get("meta") if isinstance(loaded.get("meta"), dict) else {}
    return {
        "projectId": str(loaded.get("projectId") or project_id),
        "deckId": deck_id,
        "cardId": card_id,
        "cardRevisionId": str(card.get("_cardRevisionId") or ""),
        "cardRevision": card.get("_cardRevision"),
        "deckRevision": str(meta.get("deckRevision") or ""),
        "tools": tools,
    }


def _scope(context: dict[str, Any]) -> dict[str, Any]:
    return {
        key: context.get(key)
        for key in (
            "projectId", "deckId", "cardId", "cardRevisionId", "cardRevision",
            "deckRevision",
        )
    } | {"cbmProject": context.get("cbmProject", "") if repository.scoped() else _CODEGRAPH_PROJECT}


def _missing_grants(
    context: dict[str, Any],
    required: set[str],
    *,
    mode: str,
) -> dict[str, Any] | None:
    missing = sorted(required - set(context["tools"]))
    if not missing:
        return None
    return {
        "schemaVersion": "codegraph.read.v1",
        "status": "unavailable",
        "mode": mode,
        "scope": _scope(context),
        "projection": None,
        "fileSource": None,
        "freshness": {"status": "unverified", "coverage": None},
        "truncated": False,
        "errors": [
            {
                "purpose": "authorization",
                "operation": tool,
                "code": "codegraph_saved_tool_not_granted",
            }
            for tool in missing
        ],
    }


def _provider_failure(
    context: dict[str, Any],
    *,
    mode: str,
    operation: str,
    code: str,
) -> dict[str, Any]:
    return {
        "schemaVersion": "codegraph.read.v1",
        "status": "unavailable",
        "mode": mode,
        "scope": _scope(context),
        "projection": None,
        "fileSource": None,
        "freshness": {"status": "unverified", "coverage": None},
        "truncated": False,
        "errors": [{"purpose": mode, "operation": operation, "code": code}],
    }


def _eligible_source_path(value: str) -> bool:
    path = value.replace("\\", "/").strip("/")
    parts = path.split("/")
    if repository.scoped():
        if any(not part or part.startswith(".") or part.lower() in _EXCLUDED_SOURCE_PARTS for part in parts):
            return False
        return ":" not in path and Path(path).suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
    if path in {"vite.config.ts", "packages/nx-joomla/workspace/build.cjs"}:
        return True
    if not parts or parts[0] not in {"apps", "client", "services", "builder-starters"}:
        return False
    if any(part in _EXCLUDED_SOURCE_PARTS for part in parts):
        return False
    if parts[-1] == "__init__.py":
        return False
    return Path(parts[-1]).suffix in {".py", ".ts", ".tsx"}


def _source_root(root: Path | None) -> Path:
    if root is not None:
        return root
    if repository.scoped():
        raise GraphReadError("codegraph_checkout_unavailable")
    return _REPO_ROOT.resolve()


def _open_source(root: Path, file_path: str):
    if ".." in file_path.replace("\\", "/").split("/") or not _eligible_source_path(file_path):
        raise ValueError("codegraph_source_path_outside_scope")
    if repository.scoped():
        return repository.open_source(root, file_path)
    path = (root / file_path).resolve(strict=True)
    if not _eligible_source_path(path.relative_to(root).as_posix()):
        raise ValueError("codegraph_source_path_outside_scope")
    return path.open("rb")


def _feature_contributions(file_paths: list[str], root: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Read the declared category and contribution from exact repository files."""
    contributions: dict[tuple[str, str, str], dict[str, Any]] = {}
    errors: list[dict[str, str]] = []
    root = _source_root(root)
    for file_path in file_paths:
        try:
            with TextIOWrapper(_open_source(root, file_path), encoding="utf-8-sig") as source:
                lines = list(islice(source, 81))
        except (OSError, ValueError):
            errors.append({"purpose": "feature-annotations", "operation": "source-header",
                           "code": "codegraph_source_header_unavailable", "filePath": file_path})
            continue
        for offset, line in enumerate(lines[:-1]):
            entity = _FEATURE_ENTITY.match(line)
            relationship = _FEATURE_RELATIONSHIP.match(lines[offset + 1])
            if not entity or not relationship:
                continue
            feature, statement = entity.group(1).strip(), relationship.group(1).strip()
            if not feature or not statement:
                continue
            contributions[(file_path, feature, statement)] = {
                "filePath": file_path, "feature": feature, "relationship": statement,
                "entityLine": offset + 1, "relationshipLine": offset + 2,
            }
    return [contributions[key] for key in sorted(contributions)], errors


def _feature_id(name: str) -> str:
    return "feature:" + quote(name, safe="")


def _strategy_contributions(context: dict[str, Any], paths: list[str]) -> list[dict[str, Any]]:
    """Project the installed registry's named strategy groups onto exact indexed symbols."""
    if "cbm.query_graph" not in context["tools"]:
        return []
    prefix = "apps/python-models/app/python_models/"
    references = {
        (prefix + "quant_pine.py", "workbench_daily"): (
            "Swing Trading Bots", "Dispatches supported daily Swing configurations through PineWASM.",
        ),
        (prefix + "trading_backtest.py", "_run"): (
            "RSI mean reversion", "Loads the RSI template through StrategyRules when the backtest has no custom strategy.",
        ),
        (prefix + "native_intraday_rules.py", "_scalp_orders"): (
            "Opening Range Breakout", "Produces the registered ORB VWAP retest assignments.",
        ),
        (prefix + "count_condor.py", "strategy_library"): (
            "Options Strategies", "Builds research candidates from compatible listed options.",
        ),
    }
    targets = {key: value for key, value in references.items() if key[0] in paths}
    if not targets:
        return []
    from app.python_models.indicator_bot_rules import TEMPLATES
    from app.python_models.trading_backtest import strategy_registry

    registry = strategy_registry()
    strategy_ids = {
        "Swing Trading Bots": sorted(key for key in (*TEMPLATES, "channel_20_10", "supertrend_long")
                                     if registry.get(key, {}).get("cardBacktest")),
        "RSI mean reversion": ["rsi_mean_reversion"] if registry.get("rsi_mean_reversion", {}).get("cardBacktest") else [],
        "Opening Range Breakout": ["scalp_orb_vwap_retest"] if "scalp_orb_vwap_retest" in registry else [],
        "Options Strategies": sorted(key for key, row in registry.items() if row["family"] == "options"
                                     and row["status"] != "disabled"),
    }
    file_names = sorted({path for path, _ in targets})
    symbols = sorted({symbol for _, symbol in targets})
    [result] = call_graph_read_tools(
        project_id=context["projectId"], deck_id=context["deckId"], card_id=context["cardId"],
        calls=[("cbm.query_graph", {
            **_provider_scope(context),
            "query": f"MATCH (n:Function) WHERE n.file_path IN {json.dumps(file_names)} "
                     f"AND n.name IN {json.dumps(symbols)} RETURN n.file_path AS path, "
                     "n.name AS symbol, n.qualified_name AS qualified",
            "format": "json", "max_rows": 32,
        })],
    )
    if result.get("columns") != ["path", "symbol", "qualified"] or result.get("truncated") or result.get("has_more"):
        raise GraphReadError("codegraph_strategy_symbols_unavailable")
    contributions = []
    for path, symbol, qualified in sorted(result.get("rows") or []):
        target = targets.get((path, symbol))
        if target and isinstance(qualified, str) and qualified.rsplit(".", 1)[-1] == symbol:
            feature, relationship = target
            if strategy_ids[feature]:
                contributions.append({
                    "feature": feature, "filePath": path, "relationship": relationship,
                    "category": "Automated Trading Bots", "qualifiedSymbol": qualified,
                    "strategyIds": strategy_ids[feature],
                })
    return contributions


def builder_code_sets(contributions: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Use only authored feature memberships in this checkout. Sets never confer file access."""
    groups: dict[str, set[str]] = {}
    models = "apps/python-models/app/python_models/"
    trading = {item["filePath"] for item in contributions if item["feature"] == "Trading"}
    if models + "forecast_components.py" in trading:
        from app.python_models.forecast_components import COMPONENTS
        from app.python_models.forecast_model_audit import model_implementation

        for spec in COMPONENTS.values():
            path = models + model_implementation(spec)
            if path in trading:
                groups.setdefault("Forecast models", set()).add(path)
    # Exact reviewed source memberships. A checkout may contain only a subset.
    research = {
        "Forecasts": ("forecast_components", "forecast_features", "forecast_workbench", "forecast_model_audit",
                      "trading_forecast", "adaptive_trade_forecasts", "quant_forecast_batch", "quant_rolling_forecasts",
                      "quant_study_forecasts", "trading_forecast_qualification", "trading_forecast_validation",
                      "trading_workbench_runs", "forecast_neural", "forecast_estimators", "forecast_jev", "trading_statistics"),
        "Backtests": ("trading_backtest", "quant_backtests", "quant_count_studies", "quant_optimization",
                      "quant_pine", "quant_study_runner", "quant_study_policy", "quant_study_archive",
                      "quant_queue_results", "forecast_workbench", "workbench_bots", "daily_strategy_rules",
                      "indicator_bot_rules", "native_intraday_rules", "quant_works", "quant_work_view"),
    }
    for name, owners in research.items():
        members = trading.intersection(models + name + ".py" for name in owners)
        if members:
            groups[name] = members
    for item in contributions:
        feature, path = item["feature"], item["filePath"]
        if feature in {"Agent Builder", "Agent Canvas", "Agent Input", "Agent Messaging", "AgentGraph",
                       "Main Chat", "Card Terminals", "Saved Cards", "Card Scripts", "Creative Canvas",
                       "Trading", "Portfolio", "Building Modeling", "WorldView", "Project Knowledge Graph",
                       "Builder Card", "CodeGraph", "Agent UI"} and path.endswith((".tsx", ".jsx")):
            groups.setdefault("Agent interfaces", set()).add(path)
        if feature in {"Card Python", "Card Scripts", "Card Skills", "Card Prompts", "Builder Card",
                       "Automated Trading Bots", "Agent Code"}:
            groups.setdefault("Agent code", set()).add(path)
        if feature == "Automated Trading Bots" or (feature == "Trading" and path in {
            models + "indicator_bot_rules.py", models + "daily_strategy_rules.py", models + "native_intraday_rules.py",
            models + "workbench_bots.py", models + "quant_pine.py", models + "trading_backtest.py",
        }):
            groups.setdefault("Trading bots", set()).add(path)
        if feature == "Creative Canvas":
            groups.setdefault("Home publications", set()).add(path)
        if feature == "Builder Card" and path.startswith("builder-starters/"):
            groups.setdefault("Builder starters", set()).add(path)
    return {name: sorted(members) for name, members in sorted(groups.items())}


def _backtested_bots(context, paths):
    """One current code node per bot. Work IDs identify history, never the current source revision."""
    from app.python_models.postgres import connect_postgres
    from app.python_models.quant_works import ORIGIN, _source

    with connect_postgres(autocommit=False) as db, db.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("SET LOCAL statement_timeout = '5s'")
        cursor.execute("""
            SELECT DISTINCT ON (details#>>'{result,bot}', details->'subjectRef', details->'botRef',
                                details#>>'{result,rule}', details#>>'{result,engine}')
                details#>>'{result,bot}', details#>>'{result,botName}', details#>>'{result,rule}',
                details#>>'{result,engine}', details->'subjectRef', details->'botRef', record_id::text,
                details#>>'{result,ticker}', details#>>'{result,study}', details#>>'{result,completed}'
            FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id=%s AND record_kind='subject_work'
              AND details->>'origin'=%s AND details#>>'{result,status}'='completed'
            ORDER BY details#>>'{result,bot}', details->'subjectRef', details->'botRef',
                     details#>>'{result,rule}', details#>>'{result,engine}', event_at DESC, record_id
            LIMIT 2001
        """, (context["projectId"], context["deckId"], ORIGIN))
        rows = cursor.fetchall()
    bots = {}
    for key, name, rule, engine, ticker, bot, work, symbol, study, completed in rows[:2000]:
        if not key or not work or not symbol or not all(isinstance(ref, dict)
                and ref.get("authority") in ("thinkgraph", "knowgraph") and ref.get("entityId") for ref in (ticker, bot)):
            continue
        files, _ = _source(key, rule, engine)
        members = sorted(paths.intersection(files))
        item = bots.setdefault(key, {"id": "backtested-bot:" + quote(key, safe=""), "label": name or key,
            "type": "Feature", "etype": "Feature", "authority": "codegraph", "properties": {
                "recordKind": "feature", "featureName": name or key, "botId": key, "memberFilePaths": [],
                "category": "Backtested bots", "sourceAuthority": "quant-backtest-work", "backtests": []}})
        props = item["properties"]
        props["memberFilePaths"] = sorted(set(props["memberFilePaths"]).union(members))
        props["memberCount"] = len(props["memberFilePaths"])
        props["backtests"].append({"ticker": ticker, "bot": bot, "symbol": symbol, "work": work,
                                   "study": study, "completed": completed, "currentFiles": members})
    return list(bots.values()), len(rows) > 2000


def _category_source_paths(context: dict[str, Any]) -> list[str]:
    """Ask CBM for authored category declarations, never walk the repository."""
    paths: set[str] = set()
    # Headers outside a parsed symbol appear in CBM's raw match stream.
    # File mode merges both streams into files but paginates them independently.
    offsets = {"result_offset": 0, "raw_offset": 0}
    while True:
        results = call_graph_read_tools(
            project_id=context["projectId"], deck_id=context["deckId"], card_id=context["cardId"],
            calls=[("cbm.search_code", {
                **_provider_scope(context), "pattern": "Entity:",
                **({} if repository.scoped() else {
                    "path_filter": r"^(apps|client|services|builder-starters|agent-products|scripts|integrations|deploy|skills|\.agents/skills|packages)/|^vite\.config\.ts$",
                }),
                "mode": "files", "format": "json", "result_limit": 200,
                **offsets, "raw_limit": 200, "max_output_tokens": 16000,
            })],
        )
        result = results[0] if len(results) == 1 else {}
        if result.get("error"):
            raise GraphReadError(str(result["error"]))
        if not isinstance(result.get("files"), list):
            raise GraphReadError("codegraph_categories_unavailable")
        paths.update(path for value in result["files"] if isinstance(value, str)
                     and (path := _repository_path(value, context.get("checkout"))) and _eligible_source_path(path))
        if not result.get("has_more") and not result.get("raw_has_more"):
            return sorted(paths)
        for prefix, key in (("", "result_offset"), ("raw_", "raw_offset")):
            if result.get(prefix + "has_more"):
                following = result.get(prefix + "next_offset")
                if type(following) is not int or following <= offsets[key]:
                    raise GraphReadError("codegraph_category_cursor_not_advancing")
                offsets[key] = following


def _checkout_source_paths(root: Path | None = None) -> set[str] | None:
    """List first-party source for the repository served here. Git supplies names only."""
    root = _source_root(root)
    git = root / ".git"
    if not git.exists() or (repository.scoped() and (not git.is_dir() or git.is_symlink())):
        return None
    paths = [] if repository.scoped() else [
        "apps", "client", "services", "builder-starters", "agent-products", "scripts", "integrations", "deploy",
        "skills", ".agents/skills", "packages", "vite.config.ts",
    ]
    try:
        listing = subprocess.run(
            ["git", "-c", "core.fsmonitor=false",
             *(["--git-dir=.git", "--work-tree=."] if repository.scoped() else []),
             "ls-files", "-z", "--cached", "--others",
             "--exclude-standard", "--", *paths],
            cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, timeout=8, check=True,
        )
        return {path for name in listing.stdout.decode("utf-8").split("\0")
                if (path := _repository_path(name, root)) and _eligible_source_path(path)
                and (root / path).is_file() and (root / path).resolve() == root / path}
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


def _codegraph_freshness(
    context: dict[str, Any], paths: list[str],
) -> tuple[dict[str, Any], dict[str, str] | None]:
    """Check precisely the requested paths within one reported index generation."""
    operation = "cbm.check_index_coverage"

    def unavailable(code: str):
        return {"status": "unverified", "coverage": None}, {
            "purpose": "freshness", "operation": operation, "code": code,
        }

    if operation not in context["tools"]:
        return unavailable("codegraph_saved_tool_not_granted")
    if not paths:
        return unavailable("codegraph_freshness_unavailable")
    # Keep the path payload small, including on Windows. The authenticated
    # graph client sends these calls sequentially over one bounded session.
    batches = [paths[i:i + 48] for i in range(0, len(paths), 48)]
    try:
        results = call_graph_read_tools(
            project_id=context["projectId"], deck_id=context["deckId"], card_id=context["cardId"],
            calls=[(operation, {
                **_provider_scope(context), "paths": batch, "path_limit": len(batch),
                "path_offset": 0, "diagnostics": "none", "format": "json",
            }) for batch in batches],
            deadline_seconds=min(20, 3 + len(batches)),
        )
    except Exception:
        return unavailable("codegraph_freshness_unavailable")
    if len(results) != len(batches):
        return unavailable("codegraph_freshness_unavailable")
    generation = None
    recorded = None
    entries = []
    counts: dict[str, int] = {}
    for batch, result in zip(batches, results):
        if not isinstance(result, dict) or result.get("error"):
            return unavailable("codegraph_freshness_unavailable")
        if repository.scoped() and isinstance(result.get("project"), str) and result["project"]:
            context.setdefault("cbmProject", result["project"])
        if (not result.get("project") or result["project"] != _scope(context)["cbmProject"]
                or result.get("path_has_more") is not False or not isinstance(result.get("paths"), list)
                or len(result["paths"]) != len(batch) or result.get("path_total", len(batch)) != len(batch)):
            return unavailable("codegraph_freshness_unavailable")
        metadata = result.get("metadata")
        stamp = result.get("indexed_at")
        if (not isinstance(metadata, dict) or not isinstance(stamp, str) or not stamp
                or metadata.get("generation") != stamp or metadata.get("generation_matches") is not True
                or metadata.get("hash_records_complete", True) is not True
                or metadata.get("recording_status", "complete") not in ("complete", "truncated")
                or (generation is not None and (generation != stamp or recorded != metadata.get("recorded_at")))):
            return unavailable("codegraph_generation_unverified")
        generation = stamp
        recorded = metadata.get("recorded_at")
        remaining = set(batch)
        for row in result["paths"]:
            if not isinstance(row, dict):
                return unavailable("codegraph_freshness_unavailable")
            root = context.get("checkout")
            path = _repository_path(str(row.get("requested_path") or ""), root)
            if path not in remaining or _repository_path(str(row.get("path") or ""), root) != path:
                return unavailable("codegraph_freshness_unavailable")
            remaining.remove(path)
            signal = row.get("freshness")
            if signal not in ("current", "metadata_match", "content_match", "metadata_changed",
                              "content_changed", "missing", "not_tracked", "unavailable"):
                return unavailable("codegraph_freshness_unavailable")
            # CBM may truncate its ignored-file ledger and still prove exact
            # paths. Preserve both signals, including uncertain Windows metadata.
            status = row.get("status")
            if not isinstance(status, str) or not status:
                return unavailable("codegraph_freshness_unavailable")
            current = signal in ("current", "metadata_match", "content_match")
            state = "current" if current else signal
            if status != "no_recorded_issue" and state not in ("missing", "not_tracked", "content_changed"):
                state = "unverified" if status == "coverage_unavailable" else "coverage_issue"
            counts[state] = counts.get(state, 0) + 1
            entries.append({"path": path, "status": status, "freshness": signal, "state": state,
                            "recommendedAction": row.get("recommended_action")})
    coverage = {
        "signal": result.get("signal"), "indexedAt": generation, "generation": generation,
        "indexMode": metadata.get("index_mode"), "recordedAt": recorded,
        "generationMatches": True, "paths": entries, "pathCount": len(entries), "counts": counts,
        "recordingStatus": metadata.get("recording_status"),
        "caveat": result.get("caveat"),
    }
    if counts.get("current") == len(entries):
        state = "current"
    elif counts.get("metadata_changed", 0) + counts.get("content_changed", 0) == len(entries):
        state = "stale"
    elif counts.get("unverified", 0) + counts.get("unavailable", 0) == len(entries):
        state = "unverified"
    else:
        state = "partial"
    return {"status": state, "coverage": coverage}, None


def _indexed_paths(context: dict[str, Any], paths: list[str]) -> set[str]:
    """Check actual CBM File nodes. Coverage metadata alone cannot prove membership."""
    batches = [paths[i:i + 150] for i in range(0, len(paths), 150)]
    results = call_graph_read_tools(
        project_id=context["projectId"], deck_id=context["deckId"], card_id=context["cardId"],
        calls=[("cbm.query_graph", {
            **_provider_scope(context),
            "query": (f"MATCH (a:File) WHERE a.file_path IN {json.dumps(batch)} "
                      "RETURN DISTINCT a.file_path AS selected"),
            "format": "json", "max_rows": len(batch), "max_output_tokens": 24_000,
        }) for batch in batches], deadline_seconds=20,
    )
    if len(results) != len(batches):
        raise ValueError("codegraph_file_presence_incomplete")
    found = set()
    for batch, result in zip(batches, results):
        if result.get("error") or result.get("has_more") or result.get("truncated"):
            raise ValueError("codegraph_file_presence_incomplete")
        rows = result.get("rows")
        if result.get("columns") != ["selected"] or not isinstance(rows, list):
            raise ValueError("codegraph_file_presence_invalid")
        for row in rows:
            if not isinstance(row, list) or len(row) != 1 or not isinstance(row[0], str):
                raise ValueError("codegraph_file_presence_invalid")
            path = _repository_path(row[0], context.get("checkout"))
            if path not in batch or path in found:
                raise ValueError("codegraph_file_presence_invalid")
            found.add(path)
    return found


def _read_codegraph_projection(context: dict[str, Any]) -> dict[str, Any]:
    denied = _missing_grants(context, {"cbm.search_code"}, mode="projection")
    if denied:
        return denied
    root = context.get("checkout")
    checkout = _checkout_source_paths(root) if root else _checkout_source_paths()
    # Git provides tracked and uncommitted names. Never let yesterday's
    # structural inventory resurrect a deleted or renamed source.
    use_checkout = checkout is not None and "cbm.check_index_coverage" in context["tools"]
    additional = []
    if use_checkout:
        file_paths = sorted(checkout)
        matched = None
    else:
        try:
            file_paths = _category_source_paths(context)
        except GraphReadError as error:
            return _provider_failure(context, mode="projection", operation="cbm.search_code", code=str(error))
        except Exception:
            return _provider_failure(context, mode="projection", operation="cbm.search_code",
                                     code="codegraph_categories_unavailable")
        matched = len(file_paths)
        if checkout is not None:
            additional = sorted(checkout.difference(file_paths))
            file_paths = sorted(checkout)
    contributions, header_errors = _feature_contributions(file_paths, root)
    try:
        strategy_contributions = _strategy_contributions(context, file_paths)
    except Exception:
        strategy_contributions = []
        header_errors.append({"purpose": "categories", "operation": "cbm.query_graph",
                              "code": "codegraph_strategy_symbols_unavailable"})
    contributions.extend(strategy_contributions)
    category_by_feature = {item["feature"]: item["category"] for item in strategy_contributions}
    freshness, freshness_error = _codegraph_freshness(context, file_paths)
    coverage = freshness.get("coverage")
    if coverage and file_paths and "cbm.query_graph" in context["tools"]:
        try:
            present = _indexed_paths(context, file_paths)
        except Exception:
            freshness_error = {"purpose": "freshness", "operation": "cbm.query_graph",
                               "code": "codegraph_file_presence_unavailable"}
            freshness["status"] = "unverified"
        else:
            coverage["indexedFileCount"] = len(present)
            for row in coverage["paths"]:
                row["indexed"] = row["path"] in present
            if len(present) != len(file_paths):
                freshness["status"] = "partial"
    contributions_by_path: dict[str, list[dict[str, Any]]] = {}
    feature_members: dict[str, set[str]] = {}
    for contribution in contributions:
        path = contribution["filePath"]
        contributions_by_path.setdefault(path, []).append(contribution)
        feature_members.setdefault(contribution["feature"], set()).add(path)

    nodes: list[dict[str, Any]] = []
    for feature in sorted(feature_members):
        members = sorted(feature_members[feature])
        nodes.append({
            "id": _feature_id(feature),
            "label": feature,
            "type": "Feature",
            "etype": "Feature",
            "authority": "codegraph",
            "properties": {
                "recordKind": "feature",
                "featureName": feature,
                "memberFilePaths": members,
                "memberCount": len(members),
                **({"category": category_by_feature[feature], "sourceAuthority": "strategy-registry"}
                   if feature in category_by_feature else {"sourceAuthority": "inline-source-comments"}),
            },
        })
    edges: list[dict[str, Any]] = []

    code_sets = builder_code_sets(contributions)
    for name, members in code_sets.items():
        nodes.append({
            "id": "builder-set:" + quote(name, safe=""), "label": name, "type": "Feature",
            "etype": "Feature", "authority": "codegraph",
            "properties": {"recordKind": "feature", "featureName": name, "memberFilePaths": members,
                           "memberCount": len(members), "category": "Builder code sets",
                           "sourceAuthority": "builder-code-set"},
        })
    bots = []
    if "Trading bots" in code_sets and "cbm.query_graph" in context["tools"]:
        try:
            bots, more = _backtested_bots(context, set(contributions_by_path))
            nodes.extend(bots)
            if more:
                header_errors.append({"purpose":"backtests","operation":"subject_work","code":"codegraph_bot_links_partial"})
        except Exception:
            header_errors.append({"purpose":"backtests","operation":"subject_work","code":"codegraph_bot_links_unavailable"})
    revision_material = json.dumps([contributions, code_sets, bots], sort_keys=True)
    revision = hashlib.sha256(revision_material.encode("utf-8")).hexdigest()
    errors: list[dict[str, str]] = list(header_errors)
    if freshness_error and feature_members:
        errors.append(freshness_error)
    unclassified = sorted(set(file_paths).difference(contributions_by_path))
    projection = {
        "schemaVersion": "codegraph.projection.v1",
        "authority": "codegraph",
        "projectId": context["projectId"],
        "revision": revision,
        "counts": {"nodes": len(nodes), "edges": len(edges)},
        "nodes": nodes,
        "edges": edges,
        "metadata": {
            "discoveryAuthority": "git.ls-files" if use_checkout else "cbm.search_code",
            "featureAuthority": "inline-source-comments",
            "builderCodeSets": code_sets,
            "cbmHeaderFileCount": matched,
            "checkoutFileCount": len(checkout) if checkout is not None else None,
            "additionalSourceCount": None if use_checkout else len(additional),
            "unclassifiedFiles": unclassified,
            "eligibleFileCount": len(file_paths),
            "classifiedFileCount": len(contributions_by_path),
            "featureCount": len(nodes),
            "contributionCount": len(contributions),
            "revisionPurpose": "presentation-staleness-only",
        },
    }
    return {
        "schemaVersion": "codegraph.read.v1",
        "status": "unavailable" if errors and not feature_members else (
            "partial" if errors or unclassified or additional or freshness["status"] != "current" else "ready"
        ),
        "mode": "projection",
        "scope": _scope(context),
        "projection": projection,
        "fileSource": None,
        "freshness": freshness,
        "truncated": False,
        "errors": errors,
    }


def _repository_path(value: str, root: Path | None = None) -> str:
    path = value.replace("\\\\", "/").replace("\\", "/")
    prefix = (root or _REPO_ROOT).as_posix().rstrip("/") + "/"
    if path.startswith(prefix) or (not repository.scoped() and path.lower().startswith(prefix.lower())):
        path = path[len(prefix):]
    if not path or path.startswith("/") or ":" in path or ".." in path.split("/"):
        return ""
    return path


def _valid_selected_file(value: str) -> str:
    if repository.scoped() and (value.startswith(("/", "\\")) or value.endswith(("/", "\\"))):
        raise ValueError("codegraph_file_path_invalid")
    path = value.replace("\\", "/").strip("/")
    if not _eligible_source_path(path) or ".." in path.split("/") or "'" in path:
        raise ValueError("codegraph_file_path_invalid")
    return path


def _read_codegraph_files(context: dict[str, Any], requested_paths: list[str]) -> dict[str, Any]:
    """CBM traverses the selected set; Python projects its file-level rows only."""
    denied = _missing_grants(context, {"cbm.query_graph"}, mode="file")
    if denied:
        return denied
    file_paths = sorted({_valid_selected_file(path) for path in requested_paths})
    selected = set(file_paths)
    literals = json.dumps(file_paths)
    pending = []
    for direction, pattern in (
        ("outgoing", "(a)-[r:CALLS|IMPORTS]->(b)"),
        ("incoming", "(a)<-[r:CALLS|IMPORTS]-(b)"),
    ):
        pending.append((direction, {
            **_provider_scope(context),
            "query": (
                f"MATCH {pattern} WHERE a.file_path IN {literals} "
                "RETURN DISTINCT a.file_path AS selected, b.file_path AS neighbor, type(r) AS predicate"
            ),
            "format": "json", "max_rows": _CBM_PAGE_SIZE, "max_output_tokens": 24_000,
        }))
    pairs: set[tuple[str, str, str]] = set()
    observed_files: set[str] = set()
    errors: list[dict[str, str]] = []
    cursors: set[tuple[str, str]] = set()
    truncated = False
    # Only provider result-page transport repeats. CBM owns all graph traversal
    # and file aggregation, irrespective of how many selected files or symbols exist.
    while pending:
        try:
            results = call_graph_read_tools(
                project_id=context["projectId"], deck_id=context["deckId"], card_id=context["cardId"],
                calls=[("cbm.query_graph", arguments) for _, arguments in pending],
                concurrent=True, deadline_seconds=30,
            )
        except Exception:
            return _provider_failure(context, mode="file", operation="cbm.query_graph",
                                     code="codegraph_connections_unavailable")
        if len(results) != len(pending):
            errors.append({"purpose": "connections", "operation": "cbm.query_graph", "code": "codegraph_result_invalid"})
        following = []
        for (direction, arguments), result in zip(pending, results):
            if result.get("error"):
                errors.append({"purpose": "connections", "operation": "cbm.query_graph", "code": str(result["error"])})
                continue
            if result.get("columns") != ["selected", "neighbor", "predicate"] or not isinstance(result.get("rows"), list):
                errors.append({"purpose": "connections", "operation": "cbm.query_graph", "code": "codegraph_result_invalid"})
                continue
            for row in result["rows"]:
                if not isinstance(row, list) or len(row) != 3 or not isinstance(row[0], str):
                    errors.append({"purpose": "connections", "operation": "cbm.query_graph", "code": "codegraph_result_invalid"})
                    continue
                origin = _repository_path(row[0], context.get("checkout"))
                if origin not in selected:
                    errors.append({"purpose": "connections", "operation": "cbm.query_graph", "code": "codegraph_result_scope_invalid"})
                    continue
                observed_files.add(origin)
                if row[1] in (None, "") and row[2] in (None, ""):
                    continue  # CBM found this file but no matching edge for this symbol.
                if not isinstance(row[1], str) or row[2] not in {"CALLS", "IMPORTS"}:
                    errors.append({"purpose": "connections", "operation": "cbm.query_graph", "code": "codegraph_result_invalid"})
                    continue
                neighbor = _repository_path(row[1], context.get("checkout"))
                if not neighbor or neighbor.startswith("<") or neighbor == origin:
                    continue
                source, target = (origin, neighbor) if direction == "outgoing" else (neighbor, origin)
                pairs.add((source, target, row[2]))
            cursor = result.get("next_cursor") or result.get("next")
            if result.get("has_more") and isinstance(cursor, str) and cursor:
                if (direction, cursor) in cursors:
                    errors.append({"purpose": "connections", "operation": "cbm.query_graph", "code": "codegraph_cursor_not_advancing"})
                    truncated = True
                else:
                    cursors.add((direction, cursor))
                    following.append((direction, {**arguments, "cursor": cursor}))
            elif result.get("has_more") or result.get("truncated"):
                truncated = True
        pending = following
    # A directed match returns only relationships. Confirm file identity separately
    # for any selection with no matching edges before labelling it unindexed.
    edge_free = sorted(selected - observed_files)
    if edge_free and not errors and not truncated:
        try:
            observed_files.update(_indexed_paths(context, edge_free))
        except Exception:
            errors.append({"purpose": "connections", "operation": "cbm.query_graph",
                           "code": "codegraph_file_presence_unavailable"})
    traversal_complete = not errors and not truncated
    missing_code = "codegraph_file_not_indexed" if traversal_complete else "codegraph_file_lookup_unverified"
    for missing in sorted(selected - observed_files):
        errors.append({"purpose": "connections", "operation": "cbm.query_graph",
                       "code": missing_code, "filePath": missing})
    paths = selected | {endpoint for source, target, _ in pairs for endpoint in (source, target)}
    contributions, _ = _feature_contributions([path for path in sorted(paths) if _eligible_source_path(path)],
                                             context.get("checkout"))
    try:
        contributions.extend(_strategy_contributions(context, sorted(paths & observed_files)))
    except Exception:
        errors.append({"purpose": "categories", "operation": "cbm.query_graph",
                       "code": "codegraph_strategy_symbols_unavailable"})
    by_path: dict[str, list[dict[str, Any]]] = {}
    for contribution in contributions:
        by_path.setdefault(contribution["filePath"], []).append(contribution)
    freshness = {"status": "unverified", "coverage": None}
    if "cbm.check_index_coverage" in context["tools"]:
        freshness, issue = _codegraph_freshness(context, file_paths)
        if issue:
            errors.append(issue)
    coverage = {entry["path"]: entry for entry in (freshness.get("coverage") or {}).get("paths", [])}
    complete = not errors and not truncated and freshness["status"] not in {"stale", "partial"}
    nodes = [{"id": "source-file:" + path, "label": Path(path).name, "title": path,
              "type": "File", "etype": "File", "authority": "codegraph", "properties": {
                  "recordKind": "file", "filePath": path, "sourceReference": "source-file:" + path,
                  "sourceAuthority": "repository-file", "structuralAuthority": "cbm",
                  "features": sorted({item["feature"] for item in by_path.get(path, [])}),
                  "contributions": by_path.get(path, []),
                  **({"structuralLoaded": True, "structuralComplete": traversal_complete and path in observed_files,
                      "indexFreshness": coverage.get(path, {}).get("freshness", "unverified"),
                      "indexCoverage": coverage.get(path, {}).get("status"),
                      "indexState": coverage.get(path, {}).get("state", "unverified")} if path in selected else {}),
              }} for path in sorted(paths)]
    edges = [{
        "id": f"cbm:{predicate}:{source}:{target}",
        "source": "source-file:" + source, "target": "source-file:" + target,
        "predicate": predicate, "layer": "cbm-structure", "properties": {
            "recordKind": "structural-relationship", "structuralAuthority": "cbm",
            "evidence": f"cbm.query_graph:{predicate}:file-pairs",
        },
    } for source, target, predicate in sorted(pairs)]
    return {
        "schemaVersion": "codegraph.read.v1", "status": "ready" if complete else "partial", "mode": "file",
        "scope": _scope(context), "fileSource": None,
        "projection": {
            "schemaVersion": "codegraph.projection.v1", "authority": "codegraph", "projectId": context["projectId"],
            "revision": "connections:" + hashlib.sha256(json.dumps([file_paths, sorted(pairs)]).encode()).hexdigest(),
            "counts": {"nodes": len(nodes), "edges": len(edges)}, "nodes": nodes, "edges": edges,
            "metadata": {"structuralAuthority": "cbm", "selectedFilePaths": file_paths},
        },
        "freshness": freshness, "truncated": truncated, "errors": errors,
    }


def _read_codegraph_file_source(context: dict[str, Any], file_path: str) -> dict[str, Any]:
    try:
        file_path = _valid_selected_file(file_path)
        root = _source_root(context.get("checkout"))
        # Fingerprint the exact bytes shown, including any BOM and original line endings.
        # Large files keep their bounded preview without claiming a full revision.
        with _open_source(root, file_path) as source_file:
            raw = source_file.read(4 * _MAX_FILE_SOURCE_CHARS + 4)
        with TextIOWrapper(BytesIO(raw), encoding="utf-8-sig") as text:
            content = text.read(_MAX_FILE_SOURCE_CHARS + 1)
    except (OSError, ValueError, UnicodeError):
        return _provider_failure(context, mode="source", operation="source-file",
                                 code="codegraph_repository_source_unavailable")
    truncated = len(content) > _MAX_FILE_SOURCE_CHARS
    if truncated:
        content = content[:_MAX_FILE_SOURCE_CHARS]
    project = context["projectId"] if repository.scoped() else _CODEGRAPH_PROJECT
    selected = {
        "graphSystem": "repository",
        "sourceReference": "source-file:" + file_path,
        "recordKind": "file", "type": "File", "title": Path(file_path).name,
        "content": content,
        "properties": {"project": project, "file": file_path,
                       "startLine": 1, "endLine": len(content.splitlines())},
        "provenance": {"project": project, "filePath": file_path,
                       **({} if truncated else {"sha256": hashlib.sha256(raw).hexdigest()}),
                       "contentAuthority": "repository-file"},
        "asOf": utc_now_text(),
        "readOperation": "repository-file",
        "truncated": truncated,
    }
    return {
        "schemaVersion": "codegraph.read.v1", "status": "partial" if truncated else "ready",
        "mode": "source", "scope": _scope(context), "projection": None, "fileSource": selected,
        "freshness": {"status": "unverified", "coverage": None}, "truncated": truncated, "errors": [],
    }
