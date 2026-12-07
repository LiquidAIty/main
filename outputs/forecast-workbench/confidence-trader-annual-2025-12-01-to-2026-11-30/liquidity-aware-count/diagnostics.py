# Entity: Trading
# Relationship: Grades saved volatility votes and relates decision-time zone distance to the baseline Count fills.

from collections import Counter, defaultdict
from math import fsum, sqrt

from run import ANNUAL, BASE, INPUTS, MARKETS, count_lots, read_zones, replay, series, write_csv


def volatility_grade():
    models = ('garch.variance','gjr.variance')
    bundle = replay.read(INPUTS)
    sessions = set(bundle['sessions'])
    rows=[]
    for ticker in MARKETS:
        data = replay.read(ANNUAL/'research-evidence'/f'{ticker}.json.gz')
        observed = {model:{origin:correct for _,correct,origin in data['grades'][f'{model}@change']}
                    for model in models}
        for origin,session in data['targets'].items():
            if session not in sessions:
                continue
            signal = data['events'].get(origin,{}).get('risk',{})
            for model in models:
                row = signal.get(model,{})
                rows.append(dict(ticker=ticker,origin=origin,session=session,model=model,
                                 forecastVariance=row.get('forecast'),displayReferenceVariance=row.get('reference'),
                                 rollingVarianceChangeVote=row.get('change'),grade=observed[model].get(origin)))
    write_csv('volatility-vote-grades.csv',rows)
    groups=defaultdict(list)
    for row in rows:
        for ticker in (row['ticker'],'ALL'):
            groups[ticker,row['model']].append(row)
    for (ticker,model),group in sorted(groups.items()):
        resolved=[r for r in group if r['grade'] is not None]
        print(ticker,model,'rolling variance correct',sum(r['grade'] for r in resolved),'/',len(resolved))
    by_origin=defaultdict(list)
    for row in rows:
        by_origin[row['ticker'],row['origin']].append(row)
    recordings=[]
    for ticker in MARKETS:
        groups=Counter()
        for (symbol,_),group in by_origin.items():
            if symbol!=ticker:
                continue
            votes=[row['rollingVarianceChangeVote'] for row in group]
            groups['evaluatedOrigins']+=1
            groups['bothContraction']+=votes==[1,1]
            groups['bothExpansion']+=votes==[-1,-1]
            groups['atLeastOneExpansion']+=-1 in votes
            groups['missing']+=None in votes
            if None not in votes and votes==[1,1] and all(r['grade'] is not None for r in group):
                groups['resolvedBothContraction']+=1
                groups['bothContractionCorrect']+=all(r['grade'] for r in group)
        recordings.append(dict(ticker=ticker,**groups))
    write_csv('volatility-agreement.csv',recordings)


def distance_grade():
    bundle=replay.read(INPUTS)
    records=read_zones()
    inputs=defaultdict(dict)
    for ticker in MARKETS:
        archive=replay.read(ANNUAL/'research-evidence'/f'{ticker}.json.gz')
        for (origin,side,family,horizon),row in records[ticker].items():
            if family!='structure' or horizon!=2 or not row['distanceATR']:
                continue
            risk=archive['events'].get(origin,{}).get('risk',{})
            variances=[risk.get(model,{}).get('forecast') for model in ('garch.variance','gjr.variance')]
            if all(value is not None and value>0 for value in variances):
                sigma=float(row['mark'])*sqrt(fsum(variances)/2)
                inputs[ticker,side][row['session']]=(origin,float(row['distanceATR'])*float(row['atr'])/sigma)
    final_marks={ticker:replay.read(ANNUAL/'market'/f'{ticker}-daily.json')['rows'][-1]['close']
                 for ticker in MARKETS}
    results=[]
    for case in bundle['cases']:
        ticker=case['ticker']
        path=series(case,BASE)
        if not replay.eligible(case) or not case['fills'] or not path.exists():
            continue
        saved=replay.read(path)
        for trade in [*saved['positions'],*([saved['openPosition']] if saved['openPosition'] else [])]:
            side=1 if trade['open']['side']=='buy' else -1
            for lot in count_lots(trade,set(saved['countAddOrderIds']),final_marks[ticker]):
                features=inputs[ticker,side].get(lot['session'])
                if features is None:
                    continue
                origin,ratio=features
                results.append(dict(ticker=ticker,bot=case['bot'],entry=trade['open']['session'],
                                    origin=origin,distanceVol=ratio,**lot))
    write_csv('saved-count-fill-distance.csv',results)
    groups=defaultdict(list)
    for row in results:
        ratio=row['distanceVol']
        band='<1' if ratio<1 else '1–2' if ratio<2 else '≥2'
        groups[row['ticker'],band].append(row)
        groups['ALL',band].append(row)
    summary=[]
    for (ticker,band),rows in sorted(groups.items()):
        per_origin=defaultdict(list)
        for row in rows:
            per_origin[row['ticker'],row['origin']].append(row['pnl'])
        summary.append(dict(ticker=ticker,distanceBand=band,fillCount=len(rows),origins=len(per_origin),
                            losingFills=sum(r['pnl']<0 for r in rows),
                            losingOrigins=sum(fsum(lots)<0 for lots in per_origin.values()),
                            lotNet=fsum(r['pnl'] for r in rows)))
    write_csv('saved-count-fill-distance-summary.csv',summary)


if __name__=='__main__':
    volatility_grade()
    distance_grade()
