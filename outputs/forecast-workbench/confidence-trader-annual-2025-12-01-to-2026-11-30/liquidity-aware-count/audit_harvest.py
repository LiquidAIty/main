# Entity: Trading
# Relationship: Audits saved Harvest contacts, orders and fills and compares replay loss and capital outcomes.

from collections import Counter
from math import fsum

from current_zone_harvest import CASES, REFERENCE, snapshots
import run
from app.python_models.quant_backtests import _read_report
from app.python_models.quant_study_policy import LIQUIDITY_HARVEST_ARMS, liquidity_pressure
from app.python_models.trade_count import timestamp


ZONE = {'structural-harvest', 'opposing-liquidity-pressure', 'dynamic-opposing-pressure', 'count-pressure-protection'}


def positions(receipt):
    return receipt['positions'] + ([receipt['openPosition']] if receipt.get('openPosition') else [])


def key(trade):
    fill = trade['open']
    return fill['session'], fill['side'], fill['price']


def financial(saved, trades, daily, start):
    calendar = [r for r in saved['equity'] if r['session'] >= start]
    opening = next((r['equity'] for r in reversed(saved['equity']) if r['session'] < start),
                   saved['equity'][0]['equity'])
    peak = opening
    drawdown = 0.
    for row in calendar:
        peak = max(peak, row['equity'])
        drawdown = max(drawdown, peak-row['equity'])
    closed = [t['pnl'] for t in saved['positions'] if t['closes'][-1]['session'] >= start]
    wins, losses = [v for v in closed if v > 0], [v for v in closed if v < 0]
    gross_profit, gross_loss = fsum(wins), -fsum(losses)
    days = [daily.get(row['session'], (0., 0., 0.)) for row in calendar]
    committed_close = fsum(row[0] for row in days)
    active = sum(row[1] > 0 for row in days)
    count_active = sum(row[2] > 0 for row in days)
    marked = calendar[-1]['equity']-opening
    fees = fsum(f['tradeCost'] for trade in trades for f in (trade['open'], *trade['adds'], *trade['closes'])
                if f['session'] >= start)
    return dict(grossProfits=gross_profit,grossLosses=gross_loss,netClosedTradePnl=gross_profit-gross_loss,
                losingTrades=len(losses),averageLoss=gross_loss/len(losses) if losses else None,
                largestLoss=max(map(abs,losses),default=0.),profitFactor=gross_profit/gross_loss if gross_loss else None,
                maxDrawdown=drawdown,markedPnl=marked,maxIndividualCommitment=max(row[1] for row in days),
                peakCountCommitment=max(row[2] for row in days),averageCloseCommitment=committed_close/len(days),
                investedCandles=active,countInvestedCandles=count_active,principalDollarCandles=committed_close,
                markedPnlPer1000DollarCandles=1000*marked/committed_close if committed_close else None,fees=fees)


def capital_timeline(saved, market):
    trades = positions(saved)
    adds = set(saved.get('countAddOrderIds', ()))
    reductions = {r['orderId'] for r in saved.get('reductions', ())}
    closes = {r['session']: r['close'] for r in market}
    fills = {}
    events = {}
    for trade in trades:
        trail = []
        run.count_lots(trade,adds,closes[saved['equity'][-1]['session']],reductions,timeline=trail)
        for event in trail:
            events.setdefault(event['time'], []).append((event, trade))
        for fill in trade['closes']:
            fills.setdefault(fill['orderId'], []).append((fill,trade))
    daily, at_cutoff = {}, {}
    principal = count = 0.
    held_trade = None
    for row in saved['equity']:
        day = row['session']
        at_cutoff[day] = (count, held_trade)
        peak, peak_count = principal, count
        for event,trade in sorted(events.get(day,()),key=lambda item:item[0]['sequence']):
            count = event['count']
            principal = event['native']+count
            held_trade = trade if principal > 0 else None
            peak = max(peak,principal)
            peak_count = max(peak_count,count)
        daily[day] = principal,peak,peak_count
    return trades,daily,at_cutoff,fills


def pressure_state(zone, history, settings, side):
    if zone is None:
        return 'no measured zone'
    raw = liquidity_pressure(zone,side,settings.minimum_visits)
    if raw is None:
        return 'insufficient visits or zero volume'
    if raw <= 0:
        return 'neutral or favorable flow'
    if len(history) < settings.minimum_history:
        return 'opposing flow, insufficient normalization history'
    from statistics import median
    return ('qualified opposing pressure' if raw/median(history)>=settings.pressure_threshold
            else 'opposing flow below threshold')


def audit_contacts(saved, arm, at_cutoff, retained, market):
    settings = LIQUIDITY_HARVEST_ARMS[arm]
    if not settings.location:
        return []
    decisions = {row['session']:row for row in saved['permissionDecisions']}
    prior = {row['session']:market[i-1]['availableAfter'] for i,row in enumerate(market) if i}
    rows = []
    last_touch = {}
    for session,(count,trade) in at_cutoff.items():
        if not count or trade is None or session not in prior:
            continue
        row = decisions.get(session,{})
        cutoff = row.get('cutoff') or prior[session]
        side = 1 if trade['open']['side']=='buy' else -1
        levels,extreme,_ = retained.get(timestamp(cutoff),{}).get(side,({},None,None))
        zone,boundary,history = levels.get(settings.location,(None,None,()))
        fallback = levels.get(settings.fallback,(None,None,()))[1]
        if boundary is None or extreme is None or side*(extreme-boundary)<0:
            last_touch[key(trade)] = False
            continue
        new_contact = not last_touch.get(key(trade),False)
        last_touch[key(trade)] = True
        ev = row.get('liquidityHarvest',{})
        reasons = set(ev.get('reasons',()))
        state = pressure_state(zone,history,settings,side)
        if fallback is not None and side*(extreme-fallback)>=0:
            pressure_outcome = 'structural fallback reached'
        elif not ev:
            pressure_outcome = 'Harvest evaluator not reached'
        elif reasons-ZONE:
            pressure_outcome = 'another OR condition already true'
        elif not ev['profitableAtDecision']:
            pressure_outcome = 'Count sleeve not profitable at decision'
        elif reasons & ZONE:
            pressure_outcome = 'zone condition true'
        else:
            pressure_outcome = state
        rows.append(dict(ticker=saved['ticker'],arm=arm,session=session,cutoff=cutoff,
                         nativeOpen=trade['open']['session'],countPrincipal=count,boundary=boundary,
                         extreme=extreme,newContact=new_contact,intradayEvidence=state,pressureOutcome=pressure_outcome,
                         visits=zone['occupiedIntervals'] if zone else None,intensityHistory=len(history),
                         evaluatorReached=bool(ev),zoneOnly=bool(reasons) and reasons<=ZONE,
                         otherOR=bool(reasons-ZONE),reasons=';'.join(sorted(reasons)),
                         submitted=row.get('orderId') if row.get('action') in ('REDUCE','REDUCE_SHORT') else None))
    return rows


def event_rows(saved, arm, fills, control, market):
    bars = {r['session']:r for r in market}
    indices = {row['session']:i for i,row in enumerate(market)}
    submitted = {r['orderId']:r for r in saved.get('permissionDecisions',())
                 if r.get('orderId') and r['action'] in ('REDUCE','REDUCE_SHORT')}
    control_trades = {key(trade):trade for trade in positions(control)}
    control_reductions = {r['orderId'] for r in control.get('reductions',())}
    rows = []
    for reduction in saved.get('reductions',()):
        order = reduction['orderId']
        ev = reduction.get('liquidityEvidence',{})
        reasons = set(ev.get('reasons',()))
        for fill,trade in fills.get(order,()):
            day = fill['session']
            later = [r for r in trade['closes'] if r['id']>fill['id']]
            matched = control_trades.get(key(trade))
            subsequent = [r for r in matched['closes'] if r['session']>=day] if matched else []
            comparator = subsequent[0] if subsequent else None
            side = 1 if trade['open']['side']=='buy' else -1
            market_close = bars[control['equity'][-1]['session']]['close']
            price = comparator['price'] if comparator else market_close if matched else None
            fee = comparator['tradeCost']/comparator['quantity'] if comparator else 0.
            difference = (side*(price-fill['price'])+fill['tradeCost']/fill['quantity']-fee)*fill['quantity'] if price is not None else None
            matched_count_ids = set(control.get('countAddOrderIds',()))
            control_adds = [(r['session'],r['price'],r['quantity']) for r in matched['adds']
                            if r['orderId'] in matched_count_ids and r['session']<day] if matched else []
            saved_count_ids = set(saved.get('countAddOrderIds',()))
            live_adds = [(r['session'],r['price'],r['quantity']) for r in trade['adds']
                         if r['orderId'] in saved_count_ids and r['session']<day]
            same_state = bool(matched and live_adds==control_adds
                              and not any(r['session']<day for r in trade['closes'])
                              and not any(r['session']<day for r in matched['closes']))
            index = indices[day]
            next_close = [market[index+n]['close'] if index+n<len(market) and
                          market[index+n]['session']<=control['equity'][-1]['session'] else None for n in (1,3,5)]
            rows.append(dict(ticker=saved['ticker'],arm=arm,nativeOpen=trade['open']['session'],
                             order=order,submittedSession=submitted.get(order,{}).get('session'),
                             cutoff=ev.get('cutoff'),fillSession=day,price=fill['price'],quantity=fill['quantity'],
                             boundary=ev.get('boundary'),reasons=';'.join(sorted(reasons)),
                             zoneOnly=bool(reasons) and reasons<=ZONE,overlappingOR=bool(reasons & ZONE and reasons-ZONE),
                             releasedPrincipal=reduction['basis'],harvestNet=reduction['incrementalNet'],
                             protectedNativeQty=reduction['protectedOpening'],remainingQty=reduction['remainingPosition'],
                             nextClose=next_close[0],thirdClose=next_close[1],fifthClose=next_close[2],
                             nextActualCloseSession=later[0]['session'] if later else None,
                             identicalCountFundingBeforeFill=same_state,
                             comparatorSession=comparator['session'] if comparator else None,comparatorPrice=price,
                             comparatorKind=('Count reduction' if comparator['orderId'] in control_reductions else 'native exit')
                             if comparator else 'ending mark' if matched else 'no matched native trade',
                             matchedTradePnl=matched['pnl'] if matched else None,actualTradePnl=trade['pnl'],
                             avoidedLoss=max(0.,-difference) if difference is not None else None,
                             sacrificedUpside=max(0.,difference) if difference is not None else None))
    return rows


def main():
    bundle = run.replay.read(run.INPUTS)
    scope = _read_report(run.ANNUAL,'scope.json')
    summary, contacts, fills, cash = [],[],[],[]
    for ticker,bot in (pair.split('/') for pair in CASES):
        case = next(c for c in bundle['cases'] if (c['ticker'],c['bot'])==(ticker,bot))
        retained, market = snapshots(ticker,scope['feed'],3)
        original = {key:case[key] for key in ('equity','positions','openPosition')}
        control = run.replay.read(run.series(case,'current-zone-harvest-b'))
        receipts = {'Original': original,'A': run.replay.read(run.series(case,REFERENCE)), **{
            arm:run.replay.read(run.series(case,f'current-zone-harvest-{arm.lower()}'))
            for arm in LIQUIDITY_HARVEST_ARMS}}
        baseline = {}
        for arm,saved in receipts.items():
            trades,daily,at_cutoff,close_fills = capital_timeline(saved,market)
            trades_at_zone = audit_contacts(saved,arm,at_cutoff,retained,market) if arm in LIQUIDITY_HARVEST_ARMS else []
            events = event_rows(saved,arm,close_fills,control,market)
            contacts.extend(trades_at_zone)
            fills.extend(events)
            for period,start in (('full',bundle['sessions'][0]),('late','2026-08-01')):
                stat = financial(saved,trades,daily,start)
                stat['netRealizedAccount']=saved.get('realized') if period=='full' else None
                if arm=='A':
                    baseline[period]=stat
                relevant = [row for row in events if row['fillSession']>=start]
                exclusive = [row for row in relevant if row['zoneOnly']]
                activity = [row for row in trades_at_zone if row['session']>=start]
                summary.append(dict(ticker=ticker,arm=arm,period=period,**stat,
                     releasedPrincipal=fsum(row['releasedPrincipal'] for row in relevant),
                     harvestProfit=fsum(row['harvestNet'] for row in relevant if row['harvestNet']>0),
                     zoneOnlyReleased=fsum(row['releasedPrincipal'] for row in exclusive),
                     zoneOnlyNet=fsum(row['harvestNet'] for row in exclusive),zoneOnlyFills=len(exclusive),
                     identicalFundingMatches=sum(row['identicalCountFundingBeforeFill'] for row in exclusive),
                     avoidedLoss=fsum(row['avoidedLoss'] for row in exclusive if row['avoidedLoss'] is not None),
                     sacrificedUpside=fsum(row['sacrificedUpside'] for row in exclusive if row['sacrificedUpside'] is not None),
                     contactCandles=len(activity),newContactRuns=sum(row['newContact'] for row in activity),
                     otherORAtContact=sum(row['otherOR'] for row in activity),
                     evaluatorSkipped=sum(not row['evaluatorReached'] for row in activity),
                     zoneOnlySignalCandles=sum(row['zoneOnly'] for row in activity),
                     zoneOnlySubmitted=sum(bool(row['submitted']) and row['zoneOnly'] for row in activity)))
            reasons = Counter(row['pressureOutcome'] for row in trades_at_zone)
            print(ticker,arm,len(trades_at_zone),reasons,flush=True)
        for row in summary:
            if row['ticker'] != ticker:
                continue
            base = baseline[row['period']]
            row['grossProfitRetainedPct'] = 100*row['grossProfits']/base['grossProfits'] if base['grossProfits'] else None
            row['grossLossEliminatedPct'] = 100*(1-row['grossLosses']/base['grossLosses']) if base['grossLosses'] else None
            row['netClosedProfitRetainedPct'] = 100*row['netClosedTradePnl']/base['netClosedTradePnl'] if base['netClosedTradePnl']>0 else None
    run.write_csv('harvest-capital-audit.csv',summary)
    run.write_csv('harvest-contact-audit.csv',contacts)
    run.write_csv('harvest-fill-audit.csv',fills)


if __name__=='__main__':
    main()
