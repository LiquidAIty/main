# Entity: Trading
# Relationship: Defines the local daily Turtle and Supertrend strategy rules and binds decision-time forecast inputs to LumiBot's execution lifecycle.

from dataclasses import dataclass, field
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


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


@dataclass
class ForecastContext:
    results: dict = field(default_factory=dict)
    required: tuple[str,...] = ()

    def entry(self):
        missing=[key for key in self.required if self.results.get(key,{}).get('status')!='complete']
        if missing: return False,missing
        return all(self.results[key]['normalized'].get('direction')=='BUY' for key in self.required),[]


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
    tr=[]
    for current,prior in zip(prefix[1:],prefix):
        tr.append(max(current['high']-current['low'],abs(current['high']-prior['close']),abs(current['low']-prior['close'])))
    n=sum(tr[:settings.atrLength])/settings.atrLength
    for v in tr[settings.atrLength:]: n+=(v-n)/settings.atrLength
    last=prefix[-1]['close']
    upper=max(r['high'] for r in prefix[-entry-1:-1])
    lower=min(r['low'] for r in prefix[-exit-1:-1])
    return dict(entry=last>upper,exit=last<lower,entryChannel=upper,exitChannel=lower,n=n)


def strategy_for(base,bot,symbol,bars,settings,context_at,trace):
    from app.python_models.trading_forecast import _timestamp
    from bisect import bisect_left
    sessions=[_timestamp(r['timestamp']).tz_convert('America/New_York').date() for r in bars]
    own_rules=bot in ('channel_20_10','supertrend_long')

    class ComposedStrategy(base):
        def initialize(self):
            if not own_rules: super().initialize()
            else: self.sleeptime='1D'
            self.units=0
            self.last_fill=None
            self.stop_order=None
            self.unit_n=None
            self.position_stop=None

        def on_filled_order(self,position,order,price,quantity,multiplier):
            if not own_rules: return super().on_filled_order(position,order,price,quantity,multiplier)
            if str(order.side).lower()=='buy':
                self.units+=1
                self.last_fill=float(price)
                if bot=='channel_20_10' and self.unit_n:
                    self.position_stop=round(self.last_fill-settings.stopN*self.unit_n,2)
                    if self.stop_order and self.stop_order.is_active(): self.cancel_order(self.stop_order)
                    if self.position_stop>0:
                        self.stop_order=self.create_order(symbol,float(position.quantity),'sell',stop_price=self.position_stop)
                        self.submit_order(self.stop_order)
            else:
                self.units=0
                self.last_fill=self.position_stop=self.stop_order=None

        def on_trading_iteration(self):
            day=self.get_datetime().date()
            index=bisect_left(sessions,day)
            if not index:return
            prefix=bars[:index]
            cutoff=prefix[-1]['availableAfter']
            context=context_at(cutoff) if context_at else ForecastContext()
            allowed,missing=context.entry()
            row=dict(session=day.isoformat(),cutoff=cutoff,barTimestamp=bars[index]['timestamp'] if index<len(bars) else None,
                     consumed=list(context.required),missing=missing,entryPermitted=allowed,
                     forecasts={k:v.get('normalized',{}) for k,v in context.results.items()},action='HOLD')
            trace.append(row)
            if not own_rules:
                row['action']='STRATEGY_ITERATION'
                return super().on_trading_iteration()
            signal=base_signal(bot,prefix,settings)
            row.update(signal=signal,units=self.units,stop=self.position_stop)
            position=self.get_position(symbol)
            held=float(position.quantity) if position else 0
            if held and signal['exit']:
                if self.stop_order and self.stop_order.is_active(): self.cancel_order(self.stop_order)
                self.submit_order(self.create_order(symbol,held,'sell'))
                row['action']='EXIT'
                return
            add=(bot=='channel_20_10' and held>0 and self.units<settings.maxUnits and self.last_fill is not None
                 and prefix[-1]['close']>=self.last_fill+settings.addN*(self.unit_n or signal['n']))
            if not allowed or not ((not held and signal['entry']) or add):return
            price=float(self.get_last_price(symbol))
            cap=int(self.get_cash()/price) if price>0 else 0
            self.unit_n=signal['n'] if not held else self.unit_n
            if bot=='channel_20_10':
                risk=self.get_portfolio_value()*settings.unitRiskPercent/100
                cap=min(cap,int(risk/self.unit_n)) if self.unit_n and self.unit_n>0 else 0
            if cap>0:
                self.submit_order(self.create_order(symbol,cap,'buy'))
                row['action']='ADD' if held else 'ENTER'
    return ComposedStrategy
