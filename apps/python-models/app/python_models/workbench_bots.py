# Entity: Trading
# Relationship: Composes indicator and direction conditions with the daily LumiBot order lifecycle.

from dataclasses import dataclass, field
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
    return {**result, 'status':'available', 'action':'EXIT_CONDITION' if exit_matched else 'HOLD',
            'indicators':indicators, 'brokerOrdersSubmitted':False}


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
            row['action']='HOLD' if held else 'WAIT'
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
                    row['action']='WAIT_ENTRY_CANCEL'
                    return
                if self.stop_draining and self.stop_order and self.stop_order.is_active():
                    row['action']='STOP_WORKING'
                    return
                if not self.cancel_pending(self.stop_order):
                    row['action']='WAIT_STOP_CANCEL'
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
