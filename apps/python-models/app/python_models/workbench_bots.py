# Entity: Trading
# Relationship: Composes indicator and direction conditions with the daily LumiBot order lifecycle.

from dataclasses import dataclass, field
from math import isfinite
from threading import Lock
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from app.python_models.indicator_bot_rules import RuleGroup, StrategyRules, TEMPLATES, evaluate


class BotSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    system: Literal[1,2] = 1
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


def base_signal(bot, prefix, settings):
    from app.python_models.trading_chart_context import supertrend
    if bot=='supertrend_long':
        trend=supertrend(prefix,settings.trendLength,settings.trendMultiplier)
        points=trend.get('points',[])
        if not points: raise ValueError('Supertrend ATR warm-up unavailable.')
        state=points[-1]
        return dict(entry=state['direction']=='up',exit=state['direction']=='down',stop=state['value'],n=state['atr'])
    entry,exit=(20,10) if settings.system==1 else (55,20)
    if bot=='frogtrader':
        entry=21 if settings.system==1 else 56
    if len(prefix)<=max(entry,settings.atrLength):
        raise ValueError('Insufficient Turtle channel or N warm-up.')
    n=true_range_average(prefix,settings.atrLength)
    last=prefix[-1]['close']
    if bot=='frogtrader':
        level=min(r['low'] for r in prefix[-entry-1:-1])
        entered=prefix[-1]['low']<level<last
    else:
        level=max(r['high'] for r in prefix[-entry-1:-1])
        entered=last>level
    lower=min(r['low'] for r in prefix[-exit-1:-1])
    return dict(entry=entered,exit=last<lower,entryChannel=level,exitChannel=lower,n=n)


def _frog_pyramid_tape(prefix, trend, tape):
    previous,current=prefix[-2],prefix[-1]
    return bool(tape and trend and trend['direction']=='up' and current['high']>previous['high']
                and current['low']>previous['low'] and current['close']>=max(tape['pointOfControl'],tape['vwap']))


def observed_frog_pyramid(config, symbol, entries):
    """Evaluate the installed FrogTrader add conditions with the actual filled entry basis."""
    from decimal import Decimal
    from datetime import datetime, timedelta, timezone
    from pandas_market_calendars import get_calendar
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef, read_equity_tape
    from app.python_models.forecast_workbench import series
    from app.python_models.trading_backtest import _tape_levels
    from app.python_models.trading_chart_context import supertrend
    from app.python_models.trading_forecast import _timestamp

    approved=config.get('botInputs') or {}
    limits=approved.get('paperLimit') or {}
    filled=[order for order in entries if Decimal(order.filled_qty or 0)>0 and order.filled_at]
    if (config.get('bot')!='frogtrader' or config.get('symbol')!=symbol or config.get('timeframe')!='1Day'
            or not limits.get('trendPyramids')
            or not approved.get('settings') or not filled):
        return False
    settings=BotSettings.model_validate(approved['settings'])
    if len(filled)>=settings.maxUnits:
        return False
    end=datetime.now(timezone.utc).replace(second=0,microsecond=0)
    history=series(symbol,'1Day',end.isoformat(),count=160)['rows']
    first=min(filled,key=lambda order:order.filled_at)
    last=max(filled,key=lambda order:order.filled_at)
    entry_prefix=[row for row in history if _timestamp(row['availableAfter'])<_timestamp(first.filled_at)]
    if len(history)<2 or len(entry_prefix)<=settings.atrLength or not last.filled_avg_price:
        return False
    unit=true_range_average(entry_prefix,settings.atrLength)
    if history[-1]['close']-float(last.filled_avg_price)<settings.addN*unit:
        return False
    trend=supertrend(history,settings.trendLength,settings.trendMultiplier).get('points',[])
    day=_timestamp(history[-1]['timestamp']).tz_convert('America/New_York').date()
    session=get_calendar('NYSE').schedule(start_date=day,end_date=day)
    if session.empty:
        return False
    close=session.iloc[-1].market_close
    start=max(session.iloc[-1].market_open,close-timedelta(seconds=limits['quoteMaxAgeSeconds']))
    evidence=read_equity_tape(AlpacaInstrumentRef(symbol),start=start.isoformat(),end=close.isoformat(),
                              feed='iex',include_quotes=False)['trades']
    tape=_tape_levels(evidence['rows'],start,close) if evidence['status']=='available' else None
    return _frog_pyramid_tape(history,trend[-1] if trend else None,tape)


def strategy_for(base,bot,symbol,bars,settings,context_at,trace,*,quote_at=None,capital_limit_percent=None,
                 base_allocation_percent=None,fast_exit=False,count_at=None,tape_at=None,count_actions=False):
    from app.python_models.trading_forecast import _timestamp
    from bisect import bisect_left
    sessions=[_timestamp(r['timestamp']).tz_convert('America/New_York').date() for r in bars]
    channels=bot in ('channel_20_10','frogtrader')
    named=channels or bot=='supertrend_long'
    own_rules=named or bot in TEMPLATES
    rules=settings.strategy
    atr_stop=rules.atrStop if rules and rules.atrStop is not None else bot=='channel_20_10'
    pyramid=rules.pyramid if rules and rules.pyramid is not None else bot=='channel_20_10'
    if channels and quote_at is not None:
        atr_stop=pyramid=False
    trend_points={}
    if tape_at is not None:
        from app.python_models.trading_chart_context import supertrend

        pyramid=True
        trend_points={p['timestamp']:p for p in supertrend(
            bars,settings.trendLength,settings.trendMultiplier)['points']}

    class ComposedStrategy(base):
        def initialize(self):
            if not own_rules: super().initialize()
            else: self.sleeptime='1D'
            self.units=0
            self.last_fill=None
            self.stop_order=None
            self.unit_n=None
            self.position_stop=None
            self.fast_floor=None
            self.entry_order=self.close_order=None
            self.exit_requested=False
            self.stop_draining=False
            self.intents={}
            self.filled_units=set()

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

            observed = reference if reference is not None else quote['ask' if side == 'buy' else 'bid']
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

        def protect_position(self, held):
            if not atr_stop or not held or not self.position_stop or self.exit_requested:
                return
            stop=self.stop_order
            if stop and stop.is_active() and float(stop.quantity)==abs(held) and float(stop.stop_price)==self.position_stop:
                return
            if self.cancel_pending(stop):
                self.stop_order=self.submit_intent(abs(held),'sell' if held>0 else 'buy_to_cover',
                                                   'STOP',stop_price=self.position_stop)

        def observe_fill(self,position,order,price):
            identifier=str(order.identifier)
            intent=self.intents.get(identifier)
            held=float(position.quantity)
            if intent in ('ENTER','SHORT','ADD','ADD_SHORT'):
                if identifier not in self.filled_units:
                    self.filled_units.add(identifier)
                    self.units+=1
                self.last_fill=float(price)
                if atr_stop and self.unit_n and held:
                    level=round(self.last_fill+(-1 if held>0 else 1)*settings.stopN*self.unit_n,2)
                    if level>0:
                        self.position_stop=level
                    self.protect_position(held)
            elif intent in ('EXIT','COVER','STOP'):
                self.exit_requested=True
                self.stop_draining=intent=='STOP' and bool(held)
                self.cancel_pending(self.entry_order)
                if not held:
                    self.units=0
                    self.last_fill=self.position_stop=self.fast_floor=None

        def on_partially_filled_order(self,position,order,price,quantity,multiplier):
            if own_rules: self.observe_fill(position,order,price)
            else: super().on_partially_filled_order(position,order,price,quantity,multiplier)

        def on_filled_order(self,position,order,price,quantity,multiplier):
            if own_rules: self.observe_fill(position,order,price)
            else: super().on_filled_order(position,order,price,quantity,multiplier)

        def on_trading_iteration(self):
            day=self.get_datetime().date()
            index=bisect_left(sessions,day)
            if not index:return
            prefix=bars[:index]
            cutoff=prefix[-1]['availableAfter']
            row=dict(session=day.isoformat(),cutoff=cutoff,barTimestamp=bars[index]['timestamp'] if index<len(bars) else None,
                     indicatorTimestamp=prefix[-1]['timestamp'],consumed=[],missing=[],entryPermitted=True,forecasts={})
            trace.append(row)
            if not own_rules:
                row['action']='STRATEGY_ITERATION'
                return super().on_trading_iteration()
            signal=base_signal(bot,prefix,settings) if named else {'entry':False,'exit':False,'n':true_range_average(prefix,settings.atrLength)}
            readings={}
            if channels:
                label='FrogTrader' if bot=='frogtrader' else 'Turtle'
                readings={f'{label} entry channel':dict(value=signal['entryChannel'],onPrice=True),
                          f'{label} exit channel':dict(value=signal['exitChannel'],onPrice=True)}
            if bot=='supertrend_long':
                readings={'Bot Supertrend':dict(value=signal['stop'],onPrice=True)}
            entry,short,exit=None,None,None
            if rules and (rules.entry.rules or rules.short.rules or rules.exit.rules or rules.indicators):
                (entry,short,exit,_),additional=evaluate((rules.entry,rules.short,rules.exit,RuleGroup(rules=rules.indicators)),
                                                        prefix,settings.trendMultiplier)
                readings.update(additional)
            row.update(signal=signal,units=self.units,indicators=readings)
            position=self.get_position(symbol)
            held=float(position.quantity) if position else 0
            row['action']=None
            row['stop']=float(self.stop_order.stop_price) if held and self.stop_order and self.stop_order.is_active() else None
            row['positionDirection']='long' if held>0 else 'short' if held<0 else 'flat'
            if self.close_order and self.close_order.is_active():
                return
            trend=None
            if tape_at is not None:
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
            if held>0 and fast_exit and self.fast_floor is not None:
                self.fast_floor = max(self.fast_floor, min(bar['low'] for bar in prefix[-6:-1]))
                signal['exit'] = prefix[-1]['close'] < self.fast_floor
                row['exitFloor'] = self.fast_floor
                readings['Fast exit floor'] = dict(value=self.fast_floor,onPrice=True)
            if count_actions and count_at is not None and held>0 and not (exit or signal['exit'] or self.exit_requested):
                scored=count_at(cutoff,'EXIT')
                row['countExit']=scored
                if scored.get('earlyExit'):
                    exit=True
                    row['exitReason']='count_requested_early_exit'
            if held and (exit or (held>0 and signal['exit'])):
                self.exit_requested=True
            if self.exit_requested:
                if not self.cancel_pending(self.entry_order):
                    row['orderStatus']='entry_cancel_pending'
                    return
                if self.stop_draining and self.stop_order and self.stop_order.is_active():
                    row['action']='STOP_WORKING'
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
                    return
                self.exit_requested=self.stop_draining=False
                return
            self.protect_position(held)
            if self.entry_order and self.entry_order.is_active():
                return
            add=(pyramid and held and self.units<settings.maxUnits and self.last_fill is not None
                 and (prefix[-1]['close']-self.last_fill)*(1 if held>0 else -1)>=settings.addN*(self.unit_n or signal['n']))
            long_entry=bool(signal['entry'] and entry is not False) if named else bool(entry)
            if not add and (held or long_entry==bool(short)):
                return
            long=held>0 if add else long_entry
            action=('ADD' if long else 'ADD_SHORT') if add else ('ENTER' if long else 'SHORT')
            if quote_at is not None and not long:
                return
            if tape_at is not None and add:
                row['eligibleAction']='ADD'
                tape=tape_at(sessions[index-1])
                row['tapeEvidence']=tape
                if not _frog_pyramid_tape(prefix,trend,tape):
                    row['orderStatus']='pyramid_market_evidence_not_confirmed'
                    return
            price=float(prefix[-1]['close'])
            if price<=0:
                return
            equity=self.get_cash()+held*price
            cap=int(max(0,min(self.get_cash(),equity-abs(held)*price))/price)
            self.unit_n=signal['n'] if not held else self.unit_n
            if channels or bot in TEMPLATES or not long:
                risk=equity*settings.unitRiskPercent/100
                cap=min(cap,int(risk/self.unit_n)) if self.unit_n and self.unit_n>0 else 0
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
                    price_per_share=options['limit_price']
                    remaining = equity * capital_limit_percent / 100 - abs(held) * price
                    maximum=min(cap,int(max(0,remaining)/price_per_share),int(self.get_cash()/price_per_share))
                    cap=maximum
                    if base_allocation_percent is not None:
                        already_allocated=0 if tape_at is not None and add else abs(held)*price
                        cap=min(maximum,int(max(0,equity*base_allocation_percent/100-already_allocated)/price_per_share))
                    if cap <= 0:
                        row['orderStatus'] = 'allocation_below_one_share'
                        return
                    if count_at is not None and (count_actions or tape_at is None or add):
                        scored=count_at(cutoff,action) if count_actions else count_at(cutoff)
                        count=scored['count']
                        row.update(countSizing=scored,baseQuantity=cap)
                        if tape_at is not None and add and count is not None and count<0:
                            row.update(sizedQuantity=0,orderStatus='count_declined_optional_add')
                            return
                        if count is not None:
                            if count_actions and action=='ENTER':
                                count=max(0,count)
                            cap=min(maximum,max(1,round(cap*(1+.5*min(1,max(-1,count))))))
                        row['sizedQuantity']=cap
                if fast_exit and not held:
                    self.fast_floor=prefix[-1]['low']
                self.entry_order=self.submit_intent(cap,side,action,**options)
                row.update(action=action,orderId=str(self.entry_order.identifier),quantity=cap)
    return ComposedStrategy
