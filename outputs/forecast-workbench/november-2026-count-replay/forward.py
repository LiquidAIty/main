# Entity: Trading
# Relationship: Issues one December forward forecast batch from saved November fitness, without orders or historical forecast regeneration.

from concurrent.futures import ThreadPoolExecutor
from math import log

from run import DATA, EASTERN, KRONOS, REMOTES, STUDY, init_worker, persist, read
import run
from pandas import Timestamp
from pandas_market_calendars import get_calendar

from app.python_models.forecast_components import COMPONENTS
from app.python_models.forecast_workbench import required_symbols,run_component
from app.python_models.trade_count import qualified_trade_evidence
from app.python_models.trading_forecast import _timestamp
from app.python_models.volatility_count import volatility_ensemble_count,volatility_vote


def primary_forecast(ticker,model,anchor,target):
    history=DATA[ticker]
    end=len(history)
    is_volatility=model in run.SCOPE['volatilityModels']
    start=0 if is_volatility else end-640
    keys=required_symbols(COMPONENTS[model],ticker)
    frozen={s:{'rows':DATA[s][start:end],'slot':list(range(start,end))} for s in keys}
    result=run_component(ticker,'1Day',1,model,'current',anchor,decision_cutoff=anchor,
        frozen_market={'series':frozen},count_path_horizon=7 if model==KRONOS else None)
    if result['status']=='complete':
        assert _timestamp(result['cutoff'])==_timestamp(anchor)
        assert str(_timestamp(result['targets'][0]).tz_convert(EASTERN).date())==target
        assert not result.get('actual')
        result['marketData'].update(feed='sip',regularSession=True)
        result['targetAvailability']=[run.SESSION_CLOSES[str(_timestamp(label).tz_convert(EASTERN).date())]
                                      for label in result['targets']]
        for record in result['native'].get('countPath',()):
            date=str(_timestamp(record['target']).tz_convert(EASTERN).date())
            record['availableAfter']=run.SESSION_CLOSES[date]
        result.update(evidenceMode='issued',configurationId=model,
                      forecastId=f'{ticker}/{model}/{_timestamp(anchor).isoformat()}')
    return result


def scores(ticker,forecast,state):
    selected=[]
    observations=[]
    for model,config in state['directional'].items():
        row=forecast[model]
        if row['status']!='complete':
            continue
        if row['modelRecipe']!=config['initialFit']['modelRecipe']:
            continue
        identity=config['modelIdentity']
        if identity and row['native']['detail'].get('resolvedModel')!=identity:
            continue
        fields=('component','symbol','timeframe','horizon','marketData','modelRecipe','configurationId')
        selected.append(dict({k:row[k] for k in fields},initialFit=config['initialFit']))
        observations.append(row)
    direction=qualified_trade_evidence(selected,observations,'long')
    history=DATA[ticker][-41:]
    returns=[log(now['close']/before['close']) for before,now in zip(history,history[1:])]
    evidence={}
    for model,config in state['volatility'].items():
        row=forecast[model]
        if row['status']!='complete' or 'fitByLead' not in config or row['modelRecipe']!=config['modelRecipe']:
            continue
        detail=row['native']['detail']
        mean=detail.get('meanPercentReturn',0)/100
        variance=detail['stepVariance'][0]
        vote=volatility_vote([(value-mean)**2 for value in returns],variance)
        evidence[model]=dict(status='complete',forecastVote=vote['vote'],fit=config['fitByLead']['1'],
                             variance=variance,forecastRisk=vote)
    volatility=volatility_ensemble_count(evidence)
    return dict(directional=direction,volatility=volatility,
                volatilityMultiplier=1+volatility if volatility is not None else None,volatilityEvidence=evidence)


def main():
    state=read('fitness-state-2026-11-30.json')
    assert read('progress.json')['stage']=='complete'
    run.load_market()
    anchor=state['asOfSession']
    schedule=get_calendar('NYSE').schedule(anchor,'2026-12-04')
    next_date=str(schedule.index[1].date())
    market_open=schedule.iloc[1].market_open
    if Timestamp.now(tz='UTC')>=market_open:
        raise ValueError(f'The {next_date} session has already opened. This command only issues the next unopened session.')
    output=STUDY/f'forward-{next_date}.json'
    if output.exists():
        raise FileExistsError(output)
    models=run.SCOPE['models']+run.SCOPE['volatilityModels']
    init_worker([model for model in models if model not in REMOTES])
    markets={}
    with ThreadPoolExecutor(max_workers=6) as pool:
        remote={(ticker,model):pool.submit(primary_forecast,ticker,model,saved['asOf'],next_date)
                for ticker,saved in state['instruments'].items() for model in REMOTES}
        for ticker,saved in state['instruments'].items():
            assert _timestamp(DATA[ticker][-1]['availableAfter'])==_timestamp(saved['asOf'])
            forecast={model:primary_forecast(ticker,model,saved['asOf'],next_date)
                      for model in models if model not in REMOTES}
            for model in REMOTES:
                forecast[model]=remote[ticker,model].result()
            markets[ticker]=dict(cutoff=saved['asOf'],forecasts=forecast,scores=scores(ticker,forecast,saved))
    persist(output,dict(targetSession=next_date,fitnessState='fitness-state-2026-11-30.json',
                        completedAt=Timestamp.now(tz='UTC').isoformat(),markets=markets))
    print(f'Saved one forward forecast batch for {next_date} with {len(markets)} markets.',flush=True)


if __name__=='__main__':
    main()

