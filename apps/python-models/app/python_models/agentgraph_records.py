"""Optional immutable work sharing; Hermes never depends on these publications."""
# Entity: AgentGraph
# Relationship: Publishes and reads Project-scoped PostgreSQL work records and separately projects their genuine provenance links into existing AGE without controlling agent execution.

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from psycopg import Error as PostgresError
from psycopg.rows import dict_row

from app.application_tool_error import ApplicationToolError
from app.python_models.agentgraph_query import execute_fixed_agentgraph_query
from app.python_models.postgres import connect_postgres


RELATIONS = ('SUPPORTS', 'CHALLENGES', 'EVALUATES', 'SUPERSEDES', 'EXECUTED_AS', 'REFERENCES')
CAPABILITY_REQUEST = 'capability_request'
KNOWGRAPH_FINDING = 'knowgraph_finding'
KNOWGRAPH_VALIDATION = 'knowgraph_validation'
SUBJECT_WORK = 'subject_work'


def _text(value, field, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ApplicationToolError(f'agentgraph_{field}_invalid')
    return value


def _id(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ApplicationToolError('agentgraph_record_id_invalid') from None


def _scope(cursor, project, deck, card, operation):
    cursor.execute('''SELECT c.current_revision_id, r.runtime_profile
        FROM ag_catalog.agent_cards c JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
        JOIN ag_catalog.deck_card_memberships m ON m.project_id=c.project_id AND m.deck_id=c.deck_id AND m.card_id=c.card_id
        WHERE c.project_id=%s AND c.deck_id=%s AND c.card_id=%s AND r.enabled AND r.runtime_kind='hermes'
        AND EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants g
          WHERE g.revision_id=c.current_revision_id AND g.grant_kind='tool' AND g.grant_id=%s)''',
        (project, deck, card, operation))
    row = cursor.fetchone()
    if not row:
        raise ApplicationToolError('agentgraph_saved_card_grant_required')
    return row


def _public(row):
    result = dict(row)
    for key in ('record_id', 'project_id', 'card_revision_id', 'created_at', 'event_at', 'link_id', 'source_id', 'target_id'):
        if result.get(key) is not None:
            result[key] = result[key].isoformat() if isinstance(result[key], datetime) else str(result[key])
    result.pop('idempotency_key', None)
    result.pop('payload_sha256', None)
    result['verification'] = 'attributed_publication_not_independent_verification'
    return result


def _record(cursor, project, deck, record_id):
    cursor.execute('SELECT * FROM ag_catalog.agent_records WHERE project_id=%s AND deck_id=%s AND record_id=%s',
                   (project, deck, _id(record_id)))
    row = cursor.fetchone()
    if not row:
        raise ApplicationToolError('agentgraph_record_not_found')
    return row


def read_original_run_work(project, deck, run_id, *, owner_card=None):
    """Open the observed Hermes completion at its original storage owner."""
    from app.python_models.agentgraph_inspection import inspect_agentgraph
    from app.python_models.native_task_result import read_completed_task
    from app.python_models.thinkgraph_automatic import _bridge_request, _profile_home, AutomaticThinkGraphError

    if not re.fullmatch(r'hermes-(?:delivery|task):[a-f0-9]{64}', run_id):
        raise ApplicationToolError('agentgraph_work_run_id_invalid')
    observation = inspect_agentgraph({'projectId': project, 'deckId': deck, 'runId': run_id, 'limit': 1})
    run = next((row for row in observation['runs'] if row['runId'] == run_id and row['state'] == 'completed'), None)
    if not run:
        raise ApplicationToolError('agentgraph_work_run_not_found')
    if owner_card is not None and run['cardId'] != owner_card:
        raise ApplicationToolError('agentgraph_owned_work_not_found')
    if task_id := run.get('hermesTaskId'):
        retained = read_completed_task(project, deck, task_id=task_id, full=True)
        if retained['resultKind'] not in {'result', 'report'} or not retained['result'].strip():
            raise ApplicationToolError('agentgraph_work_original_unavailable')
        if retained['resultKind'] == 'report' and retained['author'] != retained['assignee']:
            raise ApplicationToolError('agentgraph_work_author_unverified')
        return {'runId': run_id, 'cardId': run['cardId'], 'content': retained['result'], 'resultKind': retained['resultKind'],
                'taskId': task_id, 'rootTaskId': retained['rootTaskId'], 'finishedAt': retained['finishedAt'],
                'title': retained['title'], 'assignment': retained['assignment']}

    with connect_postgres() as connection:
        source = connection.execute('''SELECT r.hermes_session_ref,r.provider_turn_ref,c.runtime_profile
            FROM ag_catalog.agent_runs r JOIN ag_catalog.agent_card_revisions c ON c.revision_id=r.target_card_revision_id
            WHERE r.project_id=%s AND r.deck_id=%s AND r.run_id=%s AND r.state='completed' AND c.card_id=%s''',
            (project, deck, run_id, run['cardId'])).fetchone()
    if not source or not all(source):
        raise ApplicationToolError('agentgraph_work_source_unavailable')
    session_id, admission_id, profile = source
    try:
        evidence = _bridge_request({'operation': 'read_completed_work', 'profile': profile, 'sessionId': session_id,
            'completionId': admission_id, 'profileHome': str(_profile_home(profile))}, timeout=35)
    except AutomaticThinkGraphError as error:
        raise ApplicationToolError('agentgraph_work_source_unavailable') from error
    if not isinstance(evidence.get('result'), str) or not evidence['result'].strip():
        raise ApplicationToolError('agentgraph_work_source_unavailable')
    return {'runId': run_id, 'cardId': run['cardId'], 'assignment': evidence['assignment'],
            'content': evidence['result'], 'resultKind': 'result', 'finishedAt': run['finishedAt']}


def read_owned_work(project, deck, card, identifier):
    """Read the unchanged body of one Work belonging to the authenticated Card."""
    if identifier.startswith('hermes-'):
        return read_original_run_work(project, deck, identifier, owner_card=card)
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        record = _record(cursor, project, deck, identifier)
        if record['card_id'] != card or record['record_kind'] in {CAPABILITY_REQUEST, KNOWGRAPH_FINDING, KNOWGRAPH_VALIDATION}:
            raise ApplicationToolError('agentgraph_owned_work_not_found')
        return {'cardId': card, 'content': record['content'], 'title': (record['details'] or {}).get('title'),
                'resultKind': 'publication', 'sourceReferences': record['source_references'],
                **({'subjectRef': record['details']['subjectRef'], **_review_receipts(cursor, project, deck, _public(record))}
                   if record['record_kind'] == SUBJECT_WORK else {})}


def read_owner_subject_work(project, deck, work_id):
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        record = _public(_record(cursor, project, deck, work_id))
        if record['record_kind'] != SUBJECT_WORK:
            raise ApplicationToolError('subject_work_not_found')
        return {'workId': record['record_id'], 'cardId': record['card_id'], 'subjectRef': record['details']['subjectRef'],
                'content': record['content'], 'publishedAt': record['created_at'], 'sourceReferences': record['source_references']}


def read_card_work(project, deck, card):
    """Read recent publications and confirmed native reports for the Project owner's Inspector."""
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        cursor.execute('''SELECT 1 FROM ag_catalog.agent_cards
            WHERE project_id=%s AND deck_id=%s AND card_id=%s''', (project, deck, card))
        if not cursor.fetchone():
            raise ApplicationToolError('agentgraph_saved_card_not_found')
        cursor.execute('''SELECT * FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id=%s AND card_id=%s
              AND record_kind NOT IN ('capability_request','knowgraph_finding','knowgraph_validation')
            ORDER BY event_at DESC, record_id DESC LIMIT 8''', (project, deck, card))
        works = [_public(row) for row in cursor.fetchall()]
        cursor.execute('''SELECT run.run_id, run.hermes_session_ref, run.finished_at, run.final_result,
            COALESCE(run.effective_provider,run.provider) AS provider, run.provider_model_id,
            run.provider_input_tokens, run.provider_output_tokens, run.provider_cached_tokens,
            run.provider_reasoning_tokens, run.total_cost_usd, run.cost_status
            FROM ag_catalog.agent_runs run JOIN ag_catalog.agent_card_revisions revision
                ON revision.revision_id=run.target_card_revision_id
            WHERE run.project_id=%s AND run.deck_id=%s AND revision.card_id=%s
              AND run.state='completed' AND run.run_id LIKE 'hermes-task:%%' AND run.final_result IS NOT NULL
            ORDER BY run.finished_at DESC, run.run_id DESC LIMIT 6''', (project, deck, card))
        reports = cursor.fetchall()
        cursor.execute('''SELECT run.run_id AS id, revision.title AS author
            FROM ag_catalog.agent_runs run JOIN ag_catalog.agent_card_revisions revision
                ON revision.revision_id=run.target_card_revision_id
            WHERE run.project_id=%s AND run.deck_id=%s AND revision.card_id=%s
              AND run.state='completed' AND run.run_id LIKE 'hermes-task:%%' AND run.final_result IS NULL
            ORDER BY run.finished_at DESC, run.run_id DESC LIMIT 100''', (project, deck, card))
        retained_runs = cursor.fetchall()
        execution_by_work = {
            work['record_id']: (work['source_execution'] or {}).get('sessionId') for work in works
            if isinstance(work.get('source_execution'), dict)
        }
        sessions = sorted({session for session in execution_by_work.values() if isinstance(session, str) and session})
        if sessions or reports:
            try:
                with connection.transaction():
                    cursor.execute("LOAD 'age'")
                    cursor.execute("SET LOCAL search_path=ag_catalog,public")
                    observed = execute_fixed_agentgraph_query(cursor, '''
                        MATCH (run:Run {projectId:$project,deckId:$deck})-[:EXECUTED_BY]->
                            (:Card {projectId:$project,deckId:$deck,cardId:$card})
                        MATCH (root:Run {projectId:$project,deckId:$deck,state:'completed'})-[:EXECUTED_BY]->
                            (:Card {projectId:$project,deckId:$deck,cardId:'card_magentic'})
                        WHERE run.state='completed' AND run.hermesTaskId IS NOT NULL
                            AND root.hermesTaskId=run.hermesRootId
                            AND (run.runId IN $runs OR run.hermesTargetSessionId IN $sessions)
                        RETURN run.runId,run.hermesTargetSessionId,run.hermesTaskId,root.hermesTaskId
                        LIMIT 100''', {'project': project, 'deck': deck, 'card': card, 'sessions': sessions,
                                        'runs': [report['run_id'] for report in reports]},
                        'run_id agtype,session_id agtype,task_id agtype,root_id agtype')
            except PostgresError:
                observed = []
            by_run = {item['run_id']: item for item in observed}
            by_session: dict[str, list] = {}
            for item in observed:
                if item['session_id']:
                    by_session.setdefault(item['session_id'], []).append(item)
            for work in works:
                matches = by_session.get(execution_by_work.get(work['record_id']), [])
                if len(matches) == 1:
                    work['team_report'] = {'task_id': matches[0]['task_id'], 'root_id': matches[0]['root_id']}
            for report in reports:
                if (match := by_run.get(report['run_id'])):
                    report['team_report'] = {'task_id': match['task_id'], 'root_id': match['root_id']}
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.trading_option_quotes import read_option_review
    for work in works:
        if work['record_kind'] != 'option_quote_review':
            continue
        details = work.get('details') or {}
        try:
            review = read_option_review(project, deck, card, details.get('quoteSnapshot'))
            work['quote_review'] = {name: review[name] for name in
                                    ('reference', 'symbol', 'expiry', 'underlyingAsOf', 'basis', 'assumptions', 'legs')}
        except (TradingBoundaryError, ValueError, KeyError, TypeError):
            work['original_unavailable'] = True
    return {"works": works, "reports": reports, "retainedRuns": retained_runs}


def read_card_work_counts(project, deck):
    """Count the Project's persisted Work bodies without the Inspector's recent-item limits."""
    with connect_postgres() as connection:
        rows = connection.execute('''SELECT card_id, COUNT(DISTINCT content) FROM (
            SELECT card_id, content FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id=%s
              AND record_kind NOT IN ('capability_request','knowgraph_finding','knowgraph_validation')
            UNION ALL
            SELECT revision.card_id, run.final_result AS content FROM ag_catalog.agent_runs run
            JOIN ag_catalog.agent_card_revisions revision ON revision.revision_id=run.target_card_revision_id
            WHERE run.project_id=%s AND run.deck_id=%s AND run.state='completed'
              AND run.run_id LIKE 'hermes-task:%%'
        ) work WHERE NULLIF(BTRIM(content), '') IS NOT NULL GROUP BY card_id''',
            (project, deck, project, deck)).fetchall()
    return dict(rows)


def read_latest_subject_works(project, deck):
    """Only an exact saved Hermes turn and a matching deliberate Work can produce an activity arrow."""
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("SELECT EXISTS(SELECT 1 FROM ag_catalog.agent_records WHERE project_id=%s AND deck_id=%s AND record_kind=%s) AS present",
                       (project, deck, SUBJECT_WORK))
        if not cursor.fetchone()["present"]:
            return []
        cursor.execute("LOAD 'age'")
        cursor.execute("SET LOCAL search_path=ag_catalog,public")
        turns = execute_fixed_agentgraph_query(cursor, """
            MATCH (c:Card {projectId:$project,deckId:$deck})
            WHERE c.lastWorkOutcome='completed' AND c.lastWorkTurnId IS NOT NULL
              AND size(coalesce(c.activeWorkTurns,[]))=0
            RETURN c.cardId,c.lastWorkSessionId,c.lastWorkTurnId""", {"project": project, "deck": deck},
            "card_id agtype, session_id agtype, turn_id agtype")
        if not turns:
            return []
        cursor.execute("""SELECT r.card_id AS "cardId", r.record_id::text AS "workId", t.turn_id AS "turnId",
                          r.details->'subjectRef' AS "subjectRef"
            FROM jsonb_to_recordset(%s::jsonb) AS t(card_id text,session_id text,turn_id text)
            JOIN ag_catalog.agent_records r ON r.card_id=t.card_id AND r.source_execution->>'sessionId'=t.session_id
              AND r.source_execution->>'turnId'=t.turn_id
            WHERE r.project_id=%s AND r.deck_id=%s AND r.record_kind=%s ORDER BY r.card_id,r.created_at,r.record_id""",
            (json.dumps(turns), project, deck, SUBJECT_WORK))
        return cursor.fetchall()


def record_know_validation(project, deck, card, proposal, know_id, entity_id):
    """Retain provenance for the Graphiti write, without storing Know content here."""
    return publish(project=project, deck=deck, card=card, kind=KNOWGRAPH_VALIDATION,
        content='Validated Know reference', details={'knowId': know_id, 'entityId': entity_id,
            'proposalId': proposal['record_id'], 'contributorCardId': proposal['card_id']},
        sources=[proposal['record_id'], know_id], event_at=None,
        key=f"know-validation:{proposal['record_id']}:{know_id}", _verified_know=True)


def read_know_contributions(project, know_ids):
    if not know_ids:
        return []
    with connect_postgres() as connection:
        return [{**details, 'validatedAt': stored.isoformat()} for details, stored in connection.execute('''
            SELECT DISTINCT ON (details->>'knowId',details->>'contributorCardId') details, created_at
            FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id='deck_builder' AND record_kind=%s
                AND details->>'knowId'=ANY(%s)
            ORDER BY details->>'knowId',details->>'contributorCardId',created_at ASC''',
            (project, KNOWGRAPH_VALIDATION, know_ids)).fetchall()]


def _project_record(cursor, record):
    rows = execute_fixed_agentgraph_query(cursor, '''
        MATCH (author:Card {projectId:$project, deckId:$deck, cardId:$card})
        MERGE (record:Record {projectId:$project, deckId:$deck, recordId:$id})
        SET record.kind=$kind, record.createdAt=$created, record.eventAt=$event
        MERGE (author)-[:AUTHORED]->(record)
        RETURN record.recordId AS id''',
        {'project': record['project_id'], 'deck': record['deck_id'], 'card': record['card_id'],
         'id': record['record_id'], 'kind': record['record_kind'],
         'created': record['created_at'], 'event': record['event_at']}, 'id agtype')
    if len(rows) != 1:
        raise ApplicationToolError('agentgraph_author_projection_unavailable')


def _project(records, link=None):
    """Independent transaction: an AGE failure cannot undo committed content."""
    try:
        with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("LOAD 'age'")
            cursor.execute('SET LOCAL search_path=ag_catalog,public')
            for record in records:
                _project_record(cursor, record)
            if link:
                if link['relation'] not in RELATIONS:
                    raise ApplicationToolError('agentgraph_relation_invalid')
                rows = execute_fixed_agentgraph_query(cursor, f'''
                    MATCH (source:Record {{projectId:$project, deckId:$deck, recordId:$source}}),
                          (target:Record {{projectId:$project, deckId:$deck, recordId:$target}})
                    MERGE (source)-[edge:{link['relation']} {{linkId:$id}}]->(target)
                    SET edge.authorCardId=$card, edge.createdAt=$created
                    RETURN edge.linkId AS id''',
                    {'project': link['project_id'], 'deck': link['deck_id'], 'source': link['source_id'],
                     'target': link['target_id'], 'id': link['link_id'], 'card': link['card_id'],
                     'created': link['created_at']}, 'id agtype')
                if len(rows) != 1:
                    raise ApplicationToolError('agentgraph_link_projection_unavailable')
            connection.commit()
        return {'status': 'projected'}
    except Exception:
        return {'status': 'failed', 'limitation': 'Content is saved in PostgreSQL; its optional AGE graph link failed. Retry the same publication or link to retry projection.'}


def _validate_worker_handoff(kind, details, sources, execution):
    if kind not in (CAPABILITY_REQUEST, KNOWGRAPH_FINDING, SUBJECT_WORK):
        return
    if (not isinstance(execution, dict) or execution.get('runtime') != 'hermes'
            or not all(execution.get(field) for field in ('profile', 'sessionId', 'turnId', 'toolCallId'))):
        raise ApplicationToolError('agentgraph_worker_handoff_execution_required')
    if kind == SUBJECT_WORK:
        from .project_subjects import subject_reference
        subject_reference(details.get('subjectRef'))
        return
    if kind == KNOWGRAPH_FINDING:
        if details.get('entity') is not None:
            _text(details['entity'], 'finding_entity', 300)
        _text(details.get('evidence'), 'finding_evidence', 12000)
        if details.get('documentPassageId') is not None:
            passage_id = _text(details['documentPassageId'], 'finding_document_passage_id', 256)
            _text(details.get('datum'), 'finding_datum', 4000)
            _text(details.get('interpretation'), 'finding_interpretation', 4000)
            if passage_id not in sources:
                raise ApplicationToolError('agentgraph_finding_document_source_required')
            return
        source = _text(details.get('sourceUrl'), 'finding_source_url', 4096)
        try:
            address = urlsplit(source)
        except ValueError as exc:
            raise ApplicationToolError('agentgraph_finding_source_url_invalid') from exc
        if address.scheme not in ('http', 'https') or not address.netloc or source not in sources:
            raise ApplicationToolError('agentgraph_finding_source_url_invalid')
        return
    for field in ('capability', 'reason', 'observedError', 'impact'):
        _text(details.get(field), f'capability_request_{field}', 4000)
    for field in ('taskId', 'alternative'):
        if details.get(field) is not None:
            _text(details[field], f'capability_request_{field}', 4000)
    attempted = details.get('attemptedTools')
    if not isinstance(attempted, list) or len(attempted) > 24:
        raise ApplicationToolError('agentgraph_capability_request_attemptedTools_invalid')
    for tool in attempted:
        _text(tool, 'capability_request_attempted_tool', 200)
    if details.get('status') not in ('open', 'routed', 'outage', 'unavailable', 'resolved'):
        raise ApplicationToolError('agentgraph_capability_request_status_invalid')


def publish(*, project, deck, card, kind, content, details, sources, event_at, key, execution=None, _verified_know=False,
            _subject_submission=False):
    kind, content, key = _text(kind, 'kind', 80), _text(content, 'content', 32000), _text(key, 'idempotency_key', 160)
    if kind == KNOWGRAPH_VALIDATION and not _verified_know:
        raise ApplicationToolError('knowgraph_validation_requires_actual_graphiti_write')
    if (kind == SUBJECT_WORK) != _subject_submission:
        raise ApplicationToolError('subject_work_requires_explicit_submission')
    if not isinstance(details, dict) or not isinstance(sources, list) or len(sources) > 32:
        raise ApplicationToolError('agentgraph_record_details_invalid')
    if any(not isinstance(ref, str) or not ref.strip() or len(ref) > 4096 for ref in sources):
        raise ApplicationToolError('agentgraph_source_references_invalid')
    _validate_worker_handoff(kind, details, sources, execution)
    if event_at is not None:
        try:
            stamp = datetime.fromisoformat(event_at.replace('Z', '+00:00'))
            if stamp.tzinfo is None:
                raise ValueError()
            event_at = stamp.isoformat()
        except (AttributeError, TypeError, ValueError):
            raise ApplicationToolError('agentgraph_event_time_requires_timezone') from None
    payload = {'kind': kind, 'content': content, 'details': details, 'sources': sources, 'event_at': event_at}
    try:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError):
        raise ApplicationToolError('agentgraph_record_json_invalid') from None
    if len(encoded.encode('utf-8')) > 128000:
        raise ApplicationToolError('agentgraph_record_size_exceeded')
    digest = hashlib.sha256(encoded.encode('utf-8')).hexdigest()
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _scope(cursor, project, deck, card, 'agentgraph.submit_work' if _subject_submission else 'agentgraph.publish')
        if execution is not None and execution.get('profile') != authority['runtime_profile']:
            raise ApplicationToolError('hermes_execution_profile_mismatch')
        if kind == SUBJECT_WORK:
            from .project_subjects import lock_subjects, read_project_subject
            ref = details['subjectRef']
            lock_subjects(connection, project, ref['authority'])
            read_project_subject(project, ref)
        cursor.execute('''INSERT INTO ag_catalog.agent_records
            (record_id,project_id,deck_id,card_id,card_revision_id,record_kind,content,details,source_references,
             source_execution,event_at,idempotency_key,payload_sha256)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s,%s)
            ON CONFLICT (project_id,deck_id,card_id,idempotency_key) DO NOTHING RETURNING *''',
            (str(uuid4()), project, deck, card, authority['current_revision_id'], kind, content,
             json.dumps(details, allow_nan=False), json.dumps(sources),
             json.dumps(execution) if execution is not None else None, event_at, key, digest))
        row = cursor.fetchone()
        created = row is not None
        if row is None:
            cursor.execute('SELECT * FROM ag_catalog.agent_records WHERE project_id=%s AND deck_id=%s AND card_id=%s AND idempotency_key=%s',
                           (project, deck, card, key))
            row = cursor.fetchone()
            if row is None or row['payload_sha256'] != digest:
                raise ApplicationToolError('agentgraph_idempotency_conflict')
        record = _public(row)
        connection.commit()
    return {'ok': True, 'saved': True, 'created': created, 'record': record, 'graphProjection': _project([record])}


def read(*, project, deck, card, record_id):
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        _scope(cursor, project, deck, card, 'agentgraph.read')
        record = _public(_record(cursor, project, deck, record_id))
        cursor.execute('''SELECT * FROM ag_catalog.agent_record_links WHERE project_id=%s AND deck_id=%s
            AND (source_id=%s OR target_id=%s) ORDER BY created_at,link_id LIMIT 101''',
            (project, deck, record['record_id'], record['record_id']))
        links = cursor.fetchall()
        response = {'ok': True, 'record': record, 'links': [_public(row) for row in links[:100]],
                'linksTruncated': len(links) > 100,
                'linkLimit': 100, 'note': 'A retained publication is attributed evidence, not proof that its claims or execution status are true.'}
        if record['record_kind'] == SUBJECT_WORK:
            response.update(_review_receipts(cursor, project, deck, record))
    return response


def _review_receipts(cursor, project, deck, record):
    if record['details']['subjectRef']['authority'] == 'knowgraph':
        cursor.execute("""SELECT details->>'knowId' AS id FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id=%s AND record_kind=%s AND details->>'proposalId'=%s
            ORDER BY created_at,record_id""", (project, deck, KNOWGRAPH_VALIDATION, record['record_id']))
        return {'acceptedKnows': [row['id'] for row in cursor.fetchall()]}
    from .engraphis import get_service, SERVICE_LOCK
    import sqlite3
    try:
        with SERVICE_LOCK:
            store = get_service(project).store
            result = store.conn.execute("""SELECT m.id FROM memories m JOIN workspaces w ON w.id=m.workspace_id
                WHERE w.name=? AND m.claim_kind='think' AND m.valid_to IS NULL AND m.expired_at IS NULL
                  AND json_extract(m.metadata,'$.thinkgraph_origin.work_reference')=? ORDER BY m.id""",
                (project, 'work:' + record['record_id'])).fetchall()
        return {'acceptedThinks': [row['id'] for row in result]}
    except (OSError, RuntimeError, sqlite3.Error) as error:
        return {'thinkReadback': {'status': 'unavailable', 'errorType': type(error).__name__}}


def read_think_review_work(project, reference):
    from app import mcp_auth
    context = mcp_auth.authenticated_project_context() or {}
    if context.get('projectId') != project or context.get('callerCardId') != 'card_thinkgraph':
        raise ApplicationToolError('work_review_requires_saved_thinkgraph_card')
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        _scope(cursor, project, context['deckId'], context['callerCardId'], 'agentgraph.read')
        work = _public(_record(cursor, project, context['deckId'], reference.removeprefix('work:')))
    if work['record_kind'] != SUBJECT_WORK or work['details']['subjectRef']['authority'] != 'thinkgraph':
        raise ApplicationToolError('think_review_requires_thinkgraph_subject_work')
    return work


def search(*, project, deck, card, query=None, kind=None, limit=10):
    if query is None and kind is None:
        raise ApplicationToolError('agentgraph_query_or_kind_required')
    if query is not None:
        _text(query, 'query', 2000)
    if kind is not None:
        _text(kind, 'kind', 80)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ApplicationToolError('agentgraph_limit_invalid')
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        _scope(cursor, project, deck, card, 'agentgraph.search')
        cursor.execute('''SELECT * FROM ag_catalog.agent_records WHERE project_id=%s AND deck_id=%s
            AND (%s::text IS NULL OR record_kind=%s)
            AND (%s::text IS NULL OR to_tsvector('simple',content) @@ plainto_tsquery('simple',%s))
            ORDER BY created_at DESC,record_id LIMIT %s''', (project, deck, kind, kind, query, query, limit))
        return {'ok': True, 'records': [_public(row) for row in cursor.fetchall()],
                'ordering': 'newest_matching_publications', 'limit': limit}


def link(*, project, deck, card, source_id, target_id, relation):
    source_id, target_id = _id(source_id), _id(target_id)
    if source_id == target_id or relation not in RELATIONS:
        raise ApplicationToolError('agentgraph_link_invalid')
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _scope(cursor, project, deck, card, 'agentgraph.link')
        records = [_public(_record(cursor, project, deck, value)) for value in (source_id, target_id)]
        cursor.execute('''INSERT INTO ag_catalog.agent_record_links
            (link_id,project_id,deck_id,card_id,card_revision_id,source_id,target_id,relation)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (project_id,deck_id,card_id,source_id,target_id,relation) DO NOTHING RETURNING *''',
            (str(uuid4()), project, deck, card, authority['current_revision_id'], source_id, target_id, relation))
        row = cursor.fetchone()
        if row is None:
            cursor.execute('''SELECT * FROM ag_catalog.agent_record_links WHERE project_id=%s AND deck_id=%s
                AND card_id=%s AND source_id=%s AND target_id=%s AND relation=%s''',
                (project, deck, card, source_id, target_id, relation))
            row = cursor.fetchone()
        result = _public(row)
        connection.commit()
    return {'ok': True, 'saved': True, 'link': result, 'graphProjection': _project(records, result)}
