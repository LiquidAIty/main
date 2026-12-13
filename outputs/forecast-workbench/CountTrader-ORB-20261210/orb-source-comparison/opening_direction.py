"""First confirmed opening-range direction vs the close; an independent first/last half-hour diagnostic."""
import gzip,json,csv,collections
from datetime import datetime
from pathlib import Path
from statistics import mean
out=Path(__file__).resolve().parent; root=out.parent
def read(path):return json.load(gzip.open(path,'rt'))
def sign(x):return 1 if x>0 else -1 if x<0 else 0
rows=[];alt=[]
for sym in ('SPY','GLD','USO'):
    bars=read(root/f'{sym}-evidence.json.gz')['days']
    dates=sorted(bars)
    for day,info in read(root/f'{sym}-baseline-20260909-20261130.json.gz')['days'].items():
        v=bars[day]['bars'];first=v[0];opening=first['open'];actual=v[-1]['close'];expiry=v[-1]['open']
        c=sign(info['count']) if info['count'] is not None else None
        for i in range(1,len(v)-2):
            side=1 if v[i]['close']>first['high'] else -1 if v[i]['close']<first['low'] else 0
            if not side:continue
            price=v[i+1]['open']
            if not (price>first['high'] if side>0 else price<first['low']):continue
            net=side*(expiry-price)-.0005*(expiry+price)
            rows.append(dict(symbol=sym,date=day,signalKnown=v[i]['availableAfter'],side=side,count=info['count'],
                agrees=c==side if c else None,dayCloseAligned=sign(actual-opening)==side,
                medianAgrees=side*(info['median']-price)>.0005*(info['median']+price) if info['median'] else None,
                open=opening,entry=price,close=actual,expiryOpen=expiry,expiryNetPositive=net>0,netBps=net/price*10000))
            break
        prev=bars[dates[dates.index(day)-1]]['bars'][-1]['close']
        strength=sign(v[5]['close']-prev)
        if strength>0:
            price=v[-6]['open'];net=(expiry-price)-.0005*(price+expiry)
            alt.append(dict(symbol=sym,date=day,observedThrough=v[5]['availableAfter'],entryTime=v[-6]['timestamp'],
                exitTime=v[-1]['timestamp'],start=price,exit=expiry,netReturn=net/price,capitalDaysPerDollar=25/1440))
for name,table in [('first-breakout-vs-close',rows),('opening-to-closing-momentum',alt)]:
    with (out/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(table[0]));w.writeheader();w.writerows(table)
for sym in ('ALL','SPY','GLD','USO'):
 for label,cond in [('all',lambda r:True),('count agrees',lambda r:r['agrees']),('count disagrees',lambda r:r['agrees'] is False),('both',lambda r:r['agrees'] and r['medianAgrees'])]:
    rs=[r for r in rows if (sym=='ALL' or r['symbol']==sym) and cond(r)]
    print(sym,label,len(rs),sum(r['dayCloseAligned'] for r in rs),sum(r['expiryNetPositive'] for r in rs),round(mean(r['netBps'] for r in rs),2) if rs else None)
 rs=[r for r in alt if sym=='ALL' or sym==r['symbol']]
 print('Gao',sym,len(rs),sum(x['netReturn']>0 for x in rs),mean(x['netReturn'] for x in rs)*10000,1000*sum(x['netReturn'] for x in rs)/sum(x['capitalDaysPerDollar'] for x in rs))

