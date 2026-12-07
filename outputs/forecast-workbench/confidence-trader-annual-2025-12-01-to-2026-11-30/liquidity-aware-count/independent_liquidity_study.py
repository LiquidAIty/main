# Entity: Trading
# Relationship: Compares causal liquidity boundaries with subsequent observed OHLC reactions independently of Count.

import csv
from collections import Counter, defaultdict
import json

from market import HERE, MARKETS
from zones import weekly_bars
from app.python_models.trading_chart_context import completed_donchian_bounds, outer_volume_profile, supertrend

ARMS = (
    "A Donchian", "B inward volume median", "C recurring density", "D plus delta",
    "E plus intensity", "F plus historical rejection", "G intensity without delta", "H historical rejection alone",
)


def daily_bar(session, tape):
    return dict(session=session,timestamp=tape[0]["timestamp"],availableAfter=tape[-1]["availableAfter"],
                open=tape[0]["open"],high=max(b["high"] for b in tape),low=min(b["low"] for b in tape),
                close=tape[-1]["close"],volume=sum(b["volume"] for b in tape))


def reaction(tape, price, side, atr):
    """Measure first contact and 12 subsequent five-minute closes at the fixed prior level."""
    if side*(tape[0]["open"]-price)>0.:
        return "opened beyond"
    contact=next((i for i,row in enumerate(tape) if row["low"]<=price<=row["high"]),None)
    if contact is None:
        return "untouched"
    # Start with the contact candle close. The range establishes a visit, never intrabar ordering.
    relative=[side*(row["close"]-price) for row in tape[contact:contact+12]]
    threshold=.1*atr
    for i,close in enumerate(relative):
        if close<=-threshold:
            return "rejection"
        if close>=threshold:
            following=relative[i+1:i+3]
            if len(following)<2:
                return "breakout confirmation unavailable"
            return "continuation" if all(v>=threshold for v in following) else "breakout without continuation"
    return "consolidation" if len(relative)==12 else "incomplete response window"


def levels(name, current, profile, side, history, atr):
    region=profile["regions"].get(name,{})
    recurring=region.get("recurringConcentration")
    median=region.get("refinedInner")
    result=[current["high" if side>0 else "low"],
            median if median!=region.get("referenceInner") else None,None,None,None,None,None,None]
    if not recurring:
        return result, None
    price=recurring["price"]
    result[2]=price
    outcomes=Counter(reaction(tape,price,side,atr) for tape in history[-20:])
    repeated_rejection=outcomes["rejection"]>=2 and outcomes["rejection"]>outcomes["continuation"]
    if repeated_rejection:
        result[7]=price
    intense=(recurring["relativeIntensity"] or 0.)>=1.25
    if intense:
        result[6]=price
    if abs(recurring["normalizedDelta"])>=.2:
        result[3]=price
        if intense:
            result[4]=price
            if repeated_rejection:
                result[5]=price
    return result,recurring


def realized_progress(history,candidate,atr):
    if not candidate:
        return None
    for tape in reversed(history):
        visits=[row for row in tape if row["low"]<candidate["high"] and row["high"]>candidate["low"]]
        if visits:
            return abs(visits[-1]["close"]-visits[0]["open"])/atr
    return None


def evaluate(ticker):
    source=json.loads((HERE/f"{ticker}-five-minute-liquidity-observations.json").read_text(encoding="utf8"))
    assert source["sourceTimeframe"]=="5Min" and source["session"]=="NYSE regular hours"
    sessions=source["sessions"]
    daily=[daily_bar(day,tape) for day,tape in sorted(sessions.items())]
    weeks=list(weekly_bars(daily))
    atr_points={point["timestamp"]:point["atr"] for point in supertrend(daily,length=14)["points"]}
    results=[]
    for index,origin in enumerate(daily[:-1]):
        if index<29 or origin["session"]<"2026-10-01":
            continue
        higher=[week for week in weeks if week["availableAfter"]<=origin["availableAfter"]][-8:]
        if len(higher)!=8:
            continue
        current_rows=daily[index-29:index+1]
        current=completed_donchian_bounds(current_rows)
        outer=completed_donchian_bounds(higher)
        start=min(current_rows[0]["timestamp"],higher[0]["timestamp"])
        history=[sessions[day["session"]] for day in daily[:index+1] if day["timestamp"]>=start]
        atr=atr_points[origin["timestamp"]]
        profile=outer_volume_profile([row for tape in history for row in tape],
                                     {"priceIncrement":.01,"source":{"timeframe":"5Min"}},current,outer,atr)
        next_session=daily[index+1]["session"]
        future=[sessions[day["session"]] for day in daily[index+1:index+4]]
        for name,side in (("support",-1),("resistance",1)):
            boundaries,candidate=levels(name,current,profile,side,history,atr)
            progress=realized_progress(history,candidate,atr)
            for arm,price in zip(ARMS,boundaries):
                if price is None:
                    first=extended="no candidate"
                elif side*(price-origin["close"])<0.:
                    first=extended="already beyond"
                else:
                    first=extended=reaction(future[0],price,side,atr)
                    for tape in future[1:]:
                        if extended!="untouched":
                            break
                        extended=reaction(tape,price,side,atr)
                    if extended=="untouched" and len(future)<3:
                        extended="incomplete three-session horizon"
                results.append(dict(ticker=ticker,origin=origin["session"],nextSession=next_session,side=name,arm=arm,
                    price=price,atr=atr,distanceAtr=side*(price-origin["close"])/atr if price is not None else None,
                    nextReaction=first,threeSessionReaction=extended,
                    density=candidate["volumeDensity"] if candidate else None,
                    delta=candidate["normalizedDelta"] if candidate else None,
                    relativeIntensity=candidate["relativeIntensity"] if candidate else None,
                    historicalProgressAtr=progress))
    return results


def summarize(rows,reaction_field="nextReaction"):
    groups=defaultdict(Counter)
    for row in rows:
        month=row["origin"][:7]
        for key in ((row["ticker"],"all",row["arm"]),("ALL",month,row["arm"]),("ALL","all",row["arm"])):
            groups[key][row[reaction_field]]+=1
    for (ticker,period,arm),counts in sorted(groups.items()):
        reactions=("rejection","continuation","breakout without continuation","consolidation",
                   "incomplete response window","breakout confirmation unavailable")
        contacts=sum(counts[outcome] for outcome in reactions)
        comparable=sum(counts[outcome] for outcome in reactions[:4])
        yield dict(ticker=ticker,period=period,arm=arm,origins=sum(counts.values()),qualified=sum(counts.values())-counts["no candidate"],
                   contacts=contacts,comparable=comparable,rejections=counts["rejection"],
                   continuations=counts["continuation"],breakoutsWithoutContinuation=counts["breakout without continuation"],
                   consolidations=counts["consolidation"],incomplete=contacts-comparable,
                   openedBeyond=counts["opened beyond"],alreadyBeyond=counts["already beyond"],untouched=counts["untouched"],
                   incompleteHorizon=counts["incomplete three-session horizon"],
                   rejectionRate=counts["rejection"]/comparable if comparable else None)


def matched_subset(rows):
    # Re-evaluate C and A/B on the exact dates and sides selected by each additional measurement.
    targets=defaultdict(set)
    for row in rows:
        if row["arm"] in ARMS[2:] and row["price"] is not None:
            targets[row["arm"]].add((row["ticker"],row["origin"],row["side"]))
    for arm,keys in targets.items():
        for row in rows:
            key=(row["ticker"],row["origin"],row["side"])
            if row["arm"] in ARMS[:3] and key in keys:
                yield {**row,"arm":f'{row["arm"]} on {arm} cohort'}
            if arm!=ARMS[2] and row["arm"]==ARMS[2] and row["price"] is not None and key not in keys:
                yield {**row,"arm":f'{row["arm"]} outside {arm} cohort'}


def relationships(rows):
    groups=defaultdict(Counter)
    for row in rows:
        intensity=row["relativeIntensity"]
        if row["arm"]!=ARMS[2] or intensity is None:
            continue
        # C already requires above-median density among equal-width bins in the same strip.
        if intensity<1.:
            groups["Recurring density with below-median intensity"][row["nextReaction"]]+=1
        if intensity>=1.25:
            groups["Recurring density with high intensity"][row["nextReaction"]]+=1
        if intensity>=1.25 and abs(row["delta"])>=.2:
            groups["High intensity with strong absolute delta"][row["nextReaction"]]+=1
        if intensity>=1.25 and row["historicalProgressAtr"] is not None:
            if row["historicalProgressAtr"]<=.1:
                groups["High intensity with little historical price progress"][row["nextReaction"]]+=1
            elif row["historicalProgressAtr"]>=.25:
                groups["High intensity with strong historical price progress"][row["nextReaction"]]+=1
    return [dict(group=group,observations=sum(counts.values()),rejections=counts["rejection"],
                 continuations=counts["continuation"],breakoutsWithoutContinuation=counts["breakout without continuation"],
                 consolidations=counts["consolidation"]) for group,counts in sorted(groups.items())]


def write(name,rows):
    if rows:
        with (HERE/f"independent-liquidity-{name}.csv").open("w",newline="",encoding="utf8") as output:
            w=csv.DictWriter(output,fieldnames=rows[0])
            w.writeheader()
            w.writerows(rows)


if __name__=="__main__":
    results=[row for market in MARKETS for row in evaluate(market)]
    summary=list(summarize(results))
    write("events",results)
    write("summary",summary)
    write("three-session-summary",list(summarize(results,"threeSessionReaction")))
    write("matched-cohorts",list(summarize(matched_subset(results))))
    write("relationships",relationships(results))
    for row in summary:
        if row["ticker"]=="ALL" and row["period"]=="all":
            print(row,flush=True)
