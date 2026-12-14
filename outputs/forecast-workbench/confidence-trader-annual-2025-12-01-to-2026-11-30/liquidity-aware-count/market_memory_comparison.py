# Entity: Trading
# Relationship: Compares the structural and measured Harvest rules using retained OHLCV and matched Count lots, without writing orders.
# Entity: Confidence Count
# Relationship: Measures rolling directional evidence separately from the 64-session calibration and archived native exposure.

"""Run from apps/python-models with PYTHONPATH set to that directory. No broker or optimization submission."""
from bisect import bisect_right
from collections import defaultdict
import csv
from datetime import datetime
import gzip
import json
from math import isclose
from pathlib import Path
from zoneinfo import ZoneInfo

from app.python_models.quant_backtests import harvest_sessions
from app.python_models.trading_chart_context import market_memory,market_memory_structure

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
NY=ZoneInfo('America/New_York')
SLOTS=(12,36,66)  # 10:30, 12:30, 15:00 ET. Five-minute decision bar, following open for execution.
D=('volumeDelta','occupancyDelta','intensityDelta')


def load(path):
    with (gzip.open(path,'rt',encoding='utf8') if path.suffix=='.gz' else path.open(encoding='utf8')) as f:
        return json.load(f)


def time(s):
    return datetime.fromisoformat(s)


def check(row):
    v,o,i=(row.get(k) for k in D)
    if i is None or v is None or o is None or abs(1+o*i)<1e-9:
        return 0
    if not isclose(v,(o+i)/(1+o*i),abs_tol=1e-8):
        raise AssertionError((v,o,i))
    return 1


def observations(symbol,scope):
    daily=load(ROOT/'market'/f'{symbol}-daily.json')['rows']
    sessions=scope['scoredSessions']
    data=harvest_sessions(ROOT,symbol,scope['feed'],set(sessions),daily)
    def window(rows,size):
        ends=[time(r['availableAfter']) for r in rows]
        assert ends==sorted(set(ends))
        def read(cut):
            i=bisect_right(ends,cut)
            return rows[max(0,i-size):i]
        return read
    weeks=window(data['weeks'],10)
    hours=window(data['hours'],32)
    current=window(daily,40)
    tape=window([b for _,bars in sorted(data['history'].items()) for b in bars],4800)
    for day in sessions:
        bars=data['bars'].get(day,[])
        for slot in SLOTS:
            if slot+6>=len(bars):continue
            bar=bars[slot]
            cutoff=bar['timestamp']
            cut=time(cutoff)
            if time(bars[slot-1]['availableAfter'])!=cut:continue
            assert cut.astimezone(NY).hour*60+cut.astimezone(NY).minute==570+slot*5
            clocks=(current(cut),weeks(cut),hours(cut))
            raw=tape(cut)
            structure=market_memory_structure(*clocks,cutoff)
            mem=market_memory(*clocks,raw,cutoff)
            levels={r['side']:r['harvestEntryBoundary'] for r in structure.get('regions',[]) if r['regionType']=='harvest'}
            checks=sum(check(r) for r in mem.get('regions',[])+mem.get('priceProfile',[]))
            context=mem.get('momentum',{})
            out=dict(ticker=symbol,day=day,slot=slot,cutoff=cutoff,decision=bar['availableAfter'],checks=checks,
                close=bar['close'],high=bar['high'],low=bar['low'],nextOpen=bars[slot+1]['open'],
                mark=raw[-1]['close'],atr=mem.get('atr'),momentum=context.get('macdHistogramChange'),
                volatility=context.get('bollingerWidth'),widthChange=context.get('widthChange'),
                tapeVolume=sum(r['volume'] for r in raw[-7:]),priorMark=raw[-7]['open'],
                # Labels only. Never pass the next opening or future close as a model feature.
                future=bars[slot+6]['open'],priorUpper=levels.get('upper'),priorLower=levels.get('lower'))
            for side in ('upper','lower'):
                zone=mem.get('zones',{}).get(side,{})
                region=next((r for r in mem['regions'] if r['id']==side+'-liquidity'),{})
                out[side]=dict(peak=zone.get('peakPrice'),bounds=zone.get('liquidity'),entry=zone.get('harvestEntry'),
                    **{k:region.get(k) for k in (*D,*(d+'Change' for d in D))})
            yield out


def collect(path):
    scope=load(ROOT/'scope.json')
    with path.open('x',encoding='utf8') as target:
        for symbol in ('SPY','GLD','USO'):
            for i,r in enumerate(observations(symbol,scope)):
                target.write(json.dumps(r,allow_nan=False,separators=(',',':'))+'\n')
                if i%150==0:
                    target.flush()
                    print(symbol,i,r['day'],flush=True)
            print(symbol,i+1,'complete',flush=True)


def diagnostics(records):
    """Separate the raw evidence from the fitted reliability for both market directions."""
    from app.python_models.scalp_conviction import WINDOW,BOOST_SHARE,add_outcome,bin_stats,comparable
    from sklearn.ensemble import HistGradientBoostingClassifier
    from threadpoolctl import threadpool_limits
    import numpy as np
    from statistics import median
    days=sorted({r['day'] for r in records})
    by_day=defaultdict(list)
    for r in records:by_day[r['day']].append(r)
    stats=defaultdict(list)
    regimes=defaultdict(list)
    for sign,name in ((1,'upper'),(-1,'lower')):
        def features(r,arm):
            z=r[name]
            if z['volumeDelta'] is None:return None
            adverse=-sign*z['volumeDelta']
            key=(arm,name,datetime.fromisoformat(r['day']).weekday(),r['slot'],int(adverse>0),6)
            values=[adverse]
            if arm in 'EF':
                values.extend([-sign*z[k] if z[k]!=None else np.nan for k in D[1:]])
            if arm=='F':
                values.extend([-sign*z[k+'Change'] if z[k+'Change']!=None else np.nan for k in D])
                values.extend([r['volatility'],r['widthChange'],-sign*r['momentum'] if r['momentum']!=None else np.nan])
            return key,values
        def label(r):
            return int(sign*(r['future']-r['nextOpen'])<-.01)
        with threadpool_limits(limits=1):
            for i,day in enumerate(days):
                if i<WINDOW:continue
                prior=days[i-WINDOW:i]
                assert len(prior)==64 and prior[-1]<day
                for r in by_day[day]:
                    same=[v for d in prior for v in by_day[d] if v['slot']==r['slot'] and v['volatility']!=None]
                    if same and r['volatility']!=None:
                        high=r['tapeVolume']>median(v['tapeVolume'] for v in same)
                        wide=r['volatility']>median(v['volatility'] for v in same)
                        regimes[(sign,'high' if high else 'low','high' if wide else 'low')].append(label(r))
                for arm in 'DEF':
                    bins,reference={},{}
                    train,labels=[],[]
                    def encode(r):
                        pair=features(r,arm)
                        if not pair:return
                        key,values=pair
                        b=bin_stats(bins,key,source=reference)
                        return key,[*key[2:4],*b[:4],b[-1],*values]
                    for earlier in prior:
                        batch=[]
                        for r in by_day[earlier]:
                            values=encode(r)
                            if values:
                                key,x=values
                                train.append(x);labels.append(label(r))
                                batch.append((key,labels[-1]))
                        for k,y in batch:
                            add_outcome(bins,k,y);add_outcome(bins,comparable(k),y)
                            add_outcome(reference,k[:2],y)
                    targets=[(r,encode(r)) for r in by_day[day] if features(r,arm)]
                    if not targets or len(set(labels))<2:continue
                    model=HistGradientBoostingClassifier(max_iter=20,max_leaf_nodes=7,min_samples_leaf=12,
                              early_stopping=False,random_state=0).fit(np.asarray(train,dtype=float),labels)
                    probs=model.predict_proba(np.asarray([v[1] for r,v in targets],dtype=float))[:,1]
                    for (r,(key,x)),p in zip(targets,probs):
                        if not bins.get(comparable(key)):continue
                        probability=(1-BOOST_SHARE)*x[6]+BOOST_SHARE*float(p)
                        r.setdefault('probability',{}).setdefault(name,{})[arm]=probability
                        stats[(sign,arm)].append((probability,label(r)))
    return dict(calibration={str(k):dict(samples=len(v),brier=sum((p-y)**2 for p,y in v)/len(v),
                warnings=sum(p>.5 for p,y in v),correct=sum(y for p,y in v if p>.5),
                baseRate=sum(y for _,y in v)/len(v)) for k,v in stats.items()},
                volumeVolatility={str(k):dict(n=len(v),adverse=sum(v)) for k,v in regimes.items()})


def positions(record):
    return [*record['positions'],*([record['openPosition']] if record.get('openPosition') else [])]


def lots(record, daily):
    """Attribute reductions FIFO within Count before the native position. Keep original trade boundaries."""
    count_ids=set(record.get('countAddOrderIds',[]))
    reduce_ids={r['orderId'] for r in record.get('reductions',[])}
    for group,trade in enumerate(positions(record)):
        inventory=[]
        for fill in sorted([trade['open'],*trade['adds'],*trade['closes']],key=lambda f:f['id']):
            if fill['side']=='buy':
                inventory.append([fill,fill['quantity']])
                continue
            assert fill['side']=='sell'
            left=fill['quantity']
            for pair in inventory:
                source,held=pair
                added=source['orderId'] in count_ids
                if not held or (fill['orderId'] in reduce_ids and not added):continue
                used=min(held,left)
                yield group,added,source,fill,used
                pair[1]-=used;left-=used
                if left==0:break
            assert left==0
        for entry,held in inventory:
            if held:
                assert not trade['closes'] or trade is record.get('openPosition')
                yield group,entry['orderId'] in count_ids,entry,None,held


def account(record,market,observations,arm):
    """Fixed-entry shadow accounting only. Keep native and other exits and never reinvest early proceeds."""
    from datetime import time as clock
    def at_open(day):
        return datetime.combine(datetime.fromisoformat(day).date(),clock(9,30),tzinfo=NY)
    days=[r['session'] for r in record['equity']]
    assert days==sorted(days)
    final=time(market[days[-1]]['availableAfter'])
    original=positions(record)
    profits=defaultdict(float);adjustments=defaultdict(float)
    fee=0.0005
    grossSaved=foregone=benefit=penalty=fees=occupied=slip=0.
    opportunities=signals=early=positive=negative=0
    native_basis=0.
    for group,added,entry,exit,qty in lots(record,market):
        day=entry['session']
        start=at_open(day)
        end=at_open(exit['session']) if exit else final
        value=entry['price']*qty;buy_fee=entry['tradeCost']*qty/entry['quantity']
        old_px=exit['price'] if exit else market[days[-1]]['close']
        old_fee=exit['tradeCost']*qty/exit['quantity'] if exit else 0.
        old_net=old_px*qty-old_fee-value-buy_fee
        booked=old_net
        new_end=end;closed=bool(exit)
        fees+=buy_fee+old_fee
        if not added:native_basis+=value
        if added and arm in 'BCDEF':
            for r in observations:
                if r['day']<day:continue
                stamp=time(r['decision'])
                if stamp>=end:break
                opportunities+=1
                threshold=r['priorUpper'] if arm=='B' else r['upper']['entry']
                profitable=r['close']*qty*(1-fee)>value+buy_fee
                touched=threshold is not None and r['high']>=threshold
                warning=arm in 'DEF' and r.get('probability',{}).get('upper',{}).get(arm,0)>.5
                if not (profitable and touched or warning):continue
                assert time(r['cutoff'])<stamp
                signals+=1; early+=int(not (touched and profitable))
                px=r['nextOpen']-.01; new_fee=px*qty*fee
                fees+=new_fee-old_fee;slip+=.01*qty
                booked=px*qty-new_fee-value-buy_fee
                new_end=stamp;closed=True
                difference=booked-old_net
                grossSaved+=max(0.,max(0.,-old_net)-max(0.,-booked))
                foregone+=max(0.,max(0.,old_net)-max(0.,booked))
                positive+=int(difference>0);negative+=int(old_net>0 and difference<0)
                benefit+=max(0.,difference);penalty+=max(0.,-difference)
                for date in days:
                    if date<r['day']:continue
                    adjustments[date]+=difference if exit and date>=exit['session'] else (px-market[date]['close'])*qty-new_fee
                break
        occupied+=value*(new_end-start).total_seconds()/86400
        if closed:profits[group]+=booked
    closed_pnl=[profits[k] for k in range(len(record['positions']))]
    if arm in ('A','Control','Archive'):
        for observed,base in zip(closed_pnl,record['positions']):
            assert isclose(observed,base['pnl'],abs_tol=.01),(observed,base['pnl'])
    peak=100000.;drawdown=0.
    for day in record['equity']:
        equity=day['equity']+adjustments[day['session']]
        peak=max(peak,equity);drawdown=max(drawdown,peak-equity)
    wins=sum(max(0.,x) for x in closed_pnl);losses=sum(max(0.,-x) for x in closed_pnl)
    return dict(arm=arm,completedTrades=len(closed_pnl),grossWins=wins,grossLosses=losses,closedNet=wins-losses,
        markedNet=equity-100000.,worstLoss=max(0.,-min(closed_pnl)),drawdown=drawdown,
        fees=fees,modeledSlippage=slip,investedDollarDays=occupied,efficiency=(wins-2*losses)/occupied,
        eligibleLotObservations=opportunities,earlyLotExits=signals,warningOnly=early,betterExits=positive,
        profitableLotsCutShort=negative,avoidedLotLoss=grossSaved,foregoneProfit=foregone,
        betterExitDollars=benefit,worseExitDollars=penalty,nativeBasis=native_basis)


def sequences(records):
    """Descriptive comparison only, with the exact as-of zone held fixed across all rolling readings."""
    from collections import Counter
    from statistics import median
    from app.python_models.trading_chart_context import measure_liquidity_intervals
    ticker=records[0]['ticker']
    bars={}
    for suffix in ('','-holdout','-annual-prefix'):
        saved=load(HERE/f'{ticker}-five-minute-liquidity-observations{suffix}.json')
        assert saved['symbol']==ticker and saved['sourceTimeframe']=='5Min' and saved['adjustment']=='raw'
        for day,rows in saved['sessions'].items():
            bars.setdefault(day,rows)
    days=sorted({r['day'] for r in records})
    regime=defaultdict(Counter)
    orders=defaultdict(Counter)
    for r in records:
        i=days.index(r['day'])
        if i<64:continue
        peers=[v for v in records if v['day'] in days[i-64:i] and v['slot']==r['slot'] and v['volatility'] is not None]
        if not peers or r['volatility'] is None:continue
        high=r['tapeVolume']>median(q['tapeVolume'] for q in peers)
        wide=r['volatility']>median(q['volatility'] for q in peers)
        key=('high' if high else 'low')+' volume / '+('high' if wide else 'low')+' volatility'
        change=r['mark']-r['priorMark']
        forward=r['future']-r['nextOpen']
        regime[key]['observations']+=1
        regime[key]['continuations' if change*forward>0 else 'reversals' if change*forward<0 else 'flat']+=1
        current=bars[r['day']][:r['slot']]
        assert time(current[-1]['availableAfter'])<=time(r['cutoff'])
        for sign,name,opposing in ((1,'upper','down'),(-1,'lower','up')):
            bounds=r[name]['bounds']
            if not bounds:continue
            series=measure_liquidity_intervals(current[-13:],[dict(id=name+'-liquidity',side=name,low=bounds[0],high=bounds[1])],
                                              include_visits=True,directional_changes=True)['candles']
            if not series:continue
            path=series[0]['pressureTrend']
            tally=orders[name]
            tally['visited']+=1
            if any(p['intensityEligible'] for p in path):tally['twoSidedIntensity']+=1
            def first(predicate):
                return next((j for j,(old,new) in enumerate(zip(path,path[1:])) if predicate(old,new)),None)
            intensity=first(lambda a,b:a['intensityEligible'] and b['intensityEligible']
                and a[opposing+'Intensity'] is not None and b[opposing+'Intensity'] is not None
                and b[opposing+'Intensity']>a[opposing+'Intensity'])
            visits=first(lambda a,b:b[opposing+'OccupiedIntervals']>a[opposing+'OccupiedIntervals'])
            volume=first(lambda a,b:a['volumeDelta'] is not None and b['volumeDelta'] is not None
                and sign*a['volumeDelta']>=0>sign*b['volumeDelta'])
            if intensity is not None and visits is not None:
                tally['intensityFirst' if intensity<visits else 'visitsFirst' if visits<intensity else 'sameBar']+=1
            adverse=sign*forward<-.01
            if all(x is not None for x in (intensity,visits,volume)):
                tally['allThree']+=1
                if intensity<visits<volume and r['momentum'] is not None and sign*r['momentum']<0:
                    tally['proposedOrderWithDeterioration']+=1
                    tally['proposedThenAdverse']+=int(adverse)
            if all(v['occupancyDelta'] is not None and sign*v['occupancyDelta']<0 for v in path[-3:]):
                tally['persistent']+=1
                tally['persistentThenAdverse']+=int(adverse)
            if any(a['intensityDelta'] is not None and b['intensityDelta'] is not None and c['intensityDelta'] is not None
                   and sign*a['intensityDelta']>=0>sign*b['intensityDelta'] and sign*c['intensityDelta']>=0
                   for a,b,c in zip(path,path[1:],path[2:])):
                tally['oneBarIntensitySpike']+=1
                tally['spikeThenAdverse']+=int(adverse)
    return dict(sequences=dict(orders),regimes=dict(regime))


def analyze(source):
    from math import fsum
    with source.open(encoding='utf8') as stream:
        records=[json.loads(line) for line in stream]
    original=load(ROOT/'standardized-kronos-count'/'validated-inputs.json.gz')
    result={}
    for file in sorted((HERE/'receipts').glob('*--harvest-sensitivity-existing-or-control.json.gz')):
        control=load(file)
        ticker=control['ticker']
        obs=[r for r in records if r['ticker']==ticker]
        assert sorted({r['day'] for r in obs})==original['sessions']
        assert len({r['cutoff'] for r in obs})==len(obs)
        native=next(c for c in original['cases'] if (c['ticker'],c['bot'])==(ticker,control['bot']))
        archived=load(next((HERE/'receipts').glob(ticker+'*--intraday-harvest-causal-c.json.gz')))
        market={r['session']:r for r in load(ROOT/'market'/f'{ticker}-daily.json')['rows']}
        scores=diagnostics(obs)
        accounts=[account(native,market,obs,'A'),account(control,market,obs,'Control'),account(archived,market,obs,'Archive')]
        for arm in 'BCDEF':
            accounts.append(account(control,market,obs,arm))
        assert all(isclose(r['nativeBasis'],accounts[1]['nativeBasis']) for r in accounts[3:])
        assert isclose(accounts[0]['markedNet'],native['pnl'],abs_tol=.01)
        for a in accounts[3:]:
            a['grossLossReductionVsControl']=accounts[1]['grossLosses']-a['grossLosses']
            a['profitRetainedVsControl']=a['grossWins']/accounts[1]['grossWins'] if accounts[1]['grossWins'] else None
        result[ticker]=dict(bot=control['bot'],samples=len(obs),identities=sum(r['checks'] for r in obs),
            available={side:sum(r[side]['entry'] is not None for r in obs) for side in ('upper','lower')},
            accounts=accounts,**scores,**sequences(obs))
        print(ticker,len(obs),[(r['arm'],round(r['markedNet'],2)) for r in accounts],flush=True)
    return result


if __name__=='__main__':
    observations_file=HERE/'volume-discovery-observations.jsonl'
    if not observations_file.exists():
        collect(observations_file)
    comparison=analyze(observations_file)
    print(json.dumps(comparison,allow_nan=False,indent=2))
