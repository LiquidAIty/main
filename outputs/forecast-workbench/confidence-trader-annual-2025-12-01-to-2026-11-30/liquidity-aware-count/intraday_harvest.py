# Entity: Trading
# Relationship: Uses completed five-minute SIP bars for causal VWAP and structural measurements, with 30-minute day-trading decisions and regular-close continuation checks.

import argparse
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from math import isfinite, isclose, log, sqrt
from statistics import median

from audit_harvest import capital_timeline, event_rows, financial
from corrected_harvest import fill_signature, market_inputs, verify_permissions
from current_zone_harvest import CASES, REFERENCE, run_variant
from research_strategy import old_lots
import run
from app.python_models.quant_backtests import _read_report
from app.python_models.quant_study_policy import liquidity_pressure
from app.python_models.trading_chart_context import _structural_level, measure_liquidity_intervals, supertrend


ARMS = {'B':(0.,False),'C':(.25,False),'D':(.50,False),
        'E':(0.,True),'F':(.25,True),'G':(.50,True),
        'X125':(.125,False),'X375':(.375,False),'X625':(.625,False)}
DEFAULT_SLIPPAGE_RATE = .0005


def adverse_execution_price(reference_price, order_side, slippage_rate=DEFAULT_SLIPPAGE_RATE):
    if order_side not in (-1,1) or not isfinite(reference_price) or reference_price<=0:
        raise ValueError('A positive reference price and signed order side are required for slippage.')
    return float(reference_price)*(1+order_side*slippage_rate)


def structural_profit_harvest(profitable_after_costs, completed_boundary_contact):
    return bool(profitable_after_costs and completed_boundary_contact)


def pressure_protective_reset(count_protection, count_sleeve_losing_after_costs, normalized_pressure, occupancy):
    return bool(count_protection and count_sleeve_losing_after_costs
                and normalized_pressure is not None and isfinite(normalized_pressure)
                and normalized_pressure>=.10 and occupancy is not None and occupancy>=3)


def bounded_harvest_fraction(pressure):
    return .25 + .25 * min(1.,max(0.,pressure))


def retained_observations(ticker,scope,market,*,include_local_pressure=True):
    archives={}
    for suffix in ('','-holdout','-annual-prefix'):
        name=f'liquidity-aware-count/{ticker}-five-minute-liquidity-observations{suffix}.json'
        data=_read_report(run.ANNUAL,name) or {}
        if tuple(data.get(key) for key in ('symbol','feed','sourceTimeframe','adjustment'))!=(ticker,scope['feed'],'5Min','raw'):
            continue
        for day,rows in data.get('sessions',{}).items():
            archives.setdefault(day,rows)
    retained={}
    history=defaultdict(lambda:deque(maxlen=60))
    for index,row in enumerate(market[30:],start=30):
        day=row['session']
        bars=archives.get(day,[])
        if not bars:
            continue
        parsed=[(bar,datetime.fromisoformat(bar['timestamp']),datetime.fromisoformat(bar['availableAfter']))
                for bar in bars]
        if any(end-start!=timedelta(minutes=5) for _,start,end in parsed) or any(
                left[2]!=right[1] for left,right in zip(parsed,parsed[1:])):
            raise ValueError(f'{ticker} {day}: noncontiguous archived data.')
        if parsed[-1][2]!=datetime.fromisoformat(row['availableAfter']):
            raise ValueError(f'{ticker} {day}: missing completed close.')
        levels,selected=_structural_level(market[index-30:index],'1Day',30)
        volatility=supertrend(market[:index],length=10)
        if levels['status']!='available' or volatility['status']!='available':
            continue
        atr=volatility['points'][-1]['atr']
        if not atr or atr<=0:
            continue
        samples=[]
        for slot,(bar,stamp,end) in enumerate(parsed):
            signed=scale=near=None
            known=0
            if include_local_pressure:
                close=bar['close']
                low,high=close-atr/16,close+atr/16
                measured=measure_liquidity_intervals(bars[max(0,slot-11):slot+1],[
                    dict(id='nearby',side='upper',low=low,high=high),
                ],include_visits=True)['candles']
                near=measured[0] if measured else None
                prior=history[slot]
                scale=median(prior) if len(prior)>=20 else None
                signed=liquidity_pressure(near,1,3)
                known=len(prior)
                if signed is not None:
                    prior.append(near['intensity'])
            samples.append((bar,stamp,end,signed,scale,near,known))
        retained[day]=(levels['high'],levels['low'],atr,samples)
    missing=set(scope['scoredSessions'])-retained.keys()
    if missing:
        raise ValueError(f'{ticker}: missing scored five-minute evidence for {sorted(missing)}.')
    return retained

def monitor(ticker, retained, distance, accelerate, strategy, trace, rate, *, dynamic_pressure=False,
            bounded_pressure=False, count_protection=False, shared_zones=None, zone_selector=None,
            require_shared_zones=False, slippage_events=None, slippage_rate=DEFAULT_SLIPPAGE_RATE,
            momentum_inputs=None,forecast_origins=None,market_rows=None,count_permission=None,
            kronos_sizing=None,predicted_opportunity=None):
    if momentum_inputs is not None:
        if not shared_zones:
            raise ValueError('The momentum Count replay requires shared cutoff-safe Market Memory.')
        if forecast_origins is None or market_rows is None:
            raise ValueError('The momentum Count replay requires saved forecasts and daily market rows.')
        if not all(callable(fn) for fn in (count_permission,kronos_sizing,predicted_opportunity)):
            raise ValueError('The momentum replay requires its saved Count, Kronos and opportunity calculations.')
        _monitor_momentum(ticker,retained,momentum_inputs,forecast_origins,market_rows,
            strategy,trace,rate,shared_zones,count_permission,kronos_sizing,predicted_opportunity)
        return
    if require_shared_zones and (not shared_zones or not callable(zone_selector)):
        raise ValueError('The corrected replay requires shared cutoff-safe zones and a structural selector.')
    broker = strategy.broker
    if not getattr(broker,'_count_research_slippage_wrapped',False):
        execute=broker._execute_filled_order
        def execute_with_adverse_slippage(order,price,filled_quantity,order_strategy):
            raw=float(price)
            value=getattr(order.side,'value',order.side)
            side_text=str(value).lower()
            order_side=1 if side_text.startswith('buy') else -1
            adjusted=adverse_execution_price(raw,order_side,slippage_rate)
            first=len(order.transactions)
            result=execute(order,adjusted,filled_quantity,order_strategy)
            for transaction in order.transactions[first:]:
                quantity=float(transaction.quantity)
                executed=float(transaction.price)
                if slippage_events is not None:
                    slippage_events.append(dict(orderId=str(order.identifier),side=side_text,
                        quantity=quantity,referencePrice=raw,executedPrice=executed,
                        slippagePerShare=abs(executed-raw),slippageCost=abs(executed-raw)*quantity,
                        rate=slippage_rate))
            return result
        broker._execute_filled_order=execute_with_adverse_slippage
        broker._count_research_slippage_wrapped=True
    executor = strategy._executor
    daily_iteration = executor._process_pandas_daily_data
    pending = None

    def reduce_at(row,sample,evidence,side,quantity):
        bar,stamp,*_ = sample
        executor.process_queue(skip_first_iteration_events=False)
        held = strategy.get_position(evidence['ticker'])
        room = strategy.count_reduction_room(held.quantity) if held and held.quantity*side>0 else 0
        if room!=quantity:
            row['intradayHarvest']['preemptedAtOpen'] = True
            return
        source = broker.data_source
        original_time = source.get_datetime()
        action = 'REDUCE' if side>0 else 'REDUCE_SHORT'
        reference_price=float(bar['open'])
        try:
            source._datetime = stamp.astimezone(original_time.tzinfo)
            order = strategy.submit_intent(float(quantity),'sell' if side>0 else 'buy_to_cover',action)
            before=len(order.transactions)
            strategy.reduction_order = order
            if not hasattr(strategy,'liquidity_harvest_orders'):
                strategy.liquidity_harvest_orders = {}
            identity = str(order.identifier)
            strategy.liquidity_harvest_orders[identity] = {**evidence,'targetQuantity':float(quantity)}
            row['intradayOrder'] = dict(session=row['session'],action=action,orderId=identity,cutoff=evidence['cutoff'])
            broker._execute_filled_order(order,reference_price,quantity,strategy)
            strategy._executor.process_queue(skip_first_iteration_events=False)
            if strategy.count_reduction_room(strategy.get_position(evidence['ticker']).quantity):
                raise ValueError('Intraday reduction failed to clear the Count sleeve.')
            fills=order.transactions[before:]
            filled=sum(float(transaction.quantity) for transaction in fills)
            fill_price=(sum(float(transaction.quantity)*float(transaction.price) for transaction in fills)/filled
                        if filled else None)
            row['intradayHarvest']['fill'] = dict(orderId=identity,fillTime=stamp.isoformat(),
                referencePrice=reference_price,fillPrice=fill_price,
                modeledSlippagePerShare=abs(fill_price-reference_price) if fill_price is not None else None)
        finally:
            source._datetime = original_time

    def process():
        nonlocal pending
        daily_iteration()
        day = broker.datetime.date().isoformat()
        if not trace or trace[-1]['session']!=day or day not in retained or 'intradayHarvest' in trace[-1]:
            return
        row = trace[-1]
        if any(o.is_active() and str(o.order_type).lower()!='market' for o in strategy.get_tracked_orders()):
            raise ValueError('Intraday research is scoped to the verified market-order-only cohort.')
        uc,lc,atr,samples = retained[day]
        stats = Counter()
        row['intradayHarvest'] = stats
        if pending:
            evidence,side,quantity = pending
            pending = None
            reduce_at(row,samples[0],evidence,side,quantity)
        shared_zone_set=(shared_zones or {}).get(datetime.fromisoformat(row['cutoff']).isoformat())
        if require_shared_zones and (shared_zone_set is None or shared_zone_set.get('status')!='available'):
            raise ValueError(f"Missing cutoff-safe shared structural zones for {row['cutoff']}.")
        if distance is None and shared_zones is None:
            return
        position = strategy.get_position(ticker)
        held = position.quantity if position else 0
        lots = list(strategy.count_lots)
        # The broker may have priced this morning's add while its strategy callback is queued.
        # Read those executed transactions without draining or otherwise changing the daily clock.
        order_id = row.get('orderId')
        if row.get('addPath')=='count_target' and order_id not in strategy.invested_orders:
            order = broker.get_tracked_order(order_id)
            if order:
                lots.extend((Decimal(str(tx.quantity)),Decimal(str(tx.price))) for tx in order.transactions)
        quantity = max(Decimal(0),min(sum((n for n,_ in lots),Decimal(0)),
                                       abs(Decimal(str(held)))-Decimal(str(strategy.opening_fill))))
        if not quantity:
            return
        side = 1 if held>0 else -1
        shared_zone_set=(shared_zones or {}).get(datetime.fromisoformat(row['cutoff']).isoformat())
        if require_shared_zones and (shared_zone_set is None or shared_zone_set.get('status')!='available'):
            raise ValueError(f"Missing cutoff-safe shared structural zones for {row['cutoff']}.")
        previous_price=(shared_zone_set or {}).get('observedPrice')
        if shared_zone_set is None and distance is not None:
            anchor = uc if side>0 else lc
            boundary = anchor-side*atr*distance
            early = boundary-side*atr*.125
        else:
            anchor=boundary=early=None
        basis = sum(units*price for units,price in old_lots(lots,quantity))
        for i,(bar,_,end,signed,scale,zone,known) in enumerate(samples):
            stats['monitored'] += 1
            normalized = side*signed/scale if signed is not None and scale else None
            stats['pressureMissing' if normalized is None else 'pressurePass' if normalized>=.10 else 'pressureBelow'] += 1
            extreme = bar['high'] if side>0 else bar['low']
            active_zone=None
            if shared_zone_set is not None and zone_selector is not None:
                active_zone=zone_selector(shared_zone_set,side,previous_price if previous_price is not None else bar['open'])
                boundary=active_zone.get('harvestEntryBoundary') if active_zone else None
                normal=(boundary is not None and (bar['high']>=boundary if side>0 else bar['low']<=boundary))
                near=False
                early=None
                anchor=active_zone.get('rawLevel') if active_zone else None
            else:
                normal=boundary is not None and side*(extreme-boundary)>=0
                near=(early is not None and side*(extreme-early)>=0 and side*(bar['close']-early)>=0)
            value = quantity*Decimal(str(bar['close']))
            net_at_mark = side*(value-basis)-rate*(value+basis)
            expected_slippage = quantity*Decimal(str(float(bar['close'])*slippage_rate))
            net_after_costs=net_at_mark-expected_slippage*(1-side*rate)
            profitable=net_after_costs>0
            losing_after_costs=net_after_costs<0
            protective=pressure_protective_reset(count_protection,losing_after_costs,normalized,
                zone.get('occupiedIntervals') if zone is not None else None)
            stats['boundaryContacts'] += int(normal)
            stats['earlyWindows'] += int(near and profitable and not normal)
            moved = (boundary-side*atr*normalized
                     if dynamic_pressure and normalized is not None and normalized>0 else None)
            if bounded_pressure and normalized is not None and isfinite(normalized) and normalized>0:
                moved = anchor-side*atr*bounded_harvest_fraction(normalized)
            dynamic_contact = moved is not None and side*(bar['close']-moved)>=0
            reason = ('structural-harvest' if structural_profit_harvest(profitable,normal) else 'count-pressure-protection' if protective
                      else 'dynamic-opposing-pressure' if dynamic_contact
                      else 'opposing-liquidity-pressure' if profitable and accelerate and near and
                      normalized is not None and normalized>=.10 else None)
            if reason:
                evidence = dict(ticker=ticker,cutoff=end.isoformat(),
                                boundary=moved if reason=='dynamic-opposing-pressure' else boundary,
                                normalBoundary=boundary,earlyBoundary=early,profitableAtDecision=profitable,
                                observedExtreme=extreme,referencePrice=bar['close'],reasons=[reason],
                                normalizedPressure=normalized,priorIntensityCount=known,zone=zone,
                                structuralAsOf=row['cutoff'],phase='five-minute-completed')
                if active_zone is not None:
                    evidence['sharedStructuralZone']=active_zone
                    evidence['gapThroughBoundary']=bool(
                        bar['open']>=boundary if side>0 else bar['open']<=boundary)
                if protective:
                    evidence['estimatedNetAtDecision']=float(net_after_costs)
                elif reason=='structural-harvest':
                    evidence['estimatedNetAtDecision']=float(net_after_costs)
                stats['signals'] += 1
                stats['structuralSignals' if reason=='structural-harvest' else 'pressureSignals'] += 1
                if i+1<len(samples):
                    reduce_at(row,samples[i+1],evidence,side,quantity)
                else:
                    stats['nextSessionPending'] += 1
                    pending = evidence,side,quantity
                break
            if shared_zone_set is not None:
                # Reevaluate the active opposing zone only after this completed bar was checked.
                previous_price=bar['close']

    executor._process_pandas_daily_data = process


def _monitor_momentum(ticker,retained,session_inputs,forecast_origins,market_rows,strategy,trace,rate,
                      shared_zones,count_permission,kronos_sizing,predicted_opportunity):
    """Apply causal 30-minute momentum, Harvest, and overnight rules to Count exposure."""
    from zoneinfo import ZoneInfo
    broker=strategy.broker
    executor=strategy._executor
    daily_iteration=executor._process_pandas_daily_data
    zone=ZoneInfo('America/New_York')
    market_by_session={row['session']:i for i,row in enumerate(market_rows)}
    overnight_pending=[]
    deferred_harvests=[]

    def count_basis(quantity):
        return sum((units*basis for units,basis in old_lots(strategy.count_lots,quantity)),Decimal(0))

    def count_net(side,quantity,price):
        if not quantity:return Decimal(0),Decimal(0),Decimal(0)
        basis=count_basis(quantity); value=Decimal(str(price))*quantity
        gross=side*(value-basis); net=gross-Decimal(str(rate))*(value+basis)
        return basis,gross,net

    def current_region(memory,price,side):
        active=[region for region in memory.get('regions',()) if region['low']<=price<region['high']]
        side_name='upper' if side>0 else 'lower'
        profit=[region for region in active if region.get('side')==side_name
            and region.get('regionType') in ('harvest','liquidity','breakout')]
        rank={'harvest':0,'liquidity':1,'breakout':2}
        if profit:return max(profit,key=lambda item:rank[item['regionType']])
        trade=next((region for region in active if region.get('regionType')=='trade-zone'),None)
        return trade or (active[0] if active else None)

    def count_committed_and_pending(reference_price):
        count_order_ids=getattr(strategy,'count_add_ids',set())
        native=Decimal(0)
        native_pending=Decimal(0)
        opening_actions={'ENTER','SHORT','ADD','ADD_SHORT','COUNT_NATIVE_ADD'}
        for identity,order in strategy.invested_orders.items():
            if identity not in count_order_ids:
                native+=sum((Decimal(str(fill.price))*Decimal(str(fill.quantity))
                             for fill in order.transactions),Decimal(0))
        for order in strategy.get_tracked_orders():
            identity=str(order.identifier)
            if (not order.is_active() or identity in count_order_ids
                    or strategy.intents.get(identity) not in opening_actions):
                continue
            filled=sum((Decimal(str(fill.quantity)) for fill in order.transactions),Decimal(0))
            remaining=max(Decimal(0),Decimal(str(order.quantity))-filled)
            native_pending+=remaining*Decimal(str(order.limit_price or reference_price))*(Decimal(1)+Decimal(str(rate)))
        day_committed=sum((units*basis for units,basis in strategy.count_lots),Decimal(0))
        day_pending=Decimal(0)
        for order in strategy.pending_count_adds:
            if order.is_active():
                executed=sum((Decimal(str(fill.quantity)) for fill in order.transactions),Decimal(0))
                remaining=max(Decimal(0),Decimal(str(order.quantity))-executed)
                day_pending+=remaining*Decimal(str(order.limit_price or reference_price))
        committed=native+day_committed
        pending=native_pending+day_pending
        return committed,pending

    def daily_target_remaining(session,reference_price):
        authorization=getattr(strategy,'daily_count_authorization',{}) or {}
        if authorization.get('session')!=session or not authorization.get('dailyAuthorized'):
            return authorization,0.
        count_order_ids=getattr(strategy,'count_add_ids',set())
        native=sum((Decimal(str(fill.price))*Decimal(str(fill.quantity))
            for identity,order in strategy.invested_orders.items() if identity not in count_order_ids
            for fill in order.transactions),Decimal(0))
        native_pending=Decimal(0)
        native_open_actions={'ENTER','SHORT','ADD','ADD_SHORT','COUNT_NATIVE_ADD'}
        for order in strategy.get_tracked_orders():
            identity=str(order.identifier)
            if (identity in count_order_ids or not order.is_active()
                    or strategy.intents.get(identity) not in native_open_actions):
                continue
            executed=sum((Decimal(str(fill.quantity)) for fill in order.transactions),Decimal(0))
            remaining=max(Decimal(0),Decimal(str(order.quantity))-executed)
            native_pending+=remaining*Decimal(str(order.limit_price or reference_price))*(Decimal(1)+Decimal(str(rate)))
        count=sum((units*basis for units,basis in strategy.count_lots),Decimal(0))
        pending=Decimal(0)
        for order in strategy.pending_count_adds:
            if order.is_active():
                done=sum((Decimal(str(fill.quantity)) for fill in order.transactions),Decimal(0))
                pending+=max(Decimal(0),Decimal(str(order.quantity))-done)*Decimal(str(order.limit_price or reference_price))*(Decimal(1)+Decimal(str(rate)))
        target=authorization.get('dailyTargetPrincipal')
        if type(target) not in (int,float) or not isfinite(target) or target<=0:
            authorization['targetStatus']='unavailable'
            authorization['targetUnavailableReason']='missing-or-invalid-opening-authorized-target'
            return authorization,None
        remaining=max(0.,float(target)-float(native+native_pending+count+pending))
        authorization['nativeCommittedPrincipal']=float(native)
        authorization['nativePendingPrincipal']=float(native_pending)
        authorization['targetStatus']='available'
        return authorization,remaining

    def pending_exit():
        if getattr(strategy,'exit_requested',False) or getattr(strategy,'stop_draining',False):return True
        for order in (getattr(strategy,'close_order',None),getattr(strategy,'reduction_order',None)):
            if order is not None and order.is_active():return True
        for identity,intent in getattr(strategy,'intents',{}).items():
            order=broker.get_tracked_order(identity)
            if order and order.is_active() and intent in ('EXIT','COVER','REDUCE','REDUCE_SHORT'):
                return True
        return False

    def record_order(row,record):
        row.setdefault('intradayOrders',[]).append(record)
        row.setdefault('intradayOrder',record)

    def fill_count_release(row,event,sample,side,quantity,evidence,*,profitable_only=False,region_id=None):
        bar,stamp,_=sample[:3]
        executor.process_queue(skip_first_iteration_events=False)
        position=strategy.get_position(ticker)
        room=strategy.count_reduction_room(position.quantity) if position and position.quantity*side>0 else Decimal(0)
        if room!=quantity:
            event.update(executionStatus='release-preempted',executionReason='count-sleeve-changed-before-fill')
            return False
        price=float(bar['open'])
        basis,gross,net=count_net(side,quantity,price)
        if profitable_only and net<=0:
            event.update(executionStatus='harvest-not-filled',executionReason='not-profitable-after-fees-at-next-open')
            return False
        if profitable_only and region_id:
            memory=shared_zones.get(datetime.fromisoformat(row['cutoff']).isoformat(),{})
            actual=current_region(memory,price,side)
            if not actual or actual.get('id')!=region_id:
                event.update(executionStatus='harvest-not-filled',executionReason='price-left-region-before-next-open')
                return False
        source=broker.data_source; previous=source.get_datetime()
        try:
            source._datetime=stamp.astimezone(previous.tzinfo)
            action='REDUCE' if side>0 else 'REDUCE_SHORT'
            order=strategy.submit_intent(float(quantity),'sell' if side>0 else 'buy_to_cover',action)
            strategy.reduction_order=order
            if not hasattr(strategy,'liquidity_harvest_orders'):strategy.liquidity_harvest_orders={}
            identity=str(order.identifier)
            strategy.liquidity_harvest_orders[identity]={**evidence,'targetQuantity':float(quantity)}
            record=dict(orderId=identity,action=action,fillTime=stamp.isoformat(),cutoff=evidence['cutoff'],
                liquidityEvidence=evidence,executionStatus='submitted')
            record_order(row,record)
            event.update(orderId=identity,orderSubmittedAt=stamp.isoformat(),orderSubmissionSequence=2,
                executionStatus='order-submitted')
            broker._execute_filled_order(order,price,float(quantity),strategy)
            executor.process_queue(skip_first_iteration_events=False)
            filled=sum(float(tx.quantity) for tx in order.transactions)
            if not isclose(filled,float(quantity),rel_tol=0,abs_tol=1e-8):
                raise ValueError('Count release did not fill the complete Count-owned sleeve.')
            fill_price=sum(float(tx.price)*float(tx.quantity) for tx in order.transactions)/filled
            if not isclose(fill_price,price,rel_tol=0,abs_tol=.005):
                raise ValueError('Count release did not fill at the zero-slippage executable open.')
            event.update(executionStatus='count-release-filled',fillTime=stamp.isoformat(),fillSequence=3,
                fillPrice=fill_price,fillQuantity=filled,realizedCountGross=float(gross),realizedCountNet=float(net))
            record.update(executionStatus='count-release-filled',fillPrice=fill_price,fillQuantity=filled)
            if evidence.get('kind') in ('early-profitable-structural-harvest',
                    'end-of-session-profitable-structural-harvest'):
                for deferred in deferred_harvests:
                    if deferred['side']==side and deferred['status']=='deferred':
                        prior=deferred['event']
                        prior['subsequentActualHarvest']=dict(session=row['session'],fillTime=stamp.isoformat(),
                            regionId=evidence.get('regionId'),regionType=evidence.get('regionType'),
                            fillPrice=fill_price,realizedCountNet=float(net),
                            estimatedIncrementalProceeds=(fill_price-float(prior['decisionPrice']))*side*
                                float(prior['countOwnedQuantity']),estimatedOnly=True,counterfactualReplay=False)
                        prior['deferredHarvestStatus']='harvested-later'; deferred['status']='harvested-later'
            return True
        finally:
            source._datetime=previous

    def add_count_target(row,event,sample,side):
        _,stamp,_=sample[:3]; price=float(sample[0]['open'])
        current=strategy.get_position(ticker)
        held=float(current.quantity) if current else 0.
        auth,remaining=daily_target_remaining(row['session'],price)
        if remaining is None or not auth.get('dailyAuthorized'):
            event.update(action='HOLD',reason=auth.get('targetUnavailableReason','no-valid-opening-daily-authorization'))
            return False
        if not remaining:
            event.update(action='HOLD',reason='no-unfilled-authorized-daily-target')
            return False
        decision=dict(session=row['session'],cutoff=row['cutoff'],momentumConfirmed=event.get('momentumConfirmed'),
            countSleeveProfitableAfterCosts=event.get('countSleeveProfitableAfterCosts'),
            dailyAuthorizationValid=bool(auth.get('dailyAuthorized')),unfilledAuthorizedDailyTarget=remaining)
        add_row=dict(session=row['session'],cutoff=row['cutoff'],countIntradayExecution=True,
            momentumDecision=decision,executablePrice=price,dailyAuthorizationValid=True,
            countSleeveProfitableAfterCosts=decision['countSleeveProfitableAfterCosts'],
            unfilledAuthorizedDailyTarget=remaining)
        order=strategy.execute_intraday_count_target(add_row,row['session'],held,price)
        if not order:
            event.update(action='HOLD',reason=add_row.get('orderStatus','momentum-add-not-authorized'))
            return False
        identity=str(order.identifier)
        record={**add_row,'orderId':identity,'action':'ADD' if side>0 else 'ADD_SHORT',
            'addPath':'count_target','fillTime':stamp.isoformat(),
            'zonePermissions':add_row.get('zonePermissions',{}),'executionStatus':'submitted'}
        record_order(row,record)
        source=broker.data_source; previous=source.get_datetime()
        try:
            source._datetime=stamp.astimezone(previous.tzinfo)
            broker._execute_filled_order(order,price,float(order.quantity),strategy)
            executor.process_queue(skip_first_iteration_events=False)
            filled=sum(float(tx.quantity) for tx in order.transactions)
            if not filled:
                strategy.cancel_pending(order); executor.process_queue(skip_first_iteration_events=False)
                event.update(action='MOMENTUM_ADD_NO_FILL',reason=str(order.status),orderId=identity)
                record['executionStatus']='not-filled'
                return False
            fill_price=sum(float(tx.price)*float(tx.quantity) for tx in order.transactions)/filled
            if not isclose(fill_price,price,rel_tol=0,abs_tol=.005):
                raise ValueError('Momentum addition did not fill at its zero-slippage executable open.')
            event.update(action='MOMENTUM_ADD',reason='momentum-confirmed-daily-target-addition',orderId=identity,
                orderSubmittedAt=stamp.isoformat(),orderSubmissionSequence=2,fillTime=stamp.isoformat(),
                fillSequence=3,fillPrice=fill_price,fillQuantity=filled)
            record.update(executionStatus='filled',fillPrice=fill_price,fillQuantity=filled)
            return True
        finally:
            source._datetime=previous

    def process():
        day_before=broker.datetime.date().isoformat()
        before_position=strategy.get_position(ticker)
        before_held=float(before_position.quantity) if before_position else 0.
        before_count=strategy.count_reduction_room(before_held) if before_held else Decimal(0)
        daily_iteration()
        day=broker.datetime.date().isoformat()
        if not trace or trace[-1]['session']!=day or day not in session_inputs:return
        row=trace[-1]
        if row.get('intradayDecisions') is not None:return
        day_data=session_inputs[day]
        if day_data.get('status')!='complete':
            row['intradayDecisions']=[]
            row['sessionMomentumStatus']={'status':'unavailable','reason':day_data.get('status')}
            return
        opening=day_data['openingRange']; actual_open=float(opening['actualOpen'])
        previous_close=float(opening['previousOfficialClose'])
        overnight_side=1 if before_held>=0 else -1
        overnight_gross=(overnight_side*float(before_count)*(actual_open-previous_close) if before_count else 0.)
        row['overnightPerformance']=dict(previousOfficialClose=previous_close,actualOpen=actual_open,
            carriedCountQuantity=float(before_count),overnightCountGrossPnl=overnight_gross,
            overnightGap=day_data.get('overnightGap'),actualOpenToCloseReturn=day_data.get('actualOpenToCloseReturn'))
        for carry in [item for item in overnight_pending if item.get('nextSession')==day and not item.get('overnightRealized')]:
            carry['event']['actualNextSessionOpenPrice']=actual_open
            carry['event']['actualNextSessionOpeningGap']=day_data.get('overnightGap')
            carry['event']['actualOvernightCountPnl']=carry['quantity']*carry['side']*(actual_open-carry['previousClose'])
            carry['event']['actualOvernightMeasuredAt']='next regular-session open'
            carry['overnightRealized']=True
        position=strategy.get_position(ticker)
        held=float(position.quantity) if position else 0.
        side=1 if held>=0 else -1
        current_count=strategy.count_reduction_room(held) if held else Decimal(0)
        last_mark=actual_open
        regular_mark_pnl=0.
        momentum_confirmed={1:False,-1:False}
        momentum_invalidated=False
        released=False
        supplemental=False
        origin=forecast_origins.get(datetime.fromisoformat(row['cutoff']).isoformat(),{})
        memory=shared_zones.get(datetime.fromisoformat(row['cutoff']).isoformat(),{})
        for observation in day_data.get('decisions',()):
            if observation.get('status')!='complete':continue
            decision_close=float(observation['decisionClose'])
            executable=float(observation['executablePrice'])
            stamp=datetime.fromisoformat(observation['executableTime'])
            sample=next((item for item in retained[day][3] if item[1]==stamp),None)
            if sample is None:continue
            vwap=observation.get('sessionVWAP')
            position=strategy.get_position(ticker)
            held=float(position.quantity) if position else 0.
            side=1 if held>=0 else -1
            count_room=strategy.count_reduction_room(held) if held else Decimal(0)
            range_high=float(opening['high']); range_low=float(opening['low'])
            if held>0 and vwap is not None and decision_close>range_high and decision_close>vwap:
                momentum_confirmed[1]=True
            if held<0 and vwap is not None and decision_close<range_low and decision_close<vwap:
                momentum_confirmed[-1]=True
            state=bool(momentum_confirmed.get(side,False))
            basis,gross,net=count_net(side,count_room,decision_close)
            losing=bool(count_room and net<0)
            initial=(held>0 and not state and losing and vwap is not None
                and decision_close<range_low and decision_close<vwap) or (
                held<0 and not state and losing and vwap is not None
                and decision_close>range_high and decision_close>vwap)
            failed=(held>0 and state and vwap is not None and decision_close<range_high and decision_close<vwap) or (
                held<0 and state and vwap is not None and decision_close>range_low and decision_close>vwap)
            region=current_region(memory,decision_close,side) if held else None
            pressure=(observation.get('regionPressure',{}).get(region['id'],{}) if region and
                region.get('regionType') in ('harvest','liquidity','breakout') else {})
            pressure_state=pressure.get('pressureStateLong' if side>0 else 'pressureStateShort','UNQUALIFIED')
            event=dict(status='evaluated',session=day,time=observation['time'],decisionType='30-minute',
                decisionTimestamp=observation['completedThrough'],decisionSequence=1,
                executableTime=stamp.isoformat(),executablePrice=executable,decisionClose=decision_close,
                sessionVWAP=vwap,openingRangeHigh=range_high,openingRangeLow=range_low,
                positionSide='LONG' if held>0 else 'SHORT' if held<0 else None,
                momentumConfirmed=state,momentumConfirmedState=dict(long=momentum_confirmed[1],short=momentum_confirmed[-1]),
                initialMomentumInvalidation=initial,failedMomentumBreakout=failed,
                countOwnedQuantity=float(count_room),countSleeveNetAfterCostsAtDecision=float(net),
                currentRegionId=region.get('id') if region else None,
                currentRegionType=region.get('regionType') if region else 'price-discovery',
                currentRegionSide=region.get('side') if region else None,
                currentRegionPressure=pressure or None,pressureStatus=pressure_state,
                structuralContactEvidence=observation.get('regionContacts',()))
            row.setdefault('intradayDecisions',[]).append(event)
            # Regular-session Count mark-to-market uses the preceding completed mark and actual OHLCV path.
            if last_mark is not None and count_room:
                regular_mark_pnl+=side*float(count_room)*(decision_close-last_mark)
            last_mark=decision_close
            if initial or failed:
                reason='initial-momentum-invalidation' if initial else 'failed-momentum-breakout'
                event.update(action='RELEASE',reason=reason,momentumInvalidated=True)
                released=True;momentum_invalidated=True
                if count_room:
                    evidence=dict(kind=reason,ticker=ticker,cutoff=observation['completedThrough'],
                        referencePrice=executable,reasons=[reason],phase=observation['time'],
                        decisionSequence=1,orderSubmissionSequence=2,regionId=region.get('id') if region else None,
                        completedDecisionClose=decision_close,sessionVWAP=vwap,
                        openingRangeHigh=range_high,openingRangeLow=range_low,countNetAtDecision=float(net),
                        countBasisAtDecision=float(basis),countLotsAtDecision=list(strategy.count_lots))
                    row['intradayHarvest']={'kind':reason,'countQuantity':float(count_room)}
                    if fill_count_release(row,event,sample,side,count_room,evidence):
                        # The close-to-open move before the fill remains regular-session P&L.
                        regular_mark_pnl+=side*float(count_room)*(executable-last_mark)
                        last_mark=executable
                continue
            if released or not count_room:
                event.update(action='HOLD',reason='Count sleeve already released or absent')
                continue
            if region and region.get('side')==('upper' if side>0 else 'lower') and region.get('regionType') in (
                    'harvest','liquidity','breakout') and net>0:
                if pressure_state=='AGREEING':
                    event.update(action='HOLD',reason='qualified-agreeing-regional-pressure',
                        deferredHarvest=True,deferredHarvestStatus='awaiting-next-structural-decision',
                        decisionPrice=decision_close,countOwnedQuantity=float(count_room))
                    deferred_harvests.append(dict(side=side,status='deferred',event=event))
                elif observation['decisionType']=='30-minute' and pressure_state=='OPPOSING':
                    event.update(action='EARLY_HARVEST',reason='qualified-opposing-regional-pressure')
                    evidence=dict(kind='early-profitable-structural-harvest',ticker=ticker,
                        cutoff=observation['completedThrough'],referencePrice=executable,
                        reasons=['early-profitable-structural-harvest'],phase=observation['time'],
                        decisionSequence=1,orderSubmissionSequence=2,regionId=region['id'],
                        regionType=region['regionType'],zoneIdentity=pressure.get('zoneIdentity'),
                        pressureMeasurement=pressure,countNetAtDecision=float(net),countBasisAtDecision=float(basis),
                        countLotsAtDecision=list(strategy.count_lots))
                    if fill_count_release(row,event,sample,side,count_room,evidence,
                            profitable_only=True,region_id=region['id']):
                        released=True
                        regular_mark_pnl+=side*float(count_room)*(executable-last_mark)
                        last_mark=executable
                elif observation['decisionType']=='30-minute':
                    event.update(action='HOLD',reason='early-harvest-requires-qualified-opposing-pressure')
            if released or observation['decisionType']!='30-minute' or supplemental or momentum_invalidated:
                continue
            if not state:
                event.setdefault('action','HOLD')
                event.setdefault('reason','momentum-not-confirmed')
                continue
            origin=forecast_origins.get(datetime.fromisoformat(row['cutoff']).isoformat(),{})
            auth=getattr(strategy,'daily_count_authorization',{}) or {}
            daily_valid=bool(auth.get('session')==day and auth.get('dailyAuthorized'))
            committed,pending=count_committed_and_pending(executable)
            target_value=auth.get('dailyTargetPrincipal')
            target=(float(target_value) if type(target_value) in (int,float) and isfinite(target_value) and target_value>0
                else None)
            unfilled=(max(0.,target-float(committed)-float(pending)) if target is not None else None)
            opportunity=predicted_opportunity(origin,side,executable,float(rate))
            permission=count_permission(origin,side,executable) if origin else {}
            harvest_depth=.25*float((origin.get('structures') or {}).get('atr') or 0.)
            remaining=permission.get('remainingRoomBeforeHarvest')
            enough_room=remaining is not None and remaining>=harvest_depth
            add_gate=dict(dailyAuthorizationValid=daily_valid,dailyTargetPrincipal=target,
                unfilledAuthorizedDailyTarget=unfilled,predictedClose=opportunity.get('predictedClose'),
                predictedNetOpportunityPerShare=opportunity.get('netOpportunityPerShare'),
                remainingRoomBeforeHarvest=remaining,requiredHarvestDepth=harvest_depth)
            event['momentumAdditionGate']=add_gate
            blockers=[]
            if net<=0: blockers.append('Count sleeve is not profitable after costs')
            if not daily_valid: blockers.append('no valid opening daily Count authorization')
            if permission.get('immediateCount') is None or permission.get('immediateCount')<=0:
                blockers.append('ImmediateCount is not positive')
            if not permission.get('inTradeZone') or permission.get('zoneProtectionBlocked'):
                blockers.append('executable price is outside Trade Zone')
            if not opportunity.get('valid') or opportunity.get('netOpportunityPerShare',0)<=0:
                blockers.append('predicted net close opportunity is unavailable or exhausted')
            if not enough_room: blockers.append('remaining room before Harvest is insufficient')
            if unfilled is None: blockers.append('opening daily Count target is unavailable')
            elif unfilled<=0: blockers.append('daily Count target is already fulfilled')
            if pending_exit(): blockers.append('native or mandatory exit is pending')
            if blockers:
                event.setdefault('action','HOLD')
                event['momentumAdditionBlockers']=blockers
                continue
            supplemental=True
            add_row=dict(session=day,cutoff=row['cutoff'],countIntradayExecution=True,
                momentumDecision=dict(momentumConfirmed=True,countSleeveProfitableAfterCosts=True),
                executablePrice=executable,dailyAuthorizationValid=True,
                countSleeveProfitableAfterCosts=True,unfilledAuthorizedDailyTarget=unfilled)
            order=strategy.execute_intraday_count_target(add_row,day,held,executable)
            if order:
                identity=str(order.identifier)
                record=dict(orderId=identity,action='ADD' if side>0 else 'ADD_SHORT',addPath='count_target',
                    fillTime=stamp.isoformat(),momentumDecision=add_gate,executionStatus='submitted')
                record_order(row,record)
                source=broker.data_source;old_datetime=source.get_datetime()
                try:
                    source._datetime=stamp.astimezone(old_datetime.tzinfo)
                    broker._execute_filled_order(order,executable,float(order.quantity),strategy)
                    executor.process_queue(skip_first_iteration_events=False)
                    filled=sum(float(tx.quantity) for tx in order.transactions)
                    if filled>0:
                        fill_price=sum(float(tx.price)*float(tx.quantity) for tx in order.transactions)/filled
                        if not isclose(fill_price,executable,rel_tol=0,abs_tol=.005):
                            raise ValueError('Momentum addition did not fill at the next zero-slippage executable open.')
                        event.update(action='MOMENTUM_ADD',orderId=identity,fillTime=stamp.isoformat(),
                            fillSequence=3,fillPrice=fill_price,fillQuantity=filled)
                        record.update(executionStatus='filled',fillPrice=fill_price,fillQuantity=filled)
                        regular_mark_pnl+=side*float(count_room)*(executable-last_mark)
                        last_mark=executable
                    else:
                        strategy.cancel_pending(order);executor.process_queue(skip_first_iteration_events=False)
                        event.update(action='MOMENTUM_ADD_NO_FILL',orderId=identity,orderStatus=str(order.status))
                        record['executionStatus']='not-filled'
                finally:
                    source._datetime=old_datetime

        eod=next((event for event in row.get('intradayDecisions',()) if event.get('decisionType')=='end-of-session'),None)
        # If no opening Count position existed, the loop still records all measurements and the eod event.
        if eod and eod.get('status')=='evaluated':
            position=strategy.get_position(ticker)
            held=float(position.quantity) if position else 0.
            side=1 if held>=0 else -1
            room=strategy.count_reduction_room(held) if held else Decimal(0)
            memory=shared_zones.get(datetime.fromisoformat(row['cutoff']).isoformat(),{})
            region=current_region(memory,float(eod['decisionClose']),side) if held else None
            pressure=((eod.get('regionPressure') or {}).get(region['id'],{})
                if region and region.get('regionType') in ('harvest','liquidity','breakout') else {})
            pressure_state=pressure.get('pressureStateLong' if side>0 else 'pressureStateShort','UNQUALIFIED')
            basis,gross,net=count_net(side,room,float(eod['executablePrice'])) if room else (Decimal(0),Decimal(0),Decimal(0))
            eod.update(currentRegionId=region.get('id') if region else None,
                currentRegionType=region.get('regionType') if region else 'price-discovery',
                endOfSessionPressureStatus=pressure_state,countOwnedQuantity=float(room),
                countSleeveNetAfterCostsAtExecutable=float(net) if room else 0.)
            applicable_harvest=bool(room and net>0 and region and region.get('side')==('upper' if side>0 else 'lower')
                and region.get('regionType') in ('harvest','liquidity','breakout') and pressure_state!='AGREEING')
            if applicable_harvest:
                eod.update(action='END_OF_SESSION_HARVEST',reason='profitable-eod-structural-harvest')
                evidence=dict(kind='end-of-session-profitable-structural-harvest',ticker=ticker,
                    cutoff=eod['completedThrough'],referencePrice=eod['executablePrice'],
                    reasons=['end-of-session-profitable-structural-harvest'],phase='end-of-session',
                    decisionSequence=1,orderSubmissionSequence=2,regionId=region['id'],
                    regionType=region['regionType'],pressureMeasurement=pressure,
                    countNetAtDecision=float(net),countBasisAtDecision=float(basis),countLotsAtDecision=list(strategy.count_lots))
                fill_count_release(row,eod,next((sample for sample in retained[day][3]
                    if sample[1]==datetime.fromisoformat(eod['executableTime'])),None),side,room,evidence,
                    profitable_only=True,region_id=region['id'])
                released=True

            if not released:
                origin=forecast_origins.get(datetime.fromisoformat(row['cutoff']).isoformat(),{})
                lead1=origin.get('kronosLead1Close')
                lead2=(origin.get('kronosForecastPath') or [None])[0]
                kronos=kronos_sizing({**origin,'mark':float(eod['executablePrice'])},side) if origin else {'agreementGate':False}
                lead2_vote=(origin.get('kronosLaterVotes') or {}).get('2')
                next_direction=(side*(float(lead2)-float(lead1)) if type(lead1) in (int,float)
                    and type(lead2) in (int,float) and isfinite(lead1) and isfinite(lead2) else None)
                remaining_opportunity=(side*(float(lead2)-float(eod['executablePrice']))
                    -float(rate)*(float(lead2)+float(eod['executablePrice']))
                    if type(lead2) in (int,float) and isfinite(lead2) else None)
                next_index=market_by_session.get(day)
                next_session=market_rows[next_index+1]['session'] if next_index is not None and next_index+1<len(market_rows) else None
                overnight_gate=dict(countOwnedExposureExists=bool(room),countSleeveProfitableAfterCosts=net>0,
                    qualifiedKronosContinuation=bool(kronos.get('agreementGate') and lead2_vote==side),
                    kronosLead1Close=lead1,kronosLead2Close=lead2,lead2Vote=lead2_vote,
                    nextDayPredictedDirection=next_direction,remainingNextDayOpportunity=remaining_opportunity,
                    noConfirmedMomentumInvalidation=not momentum_invalidated,
                    noApplicableEndOfSessionHarvest=not applicable_harvest,
                    validMarketMemory=memory.get('status')=='available',
                    existingRiskPermits=not pending_exit(),noPendingNativeOrMandatoryExit=not pending_exit())
                authorized=bool(room and net>0 and overnight_gate['qualifiedKronosContinuation']
                    and next_direction is not None and next_direction>0
                    and remaining_opportunity is not None and remaining_opportunity>0
                    and not momentum_invalidated and not applicable_harvest
                    and overnight_gate['validMarketMemory'] and overnight_gate['existingRiskPermits'])
                eod['overnightContinuation']=dict(authorized=authorized,gate=overnight_gate,
                    countOwnedQuantity=float(room),countSleeveBasis=float(basis),countNetAfterCosts=float(net))
                if authorized:
                    eod.update(action='RETAIN_OVERNIGHT',reason='overnight-AND-conditions-passed')
                    overnight_pending.append(dict(side=side,quantity=float(room),
                        previousClose=float(day_data['openingRange']['previousOfficialClose']),
                        targetSession=next_session,event=eod))
                elif room:
                    eod.update(action='END_OF_SESSION_RELEASE',reason='overnight-continuation-not-authorized')
                    evidence=dict(kind='end-of-session-continuation-expiration',ticker=ticker,
                        cutoff=eod['completedThrough'],referencePrice=eod['executablePrice'],
                        reasons=['end-of-session-continuation-not-authorized'],phase='end-of-session',
                        decisionSequence=1,orderSubmissionSequence=2,overnightContinuation=overnight_gate,
                        countNetAtDecision=float(net),countBasisAtDecision=float(basis),countLotsAtDecision=list(strategy.count_lots))
                    sample=next((sample for sample in retained[day][3]
                        if sample[1]==datetime.fromisoformat(eod['executableTime'])),None)
                    if sample:fill_count_release(row,eod,sample,side,room,evidence)

        # Advance an already authorized overnight position using only the actual next-session open.
        actual_open=float(day_data['openingRange']['actualOpen'])
        for carry in overnight_pending:
            if carry.get('targetSession')==day and not carry.get('overnightRealized'):
                carry['event']['actualNextSessionOpenPrice']=actual_open
                carry['event']['actualNextSessionOpeningGap']=(actual_open-carry['previousClose'])/carry['previousClose']
                carry['event']['actualOvernightCountPnl']=carry['side']*carry['quantity']*(actual_open-carry['previousClose'])
                carry['event']['actualOvernightMeasuredAt']='next regular-session open'
                carry['overnightRealized']=True
        row['intradaySessionPerformance']=dict(overnightCountGrossPnl=overnight_gross,
            regularSessionCountMarkToMarket=regular_mark_pnl,
            regularSessionRealizedVolatility=day_data.get('regularSessionRealizedVolatility'),
            regularSessionProfitabilityMethod='count-owned mark-to-market by completed intervals; transaction fees reported separately')

    executor._process_pandas_daily_data=process


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('case',choices=CASES)
    parser.add_argument('--pilot',action='store_true')
    pressure_modes = parser.add_mutually_exclusive_group()
    pressure_modes.add_argument('--dynamic-pressure',action='store_true')
    pressure_modes.add_argument('--bounded-pressure',action='store_true')
    pressure_modes.add_argument('--count-protection',action='store_true')
    args = parser.parse_args()
    ticker,bot = args.case.split('/')
    run.configure()
    bundle = run.replay.WORKER_INPUTS
    index,case = next((i,c) for i,c in enumerate(bundle['cases']) if (c['ticker'],c['bot'])==(ticker,bot))
    reference = run.replay.read(run.series(case,REFERENCE))
    inputs = market_inputs(ticker,bundle['profiles'][ticker]['count'][run.BASE])
    print(ticker,'verified prior decision inputs',verify_permissions(reference,inputs),flush=True)
    scope = _read_report(run.ANNUAL,'scope.json')
    market = _read_report(run.ANNUAL,f'market/{ticker}-daily.json')['rows']
    # Reuse the already exact, no-new-condition recomputation as arm A.
    control = run.replay.read(run.series(case,'harvest-sensitivity-existing-or-control'))
    if fill_signature(control)!=fill_signature(reference) or control['equity']!=reference['equity']:
        raise ValueError('Existing Count control did not reproduce the saved account.')
    if args.count_protection and (case['pnl']<=0 or control['metrics']['pnl']<=case['pnl']):
        raise ValueError(f'{ticker}/{bot} failed marked Count profitability versus the original bot.')
    rows,events = [],[]
    original = {k:case[k] for k in ('positions','openPosition','equity')}
    choices = [('Original',original),('A',control)]
    evidence = retained_observations(ticker,scope,market)
    if not (args.bounded_pressure or args.count_protection):
        monitored_control = run_variant(index,'intraday-clock-control',None,{},reference,market_inputs=inputs,
                                        intraday_monitor=partial(monitor,ticker,evidence,None,False))
        if fill_signature(monitored_control)!=fill_signature(control) or monitored_control['equity']!=control['equity']:
            raise ValueError('Installing the five-minute clock changed the existing Count control.')
        print(ticker,'five-minute clock control matches all prior fills and equity',flush=True)
    mode = ('Count Protection' if args.count_protection else 'Bounded' if args.bounded_pressure
            else 'Dynamic' if args.dynamic_pressure else None)
    arms = {mode:(.25,False)} if mode else ARMS
    for label,(distance,accelerate) in arms.items():
        if args.pilot and label!='B':
            continue
        arm = f"intraday-harvest-causal-{label.lower().replace(' ', '-')}"
        path = run.series(case,arm)
        if path.exists():
            saved = run.replay.read(path)
        else:
            callback = partial(monitor,ticker,evidence,distance,accelerate,dynamic_pressure=args.dynamic_pressure,
                               bounded_pressure=args.bounded_pressure,count_protection=args.count_protection)
            saved = run_variant(index,arm,None,{},reference,market_inputs=inputs,intraday_monitor=callback)
            if any('missing-decision-evidence' in r['zonePermissions'].get('warningReasons',())
                   for r in saved['permissionDecisions']):
                raise ValueError('Missing retained daily Count evidence.')
            saved.update(liveEnabled=False,archive='completed-5Min-sip',feeBps=scope['feeBps'],
                         modeledSlippageRate=DEFAULT_SLIPPAGE_RATE,distance=distance,accelerate=accelerate,
                         dynamicPressure=args.dynamic_pressure,baselineReceipt=control['id'])
            if args.bounded_pressure:
                saved['boundedPressure'] = True
            if args.count_protection:
                saved['countProtection'] = True
            run.replay.write(path,saved)
        choices.append((label,saved))
        print(ticker,label,saved['metrics']['pnl'],sum(
            (r.get('liquidityEvidence') or {}).get('phase')=='five-minute-completed' for r in saved['reductions']),flush=True)
    for label,saved in choices:
        trades,daily,_,fills = capital_timeline(saved,market)
        all_events = event_rows(saved,label,fills,control,market)
        events.extend(all_events)
        for period,start in (('full',bundle['sessions'][0]),('previously-reviewed-late','2026-08-01')):
            stat = financial(saved,trades,daily,start)
            selected = [event for event in all_events if event['zoneOnly'] and event['fillSession']>=start]
            counters = {k: sum(day.get(k,0) for session,day in saved.get('intradayHarvest',{}).items() if session>=start)
                        for k in ('monitored','pressureMissing','pressurePass','pressureBelow','earlyWindows',
                                  'boundaryContacts','signals','structuralSignals','pressureSignals','nextSessionPending')}
            rows.append(dict(ticker=ticker,arm=label,period=period,**stat,**counters,
                             realizedAccount=saved.get('realized',stat['netClosedTradePnl']) if period=='full' else None,
                             intradayFills=len(selected),released=sum(r['releasedPrincipal'] for r in selected),
                             harvestNet=sum(r['harvestNet'] for r in selected),
                             avoidedLoss=sum(r['avoidedLoss'] or 0. for r in selected),
                             upsideSacrificed=sum(r['sacrificedUpside'] or 0. for r in selected)))
    if mode:
        prefix = 'count-protection' if args.count_protection else f'{mode.lower()}-pressure'
        run.write_csv(f'{prefix}-{ticker}-capital.csv',rows)
        run.write_csv(f'{prefix}-{ticker}-fills.csv',events)
        return
    run.write_csv(f'intraday-harvest-{ticker}-capital.csv',rows)
    run.write_csv(f'intraday-harvest-{ticker}-fills.csv',events)
    daily = run.replay.read(run.series(case,'harvest-sensitivity-000-unconditional'))
    _,_,_,daily_fills = capital_timeline(daily,market)
    matched = {(r['nativeOpen'],r['cutoff'][:10]):r for r in events if r['arm']=='B' and r['zoneOnly']}
    comparison = []
    for row in event_rows(daily,'Daily',daily_fills,control,market):
        if not row['zoneOnly']:
            continue
        day = row['cutoff'][:10]
        candidate = matched.get((row['nativeOpen'],day))
        samples = evidence[day][3]
        side = 1 if next(t for f,t in daily_fills[row['order']])['open']['side']=='buy' else -1
        contact = next((i for i,sample in enumerate(samples)
                        if side*(sample[0]['high' if side>0 else 'low']-row['boundary'])>=0),None)
        theoretical = (adverse_execution_price(samples[contact+1][0]['open'],-side,DEFAULT_SLIPPAGE_RATE)
                       if contact is not None and contact+1<len(samples) else None)
        comparison.append(dict(ticker=ticker,nativeOpen=row['nativeOpen'],dailyFillSession=row['fillSession'],
                               dailyFillPrice=row['price'],fiveMinuteContact=samples[contact][2].isoformat()
                               if contact is not None else None,firstContactNextOpenLessSlippage=theoretical,
                               actualIntradayFill=candidate['fillSession'] if candidate else None,
                               actualIntradayPrice=candidate['price'] if candidate else None,
                               dailyQty=row['quantity'],intradayQty=candidate['quantity'] if candidate else None))
    run.write_csv(f'intraday-harvest-{ticker}-prior-event-timing.csv',comparison)


if __name__=='__main__':
    main()
