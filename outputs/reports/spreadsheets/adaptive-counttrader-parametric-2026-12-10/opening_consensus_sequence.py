# Entity: Trading
# Relationship: Measures same-clock agreement of saved opening strategies and causal five-to-fifteen-minute staged confirmation.
import csv
import argparse
from collections import defaultdict,deque
from math import isfinite
from pathlib import Path
from statistics import fmean,median

from opening_entry_benchmark import make_days
from study_inputs import FEE,NATIVE,OUT,SPLIT,SYMBOLS,divide,episode,iso,read,sign,stamp,write_csv,write_json

COHORTS={
    'opening bias':('Brusco Opening Bias','Pderer ORB'),
    'range acceptance':('Stocks in Play','Pderer ORB','Bateman ORB','Existing CountTrader'),
    'retest':('Saarva ORB','Ascendro Break and Retest'),
    'trend persistence':('Noise Area Momentum','VWAP Trend','VWAP Reclaim'),
    'gap context':('Gap Continuation',),
    'opening reversal':('Gap Fade','Opening Gap Reversal'),
    'late entry':('Opening Session Momentum',),
}


def csv_input(name):
    with (OUT/name).open(encoding='utf-8-sig',newline='') as stream:
        yield from csv.DictReader(stream)


def archive():
    directions=defaultdict(set)
    fills=defaultdict(dict)
    for row in csv_input('opening-signal-paths.csv'):
        family=row['family']
        if family in NATIVE:
            directions[row['symbol'],row['session']].add((int(row['time']),family,int(row['side'])))
    for row in csv_input('opening-entry-matched-outcomes.csv'):
        if row['source']=='first executed native entry' and row['target']=='60m':
            fills[row['symbol'],row['session']][row['family']]=(stamp(row['entryTime']),int(row['side']))
    return directions,fills


def original_clock_study():
    sessions,markets,_=make_days()
    signals,_=archive()
    fills=defaultdict(dict)
    for item in csv_input('opening-entry-native-cutoff-coverage.csv'):
        symbol,family=item['symbol'],item['family']
        for raw in read(Path(item['receipt']))['trades']:
            trade=episode(raw,symbol,family,item['variant'])
            key=symbol,trade['session']
            marker=trade['entry'],trade['direction']
            fills[key][family]=min(marker,fills[key].get(family,marker))

    measured=defaultdict(list)
    for row in csv_input('liquidity-region-observations.csv'):
        if row['minutes'] not in ('15','30') or row['session'] not in sessions:
            continue
        if not all(row[k] for k in ('intensity','pressure','occupiedBars','estimatedInsideVolume')):
            continue
        intensity,pressure=float(row['intensity']),float(row['pressure'])
        occupied=int(row['occupiedBars'])
        if isfinite(intensity) and isfinite(pressure) and intensity>0 and occupied>0 and float(row['estimatedInsideVolume'])>0:
            measured[row['ticker'],row['session'],int(row['minutes'])].append((int(row['seconds']),occupied))

    availability=defaultdict(list)
    final_events=[]
    for symbol,days in markets.items():
        for session,day in sorted(days.items()):
            if session not in sessions:
                continue
            key=symbol,session
            start=stamp(day['bars'][0]['timestamp'])
            known=defaultdict(list)
            for t,family,side in sorted(signals[key]):
                known[family].append((t,side))
            for family in NATIVE:
                for kind,series in (('native signal',known[family]),('native first fill',[fills[key][family]] if family in fills[key] else [])):
                    if series:
                        availability[symbol,family,kind].append((series[0][0]-start)/60)
            for tf in (15,30):
                region=measured[symbol,session,tf]
                for label,min_visits in (('measured region',1),('at least three occupied 5m bars',3)):
                    eligible=[t for t,n in region if n>=min_visits]
                    if eligible:
                        availability[symbol,f'{tf}m liquidity zone',label].append((min(eligible)-start)/60)

            scout_time=start+300
            side=latest_at(signals[key],scout_time).get('Brusco Opening Bias',0)
            pderer,entered_side=fills[key].get('Pderer ORB',(0,0))
            if not side or side!=entered_side or pderer<=scout_time:
                continue
            availability[symbol,'Brusco then later Pderer fill','ordered observation'].append((pderer-start)/60)
            retests=[t for bot in COHORTS['retest'] for t,signal_side in known[bot] if signal_side==side and t>pderer]
            if not retests:
                continue
            retest=min(retests)
            availability[symbol,'Above then Saarva or Ascendro signal','ordered observation'].append((retest-start)/60)
            next_bateman=[t for t,signal_side in known['Bateman ORB'] if signal_side==side and t>retest]
            if not next_bateman:
                continue
            confirmation=min(next_bateman)
            availability[symbol,'Above then Bateman signal','ordered observation'].append((confirmation-start)/60)
            allowed=set()
            for index,bar in enumerate(day['bars'][1:],1):
                at=stamp(bar['timestamp'])
                if at<confirmation or index>=len(day['bars'])-6:
                    continue
                quote=bar['open']
                boundary=(max(x['high'] for x in day['bars'][:6]) if side>0 else min(x['low'] for x in day['bars'][:6]))
                if side*(quote-boundary)<0 or not forecasts_agree(side,quote,day,at):
                    continue
                for tf in (15,30):
                    if tf in allowed or not any(t<=at for t,_ in measured[symbol,session,tf]):
                        continue
                    allowed.add(tf)
                    method=f'Above then {tf}m zone, Count, and median agree outside 30m range'
                    availability[symbol,method,'ordered observation'].append((at-start)/60)
                    future=day['bars'][index+12]['open'] if index+12<len(day['bars']) else None
                    final_events.append(dict(ticker=symbol,session=session,zoneMinutes=tf,decision=iso(at),
                        pdererFill=iso(pderer),laterSaarvaOrAscendroSignal=iso(retest),batemanSignal=iso(confirmation),
                        side=side,quote=quote,nextHourQuote=future,correctNextHour=(side*(future-quote)>0) if future is not None else None))
                if len(allowed)==2:
                    break

    ordered=[]
    for (family,kind) in sorted({(family,kind) for _,family,kind in availability}):
        for symbol in (*SYMBOLS,'ALL'):
            values=(availability[symbol,family,kind] if symbol!='ALL' else
                    [x for ticker in SYMBOLS for x in availability[ticker,family,kind]])
            ordered.append(dict(ticker=symbol,check=family,evidence=kind,openings=len(values),
                by1000=sum(t<=30 for t in values),earliestMinutesFromOpen=min(values) if values else None,
                medianMinutesFromOpen=median(values) if values else None,latestMinutesFromOpen=max(values) if values else None))
    write_csv('opening-original-clock-availability.csv',ordered)
    write_csv('opening-original-clock-outcomes.csv',final_events)
    for row in ordered:
        if row['ticker']=='ALL':
            print(row,flush=True)


def native_chronology(sessions, markets, directions, native):
    counts=defaultdict(int)
    stages=defaultdict(int)
    for symbol,days in markets.items():
        for date,raw in days.items():
            if date not in sessions:
                continue
            key=symbol,date
            at_five,at_fifteen,deadline=(stamp(raw['bars'][i]['timestamp']) for i in (1,3,6))
            observed=directions[key]
            fills=native[key]
            for family in NATIVE:
                for label,clock in (('09:35',at_five),('09:45',at_fifteen),('10:00',deadline)):
                    counts[symbol,family,label,'saved directional observation']+=int(any(
                        name==family and t<=clock for t,name,_ in observed))
                    counts[symbol,family,label,'native first fill']+=int(family in fills and fills[family][0]<=clock)
            opening=latest_at(observed,at_five).get('Brusco Opening Bias',0)
            pderer_time,pderer_side=fills.get('Pderer ORB',(0,0))
            boundary=bool(opening and pderer_side==opening and at_five<pderer_time<=deadline)
            retest=boundary and any(
                pderer_time<t<=deadline and side==opening for family,(t,side) in fills.items()
                if family in COHORTS['retest'])
            full_order=retest and any(
                t<=deadline and side==opening for family,(t,side) in fills.items() if family=='Bateman ORB')
            for asset in (symbol,'ALL'):
                stages[asset,'All openings']+=1
                stages[asset,'Brusco bias by 09:35']+=bool(opening)
                stages[asset,'Brusco then a later same-side Pderer fill']+=boundary
                stages[asset,'Brusco then Pderer then a later Saarva or Ascendro fill']+=retest
                stages[asset,'Above plus a native Bateman fill by 10:00']+=full_order
    return ([dict(ticker=s,bot=b,clock=c,evidence=e,observations=n) for (s,b,c,e),n in counts.items()],
            [dict(ticker=s,stage=stage,openings=n) for (s,stage),n in stages.items()])


def majority(votes,minimum=2):
    return sign(sum(votes)) if len(votes)>=minimum else 0


def latest_at(signals, at):
    latest=defaultdict(set)
    times={}
    for t,family,value in signals:
        if t>at or t<times.get(family,0):
            continue
        if t!=times.get(family):
            latest[family].clear()
            times[family]=t
        latest[family].add(value)
    return {key:next(iter(values)) for key,values in latest.items() if len(values)==1}


def zone_ready(zones,ticker,session,at):
    # Use the 15-minute clock at both decisions. Upgrade is a separately measured policy.
    choices=[r for r in zones[ticker,session,15] if r['t']<=at]
    return choices[-1] if choices else None


def forecasts_agree(side,entry,raw,at):
    cutoff=raw.get('cutoff')
    count=raw.get('count'); price=raw.get('median')
    return bool(side and cutoff and stamp(cutoff)<at and count is not None and price is not None
                and side*count>0 and side*(price-entry)>0)


def outcome(symbol,date,bars,slot,method,side,**extra):
    price=bars[slot]['open']
    for target,index in [('next 60 minutes',slot+12),('day cutoff',len(bars)-6)]:
        actual=bars[index]['open']
        drift=sign(actual-price)
        yield dict(symbol=symbol,session=date,entryTime=bars[slot]['timestamp'],
            minute=slot*5,method=method,chosenSide=side,actualSide=drift,correct=bool(side and side==drift),
            target=target,entryPrice=price,targetPrice=actual,
            netBps=10000*(side*(actual-price)-FEE*(actual+price))/price if side else None,**extra)


def snapshot_rows(symbol,date,raw,signals,native,zones):
    bars=raw['bars']
    for slot in (3,6):
        at=stamp(bars[slot]['timestamp']); quote=bars[slot]['open']
        votes=latest_at(signals,at)
        executed={family:side for family,(t,side) in native.items() if t<=at}
        range_vote=majority([executed[f] for f in COHORTS['range acceptance'] if f in executed],1)
        retest_vote=majority([executed[f] for f in COHORTS['retest'] if f in executed],1)
        trend_vote=majority([votes[f] for f in COHORTS['trend persistence'] if f in votes],1)
        independent=[q for q in (range_vote,retest_vote,trend_vote) if q]
        consensus=range_vote if range_vote and len(independent)>=2 and all(q==range_vote for q in independent) else 0
        ready=zone_ready(zones,symbol,date,at)
        methods={
            'All 14 available signals, majority of at least two':majority(list(votes.values())),
            'All 14 available signals, unanimous with at least two':next(iter(votes.values())) if len(votes)>=2 and len(set(votes.values()))==1 else 0,
            'Native entries by the clock, majority of at least two':majority(list(executed.values())),
            'Range acceptance and a separate agreeing family':consensus,
            'Range plus independent family plus matching Count and median':consensus if forecasts_agree(consensus,quote,raw,at) else 0,
            'Range plus independent family plus Count, median and ready zone':consensus if ready and forecasts_agree(consensus,quote,raw,at) else 0,
            'Always long':1,
            **{'Bot / '+family:votes.get(family,0) for family in NATIVE},
        }
        for method,side in methods.items():
            yield from outcome(symbol,date,bars,slot,method,side,clock='09:45' if slot==3 else '10:00',
                signalsAvailable=len(votes),nativeEntriesAvailable=len(executed),
                rangeVote=range_vote,retestVote=retest_vote,trendVote=trend_vote,zoneReady=bool(ready))


SEQUENCE=(
    'Sequence 5m context → price break → 15m close',
    'Sequence plus early breakout-bar volume',
    'Sequence plus close, volume and later hold/retest',
    'Sequence plus Count, median and ready 15m zone',
    'Sequence plus all timed checks and ready zone',
    'Repeated five-minute checks finish before the 15m zone decision',
)


def sequence_rows(symbol,date,raw,zones,volume):
    bars=raw['bars']; hi=bars[0]['high']; lo=bars[0]['low']
    scout=sign(bars[0]['close']-bars[0]['open'])
    fired=set()
    for slot in (3,6):
        quote=bars[slot]['open']; at=stamp(bars[slot]['timestamp']); known_close=bars[slot-1]['close']
        side=1 if known_close>hi and quote>=hi else -1 if known_close<lo and quote<=lo else 0
        # Exclude the component five-minute bar that closes at the same instant as the 15-minute candle.
        earlier=range(1,slot-1)
        prices=[i for i in earlier if side and (bars[i]['close']>hi if side>0 else bars[i]['close']<lo)]
        first_break=prices[0] if prices else None
        volume_ok=any(len(volume[i])==14 and bars[i]['volume']>=1.2*median(volume[i]) for i in prices)
        edge=hi if side>0 else lo
        retested=bool(first_break is not None and (bars[slot-1]['low']<=edge if side>0 else bars[slot-1]['high']>=edge))
        held=bool(first_break is not None and slot-2 in prices)
        proof=held or retested
        # A breakout that closes back inside the range must establish a fresh sequence.
        run=[]
        for i in earlier:
            if i in prices:
                run.append(i)
            else:
                run.clear()
        repeated=any(len(volume[i])==14 and bars[i]['volume']>=1.2*median(volume[i])
                     and any(j>i for j in run) for i in run)
        stages=bool(side and side==scout and first_break is not None)
        ready=zone_ready(zones,symbol,date,at)
        agreements=bool(ready and forecasts_agree(side,quote,raw,at))
        arms=(stages,stages and volume_ok,stages and volume_ok and proof,stages and agreements,
              stages and volume_ok and proof and agreements,stages and repeated and agreements)
        for method,allowed in zip(SEQUENCE,arms,strict=True):
            if allowed and method not in fired:
                fired.add(method)
                yield from outcome(symbol,date,bars,slot,method,side,clock='sequential',
                    earlyFive=scout,breakingCandle=bars[first_break]['availableAfter'],tradedAt=iso(at),
                    volumeConfirmed=volume_ok,retest=retested,heldOutside=held,zoneReady=bool(ready))


def stats(rows, name, clock, period, target, tickers):
    trades=[row for row in rows if row['chosenSide']]
    longs=[row for row in trades if row['chosenSide']==1]
    shorts=[row for row in trades if row['chosenSide']==-1]
    long=divide(sum(row['correct'] for row in longs),len(longs))
    short=divide(sum(row['correct'] for row in shorts),len(shorts))
    return dict(method=name,clock=clock,period=period,target=target,ticker=tickers,openings=len(rows),
                calls=len(trades),coverage=divide(len(trades),len(rows)),correct=sum(r['correct'] for r in trades),
                accuracy=divide(sum(r['correct'] for r in trades),len(trades)),longN=len(longs),shortN=len(shorts),
                balancedAccuracy=(long+short)/2 if long is not None and short is not None else None,
                meanNetBps=fmean(r['netBps'] for r in trades) if trades else None)


def main():
    args=argparse.ArgumentParser()
    args.add_argument('--staged-only',action='store_true')
    args.add_argument('--native-clocks',action='store_true')
    options=args.parse_args()
    if options.native_clocks:
        original_clock_study()
        return
    sessions,markets,zones=make_days()
    directions,native=archive() if not options.staged_only else ({},{})
    rows=[]
    for symbol,data in markets.items():
        volume=defaultdict(lambda:deque(maxlen=14))
        for date,raw in sorted(data.items()):
            symday=symbol,date
            if date in sessions:
                if not options.staged_only:
                    rows.extend(snapshot_rows(symbol,date,raw,directions[symday],native[symday],zones))
                sequence=list(sequence_rows(symbol,date,raw,zones,volume))
                rows.extend(sequence)
                seen={row['method'] for row in sequence}
                for method in SEQUENCE:
                    if method not in seen:
                        rows.extend(outcome(symbol,date,raw['bars'],6,method,0,clock='sequential',zoneReady=False))
            for i,b in enumerate(raw['bars'][:6]):
                volume[i].append(b['volume'])
    combined=defaultdict(list)
    common=defaultdict(dict)
    for row in rows:
        period='Jul–Nov' if row['session']>=SPLIT else 'Dec–Jun'
        for segment in ('full year',period):
            combined[row['method'],row['clock'],segment,row['target'],'ALL'].append(row)
            combined[row['method'],row['clock'],segment,row['target'],row['symbol']].append(row)
        if row['method'].startswith('Bot / ') and row['target']=='next 60 minutes' and row['chosenSide']:
            common[row['symbol'],row['session'],row['clock']][row['method'][6:]]=row['chosenSide']
    metrics=[stats(subset,*key) for key,subset in combined.items()]
    if options.staged_only:
        write_csv('opening-sequence-repeated-five-minute.csv',metrics)
        write_csv('opening-sequence-repeated-five-minute-events.csv',rows)
        for row in metrics:
            if row['ticker']=='ALL' and row['period']=='full year' and row['target']=='next 60 minutes':
                print(row,flush=True)
        return
    write_csv('same-clock-opening-consensus.csv',metrics)
    write_csv('same-clock-opening-consensus-events.csv',rows)
    chronology,stages=native_chronology(sessions,markets,directions,native)
    write_csv('opening-bot-clock-coverage.csv',chronology)
    write_csv('opening-native-ordered-confirmations.csv',stages)
    exact_all=sum(len(v)==len(NATIVE) for (s,d,c),v in common.items() if c=='10:00')
    pair=[]
    for left,right in [('Pderer ORB','Brusco Opening Bias'),('VWAP Trend','VWAP Reclaim'),
                       ('Stocks in Play','Pderer ORB'),('Saarva ORB','Ascendro Break and Retest')]:
        seen=[v[left]==v[right] for (_,_,c),v in common.items() if c=='10:00' and left in v and right in v]
        pair.append(dict(botA=left,botB=right,matchedOpenings=len(seen),sameDirection=divide(sum(seen),len(seen))))
    write_csv('same-clock-opening-pair-overlap.csv',pair)
    write_json('opening-sequence-research.json',dict(sessions=len(sessions),tickers=list(SYMBOLS),
        comparableAll14By10=exact_all,sourceRoles=COHORTS,
        method='Common observations at 09:45 and 10:00 Eastern with outcomes from the same quote to the following hour or the day cutoff. One most recent eligible archived direction per bot. Actual order entry is counted separately.',
        sequence='First five-minute opening direction, a distinct completed five-minute range break before the decision, then a completed 15-minute candle outside the frozen range. Compare volume and persistence as sequential evidence. Count, median and region readiness are applied before the hypothetical opening quote.',
        missing='The first 1-minute strategy cannot be graded with the retained 5-minute market archive.',
        limitations='This compares quoted directional movement after 5 bp each way. Periods were previously inspected and this is not independent validation.',
        duplicateEvidence=pair))
    print('sessions',len(sessions)*len(SYMBOLS),'complete simultaneous all-14 votes',exact_all,flush=True)
    print('pair overlap',pair,flush=True)
    for row in metrics:
        if (row['ticker']=='ALL' and row['period']=='full year' and row['target']=='next 60 minutes'
                and (row['clock']=='10:00' or row['clock']=='sequential')):
            print(ascii(row),flush=True)


if __name__=='__main__':
    main()
