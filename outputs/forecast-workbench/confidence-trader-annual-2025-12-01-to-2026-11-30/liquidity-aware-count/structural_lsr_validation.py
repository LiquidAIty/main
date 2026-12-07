# Entity: Trading
# Relationship: Validates the three-timeframe Liquidity Candles on the frozen annual market and forecast archive.

from collections import Counter, defaultdict, deque
from concurrent.futures import ProcessPoolExecutor
from csv import DictReader, DictWriter
from datetime import datetime
import json
from statistics import median

from market import ANNUAL, HERE, MARKETS, aggregate
from zones import weekly_bars
from lsr_validation import REACTIONS, first_reaction, sweep, role_events
from app.python_models.trading_chart_context import completed_donchian_bounds, structural_liquidity, outer_volume_profile, supertrend


def observations_for(symbol):
    sessions={}
    for suffix in ("-annual-prefix","-holdout",""):
        data=json.loads((HERE/f"{symbol}-five-minute-liquidity-observations{suffix}.json").read_bytes())
        if data["feed"]!="sip" or data["sourceTimeframe"]!="5Min":
            raise ValueError("Incompatible observation archive")
        sessions.update(data["sessions"])
    return sessions


def fixed_paths():
    with (HERE/"consolidated-price-origins.csv").open(newline="",encoding="utf8") as stream:
        return {(row["ticker"],row["origin"]):float(row["weightedPrice"]) for row in DictReader(stream)
                if row["horizon"]=="1" and row["side"]=="1" and row["weightedPrice"]}


def aligned_paths(symbol):
    with (HERE/"kronos-equal-fraction-origins.csv").open(newline="",encoding="utf8") as stream:
        aligned={row["origin"] for row in DictReader(stream) if row["ticker"]==symbol and row["agrees"]=="True"}
    result={}
    with (ANNUAL/"forecasts"/f"{symbol}-kronos-mini.ohlc.jsonl").open(encoding="utf8") as stream:
        for line in stream:
            row=json.loads(line)
            if row["status"]=="complete" and row["cutoff"] in aligned:
                chart=(row["native"].get("candles") or {}).get("chart",{})
                result[row["cutoff"]]=[bar["close"] for bar in chart.get("candles",[])[:7] if bar.get("close") is not None]
    return result


def evaluate(symbol):
    sessions=observations_for(symbol)
    daily=json.loads((ANNUAL/"market"/f"{symbol}-daily.json").read_bytes())["rows"]
    weeks=list(weekly_bars(daily))
    daily_atr={row["timestamp"]:row["atr"] for row in supertrend(daily,length=14)["points"]}
    hourly=[]
    for tape in sessions.values():
        hours=defaultdict(list)
        for row in tape:
            hours[row["timestamp"][:13]].append(row)
        hourly.extend(dict(timestamp=items[0]["timestamp"],availableAfter=items[-1]["availableAfter"],**aggregate(items))
                      for items in hours.values())
    hourly.sort(key=lambda row:row["availableAfter"])
    hourly_atr=supertrend(hourly,length=14)["points"]
    from bisect import bisect_right
    stamps=[datetime.fromisoformat(row["availableAfter"]) for row in hourly]
    prices=fixed_paths()
    paths=aligned_paths(symbol)
    recent_error=deque(maxlen=30)
    rows=[]
    sweep_rows=[]
    roles=[]
    last_sweeps={}
    last_roles={}
    available={day for day in sessions}
    for index,origin in enumerate(daily[:-1]):
        issue=origin["availableAfter"]
        day=origin["session"]
        target=daily[index+1]["session"]
        if not ("2025-12-01"<=target<="2026-11-30") or index<30 or target not in available:
            continue
        at=datetime.fromisoformat(issue)
        completed=bisect_right(stamps,at)
        if completed<30:
            continue
        outer_rows=[week for week in weeks if datetime.fromisoformat(week["availableAfter"])<=at][-8:]
        if len(outer_rows)<8:
            continue
        inner_rows=daily[index-29:index+1]
        higher,current,lower=map(completed_donchian_bounds,(outer_rows,inner_rows,hourly[completed-30:completed]))
        floor=min(outer_rows[0]["timestamp"][:10],inner_rows[0]["session"])
        available_history=[row["session"] for row in daily[:index+1] if row["session"]>=floor]
        if any(session not in sessions for session in available_history):
            continue
        source=[row for session in available_history for row in sessions[session]]
        metric={"priceIncrement":.01,"source":{"timeframe":"5Min"}}
        atr=hourly_atr[completed-14]["atr"]
        old_atr=daily_atr[origin["timestamp"]]
        structural=structural_liquidity(source,metric,higher,current,lower,atr,current_atr=old_atr,mark=origin["close"])
        control=outer_volume_profile(source,metric,current,higher,old_atr)
        actual=[sessions[row["session"]] for row in daily[index+1:index+6] if row["session"] in sessions]
        previous=prices.get((symbol,daily[index-1]["availableAfter"]))
        if previous is not None:
            recent_error.append(abs(previous-origin["close"])/atr)
        weighted=prices.get((symbol,issue))
        for side,sign in (("support",-1),("resistance",1)):
            key="high" if sign>0 else "low"
            level=current[key]
            region=structural["regions"].get(side,{})
            seed=region.get("recurringConcentration") or {}
            candidate=region.get("liquidityConcentration") or {}
            interval=next((row for row in structural["bins"] if row["side"]==side and row["structuralInterval"]==3),{})
            candidates={band["coverageTarget"]:band for band in region.get("coverageCandidates",[])}
            variants={
                "A Donchian":level,
                "B previous ATR volume median":control["regions"].get(side,{}).get("insideVolumeMedian"),
                "C structural candle":interval.get("representativePrice"),
                "C inward POC":region.get("insidePoc"),
                "C inward weighted median":region.get("insideVolumeMedian"),
                "C recurring concentration":seed.get("price"),
                "D plus delta":interval.get("representativePrice") if abs(interval.get("normalizedDelta") or 0.)>=.2 else None,
                "E plus intensity":interval.get("representativePrice") if abs(interval.get("normalizedDelta") or 0.)>=.2
                    and (interval.get("relativeIntensity") or 0.)>=1.25 else None,
                "F 50%":candidates.get(.5,{}).get("nearEdge") if candidates.get(.5,{}).get("qualified") else None,
                "F 61.8%":candidate.get("nearEdge"),
                "F 70%":candidates.get(.7,{}).get("nearEdge") if candidates.get(.7,{}).get("qualified") else None,
            }
            fixed=dict(ticker=symbol,origin=issue,session=day,target=target,side=side,
                       period="Dec–Jul" if target<"2026-08-01" else "Aug–Nov")
            for arm,price in variants.items():
                status="already beyond" if price is not None and sign*(origin["close"]-price)>0. else first_reaction(actual[:3],price,sign,atr)
                path_distance=min((sign*(price-value)/atr for value in paths.get(issue,[])),default=None) if price is not None else None
                rows.append(dict(**fixed,arm=arm,price=price,outcome=status,atr=atr,currentAtr=old_atr,
                    upperCap=structural["endCaps"]["resistance"],lowerCap=structural["endCaps"]["support"],
                    near=candidate.get("nearEdge"),far=candidate.get("farEdge"),availableSide=side in structural["regions"],
                    intervalLow=interval.get("low"),intervalHigh=interval.get("high"),
                    volume=interval.get("volume"),density=interval.get("volumeDensity"),
                    delta=interval.get("normalizedDelta"),tpo=interval.get("occupiedIntervals"),
                    relativeIntensity=interval.get("relativeIntensity"),
                    actualDistanceAtr=sign*(price-origin["close"])/atr if price is not None else None,
                    meanDistanceAtr=sign*(price-weighted)/atr if price is not None and weighted is not None else None,
                    pathDistanceAtr=path_distance,originHigh=origin["high"],originLow=origin["low"],mark=origin["close"],
                    nextClose=daily[index+1]["close"],nextHigh=daily[index+1]["high"],nextLow=daily[index+1]["low"],
                    priorMedianPriceErrorAtr=median(recent_error) if len(recent_error)>=7 else None))
            if last_sweeps.get(side)!=level:
                event=sweep(actual[0],level,sign,old_atr)
                if event:
                    sweep_rows.append(dict(**fixed,previous=level,atr=old_atr,**event))
                    last_sweeps[side]=level
            if candidate and index>last_roles.get(side,-1) and sign*(origin["close"]-candidate["nearEdge"])<=0 and len(actual)==5:
                event=role_events(actual,candidate["nearEdge"],candidate["farEdge"],sign,atr)
                roles.append(dict(**fixed,near=candidate["nearEdge"],far=candidate["farEdge"],
                    **{name:event.get(name) for name in ("firstCrossing","confirmedBreakout","firstRetest",
                         "successfulRetest1","successfulRetest2","failedRetest","returnedToRange")}))
                last_roles[side]=index+5
    print(symbol,len(rows),len(sweep_rows),len(roles),flush=True)
    return rows,sweep_rows,roles


def write(file,items):
    if items:
        with (HERE/f"structural-lsr-empirical-{file}.csv").open("w",newline="",encoding="utf8") as f:
            writer=DictWriter(f,fieldnames=items[0])
            writer.writeheader()
            writer.writerows(items)


def run():
    with ProcessPoolExecutor(max_workers=3) as pool:
        parts=list(pool.map(evaluate,MARKETS))
    rows=[row for pair in parts for row in pair[0]]
    write("events",rows)
    sweeps=[row for pair in parts for row in pair[1]]
    write("sweeps",sweeps)
    write("roles",[row for pair in parts for row in pair[2]])
    groups=defaultdict(Counter)
    by_origin={(r["ticker"],r["origin"],r["side"]):r for r in rows if r["arm"]=="A Donchian"}
    for row in rows:
        groups[row["period"],row["arm"]][row["outcome"]]+=1
        if row["arm"]!="A Donchian" and row["price"] is not None:
            reference=by_origin[row["ticker"],row["origin"],row["side"]]
            groups[row["period"],"A matched to "+row["arm"]][reference["outcome"]]+=1
    write("summary",[dict(period=period,arm=arm,observations=counts.total(),resolved=sum(counts[r] for r in REACTIONS),
                 rejections=counts["rejection"],continuations=counts["continuation"],failedBreakouts=counts["failed breakout"],
                 consolidations=counts["consolidation"],unqualified=counts["no candidate"],
                 beyond=counts["already beyond"]+counts["opened beyond"]) for (period,arm),counts in sorted(groups.items())])
    warnings=[]
    for period in ("Dec–Jul","Aug–Nov"):
        events=[r for r in rows if r["period"]==period and r["arm"]=="F 61.8%" and r["outcome"] in REACTIONS
                and r["actualDistanceAtr"] is not None and r["meanDistanceAtr"] is not None]
        for distance in (.25,.5,1.):
            # The same three predeclared thresholds are reported on both periods.
            used=[r for r in events if 0<=r["actualDistanceAtr"]<=distance and r["meanDistanceAtr"]<=(r["priorMedianPriceErrorAtr"] or 0.)]
            warnings.append(dict(period=period,distanceAtr=distance,eligible=len(events),warned=len(used),
                                 rejected=sum(r["outcome"]=="rejection" for r in used),
                                 continued=sum(r["outcome"]=="continuation" for r in used)))
    write("forecast-distance",warnings)


if __name__=="__main__":
    run()
