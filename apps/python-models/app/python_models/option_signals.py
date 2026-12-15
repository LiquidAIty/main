# Entity: Trading
# Relationship: Applies native Bollinger and RSI rules and projects the stock chart's MACD and anchored VWAP on each option research path.

from math import isfinite
from statistics import median
from app.python_models.daily_strategy_rules import _wilder_rsi

UNDERLYING='bollinger_rsi_reversion'
NAMES={'target_harvest':'Target Harvest Original','target_recovery':'Target Harvest Recovery',
       'target_count':'Target Harvest Count','target_diagonal':'Target Harvest Diagonal',
       'target_diagonal_count':'Target Harvest Diagonal Count',
       'reversion_credit':'Bollinger RSI Credit','count_reversion':'Count Reversion',
       'count_reversion_harvest':'Count Reversion Harvest'}


def readings(bars,length=20,deviation=2.,period=14,upper=70.,lower=30.):
    import pandas as pd
    from pandas_ta_classic import bbands
    if not (2<=length<=120 and 2<=period<=120 and 0<deviation<=10 and 0<=lower<upper<=100):
        raise ValueError('Invalid Bollinger or RSI settings.')
    close=pd.Series([b['close'] for b in bars],dtype=float)
    if len(close)<max(length,period+1):return [None]*len(close)
    bands=bbands(close,length=length,std=deviation,ddof=0,mamode='sma',talib=False)
    rsi=_wilder_rsi(close,period)
    out=[]
    for i,(lo,mid,hi) in enumerate(bands.iloc[:,:3].itertuples(index=False,name=None)):
        value=float(rsi.iloc[i])
        if not all(map(isfinite,[lo,mid,hi,value])) or not mid:
            out.append(None);continue
        change=value-float(rsi.iloc[i-1])
        price=float(close.iloc[i])
        out.append(dict(timestamp=bars[i]['timestamp'],upper=hi,middle=mid,lower=lo,bandwidth=(hi-lo)/mid,
                        rsi=value,direction=(1 if change>0 else -1 if change<0 else 0) if isfinite(change) else None,
                        close=price,signal=1 if price<lo and value<=lower else -1 if price>hi and value>=upper else 0))
    return out


def projections(history,paths,**settings):
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.observed_trend import price_chart_indicators
    current=readings(history,**settings)
    samples=[]
    if not current or current[-1] is None:return dict(current=None,paths=[],ranges=[])
    for path in paths:
        points=path.get('points') or []
        if not points or path.get('valid') is False:continue
        previous=_timestamp(history[-1]['timestamp'])
        for i,b in enumerate(points,1):
            try:
                stamp=_timestamp(b['timestamp'])
                o,h,l,c=(b[k] for k in ('open','high','low','close'))
                if (b.get('valid') is False or b.get('step',i)!=i or stamp<=previous or
                    not all(type(v) in (float,int) and isfinite(v) for v in (o,h,l,c)) or
                    not 0<l<=min(o,c)<=max(o,c)<=h):break
                previous=stamp
            except (ValueError,TypeError,KeyError):break
        else:
            values=readings([*history,*points],**settings)[len(history):]
            if not all(values):continue
            chart=price_chart_indicators(history,points)[len(history):]
            if len(chart)==len(values):
                for reading,trend in zip(values,chart,strict=True):
                    reading.update({key:trend[key] for key in ('macd','macdSignal','vwap')})
            samples.append(values)
    ranges=[]
    for points in zip(*samples):
        if len({p['timestamp'] for p in points})!=1:break
        row=dict(timestamp=points[0]['timestamp'],samples=len(points))
        for field in ('upper','lower','middle','bandwidth','rsi','direction','macd','macdSignal','vwap'):
            values=[p.get(field) for p in points]
            if all(value is not None for value in values):
                row[field]=[min(values),median(values),max(values)]
        ranges.append(row)
    return dict(current=current[-1],paths=samples,ranges=ranges)


def assessment(projection,expiry,side):
    now=projection.get('current')
    rows=[]
    for path in projection.get('paths',[]):
        end=next((i for i,v in enumerate(path) if v['timestamp'][:10]==expiry),None)
        if end is None:continue
        seq=path[:end+1]
        last=seq[-1]
        inside=lambda p:p['lower']<=p['close']<=p['upper']
        toward=lambda p:abs(p['close']-p['middle'])<abs(now['close']-now['middle'])
        rows.append(dict(inside=inside(last),toward=toward(last),expanding=last['bandwidth']>now['bandwidth'],
            rsiChange=last['rsi']-now['rsi'],firstInside=next((i for i,p in enumerate(seq,1) if inside(p)),None),
            firstMean=next((i for i,p in enumerate(seq,1) if side*(p['close']-p['middle'])>=0),None),
            aligned=inside(last) and toward(last) and side*(last['rsi']-now['rsi'])>0))
    return dict(samples=len(rows),aligned=sum(r['aligned'] for r in rows),paths=rows)


def exit_checks(open_credit,close_debit,reading,side,*,forecast_failed=False,structure_failed=False,
                protective=False,dte=None,time_exit=None):
    remaining=close_debit/open_credit if open_credit>0 and close_debit is not None else None
    exits={f'capture{p}':remaining is not None and remaining<=(100-p)/100 for p in (50,75,90)}
    exits.update(expiration=dte==0,mean=side*(reading['close']-reading['middle'])>=0,
                 rsi=side*(reading['rsi']-50)>=0,forecast=forecast_failed,structure=structure_failed,
                 time=dte is not None and time_exit is not None and dte<=time_exit)
    return dict(remaining=remaining,captured=None if remaining is None else 1-remaining,
                exits={k:bool(v or protective) for k,v in exits.items()})


def structures(chain,history,projection,count,*,target=None,far=None,width=None,risk=None,fees=0.,observed=None):
    from app.python_models.count_condor import _leg,_standard,_terms
    from app.python_models.trading_option_scenarios import ScenarioDraft,ScenarioLeg,option_scenarios
    from datetime import date
    expiry=chain.get('expiry')
    symbol=chain['symbol']
    spot=chain.get('underlyingPrice')
    today=chain['session']
    rows=[r for r in chain.get('contracts',[]) if _standard(r,symbol,expiry)]
    if observed is None:
        observed=readings(history) if history else []
    now=observed[-1] if observed else None
    signal=now['signal'] if now else 0
    days=(date.fromisoformat(expiry)-today).days if expiry else -1
    count=count or {}
    current=bool(now and count.get('cutoff') and count['cutoff'][:10]==now['timestamp'][:10]
                 and count.get('timeframe')=='1Day' and projection.get('current') and
                 projection['current']['timestamp']==now['timestamp'] and
                 any(v.get('fit') is not None for v in count.get('fitness',[])))
    out=[]
    for key,label in NAMES.items():
        covered=key.startswith('target')
        diagonal='diagonal' in key
        enhanced='count' in key
        side=signal if signal else (-1 if now and now['close']>=now['middle'] else 1)
        assessment_side=-1 if covered else side
        score=assessment(projection,expiry,assessment_side) if expiry else {}
        warnings=[]
        record=dict(id=key,label=label,family='Portfolio' if covered else 'Mean reversion',legs=[],
                    execution='analysis-only',conditions=warnings,signal=signal,assessment=score,
                    capture=.9 if covered else .5 if key=='count_reversion_harvest' else None)
        out.append(record)
        zone=(chain.get('memory') or {}).get('zones',{}).get('upper' if covered or side<0 else 'lower') or {}
        if zone:record['memory']={k:zone.get(k) for k in ('peakPrice','breakoutBeyond','harvestEntry')}
        if not now:warnings.append('No completed daily readings')
        if not 21<=days<=45:warnings.append('Select a 21–45 day expiration')
        if enhanced:
            if not current or count.get('directionalCount',0)*assessment_side<=0:warnings.append('No matching favorable Count and fitness')
            if not score.get('samples') or score['aligned']*2<=score['samples']:warnings.append('No majority path confirmation through expiry')
        if covered:
            if not target or target<=0:
                record['reason']='Enter the approved minimum sale price.';continue
            calls=sorted([r for r in rows if r['right']=='call' and r['strike']>=target],key=lambda r:r['strike'])
            if not calls:record['reason']='No quoted call at or above target.';continue
            short=calls[0]
            if enhanced and zone.get('harvestEntry') and short['strike']<zone['harvestEntry']:
                warnings.append('Strike inside underlying Harvest approach')
            if key=='target_recovery' and (len(observed)<2 or not observed[-2] or not now or
                    now['close']<=observed[-2]['close'] or now['direction']!=1):
                warnings.append('Await a higher daily close and rising RSI')
            if diagonal:
                back=[r for r in (far or {}).get('contracts',[]) if _standard(r,symbol,(far or {}).get('expiry'))
                      and r['right']=='call' and r['strike']<min(spot,short['strike']) and _terms(r)==_terms(short)
                      and r['expiry']>expiry and 180<=(date.fromisoformat(r['expiry'])-today).days<=365
                      and .8<=(r.get('delta') or 0)<=.95]
                if not back:record['reason']='Requires a quoted 180–365 day deep ITM call with 0.80–0.95 delta.';continue
                parts=[(min(back,key=lambda r:abs(r['delta']-.875)),'buy'),(short,'sell')]
            else:
                h=chain.get('holdings') or {}
                basis=h.get('averageEntryPrice')
                capacity=int((h.get('coverEligibleShares') or 0)//short['multiplier'])
                if not capacity or not basis or h.get('direction') in ('short','bearish_only'):
                    record['reason']='No eligible unreserved shares with verified basis.';continue
                record.update(stockLeg=dict(symbol=symbol,quantity=short['multiplier'],entryPrice=basis),maximumContracts=capacity)
                parts=[(short,'sell')]
        else:
            if not signal:warnings.append('No simultaneous band and RSI extreme · preview only')
            right='put' if side==1 else 'call'
            candidates=[r for r in rows if r['right']==right and side*(spot-r['strike'])>0 and 0< -side*(r.get('delta') or 0)<=.2]
            if not candidates:record['reason']='No eligible 20-delta '+right+' quote.';continue
            short=max(candidates,key=lambda r:abs(r['delta']))
            if enhanced and zone.get('breakoutBeyond') and side*(short['strike']-zone['breakoutBeyond'])>0:
                warnings.append('Short strike inside the measured boundary')
            wings=[]
            for r in rows:
                gap=side*(short['strike']-r['strike'])
                if gap<=0 or _terms(r)!=_terms(short) or r['right']!=right:continue
                if (symbol=='QQQ' or width) and abs(gap-(10 if symbol=='QQQ' else width))>1e-6:continue
                credit=(short['bid']-r['ask'])*r['multiplier']-2*fees
                loss=gap*r['multiplier']-credit
                if credit>0 and loss>0 and (risk is None or loss<=risk):wings.append((gap,r))
            if not wings:record['reason']='No compatible protective wing at a net credit within risk.';continue
            parts=[(short,'sell'),(min(wings,key=lambda v:v[0])[1],'buy')]
        record['legs']=[dict(_leg(r,s),expiry=r['expiry']) for r,s in parts]
        priced=[ScenarioLeg(**leg,style=r['style'],multiplier=r['multiplier'],volatility=r.get('impliedVolatility'),
                   premium=r['ask' if s=='buy' else 'bid']) for leg,(r,s) in zip(record['legs'],parts)]
        if diagonal and not priced[0].volatility:
            record.update(legs=[],reason='Long-leg volatility unavailable.');continue
        draft=ScenarioDraft(projectId='',deckId='',cardId='',spot=spot,expiry=expiry,legs=priced,feesPerContract=fees,rate=0,dividendYield=0)
        result=option_scenarios(draft,stock=record.get('stockLeg'))
        record.update(diagram=[[p['price'],p['idea']] for p in result['curve']],risk=result['idea'])
    return out
