# Entity: Trading
# Relationship: Runs only the missing ten-candle Kronos origins needed for the six selected entry decisions and retains each path for causal scoring.
import csv
import hashlib
import json
import os
import sys
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor

import psutil

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
sys.path.insert(0,str(HERE.parent/"matched"))
from run_matched import run, write


def prepare():
    source=ROOT/"outputs/reports/spreadsheets/Kronos-horizon-research-20261210/six-selected-native-episodes.csv"
    annual=ROOT/"outputs/forecast-workbench/confidence-trader-annual-2025-12-01-to-2026-11-30"
    with source.open(encoding="utf-8-sig") as stream:
        trades=list(csv.DictReader(stream))
    if len(trades)!=6 or len({(t["symbol"],t["bot"]) for t in trades})!=6:
        raise ValueError("Require two distinct selected native strategies per SPY, GLD and USO")
    inputs, origins, decisions = {}, {}, []
    for symbol in ("SPY","GLD","USO"):
        path=annual/"market"/f"{symbol}-daily.json"
        raw=path.read_bytes()
        inputs[symbol]=dict(market=str(path),marketSHA256=hashlib.sha256(raw).hexdigest())
        dates=[bar["session"] for bar in json.loads(raw)["rows"]]
        selected=[t for t in trades if t["symbol"]==symbol]
        if len(selected)!=2:
            raise ValueError(f"Expected exactly two selected trades in {symbol}")
        needed=set()
        for t in selected:
            cutoff=t["originCutoff"][:10]
            i=dates.index(cutoff)
            # Ten overlapping issue dates, plus causally resolved same-lead Fitness7 at the decision.
            needed.update(dates[i-16:i+1])
            decisions.append({**t,"targetSessions":dates[i+1:i+11],"requiredOrigins":dates[i-16:i+1]})
        origins[symbol]=sorted(needed)
    if sum(map(len,origins.values()))!=82:
        raise ValueError("Selected six entry dates or their calendars changed")
    plan=dict(authorizedHorizon=10, sourceTrades=str(source), marketInputs=inputs, origins=origins,
              decisions=decisions, decisionTimeWeights=True, freshOriginLimit=82,
              compatibleArchivedOrigins=0, historicalArchiveCheck="Annual, November, anniversary and preconflict study archives retain seven-step paths. Saved true ten-step daily workbench snapshots fall outside these origin windows or differ in input feed.",
              calendar="NYSE regular observed sessions, raw SIP OHLCV",scope="Entry cutoffs only; no forecast generated within a trade for retrospective entry evaluation")
    path=HERE/"preregistration.json"
    if path.exists() and json.loads(path.read_bytes())!=plan:
        raise ValueError("Pinned diagnostic inputs differ from existing study; preserve previous results")
    write(path,plan)
    return plan


def lane(cpu, jobs):
    psutil.Process().cpu_affinity([cpu])
    for sym,dates in jobs:
        run(10,cpu,plan_path=HERE/"preregistration.json",symbol=sym,dates=dates,
            output=HERE/"H10"/sym,checkpoint=HERE/f"progress-{sym}-CPU{cpu}.json")


if __name__=="__main__":
    psutil.Process().cpu_affinity([2,3])
    plan=prepare()
    ordered=[(s,d) for s in plan["origins"] for d in plan["origins"][s]]
    progress=HERE/"status.json"
    owner=dict(pid=os.getpid(),cpus=[2,3],status="running",expected=82,decisionCount=6,horizon=10)
    write(progress,owner)
    try:
        with ProcessPoolExecutor(max_workers=2) as pool:
            tasks=[]
            for slot,cpu in enumerate((2,3)):
                subset=ordered[slot::2]
                jobs=[(s,[day for sym,day in subset if sym==s]) for s in plan["origins"]]
                tasks.append(pool.submit(lane,cpu,jobs))
            for future in tasks:
                future.result()
        owner.update(status="completed",completed=82)
        write(progress,owner)
    except Exception as exc:
        write(progress,{**owner,"status":"incomplete","error":f"{type(exc).__name__}: {exc}"})
        raise
