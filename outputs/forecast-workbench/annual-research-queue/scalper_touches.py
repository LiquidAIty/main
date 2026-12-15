# Entity: Trading
# Relationship: Tests the first two distinct swing pullbacks against the existing point-in-time Market Memory trade boundaries.
from bisect import bisect_right
from collections import defaultdict, Counter
from datetime import timedelta
from statistics import fmean,pstdev
from math import isclose
from session_inputs import calendar,read_gzip,write_gzip
from trend_reversion_scalper import *
from app.python_models.trading_chart_context import market_memory
import csv,json,gzip

METHODS=('hourly_ema20','session_vwap','hourly_bollinger','hourly_ema_macd','hourly_ema_rsi')
POLICY=('C_target','C_trail','D_follow','D_recover','D_distance','E_transfer')
HERE2=OUT/'trade-zone'

def levels_for(ticker,source,daily):
    stored=read_gzip(ROOT/ticker/'session-context.json.gz')
    # As in SessionMarket.opening_memory, use the first completed bar's cutoff,
    # with the existing daily, weekly, hourly and measured liquidity windows.
    tape=[b for d in source["days"].values() if d["complete"] for b in d["bars"]]
    def history(rows,n):
        times=[at(b["availableAfter"]) for b in rows]
        assert times==sorted(times)
        def prefix(cut):
            i=bisect_right(times,cut)
            return rows[max(0,i-n):i]
        return prefix
    prior_days=history(daily,40)
    weeks=history(stored["weeks"],10)
    hours=history(stored["hours"],32)
    five=history(tape,4800)
    cache=HERE2/(ticker+"-memory.json.gz")
    memory=read_gzip(cache) if cache.exists() else {}
    def get(day):
        if day in memory:return memory[day]
        opening=calendar()[day][0]
        cut=opening+FIVE
        if day in stored.get("memory",{}):
            m=stored["memory"][day]
        else:
            d,w,h=prior_days(cut),weeks(cut),hours(cut)
            if len(d)<30 or len(w)<8 or len(h)<30:
                m={"status":"unavailable","reason":"Insufficient history"}
            else:
                begin=min(d[-30]["timestamp"],w[-8]["timestamp"],h[-30]["timestamp"])
                if any(begin[:10]<=missing<day for missing in source["gaps"]):
                    m={"status":"unavailable","reason":"Incomplete prior tape"}
                else:
                    # Include the observed opening bar even if the day later develops a gap.
                    samples=five(opening)
                    first=source["days"][day]["bars"][0]
                    assert at(first["availableAfter"])==cut
                    m=market_memory(d,w,h,(samples+[first])[-4800:],cut.isoformat())
        z=m.get("zones") or {}
        result=dict(status="unavailable",cutoff=cut.isoformat(),reason=m.get("reason") or "Missing two-sided trade zone")
        if m.get("status")=="available" and z.get("lower") and z.get("upper"):
            assert at(m["cutoff"])==cut and isclose(m["harvestDepth"],m["atr"]*.25)
            low=z["lower"]["harvestEntry"]
            high=z["upper"]["harvestEntry"]
            if low<high:
                assert low>z["lower"]["liquidity"][1] and high<z["upper"]["liquidity"][0]
                result=dict(status="available",cutoff=cut.isoformat(),low=low,high=high,
                    atr=m["atr"],depth=m["harvestDepth"],zones=z)
        memory[day]=result
        return result
    return get,lambda:write_gzip(cache,memory)


def bars_and_levels(source):
    ema={};macd_signal=None;closes=[];res={};lower=None
    for day,info in sorted(source["days"].items()):
        bars=info["bars"]
        opening,closing=calendar()[day]
        samples=[];seq=[];volume=total=0.;hour=[]
        for b in bars:
            stamp,end=at(b["timestamp"]),at(b["availableAfter"])
            value=b["close"]
            row=(stamp,end,b["open"],b["low"],b["high"],value)
            samples.append(row)
            assert end-stamp==FIVE and end<=closing
            seq.append((ema.get(20) if lower is not None else None,total/volume if volume else None,lower,
                        ema[12]-ema[26]>macd_signal if len(closes)>=35 else False))
            total+=(b["high"]+b["low"]+value)*b["volume"]/3
            volume+=b["volume"]
            hour.append(row)
            if (end-opening).total_seconds()%3600==0:
                if len(hour)>=12 and end-hour[-12][0]==timedelta(hours=1):
                    closes.append(value)
                    lower=fmean(closes[-20:])-2*pstdev(closes[-20:]) if len(closes)>=20 else None
                    for n in [12,20,26]:
                        prior=ema.get(n,value)
                        ema[n]=prior+2/(n+1)*(value-prior)
                    line=ema[12]-ema[26]
                    macd_signal=line if macd_signal is None else .8*macd_signal+.2*line
                hour=[]
        if FIRST<=day<=LAST:res[day]=(samples,seq,not info["complete"])
    return res


def add_touches(host,hist,source,levels,lookup):
    checks=[]
    counts=Counter()
    active={}
    identity=None
    rsi_gain=rsi_loss=None
    previous_close=None
    for s in hist:
        day=s["day"]
        opening,closing=calendar()[day]
        tape=s["bars"]
        if not s["prior_qty"] or not s["open_qty"]:
            counts.clear();active.clear();identity=day if s["open_qty"] else None
        s["touches"]=defaultdict(dict)
        s["signals"]=defaultdict(dict)
        hour_gap=False
        for i,(t,end,op,lo,hi,close) in enumerate(tape):
            if (i==0 and t!=opening) or (i>0 and t!=tape[i-1][1]):
                hour_gap=True
                active.clear()
                if s["open_qty"]:
                    for method in METHODS[:3]:counts[method]=max(2,counts[method])
            previous_rsi=100*rsi_gain/(rsi_gain+rsi_loss) if rsi_gain is not None and rsi_gain+rsi_loss else None
            change=close-(previous_close if previous_close is not None else op)
            rsi_gain=((rsi_gain or 0)*13+max(change,0))/14
            rsi_loss=((rsi_loss or 0)*13+max(-change,0))/14
            rsi=100*rsi_gain/(rsi_gain+rsi_loss) if rsi_gain+rsi_loss else None
            previous_close=close
            if not s["allowed"] or hour_gap or (s["stop_bar"] is not None and i>=s["stop_bar"]):continue
            ema,vwap,band,macd=levels[day][1][i]
            for method,reference in zip(METHODS[:3],(ema,vwap,band)):
                if reference is None:continue
                state=active.get(method)
                if state is None:
                    if not i or tape[i-1][5]<=reference or lo>reference:continue
                    counts[method]+=1
                    state=dict(number=counts[method],level=reference,time=end.isoformat(),day=day,dip=lo,
                               goal=tape[i-1][4],fired=False)
                    active[method]=state
                    if counts[method]>2:
                        checks.append(dict(ticker=host["ticker"],parent=host["bot"],method=method,parent_entry=identity,
                                           touch=state["number"],when=end.isoformat(),status="third_or_later"))
                    else:
                        m=lookup(day)
                        good=m["status"]=="available" and m["low"]<lo<=reference<m["high"]
                        status="in_zone" if good else "unavailable" if m["status"]!="available" else "outside"
                        state["valid"]=good
                        checks.append(dict(ticker=host["ticker"],parent=host["bot"],method=method,parent_entry=identity,
                            touch=state["number"],when=end.isoformat(),status=status,level=reference,dip=lo,
                            trade_low=m.get("low"),trade_high=m.get("high"),depth=m.get("depth")))
                if state["number"]<=2 and state.get("valid") and not state["fired"] and state["day"]==day:
                    m=lookup(day)
                    if not m["low"]<lo<m["high"]:state["valid"]=False
                    if (state["valid"] and i and end>at(state["time"]) and close>tape[i-1][4] and
                            close<state["goal"] and m["low"]<close<m["high"] and end<closing-FIVE):
                        state["fired"]=True
                        variants=[method]
                        if method=="hourly_ema20":
                            if macd:variants.append("hourly_ema_macd")
                            if rsi is not None and previous_rsi is not None and rsi>previous_rsi and previous_rsi<50:
                                variants.append("hourly_ema_rsi")
                        for variant in variants:
                            s["signals"][variant][i]=(end,close,state["goal"])
                            s["touches"][variant][i]=dict(**m,number=state["number"],time=state["time"])
                if close>state["level"]:active.pop(method,None)
    return checks


def main():
    HERE2.mkdir(exist_ok=True)
    summary=[];fills=[];orders=[];audit=[];active=[];charts=[]
    def save(name,rows):
        if not rows:return
        with (HERE2/(name+".csv")).open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            w.writeheader();w.writerows(rows)
    for h in records("swing-hosts.csv"):
        ticker=h["ticker"]
        inputs=[("primary",ROOT/ticker/"host-evidence.json.gz")]
        second=OUT/(ticker+"-channel.json.gz")
        if second.exists():inputs.append(("channel",second))
        source=observed(ticker)
        daily=read(ROOT/ticker/"market.json")["rows"]
        prices={b["session"]:b for b in daily}
        lookup,flush=levels_for(ticker,source,daily)
        levels=bars_and_levels(source)
        for cohort,path in inputs:
            host=read_gzip(path)
            hist=parent_history(host,prices,levels)
            audit.extend(add_touches(host,hist,source,levels,lookup))
            flush()
            for period,first,last in windows():
                for method in METHODS:
                    for policy in POLICY:
                        score,curve,trades,events,lot=replay(host,hist,cohort,method,policy,.0002,period,first,last,None)
                        assert all(t["touch"]<=2 and t["trade_low"]<t["entry_price"]<t["trade_high"] for t in trades)
                        if lot:
                            assert lot["touch"]<=2 and lot["trade_low"]<lot["entry_price"]<lot["trade_high"]
                            active.append(dict(id=score["id"],**lot,unrealized=score["retained_open"],value=score["retained_value"]))
                        summary.append(score);orders.extend(events);fills.extend(trades)
                        if period=="validation":charts.append(dict(**score,curve=curve))
        print(ticker,len(summary),len(fills),flush=True)
    save("touch-audit",audit);save("policy-accounts",summary);save("orders",orders);save("trades",fills);save("open-lots",active)
    with gzip.open(HERE2/"curves.json.gz","wt",encoding="utf-8") as file:json.dump(charts,file,allow_nan=False)
if __name__=="__main__":main()
