"""MCP and real PostgreSQL integration with labeled paper-broker, market and Card-auth fixtures."""
# Entity: Trading
# Relationship: Verifies ticker admission, saved grants, durable assignment ownership and paper reconciliation using the production MCP handlers and a disposable PostgreSQL database.

from concurrent.futures import ThreadPoolExecutor
import asyncio
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace as Record
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
import pytest
from psycopg.types.json import Jsonb

from app import mcp_auth, mcp_catalog_runtime
from app.python_models import trading_paper_orders as paper, trading_ticker_lifecycle as lifecycle
from app.python_models.test_trading_evidence_operations import call
from app.python_models.test_trading_postgres import MIGRATIONS, database, execution, pytestmark, scope


SWING_BOT='channel_20_10'


@pytest.mark.parametrize(('snapshot','expected'), (
    (Record(status='available',latestQuoteBid=670.15,latestQuoteAsk=670.23,quoteObservedAt='2026-12-22T21:39:34Z',
            latestTradePrice=670.21,observedAt='2026-12-22T21:39:30Z'),(Decimal('670.15'),Decimal('670.23'))),
    (Record(status='available',latestQuoteBid=707.01,latestQuoteAsk=750.78,quoteObservedAt='2026-12-22T21:00:00Z',
            latestTradePrice=728.62,observedAt='2026-12-22T20:59:59Z'),(Decimal('728.62'),Decimal('728.62'))),
))
def test_swing_quote_accepts_last_valid_observation_and_rejects_wide_spread(monkeypatch,snapshot,expected):
    from app.python_models import alpaca_market_data as market
    monkeypatch.setattr(market,'get_market_snapshot',lambda instrument:snapshot)
    assert lifecycle.equity_quote('SPY',90)==expected


@pytest.mark.parametrize('snapshot', (
    Record(status='provider_error',latestQuoteBid=None,latestQuoteAsk=None,quoteObservedAt=None,
           latestTradePrice=None,observedAt=None),
    Record(status='available',latestQuoteBid=101.,latestQuoteAsk=100.,quoteObservedAt='2026-12-22T21:00:00Z',
           latestTradePrice=None,observedAt=None),
    Record(status='available',latestQuoteBid=None,latestQuoteAsk=None,quoteObservedAt=None,
           latestTradePrice=None,observedAt=None),
))
def test_swing_quote_rejects_unavailable_crossed_and_empty_observations(monkeypatch,snapshot):
    from app.python_models import alpaca_market_data as market
    monkeypatch.setattr(market,'get_market_snapshot',lambda instrument:snapshot)
    with pytest.raises(lifecycle.TradingBoundaryError,match='ticker_executable_equity_quote_unavailable'):
        lifecycle.equity_quote('SPY',90)


@pytest.fixture(scope='module')
def mandate_schema(database):
    params, writer = database
    with psycopg.connect(**params, autocommit=True) as owner:
        owner.execute((MIGRATIONS / '076_trading_ticker_mandates.sql').read_text(encoding='utf-8'))
        owner.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE ON ag_catalog.trading_ticker_mandates TO {}')
                         .format(sql.Identifier(writer)))


class PaperBroker:
    """Acknowledgement, cumulative fills, holdings and activities are test inputs at the broker boundary."""

    def __init__(self):
        self.account_id = str(uuid4())
        self.now = datetime.now(timezone.utc)
        self.mark = 100.
        self.session_close = None
        self.orders = {}
        self.positions = {}
        self.activities = []
        self.cash = Decimal(100_000)
        self.submitted = []
        self.contracts = {}

    def get_account(self):
        return Record(id=self.account_id, status='ACTIVE', account_blocked=False, trading_blocked=False, cash=str(self.cash),
                      equity='100000', buying_power=str(self.cash), shorting_enabled=True,
                      options_buying_power=str(self.cash), options_trading_level=3)

    def get_clock(self):
        now = self.now
        return Record(is_open=True, timestamp=now, next_close=self.session_close or now+timedelta(hours=6))

    def get_all_positions(self):
        return [Record(symbol=symbol, qty=str(quantity), qty_available=str(quantity), avg_entry_price='100',
                       asset_class='us_option' if symbol in self.contracts else 'us_equity')
                for symbol, quantity in self.positions.items() if quantity]

    def get_asset(self, symbol):
        return Record(symbol=symbol, tradable=True, status='active', asset_class='us_equity',
                      shortable=True, easy_to_borrow=True, fractionable=False)

    def get_option_contract(self, symbol):
        return self.contracts[symbol]

    def get_orders(self, request):
        rows = list(self.orders.values())
        if request.symbols:
            rows = [row for row in rows if row.symbol in request.symbols]
        if paper._enum(request.status) == 'open':
            rows = [row for row in rows if row.status in ('new', 'partially_filled')]
        return rows

    def get(self, path, *, data):
        assert path == '/account/activities'
        return self.activities.copy()

    def cancel_order_by_id(self, order_id):
        next(row for row in self.orders.values() if str(row.id) == str(order_id)).status = 'canceled'

    def transmit(self, observer, ticket, client_id, review=None):
        assert client_id not in self.orders, 'duplicate broker transmit'
        symbol = ticket.legs[0][0] if len(ticket.legs) == 1 else ticket.symbol
        intent = ticket.legs[0][2] if len(ticket.legs) == 1 else None
        order = Record(id=uuid4(), client_order_id=client_id, symbol=symbol,
            qty=str(ticket.quantity), filled_qty='0', filled_avg_price=None, side=ticket.side,
            position_intent=intent, notional=ticket.notional, limit_price=str(ticket.limit) if ticket.limit is not None else None, status='new', type=ticket.order_type,
            order_class='mleg' if len(ticket.legs) > 1 else 'simple', time_in_force=ticket.duration,
            legs=[], submitted_at=self.now, filled_at=None,
            asset_class='us_option' if ticket.legs else 'us_equity')
        if len(ticket.legs) > 1:
            for leg_symbol, ratio, leg_intent in ticket.legs:
                leg = Record(**vars(order))
                leg.id, leg.symbol, leg.order_class, leg.legs = uuid4(), leg_symbol, 'simple', []
                leg.position_intent, leg.side, leg.qty = leg_intent, leg_intent.split('_')[0], str(ratio*ticket.quantity)
                order.legs.append(leg)
        self.orders[client_id] = order
        self.submitted.append((client_id, ticket))

    def fill(self, client_id, quantity, price):
        order = self.orders[client_id]
        old = int(order.filled_qty)
        assert old <= quantity <= int(order.qty)
        delta = quantity - old
        sign = 1 if order.side == 'buy' else -1
        for instrument in order.legs or [order]:
            position_sign = 1 if instrument.side == 'buy' else -1
            self.positions[instrument.symbol] = self.positions.get(instrument.symbol, 0) + position_sign * delta
        multiplier = 100 if order.asset_class == 'us_option' else 1
        self.cash -= sign * delta * Decimal(str(price)) * multiplier
        order.filled_qty = str(quantity)
        order.filled_avg_price = str(price)
        order.filled_at = self.now
        order.status = 'filled' if quantity == int(order.qty) else 'partially_filled'

    def submit_order(self, order_data):
        req = order_data
        kind, side = paper._enum(req.type), paper._enum(req.side)
        assert kind in ('stop','trailing_stop','market')
        row = Record(id=uuid4(), client_order_id=req.client_order_id, symbol=req.symbol, side=side,
                     qty=str(int(req.qty)), filled_qty='0', filled_avg_price=None, position_intent=None, limit_price=None,
                     status='new', type=kind, order_class='simple', time_in_force='day', legs=[], submitted_at=self.now,
                     updated_at=self.now, filled_at=None, asset_class='us_equity',
                     stop_price=getattr(req,'stop_price',None), trail_price=getattr(req,'trail_price',None), hwm=None)
        if row.trail_price:
            row.hwm=self.mark
            row.stop_price=round(row.hwm+(1 if side=='buy' else -1)*float(row.trail_price),2)
        assert row.client_order_id not in self.orders
        self.orders[row.client_order_id]=row
        return row

    def replace_order_by_id(self, order_id, *, order_data):
        original = next(r for r in self.orders.values() if str(r.id) == str(order_id))
        assert original.status in ('new','partially_filled')
        original.status='replaced'
        replacement=Record(**vars(original))
        replacement.id, replacement.client_order_id, replacement.status=uuid4(), order_data.client_order_id,'new'
        replacement.qty=str(int(order_data.qty))
        if original.type=='trailing_stop':
            replacement.trail_price=order_data.trail
            replacement.stop_price=round(original.hwm+(1 if original.side=='buy' else -1)*float(order_data.trail),2)
        else:
            replacement.stop_price=order_data.stop_price
        self.orders[replacement.client_order_id]=replacement
        return replacement

    def move(self, now, mark):
        self.now,self.mark=now,mark
        for row in self.orders.values():
            if row.status not in ('new','partially_filled') or row.type!='trailing_stop':
                continue
            row.hwm=(min if row.side=='buy' else max)(row.hwm,mark)
            row.stop_price=round(row.hwm+(1 if row.side=='buy' else -1)*float(row.trail_price),2)


@pytest.fixture
def desk(scope, mandate_schema, monkeypatch):
    names, params, trader_revision, connect = scope
    project = names['project_id']
    grants = (lifecycle.ADD, lifecycle.READ, lifecycle.ADVANCE, lifecycle.EXIT, 'trading.options_candidates','trading.close_execution')
    with psycopg.connect(**params, autocommit=True) as owner:
        # Custody/settlement cases exercise full-downside, cash-funded positions. The 2% admission cases
        # below set the same saved property to 2 and must reject those expensive packages.
        owner.execute("""UPDATE ag_catalog.agent_card_revisions SET runtime_extension_config=jsonb_set(
            runtime_extension_config,'{configuration,trading}',(runtime_extension_config#>'{configuration,trading}')||%s)
            WHERE revision_id=%s""",(Jsonb(dict(paperBudgetUsd=100_000,maxPlanLossPercent=100,
            strategyParameters={'equity_fee_bps':0,'options_fee_per_contract':0,'scalp_budget':10_000})),trader_revision))
        for card_id, profile in [('trader', 'trading'), ('quant', 'quant-analyst'), ('analyst', 'signal-analyst')]:
            revision = trader_revision if card_id == 'trader' else str(uuid4())
            if card_id != 'trader':
                owner.execute('INSERT INTO ag_catalog.agent_cards VALUES (%s,\'deck\',%s,%s)', (project, card_id, revision))
                owner.execute('INSERT INTO ag_catalog.agent_card_revisions VALUES (%s,\'hermes\',\'delegate\',%s,\'{}\',true)',
                              (revision, profile))
            owner.execute('INSERT INTO ag_catalog.deck_card_memberships VALUES (%s,\'deck\',%s)', (project, card_id))
            card_grants = grants[:2] if card_id == 'analyst' else grants
            if card_id == 'trader':
                card_grants += ('trading.get_state', 'trading.open_paper_order', 'trading.read_evidence')
            for grant in card_grants:
                owner.execute('INSERT INTO ag_catalog.card_capability_grants VALUES (%s,\'tool\',%s)', (revision, grant))

    actor = ContextVar('ticker_test_actor')
    def context():
        return dict(projectId=project, deckId='deck', callerCardId=actor.get()[0], conversationId='test-conversation',
                    grantedTools=list(grants[:2] if actor.get()[0] == 'analyst' else grants))

    broker = PaperBroker()
    observer = Record(broker=Record(api=broker, is_paper=True))
    from app.python_models import trading_broker_observation as observers
    monkeypatch.setattr(observers,'resolve_scalp_paper_credentials',lambda:None)
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID', project)
    monkeypatch.setattr(lifecycle, 'connect_postgres', connect)
    monkeypatch.setattr(paper, '_observer', lambda: observer)
    monkeypatch.setattr(paper, '_lookup', lambda api, client_id: api.orders.get(client_id))
    monkeypatch.setattr(paper, '_transmit', lambda observer,ticket,client_id,review=None:
                        observer.broker.api.transmit(observer,ticket,client_id,review))
    monkeypatch.setattr(lifecycle, 'equity_quote', lambda symbol, stale_seconds: (Decimal('99.99'), Decimal('100')))
    from app.python_models import forecast_workbench
    def observed_series(symbol,frame,as_of,*,count):
        assert frame=='1Day'
        samples=[]
        for i in range(70):
            end=datetime(2026,10,1,tzinfo=timezone.utc)-timedelta(days=70-i)
            price=26.+i
            samples.append(dict(timestamp=(end-timedelta(hours=6)).isoformat(),availableAfter=end.isoformat(),
                                open=price-.1,high=price+.2,low=price-.2,close=price,volume=2000.))
        return {'rows':samples}
    monkeypatch.setattr(forecast_workbench,'series',observed_series)
    monkeypatch.setattr(mcp_auth, 'authenticated_project_context', context)
    monkeypatch.setattr(mcp_auth, 'internal_mcp_principal', lambda: {'kind':'card-runtime', 'profile':actor.get()[1]})
    monkeypatch.setattr(mcp_catalog_runtime, 'published_mcp_tool_names', lambda: frozenset(grants))

    def request(card_id, operation, args, *, error=False):
        profiles = {'quant': 'quant-analyst', 'trader': 'trading', 'analyst': 'signal-analyst'}
        profile = profiles[card_id]
        actor.set((card_id, profile))
        source = execution(profile, str(uuid4()))
        source.pop('runtime')
        result = call(operation, args, {'hermes.execution': source})
        assert result['isError'] is error, result
        return result['structuredContent']

    return Record(request=request, broker=broker, scope=scope, connect=connect)


def mandate(symbol='TEST', direction='long'):
    return dict(symbol=symbol, thesis='Labeled paper portfolio fixture', evidence=['fixture://investment-thesis'],
                direction=direction)


def test_adopt_exact_paper_holding_without_buying_or_selling_at_handoff(desk,monkeypatch):
    monkeypatch.setattr(lifecycle,'_automatic_policy',lambda *args:True)
    monkeypatch.setattr(lifecycle,'_selected_winner',lambda *args:dict(oneShare=True,
        optimizationSource=dict(studyId=str(uuid4())),backtestWork=dict(botName='Test',realizedUsd=100),
        projectId='test',deckId='deck',executionEngine='test',marketFeed='sip',costs={'feeBpsPerSide':5}))
    desk.broker.positions['TEST']=16
    req=dict(action='qualify',symbol='TEST',cashBasket=[dict(symbol='TEST',strategy=SWING_BOT,adoptQuantity=15)])
    desk.request('quant',lifecycle.ADVANCE,req,error=True)
    req['cashBasket'][0]['adoptQuantity']=16
    assert desk.request('quant',lifecycle.ADVANCE,req)['managedShares']=={'TEST':16}
    lifecycle.monitor_tickers(desk.scope[0]['project_id'])
    view=desk.request('trader',lifecycle.READ,{'symbol':'TEST'})
    a=view['assignments'][-1]
    assert a['openQuantity']==16 and a['filledQuantity']==0 and not a['entryOrder']
    assert a['stockTransfer']['kind']=='existing_paper_position'
    assert not desk.broker.submitted


def test_automatic_tracking_share_once_on_first_registration(desk,monkeypatch):
    monkeypatch.setattr(lifecycle,'_automatic_policy',lambda *args:True)
    project=desk.scope[0]['project_id']
    for _ in range(2):
        desk.request('analyst',lifecycle.ADD,mandate())
        lifecycle.monitor_tickers(project)
    assert len(desk.broker.submitted)==1
    ticket=desk.broker.submitted[0][1]
    assert ticket.quantity==1 and ticket.side=='buy' and ticket.order_type=='market'


def test_quant_cash_basket_waits_for_sales_splits_once_and_exits_fractional_position(desk,monkeypatch):
    monkeypatch.setattr(lifecycle,'_automatic_policy',lambda *args:True)
    monkeypatch.setattr(lifecycle,'_selected_winner',lambda *args:dict(oneShare=True,
        optimizationSource=dict(studyId=str(uuid4())),backtestWork=dict(botName='Test',realizedUsd=100),
        projectId='test',deckId='deck',executionEngine='test',marketFeed='sip',costs={'feeBpsPerSide':5}))
    monkeypatch.setattr(lifecycle,'_daily_native_signal',lambda a,symbol,phase:phase=='exit')
    asset=desk.broker.get_asset
    def fractional(symbol):
        value=asset(symbol)
        value.fractionable=True
        return value
    monkeypatch.setattr(desk.broker,'get_asset',fractional)
    project=desk.scope[0]['project_id']
    b=desk.broker
    prior='liq-exit-'+uuid4().hex
    b.positions['AAA']=1
    b.cash=Decimal('99900')
    b.transmit(None,paper.Ticket('AAA',1,'sell',None,order_type='market'),prior)
    req=dict(symbol='AAA',action='qualify',cashBasket=[dict(symbol=s,strategy=SWING_BOT) for s in ('AAA','BBB')])
    desk.request('trader',lifecycle.ADVANCE,req,error=True)
    desk.request('quant',lifecycle.ADVANCE,req)
    assert desk.request('quant',lifecycle.ADVANCE,req)['alreadyQueued']
    lifecycle.monitor_tickers(project)
    assert len(b.submitted)==1
    b.fill(prior,1,100)
    lifecycle.monitor_tickers(project)
    assert len(b.submitted)==2
    key,ticket=b.submitted[-1]
    assert ticket.notional==Decimal('50000') and ticket.side=='buy'
    order=b.orders[key]
    order.qty=None
    order.filled_qty='125.125'
    order.filled_avg_price='399.60'
    order.status='filled'
    b.positions[ticket.symbol]=Decimal('125.125')
    b.cash=Decimal('50000')
    lifecycle.monitor_tickers(project)
    sales=[t for k,t in b.submitted if t.side=='sell' and k!=prior]
    assert len(sales)==1 and sales[0].quantity==125.125
    sale=b.orders[b.submitted[-1][0]]
    sale.filled_qty='125.125'
    sale.filled_avg_price='400'
    sale.filled_at=b.now
    sale.status='filled'
    b.positions[ticket.symbol]=0
    b.cash=Decimal('100050')
    lifecycle.monitor_tickers(project)
    view=desk.request('trader',lifecycle.READ,{'symbol':ticket.symbol})
    last=view['assignments'][-1]
    assert last['previousAssignmentId']==view['assignments'][-2]['assignmentId']
    assert last['status']=='waiting_for_entry' and not last['entryOrder']
    assert all(k!=lifecycle._intent_key(last,'entry') for k,t in b.submitted)
    monkeypatch.setattr(lifecycle,'_now',lambda:b.now+timedelta(days=1))
    monkeypatch.setattr(lifecycle,'_daily_native_signal',lambda a,symbol,phase:phase=='entry')
    for order in b.orders.values():
        if order.status=='new':
            order.status='filled'
            order.filled_qty='10.5'
            order.filled_avg_price='100'
            b.positions[order.symbol]=Decimal('10.5')
    # The other leg may reconcile after this symbol on the first pass. Its cash remains reserved until then.
    lifecycle.monitor_tickers(project)
    lifecycle.monitor_tickers(project)
    result=lifecycle.ticker_status(project,'deck','trader',ticket.symbol)['assignments'][-1]
    assert result==desk.request('trader',lifecycle.READ,{'symbol':ticket.symbol})['assignments'][-1]
    assert not result.get('error'),result.get('error')
    assert result.get('entryOrder'),(result.get('status'),result.get('lastDecision'),[(t.symbol,t.side) for _,t in b.submitted])
    assert len([k for k,t in b.submitted if k==lifecycle._intent_key(last,'entry')])==1


def test_trader_unassigned_paper_exit_requires_exact_free_shares_and_reuses_receipt(desk,monkeypatch):
    monkeypatch.setattr(paper,'connect_postgres',desk.connect)
    desk.broker.positions['TEST']=16
    args=dict(symbol='TEST',quantity=16,requestId=str(uuid4()),orderType='market')
    op='trading.close_execution'
    desk.request('quant',op,args,error=True)
    desk.request('trader',op,{**args,'quantity':17},error=True)
    desk.request('trader',op,{**args,'quantity':15},error=True)
    assert not desk.broker.submitted
    first=desk.request('trader',op,args)
    assert first['side']=='sell' and first['orderType']=='market' and first['quantity']==16
    assert desk.request('trader',op,args)['orderId']==first['orderId']
    desk.request('trader',op,{**args,'requestId':str(uuid4())},error=True)
    assert len(desk.broker.submitted)==1


def test_selected_paper_winner_waits_for_open_then_monitor_submits_once(desk,monkeypatch):
    from app.python_models.trading_contract import TradingBoundaryError
    study=str(uuid4())
    def winner(cur,project,deck,card,symbol,strategy):
        if strategy!=SWING_BOT:
            raise TradingBoundaryError('ticker_selected_work_is_not_realized_winner')
        return dict(oneShare=True,optimizationSource=dict(studyId=study,solutionId='original'),
                    backtestWork=dict(botName='Turtle',workId=study,independentlyValidated=False),
                    costs=dict(feeBpsPerSide=5))
    monkeypatch.setattr(lifecycle,'_selected_winner',winner)
    request=dict(symbol='TEST',action='qualify',strategy=SWING_BOT,allocatedBudgetUsd=10000.,
                 exitPlan={'kind':'native_exit'})
    desk.request('quant',lifecycle.ADVANCE,{**request,'strategy':'wrong'},error=True)
    desk.request('trader',lifecycle.ADVANCE,request,error=True)
    assert not desk.request('quant',lifecycle.READ,{})['tickers']
    a=desk.request('quant',lifecycle.ADVANCE,request)
    assert a['status']=='awaiting_trader' and not a['backtestWork']['independentlyValidated']
    assert desk.request('quant',lifecycle.ADVANCE,request)['assignmentId']==a['assignmentId']
    desk.request('quant',lifecycle.ADVANCE,{**request,'allocatedBudgetUsd':2000},error=True)
    project=desk.scope[0]['project_id']
    opening=desk.broker.now+timedelta(days=1)
    clock=Record(is_open=False,next_open=opening)
    monkeypatch.setattr(desk.broker,'get_clock',lambda:clock)
    monkeypatch.setattr(lifecycle,'_daily_native_signal',lambda a,symbol,phase:phase=='entry')
    lifecycle.monitor_tickers(project)
    assert not desk.broker.submitted
    approval=dict(action='execute',symbol='TEST',assignmentId=a['assignmentId'],allocatedBudgetUsd=10000.)
    desk.request('trader',lifecycle.ADVANCE,approval)
    lifecycle.monitor_tickers(project)
    listing=desk.request('trader',lifecycle.READ,{})
    queued=listing['tickers'][0]['oneShare'][0]
    assert listing['maxPlanLossPercent']==100 and queued['assignmentId']==a['assignmentId']
    assert queued['nextOpen']==opening.isoformat() and queued['lastDecision']=='exchange_closed'
    assert not desk.broker.submitted
    clock.is_open=True
    lifecycle.monitor_tickers(project)
    assert not desk.broker.submitted
    monkeypatch.setattr(lifecycle,'_now',lambda:opening)
    lifecycle.monitor_tickers(project)
    lifecycle.monitor_tickers(project)
    sent=desk.request('trader',lifecycle.READ,{'symbol':'TEST'})['assignments'][-1]
    assert len(desk.broker.submitted)==1 and sent['entryOrder']['quantity']==1
    assert 'nextOpen' not in sent and sent.get('lastDecision')!='exchange_closed'


def test_one_share_requires_exact_trader_release_and_native_signal_then_exits(desk,monkeypatch):
    desk.request('quant',lifecycle.ADD,mandate())
    monkeypatch.setattr(lifecycle,'_single_share_validation',lambda *args:dict(
        oneShare=True,optimizationSource={'solutionId':'frozen'},costs={'feeBpsPerSide':5}))
    ready={'entry':False,'exit':False}
    monkeypatch.setattr(lifecycle,'_daily_native_signal',lambda a,symbol,phase:ready[phase])
    request=dict(symbol='TEST',action='qualify',strategy=SWING_BOT,qualificationRunId=str(uuid4()),
                 solutionId='frozen',allocatedBudgetUsd=10000.,exitPlan={'kind':'native_exit'})
    first=desk.request('quant',lifecycle.ADVANCE,request)
    a=first['assignments'][-1]
    assert a['status']=='awaiting_trader' and a['quantity']==1
    assert first['assignments'][0]['status']=='withdrawn'
    assert desk.request('quant',lifecycle.ADVANCE,request)['assignments'][-1]['assignmentId']==a['assignmentId']
    desk.request('trader',lifecycle.ADVANCE,dict(action='execute',symbol='TEST'))
    assert not desk.broker.submitted
    approve=dict(symbol='TEST',assignmentId=a['assignmentId'],action='execute',allocatedBudgetUsd=10000.)
    desk.request('quant',lifecycle.ADVANCE,approve,error=True)
    desk.request('trader',lifecycle.ADVANCE,{**approve,'allocatedBudgetUsd':9999.},error=True)
    assert desk.request('trader',lifecycle.ADVANCE,approve)['assignments'][-1]['status']=='waiting_for_entry'
    assert not desk.broker.submitted
    ready['entry']=True
    sent=desk.request('trader',lifecycle.ADVANCE,approve)['assignments'][-1]
    assert sent['entryOrder']['quantity']==1 and len(desk.broker.submitted)==1
    desk.request('trader',lifecycle.ADVANCE,approve)
    assert len(desk.broker.submitted)==1
    desk.broker.fill(sent['entryOrder']['clientOrderId'],1,100.)
    ready['exit']=True
    closed=desk.request('trader',lifecycle.ADVANCE,approve)['assignments'][-1]
    assert closed['exitOrders'][0]['quantity']==1 and len(desk.broker.submitted)==2
    desk.broker.fill(closed['exitOrders'][0]['clientOrderId'],1,101.)
    done=desk.request('trader',lifecycle.ADVANCE,{**approve,'action':'reconcile'})['assignments'][-1]
    assert done['status']=='closed' and not done['openQuantity']


def test_concurrent_ticker_submission_project_grant_and_durable_readback(desk):
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda _: desk.request('quant', lifecycle.ADD, mandate()), range(3)))
    assert len({row['tickerId'] for row in rows}) == 1
    assert all(len(row['assignments']) == 1 for row in rows)
    assert len({row['assignments'][0]['assignmentId'] for row in rows}) == 1
    assert not desk.broker.submitted
    reopened = desk.request('analyst', lifecycle.READ, {'symbol':'TEST'})
    listed = desk.request('trader', lifecycle.READ, {})
    assert listed['tickers'][0]['tickerId'] == reopened['tickerId'] == rows[0]['tickerId']
    assert reopened['assignments'][0]['filledQuantity'] == 0
    assert reopened['holdings']['brokerShares'] == 0
    denied = desk.request('analyst', lifecycle.ADVANCE, {'symbol':'TEST', 'action':'execute'}, error=True)
    assert 'grant' in denied['error']
    conflict = desk.request('quant', lifecycle.ADD, {**mandate(), 'direction':'short'}, error=True)
    assert 'conflict' in conflict['error']


def test_bearish_mandate_never_receives_an_initializer_buy(desk):
    result = desk.request('analyst', lifecycle.ADD, mandate('OIL', 'bearish_only'))
    assert result['direction'] == 'bearish_only'
    assert all(a['strategy'] != 'initializer' for a in result['assignments'])
    assert not desk.broker.submitted


def selected(view, assignment_id):
    return next(a for a in view['assignments'] if a['assignmentId'] == assignment_id)


def advance(desk, action, assignment_id, *, symbol='TEST'):
    return desk.request('trader', lifecycle.ADVANCE, dict(symbol=symbol, action=action, assignmentId=assignment_id))


def fund_starter(desk,budget=100,**plan):
    return desk.request('quant',lifecycle.ADVANCE,dict(symbol='TEST',action='qualify',strategy='initializer',
        allocatedBudgetUsd=budget,exitPlan={'kind':'ticker_exit',**plan}))


def retained_swing(desk, strategy=SWING_BOT, *, optimized=True, holdout_pnl=10., forward_efficiency=.01):
    """Published fixture holdout, historical control, forecast vintage and path receipt share real scoped tables."""
    from app.python_models.trading_forward_scenarios import native_optimizer_solutions
    project = desk.scope[0]['project_id']
    run_id,study_id,historical,forecast_id=(str(uuid4()) for _ in range(4))
    solution=uuid4().hex
    opened='2026-10-01T14:00:00+00:00'
    validated='2026-10-30T20:00:00+00:00'
    published='2026-11-02T13:00:00+00:00'
    issued='2026-11-03T14:00:00+00:00'
    native=dict(bot=strategy,engine=strategy,timeframe='1Day',side='long',settings={'system':2,'atrLength':14},allocation=20.)
    holdout=dict(id=solution,phase='validation',status='completed',genome={'id':solution,'strategy':native},
                 clock={'start':opened,'end':validated},metrics={'avg_commitment':100.},positions=[{'pnl':holdout_pnl}])
    plan=dict(format='quant.count-study.v1',definition=dict(ticker='TEST',periodMode='bot_only',
              evolution={'validationStart':'2026-10-01'}),search={'frozen':[solution]})
    with psycopg.connect(**desk.scope[1],autocommit=True,row_factory=dict_row) as db:
        revision=db.execute("SELECT current_revision_id FROM ag_catalog.agent_cards WHERE project_id=%s AND deck_id='deck' AND card_id='quant'",
                            (project,)).fetchone()['current_revision_id']
        def retain(identifier,mode,provenance,result,events,finish):
            producer=execution('quant-analyst') if mode=='local_backtest' else {'runtime':'workbench','ownerUserId':'fixture-owner'}
            db.execute('''INSERT INTO ag_catalog.trading_lifecycle_runs
                (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,mode,status,
                 symbols,source_execution,data_provenance,snapshot,lifecycle_events,started_at,finished_at)
                VALUES (%s,%s,'deck','quant',%s,%s,%s,'completed',%s,%s,%s,%s,%s,%s,%s)''',
                (identifier,project,revision,identifier,mode,Jsonb(['TEST']),Jsonb(producer),Jsonb(provenance),
                 Jsonb({'request':{'fixture':True},'result':result}),Jsonb(events),opened,finish))
        reference=dict(bot=strategy,symbols=['TEST'],brokerOrdersSubmitted=False,fills=[{'kind':'fixture_native_fill'}],
                       metrics={'netProfit':holdout_pnl},historicalPerformance={'lossAdjustedEfficiency':holdout_pnl/1000})
        retain(historical,'local_backtest',{'fixture':True},reference,[],published)
        if optimized:
            retain(study_id,'workbench',plan,{},[holdout],published)
        db.execute('''INSERT INTO ag_catalog.trading_forecasts
                   (forecast_id,project_id,deck_id,card_id,card_revision_id,payload,created_at)
                   VALUES (%s,%s,'deck','quant',%s,%s,%s)''', (forecast_id,project,revision,Jsonb(dict(
                   forecastId=forecast_id,status='complete',component='kronos-mini.ohlc',issuedAt=issued,
                   cutoff=published,marketData={'symbol':'TEST','timeframe':'1Day','feed':'fixture'})),issued))
        forward=dict(status='complete',forecastId=forecast_id,historicalBacktestId=historical,issuedAt=issued,
                     paths=[{'kind':'labeled_fixture'}],completedPaths=1,expectedNetProfit=1.,expectedLossUsd=.5,
                     expectedCapitalUsd=100.,lossAdjustedEfficiency=forward_efficiency)
        if optimized:
            with db.cursor() as cur:
                forward['optimizationSource']=native_optimizer_solutions(cur,project,'deck','quant','TEST',issued,
                                              study_id=study_id,solution_id=solution)[strategy]
        retain(run_id,'local_backtest',{'fixture':True},{**reference,'syntheticForward':forward},[],issued)
    return run_id


def test_initializer_acknowledgement_reconciliation_and_reopened_ownership(desk):
    entry_time=datetime.now(timezone.utc)-timedelta(minutes=15)
    desk.broker.move(entry_time,100.)
    submitted = desk.request('quant', lifecycle.ADD, mandate())
    starter = submitted['assignments'][0]['assignmentId']
    denied = desk.request('quant', lifecycle.ADVANCE, dict(symbol='TEST', action='execute', assignmentId=starter), error=True)
    assert 'requires_saved_trader' in denied['error']
    fund_starter(desk)
    first = advance(desk, 'execute', starter)
    opened = selected(first, starter)
    assert 'error' not in opened, opened.get('error')
    assert opened['quantity'] == 1 and opened['filledQuantity'] == 0 and not first['lots']
    assert opened['reservedCashUsd'] == 100 and len(desk.broker.submitted) == 1
    assert selected(advance(desk,'execute',starter), starter)['entryOrder']['orderId'] == opened['entryOrder']['orderId']
    client_id = opened['entryOrder']['clientOrderId']
    desk.broker.orders[client_id].commission=Decimal('.05')
    desk.broker.fill(client_id, 1, 100.)
    confirmed = advance(desk, 'reconcile', starter)
    assert selected(confirmed, starter)['reservedCashUsd'] == 0
    assert [(lot['quantity'],lot['assignmentId']) for lot in confirmed['lots']] == [(1,starter)]
    assert confirmed['holdings']['ownedShares'] == confirmed['holdings']['brokerShares'] == 1
    assert desk.request('analyst', lifecycle.READ, {'symbol':'TEST'})['lots'] == confirmed['lots']
    assert desk.request('quant', lifecycle.ADD, mandate())['tickerId'] == first['tickerId']
    assert len(desk.broker.submitted) == 1
    desk.broker.move(entry_time+timedelta(minutes=15),99.99)
    exit_request = desk.request('trader', lifecycle.EXIT, {'symbol':'TEST'})
    assert exit_request['status'] == 'exit_requested'
    closing = selected(advance(desk, 'close', starter), starter)
    assert closing['openQuantity'] == 1 and closing['closedQuantity'] == 0
    sell=closing['exitOrders'][0]['clientOrderId']
    desk.broker.orders[sell].commission=Decimal('.05')
    desk.broker.fill(sell, 1, 99.99)
    finished = advance(desk, 'reconcile', starter)
    assert selected(finished,starter)['status'] == 'closed' and not finished['lots']
    performance=finished['tradingPerformance']
    days=100*15/(24*60)
    assert performance['closedAssignments']==1 and performance['status']=='complete'
    assert performance['grossLosses']==pytest.approx(.11) and performance['netProfit']==pytest.approx(-.11)
    assert performance['investedDollarDays']==pytest.approx(days)
    assert performance['lossAdjustedEfficiency']==pytest.approx(-2*.11/days)


@pytest.fixture
def listed(desk, monkeypatch):
    from app.python_models import trading_market_evidence as market, ticker_option_positions as options

    now = datetime.now(timezone.utc)
    expiry = (now + timedelta(days=30)).date()
    expiry += timedelta(days=(4-expiry.weekday()) % 7)
    terms = [('put', 90, .45), ('put', 95, 1.), ('call', 105, 1.2), ('call', 110, .50)]
    contracts = []
    for right, strike, bid in terms:
        code = f'TEST{expiry:%y%m%d}{right[0].upper()}{1000*strike:08d}'
        contracts.append(dict(contract=code, rootSymbol='TEST', expiry=expiry.isoformat(), right=right,
            strike=strike, multiplier=100, style='american', latestQuoteAt=now.isoformat(), bid=bid, ask=bid+.05,
            deliverables=[dict(type='equity',symbol='TEST',amount='100',settlement_type='T+1',settlement_method='CCC')]))
        desk.broker.contracts[code] = Record(symbol=code,tradable=True,status='active',expiration_date=expiry,
            underlying_symbol='TEST',strike_price=strike,type=right,size=100)
    quotes = {row['contract']:dict(bid=row['bid'],ask=row['ask'],at=now.isoformat()) for row in contracts}
    monkeypatch.setattr(market, 'option_underlying', lambda symbol: ({'close':100.,'availableAfter':now.isoformat()}, 'fixture'))
    monkeypatch.setattr(market, 'option_chain', lambda symbol, spot, session, requested_expiry:
        dict(symbol=symbol, underlyingPrice=spot, expiry=expiry.isoformat(), contracts=contracts))
    monkeypatch.setattr(options, 'live_option_quotes', lambda symbols: {s:quotes[s] for s in symbols})
    return contracts


def qualify(desk, strategy, dollars, *, run_id=None, legs=None, forecast_id=None, maximum_blocks=None):
    args = dict(symbol='TEST', action='qualify', strategy=strategy, allocatedBudgetUsd=dollars,
                exitPlan={'kind':'ticker_exit'})
    if run_id:
        args['qualificationRunId'] = run_id
    if maximum_blocks is not None:
        args['maximumBlocks']=maximum_blocks
    if legs:
        args['optionSnapshot'] = {'expiry':legs[0][0]['expiry'], 'legs':[
            {'contract':row['contract'], 'side':side, 'quantity':1} for row,side in legs]}
    if forecast_id:
        args['optionSnapshot']['forecastId'] = forecast_id
    result = desk.request('quant', lifecycle.ADVANCE, args)
    return next(a['assignmentId'] for a in result['assignments'] if a['strategy'] == strategy
                and (not run_id or a['qualificationRunId'] == run_id)
                and (not legs or {leg['contract'] for leg in a['optionReview']['legs']}=={r['contract'] for r,_ in legs}))


@pytest.mark.parametrize('shares', [100, 200])
def test_paper_swing_lots_guard_covered_calls_until_broker_expiry(desk, listed, shares, monkeypatch):
    desk.request('quant', lifecycle.ADD, mandate())
    swing = qualify(desk, SWING_BOT, shares*100, run_id=retained_swing(desk),maximum_blocks=2 if shares==200 else None)
    stock = selected(advance(desk, 'execute', swing), swing)
    assert 'error' not in stock, stock.get('error')
    assert stock['quantity'] == shares and stock['filledQuantity'] == 0
    desk.broker.fill(stock['entryOrder']['clientOrderId'], shares, 100.)
    filled = advance(desk, 'reconcile', swing)
    assert [(lot['assignmentId'],lot['quantity']) for lot in filled['lots']] == [(swing,shares)]
    covered = qualify(desk, 'covered_call', shares*100, legs=[(listed[2],'sell')])
    submitted = advance(desk, 'execute', covered)
    call_position = selected(submitted, covered)
    assert 'error' not in call_position, call_position
    assert call_position['quantity'] == shares//100 and call_position['reservedShares'] == shares
    assert submitted['holdings']['availableShares'] == 0
    client_id = call_position['entryOrder']['clientOrderId']
    desk.broker.fill(client_id, shares//100, listed[2]['bid'])
    reconciled = advance(desk, 'reconcile', covered)
    assert selected(reconciled,covered)['openQuantity'] == shares//100
    second = qualify(desk, 'collar', 400, legs=[(listed[1],'buy'),(listed[3],'sell')])
    competing = selected(advance(desk, 'execute', second),second)
    assert competing['filledQuantity'] == 0 and competing['entryOrder'] is None
    assert 'coverage' in competing['error']
    rotated = advance(desk, 'close', swing)
    source = selected(rotated,swing)
    assert not source['exitOrders'] and source['closedQuantity'] == 0
    assert source['retainedCoreHandoffQuantity'] == 100 and source['openQuantity'] == shares-100
    retained = selected(rotated,source['retainedCoreAssignmentId'])
    assert retained['strategy']=='retained_core' and retained['openQuantity']==100
    assert retained['stockTransfer']['entryOrderId']==stock['entryOrder']['orderId']
    covered_lots=selected(rotated,covered)['coveredLots']
    assert sum(lot['quantity'] for lot in covered_lots)==shares
    assert any(lot['lotId']==retained['assignmentId'] and lot['quantity']==100 for lot in covered_lots)
    if shares==200:
        assert source['error'] == 'ticker_stock_exit_would_break_option_coverage'
    assert desk.broker.positions['TEST'] == shares

    expiry_observation = datetime.fromisoformat(listed[2]['expiry'] + 'T15:00:00+00:00')+timedelta(days=3)
    desk.broker.move(expiry_observation,100.)
    monkeypatch.setattr(lifecycle, '_now', lambda: expiry_observation)
    desk.broker.activities.append(dict(status='executed', activity_type='OPEXP', id='fixture-expiry',
        symbol=listed[2]['contract'],qty=str(shares//100),date=listed[2]['expiry']))
    desk.broker.positions[listed[2]['contract']] = 0
    expired = advance(desk, 'reconcile', covered)
    assert selected(expired,covered)['status'] == 'closed' and expired['holdings']['reservedShares'] == 0
    assert expired['holdings']['designatedCoreShares'] == 100
    assert expired['holdings']['discretionarySellableShares'] == shares-100
    discretionary = selected(advance(desk,'close',swing),swing)
    if shares == 100:
        assert not discretionary['exitOrders'] and discretionary['openQuantity'] == 0
    else:
        assert discretionary['exitOrders'][-1]['quantity'] == shares-100
        desk.broker.fill(discretionary['exitOrders'][-1]['clientOrderId'],shares-100,99.99)
        assert selected(advance(desk,'reconcile',swing),swing)['openQuantity'] == 0
    desk.request('trader', lifecycle.EXIT, {'symbol':'TEST'})
    retained_id=retained['assignmentId']
    planned = selected(advance(desk,'close',retained_id),retained_id)
    assert planned['exitOrders'][-1]['quantity'] == 100
    desk.broker.fill(planned['exitOrders'][-1]['clientOrderId'], 100, 99.99)
    assert selected(advance(desk,'reconcile',retained_id),retained_id)['status'] == 'closed'


def test_secured_put_keeps_cash_until_confirmed_stock_delivery_and_never_counts_replay_twice(desk, listed):
    desk.request('quant', lifecycle.ADD, mandate())
    strike = listed[1]['strike']
    put = qualify(desk, 'cash_secured_put', strike*100, legs=[(listed[1],'sell')],maximum_blocks=2)
    prepared = selected(advance(desk, 'execute', put),put)
    assert 'error' not in prepared, prepared.get('error')
    assert prepared['quantity'] == 1 and prepared['reservedCashUsd'] == strike*100 and not prepared['reservedShares']
    desk.broker.fill(prepared['entryOrder']['clientOrderId'],1,listed[1]['bid'])
    date = datetime.now(timezone.utc).date().isoformat()
    desk.broker.activities.append(dict(status='executed',activity_type='OPASN',id='fixture-assignment',
        symbol=listed[1]['contract'],qty='1',date=date))
    unmatched = advance(desk,'reconcile',put)
    assert not unmatched['lots'] and selected(unmatched,put)['reservedCashUsd'] == strike*100
    desk.broker.activities.append(dict(status='executed',activity_type='OPTRD',id='fixture-delivery',
        symbol='TEST',qty='100',price=str(strike),date=date))
    desk.broker.positions[listed[1]['contract']] = 0
    desk.broker.positions['TEST'] = 100
    desk.broker.cash -= Decimal(str(strike*100))
    resolved = advance(desk,'reconcile',put)
    assert selected(resolved,put)['status'] == 'closed' and selected(resolved,put)['reservedCashUsd'] == 0
    assert [(lot['quantity'],lot['sourceActivityId']) for lot in resolved['lots']] == [(100,'fixture-delivery')]
    order_count=len(desk.broker.submitted)
    transferred=resolved['lots'][0]['assignmentId']
    assert selected(advance(desk,'execute',transferred),transferred)['openQuantity']==100
    assert len(desk.broker.submitted)==order_count
    assert advance(desk,'reconcile',put)['lots'] == resolved['lots']
    lot_id = resolved['lots'][0]['assignmentId']
    desk.request('trader', lifecycle.EXIT, {'symbol':'TEST'})
    closing = selected(advance(desk,'close',lot_id),lot_id)
    assert closing['exitOrders'][0]['quantity'] == 100
    desk.broker.fill(closing['exitOrders'][0]['clientOrderId'],100,99.99)
    assert not advance(desk,'reconcile',lot_id)['lots']


def test_iron_condor_reserves_its_own_width_less_credit_with_zero_stock(desk, listed, monkeypatch):
    from app.python_models import option_vintages, trading_forecast_store
    strict_desk(desk)
    desk.request('quant', lifecycle.ADD, mandate())
    legs = list(zip(listed, ('buy','sell','sell','buy'), strict=True))
    credit = listed[1]['bid'] + listed[2]['bid'] - listed[0]['ask'] - listed[3]['ask']
    loss = round((5-credit)*100,2)
    rejection=desk.request('quant',lifecycle.ADVANCE,dict(symbol='TEST',action='qualify',strategy='count_condor',
        allocatedBudgetUsd=loss,exitPlan={'kind':'ticker_exit'},optionSnapshot={'expiry':listed[0]['expiry']}),error=True)
    assert 'qualified_forecast_range' in rejection['error']
    forecast_id=str(uuid4())
    def fixture_forecast(project,deck,card,identifier):
        assert (project,deck,card,identifier)==(desk.scope[0]['project_id'],'deck','quant',forecast_id)
        return {'forecastId':forecast_id,'marketData':{'symbol':'TEST'}}
    expiry=datetime.fromisoformat(listed[0]['expiry']).date()
    targets=[]
    for lead,day in enumerate([expiry-timedelta(days=1),expiry],1):
        target=dict(lead=lead,date=day.isoformat(),calibratedOrigins=1,p10=96.,p90=104.,median=100.,outerHigh=103.,
            outerLow=97.,dispersion=2.,effectiveOrigins=1,unweighted=[96.,104.],empirical=None,persistence=None,
            realizedMove=None,origins=[dict(origin='fixture-vintage',weight=1.,samples=[
                dict(sample=0,high=103.,low=97.,close=101.),dict(sample=1,high=102.,low=98.,close=99.)])])
        targets.append(target)
    monkeypatch.setattr(trading_forecast_store,'read_forecasts',fixture_forecast)
    monkeypatch.setattr(option_vintages,'attach_saved_cloud',lambda *args:{'targets':targets,
                        'calibration':'labeled retained-vintage fixture','trainingSessions':64})
    condor = qualify(desk, 'count_condor', loss*50, legs=legs,forecast_id=forecast_id)
    pending = advance(desk,'execute',condor)
    position = selected(pending,condor)
    assert 'error' not in position, position
    assert position['quantity'] == 1 and pending['holdings']['brokerShares'] == 0
    assert position['optionReview']['rangeEvidence']['completePaths'] == 2
    assert position['reservedShares'] == 0 and position['reservedCashUsd'] == pytest.approx(loss)
    assert position['riskAdmission']['permittedLossUsd']==pytest.approx(loss)
    assert position['riskAdmission']['maximumQuantityByRisk']==1
    assert pending['holdings']['accountCommittedUsd']==pytest.approx(loss)
    desk.broker.fill(position['entryOrder']['clientOrderId'],1,credit)
    readback=advance(desk,'reconcile',condor)
    held = selected(readback,condor)
    assert held['reservedCashUsd'] == pytest.approx(loss) and held['openQuantity'] == 1
    assert readback['holdings']['accountCommittedUsd']==pytest.approx(loss)


def test_single_share_overlaps_the_designated_block_and_surplus_releases(desk):
    initial = desk.request('quant',lifecycle.ADD,mandate())['assignments'][0]['assignmentId']
    fund_starter(desk)
    ack = selected(advance(desk,'execute',initial),initial)
    desk.broker.fill(ack['entryOrder']['clientOrderId'],1,100.)
    baseline = advance(desk,'reconcile',initial)['holdings']
    assert baseline['minimumCoreShares'] == baseline['designatedCoreShares'] == 1
    desk.broker.positions['TEST'] = 100
    external = desk.request('trader',lifecycle.READ,{'symbol':'TEST'})['holdings']
    assert external['discretionarySellableShares'] == 99
    desk.broker.positions['TEST'] = 1
    swing=qualify(desk,SWING_BOT,10_000,run_id=retained_swing(desk))
    opened=selected(advance(desk,'execute',swing),swing)
    assert opened['quantity'] == 99
    desk.broker.fill(opened['entryOrder']['clientOrderId'],99,100.)
    block=advance(desk,'reconcile',swing)
    quantities={x['lotId']:x['quantity'] for x in block['coreLots']}
    assert quantities == {initial:1, swing:99}
    assert block['holdings']['brokerShares'] == block['holdings']['designatedCoreShares'] == 100
    assert block['holdings']['discretionarySellableShares'] == 0
    desk.broker.positions['TEST'] = 120
    assert desk.request('trader',lifecycle.READ,{'symbol':'TEST'})['holdings']['discretionarySellableShares'] == 20


def test_distinct_paper_short_account_protection_reconciliation_and_conditional_reinvestment(desk, monkeypatch):
    """The pre-qualified opening & quotes are fixtures. Order lifecycle, grants and JSONB recovery are real."""
    from zoneinfo import ZoneInfo
    from app.python_models import paper_scalp, scalp_market, trading_broker_observation as brokers
    from app.python_models.trading_contract import TradingBoundaryError
    strict_desk(desk)

    desk.broker.positions['TEST']=100
    core=Record(broker=Record(api=desk.broker,is_paper=True))
    hedge_api=PaperBroker()
    hedge=Record(broker=Record(api=hedge_api,is_paper=True))
    monkeypatch.setattr(brokers,'resolve_scalp_paper_credentials',lambda:object())
    monkeypatch.setattr(brokers,'_scalp_observer',core)
    with pytest.raises(TradingBoundaryError,match='distinct_scalp_paper_account'):
        brokers.scalp_paper_observer(core)
    monkeypatch.setattr(brokers,'_scalp_observer',hedge)
    assert brokers.scalp_paper_observer(core).broker.api is hedge_api
    facts=dict(openingConviction={'qualified':True,'primarySide':1},pullbackEvidence={'qualified':True},
               scalpStatistics={'atr':1.,'levels':[],'reference':100.}, primaryValid=True)
    monkeypatch.setattr(paper_scalp,'paper_signal',lambda assignment,symbol,now:facts)
    hourly={'qualified':False,'status':'labeled failed long qualification'}
    monkeypatch.setattr(scalp_market,'midday_long_signal',lambda assignment,symbol,now:hourly)
    monkeypatch.setattr(paper_scalp,'get_market_snapshot',lambda instrument:Record(quoteObservedAt=hedge_api.now.isoformat(),
        latestQuoteBid=round(hedge_api.mark-.01,2),latestQuoteAsk=round(hedge_api.mark+.01,2)))
    monkeypatch.setattr(lifecycle,'_now',lambda:hedge_api.now)
    ny=ZoneInfo('America/New_York')
    morning=datetime(2026,11,23,10,0,tzinfo=ny)
    hedge_api.move(morning,99.70)
    ticker=desk.request('quant',lifecycle.ADD,mandate())
    assignment_id=str(uuid4())
    synthetic=dict(assignmentId=assignment_id,strategy='managed_scalp',sleeve='scalp',qualificationRunId=str(uuid4()),
        budgetUsd=3_000.,exitPlan={'kind':'fixture-short-trail'}, status='qualified',quantity=0,filledQuantity=0,
        closedQuantity=0,openQuantity=0,reservedCashUsd=0.,reservedShares=0,entryOrder=None,exitOrders=[],settlements=[],
        session=morning.date().isoformat(),qualifiedBy='quant',qualificationSource={'kind':'fixture'},side='sell')
    with psycopg.connect(**desk.scope[1],autocommit=True) as db:
        db.execute('UPDATE ag_catalog.trading_ticker_mandates SET assignments=assignments || %s WHERE ticker_id=%s',
                   (Jsonb([synthetic]), ticker['tickerId']))

    def observe(seconds,price,action='reconcile',identity=assignment_id):
        hedge_api.move(morning+timedelta(seconds=seconds),price)
        return advance(desk,action,identity)

    prepared=selected(observe(1,99.70,'execute'),assignment_id)
    assert prepared['scalpPrepared']['stage']=='opening-scalp' and not prepared['scalpOrders']
    assert prepared['filledQuantity']==0 and not hedge_api.submitted
    first=selected(observe(2,99.70),assignment_id)
    assert 'error' not in first,first
    assert first.get('scalpOrders'), {k:first.get(k) for k in ('status','lastDecision','signalEvidence','scalpState')}
    assert first['riskAdmission']['permittedLossUsd']==60 and first['riskAdmission']['plannedStressLossUsd']<=60
    assert first['riskAdmission']['maximumRealizedLossUsd'] is None
    entry=first['scalpOrders'][0]
    assert entry['side']=='sell' and entry['quantity']>1 and first['accountId']=='…'+hedge_api.account_id[-4:]
    assert not desk.broker.submitted and desk.broker.positions=={'TEST':100}
    assert first['filledQuantity']==0 and not first['transferIntents']
    hedge_api.fill(entry['clientOrderId'],1,99.69)
    first_partial=selected(observe(3,99.69),assignment_id)
    protection=[r for r in first_partial['scalpOrders'] if r['orderType']=='trailing_stop' and r['status']=='new']
    assert len(protection)==1 and protection[0]['quantity']==1
    initial_stop=float(protection[0]['stopPrice'])
    hedge_api.fill(entry['clientOrderId'],entry['quantity'],99.69)
    active=selected(observe(5,99.40),assignment_id)
    protection=[r for r in active['scalpOrders'] if r['orderType']=='trailing_stop' and r['status']=='new']
    assert len(protection)==1 and protection[0]['quantity']==entry['quantity']
    assert float(protection[0]['stopPrice']) < initial_stop
    tightened=selected(observe(8,98.30),assignment_id)
    stop=next(r for r in reversed(tightened['scalpOrders']) if r['orderType']=='trailing_stop' and r['status']=='new')
    stop_price=float(stop['stopPrice'])
    assert stop_price < 99.69
    hedge_api.fill(stop['clientOrderId'],entry['quantity']-1,stop_price)
    partially_closed=observe(10,stop_price+.01)
    assert selected(partially_closed,assignment_id)['openQuantity']==1
    assert not [x for x in partially_closed['assignments'] if x['strategy']=='scalp_reversal_long']
    hedge_api.fill(stop['clientOrderId'],entry['quantity'],stop_price)
    released=observe(11,stop_price+.01)
    long=next(x for x in released['assignments'] if x['strategy']=='scalp_reversal_long')
    assert long['accountId']=='…'+hedge_api.account_id[-4:] and long['sourceAssignmentId']==assignment_id
    assert long['budgetUsd']>0 and long['assignmentId']!=assignment_id
    retried=observe(12,stop_price+.01)
    assert [x['assignmentId'] for x in retried['assignments'] if x['strategy']=='scalp_reversal_long']==[long['assignmentId']]
    rejected=selected(observe(1801,99.90,'execute',long['assignmentId']),long['assignmentId'])
    assert not rejected.get('scalpOrders') and not rejected['filledQuantity']
    hourly.update(qualified=True,primarySide=1,session=morning.date().isoformat(),
                  observedAt=(morning+timedelta(minutes=30)).isoformat(),target=(morning+timedelta(hours=4)).isoformat(),
                  statistics={'atr':1.,'supportLevels':[]})
    long_id=long['assignmentId']
    prepared_long=selected(observe(1802,99.90,'execute',long_id),long_id)
    assert prepared_long['scalpPrepared']['quantity']*prepared_long['scalpPrepared']['limitPrice'] <= long['budgetUsd']
    entry_long=selected(observe(1803,99.90,'reconcile',long_id),long_id)['scalpOrders'][0]
    assert entry_long['side']=='buy' and entry_long['quantity']>0
    hedge_api.fill(entry_long['clientOrderId'],entry_long['quantity'],99.91)
    held=selected(observe(1810,100.10,'reconcile',long_id),long_id)
    start_stop=next(r for r in held['scalpOrders'] if r['status']=='new' and r['orderType']=='trailing_stop')
    higher=selected(observe(3600,102.,'reconcile',long_id),long_id)
    raised=next(r for r in higher['scalpOrders'] if r['status']=='new' and r['orderType']=='trailing_stop')
    assert float(raised['stopPrice'])>float(start_stop['stopPrice']) and raised['quantity']==entry_long['quantity']
    observe(12_600,102.,'reconcile',long_id)
    closing=selected(observe(12_601,102.,'reconcile',long_id),long_id)
    closing_order=next(r for r in closing['scalpOrders'] if r['orderType']=='market')
    assert closing_order['side']=='sell' and closing_order['quantity']==entry_long['quantity']
    assert closing['openQuantity']==entry_long['quantity']
    hedge_api.fill(closing_order['clientOrderId'],closing_order['quantity'],101.99)
    harvested=selected(observe(12_602,102.,'reconcile',long_id),long_id)
    assert harvested['status']=='closed' and harvested['openQuantity']==0
    assert not desk.broker.submitted and desk.broker.positions=={'TEST':100}


def test_flexible_cash_and_stock_blocks_cannot_fund_another_ticker(desk,monkeypatch):
    monkeypatch.setattr(lifecycle,'equity_quote',lambda symbol, stale_seconds:(Decimal('50'),Decimal('50')))
    desk.broker.cash=Decimal('12000')
    desk.request('quant',lifecycle.ADD,mandate())
    swing=qualify(desk,SWING_BOT,5_000,run_id=retained_swing(desk),maximum_blocks=2)
    stock=selected(advance(desk,'execute',swing),swing)
    assert stock['quantity']==100
    desk.broker.fill(stock['entryOrder']['clientOrderId'],100,50.)
    core=advance(desk,'reconcile',swing)['holdings']
    assert core['designatedCoreShares']==100 and core['flexibleBlockShares']==0
    assert core['flexibleBlockCashTargetUsd']==core['coreCashReserveTargetUsd']==5_000
    assert core['availableCashUsd']==2_000
    desk.request('quant',lifecycle.ADD,mandate('OTHER'))
    assert desk.request('trader',lifecycle.READ,{'symbol':'OTHER'})['holdings']['availableCashUsd']==2_000
    alternate=qualify(desk,SWING_BOT,5_000,run_id=retained_swing(desk),maximum_blocks=2)
    extra=selected(advance(desk,'execute',alternate),alternate)
    assert extra['quantity']==100 and extra['entryOrder'],extra
    desk.broker.fill(extra['entryOrder']['clientOrderId'],100,50.)
    combined=advance(desk,'reconcile',alternate)['holdings']
    assert combined['designatedCoreShares']==100 and combined['flexibleBlockShares']==100
    assert combined['flexibleBlockCashTargetUsd']==combined['coreCashReserveTargetUsd']==0
    assert combined['availableCashUsd']==2_000


def test_options_page_and_mcp_use_the_same_owned_lot_for_stock_option_payoffs(desk,listed,monkeypatch):
    import httpx
    from app.main import app
    from app.python_models import postgres

    monkeypatch.setattr(postgres,'connect_postgres',desk.connect)
    desk.request('quant',lifecycle.ADD,mandate())
    swing=qualify(desk,SWING_BOT,10_000,run_id=retained_swing(desk))
    stock=selected(advance(desk,'execute',swing),swing)
    desk.broker.fill(stock['entryOrder']['clientOrderId'],100,100.)
    advance(desk,'reconcile',swing)
    candidates=desk.request('trader','trading.options_candidates',{'symbol':'TEST','expiry':listed[0]['expiry']})
    assert candidates['holdings']['coverEligibleShares']==100
    by_id={row['id']:row for row in candidates['strategies']}
    assert all(by_id[k]['maximumContracts']==1 for k in ('covered-call','protective-put','collar'))

    async def scenario(strategy, legs):
        arguments=dict(projectId=desk.scope[0]['project_id'],deckId='deck',cardId='trader',underlying='TEST',
            stockStrategy=strategy,expiry=listed[0]['expiry'],spot=100.,feesPerContract=.5,legs=[dict(
                right=row['right'],side=side,strike=row['strike'],quantity=1,multiplier=100,style='american',
                contract=row['contract'],premium=row['bid' if side=='sell' else 'ask']) for row,side in legs])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://fixture.invalid') as client:
            return await client.post('/trading/options/scenarios',json=arguments)

    put,call=listed[1],listed[2]
    expected=[('covered-call',[(call,'sell')],9880.5,619.5),('protective-put',[(put,'buy')],605.5,None),
              ('collar',[(put,'buy'),(call,'sell')],486.,514.)]
    for strategy,legs,loss,gain in expected:
        response=asyncio.run(scenario(strategy,legs))
        assert response.status_code==200,response.text
        result=response.json()
        assert result['stockLeg']=={'symbol':'TEST','quantity':100,'entryPrice':100.}
        assert result['idea']['maxLoss']==pytest.approx(loss)
        assert result['idea']['maxProfit']==(pytest.approx(gain) if gain is not None else None)
    chosen=qualify(desk,'covered_call',10_000,legs=[(call,'sell')])
    assert selected(advance(desk,'execute',chosen),chosen)['reservedShares']==100
    denied=asyncio.run(scenario('covered-call',[(call,'sell')]))
    assert denied.status_code==400 and 'verified shares' in denied.json()['detail']


def test_fresh_python_rails_process_recovers_accepted_fill_and_duplicate_ticker_id(desk):
    data=mandate()
    ticker=desk.request('quant',lifecycle.ADD,data)
    assignment_id=ticker['assignments'][0]['assignmentId']
    fund_starter(desk)
    acknowledgment=selected(advance(desk,'execute',assignment_id),assignment_id)['entryOrder']
    desk.broker.fill(acknowledgment['clientOrderId'],1,100.)
    advance(desk,'reconcile',assignment_id)
    # Child receives only the disposable database. Broker observations are explicitly offline
    # across the process boundary; the retained ID/fill must still be recoverable from storage.
    params=desk.scope[1]
    assert params['dbname'].startswith('test_trading_')
    with desk.connect() as conn:
        role=conn.execute('SELECT current_user').fetchone()[0]
    env={**os.environ,'DATABASE_URL':psycopg.conninfo.make_conninfo(**params,options=f'-c role={role}'),
         'ALPACA_PAPER_ORDER_PROJECT_ID':''}
    script="""
import asyncio, json, sys
from app.python_models.trading_tool_operations import trading_add_ticker_tool, trading_ticker_status_tool
project, arguments = sys.argv[1], json.loads(sys.argv[2])
scope = dict(projectId=project, deckId='deck', _callerCardId='quant')
turn = dict(runtime='hermes', profile='quant-analyst', sessionId='restart-fixture', turnId='restart', toolCallId='retry')
retry = asyncio.run(trading_add_ticker_tool(**scope, **arguments, _sourceExecution=turn))
result = asyncio.run(trading_ticker_status_tool('TEST', **scope))
episode = result['assignments'][0]
print(json.dumps([retry['tickerId'], result['tickerId'], len(result['assignments']), episode['assignmentId'],
                  episode['entryOrder']['orderId'], episode['filledQuantity'], result['lots'][0]['quantity'],
                  result['holdings']['status']]))
"""
    child=subprocess.run([sys.executable,'-c',script,desk.scope[0]['project_id'],json.dumps(data)],env=env,
                         cwd=Path(__file__).resolve().parents[2],capture_output=True,text=True,timeout=150)
    assert child.returncode==0,child.stderr[-1800:]
    assert json.loads(child.stdout.strip().splitlines()[-1])==[
        ticker['tickerId'],ticker['tickerId'],1,assignment_id,acknowledgment['orderId'],1,1,'unavailable']
    assert len(desk.broker.submitted)==1


def test_broker_accepts_order_before_lost_acknowledgment_and_retry_recovers_the_same_fill(desk,monkeypatch):
    from app.python_models.trading_contract import TradingBoundaryError
    initial=desk.request('quant',lifecycle.ADD,mandate())['assignments'][0]['assignmentId']
    fund_starter(desk)
    submit=paper._send
    def drop_receipt_after_broker_accepts(observer,ticket,client_id,review=None):
        submit(observer,ticket,client_id,review)
        raise TradingBoundaryError('fixture_broker_acknowledgement_dropped')
    monkeypatch.setattr(paper,'_send',drop_receipt_after_broker_accepts)
    uncertain=selected(advance(desk,'execute',initial),initial)
    assert uncertain['prepared']['attempted'] and uncertain['entryOrder'] is None and uncertain['filledQuantity']==0
    assert len(desk.broker.submitted)==1
    client_id=uncertain['prepared']['clientOrderId']
    desk.broker.fill(client_id,1,100.)
    monkeypatch.setattr(paper,'_send',submit)
    recovered=advance(desk,'execute',initial)
    a=selected(recovered,initial)
    assert a['entryOrder']['orderId']==str(desk.broker.orders[client_id].id)
    assert a['filledQuantity']==1 and len(recovered['lots'])==1 and len(desk.broker.submitted)==1


@pytest.mark.parametrize(('optimized','pnl','forward'),[(False,10.,.01),(True,-4.,.01),(True,10.,-.01)])
def test_unoptimized_or_losing_swing_receipts_cannot_be_funded(desk,optimized,pnl,forward):
    desk.request('quant',lifecycle.ADD,mandate())
    run=retained_swing(desk,optimized=optimized,holdout_pnl=pnl,forward_efficiency=forward)
    denied=desk.request('quant',lifecycle.ADVANCE,dict(action='qualify',symbol='TEST',strategy=SWING_BOT,
                         allocatedBudgetUsd=10_000.,exitPlan={'kind':'native_exit'},qualificationRunId=run),error=True)
    assert 'optimization' in denied['error'] or 'efficiency' in denied['error']
    assert not desk.broker.submitted


def test_forged_optimizer_settings_fail_against_frozen_holdout(desk):
    desk.request('quant',lifecycle.ADD,mandate())
    run=retained_swing(desk)
    with psycopg.connect(**desk.scope[1],autocommit=True) as db:
        db.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET snapshot=jsonb_set(snapshot,
            '{result,syntheticForward,optimizationSource,effectiveSettings,system}','1') WHERE lifecycle_run_id=%s""",(run,))
    denied=desk.request('quant',lifecycle.ADVANCE,dict(action='qualify',symbol='TEST',strategy=SWING_BOT,
                         allocatedBudgetUsd=10_000.,exitPlan={'kind':'native_exit'},qualificationRunId=run),error=True)
    assert 'mismatch' in denied['error'] and not desk.broker.submitted


def test_one_share_plus_csp_requires_explicit_second_block_and_paid_call_uses_only_premium(desk,listed):
    starter=desk.request('quant',lifecycle.ADD,mandate())['assignments'][0]['assignmentId']
    fund_starter(desk)
    initial=selected(advance(desk,'execute',starter),starter)
    desk.broker.fill(initial['entryOrder']['clientOrderId'],1,100.)
    grounded=advance(desk,'reconcile',starter)
    assert grounded['holdings']['maximumBlocks']==1
    first=qualify(desk,'cash_secured_put',9_500,legs=[(listed[0],'sell')])
    blocked=selected(advance(desk,'execute',first),first)
    assert blocked['entryOrder'] is None and blocked['filledQuantity']==0
    second=qualify(desk,'cash_secured_put',9_500,legs=[(listed[1],'sell')],maximum_blocks=2)
    approved=advance(desk,'execute',second)
    assert approved['holdings']['maximumBlocks']==2
    assert selected(approved,second)['reservedCashUsd']==9_500 and not selected(approved,second)['reservedShares']
    assert desk.broker.positions['TEST']==1
    forecast_id=str(uuid4())
    now=datetime.now(timezone.utc)
    bullish=dict(forecastId=forecast_id,symbol='TEST',marketData={'symbol':'TEST'},evidenceMode='issued',task='direction',native={'value':[.1,.1,.8]},
                 issuedAt=(now-timedelta(minutes=5)).isoformat(),status='complete',normalized={'direction':'BUY'},
                 targetAvailability=[(now+timedelta(hours=1)).isoformat()])
    with psycopg.connect(**desk.scope[1],autocommit=True) as db:
        db.execute('''INSERT INTO ag_catalog.trading_forecasts(forecast_id,project_id,deck_id,card_id,card_revision_id,payload)
                   SELECT %s,project_id,deck_id,card_id,current_revision_id,%s FROM ag_catalog.agent_cards
                   WHERE project_id=%s AND deck_id='deck' AND card_id='quant' ''',
                   (forecast_id,Jsonb(bullish),desk.scope[0]['project_id']))
    call=qualify(desk,'long_call',130.,legs=[(listed[2],'buy')],forecast_id=forecast_id)
    purchased=selected(advance(desk,'execute',call),call)
    assert purchased['entryOrder']['side']=='buy' and purchased['reservedShares']==0
    assert purchased['reservedCashUsd']==pytest.approx(100*listed[2]['ask'])


def test_overnight_retains_qualified_native_swing_but_closes_released_uncovered_surplus(desk,monkeypatch):
    close=datetime(2026,12,11,21,0,tzinfo=timezone.utc)
    desk.broker.session_close=close
    desk.broker.move(close-timedelta(hours=4),100.)
    monkeypatch.setattr(lifecycle,'_now',lambda:desk.broker.now)
    initial=desk.request('quant',lifecycle.ADD,mandate())['assignments'][0]['assignmentId']
    fund_starter(desk)
    starter=selected(advance(desk,'execute',initial),initial)
    desk.broker.fill(starter['entryOrder']['clientOrderId'],1,100.)
    advance(desk,'reconcile',initial)
    swing=qualify(desk,SWING_BOT,10_000,run_id=retained_swing(desk))
    bought=selected(advance(desk,'execute',swing),swing)
    assert bought['quantity']==99 and bought['optimizationSource']['historicalLossAdjustedEfficiency']>0
    desk.broker.fill(bought['entryOrder']['clientOrderId'],99,100.)
    held=advance(desk,'reconcile',swing)
    assert held['holdings']['brokerShares']==100
    desk.broker.move(close-timedelta(minutes=20),100.)
    overnight=advance(desk,'reconcile',swing)
    assert overnight['overnightRetention'] and not selected(overnight,swing)['exitOrders']
    # The approved swing carries 99 shares. Ending its assignment releases the 99
    # for a real discretionary sell; tracking retains the starter share.
    exiting=advance(desk,'close',swing)
    finished=selected(exiting,swing)
    owner=finished.get('retainedCoreAssignmentId') or swing
    offered=selected(advance(desk,'reconcile',owner),owner)
    assert offered['exitOrders'][-1]['quantity']==99 and desk.broker.positions['TEST']==100
    desk.broker.fill(offered['exitOrders'][-1]['clientOrderId'],99,99.99)
    final=advance(desk,'reconcile',owner)
    assert final['holdings']['ownedShares']==final['holdings']['brokerShares']==1
    assert final['lots'][0]['assignmentId']==initial


def strict_desk(desk):
    with psycopg.connect(**desk.scope[1],autocommit=True) as db:
        db.execute("""UPDATE ag_catalog.agent_card_revisions SET runtime_extension_config=jsonb_set(
               runtime_extension_config,'{configuration,trading,maxPlanLossPercent}','2') WHERE revision_id=%s""",(desk.scope[2],))


def test_two_percent_unbudgeted_and_cost_adjusted_starter_and_risk_reducing_exit(desk):
    strict_desk(desk)
    opened=desk.request('quant',lifecycle.ADD,mandate())
    starter=opened['assignments'][0]['assignmentId']
    pending=selected(advance(desk,'execute',starter),starter)
    assert pending['status']=='awaiting_budget' and pending['riskAdmission']['reason']=='trading_explicit_assignment_budget_required'
    assert not desk.broker.submitted
    with psycopg.connect(**desk.scope[1],autocommit=True) as db:
        db.execute("""UPDATE ag_catalog.agent_card_revisions SET runtime_extension_config=
            runtime_extension_config #- '{configuration,trading,strategyParameters,equity_fee_bps}' WHERE revision_id=%s""",(desk.scope[2],))
    fund_starter(desk,5100)
    unidentified=selected(advance(desk,'execute',starter),starter)
    assert unidentified['error']=='ticker_stock_fee_assumption_required' and not desk.broker.submitted
    fund_starter(desk,5000,feeBpsPerSide=10,stopPrice=99)
    denied=selected(advance(desk,'execute',starter),starter)
    assert not desk.broker.submitted and denied['error']=='ticker_assignment_loss_exceeds_limit'
    risk=denied['riskAdmission']
    assert risk['permittedLossUsd']==100 and risk['requestedStressLossUsd']==pytest.approx(100.20)
    assert risk['plannedAtStopPerShareUsd']==pytest.approx(1.20)
    fund_starter(desk,5100,feeBpsPerSide=10,stopPrice=99)
    accepted=selected(advance(desk,'execute',starter),starter)
    assert accepted['quantity']==1 and accepted['riskAdmission']['permittedLossUsd']==102
    desk.broker.fill(accepted['entryOrder']['clientOrderId'],1,100)
    advance(desk,'reconcile',starter)
    with psycopg.connect(**desk.scope[1],autocommit=True) as db:
        db.execute("""UPDATE ag_catalog.agent_card_revisions SET runtime_extension_config=jsonb_set(
                  runtime_extension_config,'{configuration,trading,paperBudgetUsd}','1') WHERE revision_id=%s""",(desk.scope[2],))
    desk.request('trader',lifecycle.EXIT,{'symbol':'TEST'})
    reduction=selected(advance(desk,'close',starter),starter)
    assert reduction['exitOrders'][-1]['side']=='sell' and reduction['exitOrders'][-1]['quantity']==1


def test_two_percent_rejects_unhedged_100_share_block_and_cash_secured_put(desk,listed):
    strict_desk(desk)
    desk.request('quant',lifecycle.ADD,mandate())
    swing=qualify(desk,SWING_BOT,10_000,run_id=retained_swing(desk))
    rejected=selected(advance(desk,'execute',swing),swing)
    assert rejected['riskAdmission']['permittedLossUsd']==200
    assert rejected['riskAdmission']['maximumQuantityByRisk']==2 and not desk.broker.submitted
    option=qualify(desk,'cash_secured_put',9_500,legs=[(listed[1],'sell')],maximum_blocks=2)
    declined=selected(advance(desk,'execute',option),option)
    expected=(listed[1]['strike']-listed[1]['bid'])*100
    assert declined['riskAdmission']['maximumExpiryLossPerPackageUsd']==pytest.approx(expected)
    assert declined['riskAdmission']['status']=='blocked' and declined['riskAdmission']['permittedLossUsd']==190
    assert not declined['reservedCashUsd'] and not desk.broker.submitted


def test_main_account_combines_actual_external_equity_and_working_openings(desk):
    strict_desk(desk)
    desk.broker.cash=Decimal(250_000)
    desk.broker.positions['EXTERNAL']=999
    desk.broker.transmit(None,paper.Ticket('ANOTHER',1,'buy',Decimal(100)),'existing-pending')
    starter=desk.request('quant',lifecycle.ADD,mandate())['assignments'][0]['assignmentId']
    fund_starter(desk,5100)
    denied=selected(advance(desk,'execute',starter),starter)
    assert denied['accountCapital']=={'accountCeilingUsd':100_000,'accountCommittedUsd':100_000,'accountHeadroomUsd':0}
    assert len(desk.broker.submitted)==1 and denied['entryOrder'] is None
    desk.broker.cancel_order_by_id(desk.broker.orders['existing-pending'].id)
    accepted=selected(advance(desk,'execute',starter),starter)
    assert accepted['accountCapital']['accountHeadroomUsd']==100 and len(desk.broker.submitted)==2


def test_second_scalp_cannot_spend_first_tickers_ten_thousand_dollar_sleeve(desk,monkeypatch):
    from app.python_models import trading_broker_observation as brokers
    strict_desk(desk)
    first=desk.request('quant',lifecycle.ADD,mandate())['tickerId']
    second=desk.request('quant',lifecycle.ADD,mandate('SECOND'))['tickerId']
    hedge=PaperBroker()
    monkeypatch.setattr(brokers,'scalp_paper_observer',lambda _:Record(broker=Record(api=hedge,is_paper=True)))
    a=lifecycle._assignment(first,'managed_scalp','scalp','fixture',10_000,{'kind':'fixture_protection'})
    b=lifecycle._assignment(second,'managed_scalp','scalp','fixture',10_000,{'kind':'fixture_protection'})
    hedge.transmit(None,paper.Ticket('TEST',38,'sell',Decimal(100)),'first-short')
    hedge.fill('first-short',33,100)
    a.update(status='open',accountId=hedge.account_id,openQuantity=33,filledQuantity=33,side='sell',executionSide=-1,
             averageFillPrice=100,restrictedShortProceedsUsd=3300,reservedCashUsd=13300,
             scalpOrders=[{'stage':'opening-scalp','clientOrderId':'first-short'}])
    b.update(status='qualified',side='sell')
    with psycopg.connect(**desk.scope[1],autocommit=True) as db:
        for ticker,assignment in ((first,a),(second,b)):
            db.execute('UPDATE ag_catalog.trading_ticker_mandates SET assignments=assignments || %s WHERE ticker_id=%s',(Jsonb([assignment]),ticker))
    with desk.connect() as db,db.cursor(row_factory=dict_row) as cur:
        view=lifecycle.available_paper_cash(cur,hedge,project=desk.scope[0]['project_id'],account_ceiling=10_000,detail=True)
        assert view['accountCommittedUsd']==10_000 and view['accountHeadroomUsd']==0
        same=lifecycle.available_paper_cash(cur,hedge,project=desk.scope[0]['project_id'],
                    exclude_assignment=a['assignmentId'],account_ceiling=10_000,detail=True)
        assert same['accountCommittedUsd']==3800 and same['accountHeadroomUsd']==6200
    blocked=selected(advance(desk,'execute',b['assignmentId'],symbol='SECOND'),b['assignmentId'])
    assert blocked['error']=='ticker_paper_account_capital_or_cash_limit' and len(hedge.submitted)==1
    assert not desk.broker.submitted


def test_expiry_risk_uses_verified_legs_and_underlying_without_duplicating_collateral():
    from app.python_models.ticker_option_positions import expiry_loss_per_package
    def leg(right,strike,side):
        return dict(right=right,strike=strike,side=side,quantity=1,deliverableShares=100)
    put=leg('put',98,'buy')
    call=leg('call',105,'sell')
    price=Decimal
    assert expiry_loss_per_package([call],price('-1'),100,100)==9900
    assert expiry_loss_per_package([put],price('1'),100,100)==300
    assert expiry_loss_per_package([put,call],price('0.25'),100,100)==225
    assert expiry_loss_per_package([leg('put',95,'sell')],price('-1'),0)==9400
    condor=[leg('put',90,'buy'),leg('put',95,'sell'),leg('call',105,'sell'),leg('call',110,'buy')]
    assert expiry_loss_per_package(condor,price('-2'),0)==300
    assert expiry_loss_per_package([leg('call',105,'buy')],price('1.23'),0)==123


def test_quant_can_rebudget_a_declined_paid_put_before_its_first_order(desk,listed):
    strict_desk(desk)
    desk.request('quant',lifecycle.ADD,mandate(direction='bearish_only'))
    terms=dict(feesPerContract=.65,kind='ticker_exit')
    snapshot=dict(expiry=listed[1]['expiry'],legs=[dict(contract=listed[1]['contract'],side='buy',quantity=1)])
    ask=Decimal(str(listed[1]['ask']))
    per_contract=100*ask+Decimal('1.30')
    inputs=dict(symbol='TEST',action='qualify',strategy='bear_put',exitPlan=terms,optionSnapshot=snapshot)
    first=desk.request('quant',lifecycle.ADVANCE,dict(inputs,allocatedBudgetUsd=float(per_contract*49)))
    assignment=first['assignments'][0]['assignmentId']
    denied=selected(advance(desk,'execute',assignment),assignment)
    assert denied['status']=='risk_blocked' and not desk.broker.submitted
    retried=desk.request('quant',lifecycle.ADVANCE,dict(inputs,allocatedBudgetUsd=float(per_contract*50)))
    assert len(retried['assignments'])==1 and retried['assignments'][0]['assignmentId']==assignment
    funded=selected(advance(desk,'execute',assignment),assignment)
    assert funded['quantity']==1 and funded['entryOrder'] and len(desk.broker.submitted)==1
    risk=funded['riskAdmission']
    assert risk['maximumExpiryLossPerPackageUsd']==float(100*ask)
    assert risk['plannedStressLossUsd']==risk['permittedLossUsd']==float(per_contract)
    assert funded['priorRiskDecisions'][0]['reason']=='ticker_assignment_loss_exceeds_limit'
