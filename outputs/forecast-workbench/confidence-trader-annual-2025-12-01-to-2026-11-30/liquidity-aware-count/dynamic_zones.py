# Entity: Trading
# Relationship: Measures causal structural intervals and zone-local volume against resolved daily price reactions.

from collections import defaultdict, deque
import argparse
import csv
from json import dumps, loads
from math import fsum, isclose, log, sqrt
from statistics import median

import pandas as pd

from zones import (ANNUAL, HERE, MARKETS, confirmed_weekly_structure, opposing_zone, path_event, structural_levels,
                   true_range_average, weekly_bars, write_csv)
from market import START

WIDTHS = (('A',None,False),('B10',.10,False),('B25',.25,False),
          ('C',None,True),('D10',.10,True),('D25',.25,True))
CONSOLIDATED_WIDTHS = (('A',None,False),('B25',.25,False),('Weekly25',.25,False),('LocalPOC',.25,'poc'))


def zone_volume(bars, low, high):
    portions=[]
    for row in bars:
        a,b=max(low,row['low']),min(high,row['high'])
        width=row['high']-row['low']
        if width==0:
            volume=row['volume'] if low<=row['close']<=high else 0.
            price=row['close']
        else:
            volume=row['volume']*max(0.,b-a)/width
            price=(a+b)/2
        if volume>0:
            portions.append((volume,price,row['close']>=row['open']))
    total=fsum(v for v,_,_ in portions)
    up=fsum(v for v,_,direction in portions if direction)
    center=fsum(v*p for v,p,_ in portions)/total if total else None
    return dict(volume=total,density=total/(high-low),estimatedUp=up,estimatedDown=total-up,
                estimatedDelta=2*up-total,volumeCenter=center)


def local_volume_bins(bars, center, atr):
    """Allocate only the volume inside one ATR, preserving bar-level overlap."""
    edges=[center+atr*(i/16-.5) for i in range(17)]
    volume=[0.]*16
    for r in bars:
        low,high=r['low'],r['high']
        if high==low:
            if edges[0]<=low<=edges[-1]:
                index=min(15,max(0,int((low-edges[0])*16/atr)))
                volume[index]+=r['volume']
            continue
        if high<=edges[0] or low>=edges[-1]:
            continue
        for i,(a,b) in enumerate(zip(edges,edges[1:])):
            volume[i]+=r['volume']*max(0.,min(high,b)-max(low,a))/(high-low)
    allocated=zone_volume(bars,edges[0],edges[-1])
    total=allocated['volume']
    assert isclose(fsum(volume),total,rel_tol=1e-9,abs_tol=1e-6)
    return edges,volume,allocated


def local_profile(bars, center, atr):
    """Retain a half-ATR region around the local point of control."""
    edges,volume,allocated=local_volume_bins(bars,center,atr)
    total=allocated['volume']
    if not total:
        return None
    poc=max(range(16),key=lambda i:(volume[i],-abs(i-7.5),-i))
    first=last=poc
    while last-first<7:
        adjacent=[i for i in (first-1,last+1) if 0<=i<16]
        best=max(adjacent,key=lambda i:(volume[i],-abs(i-poc),-i))
        first,last=min(first,best),max(last,best)
    return dict(low=edges[first],high=edges[last+1],poc=(edges[poc]+edges[poc+1])/2,
                structuralReference=center,searchLower=edges[0],searchUpper=edges[-1],
                searchVolume=total,searchDensity=allocated['density'],searchUp=allocated['estimatedUp'],
                searchDown=allocated['estimatedDown'],searchImbalance=allocated['estimatedDelta']/total,
                regionShare=fsum(volume[first:last+1])/total)


def consolidate(levels):
    zones=[]
    for level in sorted(levels,key=lambda r:(r['low'],r['high'])):
        if zones and level['low']<=zones[-1]['high']:
            zones[-1]['high']=max(zones[-1]['high'],level['high'])
            zones[-1]['sources'].append(level['label'])
            if level.get('local'):
                zones[-1]['local'].append(level['local'])
        else:
            zones.append(dict(low=level['low'],high=level['high'],sources=[level['label']],
                              local=[level['local']] if level.get('local') else []))
    return zones


def observed_variance(bars, previous_close):
    if not bars:
        return None,None
    stamps=[bars[0]['open'],*(row['close'] for row in bars)]
    intraday=fsum(log(b/a)**2 for a,b in zip(stamps,stamps[1:]))
    return intraday,intraday+log(stamps[0]/previous_close)**2


def study(ticker, origins, daily, hourly, widths=WIDTHS):
    weekly=list(weekly_bars(daily))
    densities=defaultdict(lambda:deque(maxlen=20))
    for i,bar in enumerate(daily):
        if bar['session']<START or i<30:
            continue
        stamp=bar['availableAfter']
        decision=origins.get(stamp)
        prefix=daily[:i+1]
        atr=true_range_average(prefix,14)
        mark=bar['close']
        complete=[r for r in weekly if r['availableAfter']<=stamp]
        levels=structural_levels(prefix,complete,ticker)
        recent=prefix[-20:]
        source=[r for d in recent for r in hourly.get(d['session'],())] if all(
            d['session'] in hourly for d in recent) else None
        rv,_=observed_variance(hourly.get(bar['session']),daily[i-1]['close'])
        actual=[row['close'] for row in daily[i+1:i+4]]
        for name,k,volume_center in widths:
            if volume_center and source is None:
                continue
            candidates=[]
            selected_levels=levels+confirmed_weekly_structure(complete) if name=='Weekly25' else levels
            for structural in selected_levels:
                label, center = structural['label'],structural['low']
                half=atr*k if k else center*.002
                low,high=center-half,center+half
                local=None
                if volume_center=='poc':
                    local=local_profile(source,center,atr)
                    if local is None:
                        continue
                    low,high=local['low'],local['high']
                elif volume_center:
                    allocated=zone_volume(source,low,high)
                    old=allocated['volumeCenter']
                    # Refine by at most half the original interval half-width.
                    if old is not None:
                        adj=max(-half/2,min(half/2,old-center))
                        low,high=low+adj,high+adj
                candidates.append(dict(label=label,low=low,high=high,local=local))
            intervals=consolidate(candidates)
            for side in (1,-1):
                zone=opposing_zone(intervals,side,mark)
                if zone is None:
                    continue
                a,b=zone['low'],zone['high']
                distance=max(0.,a-mark if side>0 else mark-b)/atr
                evidence=zone_volume(source,a,b) if source is not None else {}
                history=densities[name,side,'|'.join(sorted(zone['sources']))]
                density=evidence.get('density')
                previous=median(history) if len(history)>=5 else None
                relative=density/previous if previous and density is not None else None
                if density is not None:
                    history.append(density)
                if not decision:
                    continue
                for horizon in (1,2,3):
                    realized,lead=path_event(actual[:horizon],zone,side,atr) if len(actual)>=horizon else (None,None)
                    row=dict(ticker=ticker,origin=stamp,session=decision,side=side,variant=name,horizon=horizon,
                               mark=mark,atr=atr,low=a,high=b,distanceAtr=distance,sources='|'.join(zone['sources']),
                               volume=evidence.get('volume'),volumeDensity=density,relativeVolumeDensity=relative,
                               estimatedUpVolume=evidence.get('estimatedUp'),estimatedDownVolume=evidence.get('estimatedDown'),
                               estimatedDelta=evidence.get('estimatedDelta'),regularSessionVariance=rv,
                               regularSessionVolatility=sqrt(rv) if rv is not None else None,
                               actual=realized,actualFirst=lead,
                               adverseAfterContact=(realized not in ('noContact',None) and
                                                    side*(actual[horizon-1]-mark)<-.5*atr) if realized is not None else None)
                    if widths==CONSOLIDATED_WIDTHS:
                        row['localPOCEvidence']=dumps(zone['local'],separators=(',',':'))
                        row['directionalVolumeDelta']=evidence['estimatedDelta']/evidence['volume'] if evidence.get('volume') else None
                    yield row


def summarizes(rows,widths=WIDTHS):
    coverage=defaultdict(set)
    for r in rows:
        if r['actual'] is not None:
            coverage[r['ticker'],r['origin'],r['side'],r['horizon']].add(r['variant'])
    groups=defaultdict(list)
    for r in rows:
        if len(coverage[r['ticker'],r['origin'],r['side'],r['horizon']])!=len(widths):
            continue
        for ticker in (r['ticker'],'ALL'):
            groups[ticker,r['variant'],r['horizon']].append(r)
    for (ticker,variant,horizon),group in sorted(groups.items()):
        for selection in ('all','near','far'):
            chosen=[r for r in group if selection=='all' or (r['distanceAtr']<=.5)==(selection=='near')]
            contacts=[r for r in chosen if r['actual']!='noContact']
            yield dict(ticker=ticker,variant=variant,horizon=horizon,selection=selection,
                       resolved=len(chosen),contacts=len(contacts),rejections=sum(r['actual']=='rejection' for r in contacts),
                       continuations=sum(r['actual']=='continuation' for r in contacts),
                       consolidations=sum(r['actual']=='consolidation' for r in contacts),
                       adverse=sum(r['adverseAfterContact'] for r in contacts),
                       contactRate=len(contacts)/len(chosen) if chosen else None,
                       rejectionGivenContact=sum(r['actual']=='rejection' for r in contacts)/len(contacts) if contacts else None)


def buffer_scores(rows):
    groups=defaultdict(list)
    for row in rows:
        if row['variant']=='B25' and row['actual'] is not None:
            for ticker in (row['ticker'],'ALL'):
                groups[ticker,row['horizon']].append(row)
    for (ticker,horizon),group in sorted(groups.items()):
        for k in (0.,.10,.25,.50):
            warned=[r for r in group if r['distanceAtr']<=k+1e-12]
            before=[r for r in warned if r['distanceAtr']>0.]
            hits=sum(r['actual']!='noContact' for r in warned)
            contacts=sum(r['actual']!='noContact' for r in group)
            yield dict(ticker=ticker,horizon=horizon,bufferATR=k,observations=len(group),alerts=len(warned),
                       alertsBeforeZone=len(before),contacts=contacts,contactsWarned=hits,
                       contactsWarnedBefore=sum(r['actual']!='noContact' for r in before),
                       adverseWarned=sum(r['adverseAfterContact'] for r in warned),
                       precision=hits/len(warned) if warned else None,recall=hits/contacts if contacts else None)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--consolidated',action='store_true')
    args=parser.parse_args()
    widths=CONSOLIDATED_WIDTHS if args.consolidated else WIDTHS
    with (ANNUAL/'standardized-kronos-count'/'agreement-origins.csv').open(encoding='utf-8-sig') as stream:
        saved=[r for r in csv.DictReader(stream) if r['fitness']=='7' and r['lead']=='1']
    rows=[]
    for ticker in MARKETS:
        origins={r['origin']:r['session'] for r in saved if r['ticker']==ticker}
        daily=loads((ANNUAL/'market'/f'{ticker}-daily.json').read_bytes())['rows']
        hourly=loads((HERE/f'{ticker}-hourly.json').read_bytes())['sessions']
        part=list(study(ticker,origins,daily,hourly,widths))
        assert {r['origin'] for r in part}==set(origins)
        rows.extend(part)
        print(ticker,len(part),'structural and local-volume observations',flush=True)
    prefix='consolidated-zone' if args.consolidated else 'dynamic-zone'
    write_csv(f'{prefix}-origins.csv',rows)
    write_csv(f'{prefix}-reactions.csv',list(summarizes(rows,widths)))
    if args.consolidated:
        write_csv('consolidated-observed-warnings.csv',list(buffer_scores(rows)))


if __name__=='__main__':
    main()
