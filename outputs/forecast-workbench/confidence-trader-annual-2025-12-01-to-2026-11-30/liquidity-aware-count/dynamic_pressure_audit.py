# Entity: Trading
# Relationship: Screens dynamic Harvest boundaries against actual Count lots without changing saved replay decisions.

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
from math import fsum

from current_zone_harvest import REFERENCE
from intraday_harvest import CASES, SLIPPAGE, retained_observations
import run
from app.python_models.quant_backtests import _read_report


@dataclass
class Lot:
    units: float
    basis: float
    fee_per_share: float
    counted: bool
    exits: list = field(default_factory=list)


def lots_by_session(position,count_ids,reductions):
    events=defaultdict(list)
    for fill in [position['open'],*position['adds'],*position['closes']]:
        events[fill['session']].append(fill)
    close_ids={fill['id'] for fill in position['closes']}
    inventory=[]
    timeline={}
    for day, fills in sorted(events.items()):
        for f in sorted(fills,key=lambda row:row['id']):
            quantity=f['quantity']
            if f['id'] not in close_ids:
                lot=Lot(quantity,f['price'],f['tradeCost']/quantity,f['orderId'] in count_ids)
                inventory.append([lot,quantity])
                continue
            while quantity>1e-8:
                ix=next(i for i,(lot,_) in enumerate(inventory) if lot.counted) if f['orderId'] in reductions else 0
                lot,left=inventory[ix]
                n=min(left,quantity)
                lot.exits.append((n,f))
                quantity-=n
                if left-n<=1e-8:
                    inventory.pop(ix)
                else:
                    inventory[ix][1]-=n
        timeline[day]=tuple((lot,n) for lot,n in inventory if lot.counted)
    return timeline


def dynamic_boundary(high,low,atr,side,pressure):
    anchor=high if side>0 else low
    return anchor-side*atr*(.25+max(0.,pressure))


def compare(lots,next_open,side,rate,ending_mark,session):
    price=next_open-side*SLIPPAGE
    alternative=control=0.
    actual_dates=set()
    for lot,n in lots:
        alternative += n*(side*(price-lot.basis)-lot.fee_per_share-rate*price)
        remaining=n
        for quantity,fill in lot.exits:
            if fill['session']<=session:
                continue
            qty=min(quantity,remaining)
            control += qty*(side*(fill['price']-lot.basis)-lot.fee_per_share-fill['tradeCost']/fill['quantity'])
            actual_dates.add(fill['session'])
            remaining-=qty
            if remaining<=1e-8:
                break
        if remaining>1e-8:
            control += remaining*(side*(ending_mark-lot.basis)-lot.fee_per_share)
            actual_dates.add('ending mark')
    return price,alternative,control,alternative-control,','.join(sorted(actual_dates))


def diagnostic(ticker,bot):
    bundle=run.replay.read(run.INPUTS)
    case=next(c for c in bundle['cases'] if (c['ticker'],c['bot'])==(ticker,bot))
    saved=run.replay.read(run.series(case,REFERENCE))
    scope=_read_report(run.ANNUAL,'scope.json')
    market=_read_report(run.ANNUAL,f'market/{ticker}-daily.json')['rows']
    observations=retained_observations(ticker,scope,market)
    rate=scope['feeBps']/10000
    ending=next(row['close'] for row in market if row['session']==scope['scoredSessions'][-1])
    trades=saved['positions']+([saved['openPosition']] if saved.get('openPosition') else [])
    worst=min(saved['positions'],key=lambda row:row['pnl'])
    count_ids=set(saved['countAddOrderIds'])
    reductions={r['orderId'] for r in saved['reductions']}
    firsts=[]
    for t in trades:
        side=1 if t['open']['side']=='buy' else -1
        inventory=()
        candidate_seen=False
        timeline=lots_by_session(t,count_ids,reductions)
        for session in scope['scoredSessions']:
            if t['open']['session']>session or (t in saved['positions'] and t['closes'][-1]['session']<=session):
                continue
            new=timeline.get(session,inventory)
            if new!=inventory:
                candidate_seen=False
            inventory=new
            if not inventory:
                continue
            high,low,atr,samples=observations[session]
            normal=dynamic_boundary(high,low,atr,side,0.)
            normal_fired=False
            for i,(bar,_,at,raw,scale,near,prior) in enumerate(samples):
                mark=bar['close']
                profitable=fsum(n*(side*(mark-lot.basis)-lot.fee_per_share-rate*mark)
                                for lot,n in inventory)>0
                extreme=bar['high'] if side>0 else bar['low']
                normal_fired |= profitable and side*(extreme-normal)>=0
                if raw is None or not scale or not (pressure:=side*raw/scale)>0:
                    continue
                level=dynamic_boundary(high,low,atr,side,pressure)
                reached=side*(mark-level)>=0
                if i+1<len(samples):
                    next_open=samples[i+1][0]['open']
                    executed_at=samples[i+1][1].isoformat()
                else:
                    following=next((observations[d][3][0] for d in scope['scoredSessions'] if d>session),None)
                    if following is None:
                        continue
                    next_open=following[0]['open']
                    executed_at=following[1].isoformat()
                px,net,actual,delta,dates=compare(inventory,next_open,side,rate,ending,session)
                if t is worst and pressure>=.10:
                    print('WORST',at.isoformat(),round(pressure,6),round(level,4),mark,round(px,4),
                          reached,round(net,2),round(actual,2),round(delta,2),dates,flush=True)
                if i+1<len(samples) and reached and not normal_fired and not candidate_seen:
                    candidate_seen=True
                    firsts.append(dict(ticker=ticker,nativeOpen=t['open']['session'],wholeTradePnl=t['pnl'],
                                       cutoff=at.isoformat(),executedAt=executed_at,
                                       price=px,net=net,control=actual,delta=delta,boundary=level,
                                       observedPrice=mark,pressure=pressure,shares=fsum(n for _,n in inventory),
                                       controlExit=dates))
    print('SCREEN',ticker,len(firsts),'gross benefit',
          round(fsum(r['delta'] for r in firsts if r['delta']>0),2),'gross cost',
          round(-fsum(r['delta'] for r in firsts if r['delta']<0),2),flush=True)
    for r in firsts:
        print('EVENT',r,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('case',choices=CASES)
    diagnostic(*parser.parse_args().case.split('/'))
