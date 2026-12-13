# Entity: CodeGraph
# Relationship: Coalesces checkout edits into Project-scoped refresh notices while the existing CBM provider owns structural updates.
"""Invalidate open source views, without indexing files or storing graph content."""

import asyncio
import logging
from pathlib import Path

from watchfiles import awatch

from app.backend_operation_transport import notify_graph_changed
from app.python_models import codegraph_reference_reads as reader, codegraph_repository as repository
from app.python_models.graph_read_contract import GraphReadError
from app.python_models.engraphis import project_principal
from app.python_models.project_entity_map import code_view_projects


_LOG = logging.getLogger(__name__)


def _source_snapshot(root):
    files = reader._checkout_source_paths(root)
    if files is None:
        raise OSError("checkout inventory unavailable")
    # Watch specific directories, never a recursive walk of virtual environments,
    # model outputs, the Git database or a symlinked tree.
    directories = {root}
    stamps = {}
    for name in files:
        path = root / name
        try:
            if path.resolve(strict=True) != path:
                continue
            stat = path.stat()
        except FileNotFoundError:
            continue
        stamps[name] = (stat.st_size, stat.st_mtime_ns)
        for directory in path.parents:
            if directory == root:
                break
            directories.add(directory)
    return directories, stamps


def _notify_views(assigned):
    for project in code_view_projects():
        if assigned is not None and project != assigned:
            continue
        try:
            notify_graph_changed(project, project_principal(project)["id"], "codegraph")
        except Exception as error:
            _LOG.warning("CodeGraph change notification failed: %s", type(error).__name__)


async def watch_code_sources():
    """Use the rails lifespan and existing graph stream for all local editors."""
    managed = repository.managed()
    if not managed and not (reader._REPO_ROOT / ".git").exists():
        return
    previous = None
    while True:
        try:
            if managed:
                assigned, root = await asyncio.to_thread(repository.installed_checkout)
                if not (root / ".git").is_dir():
                    await asyncio.sleep(30)
                    continue
            else:
                assigned, root = None, reader._REPO_ROOT.resolve()
            directories, stamps = await asyncio.to_thread(_source_snapshot, root)
            if previous is not None and stamps != previous:
                await asyncio.to_thread(_notify_views, assigned)
            previous = stamps
            heartbeat = {"yield_on_timeout": True, "rust_timeout": 30_000} if managed else {}
            async for changes in awatch(*directories, recursive=False, debounce=800, step=180,
                                        watch_filter=None, force_polling=False, **heartbeat):
                if managed and await asyncio.to_thread(repository.installed_checkout) != (assigned, root):
                    previous = None
                    break
                # Directory moves may carry whole subtrees. Reconcile the actual
                # checkout after the burst, including uncommitted adds and deletes.
                if not any(reader._eligible_source_path(reader._repository_path(path, root))
                           or Path(path) in directories or Path(path).is_dir()
                           or Path(path).name in (".gitignore", ".cbmignore") for _, path in changes):
                    continue
                current, stamps = await asyncio.to_thread(_source_snapshot, root)
                if stamps != previous:
                    previous = stamps
                    await asyncio.to_thread(_notify_views, assigned)
                if current != directories:
                    break
        except GraphReadError:
            # An installation can start before the operator assigns its checkout.
            previous = None
            await asyncio.sleep(30)
        except Exception as error:
            _LOG.warning("CodeGraph checkout notifications unavailable: %s", type(error).__name__)
            await asyncio.sleep(30)
