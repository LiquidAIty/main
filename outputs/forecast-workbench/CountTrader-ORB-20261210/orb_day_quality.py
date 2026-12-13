"""Day-level forecast diagnostic on a fixed long ORB policy, using only saved evidence."""
from pathlib import Path
import gzip,json,csv
from datetime import datetime
from statistics import mean
from collections import defaultdict

ROOT=Path(__file__).resolve().parent; OUT=ROOT/'orb-source-comparison'
def read(p):return json.load(gzip.open(p,'rt'))
rows=[]; conditional=[]
for sym in ('SPY','GLD','USO'):
    study=read(ROOT/f'{sym}-baseline-20260909-20261130.json.gz')
    days=read(ROOT/f'{sym}-evidence.json.gz')['days']
    for date,daily in sorted(study['days'].items()):
        bars=days[date]['bars'];first=bars[0];opening=first['open'];stop=first['low'];high=first['high']
        count=daily['count'];forecast=daily['median'];expiry=bars[-1]
        forecast_used=count is not None and forecast is not None
        predicted=(forecast-opening-.0005*(forecast+opening)) if forecast is not None else None
        row=dict(symbol=sym,date=date,cutoff=daily['cutoff'],openingPrice=opening,count=count,
            medianClose=forecast,netForecastRewardAtOpen=predicted,countAgrees=count>0 if count is not None else None,
            medianAgrees=predicted>0 if predicted is not None else None,both=bool(count>0 and predicted>0) if forecast_used else None,
            openingUp=first['close']>opening,relativeVolume=daily['relativeVolume'],traded=False,firstBreakout=None,
            entry=None,exit=None,reason='no-upward-close-breakout',netPerShare=None,netBps=None,profitable=False)
        # One entry max. First qualifying close through OR high, buy at next available open still above the range.
        for i in range(1,len(bars)-2):
            if bars[i-1]['close']<=high<bars[i]['close'] and bars[i+1]['open']>high:
                entry=bars[i+1]['open'];px=expiry['open'];why='expiration'
                for b in bars[i+1:-1]:
                    if b['low']<=stop: px=min(stop,b['open']);why='opening-range stop';break
                if why=='expiration' and px<=stop:why='gap at expiration'
                net=px-entry-.0005*(entry+px)
                row.update(traded=True,firstBreakout=bars[i]['availableAfter'],entry=entry,exit=px,
                    reason=why,netPerShare=net,netBps=10000*net/entry,profitable=net>0)
                break
        rows.append(row)
def describe(r):
    trades=[a for a in r if a['traded']]
    return dict(sessions=len(r),breakouts=len(trades),noTrade=len(r)-len(trades),winners=sum(a['profitable'] for a in r),
        meanNetBpsPerTrade=mean(a['netBps'] for a in trades) if trades else None)
for sym in ('ALL','SPY','GLD','USO'):
 for window,low,high in [('all','2026-09-09','2026-11-30'),('early','2026-09-09','2026-10-16'),('later','2026-10-19','2026-11-30')]:
    subset=[r for r in rows if (sym=='ALL' or r['symbol']==sym) and low<=r['date']<=high]
    for label,test in [('all',lambda r:True),('Count>0',lambda r:r['countAgrees']),('median covers fees',lambda r:r['medianAgrees']),
            ('both',lambda r:r['both']),('not both',lambda r:r['both'] is False),
            ('both + green opening + RVOL>=1',lambda r:r['both'] and r['openingUp'] and r['relativeVolume']>=1)]:
        conditional.append(dict(symbol=sym,period=window,screen=label,**describe([r for r in subset if test(r)])))
for name,data in [('ordinary-orb-day-opportunities.csv',rows),('opening-forecast-conditional.csv',conditional)]:
 with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
print([v for v in conditional if v['symbol']=='ALL' and v['screen'] in ('all','both','not both')])

