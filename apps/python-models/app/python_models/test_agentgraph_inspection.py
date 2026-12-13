"""Bounded read-only AgentGraph inspection contracts."""

# Entity: AgentGraph
# Relationship: This file verifies Project-scoped AgentGraph inspection is read-only, bounded, and sourced from exact saved Card and AGE records.
# Entity: Card Topology
# Relationship: This file verifies the inspection response preserves the current saved Card and relationship identity for the requested Project deck.
# Entity: Run Ledger
# Relationship: This file verifies retained Run, assignment, lineage, and artifact observations remain exact and omit synthetic telemetry and raw model input.

from __future__ import annotations

import pytest

from app.python_models import (
    agentgraph_query,
    agentgraph_inspection,
    saved_cards,
)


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
