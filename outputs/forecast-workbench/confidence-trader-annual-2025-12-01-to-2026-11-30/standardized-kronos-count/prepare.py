# Entity: Trading
# Relationship: Reconstructs causal single-factor Count inputs and measures saved Kronos correctness conditional on agreement.

import csv
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import fsum
from pathlib import Path
import sys

import numpy as np


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOURCE = ROOT / 'profit16-quantile-free-fitness'


def module(name, path):
    spec = spec_from_file_location(name, path)
    instance = module_from_spec(spec)
    sys.modules[name] = instance
    spec.loader.exec_module(instance)
    return instance


historical = module('named_profit16_fitness_support', SOURCE / 'run.py')
replay = historical.replay
from app.python_models.frogtrader_agreement import sign
from fitness import DirectionalFitness
from research_evidence import iso


MARKETS = historical.MARKETS
KRONOS = 'kronos-mini.ohlc'
FITS = ('off', '7')
ARMS = tuple(f'{fitness}-{method}' for fitness in FITS for method in ('A', 'B', 'C'))


def save_csv(path, rows):
    if not rows:
        return
    with (HERE / path).open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def origin_correctness(ticker, bars):
    prices = {iso(bar['timestamp']): bar for bar in bars}
    result = {}
    with (ROOT/'forecasts'/f'{ticker}-{KRONOS}.jsonl').open(encoding='utf-8') as stream:
        for row in map(json.loads, stream):
            if row['status'] != 'complete':
                continue
            origin = row['history'][-1]['close']
            correctness = {}
            for lead, step in enumerate(row['native'].get('countPath', ()), 1):
                actual = prices.get(iso(step['target']))
                if step['close'] is not None and actual and iso(actual['availableAfter']) == iso(step['availableAfter']):
                    correctness[lead] = sign(step['close']-origin)==sign(actual['close']-origin)
            at = iso(row['studyIssue'])
            if at in result:
                raise ValueError(f'Duplicate saved Kronos origin for {ticker}.')
            result[at] = correctness
    return result


def measured_archives():
    from optimization_runs import engine

    base = replay.read(SOURCE/'validated-inputs.json.gz')
    roster = list(base['retainedDirectional'])
    assert roster==list(historical.DIRECTIONAL) and len(roster)==16 and roster.count(KRONOS)==1
    assert tuple(base['volatility'])==historical.VOLATILITY
    bundle = {**base, 'studyId':'standardized-kronos-count', 'profiles':{}, 'controlArm':'off-B',
              'fitnessWindows':{arm:7 if arm.startswith('7') else None for arm in ARMS}}
    sessions = set(base['sessions'])
    observations, initialization = [], {}
    equality = {}
    for ticker in MARKETS:
        engine.ticker_setup(ticker,write_cache=False)
        file = ROOT/'research-evidence'/f'{ticker}.json.gz'
        source = replay.read(file)
        fit = DirectionalFitness(source, roster, base['sessions'][0], base['policy'])
        first_origin = fit.first
        origin_scores = origin_correctness(ticker, engine.BARS)
        step_scores = {lead:{r[2]:r[1] for r in source['grades'].get(f'{KRONOS}@{lead}',())}
                       for lead in range(1,8)}
        rows = {arm:{} for arm in ARMS}
        for at,event in sorted(source['events'].items()):
            target = source['targets'].get(at)
            if target not in sessions:
                continue
            stored = {field:engine.RAW.get(at,{}).get(field) for field in ('raw','norm','varRatio')}
            weights = fit.observe(at)
            kronos = event['votes'].get(KRONOS,{})
            available = {model: event['votes'].get(model,{}).get('1') for model in roster}
            immediate_count = sum(value is not None for value in available.values())
            for window in FITS:
                raw = window == 'off'
                current = {model: 1. if raw else weights[model] or 0. for model in roster}
                external = fsum(v*current[model] for model,v in available.items()
                                if model!=KRONOS and v is not None)
                first = kronos.get('1')
                agreement = sign(external) * (first or 0)
                supported = any(value is not None and (raw or weights[m] is not None)
                                for m,value in available.items() if m != KRONOS)
                group = {1:'agree',-1:'disagree',0:'neutral'}[agreement] if first is not None and supported else 'unavailable'
                immediate = [v*current[model] for model,v in available.items() if v is not None]
                later = [vote*current[KRONOS]*2.**(1-int(lead)) for lead,vote in kronos.items() if lead!='1']
                d = fsum(immediate) if immediate else None
                shared=dict(d=d,n=immediate_count,**stored)
                for method in ('A','B','C'):
                    terms = immediate + later if (method=='B' or method=='C' and agreement==1) else immediate
                    rows[f'{window}-{method}'][at] = {**shared, 's':fsum(terms) if terms else None}
                for lead in range(1,8):
                    observations.append(dict(ticker=ticker,fitness=window,session=target,origin=at,lead=lead,
                                             kronosImmediate=first,ensembleCount=external,
                                             agreement=group,
                                             stepCorrect=step_scores[lead].get(at),
                                             originCorrect=origin_scores.get(at,{}).get(lead)))
        assert all(len(count)==len(sessions) for count in rows.values())
        assert len(origin_scores) == len(sessions)
        equality[ticker] = (rows['off-B'] == base['profiles'][ticker]['count']['fixed'])
        bundle['profiles'][ticker] = dict(count=rows,evidenceSha256=replay.digest(file))
        initialization[ticker] = dict(targets=fit.targets,initialDecision=first_origin,
                                     savedAnswers=fit.seed_available,firstSevenResolvedAt=fit.ready_at)
        print(ticker, 'shared seed answers',sum(fit.seed_available.values()),'of 112',
              'exact prior OFF-B inputs',equality[ticker],flush=True)
    bundle['equivalentBaseline'] = equality
    return bundle, observations, initialization


def stat_rows(rows):
    rng = np.random.default_rng(443)
    numbers = []
    for window in FITS:
        for ticker in (*MARKETS,'ALL'):
            chosen = [r for r in rows if r['fitness']==window and (ticker=='ALL' or r['ticker']==ticker)]
            days = sorted({r['session'] for r in chosen})
            index = {day:i for i,day in enumerate(days)}
            blocks = (len(days)+6)//7
            starts = rng.integers(0,len(days),size=(2000,blocks,1))
            switches = ((starts+np.arange(7))%len(days)).reshape(2000,-1)[:,:len(days)]
            groups = ('all','agree','disagree','neutral','unavailable')
            for basis in ('stepCorrect','originCorrect'):
                for lead in range(1,8):
                    block = np.zeros((len(days),len(groups),2),dtype=int)
                    for r in chosen:
                        if r['lead']!=lead or r[basis] is None:
                            continue
                        i = index[r['session']]
                        block[i,0] += (int(r[basis]),1)
                        block[i,groups.index(r['agreement'])] += (int(r[basis]),1)
                    total = block.sum(axis=0)
                    draws = block[switches].sum(axis=1)
                    rates = np.divide(draws[:,:,0],draws[:,:,1],out=np.full(draws.shape[:2],np.nan),where=draws[:,:,1]>0)
                    info = dict(ticker=ticker, fitness=window, lead=lead, correctness=basis)
                    for k,group in enumerate(groups):
                        a,n = map(int,total[k])
                        info.update({group+'N':n,group+'Correct':a,group+'Accuracy':a/n if n else None})
                    a,b = info['agreeAccuracy'],info['allAccuracy']
                    lift = rates[:,1]-rates[:,0]
                    ci = np.nanquantile(lift,[.025,.975]).tolist() if np.isfinite(lift).any() else [None,None]
                    info.update(agreeLift=a-b if a is not None and b is not None else None,
                                liftBlock95Low=ci[0],liftBlock95High=ci[1])
                    numbers.append(info)
    return numbers


def strength_rows(rows):
    output = []
    for window in FITS:
        for ticker in MARKETS:
            subset = [r for r in rows if r['fitness']==window and r['ticker']==ticker and r['agreement']=='agree']
            dollars = [abs(r['ensembleCount']) for r in subset if r['lead']==1]
            if not dollars:
                continue
            lower,upper = np.quantile(dollars,[1/3,2/3])
            for lead in range(1,8):
                bins = [[],[],[]]
                for r in subset:
                    if r['lead']==lead and r['stepCorrect'] is not None:
                        strength=abs(r['ensembleCount'])
                        bins[0 if strength<=lower else 1 if strength<=upper else 2].append(r['stepCorrect'])
                for name,values in zip(('lower','middle','upper'),bins,strict=True):
                    output.append(dict(ticker=ticker,fitness=window,lead=lead,strength=name,firstBoundary=float(lower),
                                       secondBoundary=float(upper),n=len(values),correct=sum(values),
                                       accuracy=sum(values)/len(values) if values else None))
    return output


def main():
    prefix = json.loads((HERE/'kronos-prefix.json').read_bytes())
    assert all(row['compatible'] for row in prefix['pairedOrigins'])
    assert (HERE/'volatility-audit.json').is_file()
    bundle, observations, initialization = measured_archives()
    save_csv('agreement-origins.csv',observations)
    save_csv('conditional-accuracy.csv',stat_rows(observations))
    save_csv('agreement-strength.csv',strength_rows(observations))
    (HERE/'initialization-audit.json').write_text(json.dumps(initialization,indent=2)+'\n',encoding='utf-8')
    replay.write(HERE/'validated-inputs.json.gz',bundle)


if __name__ == '__main__':
    main()
