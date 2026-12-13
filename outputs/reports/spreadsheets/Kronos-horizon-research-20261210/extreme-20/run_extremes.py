# Entity: Trading
# Relationship: Replays the selected native-cycle extremes on causal seven-step saved Kronos paths and scores frozen simulated decisions against retained native outcomes.
import csv
import argparse
from bisect import bisect_right
import datetime as dt
import gzip
import hashlib
import json
import math
import os
import statistics
import sys
import time
import traceback
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import psutil

HERE=Path(__file__).resolve().parent
STUDY=HERE.parent
ROOT=next(p for p in HERE.parents if (p/'apps/python-models').is_dir())
YEAR=ROOT/'outputs/forecast-workbench/confidence-trader-annual-2025-12-01-to-2026-11-30'
sys.path[:0]=[str(STUDY/'forward-bots'),str(STUDY/'overlap')]
SOURCE=STUDY/'native-618-selected-cycles.csv'
PIN='639275ee65bc7ebb990e8f5f9a8a71b8a075b2233e11434b1ab9d2d288366b3e'
MODE,METHOD='rebased','fitness'
ARMS={'K0':('raw','latest'),'K1':('rebased','mean'),'K2':('rebased','recency'),
      'K3':('rebased','calibrated_recency')}


def recent_lead_errors(bars, paths):
    errors=defaultdict(list)
    for origin,path in paths.items():
        for target,(lead,price,_) in path.items():
            if bars[target].get('close') is not None:
                error=abs(price-bars[target]['close'])/bars[origin]['close']
                errors[lead].append((target,error))
    for series in errors.values():
        series.sort()
    return errors


def lead_weights(errors, cutoff):
    measures={}
    for lead,series in errors.items():
        end=bisect_right(series,(cutoff,float('inf')))
        sample=series[max(0,end-7):end]
        if sample:
            measures[lead]=len(sample),statistics.fmean(error for _,error in sample)
    prior=statistics.median(value for _,value in measures.values()) if measures else .01
    return {lead:(.001+prior)/(.001+(n*mae+(7-n)*prior)/7) for lead,(n,mae) in measures.items()}


def write(path,value):
    tmp=path.with_suffix(path.suffix+f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(value,separators=(',',':'),allow_nan=False),encoding='utf8')
    os.replace(tmp,path)


def write_rows(path,rows):
    if not rows:return
    tmp=path.with_suffix('.csv.tmp')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        w.writeheader();w.writerows(rows)
    os.replace(tmp,path)


def select(rows,fraction):
    groups=defaultdict(list)
    for row in rows:
        pnl=float(row['pnlAfterFees']);eff=float(row['profitPerCapitalDay'])
        if not math.isclose(pnl/float(row['capitalDays']),eff,rel_tol=1e-10,abs_tol=1e-12):
            raise ValueError(f"Capital-day mismatch {row['caseId']}")
        if pnl:groups[row['symbol'],pnl>0].append(row)
    selected=[];counts={}
    for (symbol,winner),group in sorted(groups.items()):
        count=math.ceil(fraction*len(group))
        ordered=sorted(group,key=lambda r:((-1 if winner else 1)*float(r['profitPerCapitalDay']),r['caseId']))
        selected.extend(ordered[:count])
        counts[f"{symbol}/{'wins' if winner else 'losses'}"]=dict(total=len(group),selected=count)
    return selected,counts


def recover_settings(selected):
    cases={}
    with gzip.open(YEAR/'winning-trade-fitness/original-extension-receipts.json.gz','rt') as f:ext=json.load(f)
    starting=json.loads((YEAR/'scope.json').read_bytes())['startingCapital']
    for s in ('SPY','GLD','USO'):
        base=json.loads((YEAR/f'{s}-baseline.json').read_bytes())['bots']
        extensions={v['id']:v for v in ext[s]['originals']}
        for r in (r for r in selected if r['symbol']==s):
            prefix,location=r['source'].split('#')
            if Path(prefix).name=='original-extension-receipts.json.gz':
                rec=extensions[location.split('/')[-1]];strategy=rec['genome']['strategy']
                engine,settings,equity,orders=strategy['engine'],strategy['settings'],rec['equity'],rec['decisions']
                if strategy['bot']!=r['bot']:raise ValueError(r['caseId'])
            else:
                rec=base[r['bot']+'/long']['base']
                engine,settings,equity,orders=rec['engine'],rec['settings'],rec['equitySeries'],rec['sessionDecisions']
            entry=next(o for o in orders if o.get('orderId')==r['orderId'])
            if entry['cutoff']!=r['cutoff']:raise ValueError(f"Order cutoff mismatch {r['caseId']}")
            prior=next((v['equity'] for v in reversed(equity) if v['session']<r['entrySession']),starting)
            cases[r['caseId']]=dict(id=r['caseId'],symbol=s,bot=r['bot'],ordinal=int(r['ordinal']),
                cutoff=r['cutoff'],origin=r['cutoff'][:10],entry=r['entrySession'],capital=prior,engine=engine,
                settings=settings,selected=True,nativeEntryPrice=None,nativeShares=None,nativeLastExit=None,realized=None)
    return cases


def build_inputs(allrows,selected):
    from compare_saved_paths import load_paths,fitness
    from scenario_paths import aggregate,FIELDS
    result={};counts=defaultdict(int)
    selected_keys={(r['symbol'],r['cutoff'][:10]) for r in selected}
    for symbol in ('SPY','GLD','USO'):
        bars,paths,_=load_paths(symbol,future_target_calendar=True)
        session_index={r['session']:i for i,r in enumerate(bars)};score=fitness(bars,paths)
        errors=recent_lead_errors(bars,paths) if METHOD=='calibrated_recency' else {}
        for cutoff in sorted({r['cutoff'][:10] for r in allrows if r['symbol']==symbol}):
            i=session_index[cutoff];mark=bars[i]['close'];published={}
            reliability=lead_weights(errors,i)
            for h in range(1,8):
                d=i+h;pieces=[]
                for age in range(8-h):
                    path=paths.get(i-age,{})
                    if d not in path:continue
                    lead,_,c=path[d]
                    old=mark if age==0 else path.get(i,(None,None,None))[1]
                    if c is None or (MODE=='rebased' and not old):continue
                    pieces.append({**{k:c[k] for k in FIELDS},'age':age,'fitness':score(lead,i),
                                   'factor':mark/old if old else None,'reliability':reliability.get(lead,1.)})
                value=aggregate(pieces,MODE,METHOD)
                if value['status']!='available':continue
                published[h]=dict(**{k:value[k] for k in FIELDS},timestamp=bars[d]['timestamp'],session=bars[d]['session'],
                                   availableAfter=bars[d]['availableAfter'],contributors=value['contributors'])
            counts[symbol,cutoff]=len(published) if 1 in published else 0
            if (symbol,cutoff) in selected_keys:result[symbol+'/'+cutoff]=published
    write(HERE/'scenario-inputs.json',dict(cases=recover_settings(selected),paths=result))
    return counts


def initialize(directory,mode,method):
    global HERE, MODE, METHOD
    HERE,MODE,METHOD=directory,mode,method
    import native_scenarios as engine
    psutil.Process().cpu_affinity([0,1,2,3])
    blind=json.loads((HERE/'scenario-inputs.json').read_bytes())
    engine.HERE=HERE
    engine.HORIZONS=tuple(range(1,8))
    engine.BARS={s:json.loads((YEAR/'market'/f'{s}-daily.json').read_bytes())['rows'] for s in ('SPY','GLD','USO')}
    engine.CASES=blind['cases']
    engine.PATHS={}
    for k,data in blind['paths'].items():
        sym,date=k.split('/')
        engine.PATHS[sym,date,MODE,METHOD]={int(h):v for h,v in data.items()}


def simulate(ident):
    import native_scenarios as engine
    events=engine.scenario((ident,MODE,METHOD))
    write(HERE/'frozen-events'/(ident.replace('/','--')+'.json'),events)
    return events


def main():
    psutil.Process().cpu_affinity([0,1,2,3])
    (HERE/'frozen-events').mkdir(exist_ok=True)
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest()!=PIN:raise ValueError('Pinned universe changed')
    with SOURCE.open(encoding='utf-8-sig') as f:allrows=list(csv.DictReader(f))
    assert len(allrows)==618
    cohorts={str(int(f*100)):select(allrows,f) for f in (.1,.2,1.)}
    selected=cohorts['20'][0]
    write_rows(HERE/'selection.csv',selected)
    began=time.time()
    state=dict(pid=os.getpid(),phase='preparing saved inputs',simulationWorkers=3,expected=len(selected),completed=0,
               startedAt=dt.datetime.now(dt.timezone.utc).isoformat(),priorPopulationSHA256=PIN)
    write(HERE/'progress.json',state)
    coverage=build_inputs(allrows,selected)
    scope={}
    for name,(rows,groups) in cohorts.items():
        scope[name]=dict(n=len(rows),strata=groups,uniqueBotCutoffs=len({(r['symbol'],r['bot'],r['cutoff']) for r in rows}),
            uniqueTickerCutoffs=len({(r['symbol'],r['cutoff']) for r in rows}),
            executableFirstCandle=sum(bool(coverage[r['symbol'],r['cutoff'][:10]]) for r in rows))
    old=list((STUDY/'forward-bots/simulation-receipts').glob('*.json.gz'))
    interval=max(p.stat().st_mtime for p in old)-min(p.stat().st_mtime for p in old)
    for v in scope.values():v['estimatedComparableSeconds']=round(interval*v['executableFirstCandle']/len(old))
    write(HERE/'scope.json',dict(sets=scope,pastJobs=len(old),pastElapsedSeconds=interval,mode=MODE,method=METHOD,
        selection='Ceiling within each ticker and outcome sign, efficiency ties by stable caseId. Ranked by fees-paid net P&L / actual calendar capital-days.',
        path='Target-aligned saved OHLCV. Calibrated recency weights use 1/(1+age), inverse prior-resolved-seven lead MAE with a 10bp stabilizer, and pooled-lead median shrinkage for fewer than seven outcomes. Forecasts are rebased in rebased mode. No forecast outcomes are supplied to the bot.'))
    events=[];errors=[]
    def update(phase):
        state.update(phase=phase,completed=len({e['id'] for e in events}),errors=errors,
                     elapsedSeconds=round(time.time()-began,2),updatedAt=dt.datetime.now(dt.timezone.utc).isoformat())
        write(HERE/'progress.json',state)
    pending=[]
    for r in selected:
        fp=HERE/'frozen-events'/(r['caseId'].replace('/','--')+'.json')
        if fp.exists():events.extend(json.loads(fp.read_bytes()))
        else:pending.append(r['caseId'])
    update('running native scenarios')
    with ProcessPoolExecutor(max_workers=3,initializer=initialize,initargs=(HERE,MODE,METHOD)) as pool:
        jobs={pool.submit(simulate,ident):ident for ident in pending}
        for f in as_completed(jobs):
            try:events.extend(f.result())
            except Exception:
                ident=jobs[f];errors.append(dict(case=ident,error=traceback.format_exc()))
                events.extend(dict(id=ident,horizon=h,gate='abstain_execution_error') for h in range(1,8))
            update('running native scenarios')
    # Unblind only after the native scenario decisions have been finalized.
    by_id={r['caseId']:r for r in selected}
    for e in events:
        r=by_id[e['id']]
        e.update(realized=float(r['pnlAfterFees']),actualHoldingSessions=int(r['horizonSessions']),
                 actualCapitalDays=float(r['capitalDays']),actualFees=float(r['fees']),symbol=r['symbol'],bot=r['bot'])
    write_rows(HERE/'outcomes.csv',events)
    from score_scenarios import summarize
    psutil.Process().cpu_affinity([0,1,2,3])
    summary=[]
    for label in ['entry_H1','fixed_H3','fixed_H5','fixed_H7','actual_holding_horizon_retrospective']:
        expected={'entry_H1':1,'fixed_H3':3,'fixed_H5':5,'fixed_H7':7}.get(label)
        for sym in ('SPY','GLD','USO','Pooled'):
            group=[e for e in events if (sym=='Pooled' or e['symbol']==sym) and e['horizon']==(expected or e['actualHoldingSessions'])]
            scored=summarize(group)
            baseline=sum(e['realized'] for e in group)
            reasons=dict(Counter(e['gate'] for e in group))
            summary.append(dict(view=label,symbol=sym,selected=len(group),originalNativeNet=baseline,
                    retainedNetIfAbstentionsFollowNative=baseline+scored['netChange'],gates=json.dumps(reasons),**scored))
    write_rows(HERE/'summary.csv',summary)
    update('finished with execution errors' if errors else 'completed')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--compare-methods',action='store_true')
    args=parser.parse_args()
    if args.compare_methods:
        home=HERE
        for arm,(MODE,METHOD) in ARMS.items():
            HERE=home/'construction-methods'/arm
            HERE.mkdir(parents=True,exist_ok=True)
            print(f'{arm}: {MODE} {METHOD}',flush=True)
            main()
    else:
        main()
