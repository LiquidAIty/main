"""Bounded use of installed LumiBot strategies, with historical simulation only."""
# Entity: Trading
# Relationship: Runs bounded upstream LumiBot simulations under saved Card authority and reports optional retention separately without broker execution or a scheduler.
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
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

_RUN_LOCK = Lock()
_BOTS = {
    'supertrend_long': {
        'name':'Supertrend · long/flat', 'implementation':'LumiBot historical daily strategy',
        'rules':'Hold long after an up-state on a completed ATR(10), multiplier 3 Supertrend bar; exit after a down-state.',
        'symbols':'One US stock/ETF.'},
    'channel_20_10': {
        'name':'Turtle', 'implementation':'Local LumiBot strategy',
        'rules':'Long-only daily breakout. System 1 uses 20/10 channels; System 2 uses 55/20. N sizes units, sets the protective stop and spaces additions.',
        'symbols':'One US stock/ETF.'},
    'frogtrader': {
        'name':'FrogTrader', 'implementation':'LumiBot historical daily strategy',
        'rules':'Donchian breakout at unscaled ATR-risk size. Confidence Count targets added exposure and adapts exits alongside the Donchian channel exit.',
        'symbols':'One US stock/ETF.'},
    'buy_and_hold': {
        'name': 'Buy and hold', 'implementation': 'lumibot.example_strategies.stock_buy_and_hold.BuyAndHold',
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
CARD_BACKTEST_BOTS = ('buy_and_hold','momentum_rotation','supertrend_long','channel_20_10')


async def trading_list_bots() -> dict:
    return {'engine': 'LumiBot', 'version': version('lumibot'), 'mode': 'historical_simulation_only',
            'bots': [{'id': key, 'cardBacktest': key in CARD_BACKTEST_BOTS, **value} for key, value in _BOTS.items()
                     if not archived_daily_strategy(key)],
            'orderSubmission': 'disabled', 'timeframes': ['1Day'],
            'parameters': ['symbols', 'start', 'end', 'capital', 'fee_bps', 'slippage_per_share'],
            'limitations': ['Entries with cardBacktest=false run in the manual Trading Workbench.',
                            'The installed daily market and stop fills support fees but require zero configured slippage.',
                            'No arbitrary Python, live broker run, options, or futures in this bounded tool.']}


def _inputs(bot, symbols, start, end, capital, fee_bps, slippage_per_share, completed_window=False,
            *, continuous_bot_history=False, portfolio=False):
    if archived_daily_strategy(bot):
        raise ApplicationToolError('backtest_strategy_archived')
    if (not portfolio and bot not in _BOTS) or not isinstance(symbols, list) or any(not isinstance(value, str) for value in symbols):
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
            or last > today + timedelta(days=int(completed_window))):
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


def _run(bot, symbols, start, end, capital, fee_bps, slippage_per_share, *, market_rows=None, context_at=None,
         settings=None, paper_limit=None, count_at=None, quote_reader=None, count_actions=False,
         enable_pyramiding=None, count_entries=False, count_exits=None, count_adds=None, unit_quantity=None,
         count_thresholds=None, action_opportunities=None, market_feed='iex', base_allocation_percent=None,
         volatility_entry_at=None, volatility_pyramid_at=None, continuous_bot_history=False,
         volatility_research=None, constituents=None) -> dict:
    from app.python_models.workbench_bots import BotSettings, strategy_for
    settings = settings or BotSettings()
    if bot in TEMPLATES and settings.strategy is None:
        settings = settings.model_copy(update={'strategy':StrategyRules.model_validate(TEMPLATES[bot]['template'])})
    if settings.strategy and archived_daily_strategy(bot,settings.strategy.model_dump(mode='json')):
        raise ApplicationToolError('backtest_strategy_archived')
    trace = []
    if continuous_bot_history and (market_rows is None or any((paper_limit, count_at, count_actions, count_entries,
            count_exits, count_adds, volatility_entry_at, volatility_pyramid_at))):
        raise ApplicationToolError('continuous_history_requires_saved_bot_only_replay')
    names, first, last = _inputs(bot, symbols, start, end, capital, fee_bps, slippage_per_share,
                                 market_rows is not None, continuous_bot_history=continuous_bot_history,
                                 portfolio=constituents is not None)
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
    if not _RUN_LOCK.acquire(blocking=market_rows is not None):
        raise ApplicationToolError('backtest_busy_no_request_queued')
    try:
        import pandas as pd
        import pandas_market_calendars as calendars
        from lumibot.backtesting import PandasDataBacktesting
        from lumibot.entities import Asset, Data, TradingFee, TradingSlippage
        from lumibot.example_strategies.stock_buy_and_hold import BuyAndHold
        from lumibot.example_strategies.stock_momentum import Momentum

        class PandasMomentum(Momentum):
            # The installed example's Bars.get_last_price uses Series[-1], which
            # pandas 3 treats as a label. Preserve its rules; read the final row positionally.
            def get_assets_momentums(self):
                return [{'symbol': asset.symbol,
                         'return': bars.get_momentum(num_periods=self.period),
                         'price': float(bars.df['close'].iloc[-1])}
                        for asset, bars in self.get_bars(self.symbols, self.period + 2, timestep='day').items()]

        started = perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()
        zone = 'America/New_York'
        indicator_bot = bot in INDICATOR_BOTS
        managed_hold=bot=='buy_and_hold' and (count_at is not None or enable_pyramiding is not None or unit_quantity is not None
                                            or base_allocation_percent is not None or volatility_entry_at is not None or volatility_research
                                            or bool(settings.strategy and settings.strategy.pyramid))
        data_start = first - timedelta(days=150 if indicator_bot or managed_hold or constituents is not None else 14)
        begin = pd.Timestamp(first, tz=zone).to_pydatetime()
        finish = pd.Timestamp(last, tz=zone).to_pydatetime()
        calendar = calendars.get_calendar('NYSE')
        expected = set(calendar.valid_days(start_date=data_start,
                       end_date=last - timedelta(days=1)).date)
        pandas_data, sources, input_snapshot = {}, [], []
        for symbol in names:
            if market_rows is None:
                history = get_historical_bars(AlpacaInstrumentRef(symbol=symbol), timeframe='1Day',
                    start=pd.Timestamp(data_start, tz=zone).isoformat(), end=finish.isoformat(), limit=1000)
            else:
                from app.python_models.alpaca_market_data import HistoricalBars, MarketBar
                history = HistoricalBars('alpaca',market_feed,symbol,'1Day','available',started_at,
                    bars=[MarketBar(**{field:r[field] for field in ('timestamp','open','high','low','close','volume')})
                          for r in market_rows[symbol]])
            if history.status != 'available' or history.truncated:
                raise ApplicationToolError(f'backtest_history_unavailable:{symbol}:{history.status}')
            frame = pd.DataFrame([{'datetime': row.timestamp, 'open': row.open, 'high': row.high,
                'low': row.low, 'close': row.close, 'volume': row.volume} for row in history.bars])
            if frame.empty:
                raise ApplicationToolError(f'backtest_empty_history:{symbol}')
            frame.index = pd.to_datetime(frame.pop('datetime'), utc=True).dt.tz_convert(zone)
            frame = frame.sort_index()
            # Alpaca's end bound is inclusive; this operation's simulation end is exclusive.
            frame = frame[(frame.index.date >= data_start) & (frame.index.date < last)]
            if frame.index.has_duplicates or set(frame.index.date) != expected:
                raise ApplicationToolError(f'backtest_daily_calendar_gap_or_duplicate:{symbol}')
            values = frame[['open', 'high', 'low', 'close', 'volume']]
            if not all(math.isfinite(float(value)) for value in values.to_numpy().ravel()) \
                    or (frame[['open', 'high', 'low', 'close']] <= 0).any().any() \
                    or (frame.volume < 0).any() or (frame.high < frame[['open', 'close', 'low']].max(axis=1)).any() \
                    or (frame.low > frame[['open', 'close']].min(axis=1)).any():
                raise ApplicationToolError(f'backtest_invalid_bars:{symbol}')
            asset = Asset(symbol=symbol, asset_type='stock')
            pandas_data[asset] = Data(asset, frame, timestep='day')
            sources.append({'symbol': symbol, 'barCount': len(frame), 'provider': history.provider,
                            'feed': history.feed, 'fetchedAt': history.fetchedAt, 'timeframe': '1Day',
                            'start': frame.index[0].isoformat(), 'end': frame.index[-1].isoformat()})
            input_snapshot.append({'symbol': symbol, 'bars': json.loads(
                frame.reset_index(names='timestamp').to_json(orient='records', date_format='iso'))})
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
                schedule = calendar.schedule(start_date=data_start,end_date=last-timedelta(days=1))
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
                volatility_research=volatility_research)
            if indicator_bot: parameters=public_parameters={}
        funding_adjustments = []

        from lumibot.traders import Trader

        class CashLimitedTrader(Trader):
            def add_strategy(self, strategy):
                raw_adds = count_adds and (count_thresholds or {}).get('pyramid',{}).get('mode')=='raw'
                if bot=='frogtrader' or raw_adds or constituents is not None:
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
                PandasDataBacktesting, begin, finish, pandas_data=pandas_data, parameters=parameters,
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
            return {'engine': 'LumiBot', 'version': version('lumibot'), 'bot': bot, 'mode': 'historical_simulation_only',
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
                'limitations': ['Historical simulation, not a live or paper broker fill.',
                    f"Raw Alpaca {sources[0]['feed'].upper()} bars; corporate actions and dividends are not modeled.",
                    'Upstream daily-bar fill assumptions and two-day momentum example are retained.',
                    'Historical reads are retrieved now, not a point-in-time archived data vintage.',
                    'No independent predictive-accuracy or profitability claim follows from this run.']}
    except ApplicationToolError:
        raise
    except Exception as error:
        raise ApplicationToolError(f'lumibot_backtest_failed:{type(error).__name__}') from error
    finally:
        _RUN_LOCK.release()


def _public_backtest(row) -> dict:
    return {**row['snapshot']['result'], 'backtestId': str(row['lifecycle_run_id']),
            'producerCardId': row['card_id'], 'cardRevisionId': str(row['card_revision_id']),
            'sourceExecution': row['source_execution'], 'savedAt': row['created_at'].isoformat()}


def _run_and_retain(project_id, deck_id, card_id, execution, bot, symbols, start, end,
                    capital, fee_bps, slippage_per_share) -> dict:
    names, first, last = _inputs(bot, symbols, start, end, capital, fee_bps, slippage_per_share)
    request = dict(bot=bot, symbols=names, start=first.isoformat(), end=last.isoformat(),
                   capital=capital, fee_bps=fee_bps, slippage_per_share=slippage_per_share)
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
        if not card:
            raise ApplicationToolError('backtest_card_grant_required')
        execution = _execution_reference(execution, card['runtime_profile'])
        key = hashlib.sha256(json.dumps(execution, sort_keys=True).encode()).hexdigest()
        try:
            cursor.execute(
                """SELECT * FROM ag_catalog.trading_lifecycle_runs
                   WHERE project_id=%s AND deck_id=%s AND card_id=%s AND idempotency_key=%s""",
                (project_id, deck_id, card_id, key),
            )
            existing = cursor.fetchone()
        except psycopg.Error:
            existing = None
        if existing:
            if existing['snapshot']['request'] != request:
                raise ApplicationToolError('backtest_execution_reference_conflict')
            return _public_backtest(existing)
    result = _run(**request)
    inputs = result.pop('_inputSnapshot')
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
                              solution: str | None = None) -> dict:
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
        result=await asyncio.to_thread(ticker_results,projectId,deckId,_callerCardId,symbol,mode)
        result.pop('replay',None)
        result['totalStrategies']=len(result['ranking'])
        result['ranking']=result['ranking'][:limit]
        return result
    if not backtestId: raise TradingBoundaryError('Supply a ticker or a saved backtest ID.')
    return await asyncio.to_thread(read_backtest, projectId, deckId, backtestId)


async def trading_backtest(*, bot: str, symbols: list[str], start: str, end: str,
                           capital: float, projectId: str, deckId: str, _callerCardId: str,
                           _sourceExecution: dict, fee_bps: float = 0, slippage_per_share: float = 0) -> dict:
    try:
        return await asyncio.to_thread(_run_and_retain, projectId, deckId, _callerCardId,
            _sourceExecution, bot, symbols, start, end, capital, fee_bps, slippage_per_share)
    except (TradingBoundaryError, ApplicationToolError, OSError, ValueError, psycopg.Error) as error:
        reference = {"bot": bot, "symbols": symbols, "start": start, "end": end, "capital": capital,
                     "fee_bps": fee_bps, "slippage_per_share": slippage_per_share}
        return quant_diagnostic("trading.backtest", error, reference,
                                "Check the installed strategy, completed daily bars and simulation inputs, then retry.")
