# Entity: Trading
# Relationship: Measures one causal volatility-padded liquidity region from saved five-minute bars at each supported research clock.
from collections import defaultdict, deque
from math import floor
from statistics import fmean, median

from study_inputs import divide, iso, write_csv

CLOCKS = (5,15,30,60,240,390)
LOOKBACK = 6
REFERENCE_LENGTH = 20


def signed_er(closes):
    distance=sum(abs(b-a) for a,b in zip(closes,closes[1:]))
    return (closes[-1]-closes[0])/distance if distance else 0.


def venue_features(bars, low, high):
    width=(high-low)/8
    volume=positive=0.
    occupied=0
    visits=[0]*8
    volumes=[0.]*8
    for bar in bars:
        length=bar['high']-bar['low']
        overlap=max(0.,min(high,bar['high'])-max(low,bar['low']))
        if length:
            allocated=bar['volume']*overlap/length
        else:
            allocated=bar['volume'] if low<=bar['close']<=high else 0.
        if not allocated:
            continue
        occupied+=1
        volume+=allocated
        positive+=allocated if bar['close']>=bar['open'] else 0.
        for i in range(8):
            lower=low+i*width; upper=lower+width
            part=max(0.,min(upper,bar['high'])-max(lower,bar['low']))
            if length==0:
                match=min(7,max(0,floor((bar['close']-low)/width)))==i
                part_volume=allocated if match else 0.
            else:
                part_volume=bar['volume']*part/length
            if part_volume>0:
                visits[i]+=1
                volumes[i]+=part_volume
    return dict(estimatedInsideVolume=volume,
        intensity=divide(volume,occupied*(high-low)),pressure=divide(2*positive-volume,volume),
        occupiedBars=occupied,regionalVisitShare=divide(occupied,len(bars)),
        medianPriceBinVisitShare=median(visits)/len(bars),
        maxPriceBinVisitShare=max(visits)/len(bars),
        peakBinVolumeShare=divide(max(volumes),volume),priceBinVolumes='|'.join(f'{v:.5f}' for v in volumes))


def available_regional_evidence(market):
    output=[]
    active={}
    hourly={}
    for symbol,data in market.items():
        prior={n:deque(maxlen=LOOKBACK+1) for n in CLOCKS}
        reference=defaultdict(lambda:deque(maxlen=REFERENCE_LENGTH))
        for session,day in data['days'].items():
            start=day['first']; close=day['close']
            for minutes in CLOCKS:
                width=minutes*60
                endpoints=(close,) if minutes==390 else range(start+width,close+1,width)
                for end in endpoints:
                    begin=start if minutes==390 else end-width
                    bars=[day['bars'][time] for time in range(begin,end,300)]
                    point=dict(high=max(b['high'] for b in bars),low=min(b['low'] for b in bars),close=bars[-1]['close'])
                    if minutes==60 and len(prior[minutes])>=LOOKBACK:
                        facts=[a['close'] for a in prior[minutes]]+[point['close']]
                        hourly[symbol,session,end]=signed_er(facts[-LOOKBACK-1:])
                    if len(prior[minutes])>=LOOKBACK:
                        history=list(prior[minutes])
                        true_ranges=[max(b['high']-b['low'],abs(b['high']-a['close']),abs(b['low']-a['close']))
                                     for a,b in zip(history,history[1:])]
                        padding=.25*fmean(true_ranges)
                        low=min(x['low'] for x in history)-padding
                        high=max(x['high'] for x in history)+padding
                        if high>low:
                            evidence=venue_features(bars,low,high)
                            history_key=minutes,(end-start)//60
                            ref=reference[history_key]
                            volume=median(x['estimatedInsideVolume'] for x in ref) if len(ref)>=5 else None
                            intensity_samples=[x['intensity'] for x in ref if x['intensity'] is not None]
                            intensity=median(intensity_samples) if len(intensity_samples)>=5 else None
                            occupancy=median(x['maxPriceBinVisitShare'] for x in ref) if len(ref)>=5 else None
                            row=dict(ticker=symbol,session=session,time=iso(end),seconds=end,minutes=minutes,
                                low=low,high=high,observedClose=point['close'],priorReferenceCount=len(ref),
                                relativeVolume=divide(evidence['estimatedInsideVolume'],volume),
                                relativeIntensity=divide(evidence['intensity'],intensity) if evidence['intensity'] else None,
                                occupancyReference=occupancy,source='Observed OHLCV; estimated uniform within-bar price overlap and candle-sign volume',
                                **evidence)
                            output.append(row)
                            since=end-start
                            if minutes in (5,15,30) and since==minutes*60 or minutes==60:
                                active[symbol,session,end]=row
                            ref.append(evidence)
                    prior[minutes].append(point)
    write_csv('liquidity-region-observations.csv',output)
    return active,hourly


def zone_trigger(row, side, mode):
    if mode=='L1':
        return row['observedClose']<row['low'] if side>0 else row['observedClose']>row['high']
    if row['pressure'] is None or side*row['pressure']>-.10:
        return False
    if mode=='L2':
        return True
    if row['relativeIntensity'] is None or row['relativeIntensity']<1:
        return False
    if mode=='L3':
        return True
    if row['relativeVolume'] is None or row['relativeVolume']<1:
        return False
    if mode=='L4':
        return True
    return row['occupancyReference'] is not None and row['maxPriceBinVisitShare']>=row['occupancyReference']
