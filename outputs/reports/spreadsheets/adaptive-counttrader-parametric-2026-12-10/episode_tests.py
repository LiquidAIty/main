# Entity: Trading
# Relationship: Screens independent exposure and exit changes on retained Quant trade episodes with explicit execution limits.
from collections import defaultdict,deque
import csv
from math import floor, sqrt
from statistics import fmean, median

from liquidity import zone_trigger
from study_inputs import (ANNUAL, CAPITAL, FEE, SPLIT, divide, iso, position_at, sign, stamp, write_csv)

PROOF='paired retained-episode counterfactual; candidate exits priced at the next known archived bar open; original entry sequence'
VOL_MODEL_TYPES={'garch.variance','gjr.variance','markov.variance'}
HOLDING=('T1','T2','T3','T4','T5')


def sizing_factor(relative_count):
    # Matches annual_winners_replay.native_count_investment_factor.
    if relative_count is None:
        return 1.
    if relative_count>0:
        return min(2.,1.+relative_count)
    return 1./(1.+abs(relative_count))


def volatility_grades(model_rows, market):
    results=[]; by_day={}
    resolved=defaultdict(lambda:deque(maxlen=20))
    validation=ANNUAL/'liquidity-aware-count'/'validated-volatility-per-origin.csv'
    retained={}
    with validation.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            if row['nativeTargetMatched']=='True' and row['model'] in VOL_MODEL_TYPES:
                retained[row['ticker'],row['session'],row['model']]=row
    for row in sorted(model_rows,key=lambda item:(item['symbol'],item['model'],item['configuration'],item['session'])):
        if row['model'] not in VOL_MODEL_TYPES and row['task']!='variance':
            continue
        day=market[row['symbol']]['days'][row['session']]
        levels=market[row['symbol']]['daily']; i=next(i for i,bar in enumerate(levels) if bar['session']==row['session'])
        history=levels[i-21:i]
        recent=[(y['close']/x['close']-1)**2 for x,y in zip(history,history[1:])]
        reference=fmean(recent)
        actual=(row['actualClose']/row['originClose']-1)**2
        regular_returns=[(bar['close']/bar['open']-1)**2 for bar in day['bars'].values()]
        prediction=row['forecastVariance']
        validation_row=retained.get((row['symbol'],row['session'],row['model']))
        if validation_row and stamp(validation_row['origin'])!=stamp(row['forecastCutoff']):
            validation_row=None
        source='normalized forecast from saved recipe'
        if prediction is None and validation_row:
            prediction=float(validation_row['forecast'])
            source='saved Quant native-target volatility validation at matching cutoff'
        evidence=day['vol'].get(row['model'],{})
        ratio=divide(prediction,reference) if prediction is not None else None
        vote=sign(ratio-1) if ratio is not None else None
        actual_vote=sign(actual-reference)
        history_key=row['symbol'],row['model'],row['configuration']
        known=resolved[history_key]
        prior_fit=fmean(known) if len(known)>=5 else None
        data=dict(ticker=row['symbol'],session=row['session'],model=row['model'],configuration=row['configuration'],
            cutoff=row['forecastCutoff'],forecastVariance=prediction,realizedCloseReturnSquared=actual,
            realizedFiveMinuteOpenCloseSquaredSum=sum(regular_returns),causalReferencePrevious20=reference,
            normalizedVarianceRatio=ratio,forecastExpansionVote=vote,actualExpansionVote=actual_vote,
            actualRange=(max(x['high'] for x in day['bars'].values())-min(x['low'] for x in day['bars'].values()))
                        /day['bars'][day['first']]['open'],
            archiveEvidenceSource=source if prediction is not None else 'numeric variance unavailable',
            savedNativeVarianceTarget=float(validation_row['realized']) if validation_row else None,
            savedNativeTargetDirectionalHit=(validation_row['predicted']==validation_row['actual']) if validation_row else None,
            retainedQualifiedVote=evidence.get('vote') if evidence.get('qualified') else None,
            retainedVolatilityFit=evidence.get('fitness'),causalVoteFit=prior_fit,
            units='squared decimal return',
            scoredTarget='Prior-close to current official close squared return, reference from 20 prior completed intervals')
        if vote is not None:
            by_day[row['symbol'],row['session'],row['model']]=data
            known.append(vote==actual_vote)
        results.append(data)
    status=defaultdict(list)
    for r in results:
        for ticker in (r['ticker'],'ALL'):
            status[ticker,r['model'],r['configuration']].append(r)
    report=[]
    for (ticker,model,recipe),rows in status.items():
        eligible=[r for r in rows if r['forecastExpansionVote'] is not None]
        expand=[r for r in eligible if r['actualExpansionVote']==1]
        contract=[r for r in eligible if r['actualExpansionVote']==-1]
        exact=[r['savedNativeTargetDirectionalHit'] for r in rows if r['savedNativeTargetDirectionalHit'] is not None]
        report.append(dict(ticker=ticker,model=model,configuration=recipe,available=len(rows),scored=len(eligible),
            expansionN=len(expand),expansionRecall=divide(sum(r['forecastExpansionVote']==1 for r in expand),len(expand)),
            contractionN=len(contract),contractionRecall=divide(sum(r['forecastExpansionVote']==-1 for r in contract),len(contract)),
            directionAccuracy=divide(sum(r['forecastExpansionVote']==r['actualExpansionVote'] for r in eligible),len(eligible)),
            meanAbsoluteVarianceError=fmean(abs(r['forecastVariance']-r['realizedCloseReturnSquared']) for r in eligible) if eligible else None,
            persistenceVarianceMAE=fmean(abs(r['causalReferencePrevious20']-r['realizedCloseReturnSquared']) for r in eligible) if eligible else None,
            meanAbsoluteAbsoluteReturnError=fmean(abs(sqrt(r['forecastVariance'])-sqrt(r['realizedCloseReturnSquared'])) for r in eligible) if eligible else None,
            meanAbsoluteRangeProxyError=fmean(abs(sqrt(r['forecastVariance'])-r['actualRange']) for r in eligible) if eligible else None,
            nativeTargetMatchedN=len(exact),savedNativeTargetVoteAccuracy=fmean(exact) if exact else None,
            units='variance in squared decimal return; square-root proxy does not convert close variance into an intraday range model'))
    write_csv('11-volatility-model-results.csv',report)
    write_csv('volatility-information-by-cutoff.csv',results)
    return by_day,report


def planned_exit(trade,day,policy,zone_features,hourly,side):
    symbol=trade['symbol']; session=trade['session']
    native=trade['exit']; price=trade['exitPrice']; start=day['first']
    if policy in ('T0','L0'):
        return native,price,'native fill'
    early=day['close']-1800
    if policy in ('T1','T2','T3','T4','T5'):
        hours={'T1':4,'T2':5,'T3':6,'T4':6,'T5':6}[policy]
        at=min(early,start+3600*hours)
        if at<=trade['entry']:
            return None,None,'admission after configured deadline'
        if at<native and position_at(day,at) is not None:
            native,price=at,position_at(day,at)
    reason='native fill' if native==trade['exit'] else 'deadline priced at observed opening quote'
    local_zone='L3' if policy=='T5' else policy
    for time in range(trade['entry']+300,native,300):
        zone=zone_features.get((symbol,session,time))
        er=hourly.get((symbol,session,time))
        structural=local_zone in ('L1','L2','L3','L4','L5') and zone is not None and zone_trigger(zone,side,local_zone)
        trend=(policy=='ER' or policy=='T4' and time>=start+4*3600) and er is not None and side*er<=0
        if structural or trend:
            quote=position_at(day,time)
            if quote is not None:
                return time,quote,'early region exit' if structural else 'early signed ER exit'
    return native,price,reason


def price_distance(trade,day):
    entry=trade['entryPrice']; side=trade['direction']; prev=day['previous']['close']; market_open=position_at(day,day['first'])
    origin=day['origin']
    predictions=origin.get('forecastMedianPrices',{})
    weights={name:v['fitFactor'] for name,v in day['votes'].items()
             if v.get('fitFactor') is not None and v['fitFactor']>0}
    favorable=sorted((side*(price-entry),weights.get(name,0.),name,price)
                      for name,price in predictions.items() if side*(price-entry)>0)
    if not favorable:
        return None
    support=sum(weight for _,weight,_,_ in favorable)
    absolute=sum(weights.get(name,0.) for name in predictions)
    furthest=favorable[-1][0]; end=day['close']
    path=[bar for t,bar in day['bars'].items() if trade['entry']<t<end]
    outcomes=[]
    for distance,weight,name,price in favorable:
        hit=any(bar['high']>=price if side>0 else bar['low']<=price for bar in path)
        closing=side*(day['officialClose']-price)>=0
        first=None
        if trade['stop'] is not None:
            for bar in path:
                stop=bar['low']<=trade['stop'] if side>0 else bar['high']>=trade['stop']
                reached=bar['high']>=price if side>0 else bar['low']<=price
                if stop or reached:
                    first='ambiguous stop-first' if stop and reached else 'stop' if stop else 'reward'
                    break
        outcomes.append(dict(ticker=trade['symbol'],family=trade['family'],session=trade['session'],
            entryTime=iso(trade['entry']),model=name,predictedClose=price,fitFactor=weights.get(name),
            entry=entry,direction=side,remainingRewardDistance=distance,
            distanceFromPreviousClose=side*(price-prev),distanceFromTodayOpen=side*(price-market_open),
            alreadyMovedBeforeEntry=side*(entry-market_open),
            modelsAtOrBeyondLevel=sum(v[0]>=distance for v in favorable),
            weightedSupportAtOrBeyondLevel=divide(sum(v[1] for v in favorable if v[0]>=distance),absolute),
            normalizedWeightedSupport=divide(support,absolute),
            nearestFavorableDistance=favorable[0][0],furthestFavorableDistance=furthest,
            medianFavorableDistance=median(v[0] for v in favorable),
            reliabilityWeightedDistance=divide(sum(v[0]*v[1] for v in favorable),support),
            touchedAfterEntry=hit,closedBeyond=closing,firstBarrier=first,
            intrabarEvidence='Completed five-minute bars strictly after the entry candle; conservative stop first on overlap'))
    return outcomes


def scenario_baseline(trades):
    peak=equity=CAPITAL; drawdown=0.
    for trade in trades:
        equity+=trade['net']; peak=max(peak,equity); drawdown=max(drawdown,1-equity/peak)
    return equity,drawdown


def opening_extrema(day, start, end, side):
    cache=day.setdefault('_episodeMarkExtrema',{})
    key=start,end,side
    if key not in cache:
        path=[side*position_at(day,time) for time in range(start,end,300)]
        extrema=[]
        if path:
            high=low=path[0]
            for quote in path[1:]:
                if quote>high:
                    extrema.append((high,low))
                    high=low=quote
                else:
                    low=min(low,quote)
            extrema.append((high,low))
        cache[key]=extrema
    return cache[key]


def evaluate(trades, market, policy, zone_features, hourly, vol, *, model=None, risk_normalized=False, omit=None):
    components=policy.split('+')
    count_mode=next((p for p in components if p.startswith('C')),'C0')
    vol_mode=next((p for p in components if p.startswith('V')),'V0')
    exit_modes=[p for p in components if p.startswith(('T','L')) or p=='ER']
    entry_mode=next((p.removeprefix('entry-') for p in components if p.startswith('entry-L')),None)
    completed=[]; opportunities=0; missing=0; blocked=0; effective=0; risk_caps=0; same_bar=0
    early=0; favorable_exit=0; worse_exit=0; gross_exit_notional=0.; long_proceeds=0.
    capital=CAPITAL; peak=CAPITAL; dd=0.; marked_low=CAPITAL; peak_used=0.
    for trade in sorted(trades,key=lambda t:(t['entry'],t['exit'])):
        day=market[trade['symbol']]['days'][trade['session']]; side=trade['direction']
        native_qty=sum(b['quantity'] for b in trade['entries'])
        count=day['count']
        if omit and count is not None:
            vote=day['votes'].get(omit,{})
            contribution=vote.get('contribution')
            count=count-contribution if contribution is not None and vote.get('fitFactor') is not None else count
        position_count=count*side if count is not None else None
        opportunities+=1
        missing+=position_count is None and (count_mode!='C0' or vol_mode!='V0' or omit is not None)
        if count_mode in ('C1','C3') and (position_count is None or position_count<=0):
            blocked+=1
            continue
        if entry_mode:
            at=trade['entry']
            zone=None
            while at>day['first'] and zone is None:
                zone=zone_features.get((trade['symbol'],trade['session'],at))
                at-=300
            if zone is None:
                missing+=1
            elif zone_trigger(zone,side,entry_mode):
                blocked+=1
                continue
        factor=sizing_factor(position_count) if count_mode in ('C2','C3') else 1.
        if model:
            forecast=vol.get((trade['symbol'],trade['session'],model))
            vote=forecast.get('forecastExpansionVote') if forecast else None
            ratio=forecast.get('normalizedVarianceRatio') if forecast else None
            if vote is None:
                missing+=1
            if vol_mode=='V4' and (vote!=1 or position_count is None or position_count<=0):
                blocked+=1
                continue
            if position_count is not None and position_count>0 and vote is not None:
                fit=forecast.get('retainedVolatilityFit')
                if fit is None:
                    fit=forecast.get('causalVoteFit')
                penalty=.5*(fit or 0.)
                if vol_mode in ('V1','V2'):
                    preferred=1 if vol_mode=='V1' else -1
                    factor*=1+penalty*vote*preferred
                if vol_mode=='V3' and ratio and ratio>0:
                    factor*=min(2.,max(.5,1/sqrt(ratio)))
        if risk_normalized:
            factor=min(1.,factor)
        exits=[planned_exit(trade,day,p,zone_features,hourly,side) for p in exit_modes or ['T0']]
        if any(x[0] is None for x in exits):
            blocked+=1
            continue
        end,price,reason=min(exits)
        buys=[]; basis=entry_fee=0.
        for i,entry in enumerate(trade['entries']):
            t=stamp(entry['time'])
            if t>end or (t==end and reason!='native fill' and t!=trade['entry']):
                continue
            if i and count_mode in ('C4','C5') and (position_count is None or position_count<=0):
                effective+=1
                continue
            wanted=floor(entry['quantity']*factor)
            safe=floor(max(0.,capital-basis-entry_fee)/(entry['price']*(1+FEE)))
            # C0 is the canonical broker result. Screens independently restore whole-share cash capacity.
            qty=entry['quantity'] if policy in ('C0','V0','L0','T0') and omit is None else min(wanted,safe)
            if wanted>qty:
                risk_caps+=1
            if qty<=0:
                continue
            cost=qty*entry['price']; fee=qty*entry['fee']/entry['quantity']
            basis+=cost;entry_fee+=fee
            buys.append((t,qty,entry['price'],fee))
        if not buys:
            blocked+=1
            continue
        qty=sum(b[1] for b in buys)
        exit_fee=qty*trade['closing']['fee']/native_qty if reason=='native fill' else qty*price*FEE
        net=side*(price*qty-basis)-entry_fee-exit_fee
        elapsed=sum(q*p*(end-t)/86400 for t,q,p,_ in buys)
        same_bar+=not elapsed
        early+=end<trade['exit']
        effective+=qty!=native_qty
        if end<trade['exit']:
            favorable_exit+=side*(price-trade['exitPrice'])>0
            worse_exit+=side*(price-trade['exitPrice'])<0
            gross_exit_notional+=price*qty
            if side>0:
                long_proceeds+=price*qty-exit_fee
        peak_used=max(peak_used,basis)
        # Mark at each observed five-minute trade-clock opening with shares actually retained in this screen.
        if len(buys)==1:
            for high,low in opening_extrema(day,buys[0][0],end,side):
                offset=capital-side*basis-entry_fee
                peak=max(peak,offset+qty*high)
                value=offset+qty*low
                dd=max(dd,1-value/peak); marked_low=min(marked_low,value)
        else:
            for tick in range(buys[0][0],end,300):
                opening=position_at(day,tick)
                invested=[(q,p,fee) for t,q,p,fee in buys if t<=tick]
                value=capital+sum(side*q*(opening-p)-fee for q,p,fee in invested)
                peak=max(peak,value); dd=max(dd,1-value/peak); marked_low=min(marked_low,value)
        capital+=net; peak=max(peak,capital);dd=max(dd,1-capital/peak)
        completed.append(dict(net=net,originalNet=trade['net'],fees=entry_fee+exit_fee,
            capitalDays=elapsed,holding=(end-buys[0][0])/60,episode=(trade['session'],trade['entry']),
            symbol=trade['symbol'],entryTime=iso(buys[0][0]),exitTime=iso(end),qty=qty,direction=side,
            exitPrice=price,exitReason=reason,positionRelativeCount=position_count))
    wins=sum(max(t['net'],0.) for t in completed); losses=-sum(min(t['net'],0.) for t in completed)
    dollar_days=sum(t['capitalDays'] for t in completed)
    omitted=dict(opportunities=opportunities,blocked=blocked,missingEvidence=missing,changedExposure=effective,
                 cashCapsHit=risk_caps,exitsEarlier=early,improvedExitPrice=favorable_exit,worsenedExitPrice=worse_exit,
                 grossExitNotionalAtEarlierExits=gross_exit_notional,
                 longNetSaleProceedsAtEarlierExits=long_proceeds,unresolvedSameBarDuration=same_bar)
    return dict(**omitted,executedEpisodes=len(completed),grossWins=wins,grossLoss=losses,netProfit=wins-losses,
        lossAdjustedProfit=wins-2*losses,investedDollarDays=dollar_days,
        capitalEfficiency=divide(wins-losses,dollar_days),lossAdjustedEfficiency=divide(wins-2*losses,dollar_days),
        profitPerDollarHour=divide(wins-losses,dollar_days*24),finalEquity=capital,worstMarkedEquity=marked_low,
        worstDrawdown=dd,maxOccupiedCapital=peak_used,worstTradeLoss=min([0.,*[t['net'] for t in completed]]),
        transactionCosts=sum(t['fees'] for t in completed),
        averageHoldingMinutes=fmean(t['holding'] for t in completed) if completed else None),completed


def episode_reports(episodes, market, features, hourly, vol, vol_models,save=write_csv):
    counts=[]; volatility=[]; liquidity=[]; holding=[]; trend=[]; distance=[]; combined=[]
    for (family,ticker),trades in episodes.items():
        if not trades:
            for to in (counts,volatility,liquidity,holding,trend,combined):
                to.append(dict(family=family,ticker=ticker,opportunities=0,status='native account had no fills'))
            continue
        for trade in trades:
            distance.extend(price_distance(trade,market[ticker]['days'][trade['session']]) or [])
        for block,case_trades in (('annual',trades),('Jan–Jun development and December warm-in',[t for t in trades if t['session']<SPLIT]),
                                 ('Jul–Nov chronological comparison',[t for t in trades if t['session']>=SPLIT])):
            baseline,_=evaluate(case_trades,market,'C0',features,hourly,vol)
            saved=sum(t['net'] for t in case_trades)
            if abs(baseline['netProfit']-saved)>.05:
                raise ValueError(f'Advertised native trade cashflows differ for {family} {ticker}: {baseline["netProfit"]} != {saved}')
            def add(dest,policy,model=None,risk=False,proof=PROOF):
                row,_=evaluate(case_trades,market,policy,features,hourly,vol,model=model,risk_normalized=risk)
                dest.append(dict(family=family,ticker=ticker,period=block,variant=policy,model=model,
                    riskNormalized=risk,evidence=proof,grossLossReduced=baseline['grossLoss']-row['grossLoss'],
                    netChange=row['netProfit']-baseline['netProfit'],
                    grossWinningProfitForgone=baseline['grossWins']-row['grossWins'],**row))
            add(counts,'C0',proof='executed native episode cashflows; reconstructed five-minute marks')
            if family!='Existing CountTrader':
                for policy in ('C1','C2','C3','C4','C5'):
                    add(counts,policy,proof=PROOF if policy!='C5' else PROOF+'; unchanged daily score makes C5 equivalent to C4 inside the session')
                for policy in ('C2','C3'):
                    add(counts,policy,risk=True)
            else:
                counts.append(dict(family=family,ticker=ticker,period=block,variant='C1–C5',
                    status='intrinsic Count path; independent Count overlays would double count'))
            add(volatility,'V0',proof='executed native episode cashflows; reconstructed five-minute marks')
            for model in vol_models:
                for policy in ('V1','V2','V3','V4'):
                    add(volatility,policy,model,risk=True)
            for policy in ('L0','L1','L2','L3','L4','L5'):
                add(liquidity,policy,proof='executed native episode cashflows; reconstructed five-minute marks' if policy=='L0' else PROOF)
                if policy!='L0':
                    add(liquidity,'entry-'+policy)
            for policy in ('T0',*HOLDING):
                add(holding,policy,proof='executed native episode cashflows; reconstructed five-minute marks' if policy=='T0' else PROOF)
            add(trend,'ER')
            if family!='Existing CountTrader':
                for policy,model in [('C1+T3',None),('C1+L2',None),('L2+ER',None),('C1+V3+L2','garch.variance')]:
                    add(combined,policy,model,risk=True)
    save('10-count-multiplier-results.csv',counts)
    save('12-expansion-vs-contraction.csv',volatility)
    save('14-liquidity-zone-bot-comparisons.csv',liquidity)
    save('15-holding-duration-and-risk.csv',holding)
    save('16-trend-following-results.csv',trend)
    save('17-combined-component-results.csv',combined)
    save('forecast-price-distance-support.csv',distance)
    return counts,volatility,liquidity,holding,trend,combined


def count_ablation(episodes, market, volume, features, hourly, roster,save=write_csv):
    rows=[]; day_accuracy=[]
    for ticker,inputs in market.items():
        for omit in (None,*roster):
            control=alternate=altered=tally=0
            for day in inputs['days'].values():
                count=day['count']
                if count is None:
                    continue
                effect=day['votes'].get(omit,{})
                modified=count-(effect.get('contribution') or 0.) if effect.get('fitFactor') is not None else count
                actual=sign(day['officialClose']-day['previous']['close'])
                tally+=1;control+=sign(count)==actual;alternate+=sign(modified)==actual
                altered+=sign(count)!=sign(modified)
            day_accuracy.append(dict(ticker=ticker,excludedModel=omit or 'none',days=tally,
                retainedCountDirectionalAccuracy=divide(control,tally),ablatedCountDirectionalAccuracy=divide(alternate,tally),
                changedCountDirectionDays=altered))
    for (family,ticker),trades in episodes.items():
        if family=='Existing CountTrader' or not trades:
            continue
        base,_=evaluate(trades,market,'C1',features,hourly,volume)
        for omit in (None,*roster):
            result,_=evaluate(trades,market,'C1',features,hourly,volume,omit=omit)
            stats=next(r for r in day_accuracy if r['ticker']==ticker and r['excludedModel']==(omit or 'none'))
            rows.append(dict(family=family,excludedModel=omit or 'none',evidence=PROOF,
                grossLossReduced=base['grossLoss']-result['grossLoss'],netChange=result['netProfit']-base['netProfit'],
                **{k:v for k,v in stats.items() if k!='excludedModel'},**result))
    save('09-count-ablation-results.csv',rows)
    return rows
