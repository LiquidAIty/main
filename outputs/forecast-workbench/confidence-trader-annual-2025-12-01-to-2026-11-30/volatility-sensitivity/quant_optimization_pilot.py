# Entity: Trading
# Relationship: Evaluates the approved Profit 16 sizing pilot and publishes its verified completed receipt index for Quant.

import argparse
from dataclasses import asdict, replace
from itertools import product
from pathlib import Path

from app.python_models.quant_study_runner import receipt
from count_exit_entry_study import control
from optimization_runs import scoped_score
from policy_experiments import Policy
from pyramid_roster_study import OUTPUT as ROSTERS, STUDY, digest, engine, load, run, save_receipt, stable_id


FOLLOWUP=ROSTERS.parent
FINAL=FOLLOWUP/'final-count-study'/'27f1becd5432dc82429729ca'
ROSTER=ROSTERS/'d28672c097de5b9449bc2621'
REVERSE=FOLLOWUP/'reverse-pyramid-study'/'df82735c5c90a51f594946c2'
EXIT_ENTRY=FOLLOWUP/'count-exit-entry-study'/'be54b9ea270b2c805b4f1090'
OUTPUT=FOLLOWUP/'quant-optimization-pilot'
PUBLISHED=OUTPUT/'completed.json.gz'
BOTS=('awesome_zero','aroon_trend')
NEW={
    'half_open':dict(opening_allocation=.5),
    'three_quarter_open':dict(opening_allocation=.75),
    'moderate_agreement':dict(agreement_multiplier=1.5),
}


def prepare():
    prior=load(FINAL/'manifest.json')
    reference=load(FINAL/'frozen-policy.json')
    assert reference['reference']=='E0' and reference['sourceManifest']==prior['id']
    assert abs(reference['referencePnl']-293517.7003274999)<.005
    assert stable_id(prior['contract'])==prior['id']
    contract=prior['contract']
    cases=[case for case in contract['cases'] if case['ticker']=='USO' and case['bot'] in BOTS]
    common=reference['common']
    base=Policy(**common['policy'])
    arms={name:dict(common,policy=asdict(replace(base,**delta))) for name,delta in NEW.items()}
    jobs=[dict(ticker=case['ticker'],bot=case['bot'],arm=name,file=f"USO-{case['bot']}-{name}.json.gz")
          for case in cases for name in NEW]
    repo=STUDY.parents[2]
    evidence={name:digest(repo/name) for name in contract['evidenceHashes']}
    allowed={'quant_study_policy.py','quant_study_runner.py','workbench_bots.py','policy_experiments.py','trading_backtest.py','replay.py'}
    assert all(evidence[name]==old or Path(name).name in allowed for name,old in contract['evidenceHashes'].items())
    full=dict(contract,arms=arms,cases=cases,evidenceHashes=evidence,profile=reference,sourceStudy=prior['id'])
    identity=stable_id(full)
    path=OUTPUT/identity/'manifest.json'
    reused=[control(c)['id'] for c in cases]
    reused.extend(load(root/f"USO-{c['bot']}-{arm}.json.gz")['receipt']['id']
                  for root,arm in ((ROSTER,'B'),(FINAL,'I0')) for c in cases)
    assert len(jobs)==len(set(reused))==6
    save_receipt(path,dict(id=identity,contract=full,jobs=jobs,reusableIds=reused,newForecastJobs=0,
                          newEvaluations=6,maxAttempts=6,maxBatchSize=3))
    print(path,flush=True)


def original_receipt(case, first, last, capital, bars):
    ticker,bot=case['ticker'],case['bot']
    arm=load(STUDY/f'{ticker}-baseline.json')['bots'][bot+'/long']['base']
    assert arm['startingEquity']==capital and abs(arm['endingEquity']-capital-case['originalPnl'])<.005
    metrics=scoped_score(arm,first,last,capital)
    metrics.update(realizedPnl=arm['realizedNet'],openPnl=arm['unrealizedMark'],
                   pyramidRealized=arm.get('pyramidRealizedNet',0.),pyramidOpen=arm.get('pyramidUnrealizedMark',0.),
                   pyramidFills=arm.get('pyramidFillCount',0),countExits=0)
    result=dict(first=first,last=last,startingCapital=capital,result=metrics,fills=arm['allFills'],
                orders=arm.get('orderEvents',[]),decisions=arm.get('sessionDecisions',[]),
                dailyEquity=arm['equitySeries'],completedTrades=arm['completedTrades'],openTrade=arm['openTrade'],
                thresholdTraining={})
    return dict(id=stable_id([ticker,bot,first,last,'native-control']),status='completed',**receipt(result,bars))


def assemble(path):
    from app.python_models.quant_count_studies import evidence_version
    manifest=load(path)
    progress=load(path.parent/'progress.json')
    assert len(progress['attempts'])==6 and all(row['status']=='completed' for row in progress['attempts'])
    previous=load(FINAL/'manifest.json')['contract']
    roster=load(ROSTER/'manifest.json')['contract']
    reverse=load(REVERSE/'manifest.json')['contract']
    exit_entry=load(EXIT_ENTRY/'manifest.json')['contract']
    contract=manifest['contract']
    profile=contract['profile']
    cases=[]
    versions={ticker:evidence_version(ticker) for ticker in dict.fromkeys(c['ticker'] for c in previous['cases'])}
    verified_versions=path.parent/'verified-reuse-versions.json'
    if verified_versions.is_file() and versions!=load(verified_versions):
        raise ValueError('The verified input or execution version changed. Preserve the archive and evaluate new work against the new identity.')
    for ticker,version in versions.items():
        for source,value in version['files'].items():
            if source in contract['evidenceHashes'] and ('/forecasts/' in source or '/market/' in source
                    or source.endswith(('-baseline.json','-session-results.json','-volatility-count-active-ledger.json','/scope.json'))):
                assert contract['evidenceHashes'][source]==value
    for case in previous['cases']:
        ticker,bot=case['ticker'],case['bot']
        key=f'{ticker}-{bot}'
        base=control(case)
        bars=engine.annual.replay.data[ticker]['rows']
        first,last=contract['sessions'][0],contract['sessions'][-1]
        original=original_receipt(case,first,last,contract['capital'],bars)
        points=[dict(label='Studied default',policy=profile['common']['policy'],receipt=base,source=FINAL.name)]
        for label,root,arms,arm in (
            ('Raw target',ROSTER,roster['arms'],'B'),('Immediate sizing only',FINAL,previous['arms'],'I0'),
            ('Reverse A',REVERSE,reverse['arms'],'A'),('Reverse B',REVERSE,reverse['arms'],'B'),
        ):
            saved=load(root/f'{key}-{arm}.json.gz')
            assert saved['manifest']==root.name
            points.append(dict(label=label,policy=arms[arm]['policy'],receipt=saved['receipt'],source=root.name))
        existing={row['receipt']['id'] for row in points}
        for root,research in ((EXIT_ENTRY,exit_entry),(FINAL,previous)):
            assert research['sessions']==contract['sessions'] and research['capital']==contract['capital']
            compatible=next(c for c in research['cases'] if c['ticker']==ticker and c['bot']==bot)
            assert compatible['strategy']==case['strategy'] and compatible['controlId']==base['id']
            for arm,definition in research['arms'].items():
                source=root/f'{key}-{arm}.json.gz'
                if not source.is_file() or arm=='V1' or set(definition['roster'])!=set(profile['common']['roster']):
                    continue
                saved=load(source)
                event=saved['receipt']
                if event['id'] in existing: continue
                assert saved['manifest']==root.name and event['status']=='completed'
                settings=definition['policy']
                label=settings['exit'].replace('_',' ').title() if settings['exit']!='original' else settings['entry'].replace('_',' ').title()+' opening'
                if settings['kronos']=='K1': label+=' · immediate sizing'
                points.append(dict(label=label,policy=settings,receipt=event,source=root.name))
                existing.add(event['id'])
        if bot in BOTS and ticker=='USO':
            for label in NEW:
                saved=load(path.parent/f'{key}-{label}.json.gz')
                assert saved['manifest']==manifest['id']
                points.append(dict(label=label,policy=contract['arms'][label]['policy'],receipt=saved['receipt'],source=manifest['id']))
        cells=[]
        for opening,multi,kronos in product((.5,.75,1.),(1.,1.5,2.),('K1','K3')):
            family=next((row for row in points if row['policy']['exit']=='original' and row['policy']['entry']=='original'
                         and row['policy'].get('opening_allocation',1.)==opening
                         and (row['policy'].get('agreement_multiplier',2.) if row['policy']['target']=='agreement_double' else 1.)==multi
                         and row['policy']['kronos']==kronos),None)
            cells.append(dict(opening_allocation=opening,agreement_multiplier=multi,kronos=kronos,
                              receipt=family['receipt']['id'] if family else None))
        cases.append(dict(ticker=ticker,bot=bot,strategy=case['strategy'],original=original,points=points,cells=cells))
    if not verified_versions.is_file():
        save_receipt(verified_versions,versions)
    earlier=load(FOLLOWUP/'lean-profile-study'/'research-profiles.json')
    save_receipt(PUBLISHED,dict(id=manifest['id'],period=[first,last],sessions=contract['sessions'],
        profile=profile,limits={'minimum_cash':[0.,None]},cases=cases,evidence=contract['evidenceHashes'],reuseVersions=versions,
        execution=dict(startingCapital=contract['capital'],feeBps=contract['feesBps'],
                       slippagePerShare=contract['slippagePerShare'],timeframe='1Day',side='long'),
        pilot=dict(bots=BOTS,ticker='USO',budget=12,reused=manifest['reusableIds'],newEvaluations=6,
                   attempts=progress['attempts'],setupSeconds=progress['setupSeconds']),
        research=dict(rosterComparison={row['name']:row['netPnl'] for row in earlier['profiles'].values()},
                      exits=load(FINAL/'results.json')['totals'],reverse=load(REVERSE/'results.json')['totals']),
        newForecasts=0,brokerOrders=0))
    print(PUBLISHED,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','run','assemble'))
    parser.add_argument('manifest',nargs='?',type=Path)
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.manifest is None:
        parser.error('Use the prepared manifest.')
    elif args.action=='run':
        run(args.manifest)
    else:
        assemble(args.manifest)
