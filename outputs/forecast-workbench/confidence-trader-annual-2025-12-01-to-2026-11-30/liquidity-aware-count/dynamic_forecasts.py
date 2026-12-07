# Entity: Trading
# Relationship: Compares saved next-close price warnings and Kronos path prefixes against the selected causal structural zones.

import argparse
from collections import Counter, defaultdict
import csv
import json
from math import fsum, isfinite, sqrt
import sys

from dynamic_zones import ANNUAL, HERE, MARKETS, write_csv
from zones import path_event

STANDARD=ANNUAL/'standardized-kronos-count'
sys.path.insert(0,str(STANDARD))
from prepare import KRONOS, replay, DirectionalFitness, iso

VARIANT='B25'
PRICE_TASKS=('return','sequence','ohlc')


def read_price(ticker,model,origins,valid_votes):
    with (ANNUAL/'forecasts'/f'{ticker}-{model}.jsonl').open(encoding='utf8') as stream:
        prices={}
        for row in map(json.loads,stream):
            if row['status']!='complete':
                continue
            origin=iso(row['studyIssue'])
            if origin not in origins or '1' not in valid_votes.get(origin,{}).get(model,{}):
                continue
            if row['task'] not in PRICE_TASKS:
                continue
            value=(row.get('normalized') or {}).get('predictedReturn')
            if value is None or not isfinite(value) or value<=-1:
                continue
            mark=row['history'][-1]['close']
            path=row['native'].get('countPath',[]) if model==KRONOS else ()
            if origin in prices:
                raise ValueError(f'Duplicate valid price origin {ticker} {model} {origin}.')
            prices[origin]=dict(mark=mark,close=mark*(1+value),path=[point['close'] for point in path],
                                target=iso(row['targetAvailability'][0]))
        return prices


def contact(closes,side,near):
    if not closes or any(point is None for point in closes):
        return None
    return any(side*(point-near)>=0 for point in closes)


def evaluate(ticker,zones,bundle,states,*,consensus=False):
    evidence=replay.read(ANNUAL/'research-evidence'/f'{ticker}.json.gz')
    votes={origin:r['votes'] for origin,r in evidence['events'].items()}
    roster=bundle['retainedDirectional']
    all_origins={row['origin'] for row in zones}
    by_model={model:read_price(ticker,model,all_origins,votes) for model in roster}
    fitness=DirectionalFitness(evidence,roster,bundle['sessions'][0],bundle['policy'])
    weights={at:fitness.observe(at) for at in sorted(all_origins)}
    daily={row['session']:row for row in replay.read(ANNUAL/'market'/f'{ticker}-daily.json')['rows']}
    for row in zones:
        stamp=row['origin']; mark=float(row['mark'])
        info=states[ticker,stamp]
        values={}
        for model,forecasts in by_model.items():
            record=forecasts.get(stamp)
            if record is None:
                continue
            if abs(mark-record['mark'])>.005 or record['target']!=daily[row['session']]['availableAfter']:
                raise ValueError(f'Price forecast timestamp or input mismatch: {ticker} {model} {stamp}.')
            values[model]=record
        side=int(row['side'])
        horizon=int(row['horizon'])
        low,high=float(row['low']),float(row['high'])
        near=low if side>0 else high
        flags=[(model,side*(r['close']-near)>=0) for model,r in values.items()]
        weight=fsum(weights[stamp][model] or 0. for model,_ in flags)
        selected=fsum(weights[stamp][model] or 0. for model,hit in flags if hit)
        if KRONOS in values:
            later=values[KRONOS]['path'][:horizon]
            actual_contact=contact(later,side,near) if len(later)==horizon else None
            kronos_event,_=path_event(later,dict(low=low,high=high),side,float(row['atr'])) if len(later)==horizon else (None,None)
        else:
            actual_contact,kronos_event=None,None
        result=dict(ticker=ticker,origin=stamp,session=row['session'],side=side,horizon=horizon,
                   mark=mark,zoneLower=low,zoneUpper=high,variant=VARIANT,
                   weightShare=selected/weight if weight else None,priceModels=len(flags),
                   priceContact=[model for model,hit in flags if hit],
                   weightedWarning=selected>.5*weight if weight else None,
                   unweightedWarning=sum(hit for _,hit in flags)>.5*len(flags) if flags else None,
                   kronosContact=actual_contact,kronosEvent=kronos_event,
                   kronosAgreed=info['agreement']=='agree',actual=row['actual'] or None,
                   adverse=row['adverseAfterContact'] or None)
        if consensus:
            eligible={model:(r['path'][0] if model==KRONOS and r['path'] else r['close'])
                      for model,r in values.items()}
            eligible={model:price for model,price in eligible.items()
                      if price is not None and isfinite(price) and price>0}
            total=fsum(weights[stamp][model] or 0. for model in eligible)
            weighted=fsum(price*(weights[stamp][model] or 0.) for model,price in eligible.items())/total if total else None
            unweighted=fsum(eligible.values())/len(eligible) if eligible else None
            result.update(weightedPrice=weighted,unweightedPrice=unweighted,actualNextClose=daily[row['session']]['close'],
                          eligibleModels='|'.join(eligible),
                          weightedPriceWarning=side*(weighted-near)>=0 if weighted is not None else None,
                          unweightedPriceWarning=side*(unweighted-near)>=0 if unweighted is not None else None,
                          observedPreZone=side*(mark-near)>=-.25*float(row['atr']))
        yield result


def grade(rows):
    groups=defaultdict(list)
    for row in rows:
        for ticker in (row['ticker'],'ALL'):
            groups[ticker,row['horizon']].append(row)
    for (ticker,horizon),group in sorted(groups.items()):
        common=[r for r in group if r['actual'] is not None and r['weightedWarning'] is not None and r['kronosContact'] is not None]
        for name in ('weightedWarning','unweightedWarning','kronosContact','kronos gated'):
            for event in ('contact','rejection','continuation','adverse'):
                def observed(r):
                    if event=='contact': return r['actual']!='noContact'
                    if event=='adverse': return r['adverse']=='True'
                    return r['actual']==event
                true=sum(observed(r) for r in common)
                alerts=[r for r in common if (r['kronosAgreed'] and r['kronosContact'] if name=='kronos gated' else r[name])]
                hits=sum(observed(r) for r in alerts)
                yield dict(ticker=ticker,horizon=horizon,warning=name,event=event,resolved=len(common),
                           actual=true,alerts=len(alerts),correct=hits,
                           precision=hits/len(alerts) if alerts else None,recall=hits/true if true else None)


def consensus_scores(rows):
    groups=defaultdict(list)
    for row in rows:
        if row['weightedPrice'] is not None and row['unweightedPrice'] is not None:
            for ticker in (row['ticker'],'ALL'):
                groups[ticker].append(row)
    for ticker,group in sorted(groups.items()):
        by_origin={(r['ticker'],r['origin']):r for r in group}
        for method in ('weighted','unweighted'):
            errors=[r[f'{method}Price']-r['actualNextClose'] for r in by_origin.values()]
            warned=[r for r in group if r[f'{method}PriceWarning']]
            hits=sum(r['actual']!='noContact' for r in warned)
            contacts=sum(r['actual']!='noContact' for r in group)
            yield dict(ticker=ticker,method=method,priceOrigins=len(errors),sideObservations=len(group),
                       mae=fsum(abs(e) for e in errors)/len(errors),
                       rmse=sqrt(fsum(e**2 for e in errors)/len(errors)),
                       alerts=len(warned),correct=hits,contacts=contacts,precision=hits/len(warned) if warned else None,
                       recall=hits/contacts if contacts else None)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--consolidated',action='store_true')
    args=parser.parse_args()
    bundle=replay.read(STANDARD/'validated-inputs.json.gz')
    with (STANDARD/'agreement-origins.csv').open(encoding='utf-8-sig') as stream:
        states={(r['ticker'],r['origin']):r for r in csv.DictReader(stream) if r['fitness']=='7' and r['lead']=='1'}
    zone_file='consolidated-zone-origins.csv' if args.consolidated else 'dynamic-zone-origins.csv'
    with (HERE/zone_file).open(encoding='utf8') as stream:
        zones=[r for r in csv.DictReader(stream) if r['variant']==VARIANT and
               (not args.consolidated or r['horizon']=='1')]
    rows=[row for ticker in MARKETS for row in evaluate(
        ticker,[z for z in zones if z['ticker']==ticker],bundle,states,consensus=args.consolidated)]
    if args.consolidated:
        write_csv('consolidated-price-origins.csv',rows)
        write_csv('consolidated-price-accuracy.csv',list(consensus_scores(rows)))
        models=Counter((row['ticker'],model) for row in
                       {(r['ticker'],r['origin']):r for r in rows}.values()
                       for model in row['eligibleModels'].split('|') if model)
        write_csv('consolidated-price-models.csv',[dict(ticker=ticker,model=model,origins=n)
                  for (ticker,model),n in sorted(models.items())])
        return
    assert {r['horizon'] for r in rows}=={1,2,3}
    write_csv('dynamic-forecast-origins.csv',rows)
    write_csv('dynamic-forecast-accuracy.csv',list(grade(rows)))
    print(len(rows),'forecast and dynamic-zone evidence rows',flush=True)


if __name__=='__main__':
    main()
