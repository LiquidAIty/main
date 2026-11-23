# Entity: Trading
# Relationship: Verifies composed strategy callbacks against deterministic partial-fill and cancellation races.

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.application_tool_error import ApplicationToolError
from app.python_models import workbench_bots
from app.python_models.trading_backtest import _inputs


class Order:
    def is_active(self):
        return self.status in ('new','partial_fill','cancelling')


class CallbackFixture:
    def __init__(self):
        self.orders=[]
        self.cancelled=[]
        self.position=SimpleNamespace(quantity=0)
        self.initialize()

    def create_order(self, symbol, quantity, side, stop_price=None):
        order=Order()
        order.identifier=str(len(self.orders)+1)
        order.quantity,order.side,order.stop_price=quantity,side,stop_price
        order.status='new'
        return order

    def submit_order(self, order):
        self.orders.append(order)

    def cancel_order(self, order):
        order.status='cancelling'
        self.cancelled.append(order.identifier)

    def get_position(self, symbol):
        return self.position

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
    assert trace[-1]['action']=='IGNORE'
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
    assert trace[-1]['action']=='IGNORE' and trace[-1]['orderStatus']=='entry_cancel_pending'
    assert stop.is_active() and bot.close_order is None
    bot.position.quantity=10
    opener.status='fill'
    bot.on_filled_order(bot.position,opener,101,6,1)
    assert bot.units==1
    bot.on_trading_iteration()
    assert trace[-1]['action']=='IGNORE' and trace[-1]['orderStatus']=='protection_cancel_pending'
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


def test_controlled_count_veto_and_open_position_update(monkeypatch):
    from app.python_models.indicator_bot_rules import SignedCountCondition, StrategyRules
    from app.python_models.directional_count import DirectionalCountSetup
    setup = DirectionalCountSetup(enabled=True)
    entry = SignedCountCondition(kind='signed_count',setup=setup,comparison='gt',threshold=0,onUnavailable='block')
    close = SignedCountCondition(kind='signed_count',setup=setup,comparison='lt',threshold=0,onUnavailable='bypass')
    rules = StrategyRules(forecast=entry,positionCount=close,entry={'rules':[{'indicator':'rsi','comparison':'below'}]})
    monkeypatch.setattr(workbench_bots,'true_range_average',lambda *_:2.)
    monkeypatch.setattr(workbench_bots,'evaluate',lambda *_:((True,False,False,False),{}))
    monkeypatch.setattr(CallbackFixture,'get_cash',lambda _:10000.,raising=False)
    dates=[datetime(2025,1,1,5,tzinfo=timezone.utc)+timedelta(days=i) for i in range(93)]
    bars=[dict(timestamp=d.isoformat(),availableAfter=(d+timedelta(hours=21)).isoformat(),close=100) for d in dates]
    values=iter((-1,1,-1))
    def context(_):
        return workbench_bots.ForecastContext({'count':{'normalized':{'signedCount':next(values),'admittedVotes':1,'qualifiedVotes':1}}},
                                                ('count',),entry)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'rsi_mean_reversion','SPY',bars,
                                   workbench_bots.BotSettings(strategy=rules),context,trace)()
    bot.on_trading_iteration()
    assert not bot.orders and trace[-1]['eligibleAction']=='ENTER' and trace[-1]['entryPermitted'] is False
    bot.position.quantity=4
    monkeypatch.setattr(CallbackFixture,'get_datetime',lambda _:datetime(2025,4,2,14,tzinfo=timezone.utc))
    bot.on_trading_iteration()
    assert not bot.orders and trace[-1]['positionCount']['signedCount']==1
    monkeypatch.setattr(CallbackFixture,'get_datetime',lambda _:datetime(2025,4,3,14,tzinfo=timezone.utc))
    bot.on_trading_iteration()
    assert trace[-1]['countExitMatched'] is True and trace[-1]['action']=='EXIT'
    assert [(order.side,order.quantity) for order in bot.orders]==[('sell',4)]


def test_broker_position_rsi_keeps_the_exact_count_and_rejects_a_different_cutoff():
    days = [datetime(2025,1,1,tzinfo=timezone.utc)+timedelta(days=i) for i in range(30)]
    bars = [dict(timestamp=d.isoformat(),availableAfter=(d+timedelta(hours=21)).isoformat(),
                 open=100+i,high=102+i,low=99+i,close=101+i,volume=1000) for i,d in enumerate(days)]
    cutoff = bars[-1]['availableAfter']
    position = dict(symbol='RKLB',quantity=5,side='long')
    count = dict(symbol='RKLB',timeframe='1Day',horizon=12,cutoff=cutoff,signedCount=1,
                 asOf=cutoff,votes=[dict(forecastId='f1',admitted=True)])
    evaluation = workbench_bots.evaluate_held_rsi(position,bars,count)
    assert evaluation['status']=='available'
    assert evaluation['position']==position and evaluation['action']=='SELL'
    assert evaluation['count']['signedCount']==1 and evaluation['count']['forecastIds']==['f1']
    assert evaluation['brokerOrdersSubmitted'] is False
    assert workbench_bots.evaluate_held_rsi(position,bars[:-1],count)['status']=='cutoff_unavailable'
