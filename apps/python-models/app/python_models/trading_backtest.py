"""Bounded use of the installed trading strategies, with simulation only."""
# Entity: Automated Trading Bots
# Relationship: Registers supported bot strategy identifiers and dispatches them to their actual executable daily or PineWASM implementations.
# Entity: Trading
# Relationship: Binds supported daily Workbench and saved-path strategies to PineWASM and preserves the specialist order callbacks and scoped Quant evidence.
# Entity: Turtle
# Relationship: Registers the channel_20_10 strategy and passes the selected backtest inputs to the daily strategy factory.
# Entity: FrogTrader
# Relationship: Registers the Donchian and ATR strategy and passes its trend protection and count controls to the strategy factory.
# Entity: Confidence Count
# Relationship: Supplies the backtest strategy factory with the count lookup, thresholds and action switches for the requested simulation.
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from importlib.metadata import version
import json
import hashlib
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import perf_counter
from zoneinfo import ZoneInfo
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from app.application_tool_error import ApplicationToolError
from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
from app.python_models.postgres import connect_postgres
from app.python_models.trading_jobs import _execution_reference
from app.python_models.trading_contract import TradingBoundaryError, quant_diagnostic
from app.python_models.indicator_bot_rules import StrategyRules, TEMPLATES, archived_daily_strategy
from app.python_models.trading_strategy_definitions import (
    resolve_bot, saved_bot_ids, saved_strategy_definitions, template_entry,
)

_RUN_LOCK = Lock()
_BOTS = {
    'supertrend_long': {
        'name':'Supertrend · long/flat', 'implementation':'PineWASM daily strategy',
        'rules':'Hold long after an up-state on a completed ATR(10), multiplier 3 Supertrend bar; exit after a down-state.',
        'symbols':'One US stock/ETF.'},
    'channel_20_10': {
        'name':'Turtle', 'implementation':'PineWASM daily strategy',
        'rules':'Long-only daily breakout. System 1 uses 20/10 channels; System 2 uses 55/20. N sizes units, sets the protective stop and spaces additions.',
        'symbols':'One US stock/ETF.'},
    'frogtrader': {
        'name':'FrogTrader', 'implementation':'LumiBot historical daily strategy',
        'rules':'Donchian breakout at unscaled ATR-risk size. Confidence Count targets added exposure and adapts exits alongside the Donchian channel exit.',
        'symbols':'One US stock/ETF.'},
    'buy_and_hold': {
        'name': 'Buy and hold', 'implementation': 'PineWASM daily strategy',
        'rules': 'Buy one chosen stock/ETF and retain the position. Baseline, not an alpha claim.',
        'symbols': 'Exactly one US stock/ETF.',
    },
    'momentum_rotation': {
        'name': 'Momentum rotation', 'implementation': 'lumibot.example_strategies.stock_momentum.Momentum',
        'rules': 'Upstream example compares two-day price momentum, holding the stronger asset and reevaluating every two trading days.',
        'symbols': 'Two to five US stocks/ETFs; all require complete daily history.',
    },
    'classic_60_40': {
        'name':'Classic 60/40', 'implementation':'LumiBot DriftRebalancer',
        'rules':'Rebalance two stock or ETF positions toward a 60/40 target.',
        'symbols':'Two US stocks/ETFs.'},
    'drift_rebalancer': {
        'name':'Drift Rebalancer', 'implementation':'LumiBot DriftRebalancer',
        'rules':'Rebalance two stock or ETF positions when portfolio weights drift beyond the configured threshold.',
        'symbols':'Two US stocks/ETFs.'},
    **TEMPLATES,
}
TWO_SYMBOL_BOTS = ('classic_60_40','drift_rebalancer')
CHANNEL_BOTS = ('channel_20_10','frogtrader')
INDICATOR_BOTS = (*CHANNEL_BOTS,'supertrend_long',*TEMPLATES)
CARD_BACKTEST_BOTS = tuple(bot for bot in _BOTS if not archived_daily_strategy(bot))


def card_backtest_bots(project=None, deck=None):
    """Return registered bots plus this Project's saved strategy definitions."""
    saved = tuple(saved_strategy_definitions(project, deck)) if project else ()
    return tuple([*CARD_BACKTEST_BOTS, *(bot for bot in saved if bot not in _BOTS)])


def strategy_registry(project=None, deck=None):
    from app.python_models.count_condor import strategy_library
    from app.python_models.native_intraday_rules import (
        NATIVE_INTRADAY_BOTS, REGISTERED_ORB_NAMES, SOURCE_NATIVE_SCALP_BOTS, SESSION_RESEARCH_BOTS,
    )
    from app.python_models.daily_strategy_rules import DAILY_RULES
    from app.python_models.options_backtest import OPTION_BACKTEST_STRUCTURES

    registry = {}
    executable_bots = card_backtest_bots(project, deck)
    for key, definition in _BOTS.items():
        executable = key in executable_bots
        registry[key] = dict(definition, id=key, family='swing', timeframe='1Day',
                             cardBacktest=executable, status='available' if executable else 'archived',
                             holdingDuration='Measured from completed trade episodes', historical=executable,
                             syntheticForward=executable and key not in (*TWO_SYMBOL_BOTS,'momentum_rotation'))
        if key in TEMPLATES and executable:
            registry[key]['implementation']='PineWASM daily indicator strategy'
    for bot_id, saved in (saved_strategy_definitions(project, deck) if project else {}).items():
        registry[bot_id] = dict(template_entry(saved), id=bot_id, family='swing', timeframe='1Day',
                                cardBacktest=True, status='available',
                                holdingDuration='Measured from completed trade episodes',
                                historical=True, syntheticForward=True)
    for key,(name,group,length,level,description,source) in DAILY_RULES.items():
        if key not in registry:
            registry[key]=dict(id=key,name=name,group=group,rules=description,source=source,family='swing',
                               timeframe='1Day',holdingDuration='See dated original simulation',
                               nativeSettings=dict(length=length,level=level),status='archived',cardBacktest=False)
    reference_names = {'orb_reference':'Stocks in Play ORB', **REGISTERED_ORB_NAMES}
    for key, name in reference_names.items():
        registry[key] = dict(id=key,name=name,family='opening',timeframe='5Min',
                             holdingDuration='Intraday',cardBacktest=False,status='archived_replay',
                             runId='annual-study')
    for key, definition in NATIVE_INTRADAY_BOTS.items():
        registry[key] = dict(definition,id=key,family='intraday',timeframe='5Min',
                             holdingDuration='Intraday',cardBacktest=False,status='archived_replay',
                             runId='annual-study')
    for key, definition in SOURCE_NATIVE_SCALP_BOTS.items():
        registry[key] = dict(definition,id=key,family='scalping',timeframe=definition['nativeTimeframe'],
                             cardBacktest=False)
    for key,definition in SESSION_RESEARCH_BOTS.items():
        if key not in registry:
            registry[key]=dict(definition,id=key,family='intraday',timeframe=definition['nativeTimeframe'],
                               cardBacktest=False)
    registry['counttrader'] = dict(id='counttrader',name='CountTrader',family='intraday',timeframe='5Min',
        holdingDuration='Opening and hourly intraday assignments',status='archived_replay',cardBacktest=False,
        runId='annual-study',rules='Measured opening direction validates Count. Each assignment owns its capital and exit policy.')
    registry['managed_scalp']=dict(id='managed_scalp',name='Managed pullback scalp',family='scalping',timeframe='5Min',
        holdingDuration='Regular-market 10:00–10:30 ET, with broker stop management between observations',
        status='requires_qualification',cardBacktest=False,runId='annual-study',
        rules='Short a qualified pullback inside proven bullish momentum. Two entry allocations per ticker and session. Trail actual fills in the dedicated paper account.')
    registry['count_intraday']=dict(id='count_intraday',name='Midday Count momentum',family='intraday',timeframe='30Min',
        holdingDuration='Six 30-minute blocks from 10:30–13:30 ET plus a qualified 15-minute runner through 14:30 ET',
        status='requires_qualification',cardBacktest=False,runId='annual-study',
        rules='Ride confirmed long momentum, review and Harvest at four hours, and manage a qualified runner on completed 15-minute observations.')
    options = strategy_library(dict(symbol='',contracts=[]),date.today())
    names = {row['id']:row for row in options}
    for key, label in [('call','Long call'),('put','Long put'),('bull','Bull-call debit spread'),('bear','Bear-put debit spread')]:
        names.setdefault(key,dict(id=key,label=label,family='Single options and verticals'))
    for key,row in names.items():
        compatible = key in OPTION_BACKTEST_STRUCTURES
        registry['option/'+key] = dict(id='option/'+key,name=row['label'],family='options',
            group=row['family'],timeframe='listed expiration',holdingDuration='Until plan exit or contract expiration',
            status='disabled' if row['family']=='Disabled' else ('available' if compatible else 'requires_option_chain'),
            cardBacktest=compatible,definitionStatus=row.get('reason'),candidateId=key)
    return registry


async def trading_list_bots(bot=None, family=None, symbol=None, *, compact=False, projectId=None, **_scope) -> dict:
    registry = strategy_registry(projectId, _scope.get('deckId'))
    if symbol and projectId:
        from app.python_models.quant_backtests import ANNUAL_STUDY, _attached_study, _read_report
        root,_=_attached_study(projectId)
        if root:
            benchmark=_read_report((root.parent/ANNUAL_STUDY).resolve(),'native-capital-efficiency.json') or {}
            by_bot=benchmark.get('markets',{}).get(symbol.strip().upper(),{})
            for key,receipt in by_bot.items():
                if key in registry:
                    registry[key]['historicalEvidence']=dict(period=benchmark.get('period'),ticker=symbol.upper(),
                        netProfit=receipt['annualNet'],holdingHours=receipt.get('holdingHours'),
                        investedDollarDays=receipt.get('capitalDays'),completedTrades=receipt.get('completedCycles'))
    if bot is not None:
        if bot not in registry:
            return {'status':'unavailable','id':bot,'reason':'Unknown Workbench strategy.'}
        return {'status':registry[bot]['status'],'definition':registry[bot]}
    entries = [row for row in registry.values() if family is None or row['family']==family]
    from app.python_models.options_backtest import OPTION_BACKTEST_STRUCTURES
    options_backtest_compatible = ['option/' + key for key in sorted(OPTION_BACKTEST_STRUCTURES)]
    if compact:
        # Group identifiers instead of repeating long descriptions or simulation results.
        groups = {}
        for row in entries:
            key = row['id']
            symbols = None
            if row['cardBacktest']:
                symbols = '2-5' if key == 'momentum_rotation' else '2' if key in TWO_SYMBOL_BOTS else '1'
            group = (row['family'], row['timeframe'], row['status'], row['cardBacktest'], symbols)
            groups.setdefault(group, []).append(key)
        return {'total': len(entries), 'orderSubmission': 'disabled',
                'optionsBacktestCompatible': options_backtest_compatible, 'groups': [
            dict(family=f, timeframe=tf, status=status, cardBacktest=enabled,
                 requiredSymbols=count, ids=ids)
            for (f, tf, status, enabled, count), ids in groups.items()
        ]}
    from .quant_pine import PACKAGE
    return {'engine':'PineWASM','version':json.loads((PACKAGE/'package.json').read_text())['version'],'mode':'research',
            'engineScope':'Supported daily strategies. Specialist execution paths are identified by their saved receipts.',
            'optionsBacktestCompatible': options_backtest_compatible,
            'bots':entries,'total':len(entries),'timeframes':sorted({row['timeframe'] for row in entries}),
            'intradayResearchBots':[row for row in entries if row['family'] in ('intraday','opening','scalping')],
            'orderSubmission':'disabled',
            'parameters':['symbols','start','end','capital','fee_bps','slippage_per_share','forecastId','pathIndex']}


def _inputs(bot, symbols, start, end, capital, fee_bps, slippage_per_share, completed_window=False,
            *, continuous_bot_history=False, portfolio=False, synthetic_forward=False, known_bots=()):
    if archived_daily_strategy(bot):
        raise ApplicationToolError('backtest_strategy_archived')
    if (not portfolio and bot not in _BOTS and bot not in known_bots) or not isinstance(symbols, list) or any(not isinstance(value, str) for value in symbols):
        raise ApplicationToolError('backtest_bot_or_symbols_invalid')
    names = [value.strip().upper() for value in symbols]
    if len(set(names)) != len(names) or not all(names) or not (1 <= len(names) <= 5):
        raise ApplicationToolError('backtest_requires_one_to_five_distinct_symbols')
    required=2 if bot in TWO_SYMBOL_BOTS else 1
    if not portfolio and ((bot != 'momentum_rotation' and len(names) != required) or (bot == 'momentum_rotation' and len(names) < 2)):
        raise ApplicationToolError('backtest_symbol_count_does_not_match_bot')
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        raise ApplicationToolError('backtest_dates_require_YYYY_MM_DD') from None
    today = datetime.now(ZoneInfo('America/New_York')).date()
    span = (last - first).days
    if (span < (1 if completed_window else 7) or (span > 366 and not continuous_bot_history)
            or (not synthetic_forward and last > today + timedelta(days=int(completed_window)))):
        raise ApplicationToolError('backtest_requires_7_to_366_historical_days_end_exclusive')
    for value, maximum in [(capital, 1000000), (fee_bps, 1000), (slippage_per_share, 100)]:
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
            raise ApplicationToolError('backtest_cost_or_capital_invalid')
    if capital <= 0:
        raise ApplicationToolError('backtest_capital_must_be_positive')
    if slippage_per_share:
        raise ApplicationToolError('Configured slippage requires an order type supported by the installed LumiBot slippage path. Use zero for daily market and stop replays.')
    if os.getenv('BACKTESTING_DATA_SOURCE', '').strip().lower() not in ('', 'none'):
        raise ApplicationToolError('backtest_external_data_override_not_allowed')
    return names, first, last


def _limit_stock_buy_fills(broker, adjustments, *, protect_position_adds=False, portfolio=False):
    """Apply the replay's cash limit at LumiBot's actual priced fill boundary."""
    from lumibot.entities import Asset, Order

    execute = broker._execute_filled_order

    def execute_with_cash_limit(order, price, filled_quantity, strategy):
        intent = getattr(strategy,'intents',{}).get(str(order.identifier)) if protect_position_adds else None
        buy = order.side in (Order.OrderSide.BUY, Order.OrderSide.BUY_TO_OPEN)
        managed_close = (portfolio and not buy) or (getattr(strategy,'reverse_pyramid_enabled',False) and intent in (
            'REDUCE','REDUCE_SHORT','STOP','EXIT','COVER'))
        if order.asset.asset_type == Asset.AssetType.STOCK and (buy or intent=='ADD_SHORT' or managed_close):
            # Stock principal settles through the executor queue. Drain older fills before checking cash.
            strategy._executor.process_queue(skip_first_iteration_events=False)
            if portfolio:
                held=strategy.constituent_quantity(order)
            else:
                position=broker.get_tracked_position(order.strategy,order.asset)
                held=position.quantity if position is not None else 0
            if managed_close:
                sell=str(getattr(order.side,'value',order.side)).startswith('sell')
                allowed=abs(Decimal(str(held))) if (held>0 and sell) or (held<0 and not sell) else Decimal(0)
                if intent in ('REDUCE','REDUCE_SHORT'):
                    allowed=min(allowed,strategy.count_reduction_room(held))
                if not allowed:
                    broker.cancel_order(order)
                    return
                if allowed<Decimal(str(filled_quantity)):
                    order.quantity=sum((Decimal(str(t.quantity)) for t in order.transactions),Decimal(0))+allowed
                    filled_quantity=allowed
                return execute(order,price,filled_quantity,strategy)
            if (intent=='ADD' and held<=0) or (intent=='ADD_SHORT' and held>=0):
                broker.cancel_order(order)
                return
            if not buy or held<0:
                return execute(order,price,filled_quantity,strategy)
            requested = Decimal(str(filled_quantity))
            cash = Decimal(str(strategy.cash))
            if portfolio:
                cash=min(cash,strategy.constituent_fill_cash(order,price,held))
            # The replay passes proportional fees, so one-share cost gives an exact whole-share cap.
            unit_cost = Decimal(str(price))+broker.calculate_trade_cost(order,strategy,price,quantity=1)
            affordable = max(Decimal(0),cash)//unit_cost
            if affordable<requested:
                adjustments.append(dict(orderId=str(order.identifier),price=price,cash=float(cash),
                                        requested=float(requested),executed=int(affordable)))
                if affordable==0:
                    broker.cancel_order(order)
                    return
                order.quantity = (sum((Decimal(str(t.quantity)) for t in order.transactions),Decimal(0))+affordable
                                  if portfolio else affordable)
                filled_quantity = affordable
        return execute(order,price,filled_quantity,strategy)

    broker._execute_filled_order = execute_with_cash_limit


@lru_cache(maxsize=64)
def _daily_sessions(start, end_exclusive):
    import pandas_market_calendars as calendars
    return frozenset(calendars.get_calendar('NYSE').valid_days(
        start_date=start,end_date=end_exclusive-timedelta(days=1)).date)


_BAR_FIELDS=('timestamp','open','high','low','close','volume')


@lru_cache(maxsize=32)
def _daily_market(symbol, feed, start, end, encoded):
    """Cache only verified input columns. Never expose the shared frame to LumiBot."""
    import pandas as pd
    frame=pd.DataFrame.from_records(json.loads(encoded),columns=_BAR_FIELDS)
    if frame.empty:
        raise ApplicationToolError(f'backtest_empty_history:{symbol}')
    frame.index=pd.to_datetime(frame.pop('timestamp'),utc=True).dt.tz_convert('America/New_York')
    frame.index.name='datetime'
    frame=frame.sort_index()
    days=frame.index.date
    frame=frame[(days>=start)&(days<end)]
    if frame.index.has_duplicates or set(frame.index.date)!=_daily_sessions(start,end):
        raise ApplicationToolError(f'backtest_daily_calendar_gap_or_duplicate:{symbol}')
    if not all(math.isfinite(float(value)) for value in frame.to_numpy().ravel()) \
            or (frame[['open','high','low','close']]<=0).any().any() \
            or (frame.volume<0).any() or (frame.high<frame[['open','close','low']].max(axis=1)).any() \
            or (frame.low>frame[['open','close']].min(axis=1)).any():
        raise ApplicationToolError(f'backtest_invalid_bars:{symbol}')
    return frame,frame.reset_index(names='timestamp').to_json(orient='records',date_format='iso')


def _run(bot, symbols, start, end, capital, fee_bps, slippage_per_share, *, market_rows=None, context_at=None,
         settings=None, paper_limit=None, count_at=None, quote_reader=None, count_actions=False,
         enable_pyramiding=None, count_entries=False, count_exits=None, count_adds=None, unit_quantity=None,
         count_thresholds=None, action_opportunities=None, market_feed='iex', base_allocation_percent=None,
         volatility_entry_at=None, volatility_pyramid_at=None, continuous_bot_history=False,
         volatility_research=None, constituents=None, synthetic_forward=False, prepare_daily=True) -> dict:
    from app.python_models.workbench_bots import BotSettings, strategy_for
    settings = settings or BotSettings()
    if bot in TEMPLATES and settings.strategy is None:
        settings = settings.model_copy(update={'strategy':StrategyRules.model_validate(TEMPLATES[bot]['template'])})
    if settings.strategy and archived_daily_strategy(bot,settings.strategy.model_dump(mode='json')):
        raise ApplicationToolError('backtest_strategy_archived')
    trace = []
    if synthetic_forward and (market_rows is None or market_feed!='synthetic-kronos'):
        raise ApplicationToolError('Synthetic forward simulation requires a validated saved Kronos path.')
    if continuous_bot_history and (market_rows is None or any((paper_limit, count_at, count_actions, count_entries,
            count_exits, count_adds, volatility_entry_at, volatility_pyramid_at))):
        raise ApplicationToolError('continuous_history_requires_saved_bot_only_replay')
    names, first, last = _inputs(bot, symbols, start, end, capital, fee_bps, slippage_per_share,
                                 market_rows is not None, continuous_bot_history=continuous_bot_history,
                                 portfolio=constituents is not None, synthetic_forward=synthetic_forward)
    if constituents is not None:
        if (market_rows is None or {row.get('symbol',key) for key,row in constituents.items()}!=set(names)
                or paper_limit or capital!=100000):
            raise ApplicationToolError('portfolio_replay_requires_matched_saved_market_data_and_shared_100k_capital')
    if unit_quantity is not None and (type(unit_quantity) is not int or unit_quantity<1):
        raise ApplicationToolError('backtest_unit_quantity_requires_positive_whole_shares')
    if paper_limit and bot not in (*CHANNEL_BOTS, 'rsi_mean_reversion'):
        raise ApplicationToolError('paper_limit_replay_requires_rsi_or_channel_strategy')
    paper_side=(paper_limit or {}).get('side','long')
    if paper_side not in ('long','short') or paper_side=='short' and bot!='frogtrader':
        raise ApplicationToolError('short_paper_limit_replay_requires_frogtrader')
    # Do not translate quotes, cross-symbol orders, Count callbacks, custom
    # protective logic or the continuous reference replay into a long-only lane.
    rules=settings.strategy
    compiled=(len(names)==1 and bot in ('channel_20_10','supertrend_long','buy_and_hold',*TEMPLATES)
        and not continuous_bot_history and constituents is None and paper_limit is None
        and count_at is None and not (count_actions or count_entries or count_exits or count_adds)
        and count_thresholds is None and action_opportunities is None
        and enable_pyramiding is None and unit_quantity is None and volatility_entry_at is None
        and volatility_pyramid_at is None and not volatility_research
        and (not rules or (not (rules.short.rules or rules.atrStop or rules.pyramid) and
             (bot in TEMPLATES or not (rules.entry.rules or rules.exit.rules or rules.indicators
                                       or rules.atrStop is not None or rules.pyramid is not None)))))
    if not _RUN_LOCK.acquire(blocking=market_rows is not None):
        raise ApplicationToolError('backtest_busy_no_request_queued')
    try:
        import pandas as pd
        import pandas_market_calendars as calendars
        if not compiled:
            from lumibot.entities import Asset, Data

        started = perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()
        zone = 'America/New_York'
        indicator_bot = bot in INDICATOR_BOTS
        managed_hold=bot=='buy_and_hold' and (count_at is not None or enable_pyramiding is not None or unit_quantity is not None
                                            or base_allocation_percent is not None or volatility_entry_at is not None or volatility_research
                                            or bool(settings.strategy and settings.strategy.pyramid))
        data_start = first - timedelta(days=150 if compiled or indicator_bot or managed_hold or constituents is not None else 14)
        begin = pd.Timestamp(first, tz=zone).to_pydatetime()
        finish = pd.Timestamp(last, tz=zone).to_pydatetime()
        # The daily Pandas executor advances to the first row strictly after its clock.
        # Begin before the first projected label so the native strategy sees every scored session.
        engine_begin = begin - timedelta(seconds=1) if synthetic_forward else begin
        pandas_data, sources, input_snapshot = {}, [], []
        for symbol in names:
            if market_rows is None:
                history = get_historical_bars(AlpacaInstrumentRef(symbol=symbol), timeframe='1Day',
                    start=pd.Timestamp(data_start, tz=zone).isoformat(), end=finish.isoformat(), limit=1000)
                if history.status != 'available' or history.truncated:
                    raise ApplicationToolError(f'backtest_history_unavailable:{symbol}:{history.status}')
                provider,feed,fetched=history.provider,history.feed,history.fetchedAt
                raw=[(r.timestamp,r.open,r.high,r.low,r.close,r.volume) for r in history.bars]
            else:
                provider,feed,fetched=('Kronos' if synthetic_forward else 'alpaca'),market_feed,started_at
                raw=[tuple(r[k] for k in _BAR_FIELDS) for r in market_rows[symbol]]
            # JSON preserves exact integer/float input types, unlike equality of Python tuple keys.
            encoded=json.dumps(raw,separators=(',',':'))
            prepare=_daily_market if prepare_daily and market_rows is not None else _daily_market.__wrapped__
            template,snapshot=prepare(symbol,feed,data_start,last,encoded)
            frame=template.copy(deep=True)
            if not compiled:
                asset = Asset(symbol=symbol, asset_type='stock')
                pandas_data[asset] = Data(asset, frame, timestep='day')
            sources.append({'symbol': symbol, 'barCount': len(frame), 'provider':provider,
                            'feed':feed, 'fetchedAt':fetched, 'timeframe':'1Day',
                            'start':frame.index[0].isoformat(),'end':frame.index[-1].isoformat()})
            input_snapshot.append({'symbol':symbol,'bars':json.loads(snapshot)})
        if compiled:
            from app.python_models.quant_pine import workbench_daily
            supplied=market_rows[names[0]] if market_rows is not None else [
                dict(timestamp=t.isoformat(),availableAfter=(t+pd.Timedelta(hours=20)).isoformat(),**r)
                for t,r in frame.to_dict('index').items()]
            # Keep the same decision clock as the pinned strategy. A synthetic
            # path starts just before its first bar. History starts at its anchor.
            bars=[]
            for candle in supplied:
                day=pd.Timestamp(candle['timestamp']).tz_convert(zone).date()
                if day<last:
                    bars.append(dict(candle,session=day.isoformat()))
            start_index=next((i for i,b in enumerate(bars)
                              if b['session']>first.isoformat() or (synthetic_forward and b['session']==first.isoformat())),len(bars))
            config=dict(bot=bot,engine=bot,settings=settings.model_dump(),allocation=base_allocation_percent)
            run=workbench_daily(names[0],bars,start_index,config,capital,fee_bps,context_at)
            return dict(run,bot=bot,symbols=names,start=start,endExclusive=end,botSettings=settings.model_dump(),
                parameters={'buy_symbol':names[0]} if bot=='buy_and_hold' else {},
                mode='synthetic_forward_simulation' if synthetic_forward else 'historical_simulation_only',
                startedAt=started_at,completedAt=datetime.now(timezone.utc).isoformat(),dataCutoffExclusive=finish.isoformat(),
                inputSnapshotSha256=hashlib.sha256(json.dumps(input_snapshot,sort_keys=True,
                    separators=(',',':'),allow_nan=False).encode()).hexdigest(),
                _inputSnapshot=input_snapshot,sources=sources,
                costs=dict(feeBpsPerSide=fee_bps,slippagePerSharePerSide=slippage_per_share),
                computeSeconds=round(perf_counter()-started,3),
                limitations=['Projected prices on one saved forecast path.' if synthetic_forward else
                             'Simulated daily fills on historical candles. Corporate actions and dividends are excluded.'])
        from lumibot.backtesting import PandasDataBacktesting
        from lumibot.entities import TradingFee, TradingSlippage
        from lumibot.example_strategies.stock_buy_and_hold import BuyAndHold
        from lumibot.example_strategies.stock_momentum import Momentum

        class PandasMomentum(Momentum):
            def get_assets_momentums(self):
                return [{'symbol': asset.symbol,
                         'return': bars.get_momentum(num_periods=self.period),
                         'price': float(bars.df['close'].iloc[-1])}
                        for asset, bars in self.get_bars(self.symbols, self.period + 2, timestep='day').items()]

        strategy_class = BuyAndHold if bot == 'buy_and_hold' else PandasMomentum
        parameters = {'buy_symbol': names[0]} if bot == 'buy_and_hold' else {'symbols': names}
        public_parameters=parameters
        if bot in TWO_SYMBOL_BOTS:
            from lumibot.example_strategies.drift_rebalancer import DriftRebalancer
            strategy_class=DriftRebalancer
            weight=Decimal(str(settings.targetPercent))/100 if bot=='drift_rebalancer' else Decimal('0.60')
            weights=[weight,1-weight]
            threshold=Decimal(str(settings.driftPercent))/100
            parameters=dict(market='NYSE',sleeptime='1D',drift_type='absolute',drift_threshold=str(threshold),
                order_type='market',portfolio_weights=[dict(base_asset=Asset(symbol=name,asset_type='stock'),weight=value)
                                                       for name,value in zip(names,weights,strict=True)])
            public_parameters=dict(weights=dict(zip(names,map(float,weights),strict=True)),driftThreshold=float(threshold))
        if constituents is not None:
            from lumibot.strategies import Strategy
            from app.python_models.workbench_portfolio import portfolio_strategy
            strategy_class=portfolio_strategy(Strategy,constituents,market_rows,capital,fee_bps,trace)
            parameters=public_parameters={}
        elif indicator_bot or managed_hold or context_at:
            from lumibot.strategies import Strategy
            if market_rows:
                signal_bars=market_rows[names[0]]
            else:
                signal_bars=[dict(timestamp=t.isoformat(),availableAfter=(t+pd.Timedelta(hours=20)).isoformat(),**r)
                             for t,r in frame.to_dict('index').items()]
            quote_at = None
            if paper_limit:
                from app.python_models.alpaca_market_data import read_last_equity_quote
                read_quote = quote_reader or read_last_equity_quote
                schedule = calendars.get_calendar('NYSE').schedule(start_date=data_start,end_date=last-timedelta(days=1))
                sessions = {stamp.date(): (row['market_open'], row['market_close'])
                            for stamp, row in schedule.iterrows()}

                def close_window(day):
                    market_open, market_close = sessions[day]
                    lower = max(market_open, market_close - timedelta(seconds=paper_limit['quoteMaxAgeSeconds']))
                    return lower, market_close

                def quote_at(day):
                    if day not in sessions:
                        return None
                    lower, market_close = close_window(day)
                    return read_quote(AlpacaInstrumentRef(names[0]), start=lower.isoformat(),
                                      end=market_close.isoformat())

            strategy_class = strategy_for(Strategy if indicator_bot else strategy_class,
                bot,names[0],signal_bars,settings,context_at,trace,quote_at=quote_at,
                capital_limit_percent=paper_limit['capitalLimitPercent'] if paper_limit else None,
                base_allocation_percent=(paper_limit or {}).get('baseAllocationPercent',base_allocation_percent),
                fast_exit=(paper_limit or {}).get('fastExit',False), count_at=count_at,
                trend_protection=bot=='frogtrader' and bool((paper_limit or {}).get('trendPyramids')),
                count_actions=count_actions,paper_side=paper_side,enable_pyramiding=enable_pyramiding,
                count_entries=count_entries,count_exits=count_exits,count_adds=count_adds,unit_quantity=unit_quantity,
                count_thresholds=count_thresholds,action_opportunities=action_opportunities,fee_bps=fee_bps,
                volatility_entry_at=volatility_entry_at,volatility_pyramid_at=volatility_pyramid_at,
                volatility_research=volatility_research,prepare_daily=prepare_daily)
            if indicator_bot: parameters=public_parameters={}
        if synthetic_forward:
            class SavedPathStrategy(strategy_class):
                @classmethod
                def verify_backtest_inputs(cls, backtesting_start, backtesting_end):
                    # Native backtests end at wall-clock now. A validated, immutable scenario has its own clock.
                    start_at=cls._normalize_backtest_datetime(backtesting_start)
                    end_at=cls._normalize_backtest_datetime(backtesting_end)
                    if end_at<=start_at or start_at!=engine_begin or end_at!=finish:
                        raise ValueError('The forecast evaluation must use the validated path dates.')
                    return start_at,end_at

            strategy_class=SavedPathStrategy
        funding_adjustments = []

        from lumibot.traders import Trader

        class CashLimitedTrader(Trader):
            def add_strategy(self, strategy):
                raw_adds = count_adds and (count_thresholds or {}).get('pyramid',{}).get('mode')=='raw'
                if bot=='frogtrader' or raw_adds or constituents is not None or (volatility_research or {}).get('harvest_sessions'):
                    _limit_stock_buy_fills(strategy.broker,funding_adjustments,protect_position_adds=True,
                                           portfolio=constituents is not None)
                else:
                    _limit_stock_buy_fills(strategy.broker,funding_adjustments)
                return super().add_strategy(strategy)

        with TemporaryDirectory(prefix='trading-backtest-') as scratch:
            root = Path(scratch)
            fees = [TradingFee(percent_fee=fee_bps / 10000)]
            slips = [TradingSlippage(amount=slippage_per_share)]
            metrics, strategy = strategy_class.run_backtest(
                PandasDataBacktesting, engine_begin, finish, pandas_data=pandas_data, parameters=parameters,
                budget=capital, benchmark_asset=None, risk_free_rate=0, auto_adjust=False,
                buy_trading_fees=fees, sell_trading_fees=fees,
                buy_trading_slippages=slips, sell_trading_slippages=slips,
                show_plot=False, show_tearsheet=False, save_tearsheet=False, show_indicators=False,
                show_progress_bar=False, quiet_logs=True, save_logfile=False, save_stats_file=True,
                trader_class=CashLimitedTrader,
                stats_file=str(root / 'stats.csv'), logfile='',
                trades_file=str(root / 'trades.csv'), settings_file=str(root / 'settings.json'),
                plot_file_html=str(root / 'plot.html'), indicators_file=str(root / 'indicators.html'),
            )
            stats = pd.read_csv(root / 'stats.csv') if (root / 'stats.csv').exists() else pd.DataFrame()
            if not isinstance(metrics, dict) or stats.empty:
                raise ApplicationToolError('lumibot_backtest_did_not_produce_results')
            if synthetic_forward:
                scored=_daily_sessions(first,last)
                observed={pd.Timestamp(value).date() if pd.Timestamp(value).tzinfo is None else
                          pd.Timestamp(value).tz_convert(zone).date() for value in stats['datetime']}
                if scored-observed:
                    missing=', '.join(day.isoformat() for day in sorted(scored-observed))
                    raise ApplicationToolError(f'Projected sessions missing from equity marks: {missing}.')
            equity = [] if stats.empty else json.loads(stats[[key for key in
                ['datetime', 'portfolio_value', 'cash', 'return'] if key in stats]].to_json(orient='records'))
            event_file = root/'events.csv'
            strategy.broker.export_trade_events_to_csv(str(event_file))
            events = pd.read_csv(event_file) if event_file.exists() and event_file.stat().st_size else pd.DataFrame()
            orders, fills = [], []
            for ordinal,event in events.iterrows():
                if event.get('event_kind')!='trade': continue
                stamp=pd.Timestamp(event['time'])
                stamp=stamp.tz_localize(zone) if stamp.tzinfo is None else stamp.tz_convert(zone)
                receipt=dict(id=int(ordinal),orderId=str(event['identifier']),timestamp=stamp.isoformat(),
                    session=stamp.date().isoformat(),symbol=event['symbol'],side=event['side'],status=event['status'],
                    orderType=str(event.get('type') or ''))
                if constituents is not None:
                    receipt['constituentId']=strategy.order_owners[receipt['orderId']]
                orders.append(receipt)
                if event['status'] in ('fill','partial_fill') and float(event['price'])>0 and float(event['filled_quantity'])>0:
                    cost=event.get('trade_cost')
                    fills.append(dict(receipt,price=float(event['price']),quantity=float(event['filled_quantity']),
                                      tradeCost=float(cost) if pd.notna(cost) else None))
            return {'engine': 'LumiBot', 'version': version('lumibot'), 'bot': bot,
                'mode': 'synthetic_forward_simulation' if synthetic_forward else 'historical_simulation_only',
                'orders':orders,'fills':fills,'decisions':trace,'botSettings':settings.model_dump() if indicator_bot else {},
                **({'constituentWeights':{key:config['weight'] for key,config in constituents.items()},
                    'reservationRejectedOrderIds':strategy.funding_rejections} if constituents is not None else {}),
                'fundingAdjustments':funding_adjustments,
                'symbols': names, 'start': start, 'endExclusive': end, 'initialCapital': capital,
                'parameters': public_parameters, 'startedAt': started_at,
                'completedAt': datetime.now(timezone.utc).isoformat(),
                'dataCutoffExclusive': finish.isoformat(),
                'inputSnapshotSha256': hashlib.sha256(json.dumps(input_snapshot, sort_keys=True,
                    separators=(',', ':'), allow_nan=False).encode()).hexdigest(),
                '_inputSnapshot': input_snapshot,
                'endingPortfolioValue': float(strategy.get_portfolio_value()), 'sources': sources,
                'costs': {'feeBpsPerSide': fee_bps, 'slippagePerSharePerSide': slippage_per_share},
                'metrics': json.loads(json.dumps(metrics, default=str), parse_constant=lambda _: None), 'equity': equity,
                'computeSeconds': round(perf_counter() - started, 3), 'brokerOrdersSubmitted': False,
                'limitations': (['Projected results on one saved underlying path. Model prices and modeled fills.']
                    if synthetic_forward else ['Historical simulation, not a live or paper broker fill.',
                    f"Raw Alpaca {sources[0]['feed'].upper()} bars; corporate actions and dividends are not modeled.",
                    'Upstream daily-bar fill assumptions and two-day momentum example are retained.',
                    'Historical reads are retrieved now, not a point-in-time archived data vintage.',
                    'No independent predictive-accuracy or profitability claim follows from this run.'])}
    except ApplicationToolError:
        raise
    except Exception as error:
        engine='pinewasm' if compiled else 'lumibot'
        raise ApplicationToolError(f'{engine}_backtest_failed:{type(error).__name__}') from error
    finally:
        _RUN_LOCK.release()


def _public_backtest(row) -> dict:
    return {**row['snapshot']['result'], 'backtestId': str(row['lifecycle_run_id']),
            'producerCardId': row['card_id'], 'cardRevisionId': str(row['card_revision_id']),
            'sourceExecution': row['source_execution'], 'savedAt': row['created_at'].isoformat()}


_BACKTEST_OMITTED_KEYS = ('equity', 'orders', 'fills', 'decisions', 'botSettings', 'parameters',
                          'fundingAdjustments', 'reservationRejectedOrderIds', 'constituentWeights',
                          'sources', 'inputSnapshotSha256', 'computeSeconds', 'dataCutoffExclusive',
                          'startedAt', 'completedAt', 'brokerOrdersSubmitted', 'version', 'mode',
                          'producerCardId', 'cardRevisionId', 'sourceExecution')


def compact_backtest(payload: dict) -> dict:
    """Small summary of one retained backtest with identity, metrics and P&L first.

    The equity series and per-order records make a full result large enough to spill a Card's
    tool output to a file the agent cannot read. This keeps the numbers an agent reports on
    (backtestId, metrics, trades, P&L, drawdown, costs) and counts what it left out; read the
    full simulation with compact=false."""
    metrics = payload.get('metrics') if isinstance(payload.get('metrics'), dict) else {}
    equity = payload.get('equity') if isinstance(payload.get('equity'), list) else []
    fills = payload.get('fills') if isinstance(payload.get('fills'), list) else []
    orders = payload.get('orders') if isinstance(payload.get('orders'), list) else []
    initial = payload.get('initialCapital')
    ending = payload.get('endingPortfolioValue')
    pnl = (round(float(ending) - float(initial), 2)
           if isinstance(initial, (int, float)) and isinstance(ending, (int, float)) else None)
    drawdown = metrics.get('max_drawdown', metrics.get('maxDrawdown'))
    return {
        'backtestId': payload.get('backtestId'),
        'bot': payload.get('bot'),
        'symbols': payload.get('symbols'),
        'start': payload.get('start'),
        'endExclusive': payload.get('endExclusive'),
        'totalReturn': metrics.get('total_return', metrics.get('totalReturn')),
        'pnl': pnl,
        'maxDrawdown': drawdown,
        'trades': len(fills),
        'metrics': metrics,
        'initialCapital': initial,
        'endingPortfolioValue': ending,
        'orderCount': len(orders),
        'equityPoints': len(equity),
        'equityFirst': equity[0] if equity else None,
        'equityLast': equity[-1] if equity else None,
        'engine': payload.get('engine'),
        'costs': payload.get('costs'),
        'limitations': payload.get('limitations'),
        'savedAt': payload.get('savedAt'),
        'detailOmitted': sorted(key for key in _BACKTEST_OMITTED_KEYS if key in payload),
        'detailSections': {key: len(payload.get(key) or []) if isinstance(payload.get(key), list) else 0
                           for key in ('equity', 'orders', 'fills', 'decisions')},
    }


def backtest_section(payload: dict, section: str, offset: int, limit: int) -> dict:
    """Return the compact identity and metrics plus one bounded page of saved evidence."""
    if section not in ('equity', 'orders', 'fills', 'decisions'):
        raise ApplicationToolError('backtest_section_invalid')
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 40:
        raise ApplicationToolError('backtest_page_invalid')
    rows = payload.get(section)
    rows = rows if isinstance(rows, list) else []
    page = compact_backtest(payload)
    page.update(section=section, offset=offset, limit=limit, total=len(rows),
                items=rows[offset:offset + limit],
                nextOffset=offset + limit if offset + limit < len(rows) else None)
    return page


def _saved_strategy_inputs(saved: dict):
    """Return the executable engine, settings and optional rule strategy for a saved bot."""
    from app.python_models.workbench_bots import BotSettings
    if saved.get('baseBot') and isinstance(saved.get('settings'), dict):
        return saved['baseBot'], BotSettings.model_validate(saved['settings']), None
    rules = StrategyRules.model_validate(saved['template'])
    return 'custom_indicator', BotSettings(strategy=rules), rules


def _run_and_retain(project_id, deck_id, card_id, execution, bot, symbols, start, end,
                    capital, fee_bps, slippage_per_share, *, forecast_id=None, path_index=None, historical_id=None,
                    ticker_id=None, optimization_study=None, optimization_solution=None, ticker_forecast=None) -> dict:
    saved = resolve_bot(bot, project_id, deck_id) if bot not in _BOTS else None
    known = saved_bot_ids(project_id, deck_id)
    names, first, last = _inputs(bot, symbols, start, end, capital, fee_bps, slippage_per_share,
                                 known_bots=known)
    historical_request = dict(bot=bot, symbols=names, start=first.isoformat(), end=last.isoformat(),
                   capital=capital, fee_bps=fee_bps, slippage_per_share=slippage_per_share)
    run_inputs=dict(historical_request)
    if bool(optimization_study)!=bool(optimization_solution):
        raise ApplicationToolError('Provide both the bot optimization study and its frozen validation receipt.')
    if optimization_study:
        if len(names)!=1:
            raise ApplicationToolError('A saved optimizer configuration belongs to one ticker.')
        historical_request.update(optimizationStudyId=optimization_study,optimizationSolution=optimization_solution)
    if (path_index is not None or historical_id is not None) and not forecast_id:
        raise ApplicationToolError('A saved forecast ID is required for forward simulation.')
    if forecast_id and (len(names)!=1 or bot in (*TWO_SYMBOL_BOTS,'momentum_rotation')):
        raise ApplicationToolError('A single-underlying strategy is required for forward simulation.')
    request = dict(historical_request)
    if forecast_id:
        request.update(forecastId=forecast_id, pathIndex=path_index, historicalBacktestId=historical_id)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT card.current_revision_id, revision.runtime_profile FROM ag_catalog.agent_cards card
               JOIN ag_catalog.agent_card_revisions revision ON revision.revision_id=card.current_revision_id
               WHERE card.project_id=%s AND card.deck_id=%s AND card.card_id=%s
                 AND revision.runtime_kind='hermes' AND revision.runtime_mode='delegate' AND revision.enabled
                 AND EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants g
                             WHERE g.revision_id=card.current_revision_id AND g.grant_kind='tool'
                               AND g.grant_id='trading.backtest')""",
            (project_id, deck_id, card_id),
        )
        card = cursor.fetchone()
        if not card or card['runtime_profile']!='quant-analyst':
            raise ApplicationToolError('backtest_card_grant_required')
        if ticker_id is None:
            execution = _execution_reference(execution, card['runtime_profile'])
        else:
            cursor.execute("""SELECT ticker_id FROM ag_catalog.trading_ticker_mandates
                WHERE project_id=%s AND deck_id=%s AND ticker_id=%s AND symbol=%s
                AND status='monitoring' AND mandate->>'direction'='long'""",(project_id,deck_id,ticker_id,names[0]))
            if not forecast_id or not cursor.fetchone():
                raise TradingBoundaryError('An active long ticker mandate and saved forecast are required.')
            execution=dict(runtime='ticker_qualification',profile='quant-analyst',tickerId=str(ticker_id),
                           forecastId=forecast_id,strategy=bot)
        previous_key = hashlib.sha256(json.dumps(execution, sort_keys=True).encode()).hexdigest()
        key = hashlib.sha256(json.dumps([execution,request],sort_keys=True).encode()).hexdigest() if ticker_id else previous_key
        try:
            cursor.execute(
                """SELECT * FROM ag_catalog.trading_lifecycle_runs
                   WHERE project_id=%s AND deck_id=%s AND card_id=%s
                     AND (idempotency_key=%s OR (idempotency_key=%s AND snapshot->'request'=%s::jsonb))
                   ORDER BY created_at LIMIT 1""",
                (project_id, deck_id, card_id, key, previous_key, json.dumps(request,allow_nan=False)),
            )
            existing = cursor.fetchone()
        except psycopg.Error:
            existing = None
        if existing:
            if existing['snapshot']['request'] != request:
                raise ApplicationToolError('backtest_execution_reference_conflict')
            return _public_backtest(existing)
    forecast = None
    if forecast_id:
        from app.python_models.trading_forecast_store import read_forecasts
        from app.python_models.trading_forward_scenarios import historical_end, path_inputs
        # The ticker pass has already read this exact immutable vintage through
        # the scoped forecast owner. Ordinary Card requests always read it here.
        if ticker_id and ticker_forecast is not None:
            forecast,prepared=ticker_forecast
            if (path_index is not None or forecast.get('marketData',{}).get('symbol')!=names[0]
                    or str(forecast.get('forecastId'))!=str(forecast_id)):
                raise ApplicationToolError('Saved forecast identity mismatch.')
        else:
            forecast=read_forecasts(project_id,deck_id,card_id,forecast_id)
            prepared=path_inputs(forecast,names[0],path_index)
        if last > historical_end(forecast):
            raise ApplicationToolError('Historical control extends beyond the forecast information cutoff.')
    optimized=None
    settings=None
    saved_rules=None
    allocation=None
    if optimization_study:
        from app.python_models.trading_forward_scenarios import validated_native_solution
        from app.python_models.workbench_bots import BotSettings
        as_of = forecast.get('issuedAt') or forecast.get('generatedAt') if forecast else datetime.now(timezone.utc)
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            optimized=validated_native_solution(cursor,project_id,deck_id,card_id,names[0],bot,
                                                 optimization_study,optimization_solution,as_of)
        settings=BotSettings.model_validate(optimized['effectiveSettings'])
        allocation=optimized['baseAllocationPercent']
        run_inputs['bot']=optimized['engine']
    elif saved is not None:
        run_inputs['bot'], settings, saved_rules = _saved_strategy_inputs(saved)
    if historical_id:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("""SELECT snapshot FROM ag_catalog.trading_lifecycle_runs
                WHERE project_id=%s AND deck_id=%s AND card_id=%s AND lifecycle_run_id=%s
                AND mode='local_backtest' AND status='completed'""",(project_id,deck_id,card_id,UUID(historical_id)))
            control=cursor.fetchone()
        if not control or control['snapshot']['request']!=historical_request:
            raise ApplicationToolError('The saved control must match bot, ticker, capital, dates and costs.')
        result=dict(control['snapshot']['result'])
        inputs=control['snapshot']['inputSnapshot']
    else:
        result = _run(**run_inputs,settings=settings,base_allocation_percent=allocation)
        inputs = result.pop('_inputSnapshot')
        if optimized:
            result.update(bot=bot,optimizationSource=optimized)
        elif saved is not None:
            result.update(bot=bot)
            if saved_rules is not None:
                result['strategy']=saved_rules.model_dump(mode='json')
    if (len(names)==1 and inputs and inputs[0].get('bars') and
            {'fills','start','endExclusive','initialCapital','endingPortfolioValue','costs'}.issubset(result)
            and all('high' in row and 'low' in row for row in inputs[0]['bars'])):
        from app.python_models.trading_forward_scenarios import episode_statistics
        bars=[dict(row,session=row['timestamp'][:10]) for row in inputs[0]['bars']]
        result['historicalPerformance']=episode_statistics(result,bars)
    if forecast is not None:
        from app.python_models.trading_forward_scenarios import evaluate_native_paths
        result['syntheticForward']=evaluate_native_paths(forecast,run_inputs['bot'],names[0],capital,
                                                         fee_bps,path_index,settings,allocation,prepared=prepared)
        result['syntheticForward']['historicalBacktestId']=historical_id
        if optimized:
            result['syntheticForward']['optimizationSource']=optimized
    snapshot = {'request': request, 'result': result, 'inputSnapshot': inputs}
    provenance = {'sources': result['sources'], 'inputSnapshotSha256': result['inputSnapshotSha256'],
                  'dataCutoffExclusive': result['dataCutoffExclusive']}
    record_id = str(uuid4())
    try:
        return _retain_backtest(project_id, deck_id, card_id, card, execution, key, names,
                                request, result, snapshot, provenance, record_id)
    except psycopg.Error:
        return {**result, 'producerCardId': card_id, 'cardRevisionId': str(card['current_revision_id']),
                'sourceExecution': execution, 'persistence': {'status': 'unconfirmed', 'reference': record_id,
                    'reason': 'Simulation completed; PostgreSQL retention was not confirmed. No broker execution is implied.'}}


def qualify_ticker_strategies(project, deck, quant, symbol, forecast_id, capital, *, end):
    """Advance one remaining native comparison per visit and reopen precise results on retry."""
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.trading_forecast_store import read_forecasts
    from app.python_models.trading_forward_scenarios import historical_end, path_inputs, native_optimizer_solutions

    symbol=symbol.strip().upper()
    if not forecast_id:
        raise TradingBoundaryError('The ticker needs a saved daily underlying forecast.')
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        role=require_evidence_card(cursor,project,deck,quant,'trading.backtest')
        if role['runtime_profile']!='quant-analyst':
            raise TradingBoundaryError('ticker_qualification_requires_saved_quant')
        cursor.execute("""SELECT ticker_id FROM ag_catalog.trading_ticker_mandates
            WHERE project_id=%s AND deck_id=%s AND symbol=%s AND status='monitoring' AND mandate->>'direction'='long'""",
            (project,deck,symbol))
        mandate=cursor.fetchone()
        if not mandate:
            return dict(status='unavailable',reason='No active long ticker mandate.',candidates=[])
        ticker_id=str(mandate['ticker_id'])
        lock_key=f'ticker-qualify/{project}/{deck}/{quant}/{ticker_id}/{forecast_id}'
        cursor.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS acquired',(lock_key,))
        if not cursor.fetchone()['acquired']:
            return dict(status='running',tickerId=ticker_id,forecastId=forecast_id,candidates=[])
        forecast=read_forecasts(project,deck,quant,forecast_id)
        prepared=path_inputs(forecast,symbol)
        last=historical_end(forecast)
        origin=last-timedelta(days=1)
        selection_end=date.fromisoformat(str(end)[:10])
        if selection_end<origin:
            raise TradingBoundaryError('Qualification cannot use a later forecast issue.')
        first=last-timedelta(days=365)
        selected=native_optimizer_solutions(cursor,project,deck,quant,symbol,forecast.get('issuedAt') or forecast.get('generatedAt'))
        bots=sorted((key for key in selected if key in card_backtest_bots(project,deck) and
                     key not in (*TWO_SYMBOL_BOTS,'momentum_rotation','buy_and_hold','custom_indicator')),
                    key=lambda key:(-selected[key]['historicalLossAdjustedEfficiency'],key))
        if not bots:
            return dict(status='unavailable',reason='awaiting_native_optimization',tickerId=ticker_id,
                        forecastId=forecast_id,completed=0,total=0,candidates=[])
        cursor.execute("""SELECT lifecycle_run_id, snapshot->'result' AS result FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='local_backtest'
              AND source_execution->>'runtime'='ticker_qualification' AND source_execution->>'tickerId'=%s
              AND source_execution->>'forecastId'=%s AND (snapshot->'request'->>'capital')::numeric=%s
              AND snapshot->'request'->>'start'=%s AND snapshot->'request'->>'end'=%s""",
              (project,deck,quant,ticker_id,forecast_id,capital,first.isoformat(),last.isoformat()))
        results={}
        for saved in cursor.fetchall():
            row=saved['result']
            key=row['bot']
            source=(row.get('syntheticForward') or {}).get('optimizationSource') or {}
            if key in selected and source.get('solutionId')==selected[key]['solutionId']:
                results[key]=dict(row,backtestId=str(saved['lifecycle_run_id']))
        remaining=next((key for key in bots if key not in results),None)
        if remaining:
            result=_run_and_retain(project,deck,quant,None,remaining,[symbol],first.isoformat(),last.isoformat(),
                                   capital,5,0,forecast_id=forecast_id,ticker_id=ticker_id,ticker_forecast=(forecast,prepared),
                                   optimization_study=selected[remaining]['studyId'],
                                   optimization_solution=selected[remaining]['solutionId'])
            if not result.get('backtestId'):
                return dict(status='unavailable',tickerId=ticker_id,reason='Bot comparison retention unconfirmed.',candidates=[])
            results[remaining]=result
    candidates=[]
    for key,r in results.items():
        forward=r.get('syntheticForward') or {}
        historical=r.get('historicalPerformance') or {}
        if (r.get('fills') and historical.get('lossAdjustedEfficiency') is not None
                and forward.get('lossAdjustedEfficiency') is not None and forward.get('completedPaths')):
            candidates.append(dict(bot=key,backtestId=r['backtestId'],historicalNet=historical['netProfit'],
                                   historicalEfficiency=historical['lossAdjustedEfficiency'],
                                   lossAdjustedEfficiency=forward['lossAdjustedEfficiency'],
                                   netProfit=forward['expectedNetProfit'],expectedCapitalUsd=forward['expectedCapitalUsd'],
                                   expectedLossUsd=forward['expectedLossUsd'],forecastId=forecast_id,
                                   completedPaths=forward['completedPaths']))
    candidates.sort(key=lambda r:(-r['lossAdjustedEfficiency'],-r['historicalEfficiency'],r['bot']))
    return dict(status='complete' if len(results)==len(bots) else 'partial',
                tickerId=ticker_id,forecastId=forecast_id,completed=len(results),total=len(bots),candidates=candidates)


def _retain_backtest(project_id, deck_id, card_id, card, execution, key, names,
                     request, result, snapshot, provenance, record_id):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """INSERT INTO ag_catalog.trading_lifecycle_runs
               (lifecycle_run_id, project_id, deck_id, card_id, card_revision_id, idempotency_key,
                mode, status, symbols, source_execution, data_provenance, snapshot, started_at, finished_at)
               VALUES (%s,%s,%s,%s,%s,%s,'local_backtest','completed',%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s)
               ON CONFLICT (project_id, deck_id, card_id, idempotency_key) DO NOTHING RETURNING *""",
            (record_id, project_id, deck_id, card_id, card['current_revision_id'], key,
             json.dumps(names), json.dumps(execution), json.dumps(provenance, allow_nan=False),
             json.dumps(snapshot, allow_nan=False), result['startedAt'], result['completedAt']),
        )
        saved = cursor.fetchone()
        if saved is None:
            cursor.execute(
                """SELECT * FROM ag_catalog.trading_lifecycle_runs
                   WHERE project_id=%s AND deck_id=%s AND card_id=%s AND idempotency_key=%s""",
                (project_id, deck_id, card_id, key),
            )
            saved = cursor.fetchone()
            if saved['snapshot']['request'] != request:
                raise ApplicationToolError('backtest_execution_reference_conflict')
    return _public_backtest(saved)


def read_backtest(project_id: str, deck_id: str, backtest_id: str) -> dict:
    try:
        identity = str(UUID(backtest_id))
    except (TypeError, ValueError):
        raise ApplicationToolError('backtest_id_invalid') from None
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT * FROM ag_catalog.trading_lifecycle_runs
               WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND status='completed' AND mode='local_backtest'""",
            (identity, project_id, deck_id),
        )
        row = cursor.fetchone()
    if row is None:
        raise ApplicationToolError('backtest_not_found')
    return _public_backtest(row)


async def trading_get_backtest(*, backtestId: str | None = None, studyId: str | None = None,
                              symbol: str | None = None, projectId: str, deckId: str,
                              _callerCardId: str | None = None, limit: int = 5, mode: str = '',
                              solution: str | None = None, compact: bool = False,
                              offset: int = 0, section: str | None = None) -> dict:
    if studyId:
        if backtestId or symbol or mode or not _callerCardId:
            raise TradingBoundaryError('Choose one exact Quant study ID.')
        from app.python_models.quant_count_studies import read_study_summary
        result = await asyncio.to_thread(read_study_summary, projectId, deckId, _callerCardId, studyId)
        if solution:
            match = next((row for row in result['solutions'] if row['id'] == solution), None)
            if match is None:
                raise TradingBoundaryError('This study has no configuration with that receipt ID.')
            result['solutions'] = [match]
        return result
    if solution:
        raise TradingBoundaryError('Supply a study ID to read an exact configuration receipt.')
    if symbol:
        if backtestId or not _callerCardId: raise TradingBoundaryError('Choose one ticker lookup or one saved backtest ID.')
        from app.python_models.quant_optimization import ticker_results
        if not 1<=limit<=40: raise TradingBoundaryError('Select between 1 and 40 strategies.')
        result=await asyncio.to_thread(ticker_results,projectId,deckId,_callerCardId,symbol,mode,include_memory=True)
        result.pop('replay',None)
        result['totalStrategies']=len(result['ranking'])
        result['ranking']=result['ranking'][:limit]
        return result
    if not backtestId: raise TradingBoundaryError('Supply a ticker or a saved backtest ID.')
    payload = await asyncio.to_thread(read_backtest, projectId, deckId, backtestId)
    if section is not None:
        return backtest_section(payload, section, offset, limit)
    return compact_backtest(payload) if compact else payload


async def trading_backtest(*, bot: str, symbols: list[str], start: str, end: str,
                           capital: float, projectId: str, deckId: str, _callerCardId: str,
                           _sourceExecution: dict, fee_bps: float = 0, slippage_per_share: float = 0,
                           forecastId: str | None = None, pathIndex: int | None = None,
                           historicalBacktestId: str | None = None, optimizationStudyId: str | None = None,
                           optimizationSolution: str | None = None) -> dict:
    try:
        if bot not in card_backtest_bots(projectId, deckId):
            raise ApplicationToolError('backtest_bot_or_symbols_invalid')
        return await asyncio.to_thread(_run_and_retain, projectId, deckId, _callerCardId,
            _sourceExecution, bot, symbols, start, end, capital, fee_bps, slippage_per_share,
            forecast_id=forecastId,path_index=pathIndex,historical_id=historicalBacktestId,
            optimization_study=optimizationStudyId,optimization_solution=optimizationSolution)
    except (TradingBoundaryError, ApplicationToolError, OSError, ValueError, psycopg.Error) as error:
        reference = {"bot": bot, "symbols": symbols, "start": start, "end": end, "capital": capital,
                     "fee_bps": fee_bps, "slippage_per_share": slippage_per_share}
        return quant_diagnostic("trading.backtest", error, reference,
                                "Check the installed strategy, completed daily bars and simulation inputs, then retry.")
