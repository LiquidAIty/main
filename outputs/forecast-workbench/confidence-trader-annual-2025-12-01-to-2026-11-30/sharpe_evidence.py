# Entity: Trading
# Relationship: Measures daily account-return Sharpe statistics and selection sensitivity across the saved study trials.

import hashlib
import json
import math
from collections import defaultdict
from statistics import NormalDist
import zlib

import numpy as np

NORMAL=NormalDist()
EULER=0.5772156649015329


def schema(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS trial_calendar(id TEXT PRIMARY KEY,days TEXT);
        CREATE TABLE IF NOT EXISTS trial(id TEXT PRIMARY KEY,ticker TEXT,bot TEXT,setting TEXT,phase TEXT,
            calendar TEXT,identity TEXT,source TEXT,returns BLOB,fills INTEGER,status TEXT);
        CREATE TABLE IF NOT EXISTS sharpe(trial TEXT PRIMARY KEY,ticker TEXT,calendar TEXT,n INTEGER,sr_daily REAL,
            sr_annual REAL,skewness REAL,kurtosis REAL,psr_zero REAL,dsr_all REAL,dsr_effective REAL,dsr_distinct_paths REAL,
            dispersion REAL,trials INTEGER,valid_trials INTEGER,distinct_paths INTEGER,rho REAL,n_effective REAL,null_sharpe REAL,
            lag_one REAL,hac_lower_daily REAL,hac_upper_daily REAL,reason TEXT);
    ''')


def put_trial(db,identifier,ticker,bot,setting,phase,days,equity,start,fills,source,identity=None):
    if not days or len(days)!=len(equity) or days!=sorted(set(days)): raise ValueError('Invalid trial dates '+identifier)
    cal=hashlib.sha256('|'.join(days).encode()).hexdigest()[:20]
    db.execute('INSERT OR IGNORE INTO trial_calendar VALUES (?,?)',(cal,json.dumps(days)))
    curve=np.array([start,*equity],dtype=np.float64)
    reason=None
    if not np.isfinite(curve).all() or (curve<=0).any(): reason='invalid_equity'
    returns=np.diff(curve)/curve[:-1] if reason is None else np.array([],dtype=float)
    if reason is None:
        if not fills: reason='zero_fills'
        elif len(returns)<4: reason='fewer_than_four_daily_returns'
        elif np.ptp(returns)==0: reason='zero_variance'
    buf=zlib.compress(returns.astype('<f8').tobytes(),1)
    db.execute('INSERT OR REPLACE INTO trial VALUES (?,?,?,?,?,?,?,?,?,?,?)',(
        identifier,ticker,bot,setting,phase,cal,identity or identifier,source,buf,fills,reason or 'measured'))


def register_view(db,identifier, parent, identity, first,last,fills,source):
    saved=db.execute('''SELECT t.ticker,t.bot,t.setting,t.returns,c.days FROM trial t
                        JOIN trial_calendar c ON c.id=t.calendar WHERE t.id=?''',(parent,)).fetchone()
    if not saved: return False
    ticker,bot,setting,blob,encoded=saved
    dates=json.loads(encoded); values=np.frombuffer(zlib.decompress(blob),dtype='<f8')
    chosen=[i for i,d in enumerate(dates) if first<=d<=last]
    if len(values)!=len(dates) or not chosen: return False
    days=[dates[i] for i in chosen]; returns=values[chosen]
    cal=hashlib.sha256('|'.join(days).encode()).hexdigest()[:20]
    db.execute('INSERT OR IGNORE INTO trial_calendar VALUES (?,?)',(cal,json.dumps(days)))
    status=('zero_fills' if not fills else 'fewer_than_four_daily_returns' if len(days)<4 else
            'zero_variance' if np.ptp(returns)==0 else 'measured')
    db.execute('INSERT OR REPLACE INTO trial VALUES (?,?,?,?,?,?,?,?,?,?,?)',(identifier,ticker,bot,setting,
        'evolution_training_view',cal,identity,source,zlib.compress(returns.astype('<f8').tobytes(),1),fills,status))
    return True


def null_sharpe(dispersion, independent):
    if independent==1: return 0.
    if not dispersion or independent<2: return None
    return dispersion*((1-EULER)*NORMAL.inv_cdf(1-1/independent)+EULER*NORMAL.inv_cdf(1-1/(math.e*independent)))


def psr(sr, target, n, skew, kurt):
    denominator=1-skew*sr+(kurt-1)*sr*sr/4
    if target is None or denominator<=0 or n<4: return None
    return NORMAL.cdf((sr-target)*math.sqrt(n-1)/math.sqrt(denominator))


def moments(r):
    n=len(r); mu=float(np.mean(r)); centered=r-mu
    std=float(np.std(r,ddof=1)); pop=float(np.std(r)); z=centered/pop
    sr=mu/std
    skew=float(np.mean(z**3)); kurt=float(np.mean(z**4))
    # Five daily lags cover one trading week. This supplementary HAC interval is distinct from DSR.
    influence=z-.5*sr*(z*z-1)
    influence-=np.mean(influence)
    lag=min(5,n-1); lr=float(influence@influence)/n
    for k in range(1,lag+1):
        lr+=2*(1-k/(lag+1))*float(influence[k:]@influence[:-k])/n
    margin=1.95996398454*math.sqrt(lr/n) if lr>0 else None
    ac=float(centered[1:]@centered[:-1]/(centered@centered))
    return sr,skew,kurt,ac,sr-margin if margin is not None else None,sr+margin if margin is not None else None


def calculate(db):
    cohorts=db.execute('SELECT DISTINCT ticker,calendar FROM trial').fetchall()
    for ticker,cal in cohorts:
        records=db.execute('SELECT id,identity,returns,status FROM trial WHERE ticker=? AND calendar=? ORDER BY id',(ticker,cal)).fetchall()
        unique={}; aliases={}
        for ident,identity,buf,status in records:
            r=np.frombuffer(zlib.decompress(buf),dtype='<f8')
            key=(identity,hashlib.sha256(r.tobytes()).digest())
            if key in unique:
                aliases[ident]=unique[key][0]
            else:
                unique[key]=(ident,r,status)
        active=[(ident,r) for ident,r,status in unique.values() if status=='measured']
        measured={ident:moments(r) for ident,r in active}
        m=len(unique); valid=len(active)
        dispersion=float(np.std([v[0] for v in measured.values()],ddof=1)) if valid>1 else None
        distinct=len({r.tobytes() for _,r in active})
        rho=None; effective=None
        if valid>1:
            # Appendix 3, equations 8 and 9, without materializing an M-by-M correlation matrix.
            total=sum(((r-r.mean())/np.linalg.norm(r-r.mean()) for _,r in active),np.zeros_like(active[0][1]))
            rho=max(-1.,min(1.,float((total@total-valid)/(valid*(valid-1)))))
            if rho>=0: effective=rho+(1-rho)*valid
        elif valid==1: effective=1.
        examined=null_sharpe(dispersion,m)
        threshold_e=null_sharpe(dispersion,max(1,math.ceil(effective-1e-10))) if effective is not None else None
        threshold_unique=null_sharpe(dispersion,distinct) if distinct else None
        saved={}
        for ident,r,status in unique.values():
            stats=measured.get(ident)
            if stats:
                sr,sk,ku,lag,lower,upper=stats
                reason=None if examined is not None else 'cross_trial_dispersion_unavailable'
                probs=[psr(sr,t,len(r),sk,ku) for t in (0.,examined,threshold_e,threshold_unique)]
            else:
                sr=sk=ku=lag=lower=upper=None; probs=[None]*4; reason=status
            saved[ident]=(ticker,cal,len(r),sr,sr*math.sqrt(252) if sr is not None else None,sk,ku,*probs,
                          dispersion,m,valid,distinct,rho,effective,examined,lag,lower,upper,reason)
        for ident,existing in aliases.items(): saved[ident]=saved[existing]
        db.executemany('INSERT OR REPLACE INTO sharpe VALUES ('+','.join('?' for _ in range(23))+')',
                       [(ident,*values) for ident,values in saved.items()])


def numerical_checks():
    result=psr(2.5/math.sqrt(250),null_sharpe(math.sqrt(.5/250),100),1250,-3.,10.)
    assert abs(result-.9004)<.0001, result
    assert psr(0,0,250,0.,3.)==.5
    assert null_sharpe(None,1)==0 and null_sharpe(None,10) is None
