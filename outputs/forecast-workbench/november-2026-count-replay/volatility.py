# Entity: Trading
# Relationship: Grades freshly issued November variance forecasts with the original Volatility Count mathematics.

"""Reconstruct active variance forecasts from historical prefixes and grade resolved risk."""
from concurrent.futures import ProcessPoolExecutor
from datetime import date,timedelta
from math import isfinite,log
from pathlib import Path
import json
import sys
import pandas as pd
import pandas_market_calendars as calendars

from app.python_models.forecast_components import COMPONENTS
from app.python_models.forecast_features import loss
from app.python_models import forecast_workbench
from app.python_models.forecast_workbench import run_component
from app.python_models.frogtrader_agreement import SCORING_VERSION,measured_fit
from app.python_models.trade_count import timestamp
from app.python_models.volatility_count import ACTIVE_VOLATILITY_MODELS,CLOSE_BASED_VOLATILITY_MODELS,volatility_ensemble_count,volatility_vote

scratch=Path(__file__).resolve().parent
study=scratch
read=lambda path:json.loads(path.read_bytes())
def market(symbol,include_har=False):
    models=(*CLOSE_BASED_VOLATILITY_MODELS,"har_rv.variance") if include_har else ACTIVE_VOLATILITY_MODELS

    scope=read(study/"scope.json")
    market=read(study/"market"/f"{symbol}-daily.json")
    bars=market["rows"]
    closes={str(day.date()):stamp for day,stamp in calendars.get_calendar("NYSE").schedule(
        start_date=bars[0]["session"],end_date=bars[-1]["session"])["market_close"].items()}
    # Cache the exact exchange calendar across all six model calls at each cutoff.
    from app.python_models.trading_forecast import _bar_windows,_timestamp
    grid=_bar_windows(_timestamp(bars[0]["timestamp"]),_timestamp(bars[-1]["timestamp"])+timedelta(days=8),"1Day")
    forecast_workbench._future_timestamps=lambda origin,tf,h: pd.Series(
        [label for label,_ in grid if label>_timestamp(origin)][:h])
    zone="America/New_York"
    forecast_workbench._bar_windows=lambda start,end,tf: [item for item in grid
        if start.tz_convert(zone).date()<=item[0].tz_convert(zone).date()<=end.tz_convert(zone).date()]
    cached={model:{timestamp(row["studyIssue"]):row for row in map(json.loads,
        (study/"forecasts"/f"{symbol}-{model}.jsonl").read_text(encoding="utf8").splitlines())} for model in models}
    requested=set(cached[models[0]])
    observed_rv=read(scratch/"volatility-count-har-rv-source.json")[symbol]["realizedVariance"] if include_har else {}
    if include_har and symbol=="SPY":
        archived=read(scratch/"spy-2025-alpaca-har-rv-observations.json")
        observed_rv={**archived,**observed_rv}
    votes_by_cutoff={}
    receipts={model:[] for model in models}
    full_returns=[0]+[log(new["close"]/old["close"]) for old,new in zip(bars,bars[1:])]
    slots=list(range(len(bars)))
    for idx,bar in enumerate(bars[:-1]):
        cutoff=bar["availableAfter"]
        if timestamp(cutoff) not in requested:
            continue
        outcome=bars[idx+1]
        past=bars[:idx+1]
        since=(date.fromisoformat(bar["session"])-timedelta(days=112)).isoformat()
        eligible_rv={day:value for day,value in observed_rv.items() if since<=day<=bar["session"]}
        snapshot={"series":{symbol:{"rows":past,"slot":slots[:idx+1]}},"realizedVariance":eligible_rv}
        evidence={}
        for model in models:
            result=cached[model][timestamp(cutoff)]
            if result["status"]!="complete":
                evidence[model]=dict(status=result["status"],reason=result.get("reason"))
                continue
            assert timestamp(result["cutoff"])==timestamp(cutoff)
            assert timestamp(result["targets"][0])==timestamp(outcome["timestamp"])
            # The general Alpaca daily provider allows extended prints. This
            # frozen source has only regular-session observations.
            assert closes[outcome["session"]]==timestamp(outcome["availableAfter"])
            assert timestamp(result["targetAvailability"][0])>=timestamp(outcome["availableAfter"])
            detail=result["native"]["detail"]
            forecast=detail["stepVariance"][0]
            if not isfinite(forecast) or forecast<0:
                evidence[model]=dict(status="error",reason="Native variance is not finite and nonnegative")
                continue
            if model=="har_rv.variance":
                recent=[observed_rv[item["session"]] for item in bars[idx-39:idx+1]]
                actual=observed_rv.get(outcome["session"])
                target="intraday_realized_variance"
            else:
                mean=detail.get("meanPercentReturn",0)/100
                recent=[(move-mean)**2 for move in full_returns[idx-39:idx+1]]
                actual=(full_returns[idx+1]-mean)**2
                target="demeaned_squared_log_return" if model=="garch.variance" else "squared_log_return"
            projected=volatility_vote(recent,forecast)
            truth=volatility_vote(recent,actual) if actual is not None else None
            persistence=volatility_vote(recent,projected["referenceVariance"])
            criterion=dict(scoringVersion=SCORING_VERSION,component=model,symbol=symbol,frame="1Day",horizon=1,
                           fitWindow=30,fitHalfLife=15,target=target,comparison="rolling20.native_variance.v1")
            fit=measured_fit({"criterion":criterion},receipts[model],criterion,as_of=cutoff)
            identity=f"{symbol}/{model}/{cutoff}"
            evidence[model]=dict(status="complete",forecast=forecast,realized=actual,forecastVote=projected["vote"],
                realizedVote=truth["vote"] if truth else None,referenceVote=persistence["vote"],
                forecastRisk=projected,realizedRisk=truth,fit=fit,modelRecipe=result["modelRecipe"],
                qlike=loss("variance",forecast,actual,1) if actual is not None else None,
                persistenceQlike=loss("variance",projected["referenceVariance"],actual,1) if actual is not None else None,
                target=target,forecastId=identity,plannedResolution=outcome["availableAfter"],
                nominalProviderAvailability=result["targetAvailability"][0],
                reconstructionTime=result["issuedAt"],fitCriterion=criterion,modelDetails=detail)
            if truth:
                resolved_at=outcome["availableAfter"]
                assert timestamp(cutoff)<timestamp(resolved_at)
                receipts[model].append(dict(forecastId=identity,symbol=symbol,component=model,cutoff=cutoff,issuedAt=cutoff,
                    scoringVersion=SCORING_VERSION,outcomes=[dict(criterion=criterion,measurement=dict(
                        scoringVersion=SCORING_VERSION,through=resolved_at,prediction=projected["vote"],actual=truth["vote"]))]))
        count=volatility_ensemble_count(evidence,model_ids=models)
        votes_by_cutoff[cutoff]=dict(volatilityCount=count,volatilityMultiplier=1+count if count is not None else 1,
                                    models=evidence,asOf=cutoff,target=outcome["session"])
        if len(votes_by_cutoff)%30==0:
            print(symbol,len(votes_by_cutoff),"reconstructed cutoffs",flush=True)
    assert len(votes_by_cutoff)==len(requested)
    label="har-research" if include_har else "active"
    path=scratch/f"{symbol}-volatility-count-{label}-ledger.json"
    path.write_text(json.dumps(dict(symbol=symbol,provenance=market["provenance"],countModels=models,
            realizedIntradayDays=len(observed_rv),kind="reconstructed at historical cutoff",rows=votes_by_cutoff),
            indent=2,allow_nan=False),encoding="utf-8")
    print(symbol,"complete",len(votes_by_cutoff),"cutoffs,",len(observed_rv),"realized intraday sessions",flush=True)
    return symbol


if __name__=="__main__":
    assert all(COMPONENTS[model].task=="variance" for model in ACTIVE_VOLATILITY_MODELS)
    include_har="--historical-har" in sys.argv
    with ProcessPoolExecutor(max_workers=3) as executor:
        assert len(list(executor.map(market,("SPY","GLD","USO"),(include_har,)*3)))==3
