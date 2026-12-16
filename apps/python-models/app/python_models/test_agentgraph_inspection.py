"""Bounded read-only AgentGraph inspection contracts."""

# Entity: AgentGraph
# Relationship: Verifies scoped AGE session setup and bounded read-only inspection of saved Card and AgentGraph records.
# Entity: Card Topology
# Relationship: This file verifies the inspection response preserves the current saved Card and relationship identity for the requested Project deck.
# Entity: Run Ledger
# Relationship: This file verifies retained Run, assignment, lineage, and artifact observations remain exact and omit synthetic telemetry and raw model input.
# Entity: TaskGraphs
# Relationship: Checks Project-bound native status and handoff reads against exact attempts, dependency links and current claim state.

from __future__ import annotations

import pytest

from app.python_models import (
    agentgraph_query,
    agentgraph_inspection,
    saved_cards,
)


@pytest.mark.parametrize("privilege", ["on", "off", None])
def test_graph_session_respects_the_server_reported_login_privilege(privilege):
    from unittest.mock import MagicMock

    cursor = MagicMock()
    cursor.connection.info.parameter_status.return_value = privilege
    agentgraph_query.prepare_agentgraph(cursor)
    cursor.connection.info.parameter_status.assert_called_once_with("is_superuser")
    commands = [call.args[0] for call in cursor.execute.call_args_list]
    expected = ["LOAD 'age'"] if privilege == "on" else []
    assert commands == [*expected, "SET LOCAL search_path=ag_catalog,public"]


def test_age_sql_null_stays_unknown_not_a_literal_timestamp():
    class Cursor:
        def execute(self, *_args):
            pass

        def fetchall(self):
            return [{"event": None, "literal": '"None"', "number": '3'}]

    assert agentgraph_query.execute_fixed_agentgraph_query(Cursor(), 'RETURN null', {}, 'event agtype') == [
        {"event": None, "literal": 'None', "number": 3}]

def test_agentgraph_inspection_is_bounded_read_only_and_project_scoped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sql: list[str] = []
    age_calls: list[tuple[str, dict]] = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, statement, *_args):
            sql.append(statement)

        def fetchone(self):
            return {"available": True}

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self, **_kwargs):
            return Cursor()

    deck = {
        "projectId": "project-one",
        "deck": {
            "nodes": [{
                "id": "card-one",
                "title": "Main",
                "runtime": {"kind": "hermes", "mode": "main", "profile": "main"},
                "runtimeOptions": {"enabled": True},
            }],
            "edges": [{
                "id": "flow-one",
                "source": "card-one",
                "target": "card-two",
                "edgeType": "flow",
            }],
        },
    }

    def age_rows(_cursor, query, params, _columns):
        age_calls.append((query, params))
        if "EXECUTED_BY" in query:
            return [{
                "run": {
                    "runId": "run-one",
                    "correlationId": "correlation-one",
                    "state": "completed",
                },
                "card_id": "card-one",
            }]
        if "ASSIGNED_TO" in query:
            return [{
                "run_id": "run-one",
                "sender_card_id": "card-main",
                "target_card_id": "card-one",
            }]
        if "PRODUCED_ARTIFACT" in query:
            return [{
                "run_id": "run-one",
                "artifact": {
                    "artifactId": "artifact-one",
                    "artifactKind": "report",
                    "locator": "artifact://one",
                    "contentSha256": "a" * 64,
                    "sizeBytes": 321,
                },
            }]
        return []

    monkeypatch.setattr(agentgraph_inspection, "connect_postgres", lambda **_kwargs: Connection())
    monkeypatch.setattr(saved_cards, "load_saved_deck_with_cursor", lambda *_args, **_kwargs: deck)
    monkeypatch.setattr(agentgraph_query, "execute_fixed_agentgraph_query", age_rows)

    result = agentgraph_inspection.inspect_agentgraph({
        "projectId": "project-one",
        "deckId": "deck-one",
        "conversationId": "conversation-one",
        "limit": 5,
    })

    assert sql[0] == "SET TRANSACTION READ ONLY"
    assert sql == ["SET TRANSACTION READ ONLY"]
    assert result["telemetry"] == {
        "runIdentity": True,
        "artifacts": True,
        "rawIdfStored": False,
    }
    assert result["authority"] == "postgresql-age-agentgraph"
    assert result["projectId"] == "project-one"
    assert result["scope"] == {
        "readScope": "project-deck",
        "projectWideRequested": False,
        "conversationId": "conversation-one",
        "cardId": None,
        "runId": None,
        "conversationFilterAvailable": True,
    }
    assert result["cards"][0]["cardId"] == "card-one"
    assert result["relationships"][0]["edgeType"] == "flow"
    assert result["runs"] == [{
        "runId": "run-one",
        "correlationId": "correlation-one",
        "state": "completed",
        "projectId": "project-one",
        "deckId": "deck-one",
        "conversationId": None,
        "rootRunId": None,
        "startedAt": None,
        "acceptedAt": None,
        "finishedAt": None,
        "preparationStartedAt": None,
        "preparationEndedAt": None,
        "preparationElapsedMs": None,
        "preparationState": None,
        "preparationError": None,
        "hermesRootId": None,
        "hermesRunId": None,
        "cardId": "card-one",
        "assignedFromCardIds": ["card-main"],
        "parentRunIds": [],
        "childRunIds": [],
        "artifacts": [{
            "artifactId": "artifact-one",
            "artifactKind": "report",
            "locator": "artifact://one",
            "contentSha256": "a" * 64,
            "sizeBytes": 321,
        }],
    }]
    assert all(params["projectId"] == "project-one" for _query, params in age_calls)
    assert all(params["deckId"] == "deck-one" for _query, params in age_calls)
    assert all(
        keyword not in query.upper()
        for query, _params in age_calls
        for keyword in ("MERGE ", "CREATE ", "DELETE ", " SET ")
    )
    assert any(
        "ORDER BY coalesce(" in query and "run.acceptedAt" in query
        for query, _params in age_calls
    )


def test_completed_team_attempt_requires_one_matching_project_session(monkeypatch):
    import sqlite3
    from contextlib import closing
    from unittest.mock import MagicMock
    from app.python_models import postgres, native_task_result

    refs = [{"project": "project", "deck": "deck", "card": "card_team"}]
    monkeypatch.setattr(postgres, "connect_postgres", MagicMock())
    def observed(_cursor, query, params, _columns):
        assert params == {"session": "native-synthesis-session"}
        assert "outcome='completed'" in query
        return refs
    monkeypatch.setattr(agentgraph_query, "execute_fixed_agentgraph_query", observed)
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE tasks(id, assignee, status, current_step_key, workflow_template_id);
            CREATE TABLE task_runs(id, task_id, profile, ended_at, outcome);
            CREATE TABLE task_events(task_id, run_id, kind, payload);
            INSERT INTO tasks VALUES('t_10000000','team','done','synthesis','auto-team-v1');
            INSERT INTO task_runs VALUES(6,'t_10000000','team',120,'completed');
            INSERT INTO task_events VALUES('t_10000000',NULL,'created','{}');
        """)
        def resolve(project="project", deck="deck"):
            return native_task_result._team_completion(db, project, deck, "t_10000000")
        assert resolve() is None
        import json
        receipt = {"request_id": 'kanban:["default","t_10000000",6]', "session_id": "native-synthesis-session"}
        db.execute("INSERT INTO task_events VALUES('t_10000000',6,'owner_admitted',?)", (json.dumps(receipt),))
        assert resolve()["hermesRunId"] == "6"
        assert resolve("other") is None and resolve(deck="other") is None
        refs.append({"project":"other", "deck":"deck", "card":"card_team"})
        assert resolve() is None
        refs.pop()
        db.execute("INSERT INTO task_runs VALUES(7,'t_10000000','team',NULL,'running')")
        assert resolve() is None


def test_partial_magnetic_report_requires_exact_project_author_and_attempt(monkeypatch, tmp_path):
    import sqlite3
    from contextlib import closing
    from app.application_tool_error import ApplicationToolError
    from app.python_models import native_task_result as reader
    path = tmp_path / "board.db"
    monkeypatch.setattr(reader, "_DB", path)
    root = "t_10000000"
    monkeypatch.setattr(agentgraph_inspection, "read_card_mission_roots",
        lambda project, deck, card, root_id: [root] if (project, deck, card, root_id) ==
        ("project", "deck", "card_magentic", root) else [])
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE tasks(id PRIMARY KEY, assignee, status, current_run_id, title, body, result,
                               session_id, tenant, project_id, workflow_template_id);
            CREATE TABLE task_runs(id INTEGER PRIMARY KEY, task_id, profile, outcome, summary, started_at, ended_at);
            CREATE TABLE task_events(task_id, kind, payload, run_id);
            CREATE TABLE task_comments(id INTEGER PRIMARY KEY,task_id,author,created_at,body);
            INSERT INTO tasks VALUES('t_10000000','card_magentic','blocked',NULL,'Title','Original assignment',
                                     NULL,'bot',NULL,NULL,'liquidaity-magnetic-v1');
            INSERT INTO task_runs VALUES(9,'t_10000000','card_magentic','blocked','Partial',100,120);
            INSERT INTO task_events VALUES('t_10000000','created','{}',NULL),
              ('t_10000000','owner_admitted','{"request_id":"kanban:[\\"default\\",\\"t_10000000\\",9]","session_id":"worker"}',9);
            INSERT INTO task_comments VALUES(1,'t_10000000','card_magentic',99,'earlier'),
                (3,'t_10000000','another',114,'other');
        """)
        db.execute("INSERT INTO task_comments VALUES(2,?,'card_magentic',113,?)", (root, "x"*4100))
        db.commit()
    def read(project="project", **kwargs):
        return reader.read_inspector_task(project, "deck", task_id=root, **kwargs)
    first = read()
    assert first["status"] == "blocked" and first["commentId"] == 2
    assert first["assignment"] == "Original assignment" and first["nextOffset"] == 3500
    assert first["result"] + read(comment_id=2, offset=3500)["result"] == "x"*4100
    for bad in ({"project":"outside"}, {"comment_id":1}, {"comment_id":3}, {"comment_id":True}):
        with pytest.raises(ApplicationToolError):
            read(**bad)


def test_status_read_uses_exact_mission_and_current_attempt(monkeypatch, tmp_path):
    import asyncio
    import json
    import sqlite3
    from contextlib import closing
    from app.application_tool_error import ApplicationToolError
    from app.python_models import native_task_result
    from app.saved_canvas_tools import canvas_inspect, saved_canvas_operation_schema

    schema = saved_canvas_operation_schema("canvas.inspect")["properties"]["taskResult"]
    assert schema["properties"]["statusOnly"] == {"type": "boolean"}
    assert schema["required"] == ["taskId"] and schema["additionalProperties"] is False
    root, worker, outside = "t_10000000", "t_20000000", "t_30000000"
    path = tmp_path / "board.db"
    monkeypatch.setattr(native_task_result, "_DB", path)
    def admitted(project, deck, card, *, root_id=""):
        return [root] if (project, deck, card, root_id) == ("project", "deck", "card_magentic", root) else []
    monkeypatch.setattr(agentgraph_inspection, "read_card_mission_roots", admitted)
    def read(task=root, project="project", deck="deck", **extra):
        return asyncio.run(canvas_inspect({"projectId": project, "deckId": deck,
            "taskResult": {"taskId": task, "statusOnly": True, **extra}}))

    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE tasks(id PRIMARY KEY, assignee, status, current_run_id, claim_expires,
                               session_id, tenant, project_id, workflow_template_id, body, result);
            CREATE TABLE task_runs(id INTEGER PRIMARY KEY, task_id, profile, status, outcome, ended_at);
            CREATE TABLE task_events(task_id, kind, payload);
            CREATE TABLE task_links(parent_id, child_id);
            INSERT INTO tasks VALUES('t_10000000','card_magentic','todo',NULL,NULL,'one',NULL,NULL,
                'liquidaity-magnetic-v1','PRIVATE','PRIVATE');
            INSERT INTO tasks VALUES('t_20000000','analyst','blocked',NULL,NULL,'one',NULL,NULL,NULL,'PRIVATE','PRIVATE');
            INSERT INTO tasks VALUES('t_30000000','foreign','blocked',NULL,NULL,'two',NULL,NULL,NULL,'PRIVATE','PRIVATE');
            INSERT INTO task_runs VALUES(1,'t_10000000','card_magentic','blocked','blocked',120);
            INSERT INTO task_runs VALUES(2,'t_20000000','analyst','blocked','blocked',123);
            INSERT INTO task_links VALUES('t_20000000','t_10000000'),('t_30000000','t_10000000');
            INSERT INTO task_events VALUES('t_10000000','created','{}'),
                ('t_20000000','created','{"creator_task_id":"t_10000000"}'),
                ('t_30000000','created','{"creator_task_id":"t_10000000"}');
        """)
        snapshot = read()
        assert (snapshot["status"],snapshot["nativeStatus"],snapshot["attemptId"],snapshot["attemptOutcome"]) == (
            "waiting","todo","1","blocked")
        assert snapshot["waitingOn"] == [{"taskId":worker,"assignee":"analyst","nativeStatus":"blocked"}]
        assert "PRIVATE" not in json.dumps(snapshot) and "foreign" not in json.dumps(snapshot)
        assert read(worker)["rootTaskId"] == root and read(worker)["status"] == "blocked"
        for args in ({"task":outside}, {"task":"t_99999999"}, {"project":"other"}, {"deck":"other"}):
            with pytest.raises(ApplicationToolError, match="Task not found in this Project"):
                read(**args)
        for args in ({"task":"arbitrary"}, {"commentId":2}, {"offset":1}):
            with pytest.raises(ApplicationToolError):
                read(**args)
        db.execute("UPDATE tasks SET status='archived' WHERE id IN (?,?)",(worker, outside))
        db.execute("UPDATE tasks SET status='running', current_run_id=3, claim_expires=4102444800 WHERE id=?",(root,))
        db.commit()
        assert read()["status"] == "unverified"
        db.execute("INSERT INTO task_runs VALUES(3,?,'card_magentic','running',NULL,NULL)",(root,))
        db.commit()
        assert read()["status"] == "running" and read()["attemptId"] == "3" and read()["waitingOn"] == []
        db.execute("UPDATE tasks SET claim_expires=10 WHERE id=?", (root,))
        db.commit()
        assert read()["status"] == "unverified"
        db.execute("UPDATE tasks SET status='done',current_run_id=NULL WHERE id=?", (root,))
        db.commit()
        assert read()["status"] == "unverified"
        db.execute("UPDATE task_runs SET status='done',outcome='completed',ended_at=130 WHERE id=3")
        db.commit()
        assert read()["status"] == "completed" and "result" not in read()
        db.execute("UPDATE task_events SET payload=? WHERE task_id=?", (json.dumps({"creator_task_id":worker}),worker))
        db.commit()
        with pytest.raises(ApplicationToolError):
            read(worker)
