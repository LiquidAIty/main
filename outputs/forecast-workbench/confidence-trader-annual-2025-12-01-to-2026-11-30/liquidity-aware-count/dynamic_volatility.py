# Entity: Trading
# Relationship: Validates the two saved volatility forecasts on their native targets and documents candidate Count target multipliers.

from collections import defaultdict
from json import loads
from math import fsum, isclose, log, sqrt

from dynamic_zones import ANNUAL, HERE, MARKETS, observed_variance, write_csv

MODELS=('garch.variance','gjr.variance')


def qlike(target, estimate):
    return log(estimate)+target/estimate if target is not None and estimate is not None and estimate>0 else None


def regime(delta, threshold):
    return 1 if delta < -threshold else -1 if delta > threshold else 0


def audit(ticker):
    daily=loads((ANNUAL/'market'/f'{ticker}-daily.json').read_bytes())['rows']
    daily_at={r['availableAfter']:i for i,r in enumerate(daily)}
    hour=loads((HERE/f'{ticker}-hourly.json').read_bytes())['sessions']
    ledger=loads((ANNUAL/f'{ticker}-volatility-count-active-ledger.json').read_bytes())['rows']
    last_observed={}
    for origin,record in sorted(ledger.items()):
        index=daily_at[origin]
        prior, target=daily[index],daily[index+1]
        assert record['target']==target['session']
        inside,with_overnight=observed_variance(hour.get(target['session']),prior['close'])
        result=[]
        for model in MODELS:
            row=record['models'].get(model,{})
            base=dict(ticker=ticker,origin=origin,session=target['session'],model=model)
            if row.get('status')!='complete':
                result.append(dict(base,predicted=None,actual=None,realized=None,forecast=None,qlike=None,
                                   historicVote=None,persistenceVote=None,historicQlike=None,persistenceQlike=None,
                                   intradayVariance=inside,overnightInclusiveVariance=with_overnight,
                                   intradayQlike=None,overnightQlike=None,nativeTargetMatched=None,ratio=None))
                continue
            native_target='demeaned_squared_log_return' if model==MODELS[0] else 'squared_log_return'
            assert row['target']==native_target
            assert row['plannedResolution']==target['availableAfter']
            f, actual=row['forecast'],row.get('realized')
            mean=row['modelDetails'].get('meanPercentReturn',0.)/100
            expected=(log(target['close']/prior['close'])-mean)**2
            f_risk=row['forecastRisk']
            ref=f_risk['referenceVariance']
            next_var=f_risk['nextRollingVariance']
            first=f-20*(next_var-ref)
            historic=regime((ref-first)/20,f_risk['stableVarianceChange'])
            last=last_observed.get(model)
            persistence=regime((last-first)/20,f_risk['stableVarianceChange']) if last is not None else None
            result.append(dict(base,predicted=row['forecastVote'],actual=row.get('realizedVote'),
                               realized=actual,forecast=f,qlike=qlike(actual,f),historicVote=historic,
                               persistenceVote=persistence,historicQlike=qlike(actual,ref),
                               persistenceQlike=qlike(actual,last),intradayVariance=inside,
                               overnightInclusiveVariance=with_overnight,intradayQlike=qlike(inside,f),
                               overnightQlike=qlike(with_overnight,f),
                               nativeTargetMatched=isclose(expected,actual,rel_tol=1e-8,abs_tol=1e-12) if actual is not None else None,
                               ratio=sqrt(ref/next_var)))
            if actual is not None:
                assert target['availableAfter']>origin
                last_observed[model]=actual
        yield result


def agree(rows, key):
    values=[r[key] for r in rows]
    return values[0] if values[0] is not None and values[0]==values[1] else None


def grade(rows):
    groups=defaultdict(list)
    for r in rows:
        for ticker in (r['ticker'],'ALL'):
            groups[ticker,r['model']].append(r)
    for (ticker,model),group in sorted(groups.items()):
        for label,field,loss in (('forecast','predicted','qlike'),('rolling historical','historicVote','historicQlike'),
                                 ('persistence','persistenceVote','persistenceQlike')):
            known=[r for r in group if r['actual'] is not None]
            calls=[r for r in known if r[field] is not None]
            values=[r[loss] for r in known if r[loss] is not None and r['qlike'] is not None]
            for direction,event in ((1,'contraction'),(-1,'expansion')):
                issued=sum(r[field]==direction for r in calls)
                actual=sum(r['actual']==direction for r in known)
                correct=sum(r[field]==r['actual']==direction for r in calls)
                yield dict(ticker=ticker,model=model,method=label,event=event,total=len(group),
                           knownOutcome=len(known),resolvedCall=len(calls),issued=issued,actual=actual,
                           truePositive=correct,falseSignal=issued-correct,
                           precision=correct/issued if issued else None,recall=correct/actual if actual else None,
                           qlike=fsum(values)/len(values) if values else None,qlikeCount=len(values))


def main():
    scores,modifiers=[],[]
    for ticker in MARKETS:
        for models in audit(ticker):
            scores.extend(models)
            a,b=models
            both=agree(models,'predicted')
            actual=agree(models,'actual')
            raw=[r['ratio'] for r in models]
            factor=1.
            if all(value is not None for value in raw):
                factor=min(1.25,*raw) if both==1 else max(.75,*raw) if both==-1 else 1.
            modifiers.append(dict(ticker=ticker,origin=a['origin'],session=a['session'],prediction=both,
                                  target=actual,disagreement=a['predicted']!=b['predicted'],
                                  actualDisagreement=a['actual']!=b['actual'],
                                  binary=2. if both==1 else 1.,
                                  noVolatility=1.,contraction=max(1.,factor),expansion=min(1.,factor),
                                  signed=factor))
            scores.append(dict(a,model='agreement',predicted=both,actual=actual,
                               historicVote=agree(models,'historicVote'),persistenceVote=agree(models,'persistenceVote'),
                               qlike=None,historicQlike=None,persistenceQlike=None,nativeTargetMatched=None,
                               intradayQlike=None,overnightQlike=None))
    assert len(modifiers)==753
    write_csv('validated-volatility-per-origin.csv',scores)
    write_csv('validated-volatility-metrics.csv',list(grade(scores)))
    write_csv('candidate-volatility-multipliers.csv',modifiers)
    for model in MODELS:
        matched=[r for r in scores if r['model']==model and r['nativeTargetMatched'] is not None]
        print(model,'native targets matched',sum(r['nativeTargetMatched'] for r in matched),'/',len(matched),flush=True)


if __name__=='__main__':
    main()
