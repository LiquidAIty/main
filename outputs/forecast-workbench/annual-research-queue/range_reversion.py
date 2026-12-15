# Entity: Trading
# Relationship: Tests range rebounds inside the measured Market Memory trade zone, restricting each executed swing to its first two distinct pullbacks.
from scalper_touches import levels_for, bars_and_levels
from trend_reversion_scalper import *
from session_inputs import write_gzip
from collections import defaultdict
import csv,gzip,json

BASE=OUT/"measured-range"
ENTRY=("range_turn","range_mid","range_upper","range_macd","range_rsi")
EXITS=("C_target","C_trail","D_follow","D_recover","D_distance","E_transfer")

def collect(host,hist,levels,lookup):
    offers=[]; coverage=[]
    number=0
    testing=False
    position=None
    gain=loss=0.
    before=None
    for s in hist:
        day=s["day"]
        s["signals"]=defaultdict(dict)
        s["touches"]=defaultdict(dict)
        if not s["prior_qty"]:
            number=0;testing=False;position=day if s["open_qty"] else None
        bars=s["bars"]
        opening,closing=calendar()[day]
        valid=bool(s["allowed"] and s["open_qty"] and bars[0][0]==opening)
        region=lookup(day) if valid and number<3 else None
        if valid:
            coverage.append(dict(ticker=host["ticker"],host=host["bot"],day=day,position=position,
                available=bool(region and region["status"]=="available"),
                status=region["status"] if region else "touch_limit",number=number))
        waiting=None
        for j,(stamp,end,op,lo,hi,price) in enumerate(bars):
            move=price-(before or op)
            before=price
            last_rsi=100*gain/(gain+loss) if gain+loss else 50
            gain=(gain*13+max(0,move))/14;loss=(loss*13+max(0,-move))/14
            rsi=100*gain/(gain+loss) if gain+loss else 50
            if not region or region["status"]!="available" or number>=3:continue
            if (s["stop_bar"] is not None and j>=s["stop_bar"]) or (j and stamp!=bars[j-1][1]):
                number=3;continue
            if not j or end>=closing-FIVE:continue
            assert at(region["cutoff"])<=stamp
            bottom,top=region["low"],region["high"]
            boundary=bottom+(top-bottom)/3
            mid=(top+bottom)/2
            if not testing and bars[j-1][5]>boundary and lo<=boundary:
                number+=1;testing=True
                event=dict(ticker=host["ticker"],host=host["bot"],position=position,day=day,
                    touch=number,time=end.isoformat(),low=bottom,high=top,quarter_atr=region["depth"],
                    boundary=boundary,midpoint=mid,low_print=lo,status="third_blocked" if number>2 else
                    "outside" if lo<=bottom or price<=bottom or price>=mid else "unconfirmed")
                offers.append(event)
                if number>2:continue
                waiting=event if event["status"]=="unconfirmed" else None
            def issue(method,goal):
                s["signals"][method][j]=(end,price,top)
                s["touches"][method][j]=dict(number=number,time=event["time"],goal=goal,
                    cutoff=region["cutoff"],low=bottom,high=top,entry_ceiling=mid)
            if waiting:
                if lo<=bottom:
                    waiting["status"]="broke_lower_boundary";waiting=None
                elif price>=mid:
                    waiting["status"]="recovered_before_entry";waiting=None
                elif bottom<price<mid:
                    turned=price>op and price>bars[j-1][5]
                    if turned and not waiting.get("turn"):
                        issue("range_turn",mid);waiting["turn"]=end.isoformat()
                    if price>bars[j-1][4] and price>op:
                        waiting["status"]="confirmed"
                        waiting["confirmed"]=end.isoformat()
                        issue("range_mid",mid)
                        issue("range_upper",top)
                        if levels[day][1][j][3]:issue("range_macd",mid)
                        if rsi>last_rsi and last_rsi<50:issue("range_rsi",mid)
                        waiting=None
            if price>=mid:
                testing=False;waiting=None
        # Evaluate later excursions only after the session's opportunities have been fixed.
        for e in [r for r in offers if r["day"]==day and r["touch"]<=2 and r["low_print"]>r["low"]]:
            remaining=[b for b in bars if at(e["time"])<=b[0]<at(e["time"])+timedelta(hours=1)]
            if len(remaining)!=12 or remaining[0][0]!=at(e["time"]):continue
            e["next_hour"]="neither"
            for b in remaining:
                hit=b[3]<=e["low"]; recovered=b[4]>=e["midpoint"]
                if hit or recovered:
                    e["next_hour"]="ambiguous" if hit and recovered else "breach" if hit else "midpoint"
                    break
    return offers,coverage

def main(budget=None):
    destination=BASE if budget is None else OUT/f"range-{int(budget)}"
    destination.mkdir(exist_ok=True)
    scores=[];touched=[];times=[];trades=[];open_lots=[];events=[];charts=[]
    for ref in records("swing-hosts.csv"):
        t=ref["ticker"]
        source=observed(t)
        daily=read(ROOT/t/"market.json")["rows"]
        prices={r["session"]:r for r in daily}
        levels=bars_and_levels(source)
        lookup,_=levels_for(t,source,daily)
        cache=BASE/(t+"-levels.json.gz")
        measured=read_gzip(cache) if cache.exists() else {}
        def saved(day):
            if day not in measured:measured[day]=lookup(day)
            return measured[day]
        inputs=[("primary",ROOT/t/"host-evidence.json.gz")]
        second=OUT/(t+"-channel.json.gz")
        if second.exists():inputs.append(("channel",second))
        for cohort,path in inputs:
            host=read_gzip(path)
            hist=parent_history(host,prices,levels)
            touch,coverage=collect(host,hist,levels,saved)
            touched.extend(touch);times.extend(coverage)
            if budget is None:write_gzip(cache,measured)
            for period,first,last in windows():
                for method in ENTRY:
                    for policy in EXITS:
                        score,curve,lots,moves,lot=replay(host,hist,cohort,method,policy,.0002,period,first,last,None,budget=budget)
                        for tr in lots+([lot] if lot else []):
                            assert tr["touch"] in (1,2) and tr["trade_low"]<tr["entry_price"]<(tr["trade_low"]+tr["trade_high"])/2
                            assert tr["parent_shares"]>0
                        if lot:open_lots.append(dict(id=score["id"],**lot,value=score["retained_value"],unrealized=score["retained_open"]))
                        scores.append(score);trades.extend(lots);events.extend(moves)
                        if period=="validation":charts.append(dict(**score,curve=curve))
        print(t,len(scores),len(trades),flush=True)
    for name,rows in [("accounts",scores),("contacts",touched),("coverage",times),("closed",trades),("open",open_lots),("events",events)]:
        if not rows:continue
        with (destination/(name+".csv")).open("w",encoding="utf-8-sig",newline="") as stream:
            w=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            w.writeheader();w.writerows(rows)
    with gzip.open(destination/'curves.json.gz','wt',encoding='utf8') as stream:json.dump(charts,stream,allow_nan=False)
if __name__=='__main__':
    import sys
    main(int(sys.argv[1]) if len(sys.argv)>1 else None)
