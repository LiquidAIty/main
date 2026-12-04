# Entity: Trading
# Relationship: Freezes the shared Profit 16 reference and replays the final cached exit and entry comparisons.

import argparse
import sqlite3
from dataclasses import asdict, replace
from math import ceil, floor, fsum, isclose
from pathlib import Path

from app.python_models.quant_study_policy import compare_profit
from count_exit_entry_study import OUTPUT as PREVIOUS_STUDY, compare_early_exits, control, fill_changes
from pyramid_roster_study import STUDY, digest, engine, load, markets_for_report, run, save_receipt, stable_id, trace_additions
from policy_experiments import DONCHIAN_EXIT_LENGTH, Policy, saved_chronos_medians, saved_kronos_exits


PRIOR=PREVIOUS_STUDY/'be54b9ea270b2c805b4f1090'
OUTPUT=PREVIOUS_STUDY.parent/'final-count-study'
PHASES={
    'donchian':{
        'A':dict(exit='donchian_close'),
        'B':dict(exit='count_donchian_close'),
        'C':dict(exit='count_chronos_donchian'),
    },
    'kronos':{
        'KF':dict(exit='kronos_future_count'),
        'KT':dict(exit='kronos_terminal_break'),
        'KB':dict(exit='kronos_path_agreement'),
        'I0':dict(kronos='K1'),
        'IB':dict(exit='kronos_path_agreement',kronos='K1'),
    },
    'entry':{'V2':dict(entry='agreement_double')},
}


def prepare():
    prior=load(PRIOR/'manifest.json')
    prior_results=load(PRIOR/'results.json')
    pinned=prior['contract']
    reference=pinned['arms']['E0']
    assert prior['id']==prior_results['id']==stable_id(pinned)
    assert abs(prior_results['totals']['E0']-293517.7003274999)<.005
    assert len(reference['roster'])==16 and 'analogue.direction' not in reference['roster']
    assert set(reference['volatilityModels'])=={'garch.variance','gjr.variance'}
    cases=pinned['cases']
    controls=[control(c)['id'] for c in cases]
    assert len(set(controls))==len(cases)==5

    shared=Policy(**reference['policy'])
    arms={'E0':reference}|{key:dict(reference,policy=asdict(replace(shared,**change)))
                           for group in PHASES.values() for key,change in group.items()}
    root=STUDY.parents[2]
    evidence={}
    changes=[]
    for path,expected in pinned['evidenceHashes'].items():
        value=digest(root/path)
        evidence[path]=value
        if value!=expected:
            assert Path(path).name in ('workbench_bots.py','policy_experiments.py'),path
            changes.append(path)
    database=STUDY/'annual-research.sqlite'
    evidence[database.relative_to(root).as_posix()]=digest(database)

    inputs={}
    for ticker in dict.fromkeys(case['ticker'] for case in cases):
        bars=engine.annual.replay.data[ticker]['rows']
        medians=saved_chronos_medians(ticker,bars)
        kronos=saved_kronos_exits(ticker,bars)
        expected=pinned['recipes']['chronos2.sequence']['modelRevision']
        assert all(value['revision']==expected for value in medians.values())
        cutoffs={engine.iso(bar['availableAfter']) for bar,target in zip(bars,bars[1:])
                 if target['session'] in pinned['sessions']}
        inputs[ticker]=dict(medianCoverage=len(cutoffs&medians.keys()),
                            validKronosPaths=len(cutoffs&kronos.keys()),
                            futureCountCoverage=sum(kronos.get(at,{}).get('futureCount') is not None for at in cutoffs),
                            terminalCoverage=sum(kronos.get(at,{}).get('terminal') is not None for at in cutoffs))

    jobs=[dict(arm=label,ticker=c['ticker'],bot=c['bot'],phase=phase,
               file=f"{c['ticker']}-{c['bot']}-{label}.json.gz")
          for phase,policies in PHASES.items() for c in cases for label in policies]
    assert len(jobs)==45
    contract=dict(pinned,arms=arms,evidenceHashes=evidence,compatibleChangedSources=changes,
        lookback=DONCHIAN_EXIT_LENGTH,forecasts=inputs,
        boundary='Prior 20 highs and lows excluding the completed decision candle.',
        kronosExit=dict(horizon=7,leads=[2,3,4,5,6,7],futureThreshold='strictly adverse signed sum',
                       terminal='Seventh forecast close beyond prior Donchian boundary',
                       roleComparison='Compare IB versus I0 for exit, I0 versus E0 for later-lead sizing.'),
        entry='Two contraction votes request 2x planned opening investment before independent hard limits.',
        sourceEvidence='Saved annual forecasts and exact five original-exit Profit 16 controls')
    identifier=stable_id(contract)
    target=OUTPUT/identifier/'manifest.json'
    save_receipt(target,dict(id=identifier,contract=contract,jobs=jobs,maxAttempts=45,maxBatchSize=5,
                     newEvaluations=45,reusableIds=controls,newForecastJobs=0,
                     estimate=dict(replaySeconds=[120,190],setupSeconds=[50,100],
                          basis='The earlier 20 final-account runs used 63 seconds of replay and 37 seconds of loading.')))
    print(target,flush=True)
    print(inputs,flush=True)


def diagnostic_cohorts(controls):
    records=[dict(case=key,session=p['open']['session'],pnl=p['pnl'],exit=p['closes'][-1]['session'])
             for key,event in controls.items() for p in event['positions']]
    winners=sorted((r for r in records if r['pnl']>0),key=lambda r:-r['pnl'])
    losers=sorted((r for r in records if r['pnl']<0),key=lambda r:r['pnl'])
    return dict(population=dict(winners=len(winners),losers=len(losers)),
                winners=winners[:ceil(.2*len(winners))],losers=losers[:ceil(.2*len(losers))])


def summarize_exits(event,reference,market):
    reviewed=compare_early_exits(event,reference,market)
    matched=[e for e in reviewed['examples'] if e['matched']]
    reentry={}
    positions=[*event['positions'], *([event['openPosition']] if event['openPosition'] else [])]
    for example in matched:
        last=example['earlyFills'][-1]['session']
        for position in positions:
            opener=position['open']
            if last<opener['session']<example['originalCloseSession']:
                reentry[opener['orderId']]=opener
    return dict(reviewed,lossesAvoided=fsum(e['matchedExitProceedsDelta'] for e in matched
                    if e['originalPositionPnl']<0 and e['matchedExitProceedsDelta']>0),
                winningProfitSacrificed=-fsum(e['matchedExitProceedsDelta'] for e in matched
                    if e['originalPositionPnl']>0 and e['matchedExitProceedsDelta']<0),
                reentryOrders=list(reentry.values()),reentryOpeningFees=fsum(f['tradeCost'] for f in reentry.values()))


def previous_exit_failures(case,reference,market,cohort):
    ticker,bot=case['ticker'],case['bot']
    closes={engine.iso(b['availableAfter']):b['close'] for b in market.values()}
    key=f'{ticker}-{bot}'
    found=[]
    for label in ('E1','E2','E3'):
        event=load(PRIOR/f'{key}-{label}.json.gz')['receipt']
        review=compare_early_exits(event,reference,market)
        decisions={r['orderId']:r for r in event['decisions'] if r.get('orderId')}
        for example in review['examples']:
            if (key,example['opening']) not in cohort or not example['matched']:
                continue
            fill=example['earlyFills'][0]
            if label=='E1':
                reading=decisions[fill['orderId']]
                immediate=reading['countExit']['directionalCount']
                target=market[fill['session']]
            elif label=='E3':
                reading=next((r for r in event['decisions']
                              if example['opening']<=r['session']<=fill['session']
                              and (r.get('atrTrail') or {}).get('newlyArmed')),None)
                immediate=reading['atrTrail']['immediateCount'] if reading else None
                target=market[reading['session']] if reading else None
            else:
                reading,immediate,target=None,None,None
            mark=closes[engine.iso(reading['cutoff'])] if reading else None
            outcome=('correct adverse next close' if target['close']<mark
                     else 'incorrect adverse next close' if target['close']>mark else 'flat next close') if target else None
            found.append(dict(example,arm=label,case=key,cohort=cohort[key,example['opening']],
                              immediateCount=immediate,forecastOrigin=reading['cutoff'] if reading else None,
                              originClose=mark,nextClose=target['close'] if target else None,
                              forecastOutcome=outcome,execution='Reconciled to executable open or resting stop'))
    return found


def report(path):
    manifest=load(path)
    contract=manifest['contract']
    root=path.parent
    progress=load(root/'progress.json')
    controls={f"{c['ticker']}-{c['bot']}":control(c) for c in contract['cases']}
    cohorts=diagnostic_cohorts(controls)
    selected={(row['case'],row['session']):kind for kind in ('winners','losers') for row in cohorts[kind]}
    historical=[]
    cases=[]
    database=STUDY/'annual-research.sqlite'
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as source:
        source.row_factory=sqlite3.Row
        markets={}
        for case in contract['cases']:
            ticker,bot=case['ticker'],case['bot']
            key=f'{ticker}-{bot}'
            if ticker not in markets:
                markets[ticker]=markets_for_report(ticker,source)
            bars={b['session']:b for b in engine.annual.replay.data[ticker]['rows']}
            original=controls[key]
            prior_variants={'E0':original}
            for job in manifest['jobs']:
                if (job['ticker'],job['bot'])!=(ticker,bot) or not (root/job['file']).is_file():
                    continue
                saved=load(root/job['file'])
                assert saved['manifest']==manifest['id']
                prior_variants[job['arm']]=saved['receipt']
            summarized={'E0':dict(id=original['id'],metrics=original['metrics'],reused=True)}
            historical.extend(previous_exit_failures(case,original,bars,selected))
            for label,event in prior_variants.items():
                if label=='E0':
                    continue
                baseline=prior_variants.get('I0') if label=='IB' else original
                assert baseline is not None
                early=summarize_exits(event,baseline,bars)
                actual=[(i,r) for i,r in enumerate(event['decisions']) if r.get('volatilityOpening',{}).get('requestedMultiplier')==2]
                entry=[]
                for i,r in actual:
                    sizing=r['volatilityOpening']
                    prior_equity=event['equity'][i-1]['equity'] if i else contract['capital']
                    risk_limit=floor(prior_equity*sizing['unitRiskPercent']/100/sizing['entryAtr'])
                    assert sizing['maximumPermittedUnits']==min(risk_limit,sizing['accountMaximumUnits'])
                    fills=[f for f in event['fills'] if f['orderId']==r.get('orderId')]
                    entry.append(dict(session=r['session'],cutoff=r['cutoff'],planned=sizing['originalInvestment'],
                                      requested=sizing['requestedInvestment'],submitted=r.get('quantity'),
                                      accountUnits=sizing['accountMaximumUnits'],riskUnits=risk_limit,actualFills=fills))
                audit=trace_additions(event,contract['arms'][label],markets[ticker])
                metrics=event['metrics']
                assert all(r['exitCountResearch']['triggered'] for r in event['decisions']
                           if r.get('action') in ('EXIT','COVER') and r.get('exitCountResearch')
                           and r.get('exitReason')=='count_requested_early_exit')
                summarized[label]=dict(id=event['id'],metrics=metrics,
                    gate=compare_profit(baseline,event,capital=contract['capital'],limits=case['limits']),
                    matchedControl='I0' if label=='IB' else 'E0',delta=metrics['pnl']-baseline['metrics']['pnl'],
                    additionalExits=early,entryDoubles=entry,changedFills=fill_changes(baseline,event),
                    exitEvidence=event.get('exitCountSummary'),
                    addPrincipal=fsum(f['price']*f['quantity'] for r in audit.values() for f in r['actualFills']))
            cases.append(dict(ticker=ticker,bot=bot,arms=summarized))
    totals={label:fsum(c['arms'][label]['metrics']['pnl'] for c in cases) for label in contract['arms']
            if all(label in c['arms'] for c in cases)}
    eligible=[label for label in contract['arms'] if label not in ('E0','I0')
              and all(c['arms'].get(label,{}).get('gate',{}).get('eligibleForValidation') for c in cases)]
    save_receipt(root/'results.json',dict(manifest=manifest['id'],totals=totals,cases=cases,commonEligible=eligible,
        attempts=progress['attempts'],setupSeconds=progress['setupSeconds'],
        replaySeconds=fsum(row.get('seconds',0.) for row in progress['attempts']),
        earlyExitDiagnosis=dict(cohorts=cohorts,examples=historical),newForecasts=0,brokerOrders=0))
    choice=max(eligible,key=totals.get) if eligible else 'E0'
    save_receipt(root/'frozen-policy.json',dict(reference=choice,referencePnl=totals[choice],
        common=contract['arms'][choice],forecastRecipes=contract['recipes'],fitness=contract['fitness'],
        modelsInEachBot=contract['arms'][choice]['roster'],controlIds=manifest['reusableIds'],
        sourceManifest=manifest['id'],period=[contract['sessions'][0],contract['sessions'][-1]],
        qualification='Research on five separate accounts and already-examined history'))
    print(totals,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','run','report'))
    parser.add_argument('manifest',nargs='?',type=Path)
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.manifest is None:
        parser.error(f'{args.action} requires the prepared manifest')
    elif args.action=='run':
        for phase in PHASES:
            run(args.manifest,phase=phase)
    else:
        report(args.manifest)
