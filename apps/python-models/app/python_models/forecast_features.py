# Entity: Trading
# Relationship: Constructs cutoff-aligned observed features, realized targets and target-specific losses for market forecasts.

from bisect import bisect_right
import math
import numpy as np
import pandas as pd
from app.python_models.forecast_estimators import CLASSES as CLASS_TASKS


def forecast_category(native, task):
    size=CLASS_TASKS.get(task,3)
    value=np.asarray(native['value'],dtype=float)
    if native.get('scoreKind') in ('class','jev-choice'):
        if value.ndim!=0 or not np.isfinite(value) or not 0<=float(value)<size or not float(value).is_integer():
            raise ValueError('Invalid forecast category.')
        return int(value)
    if (value.shape!=(size,) or not np.isfinite(value).all() or (value<0).any() or (value>1).any()
            or not math.isclose(float(value.sum()),1.,abs_tol=1e-6)):
        raise ValueError('Invalid forecast probability distribution.')
    winners=np.flatnonzero(value==value.max())
    return int(winners[0]) if len(winners)==1 else None


def make_example(dataset,symbol,tf,i,h):
    d=dataset[f'{symbol}/{tf}']; c=d['close']; r=np.diff(np.log(c[max(0,i-64):i+1]))
    if i<64 or not np.all(d['slot'][i-64:i+1]==np.arange(d['slot'][i]-64,d['slot'][i]+1)):
        return None
    sigma=max(float(r.std(ddof=1)),1e-6); origin=c[i]
    previous=c[i-14:i]; hi=d['high'][i-13:i+1];lo=d['low'][i-13:i+1]
    atr=float(np.maximum(hi-lo,np.maximum(abs(hi-previous),abs(lo-previous))).mean())
    threshold=max(.002,.25*sigma*math.sqrt(h)); barrier=max(.004,sigma*math.sqrt(h))
    ret=np.array([np.log(c[i]/c[i-l])/sigma for l in [1,2,4,8,16,32,64]])
    volatility=np.array([np.diff(np.log(c[i-l:i+1])).std()/sigma for l in [4,8,16,32]])
    body=(c[i]-d['open'][i])/max(atr,1e-8)
    candle=np.array([body,(d['high'][i]-max(c[i],d['open'][i]))/max(atr,1e-8),
        (min(c[i],d['open'][i])-d['low'][i])/max(atr,1e-8),atr/origin,
        (c[i]-d['low'][i-19:i+1].min())/max(d['high'][i-19:i+1].max()-d['low'][i-19:i+1].min(),1e-8),
        np.log1p(d['volume'][i])-np.log1p(np.median(d['volume'][i-63:i+1]))])
    dt=pd.Timestamp(d['rows'][i]['availableAfter']).tz_convert('America/New_York')
    calendar=np.array([math.sin(2*math.pi*dt.weekday()/5),math.cos(2*math.pi*dt.weekday()/5),dt.hour/24])
    m=dataset.get(f'SPY/{tf}');mi=bisect_right(m['available'],d['available'][i])-1 if m is not None else -1
    market_valid=mi>=64 and m['rows'][mi]['timestamp']==d['rows'][i]['timestamp'] and np.all(m['slot'][mi-64:mi+1]==np.arange(m['slot'][mi]-64,m['slot'][mi]+1))
    market=np.array([np.log(m['close'][mi]/m['close'][mi-l])/sigma for l in [1,4,8,16,32]]) if market_valid else None
    shape=np.log(c[i-19:i+1]/c[i-19])/sigma
    result=dict(symbol=symbol,timeframe=tf,i=i,origin=float(origin),cutoff=float(d['available'][i]),
        patternStart=float(d['available'][i-64]),shapeStart=float(d['available'][i-19]),sigma=sigma,threshold=threshold,barrier=barrier,
        features=dict(returns=np.r_[ret,volatility],candle=np.r_[ret,volatility,candle,calendar],
            shape=shape),
        momentum=float(np.log(c[i]/c[i-h])),targets=None)
    if market_valid:result['features']['market']=np.r_[ret,volatility,candle,calendar,market,ret[[0,2,3,4,5]]-market]
    if i+h>=len(c) or not np.all(d['slot'][i:i+h+1]==np.arange(d['slot'][i],d['slot'][i]+h+1)):return result
    future=c[i+1:i+h+1]; step=np.diff(np.log(c[i:i+h+1]));term=float(np.log(future[-1]/origin))
    up=d['high'][i+1:i+h+1]>=origin*np.exp(barrier);down=d['low'][i+1:i+h+1]<=origin*np.exp(-barrier)
    barrier_label=2
    for j,(a,b) in enumerate(zip(up,down)):
        opening=d['open'][i+j+1]
        if opening>=origin*np.exp(barrier):barrier_label=1;break
        if opening<=origin*np.exp(-barrier):barrier_label=0;break
        if a or b:barrier_label=None if a and b else 1 if a else 0;break
    direction=2 if term>threshold else 0 if term< -threshold else 1
    sign=1 if c[i]>c[i-8] else -1 if c[i]<c[i-8] else 0
    upper=float(d['high'][i-20:i].max());lower=float(d['low'][i-20:i].min())
    eligible=sign!=0 and (origin>upper if sign>0 else origin<lower)
    mt=bisect_right(m['available'],d['available'][i+h])-1 if m is not None else -1
    market_valid=market_valid and mt>=0 and m['rows'][mt]['timestamp']==d['rows'][i+h]['timestamp']
    crossing=np.flatnonzero(abs(np.log(future/origin))>=barrier)
    result['labelEnd']=float(d['available'][i+h])
    result['targets']=dict(return_=term,direction=direction,barrier=barrier_label,
        breakout=int(future[-1]>upper if sign>0 else future[-1]<lower) if eligible else None,
        reversal=int(term*sign < -threshold) if sign else None,
        mfe=max(0.,float(np.log(d['high'][i+1:i+h+1].max()/origin))),mae=min(0.,float(np.log(d['low'][i+1:i+h+1].min()/origin))),
        returnSteps=step.tolist(),variance=float(np.mean(step**2)),varianceSteps=(step**2).tolist(),
        range=float(np.log(d['high'][i+1:i+h+1].max()/d['low'][i+1:i+h+1].min())),
        tail=int(term< -barrier),time_event=int(crossing[0]+1) if len(crossing) else h+1,
        quantiles=term,excess=term-float(np.log(m['close'][mt]/m['close'][mi])) if market_valid else None)
    return result


def loss(task,pred,truth,h):
    if task in CLASS_TASKS:
        p=np.asarray(pred);one=np.eye(CLASS_TASKS[task])[int(truth)]
        return float(np.sum((p-one)**2))
    if task=='quantiles':
        error=truth-np.asarray(pred);return float(np.mean(np.maximum(np.array([.1,.5,.9])*error,(np.array([.1,.5,.9])-1)*error)))
    if task=='variance':return float(math.log(max(pred,1e-12))+truth/max(pred,1e-12))
    if task=='time_event':return float(np.mean((np.asarray(pred)-(np.arange(1,h+1)<truth))**2))
    return abs(float(pred)-truth)
