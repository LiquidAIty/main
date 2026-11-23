# Entity: Trading
# Relationship: Composes indicator and direction conditions with the daily LumiBot order lifecycle.

from dataclasses import dataclass, field
from threading import Lock
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from app.python_models.indicator_bot_rules import RuleGroup, SignedCountCondition, StrategyRules, TEMPLATES, evaluate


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
        cursor.execute("""SELECT r.card_id, r.deck_id, r.lifecycle_run_id, r.workflow_id, r.data_provenance
            FROM ag_catalog.trading_lifecycle_runs r
            LEFT JOIN ag_catalog.trading_assessments a ON a.project_id=r.project_id AND a.deck_id=r.deck_id
              AND a.workflow_id=r.workflow_id AND a.assessment_id=r.quant_evaluation_id
            WHERE r.project_id=%s AND r.mode='broker_paper' AND r.status='running'
              AND (a.content->>'workbenchRunId' IS NOT NULL OR r.data_provenance ? 'entryCount'
                   OR r.data_provenance->'executedPlan'->>'workbenchRunId' IS NOT NULL)
              ORDER BY r.started_at""", (project,))
        return cursor.fetchall()


def manage_paper_rsi(project, observer):
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_market_snapshot
    from app.python_models.trading_option_quotes import quote_time_preflight
    from app.python_models.trading_paper_orders import read_portfolio_order, submit_portfolio_order
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.trading_workbench_runs import refresh_held_jev
    from alpaca.common.exceptions import APIError

    if not observer.broker.api.get_clock().is_open:
        return []
    receipts = []
    for row in _authorized_rsi_runs(project):
        scope = (project, row['deck_id'], row['card_id'])
        data = row['data_provenance']
        selector = (data.get('planId'), data.get('revision'))
        reference = {'execution_id': str(row['lifecycle_run_id'])} if row.get('workflow_id') or data.get('executedPlan') else {}
        try:
            position = read_portfolio_order(*scope, *selector, observer=observer, **reference)
            if position.get('openQuantity', 0) > 0 and position.get('paperBot'):
                try:
                    if refresh_held_jev(*scope, *selector, position, **reference):
                        position = read_portfolio_order(*scope, *selector, observer=observer, **reference)
                except (TradingBoundaryError, OSError, ValueError):
                    pass  # The already-authorized non-model exit conditions still apply.
            signal = position.get('paperBot') or {}
            action = signal.get('action')
            request = position.get('nextCloseRequestId') if action == 'SELL' else position.get('nextPyramidRequestId')
            if not request or action not in {'SELL', 'PYRAMID'}:
                continue
            quote = get_market_snapshot(AlpacaInstrumentRef(signal['symbol']))
            bid, ask = quote.latestQuoteBid, quote.latestQuoteAsk
            freshness = quote_time_preflight(signal['symbol'], quote.quoteObservedAt, data['staleDataSeconds'])
            if freshness['status'] != 'within_policy' or bid is None or ask is None or not 0 < bid <= ask:
                continue
            if action == 'SELL':
                receipt = submit_portfolio_order(*scope, *selector, 'close', int(position['openQuantity']), str(bid),
                                                 request, side='sell', observer=observer, exit_count=signal, **reference)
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
    signed_condition: SignedCountCondition | None = None

    def compare_count(self, rule):
        count = self.results['count']['normalized']
        score = count['signedCount']
        if score is None:
            count['reason'] = ('Count unavailable; ordinary strategy rules apply.' if rule.onUnavailable == 'bypass'
                               else 'Count unavailable.')
            return None
        if (count['admittedVotes'] < rule.minimumAdmitted or count['qualifiedVotes'] < rule.minimumQualified):
            count['reason'] = 'Required Count coverage was not met.'
            return False
        allowed = {'gt': score > rule.threshold, 'lt': score < rule.threshold, 'eq': score == rule.threshold}[rule.comparison]
        if not allowed:
            count['reason'] = 'Signed Count comparison was not met.'
        return allowed

    def entry(self, direction='BUY'):
        if rule := self.signed_condition:
            allowed = self.compare_count(rule)
            return (rule.onUnavailable == 'bypass', ['count']) if allowed is None else (allowed, [])
        missing=[key for key in self.required if self.results.get(key,{}).get('status')!='complete'
                 or self.results[key].get('normalized',{}).get('direction') not in ('BUY','SELL','NO_TRADE')]
        if missing: return False,missing
        return all(self.results[key]['normalized']['direction']==direction for key in self.required),[]


def evaluate_held_rsi(position, bars, count):
    """Read the RSI template's ordinary exit and the Count at a broker position's completed bar."""
    from app.python_models.trading_forecast import _timestamp

    reading = {key:count.get(key) for key in ('symbol','timeframe','horizon','cutoff','signedCount','asOf')}
    reading['forecastIds'] = [row['forecastId'] for row in count['votes'] if row['admitted']]
    result = dict(position=position, count=reading)
    if (not bars or count['timeframe'] != '1Day'
            or _timestamp(bars[-1]['availableAfter']) != _timestamp(count['cutoff'])):
        return {**result, 'status':'cutoff_unavailable'}
    strategy = StrategyRules.model_validate(TEMPLATES['rsi_mean_reversion']['template'])
    (exit_matched,), indicators = evaluate((strategy.exit,), bars, 3.0)
    return {**result, 'status':'available', 'action':'SELL' if exit_matched else 'IGNORE',
            'indicators':indicators, 'brokerOrdersSubmitted':False}


def paper_rsi_setup(config, symbol):
    from app.python_models.trading_contract import TradingBoundaryError

    if config.get('bot') != 'rsi_mean_reversion' or config.get('symbol') != symbol or config.get('timeframe') != '1Day':
        raise TradingBoundaryError('paper_rsi_workbench_run_mismatch')
    settings = BotSettings.model_validate(config['botInputs']['settings'])
    rules = settings.strategy or StrategyRules.model_validate(TEMPLATES['rsi_mean_reversion']['template'])
    entry_rule = rules.forecast
    if not isinstance(entry_rule, SignedCountCondition) or not entry_rule.setup.enabled:
        raise TradingBoundaryError('paper_rsi_requires_enabled_signed_count_rule')
    return settings, rules, entry_rule


def paper_rsi_decision(cursor, project, deck, symbol, run_id, *, held=False, add_basis=None):
    from datetime import datetime, timezone
    from app.python_models.forecast_workbench import series
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.trading_workbench_runs import read_live_count

    cursor.execute("""SELECT data_provenance FROM ag_catalog.trading_lifecycle_runs
        WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND mode='workbench'
        AND status='completed'""", (run_id, project, deck))
    row = cursor.fetchone()
    config = row['data_provenance'] if row else {}
    settings, rules, entry_rule = paper_rsi_setup(config, symbol)
    as_of = datetime.now(timezone.utc).replace(second=0, microsecond=0).isoformat()
    bars = series(symbol, '1Day', as_of, count=160)['rows']
    if not bars:
        raise TradingBoundaryError('paper_rsi_completed_bar_unavailable')
    cutoff = bars[-1]['availableAfter']
    rule = rules.positionCount if held and rules.positionCount else entry_rule
    count = read_live_count(cursor, project, deck, symbol, '1Day', config['horizon'], cutoff, rule.setup)
    context = ForecastContext({'count': {'normalized': count}}, signed_condition=entry_rule)
    (ordinary,), indicators = evaluate((rules.exit if held else rules.entry,), bars, settings.trendMultiplier)
    diagnostic = None
    volatility_unit = true_range_average(bars, settings.atrLength) if rules.pyramid and len(bars) > settings.atrLength else None
    if held:
        matched = context.compare_count(rule) if rules.positionCount else None
        action = 'SELL' if ordinary or matched is True else 'IGNORE'
        if action == 'IGNORE' and rules.pyramid and add_basis and context.entry()[0]:
            last_price, units, entry_volatility = add_basis
            if (entry_volatility and units < settings.maxUnits
                    and bars[-1]['close'] - last_price >= settings.addN * entry_volatility):
                action = 'PYRAMID'
    else:
        matched, missing = context.entry()
        if ordinary and matched:
            action = 'BUY'
        elif (missing or count['admittedVotes'] < entry_rule.minimumAdmitted
              or count['qualifiedVotes'] < entry_rule.minimumQualified) and not matched:
            action = 'IGNORE'
            diagnostic = 'qualified_count_unavailable'
        else:
            action = 'IGNORE'
    return {'workbenchRunId': run_id, 'symbol': symbol, 'timeframe': '1Day', 'horizon': config['horizon'],
            'cutoff': cutoff, 'action': action, 'ordinaryConditionMet': ordinary, 'countConditionMet': matched,
            'signedCount': count['signedCount'], 'reason': count.get('reason'), 'diagnostic': diagnostic,
            'volatilityUnit': volatility_unit, 'indicators': indicators,
            'admittedVotes': count['admittedVotes'], 'qualifiedVotes': count['qualifiedVotes'],
            'forecastIds': [vote['forecastId'] for vote in count['votes'] if vote.get('admitted')],
            'votes': [vote for vote in count['votes'] if vote.get('family') == 'jev']}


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
    if len(prefix)<=max(entry,settings.atrLength):
        raise ValueError('Insufficient Turtle channel or N warm-up.')
    n=true_range_average(prefix,settings.atrLength)
    last=prefix[-1]['close']
    upper=max(r['high'] for r in prefix[-entry-1:-1])
    lower=min(r['low'] for r in prefix[-exit-1:-1])
    return dict(entry=last>upper,exit=last<lower,entryChannel=upper,exitChannel=lower,n=n)


def strategy_for(base,bot,symbol,bars,settings,context_at,trace):
    from app.python_models.trading_forecast import _timestamp
    from bisect import bisect_left
    sessions=[_timestamp(r['timestamp']).tz_convert('America/New_York').date() for r in bars]
    named=bot in ('channel_20_10','supertrend_long')
    own_rules=named or bot in TEMPLATES
    rules=settings.strategy
    atr_stop=rules.atrStop if rules and rules.atrStop is not None else bot=='channel_20_10'
    pyramid=rules.pyramid if rules and rules.pyramid is not None else bot=='channel_20_10'

    class ComposedStrategy(base):
        def initialize(self):
            if not own_rules: super().initialize()
            else: self.sleeptime='1D'
            self.units=0
            self.last_fill=None
            self.stop_order=None
            self.unit_n=None
            self.position_stop=None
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
                    self.last_fill=self.position_stop=None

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
            if bot=='channel_20_10':
                readings={'Turtle entry channel':dict(value=signal['entryChannel'],onPrice=True),
                          'Turtle exit channel':dict(value=signal['exitChannel'],onPrice=True)}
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
            row['action']='IGNORE'
            row['stop']=float(self.stop_order.stop_price) if held and self.stop_order and self.stop_order.is_active() else None
            row['positionDirection']='long' if held>0 else 'short' if held<0 else 'flat'
            count_context = None
            if held and rules and context_at and (rules.positionCount or isinstance(rules.forecast, SignedCountCondition)):
                count_context = context_at(cutoff)
                count = count_context.results['count']['normalized']
                if rules.positionCount:
                    close_by_count = count_context.compare_count(rules.positionCount)
                    row['countExitMatched'] = close_by_count
                    if close_by_count is True:
                        self.exit_requested = True
                row['positionCount'] = dict(count)
            if self.close_order and self.close_order.is_active():
                return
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
                    self.close_order=self.submit_intent(abs(held),'sell' if held>0 else 'buy_to_cover',action)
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
            price=float(prefix[-1]['close'])
            if price<=0:
                return
            equity=self.get_cash()+held*price
            cap=int(max(0,min(self.get_cash(),equity-abs(held)*price))/price)
            self.unit_n=signal['n'] if not held else self.unit_n
            if bot=='channel_20_10' or bot in TEMPLATES or not long:
                risk=equity*settings.unitRiskPercent/100
                cap=min(cap,int(risk/self.unit_n)) if self.unit_n and self.unit_n>0 else 0
            if cap<=0:
                return
            row['eligibleAction']=action
            context=count_context or (context_at(cutoff) if context_at else ForecastContext())
            allowed,missing=context.entry('BUY' if long else 'SELL')
            row.update(entryPermitted=allowed, missing=missing, consumed=[key for key in context.required if key not in missing],
                       forecasts={key:value.get('normalized',{}) for key,value in context.results.items()})
            if allowed:
                self.entry_order=self.submit_intent(cap,'buy' if long else 'sell_short',action)
                row.update(action=action,orderId=str(self.entry_order.identifier))
    return ComposedStrategy
