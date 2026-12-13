# Entity: Trading
# Relationship: Scores the preregistered SPY H10 versus H45 experiment against native executions of each forecast length using a shared target-date design.

import csv
import gzip
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from compare_saved_paths import OUT,REPO,compare,finite,iso,metrics,save_csv,valid_candle
from recent_error import evaluate,write_results

EXPERIMENT=REPO/'outputs/reports/kronos-horizon-research-2026-12-10/matched'


def grade():
    protocol=json.loads((EXPERIMENT/'preregistration.json').read_bytes())
    symbol=protocol['symbol']; market=Path(protocol['market']).read_bytes()
    if hashlib.sha256(market).hexdigest()!=protocol['marketSHA256']:
        raise ValueError('Preregistered SPY market source changed.')
    bars=json.loads(market)['rows'];idx={b['session']:i for i,b in enumerate(bars)}
    decisions=set(protocol['decisions'])
    allrows=[];allmembers=[];signals=[];allerr=[];errdiag=[];gaps=[]
    for horizon in (10,45):
        paths={}
        for origin in protocol[f'h{horizon}Origins']:
            file=EXPERIMENT/f'H{horizon}'/f'{origin}.json.gz'
            with gzip.open(file,'rt',encoding='utf-8') as stream:r=json.load(stream)
            if r['originSession']!=origin or r['symbol']!=symbol or r['horizon']!=horizon:
                raise ValueError(f'Incompatible origin {file}')
            i=idx[origin]
            if iso(r['cutoff'])!=iso(bars[i]['availableAfter']):
                raise ValueError(f'Wrong market cutoff {file}')
            steps={}
            for h,t in enumerate(r['targets'],1):
                d=idx.get(t['session'])
                if d!=i+h or h>horizon or iso(t['timestamp'])!=iso(bars[d]['timestamp']):
                    raise ValueError(f'Wrong target date {file} lead {h}')
                px=t.get('countClose')
                if finite(px) and px>0 and t.get('validSamples',0)>0:
                    steps[d]=(h,px,t if valid_candle(t) else None)
            paths[i]=steps
            gaps.append(dict(horizon=horizon,origin=origin,expectedTargets=horizon,
                             countCloseAvailable=len(steps),validOHLC=sum(v[2] is not None for v in steps.values())))
        rows,events,members=compare(symbol,inputs=(bars,paths,{'expectedOrigins':len(paths)}),decision_sessions=decisions)
        for group in (rows,events,members):
            for r in group:r['generationHorizon']=horizon
        values,audits=evaluate(symbol,bars,paths,rows,members)
        for group in (values,audits):
            for r in group:r['generationHorizon']=horizon
        allrows.extend(rows);signals.extend(events);allmembers.extend(members);allerr.extend(values);errdiag.extend(audits)
    out=EXPERIMENT/'scoring';out.mkdir(exist_ok=True)
    save_csv(out/'coverage.csv',gaps);save_csv(out/'constituents.csv.gz',allmembers);save_csv(out/'signals.csv.gz',signals)
    save_csv(out/'all-target-scores.csv.gz',allrows);save_csv(out/'error-weight-target-scores.csv.gz',allerr)
    save_csv(out/'observed-miss-diagnostics.csv.gz',errdiag)
    grades=allrows+allerr
    groups=defaultdict(list)
    for r in grades:groups[r['generationHorizon'],r['horizon'],r['mode'],r['method']].append(r)
    summaries=[]
    for (gen,h,mode,method),data in groups.items():
        summaries.append(dict(generationHorizon=gen,lead=h,mode=mode,method=method,**metrics(data)))
    save_csv(out/'quality-by-generation-and-lead.csv',summaries)
    # Matched target set per method. One vote per target date when aggregating overlapping decisions.
    point=lambda r:(r['cutoff'],r['target'])
    bycell=defaultdict(dict)
    for r in grades:bycell[r['generationHorizon'],r['mode'],r['method']][point(r)]=r
    comparisons=[]
    for (gen,mode,method),observed in bycell.items():
        for base_gen,base_mode,base_method in [(gen,'raw','latest'),(gen,'raw','no_change'),(10,mode,method)]:
            if (gen,mode,method)==(base_gen,base_mode,base_method):continue
            baseline=bycell[base_gen,base_mode,base_method]
            for band in ('1–10','11–45','all'):
                chosen=[r for key,r in observed.items() if key in baseline and (band=='all' or
                        (band=='1–10')==(r['horizon']<=10))]
                if not chosen:continue
                deltas=defaultdict(list)
                for r in chosen:
                    ref=baseline[point(r)]
                    deltas[r['target']].append((r['returnAbsErrorBps']-ref['returnAbsErrorBps'],
                                                int(r['directionHit'])-int(ref['directionHit'])))
                errors=[mean(p[0] for p in d) for d in deltas.values()]
                hits=[mean(p[1] for p in d) for d in deltas.values()]
                comparisons.append(dict(generationHorizon=gen,mode=mode,method=method,baselineHorizon=base_gen,
                    baselineMode=base_mode,baselineMethod=base_method,band=band,n=len(chosen),
                    decisionCloses=len({r['cutoff'] for r in chosen}),distinctTargetDates=len(deltas),
                    targetDatesLowerError=sum(e<0 for e in errors),targetDatesHigherError=sum(e>0 for e in errors),
                    targetDateEqualWeightedDeltaErrorBps=mean(errors),targetDateEqualWeightedDirectionDeltaPp=100*mean(hits),
                    **{k:v for k,v in metrics(chosen).items() if k not in ('n','targetDates')}))
    save_csv(out/'matched-method-comparisons.csv',comparisons)
    print('Matched scores written',out,len(gaps),'origins',len(decisions),'decision closes',flush=True)


if __name__=='__main__':grade()
