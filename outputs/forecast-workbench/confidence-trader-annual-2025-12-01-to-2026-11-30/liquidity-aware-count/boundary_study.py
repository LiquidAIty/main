# Entity: Trading
# Relationship: Tests causal structural, volume-potential, and breakout-anchored zones on frozen, nonoverlapping price interactions.

from collections import Counter, defaultdict, deque
from json import dumps, loads
from math import comb, exp, fsum, sqrt
from statistics import median

from dynamic_policy import csv_rows
from dynamic_zones import local_volume_bins, observed_variance, zone_volume
from zones import ANNUAL, HERE, MARKETS, opposing_zone, structural_levels, weekly_bars, write_csv

METHODS=('B25','LocalPOC','Potential','Breakout')
HORIZON=5


def potential_zone(bars, level, atr, relative_volatility):
    anchor=level['low']
    edges,observed,raw=local_volume_bins(bars,anchor,atr)
    if not raw['volume']:
        return None
    _,weights,_=local_volume_bins([{**b,'volume':b['volume']**.7} for b in bars],anchor,atr)
    centers=[(a+b)/2 for a,b in zip(edges,edges[1:])]
    bandwidth=.125*atr*min(1.5,max(.75,relative_volatility))
    # Negating this density gives the paper's potential. Side comes from structure.
    density=[fsum(weight*exp(-.5*((p-q)/bandwidth)**2) for q,weight in zip(centers,weights))
             for p in centers]
    index=max(range(16),key=lambda i:(density[i],-abs(centers[i]-anchor)))
    center=min(anchor+.25*atr,max(anchor-.25*atr,centers[index]))
    return dict(low=center-.25*atr,high=center+.25*atr,anchor=anchor,source=level['label'],
                volume=raw['volume'],bandwidth=bandwidth,
                bins=dumps([[centers[i],observed[i],density[i]/max(density)] for i in range(16)],
                           separators=(',',':')))


def levels_for(ticker,daily,hourly,rows):
    result={}
    raw={(r['origin'],int(r['side']),r['variant']):r for r in rows if r['horizon']=='1'}
    weekly=list(weekly_bars(daily))
    pending,breakout={},None
    sigma={}
    previous_densities=defaultdict(lambda:deque(maxlen=20))
    for index,bar in enumerate(daily):
        cutoff=bar['availableAfter']
        mark=bar['close']
        sigma[bar['session']]=observed_variance(hourly.get(bar['session']),daily[index-1]['close'])[0] if index else None
        references={side:raw.get((cutoff,side,'B25')) for side in (-1,1)}
        if not any(references.values()):
            continue
        complete=[w for w in weekly if w['availableAfter']<=cutoff]
        atr=float(next(row['atr'] for row in references.values() if row))
        prefix=daily[:index+1]
        reference_levels=structural_levels(prefix,complete,ticker)
        source_sessions=[d['session'] for d in prefix[-20:]]
        bars=[b for day in source_sessions for b in hourly[day]] if all(day in hourly for day in source_sessions) else []
        assert all(b['availableAfter']<=cutoff for b in bars)
        current=sigma[bar['session']]
        previous=[sigma[day] for day in source_sessions[:-1] if sigma[day] is not None]
        relative=sqrt(current/median(previous)) if current is not None and previous and median(previous)>0 else 1.
        potential=[z for level in reference_levels
                   if bars and (z:=potential_zone(bars,level,atr,relative)) is not None]
        potential.sort(key=lambda z:(z['low'],z['high']))
        previous_mark=daily[index-1]['close']
        if breakout and breakout['side']*mark<breakout['side']*breakout['level']-.5*atr:
            breakout=None
        for side in (-1,1):
            prior=raw.get((daily[index-1]['availableAfter'],side,'B25'))
            if side in pending:
                first,threshold,level=pending.pop(side)
                if first==index-1 and side*mark>=threshold:
                    breakout=dict(side=side,level=level,confirmed=bar['session'])
            if prior:
                far=float(prior['high'] if side>0 else prior['low'])
                threshold=side*far+.25*float(prior['atr'])
                if side*previous_mark<threshold<=side*mark:
                    pending[side]=(index,threshold,far)
        for side in (-1,1):
            for method in METHODS:
                control=references[side]
                old=raw.get((cutoff,side,'LocalPOC')) if method=='LocalPOC' else control
                if method=='Potential':
                    zone=opposing_zone(potential,side,mark)
                else:
                    zone=dict(low=float(old['low']),high=float(old['high']),source=old['sources']) if old else None
                if method=='Breakout' and breakout and breakout['side']==-side:
                    level=breakout['level']
                    alternative=dict(low=level-.25*atr,high=level+.25*atr,anchor=level,
                                     source='confirmed breakout, role reversed')
                    choices=sorted([z for z in (zone,alternative) if z],key=lambda z:(z['low'],z['high']))
                    zone=opposing_zone(choices,side,mark)
                core=dict(ticker=ticker,origin=cutoff,session=bar['session'],nextSession=daily[index+1]['session'],
                          index=index,side=side,method=method,mark=mark,atr=atr,
                          hourlyRealizedVolatility=sqrt(current) if current is not None else None,
                          relativeRealizedVolatility=relative,
                          return5=(mark-prefix[-6]['close'])/atr,
                          breakoutLevel=breakout['level'] if breakout else None,
                          breakoutConfirmed=breakout['confirmed'] if breakout else None,
                          breakoutDirection=breakout['side'] if breakout else None)
                core.update(localDensity=None,relativeLocalDensity=None,estimatedUpVolume=None,
                            estimatedDownVolume=None,estimatedVolumeImbalance=None,movementEfficiency=None)
                if zone:
                    near=zone['low'] if side>0 else zone['high']
                    far=zone['high'] if side>0 else zone['low']
                    volume=None
                    if bars:
                        allocated=zone_volume(bars,zone['low'],zone['high'])
                        volume=allocated['volume']
                        density=allocated['density']
                        history=previous_densities[side,method,zone['source']]
                        usual=median(history) if history else 0.
                        ratio=density/usual if usual>0 else None
                        history.append(density)
                        core.update(localDensity=density,relativeLocalDensity=ratio,
                                    estimatedUpVolume=allocated['estimatedUp'],estimatedDownVolume=allocated['estimatedDown'],
                                    estimatedVolumeImbalance=allocated['estimatedDelta']/volume if volume else None,
                                    movementEfficiency=abs(mark-previous_mark)/atr/ratio if ratio else None)
                    core.update(low=zone['low'],high=zone['high'],source=zone['source'],anchor=zone.get('anchor'),
                                localVolume=volume,localProfile=zone.get('bins'),bandwidth=zone.get('bandwidth'),
                                nearDistance=(near-mark)*side/atr,farDistance=(far-mark)*side/atr,
                                evidenceStatus='candidate')
                else:
                    core.update(low=None,high=None,source=None,anchor=None,localVolume=None,localProfile=None,
                                bandwidth=None,nearDistance=None,farDistance=None,
                                evidenceStatus='unavailable-volume' if method=='Potential' and not bars else 'no-known-opposition')
                result[index,side,method]=core
    return result


def outcome(daily,row):
    start=row['index']
    future=daily[start+1:start+HORIZON+1]
    if len(future)<HORIZON:
        return None
    side,atr=row['side'],row['atr']
    near=side*row['mark']+row['nearDistance']*atr
    far=side*row['mark']+row['farDistance']*atr
    contact=side*row['mark']>=near
    above=False
    crossed=False
    label='no-contact'
    resolution=future[-1]['session']
    for bar in future:
        close=side*bar['close']
        contact=contact or close>=near
        if close>=far+.25*atr and above:
            label,resolution='breakout-continuation',bar['session']
            break
        if close<=near-.5*atr:
            label,resolution=('failed-breakout' if crossed else 'contact-rejection' if contact else 'precontact-rejection'),bar['session']
            break
        above=close>=far+.25*atr
        crossed=crossed or above
        if above:
            label='unconfirmed-breakout'
        elif contact:
            label='consolidation'
    move=(future[-1]['close']-row['mark'])*side/atr
    return dict(outcome=label,resolved=resolution,
                scoredThrough=future[-1]['session'],contact=contact,terminalMoveATR=move,
                adverseHalfATR=move<=-.5)


def episodes(daily,rows):
    result=[]
    excluded_until={}
    rearm={}
    used=defaultdict(set)
    for (index,side,method),row in sorted(rows.items()):
        group=side,method
        if index<=excluded_until.get(group,-1):
            continue
        if group in rearm:
            near,far,atr=rearm[group]
            mark=row['mark']*side
            if mark>=far+.25*atr or mark<=near-.5*atr:
                rearm.pop(group)
            else:
                continue
        if row['nearDistance'] is None or row['nearDistance']>.25:
            continue
        actual=outcome(daily,row)
        if actual is None:
            continue
        excluded_until[group]=index+HORIZON
        rearm[group]=(row['mark']*side+row['nearDistance']*row['atr'],
                      row['mark']*side+row['farDistance']*row['atr'],row['atr'])
        ordinary=[candidate for j in range(max(index-90,0),index-HORIZON)
                  if (candidate:=rows.get((j,side,method))) and candidate['nearDistance'] is not None and
                  candidate['nearDistance']>=.75 and
                  all(abs(j-old)>=HORIZON for old in used[group])]
        match=min(ordinary,key=lambda c: abs(c['relativeRealizedVolatility']-row['relativeRealizedVolatility'])+
                  abs(c['return5']-row['return5'])/3,default=None)
        baseline=None
        if match:
            used[group].add(match['index'])
            baseline=outcome(daily,{**match,'nearDistance':row['nearDistance'],'farDistance':row['farDistance']})
        result.append({**row,**actual,'ordinarySession':match['session'] if match else None,
                       'ordinaryOutcome':baseline['outcome'] if baseline else None,
                       'ordinaryAdverse':baseline['adverseHalfATR'] if baseline else None})
    return result


def rejection(event):
    return event in ('contact-rejection','precontact-rejection','failed-breakout')


def qualify(rows,events):
    by_side=defaultdict(list)
    for event in events:
        by_side[event['side'],event['method']].append(event)
    for row in rows.values():
        if row['low'] is None:
            prior=[]
        else:
            prior=[e for e in by_side[row['side'],row['method']] if e['scoredThrough']<=row['session']
                   and row['index']-e['index']<=90 and e['low']<=row['high'] and e['high']>=row['low']
                   and e['ordinaryOutcome'] is not None]
        n=len(prior)
        reject=sum(rejection(e['outcome']) for e in prior)
        ordinary=sum(rejection(e['ordinaryOutcome']) for e in prior)
        wins=sum(rejection(e['outcome']) and not rejection(e['ordinaryOutcome']) for e in prior)
        losses=sum(not rejection(e['outcome']) and rejection(e['ordinaryOutcome']) for e in prior)
        discordant=wins+losses
        tail=fsum(comb(discordant,i) for i in range(wins,discordant+1))/2**discordant if discordant else None
        row.update(resolvedComparableEvents=n,observedRejections=reject,ordinaryRejections=ordinary,
                   historicalRejectionRate=reject/n if n else None,pairedEvidenceP=tail,
                   qualifiedRejection=bool(tail is not None and tail<.05))
    return rows


def summarize(events):
    groups=defaultdict(list)
    for row in events:
        for ticker in (row['ticker'],'ALL'):
            groups[ticker,row['method']].append(row)
    for (ticker,method),rows in sorted(groups.items()):
        counts=Counter(r['outcome'] for r in rows)
        paired=[r for r in rows if r['ordinaryOutcome'] is not None]
        yield dict(ticker=ticker,method=method,episodes=len(rows),contacts=sum(r['contact'] for r in rows),
                   precontactRejection=counts['precontact-rejection'],contactRejection=counts['contact-rejection'],
                   failedBreakout=counts['failed-breakout'],continuation=counts['breakout-continuation'],
                   consolidation=counts['consolidation'],unconfirmedBreakout=counts['unconfirmed-breakout'],
                   noContact=counts['no-contact'],adverse=sum(r['adverseHalfATR'] for r in rows),
                   paired=len(paired),zoneRejections=sum(rejection(r['outcome']) for r in paired),
                   ordinaryRejections=sum(rejection(r['ordinaryOutcome']) for r in paired),
                   zoneAdverse=sum(r['adverseHalfATR'] for r in paired),
                   ordinaryAdverse=sum(r['ordinaryAdverse'] for r in paired))


def main():
    saved=csv_rows('consolidated-zone-origins.csv')
    all_rows,all_events=[],[]
    for ticker in MARKETS:
        daily=loads((ANNUAL/'market'/f'{ticker}-daily.json').read_bytes())['rows']
        hourly=loads((HERE/f'{ticker}-hourly.json').read_bytes())['sessions']
        rows=levels_for(ticker,daily,hourly,[r for r in saved if r['ticker']==ticker])
        events=episodes(daily,rows)
        all_events.extend(events)
        all_rows.extend(qualify(rows,events).values())
        print(ticker,len(rows),'decision rows',len(events),'separated episodes',flush=True)
    assert len({(r['ticker'],r['origin']) for r in all_rows})==753
    write_csv('boundary-indicator-origins.csv',all_rows)
    write_csv('boundary-indicator-events.csv',all_events)
    write_csv('boundary-indicator-summary.csv',list(summarize(all_events)))
    write_csv('boundary-indicator-later-period.csv',list(summarize([r for r in all_events if r['session']>='2026-06-01'])))


if __name__=='__main__':
    main()
