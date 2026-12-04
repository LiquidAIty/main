# Entity: Trading
# Relationship: Reconciles saved volatility study fills and prepares auditable position and model comparisons.

from collections import Counter, defaultdict
from functools import lru_cache
from math import fsum, isclose
from statistics import mean, median

from model_audit import COMPONENTS, KRONOS, SCOPE, at, load as source, ratio
from replay_study import CALIBRATION, FIRST, LAST, OUTPUT, load, matched_reference, settings_arm, write


def notional(fill):
    return fill['price']*fill['quantity']


def lots(entry, adds, closes):
    purchased = [[f['quantity'],f['price'],f['tradeCost']/f['quantity'],i!=0]
                 for i,f in enumerate([entry,*adds])]
    index = 0
    gains = []
    for fill in closes:
        remaining = fill['quantity']
        while remaining>1e-8:
            quantity,buy,fee,is_add = purchased[index]
            taken = min(remaining,quantity)
            if is_add:
                gains.append(taken*(fill['price']-buy-fee-fill['tradeCost']/fill['quantity']))
            remaining -= taken
            purchased[index][0] -= taken
            if purchased[index][0]<=1e-8:
                index += 1
    return fsum(gains)


def position(row, ticker, bot):
    entry,adds,closes = row['open'],row['adds'],row['closes']
    if not entry or not closes:
        raise ValueError('The position export expects a fully closed long position.')
    outlay = fsum(notional(f) for f in [entry,*adds])
    fees = fsum(f['tradeCost'] for f in [entry,*adds,*closes])
    realized = fsum(notional(f) for f in closes)-outlay-fees
    if not isclose(realized,row['pnl'],abs_tol=.005):
        raise ValueError(f'Position fill P&L mismatch: {ticker} {bot} {entry["orderId"]}')
    added = fsum(notional(f) for f in adds)
    last = closes[-1]
    return dict(ticker=ticker,bot=bot,entry=entry['session'],exit=last['session'],id=entry['orderId'],
                openingFill=entry['id'],closingFill=last['id'],entryPrice=entry['price'],exitPrice=last['price'],
                entryShares=entry['quantity'],entryUsd=notional(entry),addedUsd=added,adds=len(adds),principal=outlay,
                fees=fees,pnl=row['pnl'],returnOnPrincipal=ratio(row['pnl'],outlay),pyramidPnl=lots(entry,adds,closes),
                exitType=last['orderType'],exitPriceDetail=' / '.join(f'{f["quantity"]:g} @ {f["price"]:.2f}' for f in closes),
                addDetail=' / '.join(f'{f["session"]} {f["quantity"]:g} @ {f["price"]:.2f}' for f in adds),
                holdingSessions=sum(entry['session']<=day<=last['session'] for day in SCOPE['scoredSessions']))


def archived_positions():
    rows = []
    for ticker in SCOPE['symbols']:
        for bot,variants in source(f'{ticker}-baseline.json')['bots'].items():
            bot = bot.removesuffix('/long')
            rows.extend(position(row,ticker,bot) for row in variants['base']['completedTrades'])
    if len(rows)!=624:
        raise ValueError('The original diagnostic universe changed.')
    groups = defaultdict(list)
    for r in rows:
        groups[r['ticker'],r['bot']].append(r)
    loss_groups = []
    for (ticker,bot), group in groups.items():
        losses = [r for r in group if r['pnl']<0]
        if not losses:
            continue
        loss_groups.append(dict(ticker=ticker,bot=bot,total=len(group),losses=len(losses),
            lossRate=len(losses)/len(group),netLoss=fsum(r['pnl'] for r in losses),
            medianLoss=median(r['pnl'] for r in losses),worstLoss=min(r['pnl'] for r in losses),
            medianHolding=median(r['holdingSessions'] for r in losses),
            stopLosses=sum(r['exitType']=='stop' for r in losses),marketLosses=sum(r['exitType']=='market' for r in losses)))
    loss_groups.sort(key=lambda r:(-r['losses'],r['netLoss'],r['ticker'],r['bot']))
    return sorted(rows,key=lambda r:r['pnl'],reverse=True),loss_groups


def label(job,row,sets):
    p = row['settings']
    setting = settings_arm(row)
    omitted = tuple(sorted(p.get('omit',[])))
    if row.get('method'):
        return row['label']
    if omitted:
        return sets[omitted]
    pyramid = p.get('authorization')=='raw'
    if setting['exit']=='original' and not setting['opening']:
        return 'Raw Count, original exits' if pyramid else 'Original bot'
    if job['tag']=='matched raw roster tests' and pyramid:
        return 'Complete roster'
    if setting['exit']=='original':
        return 'Volatility entry only'
    stop=f'{setting["exit"].capitalize()} {setting["weight"]:g} · {setting["source"]}'
    return stop+(' + raw adds' if pyramid else '')+(' + volatility entry' if setting['opening'] else '')


@lru_cache(maxsize=10)
def count_size(ticker, omitted):
    groups=count_archive(ticker)['counts']
    immediate,full=[],[]
    for group in groups.values():
        parts=[x['contribution'] for x in group['votes'] if x['component'] not in omitted]
        future=[x['contribution'] for x in group['kronosFutureVotes']] if KRONOS not in omitted else []
        if parts:
            immediate.append(fsum(parts))
        if parts or future:
            full.append(fsum(parts+future))
    return dict(meanAbsoluteFullCount=mean(abs(x) for x in full),positiveImmediateOrigins=sum(x>0 for x in immediate))


@lru_cache(maxsize=1)
def count_archive(ticker):
    return source(f'{ticker}-251-session-results.json')


def count_extremes():
    values=[]
    for ticker in SCOPE['symbols']:
        report=count_archive(ticker)
        for bot,arms in report['bots'].items():
            if 'raw_adds' in arms:
                values.extend(position(p,ticker,bot.removesuffix('/long')) for p in arms['raw_adds']['completedTrades'])
    selected=[]
    for direction,label_ in ((1,'Archived raw winner'),(-1,'Archived raw loss')):
        dates=set()
        for row in sorted(values,key=lambda r:-direction*r['pnl']):
            key=row['ticker'],row['entry']
            if key in dates or direction*row['pnl']<=0:
                continue
            dates.add(key)
            selected.append(row|{'case':label_+' '+str(len(dates))})
            if len(dates)==3:
                break
    return selected


def contribution_cases(ticker, cases):
    bars=source(f'market/{ticker}-daily.json')['rows']
    target={at(prev['availableAfter']):actual['session'] for prev,actual in zip(bars,bars[1:])}
    groups=count_archive(ticker)['counts']
    rows=[]
    for case in cases:
        contributions=defaultdict(list)
        held=0
        for origin,group in groups.items():
            if not case['entry']<target[at(origin)]<=case['exit']:
                continue
            held+=1
            for vote in group['votes']:
                contributions[vote['component'],1].append(vote['contribution'])
            for vote in group['kronosFutureVotes']:
                contributions[KRONOS,vote['lead']].append(vote['contribution'])
        for model in SCOPE['models']:
            leads=range(1,8) if model==KRONOS else (1,)
            for lead in leads:
                values=contributions[model,lead]
                rows.append(dict(case=case['case'],ticker=ticker,bot=case['bot'],entry=case['entry'],exit=case['exit'],
                    model=model,group=COMPONENTS[model].task,lead=lead,heldOrigins=held,evidence=len(values),
                    nonzero=sum(v!=0 for v in values),positive=sum(v>0 for v in values),negative=sum(v<0 for v in values),
                    signedSum=fsum(values),absoluteSum=fsum(abs(v) for v in values),meanAbsoluteAcrossPosition=ratio(fsum(abs(v) for v in values),held)))
    return rows


def flatten(job,row,name,matched,checks):
    ticker,bot = job['ticker'],job['bot']
    metrics = row['metrics'] or {}
    position_rows = [position(r,ticker,bot) for r in row.get('positions') or []]
    cash, least_cash = 100000., 100000.
    for fill in row.get('fills') or []:
        cash += (-notional(fill) if fill['side']=='buy' else notional(fill))-fill['tradeCost']
        least_cash = min(least_cash,cash)
    exits = row.get('exits') or row.get('decisions') or []
    volatility_fills = sum(sum(f['reason'].startswith('volatility_') for f in d.get('protectiveFills', []))
                           for d in exits)
    volatility_fills += sum(d.get('exitReason','').startswith('volatility_') and d.get('orderId') is not None
                            and any(f['orderId']==d['orderId'] for f in row.get('fills') or []) for d in exits)
    sizing = row.get('opening') or []
    if row['status']=='completed':
        checks['equity']+=1
        if not isclose(row['equity'][-1]['equity']-100000,metrics['pnl'],abs_tol=.005):
            raise ValueError('Account equity and net P&L disagree.')
        if least_cash < -.005 or not isclose(fsum(f['tradeCost'] for f in row['fills']),metrics['fees'],abs_tol=.005):
            raise ValueError('The saved cash ledger or trade fees failed reconciliation.')
        if any(row['training'].values()) or metrics.get('count_exits',0):
            raise ValueError('The bounded comparison must use the original or volatility-price exit, and no economic threshold training.')
        for d in sizing:
            checks['opening_factors']+=1
            if (not .5<=d['requestedMultiplier']<=2 or
                    not isclose(2**d['input'],d['requestedMultiplier'],abs_tol=1e-12) or
                    not isclose(d['originalInvestment']*d['requestedMultiplier'],d['requestedInvestment'],abs_tol=.005) or
                    d['effectiveInvestment']>d['requestedInvestment']+.005):
                raise ValueError('An opening sizing receipt failed reconciliation.')
        for d in exits:
            stop = d.get('volatilityExit')
            if not stop:
                continue
            checks['volatility_distances']+=1
            if not isclose(stop['baseDistance']*2**(stop['weight']*stop['input']),stop['distance'],abs_tol=1e-10):
                raise ValueError('A stop distance differs from its research policy.')
    base=matched and matched.get('metrics') or {}
    pnl,peak = metrics.get('pnl'),metrics.get('peak_commitment')
    count = row.get('countImpact') or {}
    if not count and row['status']=='completed' and row['settings'].get('authorization')=='raw':
        count = count_size(ticker,tuple(row['settings'].get('omit',[])))
    return dict(id=row['id'],studyId=job.get('id'),stage=job['tag'],ticker=ticker,bot=bot,name=name,status=row['status'],
                reused=bool(row.get('reused')),raw=row['settings'].get('authorization')=='raw',
                originalPnl=base.get('pnl'),delta=pnl-base['pnl'] if pnl is not None and base else None,
                reason=row.get('reason'),gate=(row.get('eligibility') or {}).get('status'),
                fitNet=row.get('fitNet'),laterNet=row.get('laterNet'),pnl=pnl,netPerPeak=ratio(pnl,peak) if pnl is not None else None,
                peak=peak,avg=metrics.get('avg_commitment'),peakFunding=metrics.get('peak_funding'),drawdown=metrics.get('drawdown'),
                tradeCount=metrics.get('trades'),fills=len(row.get('fills') or []),
                openings=len(position_rows)+bool(row.get('openPosition')),
                adds=metrics.get('pyramid_fills'),pyramidProfit=row.get('pyramidProfit'),fees=metrics.get('fees'),
                turnover=row.get('turnoverUsd'),exitFills=sum(len(t['closes']) for t in row.get('positions') or []),
                riskCloses=volatility_fills,seconds=metrics.get('compute_seconds'),leastCash=least_cash if metrics else None,
                requestedUpsizes=sum(d['requestedMultiplier']>1 for d in sizing),
                effectiveUpsizes=sum(d['effectiveInvestment']>d['originalInvestment']+.005 for d in sizing),
                effectiveDownsizes=sum(d['effectiveInvestment']<d['originalInvestment']-.005 for d in sizing),
                **count)


def inspect_trade(row, reference, ticker, bot, stage, name):
    opening = reference['entry']
    trade = next((r for r in row.get('positions') or [] if r['open']['session']==opening),None)
    modified = position(trade,ticker,bot) if trade else None
    sizing = next((r for r in row.get('opening') or [] if r['row']==opening),{})
    close = modified and modified['exit']
    last_order = trade and trade['closes'][-1]['orderId']
    stop = None
    reason = None
    for r in row.get('exits') or row.get('decisions') or []:
        if close is None or not opening<=r['session']<=close:
            continue
        if r.get('volatilityExit'):
            stop=r['volatilityExit'] | {'cutoff':r['cutoff']}
        if r.get('orderId')==last_order:
            reason=r.get('exitReason')
        for f in r.get('protectiveFills', []):
            if f['orderId']==last_order:
                reason=f['reason']
    first_add = next((r for r in row.get('addDecisions') or [] if trade and
                      r.get('orderId') in {f['orderId'] for f in trade['adds']}), None)
    if first_add is None and row.get('decisions') and trade and trade['adds']:
        first_add = next((r for r in row['decisions'] if r.get('orderId')==trade['adds'][0]['orderId']),None)
    return dict(ticker=ticker,bot=bot,stage=stage,policy=name,case=reference['case'],entry=opening,
        baselineExit=reference['exit'],baselinePnl=reference['pnl'],baselinePrincipal=reference['principal'],
        baselineOpening=reference['entryUsd'],baselineExitPrice=reference['exitPrice'],
        openingUsd=modified and modified['entryUsd'],openingPrice=modified and modified['entryPrice'],
        exit=close,exitPrice=modified and modified['exitPrice'],pnl=modified and modified['pnl'],
        delta=modified['pnl']-reference['pnl'] if modified else None,
        adds=modified and modified['adds'],pyramidPnl=modified and modified['pyramidPnl'],
        addedUsd=modified and modified['addedUsd'],principal=modified and modified['principal'],
        pattern=('Matched opening' if modified else 'No closed position on this opening date'),
        riskAtOpen=sizing.get('input'),entryFactor=sizing.get('requestedMultiplier'),
        requestedOpening=sizing.get('requestedInvestment'),effectiveOpening=sizing.get('effectiveInvestment'),
        exitReason=reason or (modified and modified['exitType']),stop=stop and stop['stop'],
        stopInput=stop and stop['input'],stopCutoff=stop and stop['cutoff'],
        addedFills=modified and modified['addDetail'],
        countAtFirstAdd=(first_add or {}).get('countSizing',{}).get('investmentCount'))


def main():
    manifest, saved, gates = load('manifest.json'),load('results.json'),load('accuracy-replays.json')
    top=load('top-roster-replay.json') if (OUTPUT/'top-roster-replay.json').exists() else {'rows':[]}
    original, losses = archived_positions()
    existing = {(r['ticker'],r['bot'],r['entry'],r['id']):r for r in original}
    cases = []
    for i,case in enumerate(manifest['selectedPositions']):
        key=case['symbol'],case['bot'],case['entry'],case['positionId']
        cases.append(existing[key] | {'case':('Winner ' if case['net']>0 else 'Loss ')+str(i%3+1)})
    ticker,bot,_,reference,study=matched_reference(saved)
    sets={tuple(sorted(r['models'])):r['label'] for r in load('removal-sets.json')}
    controls={r['id']:r for j in saved.values() for r in j['rows']}
    checks=Counter()
    results, inspections = [],[]
    checks['baseline_reconciled']=0
    extra=[dict(tag='accuracy filters',ticker=ticker,bot=bot,rows=gates['rows']),
           dict(tag='strongest directional roster',ticker=ticker,bot=bot,rows=top['rows'])]
    for job in [*saved.values(),*extra]:
        original_row=next((r for r in job['rows'] if not r['settings'].get('volatility_opening')
            and r['settings'].get('volatility_exit_mode','original')=='original'
            and r['settings'].get('authorization')=='original'),None)
        for row in job['rows']:
            if row['status']=='completed' and job['tag']=='historical screen' and row is original_row:
                archived=next(r for r in manifest['selectedPositions'] if r['symbol']==job['ticker'] and r['bot']==job['bot'])
                if not isclose(archived['accountNet'],row['metrics']['pnl'],abs_tol=.005):
                    raise ValueError('The original replay changed.')
                checks['baseline_reconciled']+=1
            base=controls.get((row.get('eligibility') or {}).get('baselineId'))
            if job['tag']=='historical screen':
                base=original_row
            name=label(job,row,sets)
            results.append(flatten(job,row,name,base,checks))
            for case in cases:
                if (case['ticker'],case['bot'])==(job['ticker'],job['bot']) and row['status']=='completed':
                    inspections.append(inspect_trade(row,case,job['ticker'],job['bot'],job['tag'],name))
    roster_reference=next(r for r in results if r['stage']=='matched raw roster tests' and r['name']=='Complete roster')
    winner=max(reference['positions'],key=lambda r:r['pnl'])
    loser=min(reference['positions'],key=lambda r:r['pnl'])
    roster_cases=[position(winner,ticker,bot)|{'case':'Largest full-roster winner'}]
    if loser['pnl']<0:
        roster_cases.append(position(loser,ticker,bot)|{'case':'Largest full-roster loss'})
    edited=[]
    for job in [*saved.values(),*extra]:
        if job['tag'] not in ('matched raw roster tests','accuracy filters','original exits comparison','strongest directional roster'):
            continue
        for row in job['rows']:
            if row['status']=='completed':
                for case in roster_cases:
                    edited.append(inspect_trade(row,case,ticker,bot,job['tag'],label(job,row,sets)))
    status=Counter(r['status'] for r in results)
    replays=sum(job['new'] for job in saved.values())+len(gates['rows'])+len(top['rows'])
    assert replays<=manifest['budget'] and sum(r['reused'] for r in results)==sum(j['reused'] for j in saved.values())
    missing_vol={}
    for symbol in SCOPE['symbols']:
        ledger=source(f'{symbol}-volatility-count-active-ledger.json')['rows']
        missing_vol[symbol]=[at(c) for c,r in ledger.items() if r['volatilityCount'] is None]
    report=dict(period=[FIRST,LAST],calibrationThrough=CALIBRATION,sessionCount=len(SCOPE['scoredSessions']),
                originalPositions=original,lossGroups=losses,selectedCases=cases,caseComparisons=inspections,
                winnerComparisons=edited,replays=results,budget=manifest['budget'],new=replays,
                archivedCountExtremes=count_extremes(),caseContributions=contribution_cases(ticker,roster_cases),
                cached=sum(r['reused'] for r in results),status=dict(status),integrity=dict(checks),
                rawReference=roster_reference['id'],missingVolatilityReadings=missing_vol,
                timing=[dict(ticker=j['ticker'],bot=j['bot'],stage=j['tag'],study=j['id'],clock=j['timing']) for j in saved.values()])
    write('analysis.json',report)
    print('Replays',status,'new',replays,'matched cases',len(inspections),'verification',dict(checks),flush=True)
    for r in results:
        if r['stage']!='historical screen':
            print(r['bot'],r['name'],r['pnl'],r['delta'],r['peak'],r['adds'],r.get('meanAbsoluteFullCount'),flush=True)


if __name__=='__main__':
    main()
