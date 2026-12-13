# Entity: Trading
# Relationship: Grades archived opening signals and individual forecast vintages on matched, observed outcomes.
from collections import Counter, defaultdict
from itertools import combinations
from statistics import correlation, fmean, median, pstdev

from study_inputs import (FEE, NATIVE, SPLIT, divide, iso, position_at, receipt_signals, sign,
                          write_csv)

ELAPSED = {'1m':1,'5m':5,'15m':15,'30m':30,'60m':60,'2h':120,'3h':180,'4h':240}
FIXED = {'13:30':240,'14:30':300,'15:30':360}
OPENING_SOURCE = {
    'opening_5m':'completed opening 5-minute candle',
    'opening_15m':'completed opening 15-minute candle',
    'opening_30m':'completed opening 30-minute candle',
    'opening_60m':'completed opening 60-minute candle',
    'hourly_1h':'first completed session-aligned hour',
    'hourly_2h':'second completed session-aligned hour',
    'hourly_3h':'third completed session-aligned hour',
    'hourly_4h':'fourth completed session-aligned hour',
    'hourly_5h':'fifth completed session-aligned hour',
    'hourly_6h':'sixth completed session-aligned hour',
}


def targets(day, at):
    for label,minutes in ELAPSED.items():
        if minutes%5==0 and at+60*minutes<=day['close']:
            yield label,at+60*minutes
    for label,minutes in FIXED.items():
        target=day['first']+60*minutes
        if at<target<=day['close']:
            yield label,target
    if at<day['close']:
        yield 'official close',day['close']


def market_outcome(day, at, end, side):
    price=position_at(day,at); finish=position_at(day,end)
    if price is None or finish is None:
        return None
    path=[day['bars'][t] for t in range(at,end,300)]
    up=max([price,finish,*[bar['high'] for bar in path]])
    down=min([price,finish,*[bar['low'] for bar in path]])
    favorable=(up-price if side>0 else price-down)/price
    adverse=(price-down if side>0 else up-price)/price
    return dict(entry=price,target=finish,actual=sign(finish-price),gross=side*(finish-price)/price,
                net=(side*(finish-price)-FEE*(price+finish))/price,favorable=favorable,adverse=adverse)


def trend_control(day):
    return sign(day['previous']['close']-day['previous']['open'])


def adaptive_signals(day):
    start=day['first']
    for minutes in (5,15,30,60):
        end=start+minutes*60
        if end<day['close']:
            side=sign(day['bars'][end-300]['close']-day['bars'][start]['open'])
            if side:
                yield f'opening_{minutes}m',end,side
    for hour in range(1,7):
        end=start+hour*3600
        if end<day['close']:
            side=sign(day['bars'][end-300]['close']-day['bars'][end-3600]['open'])
            if side:
                yield f'hourly_{hour}h',end,side


def standardized_behaviors(day):
    # These are diagnostic features. They do not stand in for an absent source strategy.
    start=day['first']; limit=min(start+6*3600,day['close']-1800)
    opening=[day['bars'][t] for t in range(start,min(start+900,day['close']),300)]
    if len(opening)!=3:
        return
    ceiling=max(b['high'] for b in opening); floor=min(b['low'] for b in opening)
    broke=0; same=None; vwap_num=0.; volume=0.
    for at in range(start+300,limit,300):
        bar=day['bars'][at-300]
        vwap_num+=(bar['high']+bar['low']+bar['close'])/3*bar['volume']
        volume+=bar['volume']
        if at<=start+900:
            continue
        close=bar['close']
        beyond=1 if close>ceiling else -1 if close<floor else 0
        if beyond and beyond!=broke:
            yield 'standard 15m range break',at,beyond
            broke=beyond; same=None
        elif broke and beyond and same is None:
            edge=ceiling if broke>0 else floor
            if bar['low']<=edge<=bar['high']:
                yield 'standard 15m break and retest',at,broke
                same=at
        elif broke and not beyond:
            yield 'standard 15m range failure',at,-broke
            broke=0; same=None
        vwap=vwap_num/volume if volume else None
        if vwap and bar['low']<vwap<close and bar['open']<=vwap:
            yield 'standard VWAP reclaim',at,1


def matched_signals(records,market,*,standardized=True):
    result=[]
    for symbol,mode,file,receipt in records:
        family=next((family for family,key in NATIVE.items() if key==mode),None)
        if family is None:
            continue
        for row in receipt_signals(receipt,family,mode):
            result.append(dict(row,symbol=symbol,family=family,mode=mode))
    if standardized:
        for symbol,inputs in market.items():
            for day in inputs['days'].values():
                for family,at,side in (*adaptive_signals(day),*standardized_behaviors(day)):
                    result.append(dict(symbol=symbol,family=family,mode='experimental signal',session=day['time'],
                                       time=at,side=side,source=OPENING_SOURCE.get(family,'standardized 5m feature')))
    return result


def pooled_direction(events, direction, actual='actual'):
    by_side={s:[e[direction]==e[actual] for e in events if e[direction]==s and e[actual] in (-1,1)] for s in (-1,1)}
    long=by_side[1]; short=by_side[-1]
    return dict(accuracy=divide(sum(long)+sum(short),len(long)+len(short)),
                longN=len(long),longAccuracy=divide(sum(long),len(long)),
                shortN=len(short),shortAccuracy=divide(sum(short),len(short)),
                balancedAccuracy=(fmean(long)+fmean(short))/2 if long and short else None)


def score_signals(signals, market, model_rows,save=write_csv):
    grouped=defaultdict(list); paired=[]; day_calls=defaultdict(list); predictive=[]
    forecasts_by_day=defaultdict(dict)
    for row in model_rows:
        if row['predictionDirection'] in (-1,1):
            forecasts_by_day[row['symbol'],row['session']][row['model']]=row['predictionDirection']
    for signal in signals:
        symbol=signal['symbol']; session=signal['session']; day=market[symbol]['days'].get(session)
        if day is None:
            continue
        t=signal['time']; direction=signal['side']; family=signal['family']
        previous=day['bars'].get(t-300); first=day['bars'][day['first']]
        controls=dict(alwaysLong=1,alwaysShort=-1,initial5m=sign(first['close']-first['open']) if t>=day['first']+300 else 0,
                      preceding5m=sign(previous['close']-previous['open']) if previous else 0,
                      previousSession=trend_control(day))
        key=(family,symbol,session)
        day_calls[key].append((t,direction))
        for label,end in targets(day,t):
            outcome=market_outcome(day,t,end,direction)
            if not outcome:
                continue
            row=dict(signal,signalTime=iso(t),targetTime=iso(end),horizon=label,targetType='fixed' if label in FIXED or label=='official close' else 'elapsed',
                     expectedDirection=direction,**controls,**outcome)
            grouped[family,symbol,label].append(row)
            grouped[family,'ALL',label].append(row)
            if label in ('15:30','official close','60m'):
                predictive.append(row)
            if label not in ('15:30','official close'):
                continue
            forecasts=dict(forecasts_by_day[symbol,session])
            if day['count'] is not None:
                forecasts['Confidence Count']=sign(day['count'])
            for model,side in forecasts.items():
                if side not in (-1,1) or row['actual'] not in (-1,1):
                    continue
                matched=side==direction
                paired.append(dict(family=family,symbol=symbol,session=session,time=t,horizon=label,
                    model=model,agrees=matched,botCorrect=direction==row['actual'],modelCorrect=side==row['actual'],
                    forecastSide=side,nativeSide=direction))
    metrics=[]
    for (family,symbol,horizon),rows in grouped.items():
        opportunities=len({(r['symbol'],r['session']) for r in rows})
        available=sum(len(market[s]['days']) for s in (market if symbol=='ALL' else [symbol]))
        metrics.append(dict(family=family,symbol=symbol,horizon=horizon,observations=len(rows),
            uniqueTickerSessions=opportunities,coverage=divide(opportunities,available),**pooled_direction(rows,'expectedDirection'),
            meanFavorableMove=fmean(r['favorable'] for r in rows),medianFavorableMove=median(r['favorable'] for r in rows),
            maxFavorableExcursion=max(r['favorable'] for r in rows),meanAdverseMove=fmean(r['adverse'] for r in rows),
            maxAdverseExcursion=max(r['adverse'] for r in rows),meanNetMovement=fmean(r['net'] for r in rows),
            **{name+'Accuracy':pooled_direction(rows,name)['accuracy'] for name in ('alwaysLong','alwaysShort','initial5m','preceding5m','previousSession')}))
    per_day=[]
    for (family,symbol,session),events in day_calls.items():
        day=market[symbol]['days'][session]
        close=day['close']-1800
        ordered=sorted(set(events))
        resolved=[(t,d,market_outcome(day,t,close,d)) for t,d in ordered if t<close]
        first=resolved[0] if resolved else None
        correct=next((row for row in resolved if row[2] and row[1]==row[2]['actual']),None)
        per_day.append(dict(family=family,symbol=symbol,session=session,signals=len(ordered),
            directionChanges=sum(x[1]!=y[1] for x,y in zip(ordered,ordered[1:])),
            firstSignal=iso(ordered[0][0]),firstSignalMinutesFromOpen=(ordered[0][0]-day['first'])/60,
            earliestCorrectTo1530=iso(correct[0]) if correct else None,
            earliestCorrectMinutesFromOpen=(correct[0]-day['first'])/60 if correct else None,
            firstSignalCorrectTo1530=bool(first[2] and first[1]==first[2]['actual']) if first else None,
            priceDistanceSacrificedByWaiting=(first[2]['gross']-correct[2]['gross']) if
                first and first[2] and correct and first[1]==correct[1] else None))
    metrics.extend(dict(family=family,symbol=symbol,horizon='1m',observations=0,
        status='unsupported by the retained five-minute market file') for family in sorted({s['family'] for s in signals})
        for symbol in (*market,'ALL'))
    save('03-opening-direction-by-horizon.csv',metrics)
    save('opening-signal-timing.csv',per_day)
    save('opening-signal-paths.csv',predictive)
    return metrics,paired


def model_ratings(observations,market):
    grouped=defaultdict(list); paired=defaultdict(dict)
    for row in observations:
        for ticker in (row['symbol'],'ALL'):
            for regime in ('ALL',row['prevVarianceRegime'],row['prevTrendRegime']):
                grouped[ticker,row['model'],row['configuration'],regime].append(row)
        if row['predictionDirection'] in (-1,1):
            paired[row['symbol'],row['session']][row['model']]=row
    ratings=[]; prices=[]
    for (symbol,model,recipe,regime),values in grouped.items():
        direction=pooled_direction(values,'predictionDirection','actualDirection')
        valid=[r for r in values if r['forecastClose'] is not None]
        if valid:
            error=[r['forecastClose']-r['actualClose'] for r in valid]
            returns=[e/r['originClose'] for r,e in zip(valid,error,strict=True)]
            prices.append(dict(symbol=symbol,model=model,configuration=recipe,regime=regime,N=len(valid),
                meanAbsolutePriceError=fmean(map(abs,error)),medianAbsolutePriceError=median(map(abs,error)),
                meanAbsolutePercentagePriceError=fmean(abs(e)/r['actualClose'] for r,e in zip(valid,error,strict=True)),
                meanAbsoluteReturnError=fmean(map(abs,returns)),forecastReturnErrorStdDev=pstdev(returns),
                signedReturnBias=fmean(returns),
                medianModelMatchedN=sum(r['median'] is not None for r in valid),
                medianModelMatchedPriceMAE=fmean(abs(r['median']-r['actualClose']) for r in valid if r['median'] is not None)
                    if any(r['median'] is not None for r in valid) else None,
                previousClosePriceMAE=fmean(abs(r['originClose']-r['actualClose']) for r in valid),
                previousCloseReturnMAE=fmean(abs(r['actualClose']/r['originClose']-1) for r in valid)))
        available=sum(len(market[s]['days']) for s in (market if symbol=='ALL' else [symbol]))
        ratings.append(dict(symbol=symbol,model=model,configuration=recipe,regime=regime,rows=len(values),
            archivedCountRoster=values[0]['countRoster'],directionalTask=values[0]['archivedDirectionalCandidate'],
            usableDirectionalCoverage=divide(direction['longN']+direction['shortN'],available) if regime=='ALL' else None,
            **direction,**{'to1530'+key[0].upper()+key[1:]:value for key,value in
                         pooled_direction(values,'predictionDirection','actualDirectionTo1530').items()},
            trendControlAccuracy=pooled_direction(values,'trendDirection','actualDirection')['accuracy']))
    confidence=[]
    for (symbol,model,recipe,regime),values in grouped.items():
        if regime!='ALL':
            continue
        for band,low,high in [('below 1/3',0,1/3),('1/3 through 2/3',1/3,2/3),('above 2/3',2/3,1.000001)]:
            group=[r for r in values if r['fitFactor'] is not None and low<=r['fitFactor']<high]
            if group:
                confidence.append(dict(symbol=symbol,model=model,configuration=recipe,band=band,N=len(group),
                    **pooled_direction(group,'predictionDirection','actualDirection')))
    by_pair=defaultdict(list)
    for key,available in paired.items():
        for a,b in combinations(sorted(available),2):
            left,right=available[a],available[b]
            if left['actualDirection'] not in (-1,1):
                continue
            by_pair['ALL',a,b].append((left,right))
            by_pair[key[0],a,b].append((left,right))
    correlations=[]
    for (symbol,a,b),rows in by_pair.items():
        agree=[l['predictionDirection']==r['predictionDirection'] for l,r in rows]
        left=[int(l['predictionDirection']==l['actualDirection']) for l,_ in rows]
        right=[int(r['predictionDirection']==r['actualDirection']) for _,r in rows]
        error_pairs=[((l['forecastClose']-l['actualClose'])/l['originClose'],
                      (r['forecastClose']-r['actualClose'])/r['originClose']) for l,r in rows
                      if l['forecastClose'] is not None and r['forecastClose'] is not None]
        first,second=list(zip(*error_pairs)) if error_pairs else ([],[])
        correlations.append(dict(symbol=symbol,modelA=a,modelB=b,matchedSessions=len(rows),agreementRate=fmean(agree),
            disagreementRate=1-fmean(agree),bothCorrect=fmean(x and y for x,y in zip(left,right)),
            bothWrong=fmean(not x and not y for x,y in zip(left,right)),priceErrorMatched=len(error_pairs),
            returnErrorCorrelation=correlation(first,second) if len(set(first))>1 and len(set(second))>1 else None,
            correctnessCorrelation=correlation(left,right) if len(set(left))>1 and len(set(right))>1 else None))
    write_csv('05-individual-model-rankings.csv',sorted(ratings,key=lambda r:(r['symbol'],r['regime'],
        -(r['balancedAccuracy'] if r['balancedAccuracy'] is not None else -1),-r['rows'])))
    write_csv('06-model-price-error.csv',prices)
    write_csv('07-model-error-correlations.csv',correlations)
    write_csv('individual-model-forecast-observations.csv',observations)
    write_csv('model-fit-factor-bands.csv',confidence)
    return ratings,prices,correlations


def agreement_ratings(paired,model_rows,save=write_csv):
    grouped=defaultdict(list); overall=defaultdict(list)
    for row in model_rows:
        if row['predictionDirection'] in (-1,1):
            for endpoint,actual in [('official close','actualDirection'),('15:30','actualDirectionTo1530')]:
                if row[actual] in (-1,1):
                    hit=row['predictionDirection']==row[actual]
                    overall[row['symbol'],row['model'],endpoint].append(hit)
                    overall['ALL',row['model'],endpoint].append(hit)
    for row in paired:
        for symbol in (row['symbol'],'ALL'):
            grouped[row['family'],symbol,row['horizon'],row['model']].append(row)
    result=[]
    for (family,symbol,target,model),rows in grouped.items():
        agrees=[r for r in rows if r['agrees']]; opposes=[r for r in rows if not r['agrees']]
        unconditional=overall[symbol,model,target]
        result.append(dict(family=family,symbol=symbol,target=target,model=model,opportunities=len(rows),
            distinctTickerSessions=len({(r['symbol'],r['session']) for r in rows}),
            allEligibleModelDays=len(unconditional),allEligibleModelAccuracy=fmean(unconditional) if unconditional else None,
            botAccuracy=fmean(r['botCorrect'] for r in rows),agreementN=len(agrees),agreementRetained=len(agrees)/len(rows),
            opposingN=len(opposes),modelAccuracyAgree=fmean(r['modelCorrect'] for r in agrees) if agrees else None,
            modelAccuracyDisagree=fmean(r['modelCorrect'] for r in opposes) if opposes else None,
            botAccuracyAgree=fmean(r['botCorrect'] for r in agrees) if agrees else None,
            botAccuracyDisagree=fmean(r['botCorrect'] for r in opposes) if opposes else None,
            bothCorrect=sum(r['botCorrect'] and r['modelCorrect'] for r in rows),
            botOnlyCorrect=sum(r['botCorrect'] and not r['modelCorrect'] for r in rows),
            modelOnlyCorrect=sum(r['modelCorrect'] and not r['botCorrect'] for r in rows),
            bothWrong=sum(not r['botCorrect'] and not r['modelCorrect'] for r in rows)))
    save('08-model-opening-agreement.csv',result)
    return result
