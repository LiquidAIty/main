# Entity: Trading
# Relationship: Verifies composed strategy callbacks against deterministic partial-fill and cancellation races.

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.application_tool_error import ApplicationToolError
from app.python_models import workbench_bots
from app.python_models.trading_backtest import _inputs, _tape_levels


class Order:
    def is_active(self):
        return self.status in ('new','partial_fill','cancelling')


class CallbackFixture:
    def __init__(self):
        self.orders=[]
        self.cancelled=[]
        self.position=SimpleNamespace(quantity=0)
        self.initialize()

    def create_order(self, symbol, quantity, side, stop_price=None, **options):
        order=Order()
        order.identifier=str(len(self.orders)+1)
        order.quantity,order.side,order.stop_price=quantity,side,stop_price
        order.status='new'
        order.options=options
        return order

    def submit_order(self, order):
        self.orders.append(order)

    def cancel_order(self, order):
        order.status='cancelling'
        self.cancelled.append(order.identifier)

    def get_position(self, symbol):
        return self.position

    def get_cash(self):
        return 100000

    def get_datetime(self):
        return datetime(2025,4,1,14,tzinfo=timezone.utc)


@pytest.fixture
def strategy(monkeypatch):
    monkeypatch.setattr(workbench_bots,'base_signal',
                        lambda *_: dict(entry=False,exit=True,n=2,entryChannel=110,exitChannel=90))
    dates=[datetime(2025,1,1,5,tzinfo=timezone.utc)+timedelta(days=i) for i in range(91)]
    bars=[dict(timestamp=date.isoformat(),availableAfter=(date+timedelta(hours=21)).isoformat(),close=100) for date in dates]
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'channel_20_10','SPY',bars,workbench_bots.BotSettings(),None,trace)()
    bot.unit_n=2
    return bot,trace


@pytest.mark.parametrize('quantity', [0, 4, -4])
def test_inactive_strategy_ignores_flat_and_held_positions(strategy,monkeypatch,quantity):
    bot,trace=strategy
    monkeypatch.setattr(workbench_bots,'base_signal',
                        lambda *_: dict(entry=False,exit=False,n=2,entryChannel=110,exitChannel=90))
    bot.position.quantity=quantity
    bot.on_trading_iteration()
    assert trace[-1]['action'] is None
    assert not bot.orders


def test_partial_entry_arms_protection_and_close_waits_for_racing_orders(strategy):
    bot,trace=strategy
    opener=bot.entry_order=bot.submit_intent(10,'buy','ENTER')
    opener.status='partial_fill'
    bot.position.quantity=4
    bot.on_partially_filled_order(bot.position,opener,100,4,1)
    stop=bot.stop_order
    assert (stop.side,stop.quantity,stop.stop_price)==('sell',4,96)
    assert bot.units==1

    bot.on_trading_iteration()
    assert trace[-1]['action'] is None and trace[-1]['orderStatus']=='entry_cancel_pending'
    assert stop.is_active() and bot.close_order is None
    bot.position.quantity=10
    opener.status='fill'
    bot.on_filled_order(bot.position,opener,101,6,1)
    assert bot.units==1
    bot.on_trading_iteration()
    assert trace[-1]['action'] is None and trace[-1]['orderStatus']=='protection_cancel_pending'
    assert bot.close_order is None
    stop.status='canceled'
    bot.on_trading_iteration()
    assert trace[-1]['action']=='EXIT'
    assert (bot.close_order.side,bot.close_order.quantity)==('sell',10)
    assert bot.cancelled==[opener.identifier,stop.identifier]


def test_partial_short_stop_uses_only_the_outstanding_cover(strategy):
    bot,trace=strategy
    opener=bot.entry_order=bot.submit_intent(10,'sell_short','SHORT')
    opener.status='fill'
    bot.position.quantity=-10
    bot.on_filled_order(bot.position,opener,100,10,1)
    stop=bot.stop_order
    assert (stop.side,stop.quantity,stop.stop_price)==('buy_to_cover',10,104)
    stop.status='partial_fill'
    bot.position.quantity=-6
    bot.on_partially_filled_order(bot.position,stop,104,4,1)
    bot.on_trading_iteration()
    assert trace[-1]['action']=='STOP_WORKING'
    assert len(bot.orders)==2
    stop.status='error'
    bot.on_trading_iteration()
    assert trace[-1]['action']=='COVER'
    assert trace[-1]['stop'] is None
    assert (bot.close_order.side,bot.close_order.quantity)==('buy_to_cover',6)


def test_daily_market_fill_does_not_accept_unapplied_slippage():
    with pytest.raises(ApplicationToolError,match='Use zero'):
        _inputs('buy_and_hold',['SPY'],'2025-01-01','2025-01-16',10000,5,0.01)


def frog_bars():
    start=datetime(2025,1,1,5,tzinfo=timezone.utc)
    return [dict(timestamp=(day:=start+timedelta(days=i)).isoformat(),
                 availableAfter=(day+timedelta(hours=21)).isoformat(),high=102,low=99,close=100)
            for i in range(90)]


def test_daily_paper_schedule_does_not_start_by_default(monkeypatch):
    from app.python_models import trading_paper_orders

    monkeypatch.delenv('LUMIBOT_PAPER_RSI_ENABLED',raising=False)
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID','paper-project')
    monkeypatch.setattr(trading_paper_orders,'_observer',lambda: pytest.fail('Disabled scheduling must not open a broker.'))
    workbench_bots.start_paper_rsi()
    assert not workbench_bots.paper_rsi_running()


def test_frog_channels_use_complete_history_and_require_a_reclaim():
    bars=frog_bars()
    bars[-30]['low']=95
    bars[-1].update(low=97,close=100)
    short=workbench_bots.base_signal('frogtrader',bars,workbench_bots.BotSettings(system=1))
    long=workbench_bots.base_signal('frogtrader',bars,workbench_bots.BotSettings(system=2))
    assert short['entryChannel']==99 and short['entry']
    assert long['entryChannel']==95 and not long['entry']
    bars[-1]['close']=99
    assert not workbench_bots.base_signal('frogtrader',bars,workbench_bots.BotSettings())['entry']


@pytest.mark.parametrize(('count','expected_shares'), [(None,20),(0,20),(-1,10),(1,30)])
def test_frog_count_moves_only_size_and_never_blocks_the_base_limit(count,expected_shares):
    bars=frog_bars()
    bars[-1].update(low=97,close=100)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),
        lambda _ : workbench_bots.ForecastContext(required=('missing',)),trace,
        quote_at=lambda _ : {'bid':100.0,'ask':100.1,'observedAt':'prior close'},
        capital_limit_percent=3,base_allocation_percent=2,count_at=lambda _ : {'count':count})()
    bot.on_trading_iteration()
    assert trace[-1]['entryPermitted'] and trace[-1]['action']=='ENTER'
    assert bot.orders[0].quantity==expected_shares
    assert bot.orders[0].options=={'order_type':'limit','time_in_force':'day','limit_price':99}


@pytest.mark.parametrize(('count','shares'), [(None,20),(-1,20),(1,30)])
def test_frog_action_count_only_boosts_the_base_limit(count,shares):
    bars=frog_bars()
    for bar in bars:
        bar['low']=99.005
    bars[-1].update(low=97,close=100)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,
        trace,quote_at=lambda _: {'bid':100.0,'ask':100.1,'observedAt':'prior close'},
        capital_limit_percent=3,base_allocation_percent=2,tape_at=lambda _: None,
        count_at=lambda _,action: {'count':count if action=='ENTER' else None},count_actions=True)()
    bot.on_trading_iteration()
    assert trace[-1]['entryPermitted'] and trace[-1]['action']=='ENTER'
    assert bot.orders[0].quantity==shares
    assert bot.orders[0].options=={'order_type':'limit','time_in_force':'day','limit_price':99.005}


@pytest.mark.parametrize('quote_at', [None, lambda _: None])
def test_frog_does_not_require_forecasts_or_a_quote_to_use_its_computed_entry_level(quote_at):
    bars=frog_bars()
    bars[-1].update(low=97,close=100)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),
        lambda _: pytest.fail('FrogTrader must not query forecast prerequisites.'),trace,quote_at=quote_at)()
    bot.on_trading_iteration()
    assert trace[-1]['action']=='ENTER'
    if quote_at is not None:
        assert bot.orders[0].options=={'order_type':'limit','time_in_force':'day','limit_price':99}
        assert trace[-1]['quoteObservedAt'] is None


def test_frog_action_count_can_request_an_early_day_limit_exit():
    bars=frog_bars()
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,
        trace,quote_at=lambda _: {'bid':99.905,'ask':100,'observedAt':'prior close'},
        count_at=lambda _,action: {'earlyExit':action=='EXIT'},count_actions=True)()
    bot.position.quantity=2
    bot.on_trading_iteration()
    assert trace[-1]['exitReason']=='count_requested_early_exit' and trace[-1]['action']=='EXIT'
    assert bot.orders[0].options=={'order_type':'limit','time_in_force':'day','limit_price':99.905}


@pytest.mark.parametrize('fast_exit',[False,True])
def test_frog_fast_exit_uses_the_prior_five_lows_and_no_future_bar(fast_exit):
    bars=frog_bars()
    bars[-9]['low']=93
    bars[-1].update(low=97,close=98)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,
        trace,quote_at=lambda _ : {'bid':97.9,'ask':98,'observedAt':'prior close'},fast_exit=fast_exit)()
    bot.position.quantity=2
    bot.fast_floor=95
    bot.on_trading_iteration()
    if fast_exit:
        assert trace[-1]['exitFloor']==99 and trace[-1]['action']=='EXIT'
        assert bot.orders[0].options['limit_price']==97.9
    else:
        assert not bot.orders


def test_tape_levels_use_reported_size_and_exclude_the_cutoff():
    start=datetime(2025,4,1,19,58,tzinfo=timezone.utc)
    end=start+timedelta(minutes=2)
    info=_tape_levels([
        {'t':start.isoformat(),'p':101,'s':4},
        {'t':(start+timedelta(seconds=17)).isoformat(),'p':102,'s':6},
        {'t':end.isoformat(),'p':109,'s':1000},
    ],start,end)
    assert (info['pointOfControl'],info['vwap'],info['volume'],info['prints'])==(102,101.6,10,2)


@pytest.mark.parametrize(('has_tape','count','expected'), [
    (False,1,'pyramid_market_evidence_not_confirmed'),(True,-1,'count_declined_optional_add'),(True,None,'ADD'),
])
def test_integrated_frog_checks_structure_and_tape_before_count(monkeypatch,has_tape,count,expected):
    from app.python_models import trading_chart_context

    bars=frog_bars()
    bars[-1].update(high=107,low=101,close=106)
    monkeypatch.setattr(trading_chart_context,'supertrend',
        lambda rows,*args: {'points':[dict(timestamp=row['timestamp'],direction='up',value=95) for row in rows]})
    trace=[]
    scored=[]

    def score(cutoff):
        scored.append(cutoff)
        return {'count':count}

    tape={'pointOfControl':105.0,'vwap':105.5}
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,trace,
        quote_at=lambda _ : {'bid':106.0,'ask':106.1,'observedAt':'prior close'},
        capital_limit_percent=3,base_allocation_percent=2,fast_exit=True,count_at=score,
        tape_at=lambda _ : tape if has_tape else None)()
    bot.position.quantity=10
    bot.last_fill=100
    bot.unit_n=2
    bot.units=1
    bot.on_trading_iteration()
    assert trace[-1].get('orderStatus',trace[-1]['action'])==expected
    assert bool(scored)==has_tape
    assert bool(bot.orders)==(expected=='ADD')


@pytest.mark.parametrize('count_actions',[False,True])
def test_integrated_frog_exits_on_a_completed_supertrend_flip(monkeypatch,count_actions):
    from app.python_models import trading_chart_context

    bars=frog_bars()
    monkeypatch.setattr(trading_chart_context,'supertrend',
        lambda rows,*args: {'points':[
            dict(timestamp=row['timestamp'],direction='down' if i==len(rows)-1 else 'up',value=95)
            for i,row in enumerate(rows)]})
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,trace,
        quote_at=lambda _ : {'bid':99.9,'ask':100,'observedAt':'prior close'},fast_exit=True,
        tape_at=lambda _: pytest.fail('Exit does not need pyramid tape evidence.'),
        count_at=lambda *args: pytest.fail('Exit does not depend on Count.'),count_actions=count_actions)()
    bot.position.quantity=2
    bot.last_fill=99
    bot.unit_n=2
    bot.fast_floor=95
    bot.on_trading_iteration()
    assert trace[-1]['action']=='EXIT' and trace[-1]['exitReason']=='supertrend_flipped_down'
    assert bot.orders[0].options=={'order_type':'limit','time_in_force':'day','limit_price':99.9}


def test_paper_rsi_runs_mechanical_exit_without_trade_evidence(monkeypatch):
    from unittest.mock import Mock
    from app.python_models import forecast_workbench

    cursor = Mock()
    cursor.fetchone.return_value = {'data_provenance': {'bot': 'rsi_mean_reversion', 'symbol': 'SPY',
        'timeframe': '1Day', 'horizon': 5, 'botInputs': {'settings': {}}}}
    monkeypatch.setattr(forecast_workbench, 'series', lambda *a, **k: {'rows': [{'availableAfter': '2026-11-20T20:00:00-05:00'}]})
    monkeypatch.setattr(workbench_bots, 'evaluate', lambda *_: ((True,), {'RSI': {'value': 72}}))
    result = workbench_bots.paper_rsi_decision(cursor, 'project', 'deck', 'SPY', 'strategy', held=True)
    assert result['action'] == 'SELL' and result['ordinaryConditionMet']
