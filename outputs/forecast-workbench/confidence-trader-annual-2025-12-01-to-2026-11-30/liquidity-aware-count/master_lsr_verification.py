# Entity: Trading
# Relationship: Tests LSR lookback and price-reaction controls on the existing annual archive without changing the trading policy.

from bisect import bisect_right
from collections import Counter, defaultdict
from csv import DictReader, DictWriter
from datetime import datetime
from statistics import median

from market import ANNUAL, HERE, MARKETS, aggregate
from structural_lsr_validation import observations_for, weekly_bars
from lsr_validation import first_reaction, REACTIONS
from app.python_models.trading_chart_context import completed_donchian_bounds


def read(name):
    with (HERE/name).open(encoding="utf-8-sig",newline="") as source:
        return list(DictReader(source))


def write(name,rows):
    with (HERE/f"master-lsr-{name}.csv").open("w",encoding="utf8",newline="") as result:
        w=DictWriter(result,fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)


def number(row,key):
    return float(row[key]) if row.get(key) else None


def coordinate_key(row):
    return row["ticker"],row["origin"],row["side"]


events=read("structural-lsr-empirical-events.csv")
indexed=defaultdict(dict)
for row in events:
    indexed[row["arm"]][coordinate_key(row)]=row
base=indexed["A Donchian"]

# Compare half, incumbent and double the hourly lookback at the same cutoffs.
lookbacks=[]
structural={15:{},30:{},60:{}}
caps={15:{},30:{},60:{}}
for ticker in MARKETS:
    import json
    sessions=observations_for(ticker)
    daily=json.loads((ANNUAL/"market"/f"{ticker}-daily.json").read_bytes())["rows"]
    by_day={row["session"]:index for index,row in enumerate(daily)}
    weeks=list(weekly_bars(daily))
    hourly=[]
    for tape in sessions.values():
        buckets=defaultdict(list)
        for frame in tape:
            buckets[frame["timestamp"][:13]].append(frame)
        hourly.extend(dict(availableAfter=rows[-1]["availableAfter"],**aggregate(rows)) for rows in buckets.values())
    hourly.sort(key=lambda bar:bar["availableAfter"])
    clock=[datetime.fromisoformat(bar["availableAfter"]) for bar in hourly]
    for key,row in base.items():
        if key[0]!=ticker:
            continue
        index=by_day[row["session"]]
        cut=datetime.fromisoformat(row["origin"])
        delivered=bisect_right(clock,cut)
        if delivered<60:
            continue
        weekly=[week for week in weeks if datetime.fromisoformat(week["availableAfter"])<=cut][-8:]
        if len(weekly)<8:
            continue
        outer=completed_donchian_bounds(weekly)
        current=completed_donchian_bounds(daily[index-29:index+1])
        atr=float(row["atr"])
        mark=float(row["mark"])
        side=1 if row["side"]=="resistance" else -1
        extreme="high" if side==1 else "low"
        future=[sessions[item["session"]] for item in daily[index+1:index+4] if item["session"] in sessions]
        for length in structural:
            lower=completed_donchian_bounds(hourly[delivered-length:delivered])
            nested=side*(outer[extreme]-current[extreme])>=0 and side*(current[extreme]-lower[extreme])>=0
            middle=max(0.,lower["high"]-lower["low"]-2*atr)
            lookbacks.append(dict(ticker=ticker,side=row["side"],period=row["period"],length=length,nested=nested,middleAtr=middle/atr))
            for price,target in ((lower[extreme],structural),(lower[extreme]-side*atr,caps)):
                if nested and (target is structural or middle>0):
                    target[length][key]=dict(row,price=price,
                        outcome="already beyond" if side*(price-mark)<0 else first_reaction(future,price,side,atr),
                        actualDistanceAtr=side*(price-mark)/atr)
groups=defaultdict(list)
for row in lookbacks:
    groups[row["ticker"],row["side"],row["period"],row["length"]].append(row)
write("lookback",[dict(ticker=ticker,side=side,period=period,hours=length,origins=len(rows),
     nested=sum(row["nested"] for row in rows),clearMiddle=sum(row["middleAtr"]>0 for row in rows),
     medianMiddleAtr=median(row["middleAtr"] for row in rows)) for (ticker,side,period,length),rows in sorted(groups.items())])

training=defaultdict(list)
for key,row in indexed["D plus delta"].items():
    if row["period"].startswith("Dec") and row.get("price") and number(row,"tpo") is not None:
        training[key[0],key[2]].append(float(row["tpo"]))
thresholds={key:median(values) for key,values in training.items()}
tpo={key:row for key,row in indexed["D plus delta"].items()
     if row.get("price") and number(row,"tpo") is not None and (key[0],key[2]) in thresholds
     and float(row["tpo"])>=thresholds[key[0],key[2]]}
# Each candidate keeps its original recorded level, matched against Donchian on eligible decisions.
candidates={"B lower Donchian":structural[30],"C inward hourly ATR":caps[30],
    "D structural volume":indexed["C structural candle"],"E recurring":indexed["C recurring concentration"],
    "F volume/delta":indexed["D plus delta"],"G volume/delta/TPO":tpo,
    "H intensity qualification":indexed["E plus intensity"],"I 50%":indexed["F 50%"],
    "I 61.8%":indexed["F 61.8%"],"I 70%":indexed["F 70%"]}
summary=[]
for arm,variant in candidates.items():
    strata=defaultdict(list)
    for key,row in variant.items():
        if number(row,"price") is None:
            continue
        control=base[key]
        distance=number(row,"actualDistanceAtr")
        control_distance=number(control,"actualDistanceAtr")
        # Matched ticker, side and timestamp control volatility. Close levels control distance.
        strata[row["period"],"all eligible"].append((row,control))
        if distance is not None and control_distance is not None and distance>=0 and control_distance>=0 and abs(distance-control_distance)<=1.:
            strata[row["period"],"within one ATR"].append((row,control))
    for (period,stratum),pairs in sorted(strata.items()):
        for index in (0,1):
            sample=[pair[index] for pair in pairs]
            counts=Counter(row["outcome"] for row in sample)
            summary.append(dict(period=period,method=arm,cohort=stratum,variant=arm if index==0 else "A raw Donchian",
                origins=len(pairs),resolved=sum(counts[label] for label in REACTIONS),rejections=counts["rejection"],
                continuations=counts["continuation"],failedBreakouts=counts["failed breakout"],
                alreadyBeyond=counts["already beyond"],missedContinuation=sum(pair[index]["outcome"]!="continuation"
                    and pair[1-index]["outcome"]=="continuation" for pair in pairs)))
write("matched-indicator",summary)

roles=read("structural-lsr-empirical-roles.csv")
sweeps=read("structural-lsr-empirical-sweeps.csv")
role_summary=[]
for period in sorted({row["period"] for row in roles}):
    for side in ("support","resistance"):
        records=[row for row in roles if row["period"]==period and row["side"]==side]
        side_sweeps=[row for row in sweeps if row["period"]==period and row["side"]==side]
        rejected=[float(row["depthAtr"]) for row in side_sweeps if row["outcome"]=="rejected sweep"]
        role_summary.append(dict(period=period,side=side,
            firstCrossings=sum(bool(r["firstCrossing"]) for r in records),
            confirmedBreakouts=sum(bool(r["confirmedBreakout"]) for r in records),
            successfulRetests=sum(bool(r["successfulRetest1"]) for r in records),
            failedRetests=sum(bool(r["failedRetest"]) for r in records),
            observedSweeps=len(side_sweeps),rejectedSweeps=len(rejected),medianRejectedDepthAtr=median(rejected) if rejected else None))
write("historical-response",role_summary)
print(len(base),"annual origin/sides",len(summary),"matched result rows",len(lookbacks),"lookback observations")
