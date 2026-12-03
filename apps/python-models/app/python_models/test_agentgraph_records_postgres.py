"""Real isolated PostgreSQL acceptance; never inserts into the saved demo Project."""
# Entity: AgentGraph
# Relationship: Tests append-only records and completed Hermes run provenance in the isolated PostgreSQL and AGE fixture.

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from app.application_tool_error import ApplicationToolError
from app.python_models import agentgraph_records as records
from app.python_models.test_trading_postgres import database, pytestmark


@pytest.fixture(scope='module')
def record_schema(database):
    params, role = database
    with psycopg.connect(**params, autocommit=True) as owner:
        owner.execute('CREATE TABLE IF NOT EXISTS ag_catalog.deck_card_memberships (project_id uuid, deck_id text, card_id text, PRIMARY KEY(project_id,deck_id,card_id))')
        path = Path(__file__).resolve().parents[3] / 'backend/migrations/065_optional_agentgraph_records.sql'
        owner.execute(path.read_text(encoding='utf-8'))
        owner.execute(sql.SQL('GRANT SELECT ON ag_catalog.deck_card_memberships TO {}').format(sql.Identifier(role)))
        owner.execute(sql.SQL('GRANT SELECT,INSERT ON ag_catalog.agent_records,ag_catalog.agent_record_links TO {}').format(sql.Identifier(role)))
    return params, role


@pytest.fixture
def scope(record_schema, monkeypatch):
    params, role = record_schema
    project = str(uuid4())
    with psycopg.connect(**params, autocommit=True) as owner:
        for card in ['research', 'reviewer']:
            revision = str(uuid4())
            owner.execute('INSERT INTO ag_catalog.agent_cards VALUES (%s,%s,%s,%s)', (project, 'deck', card, revision))
            owner.execute("INSERT INTO ag_catalog.agent_card_revisions VALUES (%s,'hermes','delegate',%s,'{}',true)", (revision, card))
            owner.execute('INSERT INTO ag_catalog.deck_card_memberships VALUES (%s,%s,%s)', (project, 'deck', card))
            for operation in ['publish', 'read', 'search', 'link']:
                owner.execute("INSERT INTO ag_catalog.card_capability_grants VALUES (%s,'tool',%s)", (revision, 'agentgraph.' + operation))
    def connect(**kwargs):
        connection = psycopg.connect(**params, **kwargs)
        connection.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(role)))
        return connection
    monkeypatch.setattr(records, 'connect_postgres', connect)
    return {'project': project, 'deck': 'deck', 'card': 'research'}, params, connect


def publish(scope, **changes):
    return records.publish(**scope[0], kind='research', content='Evidence for an incomplete proposal',
        details=changes.pop('details', {}), sources=[], event_at=None, key=changes.pop('key', 'one'), **changes)


def test_subject_work_and_latest_completed_turn_share_exact_persistent_identities(record_schema, monkeypatch, request):
    from psycopg.rows import dict_row
    from . import agentgraph_observations, project_subjects
    from .agentgraph_query import execute_fixed_agentgraph_query
    params, _ = record_schema
    project, deck, card, revision = str(uuid4()), 'deck_builder', 'worker', str(uuid4())
    connect = lambda **kwargs: psycopg.connect(**params, **kwargs)
    monkeypatch.setattr(records, 'connect_postgres', connect)
    monkeypatch.setattr(agentgraph_observations, 'connect_postgres', connect)
    ref = {'authority': 'knowgraph', 'entityId': 'fixture-subject'}
    def existing_subject(scope, target):
        if (scope, target) != (project, ref):
            raise ApplicationToolError('subject_not_found_in_project')
        return {'id': ref['entityId'], 'relationships': [{'id': 'existing-edge'}]}
    monkeypatch.setattr(project_subjects, 'read_project_subject', existing_subject)
    with connect(autocommit=True) as conn, conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute('INSERT INTO ag_catalog.agent_cards VALUES (%s,%s,%s,%s)', (project, deck, card, revision))
        cursor.execute("INSERT INTO ag_catalog.agent_card_revisions VALUES (%s,'hermes','delegate',%s,'{}',true)", (revision, card))
        cursor.execute('INSERT INTO ag_catalog.deck_card_memberships VALUES (%s,%s,%s)', (project, deck, card))
        cursor.executemany("INSERT INTO ag_catalog.card_capability_grants VALUES (%s,'tool',%s)",
                           [(revision, 'agentgraph.submit_work'), (revision, 'agentgraph.read')])
        cursor.execute("LOAD 'age'")
        cursor.execute('SET search_path=ag_catalog,public')
        cursor.execute("SELECT 1 FROM ag_catalog.ag_graph WHERE name='agentgraph'")
        if not cursor.fetchone():
            cursor.execute("SELECT create_graph('agentgraph')")
            def clear_fixture_graph():
                assert params['dbname'].startswith('test_trading_')
                with connect(autocommit=True) as cleanup:
                    cleanup.execute("LOAD 'age'")
                    cleanup.execute("SET search_path=ag_catalog,public")
                    cleanup.execute("SELECT drop_graph('agentgraph', true)")
            request.addfinalizer(clear_fixture_graph)
        execute_fixed_agentgraph_query(cursor, 'CREATE (c:Card {projectId:$p,deckId:$d,cardId:$c}) RETURN c.cardId',
                                      {'p': project, 'd': deck, 'c': card}, 'id agtype')
    def event(session, turn, second, outcome):
        return agentgraph_observations.observe_worker_turn({'projectId': project, 'profile': card,
            'sessionId': session, 'turnId': turn, 'outcome': outcome,
            'observedAt': f'2026-12-01T00:00:{second:02d}Z'})
    def submit(target):
        return records.publish(project=project, deck=deck, card=card, kind=records.SUBJECT_WORK,
            content='Original Work on the named subject.', details={'subjectRef': target}, sources=['source-ref'],
            event_at=None, key='one', execution={'runtime':'hermes','profile':card,'sessionId':'first','turnId':'t1',
            'toolCallId':'call'}, _subject_submission=True)
    event('first', 't1', 1, 'running')
    with pytest.raises(ApplicationToolError, match='subject_not_found'):
        submit({**ref, 'entityId':'missing'})
    record = submit(ref)['record']
    assert not submit(ref)['created']
    assert records.read_latest_subject_works(project, deck) == []
    event('first', 't1', 2, 'completed')
    assert records.read_latest_subject_works(project, deck) == [
        {'cardId': card, 'workId': record['record_id'], 'turnId': 't1', 'subjectRef': ref}]
    event('second', 't2', 3, 'running')
    event('third', 't3', 4, 'running')
    event('third', 't3', 5, 'failed')
    assert records.read_latest_subject_works(project, deck) == []
    event('second', 't2', 6, 'completed')
    assert records.read_latest_subject_works(project, deck) == []
    # Late duplicate delivery of t1 cannot supersede the more recent empty turn.
    assert not event('first', 't1', 2, 'completed')['changed']
    with connect() as conn, pytest.raises(ValueError, match='entity_has_published_work'):
        project_subjects.require_no_work(conn, project, ref['authority'], ref['entityId'])
    assert records.read(project=project, deck=deck, card=card, record_id=record['record_id'])['record']['content'] == record['content']


def test_publication_survives_missing_age_graph_and_is_readable_without_a_run(scope):
    saved = publish(scope)
    assert saved['saved'] is True
    assert saved['graphProjection']['status'] == 'failed'
    row = records.read(**scope[0], record_id=saved['record']['record_id'])['record']
    assert row == saved['record']
    assert row['source_execution'] is None
    assert row['event_at'] is None
    assert row['card_id'] == 'research'
    assert records.search(**scope[0], query='incomplete')['records'] == [row]


def test_concurrent_retry_is_one_immutable_publication(scope):
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: publish(scope), range(3)))
    assert len({item['record']['record_id'] for item in results}) == 1
    assert sum(item['created'] for item in results) == 1
    with pytest.raises(ApplicationToolError, match='idempotency_conflict'):
        publish(scope, details={'changed': True})
    with scope[2]() as connection:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute('DELETE FROM ag_catalog.agent_records')
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        with pytest.raises(psycopg.errors.RaiseException, match='append_only'):
            owner.execute('UPDATE ag_catalog.agent_records SET content=%s WHERE project_id=%s', ('changed', scope[0]['project']))


def test_correction_links_new_publication_and_preserves_original(scope):
    original = publish(scope)['record']
    correction = publish(scope, key='correction', details={'correction': 'Source timing clarified'})['record']
    reviewer = {**scope[0], 'card': 'reviewer'}
    linked = records.link(**reviewer, source_id=correction['record_id'], target_id=original['record_id'], relation='SUPERSEDES')
    retry = records.link(**reviewer, source_id=correction['record_id'], target_id=original['record_id'], relation='SUPERSEDES')
    assert retry['link']['link_id'] == linked['link']['link_id']
    read = records.read(**reviewer, record_id=original['record_id'])
    assert read['record'] == original
    assert len(read['links']) == 1
    assert read['links'][0]['card_id'] == 'reviewer'
    assert linked['saved'] is True and linked['graphProjection']['status'] == 'failed'


def test_foreign_scope_unknown_record_and_retired_membership_cannot_access(scope):
    saved = publish(scope)['record']['record_id']
    with pytest.raises(ApplicationToolError, match='grant_required'):
        records.read(**{**scope[0], 'project': str(uuid4())}, record_id=saved)
    with pytest.raises(ApplicationToolError, match='record_not_found'):
        records.link(**scope[0], source_id=saved, target_id=str(uuid4()), relation='REFERENCES')
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        owner.execute('DELETE FROM ag_catalog.deck_card_memberships WHERE project_id=%s AND card_id=%s', (scope[0]['project'], 'research'))
    with pytest.raises(ApplicationToolError, match='grant_required'):
        records.read(**scope[0], record_id=saved)


@pytest.mark.parametrize('instrument', ['equity', 'etf', 'options', 'multileg_options', 'futures', 'forex', 'crypto', 'prediction_market'])
def test_instrument_details_are_records_not_execution_claims_or_runtime_requirements(scope, instrument):
    detail = {'instrument': {'type': instrument}, 'state': 'PROPOSED', 'missingTerms': ['current executable quote']}
    result = publish(scope, details=detail)
    assert result['record']['details'] == detail
    assert result['record']['verification'] == 'attributed_publication_not_independent_verification'


def test_real_age_projection_retains_only_record_identity_and_author_provenance(scope, monkeypatch):
    from psycopg.rows import dict_row
    from app.python_models.agentgraph_query import execute_fixed_agentgraph_query
    # Only this module's disposable database. No product graph or role changes.
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        owner.execute("LOAD 'age'")
        owner.execute('SET search_path=ag_catalog,public')
        owner.execute("SELECT create_graph('agentgraph')")
        with owner.cursor(row_factory=dict_row) as cursor:
            execute_fixed_agentgraph_query(cursor,
                'CREATE (card:Card {projectId:$project,deckId:$deck,cardId:$card}) RETURN card.cardId AS id',
                scope[0], 'id agtype')
    # SQL/AGE compatibility proof under the disposable database owner; least-
    # privilege record writes are independently tested in the other cases.
    monkeypatch.setattr(records, 'connect_postgres', lambda **kwargs: psycopg.connect(**scope[1], **kwargs))
    result = publish(scope)
    assert result['graphProjection']['status'] == 'projected'
    assert publish(scope)['record']['record_id'] == result['record']['record_id']
    with psycopg.connect(**scope[1]) as owner, owner.cursor(row_factory=dict_row) as cursor:
        cursor.execute("LOAD 'age'")
        cursor.execute('SET LOCAL search_path=ag_catalog,public')
        rows = execute_fixed_agentgraph_query(cursor,
            'MATCH (card:Card)-[:AUTHORED]->(record:Record {recordId:$id}) RETURN properties(record) AS record,card.cardId AS card',
            {'id': result['record']['record_id']}, 'record agtype,card agtype')
        assert len(rows) == 1 and rows[0]['card'] == 'research'
        assert rows[0]['record']['recordId'] == result['record']['record_id']
        assert 'content' not in rows[0]['record'] and 'source_execution' not in rows[0]['record']
        from app.python_models.agentgraph_inspection import _record_references
        references = _record_references(cursor, project_id=scope[0]['project'], deck_id='deck', card_id='', limit=5)
        assert references == [{'id': result['record']['record_id'], 'kind': 'research', 'author': 'research',
                               'created': result['record']['created_at'], 'event': None}]


def test_hermes_child_settles_before_parent_without_creating_pending_run(scope, monkeypatch):
    from psycopg.rows import dict_row
    from app.python_models import agentgraph_inspection, agentgraph_observations as runs
    from app.python_models.agentgraph_query import execute_fixed_agentgraph_query

    project, deck = scope[0]['project'], 'deck_builder'
    nodes = [{"id": card, "_cardRevisionId": str(uuid4()),
              "runtime": {"kind": "hermes", "mode": "delegate", "profile": profile}}
             for card, profile in (("card_main_chat", "main"), ("card_team", "team"))]
    monkeypatch.setattr(runs.saved_cards, 'load_saved_deck_with_cursor',
        lambda *_args, **_kwargs: {"projectId": project, "deck": {"nodes": nodes, "edges": []}})
    monkeypatch.setattr(runs, 'connect_postgres', lambda **kwargs: psycopg.connect(**scope[1], **kwargs))

    with psycopg.connect(**scope[1], autocommit=True) as owner, owner.cursor(row_factory=dict_row) as cursor:
        cursor.execute("LOAD 'age'")
        cursor.execute('SET search_path=ag_catalog,public')
        if not cursor.execute("SELECT 1 FROM ag_catalog.ag_graph WHERE name='agentgraph'").fetchone():
            cursor.execute("SELECT create_graph('agentgraph')")
        cursor.execute("""CREATE TABLE ag_catalog.agent_runs (
            run_id text PRIMARY KEY, project_id uuid, deck_id text, target_card_revision_id uuid,
            runtime_kind text, runtime_mode text, correlation_id text, hermes_session_ref text,
            provider_turn_ref text, state text, started_at timestamptz, finished_at timestamptz, created_at timestamptz)""")
        for card in nodes:
            execute_fixed_agentgraph_query(cursor,
                'CREATE (card:Card {projectId:$project,deckId:$deck,cardId:$card}) RETURN card.cardId AS id',
                {'project': project, 'deck': deck, 'card': card['id']}, 'id agtype')

    root = {"taskId": "t_00000001", "profile": "team", "createdAt": 100,
            "workflow": "auto-team-v1", "sessionId": "team-bot"}
    child = {"taskId": "t_00000002", "profile": "team", "createdAt": 102, "sessionId": "team-child"}
    event = {"projectId": project, "board": "default", "attemptId": 2, "startedAt": 103, "finishedAt": 105}
    child_run = runs.observe_kanban_completion({**event, "lineage": [root, child]})["runId"]
    with psycopg.connect(**scope[1]) as owner:
        assert owner.execute('SELECT run_id,state FROM ag_catalog.agent_runs').fetchall() == [(child_run, 'completed')]

    root_run = runs.observe_kanban_completion({**event, "attemptId": 3, "finishedAt": 108, "lineage": [root]})["runId"]
    delivery = {"projectId": project, "deliveryId": "a" * 64, "senderProfile": "main", "targetProfile": "team",
        "state": "completed", "sessionId": "team-bot", "admissionId": "root-admission", "acceptedAt": 99,
        "finishedAt": 101, "rootTaskId": root["taskId"]}
    sent = runs.observe_bot_delivery(delivery)
    assert runs.observe_bot_delivery(delivery) == sent
    with psycopg.connect(**scope[1]) as owner, owner.cursor(row_factory=dict_row) as cursor:
        cursor.execute("LOAD 'age'")
        cursor.execute('SET LOCAL search_path=ag_catalog,public')
        projected = agentgraph_inspection._base_age_run_projection(cursor, project_id=project, deck_id=deck,
            owner_scope='projectId: $projectId, deckId: $deckId', run_id='', card_id='', conversation_id='', limit=10)
        agentgraph_inspection._apply_age_run_telemetry(cursor, projected, project_id=project, deck_id=deck,
            owner_scope='projectId: $projectId, deckId: $deckId', edge_limit=20)
        assert set(projected) == {sent['runId'], root_run, child_run}
        assert projected[sent['runId']]['assignedFromCardIds'] == ['card_main_chat']
        assert projected[sent['runId']]['childRunIds'] == [root_run]
        assert projected[root_run]['childRunIds'] == [child_run]
