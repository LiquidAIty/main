# Entity: Trading
# Relationship: Fits transparent liquidity judgments on early annual observations and tests them on matched replay accounts.

from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from csv import DictReader
from math import fsum
from statistics import mean, median, quantiles
import sys
from time import perf_counter

import dynamic_policy as policy
import run
from attribution_replays import CASES, REFERENCE
from market import HERE, ANNUAL, MARKETS

ARMS=("actual","credible-forecast","qualified-approach","any")
RENEWAL="renew-or-full-harvest"
LOOSE_RENEWAL="renew-or-unbuffered-forecast-harvest"
CANDIDATES=("A Donchian","B previous ATR volume median","C structural candle","C inward POC",
            "C inward weighted median","C recurring concentration","F 50%","F 61.8%","F 70%")
RESOLVED={"rejection","continuation","failed breakout","consolidation"}
RISK_CAP=2.


def load(name):
    with (HERE/name).open(encoding="utf8",newline="") as source:
        return list(DictReader(source))


def number(row,key):
    value=row.get(key)
    return float(value) if value else None


def monotonic(weights, counts):
    groups=[]
    for value,size in zip(weights,counts,strict=True):
        groups.append((value,size,1))
        while len(groups)>1 and groups[-2][0]>groups[-1][0]:
            right,left=groups.pop(),groups.pop()
            pooled=(left[0]*left[1]+right[0]*right[1])/(left[1]+right[1])
            groups.append((pooled,left[1]+right[1],left[2]+right[2]))
    return [value for value,_,repeat in groups for _ in range(repeat)]


def calibrate():
    rows=load("structural-lsr-empirical-events.csv")
    scores=[]
    for period in ("Dec","Aug"):
        for arm in CANDIDATES:
            cases=[r for r in rows if r["period"].startswith(period) and r["arm"]==arm]
            count=Counter(r["outcome"] for r in cases)
            resolved=sum(count[status] for status in RESOLVED)
            scores.append(dict(period=period,arm=arm,observations=len(cases),resolved=resolved,
                 rejection=count["rejection"],continuation=count["continuation"],failed=count["failed breakout"],
                 rejectionRate=count["rejection"]/resolved if resolved else None,
                 rejectionMinusContinuation=count["rejection"]-count["continuation"]))
    run.write_csv("empirical-lsr-boundary-comparison.csv",scores)
    # Early score rewards observed reversals and penalizes sustained breaks with the same unit cost.
    best=max((row for row in scores if row["period"]=="Dec"),key=lambda r:r["rejectionMinusContinuation"])
    chosen=best["arm"]
    votes={(r["ticker"],r["origin"]):number(r,"immediateCount") for r in load("kronos-equal-fraction-origins.csv")}
    bars={(symbol,r["session"]):r for symbol in MARKETS
          for r in run.replay.read(ANNUAL/"market"/f"{symbol}-daily.json")["rows"]}
    decisions=[]
    last={}
    for row in (r for r in rows if r["arm"]==chosen):
        side=1 if row["side"]=="resistance" else -1
        key=row["ticker"],side
        price=number(row,"price")
        previous=last.get(key)
        last[key]=price
        if price is None:
            continue
        mark=number(row,"mark")
        atr=number(row,"atr")
        close=number(row,"nextClose")
        forecast=number(row,"meanDistanceAtr")
        historical_error=number(row,"priorMedianPriceErrorAtr")
        current=bars[row["ticker"],row["session"]]
        contact=previous is not None and current["low"]<=previous<=current["high"]
        room=(price-mark)*side/atr
        votes_here=votes.get((row["ticker"],row["origin"]))
        signed=(close-mark)*side/atr
        decisions.append(dict(ticker=row["ticker"],origin=row["origin"],target=row["target"],period=row["period"],
            side=side,actionablePrice=price,roomAtr=room,forecastAtr=forecast,pathAtr=number(row,"pathDistanceAtr"),
            errorAtr=historical_error,actual=contact,credible=forecast is not None and historical_error is not None
                and forecast+historical_error<=0.,authorized=votes_here is not None and side*votes_here>0.,
            nextMoveAtr=signed,absoluteDelta=abs(number(row,"delta") or 0.),
            volume=number(row,"volume"),density=number(row,"density"),tpo=number(row,"tpo"),
            intensity=number(row,"relativeIntensity"),originProgressAtr=side*(current["close"]-current["open"])/atr,
            outcome=row["outcome"]))
    train=[r for r in decisions if r["period"].startswith("Dec") and r["authorized"] and r["roomAtr"]>0]
    cuts=sorted(set(quantiles([r["roomAtr"] for r in train],n=4)))
    groups=[[r for r in train if bisect_right(cuts,r["roomAtr"])==i] for i in range(len(cuts)+1)]

    def payoff(group):
        values=[r["nextMoveAtr"] for r in group]
        loss=fsum(max(-v,0.) for v in values)
        return fsum(max(v,0.) for v in values)/loss if loss else None

    baseline=payoff(train)
    # Rewards and adverse outcomes define the curve; pooling flattens unsupported decreases.
    widths=[min(RISK_CAP,(payoff(group) or baseline)/baseline) if group and baseline else 1. for group in groups]
    curve=monotonic(widths,[max(1,len(group)) for group in groups])
    near_cuts=quantiles([r["roomAtr"] for r in train],n=10)[:4]
    approach=[]
    for threshold in sorted(set(near_cuts)):
        observed=[r["nextMoveAtr"] for r in train if r["roomAtr"]<=threshold]
        approach.append((fsum(-value for value in observed),threshold,len(observed)))
    score,critical,_=max(approach)
    # A non-positive calibration benefit is not evidence for a proximity harvest rule.
    for row in decisions:
        row["approach"]=bool(score>0 and 0.<row["roomAtr"]<=critical)
        row["scale"]=curve[bisect_right(cuts,row["roomAtr"])]
    policies=[]
    for prefix in ("Dec","Aug"):
        for name in ("actual","credible","approach"):
            entries=[row for row in decisions if row["period"].startswith(prefix) and row[name]]
            policies.append(dict(period=prefix,condition=name,occurrences=len(entries),
                 meanNextMoveAtr=mean(r["nextMoveAtr"] for r in entries) if entries else None,
                 adverseNextClose=sum(r["nextMoveAtr"]<0 for r in entries),
                 rejection=sum(r["outcome"]=="rejection" for r in entries),
                 continuation=sum(r["outcome"]=="continuation" for r in entries)))
    run.write_csv("empirical-lsr-conditions.csv",policies)
    regime=[]
    for prefix in ("Dec","Aug"):
        for i,scale in enumerate(curve):
            members=[r for r in decisions if r["period"].startswith(prefix) and r["authorized"]
                     and r["roomAtr"]>0 and bisect_right(cuts,r["roomAtr"])==i]
            regime.append(dict(period=prefix,group=i,lowerAtr=cuts[i-1] if i else 0.,upperAtr=cuts[i] if i<len(cuts) else None,
                rows=len(members),payoff=payoff(members),frozenMultiplier=scale))
    run.write_csv("empirical-lsr-scaling.csv",regime)
    # A low-progress high-activity snapshot is an absorption-like proxy only.
    measures=[r for r in decisions if r["intensity"] is not None and r["tpo"] is not None]
    early=[r for r in measures if r["period"].startswith("Dec")]
    intensity_cut=median(r["intensity"] for r in early)
    delta_cut=median(r["absoluteDelta"] for r in early)
    progress_cut=median(abs(r["originProgressAtr"]) for r in early)
    tpo_cut=median(r["tpo"] for r in early)
    group_results=[]
    for prefix in ("Dec","Aug"):
        for name,fn in (
            ("high intensity low progress",lambda r:r["intensity"]>=intensity_cut and r["absoluteDelta"]>=delta_cut and abs(r["originProgressAtr"])<=progress_cut),
            ("high intensity high progress",lambda r:r["intensity"]>=intensity_cut and r["absoluteDelta"]>=delta_cut and abs(r["originProgressAtr"])>progress_cut),
            ("high TPO",lambda r:r["tpo"]>=tpo_cut),
        ):
            subset=[r for r in measures if r["period"].startswith(prefix) and fn(r)]
            outcomes=Counter(r["outcome"] for r in subset)
            group_results.append(dict(period=prefix,treatment=name,candidates=len(subset),
                         **{key:outcomes[key] for key in sorted(RESOLVED)}))
    run.write_csv("empirical-lsr-interaction-metrics.csv",group_results)
    run.write_csv("empirical-lsr-policy-inputs.csv",decisions)
    print(dict(boundary=chosen,cutPoints=cuts,frozenCurve=curve,criticalAtr=critical,approachQualified=score>0),flush=True)


def trial(job):
    index,rule=job
    run.configure((REFERENCE,))
    bundle=run.replay.WORKER_INPUTS
    case=bundle["cases"][index]
    symbol=case["ticker"]
    name="empirical-lsr-"+rule
    path=run.series(case,name)
    if path.exists():
        return (index,rule,run.replay.read(path))
    rules={(r["origin"],int(r["side"])):r for r in load("empirical-lsr-policy-inputs.csv") if r["ticker"]==symbol}
    count=bundle["profiles"][symbol]["count"]
    count[name]=count[run.BASE]
    bundle["fitnessWindows"][name]=7
    real_permission=policy.integrated_permission
    def permission(signal,side):
        if signal["session"]<"2026-08-01":
            return real_permission(signal,side)
        source=rules.get((signal["issue"],side))
        value=real_permission({**signal,"band":dict(support=None,resistance=None)},side)
        if source is None:
            return value
        critical={
            "actual":source["actual"]=="True",
            "credible-forecast":source["credible"]=="True",
            "qualified-approach":source["approach"]=="True",
        }
        if rule in (RENEWAL,LOOSE_RENEWAL):
            critical["immediate-count-not-renewed"]=not value["allowPyramid"]
        if rule==LOOSE_RENEWAL:
            forecast=number(source,"forecastAtr")
            critical["unbuffered-next-close-crossing"]=forecast is not None and forecast<=0.
        combined=rule in ("any",RENEWAL,LOOSE_RENEWAL)
        harvest=any(critical.values()) if combined else critical[rule]
        return {**value,"allowPyramid":value["allowPyramid"] and not harvest,
                "allowReversePyramid":harvest,"warningReasons":[key for key,active in critical.items() if active and (combined or key==rule)],
                "zoneMultiplier":float(source["scale"])}
    for stamp,signal in run.WORKER["dynamic"][symbol].items():
        signal["issue"]=stamp
    policy.DYNAMIC_ARMS=(*policy.DYNAMIC_ARMS,name)
    policy.HARVESTS=(*policy.HARVESTS,name)
    policy.INTEGRATED=name
    policy.integrated_permission=permission
    try:
        result=run.run_arm((index,name),persist=False)
    finally:
        policy.integrated_permission=real_permission
        policy.INTEGRATED=REFERENCE
    run.replay.write(path,result)
    return index,rule,result


def main(renewal_arm=None):
    if renewal_arm is None:
        calibrate()
    started=perf_counter()
    bundle=run.replay.read(run.INPUTS)
    cases=[i for i,case in enumerate(bundle["cases"]) if f"{case['ticker']}/{case['bot']}" in CASES]
    jobs=[(i,arm) for i in cases for arm in ((renewal_arm,) if renewal_arm else ARMS)]
    summaries=[]
    with ProcessPoolExecutor(max_workers=3) as pool:
        for index,rule,result in pool.map(trial,jobs):
            case=bundle["cases"][index]
            reference=run.replay.read(run.series(case,REFERENCE))
            base=run.replay.read(run.series(case,run.BASE))
            fields=("pnl","dollar_drawdown","peak_commitment")
            row=dict(market=case["ticker"],bot=case["bot"],policy=rule,receipt=result["id"],
                     harvests=len(result["reductions"]),adds=len(result["countAddOrderIds"]))
            for field in fields:
                row[field]=result["metrics"][field]
                row[field+"OldCount"]=base["metrics"][field]
                row[field+"PriorIntegrated"]=reference["metrics"][field]
            if renewal_arm:
                combined=run.replay.read(run.series(case,"empirical-lsr-any"))
                for field in fields:
                    row[field+"WithoutRenewalRequirement"]=combined["metrics"][field]
                row["fullHarvestsToNative"]=sum(abs(fill["remainingPosition"]-fill["protectedOpening"])<1e-8
                                                for fill in result["reductions"])
                row["lossHarvests"]=sum(fill["incrementalNet"]<0 for fill in result["reductions"])
                row["harvestNetPnl"]=fsum(fill["incrementalNet"] for fill in result["reductions"])
            summaries.append(row)
            print(case["ticker"],rule,row["pnl"],flush=True)
    file=("master-lsr-loose-renewal-replays.csv" if renewal_arm==LOOSE_RENEWAL else
          "master-lsr-renewal-replays.csv" if renewal_arm else "empirical-lsr-matched-results.csv")
    run.write_csv(file,summaries)
    print(f"{len(summaries)} actual saved-forecast replays in {perf_counter()-started:.1f}s",flush=True)


def capital_audit():
    from app.python_models.quant_study_policy import principal_balances

    bundle=run.replay.read(run.INPUTS)
    winners=defaultdict(set)
    original_pnl=defaultdict(list)
    with (ANNUAL/"profit16-quantile-free-fitness"/"original-trades.csv").open(encoding="utf-8-sig") as source:
        for trade in DictReader(source):
            key=trade["ticker"],trade["bot"]
            original_pnl[key].append(float(trade["pnl"]))
            if trade["closed"]=="True" and trade["originalWinner"]=="True":
                winners[key].add(trade["entry"])
    outputs=[]
    for case in bundle["cases"]:
        ticker,bot=case["ticker"],case["bot"]
        if f"{ticker}/{bot}" not in CASES:
            continue
        original=fsum(original_pnl[ticker,bot])
        for arm in (run.BASE,REFERENCE,*("empirical-lsr-"+name for name in ARMS)):
            simulation=run.replay.read(run.series(case,arm))
            positions=[*simulation["positions"],*([simulation["openPosition"]] if simulation["openPosition"] else [])]
            fills=sorted({fill["id"]:fill for position in positions for fill in
                          (position["open"],*position["adds"],*position["closes"])}.values(),key=lambda fill:fill["id"])
            capital={}
            for fill,used,_ in principal_balances(fills,count_add_orders=set(simulation["countAddOrderIds"]),
                    reduction_orders={row["orderId"] for row in simulation.get("reductions",())}):
                capital[fill["session"]]=used
            daily=0.
            total=0.
            for row in simulation["equity"]:
                stamp=row["session"]
                daily=capital.get(stamp,daily)
                total+=daily
            prior=next(row["equity"] for row in reversed(simulation["equity"]) if row["session"]<"2026-08-01")
            later=simulation["equity"][-1]["equity"]-prior
            comparable=[trade for trade in simulation["positions"] if trade["open"]["session"] in winners[ticker,bot]]
            outputs.append(dict(ticker=ticker,bot=bot,arm=arm,receipt=simulation["id"],originalBotProfit=original,
                pnl=simulation["metrics"]["pnl"],latePnl=later,capitalCandles=total,
                profitPer100kCapitalCandle=100000*simulation["metrics"]["pnl"]/total if total else None,
                originalWinnersMatched=len(comparable),originalWinnersConverted=sum(trade["pnl"]<0 for trade in comparable)))
    run.write_csv("empirical-lsr-capital-audit.csv",outputs)


if __name__=="__main__":
    if "--capital-audit" in sys.argv:
        capital_audit()
    else:
        main(LOOSE_RENEWAL if "--loose-renewal-only" in sys.argv else RENEWAL if "--renewal-only" in sys.argv else None)
