# Entity: Trading
# Relationship: Exercises authorized paper order transport, stable broker identity, and position reconciliation with isolated broker responses.

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as Record
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alpaca.common.exceptions import APIError
from lumibot.brokers import Alpaca
from lumibot.entities import Asset, Order

from app.python_models import trading_paper_orders as paper


def test_harvest_counts_only_attributed_filled_adds_after_partial_close():
    now=datetime.now(timezone.utc)
    def fill(identity,qty,price):
        return Record(id=identity,filled_qty=str(qty),filled_avg_price=str(price),filled_at=now)
    events=[dict(kind='broker_order_acknowledged',action='add',order={'orderId':'count'}),
            dict(kind='forecast_management_evidence',action='add',forecastEvidence=[{'directionalCount':1}])]
    entries=[fill('open',100,50),fill('native',30,52),fill('count',10,55)]
    assert paper._count_inventory(events,entries,[fill('close',4,57)])==(6,330)
    assert paper._count_inventory(events,entries,[fill('close',15,57)])==(0,0)
    assert paper._count_inventory([],entries,[])==(0,0)


def test_harvest_contact_is_scoped_to_execution_cutoff_and_matching_fills():
    import json
    cursor=Mock()
    f=Record(id='owned',filled_qty='3')
    reading=dict(structuralAsOf='2026-11-27T17:45:00Z',quoteObservedAt='2026-11-27T17:45:04Z',
                 observedExtreme=103,boundary=102,quantity=3,zones={'upper':{'harvestEntry':102}},
                 atr=4,estimatedNetAtDecision=9)
    def save():
        paper._retain_harvest_contact(cursor,'project','deck','card','execution',reading,[f],[])
        sql,(record,*scope,identity)=cursor.execute.call_args.args
        assert scope==['project','deck','card','execution']
        assert "mode='broker_paper'" in sql and "status='running'" in sql and 'NOT lifecycle_events @>' in sql
        return json.loads(record)[0],json.loads(identity)[0]
    first,key=save()
    reading.update(observedExtreme=104,quoteObservedAt='2026-11-27T17:46:00Z')
    assert save()[1]==key and first['boundary']==102 and first['observedExtreme']==103
    f.filled_qty='4'
    assert save()[1]!=key
    reading.update(structuralAsOf='2026-11-27T17:50:00Z')
    assert save()[1]['cutoff']!=key['cutoff']


def test_paper_harvest_observes_bid_and_ask_only_within_quote_policy(monkeypatch):
    from app.python_models import alpaca_market_data, forecast_workbench
    from app.python_models import count_harvest
    now=datetime.now(timezone.utc).replace(hour=15,minute=30,second=0,microsecond=0)
    rows=[dict(availableAfter=now.isoformat())]
    monkeypatch.setattr(forecast_workbench,'series',lambda *a,**kw:dict(rows=rows))
    monkeypatch.setattr(count_harvest,'market_memory',lambda *a:dict(status='available',cutoff=now.isoformat(),
        regions=[dict(id='upper-harvest',harvestEntryBoundary=101),dict(id='lower-harvest',harvestEntryBoundary=98)]))
    quote=Record(latestQuoteBid=101.,latestQuoteAsk=102.,quoteObservedAt=datetime.now(timezone.utc).isoformat())
    monkeypatch.setattr(alpaca_market_data,'get_market_snapshot',lambda *a:quote)
    def check(side):return paper._paper_harvest('SPY',side,Decimal(3),Decimal(300),{'staleDataSeconds':30},now)
    assert check(1)['action']=='REDUCE' and check(1)['quantity']==3
    assert not check(-1)['triggered']
    quote.latestQuoteBid,quote.latestQuoteAsk=97,98
    assert check(-1)['triggered']
    quote.quoteObservedAt=(datetime.now(timezone.utc)-timedelta(minutes=3)).isoformat()
    assert not check(-1)['triggered']
from app.python_models.trading_contract import TradingBoundaryError


PLAN = "00000000-0000-4000-8000-000000000001"
LEGS = ("RKLB261218C00045000", "RKLB261218C00050000")


def test_native_add_uses_matching_candle_and_signed_adjustment():
    from app.python_models.trade_count import COUNT_PROJECTION

    at='2026-02-27T21:00:00+00:00'
    for count,shares in ((-.5,4),(0,8),(.75,14),(-1.5,0)):
        evidence=[dict(cutoff=at,countProjection=COUNT_PROJECTION,investmentCount=count)]
        assert paper._native_pyramid_sizing(8,evidence,at,100)['quantity']==shares
        assert paper._native_pyramid_sizing(8,evidence,'2026-03-02T21:00:00+00:00',100)['quantity']==8


def test_stale_quant_grant_cannot_open_a_broker_order(monkeypatch):
    cursor=Mock()
    connection=Mock()
    connection.cursor.return_value=nullcontext(cursor)
    monkeypatch.setattr(paper,'connect_postgres',lambda **_:nullcontext(connection))
    monkeypatch.setattr(paper,'require_evidence_card',lambda *_:{'runtime_profile':'quant-analyst'})
    monkeypatch.setattr(paper,'_scope',lambda *_:None)
    submit=Mock()
    monkeypatch.setattr(paper,'_send',submit)
    with pytest.raises(TradingBoundaryError,match='requires_saved_trader'):
        paper.submit_opening_order('project','deck','quant',{},'FSLR',1,'100',qualification_run_id=str(uuid4()))
    submit.assert_not_called()


def test_paper_fill_subscription_only_wakes_on_broker_events(monkeypatch):
    import alpaca.trading.stream as native
    from app.python_models import trading_broker_observation as broker
    subscriber=Mock()
    stream=Mock(return_value=subscriber)
    thread=Mock()
    thread.is_alive.return_value=True
    monkeypatch.setattr(native,'TradingStream',stream)
    monkeypatch.setattr(broker,'Thread',Mock(return_value=thread))
    monkeypatch.setattr(broker,'_trade_updates',{})
    monkeypatch.setattr(broker,'resolve_alpaca_credentials',lambda:Record(key_id='fixture',secret_key='fixture',mode='paper'))
    api=Mock()
    api.get_account.return_value=Record(id='fixture-core')
    observer=Record(broker=Record(is_paper=True,api=api))
    wake=Mock()
    broker.subscribe_paper_fills(observer,wake)
    broker.subscribe_paper_fills(observer,wake)
    stream.assert_called_once_with('fixture','fixture',paper=True)
    receive=subscriber.subscribe_trade_updates.call_args.args[0]
    for event in ('new','partial_fill','fill','canceled'):
        with pytest.raises(StopIteration):
            receive(Record(event=event)).send(None)
    assert wake.call_count==3
    api.submit_order.assert_not_called()


def test_paper_add_capacity_uses_original_base_and_pending_remainder():
    orders=[Record(qty='8',filled_qty='4',status='canceled',filled_avg_price='100',limit_price='100'),
            Record(qty='5',filled_qty='2',status='partially_filled',filled_avg_price='100',limit_price='100')]
    from app.python_models.trade_count import COUNT_PROJECTION, action_thresholds, count_threshold_settings

    forecast=dict(directionalCount=2.9,investmentCount=3.9,referencePrice=100,countProjection=COUNT_PROJECTION)
    assert paper._forecast_add_quantity(forecast,orders,[])==0
    assert paper._forecast_add_quantity(dict(forecast,countProjection='retired-count'),orders,[],base_investment=500)==0
    assert paper._forecast_add_quantity(forecast,orders,[],base_investment=500)==0
    forecast['countThresholds']=action_thresholds(count_threshold_settings(frogtrader=True),{},'2026-11-24T21:00:00Z')
    assert forecast['countThresholds']['exit']['status']=='unsupported'
    assert paper._forecast_add_quantity(forecast,orders,[],base_investment=500)==10
    assert paper._forecast_add_quantity(forecast,orders,[],execution_price=111,base_investment=500)==9
    assert paper._forecast_add_quantity(dict(forecast,directionalCount=-.5),orders,[],base_investment=500)==0
    orders[0].status='partially_filled'
    assert paper._forecast_add_quantity(forecast,orders,[],base_investment=500)==0


@pytest.mark.parametrize(("side", "duration", "purpose", "handoff"), [
    ("buy", "day", "open", None),
    ("buy", "opg", "open", None),
    ("sell", "gtc", "short", None),
    ("buy", "day", "open", "tested"),
    ("buy", "day", "open", "unavailable"),
    ("buy", "day", "open", "frog_base"),
    ("buy", "day", "open", "frog_unavailable"),
    ("buy", "day", "open", "frog_invalid_forward"),
])
def test_trader_opens_quant_qualified_order_with_optional_research_and_allocation(monkeypatch, side, duration, purpose, handoff):
    from app.python_models.forecast_components import RELATIVE_BASKET, forecast_recipe
    from app.python_models import trading_workbench_runs

    cursor = Mock()
    forecast_id = uuid4()
    recipe = forecast_recipe(RELATIVE_BASKET, '1Hour', benchmark='QQQ')
    from app.python_models import trading_ticker_lifecycle
    monkeypatch.setattr(trading_ticker_lifecycle, "_mandates", lambda *_: [])
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID','project')
    rows = [{"card_id": "quant"}]
    cursor.fetchone.return_value = None
    backtests = [{"forecast_id": forecast_id, "payload": {
        "kind": "workbench", "phase": "backtest", "status": "complete", "symbol": "FSLR", "timeframe": "1Hour",
        "horizon": 5, "component": "jev.relative", "modelRecipe": recipe, "actual": [1], "metrics": {"value": 0},
        "marketData": {"symbol": "FSLR", "timeframe": "1Hour", "feed": "iex", "adjustment": "raw"},
        "native": {"detail": {"resolvedModel": "tested-provider-version"}},
    }}] if handoff == "tested" else []
    cursor.fetchall.side_effect = [rows, backtests]
    connection = Mock()
    connection.cursor.return_value = nullcontext(cursor)
    connection.transaction.side_effect = nullcontext
    monkeypatch.setattr(paper, "connect_postgres", lambda **_: nullcontext(connection))
    monkeypatch.setattr(paper, "require_evidence_card", lambda *_: {"runtime_profile": "trading"})
    monkeypatch.setattr(paper, "_execution_reference", lambda *_: {"sessionId": "session", "turnId": "turn"})
    monkeypatch.setattr(paper, "_scope", Mock())
    api = Mock()
    api.get_clock.return_value = Record(is_open=False)
    api.get_all_positions.return_value = []
    api.get_account.return_value = Record(id='fixture-core',status="ACTIVE", account_blocked=False, trading_blocked=False,
                                          cash="3000",buying_power="3000",shorting_enabled=True)
    api.get_asset.return_value = Record(symbol="FSLR", tradable=True, asset_class="us_equity",
                                        shortable=True, easy_to_borrow=True)
    observer = Record(broker=Record(api=api))
    monkeypatch.setattr(paper, "_observer", lambda: observer)
    monkeypatch.setattr(paper, "_lookup", lambda *_: None)
    recent = Mock(return_value=[])
    monkeypatch.setattr(paper, "_recent", recent)
    settings = Mock(return_value={'paperBudgetUsd':10000,'maxPlanLossPercent':100,'strategyParameters':{'equity_fee_bps':0}})
    monkeypatch.setattr(paper, "_portfolio_settings", settings)
    submit = Mock(return_value={"status": "accepted"})
    monkeypatch.setattr(paper, "_send", submit)
    retain = Mock(return_value="execution")
    monkeypatch.setattr(paper, "_retain_paper_run", retain)
    equity = Mock(wraps=paper._equity)
    monkeypatch.setattr(paper, "_equity", equity)
    qualification_id = str(uuid4())
    monkeypatch.setattr(trading_workbench_runs, "qualified_forecast_handoff", lambda *_, **__: {
        "qualificationRunId":qualification_id,"countManagement":{"baseInvestmentUsd":3000}})
    monkeypatch.setattr(trading_workbench_runs, "ensure_qualification_unused_elsewhere", Mock())
    monkeypatch.setattr(trading_workbench_runs, "read_operating_forecasts", Mock(return_value=[]))
    if handoff == "frog_unavailable":
        monkeypatch.setattr(trading_workbench_runs,"qualified_forecast_handoff",
                            Mock(side_effect=paper.TradingBoundaryError("missing qualification")))
    if handoff == "frog_invalid_forward":
        monkeypatch.setattr(trading_workbench_runs, "qualified_forecast_handoff", lambda *_, **__: {
            "qualificationRunId": qualification_id, "forecastConfigurations": [{"component": "jev.relative"}],
            "countManagement":{"baseInvestmentUsd":3000},
        })
        monkeypatch.setattr(trading_workbench_runs, "ensure_qualification_unused_elsewhere", Mock())
        monkeypatch.setattr(trading_workbench_runs, "read_operating_forecasts",
                            Mock(side_effect=paper.psycopg.OperationalError("optional forecast unavailable")))

    frog=handoff in ("frog_base","frog_unavailable","frog_invalid_forward")
    ordinary_receipt=handoff in ("tested","unavailable")
    if handoff=="frog_unavailable":
        with pytest.raises(TradingBoundaryError,match='quant_qualified_instruction_required'):
            paper.submit_opening_order("project","deck","trader",{},"FSLR",17,147.68,2500,
                                       qualification_run_id=qualification_id,strategy='frogtrader')
        submit.assert_not_called()
        return
    if side=='sell':
        with pytest.raises(TradingBoundaryError,match='short_requires_executable_protective_risk_plan'):
            paper.submit_opening_order("project","deck","trader",{},"FSLR",17,147.68,2500,side=side,
                                       qualification_run_id=qualification_id,time_in_force=duration)
        submit.assert_not_called()
        return
    result = paper.submit_opening_order("project", "deck", "trader", {}, "FSLR", 17, 147.68, 2500,
                                        side=side, time_in_force=duration,
                                        backtest_receipt_ids=[str(forecast_id)] if ordinary_receipt else (),
                                        strategy="frogtrader" if frog else None,
                                        bot_contract_id="irrelevant-rsi-contract" if frog else None,
                                        qualification_run_id=qualification_id)

    assert result == {"status": "accepted", "executionId": "execution"}
    assert submit.call_args.args[1] == paper.Ticket("FSLR", 17, side, Decimal("147.68"), duration)
    api.get_clock.assert_not_called()
    recent.assert_any_call(api, "open", symbols=["FSLR"])
    recent.assert_any_call(api, "open")
    assert equity.call_args.args[2] == purpose
    settings.assert_called_once_with(cursor,"project","deck","trader")
    assert retain.call_args.args[3] == "trader"
    retained = retain.call_args.args[-1]["executedPlan"]
    assert retained["timeInForce"] == duration
    assert retained["allocationUsd"] == 2510.56
    assert retained["allocationEstimateUsd"] == 2500
    if ordinary_receipt:
        assert cursor.execute.call_args_list[1].args[1] == ("project", "deck", "quant", [forecast_id])
    else:
        assert cursor.fetchall.call_count == 1
    if handoff == "tested":
        configuration, = retained["forecastConfigurations"]
        assert configuration["backtestReceiptIds"] == [str(forecast_id)]
        assert configuration["modelRecipe"] == recipe
        assert configuration["resolvedModel"] == "tested-provider-version"
    elif handoff=="frog_invalid_forward":
        assert retained["forecastConfigurations"]==[{"component": "jev.relative"}]
        assert retained["entryForecastEvidence"]==[]
        assert retained["entryForecastUnavailable"]=="optional forecast unavailable"
    else:
        assert "forecastConfigurations" not in retained
        if ordinary_receipt:
            assert retained["forecastHandoff"]["status"] == "unavailable"
    if frog:
        assert retained["strategy"]=="frogtrader" and "botContractId" not in retained
        assert retained["baseInvestmentUsd"]==retained["quantity"]*retained["limitPrice"]
        assert retained["countManagement"]==dict(entry=False,exit=True,pyramid=True)


@pytest.mark.parametrize(("action", "strategy", "entry_side", "duration"), [
    ("pyramid", None, "buy", "day"), ("add", None, "buy", "day"),
    ("add", "frogtrader", "buy", "day"), ("add", "frogtrader", "sell", "day"),
    ("close", "frogtrader", "buy", "day"), ("close", "frogtrader", "buy", "opg"),
])
def test_paper_orders_keep_rsi_and_frog_management_independent(monkeypatch, action, strategy, entry_side, duration):
    from app.python_models import workbench_bots
    from app.python_models import trading_bot_contracts

    cursor = Mock()
    cursor.fetchone.return_value = {"lifecycle_events": [
        {"kind": "entry_signal_observed", "reading": {"volatilityUnit": 2.0}},
    ]}
    connection = Mock()
    connection.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(paper, "connect_postgres", lambda **_: nullcontext(connection))
    monkeypatch.setattr(paper, "_scope", Mock())
    from app.python_models import trading_ticker_lifecycle
    monkeypatch.setattr(trading_ticker_lifecycle,"_mandates",lambda *_: [])
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID','project')
    monkeypatch.setattr(paper,'_portfolio_settings',lambda *_:{'paperBudgetUsd':10000,'maxPlanLossPercent':100,'strategyParameters':{'equity_fee_bps':0}})
    monkeypatch.setattr(paper, "require_evidence_card", Mock(return_value={"runtime_profile":"trading"}))
    monkeypatch.setattr(paper, "_executed_trade", lambda *_: {"idempotency_key": "entry", "selection": {
        "instrument": "FSLR", "assetClass": "equity", "allocationUsd": 200,"riskBudgetUsd":600,"workbenchRunId": "tested-strategy", "strategy": strategy,
        **({"botContractId": "bot-contract"} if action == "add" else {}),
    }})
    entry = Record(order_class="simple", side=entry_side, qty="2", filled_qty="2", status="filled",
                   filled_avg_price="100", filled_at=datetime.now(timezone.utc))
    monkeypatch.setattr(paper, "_booked_orders", lambda *_: ([entry], []))
    monkeypatch.setattr(paper, "_lookup", lambda _, key: entry if key == "entry" else None)
    monkeypatch.setattr(paper, "read_portfolio_order", Mock(side_effect=AssertionError("Order cannot depend on forecast review")))
    monkeypatch.setattr(paper, "_recent", lambda *_, **__: [])
    cutoff = '2026-11-24T21:00:00Z'
    decision = Mock(return_value={"action": "PYRAMID", "cutoff": cutoff})
    monkeypatch.setattr(workbench_bots, "paper_rsi_decision", decision)
    api = Mock()
    api.get_all_positions.return_value = [Record(symbol="FSLR", qty="2" if entry_side == "buy" else "-2", market_value="200")]
    api.get_asset.return_value = Record(symbol="FSLR", tradable=True, asset_class="us_equity", shortable=True, easy_to_borrow=True)
    api.get_account.return_value = Record(id='fixture-core',status="ACTIVE", account_blocked=False, trading_blocked=False,
                                         cash="3000",buying_power="3000", equity="20000", shorting_enabled=True)
    active_contract = Mock(return_value={"capital_percent": Decimal(3)})
    monkeypatch.setattr(trading_bot_contracts, "active_bot_contract", active_contract)
    submit = Mock(return_value={"status": "accepted"})
    monkeypatch.setattr(paper, "_send", submit)

    observer = Record(broker=Record(api=api))
    monkeypatch.setattr(paper, "_observer", lambda: observer)
    if action == "pyramid":
        request = paper._pyramid_request("entry", cutoff)
        result = paper.submit_portfolio_order("project", "deck", "trader", None, None, action, 2, "112",
            request, side="buy", observer=observer, execution_id="execution")
    elif action == "add":
        if strategy=="frogtrader":
            with pytest.raises(TradingBoundaryError, match="paper_add_exceeds_current_investment_count_target"):
                paper.add_bot_execution("project", "deck", "trader", "execution", 2, "112",
                    paper._bot_add_request("entry", 1, 0))
            submit.assert_not_called()
            decision.assert_not_called()
            active_contract.assert_not_called()
            return
        result = paper.add_bot_execution("project", "deck", "trader", "execution", 2, "112", paper._bot_add_request("entry", 1, 0))
    else:
        result = paper.manage_execution("project", "deck", "trader", "execution", 2, "112",
                                        paper._close_request("entry", 0), time_in_force=duration)

    assert result == {"status": "accepted"}
    if action == "pyramid":
        assert decision.call_args.kwargs["add_basis"] == (100.0, 1, 2.0)
        active_contract.assert_not_called()
    elif strategy is None:
        decision.assert_not_called()
        active_contract.assert_called_once_with(cursor, "project", "deck", "trader", "bot-contract", "FSLR")
    else:
        decision.assert_not_called()
        active_contract.assert_not_called()
    assert submit.call_args.args[1] == paper.Ticket("FSLR", 2, "sell" if action == "close" else entry_side,
                                                  Decimal("112.00"), duration)


def test_market_cash_amount_is_never_converted_to_a_share_count():
    api=Mock()
    observer=Record(broker=Record(api=api,is_paper=True))
    ticket=paper.Ticket("TEST",0,"buy",None,order_type="market",notional=Decimal('121.25'))
    paper._transmit(observer,ticket,'cash-entry')
    args=api.submit_order.call_args.kwargs['order_data'].to_request_fields()
    assert args['notional']==121.25 and 'qty' not in args and 'limit_price' not in args
    assert args['position_intent']=='buy_to_open' and args['type']=='market'
    order=Record(qty=None,symbol='TEST',side='buy',type='market',time_in_force='day',
                 limit_price=None,notional='121.25',order_class='simple')
    paper._assert_ticket(order,ticket)
    order.notional='122.00'
    with pytest.raises(paper.TradingBoundaryError):
        paper._assert_ticket(order,ticket)


def test_paper_market_stock_sale_is_day_close_only():
    api=Mock()
    observer=Record(broker=Record(api=api,is_paper=True))
    ticket=paper.Ticket("TEST",16,"sell",None,order_type="market")
    paper._transmit(observer,ticket,"one-exit")
    args=api.submit_order.call_args.kwargs['order_data'].to_request_fields()
    assert args['position_intent']=='sell_to_close' and args['qty']==16
    assert args['time_in_force']=='day' and args['type']=='market' and 'limit_price' not in args
    observer.broker.is_paper=False
    with pytest.raises(paper.TradingBoundaryError):
        paper._transmit(observer,ticket,"another")
    assert api.submit_order.call_count==1


def test_opening_auction_preserves_equity_limit_in_installed_broker_adapter():
    broker = object.__new__(Alpaca)
    broker.api = Mock()
    broker.api.submit_order.return_value = Record(id="order-at-open", status="accepted")
    broker._unprocessed_orders = []
    broker.submit_orders = lambda orders: [broker._submit_order(order) for order in orders]

    def create_order(symbol, quantity, side, **terms):
        return Order("Trader", Asset(symbol), quantity, side, **terms)

    paper._transmit(Record(broker=broker, create_order=create_order),
                    paper.Ticket("FSLR", 2, "sell", Decimal("112.50"), "opg"), "stable-client-id")
    request = broker.api.submit_order.call_args.kwargs["order_data"].to_request_fields()
    assert request["type"] == "limit"
    assert request["time_in_force"] == "opg"
    assert request["limit_price"] == "112.5"
    assert request["extended_hours"] is False
    assert request["client_order_id"] == "stable-client-id"


def test_equity_reconciliation_asks_alpaca_only_for_matching_symbol_and_order_window(monkeypatch):
    submitted=datetime.now(timezone.utc)-timedelta(days=2)
    entry=Record(symbol="FSLR",asset_class="us_equity",order_class="simple",submitted_at=submitted)
    close=Record(client_order_id="entry-close")
    api=Mock()
    api.get_orders.return_value=[close,Record(client_order_id="another-trade")]
    monkeypatch.setattr(paper,"_lookup",lambda *_: entry)
    assert paper._booked_orders(api,"entry")==([entry],[close])
    request=api.get_orders.call_args.args[0]
    assert request.symbols==["FSLR"] and request.after==submitted


def test_daily_rsi_tick_only_closes_its_own_filled_position_with_fresh_quote(monkeypatch):
    from app.python_models import alpaca_market_data, workbench_bots

    row = {'card_id': 'trader', 'deck_id': 'deck', 'data_provenance': {'planId': PLAN, 'revision': 2, 'staleDataSeconds': 90}}
    observer = Record(broker=Record(api=Record(get_clock=lambda: Record(is_open=True))))
    reading = {'paperBot': {'action': 'SELL', 'symbol': 'RKLB', 'forecastIds': ['actual-ref']},
               'openQuantity': 1, 'nextCloseRequestId': PLAN}
    submit = Mock(return_value={'orderId': 'broker-close'})
    monkeypatch.setattr(workbench_bots, '_authorized_rsi_runs', lambda _: [row])
    monkeypatch.setattr(paper, 'read_portfolio_order', lambda *_, **__: reading)
    monkeypatch.setattr(paper, 'submit_portfolio_order', submit)
    quote = Record(latestQuoteBid=46.20, latestQuoteAsk=46.22, quoteObservedAt='2020-01-01T00:00:00Z')
    monkeypatch.setattr(alpaca_market_data, 'get_market_snapshot', lambda _: quote)
    assert workbench_bots.manage_paper_rsi('space', observer) == []
    submit.assert_not_called()
    quote.quoteObservedAt = datetime.now(timezone.utc).isoformat()
    assert workbench_bots.manage_paper_rsi('space', observer) == [{'orderId': 'broker-close'}]
    assert submit.call_args.args == ('space', 'deck', 'trader', PLAN, 2, 'close', 1, '46.2', PLAN)
    assert submit.call_args.kwargs['exit_strategy']['action'] == 'SELL'
