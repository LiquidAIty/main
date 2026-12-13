# Entity: Trading
# Relationship: Replays the pinned five-minute Ascendro scanner against retained ETF bars and scores its long signals from subsequent observed prices.
import ast
import csv
from collections import Counter
from datetime import timedelta
import gzip
import hashlib
import json
from math import floor
import os
from pathlib import Path
import psutil
psutil.Process().cpu_affinity([c for c in psutil.Process().cpu_affinity() if 4<=c<=7][:1])
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[key]='1'
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent
SRC=HERE/'source'
CFG=json.loads((SRC/'config.json').read_bytes())
FEE=.0005
INITIAL=100000.
SOURCES=('SPY','GLD','USO')
source=SRC/'break_and_retest_strategy.py'
tree=ast.parse(source.read_text(encoding='utf-8'))
defs=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('scan_dataframe','is_strong_body')]
env={'pd':pd,'timedelta':timedelta,'SESSION_START':CFG['session_start'],'MARKET_OPEN_MINUTES':CFG['market_open_minutes']}
exec(compile(ast.Module(body=defs,type_ignores=[]),str(source),'exec'),env)
scan=env['scan_dataframe']; strong=env['is_strong_body']
def write(name,rows,fields):
    with (HERE/name).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(fields+[k for r in rows for k in r])))
        w.writeheader();w.writerows(rows)
def analyze_trace(symbol,day,sd):
    traced=[]; high=sd.iloc[0].High;low=sd.iloc[0].Low
    for i in range(1,len(sd)-2):
        prev,br,rt,ig=[sd.iloc[j] for j in (i-1,i,i+1,i+2)]
        for side in ('long','short'):
            up=side=='long'; level=high if up else low
            tests=[('boundary_cross', prev.High<=high and br.High>high and br.Close>high if up else prev.Low>=low and br.Low<low and br.Close<low),
                   ('breakout_body',strong(br)),('breakout_volume',br.Volume>1.2*br.vol_ma)]
            re=[('retest_distance',abs((rt.Low if up else rt.High)-level)<.10),
                ('retest_range',rt.High-rt.Low<.5*(br.High-br.Low)),('retest_volume',rt.Volume<br.Volume)]
            ignition=[('ignition_body',strong(ig)),('ignition_price',ig.High>rt.High if up else ig.Low<rt.Low),
                      ('ignition_volume',ig.Volume>rt.Volume)]
            failed=[k for k,v in tests+re+ignition if not v]
            traced.append(dict(symbol=symbol,session=day,side=side,breakTime=br.Datetime,retestTime=rt.Datetime,ignitionTime=ig.Datetime,
                rangeLevel=level,breakoutQualified=all(v for _,v in tests),retestQualified=all(v for _,v in tests+re),
                sourceSignal=not failed,firstFailed=failed[0] if failed else '',allFailed='|'.join(failed)))
    return traced
def execute(symbol,day,bars,sigs,balance):
    trades=[];attempts=[];busy=-1
    times=[r.Datetime for _,r in bars.iterrows()]
    for sig in sigs:
        i=times.index(sig['datetime']);k=i+1
        rec=dict(symbol=symbol,session=day,signalTime=sig['datetime'],knownAt=sig['datetime']+timedelta(minutes=5),
                 direction=sig['direction'],referenceEntry=sig['entry'],stop=sig['stop'],target=sig['target'])
        attempts.append(rec)
        if sig['direction']!='long':rec['status']='declined-short';continue
        if k<=busy:rec['status']='occupied';continue
        trig=sig['entry'];stop=sig['stop'];target=sig['target']
        j=next((z for z in range(k,len(bars)) if bars.iloc[z].High>=trig),None)
        if j is None:rec['status']='unfilled-stop-session-end';continue
        row=bars.iloc[j];entry=max(row.Open,trig)
        if entry>=target:rec['status']='target-already-reached-before-entry';continue
        quantity=min(floor(balance*.1/sig['risk']),floor(balance/(entry*(1+FEE))))
        if quantity<=0:rec['status']='insufficient-cash';continue
        gap_entry=row.Open>=trig; t0=row.Datetime if gap_entry else row.Datetime+timedelta(minutes=2.5)
        exit_px=exit_time=reason=None;ambiguous=False
        for h in range(j,len(bars)):
            ab=bars.iloc[h]
            if h>j and ab.Open<=stop:exit_px,exit_time,reason=ab.Open,ab.Datetime,'gap-stop';break
            if h>j and ab.Open>=target:exit_px,exit_time,reason=ab.Open,ab.Datetime,'gap-target';break
            bearish=ab.Low<=stop; bullish=ab.High>=target
            if bearish or bullish:
                ambiguous=(bearish and bullish) or (h==j and bearish and not gap_entry)
                exit_px=stop if bearish else target;reason='stop' if bearish else 'target'
                exit_time=ab.Datetime+timedelta(minutes=2.5);break
            if h==len(bars)-1:exit_px,reason,exit_time=ab.Close,'session-close',ab.Datetime+timedelta(minutes=5)
        busy=h
        gross=quantity*(exit_px-entry);fees=quantity*(entry+exit_px)*FEE;net=gross-fees;balance+=net
        elapsed=max(5.,(exit_time-t0).total_seconds()/60) if h==j else (exit_time-t0).total_seconds()/60
        invested=entry*quantity;cd=invested*elapsed/1440
        trades.append(dict(**rec,qty=quantity,entryTime=t0,entryPrice=entry,exitTime=exit_time,exitPrice=exit_px,
                    exitReason=reason,ambiguousBar=ambiguous,holdingMinutes=elapsed,principal=invested,capitalDays=cd,
                    gross=gross,fees=fees,net=net,unitNetReturn=net/invested,dollarsPer1000CapitalDay=1000*net/cd))
        rec.update(status='filled',fillTime=t0,fillPrice=entry,quantity=quantity)
    return balance,trades,attempts
def metrics(trades):
    net=sum(r['net'] for r in trades);cd=sum(r['capitalDays'] for r in trades)
    return dict(trades=len(trades),wins=sum(r['net']>0 for r in trades),losses=sum(r['net']<0 for r in trades),
                grossTradingPnl=sum(r['gross'] for r in trades),fees=sum(r['fees'] for r in trades),net=net,
                grossProfitAfterFees=sum(max(r['net'],0) for r in trades),grossLossAfterFees=sum(-min(r['net'],0) for r in trades),
                totalHoldingMinutes=sum(r['holdingMinutes'] for r in trades),meanHoldingMinutes=sum(r['holdingMinutes'] for r in trades)/len(trades) if trades else None,
                capitalDays=cd,dollarsPer1000CapitalDay=1000*net/cd if cd else None,ambiguityCount=sum(r['ambiguousBar'] for r in trades))
def main():
    traces=[];attempts=[];trades=[];sessions=[];summary=[]
    for sym in SOURCES:
        with gzip.open(ROOT/f'{sym}-evidence.json.gz','rt') as f:ev=json.load(f)['days']
        with gzip.open(ROOT/f'{sym}-baseline-20260909-20261130.json.gz','rt') as f:days=sorted(json.load(f)['days'])
        balance=INITIAL
        for day in days:
            f=pd.DataFrame(ev[day]['bars']).rename(columns={k:k.title() for k in ('open','high','low','close','volume')})
            f['Datetime']=pd.to_datetime(f.timestamp,utc=True).dt.tz_convert('America/New_York')
            assert f.Datetime.is_monotonic_increasing and f.Datetime.iloc[0].strftime('%H:%M')=='09:30'
            signals,scanned=scan(f)
            audit=analyze_trace(sym,day,scanned)
            assert [(r['ignitionTime'],r['side']) for r in audit if r['sourceSignal']]==[(s['datetime'],s['direction']) for s in signals]
            previous=balance;balance,fills,decisions=execute(sym,day,f,signals,balance)
            traces.extend(audit);attempts.extend(decisions);trades.extend(fills)
            sessions.append(dict(symbol=sym,session=day,startBalance=previous,endBalance=balance,bars=len(f),first90Bars=len(scanned),nativeSignals=len(signals),nativeLongs=sum(s['direction']=='long' for s in signals),**metrics(fills)))
        s=[t for t in trades if t['symbol']==sym];u=[t for t in traces if t['symbol']==sym and t['side']=='long']
        summary.append(dict(symbol=sym,sessions=len(days),nativeLongBreakouts=sum(r['breakoutQualified'] for r in u),
            nativeLongRetests=sum(r['retestQualified'] for r in u),nativeLongIgnitions=sum(r['sourceSignal'] for r in u),**metrics(s)))
    summary.append(dict(symbol='Pooled independent accounts',sessions=len(sessions),nativeLongBreakouts=sum(r['breakoutQualified'] for r in traces if r['side']=='long'),
              nativeLongRetests=sum(r['retestQualified'] for r in traces if r['side']=='long'),nativeLongIgnitions=sum(r['sourceSignal'] for r in traces if r['side']=='long'),**metrics(trades)))
    write('bar-opportunities.csv',traces,['symbol','session','side','firstFailed']);write('signal-dispositions.csv',attempts,['symbol','session','direction','status'])
    write('fills.csv',trades,['symbol','session','direction','entryTime','entryPrice','exitTime','exitPrice','quantity','gross','fees','net','capitalDays']);write('daily-results.csv',sessions,['symbol','session']);write('comparison.csv',summary,['symbol'])
    result=dict(sourceSha256=hashlib.sha256(source.read_bytes()).hexdigest(),settingsSha256=hashlib.sha256((HERE/'preregistered-settings.json').read_bytes()).hexdigest(),summary=summary,sourceSignals=len(attempts),decisionCounts=dict(Counter(x['status'] for x in attempts)),allLongCandidateFailures=dict(Counter(r['firstFailed'] for r in traces if r['side']=='long')))
    (HERE/'receipt.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    print(json.dumps(result))
if __name__=='__main__':main()

