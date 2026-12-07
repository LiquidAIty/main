# Entity: Trading
# Relationship: Evaluates liquidity coverage, Donchian sweeps and level retests with completed five-minute observations.

from collections import Counter, defaultdict
from csv import DictReader
import json
import math
import sys

from independent_liquidity_study import HERE, MARKETS, daily_bar, weekly_bars, write
from app.python_models.trading_chart_context import (
    completed_donchian_bounds, outer_volume_profile, price_reaction, supertrend,
)

REACTIONS = ("rejection", "continuation", "failed breakout", "consolidation")


def first_reaction(tapes, level, side, atr):
    if level is None:
        return "no candidate"
    for tape in tapes:
        outcome=price_reaction(tape,level,side,atr)
        if outcome!="untouched":
            return outcome
    return "untouched" if len(tapes)==3 else "unresolved"


def sweep(tape, boundary, side, atr):
    outward="high" if side>0 else "low"
    start=next((index for index,row in enumerate(tape) if side*(row[outward]-boundary)>0.),None)
    if start is None:
        return None
    sample=tape[start:start+12]
    depth=streak=0
    for row in sample:
        depth=max(depth,side*(row[outward]-boundary)/atr)
        close=side*(row["close"]-boundary)/atr
        if close<=-.1:
            return dict(crossing=sample[0]["timestamp"],resolved=row["timestamp"],depthAtr=depth,outcome="rejected sweep")
        streak=streak+1 if close>=.1 else 0
        if streak==3:
            return dict(crossing=sample[0]["timestamp"],resolved=row["timestamp"],depthAtr=depth,outcome="confirmed continuation")
    return dict(crossing=sample[0]["timestamp"],resolved=sample[-1]["timestamp"],depthAtr=depth,outcome="unresolved")


def role_events(tapes, near, far, side, atr):
    """Follow a fixed region for five sessions. Require movement away before each retest."""
    rows=[bar for tape in tapes for bar in tape]
    opposite="low" if side>0 else "high"
    outward="high" if side>0 else "low"
    threshold=.1*atr
    events={}
    streak=successes=0
    ready=testing=False
    for row in rows:
        stamp=row["timestamp"]
        progress=side*(row["close"]-far)
        if "firstCrossing" not in events and side*(row[outward]-far)>0:
            events["firstCrossing"]=stamp
        if "confirmedBreakout" not in events:
            streak=streak+1 if progress>=threshold else 0
            if streak==3:
                events["confirmedBreakout"]=stamp
                ready=True
            continue
        if side*(row["close"]-near)<0:
            events["returnedToRange"]=stamp
            if testing or ready:
                events["failedRetest"]=stamp
            break
        if ready and side*(row[opposite]-far)<=0:
            testing=True
            ready=False
            events.setdefault("firstRetest",stamp)
        if testing and progress>=threshold:
            successes+=1
            events[f"successfulRetest{successes}"]=stamp
            testing=False
        # Require a separate bar staying clear before the next retest.
        elif not testing and side*(row[opposite]-far)>=threshold:
            ready=True
        if successes==2:
            break
    return events


def native_tests(tapes, near, far, side, atr):
    """Count distinct tests from the original side of the same frozen interval."""
    threshold=.1*atr
    ready=True
    testing=False
    tests=[]
    outward="high" if side>0 else "low"
    for tape in tapes:
        for row in tape:
            excursion=side*(row[outward]-near)
            progress=side*(row["close"]-near)
            if side*(row["close"]-far)>=threshold:
                return tests
            if ready and excursion>=0.:
                ready=False
                testing=True
            if testing and progress<=-threshold:
                tests.append(row["timestamp"])
                testing=False
            elif not testing and excursion<=-threshold:
                ready=True
            if len(tests)==2:
                return tests
    return tests


def evaluate(ticker, holdout):
    suffix="-holdout" if holdout else ""
    payload=json.loads((HERE/f"{ticker}-five-minute-liquidity-observations{suffix}.json").read_text(encoding="utf8"))
    sessions=payload["sessions"]
    daily=[daily_bar(day,tape) for day,tape in sorted(sessions.items())]
    weeks=list(weekly_bars(daily))
    atrs={point["timestamp"]:point["atr"] for point in supertrend(daily,length=14)["points"]}
    observations=[]
    sweeps=[]
    reversals=[]
    last_sweep={}
    active_roles={}
    first_day="2026-06-01" if holdout else "2026-10-01"
    for i,origin in enumerate(daily[:-1]):
        day=origin["session"]
        if i<30 or day<first_day:
            continue
        weekly=[bar for bar in weeks if bar["availableAfter"]<=origin["availableAfter"]][-8:]
        if len(weekly)<8:
            continue
        period=("earlier calibration" if daily[i+1]["session"]<"2026-08-01" else "held-out")
        if not holdout:
            period="previously inspected"
        references=daily[i-29:i+1]
        current=completed_donchian_bounds(references)
        prior=completed_donchian_bounds(daily[i-30:i])
        outer=completed_donchian_bounds(weekly)
        start=min(references[0]["timestamp"],weekly[0]["timestamp"])
        source=[bar for row in daily[:i+1] if row["timestamp"]>=start for bar in sessions[row["session"]]]
        atr=atrs[origin["timestamp"]]
        profile=outer_volume_profile(source,{"priceIncrement":.01,"source":{"timeframe":"5Min"}},current,outer,atr)
        future=[sessions[row["session"]] for row in daily[i+1:i+6]
                if period!="earlier calibration" or row["session"]<"2026-08-01"]
        for name,side in (("support",-1),("resistance",1)):
            region=profile["regions"].get(name,{})
            recurring=region.get("recurringConcentration") or {}
            prices={"A Donchian":current["high" if side>0 else "low"],
                    "B ATR and volume":region.get("insideVolumeMedian"),
                    "C recurring volume":recurring.get("price")}
            prices["D volume and delta"]=prices["C recurring volume"] if abs(recurring.get("normalizedDelta",0.))>=.2 else None
            prices["E volume delta intensity"]=prices["D volume and delta"] if (recurring.get("zoneRelativeIntensity") or 0.)>=1.25 else None
            candidates={item["coverageTarget"]:item for item in region.get("coverageCandidates",[])}
            for target in (.50,.618,.70):
                item=candidates.get(target,{})
                prices[f"F coverage {100*target:g}%"]=item.get("nearEdge") if item.get("qualified") else None
            default=candidates.get(.618,{})
            key="high" if side>0 else "low"
            extreme=current[key]
            basic=dict(ticker=ticker,origin=day,target=daily[i+1]["session"],period=period,side=name)
            raw_gap=side*(extreme-prior[key])
            updates=("new extreme" if raw_gap>0. else "old extreme expired" if raw_gap<0. else "unchanged")
            caps=profile["endCaps"]
            gap=max(0.,caps["resistance"]-caps["support"])
            for arm,price in prices.items():
                outcome=("already beyond" if price is not None and side*(origin["close"]-price)>0.
                         else first_reaction(future[:3],price,side,atr))
                observations.append(dict(**basic,arm=arm,price=price,outcome=outcome,structureUpdate=updates,
                                         availableMiddle=gap,delta=recurring.get("normalizedDelta"),
                                         relativeIntensity=recurring.get("zoneRelativeIntensity")))
            # One excursion per side and exact active structural level until the level changes.
            if last_sweep.get(name)!=extreme:
                event=sweep(future[0],extreme,side,atr)
                if event:
                    sweeps.append(dict(**basic,priorDonchian=extreme,atr=atr,**event))
                    last_sweep[name]=extreme
            # Follow the frozen price interval even as later decisions update their Donchian channels.
            if default.get("qualified") and len(future)==5 and i>active_roles.get(name,-1):
                near,far=default["nearEdge"],default["farEdge"]
                if side*(origin["close"]-near)>0:
                    continue
                events=role_events(future,near,far,side,atr)
                tests=native_tests(future,near,far,side,atr)
                next_role=("potential support" if side>0 else "potential resistance") if "confirmedBreakout" in events else ""
                reversals.append(dict(**basic,near=near,far=far,nextRole=next_role,
                    originalSideTest1=tests[0] if tests else None,originalSideTest2=tests[1] if len(tests)==2 else None,
                    **{event:events.get(event) for event in ("firstCrossing","confirmedBreakout","firstRetest",
                    "successfulRetest1","successfulRetest2","failedRetest","returnedToRange")}))
                active_roles[name]=i+5
    return observations,sweeps,reversals


def summary(rows):
    by_arm=defaultdict(Counter)
    for row in rows:
        by_arm[(row["period"],row["arm"])][row["outcome"]]+=1
    for (period,arm),counter in sorted(by_arm.items()):
        yield dict(period=period,arm=arm,observations=counter.total(),resolved=sum(counter[r] for r in REACTIONS),
                   rejected=counter["rejection"],continuations=counter["continuation"],failed=counter["failed breakout"],
                   consolidations=counter["consolidation"],openedOrAlreadyBeyond=counter["opened beyond"]+counter["already beyond"],
                   unqualified=counter["no candidate"],outsideOrUnresolved=counter["untouched"]+counter["unresolved"])


def sweep_summary(rows):
    for side in ("support","resistance"):
        for outcome in ("rejected sweep","confirmed continuation"):
            prior=sorted(r["depthAtr"] for r in rows if r["side"]==side and r["period"]=="earlier calibration" and r["outcome"]==outcome)
            later=[r["depthAtr"] for r in rows if r["side"]==side and r["period"]=="held-out" and r["outcome"]==outcome]
            for pct in (.75,.90):
                threshold=prior[math.ceil(pct*len(prior))-1] if prior else None
                yield dict(side=side,outcome=outcome,percentile=pct,calibration=len(prior),thresholdAtr=threshold,
                           heldOut=len(later),heldOutBeyond=sum(depth>threshold for depth in later) if threshold is not None else None)


def interpretation(observations,reversals):
    """Summarize measured price progress and identify subsequent opposing levels as they become available."""
    groups=defaultdict(Counter)
    opposing=defaultdict(list)
    for holdout in (False,True):
        suffix="-holdout" if holdout else ""
        for ticker in MARKETS:
            payload=json.loads((HERE/f"{ticker}-five-minute-liquidity-observations{suffix}.json").read_text(encoding="utf8"))
            sessions=payload["sessions"]
            daily=[daily_bar(day,tape) for day,tape in sorted(sessions.items())]
            atrs={point["timestamp"]:point["atr"] for point in supertrend(daily,length=14)["points"]}
            atr_by_day={bar["session"]:atrs.get(bar["timestamp"]) for bar in daily}
            for row in observations:
                if row["ticker"]!=ticker or (row["period"]!="previously inspected")!=holdout or not row["price"]:
                    continue
                if row["arm"]=="F coverage 61.8%" and row["outcome"]!="already beyond":
                    opposing[ticker,row["side"]].append(row)
                if row["arm"]!="C recurring volume" or not row["relativeIntensity"] or not row["delta"]:
                    continue
                if float(row["relativeIntensity"])<1.25 or abs(float(row["delta"]))<.2:
                    continue
                price=float(row["price"])
                for day in reversed([day for day in sessions if day<=row["origin"]]):
                    visits=[bar for bar in sessions[day] if bar["low"]<=price<=bar["high"]]
                    if not visits:
                        continue
                    progress=math.copysign(1.,float(row["delta"]))*(visits[-1]["close"]-visits[0]["open"])/atr_by_day[row["origin"]]
                    label=("little progress" if abs(progress)<=.1 else
                           "strong progress aligned with delta" if progress>=.25 else "other progress")
                    groups[row["period"],label][row["outcome"]]+=1
                    break
    write("lsr-price-progress",[dict(period=period,group=group,observations=counts.total(),
          **{name:counts[name] for name in REACTIONS}) for (period,group),counts in sorted(groups.items())])
    for row in reversals:
        confirmed=row["confirmedBreakout"] or ""
        side=1 if row["side"]=="resistance" else -1
        next_level=next((item for item in opposing[row["ticker"],row["side"]]
            if item["period"]==row["period"] and confirmed and item["origin"]>=confirmed[:10]
            and side*(float(item["price"])-float(row["far"]))>0),None)
        row["nextOpposingLevel"]=next_level["price"] if next_level else None
        row["nextOppositionOrigin"]=next_level["origin"] if next_level else None
    write("lsr-role-reversals",reversals)


if __name__=="__main__":
    if "--summarize" in sys.argv:
        def read(name):
            with (HERE/f"independent-liquidity-lsr-{name}.csv").open(newline="",encoding="utf8") as source:
                return list(DictReader(source))
        interpretation(read("events"),read("role-reversals"))
        raise SystemExit
    observations,sweeps,reversals=[],[],[]
    for holdout in (False,True):
        for ticker in MARKETS:
            new,boundary,role=evaluate(ticker,holdout)
            observations.extend(new)
            sweeps.extend(boundary)
            reversals.extend(role)
            print(ticker,holdout,len(new),len(boundary),len(role),flush=True)
    write("lsr-events",observations)
    write("lsr-summary",list(summary(observations)))
    common=defaultdict(list)
    for row in observations:
        common[(row["period"],row["ticker"],row["origin"],row["side"])].append(row)
    matched=[]
    for rows in common.values():
        for examine in rows[1:]:
            if examine["price"] is not None:
                matched.extend(({**rows[0],"arm":f"A on {examine['arm']} cohort"},examine))
    write("lsr-matched-controls",list(summary(matched)))
    write("lsr-sweeps",sweeps)
    write("lsr-sweep-percentiles",list(sweep_summary(sweeps)))
    write("lsr-role-reversals",reversals)
    interpretation(observations,reversals)
