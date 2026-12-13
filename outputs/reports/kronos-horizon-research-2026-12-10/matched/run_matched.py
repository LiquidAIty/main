# Entity: Trading
# Relationship: Generates the preregistered SPY ten- versus forty-five-candle diagnostic paths on identical saved histories using the existing pinned Kronos predictor.
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
from time import perf_counter

import psutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def write(path, obj, compressed=False):
    raw = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_bytes(gzip.compress(raw, compresslevel=1) if compressed else raw)
    os.replace(temporary, path)


def run(horizon, cpu, *, plan_path=None, symbol="SPY", dates=None, output=None, checkpoint=None):
    psutil.Process().cpu_affinity([cpu])
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS",
                "TORCH_NUM_THREADS", "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[key]="1"
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    sys.path.insert(0,str(ROOT/"apps/python-models"))
    from datetime import datetime, timezone
    import pandas as pd
    import torch
    from app.python_models.forecast_components import COMPONENTS, forecast_recipe
    from app.python_models.forecast_workbench import project_kronos_count
    from app.python_models.trading_forecast import _predict_history, price_forecast_defaults

    torch.set_num_threads(1)
    if torch.get_num_interop_threads()!=1:
        torch.set_num_interop_threads(1)
    plan = json.loads((plan_path or HERE/"preregistration.json").read_bytes())
    market_input = plan["marketInputs"][symbol] if "marketInputs" in plan else plan
    market = Path(market_input["market"]).read_bytes()
    if hashlib.sha256(market).hexdigest() != market_input["marketSHA256"]:
        raise ValueError("Pinned SPY data changed")
    bars = json.loads(market)["rows"]
    origins = {row["session"]:idx for idx,row in enumerate(bars)}
    config = price_forecast_defaults("1Day")
    recipe = forecast_recipe(COMPONENTS["kronos-mini.ohlc"], "1Day")
    out = output or HERE/f"H{horizon}"
    out.mkdir(parents=True,exist_ok=True)
    dates = dates if dates is not None else plan[f"h{horizon}Origins"]
    check = checkpoint or HERE/f"progress-H{horizon}.json"
    progress = dict(pid=os.getpid(),cpu=cpu,threads=1,horizon=horizon,expected=len(dates),completed=0,
                    generatedNow=0,verifiedFromThisStudy=0,startedAt=datetime.now(timezone.utc).isoformat(),
                    originalAnnualIssuancesReused=0,remaining=list(dates),status="running")
    write(check,progress)
    for day in dates:
        i = origins[day]
        history = bars[i+1-config["history_limit"]:i+1]
        target_rows = bars[i+1:i+1+horizon]
        if len(history)!=config["history_limit"] or len(target_rows)!=horizon:
            raise ValueError(f"Unavailable historical origin or resolved target window: {day}")
        path = out/f"{day}.json.gz"
        times = [row["timestamp"] for row in target_rows]
        if path.exists():
            prior = json.loads(gzip.decompress(path.read_bytes()))
            if prior["modelRecipe"]!=recipe or prior["horizon"]!=horizon or prior["symbol"]!=symbol or (
                prior["cutoff"],[t["timestamp"] for t in prior["targets"]])!=(history[-1]["availableAfter"],times):
                raise ValueError(f"Incompatible existing receipt: {path}")
            progress["verifiedFromThisStudy"]+=1
        else:
            # Only scheduled timestamps are supplied to inference. All actual subsequent prices remain with evaluation.
            start=perf_counter()
            prediction=_predict_history(history,pd.Series(pd.to_datetime(times,utc=True)),"mini",
                             config["sample_count"],443,temperature=config["temperature"],top_p=config["top_p"],top_k=0)
            elapsed=perf_counter()-start
            if len(prediction["points"])!=horizon or prediction["returnedSampleCount"]!=config["sample_count"]:
                raise ValueError(f"Unexpected native output dimensions {day}/{horizon}")
            native={"candles":prediction}
            project_kronos_count(native,times,[r["availableAfter"] for r in target_rows],history[-1]["close"])
            targets=[{**pt,"timestamp":target["timestamp"],"session":target["session"],"countClose":count["close"],
                      "validSamples":count["validSamples"]} for pt,target,count in
                     zip(prediction["points"],target_rows,native["countPath"],strict=True)]
            packet=dict(symbol=symbol,horizon=horizon,originSession=day,cutoff=history[-1]["availableAfter"],
                        historyStart=history[0]["session"],source="new matched historical-cutoff reconstruction",
                        marketSHA256=market_input["marketSHA256"],modelRecipe=recipe,seconds=elapsed,
                        generatedAt=datetime.now(timezone.utc).isoformat(),targetPriceFactsPassedToModel=False,
                        targets=targets,meanValidity=[pt["valid"] for pt in prediction["points"]],
                        samplePaths=prediction["samplePaths"])
            write(path,packet,compressed=True)
            progress["generatedNow"]+=1
        progress["completed"]+=1
        progress["remaining"].remove(day)
        progress["lastOrigin"]=day
        progress["updatedAt"]=datetime.now(timezone.utc).isoformat()
        write(check,progress)
    progress["status"]="completed"
    write(check,progress)
    print(horizon,progress["completed"],flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--horizon",type=int,choices=(10,45),required=True)
    parser.add_argument("--cpu",type=int,choices=(0,1,2,3),required=True)
    args=parser.parse_args()
    run(args.horizon,args.cpu)
