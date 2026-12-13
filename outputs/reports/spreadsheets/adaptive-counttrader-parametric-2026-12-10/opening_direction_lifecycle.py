# Entity: Trading
# Relationship: Traces annual opening directions through failure, Market Memory contacts, and matched hourly management alternatives.
import csv
import sys
from collections import Counter, defaultdict, deque
from datetime import datetime
from statistics import fmean, median, pstdev

from study_inputs import FEE, NY, OPENING, OUT, ROOT, SPLIT, divide, inputs, iso, read, sign, stamp, write_csv

sys.path.insert(0,str(ROOT/'apps/python-models'))
from app.python_models.trading_chart_context import supertrend

PRIMARY='Opening continuation 30m occupancy'
TESTED={PRIMARY,'A Brusco','C Brusco + Pderer','Opening continuation 15m occupancy',
        'Price acceptance only 30m occupancy','Opening reversal 30m occupancy'}
INDICATORS=('VWAP','Bollinger midpoint','MACD','Supertrend','signed Kaufman ER','Market Memory pressure',
            'VWAP + MACD','VWAP + Supertrend')


def decisions():
    with (OUT/'unified-opening-decisions.csv').open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            if row['method'] in TESTED and row['confirmed']=='True':
                yield row


def hourly_rows(days,minutes=60):
    seconds=minutes*60
    rows=[]
    for session,day in days.items():
        start=day['first']
        for end in range(start+seconds,day['close']+1,seconds):
            bars=[day['bars'][t] for t in range(end-seconds,end,300)]
            rows.append(dict(session=session,time=end,timestamp=iso(end-seconds),availableAfter=iso(end),
                open=bars[0]['open'],high=max(b['high'] for b in bars),low=min(b['low'] for b in bars),
                close=bars[-1]['close'],volume=sum(b['volume'] for b in bars)))
    return rows


def hourly_indicators(symbol,days,minutes=60):
    evidence=read(OPENING/f'{symbol}-evidence.json.gz')['days']
    warm={}
    for session,day in sorted(evidence.items()):
        if session>=min(days):
            break
        bars={stamp(b['timestamp']):b for b in day['bars']}
        if bars:
            warm[session]=dict(bars=bars,first=min(bars),close=max(bars)+300)
    rows=hourly_rows(warm|days,minutes)
    st=supertrend(rows)
    points={stamp(r['timestamp'])+minutes*60:r for r in st['points']}
    result=defaultdict(list)
    values=deque(maxlen=20)
    true_ranges=deque(maxlen=20)
    day=None
    previous=None
    fast=slow=None
    smoothing=0.
    for r in rows:
        if r['session']!=day:
            day=r['session']; pv=volume=0.
        t=r['time']; close=r['close']
        pv+=r['volume']*(r['high']+r['low']+close)/3
        volume+=r['volume']
        real_range=max(r['high']-r['low'],abs(r['high']-previous),abs(r['low']-previous)) if previous is not None else r['high']-r['low']
        expansion=real_range/median(true_ranges) if len(true_ranges)==20 and median(true_ranges)>0 else None
        true_ranges.append(real_range)
        previous=close
        values.append(close)
        fast=close if fast is None else fast+2/13*(close-fast)
        slow=close if slow is None else slow+2/27*(close-slow)
        macd=fast-slow; smoothing+=.2*(macd-smoothing)
        center=fmean(values) if len(values)==20 else None
        deviation=pstdev(values) if center is not None else None
        vwap=divide(pv,volume)
        trend=points.get(t)
        result[day].append(dict(time=t,close=close,vwap=vwap,bollinger=center,
            upperBand=center+2*deviation if center is not None else None,
            lowerBand=center-2*deviation if center is not None else None,
            efficiency=divide(values[-1]-values[0],sum(abs(b-a) for a,b in zip(values,list(values)[1:]))) if len(values)==20 else None,
            macd=macd-smoothing if len(result)>=7 else None,supertrend=trend,expansion=expansion))
    return result


def persist_failure(path, level, side):
    streak=0
    for at,bar in path:
        streak=streak+1 if side*(bar['close']-level)<0 else 0
        if streak==2:
            return at
    return None


def clock_range(t, width=30):
    local=datetime.fromtimestamp(t,NY)
    minute=local.hour*60+local.minute//width*width
    return f'{minute//60:02d}:{minute%60:02d}'


def location(memory,price):
    zones=memory.get('regions',[])
    region=next((r for r in zones if r['low']<=price<r['high']),None)
    edge=min(((abs(price-r[k]),r['id'],r[k]) for r in zones for k in ('low','high')),default=(None,None,None))
    return (region['id'] if region else 'outside measured structure'),edge


def pressure_contacts(day,side):
    flag='pressureStateLong' if side>0 else 'pressureStateShort'
    which='upper' if side>0 else 'lower'
    output={}
    for key,regions in day['pressure'].items():
        at=stamp(key)
        bar=day['bars'].get(at-300)
        if bar is None:
            continue
        for region in regions.values():
            if (region['side']==which and region.get(flag)=='OPPOSING' and region['qualified']
                    and region['low']<=bar['close']<=region['high']):
                output.setdefault(at,[]).append(region['regionId'])
    return output


def intraday_vwap_loss(day,start,side):
    pv=volume=0.
    for t,b in day['bars'].items():
        volume+=b['volume']; pv+=b['volume']*(b['high']+b['low']+b['close'])/3
        if t>=start and volume and side*(b['close']-pv/volume)<0:
            return t+300
    return None


def boundary_events(record,day):
    start=stamp(record['time']); side=int(record['side']); previous=None
    memory=day['memory'] or {}; margin=memory.get('harvestDepth')
    opposing=[r for r in memory.get('regions',()) if r['side']==('upper' if side>0 else 'lower')]
    if not margin or not opposing:
        return
    seen=set(); bars=day['bars']
    for t in range(start,day['close']-3600,300):
        b=bars[t]; at=t+300
        if t-3300<day['first'] or previous is None:
            previous=b['close']; continue
        eligible=[]
        for region in opposing:
            edge=region['low'] if side>0 else region['high']
            gap=side*(edge-b['close'])
            for label,on in (('approach',0<gap<=margin and not b['low']<=edge<=b['high']),
                             ('touch',b['low']<=edge<=b['high']),
                             ('cross',side*(b['close']-edge)>0 and side*(previous-edge)<=0)):
                if on and label not in seen:
                    eligible.append((label,abs(edge-b['close']),region['id'],edge))
        previous=b['close']
        for label in ('approach','touch','cross'):
            event=min((e for e in eligible if e[0]==label),default=None)
            if event is None:
                continue
            seen.add(label)
            previous_hour=[bars[x] for x in range(at-3600,at,300)]
            next_hour=[bars[x] for x in range(at,at+3600,300)]
            past_range=max(b['high'] for b in previous_hour)-min(b['low'] for b in previous_hour)
            next_range=max(b['high'] for b in next_hour)-min(b['low'] for b in next_hour)
            quote=bars[at]['open']
            next_price=next_hour[-1]['close']
            movement=side*(next_price-quote)
            prior_move=side*(quote-previous_hour[0]['open'])
            adverse=max(0.,quote-min(b['low'] for b in next_hour) if side>0 else max(b['high'] for b in next_hour)-quote)
            yield dict(ticker=record['ticker'],session=record['session'],method=record['method'],event=label,
                time=iso(at),region=event[2],edge=event[3],distance=event[1],followThrough=movement>0,reversal=movement<0,
                volatilityExpansion=next_range>past_range,lessMomentum=movement<prior_move,
                nextHourBps=10000*movement/quote,nextHourAdverseBps=10000*adverse/quote)


def path_row(record,day,hourly):
    start=stamp(record['time']); closing=day['close']; cutoff=closing-1800
    bars=day['bars']; memory=day['memory'] or {}; entry=float(record['price']); ref=float(record['reference']); side=int(record['side'])
    data=[(t+300,bars[t]) for t in range(start,closing,300)]
    market_pressure=pressure_contacts(day,side)
    first_pressure=min((t for t in market_pressure if t>=start),default=None)
    vwap_loss=intraday_vwap_loss(day,start,side)
    first_touch=next((t for t,b in data if side*((b['low'] if side>0 else b['high'])-entry)<0),None)
    first_adverse=persist_failure(data,entry,side)
    back_inside=persist_failure(data,ref,side)
    region,edge=location(memory,entry)
    fail_price=bars[first_adverse-300]['close'] if first_adverse else None
    fail_region,fail_edge=location(memory,fail_price) if fail_price is not None else (None,(None,None,None))
    end=first_adverse or closing
    best=max([0.,*(side*((bar['high'] if side>0 else bar['low'])-entry) for t,bar in data if t<=end)])
    opposing=[r for r in memory.get('regions',()) if r['side']==('upper' if side>0 else 'lower')]
    boundary_hit=next((t for t,b in data if any(b['low']<=r['high'] and b['high']>=r['low'] for r in opposing)),None)
    atr=memory.get('atr')
    mse=[(side*((b['high'] if side>0 else b['low'])-entry),t) for t,b in data]
    height,peak_time=max(mse,key=lambda p:(p[0],-p[1]))
    row=dict(ticker=record['ticker'],session=record['session'],method=record['method'],entry=record['time'],side=side,
        strict=record['strict'],firstAdverse=iso(first_adverse) if first_adverse else None,
        firstAdverseMove=iso(first_touch) if first_touch else None,
        maximumFavorableAt=iso(peak_time) if height>0 else None,maximumFavorableBps=10000*max(height,0.)/entry,
        firstVWAPLoss=iso(vwap_loss) if vwap_loss else None,
        firstOpposingPressure=iso(first_pressure) if first_pressure else None,
        minutesToFirstAdverse=(first_adverse-start)/60 if first_adverse else None,
        firstTwoClosesBackThroughOpeningBoundary=iso(back_inside) if back_inside else None,
        regionAtEntry=region,nearestEntryEdge=edge[1],entryDistanceDollar=edge[0],entryDistanceATR=divide(edge[0],atr) if edge[0] is not None else None,
        regionAtFailure=fail_region,nearestFailureEdge=fail_edge[1],failureDistanceDollar=fail_edge[0],
        failureDistanceATR=divide(fail_edge[0],atr) if fail_edge[0] is not None else None,
        opposingRegionTouched=iso(boundary_hit) if boundary_hit else None,
        opposingRegionBeforeAdverse=bool(boundary_hit is not None and (first_adverse is None or boundary_hit<=first_adverse)),
        bestBeforeAdverseBps=10000*best/entry,closeCorrect=side*(day['officialClose']-entry)>0,
        recoveredByClose=bool(first_adverse and side*(day['officialClose']-entry)>0))
    if start>=cutoff:
        return row,[]
    def net(price):
        return 10000*(side*(price-entry)-FEE*(entry+price))/entry
    timed_net=net(bars[cutoff]['open'])
    review=[]
    for indicator in INDICATORS:
        first=None
        for h in hourly:
            if not start<h['time']<cutoff:
                continue
            supports={
                'VWAP':None if h['vwap'] is None else sign(h['close']-h['vwap']),
                'Bollinger midpoint':None if h['bollinger'] is None else sign(h['close']-h['bollinger']),
                'MACD':None if h['macd'] is None else sign(h['macd']),
                'Supertrend':None if h['supertrend'] is None else 1 if h['supertrend']['direction']=='up' else -1,
                'signed Kaufman ER':None if h['efficiency'] is None else sign(h['efficiency']),
                'Market Memory pressure':-side if h['time'] in market_pressure else None,
            }
            supports['VWAP + MACD']=supports['VWAP'] if supports['VWAP']==supports['MACD'] else None
            supports['VWAP + Supertrend']=supports['VWAP'] if supports['VWAP']==supports['Supertrend'] else None
            if supports[indicator]==-side:
                first=h['time']
                break
        exit_at=first or cutoff
        exit_price=bars[exit_at]['open']
        actual=net(exit_price)
        remainder=max([0.,*(side*((b['high'] if side>0 else b['low'])-exit_price)
                              for at,b in data if first and first<at<=cutoff)])
        loss_avoided=max(0.,-timed_net)-max(0.,-actual)
        review.append(dict(ticker=record['ticker'],session=record['session'],method=record['method'],indicator=indicator,
            early=first is not None,decision=iso(first) if first else None,
            beforeConfirmedAdverse=bool(first and first_adverse and first<=first_adverse),
            falseReversal=bool(first and (first_adverse is None or first_adverse>cutoff)),
            detectionDelayMinutes=(first-first_adverse)/60 if first and first_adverse else None,
            timedNetBps=timed_net,indicatorNetBps=actual,bpsChange=actual-timed_net,
            lossAvoidedBps=loss_avoided,forgoneWinningBps=max(0.,max(0.,timed_net)-max(0.,actual)),
            lossWeightedChangeBps=actual-timed_net+loss_avoided,
            remainingFavorableBps=10000*remainder/entry,occupationMinutes=(exit_at-start)/60,
            capitalMinutesReleased=(cutoff-exit_at)/60))
    return row,review


def matched_checkpoints(event,day):
    t=stamp(event['time']); opening=day['first']; close=day['close']; entry=float(event['price']); side=int(event['side'])
    checkpoints=(('13:30',opening+14400),('14:30',opening+18000),('15:30',opening+21600),('official close',close))
    if t>=checkpoints[0][1] or close!=opening+23400:
        return
    for label,at in checkpoints:
        px=day['officialClose'] if at==close else day['bars'][at]['open']
        gross=side*(px-entry)
        yield label,(10000*(gross-FEE*(entry+px))/entry),(at-t)/3600,gross>0


def main():
    _,markets=inputs()
    hourly={ticker:hourly_indicators(ticker,m['days']) for ticker,m in markets.items()}
    records=[]; exits=[]; windows=defaultdict(Counter); profiles=defaultdict(Counter)
    daily_count=[]; boundaries=[]; confusion=defaultdict(Counter); outcomes={}; fixed=defaultdict(Counter)
    for ticker,source in markets.items():
        for session,day in source['days'].items():
            value=day.get('count')
            valid=bool(day.get('cutoff') and stamp(day['cutoff'])<day['first'] and value not in (None,0))
            actual=sign(day['officialClose']-day['previous']['close'])
            daily_count.append(dict(ticker=ticker,session=session,count=value,available=valid,actual=actual,
                correct=valid and sign(value)==actual))
            outcomes[ticker,session]=dict(ticker=ticker,session=session,opening='no confirmed breakout',
                failedBreakout=False,confirmedMarketReversal=False)
    for event in decisions():
        symbol,session=event['ticker'],event['session']
        day=markets[symbol]['days'][session]
        row,alternatives=path_row(event,day,hourly[symbol][session]); records.append(row); exits.extend(alternatives)
        if event['method'] in (PRIMARY,'Price acceptance only 30m occupancy'):
            boundaries.extend(boundary_events(event,day))
        t=stamp(event['time']); first=stamp(row['firstAdverse']) if row['firstAdverse'] else None
        result=outcomes[symbol,session]
        if event['method']==PRIMARY:
            result.update(opening='confirmed bullish breakout' if int(event['side'])>0 else 'confirmed bearish breakout',
                          openingConfirmedAt=event['time'],failedBreakout=bool(row['firstTwoClosesBackThroughOpeningBoundary']),
                          breakFailureAt=row['firstTwoClosesBackThroughOpeningBoundary'])
        if event['method']=='Opening reversal 30m occupancy':
            result.update(confirmedMarketReversal=True,reversalAt=event['time'],reversalSide=int(event['side']))
        for cohort in (symbol,'ALL',f"ALL {'Jul-Nov' if session>=SPLIT else 'Dec-Jun'}"):
            sample=profiles[cohort,event['method']]
            sample.update(entries=1,reversed=first is not None,recovered=row['recoveredByClose'],
                           opposingContactBeforeAdverse=row['opposingRegionBeforeAdverse'])
            for check in range(day['first']+1800,day['close']+1,1800):
                if check<=t:
                    continue
                slot=windows[cohort,event['method'],clock_range(check)]
                quote=day['bars'][check-300]['close']
                previous=check-1800
                at_risk=first is None or first>previous
                slot.update(opened=1,atRisk=at_risk,firstAdverse=bool(first and previous<first<=check),
                    neverAdverseByCheckpoint=first is None or first>check,
                    correct=int(event['side'])*(quote-float(event['price']))>0)
            count=day.get('count')
            if count is not None and count!=0 and day.get('cutoff') and stamp(day['cutoff'])<day['first']:
                end_price=day['officialClose']
                for context,origin in (('same entry quote',float(event['price'])),('same prior close',day['previous']['close'])):
                    truth=sign(end_price-origin)
                    market_right=truth==int(event['side']); count_right=truth==sign(count)
                    label={(True,True):'A both correct',(True,False):'B market only',
                           (False,True):'C Count only',(False,False):'D both incorrect'}[market_right,count_right]
                    confusion[cohort,event['method'],context][label]+=1
            if event['method']==PRIMARY:
                for phase,ret,holding,correct in matched_checkpoints(event,day):
                    for mode in ('market-only','strict') if event['strict']=='validated' else ('market-only',):
                        fixed[cohort,mode,phase].update(n=1,correct=int(correct),hours=holding,
                            profits=max(0.,ret),losses=max(0.,-ret))
    write_csv('unified-opening-lifecycle.csv',records)
    write_csv('unified-opening-hourly-exits.csv',exits)
    write_csv('unified-opening-daily-count.csv',daily_count)
    write_csv('unified-opening-session-outcomes.csv',outcomes.values())
    write_csv('unified-opening-zone-contacts.csv',boundaries)
    write_csv('unified-opening-matched-capital-checkpoints.csv',(dict(ticker=t,policy=m,checkpoint=c,signals=n['n'],
        directionAccuracy=n['correct']/n['n'],grossProfitBpsPerSignal=n['profits']/n['n'],grossLossBpsPerSignal=n['losses']/n['n'],
        netBpsPerSignal=(n['profits']-n['losses'])/n['n'],lossWeightedBpsPerSignal=(n['profits']-2*n['losses'])/n['n'],
        occupationHours=n['hours']/n['n'],dollarsPer1000CapitalHour=(n['profits']-n['losses'])/n['hours']/10)
        for (t,m,c),n in sorted(fixed.items())))
    write_csv('unified-opening-count-correctness-matrix.csv',(dict(ticker=t,method=m,reference=r,
        bothCorrect=n['A both correct'],marketOnly=n['B market only'],countOnly=n['C Count only'],bothIncorrect=n['D both incorrect'])
        for (t,m,r),n in sorted(confusion.items())))
    write_csv('unified-opening-direction-clock.csv',(dict(ticker=t,method=m,windowEnding=c,**row,
        failureRate=divide(row['firstAdverse'],row['atRisk']),correctRate=divide(row['correct'],row['opened']))
        for (t,m,c),row in sorted(windows.items())))
    write_csv('unified-opening-lifecycle-summary.csv',(dict(ticker=t,method=m,**row)
        for (t,m),row in sorted(profiles.items())))
    summary=defaultdict(list)
    for row in exits:
        for cohort in (row['ticker'],'ALL',f"ALL {'Jul-Nov' if row['session']>=SPLIT else 'Dec-Jun'}"):
            summary[cohort,row['method'],row['indicator']].append(row)
    write_csv('unified-opening-hourly-exit-summary.csv',(dict(ticker=t,method=m,indicator=i,cases=len(rs),
        early=sum(r['early'] for r in rs),beforeAdverse=sum(r['beforeConfirmedAdverse'] for r in rs),
        falseReversals=sum(r['falseReversal'] for r in rs),
        medianDetectionDelayMinutes=median(delays) if (delays:=[r['detectionDelayMinutes'] for r in rs if r['detectionDelayMinutes'] is not None]) else None,
        meanLossAvoidedBps=fmean(r['lossAvoidedBps'] for r in rs),meanForgoneWinningBps=fmean(r['forgoneWinningBps'] for r in rs),
        lossWeightedImprovementBps=fmean(r['lossWeightedChangeBps'] for r in rs),
        meanRemainingFavorableBps=fmean(r['remainingFavorableBps'] for r in rs),
        averageOccupationMinutes=fmean(r['occupationMinutes'] for r in rs),
        averageCapitalMinutesReleased=fmean(r['capitalMinutesReleased'] for r in rs),
        improvementBps=fmean(r['bpsChange'] for r in rs),netBps=fmean(r['indicatorNetBps'] for r in rs),
        fixedBps=fmean(r['timedNetBps'] for r in rs)) for (t,m,i),rs in sorted(summary.items())))
    print('Archive',len(daily_count),'clock traces',len(records),'hourly exit comparisons',len(exits),flush=True)


if __name__=='__main__':
    main()
