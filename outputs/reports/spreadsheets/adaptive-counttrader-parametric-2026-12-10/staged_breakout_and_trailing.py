# Entity: Trading
# Relationship: Compares Count-confirmed sweep sequences, progressive trailing stops, and a four-hour position decision on saved sessions.
import csv
from collections import Counter,defaultdict,deque
from math import floor
from statistics import fmean,median,pstdev

from confirmed_opening_breakout import opening_candidates
from liquidity import signed_er
from study_inputs import ANNUAL,FEE,OPENING,OUT,SPLIT,SYMBOLS,divide,iso,read,stamp,write_csv,write_json

CLOCKS=(5,15,30,60,240)
RULES=('initial stop','ATR trail','ATR trail + ER','ATR trail + VWAP',
       'ATR trail + Bollinger','ATR trail + opposing boundary pressure',
       'ATR trail + four-hour cash out','ATR trail + four-hour VWAP-Bollinger decision',
       'ATR trail + four-hour one-share runner')


def range_width(bar, preceding):
    return max(bar['high']-bar['low'],abs(bar['high']-preceding),abs(bar['low']-preceding))


def sweep_evidence(bars,entry,low,high,ranges):
    sides=set(); both_in_one=0; last_sweep=None
    # Strictly precedes the completed breakout bar at entry-1.
    for slot in range(1,entry-1):
        current=bars[slot]
        up=current['high']>high
        down=current['low']<low
        if up and down:
            both_in_one+=1
        elif (up or down) and low<=current['close']<=high:
            sides.add(1 if up else -1)
            last_sweep=slot
    calm=False
    if sides=={-1,1} and last_sweep is not None:
        for slot in range(last_sweep+1,entry-1):
            current=bars[slot]
            previous=ranges.get(slot,())
            if (len(previous)==14 and low<=current['low']<=current['high']<=high and
                    range_width(current,bars[slot-1]['close'])<=median(previous)):
                calm=True
                break
    return len(sides),calm,both_in_one


def build_snapshot(bars, histories, previous, atr):
    prices={n:{} for n in CLOCKS}
    pv=volume=0.
    vwap={}
    for slot,bar in enumerate(bars,1):
        pv+=(bar['high']+bar['low']+bar['close'])*bar['volume']/3
        volume+=bar['volume']
        vwap[slot]=divide(pv,volume)
        for tf in CLOCKS:
            length=tf//5
            if slot%length:
                continue
            closed=bars[slot-length:slot]
            candle=dict(close=closed[-1]['close'],high=max(b['high'] for b in closed),low=min(b['low'] for b in closed))
            history=histories[tf]; close=candle['close']
            tr=range_width(candle,previous.get(tf,closed[0]['open']))
            history['tr'].append(tr)
            if len(history['tr'])==14:
                atr[tf]=fmean(history['tr']) if tf not in atr else (13*atr[tf]+tr)/14
            history['close'].append(close)
            previous[tf]=close
            if tf==60 and len(history['close'])==20:
                mid=fmean(history['close'])
                band=pstdev(history['close'])*2
                last=history.get('band')
                history['band']=band
            else:
                mid=band=last=None
            prices[tf][slot]=dict(close=close,atr=atr.get(tf),mid=mid,band=band,
                expanding=bool(band is not None and last is not None and band>last),
                er=signed_er(list(history['close'])[-7:]) if len(history['close'])>=7 else None)
    return prices,vwap


def active_clock(index):
    elapsed=index*5
    if elapsed<15:return 5
    if elapsed<30:return 15
    if elapsed<60:return 30
    if elapsed<240:return 60
    return 240


def four_hour_state(side, hourly, vwap):
    if not hourly or hourly['mid'] is None or vwap is None:
        return 'unavailable'
    close=hourly['close']
    outside_vwap=side*(close-vwap)
    outside_band_basis=side*(close-hourly['mid'])
    if outside_vwap<0 and outside_band_basis<0:
        return 'opposing'
    if outside_vwap>0 and outside_band_basis>0 and hourly['expanding']:
        return 'aligned and expanding'
    return 'mixed or contracting'


def net_move(side,entry,exit_price):
    return (side*(exit_price-entry)-FEE*(entry+exit_price))/entry


def management(entry,bars,indicators,vwap,zones,rule):
    side=entry['direction']; entry_price=entry['entryPrice']; start=entry['entryIndex']
    hard=entry['rangeLow'] if side>0 else entry['rangeHigh']
    risk=abs(entry_price-hard)+FEE*(entry_price+hard)
    initial_shares=min(floor(10_000/(entry_price*(1+FEE))),floor(200/risk))
    stop=hard; favorable=side*entry_price; remaining=1.
    cashouts=[]; four_state=None; eligible_add=False
    cutoff=len(bars)-6
    for index in range(start,cutoff):
        observed=bars[index]; price=observed['open']
        if index>start:
            completed=bars[index-1]
            favorable=max(favorable,side*(completed['high'] if side>0 else completed['low']))
        tf=active_clock(index)
        measured=indicators[tf].get(index)
        hourly=indicators[60].get(index) if index>=12 else None
        if rule!='initial stop' and measured and measured['atr'] is not None:
            # Use a completed timeframe ATR. A longer clock can slow tightening, but cannot widen an existing stop.
            candidate=side*(favorable-3*measured['atr'])
            stop=max(stop,candidate) if side>0 else min(stop,candidate)
        if side*(price-stop)<=0:
            cashouts.append((remaining,index,price,'open beyond protective stop'))
            break
        if index==48:
            four_state=four_hour_state(side,hourly,vwap.get(index))
            profitable=net_move(side,entry_price,price)>0
            secured=net_move(side,entry_price,stop)>=0
            eligible_add=bool(initial_shares and profitable and secured and four_state=='aligned and expanding')
            if rule=='ATR trail + four-hour cash out' and profitable:
                cashouts.append((remaining,index,price,'four-hour profitable close'))
                break
            if rule in ('ATR trail + four-hour VWAP-Bollinger decision','ATR trail + four-hour one-share runner'):
                if four_state=='opposing':
                    cashouts.append((remaining,index,price,'combined four-hour state opposing'))
                    break
                if four_state=='mixed or contracting' and profitable and initial_shares>1:
                    gain_shares=floor(net_move(side,entry_price,price)*entry_price*initial_shares/price)
                    scaled=initial_shares-1 if rule.endswith('one-share runner') else min(initial_shares-1,gain_shares)
                    if scaled>0:
                        fraction=scaled/initial_shares
                        reason='scale to one share' if rule.endswith('one-share runner') else 'skim estimated gain notional'
                        cashouts.append((fraction,index,price,reason))
                        remaining-=fraction
        exit_reason=None
        if hourly:
            close=hourly['close']
            if rule=='ATR trail + ER' and hourly['er'] is not None and side*hourly['er']<=0:
                exit_reason='hourly signed Kaufman ER no longer supports the position'
            if rule=='ATR trail + VWAP' and vwap.get(index) is not None and side*(close-vwap[index])<0:
                exit_reason='completed hourly close on the wrong side of session VWAP'
            if rule=='ATR trail + Bollinger' and hourly['mid'] is not None:
                adverse_band=hourly['mid']-side*hourly['band']
                if side*(close-adverse_band)<0:
                    exit_reason='completed hourly close beyond adverse Bollinger band'
        if exit_reason:
            cashouts.append((remaining,index,price,exit_reason))
            break
        if (observed['low']<=stop if side>0 else observed['high']>=stop):
            cashouts.append((remaining,index,stop,'protective stop touched'))
            break
        zone=zones.get((tf,index))
        if rule=='ATR trail + opposing boundary pressure' and zone and zone['qualified']:
            # The region and pressure were completed before this bar opened.
            opposed=side*zone['pressure']<=-.10
            if opposed:
                lo_hit,hi_hit=observed['low']<=zone['low'],observed['high']>=zone['high']
                if lo_hit or hi_hit:
                    boundary=zone['low'] if lo_hit and (side>0 or not hi_hit) else zone['high']
                    fill=price if not zone['low']<price<zone['high'] else boundary
                    cashouts.append((remaining,index,fill,'boundary touch with pre-existing opposing pressure and intensity'))
                    break
    else:
        cashouts.append((remaining,cutoff,bars[cutoff]['open'],'30 minutes before scheduled close'))
    if abs(sum(x[0] for x in cashouts)-1.)>1e-8:
        raise ValueError('Screen failed to reconcile normalized exposure')
    end=cashouts[-1][1]
    return dict(rule=rule,netBps=10000*sum(q*net_move(side,entry_price,p) for q,_,p,_ in cashouts),
        investedMinutes=sum(q*(index-start)*5 for q,index,_,_ in cashouts),
        finalExit=bars[end]['timestamp'],exitReason=cashouts[-1][3],
        partialHarvest=len(cashouts)>1,initialResearchShares=initial_shares,
        oneShareRunner=any(x[3]=='scale to one share' for x in cashouts),
        fourHourState=four_state,pyramidEligible=eligible_add)


def load_zones():
    rows=defaultdict(list)
    path=OUT/'liquidity-region-observations.csv'
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            low=float(row['low']); high=float(row['high'])
            rows[row['ticker'],row['session']].append(dict(tf=int(row['minutes']),time=int(row['seconds']),
                low=low,high=high,pressure=float(row['pressure']) if row['pressure'] else None,
                qualified=bool(row['pressure'] and row['relativeIntensity'] and float(row['relativeIntensity'])>=1),
                occupancy=float(row['maxPriceBinVisitShare'] or 0.)))
    return rows


def main():
    days=set(read(ANNUAL/'scope.json')['scoredSessions'])
    zones=load_zones()
    opportunities=[]; executions=[]; widths=[]
    for symbol in SYMBOLS:
        source=read(OPENING/f'{symbol}-evidence.json.gz')['days']
        histories={tf:dict(tr=deque(maxlen=14),close=deque(maxlen=20)) for tf in CLOCKS}
        previous={}; atr={}; past_slot_vols=defaultdict(lambda:deque(maxlen=14))
        past_slot_ranges=defaultdict(lambda:deque(maxlen=14))
        for date,day in sorted(source.items()):
            bars=day['bars']; indicators,vwap=build_snapshot(bars,histories,previous,atr)
            if date in days:
                session_start=stamp(bars[0]['timestamp'])
                old_count=day['count'] if stamp(day['cutoff'])<session_start else None
                recent=sorted(zones[symbol,date],key=lambda r:r['time'])
                venue={}; published={}; cursor=0
                for i in range(len(bars)-5):
                    t=stamp(bars[i]['timestamp'])
                    while cursor<len(recent) and recent[cursor]['time']<=t:
                        row=recent[cursor]; cursor+=1
                        published[row['tf']]=row
                        widths.append(dict(ticker=symbol,session=date,time=iso(row['time']),minutes=row['tf'],
                            priceWidthPct=100*(row['high']-row['low'])/bars[0]['open'],occupancy=row['occupancy']))
                    if active_clock(i) in published:
                        venue[active_clock(i),i]=published[active_clock(i)]
                volume_entries=[x for x in opening_candidates(bars,past_slot_vols,1,first_only=False) if x['method']=='close + volume']
                states={}
                for entry in volume_entries:
                    i=entry['entryIndex']; sides,calm,ambiguous=sweep_evidence(
                        bars,i,entry['rangeLow'],entry['rangeHigh'],past_slot_ranges)
                    aligned=old_count is not None and old_count*entry['direction']>0
                    for method, eligible in [('volume and Count',aligned),
                                             ('two separate sweeps and Count',aligned and sides==2),
                                             ('two separate sweeps then calm and Count',aligned and sides==2 and calm)]:
                        if eligible and method not in states:
                            states[method]=entry
                    opportunities.append(dict(ticker=symbol,session=date,entryTime=bars[i]['timestamp'],
                        direction=entry['direction'],count=old_count,agreesWithCount=aligned,separateSidesSwept=sides,
                        calmAfterBoth=calm,ambiguousDoubleTouchBars=ambiguous))
                for method,entry in states.items():
                    for rule in RULES:
                        result=management(entry,bars,indicators,vwap,venue,rule)
                        executions.append(dict(ticker=symbol,session=date,period='earlier' if date<SPLIT else 'later',
                            entryMethod=method,entryTime=bars[entry['entryIndex']]['timestamp'],direction=entry['direction'],
                            entryPrice=entry['entryPrice'],**result))
            for i,bar in enumerate(bars):
                past_slot_vols[i].append(bar['volume'])
                past_slot_ranges[i].append(range_width(bar,bars[i-1]['close'] if i else bar['open']))
    grouped=defaultdict(list)
    for row in executions:
        grouped[row['entryMethod'],row['rule'],row['period']].append(row)
        grouped[row['entryMethod'],row['rule'],'annual'].append(row)
    summary=[]
    for (method,rule,period),rows in sorted(grouped.items()):
        net=[row['netBps'] for row in rows]
        summary.append(dict(entryMethod=method,rule=rule,period=period,positions=len(rows),
            meanNetBps=fmean(net),grossLossBps=-sum(min(0,n) for n in net),grossWinsBps=sum(max(0,n) for n in net),
            meanCapitalMinutes=fmean(row['investedMinutes'] for row in rows),
            fourHourDecisions=sum(row['fourHourState'] is not None for row in rows),partialHarvests=sum(row['partialHarvest'] for row in rows),
            oneShareRunners=sum(row['oneShareRunner'] for row in rows),
            qualifiedAddObservations=sum(row['pyramidEligible'] for row in rows),
            finalStopSeen=sum('stop' in row['exitReason'] for row in rows)))
    counts=Counter((row['entryMethod'],row['period']) for row in executions if row['rule']=='initial stop')
    write_csv('staged-breakout-sweep-opportunities.csv',opportunities)
    write_csv('staged-breakout-trailing-paths.csv',executions)
    write_csv('staged-breakout-trailing-summary.csv',summary)
    write_csv('progressive-zone-width-observations.csv',widths)
    write_json('staged-breakout-four-hour-contract.json',dict(
        entry='Frozen opening range, separate rejected boundary sweeps, an inside calm bar, qualifying volume, executable quote beyond the boundary and position-relative Count agreement by 10:00 ET.',
        calm='Completed bar entirely inside range, after separate rejected sweeps; true range no greater than its prior-14 same-slot median.',
        activeClocks='5, 15, 30, 60, 240 minutes, exchange open anchored. 1-minute events unavailable in the five-minute archive.',
        risk='Opposite opening range hard stop and optional since-entry Chandelier trail using the active clock Wilder ATR(14) times 3.',
        zoneRisk='Uses only a published prior observation. Estimated opposing directional pressure at least .10 and relative intensity at least 1 at a boundary touch.',
        fourHour='First completed four-hour bar at 13:30 ET. Hourly close versus session VWAP and hourly Bollinger(20,2) basis defines aligned or opposing. Aligned requires rising bandwidth to qualify for an add. Mixed can skim estimated gain notional. Opposing exits.',
        minimumPosition='One whole share is the minimum for a qualifying position retained after a partial four-hour reduction. Research lot sizing uses a $10,000 notional ceiling and $200 initial stop-risk ceiling solely to model whole-share rounding.',
        add='Pyramid eligibility only. A profitable trade needs a stop securing the existing position and an aligned expanding signal. No executed add is inferred.',
        exitCutoff='Thirty minutes before scheduled close. Short sessions can have no four-hour decision.',
        evidence='Retained five-minute reference quotes with explicit stop/touch execution assumptions and 5 bp per side. Fractional position-weight skimming is a screen, not broker accounting.',
        entryCounts=dict((f'{key[0]} / {key[1]}',value) for key,value in counts.items())))
    print('entry cohorts',dict(counts),flush=True)
    for row in summary:
        if row['period']=='later':
            print(row,flush=True)


if __name__=='__main__':
    main()
