"""Opt-in real PostgreSQL proof. Creates and removes only its own empty test database.

Run with TRADING_POSTGRES_TESTS=1 and the normal development DATABASE_URL.
No product data is copied; model and broker execution are outside this suite.
"""
# Entity: Trading
# Relationship: Exercises optional Trading-data migrations, least-privilege writes, concurrent retries, scope isolation and retained backtest references in an isolated real PostgreSQL database.
# Entity: Projects
# Relationship: Tests paper account isolation across different signed Project bindings, decks and ownership changes with a synthetic observer.

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from app.application_tool_error import ApplicationToolError
from app.python_models import trading_backtest as backtest, trading_bot_contracts as contracts, trading_jobs as jobs
from app.python_models.postgres import connect_postgres
from app.python_models.test_trading import _configuration, _plan
from app.python_models.trading_contract import TradingBoundaryError, normalize_trade_plan

pytestmark = pytest.mark.skipif(os.getenv('TRADING_POSTGRES_TESTS') != '1',
                                reason='explicit isolated PostgreSQL test opt-in required')
MIGRATIONS = Path(__file__).resolve().parents[3] / 'backend' / 'migrations'


@pytest.fixture(scope='module')
def database():
    name = 'test_trading_' + uuid4().hex
    role = name + '_writer'
    with connect_postgres() as admin:
        # libpq's public connection description intentionally omits its password.
        params = psycopg.conninfo.conninfo_to_dict(os.environ['DATABASE_URL'])
        admin.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER').format(sql.Identifier(role)))
        admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0').format(sql.Identifier(name)))
    params['dbname'] = name
    try:
        with psycopg.connect(**params, autocommit=True) as owner:
            owner.execute('CREATE EXTENSION age')
            owner.execute('CREATE TABLE ag_catalog.projects (id uuid PRIMARY KEY, owner_user_id text NOT NULL)')
            # Only saved-Card columns consumed by these owners; no product rows or graphs.
            owner.execute('''CREATE TABLE ag_catalog.agent_cards (
                project_id uuid, deck_id text, card_id text, current_revision_id uuid,
                PRIMARY KEY(project_id,deck_id,card_id))''')
            owner.execute('''CREATE TABLE ag_catalog.agent_card_revisions (
                revision_id uuid PRIMARY KEY, runtime_kind text, runtime_mode text,
                runtime_profile text, runtime_extension_config jsonb, enabled boolean)''')
            owner.execute('''CREATE TABLE ag_catalog.card_capability_grants (
                revision_id uuid, grant_kind text, grant_id text)''')
            owner.execute('''CREATE TABLE ag_catalog.deck_card_memberships (
                project_id uuid, deck_id text, card_id text)''')
            for filename in ['032_paper_trade_jobs.sql', '033_trading_lifecycle_runs.sql',
                             '062_trading_forecasts.sql', '063_trading_hermes_evidence.sql',
                             '064_trading_proposal_evidence.sql', '067_trading_position_decision_actions.sql',
                             '068_trading_workbench_runs.sql', '070_trading_workflow_links.sql',
                             '073_trading_bot_run_contracts.sql']:
                owner.execute((MIGRATIONS / filename).read_text(encoding='utf-8'))
            owner.execute(sql.SQL('GRANT USAGE ON SCHEMA ag_catalog TO {}').format(sql.Identifier(role)))
            owner.execute(sql.SQL('GRANT SELECT ON ALL TABLES IN SCHEMA ag_catalog TO {}').format(sql.Identifier(role)))
            for table in ['trading_jobs', 'trading_lifecycle_runs']:
                owner.execute(sql.SQL('GRANT INSERT, UPDATE ON ag_catalog.{} TO {}').format(
                    sql.Identifier(table), sql.Identifier(role)))
            owner.execute(sql.SQL('GRANT INSERT ON ag_catalog.trading_decisions TO {}').format(sql.Identifier(role)))
            for table in ['trading_proposals', 'trading_assessments', 'trading_forecasts', 'trading_bot_run_contracts']:
                owner.execute(sql.SQL('GRANT INSERT ON ag_catalog.{} TO {}').format(sql.Identifier(table), sql.Identifier(role)))
        yield params, role
    finally:
        # Exact generated targets only. Never reset, truncate or drop the product database.
        assert name.startswith('test_trading_') and params['dbname'] == name
        with connect_postgres() as admin:
            admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))
            admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))


@pytest.fixture
def scope(database, monkeypatch):
    params, role = database
    project, revision = str(uuid4()), str(uuid4())
    config = _configuration()
    with psycopg.connect(**params, autocommit=True) as owner:
        owner.execute('INSERT INTO ag_catalog.agent_cards VALUES (%s,%s,%s,%s)',
                      (project, 'deck', 'trader', revision))
        owner.execute('INSERT INTO ag_catalog.agent_card_revisions VALUES (%s,%s,%s,%s,%s::jsonb,true)',
                      (revision, 'hermes', 'delegate', 'trading', json.dumps({'configuration': config})))

    def connect(*, autocommit=True):
        connection = psycopg.connect(**params, autocommit=autocommit)
        connection.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(role)))
        return connection

    monkeypatch.setattr(jobs, 'connect_postgres', connect)
    monkeypatch.setattr(backtest, 'connect_postgres', connect)
    return dict(project_id=project, deck_id='deck', card_id='trader'), params, revision, connect


def execution(profile='trading', call='test-call'):
    return dict(runtime='hermes', profile=profile, sessionId='isolated-test-session',
                turnId='isolated-test-turn', toolCallId=call)


@pytest.mark.parametrize("mode", ["desk", "preauthorized"])
def test_quant_qualifies_and_trader_renews_one_paper_bot_contract(scope, monkeypatch, mode):
    names, params, trader_revision, connect = scope
    project, deck, trader = names["project_id"], names["deck_id"], names["card_id"]
    quant_revision, run_id = uuid4(), uuid4()
    with psycopg.connect(**params, autocommit=True) as owner:
        owner.execute("INSERT INTO ag_catalog.agent_cards VALUES (%s,%s,'quant',%s)", (project, deck, quant_revision))
        owner.execute("""INSERT INTO ag_catalog.agent_card_revisions
            VALUES (%s,'hermes','delegate','quant-analyst','{}',true)""", (quant_revision,))
        owner.execute("INSERT INTO ag_catalog.deck_card_memberships VALUES (%s,%s,%s)", (project, deck, trader))
        for revision in (quant_revision, trader_revision):
            for tool in (contracts.READ, contracts.WRITE):
                owner.execute("INSERT INTO ag_catalog.card_capability_grants VALUES (%s,'tool',%s)", (revision, tool))
        config = dict(bot="rsi_mean_reversion", timeframe="1Day", symbol="FSLR", expectedSlots=["bot@1"])
        result = dict(start="2024-01-02", endExclusive="2024-03-29", brokerOrdersSubmitted=False,
                      baseline=dict(endingValue=10200, fills=[{}], metrics={}, costs={}, orders=[{"type": "market"}]))
        owner.execute("""INSERT INTO ag_catalog.trading_lifecycle_runs
            (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,
             mode,status,symbols,data_provenance,source_execution,lifecycle_events,finished_at,snapshot)
            VALUES (%s,%s,%s,'quant',%s,%s,'workbench','completed','["FSLR"]',%s::jsonb,
             '{"runtime":"workbench","ownerUserId":"test"}',%s::jsonb,now(),'{"format":"workbench.v1"}')""",
            (run_id, project, deck, quant_revision, str(run_id), json.dumps(config),
             json.dumps([dict(slot="bot@1", status="complete", simulation=result)])))
    monkeypatch.setattr(contracts, "connect_postgres", connect)
    now = datetime.now(timezone.utc)
    qualification = dict(workbench_run_id=str(run_id), qualification="qualified", activation_mode=mode,
                         criteria="Retained test criteria.", capital_percent=2,
                         review_at=(now + timedelta(days=1)).isoformat(),
                         expires_at=(now + timedelta(days=2)).isoformat())
    with pytest.raises(TradingBoundaryError, match="quant_qualification"):
        contracts.manage_bot_contract(project, deck, trader, "qualify", "Unauthorized.", **qualification)
    first = contracts.manage_bot_contract(project, deck, "quant", "qualify", "Paper trial only.", **qualification)
    contract = first["contract"]
    assert contract["state"] == "active" and contract["activationMode"] == mode
    assert first["backtest"]["windows"][0]["orderTypes"] == ["market"]
    repeat = contracts.manage_bot_contract(project, deck, "quant", "qualify", "Retry.", **qualification)
    assert repeat["contract"]["contractId"] == contract["contractId"] and repeat["contract"]["revision"] == 1
    selector = dict(contract_id=contract["contractId"], expected_revision=1)
    with pytest.raises(TradingBoundaryError, match="saved_trader"):
        contracts.manage_bot_contract(project, deck, "quant", "renew", "Unauthorized.", **selector)
    scheduled = contracts.manage_bot_contract(project, deck, trader, "schedule_review", "Review due.",
        review_at=(now + timedelta(hours=6)).isoformat(), **selector)["contract"]
    assert scheduled["expiresAt"] == contract["expiresAt"]
    selector["expected_revision"] = scheduled["revision"]
    renewed = contracts.manage_bot_contract(project, deck, trader, "renew", "Reviewed operation.",
        review_at=(now + timedelta(days=3)).isoformat(), expires_at=(now + timedelta(days=4)).isoformat(),
        **selector)["contract"]
    assert renewed["revision"] == 3 and renewed["capitalPercent"] == 2
    assert contracts.read_bot_contracts(project, deck, trader)["contracts"] == [renewed]
    from psycopg.rows import dict_row
    with connect() as connection, connection.cursor(row_factory=dict_row) as cursor:
        active = contracts.active_bot_contract(cursor, project, deck, trader, contract["contractId"], "FSLR")
        contracts.require_bot_capacity(active, SimpleNamespace(equity="10000"), Decimal(120), "80")
        with pytest.raises(TradingBoundaryError, match="capital_exceeded"):
            contracts.require_bot_capacity(active, SimpleNamespace(equity="10000"), Decimal(121), "80")


def decision(scope, **changes):
    values = dict(**scope[0], source_execution=execution(), subject='RDW evidence review',
                  action='HOLD', rationale='Await current filing evidence.', confidence=.5,
                  evidence=[], missing_terms=['Current filing'], idempotency_key='review-one')
    values.update(changes)
    return jobs.record_trade_decision(**values)


def fund(scope, concurrency=3):
    config = _configuration()
    config['trading'].update(paperBudgetUsd=100000, allocationPerJobPercent=10,
        maxOpenPositions=4, maxPlanLossPercent=5, maxDailyLossPercent=4,
        maxPortfolioDrawdownPercent=10, defaultStopLossPercent=2, maxConcurrentJobs=concurrency)
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        owner.execute('UPDATE ag_catalog.agent_card_revisions SET runtime_extension_config=%s::jsonb WHERE revision_id=%s',
                      (json.dumps({'configuration': config}), scope[2]))


def historical_job(scope, key):
    """Seed a legacy receipt in the isolated test database, without a live job writer."""
    plan = normalize_trade_plan(_plan())
    job_id = str(uuid4())
    ids, params, revision, _ = scope
    with psycopg.connect(**params, autocommit=True) as owner:
        owner.execute('''INSERT INTO ag_catalog.trading_jobs
            (job_id,project_id,deck_id,card_id,card_revision_id,source_execution,idempotency_key,symbol,asset_class,plan,
             state,current_action,execution_state,budget_ceiling_usd,max_loss_usd)
            VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s::jsonb,'monitoring','WAIT','blocked_pending_separate_approval',%s,%s)''',
            (job_id, ids['project_id'], ids['deck_id'], ids['card_id'], revision, json.dumps(execution()), key,
             plan['instrument']['symbol'], plan['assetClass'], json.dumps(plan), plan['budgetCeilingUsd'], plan['maxLossUsd']))
    return job_id


@pytest.mark.parametrize('action', ['WAIT', 'HOLD'])
def test_research_decision_needs_no_funding_and_is_inspectable(scope, action):
    if action == 'WAIT':
        with pytest.raises(TradingBoundaryError, match='trading_decision_action_invalid'):
            decision(scope, action=action)
        assert jobs._read_trading_history(**scope[0])[3] == []
        return
    saved = decision(scope, action=action)
    assert saved['decision']['action'] == action
    assert decision(scope, action=action)['decision']['decisionId'] == saved['decision']['decisionId']
    assert saved['job'] is None
    assert saved['decision']['executionRequested'] is False
    assert saved['decision']['sourceExecution'] == execution()
    rows, _, _, research, allocation = jobs._read_trading_history(**scope[0])
    assert rows == []
    assert allocation["reservedCapitalUsd"] == 0
    assert allocation["configuration"]["trading"]["paperBudgetUsd"] == 0
    assert research == [saved['decision']]
    assert 'sourceRunId' not in research[0]
    with scope[3]() as connection:
        assert connection.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone() == (False,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute('UPDATE ag_catalog.trading_decisions SET confidence=0')


@pytest.fixture
def paper_binding(scope, monkeypatch, tmp_path):
    from app import mcp_auth
    from app.python_models.test_mcp_streamable_http_contract import TEST_SECRET, signed

    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", TEST_SECRET)
    monkeypatch.setenv("HERMES_MANAGED_DIR", str(tmp_path))
    project = scope[0]["project_id"]
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        owner.execute("INSERT INTO ag_catalog.projects VALUES (%s,'owner')", (project,))
        owner.execute("INSERT INTO ag_catalog.deck_card_memberships VALUES (%s,'deck','trader')", (project,))
        owner.execute("INSERT INTO ag_catalog.card_capability_grants VALUES (%s,'tool','trading.get_state')", (scope[2],))

    def bind(**changes):
        principal = {"kind": "project-runtime", "projectId": project, "ownerUserId": "owner", "deckId": "deck"}
        token = signed(principal={**principal, **changes})
        (tmp_path / ".env").write_text("MCP_LIQUIDAITY_API_KEY=" + token, encoding="utf-8")
    bind()
    return bind


def test_account_snapshot_is_never_read_for_another_workspace(scope, paper_binding, monkeypatch):
    from app.python_models.test_trading import _PublicObserver
    from app.python_models.trading_broker_observation import read_lumibot_paper_snapshot
    from app.python_models import trading_paper_orders

    monkeypatch.setattr(jobs, "market_observations", lambda *_: {})
    monkeypatch.setattr(jobs, "lumibot_readiness", lambda: {"status": "not_started"})
    monkeypatch.setattr(trading_paper_orders, "reconcile_paper_closures", lambda *_: [])
    sample = read_lumibot_paper_snapshot(observer=_PublicObserver())
    sample["account"]["cashUsd"] = 314159
    observed = []
    def account():
        observed.append(True)
        return sample
    monkeypatch.setattr(jobs, "read_lumibot_paper_snapshot", account)
    assert jobs.read_trading_state(**scope[0])["portfolio"]["cashUsd"] == 314159
    assert jobs.read_portfolio_context(**scope[0], include_broker_state=True)["portfolio"]["cashUsd"] == 314159
    for changes in ({"projectId":str(uuid4())}, {"deckId":"different"}, {"ownerUserId":"another"}):
        paper_binding(**changes)
        for state in (jobs.read_trading_state(**scope[0]),
                      jobs.read_portfolio_context(**scope[0], include_broker_state=True)):
            assert state["connection"]["status"] == "provider_unconfigured"
            assert state["portfolio"]["cashUsd"] is None
            assert state["positions"] == []
            assert not state.get("paperAccounts")
    paper_binding()
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        owner.execute("UPDATE ag_catalog.projects SET owner_user_id='changed' WHERE id=%s", (scope[0]['project_id'],))
    assert jobs.read_trading_state(**scope[0])["portfolio"]["cashUsd"] is None
    assert len(observed) == 2


def test_historical_jobs_do_not_reserve_observed_portfolio_capital(scope, monkeypatch, paper_binding):
    from app.python_models.portfolio_policy import DEFAULT_POLICY
    from app.python_models.trading_broker_observation import read_lumibot_paper_snapshot
    from app.python_models.test_trading import _PublicObserver
    fund(scope)
    active = historical_job(scope, 'active')
    with scope[3]() as connection:
        connection.execute("UPDATE ag_catalog.trading_jobs SET updated_at=NOW()-INTERVAL '2 years' WHERE job_id=%s", (active,))
        connection.execute('''INSERT INTO ag_catalog.trading_jobs
          (job_id,project_id,deck_id,card_id,card_revision_id,source_execution,idempotency_key,symbol,asset_class,plan,
           state,current_action,execution_state,budget_ceiling_usd,max_loss_usd)
          SELECT gen_random_uuid(),project_id,deck_id,card_id,card_revision_id,source_execution,
                 'closed-'||series::text,symbol,asset_class,plan,'completed','EXIT',execution_state,budget_ceiling_usd,max_loss_usd
          FROM ag_catalog.trading_jobs CROSS JOIN generate_series(1,101) series WHERE job_id=%s''', (active,))
    config = _configuration()
    config['trading']['allocationPolicy'] = deepcopy(DEFAULT_POLICY)
    config['trading']['allocationPolicy']['positionCategories'] = {'RDW': 'core'}
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        owner.execute('UPDATE ag_catalog.agent_card_revisions SET runtime_extension_config=%s::jsonb WHERE revision_id=%s',
                      (json.dumps({'configuration': config}), scope[2]))
    monkeypatch.setattr(jobs, 'read_lumibot_paper_snapshot', lambda: read_lumibot_paper_snapshot(observer=_PublicObserver()))
    monkeypatch.setattr(jobs, 'market_observations', lambda *_: {})
    monkeypatch.setattr(jobs, 'lumibot_readiness', lambda: {'status': 'not_started'})
    state = jobs.read_trading_state(**scope[0])
    assert len(state['jobs']) == 100
    assert active not in [row['jobId'] for row in state['jobs']]
    assert state['allocation']['reservedCapitalUsd'] == 250  # Only the fixture broker's pending entry.
    assert state['allocation']['policy'] == config['trading']['allocationPolicy']
    assert state['allocation']['policySaved'] is True
    assert state['allocation']['executionAuthorized'] is False
    assert state['portfolio']['closedTrades'] == 0  # EXIT is not a confirmed fill/outcome.


def test_retry_is_exact_and_concurrent_retries_write_one_decision(scope):
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: decision(scope), range(4)))
    assert len({result['decision']['decisionId'] for result in results}) == 1
    with pytest.raises(TradingBoundaryError, match='idempotency_conflict'):
        decision(scope, rationale='Changed conclusion cannot overwrite immutable history.')
    assert len(jobs._read_trading_history(**scope[0])[3]) == 1


def test_recording_and_retrying_a_close_never_mutates_historical_job(scope):
    fund(scope)
    job_id = historical_job(scope, 'job')
    values = dict(job_id=job_id, subject=None, missing_terms=[])
    first = decision(scope, **values)
    close = decision(scope, **values, action='CLOSE', idempotency_key='close')
    assert close['decision']['action'] == 'CLOSE' and close['decision']['executionRequested'] is False
    replay = decision(scope, **values)
    assert replay['decision']['decisionId'] == first['decision']['decisionId']
    assert replay['job']['state'] == 'monitoring' and replay['job']['action'] == 'WAIT'


@pytest.mark.parametrize('field,value', [('project_id', str(uuid4())), ('deck_id', 'elsewhere'), ('card_id', 'other')])
def test_foreign_scope_cannot_read_or_write_card(scope, field, value):
    with pytest.raises(TradingBoundaryError, match='trading_card_not_found'):
        decision(scope, **{field: value})
    with pytest.raises(TradingBoundaryError, match='trading_card_not_found'):
        jobs._read_trading_history(**{**scope[0], field: value})


def test_invalid_provenance_and_invented_evidence_fail(scope):
    with pytest.raises(TradingBoundaryError, match='execution_reference_invalid'):
        decision(scope, source_execution=execution(profile='quant'))
    with pytest.raises(TradingBoundaryError, match='reference_not_found'):
        decision(scope, evidence=[{'backtestId': str(uuid4())}])
    with pytest.raises(TradingBoundaryError, match='evidence_invalid'):
        decision(scope, evidence=[{'value': float('nan')}])
    assert jobs._read_trading_history(**scope[0])[3] == []


def test_retained_result_keeps_quant_authorship_and_exact_journal_reference(scope, monkeypatch):
    quant_revision = str(uuid4())
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        owner.execute('INSERT INTO ag_catalog.agent_cards VALUES (%s,%s,%s,%s)',
                      (scope[0]['project_id'], 'deck', 'quant', quant_revision))
        owner.execute("INSERT INTO ag_catalog.agent_card_revisions VALUES (%s,'hermes','delegate','quant-analyst','{}',true)", (quant_revision,))
        owner.execute("INSERT INTO ag_catalog.card_capability_grants VALUES (%s,'tool','trading.backtest')", (quant_revision,))
    # Real SQL and persistence; compute is a fixture here, not a claimed LumiBot/model run.
    inputs = [{'symbol': 'RDW', 'bars': [{'timestamp': '2026-10-01', 'close': 10}]}]
    result = dict(engine='LumiBot', bot='buy_and_hold', symbols=['RDW'], sources=[],
                  inputSnapshotSha256=hashlib.sha256(json.dumps(inputs).encode()).hexdigest(),
                  dataCutoffExclusive='2026-10-14T00:00:00-04:00',
                  startedAt=datetime.now(timezone.utc).isoformat(),
                  completedAt=datetime.now(timezone.utc).isoformat(), _inputSnapshot=inputs)
    calls = []
    def compute(**request):
        calls.append(request)
        return deepcopy(result)
    monkeypatch.setattr(backtest, '_run', compute)
    args = [scope[0]['project_id'], 'deck', 'quant', execution('quant-analyst'),
            'buy_and_hold', ['RDW'], '2026-10-01', '2026-10-14', 10000, 1, 0]
    saved = backtest._run_and_retain(*args)
    assert backtest._run_and_retain(*args) == saved and len(calls) == 1
    assert saved['producerCardId'] == 'quant' and saved['sourceExecution']['profile'] == 'quant-analyst'
    changed = args.copy()
    changed[-3] = 12000
    with pytest.raises(ApplicationToolError, match='reference_conflict'):
        backtest._run_and_retain(*changed)
    decision(scope, evidence=[{'backtestId': saved['backtestId']}])
    assert jobs._read_trading_history(**scope[0])[3][0]['evidence'] == [{'backtestId': saved['backtestId']}]
    assert backtest.read_backtest(scope[0]['project_id'], 'deck', saved['backtestId']) == saved
    with pytest.raises(ApplicationToolError, match='backtest_not_found'):
        backtest.read_backtest(str(uuid4()), 'deck', saved['backtestId'])
    with scope[3]() as connection:
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute('UPDATE ag_catalog.trading_lifecycle_runs SET live_orders=true')
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute('UPDATE ag_catalog.trading_lifecycle_runs SET source_execution=%s::jsonb', ('{}',))


def test_schema_has_no_obsolete_trading_run_ids(database):
    with psycopg.connect(**database[0]) as connection:
        columns = connection.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='ag_catalog'").fetchall()
    assert ('trading_jobs', 'source_run_id') not in columns
    assert ('trading_decisions', 'source_run_id') not in columns
    assert ('trading_lifecycle_runs', 'symbol') not in columns


def test_manual_workbench_run_retains_partial_results_and_scopes_card_readback(scope, monkeypatch):
    from app.python_models import trading_evidence, trading_workbench_runs
    from app.python_models import postgres
    from app.trading_routes import workbench_run_get
    from fastapi import HTTPException
    project,deck,reader = (scope[0][key] for key in ('project_id','deck_id','card_id'))
    producer = 'quant'
    revision, forecast_id = str(uuid4()),str(uuid4())
    with psycopg.connect(**scope[1],autocommit=True) as owner:
        owner.execute('INSERT INTO ag_catalog.agent_cards VALUES (%s,%s,%s,%s)',(project,deck,producer,revision))
        owner.execute("INSERT INTO ag_catalog.agent_card_revisions VALUES (%s,'hermes','delegate','quant-analyst','{}',true)",(revision,))
        for identity in ('trading.forecast_volatility','trading.backtest','trading.read_evidence'):
            owner.execute("INSERT INTO ag_catalog.card_capability_grants VALUES (%s,'tool',%s)",(revision,identity))
        owner.execute("INSERT INTO ag_catalog.card_capability_grants VALUES (%s,'tool','trading.read_evidence')",(scope[2],))
        owner.execute("""INSERT INTO ag_catalog.trading_forecasts
              (forecast_id,project_id,deck_id,card_id,card_revision_id,payload)
              VALUES (%s,%s,%s,%s,%s,%s::jsonb)""",
            (forecast_id,project,deck,producer,revision,json.dumps({'forecastId':forecast_id,'native':{'value':42}})))
    for owner in (postgres,trading_workbench_runs,trading_evidence):
        monkeypatch.setattr(owner,'connect_postgres',scope[3])
    end='2026-10-13T20:00:00-04:00'
    from app.trading_routes import WorkspaceBotInputs
    bot_inputs = WorkspaceBotInputs(feeBps=5).model_dump()
    run=trading_workbench_runs.begin_run(project,deck,producer,'owner',symbol='RDW',timeframe='1Day',horizon=5,end=end,
        current=['ewma.variance'],historical=[],bot='buy_and_hold',bot_inputs=bot_inputs,setup={})
    run_id=run['workbenchRunId']
    def settle(slot,result,bot=None,inputs=bot_inputs):
        return trading_workbench_runs.settle_slot(project,deck,producer,run_id,slot=slot,symbol='RDW',
            timeframe='1Day',horizon=5,end=end,result=result,bot=bot,bot_inputs=inputs if bot else None)
    for different in (dict(capital=20000),dict(feeBps=0),dict(secondSymbol='SPY'),dict(forecastComponents=['ridge.return'])):
        with pytest.raises(TradingBoundaryError,match='workbench_slot_mismatch'):
            settle('bot@1',{'baseline':{'endingValue':99,'fills':[]}},'buy_and_hold',bot_inputs | different)
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls=[pool.submit(settle,'ewma.variance@0',{'status':'complete','forecastId':forecast_id}),
               pool.submit(settle,'bot@1',{'baseline':{'endingValue':99,'fills':[]}},'buy_and_hold')]
        assert [call.result() for call in calls]==['saved','saved']
    open_run=trading_evidence.read_evidence(**scope[0],workbench_run_id=run_id)
    assert open_run['status']=='incomplete' and open_run['unresolvedSlots']==['bot@2','bot@3']
    settle('bot@2',{'status':'error','reason':'Upstream data unavailable'},'buy_and_hold')
    settle('bot@3',{'baseline':{'endingValue':101,'fills':[]}},'buy_and_hold')
    assert settle('ewma.variance@0',{'status':'error'})=='already_saved'
    evidence=trading_evidence.read_evidence(**scope[0],workbench_run_id=run_id)
    assert evidence['status']=='partial' and evidence['producerCardId']==producer and evidence['recordedSlots']==4
    assert workbench_run_get(run_id, project, deck, producer)['producerCardId'] == producer
    with pytest.raises(HTTPException, match='workbench_run_not_found'):
        workbench_run_get(run_id, project, deck, reader)
    with scope[3]() as connection, connection.cursor(row_factory=psycopg.rows.dict_row) as cursor:
        native=trading_workbench_runs.read_run(cursor,project,deck,run_id,native=True)
        assert next(slot['result']['native']['value'] for slot in native['slots'] if 'result' in slot)==42
        with pytest.raises(TradingBoundaryError,match='not_found'):
            trading_workbench_runs.read_run(cursor,str(uuid4()),deck,run_id)
    with pytest.raises(ApplicationToolError,match='backtest_not_found'):
        backtest.read_backtest(project,deck,run_id)


def test_analyst_screener_lists_only_its_own_saved_books(scope, monkeypatch):
    from app.python_models import trading_forecast_store as forecasts

    project, deck, trader = (scope[0][key] for key in ('project_id', 'deck_id', 'card_id'))
    book_ids = [str(uuid4()), str(uuid4())]
    with psycopg.connect(**scope[1], autocommit=True) as owner:
        for card, book_id in zip(('analyst-one', 'analyst-two'), book_ids):
            revision = str(uuid4())
            owner.execute('INSERT INTO ag_catalog.agent_cards VALUES (%s,%s,%s,%s)', (project, deck, card, revision))
            owner.execute("INSERT INTO ag_catalog.agent_card_revisions VALUES (%s,'hermes','delegate','signal-analyst','{}',true)", (revision,))
            owner.execute("INSERT INTO ag_catalog.card_capability_grants VALUES (%s,'tool',%s)",
                          (revision, forecasts.STOCK_PICKER_GRANT if card == 'analyst-one' else 'trading.forecast_return'))
            payload = {'forecastId': book_id, 'kind': forecasts.ANALYST_SCREEN, 'benchmark': 'SPY',
                       'cutoff': '2026-11-20T21:00:00Z', 'shortlist': ['RKLB'], 'candidates': [{'symbol': 'RKLB'}]}
            forecasts._insert_forecast(owner.cursor(), project, deck, card, payload, revision)
    monkeypatch.setattr(forecasts, 'connect_postgres', scope[3])
    index = forecasts.read_forecasts(project, deck, 'analyst-one', kind=forecasts.ANALYST_SCREEN, limit=1)
    assert [row['forecastId'] for row in index['forecasts']] == book_ids[:1] and index['nextOffset'] is None
    saved = forecasts.read_forecasts(project, deck, 'analyst-one', book_ids[0], kind=forecasts.ANALYST_SCREEN)
    assert saved['candidateBookId'] == book_ids[0] and saved['candidates'] == [{'symbol': 'RKLB'}]
    with pytest.raises(TradingBoundaryError, match='trading_forecast_not_found'):
        forecasts.read_forecasts(project, deck, 'analyst-one', book_ids[1], kind=forecasts.ANALYST_SCREEN)
    with pytest.raises(TradingBoundaryError, match='trading_analyst_screener_card_required'):
        forecasts.read_forecasts(project, deck, 'analyst-two', kind=forecasts.ANALYST_SCREEN)
    with pytest.raises(TradingBoundaryError, match='trading_analyst_screener_card_required'):
        forecasts.read_forecasts(project, deck, trader, kind=forecasts.ANALYST_SCREEN)
