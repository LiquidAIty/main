# Entity: Trading
# Relationship: Compares saved group votes and single forecasts on matched realized targets and audits downside warnings.

from collections import Counter, defaultdict
from itertools import combinations
from math import fsum

from model_audit import COMPONENTS, SCOPE, at, load, ratio, write
from replay_study import CALIBRATION


def sign(value):
    return int(value>0)-int(value<0)


def market(ticker):
    bars = load(f'market/{ticker}-daily.json')['rows']
    selected = set(SCOPE['scoredSessions'])
    steps = {}
    for i,(previous,actual) in enumerate(zip(bars,bars[1:])):
        if actual['session'] not in selected:
            continue
        change = actual['close']-previous['close']
        completed = [
            max(bars[j]['high']-bars[j]['low'],abs(bars[j]['high']-bars[j-1]['close']),
                abs(bars[j]['low']-bars[j-1]['close']))
            for j in range(i-19,i+1)
        ]
        steps[at(previous['availableAfter'])] = (actual['session'],sign(change),change<=-fsum(completed)/20)
    return steps


def assess(rows, vote):
    down = sum(r['truth']<0 for r in rows)
    alerted = [r for r in rows if vote(r)<0]
    correct = sum(vote(r)==r['truth'] for r in rows)
    return dict(n=len(rows),correct=correct,accuracy=ratio(correct,len(rows)),negativeCalls=len(alerted),
        negativePrecision=ratio(sum(r['truth']<0 for r in alerted),len(alerted)),
        negativeRecall=ratio(sum(r['truth']<0 for r in alerted),down),negativeFrequency=ratio(down,len(rows)),
        adverseRecall=ratio(sum(r['severe'] for r in alerted),sum(r['severe'] for r in rows)),
        adversePrecision=ratio(sum(r['severe'] for r in alerted),len(alerted)))


def main():
    rosters={
        'Price paths and returns':[m for m in SCOPE['models'] if COMPONENTS[m].task in ('sequence','ohlc','return')],
        'Quantiles':[m for m in SCOPE['models'] if COMPONENTS[m].task=='quantiles'],
        'Direct direction':[m for m in SCOPE['models'] if COMPONENTS[m].task in ('direction','direction_sequence')],
        'Reversal':[m for m in SCOPE['models'] if COMPONENTS[m].task=='reversal'],
        'Volatility':SCOPE['volatilityModels'],
    }
    assert sum(len(v) for k,v in rosters.items() if k!='Volatility')==25
    group_rows=defaultdict(list)
    agreement=defaultdict(Counter)
    count=defaultdict(Counter)
    downside=[]
    for ticker in SCOPE['symbols']:
        steps=market(ticker)
        directional=load(f'{ticker}-251-session-results.json')
        counts={at(t):g for t,g in directional['counts'].items()}
        risk={at(t):g for t,g in load(f'{ticker}-volatility-count-active-ledger.json')['rows'].items()}
        gjr='gjr.variance'
        for at_,(session,price_direction,severe) in steps.items():
            immediate={r['component']:(r['vote'],r['fitFactor']) for r in counts.get(at_,{}).get('votes',[])}
            variance=risk[at_]['models']
            risk_votes={m:(v['forecastVote'],v['fit']['fitFactor']) for m,v in variance.items() if v['status']=='complete'}
            for group, models in rosters.items():
                eligible = risk_votes if group=='Volatility' else immediate
                available = {m:eligible[m][0] for m in models if m in eligible}
                measured = {m:v for m,v in available.items() if eligible[m][1] is not None}
                stats=agreement[ticker,group]
                stats['origins']+=1
                stats['anySignal']+=bool(available)
                stats['anyMeasured']+=bool(measured)
                stats['votingModelSlots']+=len(measured)
                for (first,v1),(second,v2) in combinations(sorted(measured.items()),2):
                    p=count[ticker,group,first,second]
                    p['n']+=1
                    p['same']+=v1==v2
                    p['sameSigned']+=v1==v2 and v1!=0
                    p['opposite']+=v1*v2<0
                if len(measured)!=len(models):
                    continue
                stats['fullyMeasured']+=1
                stats['unanimous']+=len(set(measured.values()))==1
                stats['unanimousAction']+=len(set(measured.values()))==1 and bool(next(iter(measured.values())))
                stats['unanimousNeutral']+=not any(measured.values())
                stats['agreeingMajority']+=max(Counter(measured.values()).values())>len(models)/2
                weighted=fsum(v*eligible[m][1] for m,v in measured.items())
                if group=='Reversal':
                    continue
                if group=='Volatility':
                    # On this shared scale, GJR and Markov target squared log-return.
                    # GARCH's original reported-fit grade uses its own demeaned target.
                    truth = variance[gjr]['realizedVote']
                    saved_count = risk[at_]['volatilityCount']
                    if truth is None or saved_count is None:
                        continue
                    if not (variance['markov.variance']['realizedVote']==truth and
                            sign(saved_count)==sign(weighted)):
                        raise ValueError('Saved volatility consensus or common target did not reconcile.')
                else:
                    truth = price_direction
                group_rows[ticker,group].append(dict(session=session,truth=truth,severe=severe if group!='Volatility' else False,
                    votes=measured,weighted=sign(weighted),closeDirection=price_direction))
    rows, comparisons = [], []
    for group, roster in rosters.items():
        for ticker in [*SCOPE['symbols'],'Pooled']:
            source_symbols=SCOPE['symbols'] if ticker=='Pooled' else [ticker]
            matched=[r for symbol in source_symbols for r in group_rows[symbol,group]]
            counts=Counter()
            for symbol in source_symbols:
                counts.update(agreement[symbol,group])
            prefix=[r for r in matched if r['session']<=CALIBRATION]
            champion = min(roster,key=lambda m:(-sum(r['votes'][m]==r['truth'] for r in prefix),m)) if prefix else None
            rows.append(dict(ticker=ticker,group=group,models=len(roster),roster=roster,**dict(counts),chosen=champion))
            if champion is None:
                continue
            for period, slice_ in [('Full year',matched),('Through May 29',prefix),
                                   ('After May 29',[r for r in matched if r['session']>CALIBRATION])]:
                if not slice_:
                    continue
                for name,prediction in [('Weighted group',lambda r:r['weighted']),
                    *[(m,lambda r,m=m:r['votes'][m]) for m in roster],
                    ('Simple reference',lambda _:0 if group=='Volatility' else 1)]:
                    comparisons.append(dict(ticker=ticker,group=group,period=period,method=name,
                        singleChosenInPrefix=name==champion,**assess(slice_,prediction)))
                if group=='Volatility':
                    for v in (-1,0,1):
                        subset=[r for r in slice_ if r['weighted']==v]
                        downside.append(dict(ticker=ticker,period=period,volatilityVote=v,n=len(subset),
                            down=sum(r['closeDirection']<0 for r in subset),
                            downFrequency=ratio(sum(r['closeDirection']<0 for r in subset),len(subset))))
    pairs=[dict(ticker=t,group=g,first=a,second=b,**v) for (t,g,a,b),v in sorted(count.items())]
    write('group-agreement.json',dict(agreement=rows,comparisons=comparisons,pairs=pairs,volatilityAndPrice=downside,
          definition='Agreement uses matched archived lead-1 votes and measured fitness. Group decisions use the sign of summed weighted votes. Price groups share exact next close-to-close sign. Volatility uses Markov/GJR shared variance classification. Rare reversal non-signals count as abstentions.',
          adverse='For a long, adverse close = loss from the previous close of at least one predecision 20-session mean true range. This is a forecast diagnostic only.'))
    for row in rows:
        if row['ticker']=='Pooled':
            print(row,flush=True)
    for row in comparisons:
        if row['ticker']=='Pooled' and (row['singleChosenInPrefix'] or row['method'] in ('Weighted group','Simple reference')):
            print(row,flush=True)


if __name__=='__main__':
    main()
