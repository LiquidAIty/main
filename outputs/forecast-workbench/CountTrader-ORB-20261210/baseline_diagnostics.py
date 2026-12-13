"""Analyze the immutable September 9–November 30 baseline receipts. No simulation or inference."""
import csv
import gzip
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean

ROOT=Path(__file__).resolve().parent
TAG='baseline-20260909-20261130'
OUT=ROOT/'baseline-review-20260909-20261130'
OUT.mkdir(exist_ok=True)
FEE=.0005
ORDER=['positiveOpening','relativeVolume','countPositive','positiveReward','tradeZone','aboveVWAP','validStop']
sessions=[];candidates=[];executions=[];summaries={}; allocations=[]
def read(p):
    with gzip.open(p,'rt') as f:return json.load(f)
def csvout(name,rows):
    with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def dt(s): return datetime.fromisoformat(s)
for symbol in ['SPY','GLD','USO']:
    receipt=read(ROOT/f'{symbol}-{TAG}.json.gz')
    archive=read(ROOT/f'{symbol}-evidence.json.gz')['days']
    s=receipt['summary']; cumulative_days=0.
    for day in receipt['sessions']:
        day_info=receipt['days'][day]; session=archive[day]
        bars={dt(b['timestamp']):b for b in session['bars']}
        expiry=sorted(bars)[-1]; expire_price=bars[expiry]['open']
        assert day in receipt['flatAtCutoff']
        rows=[r for r in receipt['decisions'] if r['session']==day and r['stage']=='originating']
        long=[r for r in rows if r['breakout']]
        session_trades=[t for t in receipt['trades'] if t['session']==day]
        counts=Counter();primary=Counter()
        for r in long:
            g=r['gates']; sizing=r['sizing'];price=sizing['price'];stop=sizing['stop'];pred=r['median']
            bad=[k for k in ORDER if not g[k]]
            if not bad and not r['accepted']:bad=['capital-or-whole-share-sizing']
            reason=bad[0] if bad else 'accepted'
            primary[reason]+=1;counts.update(bad)
            net=(expire_price-price)-FEE*(price+expire_price)
            candidates.append(dict(symbol=symbol,session=day,executionTime=r['time'],firstHour=dt(r['time']).hour<10 or
                (dt(r['time']).hour==10 and dt(r['time']).minute<30),accepted=r['accepted'],
                firstFailedForReporting=reason,allFailed='|'.join(bad),failureCount=len(bad),
                openingUp=g['positiveOpening'],openingHigh=r['openingHigh'],openingLow=r['openingLow'],
                relativeVolume=r['rvol'],count=r['count'],medianForecast=pred,executablePrice=price,
                forecastNetPerShare=sizing['netReward'],initialStop=stop,stopDistance=price-stop,
                riskPerShare=sizing['riskPerShare'],predictedNetR=sizing['rewardRisk'],vwap=r['vwap'],
                tradeZoneLow=(day_info.get('tradeZone') or {}).get('low'),tradeZoneHigh=(day_info.get('tradeZone') or {}).get('high'),
                garch=json.dumps(r['vol']['garch.variance']),gjr=json.dumps(r['vol']['gjr.variance']),
                cash=sizing['availableCash'],riskRemaining=sizing['remainingRisk'],authorizedShares=sizing['authorizedQuantity'],
                submittedShares=r['quantity'],expiryPrice=expire_price,hypotheticalNetPerShare=net,
                hypotheticalNetReturn=net/price,favorableAtExpiry=int(net>0)))
        sessions.append(dict(symbol=symbol,session=day,actualOpen=day_info['open'],openingHigh=day_info['high'],
            openingLow=day_info['low'],openingDirection=day_info['openingDirection'],openingRelativeVolume=day_info['relativeVolume'],
            count=day_info['count'],median=day_info['median'],netForecastAtOpen=day_info['predictedNetAtOpen'],
            tradeZone=json.dumps(day_info['tradeZone']),volatility=json.dumps(day_info['volatility']),
            evaluatedUpperBreakouts=len(long),evaluatedLowerCrossings=sum(x['opposite'] for x in rows),
            firstUpperExecutionOpportunity=long[0]['time'] if long else '',filled=len(session_trades),
            sessionOutcome=('traded' if session_trades else 'no evaluated upper breakout' if not long else 'upper breakout rejected'),
            overlappingReasonCounts=json.dumps(counts),firstFailureCounts=json.dumps(primary),cutoffFlat=True))
        for t in session_trades:
            entry=t['buys'][0];exit=t['exit'];t0=dt(entry['time']);te=dt(exit['time']);p=entry['price']
            entry_dec=next(x for x in long if x['accepted'])
            path=[v for when,v in bars.items() if t0<=when<te]
            best=max([p,exit['price'],*[v['high'] for v in path]])-p
            worst=min([p,exit['price'],*[v['low'] for v in path]])-p
            delta=(expire_price-exit['price'])*(1-FEE)*exit['quantity']
            for b in t['buys']:
                cd=b['price']*b['quantity']*(te-dt(b['time'])).total_seconds()/86400
                cumulative_days+=cd
                allocations.append(dict(symbol=symbol,session=day,stage=b['stage'],time=b['time'],
                    fillPrice=b['price'],shares=b['quantity'],principal=b['price']*b['quantity'],fee=b['fee'],
                    capitalDollarDays=cd,netPnl=t['stageNet'][b['stage']]))
            executions.append(dict(symbol=symbol,session=day,entryTime=entry['time'],entryPrice=p,
                predictedClose=entry_dec['median'],openingVolumeRatio=entry_dec['rvol'],count=entry_dec['count'],
                adjustedVolFactors=json.dumps(entry_dec['vol']),originatingQuantity=entry_dec['sizing']['originatingQuantity'],
                authorizedQuantity=entry_dec['sizing']['authorizedQuantity'],enteredQuantity=entry['quantity'],
                originatingDollars=entry['quantity']*p,totalInvested=sum(b['price']*b['quantity'] for b in t['buys']),
                initialStop=entry['stop'],initialRisk=entry['quantity']*entry_dec['sizing']['riskPerShare'],
                totalPlannedRisk=t['plannedRisk'],budget=t['dailyRiskBudget'],MFEperOriginalShare=best,MAEperOriginalShare=worst,
                exitTime=exit['time'],exitPrice=exit['price'],exitReason=exit['stage'],exitShares=exit['quantity'],
                fees=t['fees'],gross=t['gross'],net=t['net'],realizedR=t['realizedR'],expiryTime=expiry.isoformat(),
                hypotheticalExpiryExit=expire_price,hypotheticalHoldGainVsActual=delta,
                hypotheticalNetAtExpiry=t['net']+delta))
    summaries[symbol]={k:v for k,v in s.items() if k!='conditionalSignalOutcomes'}
    summaries[symbol].update(capitalDollarDays=cumulative_days,
        profitPerCapitalDollarDay=s['netProfit']/cumulative_days if cumulative_days else None)
def stats(rows):
    return dict(n=len(rows),favorable=sum(x['favorableAtExpiry'] for x in rows),
        meanNetReturnToExpiry=mean(x['hypotheticalNetReturn'] for x in rows) if rows else None)
groups={}
for group in ['ALL','SPY','GLD','USO','firstHour']:
    rs=[x for x in candidates if group=='ALL' or group==x['symbol'] or (group=='firstHour' and x['firstHour'])]
    groups[group]={k:dict(any=stats([r for r in rs if k in r['allFailed'].split('|')]),
        only=stats([r for r in rs if r['allFailed']==k]),
        primary=stats([r for r in rs if r['firstFailedForReporting']==k])) for k in ORDER}
    groups[group]['total']=stats(rs)
csvout('sessions.csv',sessions);csvout('evaluated-long-breakouts.csv',candidates);csvout('executed-trades.csv',executions)
csvout('investment-stages.csv',allocations)
payload=dict(settings=receipt['settings'],period=receipt['period'],metrics=summaries,rejections=groups,
    sessionOutcomes={k:dict(Counter(x['sessionOutcome'] for x in sessions if x['symbol']==k)) for k in summaries},
    firstFailureDisplayOrder=ORDER,excursions='From first entry through complete bars before exit and actual fill. Excludes unknown ordering within stop-fill bar.',
    counterfactual='Same shares or one hypothetical share held to the scheduled expiry open, after fees. No stop, pyramiding or subsequent signal simulated. Multiple crossings may occur per day.',
    capitalDays='Executed principal times elapsed seconds to liquidation / 86400; uninvested time contributes zero.')
(OUT/'baseline-summary.json').write_text(json.dumps(payload,indent=2,allow_nan=False))
print(json.dumps(dict(rejections=groups['ALL'],firstHour=groups['firstHour'],sessions=payload['sessionOutcomes'],
    tradeExitDifferences=[(x['symbol'],x['session'],x['exitPrice'],x['hypotheticalExpiryExit'],x['hypotheticalHoldGainVsActual'],x['MFEperOriginalShare'],x['MAEperOriginalShare']) for x in executions],
    capitalDays={k:v['capitalDollarDays'] for k,v in summaries.items()})))

