# Entity: Trading
# Relationship: Compares shared Count exit protections and volatility entry sizing against the saved annual Profit 16 controls.

import argparse
import sqlite3
from collections import defaultdict
from dataclasses import asdict, replace
from math import fsum, isclose, log
from pathlib import Path
from statistics import quantiles

from app.python_models.quant_study_policy import (
    EXECUTED_OPENING, EXIT_QUANTILE_MODELS, adverse_closing_quantile, baseline_profit,
    compare_profit, count_profile_rosters,
)
from app.python_models.workbench_bots import ATR_TRAIL_EXITS, BotSettings, true_range_average
from pyramid_roster_study import (
    OUTPUT as ROSTER_STUDY, STUDY, archive, digest, engine, load, markets_for_report,
    run, save_receipt, stable_id, trace_additions,
)
from policy_experiments import Policy


PRIOR=ROSTER_STUDY/'d28672c097de5b9449bc2621'
OUTPUT=ROSTER_STUDY.parent/'count-exit-entry-study'


def prepare():
    previous=load(PRIOR/'manifest.json')
    prior=previous['contract']
    comparison=load(PRIOR/'results.json')
    assert previous['id']==comparison['manifest']==stable_id(prior)
    reference=prior['arms']['D']
    common=Policy(**reference['policy'])
    old_roster=count_profile_rosters(engine.SCOPE['models'])['profit-17']
    assert len(reference['roster'])==16 and set(reference['roster'])==set(old_roster)-{'analogue.direction'}
    assert (common.entry,common.exit,common.target,common.authorization,common.kronos,common.opening_basis)==(
        'original','original','agreement_double','raw','K3',EXECUTED_OPENING)
    arms={
        'E0':dict(reference,description='Original entries and exits. Saved Profit 16 control.'),
        'E1':dict(reference,policy=asdict(replace(common,exit='negative_count')),
                  description='Immediate position Count strictly below zero requests a next-executable exit.'),
        'E2':dict(reference,policy=asdict(replace(common,exit='atr_trailing')),
                  description='The existing ratcheting ATR stop follows completed favorable closes.'),
        'E3':dict(reference,policy=asdict(replace(common,exit='count_armed_atr')),
                  description='The first adverse immediate Count arms the same trail until the position closes.'),
        'V1':dict(reference,policy=asdict(replace(common,entry='agreement_double')),
                  description='Both saved GARCH contraction votes request 2x original entry, with original exits.'),
    }
    repo=STUDY.parents[2]
    verified=set()
    evidence=dict(prior['evidenceHashes'])
    declared_changes={'workbench_bots.py','policy_experiments.py'}
    for path,value in evidence.items():
        source=repo/path
        current=digest(source)
        if current!=value:
            assert source.name in declared_changes, path
            evidence[path]=current
            verified.add(path)
    cases=[]
    controls=set()
    benchmarks={(c['ticker'],c['bot']):c for c in comparison['cases']}
    for c in sorted(prior['cases'],key=lambda row:prior['cases'][0]['ticker']!=row['ticker']):
        key=f"{c['ticker']}-{c['bot']}"
        ref=PRIOR/f'{key}-D.json.gz'
        saved=load(ref)
        event=saved['receipt']
        assert saved['manifest']==previous['id'] and saved['job']['arm']=='D'
        assert [r['session'] for r in event['equity']]==prior['sessions']
        assert event['id']==benchmarks[c['ticker'],c['bot']]['arms']['D']['id']
        assert baseline_profit(event,prior['capital']) is not None
        settings=BotSettings.model_validate(c['strategy']['settings'])
        assert (settings.atrLength,settings.stopN)==(20,2.)
        controls.add(event['id'])
        cases.append(dict(c,controlFile=ref.relative_to(STUDY).as_posix(),controlId=event['id'],
                          controlSha256=digest(ref),controlPnl=event['metrics']['pnl']))
    assert len(controls)==len(cases)==5
    jobs=[dict(arm=label,ticker=c['ticker'],bot=c['bot'],phase=phase,
               file=f"{c['ticker']}-{c['bot']}-{label}.json.gz")
          for phase,labels in (('exit',('E1','E2','E3')),('entry',('V1',)))
          for c in cases for label in labels]
    assert len(jobs)==20
    contract=dict(prior,cases=cases,arms=arms,evidenceHashes=evidence,
                  compatibleChangedSources=sorted(verified),
                  trail=dict(length=20,multiple=2.,range='Wilder ATR at opening, frozen for the position',
                             anchor='Most favorable completed close since opening, bounded by opening fill price',
                             time='Prior completed candle updates the stop for the next executable session',
                             precedence='Existing strategy exits and tighter hard stops retain precedence'),
                  entryAgreement='Both same-origin valid GARCH contraction votes request 2x. Hard sizing and fill caps apply.',
                  scope='Shared historical sensitivity on five separate long-only annual accounts')
    identifier=stable_id(contract)
    root=OUTPUT/identifier
    manifest=dict(id=identifier,contract=contract,jobs=jobs,maxAttempts=20,maxBatchSize=5,
                  newEvaluations=20,newForecastJobs=0,reusableIds=sorted(controls),
                  estimate=dict(replaySeconds=[120,165],setupSeconds=[65,110],
                                fromStudy='Previous 20 replays took 147 seconds of replay and 53 seconds of setup.'))
    save_receipt(root/'manifest.json',manifest)
    print(root/'manifest.json',flush=True)
    print('Five E0 controls, 15 exit replays, five separate entry replays.',flush=True)


def control(case):
    path=STUDY/case['controlFile']
    assert digest(path)==case['controlSha256']
    event=load(path)['receipt']
    assert event['id']==case['controlId']
    return event


def diagnose(manifest):
    held=set()
    last_calibration=archive.previous.CALIBRATION_END
    for case in manifest['contract']['cases']:
        for row in control(case)['decisions']:
            if (row['session']>last_calibration and row.get('positionDirection')=='long'
                    and row.get('action') not in ('EXIT','COVER','STOP_WORKING') and not row.get('signal',{}).get('exit')):
                held.add((case['ticker'],engine.iso(row['cutoff'])))
    historical=load(archive.OUT/'signal-audit.json')
    fit=load(archive.OUT/'evidence.json.gz')['fits']
    prior_quantile=load(PRIOR/'quantile-evidence-check.json')
    tail={model:[] for model in EXIT_QUANTILE_MODELS}
    reversals=defaultdict(list)
    training={}
    for ticker in engine.SCOPE['symbols']:
        bars=archive.annual.replay.data[ticker]['rows']
        observations,labels=archive.scan_market(ticker)
        origin_by_target={target['session']:engine.iso(bar['availableAfter']) for bar,target in zip(bars,bars[1:])}
        origins={archive.annual.timestamp(bars[i]['availableAfter']):i for i in range(len(bars)-1)
                 if bars[i+1]['session'] in manifest['contract']['sessions']}
        for model,outcomes in labels.items():
            rows=[]
            for at,_,_,row in archive.previous.saved_forecasts(ticker,model,bars,origins):
                detail=row['native']['detail']
                assert detail['latestTrainingOutcome']<=at.timestamp()
                assert len(row['native']['value'])==2 and isclose(fsum(row['native']['value']),1,abs_tol=1e-7)
                rows.append(detail['trainingRows'])
            training[f'{ticker}/{model}']=dict(forecasts=len(rows),minRows=min(rows),maxRows=max(rows),
                                             outcomeAtOrBeforeOrigin=True)
            for row in outcomes:
                at=origin_by_target[row['date']]
                if (ticker,at) in held and observations[at]['trend']==1:
                    reversals[model].append(row)
        for i,bar in enumerate(bars[:-1]):
            cutoff=engine.iso(bar['availableAfter'])
            if (ticker,cutoff) not in held:
                continue
            origin=bar['close']
            target=bars[i+1]
            observed=log(target['close']/origin)
            trailing=[log(bars[j]['close']/bars[j-1]['close']) for j in range(i-19,i+1)]
            normal=quantiles(trailing,n=10,method='inclusive')[0]
            distance=2*true_range_average(bars[:i+1],20)
            for model,(q10,q90) in observations[cutoff]['quantiles'].items():
                error=observed-log(q10/origin)
                difference=observed-normal
                tail[model].append(dict(ticker=ticker,cutoff=cutoff,session=target['session'],riskLine=origin-distance,
                    observedClose=target['close'],forecastQ10=q10,breach=target['close']<=origin-distance,
                    alert=adverse_closing_quantile(1,origin,q10,q90,distance),tailCrossed=target['close']<q10,
                    pinball=max(.1*error,-.9*error),trailingPinball=max(.1*difference,-.9*difference)))
    quantile_stats={}
    for model,events in tail.items():
        alerts=sum(row['alert'] for row in events)
        hits=sum(row['alert'] and row['breach'] for row in events)
        breaches=sum(row['breach'] for row in events)
        old=historical['quantileMetrics'][model]
        quantile_stats[model]=dict(coverage=len(events),held=len(held),alerts=alerts,hits=hits,
            falseAlarms=alerts-hits,missedEvents=breaches-hits,breaches=breaches,
            lowerTailCrossings=sum(row['tailCrossed'] for row in events),
            pinball=fsum(row['pinball'] for row in events)/len(events),
            trailingPinball=fsum(row['trailingPinball'] for row in events)/len(events),
            archived=dict(old,falseAlarms=old['warnings']-old['correctWarnings'],
                          missedEvents=old['actualAdverseCloses']-old['correctWarnings']))
    reversal_stats={model:dict(cutoff=fit[model]['probabilityCutoff'],fit=fit[model]['fit'],later=fit[model]['later'],
                         held=archive.previous.threshold_metrics(rows,fit[model]['probabilityCutoff']))
                    for model,rows in reversals.items()}
    return dict(heldCutoffs=len(held),heldDefinition='Held long and eligible to consider an early exit. Deduplicated by ticker and cutoff, with target sessions after January 30.',
                quantiles=quantile_stats,observedForecasts=prior_quantile['models'],
                allDateScores=prior_quantile['allDateScores'],breachRows=tail,
                reversal=reversal_stats,reversalTraining=training,archivedReversal=historical['reversalMetrics'],
                target='Next close, with long q10 and short q90 in dollars against a causal ATR risk line.',
                reversalTarget='Terminal move against the preceding eight-candle trend outside the adaptive direction band. Class 1 is reversal.',
                newForecasts=0)


def compare_early_exits(event, original, bars):
    prior_positions={p['open']['session']:p for p in original['positions']}
    early_orders={}
    for row in event['decisions']:
        if row.get('exitReason')=='count_requested_early_exit' and row.get('orderId'):
            assert row['countExit']['directionalCount']<0
            early_orders[row['orderId']]=dict(row,reason='negative_count')
        for stop in row.get('protectiveFills',()):
            if stop['reason'] in ATR_TRAIL_EXITS:
                early_orders[stop['orderId']]=dict(row,reason=stop['reason'])
    fills=[fill for fill in event['fills'] if fill['orderId'] in early_orders]
    assert len({f['orderId'] for f in fills if early_orders[f['orderId']]['reason']=='negative_count'})==event['metrics']['count_exits']
    for fill in fills:
        step=early_orders[fill['orderId']]
        day=bars[fill['session']]
        assert engine.iso(step['cutoff'])<engine.iso(day['timestamp'])
        if step['reason']=='negative_count':
            assert isclose(fill['price'],day['open'],abs_tol=.005)
        else:
            levels=[v for v in (step.get('stop'),(step.get('atrTrail') or {}).get('stop')) if v is not None]
            assert any(day['low']<=level and isclose(fill['price'],min(day['open'],level),abs_tol=.005)
                       for level in levels),(fill,levels)
    examples=[]
    for position in event['positions']:
        exits=[fill for fill in position['closes'] if fill['orderId'] in early_orders]
        if not exits:
            continue
        opening=position['open']['session']
        prior=prior_positions.get(opening)
        matched=bool(prior and max(f['session'] for f in exits)<prior['closes'][-1]['session'])
        example=dict(opening=opening,earlyFills=exits,realizedPositionPnl=position['pnl'],
                     originalPositionPnl=prior['pnl'] if prior else None,matched=matched)
        if matched:
            close=prior['closes']
            proceeds=fsum(f['price']*f['quantity']-f['tradeCost'] for f in close)/fsum(f['quantity'] for f in close)
            difference=fsum((f['price']-proceeds)*f['quantity']-f['tradeCost'] for f in exits)
            example.update(originalCloseSession=close[-1]['session'],originalExitNetPerShare=proceeds,
                           matchedExitProceedsDelta=difference)
        examples.append(example)
    return dict(count=len({f['orderId'] for f in fills}),matched=sum(e['matched'] for e in examples),
                winnersCutShort=sum(e['matched'] and e['originalPositionPnl']>0 and e['matchedExitProceedsDelta']<-.005
                                    for e in examples),
                lossesReduced=sum(e['matched'] and e['originalPositionPnl']<0 and e['matchedExitProceedsDelta']>.005
                                  for e in examples),examples=examples)


def fill_changes(original,event):
    def index(receipt):
        days=defaultdict(list)
        for f in receipt['fills']:
            days[f['session']].append(dict(side=f['side'],quantity=f['quantity'],price=f['price'],
                                          fee=f['tradeCost'],type=f['orderType']))
        return days

    before,after=index(original),index(event)
    return [dict(session=day,control=before[day],candidate=after[day]) for day in sorted(set(before)|set(after))
            if before[day]!=after[day]]


def report(path):
    manifest=load(path)
    root=path.parent
    contract=manifest['contract']
    progress=load(root/'progress.json')
    cases=[]
    database=STUDY/'annual-research.sqlite'
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as source:
        source.row_factory=sqlite3.Row
        markets={}
        for case in contract['cases']:
            ticker,bot=case['ticker'],case['bot']
            if ticker not in markets:
                markets[ticker]=markets_for_report(ticker,source)
            bars={b['session']:b for b in archive.annual.replay.data[ticker]['rows']}
            original=control(case)
            results={'E0':dict(id=original['id'],metrics=original['metrics'],delta=0.,reused=True)}
            for label in ('E1','E2','E3','V1'):
                file=root/f'{ticker}-{bot}-{label}.json.gz'
                if not file.is_file():
                    continue
                saved=load(file)
                assert saved['manifest']==manifest['id']
                event=saved['receipt']
                changes=fill_changes(original,event)
                early=compare_early_exits(event,original,bars)
                adds=trace_additions(event,contract['arms'][label],markets[ticker])
                open_sizes=[dict(session=r['session'],cutoff=r['cutoff'],orderId=r.get('orderId'),
                                 units=r.get('quantity'),**r['volatilityOpening']) for r in event['decisions']
                            if r.get('volatilityOpening')]
                doubled=[r for r in open_sizes if r['requestedMultiplier']==2]
                assert all(r['input'] is True for r in doubled)
                metrics=event['metrics']
                gate=compare_profit(original,event,capital=contract['capital'],limits=case['limits'])
                results[label]=dict(id=event['id'],metrics=metrics,delta=metrics['pnl']-original['metrics']['pnl'],
                    gate=gate,earlyExits=early,changedFills=changes,entrySizing=open_sizes,
                    doubleRequests=len(doubled),doubleCapped=sum(r['effectiveInvestment']<r['requestedInvestment']-.005 for r in doubled),
                    addPrincipal=fsum(f['price']*f['quantity'] for r in adds.values() for f in r['actualFills']),
                    blockedAdds=sum((r['requested'] or 0)>0 and not r['afterSizingCapUnits'] for r in adds.values()))
            cases.append(dict(ticker=ticker,bot=bot,arms=results))
    totals={label:fsum(c['arms'][label]['metrics']['pnl'] for c in cases) for label in contract['arms']
            if all(label in c['arms'] for c in cases)}
    eligible=[label for label in contract['arms'] if label!='E0'
              and all(c['arms'].get(label,{}).get('gate',{}).get('eligibleForValidation') for c in cases)]
    save_receipt(root/'diagnosis.json',diagnose(manifest))
    save_receipt(root/'results.json',dict(id=manifest['id'],capitalPerAccount=contract['capital'],cases=cases,totals=totals,
        attempts=progress['attempts'],setupSeconds=progress['setupSeconds'],
        replaySeconds=fsum(r.get('seconds',0.) for r in progress['attempts']),
        commonEligible=eligible,researchReference=dict(arm='E0',policy=contract['arms']['E0']['policy'],
                                                       roster=contract['arms']['E0']['roster'],reused=manifest['reusableIds']),
        newForecasts=0,brokerOrders=0,evidence='Historical, in-sample sensitivity across five independent accounts'))
    print(root/'results.json',totals,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','run','report'))
    parser.add_argument('manifest',nargs='?',type=Path)
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.manifest is None:
        parser.error(f'{args.action} requires the prepared manifest path')
    elif args.action=='run':
        run(args.manifest,phase='exit')
        run(args.manifest,phase='entry')
    else:
        report(args.manifest)
