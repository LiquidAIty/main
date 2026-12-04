# Entity: Trading
# Relationship: Completes the frozen annual Profit 16 reference against the original bot-market accounts and publishes individual replay receipts.

from time import perf_counter

from app.python_models.quant_optimization import receipt_metrics
from app.python_models.quant_study_archive import completed_archive
from pyramid_roster_study import STUDY, digest, load, run, save_receipt, stable_id


def main():
    archive=completed_archive()
    profile=archive['profile']
    scope=load(STUDY/'scope.json')
    output=STUDY/'volatility-sensitivity'/'profit16-annual-baseline'
    known={(case['ticker'],case['bot']) for case in archive['cases']}
    cases=[]
    jobs=[]
    inputs={}
    repo=STUDY.parents[2]
    for source,expected in archive['evidence'].items():
        if '/forecasts/' in source or '/market/' in source or source.endswith(('-baseline.json','-session-results.json','-volatility-count-active-ledger.json','/scope.json')):
            if digest(repo/source)!=expected: raise ValueError('Saved input changed: '+source)
    for source in archive['evidence']:
        inputs[source]=digest(repo/source)
    for ticker in scope['symbols']:
        bots=load(STUDY/f'{ticker}-baseline.json')['bots']
        for bot in scope['botRoster']:
            if (ticker,bot) in known: continue
            original=bots[bot+'/long']['base']
            cases.append(dict(ticker=ticker,bot=bot,strategy=dict(bot=bot,engine=original['engine'],settings=original['settings'],allocation=None)))
            jobs.append(dict(ticker=ticker,bot=bot,arm='profit16',file=f'{ticker}-{bot}.json.gz'))
    assert len(known)==5 and len(jobs)==115 and archive['sessions']==scope['scoredSessions']
    contract=dict(source=profile['sourceManifest'],arms={'profit16':profile['common']},capital=scope['startingCapital'],
                  execution=archive['execution'],sessions=archive['sessions'],cases=cases,evidence=inputs)
    identity=stable_id(contract)
    root=output/identity
    manifest=root/'manifest.json'
    save_receipt(manifest,dict(id=identity,contract=contract,jobs=jobs,maxBatchSize=1,maxAttempts=len(jobs)))
    started=perf_counter()
    print('Frozen policy',identity,'new replays',len(jobs),'reused',len(known),flush=True)
    run(manifest)
    points=[]
    failures=[]
    for job in jobs:
        source=root/job['file']
        if not source.is_file():
            failures.append(job)
            continue
        result=load(source)
        assert result['manifest']==identity and result['job']==job
        event=result['receipt']
        points.append(dict(ticker=job['ticker'],bot=job['bot'],id=event['id'],metrics=receipt_metrics(event,contract['capital']),file=job['file']))
    save_receipt(output/'published.json',dict(manifest=identity,source=profile['sourceManifest'],period=archive['period'],
                 execution=archive['execution'],points=points,failures=failures,elapsedSeconds=perf_counter()-started))
    print('Published',len(points),'completed,',len(failures),'failed',flush=True)
    if failures: raise RuntimeError('Incomplete accounts; see progress.json.')


if __name__=='__main__':
    main()
