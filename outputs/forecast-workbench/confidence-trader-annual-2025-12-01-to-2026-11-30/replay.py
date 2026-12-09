# Entity: Trading
# Relationship: Applies the original study replay and separate Volatility Count to November sessions.

import ast
from datetime import date, timedelta
import json
import sys
from collections import Counter, defaultdict, deque
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from math import fsum
from decimal import Decimal


def load_current(path):
    return json.loads(path.read_bytes())
import pandas as pd

from app.python_models.frogtrader_agreement import SCORING_VERSION, answer
from app.python_models.trade_count import action_thresholds, native_action_opportunities, qualified_trade_evidence, timestamp
from app.python_models.trading_trade_qualification import count_outcomes, qualification_plan
from app.python_models.trading_backtest import _run
from app.python_models.workbench_bots import BotSettings

scratch = Path(__file__).resolve().parent
p = Path(__file__).resolve().parent
market_dir = p / "market"
output = p
manifest = json.loads((p / "scope.json").read_text(encoding="utf-8"))
assert manifest["scoringVersion"] == SCORING_VERSION
data = {s:json.loads((market_dir / f"{s}-daily.json").read_text(encoding="utf8")) for s in manifest["symbols"]}
manifest["forecastOrigins"] = dict.fromkeys(manifest["symbols"], manifest["origins"])
assert {d for s in data.values() for d in [s["rows"][-1]["session"]]} == {manifest["scoredSessions"][-1]}
assert len(manifest["scoredSessions"]) == len(manifest["origins"])
manifest["fitnessPolicy"] = "normalized-exponential; 30 resolved results; half-life 15"

manifest["fundingPolicy"] = "Unleveraged stock buys: cash cap at actual fill price inclusive of fees."
manifest["economicInitialization"] = "Use all 60 compatible pre-evaluation forecast origins, and only position outcomes resolved by the first forward cutoff."
manifest["exitThresholdPolicy"] = "Completed native-position cash flows; first qualifying exit per position; no implicit threshold."
manifest["pyramidThresholdPolicy"] = "Additional lot at native liquidation; first supported add per position; no implicit threshold."
for criterion in manifest["fitSettings"].values():
    criterion.pop("latestShare", None)

def grade_by(outcome):
    return outcome["measurement"]["prediction"] == outcome["measurement"]["actual"]

def side_sign(value):
    return (value>0)-(value<0)

def retained_function(file, name, edits=None):
    path = scratch / file
    code = path.read_text(encoding="utf-8-sig")
    for key, value in (edits or {}).items():
        assert key in code, key
        code = code.replace(key,value)
    node = next(n for n in ast.parse(code).body if isinstance(n,ast.FunctionDef) and n.name==name)
    return compile(ast.Module(body=[node],type_ignores=[]),str(path),"exec")

# Use the existing accounting and chronological grading routines. Only the new files
# under this locked experiment are read as data.
exec(retained_function(".adaptive-count-replay.py","signal_stats",{
    "b['timestamp'][:10]":"b['session']",
    "p/f'{symbol}-{model}.jsonl'":"p/'forecasts'/f'{symbol}-{model}.jsonl'",
    "Latest-third historical study":"Locked pre-conflict Count study",
    "'forward':100":"'forward':len(manifest['scoredSessions'])",
    "'latestCorrectness','previousFitness',":"",
    "end=timestamp(market[selected[-1]+1]['availableAfter'])":"end=timestamp(market[selected[-1]+1]['availableAfter'])\n    selected=list(range(selected[0]-30,selected[0]))+selected",
    "if phase=='seed':seedset.append(receipt)":"if phase=='seed':\n                seedset.append(receipt)\n                forecasts[current].append(obs)",
    "for model,spec in plan['models'].items():":"for model in manifest['models']:\n        spec=plan['models'][model]",
}),globals())
fill_data = dict(deque=deque,label=lambda s:pd.Timestamp(s).tz_convert("America/New_York").date(),
    start=manifest["executionStart"], end=manifest["executionEndExclusive"])
exec(retained_function(".clean-confidence-bot-check.py","metric"),fill_data)

MODES = {"base":(False,False,False), "raw_adds":(False,False,True), "raw_adds_exits":(False,True,True),
         "volatility_adds":(False,False,True), "volatility_adds_exits":(False,True,True)}
SIDES = [(bot,"long") for bot in manifest["botRoster"]]
FROG = {key:value for key,value in manifest["frogExecution"].items()
        if key in ("capitalLimitPercent","baseAllocationPercent","fastExit","trendPyramids","quoteMaxAgeSeconds")}

quotes={}


def quote(inst,*,start,end):
    return quotes.get(f"{inst.symbol}/{start}/{end}",{}).get("quote")

def tape(inst,*,start,end,**kwargs):
    return {"trades":quotes.get(f"{inst.symbol}/{start}/{end}",{}).get("trades",{"status":"unavailable","rows":[]})}

def simulate(bot,symbol,from_session,until_session,**kwargs):
    with redirect_stdout(StringIO()):
        # LumiBot advances strictly past the supplied daily starting point.
        engine_start=(date.fromisoformat(from_session)-timedelta(days=1)).isoformat()
        result=_run(bot,[symbol],engine_start,until_session,
            manifest["startingCapital"],manifest["feeBps"],manifest["slippagePerShare"],
            market_rows={symbol:data[symbol]["rows"]},market_feed=manifest["feed"],**kwargs)
        assert min(row["session"] for row in result["decisions"])==from_session
        return result

def pyramid_lot_pnl(fills, decisions_by_order, closing_price):
    # FIFO allocates opening and close costs to the shares that were actually added.
    open_lots = deque()
    realized, unrealized = defaultdict(list), defaultdict(list)
    native_realized=[]
    native_unrealized=[]
    native_adjustment_realized=[]
    native_adjustment_unrealized=[]
    add_owners={}
    for fill in fills:
        sign = 1 if fill["side"] in ("buy", "buy_to_cover") else -1
        size, price = fill["quantity"],fill["price"]
        fee = (fill["tradeCost"] or 0)/size
        decision=decisions_by_order.get(fill["orderId"],{})
        if not open_lots or open_lots[0]["side"] == sign:
            add_path=decision.get('addPath')
            count_add=add_path=='count_target'
            owner=decision.get('countOwner','independent-day-trading') if count_add else 'native'
            is_native_count_adjustment=add_path=='native_count_adjustment'
            open_lots.append(dict(quantity=size,price=price,fee=fee,side=sign,
                                  countAdd=count_add,owner=owner,
                                  nativeOrderId=decision.get('parentNativeOrderId',fill['orderId']) if not count_add else None,
                                  nativeCountAdjustment=is_native_count_adjustment,
                                  add=fill["orderId"] if count_add else None))
            if count_add:add_owners[fill['orderId']]=owner
            continue
        while size>1e-8:
            if decision.get('action')=='COUNT_NATIVE_REDUCE':
                parent=decision.get('parentNativeOrderId')
                index=next((i for i,lot in enumerate(open_lots)
                    if not lot['countAdd'] and lot.get('nativeOrderId')==parent),None)
            elif decision.get('action') in ('REDUCE','REDUCE_SHORT','TACTICAL_REDUCE'):
                owner=decision.get('countOwner')
                index=next((i for i,lot in enumerate(open_lots) if lot['countAdd']
                    and (owner is None or lot.get('owner')==owner)),None)
            else:
                index=0
            if index is None: raise ValueError("Count reduction exceeds the recorded added inventory.")
            lot=open_lots[index]
            quantity=min(lot["quantity"],size)
            gross=quantity*(price-lot['price'])*lot['side']
            net=gross-quantity*(lot['fee']+fee)
            if lot["add"]:
                realized[lot["add"]].append(net)
            else:
                native_realized.append((gross,net))
                if decision.get('action')=='COUNT_NATIVE_REDUCE':
                    native_adjustment_realized.append(dict(orderId=fill['orderId'],
                        parentNativeOrderId=lot.get('nativeOrderId'),quantity=quantity,
                        gross=gross,net=net,kind='NATIVE_COUNT_REVERSE'))
                elif lot.get('nativeCountAdjustment'):
                    native_adjustment_realized.append(dict(orderId=lot.get('nativeOrderId'),
                        quantity=quantity,gross=gross,net=net,kind='NATIVE_COUNT_AMPLIFICATION'))
            size-=quantity
            lot["quantity"]-=quantity
            if lot["quantity"]<=1e-8:
                del open_lots[index]
    for lot in open_lots:
        if lot["add"]:
            unrealized[lot["add"]].append(lot["quantity"]*((closing_price-lot["price"])*lot["side"]-lot["fee"]))
        else:
            gross=lot['quantity']*(closing_price-lot['price'])*lot['side']
            net=gross-lot['quantity']*lot['fee']
            native_unrealized.append((gross,net))
            if lot.get('nativeCountAdjustment'):
                native_adjustment_unrealized.append(dict(orderId=lot.get('nativeOrderId'),
                    quantity=lot['quantity'],gross=gross,net=net,kind='NATIVE_COUNT_AMPLIFICATION'))
    per_add={key:fsum(realized[key]+unrealized[key]) for key in sorted(realized.keys()|unrealized.keys())}
    owner_net={'INDEPENDENT_DAY_TRADING':fsum(per_add.values())}
    total=list(per_add.values())
    native_net=fsum(net for _,net in native_realized)+fsum(net for _,net in native_unrealized)
    return dict(pyramidRealizedNet=fsum(v for amounts in realized.values() for v in amounts),
        pyramidUnrealizedMark=fsum(v for amounts in unrealized.values() for v in amounts),
        profitableAdds=sum(x>0 for x in total),unprofitableAdds=sum(x<0 for x in total),
        pyramidOwnerNet=owner_net,pyramidPerAdd=per_add,
        nativeRealizedGrossProfit=fsum(max(0.,gross) for gross,_ in native_realized),
        nativeRealizedGrossLoss=fsum(min(0.,gross) for gross,_ in native_realized),
        nativeRealizedNet=fsum(net for _,net in native_realized),
        nativeUnrealizedMark=fsum(net for _,net in native_unrealized),nativeNetWithMark=native_net,
        nativeCountAdjustmentRealizations=native_adjustment_realized,
        nativeCountAdjustmentMarks=native_adjustment_unrealized)

def stats(replay,rows,decisions):
    cost=fsum(z["tradeCost"] or 0 for z in replay["fills"])
    sign=lambda z:1 if z["side"] in ("buy","buy_to_cover") else -1
    held=fsum(sign(z)*z["quantity"] for z in replay["fills"])
    cash=manifest["startingCapital"]-cost-fsum(sign(z)*z["quantity"]*z["price"] for z in replay["fills"])
    # Independently mark the surviving position at the last permitted regular close.
    marking=rows[-1]["close"]
    equity=cash+held*marking
    metric=fill_data["metric"](replay)
    metric["endingEquity"]=equity
    metric["lumiBotReportedValue"]=replay["endingPortfolioValue"]
    metric["unrealizedMark"]=equity-manifest["startingCapital"]-metric["realizedNet"]
    metric["netReturnOnStartingEquity"]=(equity-manifest["startingCapital"])/manifest["startingCapital"]
    opened={z["orderId"] for z in metric["addsFilled"]}
    order_ids={r["orderId"]:r for r in decisions if r.get("orderId")}
    order_ids.update({r['intradayOrder']['orderId']:r['intradayOrder'] for r in decisions if r.get('intradayOrder')})
    order_ids.update({order['orderId']:order for row in decisions for order in row.get('intradayOrders',())
                      if order.get('orderId')})
    order_ids.update({order['orderId']:order for row in decisions for order in row.get('nativeCountAdjustmentOrders',())
                      if order.get('orderId')})
    entry_fill=[z for z in replay["fills"] if order_ids.get(z["orderId"],{}).get("action") in ("ENTER","SHORT")]
    costs_basis=fsum(f["quantity"]*f["price"] for f in replay["fills"]
         if order_ids.get(f["orderId"],{}).get("action") in ("ENTER","SHORT","ADD","ADD_SHORT"))
    metric["grossCommittedCapital"]=costs_basis
    metric["netReturnOnGrossCommittedCapital"]=(equity-manifest["startingCapital"])/costs_basis if costs_basis else None
    metric["finishedAtPrice"]=marking
    metric["submittedEntryRequests"]=sum(r.get("action") in ("ENTER","SHORT") for r in decisions)
    metric["filledEntryRequests"]=len({r["orderId"] for r in entry_fill})
    metric["entryFills"]=[dict(fill=f,baseInvestment=order_ids[f["orderId"]].get("baseInvestment"),
                             sizing=order_ids[f["orderId"]].get("entrySizing")) for f in entry_fill]
    metric["declinedCountEntries"]=sum(r.get("entrySizing",{}).get("status") in
               ("below_executable_quantity",) for r in decisions)
    metric.update(pyramid_lot_pnl(replay["fills"],order_ids,marking))
    metric["losingTrades"]=sum(trade["pnl"]<0 for trade in metric["completedTrades"])
    metric["profitableTrades"]=sum(trade["pnl"]>0 for trade in metric["completedTrades"])
    metric["pyramidFillCount"]=len(opened)
    metric["pyramidCapitalAdded"]=fsum(f["quantity"]*f["price"] for f in metric["addsFilled"])
    metric["filledCountExitOrders"]=len({f["orderId"] for f in replay["fills"]
        if order_ids.get(f["orderId"],{}).get("exitReason")=="count_requested_early_exit"})
    metric["pyramidFillOrders"]=[dict(fill=f,decision=order_ids.get(f["orderId"])) for f in metric["addsFilled"]]
    metric["orderStatuses"]=dict(Counter(r["orderStatus"] for r in decisions if r.get("orderStatus")))
    metric["holdingSessions"]=[sum(trade["open"]["session"]<=s<=trade["closes"][-1]["session"]
         for s in manifest["scoredSessions"]) for trade in metric["completedTrades"]]
    metric["orderEvents"]=replay["orders"]
    metric["sessionDecisions"]=decisions
    daily = defaultdict(list)
    for fill in replay["fills"]:
        daily[fill["session"]].append(fill)
    cash_at_close=peak=manifest["startingCapital"]
    position_at_close=0.0
    exposure_days=[]
    series=[]
    drawdown=0.0
    lowest_cash=manifest["startingCapital"]
    for candle in rows:
        if candle["session"] not in manifest["scoredSessions"]:
            continue
        for fill in daily[candle["session"]]:
            signed=sign(fill)*fill["quantity"]
            position_at_close+=signed
            cash_at_close-=signed*fill["price"]+(fill["tradeCost"] or 0)
        lowest_cash=min(lowest_cash,cash_at_close)
        current=cash_at_close+position_at_close*candle["close"]
        exposure=abs(position_at_close)*candle["close"]
        exposure_days.append(exposure)
        peak=max(peak,current)
        drawdown=min(drawdown,current/peak-1)
        series.append(dict(session=candle["session"],equity=current,exposure=exposure,drawdown=drawdown))
    metric["maxDrawdown"]=-drawdown
    metric["lowestCashAtClose"]=lowest_cash
    metric["averageClosingExposure"]=fsum(exposure_days)/len(exposure_days)
    metric["netReturnOnAverageClosingExposure"]=(equity-manifest["startingCapital"])/metric["averageClosingExposure"] if metric["averageClosingExposure"] else None
    metric["equitySeries"]=series
    metric["dataSources"]=replay["sources"]
    return metric

def differences(arm,base):
    delta={k:arm[k]-base[k] if type(arm[k]) in (int,float) and type(base[k]) in (int,float) else None
           for k in ("endingEquity","realizedNet","unrealizedMark","maxDrawdown","peakExposure",
                     "costsPaid","pyramidFillCount","filledEntryRequests","filledCountExitOrders")}
    original={t["open"]["session"]:t for t in [*base["completedTrades"],*([base["openTrade"]] if base["openTrade"] else [])]}
    current={t["open"]["session"]:t for t in [*arm["completedTrades"],*([arm["openTrade"]] if arm["openTrade"] else [])]}
    delta["matchedEntrySessions"]=len(set(original)&set(current))
    delta["baselineOnlyEntries"]=len(set(original)-set(current))
    delta["comparisonOnlyEntries"]=len(set(current)-set(original))
    delta["matchedExitTiming"]=[]
    direction=1 if arm["side"]=="long" else -1
    def fee_per_share(fill):
        return (fill["tradeCost"] or 0)/fill["quantity"]
    last_day=manifest["scoredSessions"][-1]
    exits={r.get("orderId") for r in arm["sessionDecisions"] if r.get("exitReason")=="count_requested_early_exit"}
    scaled=[]
    for at in sorted(set(original)&set(current)):
        a,b=current[at],original[at]
        if len(a["closes"])>1 or len(b["closes"])>1:
            continue
        exit_a=a["closes"][0] if a["closes"] else None
        exit_b=b["closes"][0] if b["closes"] else None
        mark_a=exit_a["price"] if exit_a else arm["finishedAtPrice"]
        mark_b=exit_b["price"] if exit_b else base["finishedAtPrice"]
        fee_a=fee_per_share(exit_a) if exit_a else 0
        fee_b=fee_per_share(exit_b) if exit_b else 0
        day_a=exit_a["session"] if exit_a else last_day
        day_b=exit_b["session"] if exit_b else last_day
        if arm["mode"]=="entry" and day_a==day_b and bool(exit_a)==bool(exit_b):
            unit_a=(mark_a-a["open"]["price"])*direction-fee_a-fee_per_share(a["open"])
            unit_b=(mark_b-b["open"]["price"])*direction-fee_b-fee_per_share(b["open"])
            scaled.append(unit_a*a["open"]["quantity"]-unit_b*b["open"]["quantity"])
        if not exit_a or exit_a["orderId"] not in exits or day_a>=day_b:
            continue
        diff=(mark_a-mark_b)*direction-fee_a+fee_b
        matched=min(a["open"]["quantity"],b["open"]["quantity"])
        delta["matchedExitTiming"].append(dict(entry=at,earlier=day_a,later=day_b,
            baselineEndpoint="exit" if exit_b else "final_mark",
            matchedOpeningShares=matched,matchedExitDifference=diff*matched,
            earlyExitDifferencePerShare=diff,case="avoided_loss" if diff>0 else "premature_exit" if diff<0 else "flat"))
    if arm["mode"]=="entry":
        delta.update(matchedEntrySizingPnl=fsum(scaled),matchedEntrySizingCases=len(scaled),
            entrySizingGain=fsum(max(0,v) for v in scaled),entrySizingCost=fsum(max(0,-v) for v in scaled))
    delta["lossAvoided"]=fsum(max(0,r["matchedExitDifference"]) for r in delta["matchedExitTiming"])
    delta["prematureExitCost"]=fsum(max(0,-r["matchedExitDifference"]) for r in delta["matchedExitTiming"])
    return delta

def study(symbol, baseline_only):
    rows=data[symbol]["rows"]
    fill_data["market"]=rows
    signals,models,checks,_ = ({},{},{},{}) if baseline_only else signal_stats(symbol)
    out=dict(comparisonVersion="anniversary-signed-bot-sizing-v1",symbol=symbol,scoredSessions=len(manifest["scoredSessions"]),checks=checks,
             models=models,counts={k.isoformat():v for k,v in signals.items()},bots={},thresholdTraining={},initialization={},fitnessPolicy=manifest["fitnessPolicy"])
    raw_index={r["session"]:i for i,r in enumerate(rows)}
    cut=timestamp(rows[raw_index[manifest["origins"][0]]]["availableAfter"])
    first_cal=raw_index[manifest["calibrationOrigins"][0]]
    first_training=first_cal-30
    assert first_training>=0
    assert all(v["fitFactor"] is None or v["resolved"]>=2 for group in signals.values() for v in group["votes"])
    risk={} if baseline_only else load_current(p/f"{symbol}-volatility-count-active-ledger.json")["rows"]
    volatility={timestamp(key):value["volatilityCount"] for key,value in risk.items()}
    def risk_at(cutoff):
        return volatility.get(timestamp(cutoff))
    for bot,side in SIDES:
        coefficient=1 if side=="long" else -1
        def count_at(at,action):
            r=signals.get(timestamp(at))
            return {} if not r else dict(directionalCount=coefficient*r["directionalCount"],
                investmentCount=coefficient*r["investmentCount"],countProjection=r["countProjection"],
                decisionScope="add" if action.startswith("ADD") else "position",participating=r["participating"])
        options=dict(settings=BotSettings())
        if bot in manifest["cashSizingStudyBots"]:
            options["base_allocation_percent"]=manifest["cashSizingStudyAllocation"]*100
        if bot=="frogtrader":
            options.update(paper_limit=dict(FROG,side=side),quote_reader=quote,tape_reader=tape)
        thresholds=manifest["thresholds"]
        training={}
        if not baseline_only:
            reference=simulate(bot,symbol,rows[first_training+1]["session"],manifest["executionEndExclusive"],
                count_at=count_at,count_thresholds=thresholds,**options)
            training=native_action_opportunities(reference,rows)
            out["thresholdTraining"][f"{bot}/{side}"]=training
            available={action:[r for r in values if timestamp(r["resolvedAt"])<=cut]
                       for action,values in training.items()}
            initial=action_thresholds(thresholds,available,cut.isoformat())
            assert initial==action_thresholds(thresholds,training,cut.isoformat())
            fit=[dict(component=vote["component"], fitFactor=vote["fitFactor"], resolved=vote["resolved"])
                 for vote in signals[cut]["votes"]]
            assert all(timestamp(grade["target"])<=cut for vote in signals[cut]["votes"] for grade in vote["evidenceIds"])
            out["initialization"][f"{bot}/{side}"]=dict(cutoff=cut.isoformat(),firstHistoricalSession=rows[first_training+1]["session"],
                priorMarketOrigins=60,availableCompletedOutcomes={action:len(items) for action,items in available.items()},
                distinctPositions={action:len({item["episode"] for item in items}) for action,items in available.items()},
                modelFits=fit, thresholds=initial)
        arms={}
        for key,(entry,exits,adds) in ({"base":MODES["base"]} if baseline_only else MODES).items():
            fixed=key in ("fixed_exit","fixed_complete")
            active_thresholds={**thresholds,"exit":{**thresholds["exit"],"mode":"manual","manual":-1.0}} if fixed else thresholds
            replay=simulate(bot,symbol,manifest["executionStart"],manifest["executionEndExclusive"],
                count_entries=entry,count_exits=exits,count_adds=adds,**options,
                volatility_pyramid_at=risk_at if key.startswith("volatility_") else None,
                **({"count_at":count_at,"count_thresholds":active_thresholds,"action_opportunities":training} if exits or adds
                   else {"count_at":count_at} if entry else {}))
            assert replay["brokerOrdersSubmitted"] is False
            cash=Decimal(str(manifest["startingCapital"]))
            lowest=cash
            for fill in replay["fills"]:
                amount=Decimal(str(fill["quantity"]))*Decimal(str(fill["price"]))
                cash+=(amount if fill["side"]=="sell" else -amount)-Decimal(str(fill["tradeCost"] or 0))
                lowest=min(lowest,cash)
            assert lowest>=Decimal("-0.00000001"),(symbol,bot,key,lowest)
            assert all(f["session"] in manifest["scoredSessions"] for f in replay["fills"])
            clock={r["session"]:timestamp(r["availableAfter"]) for r in rows[-len(manifest["scoredSessions"]):]}
            assert all(timestamp(f["timestamp"])<=clock[f["session"]] for f in replay["fills"])
            decisions=replay["decisions"]
            decisions_by_session={r["session"]:r for r in decisions}
            ordered=[decisions_by_session.get(s,dict(session=s,orderStatus="no_strategy_iteration"))
                     for s in manifest["scoredSessions"]]
            assert all(r.get("cutoff") for r in ordered),(symbol,bot,key)
            for row in ordered:
                if row.get("cutoff"):
                    count=count_at(row["cutoff"],"POSITION") if (key!="base") else {}
                    if count:row["sharedForecastCounts"]=count
            by_id={r["orderId"]:r for r in ordered if r.get("orderId")}
            assert all(timestamp(z["timestamp"])>timestamp(by_id[z["orderId"]]["cutoff"])
                       for z in replay["fills"] if z["orderId"] in by_id)
            if exits or adds:
                assert ordered[0]["countThresholds"]==action_thresholds(active_thresholds,available,cut.isoformat())
            for row in ordered:
                for action,rule in (row.get("countThresholds") or {}).items():
                    if rule["status"]=="calibrated":
                        assert rule["positions"]>=2
                if row.get("exitReason")=="count_requested_early_exit" and fixed:
                    assert row["countThresholds"]["exit"]["value"]==-1 and row["countExit"]["directionalCount"]<=-1
            summary=stats(replay,rows,ordered)
            summary.update(minimumVerifiedCash=float(lowest), fundingAdjustments=replay["fundingAdjustments"])
            assert all(row.get("action") not in ("ADD","ADD_SHORT")
                       for row in ordered if not adds and bot not in manifest["nativeAddOpportunityBots"])
            summary.update(bot=bot,side=side,mode=key,
                           settings=replay["botSettings"],brokerOrdersSubmitted=False)
            if key!="base":
                summary["differenceFromBase"]=differences(summary,arms["base"])
            arms[key]=summary
        out["bots"][f"{bot}/{side}"]=arms
        print(symbol,bot,side,list(arms),flush=True)
    filename=f"{symbol}-baseline.json" if baseline_only else f"{symbol}-{len(manifest['scoredSessions'])}-session-results.json"
    target=output/filename
    temp=target.with_suffix(".tmp")
    temp.write_text(json.dumps(out,default=str,allow_nan=False,indent=2)+"\n",encoding="utf-8")
    temp.replace(target)
    if not baseline_only:
        summary_owner={}
        exec(retained_function(".anniversary-finish.py","summary"),summary_owner)
        arms={bot:{mode:summary_owner["summary"](arm) for mode,arm in runs.items()} for bot,runs in out["bots"].items()}
        compact=output/f"{symbol}-five-mode-summary.json"
        temp=compact.with_suffix(".tmp")
        temp.write_text(json.dumps({"scope":manifest,"results":{symbol:{"bots":arms}},
            "brokerOrdersSubmitted":False},indent=2,allow_nan=False)+"\n",encoding="utf-8")
        temp.replace(compact)
    print("Saved",target,flush=True)

if __name__=="__main__":
    study(sys.argv[1],"--baseline-only" in sys.argv[2:])
