# Entity: CodeGraph
# Relationship: Binds hosted source reads and native index storage to the installed Project's current owner and saved code folder.
# Entity: Builder Card
# Relationship: Restricts hosted source files to the assigned checkout without granting write or execution access.
"""Resolve the existing Project code directory independently of the application checkout."""

from __future__ import annotations

import os
from pathlib import Path
import stat

from app.python_models import saved_cards
from app.python_models.graph_read_contract import GraphReadError


def managed() -> bool:
    return "BUILDER_PROJECT_CODE_ROOT" in os.environ


def installed_checkout(project_id: str | None = None, deck_id: str | None = None) -> tuple[str, Path]:
    """Only the service's own watcher and provider startup may omit a request identity."""
    from app.team_operations import installed_project_scope

    try:
        scope = installed_project_scope()
        project, deck = scope["projectId"], scope["deckId"]
        if (project_id, deck_id) not in ((None, None), (project, deck)):
            raise ValueError
        if not project or saved_cards._validated_project_code_folder(project) != project:
            raise ValueError
        # Avoid hydrating all Cards, prompts and wires for every provider page.
        with saved_cards.connect_postgres() as db, db.cursor() as cursor:
            cursor.execute("""
                SELECT p.owner_user_id, d.project_code_folder
                FROM ag_catalog.projects p JOIN ag_catalog.agent_decks d ON d.project_id=p.id
                WHERE p.id=%s AND d.deck_id=%s
            """, (project, deck))
            owner, folder = cursor.fetchone()
        if not saved_cards.runtime_matches_project(scope, project, deck, owner):
            raise ValueError
        folder = saved_cards._validated_project_code_folder(folder)
        base = Path(os.environ["BUILDER_PROJECT_CODE_ROOT"])
        if not folder or not base.is_absolute():
            raise ValueError
        path = base.resolve(strict=True) / project / folder
        if path.resolve(strict=True) != path or not path.is_dir():
            raise ValueError
        return project, path
    except Exception as error:
        raise GraphReadError("codegraph_checkout_unavailable") from error


def provider_environment(root: Path) -> dict[str, str]:
    """Use the existing state volume, outside the checkout, for this provider's native storage."""
    base = Path(os.environ["BUILDER_PROJECT_CODE_ROOT"])
    if not base.is_absolute() or root.parent.parent != base.resolve(strict=True):
        raise GraphReadError("codegraph_checkout_unavailable")
    cache = root.parents[2] / ".cache" / "codebase-memory-mcp" / root.parent.name / root.name
    if cache.resolve() != cache:
        raise GraphReadError("codegraph_checkout_unavailable")
    return {"CBM_ALLOWED_ROOT": str(root), "CBM_CACHE_DIR": str(cache),
            "CBM_WORKERS": "2", "CBM_MEM_BUDGET_MB": "384"}


def open_source(root: Path, relative: str):
    """Read regular checkout files only. Pin each directory during Linux traversal."""
    path = root / relative
    if not relative or Path(relative).anchor or ".." in Path(relative).parts:
        raise ValueError
    if os.open not in os.supports_dir_fd:
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError
        return path.open("rb")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root.anchor, flags)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise
