"""Disposable PostgreSQL and AGE proof for the shared Card identifiers used in new Projects."""
# Entity: Projects
# Relationship: Tests independent saves for two owners with two Projects each using the same logical Card names.
# Entity: Saved Cards
# Relationship: Verifies missing, foreign and competing revisions cannot replace another saved deck or its Card content.
# Entity: AgentGraph
# Relationship: Checks that wires stay Project-local across concurrent writes to identically named decks.
# Entity: Authentication
# Relationship: Verifies a signed Hermes installation authorizes only its exact saved owner, Project and deck without exposing the managed credential.

import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from app.python_models import saved_cards
from app.python_models.postgres import connect_postgres
from app.python_models.saved_card_contract import CardDomainError
from app.python_models.test_saved_cards import _agent


@pytest.fixture
def project_database(monkeypatch):
    if os.environ.get("PROJECT_POSTGRES_TESTS") != "1":
        pytest.skip("Set PROJECT_POSTGRES_TESTS=1 to run in a new disposable database")
    name = "test_projects_" + uuid4().hex
    migrations = Path(__file__).resolve().parents[3] / "backend" / "migrations"
    with connect_postgres() as admin:
        params = psycopg.conninfo.conninfo_to_dict(os.environ["DATABASE_URL"])
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
    params["dbname"] = name
    try:
        def connect(*, autocommit=True):
            connection = psycopg.connect(**params, autocommit=True)
            connection.execute("LOAD 'age'")
            connection.execute("SET search_path=ag_catalog,public")
            connection.autocommit = autocommit
            return connection

        with psycopg.connect(**params, autocommit=True) as owner:
            assert owner.execute("SELECT current_database()").fetchone()[0] == name
            owner.execute("CREATE EXTENSION age")
            owner.execute("LOAD 'age'")
            owner.execute("SET search_path=ag_catalog,public")
            owner.execute("SELECT ag_catalog.create_graph('agentgraph')")
            owner.execute("""CREATE TABLE ag_catalog.projects(
                id UUID PRIMARY KEY, owner_user_id TEXT NOT NULL, name TEXT NOT NULL, code TEXT UNIQUE)""")
            # Only the schema is needed. The test does not grant privileges to any workstation role.
            for filename in ("022_relational_agent_domain.sql", "024_explicit_card_runtime.sql",
                             "037_magentic_hermes_execution.sql", "056_rename_project_code_folder.sql",
                             "071_worker_work_ownership.sql"):
                migration = (migrations / filename).read_text(encoding="utf-8")
                if filename.startswith("022_"):
                    migration = migration.split("ALTER DEFAULT PRIVILEGES", 1)[0] + "\nCOMMIT;"
                if filename.startswith("024_"):
                    migration = migration.split("GRANT SELECT, INSERT ON", 1)[0] + "\nCOMMIT;"
                owner.execute(migration)
        monkeypatch.setattr(saved_cards, "connect_postgres", connect)
        yield connect
    finally:
        assert name.startswith("test_projects_") and params["dbname"] == name
        with connect_postgres() as admin:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def test_identical_cards_have_independent_revisions_and_wires(project_database, monkeypatch, tmp_path):
    deck_id = "deck_builder"
    projects = {label: str(uuid4()) for label in ("alice-1", "alice-2", "bob-1", "bob-2")}
    with project_database() as db:
        for label, project in projects.items():
            db.execute("INSERT INTO ag_catalog.projects VALUES (%s,%s,%s,%s)",
                       (project, label.split("-")[0], label, label))
    initial = {}
    for label, project in projects.items():
        main = _agent("card_main_chat", title="Main", prompt=label,
                      runtime={"kind":"hermes", "mode":"main", "profile":"main"})
        worker = _agent("builder", title="Builder")
        deck = {"id": deck_id, "name": label, "version": 2, "nodes": [main, worker],
                "promptTemplates": [], "edges": [
                    {"id": "main-builder", "source": main["id"], "target": worker["id"], "edgeType": "flow"}]}
        initial[label] = saved_cards.save_deck(project, deck_id, deck, None)
    assert len({item["meta"]["deckRevision"] for item in initial.values()}) == 4
    assert len({item["deck"]["nodes"][0]["_cardRevisionId"] for item in initial.values()}) == 4

    # Same Main and Builder labels across all four Projects. Only the signed
    # installation's exact Project may attach to this physical agent home.
    import json
    from app import card_domain_routes, mcp_auth
    from app.python_models.test_mcp_streamable_http_contract import TEST_SECRET, signed
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", TEST_SECRET)
    monkeypatch.setenv("HERMES_MANAGED_DIR", str(tmp_path))
    def bind(label, owner, selected_deck=deck_id):
        value = signed(principal={"kind":"project-runtime", "projectId":projects[label],
                                  "ownerUserId":owner, "deckId":selected_deck})
        (tmp_path / ".env").write_text("MCP_LIQUIDAITY_API_KEY=" + value, encoding="utf-8")
        return value
    def bound(label):
        response = card_domain_routes.domain_deck_read(projects[label], deck_id)
        assert response["projectId"] == projects[label]
        assert response["deck"] == initial[label]["deck"]
        assert "ownerUserId" not in json.dumps(response)
        assert "MCP_LIQUIDAITY_API_KEY" not in json.dumps(response)
        return response["meta"]["hermesBound"]
    assert bound("alice-1") is False
    token = bind("alice-1", "alice")
    assert [bound(label) for label in projects] == [True, False, False, False]
    assert token not in json.dumps(card_domain_routes.domain_deck_read("alice-1",deck_id))
    bind("alice-1", "bob")
    assert bound("alice-1") is False
    bind("alice-1", "alice", "another")
    assert bound("alice-1") is False
    bind("bob-2", "bob")
    assert [bound(label) for label in projects] == [False, False, False, True]
    (tmp_path / ".env").write_text("MCP_LIQUIDAITY_API_KEY=invalid", encoding="utf-8")
    assert bound("bob-2") is False

    target = initial["alice-1"]
    revision = target["meta"]["deckRevision"]
    for other in (None, "", initial["alice-2"]["meta"]["deckRevision"], initial["bob-1"]["meta"]["deckRevision"]):
        with pytest.raises(CardDomainError, match="deck_conflict"):
            saved_cards.save_deck(projects["alice-1"], deck_id, initial["bob-2"]["deck"], other)

    def save(text):
        changed = deepcopy(target["deck"])
        changed["nodes"][0]["prompt"] = text
        changed["edges"] = []
        try:
            return saved_cards.save_deck("alice-1", deck_id, changed, revision)
        except CardDomainError as error:
            assert str(error) == "deck_conflict"
            return None

    with ThreadPoolExecutor(max_workers=2) as writers:
        results = list(writers.map(save, ("first", "second")))
    winner, = [value for value in results if value is not None]
    assert winner["projectId"] == projects["alice-1"]
    assert winner["meta"]["deckRevision"] != revision
    assert winner["deck"]["nodes"][0]["prompt"] in {"first", "second"}
    assert winner["deck"]["edges"] == []
    for label, project in projects.items():
        loaded = saved_cards.load_deck(project, deck_id)
        assert loaded == (winner if label == "alice-1" else initial[label])
        if label != "alice-1":
            assert loaded["deck"]["nodes"][0]["prompt"] == label
            assert [edge["id"] for edge in loaded["deck"]["edges"]] == ["main-builder"]
