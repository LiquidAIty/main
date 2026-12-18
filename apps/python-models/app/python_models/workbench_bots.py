# Entity: Automated Trading Bots
# Relationship: Provides the executable daily bot implementations and dispatch, including the channel_20_10/Turtle strategy, while preserving each bot-specific Entity above and below.
# Entity: Trading
# Relationship: Composes daily LumiBot entries, protective exits, and Count-based position management.
# Entity: Turtle
# Relationship: Implements the channel breakout and exit signals, N-based sizing and pyramiding for channel_20_10.
# Entity: FrogTrader
# Relationship: Applies the daily Donchian strategy with ATR sizing and optional trend protection for FrogTrader.
# Entity: RSI mean reversion
# Relationship: Validates the daily RSI configuration and evaluates its selected template against the market prefix.
# Entity: Confidence Count
# Relationship: Applies Count thresholds and tracks filled Count lots for independent reductions and structural Harvest.

from dataclasses import dataclass, field
from functools import lru_cache
from math import floor, isfinite
from threading import Lock
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from app.python_models.indicator_bot_rules import RuleGroup, StrategyRules, TEMPLATES, evaluate


ATR_TRAIL_EXITS = ('atr_trailing', 'count_armed_atr')


class BotSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    system: Literal[1,2] = 1
    donchianEntryLength: int = Field(20,ge=2,le=120)
    donchianExitLength: int = Field(10,ge=2,le=120)
    frogPyramidMode: Literal['raw','adaptive'] = 'raw'
    frogAtrStop: bool = False
    atrLength: int = Field(20,ge=2,le=60)
    unitRiskPercent: float = Field(1,gt=0,le=5)
    stopN: float = Field(2,gt=0,le=10)
    addN: float = Field(.5,gt=0,le=5)
    maxUnits: int = Field(4,ge=1,le=8)
    trendLength: int = Field(10,ge=2,le=60)
    trendMultiplier: float = Field(3,gt=0,le=12)
    targetPercent: float = Field(50,gt=0,lt=100)
    driftPercent: float = Field(5,gt=0,lt=100)
    strategy: StrategyRules | None = None


_paper_trader = None
_paper_trader_lock = Lock()


def _authorized_rsi_runs(project):
    from app.python_models.postgres import connect_postgres
    from psycopg.rows import dict_row

    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT r.card_id, r.deck_id, r.lifecycle_run_id, r.workflow_id, r.data_provenance,
                   opening.terms AS entry_terms
            FROM ag_catalog.trading_lifecycle_runs r
            LEFT JOIN ag_catalog.trading_assessments a ON a.project_id=r.project_id AND a.deck_id=r.deck_id
              AND a.workflow_id=r.workflow_id AND a.assessment_id=r.quant_evaluation_id
            LEFT JOIN LATERAL (
                SELECT e->'entryTerms' AS terms FROM jsonb_array_elements(r.lifecycle_events) e
                WHERE e->>'kind'='broker_order_acknowledged' AND e->>'action'='open' AND e ? 'entryTerms'
                LIMIT 1
            ) opening ON TRUE
            LEFT JOIN LATERAL (
                SELECT activation_mode FROM ag_catalog.trading_bot_run_contracts
                WHERE project_id=r.project_id AND deck_id=r.deck_id AND trader_card_id=r.card_id
                  AND contract_id::text=opening.terms->>'botContractId'
                ORDER BY revision DESC LIMIT 1
            ) bot_contract ON TRUE
            WHERE r.project_id=%s AND r.mode='broker_paper' AND r.status='running'
              AND (a.content->>'workbenchRunId' IS NOT NULL
                   OR r.data_provenance->'executedPlan'->>'workbenchRunId' IS NOT NULL
                   OR bot_contract.activation_mode='preauthorized')
              ORDER BY r.started_at""", (project,))
        return cursor.fetchall()


def manage_paper_rsi(project, observer):
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_market_snapshot
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_option_quotes import quote_time_preflight
    from app.python_models.trading_paper_orders import read_portfolio_order, submit_portfolio_order
    from app.python_models.trading_portfolio_plans import _portfolio_settings
    from app.python_models.trading_contract import TradingBoundaryError
    from alpaca.common.exceptions import APIError
    from psycopg.rows import dict_row

    if not observer.broker.api.get_clock().is_open:
        return []
    receipts = []
    for row in _authorized_rsi_runs(project):
        scope = (project, row['deck_id'], row['card_id'])
        data = row['data_provenance']
        selector = (data.get('planId'), data.get('revision'))
        reference = ({'execution_id': str(row['lifecycle_run_id'])}
                     if row.get('workflow_id') or data.get('executedPlan') or row.get('entry_terms') else {})
        try:
            position = read_portfolio_order(*scope, *selector, observer=observer, **reference)
            signal = position.get('paperBot') or {}
            action = signal.get('action')
            request = position.get('nextCloseRequestId') if action == 'SELL' else position.get('nextPyramidRequestId')
            if not request or action not in {'SELL', 'PYRAMID'}:
                continue
            quote = get_market_snapshot(AlpacaInstrumentRef(signal['symbol']))
            bid, ask = quote.latestQuoteBid, quote.latestQuoteAsk
            stale_seconds = data.get('staleDataSeconds')
            if stale_seconds is None:
                with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
                    stale_seconds = _portfolio_settings(cursor, *scope)['staleDataSeconds']
            freshness = quote_time_preflight(signal['symbol'], quote.quoteObservedAt, stale_seconds)
            if freshness['status'] != 'within_policy' or bid is None or ask is None or not 0 < bid <= ask:
                continue
            if action == 'SELL':
                receipt = submit_portfolio_order(*scope, *selector, 'close', int(position['openQuantity']), str(bid),
                                                 request, side='sell', observer=observer, exit_strategy=signal, **reference)
            else:
                receipt = submit_portfolio_order(*scope, *selector, 'pyramid', int(position['entry']['quantity']),
                                                 str(ask), request, side='buy', observer=observer, **reference)
            receipts.append(receipt)
        except (TradingBoundaryError, APIError, OSError, ValueError) as error:
            import logging
            logging.getLogger(__name__).warning('Paper RSI action not sent for plan %s: %s', selector[0], error)
    return receipts


def start_paper_rsi():
    from os import environ

    if environ.get('LUMIBOT_PAPER_RSI_ENABLED') != '1':
        return
    from app.python_models.trading_paper_orders import _observer
    from lumibot.strategies import Strategy
    from lumibot.traders import Trader

    global _paper_trader
    project = environ.get('ALPACA_PAPER_ORDER_PROJECT_ID')
    with _paper_trader_lock:
        if _paper_trader is not None or not project:
            return
        observer = _observer()

        class DailyPaperRsi(Strategy):
            def initialize(self):
                self.sleeptime = '1D'

            def on_trading_iteration(self):
                manage_paper_rsi(project, observer)

        trader = Trader(quiet_logs=True)
        trader.add_strategy(DailyPaperRsi(broker=observer.broker, name='DailyPaperRsi', benchmark_asset=None,
                                           should_backup_variables_to_database=False, save_logfile=False,
                                           should_send_summary_to_discord=False))
        trader.run_all_async()
        _paper_trader = trader


def stop_paper_rsi():
    global _paper_trader
    with _paper_trader_lock:
        if _paper_trader is not None:
            _paper_trader.stop_all()
            _paper_trader = None


def paper_rsi_running():
    return _paper_trader is not None


@dataclass
class ForecastContext:
    results: dict = field(default_factory=dict)
    required: tuple[str,...] = ()
    def entry(self, direction='BUY'):
        missing=[key for key in self.required if self.results.get(key,{}).get('status')!='complete'
                 or self.results[key].get('normalized',{}).get('direction') not in ('BUY','SELL','NO_TRADE')]
        if missing: return False,missing
        return all(self.results[key]['normalized']['direction']==direction for key in self.required),[]


def paper_rsi_setup(config, symbol):
    from app.python_models.trading_contract import TradingBoundaryError

    if config.get('bot') != 'rsi_mean_reversion' or config.get('symbol') != symbol or config.get('timeframe') != '1Day':
        raise TradingBoundaryError('paper_rsi_workbench_run_mismatch')
    settings_data = dict(config['botInputs']['settings'])
    if settings_data.get('strategy'):
        supplied = settings_data['strategy']
        # Read only the mechanical indicator settings from historical accepted setups.
        settings_data['strategy'] = {key: value for key, value in supplied.items()
                                     if key in StrategyRules.model_fields and key != 'forecast'}
    settings = BotSettings.model_validate(settings_data)
    rules = settings.strategy or StrategyRules.model_validate(TEMPLATES['rsi_mean_reversion']['template'])
    return settings, rules


def paper_rsi_decision(cursor, project, deck, symbol, run_id, *, held=False, add_basis=None):
    from datetime import datetime, timezone
    from app.python_models.forecast_workbench import series
    from app.python_models.trading_contract import TradingBoundaryError

    cursor.execute("""SELECT data_provenance FROM ag_catalog.trading_lifecycle_runs
        WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND mode='workbench'
        AND status='completed'""", (run_id, project, deck))
    row = cursor.fetchone()
    config = row['data_provenance'] if row else {}
    settings, rules = paper_rsi_setup(config, symbol)
    as_of = datetime.now(timezone.utc).replace(second=0, microsecond=0).isoformat()
    bars = series(symbol, '1Day', as_of, count=160)['rows']
    if not bars:
        raise TradingBoundaryError('paper_rsi_completed_bar_unavailable')
    cutoff = bars[-1]['availableAfter']
    (ordinary,), indicators = evaluate((rules.exit if held else rules.entry,), bars, settings.trendMultiplier)
    volatility_unit = true_range_average(bars, settings.atrLength) if rules.pyramid and len(bars) > settings.atrLength else None
    action = ('SELL' if held else 'BUY') if ordinary else None
    if held and action is None and rules.pyramid and add_basis:
        last_price, units, entry_volatility = add_basis
        if (entry_volatility and units < settings.maxUnits
                and bars[-1]['close'] - last_price >= settings.addN * entry_volatility):
            action = 'PYRAMID'
    return {'workbenchRunId': run_id, 'symbol': symbol, 'timeframe': '1Day', 'horizon': config['horizon'],
            'cutoff': cutoff, 'action': action, 'ordinaryConditionMet': ordinary,
            'volatilityUnit': volatility_unit, 'indicators': indicators}


def true_range_average(prefix, length):
    ranges=[max(current['high']-current['low'],abs(current['high']-prior['close']),abs(current['low']-prior['close']))
            for current,prior in zip(prefix[1:],prefix)]
    if len(ranges)<length:
        raise ValueError('Insufficient ATR warm-up.')
    average=sum(ranges[:length])/length
    for value in ranges[length:]:
        average+=(value-average)/length
    return average


@lru_cache(maxsize=48)
def _daily_ranges(symbol, candles, length):
    """Immutable daily Wilder N, keyed by the exact dated inputs and lookback."""
    import numpy as np
    high,low,close=np.ascontiguousarray(np.asarray([r[1:] for r in candles],dtype=np.float64).T)
    ranges=np.maximum.reduce((high[1:]-low[1:],np.abs(high[1:]-close[:-1]),np.abs(low[1:]-close[:-1]))).tolist()
    # Preserve Python's initial sum and recurrence order down to the sizing boundary.
    values=[None]*length
    if len(ranges)>=length:
        values.append(sum(ranges[:length])/length)
        for value in ranges[length:]:
            values.append(values[-1]+(value-values[-1])/length)
    return tuple(values)


def base_signal(bot, prefix, settings, *, prepared_n=None):
    from app.python_models.trading_chart_context import supertrend
    if bot=='supertrend_long':
        trend=supertrend(prefix,settings.trendLength,settings.trendMultiplier)
        points=trend.get('points',[])
        if not points: raise ValueError('Supertrend ATR warm-up unavailable.')
        state=points[-1]
        return dict(entry=state['direction']=='up',exit=state['direction']=='down',stop=state['value'],n=state['atr'])
    entry,exit=(20,10) if settings.system==1 else (55,20)
    if len(prefix)<=max(entry,settings.atrLength):
        raise ValueError('Insufficient Turtle channel or N warm-up.')
    n=prepared_n if prepared_n is not None else true_range_average(prefix,settings.atrLength)
    last=prefix[-1]['close']
    level=max(r['high'] for r in prefix[-entry-1:-1])
    entered=last>level
    lower=min(r['low'] for r in prefix[-exit-1:-1])
    return dict(entry=entered,exit=last<lower,entryChannel=level,exitChannel=lower,n=n)


def strategy_for(base,bot,symbol,bars,settings,context_at,trace,*,quote_at=None,capital_limit_percent=None,
                 base_allocation_percent=None,fast_exit=False,count_at=None,trend_protection=False,count_actions=False,paper_side='long',
                 enable_pyramiding=None,count_entries=False,count_exits=None,count_adds=None,unit_quantity=None,
                 count_thresholds=None, action_opportunities=None, fee_bps=0,
                 volatility_entry_at=None, volatility_pyramid_at=None, volatility_research=None, indicator_reader=None,
                 prepare_daily=False):
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trade_count import (COUNT_PROJECTION, action_thresholds, confidence_management, confidence_quantity,
        count_threshold_settings, investment_addition, resolve_count_step)
    from app.python_models.volatility_count import volatility_multiplier
    from app.python_models.trading_contract import TradingBoundaryError
    from bisect import bisect_left
    from decimal import Decimal
    sessions=[_timestamp(r['timestamp']).tz_convert('America/New_York').date() for r in bars]
    frog=bot=='frogtrader'
    channels=bot=='channel_20_10'
    frog_short=frog and quote_at is not None and paper_side=='short'
    named=channels or bot=='supertrend_long'
    rules=settings.strategy
    if frog:
        donchian=StrategyRules.model_validate(TEMPLATES['donchian_breakout']['template'])
        entry=donchian.entry.rules[0].model_copy(update={'length':settings.donchianEntryLength})
        exit=donchian.exit.rules[0].model_copy(update={'length':settings.donchianExitLength})
        rules=donchian.model_copy(update={'entry':RuleGroup(rules=[entry]),'exit':RuleGroup(rules=[exit])})
        if frog_short:
            rules=rules.model_copy(update={'entry':RuleGroup(),
                'short':RuleGroup(rules=[entry.model_copy(update={'comparison':'below'})]),
                'exit':RuleGroup(rules=[exit.model_copy(update={'comparison':'above'})])})
        count_entries=False
        count_actions=count_at is not None
    policy=(count_threshold_settings(count_thresholds,frogtrader=frog)
            if count_thresholds is not None or frog and count_at is not None else None)
    if policy and frog and settings.frogPyramidMode=='adaptive':
        policy['pyramid']['mode']='adaptive'
    count_exits=count_actions if count_exits is None else count_exits
    count_adds=count_actions if count_adds is None else count_adds
    research=volatility_research or {}
    independent_count=research.get('independent_count',False)
    count_start=research.get('count_start')
    pyramid_strength=research.get('pyramid_strength',1.)
    count_level_adds=count_adds and enable_pyramiding is not False and pyramid_strength>0
    research_exit=research.get('exit','original')
    reverse=research.get('reverse_pyramid')
    harvest_sessions=research.get('harvest_sessions')
    track_lots=bool(reverse or harvest_sessions)
    atr_trail=research_exit in ATR_TRAIL_EXITS
    trailing=atr_trail or research_exit=='trailing'
    managed_hold=bot=='buy_and_hold' and (enable_pyramiding is not None or unit_quantity is not None or base_allocation_percent is not None
                 or bool(research)
                 or count_at is not None and (count_entries or count_exits or count_adds) or bool(rules and rules.pyramid))
    own_rules=frog or named or bot in TEMPLATES or managed_hold
    ranges=None
    prepared_rules=None
    if prepare_daily and own_rules and bars and bot!='supertrend_long':
        ranges=_daily_ranges(symbol,tuple((r['timestamp'],r['high'],r['low'],r['close']) for r in bars),settings.atrLength)
    groups=(rules.entry,rules.short,rules.exit,RuleGroup(rules=rules.indicators)) if rules else ()
    if prepare_daily and indicator_reader is None and groups:
        from app.python_models.indicator_bot_rules import prepare_daily_rules
        prepared_rules=prepare_daily_rules(symbol,bars,groups)
    atr_stop=settings.frogAtrStop if frog else (rules.atrStop if rules and rules.atrStop is not None else channels)
    pyramid=rules.pyramid if rules and rules.pyramid is not None else bot=='channel_20_10'
    if channels and quote_at is not None:
        atr_stop=pyramid=False
    trend_points={}
    if trend_protection:
        from app.python_models.trading_chart_context import supertrend

        trend_points={p['timestamp']:p for p in supertrend(
            bars,settings.trendLength,settings.trendMultiplier)['points']}
    if enable_pyramiding is not None:
        pyramid=enable_pyramiding
    if frog:
        pyramid=False

    class ComposedStrategy(base):
        def initialize(self):
            if not own_rules: super().initialize()
            else: self.sleeptime='1D'
            self.units=0
            self.last_fill=None
            self.last_entry_cutoff=None
            self.last_count_add_cutoff=None
            self.stop_order=None
            self.unit_n=None
            self.position_stop=None
            self.volatility_stop=None
            self.volatility_anchor=None
            self.atr_trail_armed=False
            self.stop_sources={}
            self.fast_floor=None
            self.entry_order=self.close_order=None
            self.opening_fill=0
            self.base_investment=None
            self.invested_orders={}
            self.pending_count_adds=[]
            self.exit_requested=False
            self.stop_draining=False
            self.intents={}
            self.filled_units=set()
            self.threshold_state=None
            self.count_step=None
            if track_lots:
                self.reverse_pyramid_enabled=True
                self.count_add_ids=set()
                self.count_lots=[]
                self.reduction_order=None
                self.reduction_target=False
                self.reduction_reading=(None,0)
                self.reduction_fill_day=None
            if harvest_sessions:
                from app.python_models.count_harvest import attach_harvest
                if not independent_count or quote_at or reverse or not own_rules:
                    raise ValueError('Structural Harvest requires the independent market-order Count replay.')
                attach_harvest(self, symbol, bars, harvest_sessions, trace, fee_bps)

        def submit_intent(self, quantity, side, intent, **options):
            order=self.create_order(symbol,quantity,side,**options)
            identifier=str(order.identifier)
            self.intents[identifier]=intent
            self.submit_order(order)
            return order

        def limit_options(self, row, signal_day, side, reference=None):
            if quote_at is None:
                return {}
            quote = quote_at(signal_day)
            if quote is None and (bot != 'frogtrader' or reference is None):
                row['orderStatus'] = 'historical_quote_unavailable'
                return None
            from app.python_models.trading_contract import TradingBoundaryError
            from app.python_models.trading_paper_orders import _price

            observed = reference if reference is not None else quote['ask' if side in ('buy','buy_to_cover') else 'bid']
            try:
                if bot == 'frogtrader':
                    price = float(str(observed))
                    if not isfinite(price) or price <= 0:
                        raise ValueError('Historical limit price must be positive and finite.')
                else:
                    price = float(_price(str(observed)))
            except (TradingBoundaryError, ValueError):
                row['orderStatus'] = ('historical_quote_invalid_limit_price' if bot == 'frogtrader'
                                      else 'historical_quote_invalid_limit_tick')
                return None
            row.update(limitPrice=price, quoteObservedAt=quote['observedAt'] if quote else None)
            return dict(order_type='limit', time_in_force='day', limit_price=price)

        def cancel_pending(self, order):
            if not order or not order.is_active():
                return True
            if str(order.status).lower() not in ('cancelling','canceling'):
                self.cancel_order(order)
            return not order.is_active()

        def cancel_pending_entries(self):
            return all([self.cancel_pending(order) for order in (self.entry_order,*self.pending_count_adds)])

        def count_add_order(self, row, session, held, price, scored):
            action='ADD' if held>0 else 'ADD_SHORT'
            if not independent_count and (pyramid or frog and trend_protection) and self.units>=settings.maxUnits:
                row.update(eligibleAction=action,orderStatus='strategy_unit_limit_reached')
                return None
            directional=scored.get('directionalCount')
            count=scored.get('investmentCount') if scored.get('countProjection')==COUNT_PROJECTION else directional
            if directional is None:
                row['orderStatus']='count_add_unavailable'
                return None
            row.update(eligibleAction=action,countSizing=scored,baseQuantity=self.opening_fill,sizedQuantity=0)
            if directional<=0 or count is None or not isfinite(count) or count<=0:
                row['orderStatus']='count_declined_optional_add' if directional<0 else 'count_add_no_support'
                return None
            self.pending_count_adds=[order for order in self.pending_count_adds if order.is_active()]
            pending=[(order,max(Decimal(0),Decimal(str(order.quantity))-sum(
                Decimal(str(fill.quantity)) for fill in order.transactions))) for order in self.pending_count_adds]
            count_fee_rate=Decimal(str(fee_bps))/Decimal(10000)
            reserved=sum((quantity*Decimal(str(order.limit_price or price))*(Decimal(1)+count_fee_rate)
                for order,quantity in pending),Decimal(0))
            native_open_actions={'ENTER','SHORT','ADD','ADD_SHORT','COUNT_NATIVE_ADD'}
            count_order_ids=getattr(self,'count_add_ids',set())
            for order in self.get_tracked_orders():
                identity=str(order.identifier)
                if (identity in count_order_ids or not order.is_active()
                        or self.intents.get(identity) not in native_open_actions):
                    continue
                filled=sum((Decimal(str(fill.quantity)) for fill in order.transactions),Decimal(0))
                remaining=max(Decimal(0),Decimal(str(order.quantity))-filled)
                reserved+=remaining*Decimal(str(order.limit_price or price))*(Decimal(1)+count_fee_rate)
            # The fixed-window archive sizes from executed opening principal. Predicted
            # return belongs only to the later independent intraday momentum policy.
            if independent_count and not harvest_sessions:
                if price<=0:
                    row['orderStatus']='invalid_executable_price'
                    return None
                if volatility_pyramid_at is not None:
                    factor=volatility_multiplier(volatility_pyramid_at(self.count_step['cutoff']))
                    row['volatilityMultiplier']=factor
                    count*=factor
                side='buy' if held>0 else 'sell_short'
                options=self.limit_options(row,session,side)
                if options is None:
                    return None
                order_price=Decimal(str(options.get('limit_price',price)))
                cash=Decimal(str(self.get_cash()))
                decimal_price=Decimal(str(price))
                held_value=abs(Decimal(str(held)))*decimal_price
                equity=cash+Decimal(str(held))*decimal_price
                exposure_limit=equity*Decimal(str(capital_limit_percent if capital_limit_percent is not None else 100))/Decimal(100)
                budget=max(Decimal(0),min(cash,exposure_limit-held_value)-reserved)
                authorization=getattr(self,'daily_count_authorization',{}) or {}
                auth_ids=set(authorization.get('countOrderIds',()))
                current_authorized=sum((Decimal(str(fill.price))*Decimal(str(fill.quantity))
                    for identity,order in self.invested_orders.items() if identity in auth_ids
                    for fill in order.transactions),Decimal(0))
                predicted_return=scored.get('predictedNetReturn')
                if row.get('countIntradayExecution') is True:
                    target=Decimal(str(authorization.get('dailyTargetPrincipal') or 0))
                    base_investment=Decimal(str(authorization.get('baseInvestment') or 0))
                    additional=min(Decimal(str(row.get('unfilledAuthorizedDailyTarget') or 0)),budget)
                else:
                    if (type(predicted_return) not in (int,float) or not isfinite(predicted_return)
                            or predicted_return<=0):
                        row.update(orderStatus='count_no_positive_predicted_net_return',
                                   predictedNetReturn=predicted_return)
                        return None
                    available=budget
                    base_investment=available*Decimal(str(predicted_return))
                    target=min(available,base_investment*Decimal(str(max(0.,count))))
                    additional=target
                row.update(baseInvestment=float(base_investment),targetInvestment=float(target),
                    currentInvestment=float(current_authorized),pendingInvestment=float(reserved),
                    additionalInvestment=float(additional),predictedNetReturn=predicted_return,
                    adjustedCount=float(max(0.,count)),
                    pendingAddQuantity=float(sum(quantity for _,quantity in pending)))
                if additional<=0:
                    row['orderStatus']='count_target_met'
                    return None
                quantity=floor(max(Decimal(0),min(additional,budget))/
                    (order_price*(Decimal(1)+count_fee_rate)))
                if not quantity:
                    row['orderStatus']='allocation_below_one_share'
                    return None
                return quantity,side,options
            invested=[sum((Decimal(str(fill.price))*Decimal(str(fill.quantity)) for fill in order.transactions),Decimal(0))
                      for identifier,order in self.invested_orders.items() if not track_lots or identifier not in self.count_add_ids]
            if track_lots:
                invested.extend(quantity*fill_price for quantity,fill_price in self.count_lots)
            executed_basis=research.get('executed_opening')
            basis=invested[0] if invested else Decimal(0)
            invested_total=sum(invested)
            if (not invested or invested[0]<=0 or
                    (not executed_basis and self.base_investment is None)) or price<=0:
                row['orderStatus']='count_investment_basis_unavailable'
                return None
            if volatility_pyramid_at is not None:
                factor=volatility_multiplier(volatility_pyramid_at(self.count_step['cutoff']))
                row['volatilityMultiplier']=factor
                count*=factor
            if pyramid_strength!=1.:
                row['pyramidStrength']=pyramid_strength
                count*=pyramid_strength
            basis=invested[0] if executed_basis else self.base_investment
            invested_total=sum(invested)
            target,additional=investment_addition(basis,invested_total,reserved,directional,count)
            row.update(baseInvestment=float(basis),targetInvestment=float(target),currentInvestment=float(invested_total),
                       pendingInvestment=float(reserved),additionalInvestment=float(additional),
                       pendingAddQuantity=float(sum(quantity for _,quantity in pending)))
            if executed_basis:
                row.update(openingBase='executed-opening.v1',plannedOpeningInvestment=(
                    float(self.base_investment) if self.base_investment is not None else None))
            if not additional:
                row['orderStatus']='count_target_met'
                return None
            side='buy' if held>0 else 'sell_short'
            options=self.limit_options(row,session,side)
            if options is None:
                return None
            order_price=Decimal(str(options.get('limit_price',price)))
            cash=self.get_cash()
            equity=cash+held*price
            exposure_limit=equity*(capital_limit_percent if capital_limit_percent is not None else 100)/100
            budget=Decimal(str(min(cash,exposure_limit-abs(held)*price)))-reserved
            quantity=floor(max(Decimal(0),min(additional,budget))/(order_price*(Decimal(1)+count_fee_rate)))
            if not quantity:
                row['orderStatus']='allocation_below_one_share'
                return None
            return quantity, side, options

        def manage_count_add(self, row, session, cutoff, held, price):
            if (self.last_count_add_cutoff if independent_count else self.last_entry_cutoff)==cutoff:
                return
            action='ADD' if held>0 else 'ADD_SHORT'
            scored=count_at(cutoff,action) if count_at else {}
            sizing=scored.get('investmentCount') if scored.get('countProjection')==COUNT_PROJECTION else scored.get('directionalCount')
            threshold=self.threshold_state['pyramid']['value'] if self.threshold_state else None
            if sizing is not None and sizing>0 and (threshold is None or sizing<threshold) and (scored.get('directionalCount') or 0)>0:
                row.update(eligibleAction=action,countSizing=scored,orderStatus='below_pyramid_threshold')
                return
            proposal=self.count_add_order(row,session,held,price,scored)
            if proposal:
                quantity,side,options=proposal
                order=self.submit_intent(quantity,side,action,**options)
                self.pending_count_adds.append(order)
                if track_lots:
                    self.count_add_ids.add(str(order.identifier))
                if independent_count and (getattr(self,'daily_count_authorization',{}) or {}).get('session')==session:
                    self.daily_count_authorization.setdefault('countOrderIds',[]).append(str(order.identifier))
                if independent_count:
                    self.last_count_add_cutoff=cutoff
                else:
                    self.last_entry_cutoff=cutoff
                row.update(action=action,addPath='count_target',orderId=str(order.identifier),quantity=quantity,sizedQuantity=quantity)

        def count_reduction_room(self, held):
            added=sum((quantity for quantity,_ in self.count_lots),Decimal(0))
            return max(Decimal(0),min(added,abs(Decimal(str(held)))-Decimal(str(self.opening_fill))))

        def manage_count_reduction(self, row, session, cutoff, previous_cutoff, held):
            direction,future=reverse['read'](cutoff)
            side=1 if held>0 else -1
            immediate=side*direction if direction is not None else None
            later=side*future if future is not None else None
            adverse=immediate is not None and immediate<0
            last,streak=self.reduction_reading
            if last!=cutoff:
                streak=(streak+1 if last==previous_cutoff else 1) if adverse else 0
                self.reduction_reading=(cutoff,streak)
            confirmed=(streak>=2 if reverse['mode']=='two_negative' else adverse and later is not None and later<0)
            working=self.reduction_order is not None and self.reduction_order.is_active()
            room=self.count_reduction_room(held)
            if confirmed and room:
                self.reduction_target=True
            elif immediate is not None and immediate>0 and not working and self.reduction_fill_day!=row['session']:
                self.reduction_target=False
            row['reversePyramid']=dict(mode=reverse['mode'],immediate=immediate,later=later,negativeBars=streak,
                confirmed=confirmed,working=working,openingUnits=self.opening_fill,heldBefore=abs(held),
                countUnits=float(room),targetUnits=abs(held)-float(room) if self.reduction_target else None)
            if working:
                return True
            if not self.reduction_target:
                return False
            if room and not self.cancel_pending_entries():
                row['orderStatus']='reduction_entry_cancel_pending'
            elif room and last!=cutoff:
                close_side='sell' if held>0 else 'buy_to_cover'
                options=self.limit_options(row,session,close_side)
                if options is not None:
                    action='REDUCE' if held>0 else 'REDUCE_SHORT'
                    self.reduction_order=self.submit_intent(float(room),close_side,action,**options)
                    row.update(action=action,orderId=str(self.reduction_order.identifier),quantity=float(room))
            return True

        def observe_count_step(self, row, signal_day, held, price, mandatory, add_eligible):
            if not policy or not count_at or frog and (not held or mandatory):
                return
            cutoff=row['cutoff']
            scored=count_at(cutoff,'COVER' if held<0 else 'EXIT')
            step=self.count_step
            step.update(directionalCount=scored.get('directionalCount'),investmentCount=scored.get('investmentCount'),
                        held=held,mandatoryExit=mandatory,stop=row['stop'],feeRate=fee_bps/10000)
            orders=list(self.invested_orders.values())
            if not held or mandatory or not orders or self.entry_order and self.entry_order.is_active():
                return
            fills=orders[0].transactions
            initial=sum(float(fill.price)*float(fill.quantity) for fill in fills)
            if initial<=0:
                return
            step['initialInvestment']=initial
            step['baseInvestment']=initial if research.get('executed_opening') else (
                float(self.base_investment) if self.base_investment is not None else None)
            exit_order=self.limit_options({},signal_day,'sell' if held>0 else 'buy_to_cover')
            if exit_order is not None:
                step['exitOrder']=dict(quantity=abs(held),limit=exit_order.get('limit_price'))
            proposal=self.count_add_order({},signal_day,held,price,scored) if add_eligible else None
            if proposal:
                quantity,_,options=proposal
                step['addOrder']=dict(quantity=quantity,limit=options.get('limit_price'))
                step['cash']=float(self.get_cash())
                step['stopDistance']=settings.stopN*self.unit_n if atr_stop and self.unit_n else None


        def research_input(self, cutoff, source):
            value=research['read'](cutoff,source)
            if value is None or not isfinite(value) or not -1<=value<=1:
                raise TradingBoundaryError('saved_volatility_unavailable:'+source+':'+cutoff)
            return value

        def update_volatility_stop(self, row, close, held, cutoff):
            if research_exit=='original' or not held or not self.unit_n or not self.invested_orders:
                return False
            fills=next(iter(self.invested_orders.values())).transactions
            quantity=sum(float(fill.quantity) for fill in fills)
            if not quantity:
                return False
            opening=sum(float(fill.price)*float(fill.quantity) for fill in fills)/quantity
            side=1 if held>0 else -1
            anchor=opening
            if trailing:
                anchor=side*max(side*opening,side*close,side*(self.volatility_anchor or opening))
            self.volatility_anchor=anchor
            base_distance=settings.stopN*self.unit_n
            if atr_trail:
                score=count_at(cutoff,'EXIT' if held>0 else 'COVER') if research_exit=='count_armed_atr' and count_at else {}
                count=score.get('directionalCount')
                adverse=count is not None and isfinite(count) and count<0
                newly_armed=not self.atr_trail_armed and (research_exit=='atr_trailing' or adverse)
                self.atr_trail_armed=self.atr_trail_armed or newly_armed
                row['atrTrail']=dict(mode=research_exit,armed=self.atr_trail_armed,newlyArmed=newly_armed,
                                     immediateCount=count,anchor=anchor,atr=self.unit_n,distance=base_distance,
                                     strategyStop=self.position_stop,stop=self.volatility_stop)
                if not self.atr_trail_armed:
                    return False
                distance=base_distance
            else:
                source=research['source']
                value=self.research_input(cutoff,source)
                distance=base_distance*2**(research['weight']*value)
            candidate=round(anchor-side*distance,2)
            if trailing and self.volatility_stop is not None:
                candidate=side*max(side*candidate,side*self.volatility_stop)
            self.volatility_stop=candidate if candidate>0 else None
            if atr_trail:
                row['atrTrail']['stop']=self.volatility_stop
                # Submit protection for the next executable bar through the normal stop-order path.
                return False
            row['volatilityExit']=dict(source=source,input=value,weight=research['weight'],mode=research_exit,
                anchor=anchor,baseDistance=base_distance,distance=distance,
                stop=self.volatility_stop,strategyStop=self.position_stop)
            return self.volatility_stop is not None and side*(close-self.volatility_stop)<=0

        def protect_position(self, held):
            if not held or self.exit_requested:
                return
            levels=[]
            if atr_stop and self.position_stop:
                levels.append((self.position_stop,'strategy_stop'))
            if self.volatility_stop:
                levels.append((self.volatility_stop,research_exit if atr_trail else 'volatility_'+research_exit))
            if not levels:
                return
            level,source=(max if held>0 else min)(levels,key=lambda item:item[0])
            stop=self.stop_order
            if stop and stop.is_active() and float(stop.quantity)==abs(held) and float(stop.stop_price)==level:
                return
            if self.cancel_pending(stop):
                self.stop_order=self.submit_intent(abs(held),'sell' if held>0 else 'buy_to_cover',
                                                   'STOP',stop_price=level)
                if research:
                    self.stop_sources[str(self.stop_order.identifier)]=source

        def observe_fill(self,position,order,price,quantity):
            identifier=str(order.identifier)
            intent=self.intents.get(identifier)
            held=float(position.quantity)
            if intent in ('ENTER','SHORT','ADD','ADD_SHORT'):
                self.invested_orders[identifier]=order
                if track_lots and identifier in self.count_add_ids:
                    self.count_lots.append([Decimal(str(quantity)),Decimal(str(price))])
                if intent in ('ENTER','SHORT'):
                    self.opening_fill=abs(held)
                if independent_count and identifier in self.count_add_ids:
                    self.protect_position(held)
                    return
                if identifier not in self.filled_units:
                    self.filled_units.add(identifier)
                    self.units+=1
                self.last_fill=float(price)
                if atr_stop and self.unit_n and held:
                    level=round(self.last_fill+(-1 if held>0 else 1)*settings.stopN*self.unit_n,2)
                    if level>0:
                        independent_add=any(str(candidate.identifier)==identifier for candidate in self.pending_count_adds)
                        if independent_add and self.position_stop and held>0:
                            level=max(level,self.position_stop)
                        elif independent_add and self.position_stop:
                            level=min(level,self.position_stop)
                        self.position_stop=level
                    self.protect_position(held)
                elif atr_trail and self.volatility_stop:
                    self.protect_position(held)
            elif track_lots and intent in ('REDUCE','REDUCE_SHORT'):
                remaining=Decimal(str(quantity))
                while remaining>0:
                    units,basis=self.count_lots[0]
                    used=min(units,remaining)
                    remaining-=used
                    if units==used:
                        self.count_lots.pop(0)
                    else:
                        self.count_lots[0]=[units-used,basis]
                self.reduction_fill_day=self.get_datetime().date().isoformat()
                self.protect_position(held)
            elif intent in ('EXIT','COVER','STOP'):
                if research and intent=='STOP' and trace:
                    trace[-1].setdefault('protectiveFills',[]).append(
                        dict(orderId=identifier,reason=self.stop_sources.get(identifier,'strategy_stop'),price=float(price)))
                self.exit_requested=True
                self.stop_draining=intent=='STOP' and bool(held)
                self.cancel_pending_entries()
                if track_lots:
                    self.cancel_pending(self.reduction_order)
                if not held:
                    self.units=0
                    self.opening_fill=0
                    self.base_investment=None
                    self.invested_orders.clear()
                    self.last_fill=self.position_stop=self.fast_floor=None
                    self.volatility_stop=self.volatility_anchor=None
                    self.atr_trail_armed=False
                    if track_lots:
                        self.count_lots.clear()
                        self.count_add_ids.clear()
                        self.reduction_order=None
                        self.reduction_target=False
                        self.reduction_reading=(None,0)
                        self.reduction_fill_day=None

        def on_partially_filled_order(self,position,order,price,quantity,multiplier):
            if own_rules: self.observe_fill(position,order,price,quantity)
            else: super().on_partially_filled_order(position,order,price,quantity,multiplier)

        def on_filled_order(self,position,order,price,quantity,multiplier):
            if own_rules: self.observe_fill(position,order,price,quantity)
            else: super().on_filled_order(position,order,price,quantity,multiplier)

        def on_trading_iteration(self):
            day=self.get_datetime().date()
            count_active=count_start is None or day.isoformat()>=count_start
            count_adds_today=count_level_adds and count_active
            index=bisect_left(sessions,day)
            if not index:return
            prefix=bars[:index]
            cutoff=prefix[-1]['availableAfter']
            row=dict(session=day.isoformat(),cutoff=cutoff,barTimestamp=bars[index]['timestamp'] if index<len(bars) else None,
                     indicatorTimestamp=prefix[-1]['timestamp'],consumed=[],missing=[],entryPermitted=True,forecasts={})
            trace.append(row)
            if policy and count_active:
                if self.count_step and self.count_step['cutoff']!=cutoff:
                    settled=resolve_count_step(self.count_step,prefix[-1],limit_fill=self.broker.limit_order,
                                              stop_fill=self.broker.stop_order)
                    if settled:
                        row['countResolvedStep']=settled
                self.threshold_state=action_thresholds(policy,action_opportunities or {},cutoff)
                row['countThresholds']=self.threshold_state
                self.count_step=dict(cutoff=cutoff,target=row['barTimestamp'])
            if not own_rules:
                row['action']='STRATEGY_ITERATION'
                return super().on_trading_iteration()
            n=ranges[index-1] if ranges is not None else None
            if channels and n is not None:
                signal=base_signal(bot,prefix,settings,prepared_n=n)
            elif named:
                signal=base_signal(bot,prefix,settings)
            else:
                signal={'entry':managed_hold,'exit':False,'n':n if n is not None else true_range_average(prefix,settings.atrLength)}
            readings={}
            if channels:
                readings={'Turtle entry channel':dict(value=signal['entryChannel'],onPrice=True),
                          'Turtle exit channel':dict(value=signal['exitChannel'],onPrice=True)}
            if bot=='supertrend_long':
                readings={'Bot Supertrend':dict(value=signal['stop'],onPrice=True)}
            entry,short,exit=None,None,None
            if rules and (rules.entry.rules or rules.short.rules or rules.exit.rules or rules.indicators):
                if prepared_rules is not None:
                    (entry,short,exit,_),additional=prepared_rules(index)
                elif indicator_reader is None:
                    (entry,short,exit,_),additional=evaluate(groups,prefix,settings.trendMultiplier)
                else:
                    (entry,short,exit,_),additional=evaluate(groups,prefix,settings.trendMultiplier,indicator_reader=indicator_reader)
                readings.update(additional)
            if frog:
                signal.update(entry=bool(short if frog_short else entry),exit=bool(exit))
            row.update(signal=signal,units=self.units,indicators=readings)
            position=self.get_position(symbol)
            held=float(position.quantity) if position else 0
            row['action']=None
            row['stop']=float(self.stop_order.stop_price) if held and self.stop_order and self.stop_order.is_active() else None
            row['positionDirection']='long' if held>0 else 'short' if held<0 else 'flat'
            if self.close_order and self.close_order.is_active():
                return
            trend=None
            if trend_protection:
                previous, current = prefix[-2], prefix[-1]
                row['priceStructure'] = dict(higherHigh=current['high']>previous['high'],
                    higherLow=current['low']>previous['low'], lowerLow=current['low']<previous['low'],
                    priorHigh=previous['high'], priorLow=previous['low'])
                trend=trend_points.get(current['timestamp'])
                earlier=trend_points.get(previous['timestamp'])
                if trend:
                    row['supertrend']=trend['direction']
                    readings['Bot Supertrend']=dict(value=trend['value'],onPrice=True)
                if held>0:
                    if earlier and trend and earlier['direction']=='up' and trend['direction']=='down':
                        exit=True
                        row['exitReason']='supertrend_flipped_down'
                    if self.last_fill is not None and self.unit_n:
                        floor=self.last_fill-settings.stopN*self.unit_n
                        self.fast_floor=max(self.fast_floor or floor,floor)
                elif held<0 and frog_short:
                    if earlier and trend and earlier['direction']=='down' and trend['direction']=='up':
                        exit=True
                        row['exitReason']='supertrend_flipped_up'
                    if self.last_fill is not None and self.unit_n:
                        ceiling=self.last_fill+settings.stopN*self.unit_n
                        self.fast_floor=min(self.fast_floor or ceiling,ceiling)
            if held>0 and fast_exit and self.fast_floor is not None:
                self.fast_floor = max(self.fast_floor, min(bar['low'] for bar in prefix[-6:-1]))
                signal['exit'] = prefix[-1]['close'] < self.fast_floor
                row['exitFloor'] = self.fast_floor
                readings['Fast exit floor'] = dict(value=self.fast_floor,onPrice=True)
            elif held<0 and frog_short and fast_exit and self.fast_floor is not None:
                self.fast_floor=min(self.fast_floor,max(bar['high'] for bar in prefix[-6:-1]))
                signal['exit']=prefix[-1]['close']>self.fast_floor
                row['exitCeiling']=self.fast_floor
                readings['Fast exit ceiling']=dict(value=self.fast_floor,onPrice=True)
            mandatory=bool(exit or signal['exit'] or self.exit_requested)
            if research_exit!='original' and held and not mandatory and self.update_volatility_stop(
                    row,float(prefix[-1]['close']),held,cutoff):
                exit=mandatory=True
                row['exitReason']='volatility_'+research_exit+'_close'
            add=(not mandatory and pyramid and not research.get('disable_native_additions',False) and held
                 and self.units<settings.maxUnits and self.last_fill is not None
                 and not (self.entry_order and self.entry_order.is_active())
                 and (independent_count or not any(order.is_active() for order in self.pending_count_adds))
                 and self.last_entry_cutoff!=cutoff
                 and (prefix[-1]['close']-self.last_fill)*(1 if held>0 else -1)>=settings.addN*(self.unit_n or signal['n']))
            if count_active:
                self.observe_count_step(row,sessions[index-1],held,float(prefix[-1]['close']),
                                        mandatory,not add)
            if count_exits and count_at is not None and held and not (exit or signal['exit'] or self.exit_requested):
                scored=count_at(cutoff,'EXIT' if held>0 else 'COVER')
                row['countExit']=scored
                decision=confidence_management(scored.get('directionalCount'),held=True,can_manage=True,
                    strategy_allows_add=False,decision_scope=scored.get('decisionScope','position'),
                    thresholds=self.threshold_state)
                if decision=='EXIT':
                    exit=True
                    row['exitReason']='count_requested_early_exit'
            if held and (exit or ((held>0 or frog_short) and signal['exit'])):
                self.exit_requested=True
            if self.exit_requested:
                if not self.cancel_pending_entries():
                    row['orderStatus']='entry_cancel_pending'
                    return
                if self.stop_draining and self.stop_order and self.stop_order.is_active():
                    row['action']='STOP_WORKING'
                    return
                if track_lots and not self.cancel_pending(self.reduction_order):
                    row['orderStatus']='reduction_cancel_pending'
                    return
                if not self.cancel_pending(self.stop_order):
                    row['orderStatus']='protection_cancel_pending'
                    return
                position=self.get_position(symbol)
                held=float(position.quantity) if position else 0
                if held:
                    action='EXIT' if held>0 else 'COVER'
                    side='sell' if held>0 else 'buy_to_cover'
                    options=self.limit_options(row,sessions[index-1],side)
                    if options is None:
                        return
                    self.close_order=self.submit_intent(abs(held),side,action,**options)
                    row.update(action=action,orderId=str(self.close_order.identifier))
                    if research: row.setdefault('exitReason','original_strategy_exit')
                    return
                self.exit_requested=self.stop_draining=False
                return
            self.protect_position(held)
            if independent_count and reverse and held:
                harvesting=self.manage_count_reduction(
                    row,sessions[index-1],cutoff,prefix[-2]['availableAfter'] if index>1 else None,held)
                if harvesting:
                    return
            if self.entry_order and self.entry_order.is_active():
                return
            if not independent_count and reverse and held and self.manage_count_reduction(
                    row,sessions[index-1],cutoff,prefix[-2]['availableAfter'] if index>1 else None,held):
                return
            if held and count_adds_today and not add:
                self.manage_count_add(row,sessions[index-1],cutoff,held,float(prefix[-1]['close']))
                return
            long_entry=(not frog_short and bool(signal['entry'] and entry is not False)) if named or managed_hold else bool(entry)
            if not add and (held or long_entry==bool(short)):
                return
            long=held>0 if add else long_entry
            action=('ADD' if long else 'ADD_SHORT') if add else ('ENTER' if long else 'SHORT')
            if quote_at is not None and not long and not frog_short:
                return
            price=float(prefix[-1]['close'])
            if price<=0:
                return
            equity=self.get_cash()+held*price
            maximum=int(max(0,min(self.get_cash(),equity-abs(held)*price))/price)
            cap=maximum
            self.unit_n=signal['n'] if not held else self.unit_n
            if channels or frog or bot in TEMPLATES or not long:
                risk=equity*settings.unitRiskPercent/100
                cap=min(cap,int(risk/self.unit_n)) if self.unit_n and self.unit_n>0 else 0
            if enable_pyramiding and quote_at is None:
                cap=min(cap,int(max(0,equity)/(settings.maxUnits*price)))
            if cap<=0:
                return
            row['eligibleAction']=action
            context=context_at(cutoff) if context_at and bot!='frogtrader' and not (channels and quote_at is not None) else ForecastContext()
            allowed,missing=context.entry('BUY' if long else 'SELL')
            row.update(entryPermitted=allowed, missing=missing, consumed=[key for key in context.required if key not in missing],
                       forecasts={key:value.get('normalized',{}) for key,value in context.results.items()})
            if allowed:
                side='buy' if long else 'sell_short'
                options=self.limit_options(row,sessions[index-1],side,
                                           signal['entryChannel'] if channels and not add else None)
                if options is None:
                    return
                if capital_limit_percent is not None:
                    price_per_share=options.get('limit_price',price)
                    remaining = equity * capital_limit_percent / 100 - abs(held) * price
                    maximum=min(maximum,int(max(0,remaining)/price_per_share),int(self.get_cash()/price_per_share))
                    cap=min(cap,maximum)
                if unit_quantity is not None:
                    cap=min(cap,unit_quantity)
                    maximum=min(maximum,unit_quantity)
                research_ceiling=cap
                reference=options.get('limit_price',price)
                base_investment=Decimal(cap)*Decimal(str(reference))
                opening_atr=research.get('opening_atr_percent') if not add else None
                if opening_atr is not None:
                    if self.unit_n is None or self.unit_n<=0:
                        row['orderStatus']='opening_atr_unavailable'
                        return
                    planned_units=Decimal(str(equity))*Decimal(str(opening_atr))/100/Decimal(str(self.unit_n))
                    base_investment=min(base_investment,planned_units*Decimal(str(reference)))
                    cap=int(base_investment/Decimal(str(reference)))
                if base_allocation_percent is not None:
                    allocation=max(0,equity*base_allocation_percent/100-abs(held)*price)
                    base_investment=min(base_investment,Decimal(str(allocation)))
                    cap=int(base_investment/Decimal(str(reference)))
                if not add and research.get('opening_allocation',1.)!=1.:
                    base_investment*=Decimal(str(research['opening_allocation']))
                    cap=int(base_investment/Decimal(str(reference)))
                opening_agreement=research.get('opening_agreement') if not add else None
                if cap <= 0 and (add or base_investment<=0 or research_ceiling<=0
                                 or (not count_entries and opening_agreement is None)):
                    row['orderStatus'] = 'allocation_below_one_share'
                    return
                if add:
                    row['addPath']='native'
                    if count_adds_today and not independent_count:
                        scored=count_at(cutoff,action) if count_at else {}
                        current=scored if scored.get('countProjection')==COUNT_PROJECTION else {}
                        sizing=confidence_quantity(cap,maximum,current.get('investmentCount'),
                            current.get('participating',0),side,directional_count=current.get('directionalCount'),
                            reference_price=reference,base_investment=base_investment)
                        cap=sizing['quantity']
                        row.update(countSizing=scored,nativeAddSizing=sizing,sizedQuantity=cap)
                        if not cap:
                            row['orderStatus']=sizing['status']
                            return
                else:
                    row.update(baseQuantity=cap,baseInvestment=float(base_investment),entryReferencePrice=reference)
                    entry_investment=base_investment
                    if count_entries:
                        scored=count_at(cutoff,action) if count_at else {}
                        current=scored if scored.get('countProjection')==COUNT_PROJECTION else {}
                        sizing=confidence_quantity(cap,maximum,current.get('investmentCount'),
                            current.get('participating',0),side,directional_count=current.get('directionalCount'),
                            reference_price=reference,base_investment=base_investment)
                        cap=sizing['quantity']
                        row.update(countSizing=scored,entrySizing=sizing,sizedQuantity=cap)
                        if not cap:
                            row.update(orderStatus=sizing['status'],entryPermitted=False)
                            return
                        entry_investment=Decimal(str(sizing['requestedInvestmentUsd']))
                    if volatility_entry_at is not None:
                        factor=volatility_multiplier(volatility_entry_at(cutoff))
                        cap=min(maximum,int(entry_investment*Decimal(str(factor))/Decimal(str(reference))))
                        row['volatilityMultiplier']=factor
                        if cap<=0:
                            row['orderStatus']='volatility_allocation_below_one_share'
                            return
                    if research.get('opening') or opening_agreement is not None:
                        if opening_agreement is None:
                            value=self.research_input(cutoff,'candles')
                            factor=2**value
                        else:
                            value=opening_agreement(cutoff)
                            factor=2 if value is True else 1
                        requested=base_investment*Decimal(str(factor))
                        cap=min(research_ceiling,int(requested/Decimal(str(reference))))
                        row['volatilityOpening']=dict(input=value,requestedMultiplier=factor,originalInvestment=float(base_investment),
                            requestedInvestment=float(requested),effectiveInvestment=float(Decimal(cap)*Decimal(str(reference))))
                        if opening_agreement is not None:
                            row['volatilityOpening'].update(maximumPermittedUnits=research_ceiling,
                                accountMaximumUnits=maximum,unitRiskPercent=settings.unitRiskPercent,
                                allocationPercent=base_allocation_percent,entryAtr=self.unit_n,plannedAtrPercent=opening_atr)
                        if cap<=0:
                            row['orderStatus']='volatility_allocation_below_one_share'
                            return
                    self.base_investment=base_investment
                if fast_exit and not held:
                    self.fast_floor=prefix[-1]['low' if long else 'high']
                self.entry_order=self.submit_intent(cap,side,action,**options)
                self.last_entry_cutoff=cutoff
                row.update(action=action,orderId=str(self.entry_order.identifier),quantity=cap)
    return ComposedStrategy
