# Entity: Trading
# Relationship: Retains the original study summary used by the November replay.

import json
import subprocess
import sys
from pathlib import Path
import time

root=Path("outputs/forecast-workbench/anniversary-count-study")
scope=json.loads((root/"scope.json").read_text(encoding="utf-8"))
replay=Path(__file__).with_name(".anniversary-replay.py")
auditor=Path(__file__).with_name(".anniversary-audit.py")
symbols=scope["symbols"]
pending=set(symbols)
running={}
def complete(symbol):
    for model in scope["models"]:
        file=root/"forecasts"/f"{symbol}-{model}.jsonl"
        count=60+len(scope["scoredSessions"])+(6 if model=="kronos-mini.ohlc" else 0)
        if not file.is_file() or file.read_bytes().count(b"\n") != count:
            return False
    return (root/f"{symbol}-baseline.json").exists()

while pending or running:
    if (root/"stop-workers").exists():
        raise SystemExit("Stopped at the study owner's instruction.")
    for symbol in symbols:
        if symbol not in pending or not complete(symbol):
            continue
        subprocess.run([sys.executable,str(auditor),symbol],check=True)
        print(symbol,"saved forecasts verified; starting the four Count comparisons.",flush=True)
        running[symbol]=subprocess.Popen([sys.executable,str(replay),symbol])
        pending.remove(symbol)
    for symbol,worker in list(running.items()):
        status=worker.poll()
        if status is None:
            continue
        if status:
            raise RuntimeError(f"{symbol} failed with exit code {status}")
        del running[symbol]
    if pending or running:
        time.sleep(35)

def summary(v):
    fields=("side","realizedNet","unrealizedMark","endingEquity","costsPaid","maxDrawdown","peakExposure",
            "grossCommittedCapital","averageClosingExposure","netReturnOnStartingEquity",
            "netReturnOnGrossCommittedCapital","netReturnOnAverageClosingExposure","tradeCount",
            "submittedEntryRequests","filledEntryRequests","declinedCountEntries","filledCountExitOrders",
            "pyramidFillCount","pyramidCapitalAdded","pyramidRealizedNet","pyramidUnrealizedMark","profitableAdds","unprofitableAdds","allFills","losingTrades","profitableTrades","differenceFromBase","orderStatuses")
    return {k:v[k] for k in fields if k in v}

results={}
checks={}
for symbol in symbols:
    file=root/f"{symbol}-61-session-results.json"
    body=json.loads(file.read_text())
    results[symbol]={"evidence":file.name,"bots":{
        bot:{mode:summary(arm) for mode,arm in arms.items()} for bot,arms in body["bots"].items()}}
    checks[symbol]=body["checks"]
    assert len(results[symbol]["bots"])==len(scope["botRoster"])
    assert all(len(arms)==5 for arms in results[symbol]["bots"].values())
final=root/"61-session-five-mode-summary.json"
final.write_text(json.dumps({"scope":scope,"checks":checks,"results":results,"brokerOrdersSubmitted":False},
    indent=2,allow_nan=False)+"\n",encoding="utf-8")
print("Completed 150 trading comparisons. Summary saved to",final,flush=True)
