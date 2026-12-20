"""Optional team-data operations in the existing application catalog."""
# Entity: AgentGraph
# Relationship: Exposes independently granted publish/submit-work/read/search/link tools with authenticated authorship and optional Hermes provenance, never a prerequisite for agent work.
# Entity: Tool Catalog
# Relationship: Defines the generic shared-record schemas and failure receipts without granting tools to any saved Card automatically.
# Entity: Main Chat
# Relationship: Returns named references to saved subject Works on the existing authorized AgentGraph tools.

import asyncio

import psycopg

from app.python_models import agentgraph_records as records
from app.python_models.chat_references import chat_reference
from app.python_models.operation_definition import OperationDefinition


async def _call(function, **arguments):
    try:
        result = await asyncio.to_thread(function, **arguments)
    except psycopg.Error:
        return {'ok': False, 'saved': None, 'failureCode': 'agentgraph_storage_unavailable',
                'message': 'Record persistence is not confirmed. Continue otherwise authorized work. Retry the same publication key or exact link before assuming it saved.'}
    for row in result.get('records', [result.get('record')]):
        if row and row.get('record_kind') == records.SUBJECT_WORK and isinstance(row.get('details'), dict):
            ref = chat_reference('work', row.get('record_id'), row['details'].get('title'))
            if ref:
                row['chatReference'] = ref
    return result


async def publish_record(kind, content, idempotencyKey, details=None, sourceReferences=None, eventAt=None,
                         *, projectId, deckId, _callerCardId, _sourceExecution=None):
    if kind == records.KNOWGRAPH_FINDING and isinstance(details, dict) and details.get('documentPassageId') is not None:
        from app.application_tool_error import ApplicationToolError
        from app.python_models.document_tool_operations import read_document_passage

        records._validate_worker_handoff(kind, details, sourceReferences or [], _sourceExecution)
        passage = await read_document_passage(passageId=details['documentPassageId'], contextChars=0, projectId=projectId)
        if details['evidence'] not in passage['text']:
            raise ApplicationToolError('agentgraph_finding_evidence_not_in_document_passage')
    return await _call(records.publish, project=projectId, deck=deckId, card=_callerCardId,
        kind=kind, content=content, details={} if details is None else details,
        sources=[] if sourceReferences is None else sourceReferences, event_at=eventAt,
        key=idempotencyKey, execution=_sourceExecution)


async def submit_work(subjectRef, content, idempotencyKey, sourceReferences=None,
                      *, projectId, deckId, _callerCardId, _sourceExecution):
    result = await _call(records.publish, project=projectId, deck=deckId, card=_callerCardId,
        kind=records.SUBJECT_WORK, content=content, details={'subjectRef': subjectRef},
        sources=sourceReferences or [], event_at=None, key=idempotencyKey,
        execution=_sourceExecution, _subject_submission=True)
    if result.get('saved'):
        result['workRef'] = 'work:' + result['record']['record_id']
        result['reference'] = {'type': 'WORK', 'id': result['record']['record_id']}
        result['subjectRef'] = subjectRef
    return result


async def read_record(recordId, *, projectId, deckId, _callerCardId):
    return await _call(records.read, project=projectId, deck=deckId, card=_callerCardId, record_id=recordId)


async def search_records(query=None, kind=None, limit=10, *, projectId, deckId, _callerCardId):
    return await _call(records.search, project=projectId, deck=deckId, card=_callerCardId, query=query, kind=kind, limit=limit)


async def link_records(sourceId, targetId, relation, *, projectId, deckId, _callerCardId):
    return await _call(records.link, project=projectId, deck=deckId, card=_callerCardId,
                       source_id=sourceId, target_id=targetId, relation=relation)


def record_operation_definitions():
    identifier = {'type': 'string', 'format': 'uuid'}
    finding = {'type': 'object', 'properties': {
        'entity': {'type': 'string', 'minLength': 1, 'maxLength': 300},
        'sourceUrl': {'type': 'string', 'minLength': 1, 'maxLength': 4096},
        'documentPassageId': {'type': 'string', 'minLength': 1, 'maxLength': 256},
        'datum': {'type': 'string', 'minLength': 1, 'maxLength': 4000},
        'interpretation': {'type': 'string', 'minLength': 1, 'maxLength': 4000},
        'evidence': {'type': 'string', 'minLength': 1, 'maxLength': 12000,
                     'description': 'The literal passage from the cited source.'},
    }, 'required': ['evidence'], 'anyOf': [{'required': ['sourceUrl']},
        {'required': ['documentPassageId', 'datum', 'interpretation']}]}
    finding_contract = [{'if': {'properties': {'kind': {'const': records.KNOWGRAPH_FINDING}}, 'required': ['kind']},
                         'then': {'required': ['details', 'sourceReferences'], 'properties': {'details': finding}}}]
    definitions = [
        ('publish', publish_record, 'Publish a shared team record',
         'Optionally publish one human-readable work product in this Project/team. Incomplete proposals are valid. '
         'No Trade Job, Run, other record, fixed sequence or journal is required. Attribution comes from this saved Card. '
         'Original content is immutable; corrections are new publications linked with SUPERSEDES. Reuse idempotencyKey only for the exact same content. '
         'For a missing tool or outage use kind=capability_request, with details capability, reason, attemptedTools, observedError, impact, '
         'status (open, routed, outage, unavailable or resolved), and taskId and alternative when known. Return the record ID in the existing task or Main handoff. '
         'For a proposed Know use kind=knowgraph_finding and put the literal excerpt in details.evidence. For an indexed document, supply details.documentPassageId, datum and interpretation, and include the passage ID in sourceReferences. Otherwise supply details.sourceUrl and include that URL in sourceReferences. The subject name is optional. '
         'Forward the record ID to the graph owner for verified Know persistence. Both handoff kinds require a real Hermes execution. '
         'details may retain equity/ETF, options/multileg, futures, forex, crypto or prediction-market specifics, or non-Trading work. '
         'PROPOSED is an idea; SUBMITTED is not filled; PARTIALLY_FILLED is not a complete IMPLEMENTED position. '
         'Only authoritative execution evidence supports implemented quantities/prices; missing evidence stays unknown. '
         'Publication, a claimed state or an EXECUTED_AS link does not verify a claim or grant execution authority. '
         'Do not mirror complete conversations or publish credentials. Failure to save never prohibits normal work.',
         {'kind': {'type': 'string', 'minLength': 1, 'maxLength': 80},
          'content': {'type': 'string', 'minLength': 1, 'maxLength': 32000},
          'details': {'type': ['object', 'null']},
          'sourceReferences': {'type': ['array', 'null'], 'maxItems': 32,
                               'items': {'type': 'string', 'minLength': 1, 'maxLength': 4096}},
          'eventAt': {'type': ['string', 'null'], 'format': 'date-time',
                      'description': 'Actual source event time if known, not a fabricated completion time.'},
          'idempotencyKey': {'type': 'string', 'minLength': 1, 'maxLength': 160}},
         ['kind', 'content', 'idempotencyKey']),
        ('submit_work', submit_work, 'Submit Work to an existing subject',
         'Deliberately publish your own Work to an exact existing Project Entity. Return its workRef to Main for specialist review. '
         'The receipt reopens the original publication; this action creates neither a Think nor a Know.',
         {'subjectRef': {'type': 'object', 'additionalProperties': False, 'required': ['authority', 'entityId'],
                         'properties': {'authority': {'enum': ['thinkgraph', 'knowgraph']},
                                        'entityId': {'type': 'string', 'minLength': 1, 'maxLength': 200}}},
          'content': {'type': 'string', 'minLength': 1, 'maxLength': 32000},
          'idempotencyKey': {'type': 'string', 'minLength': 1, 'maxLength': 160},
          'sourceReferences': {'type': 'array', 'maxItems': 32, 'items': {'type': 'string', 'minLength': 1, 'maxLength': 4096}}},
         ['subjectRef', 'content', 'idempotencyKey']),
        ('read', read_record, 'Read a shared team record',
         'Read one exact Project/team publication and its bounded links. Content is an attributed claim, not automatically verified truth. '
         'Read superseding links to inspect corrections; the original remains intact. No transcript or credentials are returned. '
         'A titled Work includes chatReference.markdown for chat and chatReference.name for plain text.',
         {'recordId': identifier}, ['recordId']),
        ('search', search_records, 'Search shared team records',
         'Optional PostgreSQL search of this Project/team by words and/or exact kind, newest matching publications first. '
         'Titled Works include chatReference.markdown for chat and chatReference.name for plain text. '
         'No semantic ranking or fact verification is implied. Search does not run agents.',
         {'query': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
          'kind': {'type': 'string', 'minLength': 1, 'maxLength': 80},
          'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50, 'default': 10}}, []),
        ('link', link_records, 'Link shared team records',
         'Optionally append an attributed relation between two existing records in this Project/team. '
         'sourceId is the supporting/challenging/evaluating/new correction record; targetId is the work it concerns. '
         'SUPERSEDES preserves both originals. EXECUTED_AS should point only to an authoritative execution receipt, never a proposal or unfilled order. '
         'A link does not independently verify content. PostgreSQL content survives an optional AGE projection failure.',
         {'sourceId': identifier, 'targetId': identifier, 'relation': {'type': 'string', 'enum': list(records.RELATIONS)}},
         ['sourceId', 'targetId', 'relation']),
    ]
    return [OperationDefinition(
        canonical_id='agentgraph.' + name, title=title, description=description,
        parameters_schema={'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False,
                           **({'allOf': finding_contract} if name == 'publish' else {})},
        output_schema={'type': 'object'}, handler=handler, available=True,
        publishers=frozenset({'internal-plugin'}), access='write' if name in {'publish', 'submit_work', 'link'} else 'read',
        namespace='agentgraph', grant_eligible=True, external_source_id='python_runtime',
        annotations={'readOnlyHint': name in {'read', 'search'}, 'destructiveHint': False,
                     'idempotentHint': True, 'openWorldHint': False},
        dispatcher_context_arguments=frozenset({'projectId', 'deckId', '_callerCardId'} |
                                               ({'_sourceExecution'} if name in {'publish', 'submit_work'} else set())),
        requires_execution_reference=name != 'publish',
    ) for name, handler, title, description, properties, required in definitions]
