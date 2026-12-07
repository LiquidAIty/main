# Entity: Trading
# Relationship: Compares the new structural LSR levels against the frozen integrated Count replay on matched accounts.

from concurrent.futures import ProcessPoolExecutor
from csv import DictReader
from time import perf_counter

import dynamic_policy as policy
import run
from attribution_replays import CASES, REFERENCE

ARM="lsr-structural-30h-30d-8w-full-harvest"


def replay(index):
    run.configure((REFERENCE,))
    bundle=run.replay.WORKER_INPUTS
    case=bundle["cases"][index]
    ticker=case["ticker"]
    path=run.series(case,ARM)
    if path.exists():
        return run.replay.read(path)
    by_issue={}
    with (run.HERE/"structural-lsr-events.csv").open(newline="",encoding="utf8") as stream:
        for row in DictReader(stream):
            if row["ticker"]==ticker and row["arm"]=="F 61.8%":
                by_issue.setdefault(row["origin"],{})[row["side"]]=row
    count=bundle["profiles"][ticker]["count"]
    count[ARM]=count[run.BASE]
    bundle["fitnessWindows"][ARM]=7
    signals=run.WORKER["dynamic"][ticker]
    qualified=0
    for issue,original in signals.items():
        bands=dict(support=None,resistance=None)
        atr=original["atr"]
        for side,row in by_issue.get(issue,{}).items():
            atr=float(row["atr"])
            if row["near"] and row["far"]:
                low,high=sorted((float(row["near"]),float(row["far"])))
                bands[side]=dict(low=low,high=high,anchor=float(row["near"]),basis="Structural liquidity 61.8%")
        qualified+=bands["resistance"] is not None
        error=original["consensusError"]
        signals[issue]={**original,"band":bands,"atr":atr,
                        "consensusError":error*original["atr"]/atr if error is not None and atr>0 else None}
    policy.DYNAMIC_ARMS=(*policy.DYNAMIC_ARMS,ARM)
    policy.HARVESTS=(*policy.HARVESTS,ARM)
    policy.INTEGRATED=ARM
    result=run.run_arm((index,ARM),persist=False)
    result["qualifiedResistanceOrigins"]=qualified
    run.replay.write(path,result)
    return result


def main():
    started=perf_counter()
    bundle=run.replay.read(run.INPUTS)
    picked=[(i,case) for i,case in enumerate(bundle["cases"]) if f"{case['ticker']}/{case['bot']}" in CASES]
    assert len(picked)==len(CASES)
    rows=[]
    with ProcessPoolExecutor(max_workers=len(picked)) as pool:
        for (_,case),new in zip(picked,pool.map(replay,(i for i,_ in picked)),strict=True):
            control=run.replay.read(run.series(case,REFERENCE))
            fields=("pnl","dollar_drawdown","peak_commitment")
            row=dict(ticker=case["ticker"],bot=case["bot"],receipt=new["id"],controlReceipt=control["id"],
                     qualifiedResistanceOrigins=new["qualifiedResistanceOrigins"],reductionFills=len(new["reductions"]),
                     countAdds=len(new["countAddOrderIds"]))
            for field in fields:
                row[field]=new["metrics"][field]
                row[field+"Control"]=control["metrics"][field]
                row[field+"Delta"]=row[field]-row[field+"Control"]
            rows.append(row)
            print(row,flush=True)
    run.write_csv(f"{ARM}-matched-results.csv",rows)
    print(f"{len(rows)} matched account replays in {perf_counter()-started:.1f}s",flush=True)


if __name__=="__main__":
    main()
