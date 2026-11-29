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
        from lumibot.backtesting import BacktestingBroker

        self.broker=object.__new__(BacktestingBroker)
        self.orders=[]
        self.cancelled=[]
        self.position=SimpleNamespace(quantity=0)
        self.initialize()

    def create_order(self, symbol, quantity, side, stop_price=None, **options):
        order=Order()
        order.identifier=str(len(self.orders)+1)
        order.quantity,order.side,order.stop_price=quantity,side,stop_price
        order.limit_price=options.get('limit_price')
        order.transactions=[]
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


def test_stock_replay_cash_cap_settles_pending_principal_before_next_buy():
    from decimal import Decimal
    from lumibot.entities import Asset, Order
    from app.python_models.trading_backtest import _limit_stock_buy_fills

    pending, fills, adjustments = [], [], []
    strategy = SimpleNamespace(cash=Decimal(1000))

    def settle(**_):
        strategy.cash -= sum(pending)
        pending.clear()

    def execute(order, price, quantity, state):
        fills.append(quantity)
        pending.append(Decimal(price)*quantity)
        state.cash -= Decimal('.05')*quantity

    strategy._executor = SimpleNamespace(process_queue=settle)
    broker = SimpleNamespace(_execute_filled_order=execute,get_tracked_position=lambda *_: None,
                             calculate_trade_cost=lambda *_,quantity: Decimal('.05')*quantity)
    _limit_stock_buy_fills(broker,adjustments)
    asset=Asset('GLD',asset_type=Asset.AssetType.STOCK)
    for name in ('first','second'):
        order=SimpleNamespace(asset=asset,side=Order.OrderSide.BUY,strategy='account',identifier=name,quantity=Decimal(6))
        broker._execute_filled_order(order,100,Decimal(6),strategy)
    settle()
    assert fills==[6,3] and strategy.cash==Decimal('99.55')
    assert adjustments==[dict(orderId='second',price=100,cash=399.7,requested=6.0,executed=3)]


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


def append_next_bar(bars,**changes):
    prior=bars[-1]
    bars.append(dict(prior,**changes) | {key:(datetime.fromisoformat(prior[key])+timedelta(days=1)).isoformat()
                for key in ('timestamp','availableAfter')})


def test_daily_paper_schedule_does_not_start_by_default(monkeypatch):
    from app.python_models import trading_paper_orders

    monkeypatch.delenv('LUMIBOT_PAPER_RSI_ENABLED',raising=False)
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID','paper-project')
    monkeypatch.setattr(trading_paper_orders,'_observer',lambda: pytest.fail('Disabled scheduling must not open a broker.'))
    workbench_bots.start_paper_rsi()
    assert not workbench_bots.paper_rsi_running()


@pytest.mark.parametrize(('length','expected'),[(20,'ENTER'),(30,None)])
def test_frog_uses_the_prior_configured_donchian_channel(length,expected):
    bars=frog_bars()
    bars[-30]['high']=110
    bars[-1].update(high=108,close=104)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,
        workbench_bots.BotSettings(donchianEntryLength=length),None,trace)()
    bot.on_trading_iteration()
    assert trace[-1]['action']==expected


@pytest.mark.parametrize('count', [None,0,-1,5])
def test_obsolete_scalar_count_cannot_change_the_base_limit(count):
    bars=frog_bars()
    bars[-1].update(high=105,close=104)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),
        lambda _ : workbench_bots.ForecastContext(required=('missing',)),trace,
        quote_at=lambda _ : {'bid':104.0,'ask':104.1,'observedAt':'prior close'},
        capital_limit_percent=3,base_allocation_percent=2,count_at=lambda _ : {'count':count})()
    bot.on_trading_iteration()
    assert trace[-1]['entryPermitted'] and trace[-1]['action']=='ENTER'
    assert bot.orders[0].quantity==19
    assert bot.orders[0].options=={'order_type':'limit','time_in_force':'day','limit_price':104.1}


@pytest.mark.parametrize('count', [None,0,-1,-.5,.25,1,2.8])
def test_frog_uses_unscaled_base_even_with_valid_count_entry_requested(count):
    from app.python_models.trade_count import COUNT_PROJECTION

    bars=frog_bars()
    bars[-1].update(high=105,close=104)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,
        trace,quote_at=lambda _: {'bid':104.0,'ask':104.105,'observedAt':'prior close'},
        capital_limit_percent=3,base_allocation_percent=2,
        count_at=lambda _,action: dict(directionalCount=count,investmentCount=count,countProjection=COUNT_PROJECTION)
          if action=='ENTER' else {},count_entries=True)()
    bot.on_trading_iteration()
    assert trace[-1]['baseInvestment']==2000
    assert trace[-1]['entryPermitted'] and trace[-1]['action']=='ENTER'
    assert bot.orders[0].quantity==19
    assert 'entrySizing' not in trace[-1]
    assert bot.orders[0].options=={'order_type':'limit','time_in_force':'day','limit_price':104.105}


@pytest.mark.parametrize('quote_at', [None, lambda _: None])
def test_frog_market_entry_requires_no_forecast_and_explicit_limits_require_quotes(quote_at):
    bars=frog_bars()
    bars[-1].update(high=105,close=104)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),
        lambda _: pytest.fail('FrogTrader must not query forecast prerequisites.'),trace,quote_at=quote_at)()
    bot.on_trading_iteration()
    if quote_at is None:
        assert trace[-1]['action']=='ENTER' and not bot.orders[0].options
    else:
        assert trace[-1]['orderStatus']=='historical_quote_unavailable' and not bot.orders


def frog_exit_opportunities():
    return {'exit':[dict(episode=str(day),cutoff=f'2025-03-{day:02}T20:00:00Z',
        resolvedAt=f'2025-03-{day+1:02}T20:00:00Z',count=-.5,benefit=.01) for day in (3,5)]}


def test_frog_action_count_can_request_an_early_day_limit_exit():
    bars=frog_bars()
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,
        trace,quote_at=lambda _: {'bid':99.905,'ask':100,'observedAt':'prior close'},
        count_at=lambda _,action: dict(directionalCount=-1,investmentCount=2) if action=='EXIT' else {},count_actions=True,
        action_opportunities=frog_exit_opportunities())()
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


def test_frog_supertrend_protection_has_no_competing_add(monkeypatch):
    from app.python_models import trading_chart_context

    bars=frog_bars()
    bars[-1].update(high=107,low=101,close=106)
    monkeypatch.setattr(trading_chart_context,'supertrend',
        lambda rows,*args: {'points':[dict(timestamp=row['timestamp'],direction='up',value=95) for row in rows]})
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,trace,
        quote_at=lambda _ : {'bid':106.0,'ask':106.1,'observedAt':'prior close'},
        capital_limit_percent=3,base_allocation_percent=2,fast_exit=True,
        trend_protection=True)()
    bot.position.quantity=10
    bot.last_fill=100
    bot.unit_n=2
    bot.units=1
    bot.on_trading_iteration()
    assert trace[-1]['action'] is None and not bot.orders


@pytest.mark.parametrize(('value','shares'),[(None,505),(0,505),(-.5,252),(-1,0),(.25,631),(2.8,943)])
def test_turtle_market_add_adjusts_native_size_without_second_order_or_exit(value,shares):
    from decimal import Decimal
    from app.python_models.trade_count import COUNT_PROJECTION

    bars=frog_bars()
    bars[-1].update(high=107,low=101,close=106)
    calls=[]
    trace=[]

    def count_at(_,action):
        calls.append(action)
        if action=='ADD':
            return dict(directionalCount=value,investmentCount=value,decisionScope='add',countProjection=COUNT_PROJECTION)
        return {}

    bot=workbench_bots.strategy_for(CallbackFixture,'channel_20_10','SPY',bars,workbench_bots.BotSettings(),
        None,trace,count_at=count_at,count_actions=True)()
    bot.position.quantity=10
    opener=bot.submit_intent(10,'buy','ENTER')
    opener.status='fill'
    opener.transactions=[SimpleNamespace(price=100,quantity=10)]
    bot.base_investment=Decimal(1000)
    bot.on_filled_order(bot.position,opener,100,10,1)
    bot.unit_n=2
    prior_order_count=len(bot.orders)
    bot.on_trading_iteration()
    assert calls==['EXIT','ADD']
    assert trace[-1]['positionDirection']=='long'
    assert trace[-1]['addPath']=='native'
    if not shares:
        assert trace[-1]['orderStatus']=='below_executable_quantity'
        assert len(bot.orders)==prior_order_count
    else:
        assert trace[-1]['action']=='ADD' and trace[-1]['sizedQuantity']==shares
        assert len(bot.orders)==prior_order_count+1
        bot.entry_order.status='fill'
        bot.on_trading_iteration()
        assert len(bot.orders)==prior_order_count+1
    assert bot.close_order is None


@pytest.mark.parametrize('name',[
    'supertrend_long','channel_20_10','frogtrader','buy_and_hold','ema_crossover','sma_crossover',
    'rsi_mean_reversion','macd_trend','bollinger_reversion','donchian_breakout','volume_trend',
])
def test_shared_management_targets_from_original_base_and_preserves_exit(name,monkeypatch):
    from app.python_models import trading_chart_context
    from app.python_models.indicator_bot_rules import StrategyRules, TEMPLATES

    bars=frog_bars()
    append_next_bar(bars,high=103,low=95,close=99)
    settings=workbench_bots.BotSettings(strategy=StrategyRules.model_validate(TEMPLATES[name]['template'])
                                       if name in TEMPLATES else None)
    monkeypatch.setattr(workbench_bots,'base_signal',
        lambda *args,**kw:dict(entry=True,exit=False,n=2,entryChannel=99,exitChannel=90,stop=90))
    monkeypatch.setattr(workbench_bots,'evaluate',lambda *_:((True,None,False,None),{}))
    monkeypatch.setattr(trading_chart_context,'supertrend',
        lambda rows,*args:{'points':[dict(timestamp=r['timestamp'],direction='up',value=90) for r in rows]})
    options={}
    if name=='frogtrader':
        options=dict(quote_at=lambda _: {'bid':bars[-1]['close']-.1,'ask':bars[-1]['close']+.1,'observedAt':'prior close'},
                     trend_protection=True,action_opportunities=frog_exit_opportunities())
    trace=[];votes=dict(position=None,add=None)
    def count_at(_,action):
        scope='add' if action=='ADD' else 'position'
        return dict(directionalCount=votes[scope],investmentCount=votes[scope],decisionScope=scope)
    bot=workbench_bots.strategy_for(CallbackFixture,name,'SPY',bars,settings,None,trace,
        enable_pyramiding=True,count_at=count_at,count_exits=True,count_adds=True,unit_quantity=10,
        count_thresholds={'exit':{'mode':'manual','manual':-.5},'pyramid':{'mode':'manual','manual':1}},**options)()
    bot.on_trading_iteration()
    opener=bot.entry_order
    assert trace[-1]['action']=='ENTER' and opener.quantity==10
    original_base=trace[-1]['baseInvestment']
    opener.status='fill'
    bot.position.quantity=10
    opener.transactions=[SimpleNamespace(price=100,quantity=10)]
    bot.on_filled_order(bot.position,opener,100,10,1)
    bot.get_datetime=lambda:datetime(2025,4,2,14,tzinfo=timezone.utc)
    votes['add']=-1
    bot.on_trading_iteration()
    assert trace[-1]['orderStatus']=='count_declined_optional_add'
    assert bot.close_order is None
    votes['add']=0
    bot.on_trading_iteration()
    assert trace[-1]['orderStatus']=='count_add_no_support'
    votes['add']=1
    bot.on_trading_iteration()
    assert trace[-1]['orderStatus']=='count_target_met'
    votes['add']=2.8
    bot.on_trading_iteration()
    addition=bot.pending_count_adds[-1]
    assert trace[-1]['action']=='ADD' and addition is not opener
    mark=next(row['close'] for row in bars if row['availableAfter']==trace[-1]['cutoff'])
    price=addition.limit_price or mark
    target=original_base*2.8
    assert trace[-1]['targetInvestment']==pytest.approx(target)
    assert trace[-1]['additionalInvestment']==pytest.approx(target-1000)
    assert addition.quantity==int((target-1000)/price)
    size=len(bot.orders)
    bot.on_trading_iteration()
    assert len(bot.orders)==size
    addition.status='fill'
    bot.position.quantity+=addition.quantity
    addition.transactions=[SimpleNamespace(price=103,quantity=addition.quantity)]
    bot.on_filled_order(bot.position,addition,103,addition.quantity,1)
    votes['add']=2
    bot.on_trading_iteration()
    assert trace[-1]['action'] is None
    votes['position']=-1
    bot.on_trading_iteration()
    if bot.stop_order and bot.stop_order.is_active():
        assert trace[-1]['orderStatus']=='protection_cancel_pending'
        bot.stop_order.status='canceled'
        bot.on_trading_iteration()
    assert trace[-1]['action']=='EXIT'
    assert bot.close_order.quantity==bot.position.quantity


def test_shared_frog_short_add_and_cover_use_the_held_side(monkeypatch):
    from app.python_models import trading_chart_context

    bars=frog_bars()
    bars[-1].update(high=105,low=96,close=98)
    append_next_bar(bars,high=98,low=93,close=94)
    monkeypatch.setattr(trading_chart_context,'supertrend',
        lambda rows,*args:{'points':[dict(timestamp=r['timestamp'],direction='down',value=110) for r in rows]})
    votes=dict(position=None,add=2)
    def count_at(_,action):
        scope='add' if action=='ADD_SHORT' else 'position'
        return dict(directionalCount=votes[scope],investmentCount=votes[scope],decisionScope=scope)
    trace=[]
    bot=workbench_bots.strategy_for(CallbackFixture,'frogtrader','SPY',bars,workbench_bots.BotSettings(),None,trace,
        quote_at=lambda _: {'bid':bars[-1]['close']-.1,'ask':bars[-1]['close']+.1,'observedAt':'prior close'},
        trend_protection=True,action_opportunities=frog_exit_opportunities(),
        enable_pyramiding=True,count_at=count_at,count_exits=True,count_adds=True,unit_quantity=10,paper_side='short',
        count_thresholds={'exit':{'mode':'manual','manual':-.5},'pyramid':{'mode':'manual'}})()
    bot.on_trading_iteration()
    opener=bot.entry_order
    assert trace[-1]['action']=='SHORT' and opener.side=='sell_short'
    original_base=trace[-1]['baseInvestment']
    opener.status='fill'
    bot.position.quantity=-10
    opener.transactions=[SimpleNamespace(price=102,quantity=10)]
    bot.on_filled_order(bot.position,opener,102,10,1)
    bot.get_datetime=lambda:datetime(2025,4,2,14,tzinfo=timezone.utc)
    bot.on_trading_iteration()
    addition=bot.pending_count_adds[-1]
    assert trace[-1]['action']=='ADD_SHORT' and addition.side=='sell_short'
    addition.status='fill'
    assert addition.quantity==int((2*original_base-1020)/addition.limit_price)
    bot.position.quantity-=addition.quantity
    addition.transactions=[SimpleNamespace(price=94,quantity=addition.quantity)]
    bot.on_filled_order(bot.position,addition,94,addition.quantity,1)
    votes['position']=-1
    bot.on_trading_iteration()
    assert trace[-1]['action']=='COVER'
    assert (bot.close_order.side,bot.close_order.quantity)==('buy_to_cover',10+addition.quantity)


def test_lumibot_frog_replay_fills_only_raw_count_adds_and_preserves_protection():
    from datetime import date, timedelta
    import pandas as pd
    import pandas_market_calendars as cal
    from app.python_models.trading_backtest import _run
    from app.python_models.trade_count import COUNT_PROJECTION
    start=date(2025,8,4); end=date(2025,8,15); tz='America/New_York'
    days=cal.get_calendar('NYSE').valid_days(start_date=start-timedelta(days=150),end_date=end-timedelta(days=1)).date
    changes={'2025-08-04':(100,103,97,101),
    '2025-08-05':(100,112,98.8,110),'2025-08-06':(111,115,107,114),'2025-08-07':(112,116,108,115),
    '2025-08-08':(105,105,91,92),'2025-08-11':(92,94,90,91)}
    history=[]
    for day in days:
        stamp=pd.Timestamp(day,tz=tz)
        o,h,l,c=changes.get(str(day),(100,102,99,100))
        history.append(dict(timestamp=stamp.isoformat(),availableAfter=(stamp+pd.Timedelta(hours=20)).isoformat(),
            open=o,high=h,low=l,close=c,volume=100000))
    def market_day(end): return pd.Timestamp(end).tz_convert(tz).date().isoformat()
    def quote(instrument, *, start, end):
        price=changes.get(market_day(end),(100,102,99,100))[3]
        return dict(bid=price-.1,ask=price+.1,observedAt=start)
    limits=dict(capitalLimitPercent=8,baseAllocationPercent=2,fastExit=True,trendPyramids=True,quoteMaxAgeSeconds=180)
    inputs=dict(market_rows={'SPY':history},paper_limit=limits,quote_reader=quote)
    base=_run('frogtrader',['SPY'],start.isoformat(),end.isoformat(),100000,0,0,**inputs)
    def count(cutoff,action):
        return dict(directionalCount=2,investmentCount=2,decisionScope='add',participating=1,
                    countProjection=COUNT_PROJECTION)
    scaled=_run('frogtrader',['SPY'],start.isoformat(),end.isoformat(),100000,0,0,**inputs,count_at=count,count_actions=True)
    assert not any(row.get('action')=='ADD' for row in base['decisions'])
    addition=next(row for row in scaled['decisions'] if row.get('addPath')=='count_target')
    assert addition['countThresholds']['pyramid']['status']=='raw'
    assert sum(f['quantity'] for f in scaled['fills'] if f['orderId']==addition['orderId'])==addition['sizedQuantity']>0
    assert not any(row.get('addPath')=='native' for row in scaled['decisions'])
    exits=lambda run: [(row['session'],row.get('exitReason')) for row in run['decisions'] if row.get('action')=='EXIT']
    assert exits(scaled)==exits(base)==[('2025-08-11','supertrend_flipped_down')]
    assert not base['brokerOrdersSubmitted'] and not scaled['brokerOrdersSubmitted']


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
        trend_protection=True,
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
