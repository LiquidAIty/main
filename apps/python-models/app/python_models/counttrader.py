# Entity: Trading
# Relationship: Retains qualifying Market Memory contacts between CountTrader assessments and executes independent exits with assignment-owned protection through LumiBot.
from dataclasses import dataclass
from datetime import timedelta
from math import ceil, floor, isfinite

from lumibot.strategies.strategy import Strategy
from app.python_models.managed_scalp import ENTRY_STAGES, ManagedScalp


@dataclass(frozen=True)
class CountTraderSettings:
    opening_minutes: int = 5
    relative_volume: float = 1.0
    risk_fraction: float = .02
    trail_distance_factor: float = 1.
    assessment_minutes: int = 30
    exceptional_pyramid: bool = True
    require_squeeze: bool = True
    pressure_mode: str = 'full'
    volatility_mode: str = 'contraction'
    exit_minutes_before_close: int = 5
    fee_rate: float = .0005
    weighting: str = 'original'
    witching_context: bool = True
    minimum_opening_sources: int = 2
    initial_risk_share: float = .25
    pyramid_reward_risk: float = 1.
    harvest_pressure: float = .10
    four_hour_reduce_fraction: float = .5
    five_minute_references: bool = False
    opening_window_minutes: int = 30
    opening_bin_minutes: int = 30
    short_opening_scalp: bool = False
    scalp_budget: float = 10000.
    scalp_sizing: str = 'conviction'
    allow_short_scalps: bool = True
    opening_forecast_bars: int = 12
    scalp_mode: str = 'bullish-pullback-short'
    scalp_first_fraction: float = 2/3
    scalp_add_fraction: float = 1/3
    scalp_max_loss: float | None = None
    scalp_initial_stop: str = 'atr'
    scalp_trailing_stop: str = 'hybrid'
    scalp_fixed_stop_fraction: float = .003
    scalp_atr_multiplier: float = 1.
    scalp_touch_atr_fraction: float = .2
    midday_runner_fraction: float = .1

    def __post_init__(self):
        if self.short_opening_scalp:
            # Older saved replay configurations used a 70-minute discovery setting.
            object.__setattr__(self, 'opening_window_minutes', 60)
            object.__setattr__(self, 'opening_bin_minutes', 10)
            if self.weighting == 'original':
                object.__setattr__(self, 'weighting', 'boost64')
        if (self.opening_minutes not in (5,15,30) or self.assessment_minutes < 5
                or self.assessment_minutes % 5 or not 0 < self.risk_fraction <= 1
                or self.relative_volume < 0 or self.trail_distance_factor <= 0
                or self.exit_minutes_before_close < 5 or self.exit_minutes_before_close % 5
                or self.pressure_mode not in ('full','intensity-direction','direction','off')
                or self.volatility_mode not in ('contraction','expansion','off')
                or self.weighting not in ('original', 'equal', 'accuracy64', 'boost64')
                or not 1 <= self.minimum_opening_sources <= 14
                or (self.opening_window_minutes,self.opening_bin_minutes) not in
                    (((60,10),) if self.short_opening_scalp else ((30,30),(70,10)))
                or self.short_opening_scalp and (self.weighting!='boost64' or self.opening_forecast_bars!=12)
                or not isfinite(self.scalp_budget) or self.scalp_budget <= 0
                or self.scalp_sizing not in ('conviction','fixed-risk')
                or self.scalp_mode not in ('bullish-pullback-short', 'trend-deviation')
                or not 0 < self.scalp_first_fraction <= 1 or not 0 < self.scalp_add_fraction <= 1
                or self.short_opening_scalp and self.scalp_mode=='bullish-pullback-short' and self.scalp_first_fraction<=self.scalp_add_fraction
                or self.scalp_first_fraction + self.scalp_add_fraction > 1 + 1e-12
                or self.scalp_max_loss is not None and (not isfinite(self.scalp_max_loss) or self.scalp_max_loss <= 0)
                or self.scalp_initial_stop not in ('atr', 'fixed')
                or self.scalp_trailing_stop not in ('hybrid', 'volatility', 'structural', 'profit', 'fixed')
                or not 0 < self.scalp_fixed_stop_fraction < 1 or not 0 < self.scalp_atr_multiplier < float('inf')
                or not 0 < self.scalp_touch_atr_fraction < float('inf') or not 0 <= self.fee_rate < 1
                or not 0 <= self.midday_runner_fraction <= .1
                or not 0 < self.initial_risk_share <= 1 or self.pyramid_reward_risk <= 0
                or not 0 < self.harvest_pressure <= 1 or not 0 < self.four_hour_reduce_fraction <= 1):
            raise ValueError('Invalid CountTrader settings')

    @property
    def deadline_minutes(self):
        return 30 if self.weighting != 'original' else self.exit_minutes_before_close


def volatility_reduction(evidence,mode='contraction'):
    factors = {}
    for model in ('garch.variance','gjr.variance'):
        e = evidence.get(model,{})
        qualified = (e.get('qualified') is True and e.get('vote') in (-1,0,1)
                     and isinstance(e.get('fitness'), (int,float)) and 0 <= e['fitness'] <= 1)
        reduce_vote={'contraction':1,'expansion':-1,'off':None}[mode]
        factor = 1-.5*e['fitness'] if qualified and e['vote']==reduce_vote else 1.
        factors[model] = dict(qualified=qualified, vote=e.get('vote'), fitness=e.get('fitness'), factor=factor)
    return factors['garch.variance']['factor']*factors['gjr.variance']['factor'], factors


def size_at(price, stop, predicted, count, capital, risk, vol, fee, direction=1):
    reward = direction * (predicted - price) - fee * (price + predicted) if predicted is not None else None
    distance = direction * (price - stop)
    downside = distance + fee * (price + stop)
    valid = stop > 0 and distance > 0 and reward is not None and reward > 0
    maximum = min(capital/(price*(1+fee)),risk/downside) if valid else 0.
    fraction = reward/(reward+downside) if valid else 0.
    origin = maximum*fraction
    target = min(origin*max(0,count or 0.), maximum)*vol
    return dict(price=price,stop=stop,netReward=reward,riskPerShare=downside,availableCash=capital,
                remainingRisk=risk,rewardRisk=reward/downside if valid else None,opportunityFraction=fraction,
                maxQuantity=maximum,originatingQuantity=origin,authorizedQuantity=floor(target),
                initialQuantity=floor(min(target,origin)))


class CountTrader(Strategy):
    def initialize(self, symbol, observations, config, receipt, memory_at=None):
        self.memory_at=memory_at
        self.pending_harvest=None
        self.symbol=symbol
        self.observations=observations
        self.cfg=config
        self.receipt=receipt
        self.sleeptime='1M' if config.short_opening_scalp else '5M'
        self.minutes_before_closing=config.deadline_minutes
        self.day=None
        self.orders_by_intent={}
        self.protection=None
        self.stop=None
        self.latest_signal=None
        self.assignment=None
        self.scalp=None
        self.scalp_orders={}
        self.scalp_cancel_requested=set()
        self.scalp_protection=self.scalp_exit_order=None
        self.set_market('NYSE')

    def quantity(self):
        position=self.get_position(self.symbol)
        return abs(int(position.quantity)) if position else 0

    def snapshot(self,now,price):
        self.receipt['equity'].append(dict(time=now.isoformat(),equity=float(self.get_portfolio_value()),
            cash=float(self.get_cash()),invested=self.quantity()*price))

    def place(self,qty,side,reason,*,managed=False,**kwargs):
        order=self.create_order(self.symbol,int(qty),side,**kwargs)
        self.orders_by_intent[str(order.identifier)]=reason
        if managed:
            self.scalp_orders[str(order.identifier)]=order
        self.submit_order(order)
        return order

    def cancel_protection(self):
        if self.protection and self.protection.is_active():
            self.cancel_order(self.protection)
            self._executor.process_queue(skip_first_iteration_events=False)
            if self.protection.is_active():
                raise RuntimeError('Protective order cancellation unconfirmed')
        self.protection=None

    def protect(self):
        qty=self.quantity()
        if qty:
            reason='initial-stop' if self.stop==self.initial_stop else 'trailing-stop'
            self.protection=self.place(qty,self.exit_side,reason,stop_price=self.stop)

    def market_order(self,qty,side,reason,price):
        self.cancel_protection()
        order=self.place(qty,side,reason)
        self.broker.process_pending_orders(strategy=self)
        self._executor.process_queue(skip_first_iteration_events=False)
        if not order.is_filled() or abs(float(order.get_fill_price())-price)>.00001:
            raise RuntimeError(f'{self.day} {reason} expected open {price}, broker returned {order.status} at {order.get_fill_price()}')
        if self.quantity():
            self.protect()

    def on_partially_filled_order(self, position, order, price, quantity, multiplier):
        if str(order.identifier) in self.scalp_orders:
            self.on_filled_order(position, order, price, quantity, multiplier)

    def on_canceled_order(self, order):
        key = str(order.identifier)
        if key in self.scalp_orders:
            stage = self.orders_by_intent[key]
            if stage in ENTRY_STAGES:
                self.scalp.settle(stage)
            if self.scalp.closing and self.scalp.quantity:
                self._route_scalp_exit()

    def on_filled_order(self,position,order,price,quantity,multiplier):
        reason=self.orders_by_intent[str(order.identifier)]
        managed = str(order.identifier) in self.scalp_orders
        if managed:
            # LumiBot transaction history is cumulative. Partial callbacks and final
            # re-delivery cannot expand the assignment or its stop twice.
            old_qty, old_cost, old_fee = self.scalp.executions.get(str(order.identifier), (0, 0., 0.))
            cumulative = sum(int(t.quantity) for t in order.transactions)
            cost = sum(float(t.price) * int(t.quantity) for t in order.transactions)
            fee = float(order.trade_cost or 0.)
            state = self.scalp.fill(str(order.identifier), reason, cumulative, cost / cumulative if cumulative else 0.,
                                    fee, now=self.get_datetime())
            quantity = cumulative - old_qty
            if not quantity:
                return
            price = (cost - old_cost) / quantity
            trade_fee = fee - old_fee
        else:
            trade_fee = float(order.trade_cost)
        is_entry = reason in ('originating', 'count-amplification', 'exceptional', 'harvest-runner', *ENTRY_STAGES)
        fill=dict(time=self.get_datetime().isoformat(),order=str(order.identifier),stage=reason,
                  quantity=int(quantity),price=float(price),fee=trade_fee,stop=self.scalp.stop if managed else self.stop,
                  side=self.entry_side if is_entry else self.exit_side, direction=self.direction)
        self.pending_harvest=None  # A contact belongs only to the inventory observed at the time.
        self.receipt['fills'].append(fill)
        if self.cfg.short_opening_scalp:
            if is_entry and self.assignment is None:
                decision=self.receipt['decisions'][-1]
                scalp=managed
                self.assignment=dict(id=self.scalp.id if scalp else f"{self.receipt['mode']}/{self.symbol}/{fill['time']}",ticker=self.symbol,
                    strategy='managed-scalp' if scalp else 'harvest-runner' if reason=='harvest-runner' else 'midday-count-long',side=self.direction,
                    thesis='Opening conviction and counter-movement' if scalp else 'Validated intraday continuation',
                    entryTime=fill['time'],status='open',riskBudget=self.scalp.loss_limit if scalp else decision['sizing']['remainingRisk'],
                    allocation=self.scalp.budget if scalp else decision['sizing']['availableCash'],initialStop=fill['stop'],
                    plannedMinutes=(self.scalp.exit_at-self.get_datetime()).total_seconds()/60 if scalp else
                        max(0,min(self.observations[self.get_datetime()]['minutesLeft']-self.cfg.deadline_minutes,
                                  (300 if reason=='harvest-runner' else 240)-self.observations[self.get_datetime()]['minutesElapsed'])),
                    exitPolicy='working stop, failed conviction, third touch, next boundary or 10:30 ET' if scalp else 'trailing stop, Harvest, trend failure or session cutoff',
                    orders=[],net=0.)
                self.receipt.setdefault('assignments',[]).append(self.assignment)
            if self.assignment is None:
                raise RuntimeError('Fill has no active assignment')
            fill['assignmentId']=self.assignment['id']
            self.assignment['orders'].append(fill['order'])
        if is_entry:
            self.buys.append(fill)
        else:
            if not managed and int(position.quantity) and reason!='four-hour-reduction':
                raise RuntimeError('Standalone exit left live exposure')
            shares_to_close = int(quantity)
            closed_entries, remaining_entries = [], []
            for entry in self.buys:
                closed = min(shares_to_close, entry['quantity'])
                remaining = entry['quantity'] - closed
                shares_to_close -= closed
                if closed:
                    closed_entries.append(dict(entry, quantity=closed, fee=entry['fee']*closed/entry['quantity']))
                if remaining:
                    remaining_entries.append(dict(entry, quantity=remaining, fee=entry['fee']*remaining/entry['quantity']))
            if shares_to_close:
                raise RuntimeError('Exit fill exceeds the recorded entry quantity')
            gross=sum(b['quantity']*self.direction*(float(price)-b['price']) for b in closed_entries)
            fees=sum(b['fee'] for b in closed_entries)+fill['fee']
            net=gross-fees
            planned=sum(b['quantity']*(self.direction*(b['price']-b['stop'])+self.cfg.fee_rate*(b['price']+b['stop']))
                        for b in closed_entries)
            stages={}
            for b in closed_entries:
                stages[b['stage']]=stages.get(b['stage'],0.)+b['quantity']*self.direction*(float(price)-b['price'])-b['fee']-fill['fee']*b['quantity']/int(quantity)
            limit=self.scalp.loss_limit if managed else self.risk_budget
            self.receipt['trades'].append(dict(session=self.day,buys=closed_entries,exit=fill, direction=self.direction,
                net=net,gross=gross,fees=fees,plannedRisk=planned,realizedR=net/planned if planned>0 else 0.,
                dailyRiskBudget=limit,breach=max(0.,-net-limit),stageNet=stages))
            self.buys = remaining_entries
            self.consumed_loss+=max(0.,-net)
            if self.assignment is not None:
                self.assignment['net']+=net
                if managed:
                    self.assignment.update(investedDollarDays=self.scalp.dollar_days, touches=self.scalp.touches,
                        lastExitTime=fill['time'],exitReason=reason,transferIntents=self.scalp.transfers.copy())
                if not remaining_entries and (self.scalp.closed if managed else not int(position.quantity)):
                    self.assignment.update(status='closed',exitTime=fill['time'],exitReason=reason)
                    self.assignment=None
            if not managed:
                self.protection=None
        if managed:
            self.receipt.setdefault('scalpEvents', []).append(dict(time=fill['time'], event='broker-fill', stage=reason,
                order=fill['order'], touch=self.scalp.touches, **state))
            self._protect_scalp()

    def before_market_closes(self):
        obs=self.observations.get(self.get_datetime())
        if obs and obs['minutesLeft']==self.cfg.deadline_minutes and self.day==obs['session'] and self.day not in self.receipt.get('flatAtCutoff',[]):
            self.on_trading_iteration()

    def on_trading_iteration(self):
        now=self.get_datetime()
        obs=self.observations.get(now)
        if obs is None:
            return
        day=obs['session']; price=obs['open']; cfg=self.cfg
        if self.day!=day:
            if self.quantity() or (self.protection and self.protection.is_active()):
                raise RuntimeError(f'Overnight position at {day}')
            self.day=day; self.entered=False; self.amplified=False; self.exceptional=False
            self.pending_harvest=None
            self.direction=1; self.entry_side='buy'; self.exit_side='sell'
            self.midday_evidence=None;self.harvest_done=False;self.runner_budget=0.;self.runner_entered=False
            self.scalp=None; self.scalp_orders={}; self.scalp_cancel_requested=set()
            self.scalp_protection=self.scalp_exit_order=None
            self.buys=[]; self.stop=None; self.consumed_loss=0.
            self.risk_budget=cfg.risk_fraction*min(float(self.get_cash()),float(self.get_portfolio_value()))
            self.receipt['sessions'].append(day)
            if len(self.receipt['sessions']) in (1,2) or len(self.receipt['sessions'])%50==0:
                print(f'{self.symbol} processing {day} (session {len(self.receipt["sessions"])})',flush=True)
        self.snapshot(now,price)
        qty=self.quantity()
        if cfg.short_opening_scalp and self.midday_evidence is None and obs['minutesElapsed'] <= 60:
            self.short_scalp_iteration(now,obs,price,qty)
            if obs['minutesLeft'] == cfg.deadline_minutes and not self.quantity():
                self.receipt.setdefault('flatAtCutoff',[]).append(day)
            return
        if cfg.short_opening_scalp and self.midday_evidence is not None and obs['minutesElapsed'] >= min(240,obs['sessionMinutes']-cfg.deadline_minutes):
            self.midday_harvest(now,obs,price,qty)
            if obs['minutesLeft']==cfg.deadline_minutes and self.day not in self.receipt.setdefault('flatAtCutoff',[]):
                self.receipt['flatAtCutoff'].append(self.day)
            return
        if obs['minutesLeft']==cfg.deadline_minutes:
            if qty:
                if self.direction*(price-self.stop)<=0:
                    self.broker.process_pending_orders(strategy=self)
                    self._executor.process_queue(skip_first_iteration_events=False)
                if self.quantity(): self.market_order(self.quantity(),self.exit_side,'session-expiration',price)
            if self.quantity():
                raise RuntimeError(f'Closing fill pending at {now}')
            self.receipt.setdefault('flatAtCutoff',[]).append(day)
            self.snapshot(now,price)
            return
        if obs['minutesLeft']<cfg.deadline_minutes or 'vwap' not in obs:
            return
        if cfg.short_opening_scalp and self.midday_evidence is None:
            self.short_scalp_iteration(now,obs,price,qty)
            return
        if qty:
            # The broker has already tested the prior bar against the stop active then.
            tightened=(obs['previousHigh']-self.distance if self.direction > 0 else obs['previousLow']+self.distance)
            if self.direction*(tightened-self.stop)>0 and self.direction*(price-tightened)>0:
                self.cancel_protection()
                self.stop=tightened
                self.protect()
            if self.direction*(price-self.stop)<=0:
                return  # Standing stop is processed by LumiBot at this bar, including an opening gap.
        if cfg.short_opening_scalp:
            review=obs.get('middayReview')
            if review and qty and ((obs['count'] or 0)<=0 or (review['directionalScore']<0 and
                    obs['close']<obs['vwap'] and review['forecastClose']<=price)):
                self.market_order(qty,self.exit_side,'midday-conviction-failure',price)
                return
            if review:
                self.midday_evidence['validationVotes']=review['directions']
            if not self.entered and obs.get('middayOpportunity'):
                self.midday_evidence=obs['middayOpportunity']
            obs = {**obs,'adaptive':self.midday_evidence,'middayTransition':True,'trendDirection':obs.get('middayTrend'),
                   'rangeHigh':self.midday_evidence['rangeHigh'],'rangeLow':self.midday_evidence['rangeLow']}
        if self.memory_at:
            memory=self.memory_at(now)
            obs={**obs,'marketMemory':memory,'tradeZone':memory.get('tradeZone'),'atr':memory.get('atr')}
        if cfg.weighting != 'original':
            self.adaptive_iteration(now, obs, price, qty)
            return
        profitable=qty and sum(b['quantity']*(price-b['price']-cfg.fee_rate*price)-b['fee'] for b in self.buys)>0
        favorable=obs['close']>obs['rangeHigh'] and obs['close']>obs['vwap']
        failure=obs['close']<obs['rangeHigh'] and obs['close']<obs['vwap']
        trade=obs['tradeZone']
        inside=bool(trade and trade['low']<price<trade['high'])
        memory=obs['pressure']
        opposing=any(m['side']=='upper' and m['low']<=price<=m['high']
                     and m['low']<=obs['close']<=m['high'] and m['pressureStateLong']=='OPPOSING'
                     for m in memory.values())
        if cfg.pressure_mode!='full':
            opposing=any(cfg.pressure_mode!='off' and m['side']=='upper' and m['low']<=price<=m['high']
                and m['low']<=obs['close']<=m['high'] and m['validDirectionalVolume']
                and m['marketDirectionalPressure']<=-.10 and (cfg.pressure_mode=='direction' or
                (m['relativeIntensity'] is not None and m['relativeIntensity']>=1.)) for m in memory.values())
        assess=obs['minutesElapsed']%cfg.assessment_minutes==0
        contact=qty and self.harvest_contact(now,obs,1,price,profitable,assess=assess)
        if qty and assess and (failure or contact or profitable and opposing):
            self.market_order(qty,'sell','orb-vwap-failure' if failure else 'structural-harvest',price)
            return
        if self.entered and not qty: return
        initial=not self.entered
        if initial and not obs['breakout'] and not obs['opposite']: return
        if not initial and not assess: return
        stop=obs['rangeLow'] if initial else self.stop
        open_risk=sum(max(0.,b['quantity']*(b['price']-stop+cfg.fee_rate*stop)+b['fee']) for b in self.buys)
        risk=max(0.,self.risk_budget-self.consumed_loss-open_risk)
        # All entries here are synchronous market orders. Only the protective sell may be pending.
        cash=float(self.get_cash())
        factor,vol=volatility_reduction(obs['vol'],cfg.volatility_mode)
        sizing=size_at(price,stop,obs['median'],obs['count'],cash,risk,factor,cfg.fee_rate)
        gates=dict(positiveOpening=obs['openingUp'],breakout=obs['breakout'] if initial else favorable,
            aboveVWAP=obs['close']>obs['vwap'] and price>obs['vwap'] and price>obs['rangeHigh'],
            relativeVolume=obs['rvol'] is not None and obs['rvol']>=cfg.relative_volume,
            countPositive=(obs['count'] or 0)>0, positiveReward=(sizing['netReward'] or 0)>0,
            validStop=0<stop<price, tradeZone=inside)
        if not initial:
            gates.update(profitable=bool(profitable),momentum=bool(favorable))
        step='originating' if initial else 'count-amplification'
        if initial: quantity=sizing['initialQuantity']
        else:
            quantity=min(max(0,self.target-qty),sizing['authorizedQuantity']) if not self.amplified else 0
        if not initial and obs['minutesElapsed']==cfg.assessment_minutes*ceil(obs['sessionMinutes']/2/cfg.assessment_minutes):
            special=dict(enabled=cfg.exceptional_pyramid,midMove=obs['strongMove'],
                midVolume=obs['strongVolume'],buyVolume=obs['flow']>0,
                squeeze=(not cfg.require_squeeze or obs['expansion']),room=bool(inside and
                    obs['atr'] is not None and trade['high']-price>=.25*obs['atr']))
            passed=all(gates.values()) and all(special.values())
            self.receipt['exceptionalAssessments'].append(dict(time=now.isoformat(),gates=gates|special,
                sizing=sizing,eligible=passed,measurements=obs['window']))
            if passed and not self.exceptional:
                step='exceptional';quantity=sizing['authorizedQuantity']
        if step=='count-amplification' and self.amplified: quantity=0
        accepted=bool(all(gates.values()) and quantity>0)
        self.receipt['decisions'].append(dict(time=now.isoformat(),session=day,stage=step,gates=gates,
            accepted=accepted,quantity=quantity if accepted else 0,sizing=sizing,count=obs['count'],
            vol=vol,rvol=obs['rvol'],median=obs['median'],breakout=obs['breakout'],
            opposite=obs['opposite'],vwap=obs['vwap'],openingHigh=obs['rangeHigh'],openingLow=obs['rangeLow'],
            window=obs['window'],pressure=memory))
        if not accepted:return
        if initial:
            self.entered=True;self.target=sizing['authorizedQuantity'];self.initial_stop=self.stop=stop
            self.distance=(price-stop)*cfg.trail_distance_factor
        elif step=='count-amplification':self.amplified=True
        else:self.exceptional=True
        self.market_order(quantity,'buy',step,price)

    def harvest_contact(self,now,obs,side,price,profitable,*,assess=True):
        from app.python_models.count_harvest import structural_harvest
        memory=obs.get('marketMemory')
        if self.pending_harvest is None and memory and profitable:
            result=structural_harvest(memory,side,price,True)
            if result['triggered']:
                self.pending_harvest=dict(time=now.isoformat(),side=side,zones=memory['zones'],decision=result)
                self.receipt.setdefault('harvestContacts',[]).append(self.pending_harvest)
        if not assess or self.pending_harvest is None:
            return False
        contact,self.pending_harvest=self.pending_harvest,None
        eligible=bool(profitable and contact['side']==side)
        contact.update(assessedAt=now.isoformat(),eligibleAtAssessment=eligible)
        return eligible

    def adaptive_iteration(self, now, obs, price, qty):
        cfg = self.cfg
        research = obs.get('adaptive') or {}
        opening = research.get('opening')
        initial = not self.entered
        if initial and ((not obs.get('middayTransition') and obs['minutesElapsed']>cfg.opening_window_minutes)
                        or not opening or now.timestamp() != opening['time']):
            return
        if self.entered and not qty:
            return
        side = opening['side'] if initial else self.direction
        trade = obs['tradeZone']
        inside = bool(trade and trade['low'] < price < trade['high'])
        boundary = opening['boundary']
        closes_directionally = side * (obs['close'] - obs['vwap']) > 0 and side * (obs['close'] - boundary) > 0
        returns = sum(b['quantity'] * (side*(price-b['price']) - cfg.fee_rate*price) - b['fee'] for b in self.buys)
        meets_trend = closes_directionally and obs.get('trendDirection') == side
        count = research['count']
        position_count = side*(count or 0.)
        pressure = obs['pressure'].values()
        opposing = any(m['low'] <= price <= m['high'] and m['low'] <= obs['close'] <= m['high']
            and m.get('validDirectionalVolume') and (m.get('occupancy') or 0) >= 3
            and (m.get('relativeIntensity') or 0.) >= 1. and m.get('marketDirectionalPressure') is not None
            and side * m['marketDirectionalPressure'] <= -cfg.harvest_pressure
            and m['side'] == ('upper' if side > 0 else 'lower') for m in pressure)
        room = side * ((trade['high'] if side > 0 else trade['low']) - price) if inside else 0.
        required_room = .25 * (obs['atr'] or 0.)
        if qty:
            failed = side*(obs['close']-boundary)<0 and side*(obs['close']-obs['vwap'])<0
            if position_count < 0 or failed or self.harvest_contact(now,obs,side,price,returns>0) or returns > 0 and opposing:
                reason = 'count-invalidated' if position_count < 0 else 'orb-vwap-failure' if failed else 'structural-harvest'
                self.market_order(qty, self.exit_side, reason, price)
                return
            if obs['minutesElapsed'] == 240:
                reduce = not meets_trend or room <= required_room
                self.receipt.setdefault('fourHourReviews', []).append(dict(time=now.isoformat(), trend=obs['trendDirection'],
                    price=price, positionQuantity=qty, netAtOpen=returns, structuralRoom=room, reduce=reduce))
                if reduce:
                    quantity = max(1, floor(qty*cfg.four_hour_reduce_fraction))
                    self.market_order(quantity, self.exit_side, 'four-hour-reduction', price)
                    return
        if not initial and (self.amplified or obs['minutesElapsed'] % cfg.assessment_minutes):
            return
        stop = (obs['rangeLow'] if side > 0 else obs['rangeHigh']) if initial else self.stop
        open_risk = sum(max(0., b['quantity']*(side*(b['price']-stop) + cfg.fee_rate*stop) + b['fee'])
                        for b in self.buys)
        risk = max(0., self.risk_budget - self.consumed_loss - open_risk)
        factor, volatility = volatility_reduction(research['volatility'], cfg.volatility_mode)
        sizing = size_at(price, stop, obs['median'], position_count, float(self.get_cash()), risk, factor, cfg.fee_rate, side)
        gates = dict(breakout=side*(price-boundary)>0, countPositive=position_count>0,
                     aboveVWAP=closes_directionally and side*(price-obs['vwap'])>0,
                     countValidated=opening['confidenceCount']=='validated',
                     relativeVolume=obs['rvol'] is not None and obs['rvol']>=cfg.relative_volume,
                     tradeZone=inside, noOpposingPressure=not opposing,
                     validStop=stop>0 and side*(price-stop)>0, positiveReward=(sizing['netReward'] or 0)>0)
        if cfg.five_minute_references and not obs.get('middayTransition'):
            references = obs.get('fiveMinuteReferences')
            gates['noWeightedFiveMinuteReversal'] = references is not None and side*references['eventCount']>=0
        step = 'originating' if initial else 'count-amplification'
        if initial:
            authorized = sizing['initialQuantity']
            quantity = min(authorized, max(1, floor(authorized*cfg.initial_risk_share)))
        else:
            gates.update(profitable=returns>0, establishedTrend=meets_trend, rewardRoom=room>required_room,
                         rewardRisk=(sizing['rewardRisk'] or 0)>=cfg.pyramid_reward_risk)
            quantity = min(max(0, self.target-qty), sizing['authorizedQuantity'])
        accepted = all(gates.values()) and quantity > 0
        self.receipt['decisions'].append(dict(time=now.isoformat(), session=self.day, stage=step, gates=gates,
            accepted=accepted, quantity=quantity if accepted else 0, sizing=sizing, count=count, vol=volatility,
            rvol=obs['rvol'], median=obs['median'], breakout=gates['breakout'], vwap=obs['vwap'], window=obs['window'],
            opening=opening, forecastWeighting=research['forecastWeighting'], validationVotes=research['validationVotes'],
            direction=side, pressure=obs['pressure'], fiveMinuteReferences=obs.get('fiveMinuteReferences')))
        if not accepted:
            return
        if initial:
            self.entered = True
            self.direction = side
            self.entry_side, self.exit_side = ('buy', 'sell') if side > 0 else ('sell_short', 'buy_to_cover')
            self.target = sizing['authorizedQuantity']
            self.initial_stop = self.stop = stop
            self.distance = side*(price-stop)*cfg.trail_distance_factor
        else:
            self.amplified = True
        self.market_order(quantity, self.entry_side, step, price)

    def _protect_scalp(self):
        scalp = self.scalp
        if not scalp.quantity or self.scalp_exit_order and self.scalp_exit_order.is_active():
            return
        if scalp.closing and scalp.closing not in ('initial-stop', 'trailing-stop'):
            self._route_scalp_exit()
            return
        stage = 'initial-stop' if scalp.stop == scalp.initial_stop else 'trailing-stop'
        order = self.scalp_protection
        if order and order.is_active():
            filled = sum(int(t.quantity) for t in order.transactions)
            if int(order.quantity) == filled + scalp.quantity and float(order.stop_price) == scalp.stop:
                scalp.confirm_protection(int(order.quantity)-filled,float(order.stop_price))
                return
            if self.is_backtesting and int(order.quantity) != filled + scalp.quantity:
                # The installed Pandas execution broker supports price modification only. Its
                # cancellation and replacement are reconciled on the same simulated clock tick.
                self.cancel_order(order)
                self._executor.process_queue(skip_first_iteration_events=False)
                if order.is_active():
                    raise RuntimeError('Scalp protection resize cancellation unconfirmed')
                if not scalp.quantity:
                    return
                order=self.place(scalp.quantity,self.exit_side,stage,managed=True,stop_price=scalp.stop)
                self.scalp_protection=order
                action='stop-resized'
            else:
                self.orders_by_intent[str(order.identifier)] = stage
                changes={'quantity':filled+scalp.quantity} if int(order.quantity)!=filled+scalp.quantity else {}
                self.modify_order(order, stop_price=scalp.stop, reason='managed scalp protection',**changes)
                action = 'stop-modified'
        else:
            order = self.place(scalp.quantity, self.exit_side, stage, managed=True, stop_price=scalp.stop)
            self.scalp_protection = order
            action = 'stop-submitted'
        if order.is_active():
            scalp.confirm_protection(int(order.quantity)-sum(int(t.quantity) for t in order.transactions),float(order.stop_price))
        self.receipt.setdefault('scalpEvents', []).append(dict(time=self.get_datetime().isoformat(), event=action,
            order=str(order.identifier), quantity=scalp.quantity, stop=scalp.stop, weightedEntry=scalp.weighted_entry))

    def _route_scalp_exit(self):
        scalp = self.scalp
        working = [o for key,o in self.scalp_orders.items() if self.orders_by_intent[key] in ENTRY_STAGES and o.is_active()]
        stopping = scalp.closing in ('initial-stop', 'trailing-stop')
        if not stopping and self.scalp_protection and self.scalp_protection.is_active():
            working.append(self.scalp_protection)
        for order in working:
            key = str(order.identifier)
            if key not in self.scalp_cancel_requested:
                self.scalp_cancel_requested.add(key)
                self.cancel_order(order)
        if working or not scalp.quantity or self.scalp_exit_order and self.scalp_exit_order.is_active():
            return
        if stopping and self.scalp_protection and self.scalp_protection.is_active():
            return
        self.scalp_exit_order = self.place(scalp.quantity, self.exit_side, scalp.closing, managed=True)

    def short_scalp_iteration(self, now, obs, price, qty):
        cfg = self.cfg
        elapsed = obs['minutesElapsed']
        evidence = obs.get('openingConviction') or (obs.get('adaptive') or {}).get('openingConviction') or {}
        if self.scalp is None and 30 <= elapsed < 60 and evidence.get('qualified'):
            primary = evidence.get('primarySide', evidence.get('side'))
            if cfg.scalp_mode == 'bullish-pullback-short' and primary != 1:
                return
            side = -1 if cfg.scalp_mode == 'bullish-pullback-short' else primary
            self.direction = side
            self.entry_side, self.exit_side = ('buy','sell') if side > 0 else ('sell_short','buy_to_cover')
            self.scalp = ManagedScalp(cfg, side=side, primary_side=primary, session_open=now - timedelta(minutes=elapsed),
                session_close=now + timedelta(minutes=obs['minutesLeft']),
                assignment_id=f"{self.receipt['mode']}/{self.symbol}/{self.day}/scalp", budget=obs.get('scalpBudget'))
        scalp = self.scalp
        if scalp is not None and not scalp.closed:
            stats = obs.get('scalpStatistics') or {}
            quote = obs.get('scalpQuote') or {}
            state = scalp.observe(now, price, reference=stats.get('reference',obs.get('close')),
                atr=stats.get('atr'), levels=stats.get('levels',()), conviction=obs.get('scalpConvictionValid',True),
                pullback_valid=not scalp.overlay or bool((obs.get('pullbackEvidence') or {}).get('qualified')),
                buying_power=min(float(self.get_cash()),obs.get('scalpBuyingPower',float('inf'))),
                shortable=obs.get('shortable') is True, bid=quote.get('bid'), ask=quote.get('ask'))
            self.receipt.setdefault('scalpEvents',[]).append(dict(time=now.isoformat(), event='observation', **state))
            if state['kind'] == 'entry':
                self.initial_stop, self.stop = scalp.initial_stop, scalp.stop
                self.receipt['decisions'].append(dict(time=now.isoformat(),session=self.day,stage=state['stage'],
                    accepted=True, quantity=state['quantity'],sizing=state['sizing'],opening=evidence,
                    direction=scalp.side, count=obs.get('count'),window=obs.get('window'),breakout=False))
                if scalp.quantity:
                    self._protect_scalp()
                self.place(state['quantity'], self.entry_side, state['stage'], managed=True, limit_price=state['limitPrice'])
            elif state['kind'] == 'exit':
                self._route_scalp_exit()
            elif state['kind'] == 'protect' or scalp.quantity and not scalp.closing:
                self._protect_scalp()
            if self.is_backtesting and state['kind'] in ('entry','exit'):
                self._executor.process_queue(skip_first_iteration_events=False)
                self.broker.process_pending_orders(strategy=self)
                self._executor.process_queue(skip_first_iteration_events=False)
        if elapsed >= 60 and (scalp is None or scalp.closed):
            if self.assignment is not None and self.assignment.get('strategy') == 'managed-scalp' and not scalp.quantity:
                self.assignment.update(status='closed',exitTime=self.assignment['lastExitTime'])
                self.assignment=None
            if self.day not in self.receipt.setdefault('scalpFlatAtCutoff',[]):
                self.receipt['scalpFlatAtCutoff'].append(self.day)
            middle = obs.get('middayOpportunity')
            if middle:
                self.midday_evidence = middle
                self.entered = self.amplified = self.exceptional = False
                self.receipt.setdefault('middayTransitions',[]).append(dict(time=now.isoformat(),
                    status='qualified for 30-minute management',side=middle['opening']['side'],forecast=obs['middayReview']))
                self.adaptive_iteration(now,{**obs,'adaptive':middle,'middayTransition':True,
                    'trendDirection':obs.get('middayTrend'),'rangeHigh':middle['rangeHigh'],'rangeLow':middle['rangeLow']},price,self.quantity())

    def midday_harvest(self,now,obs,price,qty):
        if not self.harvest_done:
            self.harvest_done=True
            if qty:
                primary=self.assignment
                principal=sum(f['quantity']*f['price'] for f in self.buys)
                self.market_order(qty,self.exit_side,'midday-harvest',price)
                if primary and primary['status']=='closed' and primary['net']>0:
                    self.runner_budget=min(float(self.get_cash()),principal*self.cfg.midday_runner_fraction)
            qty=self.quantity()
        if obs['minutesElapsed']>=min(300,obs['sessionMinutes']-self.cfg.deadline_minutes):
            if qty:self.market_order(qty,self.exit_side,'runner-cutoff',price)
            return
        review=obs.get('runnerReview')
        if qty:
            if review and not review['qualified']:
                self.market_order(qty,self.exit_side,'runner-momentum-failure',price)
            elif review and self.stop<review['support']<price:
                self.cancel_protection();self.stop=review['support'];self.protect()
            return
        if self.runner_entered or not self.runner_budget or not review or not review['qualified']:
            return
        stop=review['support'];risk=self.runner_budget*self.cfg.risk_fraction
        per_share=price-stop+self.cfg.fee_rate*(price+stop)
        if not 0<stop<price or per_share<=0:return
        shares=floor(min(self.runner_budget/(price*(1+self.cfg.fee_rate)),risk/per_share))
        if shares:
            self.runner_entered=True;self.initial_stop=self.stop=stop
            self.receipt['decisions'].append(dict(time=now.isoformat(),session=self.day,stage='harvest-runner',accepted=True,
                quantity=shares,sizing=dict(availableCash=self.runner_budget,remainingRisk=risk,price=price),review=review))
            self.market_order(shares,'buy','harvest-runner',price)

