# Entity: Trading
# Relationship: Benchmarks first-half-hour breakout confirmation against the saved native opening strategies on the same target clock.
import csv
from collections import defaultdict,deque
from math import sqrt
from statistics import fmean,median

from staged_breakout_and_trailing import sweep_evidence
from study_inputs import (ANNUAL,FEE,NATIVE,OPENING,OUT,PUBLIC,SPLIT,SUFFIX,SYMBOLS,divide,episode,
                          read,sign,stamp,write_csv,write_json)

MIN_METHODS_PER_SIDE=10
DEADLINE=30
OUTCOME_MINUTES=60
METHODS=(
    'touch then executable outside','confirmed close','close + opening RVOL','close + breakout RVOL',
    'close + VWAP','close + VWAP and EMA9','two closes outside','boundary retest','midpoint retest then break',
    'opposite sweep then break','both sides swept','quiet after both sweeps',
    'zone + Count only','zone + Count + breakout RVOL','zone + Count + hold or retest',
    'zone + Count + one sweep','zone + Count + strict sweeps and calm',
    'zone + Count + breakout RVOL + pressure','zone + Count + clear active zone',
    'zone + Count + two evidence families','zone + Count + three evidence families',
)


def make_days():
    scope=read(ANNUAL/'scope.json')
    sessions=set(scope['scoredSessions'])
    days={}
    for ticker in SYMBOLS:
        source=read(OPENING/f'{ticker}-evidence.json.gz')['days']
        days[ticker]={date:row for date,row in source.items() if date<=scope['scoredSessions'][-1]}
    zones=defaultdict(list)
    with (OUT/'liquidity-region-observations.csv').open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            tf=int(row['minutes'])
            if tf not in (5,15,30) or row['session'] not in sessions or not row['intensity'] or not row['pressure']:
                continue
            bounds=(float(row['low']),float(row['high']))
            if float(row['estimatedInsideVolume'])<=0 or bounds[0]>=bounds[1]:
                continue
            zones[row['ticker'],row['session'],tf].append(dict(
                t=int(row['seconds']),low=bounds[0],high=bounds[1],pressure=float(row['pressure']),
                intensity=float(row['relativeIntensity']) if row['relativeIntensity'] else None))
    for series in zones.values():
        series.sort(key=lambda x:x['t'])
    return sessions,days,zones


def opening_candidates(raw,volumes,opening_volumes,ranges,zones,ticker,session,range_minutes):
    bars=raw['bars']; n=range_minutes//5
    first=bars[:n]; lo=min(x['low'] for x in first); hi=max(x['high'] for x in first)
    mid=(lo+hi)/2
    available=opening_volumes[range_minutes]
    opening_rvol=divide(sum(x['volume'] for x in first),median(available)) if len(available)==14 else None
    cum_volume=sum(b['volume'] for b in first)
    pv=sum((b['high']+b['low']+b['close'])/3*b['volume'] for b in first)
    start=stamp(bars[0]['timestamp'])
    initial_count=raw['count'] if stamp(raw['cutoff'])<start else None
    direction_breaks={-1:[],1:[]}
    midpoint_seen={-1:False,1:False}
    ema=first[0]['close']
    for bar in first[1:]:
        ema+=.2*(bar['close']-ema)
    used=set()
    for i in range(n,min(DEADLINE//5,len(bars)-1)):
        bar=bars[i]; entry=bars[i+1]; at=stamp(entry['timestamp'])
        cum_volume+=bar['volume']
        pv+=(bar['high']+bar['low']+bar['close'])/3*bar['volume']
        vwap=divide(pv,cum_volume)
        ema+=.2*(bar['close']-ema)
        side=1 if bar['close']>hi else -1 if bar['close']<lo else 0
        up=bar['high']>hi; down=bar['low']<lo
        touched=1 if up and not down else -1 if down and not up else 0
        observed=volumes[i]
        impulse=divide(bar['volume'],median(observed)) if len(observed)==14 else None
        participation=impulse is not None and impulse>=1.2
        opening_participation=opening_rvol is not None and opening_rvol>=1
        if direction_breaks[1] and bar['low']<=mid:
            midpoint_seen[1]=True
        if direction_breaks[-1] and bar['high']>=mid:
            midpoint_seen[-1]=True
        held=side!=0 and ((side>0 and bars[i-1]['close']>hi) or (side<0 and bars[i-1]['close']<lo))
        retest=side!=0 and bool(direction_breaks[side]) and (bar['low']<=hi if side>0 else bar['high']>=lo)
        persistence=held or retest
        beyond_vwap=vwap is not None and side*(bar['close']-vwap)>0 and side*(entry['open']-vwap)>0
        past=bars[n:i]
        opposite=(any(x['low']<lo<=x['close']<=hi and x['high']<=hi for x in past) if side>0 else
                  any(x['high']>hi>=x['close']>=lo and x['low']>=lo for x in past)) if side else False
        all_sides,calm,_=sweep_evidence(bars,i+1,lo,hi,ranges)
        mins=(i+1)*5
        tf=5 if mins<15 else 15 if mins<30 else 30
        known=next((z for z in reversed(zones[ticker,session,tf]) if z['t']<=at),None)
        aligned=bool(side and initial_count is not None and side*initial_count>0)
        primary=bool(side and known and aligned)
        pressure=bool(known and known['intensity'] is not None and known['intensity']>=1 and side*known['pressure']>=.10)
        cleared=bool(known and side and (bar['close']>known['high'] and entry['open']>=known['high'] if side>0
                                        else bar['close']<known['low'] and entry['open']<=known['low']))
        # Each related momentum or retest observation occupies only one evidence family.
        evidence_families=sum((participation or opening_participation,persistence,opposite,pressure))
        candidates={
            'touch then executable outside':touched,'confirmed close':side,
            'close + opening RVOL':side if opening_participation else 0,
            'close + breakout RVOL':side if participation else 0,
            'close + VWAP':side if beyond_vwap else 0,
            'close + VWAP and EMA9':side if beyond_vwap and side*(bar['close']-ema)>0 else 0,
            'two closes outside':side if held else 0,'boundary retest':side if retest else 0,
            'midpoint retest then break':side if side and midpoint_seen[side] else 0,
            'opposite sweep then break':side if opposite else 0,
            'both sides swept':side if all_sides==2 else 0,'quiet after both sweeps':side if all_sides==2 and calm else 0,
            'zone + Count only':side if primary else 0,
            'zone + Count + breakout RVOL':side if primary and participation else 0,
            'zone + Count + hold or retest':side if primary and persistence else 0,
            'zone + Count + one sweep':side if primary and opposite else 0,
            'zone + Count + strict sweeps and calm':side if primary and participation and all_sides==2 and calm else 0,
            'zone + Count + breakout RVOL + pressure':side if primary and participation and pressure else 0,
            'zone + Count + clear active zone':side if primary and cleared else 0,
            'zone + Count + two evidence families':side if primary and evidence_families>=2 else 0,
            'zone + Count + three evidence families':side if primary and evidence_families>=3 else 0,
        }
        if side:
            direction_breaks[side].append(i)
        for method,direction in candidates.items():
            if not direction or method in used:
                continue
            boundary=hi if direction>0 else lo
            if direction*(entry['open']-boundary)<0:
                continue
            used.add(method)
            yield dict(family='staged opening candidate',variant=method,rangeMinutes=range_minutes,source='candidate at observed next quote',
                       symbol=ticker,session=session,side=direction,index=i+1,entryPrice=entry['open'],
                       minute=mins,openingRvol=opening_rvol,breakoutRvol=impulse,count=initial_count,
                       zoneReady=bool(known),sweptSides=all_sides,calm=calm,hold=held,retest=retest,
                       measuredPressure=known['pressure'] if known else None,independentEvidenceFamilies=evidence_families)


def grade(entry,raw):
    bars=raw['bars']; i=entry['index']; price=entry['entryPrice']; side=entry['side']
    for target,end in (('60m',i+OUTCOME_MINUTES//5),('day cutoff',len(bars)-6)):
        if i>=end or end>=len(bars):
            continue
        quote=bars[end]['open']
        pnl=10000*(side*(quote-price)-FEE*(quote+price))/price
        adverse=max(0.,price-min(b['low'] for b in bars[i:end]) if side>0 else
                                max(b['high'] for b in bars[i:end])-price)
        yield dict(entry,target=target,entryTime=bars[i]['timestamp'],targetTime=bars[end]['timestamp'],
                   directionCorrect=int(sign(quote-price)==side),flat=quote==price,netBps=pnl,adverseBps=10000*adverse/price)


def all_native(days):
    output=[]; coverage=[]
    for ticker in SYMBOLS:
        for family,mode in NATIVE.items():
            name=f'{ticker}-{mode}{SUFFIX}.json.gz'
            location=next((q/name for q in (OPENING,PUBLIC) if (q/name).is_file()),None)
            if family=='VWAP Reclaim':
                path=OUT/'additional-native'/'receipts'/name.replace('.json.gz','--source-study.json.gz')
                location=path if path.is_file() else None
            eligible={}
            rec=read(location) if location else {}
            for trade in rec.get('trades',[]):
                t=episode(trade,ticker,family,mode)
                entry=t['entry']; session=t['session']
                bar_list=days[ticker][session]['bars']; first=stamp(bar_list[0]['timestamp'])
                seconds=entry-first
                if 0<=seconds<=DEADLINE*60 and seconds%300==0 and session not in eligible:
                    minutes=seconds//60
                    eligible[session]=dict(family=family,variant=mode,rangeMinutes=0,source='first executed native entry',
                        symbol=ticker,session=session,side=t['direction'],index=minutes//5,entryPrice=t['entryPrice'],minute=minutes)
            coverage.append(dict(family=family,symbol=ticker,variant=mode,source='first executed native entry',
                receipt=str(location) if location else None,annualNativeTrades=len(rec.get('trades',[])),
                sessionsWithEntryBy10=len(eligible),sessionsWithoutEntryBy10=251-len(eligible)))
            for session,entry in eligible.items():
                output.extend(grade(entry,days[ticker][session]))
    write_csv('opening-entry-native-cutoff-coverage.csv',coverage)
    return output,coverage


def wilson(hits,total):
    if not total:
        return None,None
    share=hits/total; z=1.96
    denom=1+z*z/total
    center=(share+z*z/(2*total))/denom
    radius=z*sqrt(share*(1-share)/total+z*z/(4*total*total))/denom
    return center-radius,center+radius


def summarize(entries,coverage,sessions):
    groups=defaultdict(list)
    mapping=lambda row:(row['family'],row['variant'],row['rangeMinutes'])
    for row in entries:
        split='development' if row['session']<SPLIT else 'later'
        for ticker in (row['symbol'],'ALL'):
            for segment in (split,'annual'):
                groups[*mapping(row),ticker,segment,row['target']].append(row)
    variants={*map(mapping,entries),*[('staged opening candidate',label,n) for label in METHODS for n in (5,15)],
              *[(r['family'],r['variant'],0) for r in coverage]}
    rows=[]
    for family,rule,n in sorted(variants):
        for ticker in (*SYMBOLS,'ALL'):
            for segment in ('annual','development','later'):
                for target in ('60m','day cutoff'):
                    sample=groups[family,rule,n,ticker,segment,target]
                    long=[r for r in sample if r['side']==1]; short=[r for r in sample if r['side']==-1]
                    long_acc=divide(sum(r['directionCorrect'] for r in long),len(long))
                    short_acc=divide(sum(r['directionCorrect'] for r in short),len(short))
                    hits=sum(r['directionCorrect'] for r in sample)
                    low,high=wilson(hits,len(sample))
                    calendar=sum(segment=='annual' or (s<SPLIT)==(segment=='development') for s in sessions)
                    denominator=calendar*(3 if ticker=='ALL' else 1)
                    rows.append(dict(family=family,variant=rule,rangeMinutes=n,ticker=ticker,period=segment,target=target,
                        openings=denominator,entries=len(sample),abstained=denominator-len(sample),coverage=divide(len(sample),denominator),
                        directionAccuracy=divide(hits,len(sample)),longN=len(long),shortN=len(short),
                        longAccuracy=long_acc,shortAccuracy=short_acc,balancedAccuracy=(long_acc+short_acc)/2
                            if long_acc is not None and short_acc is not None else None,
                        rawDirectional95Lower=low,rawDirectional95Upper=high,
                        directionalHits=hits,flat=sum(r['flat'] for r in sample),
                        meanNetBps=fmean(r['netBps'] for r in sample) if sample else None,
                        meanAdverseBps=fmean(r['adverseBps'] for r in sample) if sample else None))
    return rows


def main():
    sessions,days,zones=make_days()
    entries=[]
    for ticker,saved in days.items():
        volumes=defaultdict(lambda:deque(maxlen=14))
        ranges=defaultdict(lambda:deque(maxlen=14))
        opening_volumes={5:deque(maxlen=14),15:deque(maxlen=14)}
        for session,raw in sorted(saved.items()):
            bars=raw['bars']
            if session in sessions:
                for minutes in (5,15):
                    for entry in opening_candidates(raw,volumes,opening_volumes,ranges,zones,ticker,session,minutes):
                        entries.extend(grade(entry,raw))
            for i,bar in enumerate(bars[:7]):
                volumes[i].append(bar['volume'])
                previous=bars[i-1]['close'] if i else bar['open']
                ranges[i].append(max(bar['high']-bar['low'],abs(bar['high']-previous),abs(bar['low']-previous)))
            for minutes,history in opening_volumes.items():
                history.append(sum(b['volume'] for b in bars[:minutes//5]))
    native,coverage=all_native(days)
    entries.extend(native)
    results=summarize(entries,coverage,sessions)
    controls=[row for row in results if row['family']=='staged opening candidate' and row['ticker']=='ALL' and
              row['period']=='development' and row['target']=='60m' and row['variant'].startswith('zone + Count') and
              min(row['longN'],row['shortN'])>=MIN_METHODS_PER_SIDE]
    selected=max(controls,key=lambda row:(row['balancedAccuracy'],row['rawDirectional95Lower'],row['entries'])) if controls else None
    validated=[row for row in results if selected and row['family']==selected['family'] and row['variant']==selected['variant']
               and row['rangeMinutes']==selected['rangeMinutes'] and row['period']=='later']
    write_csv('opening-entry-all-opens-and-methods.csv',results)
    write_csv('opening-entry-matched-outcomes.csv',entries)
    write_json('opening-entry-70-percent-verdict.json',dict(
        benchmark='SPY, GLD and USO, December 1 2025 through November 30 2026',
        policy='First eligible same-ticker entry from 09:30 through 10:00 Eastern. Profitability uses an observed quote-to-quote mark less 5 bp each way, separate from directional accuracy.',
        selection='Choose the zone-ready Count-aligned rule with highest balanced accuracy before July 1. Report July–November separately with no further tuning. Require ten directional observations on each side in development to select a rule.',
        caveat='This benchmark was already inspected for the earlier research. Chronological replay is not an untouched external holdout. Interval is descriptive and does not adjust for same-day ticker dependence.',
        unsupported='One-minute sequence and true signed executions are absent from the saved five-minute archive.',
        selectedFromDevelopment=selected,laterResults=validated,
        objectiveMetInLaterPooled60m=any(row['ticker']=='ALL' and row['target']=='60m'
            and (row['balancedAccuracy'] or 0)>=.70 and (row['directionAccuracy'] or 0)>=.70 for row in validated)))
    print('openings',len(sessions)*len(SYMBOLS),'observations',len(entries),flush=True)
    print('selected in development',selected,flush=True)
    for row in validated:
        if row['target']=='60m':
            print('frozen rule later period',row,flush=True)
    for row in results:
        if row['ticker']=='ALL' and row['period']=='later' and row['target']=='60m' and row['entries'] and (
                row['family']!='staged opening candidate' or row['variant'].startswith('zone + Count')):
            print('comparison',row['family'],row['variant'],row['rangeMinutes'],row['entries'],
                  row['balancedAccuracy'],row['meanNetBps'],flush=True)


if __name__=='__main__':
    main()
