"""Focused proof for the wire-reduced Magnetic taskgraph."""

import json
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc


MAGNETIC = "card_magentic"
WORKERS = ["worker-a", "worker-b"]


def _profile(
    home: Path,
    name: str,
    *,
    mode: str = "",
    roster: list[str] | None = None,
) -> Path:
    path = home / "profiles" / name
    path.mkdir(parents=True, exist_ok=True)
    (path / "config.yaml").write_text(
        "model:\n"
        "  provider: openai-codex\n"
        "  default: gpt-5.6-sol\n"
        "kanban:\n"
        + (f"  task_mode: {mode}\n" if mode else "")
        + ("bot_mode:\n  roster:\n" + "".join(
            f"    - {worker}\n" for worker in roster
        ) if roster is not None else ""),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def magnetic_board(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    db_path = home / "kanban.db"
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_KANBAN_DB", str(db_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kbc._INITIALIZED_PATHS.clear()
    kbc.init_db(db_path)
    magnetic_home = _profile(home, MAGNETIC, mode="magnetic", roster=WORKERS)
    for worker in WORKERS:
        _profile(home, worker)
    return db_path, magnetic_home


def test_only_verified_main_receives_the_root_completion(magnetic_board, monkeypatch):
    from types import SimpleNamespace
    from agent.turn_author import parse_turn_author
    from bots import live_delivery
    from gateway import session_context
    from gateway.kanban_watchers_notifier import _origin_still_bound, _KanbanNotification
    from gateway.owner_identity import host_owner_subject
    from hermes_cli.kanban_db_notify import list_notify_subs
    from hermes_cli.kanban_magnetic import create_magnetic_root
    from tools.kanban_tools import _subscribe_magnetic_sender

    db_path, home = magnetic_board
    main = _profile(home.parent.parent, "main", roster=[MAGNETIC])
    for path in (main, home):
        with (path / "config.yaml").open("a", encoding="utf-8") as f:
            f.write("plugins:\n  entries:\n    liquidaity:\n      settings:\n        project_id: alpha\n")
    author = parse_turn_author({"id": "bot:main", "name": "Main", "is_bot": True,
                                "reply_session_id": "original"})
    assert author["reply_session_id"] == "original"
    assert "reply_session_id" not in parse_turn_author(dict(author, origin="peer"))
    key = "a" * 64
    event = SimpleNamespace(internal=True, message_id="bot:" + key, metadata={"turn_author": author})
    receipt = dict(author=author, admission_id="admission", delivery_id=key,
                   session_id="magnetic", profile_home=str(home.resolve()), principal_id=host_owner_subject(),
                   status="claimed")
    monkeypatch.setattr(live_delivery, "read_delivery_result", lambda path, identity: receipt)
    monkeypatch.setattr(live_delivery, "_bot_chat_tip", lambda path: "original" if path == main else "magnetic")
    token = session_context._SESSION_TURN_EVENT.set(event)
    try:
        with kbc.connect_closing(db_path) as conn:
            task = create_magnetic_root(conn, assignee=MAGNETIC, worker_profiles=WORKERS,
                                        profile_home=home, title="Mission", body="Evaluate",
                                        created_by="message_agent:main", session_id="magnetic")
            event.internal = False
            _subscribe_magnetic_sender(conn, task, home)
            assert not list_notify_subs(conn, task.id)
            event.internal = True
            receipt["session_id"] = "other"
            _subscribe_magnetic_sender(conn, task, home)
            assert not list_notify_subs(conn, task.id)
            receipt["session_id"] = "magnetic"
            _subscribe_magnetic_sender(conn, task, home)
            _subscribe_magnetic_sender(conn, task, home)
            sub, = list_notify_subs(conn, task.id)
            assert _origin_still_bound(sub, task)
            assert not _origin_still_bound(dict(sub, chat_id="other"), task)
            assert not _origin_still_bound(dict(sub, delivery_metadata={
                "origin_root": task.id, "origin_project": "beta"}), task)
            for kind in ("blocked", "completed"):
                ev = SimpleNamespace(kind=kind, payload={"summary": "Seven findings\nprivate long report",
                    "reason": "Evidence missing\nprivate long report", "kind": "capability"})
                notification = _KanbanNotification(None, {"task":task, "sub":dict(sub, report_comment=147),
                    "events":[ev]}, platform_cls=None, sub_fail_counts={})
                notification.build_wake_text()
                assert notification.session_key == "original"
                assert kind in notification.synth and task.id in notification.synth
                assert "147" in notification.synth and "private long report" not in notification.synth
                assert ("Evidence missing" if kind == "blocked" else "Seven findings") in notification.synth
                assert not notification.wake_diagnostic
            child = kb.create_task(conn, title="worker", assignee="worker-a", creator_task_id=task.id)
            assert not list_notify_subs(conn, child)
    finally:
        session_context._SESSION_TURN_EVENT.reset(token)


def test_blue_roster_is_the_complete_assignment_ceiling(magnetic_board):
    from hermes_cli.kanban_magnetic import (
        activate_staged_magnetic_root,
        create_magnetic_root,
    )

    db_path, magnetic_home = magnetic_board
    with kbc.connect_closing(db_path) as conn:
        root = create_magnetic_root(
            conn,
            assignee=MAGNETIC,
            worker_profiles=WORKERS,
            profile_home=magnetic_home,
            title="Approved mission",
            body="Run the exact bounded mission.",
            created_by="message_agent:main",
            session_id="main-session",
        )
        assert root.status == "blocked"
        assert root.allowed_assignees == [MAGNETIC, *WORKERS]
        assert activate_staged_magnetic_root(conn, root.id) is True
        assert kb.get_task(conn, root.id).status == "ready"

        child = kb.create_task(
            conn,
            title="Worker A",
            assignee="worker-a",
            creator_task_id=root.id,
        )
        assert kb.get_task(conn, child).allowed_assignees == ["worker-a"]
        with pytest.raises(ValueError, match="outside this execution's allowed assignees"):
            kb.create_task(
                conn,
                title="Unwired worker",
                assignee="worker-c",
                creator_task_id=root.id,
            )

        from hermes_cli.kanban_db_default_assignee import apply_default_assignee

        with kb.write_txn(conn):
            conn.execute("UPDATE tasks SET assignee = NULL WHERE id = ?", (child,))
        assert not apply_default_assignee(conn, child, "worker-c", dry_run=False)
        assert kb.get_task(conn, child).assignee is None
        assert apply_default_assignee(conn, child, "worker-a", dry_run=False)
        assert kb.get_task(conn, child).assignee == "worker-a"


def test_missing_or_duplicate_blue_workers_fail_before_root_creation(magnetic_board):
    from hermes_cli.kanban_magnetic import create_magnetic_root

    db_path, magnetic_home = magnetic_board
    base = dict(
        assignee=MAGNETIC,
        profile_home=magnetic_home,
        title="Approved mission",
        body="Run the exact bounded mission.",
        created_by="message_agent:main",
        session_id="main-session",
    )
    with kbc.connect_closing(db_path) as conn:
        with pytest.raises(ValueError, match="at least one blue-wire worker"):
            create_magnetic_root(conn, worker_profiles=[], **base)
        with pytest.raises(ValueError, match="duplicate"):
            create_magnetic_root(
                conn,
                worker_profiles=["worker-a", "worker-a"],
                **base,
            )
        with pytest.raises(ValueError, match="not live"):
            create_magnetic_root(conn, worker_profiles=["worker-c"], **base)
        assert conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE title = 'Approved mission'"
        ).fetchone()[0] == 0


def test_ordinary_hermes_tasks_remain_unrestricted(magnetic_board):
    db_path, _magnetic_home = magnetic_board
    with kbc.connect_closing(db_path) as conn:
        ordinary = kb.create_task(conn, title="Ordinary", assignee="worker-a")
        assert kb.get_task(conn, ordinary).allowed_assignees is None


def test_public_kanban_create_admits_magnetic_from_the_saved_bot_roster(
    magnetic_board, monkeypatch,
):
    from hermes_cli.kanban_magnetic import MAGNETIC_WORKFLOW_ID
    from tools import kanban_tools

    db_path, magnetic_home = magnetic_board
    monkeypatch.setenv("HERMES_HOME", str(magnetic_home))
    monkeypatch.setattr(kanban_tools, "_persisted_session_id", lambda value: value)
    monkeypatch.setattr(kanban_tools, "_persisted_identity", lambda: "liquidaity-plugin")
    monkeypatch.setattr(kanban_tools, "_maybe_auto_subscribe", lambda _conn, _task: True)

    result = json.loads(kanban_tools._handle_create({
        "title": "Magnetic mission",
        "body": "Run one bounded mission.",
        "assignee": MAGNETIC,
        "workspace_kind": "scratch",
        "project": "",
        "session_id": "main-session",
        "idempotency_key": "tool-call-one",
    }))

    assert result["ok"] is True
    assert result["subscribed"] is True
    with kbc.connect_closing(db_path) as conn:
        root = kb.get_task(conn, result["task_id"])
    assert root is not None
    assert root.status == "ready"
    assert root.workflow_template_id == MAGNETIC_WORKFLOW_ID
    assert root.allowed_assignees == [MAGNETIC, *WORKERS]
    assert root.session_id == "main-session"


def test_frozen_magnetic_worker_uses_selected_assignee_task_mode(magnetic_board, monkeypatch):
    from hermes_cli import config
    from hermes_cli.kanban_magnetic import create_magnetic_root
    from hermes_cli.kanban_team import profile_task_mode
    from tools import kanban_tools

    db_path, magnetic_home = magnetic_board
    _profile(db_path.parent, "worker-b", mode="team")
    with kbc.connect_closing(db_path) as conn:
        root = create_magnetic_root(
            conn, assignee=MAGNETIC, worker_profiles=WORKERS, profile_home=magnetic_home,
            title="One mission", body="Check one claim.", created_by="test", session_id="bot-chat",
        )

    monkeypatch.setenv("HERMES_HOME", str(magnetic_home))
    monkeypatch.setenv("HERMES_KANBAN_TASK", root.id)
    monkeypatch.setattr(config, "_worker_config_snapshot", lambda: {
        "kanban": {"task_mode": "magnetic"}, "agent": {"max_turns": 7},
    })
    monkeypatch.setattr(kanban_tools, "_is_dispatcher_owned_worker", lambda: True)
    monkeypatch.setattr(kanban_tools, "_persisted_identity", lambda: MAGNETIC)
    monkeypatch.setattr(kanban_tools, "_maybe_auto_subscribe", lambda *_: False)

    assert profile_task_mode(MAGNETIC) == "magnetic"
    assert profile_task_mode("worker-a") is None
    assert profile_task_mode("worker-b") == "team"
    assert config.load_config_readonly()["agent"]["max_turns"] == 7
    child = json.loads(kanban_tools._handle_create({"title": "Check the claim", "assignee": "worker-a"}))
    assert child["ok"] is True
    with kbc.connect_closing(db_path) as conn:
        task = kb.get_task(conn, child["task_id"])
        assert task.assignee == "worker-a"
        assert task.workflow_template_id is None
        assert task.allowed_assignees == ["worker-a"]


def test_magnetic_root_is_idempotent_and_cannot_assign_itself_as_a_child(
    magnetic_board,
):
    from hermes_cli.kanban_db_graph import decompose_triage_task
    from hermes_cli.kanban_magnetic import (
        activate_staged_magnetic_root,
        create_magnetic_root,
    )

    db_path, magnetic_home = magnetic_board
    kwargs = {
        "assignee": MAGNETIC,
        "worker_profiles": WORKERS,
        "profile_home": magnetic_home,
        "title": "Approved mission",
        "body": "Run the exact bounded mission.",
        "created_by": "liquidaity-plugin",
        "session_id": "main-session",
        "idempotency_key": "same-bot-tool-call",
    }
    with kbc.connect_closing(db_path) as conn:
        root = create_magnetic_root(conn, **kwargs)
        assert activate_staged_magnetic_root(conn, root.id) is True
        repeated = create_magnetic_root(conn, **kwargs)
        assert repeated.id == root.id
        assert repeated.status == "ready"
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 1

        with pytest.raises(ValueError, match="assignment is immutable"):
            kb.assign_task(conn, root.id, "worker-a")
        with pytest.raises(ValueError, match="self-assigned child"):
            kb.create_task(
                conn,
                title="Invalid nested orchestrator",
                assignee=MAGNETIC,
                creator_task_id=root.id,
            )

        conn.execute("UPDATE tasks SET status = 'triage' WHERE id = ?", (root.id,))
        conn.commit()
        with pytest.raises(ValueError, match="self-assigned child"):
            decompose_triage_task(
                conn,
                root.id,
                root_assignee=MAGNETIC,
                children=[{"title": "Invalid", "assignee": MAGNETIC}],
            )
