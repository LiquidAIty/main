# Entity: Trading
# Relationship: Replays and measures reductions of Count-added exposure against the frozen annual Profit 16 reference.

import argparse
import json
from collections import Counter, deque
from dataclasses import asdict, replace
from math import exp, fsum, log
from pathlib import Path
from statistics import median, stdev

from app.python_models.quant_optimization import frontier
from app.python_models.quant_study_policy import compare_profit
from app.python_models.workbench_bots import true_range_average
from count_exit_entry_study import control
from final_count_study import OUTPUT as FINAL_STUDY
from policy_experiments import Policy, REVERSE_PYRAMID_MODES, annual, iso
from pyramid_roster_study import OUTPUT as ROSTERS, STUDY, digest, load, run, save_receipt, stable_id


PRIOR=FINAL_STUDY/'27f1becd5432dc82429729ca'
OUTPUT=FINAL_STUDY.parent/'reverse-pyramid-study'


def prepare():
    reference=load(PRIOR/'frozen-policy.json')
    previous=load(PRIOR/'manifest.json')
    prior=previous['contract']
    assert reference['reference']=='E0' and reference['sourceManifest']==previous['id']==stable_id(prior)
    assert abs(reference['referencePnl']-293517.7003274999)<.005
    common=reference['common']
    original=Policy(**common['policy'])
    assert original.exit==original.entry=='original' and original.target=='agreement_double'
    assert original.opening_basis=='executed-opening.v1' and original.kronos=='K3'
    arms={'E0':common}|{label:dict(common,policy=asdict(replace(original,exit=mode)))
                       for label,mode in zip(('A','B'),REVERSE_PYRAMID_MODES,strict=True)}
    ids=[control(case)['id'] for case in prior['cases']]
    assert set(ids)==set(reference['controlIds']) and len(ids)==5
    repo=STUDY.parents[2]
    allowed={'workbench_bots.py','trading_backtest.py','quant_study_policy.py','quant_study_runner.py',
             'replay.py','policy_experiments.py'}
    evidence={name:digest(repo/name) for name in prior['evidenceHashes']}
    changes=[name for name,digest_value in evidence.items() if digest_value!=prior['evidenceHashes'][name]]
    assert all(Path(path).name in allowed for path in changes)
    contract=dict(prior,arms=arms,evidenceHashes=evidence,compatibleChangedSources=changes,
        reversePyramid=dict(A='Immediate position-relative Count is strictly negative on two consecutive completed decision bars.',
                            B='Immediate and later-lead Kronos Counts are both strictly adverse at the same cutoff.',
                            target='Original executed opening quantity plus any original-strategy additions.',
                            inventory='FIFO within still-held Count-added lots. Opening principal stays fixed.',
                            reentry='One working reduction. Release the opening-only target on later positive immediate Count after settlement.'),
        sourceStudy=previous['id'])
    jobs=[dict(arm=label,ticker=c['ticker'],bot=c['bot'],file=f"{c['ticker']}-{c['bot']}-{label}.json.gz")
          for c in contract['cases'] for label in ('A','B')]
    out=OUTPUT/stable_id(contract)
    save_receipt(out/'manifest.json',dict(id=out.name,contract=contract,jobs=jobs,maxAttempts=10,maxBatchSize=2,
        reusableIds=ids,newEvaluations=10,newForecastJobs=0,
        estimate=dict(replaySeconds=[35,65],setupSeconds=[25,50],
                      evidence='Prior annual comparison median was under five seconds per scored replay.')))
    print(out/'manifest.json',flush=True)


def reductions(event,mode):
    decisions={r['orderId']:r for r in event['decisions'] if r.get('orderId')}
    held=opening=added=0.
    reduced=False
    fills=[]
    readds=[]
    for fill in event['fills']:
        step=decisions.get(fill['orderId'],{})
        quantity=fill['quantity']
        if fill['side']=='buy':
            held+=quantity
            if step.get('action')=='ENTER':
                opening+=quantity
            if step.get('addPath')=='count_target':
                added+=quantity
                if reduced:
                    readds.append(fill)
        elif fill['side']=='sell':
            held-=quantity
            if step.get('action')=='REDUCE':
                signal=step['reversePyramid']
                assert signal['immediate']<0 and signal['confirmed']
                assert signal['negativeBars']>=2 if mode=='A' else signal['later']<0
                assert quantity<=added+1e-8 and held>=opening-1e-8
                added-=quantity
                reduced=True
                fills.append(dict(fill,openingUnits=opening,remainingPosition=held,
                                  signalAt=step['cutoff'],signals=signal))
            if abs(held)<1e-8:
                held=opening=added=0.
                reduced=False
    return fills,readds


def trade_effects(event,baseline,reduction_fills,readd_fills):
    original={p['open']['session']:p for p in baseline['positions']}
    reduced={row['id'] for row in reduction_fills}
    readded={row['id'] for row in readd_fills}
    closed={p['open']['session']:p for p in event['positions']}
    contrasts=[]
    reacquisitions=[]
    unmatched=[]
    for day,position in closed.items():
        old=original.get(day)
        inventory=deque()
        steps=sorted((*position['closes'],*position['adds']),key=lambda fill:fill['id'])
        for fill in steps:
            quantity=fill['quantity']
            if fill['id'] in reduced:
                inventory.append([quantity,fill])
            elif fill['id'] in readded:
                while quantity>1e-8 and inventory:
                    units,sold=inventory[0]
                    paired=min(units,quantity)
                    sell_net=sold['price']-sold['tradeCost']/sold['quantity']
                    buy_cost=fill['price']+fill['tradeCost']/fill['quantity']
                    reacquisitions.append(dict(opened=day,sale=sold,readd=fill,quantity=paired,
                                               cashAdvantage=paired*(sell_net-buy_cost)))
                    quantity-=paired
                    inventory[0][0]-=paired
                    if inventory[0][0]<=1e-8:
                        inventory.popleft()
        for quantity,close in inventory:
            if not old or close['session']>=old['closes'][-1]['session']:
                unmatched.append(dict(opened=day,reduction=close,quantity=quantity))
                continue
            proceeds=fsum(f['price']*f['quantity']-f['tradeCost'] for f in old['closes'])
            reference_price=proceeds/fsum(f['quantity'] for f in old['closes'])
            difference=quantity*(close['price']-close['tradeCost']/close['quantity']-reference_price)
            contrasts.append(dict(opened=day,originalClose=old['closes'][-1]['session'],originalPnl=old['pnl'],
                                  reduction=close,quantity=quantity,matchedProceedsDelta=difference))
    winners=[dict(opened=old['open']['session'],originalPnl=old['pnl'],originalClose=old['closes'][-1]['session'],
                  newPnl=candidate['pnl'] if candidate else None,
                  newClose=candidate['closes'][-1]['session'] if candidate else None)
             for old in sorted((p for p in baseline['positions'] if p['pnl']>0),key=lambda p:-p['pnl'])[:3]
             for candidate in (closed.get(old['open']['session']),)]
    return dict(majorWinners=winners,matchedReductions=contrasts,unmatched=unmatched,reacquisitions=reacquisitions,
        roundTripCashAdvantage=fsum(r['cashAdvantage'] for r in reacquisitions),
        lostWinningProceeds=-fsum(min(0.,r['matchedProceedsDelta']) for r in contrasts if r['originalPnl']>0),
        avoidedLosingProceeds=fsum(max(0.,r['matchedProceedsDelta']) for r in contrasts if r['originalPnl']<0))


def outcome(event,capital):
    return dict(event['metrics'],id=event['id'],
                twoWayTurnover=fsum(f['price']*f['quantity'] for f in event['fills'])/capital)


def first_hit(bars,lower,upper,horizon):
    for bar in bars:
        if bar['open']<=lower:
            return 'adverse',bar['availableAfter']
        if bar['open']>=upper:
            return 'favorable',bar['availableAfter']
        down,up=bar['low']<=lower,bar['high']>=upper
        if down and up:
            return 'ambiguous',bar['availableAfter']
        if down or up:
            return ('adverse' if down else 'favorable'),bar['availableAfter']
    return ('neither',bars[-1]['availableAfter']) if len(bars)==horizon else ('unresolved',None)


def audit_exit_model(cases,controls):
    held={ticker:set() for ticker in annual.replay.data}
    for case in cases:
        ticker=case['ticker']
        for row in controls[f"{ticker}-{case['bot']}"]['decisions']:
            if row.get('positionDirection')=='long' and row.get('action') not in ('EXIT','COVER','STOP_WORKING'):
                held[ticker].add(iso(row['cutoff']))
    horizon=3
    dates=(('train','2025-12-01','2026-07-31'),('calibrate','2026-08-01','2026-08-31'),
           ('validate','2026-09-01','2026-11-30'))
    labels=[]
    for ticker,cutoffs in held.items():
        bars=annual.replay.data[ticker]['rows']
        for i,bar in enumerate(bars):
            cutoff=iso(bar['availableAfter'])
            if cutoff not in cutoffs:
                continue
            history=bars[:i+1]
            atr=true_range_average(history,20)
            returns=[log(b['close']/a['close']) for a,b in zip(history[-65:-1],history[-64:])]
            band=max(.004,stdev(returns)*horizon**.5)
            mark=bar['close']
            next_bars=bars[i+1:i+1+horizon]
            native=first_hit(next_bars,mark*exp(-band),mark*exp(band),horizon)
            tailored=first_hit(next_bars,mark-2*atr,mark+2*atr,horizon)
            labels.append(dict(ticker=ticker,date=bar['session'],cutoff=cutoff,
                nativeLabel=native[0],nativeResolution=native[1],positionLabel=tailored[0],positionResolution=tailored[1]))
    windows={}
    for name,first,last in dates:
        rows=[row for row in labels if first<=row['date']<=last]
        partition=Counter()
        for row in rows:
            resolved=row['positionResolution']
            category=row['positionLabel']
            partition['purgedAcrossBoundary' if resolved and resolved[:10]>last else category]+=1
        windows[name]=dict(first=first,last=last,counts=dict(partition))
    archived=STUDY.parent/'one-candle-mvp'/'lightgbm.barrier.jsonl'
    scores=[]
    with archived.open(encoding='utf-8') as source:
        for row in map(json.loads,source):
            if row['status']!='complete' or not row['actual']:
                continue
            history=row['history'][-65:]
            returns=[log(b['close']/a['close']) for a,b in zip(history,history[1:])]
            band=max(.004,stdev(returns))
            mark=history[-1]['close']
            observed,_=first_hit(row['actual'],mark*exp(-band),mark*exp(band),1)
            scores.append(dict(symbol=row['symbol'],issued=row['issuedAt'],observed=observed,
                               forecast=row['native']['value'],runtime=row.get('seconds')))
    resolved=[r for r in scores if r['observed'] in ('adverse','favorable','neither')]
    classes=('adverse','favorable','neither')
    return dict(selected='lightgbm.barrier',benchmark='Multinomial logistic regression on the same causal features and labels.',
        proposedTarget='Over next three tradable sessions, first touch of mark minus 2 ATR(20), mark plus 2 ATR(20), or neither. Mirror by position side.',
        historicalDates=len(labels),labels=labels,windows=windows,
        nativeCounts=dict(Counter(row['nativeLabel'] for row in labels)),
        positionCounts=dict(Counter(row['positionLabel'] for row in labels)),
        olderOneDay=dict(evidence=archived.relative_to(STUDY.parents[2]).as_posix(),rows=scores,scored=len(resolved),
            observed=dict(Counter(r['observed'] for r in scores)),
            meanProbability=[fsum(r['forecast'][i] for r in resolved)/len(resolved) for i in range(3)],
            brier=fsum(fsum((v-float(c==r['observed']))**2 for c,v in zip(classes,r['forecast'],strict=True))
                       for r in resolved)/len(resolved),
            medianSeconds=median(r['runtime'] for r in scores if r['runtime'] is not None)),
        proposedCompute='One CPU worker. One 64-round, seven-leaf LightGBM fit and one logistic fit. No foundation inference.',
        newTraining=0,newForecasts=0)


def report(path,retention=.95):
    if not 0<retention<=1:
        raise ValueError('Profit retention must be greater than zero and at most one.')
    manifest=load(path)
    contract=manifest['contract']
    root=path.parent
    attempted=load(root/'progress.json')
    assert len(attempted['attempts'])==10 and all(row['status']=='completed' for row in attempted['attempts'])
    raw_root=ROSTERS/'d28672c097de5b9449bc2621'
    raw_plan=load(raw_root/'manifest.json')
    last_plan=load(PRIOR/'manifest.json')
    assert raw_plan['contract']['sessions']==last_plan['contract']['sessions']==contract['sessions']
    assert raw_plan['contract']['arms']['B']['roster']==contract['arms']['E0']['roster']
    cases=[]
    demo=[]
    objectives=dict(pnl='max',drawdown='min')
    three=objectives|dict(peak_commitment='min')
    optional=dict(profitCapital=dict(pnl='max',peak_commitment='min'),
                  efficiencyDrawdown=dict(peak_efficiency='max',drawdown='min'),allThree=three)
    capital=contract['capital']
    controls={}
    for case in contract['cases']:
        ticker,bot=case['ticker'],case['bot']
        key=f'{ticker}-{bot}'
        base=control(case)
        controls[key]=base
        summary={}
        rows=[]
        raw=load(raw_root/f'{key}-B.json.gz')
        immediate=load(PRIOR/f'{key}-I0.json.gz')
        assert raw['manifest']==raw_plan['id'] and immediate['manifest']==last_plan['id']
        comparison={'Reference':(base,contract['arms']['E0']['policy']),
                    'Raw target':(raw['receipt'],raw_plan['contract']['arms']['B']['policy']),
                    'Immediate sizing only':(immediate['receipt'],last_plan['contract']['arms']['I0']['policy'])}
        for label in ('A','B'):
            saved=load(root/f'{key}-{label}.json.gz')
            assert saved['manifest']==manifest['id']
            event=saved['receipt']
            fills,adds=reductions(event,label)
            info=outcome(event,capital)
            summary[label]=dict(metrics=info,delta=info['pnl']-base['metrics']['pnl'],
                reductionFills=fills,readdFills=adds,economics=trade_effects(event,base,fills,adds),
                gate=compare_profit(base,event,capital=capital,limits=case['limits']))
            comparison['Reverse A' if label=='A' else 'Reverse B']=(event,contract['arms'][label]['policy'])
        for label,(event,policy) in comparison.items():
            stats=outcome(event,capital)
            if stats['minimum_cash']>=0 and case['originalPnl']>0 and stats['pnl']>case['originalPnl']:
                fill_identity=[(f['session'],f['side'],f['quantity'],f['price'],f['tradeCost']) for f in event['fills']]
                rows.append(dict(stats,bot=bot,mode=label,policy=policy,executionFingerprint=stable_id(fill_identity)))
        ref=base['metrics']
        retained=[row for row in rows if row['pnl']>=retention*ref['pnl']]
        risk=[row for row in rows if row['drawdown']<=ref['drawdown']]
        full=[row for row in rows if row['pnl']>=ref['pnl']]
        demo.append(dict(ticker=ticker,bot=bot,nativePnl=case['originalPnl'],referenceId=base['id'],
            points=rows,frontier=frontier(rows,objectives),
            alternativeFrontiers={name:frontier(rows,axes) for name,axes in optional.items()},
            executionEquivalence={e:[row['id'] for row in rows if row['executionFingerprint']==e]
                                  for e in dict.fromkeys(row['executionFingerprint'] for row in rows)},
            answers=dict(profitUnderReferenceDrawdown=max(risk,key=lambda r:r['pnl'])['id'],
                drawdownWithRetainedProfit=min(retained,key=lambda r:r['drawdown'])['id'],
                capitalWithFullProfit=min(full,key=lambda r:r['peak_commitment'])['id'],
                bestPeakEfficiency=max(rows,key=lambda r:r['peak_efficiency'])['id'])))
        cases.append(dict(ticker=ticker,bot=bot,reference=outcome(base,capital),arms=summary))
    totals={label:fsum(c['arms'][label]['metrics']['pnl'] for c in cases) for label in ('A','B')}
    totals['E0']=fsum(c['reference']['pnl'] for c in cases)
    save_receipt(root/'results.json',dict(manifest=manifest['id'],cases=cases,totals=totals,
        commonEligible=[label for label in ('A','B') if all(c['arms'][label]['gate']['eligibleForValidation'] for c in cases)],
        replaySeconds=fsum(a['seconds'] for a in attempted['attempts']),setupSeconds=attempted['setupSeconds'],
        attempted=attempted['attempts'],newForecasts=0,brokerOrders=0))
    save_receipt(root/'optimization-demo.json',dict(name='Profit 16 annual management trade-offs',capital=capital,
        period=[contract['sessions'][0],contract['sessions'][-1]],models=contract['arms']['E0']['roster'],
        method='Direct enumeration of the five already evaluated settings per case.',
        evaluationBudget=25,newEvaluations=0,objectiveDefinitions=objectives,
        alternativeObjectives=optional,profitRetention=retention,primaryMarket='USO',
        primaryBots=['awesome_zero','aroon_trend'],primaryEvaluationCount=10,
        display=dict(x='drawdown',y='pnl',area='peak_commitment',color='mode'),
        constraints=dict(minimum_cash=[0.,None],matchedOriginal='positive and improved after costs'),
        sourceManifests=[manifest['id'],raw_plan['id'],last_plan['id']],cases=demo,
        scope='Retrospective historical research on independent accounts; frozen configuration needs independent qualification.'))
    save_receipt(root/'exit-model-evidence.json',audit_exit_model(contract['cases'],controls))
    print(totals,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','run','report'))
    parser.add_argument('manifest',nargs='?',type=Path)
    parser.add_argument('--retain',type=float,default=.95)
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.manifest is None:
        parser.error(f'{args.action} requires the prepared manifest')
    elif args.action=='run':
        run(args.manifest)
    else:
        report(args.manifest,args.retain)
