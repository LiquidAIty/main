# Entity: CodeGraph
# Relationship: Binds Project source reads to the installed Project's current owner and saved code folder before any developer binding and scopes native index storage in hosted deployments.
# Entity: Builder Card
# Relationship: Restricts hosted source files to the assigned checkout without granting write or execution access.
"""Resolve the existing Project code directory independently of the application checkout."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat

from app.python_models import saved_cards
from app.python_models.graph_read_contract import GraphReadError

_LOCAL_PROJECT_CODE_ROOT = Path(__file__).resolve().parents[4] / ".project-code"


def managed() -> bool:
    return "BUILDER_PROJECT_CODE_ROOT" in os.environ


def scoped() -> bool:
    return managed() or _LOCAL_PROJECT_CODE_ROOT.is_dir()


def developer_checkout_allowed(project_id: str, deck_id: str) -> bool:
    """A saved Project checkout always takes priority over platform development."""
    from app.team_operations import installed_project_scope

    scope = installed_project_scope()
    owner = scope.get("ownerUserId")
    if managed() or not scoped() or not saved_cards.runtime_matches_project(scope, project_id, deck_id, owner):
        return False
    with saved_cards.connect_postgres() as db, db.cursor() as cursor:
        cursor.execute("""
            SELECT 1 FROM ag_catalog.projects p
            JOIN public."User" u ON u.id::text = p.owner_user_id
            JOIN ag_catalog.agent_decks d ON d.project_id=p.id AND d.deck_id=%s
            WHERE p.id=%s AND p.owner_user_id=%s AND u.email='local-user@localhost'
              AND d.project_code_folder IS NULL
        """, (deck_id, project_id, owner))
        return cursor.fetchone() is not None


def developer_checkout(project_id: str | None, deck_id: str | None) -> Path | None:
    """Explicit local-owner binding to the actual repository working tree."""
    if not project_id or not deck_id:
        return None
    try:
        binding = json.loads((_LOCAL_PROJECT_CODE_ROOT / "development-binding.json").read_text(encoding="utf-8"))
        if binding.get("projectId") != project_id or binding.get("deckId") != deck_id:
            return None
        root = Path(str(binding.get("repository") or "")).resolve(strict=True)
        if root != _LOCAL_PROJECT_CODE_ROOT.parent.resolve(strict=True) or not root.is_dir():
            return None
        return root if developer_checkout_allowed(project_id, deck_id) else None
    except Exception:
        return None


def installed_checkout(project_id: str | None = None, deck_id: str | None = None) -> tuple[str, Path]:
    """Only the service's own watcher and provider startup may omit a request identity."""
    from app.team_operations import installed_project_scope

    try:
        scope = installed_project_scope()
        project, deck = scope["projectId"], scope["deckId"]
        if project_id and deck_id and project_id == project and deck_id == deck:
            developer = developer_checkout(project_id, deck_id)
            if developer is not None:
                return project, developer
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
        base = Path(os.environ.get("BUILDER_PROJECT_CODE_ROOT", str(_LOCAL_PROJECT_CODE_ROOT)))
        if not folder or not base.is_absolute() or base.resolve(strict=True) != base:
            raise ValueError
        path = base / project / folder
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
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError
        stream = path.open("rb")
        try:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not _matches_open_path(stream, path):
                raise ValueError
            return stream
        except BaseException:
            stream.close()
            raise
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


def _matches_open_path(stream, path: Path) -> bool:
    """On Windows, verify the opened handle before reading through a path an editor can replace."""
    if os.name != "nt":
        return False
    import ctypes
    import msvcrt
    from ctypes import wintypes

    final_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    final_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    final_path.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    length = final_path(msvcrt.get_osfhandle(stream.fileno()), buffer, len(buffer), 0)
    return 0 < length < len(buffer) and Path(buffer.value.removeprefix("\\\\?\\")).resolve() == path
