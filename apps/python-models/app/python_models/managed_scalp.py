# Entity: Trading
# Relationship: Sizes and manages one directional paper scalp against its reserved capital, distinct observed touches and reconciled broker fills.
from datetime import datetime, timedelta
from math import ceil, floor, isfinite
from zoneinfo import ZoneInfo


NY = ZoneInfo('America/New_York')
ENTRY_STAGES = ('opening-scalp', 'scalp-add')


class ManagedScalp:
    def __init__(self, settings, *, side, session_open, session_close, assignment_id, budget=None, primary_side=None):
        if side not in (-1, 1) or session_open.utcoffset() is None or session_close.utcoffset() is None:
            raise ValueError('A signed direction and exchange session timestamps are required')
        start = session_open.astimezone(NY)
        self.start = max(start, start.replace(hour=10, minute=0, second=0, microsecond=0))
        self.cutoff = min(session_close - timedelta(minutes=30),
                          self.start.replace(hour=10, minute=30, second=0, microsecond=0))
        self.id, self.side, self.cfg = assignment_id, side, settings
        self.primary_side = side if primary_side is None else primary_side
        self.overlay = self.primary_side == 1 and side == -1 and settings.scalp_mode == 'bullish-pullback-short'
        self.budget = min(settings.scalp_budget, settings.scalp_budget if budget is None else float(budget))
        if not isfinite(self.budget) or self.budget < 0:
            raise ValueError('Invalid reserved scalp capital')
        self.loss_limit = min(self.budget * settings.risk_fraction,
                              settings.scalp_max_loss if settings.scalp_max_loss is not None else float('inf'))
        self.quantity = self.touches = 0
        self.weighted_entry = self.entry_fees = self.net = self.dollar_days = 0.
        self.initial_stop = self.stop = self.exit_at = self.last_at = self.occupied_at = None
        self.extreme = self.adverse_extreme = self.favorable = None
        self.armed, self.closed, self.closing = True, False, None
        self.pending = {}
        self.pending_prices = {}
        self.executions = {}
        self.entries = 0
        self.first_quantity=0
        self.first_principal=0.
        self.cycle_principal = self.released_principal = self.cycle_net_start = 0.
        self.transfers = []
        self.cycle_orders=[]
        self.fill_transfers={}
        self.protected_quantity = 0
        self.protected_stop = None
        self.ratchet_confirmed = False
        self.primary_failed = False
        self.reinvestment_allowed = True

    def _result(self, kind, stage, quantity=0, **detail):
        return dict(kind=kind, stage=stage, quantity=quantity, stop=self.stop, touch=self.touches, **detail)

    def _round_stop(self, price, tick):
        rounding = floor if self.side == 1 else ceil
        return round(rounding(round(price / tick, 8)) * tick, 4)

    def _tighten(self, candidate, market, tick):
        stop = self._round_stop(candidate, tick)
        if stop > 0 and self.side * (market - stop) >= tick - 1e-8:
            if self.stop is None or self.side * (stop - self.stop) > 1e-8:
                self.stop = stop

    def _trail(self, market, distance, levels, tick):
        side, mode = self.side, self.cfg.scalp_trailing_stop
        if self.favorable is None or side * (market - self.favorable) > 0:
            self.favorable = market
        if mode in ('volatility', 'hybrid'):
            self._tighten(self.favorable - side * distance * self.cfg.trail_distance_factor, market, tick)
        if mode in ('structural', 'hybrid'):
            for level in levels:
                if level is not None and isfinite(level):
                    self._tighten(level - side * tick, market, tick)
        if mode in ('profit', 'hybrid'):
            gain = side * (self.favorable - self.weighted_entry)
            if gain >= max(distance, 2 * self.cfg.fee_rate * self.weighted_entry + tick):
                self._tighten(self.weighted_entry + side * gain / 2, market, tick)

    def _exit(self, stage):
        if stage=='scalp-conviction-failure':
            self.primary_failed=True
        if stage in ('ticker-exit','scalp-protection-rejected','scalp-fill-risk-breach'):
            self.reinvestment_allowed=False
        self.closing = stage if stage in ('scalp-cutoff','scalp-conviction-failure','ticker-exit','midday-harvest','runner-cutoff') else self.closing or stage
        if not self.quantity and not self.pending:
            self.closed = True
        return self._result('exit', self.closing, self.quantity)

    def observe(self, now, price, *, reference=None, atr=None, levels=(), conviction=True,
                buying_power=0., shortable=False, bid=None, ask=None, pullback_valid=True):
        if now.utcoffset() is None or not isfinite(price) or price <= 0:
            raise ValueError('A timestamped positive market observation is required')
        if (bid is not None or ask is not None) and (bid is None or ask is None or not 0 < bid <= ask
                                                      or not isfinite(bid) or not isfinite(ask)):
            raise ValueError('An executable quote needs both sides')
        if self.closed or now < self.start or self.last_at is not None and now <= self.last_at:
            return self._result('none', 'inactive-or-duplicate')
        self.last_at = now
        side, cfg = self.side, self.cfg
        trend = self.primary_side
        market = price if bid is None else (bid if side > 0 else ask)
        entry = price if bid is None else (ask if side > 0 else bid)
        tick = .01 if market >= 1 else .0001
        if now >= self.cutoff:
            return self._exit('scalp-cutoff')
        if self.closing or not conviction:
            return self._exit('scalp-conviction-failure' if not conviction else self.closing)
        if self.quantity and self.stop is not None and side * (market - self.stop) <= 0:
            return self._exit('initial-stop' if self.stop == self.initial_stop else 'trailing-stop')
        if (not self.overlay or self.entries==2) and self.exit_at is not None and now >= self.exit_at:
            return self._exit('scalp-candle-end')

        valid_atr = atr is not None and isfinite(atr) and atr > 0
        distance = max(tick, atr * cfg.scalp_atr_multiplier if valid_atr else market * cfg.scalp_fixed_stop_fraction)
        previous_stop = self.stop
        if self.quantity:
            self._trail(market, distance, levels, tick)
        threshold = max(tick, (atr if valid_atr else market * cfg.scalp_fixed_stop_fraction) * cfg.scalp_touch_atr_fraction)
        if self.extreme is None:
            self.extreme = reference if reference is not None and isfinite(reference) and reference > 0 else price
        # The high/low watermark uses successive observed prices. A partial rebound of the
        # threshold rearms a distinct event. An uninterrupted adverse move stays one touch.
        if not self.armed:
            if trend * (price - self.adverse_extreme) < 0:
                self.adverse_extreme = price
            if trend * (price - self.adverse_extreme) >= threshold - 1e-9:
                self.armed, self.extreme = True, price
        elif trend * (self.extreme - price) >= threshold - 1e-9 and (pullback_valid or self.touches >= 2):
            self.touches += 1
            self.armed, self.adverse_extreme = False, price
            if self.touches >= 3:
                return self._exit('scalp-third-touch')
            if self.touches == 2 and not self.quantity and not (self.overlay and self.entries == 1 and not self.pending):
                return self._result('none', 'scalp-add-unavailable')
            if self.overlay and self.touches==2:
                first_net=self.net if not self.quantity else self.quantity*(side*(market-self.weighted_entry)-cfg.fee_rate*market)-self.entry_fees
                protected=self.ratchet_confirmed and (not self.quantity or self.protected_quantity >= self.quantity)
                if first_net<=0 or not protected:
                    return self._result('none','scalp-second-risk-unqualified',firstNet=first_net,workingProtection=protected)
            boundary = now.replace(minute=(now.minute // 5) * 5, second=0, microsecond=0) + timedelta(minutes=5)
            if self.overlay and self.touches==1:
                boundary = self.cutoff
            elif not self.overlay and self.touches == 2:
                boundary = self.exit_at + timedelta(minutes=5)
            if (boundary > self.cutoff or not self.overlay and self.touches == 1 and boundary == self.cutoff
                    or side < 0 and (not cfg.allow_short_scalps or not shortable)):
                if not self.quantity and not self.pending:
                    self.closed = True
                return self._result('none', 'scalp-ineligible')
            initial_distance = distance if cfg.scalp_initial_stop == 'atr' else max(tick, market * cfg.scalp_fixed_stop_fraction)
            self._tighten(market - side * initial_distance, market, tick)
            if self.overlay and cfg.scalp_trailing_stop in ('structural', 'hybrid'):
                for level in levels:
                    if level is not None and isfinite(level):
                        self._tighten(level - side * tick, market, tick)
            if self.stop is None or side * (market - self.stop) < tick - 1e-8:
                return self._result('none', 'scalp-stop-unavailable')
            fraction = cfg.scalp_first_fraction if self.touches == 1 else cfg.scalp_add_fraction
            fee = cfg.fee_rate
            reserved = sum(n * self.pending_prices[stage] * (1 + fee) for stage, n in self.pending.items())
            pending_risk = sum(n * max(0., side * (self.pending_prices[stage] - self.stop)
                                       + fee * (self.pending_prices[stage] + self.stop)) for stage, n in self.pending.items())
            committed = self.quantity * self.weighted_entry + self.entry_fees + reserved + self.released_principal
            available = max(0., min(self.budget * fraction, self.budget - committed, buying_power))
            risk_per_share = side * (entry - self.stop) + fee * (entry + self.stop)
            open_risk = max(0., self.quantity * (side * (self.weighted_entry - self.stop) + fee * self.stop) + self.entry_fees)
            risk = max(0., self.loss_limit + min(0., self.net) - open_risk - pending_risk)
            quantity = max(0, floor(min(available / (entry * (1 + fee)), risk / risk_per_share)))
            if self.overlay and self.touches==2:
                quantity=min(quantity,max(0,self.first_quantity-1),max(0,floor((self.first_principal-tick)/(entry*(1+fee)))))
            sizing = dict(availableCash=available, remainingRisk=risk, riskPerShare=risk_per_share, openRisk=open_risk,
                          scalpBudget=self.budget, maxLoss=self.loss_limit, price=entry, authorizedQuantity=quantity)
            if quantity:
                stage = ENTRY_STAGES[self.touches - 1]
                self.pending[stage] = quantity
                self.entries += 1
                self.pending_prices[stage] = entry
                self.exit_at = boundary
                if self.initial_stop is None:
                    self.initial_stop = self.stop
                return self._result('entry', stage, quantity, limitPrice=entry, sizing=sizing, exitAt=boundary.isoformat())
            if not self.quantity and not self.pending:
                self.closed = True
            return self._result('none', 'scalp-risk-or-capital-limit', sizing=sizing)
        elif trend * (price - self.extreme) > 0:
            self.extreme = price
        if self.quantity and self.stop != previous_stop:
            return self._result('protect', 'trailing-stop', self.quantity)
        return self._result('none', 'monitoring')

    def settle(self, stage, *, now=None):
        self.pending.pop(stage, None)
        self.pending_prices.pop(stage, None)
        if not self.quantity and not self.pending and (self.touches or self.closing):
            self.closed = True
            self._release(now or self.occupied_at or self.last_at)

    def fill(self, order_id, stage, cumulative_quantity, cumulative_average, cumulative_fee=0., *, now):
        """Apply a broker's cumulative fill once, including corrections to the cumulative fee."""
        quantity = int(cumulative_quantity)
        if quantity != cumulative_quantity or quantity < 0 or not isfinite(cumulative_fee) or cumulative_fee < 0:
            raise ValueError('Invalid cumulative scalp fill')
        if quantity and (not isfinite(cumulative_average) or cumulative_average <= 0):
            raise ValueError('Invalid cumulative scalp price')
        prior, prior_cost, prior_fee = self.executions.get(order_id, (0, 0., 0.))
        if quantity < prior:
            return self.protection()
        delta = quantity - prior
        cost = quantity * cumulative_average if quantity else 0.
        fee = cumulative_fee - prior_fee
        if not delta and not fee and abs(cost-prior_cost)<1e-8:
            return self.protection()
        if not delta and order_id in self.fill_transfers:
            entry=stage in ENTRY_STAGES
            correction=(-self.side if entry else self.side)*(cost-prior_cost)-fee
            principal_change=cost-prior_cost if entry else 0.
            self.net+=correction; self.cycle_net_start+=correction; self.released_principal+=principal_change
            transfer=self.transfers[self.fill_transfers[order_id]]
            transfer['netUsd']+=correction; transfer['principalUsd']+=principal_change
            transfer['releasedUsd']=round(max(0.,transfer['netUsd']+transfer['principalUsd']),8)
            self.executions[order_id]=quantity,cost,cumulative_fee
            return self.protection()
        if now.utcoffset() is None or self.occupied_at is not None and now < self.occupied_at:
            raise ValueError('Scalp broker fills must be reconciled in execution time order')
        if self.occupied_at is not None:
            self.dollar_days += self.quantity * self.weighted_entry * (now-self.occupied_at).total_seconds() / 86400
        self.occupied_at = now
        if delta and order_id not in self.cycle_orders:
            self.cycle_orders.append(order_id)
        if stage in ENTRY_STAGES and not delta and not self.quantity:
            self.net -= fee
        elif stage in ENTRY_STAGES:
            total = self.quantity * self.weighted_entry + cost - prior_cost
            self.quantity += delta
            if stage==ENTRY_STAGES[0]:
                self.first_quantity+=delta
                self.first_principal+=cost-prior_cost
            self.cycle_principal += cost - prior_cost
            self.weighted_entry = total / self.quantity if self.quantity else 0.
            self.entry_fees += fee
            if stage in self.pending:
                self.pending[stage] -= delta
                if self.pending[stage] <= 0:
                    self.pending.pop(stage)
                    self.pending_prices.pop(stage, None)
            self.closed = False
            used=self.released_principal + self.quantity*self.weighted_entry + self.entry_fees
            if used>self.budget+1e-7 or self.protection()['openRisk']>self.loss_limit+min(0.,self.net)+1e-7:
                self._exit('scalp-fill-risk-breach')
        else:
            if delta > self.quantity:
                raise ValueError('Scalp exit exceeds assignment-owned shares')
            retired_fees = self.entry_fees * delta / self.quantity if self.quantity else 0.
            self.net += self.side * (cost - prior_cost - delta * self.weighted_entry) - fee - retired_fees
            self.quantity -= delta
            self.entry_fees -= retired_fees
            self.closing = stage
            self.closed = not self.quantity and not self.pending
        self.executions[order_id] = quantity, cost, cumulative_fee
        self._release(now)
        return self.protection()

    def _release(self, now):
        if self.overlay and self.closed and self.cycle_principal > 0 and now is not None:
            released = self.cycle_principal + self.net - self.cycle_net_start
            if not self.primary_failed and self.reinvestment_allowed:
                self.fill_transfers.update({key:len(self.transfers) for key in self.cycle_orders})
                self.transfers.append(dict(id=f'{self.id}/reverse/{self.entries}', sourceAssignmentId=self.id,
                    side='long', releasedUsd=round(max(0.,released), 8), principalUsd=self.cycle_principal,
                    netUsd=self.net-self.cycle_net_start, confirmedAt=now.isoformat(), status='awaiting-qualified-long'))
            self.released_principal += self.cycle_principal
            self.cycle_orders=[]
            self.cycle_principal, self.cycle_net_start = 0., self.net
            if self.entries < 2 and now < self.cutoff and self.reinvestment_allowed and not self.primary_failed and self.closing not in ('scalp-third-touch','scalp-cutoff'):
                self.closed, self.closing = False, None
                self.stop = self.initial_stop = self.favorable = self.exit_at = None

    def confirm_protection(self, quantity, stop):
        if self.initial_stop is not None and quantity>=self.quantity>0 and self.side*(stop-self.initial_stop)>1e-8:
            self.ratchet_confirmed=True
        self.protected_quantity,self.protected_stop=quantity,stop

    def protection(self):
        return dict(quantity=self.quantity, stop=self.stop if self.quantity else None, weightedEntry=self.weighted_entry,
                    brokerProtectedQuantity=min(self.protected_quantity,self.quantity),workingStop=self.protected_stop if self.quantity and self.protected_quantity else None,
                    openRisk=max(0., self.quantity * (self.side * (self.weighted_entry - (self.stop or 0.))
                                                      + self.cfg.fee_rate * (self.stop or 0.)) + self.entry_fees),
                    realizedNet=self.net, investedDollarDays=self.dollar_days)

    def snapshot(self):
        """JSON-safe episode state for the existing assignment store and broker replay cursor."""
        values = {name: getattr(self, name) for name in ('quantity', 'touches', 'weighted_entry', 'entry_fees', 'net',
                  'dollar_days', 'initial_stop', 'stop', 'extreme', 'adverse_extreme', 'favorable', 'armed', 'closed', 'closing',
                  'primary_side','entries','first_quantity','first_principal','cycle_principal','released_principal','cycle_net_start',
                  'protected_quantity','protected_stop','ratchet_confirmed','primary_failed','reinvestment_allowed')}
        times = {name: getattr(self, name).isoformat() if getattr(self, name) else None
                 for name in ('start', 'cutoff', 'last_at', 'exit_at', 'occupied_at')}
        return dict(values, **times, id=self.id, side=self.side, budget=self.budget, pending=self.pending.copy(),
                    pending_prices=self.pending_prices.copy(), executions=self.executions.copy(),transfers=[dict(t) for t in self.transfers],
                    cycle_orders=self.cycle_orders.copy(),fill_transfers=self.fill_transfers.copy())

    @classmethod
    def restore(cls, settings, saved):
        cutoff = datetime.fromisoformat(saved['cutoff'])
        episode = cls(settings, side=saved['side'], primary_side=saved['primary_side'],session_open=datetime.fromisoformat(saved['start']),
                      session_close=cutoff + timedelta(minutes=30), assignment_id=saved['id'], budget=saved['budget'])
        # The snapshot holds the effective deadline, not the exchange close.
        episode.cutoff = cutoff
        for key in episode.snapshot():
            if key in ('start', 'cutoff', 'id', 'budget', 'side') or key not in saved:
                continue
            value = saved[key]
            if key in ('last_at', 'exit_at', 'occupied_at') and value:
                value = datetime.fromisoformat(value)
            setattr(episode, key, value.copy() if isinstance(value, (dict,list)) else value)
        return episode
