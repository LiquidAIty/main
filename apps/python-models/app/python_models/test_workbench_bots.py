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
