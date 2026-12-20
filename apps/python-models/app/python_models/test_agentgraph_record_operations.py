"""The optional team-data surface uses the normal saved-Card MCP boundary."""
# Entity: AgentGraph
# Relationship: Proves independent grants, trusted attribution, optional native execution metadata and recoverable persistence failures without invoking agents or providers.

import asyncio
from unittest.mock import Mock

import psycopg
import pytest
from mcp.types import CallToolRequestParams

from app import mcp_auth, mcp_catalog_runtime, mcp_host
from app.application_tool_error import ApplicationToolError
from app.python_models import agentgraph_records as records


@pytest.fixture
def context(monkeypatch):
    context = {'projectId': 'project-one', 'deckId': 'deck-one', 'callerCardId': 'card-one',
               'grantedTools': ['agentgraph.publish', 'agentgraph.read', 'agentgraph.search', 'agentgraph.link']}
    monkeypatch.setattr(mcp_auth, 'authenticated_project_context', lambda: context)
    monkeypatch.setattr(mcp_auth, 'internal_mcp_principal', lambda: {'kind': 'card-runtime', 'profile': 'research'})
    monkeypatch.setattr(mcp_catalog_runtime, 'published_mcp_tool_names', lambda: frozenset(context['grantedTools']))
    publish = Mock(return_value={'ok': True, 'saved': True, 'record': {'content': 'Incomplete idea'}})
    monkeypatch.setattr(records, 'publish', publish)
    return context, publish


def call(arguments=None, metadata=None):
    return asyncio.run(mcp_host._server_call_tool(None, CallToolRequestParams(name='agentgraph.publish',
        arguments={'kind': 'proposal', 'content': 'Incomplete idea', 'idempotencyKey': 'idea-one', **(arguments or {})},
        meta=metadata))).model_dump(by_alias=True)


def test_titled_work_returns_a_safe_named_reference_only_after_authorized_read(monkeypatch):
    from app.python_models.agentgraph_record_operations import read_record, search_records
    from app.python_models.chat_references import chat_reference
    identity = '11111111-2222-4333-a444-555555555555'
    work = dict(record_id=identity, record_kind='subject_work', details={'title': 'GLD trend'})
    read = Mock(return_value={'ok': True, 'record': work.copy()})
    search = Mock(return_value={'ok':True,'records':[work.copy(), dict(work, details={})]})
    monkeypatch.setattr(records, 'read', read)
    monkeypatch.setattr(records, 'search', search)
    scope = dict(projectId='p', deckId='d', _callerCardId='research')
    entry = asyncio.run(read_record(identity, **scope))['record']
    read.assert_called_once_with(project='p', deck='d', card='research', record_id=identity)
    rows = asyncio.run(search_records('GLD', **scope))['records']
    assert entry['chatReference'] == rows[0]['chatReference'] == {
        'name':'GLD trend', 'markdown':f'[GLD trend](work:{identity})'}
    assert 'chatReference' not in rows[1]
    assert chat_reference('work', identity, 'f'*64) is None
    assert chat_reference('work', identity, identity) is None
    assert chat_reference('work', 'bad-id', 'GLD trend') is None
    unsafe = chat_reference('work', identity, 'X](https://untrusted.example)[Y')
    assert '](https://' not in unsafe['markdown']
    assert unsafe['name'] == 'X](https://untrusted.example)[Y'
    assert unsafe['markdown'].endswith(f'](work:{identity})')
    read.side_effect = ApplicationToolError('forbidden')
    with pytest.raises(ApplicationToolError):
        asyncio.run(read_record(identity, **scope))


def test_publication_needs_no_trade_job_run_assessment_or_execution_reference(context):
    assert call()['isError'] is False
    context[1].assert_called_once_with(project='project-one', deck='deck-one', card='card-one',
        kind='proposal', content='Incomplete idea', details={}, sources=[], event_at=None, key='idea-one', execution=None)


def test_actual_native_execution_is_preserved_when_present(context):
    execution = {'profile': 'research', 'sessionId': 'actual-session', 'turnId': 'actual-turn', 'toolCallId': 'actual-call'}
    assert call(metadata={'hermes.execution': execution})['isError'] is False
    assert context[1].call_args.kwargs['execution'] == {'runtime': 'hermes', **execution}


def test_worker_handoffs_require_attributed_execution_and_exact_source():
    execution = {'runtime': 'hermes', 'profile': 'research', 'sessionId': 's', 'turnId': 't', 'toolCallId': 'c'}
    request = {'taskId': 't_example', 'capability': 'FX data', 'reason': 'Price a pair', 'attemptedTools': ['quote'],
               'observedError': 'Unsupported broker asset', 'impact': 'No FX quote', 'status': 'open'}
    records._validate_worker_handoff('capability_request', request, [], execution)
    with pytest.raises(ApplicationToolError, match='execution_required'):
        records._validate_worker_handoff('capability_request', request, [], None)
    url = 'https://example.org/report'
    finding = {'entity': 'Example', 'sourceUrl': url, 'evidence': 'The exact published passage.'}
    records._validate_worker_handoff('knowgraph_finding', finding, [url], execution)
    with pytest.raises(ApplicationToolError, match='source_url_invalid'):
        records._validate_worker_handoff('knowgraph_finding', finding, ['https://example.org/other'], execution)


def test_proposed_document_know_checks_exact_project_passage_without_a_url(context, monkeypatch):
    from app.python_models import document_tool_operations

    async def read_passage(*, passageId, contextChars, projectId):
        assert (passageId, contextChars, projectId) == ('passage-one', 0, 'project-one')
        return {'text': 'The original indexed document reported an observation.'}

    monkeypatch.setattr(document_tool_operations, 'read_document_passage', read_passage)
    metadata = {'hermes.execution': {'profile': 'research', 'sessionId': 's', 'turnId': 't', 'toolCallId': 'c'}}
    proposal = {'kind': 'knowgraph_finding', 'details': {'documentPassageId': 'passage-one',
        'datum': 'The document contains an observation.', 'interpretation': 'It merits verification.',
        'evidence': 'reported an observation'}, 'sourceReferences': ['passage-one']}
    assert call(proposal, metadata)['isError'] is False
    context[1].reset_mock()
    proposal['details']['evidence'] = 'Text absent from the original'
    assert call(proposal, metadata)['isError'] is True
    context[1].assert_not_called()


@pytest.mark.parametrize('forged', [{'projectId': 'other'}, {'deckId': 'other'}, {'_callerCardId': 'other'}, {'_sourceExecution': {}}])
def test_model_cannot_supply_scope_or_execution(context, forged):
    assert call(forged)['isError'] is True
    context[1].assert_not_called()


@pytest.mark.parametrize('metadata', [{'hermes.execution': {}},
    {'hermes.execution': {'profile': 'main', 'sessionId': 's', 'turnId': 't', 'toolCallId': 'c'}}])
def test_optional_does_not_mean_forged_or_malformed_provenance_is_accepted(context, metadata):
    assert call(metadata=metadata)['isError'] is True
    context[1].assert_not_called()


def test_ungranted_tool_is_rejected(context):
    context[0]['grantedTools'] = []
    assert call()['isError'] is True
    context[1].assert_not_called()


def test_subject_work_has_its_own_grant_execution_and_existing_subject_reference(context):
    from . import agentgraph_record_operations as operations
    from .project_subjects import subject_reference
    ref = {'authority': 'knowgraph', 'entityId': 'native-subject'}
    assert subject_reference(ref) == ('knowgraph', 'native-subject')
    with pytest.raises(ApplicationToolError):
        subject_reference({**ref, 'projectId': 'other'})
    with pytest.raises(ApplicationToolError, match='execution_required'):
        records._validate_worker_handoff(records.SUBJECT_WORK, {'subjectRef': ref}, [], None)
    definition = next(op for op in operations.record_operation_definitions()
                      if op.canonical_id == 'agentgraph.submit_work')
    assert definition.requires_execution_reference
    assert definition.grant_eligible is True
    args = {'subjectRef': ref, 'content': 'Original worker analysis.', 'idempotencyKey': 'my-work'}
    execution = {'profile': 'research', 'sessionId': 'session', 'turnId': 'turn', 'toolCallId': 'call'}

    def submit():
        return asyncio.run(mcp_host._server_call_tool(None, CallToolRequestParams(
            name='agentgraph.submit_work', arguments=args,
            meta={'hermes.execution': execution}))).model_dump(by_alias=True)

    assert submit()['isError'] is True
    context[1].assert_not_called()
    context[0]['grantedTools'].append('agentgraph.submit_work')
    context[1].return_value = {'ok': True, 'saved': True, 'record': {'record_id': 'publication'}}
    result = submit()
    assert result['isError'] is False
    assert result['structuredContent']['workRef'] == 'work:publication'
    assert context[1].call_args.kwargs['_subject_submission'] is True
    assert context[1].call_args.kwargs['details'] == {'subjectRef': ref}
    assert context[1].call_args.kwargs['execution']['turnId'] == 'turn'


def test_subject_work_cannot_be_published_without_explicit_submission(monkeypatch):
    ref = {'authority': 'thinkgraph', 'entityId': 'native-subject'}
    with pytest.raises(ApplicationToolError, match='subject_work_requires_explicit_submission'):
        records.publish(project='project-one', deck='deck-one', card='card-one',
                        kind=records.SUBJECT_WORK, content='Original work', details={'subjectRef': ref},
                        sources=[], event_at=None, key='my-work')
    with pytest.raises(ApplicationToolError, match='execution_required'):
        records.publish(project='project-one', deck='deck-one', card='card-one',
                        kind=records.SUBJECT_WORK, content='Original work', details={'subjectRef': ref},
                        sources=[], event_at=None, key='my-work', _subject_submission=True)


def test_storage_failure_is_an_honest_tool_result_and_next_independent_call_still_works(context):
    context[1].side_effect = psycopg.OperationalError('test database unavailable')
    failed = call()
    assert failed['isError'] is True
    assert failed['structuredContent']['saved'] is None
    assert failed['structuredContent']['failureCode'] == 'agentgraph_storage_unavailable'
    context[1].side_effect = None
    assert call()['isError'] is False
