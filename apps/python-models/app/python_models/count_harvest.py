# Entity: Confidence Count
# Relationship: Evaluates the profit-side Harvest OR and replays only the Count-owned reduction through LumiBot fill callbacks.
# Entity: Trading
# Relationship: Recomputes the shared volume peak and its inward Harvest edge at each paper or historical decision.

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.python_models.quant_study_policy import LIQUIDITY_HARVEST_ARMS, liquidity_harvest_decision
from app.python_models.trading_chart_context import market_memory
from app.python_models.trading_forecast import _valid_bar


# The saved intraday-harvest-causal-c fills use one cent per share, not the later percentage study.
SLIPPAGE = Decimal('0.01')


def structural_harvest(memory, side, extreme, profitable):
    """An independent contact test, using the same inward edge projected by the chart."""
    name = 'upper-harvest' if side>0 else 'lower-harvest'
    region = next((r for r in memory.get('regions',[]) if r['id']==name), None)
    if not region or side not in (-1,1) or memory.get('status')!='available':
        return dict(triggered=False, reasons=[], status='unavailable')
    boundary = region['harvestEntryBoundary']
    decision = liquidity_harvest_decision(LIQUIDITY_HARVEST_ARMS['E'],
        {'harvest':(region,boundary,())}, side, extreme, profitable)
    zone=memory.get('zones',{}).get(region.get('side'),{})
    outer=zone.get('breakoutBeyond')
    historical=zone.get('historicalExtreme')
    return dict(decision,observedExtreme=extreme,referencePrice=memory.get('referencePrice'),
                structuralAsOf=memory['cutoff'],zones=memory.get('zones',{}),atr=memory.get('atr'),
                liquidity=next((r for r in memory['regions'] if r['id']==name.replace('harvest','liquidity')),None),
                beyondBreakout=outer is not None and side*(extreme-outer)>0,
                beyondHistoricalExtreme=historical is not None and side*(extreme-historical)>0)


def harvest_decision(memory, side, extreme, mark, quantity, basis, rate):
    value = quantity*Decimal(str(mark))
    net = side*(value-basis)-rate*(value+basis)
    return dict(structural_harvest(memory,side,extreme,quantity>0 and net>0),
                referencePrice=float(mark),estimatedNetAtDecision=float(net))


def completed_session(day, samples, close):
    if not samples:
        return False
    ny = ZoneInfo('America/New_York')
    expected = datetime.fromisoformat(day).replace(hour=9, minute=30, tzinfo=ny)
    for bar in samples:
        if not _valid_bar(bar) or datetime.fromisoformat(bar['timestamp']) != expected:
            return False
        expected += timedelta(minutes=5)
        if datetime.fromisoformat(bar['availableAfter']) != expected:
            return False
    return expected == datetime.fromisoformat(close)


def first_contact(prior, weeks, hours, samples, side, quantity, basis, rate, history=()):
    touches = 0
    memory = None
    for index, bar in enumerate(samples):
        memory = market_memory(prior, weeks, hours, [*history,*samples[:index]], bar['timestamp'])
        extreme = bar['high' if side>0 else 'low']
        decision = harvest_decision(memory,side,extreme,bar['close'],quantity,basis,rate)
        boundary = decision.get('boundary')
        if boundary is not None and side*(extreme-boundary)>=0:
            touches += 1
        if decision['triggered']:
            return touches, index, dict(decision,cutoff=bar['availableAfter']), memory
    return touches, None, None, memory


def attach_harvest(strategy, symbol, daily, sessions, trace, fee_bps):
    """The archived five-minute clock runs after daily orders, only on the historical Pandas broker."""
    from lumibot.backtesting import BacktestingBroker
    broker = strategy.broker
    if not isinstance(broker, BacktestingBroker) or not broker.IS_BACKTESTING_BROKER:
        raise ValueError('The historical Harvest fill clock requires the simulation broker.')
    executor = strategy._executor
    daily_iteration = executor._process_pandas_daily_data
    indices = {row['session']:i for i,row in enumerate(daily)}
    rate = Decimal(str(fee_bps))/10000
    pending = None

    def process():
        nonlocal pending
        daily_iteration()
        day = broker.datetime.date().isoformat()
        if not trace or trace[-1]['session'] != day or 'intradayHarvest' in trace[-1]:
            return
        row = trace[-1]
        audit = row['intradayHarvest'] = dict(boundaryContacts=0, signals=0)
        queued, pending = pending, None
        i = indices.get(day)
        samples = sessions['bars'].get(day)
        if not i or not completed_session(day, samples, daily[i]['availableAfter']):
            audit['status'] = 'missing-complete-session'
            return
        executor.process_queue(skip_first_iteration_events=False)
        position = strategy.get_position(symbol)
        held = position.quantity if position else 0
        quantity = strategy.count_reduction_room(held)
        if not quantity or strategy.exit_requested:
            audit['status'] = 'no-eligible-count-position'
            return
        if any(order.is_active() for order in strategy.get_tracked_orders()):
            audit['status'] = 'existing-order-priority'
            return
        side = 1 if held>0 else -1
        basis = sum(n*cost for n,cost in strategy.count_lots)
        if sum(n for n,_ in strategy.count_lots) != quantity:
            audit['status'] = 'unreconciled-count-position'
            return
        if queued and queued[:4] == (i,side,quantity,basis):
            evidence, next_open = queued[4], samples[0]
        else:
            cutoff = datetime.fromisoformat(samples[0]['timestamp'])
            # Slice by date only for efficiency. Each observation still applies its own availableAfter check.
            hours = [r for r in sessions['hours'] if datetime.fromisoformat(r['timestamp']) < cutoff+timedelta(days=1)][-48:]
            tape=[bar for prior in daily[max(0,i-60):i] for bar in sessions['history'].get(prior['session'],())]
            touches,slot,evidence,memory = first_contact(daily[:i],sessions['weeks'],hours,samples,side,quantity,basis,rate,tape)
            audit.update(status=memory['status'],boundaryContacts=touches,marketMemory=memory)
            row.setdefault('indicators',{})['Market Memory']=memory
            if slot is None:
                return
            audit['signals'] = 1
            if slot+1 == len(samples):
                pending = (i+1,side,quantity,basis,evidence)
                audit.update(status='next-session-pending', decision=evidence)
                return
            next_open = samples[slot+1]
        source = broker.data_source
        original = source.get_datetime()
        try:
            source._datetime = datetime.fromisoformat(next_open['timestamp']).astimezone(original.tzinfo)
            action = 'REDUCE' if side>0 else 'REDUCE_SHORT'
            order = strategy.submit_intent(float(quantity),'sell' if side>0 else 'buy_to_cover',action)
            strategy.reduction_order = order
            audit.update(status='submitted', decision=evidence, orderId=str(order.identifier),
                         action=action, requestedQuantity=float(quantity))
            execution = Decimal(str(next_open['open']))-side*SLIPPAGE
            broker._execute_filled_order(order,float(execution),quantity,strategy)
            executor.process_queue(skip_first_iteration_events=False)
            filled = sum(Decimal(str(tx.quantity)) for tx in order.transactions)
            if filled:
                remaining = sum(n*cost for n,cost in strategy.count_lots)
                principal = basis-remaining
                proceeds = sum(Decimal(str(tx.price))*Decimal(str(tx.quantity)) for tx in order.transactions)
                audit.update(status='filled' if filled==quantity else 'partial', fillTime=next_open['timestamp'],
                             filledQuantity=float(filled), releasedPrincipal=float(principal),
                             incrementalNet=float(side*(proceeds-principal)-rate*(proceeds+principal)),
                             remainingPosition=float(strategy.get_position(symbol).quantity))
        finally:
            source._datetime = original

    executor._process_pandas_daily_data = process
