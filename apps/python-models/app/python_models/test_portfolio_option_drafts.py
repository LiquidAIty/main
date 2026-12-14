# Entity: Trading
# Relationship: Verifies analysis-only Portfolio revision identity, stale-write rejection and shared Quant workbench readback.

import pytest
import psycopg
from psycopg.rows import dict_row

from app.python_models.test_trading_postgres import database, scope, pytestmark
from app.python_models import portfolio_option_drafts as plans
from app.python_models.trading_option_scenarios import option_scenarios
from app.python_models.trading_workbench_runs import read_run
from app.python_models.trading_contract import TradingBoundaryError
from app.trading_routes import OptionScenarioRequest


def test_saved_quote_reopens_as_exact_workbench_record(scope,monkeypatch):
    names,params,revision,connect=scope
    project=names['project_id']
    monkeypatch.setattr(plans,'connect_postgres',connect)
    with psycopg.connect(**params,autocommit=True) as owner:
        owner.execute('INSERT INTO ag_catalog.projects VALUES (%s,%s)',(project,'owner'))
        owner.execute('INSERT INTO ag_catalog.card_capability_grants VALUES (%s,%s,%s)',(revision,'tool','trading.read_evidence'))
    leg=dict(contract='TEST261218C00100000',right='call',side='buy',quantity=2,strike=100,multiplier=100,
             premium=3.,style='american',volatility=.3)
    quote=dict(contract=leg['contract'],right='call',strike=100,expiry='2026-12-18',bid=2.98,ask=3.,
               rootSymbol='TEST',style='american',impliedVolatility=.3,multiplier=100,latestQuoteAt='2026-12-14T18:00:00Z',
               deliverables=[dict(symbol='TEST',amount=100,type='equity',settlement_type='T+1',settlement_method='CCC')])
    payload=OptionScenarioRequest(projectId=project,deckId='deck',cardId='trader',underlying='TEST',legs=[leg],
        spot=100,expiry=quote['expiry'],asOf='2026-12-14',feesPerContract=0,rate=0,dividendYield=0,
        saveDraft=dict(expected=0,template='call',title='Call',legs=[leg],quoteRows=[quote],basis='market',
                       spot=100,fees='0',expiry=quote['expiry'],asOf='2026-12-14',rate='0',dividend='0',iv={},shock=0))
    valuation=option_scenarios(payload)
    first=plans.save_draft(payload,valuation)
    payload.saveDraft.id=plans.UUID(first['id'])
    payload.saveDraft.expected=1
    second=plans.save_draft(payload,valuation)
    assert first['id']==second['id'] and first['runId']!=second['runId'] and second['revision']==2
    with pytest.raises(TradingBoundaryError):
        plans.save_draft(payload,valuation)
    with connect() as db,db.cursor(row_factory=dict_row) as cursor:
        assert plans.drafts(cursor,project,'deck','TEST')==[second,first]
        assert not plans.drafts(cursor,project,'different','TEST')
        assert read_run(cursor,project,'deck',second['runId'])['configuration']['setup']['optionDraft']==second
    assert plans.portfolio_index(project,'deck','trader')[0]['runId']==second['runId']
