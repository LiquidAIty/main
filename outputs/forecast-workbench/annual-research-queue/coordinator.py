# Entity: Trading
# Relationship: Runs the approved volume-ordered research window one ticker at a time and publishes measured forecast, native optimization and Pareto evidence with resumable checkpoints.
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import traceback
import zipfile
from datetime import date
from pathlib import Path

import psutil

from research_inputs import FIRST, LAST, HERE, REPO, now, prepare_registry, read, supply_market, write

PEERS = ("SPY", "AAPL", "JPM", "XOM", "JNJ", "RDW")
LIBRARIES = ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "NUMEXPR_NUM_THREADS",
             "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "TORCH_NUM_THREADS", "RAYON_NUM_THREADS")


def lock_run(directory):
    import msvcrt
    directory.mkdir(parents=True, exist_ok=True)
    lease = (directory / "queue.lock").open("a+b")
    if not lease.tell():
        lease.write(b"0")
        lease.flush()
    lease.seek(0)
    try:
        msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        lease.close()
        raise SystemExit("The research queue already has an active coordinator.")
    return lease


def read_if(path):
    return read(path) if path.is_file() else {}


def process_for(command):
    # An ungracefully stopped coordinator may leave a worker alive. Reattach only to its exact invocation.
    for process in psutil.process_iter(["pid", "cmdline", "create_time"]):
        try:
            args = process.info["cmdline"] or []
            if len(args) >= len(command) and args[-len(command)+1:] == command[1:] and process.is_running():
                return process
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def stage_snapshot(folder, stage):
    if stage == "forecasts":
        status = read_if(folder/"receipt.json") or read_if(folder/"progress.json")
        models = sorted((folder/"models").glob("*.json"))
        items = [read(p) for p in models]
        return {**{k:v for k,v in status.items() if k not in ("results","sessions","models","failures","counts")},
                "modelCheckpoints":len(items), "generated":sum(i.get("generated",0) for i in items),
                "savedTargetSessions":status.get("scoredSessions"),
                "reusedRaw":sum(i.get("reused",0) for i in items),
                "modelsComplete":sum(i.get("state")=="complete" for i in items)}
    state = read_if(folder/"summary.json")
    return {k:state[k] for k in ("status","total","completed","reused","executed","failed","elapsedSeconds",
                                "totalConfigurations","completedConfigurations","strategyCount") if k in state}


def child_stage(args, folder, stage, record, save):
    folder.mkdir(parents=True, exist_ok=True)
    prior = record.get(stage,{})
    if prior.get("state")=="completed" and (folder/("receipt.json" if stage=="forecasts" else "summary.json")).exists():
        return True
    stdout_path, stderr_path = folder/"run.stdout.log", folder/"run.stderr.log"
    command = [sys.executable, "-u", str(HERE / ("forecast_worker.py" if stage=="forecasts" else "native_worker.py")), *args]
    existing = process_for(command)
    with stdout_path.open("ab") as out, stderr_path.open("ab") as err:
        launched = None
        if existing is None:
            launched = subprocess.Popen(command, cwd=REPO, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
                                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            pid = launched.pid
        else:
            pid = existing.pid
        record[stage]=dict(state="running",pid=pid,start=now(),output=str(folder),command=command)
        while True:
            record[stage]["progress"]=stage_snapshot(folder,stage)
            save()
            if launched:
                try:
                    exit_code=launched.wait(timeout=12)
                    break
                except subprocess.TimeoutExpired:
                    continue
            try:
                exit_code=existing.wait(timeout=12)
                break
            except psutil.TimeoutExpired:
                continue
    progress=stage_snapshot(folder,stage)
    output=folder/("receipt.json" if stage=="forecasts" else "summary.json")
    receipt=read_if(output)
    ok=exit_code in (0,None) and receipt.get("status") in ("complete","completed")
    if stage=="native":
        ok=ok and (folder/"pareto.json").is_file()
    record[stage].update(state="completed" if ok else "incomplete",exitCode=exit_code,
                         finishedAt=now(),receipt=str(output),progress=progress)
    if not ok:
        with stderr_path.open("rb") as stream:
            stream.seek(max(0,stderr_path.stat().st_size-3200))
            record[stage]["error"]=stream.read().decode("utf8","replace").strip() or (
                f"Worker exit={exit_code}, receipt status={receipt.get('status')}; inspect component checkpoints")
    save()
    return ok


def publish(directory, record, market):
    destination=directory/"research.zip"
    temp=destination.with_suffix(".zip.partial")
    with zipfile.ZipFile(temp,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as archive:
        archive.write(market,"market.json")
        for sub in ("forecasts","native"):
            for path in (directory/sub).rglob("*"):
                if path.is_file() and not path.name.endswith((".tmp",".log")):
                    archive.write(path,path.relative_to(directory))
    os.replace(temp,destination)
    write(directory/"package.json",dict(symbol=record["symbol"],scoreStart=FIRST,scoreEnd=record["scoreEnd"],
          status="completed",publishedAt=now(),market=str(market),forecasts=record["forecasts"]["receipt"],
          native=record["native"]["receipt"],pareto=str(directory/"native"/"pareto.json"),archive=str(destination)))
    return str(destination)


def run(end):
    if not FIRST<=end<=date.today().isoformat():
        raise ValueError(f"Require a completed historical end on or after {FIRST}")
    directory=HERE/f"recent-{FIRST}_to_{end}"
    lease=lock_run(directory)
    try:
        return run_locked(end,directory)
    finally:
        lease.close()


def run_locked(end,directory):
    self=psutil.Process()
    allowed=sorted(self.cpu_affinity())
    assigned=allowed[:min(4,max(1,len(allowed)//3))] if len(allowed)>4 else allowed
    self.cpu_affinity(assigned)
    os.environ.update({key:"1" for key in LIBRARIES})
    os.environ.update(OMP_MAX_ACTIVE_LEVELS="1",TOKENIZERS_PARALLELISM="false",
                      CUDA_VISIBLE_DEVICES="-1",PYTHONUNBUFFERED="1")
    path=directory/"manifest.json"
    previous=read_if(path)
    summary=dict(status="ranking",pid=os.getpid(),startedAt=previous.get("startedAt",now()),resumedAt=now(),
                 scoreStart=FIRST,scoreEnd=end,root=str(directory),currentTicker=None,tickers=previous.get("tickers",[]),
                 cpu=dict(available=allowed,assigned=self.cpu_affinity(),numericalThreads=1,
                          availableMemoryAtStart=psutil.virtual_memory().available))
    def save():
        summary.update(updatedAt=now(),completedTickers=sum(r['status']=='completed' for r in summary['tickers']),
                       unresolvedTickers=sum(r['status'] in ('unsupported','unverified','incomplete','failed') for r in summary['tickers']),
                       remainingTickers=sum(r['status'] in ('pending','running') for r in summary['tickers']))
        write(path,summary)
    save()
    universe=read_if(directory/"universe.json") or prepare_registry(directory,end)
    prior={r["symbol"]:r for r in previous.get("tickers",[])}
    records=[]
    for rank,item in enumerate(universe["tickers"],1):
        baseline=dict(symbol=item['symbol'],name=item['name'],rank=rank,scoreEnd=end,
                      meanDailyShares=item['meanDailyShares'],averageDailyDollarVolume=item['averageDailyDollarVolume'],
                      status="pending" if item['status']=='eligible' else item['status'])
        if item.get('reason'):
            baseline['reason']=item['reason']
        baseline.update(prior.get(item['symbol'],{}))
        if baseline['status']=="completed" and not Path(baseline.get('package','')).is_file():
            baseline['status']="pending"
        records.append(baseline)
    summary.update(tickers=records,totalTickers=len(records),universe=str(directory/"universe.json"),
                   status="preparing pooled market inputs",rankingSessions=universe["rankingSessions"])
    save()
    peers={}
    for symbol in PEERS:
        def progress(detail, sym=symbol):
            summary.update(marketProgress={"symbol":sym,**detail})
            save()
        try:
            peers[symbol]=supply_market(dict(symbol=symbol),directory/"market"/symbol,progress,end)
        except Exception as error:
            summary.setdefault("peerInputFailures",{})[symbol]=f"{type(error).__name__}: {error}"
            save()
    for record in records:
        if record["status"] in ("unsupported","unverified","completed"):
            continue
        symbol=record["symbol"]
        ticker_dir=directory/"tickers"/symbol
        summary.update(status="running",currentTicker=symbol,marketProgress={})
        record.update(status="running",startedAt=now())
        started=time.monotonic()
        save()
        try:
            def progress(detail):
                record["marketProgress"]=detail
                save()
            market=supply_market(record,directory/"market"/symbol,progress,end)
            record["market"]=str(market)
            ram=psutil.virtual_memory().available/(1024**3)
            forecast_workers=min(len(assigned),2 if ram>=7.5 else 1)
            native_workers=min(len(assigned),max(1,int((ram-2)//1.4)))
            common=["--symbol",symbol,"--market-data",str(market),"--start",FIRST,"--end",end]
            forecast_args=common+["--output",str(ticker_dir/"forecasts"),"--workers",str(forecast_workers)]
            for sym in PEERS:
                peer=peers.get(sym,directory/"market"/sym/"market.json")
                if peer.exists():
                    forecast_args+=["--peer-market",sym+"="+str(peer)]
            forecast_ok=child_stage(forecast_args,ticker_dir/"forecasts","forecasts",record,save)
            native_ok=child_stage(common+["--output",str(ticker_dir/"native"),"--workers",str(native_workers)],
                                  ticker_dir/"native","native",record,save)
            if forecast_ok and native_ok:
                record["package"]=publish(ticker_dir,record,market)
                record["status"]="completed"
            else:
                record["status"]="incomplete"
        except Exception:
            record.update(status="failed",failure=traceback.format_exc())
        record.update(elapsedSeconds=round(time.monotonic()-started,1),finishedAt=now())
        save()
    summary.update(status="finished" if all(v["status"]=="completed" for v in records) else "finished with unresolved items",
                   currentTicker=None,finishedAt=now())
    save()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--end",default=LAST)
    run(parser.parse_args().end)
