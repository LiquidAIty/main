"""Original-version, subject and access checks against an isolated PostgreSQL/AGE database."""
# Entity: Worker Records
# Relationship: Exercises storage creation on registration, same-roster discovery and pinned input versions alongside the AGE metadata index.
# Entity: AgentGraph
# Relationship: Proves retried tool receipts stay distinct from authorship and are visible only during the exact active turn.
# Entity: Authentication
# Relationship: Verifies that worker observations cannot write through an obsolete Project owner.

import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pytest

from app.application_tool_error import ApplicationToolError
from app.python_models import worker_artifacts as index, worker_records as records
from app.python_models.agentgraph_query import execute_fixed_agentgraph_query
from app.python_models.test_trading_postgres import database


@pytest.fixture
def directory(monkeypatch):
    def identities(project):
        entries = [{"canonicalName": "Shelf life", "engraphisEntityId": "think", "graphitiEntityId": "know"}]
        return {"entities": entries}
    monkeypatch.setattr(index, "build_canonical_entity_directory", identities)


def test_exact_subject_resolves_both_existing_authorities(directory):
    expected = [{"authority": "thinkgraph", "id": "think"}, {"authority": "knowgraph", "id": "know"}]
    assert index.subject_members("project", expected[0]) == index.subject_members("project", expected[1]) == expected
    for invalid in ({"authority": ["thinkgraph"], "id": "think"}, {"authority": "knowgraph", "id": "think"}):
        with pytest.raises(ApplicationToolError):
            index.subject_members("project", invalid)


@pytest.mark.skipif(os.getenv("TRADING_POSTGRES_TESTS") != "1", reason="explicit disposable database required")
def test_author_subject_and_consumer_reopen_same_original(database, directory, monkeypatch):
    params, _role = database
    project, deck, workflow = str(uuid4()), "deck", str(uuid4())
    connect = lambda **kwargs: psycopg.connect(**params, **kwargs)
    monkeypatch.setattr(records, "connect_postgres", connect)
    with connect(autocommit=True) as conn, conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute("LOAD 'age'")
        cursor.execute("SET search_path=ag_catalog,public")
        cursor.execute("SELECT create_graph('agentgraph')")
        cursor.execute("INSERT INTO projects (id, owner_user_id) VALUES (%s,'owner')", (project,))
        migrations = Path(__file__).resolve().parents[3] / "backend" / "migrations"
        cursor.execute((migrations / "071_worker_work_ownership.sql").read_text())
        cursor.execute((migrations / "074_worker_artifact_relationships.sql").read_text())
        cursor.execute((migrations / "079_worker_storage.sql").read_text())
        for card in ("producer", "reviewer", "outsider"):
            revision = str(uuid4())
            cursor.execute("INSERT INTO agent_cards VALUES (%s,%s,%s,%s)", (project, deck, card, revision))
            cursor.execute("INSERT INTO agent_card_revisions VALUES (%s,'hermes','delegate',%s,'{}',true)", (revision, card))
            cursor.execute("INSERT INTO deck_card_memberships VALUES (%s,%s,%s)", (project, deck, card))
            for grant in ("worker.read", "worker.write"):
                cursor.execute("INSERT INTO card_capability_grants VALUES (%s,'tool',%s)", (revision, grant))
            table = records._physical_name(project, deck, card)
            cursor.execute("""INSERT INTO worker_work_ownership(project_id,deck_id,card_id,magnetic_card_id,table_name,storage_kind,schema_version)
                VALUES (%s,%s,%s,%s,%s,'worker',1)""", (project, deck, card, "other" if card == "outsider" else "team", table))
            cursor.execute("SELECT to_regclass(%s) IS NOT NULL AS installed", ("ag_catalog." + table,))
            assert cursor.fetchone()["installed"]
            execute_fixed_agentgraph_query(cursor, "CREATE (c:Card {projectId:$p,deckId:$d,cardId:$c}) RETURN c.cardId",
                                          {"p": project, "d": deck, "c": card}, "id agtype")
    think, know = ({"authority":"thinkgraph","id":"think"}, {"authority":"knowgraph","id":"know"})
    def save(card, call, title, **changes):
        execution = dict(runtime="hermes", profile=card, sessionId="session", turnId=call, toolCallId=call)
        return records.write_worker_record(project, deck, card, execution, workflow, "analysis", "completed",
                                           {"title": title, "content": "original body"}, **changes)
    first = save("producer", "one", "First result", subject=think)
    rid = str(first["record_id"])
    assert save("producer", "one", "First result", subject=know)["record_id"] == first["record_id"]
    save("producer", "two", "Revision", record=rid, previous_version=1)
    page = records.worker_work_page(project, deck, subject=know, limit=1, reader="reviewer")
    assert page["records"][0]["version"] == 2 and page["nextOffset"] == 1
    older = records.worker_work_page(project, deck, subject=think, limit=1, offset=page["nextOffset"], reader="reviewer")
    entry = older["records"][0]
    assert (entry["recordId"], entry["ownerCardId"], entry["version"], entry["subjects"]) == (rid, "producer", 1, [think])
    original = records.read_worker_record(project, deck, "reviewer", rid, owner_card="producer", version=1)
    assert records.inspect_worker_version(project, deck, "producer", rid, 1) == original == first
    successor = save("reviewer", "review", "Independent review", subject=know, source_card="producer", source_record=rid, source_version=1)
    assert successor["source_version"] == 1
    assert {r["title"] for r in records.worker_work_page(project,deck,card="producer")["records"]} == {"Revision","First result"}
    assert records.worker_work_page(project,deck,subject=think,reader="outsider")["records"] == []
    with pytest.raises(ApplicationToolError):
        records.read_worker_record(project,deck,"outsider",rid,owner_card="producer",version=1)
    with connect() as conn, conn.cursor(row_factory=dict_row) as cursor:
        index._age(cursor)
        linked = execute_fixed_agentgraph_query(cursor, """
          MATCH (t:NativeReference)-[:PRODUCED_ARTIFACT]->(a:Artifact)-[:USED]->(s:Artifact)
          RETURN t.cardId,s.version,properties(a)""", {}, "card agtype, version agtype, metadata agtype")
        assert len(linked) == 1 and (linked[0]["card"],linked[0]["version"]) == ("reviewer",1)
        assert "payload" not in linked[0]["metadata"]

    from app.python_models import agentgraph_observations as observations
    from app.python_models.saved_card_contract import CardDomainError
    monkeypatch.setattr(observations, "connect_postgres", connect)
    monkeypatch.setattr(index, "connect_postgres", connect)
    monkeypatch.setattr(observations, "_DECK", deck)
    turn = dict(profile="reviewer", sessionId="session", turnId="other", projectId=project,
                at="2026-12-12T12:00:00+00:00")
    receipt = dict(**turn, kind="knowledge", role="read", authority="knowgraph", ids=["exact"], callId="call#0")
    with pytest.raises(CardDomainError, match="hermes_observation_target_unavailable"):
        observations.observe_turn(dict(**turn, kind="turn", phase="started"), owner_id="other")
    observations.observe_turn(dict(**turn, kind="turn", phase="started"), owner_id="owner")
    for invalid in ({"sessionId":"different"}, {"authority":"codegraph"}, {"callId":"call#bad"}):
        with pytest.raises(CardDomainError):
            observations.observe_turn({**receipt, **invalid}, owner_id="owner")
    for _ in range(2):
        observations.observe_turn(receipt, owner_id="owner")
    activity = index.contribution_activity(project, deck)
    assert activity["activeReads"] == [dict(card="reviewer", session="session", turn="other",
                                           authority="knowgraph", record="exact")]
    assert activity["knowledge"] == []
    observations.observe_turn(dict(**turn, kind="turn", phase="completed"), owner_id="owner")
    assert index.contribution_activity(project, deck)["activeReads"] == []
    with pytest.raises(CardDomainError):
        observations.observe_turn(receipt, owner_id="owner")
    with connect(autocommit=True) as db:
        db.execute("UPDATE ag_catalog.projects SET owner_user_id='changed' WHERE id=%s", (project,))
    with pytest.raises(CardDomainError, match="hermes_observation_target_unavailable"):
        observations.observe_turn(dict(**turn, kind="turn", phase="completed"), owner_id="owner")
