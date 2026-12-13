# Entity: Trading
# Relationship: Tests compatible opening-breakout confirmations with a fixed 10:00 Eastern entry deadline on retained market bars.
from collections import defaultdict,deque
from statistics import fmean, median

from study_inputs import ANNUAL,FEE,OPENING,SPLIT,SYMBOLS,divide,iso,read,sign,stamp,write_csv,write_json

METHODS=('touch','close','close + volume','close + VWAP','hold outside','break and retest',
         'confirmed breakout 2-of-3','confirmed breakout 3-of-3')
CUTOFF_MINUTES=30
RVOL_MINIMUM=1.2


def opening_candidates(bars,history,opening_bars,*,first_only=True):
    if len(bars)<=opening_bars:
        return
    first=bars[:opening_bars]
    upper=max(row['high'] for row in first)
    lower=min(row['low'] for row in first)
    limit=min(CUTOFF_MINUTES//5,len(bars)-1)
    prior_outside=0
    used=set()
    pv=sum((b['high']+b['low']+b['close'])/3*b['volume'] for b in first)
    volume=sum(b['volume'] for b in first)
    for i in range(opening_bars,limit):
        bar=bars[i]
        pv+=(bar['high']+bar['low']+bar['close'])/3*bar['volume']
        volume+=bar['volume']
        vwap=pv/volume if volume else None
        executable=bars[i+1]['open']
        side=1 if bar['close']>upper else -1 if bar['close']<lower else 0
        touched_long=bar['high']>upper
        touched_short=bar['low']<lower
        touch_side=1 if touched_long and not touched_short else -1 if touched_short and not touched_long else 0
        prior_volume=history.get(i,())
        rvol=divide(bar['volume'],median(prior_volume)) if len(prior_volume)==14 else None
        hold=side!=0 and side==prior_outside
        retest=hold and (bar['low']<=upper if side>0 else bar['high']>=lower)
        participation=rvol is not None and rvol>=RVOL_MINIMUM
        vwap_agrees=vwap is not None and side!=0 and side*(bar['close']-vwap)>0 and side*(executable-vwap)>0
        persistence=hold or retest
        confirmations=sum((participation,vwap_agrees,persistence))
        candidates={
            'touch':touch_side,
            'close':side,
            'close + volume':side if participation else 0,
            'close + VWAP':side if vwap_agrees else 0,
            'hold outside':side if hold else 0,
            'break and retest':side if retest else 0,
            'confirmed breakout 2-of-3':side if confirmations>=2 else 0,
            'confirmed breakout 3-of-3':side if confirmations==3 else 0,
        }
        for method,direction in candidates.items():
            if not direction or first_only and method in used:
                continue
            boundary=upper if direction>0 else lower
            if direction*(executable-boundary)<0:
                continue
            used.add(method)
            yield dict(method=method,openingMinutes=opening_bars*5,direction=direction,entryIndex=i+1,
                       rangeLow=lower,rangeHigh=upper,boundary=boundary,entryPrice=executable,
                       signalClose=bar['close'],relativeVolume=rvol,vwap=vwap,participation=participation,
                       vwapAgrees=vwap_agrees,heldOutside=hold,retested=retest,confirmations=confirmations)
        prior_outside=side


def confirmed_opening_breakout(bars, prior_slot_volumes):
    """Return the tested volume-confirmed five-minute range break."""
    return next((row for row in opening_candidates(bars,prior_slot_volumes,opening_bars=1)
                 if row['method']=='close + volume'),None)


def outcomes():
    market_scope=read(ANNUAL/'scope.json')
    days=set(market_scope['scoredSessions'])
    observed=[]
    for symbol in SYMBOLS:
        saved=read(OPENING/f'{symbol}-evidence.json.gz')['days']
        history=defaultdict(lambda:deque(maxlen=14))
        for day,info in sorted(saved.items()):
            bars=info['bars']
            if day in days:
                start=stamp(bars[0]['timestamp'])
                for opening_bars in (1,3):
                    for r in opening_candidates(bars,history,opening_bars):
                        entry=r['entryIndex']; direction=r['direction']; price=r['entryPrice']
                        # bars[-6] is the first executable quote 30 minutes before scheduled close.
                        for label,end in (('60 minutes',entry+12),('30 minutes before close',len(bars)-6)):
                            if end>=len(bars) or end<=entry:
                                continue
                            quote=bars[end]['open']
                            sign_move=sign(quote-price)
                            path=bars[entry:end]
                            favorable=(max(price,quote,max(x['high'] for x in path))-price if direction>0 else
                                      price-min(price,quote,min(x['low'] for x in path)))/price
                            adverse=(price-min(price,quote,min(x['low'] for x in path)) if direction>0 else
                                     max(price,quote,max(x['high'] for x in path))-price)/price
                            observed.append(dict(symbol=symbol,session=day,phase='development' if day<SPLIT else 'later',
                                entryTime=iso(stamp(bars[entry]['timestamp'])),minutesSinceOpen=(stamp(bars[entry]['timestamp'])-start)/60,
                                target=label,targetTime=iso(stamp(bars[end]['timestamp'])),targetPrice=quote,
                                directionCorrect=direction==sign_move,flat=sign_move==0,
                                directionalNetBps=10000*(direction*(quote-price)-FEE*(price+quote))/price,
                                favorableBps=10000*favorable,adverseBps=10000*adverse,**r))
            for slot,bar in enumerate(bars):
                history[slot].append(bar['volume'])
    return observed


def measure(episodes):
    results=[]
    for period in ('development','later','annual'):
        for horizon in ('60 minutes','30 minutes before close'):
            for opening in (5,15):
                for method in METHODS:
                    for ticker in (*SYMBOLS,'ALL'):
                        rows=[r for r in episodes if r['method']==method and r['target']==horizon and r['openingMinutes']==opening
                              and (period=='annual' or r['phase']==period) and (ticker=='ALL' or r['symbol']==ticker)]
                        longs=[r for r in rows if r['direction']==1 and not r['flat']]
                        shorts=[r for r in rows if r['direction']==-1 and not r['flat']]
                        long=divide(sum(r['directionCorrect'] for r in longs),len(longs))
                        short=divide(sum(r['directionCorrect'] for r in shorts),len(shorts))
                        results.append(dict(method=method,openingMinutes=opening,ticker=ticker,period=period,target=horizon,
                            entries=len(rows),longN=len(longs),shortN=len(shorts),
                            balancedAccuracy=(long+short)/2 if long is not None and short is not None else None,
                            directionalAccuracy=divide(sum(r['directionCorrect'] for r in rows),len(longs)+len(shorts)),
                            meanNetBps=fmean(r['directionalNetBps'] for r in rows) if rows else None,
                            medianAdverseBps=median(r['adverseBps'] for r in rows) if rows else None,
                            medianEntryMinutes=median(r['minutesSinceOpen'] for r in rows) if rows else None))
    return results


def main():
    episodes=outcomes()
    metrics=measure(episodes)
    write_csv('confirmed-opening-breakout-events.csv',episodes)
    write_csv('confirmed-opening-breakout-comparison.csv',metrics)
    write_json('confirmed-opening-breakout-contract.json',dict(
        start='09:30 America/New_York',lastExecutableEntry='10:00 America/New_York',
        selectedOpeningRangeMinutes=5,testedOpeningRangeMinutes=[5,15],comparisonKey='close + volume',
        candidate='Freeze the first five-minute range. Require a completed close outside it, sufficient breakout-bar volume, and an executable quote still outside it before expiration.',
        participation='Completed breakout/confirmation bar volume ≥1.2x the median of 14 completed historical observations at its clock slot.',
        vwap='Close and next executable opening quote stay on breakout side of session HLC3 VWAP.',
        optionalPersistence='Two consecutive closed bars outside the range, with a boundary retest and reclaim counted in the same evidence family. Kept as comparison arms.',
        submission='Next bar opening quote must remain at or beyond the breakout boundary. One hypothetical entry per ticker and session per rule.',
        firstMinute='Unsupported by the archived five-minute bars.',
        sourceDifferences='Pderer/Stocks in Play supply the frozen range and participation. Bateman supplies the close and relative-volume concept. Ascendro supplies retest evidence. Saarva midpoint remains a pullback price, and Brusco supplies opening bias rather than a break trigger.',
        proof='Observed quote-to-quote directional movement with 5 basis points per side. Later dates were already observed in the parent study. Selection identifies a research candidate with negative net realized movement in the later block.'))
    for row in metrics:
        if row['ticker']=='ALL' and row['period']=='later' and row['target']=='60 minutes':
            print(row,flush=True)


if __name__=='__main__':
    main()
