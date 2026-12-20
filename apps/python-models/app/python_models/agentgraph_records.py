"""Optional immutable work sharing; Hermes never depends on these publications."""
# Entity: AgentGraph
# Relationship: Publishes attributed Works, resolves native task and author references, and distinguishes individual Quant evaluations from other subject publications.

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
from app.python_models.agentgraph_query import execute_fixed_agentgraph_query, prepare_agentgraph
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
    if not run and run_id.startswith('hermes-task:'):
        from .magnetic_deliverable import open_indexed_work
        original = open_indexed_work(project, deck, run_id, owner_card=owner_card)
        if original:
            return original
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
                'resultKind': 'publication', 'sourceReferences': record['source_references']}


def read_subject_work(project, deck, subject, *, offset=0, reader=None):
    """Use the same Project and provider identity for Inspector and authorized Card reads."""
    if type(offset) is not int or not 0 <= offset <= 100_000:
        raise ApplicationToolError('agentgraph_work_page_invalid')
    authority, identifier = subject.get('authority'), subject.get('id')
    if authority not in ('thinkgraph', 'knowgraph') or not isinstance(identifier, str) or not 0 < len(identifier) <= 1024:
        raise ApplicationToolError('agentgraph_work_subject_invalid')
    member = {'authority': authority, 'entityId': identifier}
    one_subject = json.dumps({'subjectRef': member})
    part_subject = json.dumps({'parts': [{'subjects': [member]}]})
    from .quant_works import ORIGIN
    related = json.dumps({'subjectMembers': [member], 'origin': ORIGIN})
    count = 0
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        if reader is not None:
            _scope(cursor, project, deck, reader, 'agentgraph.read')
        elif not offset:
            cursor.execute("""SELECT count(*) AS total FROM ag_catalog.agent_records WHERE project_id=%s
                AND deck_id=%s AND record_kind='subject_work' AND details @> %s::jsonb""", (project, deck, related))
            count = cursor.fetchone()['total']
        cursor.execute('''SELECT work.record_id, work.project_id, work.card_id, work.card_revision_id,
                revision.title AS author, work.content, work.details, work.source_references, work.created_at, work.source_execution
            FROM ag_catalog.agent_records work
            JOIN ag_catalog.agent_card_revisions revision ON revision.revision_id=work.card_revision_id
            WHERE work.project_id=%s AND work.deck_id=%s AND work.record_kind='subject_work'
              AND (work.details @> %s::jsonb OR work.details @> %s::jsonb OR work.details @> %s::jsonb)
              AND (%s OR work.details->>'origin' IS DISTINCT FROM %s)
            ORDER BY work.created_at DESC, work.record_id LIMIT 9 OFFSET %s''',
            (project, deck, one_subject, part_subject, related, reader is not None, ORIGIN, offset))
        rows = cursor.fetchall()
        if reader is None:
            from .magnetic_deliverable import attach_reports
            attach_reports(cursor, project, deck, rows[:8])
    works = []
    for row in rows[:8]:
        work = _public(row)
        work.pop("source_execution", None)
        details = work.pop('details')
        owner = details.get('subjectRef')
        if not isinstance(owner, dict) or owner.get('authority') not in ('thinkgraph', 'knowgraph') \
                or not isinstance(owner.get('entityId'), str) or not owner['entityId']:
            continue
        work['ownerSubject'] = {'authority': owner['authority'], 'id': owner['entityId']}
        work['referenceOnly'] = owner != member and not (
            details.get('origin') == ORIGIN and member in details.get('subjectMembers', []))
        work['title'] = details.get('title') if isinstance(details.get('title'), str) else None
        work['parts'] = []
        for part in details.get('parts', []) if isinstance(details.get('parts'), list) else []:
            if not isinstance(part, dict) or not isinstance(part.get('subjects'), list):
                continue
            anchor, title = part.get('anchor'), part.get('title')
            if (isinstance(anchor, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,127}', anchor)
                    and isinstance(title, str) and title.strip() and len(title) <= 180
                    and any(isinstance(ref, dict) and all(ref.get(k) == v for k, v in member.items())
                            for ref in part['subjects'])):
                work['parts'].append({'anchor': anchor, 'title': title})
        if work['referenceOnly']:
            if not work['parts']:
                continue
            if not work['title']:
                work['title'] = work['content'].strip().splitlines()[0][:120]
            del work['content']
            del work['source_references']
        works.append(work)
    return {'works': works, 'nextOffset': offset + 8 if len(rows) > 8 else None,
            **({'backtestCount': count} if count else {})}


def read_card_work(project, deck, card, *, page=0):
    """Read recent publications and confirmed native reports for the Project owner's Inspector."""
    if type(page) is not int or page < 0:
        raise ApplicationToolError('agentgraph_work_page_invalid')
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        cursor.execute('''SELECT 1 FROM ag_catalog.agent_cards
            WHERE project_id=%s AND deck_id=%s AND card_id=%s''', (project, deck, card))
        if not cursor.fetchone():
            raise ApplicationToolError('agentgraph_saved_card_not_found')
        cursor.execute('''SELECT * FROM ag_catalog.agent_records
            WHERE project_id=%s AND deck_id=%s AND card_id=%s
              AND record_kind NOT IN ('capability_request','knowgraph_finding','knowgraph_validation')
            ORDER BY event_at DESC, record_id DESC LIMIT 9 OFFSET %s''', (project, deck, card, page * 8))
        publications = cursor.fetchall()
        works = [_public(row) for row in publications[:8]]
        cursor.execute('''SELECT run.run_id, run.hermes_session_ref, run.finished_at, run.final_result,
            COALESCE(run.effective_provider,run.provider) AS provider, run.provider_model_id,
            run.provider_input_tokens, run.provider_output_tokens, run.provider_cached_tokens,
            run.provider_reasoning_tokens, run.total_cost_usd, run.cost_status
            FROM ag_catalog.agent_runs run JOIN ag_catalog.agent_card_revisions revision
                ON revision.revision_id=run.target_card_revision_id
            WHERE run.project_id=%s AND run.deck_id=%s AND revision.card_id=%s
              AND run.state='completed' AND run.run_id LIKE 'hermes-task:%%' AND run.final_result IS NOT NULL
            ORDER BY run.finished_at DESC, run.run_id DESC LIMIT 7 OFFSET %s''', (project, deck, card, page * 6))
        report_page = cursor.fetchall()
        reports = report_page[:6]
        cursor.execute('''SELECT run.run_id AS id, revision.title AS author
            FROM ag_catalog.agent_runs run JOIN ag_catalog.agent_card_revisions revision
                ON revision.revision_id=run.target_card_revision_id
            WHERE run.project_id=%s AND run.deck_id=%s AND revision.card_id=%s
              AND run.state='completed' AND run.run_id LIKE 'hermes-task:%%' AND run.final_result IS NULL
            ORDER BY run.finished_at DESC, run.run_id DESC LIMIT 101 OFFSET %s''', (project, deck, card, page * 100))
        run_page = cursor.fetchall()
        retained_runs = run_page[:100]
        from .magnetic_deliverable import attach_reports, indexed_work
        native_page = indexed_work(cursor, project, deck, card=card, page=page)
        reports.extend({"run_id":item["id"], "team_report":{"root_id":item["root"],"task_id":item["task"]}}
                       for item in native_page[:100])
        attach_reports(cursor, project, deck, works)
        execution_by_work = {
            work['record_id']: (work['source_execution'] or {}).get('sessionId') for work in works
            if isinstance(work.get('source_execution'), dict)
        }
        sessions = sorted({session for session in execution_by_work.values() if isinstance(session, str) and session})
        if sessions or reports:
            try:
                with connection.transaction():
                    prepare_agentgraph(cursor)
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
    more = len(publications) > 8 or len(report_page) > 6 or len(run_page) > 100 or len(native_page) > 100
    return {"works": works, "reports": reports, "retainedRuns": retained_runs, "nextPage": page + 1 if more else None}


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
    counts = dict(rows)
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        prepare_agentgraph(cursor)
        indexed = execute_fixed_agentgraph_query(cursor, """
            MATCH (c:Card {projectId:$project,deckId:$deck})-[:AUTHORED]->
                (a:Artifact {projectId:$project,deckId:$deck,artifactKind:'magnetic_work',status:'completed'})
            WHERE c.cardId=a.ownerCardId RETURN c.cardId, count(DISTINCT a.artifactId)""",
            {"project":project,"deck":deck}, "card agtype, works agtype")
        for item in indexed:
            counts[item["card"]] = counts.get(item["card"],0) + item["works"]
    return counts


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
        return [{**details, 'validatedAt': stored.isoformat(), 'execution':execution} for details, stored, execution in connection.execute('''
            SELECT DISTINCT ON (v.details->>'knowId',v.details->>'contributorCardId') v.details,v.created_at,f.source_execution
            FROM ag_catalog.agent_records v LEFT JOIN ag_catalog.agent_records f
              ON f.project_id=v.project_id AND f.deck_id=v.deck_id AND f.record_id::text=v.details->>'proposalId'
              AND f.card_id=v.details->>'contributorCardId' AND f.record_kind='knowgraph_finding'
            WHERE v.project_id=%s AND v.deck_id='deck_builder' AND v.record_kind=%s
                AND v.details->>'knowId'=ANY(%s)
            ORDER BY v.details->>'knowId',v.details->>'contributorCardId',v.created_at ASC''',
            (project, KNOWGRAPH_VALIDATION, know_ids)).fetchall()]


def read_validated_finding(project, deck, card, identifier):
    """Resolve the contributor's original only through a matching specialist receipt."""
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('''SELECT f.* FROM ag_catalog.agent_records f
            WHERE f.project_id=%s AND f.deck_id=%s AND f.card_id=%s AND f.record_id=%s AND f.record_kind=%s
            AND EXISTS (SELECT 1 FROM ag_catalog.agent_records v WHERE v.project_id=f.project_id AND v.deck_id=f.deck_id
                AND v.record_kind=%s AND v.details->>'proposalId'=f.record_id::text
                AND v.details->>'contributorCardId'=f.card_id)''',
            (project, deck, card, _id(identifier), KNOWGRAPH_FINDING, KNOWGRAPH_VALIDATION))
        row = cursor.fetchone()
        if not row:
            raise ApplicationToolError('validated_finding_unavailable')
        return _public(row)


def domain_works(project, deck, *, card=None, entity=None, offset=0, record=None):
    """Follow exact domain identities and specialist-validated subject provenance."""
    if offset < 0 or not (card or entity):
        raise ApplicationToolError("domain_work_scope_required")
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("""WITH originals AS (
            SELECT forecast_id AS id,card_id,created_at,'forecast' AS kind,
                   coalesce(nullif(payload->>'title',''),payload->>'kind','Forecast') AS title,
                   payload->>'symbol' AS symbol FROM ag_catalog.trading_forecasts WHERE project_id=%(p)s AND deck_id=%(d)s
            UNION ALL SELECT proposal_id,card_id,created_at,'proposal',inversion_type,proposal->>'symbol'
                   FROM ag_catalog.trading_proposals WHERE project_id=%(p)s AND deck_id=%(d)s
            UNION ALL SELECT assessment_id,card_id,created_at,'assessment',kind,content->>'symbol'
                   FROM ag_catalog.trading_assessments WHERE project_id=%(p)s AND deck_id=%(d)s)
            SELECT o.id,o.card_id,o.kind,o.title,o.symbol,o.created_at FROM originals o
            WHERE (%(card)s::text IS NULL OR o.card_id=%(card)s) AND (%(id)s::uuid IS NULL OR o.id=%(id)s)
            AND (%(entity)s::text IS NULL OR EXISTS (SELECT 1 FROM ag_catalog.agent_records v
                JOIN ag_catalog.agent_records f ON f.project_id=v.project_id AND f.deck_id=v.deck_id
                   AND f.record_id::text=v.details->>'proposalId' AND f.record_kind='knowgraph_finding'
                WHERE v.project_id=%(p)s AND v.deck_id=%(d)s AND v.record_kind='knowgraph_validation'
                   AND v.details->>'entityId'=%(entity)s AND f.source_references ? o.id::text))
            ORDER BY o.created_at DESC,o.id LIMIT 13 OFFSET %(offset)s""",
            {"p":project,"d":deck,"card":card,"entity":entity,"id":_id(record) if record else None,"offset":offset})
        rows = cur.fetchall()
    if record:
        if len(rows) != 1:
            raise ApplicationToolError("domain_work_original_unavailable")
        from .trading_evidence import read_evidence
        original = rows[0]
        return {"recordId":record, "kind":original["kind"], "cardId":original["card_id"],
                "original":read_evidence(project_id=project, deck_id=deck, card_id=original["card_id"],
                    **{original["kind"]+"_id":record}, exact_only=True)}
    return {"records":[{"id":str(row["id"]), "cardId":row["card_id"], "acquiredAt":row["created_at"].isoformat(),
                        "title":" · ".join(filter(None, (row["title"], row["symbol"]))), "kind":row["kind"]}
                       for row in rows[:12]], "nextOffset":offset+12 if len(rows)>12 else None}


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
            prepare_agentgraph(cursor)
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
        authority = _scope(cursor, project, deck, card,
                           'agentgraph.submit_work' if _subject_submission else 'agentgraph.publish')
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
        return {'ok': True, 'record': record, 'links': [_public(row) for row in links[:100]],
                'linksTruncated': len(links) > 100,
                'linkLimit': 100, 'note': 'A retained publication is attributed evidence, not proof that its claims or execution status are true.'}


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
