# Entity: Trading
# Relationship: Recovers compatible annual forecast evidence and fills only missing date-aligned records with bounded CPU use.

import json
import os
import statistics
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import psutil
import forecast_procedure as procedure
from app.python_models.forecast_components import COMPONENTS, forecast_recipe
from app.python_models.trading_forecast import _timestamp

STUDY=Path(__file__).resolve().parent
ARCHIVED=STUDY.parent/'anniversary-count-study'
NOVEMBER=STUDY.parent/'november-2026-count-replay'
REMOTES=procedure.REMOTES
PINNED=procedure.MODELS_WITH_WEIGHTS


def lines(path):
    if not path.exists():
        return
    with path.open(encoding='utf8') as stream:
        for line in stream:
            if line.endswith('\n'):
                yield json.loads(line)


def append(path,row):
    with path.open('a',encoding='utf8',newline='\n') as stream:
        stream.write(json.dumps(row,allow_nan=False,separators=(',',':'))+'\n')


def compatible(row,ticker,model,index,recipe):
    bars=procedure.DATA[ticker]
    origin=bars[index]
    actual=bars[index+1]
    source=row.get('marketData',{})
    if (row.get('status')!='complete' or row.get('symbol')!=ticker or row.get('component')!=model
        or row.get('timeframe')!='1Day' or row.get('horizon')!=1 or row.get('modelRecipe')!=recipe
        or source.get('feed')!='sip' or source.get('adjustment')!='raw' or not source.get('regularSession')
        or len(row.get('targets',()))!=1 or len(row.get('targetAvailability',()))!=1):
        return False
    if (_timestamp(row['cutoff'])!=_timestamp(origin['availableAfter'])
        or _timestamp(row['targets'][0])!=_timestamp(actual['timestamp'])
        or _timestamp(row['targetAvailability'][0])!=_timestamp(actual['availableAfter'])):
        return False
    history=row.get('history',[])
    if not history or _timestamp(history[-1]['timestamp'])!=_timestamp(origin['timestamp']):
        return False
    for key in ('open','high','low','close','volume'):
        if history[-1].get(key)!=origin.get(key):
            return False
    if model==procedure.KRONOS and len(row.get('native',{}).get('countPath',()))!=7:
        return False
    return True


def saved_variance(ticker,model,positions,recipe,ledger):
    bars=procedure.DATA[ticker]
    for at,record in ledger.items():
        index=positions.get(_timestamp(at))
        if index is None:
            continue
        current=record['models'].get(model)
        actual=bars[index+1]
        if (not current or current['status']!='complete' or current['modelRecipe']!=recipe
            or record['target']!=actual['session']
            or _timestamp(current['plannedResolution'])!=_timestamp(actual['availableAfter'])):
            continue
        detail=current['modelDetails']
        if detail['stepVariance'][0]!=current['forecast']:
            continue
        yield dict(component=model,symbol=ticker,timeframe='1Day',horizon=1,status='complete',
            cutoff=at,issuedAt=at,studyIssue=at,studyPhase='forward',evidenceMode='issued',
            modelRecipe=recipe,marketData=dict(symbol=ticker,timeframe='1Day',feed='sip',adjustment='raw',regularSession=True),
            targets=[actual['timestamp']],targetAvailability=[actual['availableAfter']],
            native=dict(value=current['forecast'],detail=detail,lines=[],bands=[],levels=[]),
            observedNextCandle=actual,sourceVolatilityEvidence=current)


def import_compatible(tickers,models,positions):
    reused=Counter()
    by_key={}
    observed_seconds=defaultdict(list)
    rejected=Counter()
    for ticker in tickers:
        risk_file=ARCHIVED/f'{ticker}-volatility-count-active-ledger.json'
        archive_risk=procedure.read(risk_file)
        assert archive_risk['countModels']==procedure.SCOPE['volatilityModels']
        for model in models:
            recipe=forecast_recipe(COMPONENTS[model],'1Day')
            path=procedure.path_for(ticker,model)
            seen={_timestamp(row['studyIssue']) for row in lines(path)}
            by_key[ticker,model]=seen
            for source in (ARCHIVED,NOVEMBER):
                input_file=source/'forecasts'/path.name
                for row in lines(input_file):
                    origin=_timestamp(row['studyIssue'])
                    if origin in seen or origin not in positions:
                        continue
                    index=positions[origin]
                    if not compatible(row,ticker,model,index,recipe):
                        rejected[source.name]+=1
                        continue
                    observed=procedure.DATA[ticker][index+1]
                    add=dict(row,originalStudyPhase=row.get('studyPhase'),studyPhase='forward',
                             reuseSource=str(input_file.relative_to(STUDY.parent)),
                             observedNextCandle=observed)
                    append(path,add)
                    seen.add(origin)
                    reused[source.name]+=1
                    if source==NOVEMBER and isinstance(row.get('seconds'),(float,int)):
                        observed_seconds[ticker,model].append(row['seconds'])
            if model in procedure.SCOPE['volatilityModels']:
                for row in saved_variance(ticker,model,positions,recipe,archive_risk['rows']):
                    origin=_timestamp(row['studyIssue'])
                    if origin in seen:
                        continue
                    append(path,dict(row,reuseSource=str(risk_file.relative_to(STUDY.parent))))
                    seen.add(origin)
                    reused['archived-volatility-ledgers']+=1
    return by_key,reused,observed_seconds,rejected


def worker_setup(cpu,models):
    psutil.Process().cpu_affinity([cpu])
    procedure.init_worker(models)


def groups_for(tickers,models,cores,timings):
    pilot={r['model']:r['seconds'] for r in procedure.read(NOVEMBER/'one-day-timings.json')['modelTimings']}
    def cost(job):
        saved=timings[job][-24:]
        return statistics.median(saved) if saved else pilot[job[1]]
    work=[]
    for model in models:
        if model in REMOTES:
            continue
        unit=[(ticker,model) for ticker in tickers]
        work.extend([unit] if model in PINNED else [[item] for item in unit])
    lanes=[[] for _ in cores]
    loads=[0.0]*len(lanes)
    for unit in sorted(work,key=lambda batch:sum(cost(job) for job in batch),reverse=True):
        i=loads.index(min(loads))
        lanes[i].extend(unit)
        loads[i]+=sum(cost(job) for job in unit)
    return lanes


def await_month_ledgers():
    progress=NOVEMBER/'progress.json'
    while progress.exists():
        status=procedure.read(progress)
        if status['stage']!='forecasting' or status['records']==status['expectedRecords']:
            return
        try:
            proc=psutil.Process(status['pid'])
            expected=os.path.normcase(str(NOVEMBER/'run.py'))
            if not any(os.path.normcase(os.path.normpath(arg))==expected for arg in proc.cmdline()):
                return
        except psutil.NoSuchProcess:
            return
        time.sleep(8)


def main():
    proc=psutil.Process()
    all_cores=proc.cpu_affinity()
    cores=all_cores[:max(1,min(6,len(all_cores)//2))]
    proc.cpu_affinity(cores)
    procedure.load_market()
    scope=procedure.SCOPE
    days=procedure.DATA['SPY']
    first=next(i for i,b in enumerate(days) if b['session']==scope['scoredSessions'][0])
    origin_indexes=list(range(first-1,len(days)-1))
    positions={_timestamp(days[i]['availableAfter']):i for i in origin_indexes}
    models=scope['models']+scope['volatilityModels']
    tickers=scope['symbols']
    count=len(origin_indexes)*len(models)*len(tickers)
    progress=STUDY/'forecast-progress.json'
    base=dict(pid=os.getpid(),cpuAffinity=cores,expected=count,additionalWarmupDates=0)
    procedure.persist(progress,dict(base,stage='waiting_for_november_forecast_output'))
    await_month_ledgers()
    procedure.persist(progress,dict(base,stage='checking_saved_forecasts'))
    seen,reuse,timings,rejected=import_compatible(tickers,models,positions)
    existing=sum(map(len,seen.values()))
    record=dict(base,stage='generating_missing',availableAtStart=existing,
                imported=dict(reuse),rejected=dict(rejected),remaining=count-existing)
    procedure.persist(progress,record)
    print(json.dumps(record),flush=True)
    lanes=groups_for(tickers,models,cores,timings)
    with ExitStack() as stack:
        pools=[stack.enter_context(ProcessPoolExecutor(max_workers=1,initializer=worker_setup,
              initargs=(cpu,tuple(sorted({m for _,m in group})),)))
              for cpu,group in zip(cores,lanes)]
        network=stack.enter_context(ThreadPoolExecutor(max_workers=6))
        for index in origin_indexes:
            cut=_timestamp(days[index]['availableAfter'])
            start=time.perf_counter()
            local=[pool.submit(procedure.local_day,index,'forward',pending)
                   for pool,group in zip(pools,lanes)
                   if (pending:=[job for job in group if cut not in seen[job]])]
            remote=[network.submit(procedure.forecast,ticker,model,index,'forward')
                    for ticker in tickers for model in sorted(REMOTES) if cut not in seen[ticker,model]]
            if not local and not remote:
                continue
            results=[row for future in local for row in future.result()]+[future.result() for future in remote]
            for ticker,model,result in results:
                append(procedure.path_for(ticker,model),result)
                seen[ticker,model].add(cut)
            existing+=len(results)
            record.update(completedRecords=existing,remaining=count-existing,latestOrigin=days[index]['session'],
                          latestBatchSeconds=round(time.perf_counter()-start,3),
                          latestSuccesses=sum(row['status']=='complete' for _,_,row in results),
                          latestAttempts=len(results))
            procedure.persist(progress,record)
            print(json.dumps(record),flush=True)
    assert existing==count
    procedure.persist(progress,dict(record,stage='complete'))


if __name__=='__main__':
    main()

