# Entity: Trading
# Relationship: Provides the successfully timed forecast call and model initialization for annual data.

import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

STUDY = Path(__file__).resolve().parent
REPO = STUDY.parents[2]
sys.path.insert(0, str(REPO/'apps/python-models'))
os.environ['TORCH_DEVICE_BACKEND_AUTOLOAD'] = '0'
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['OMP_NUM_THREADS'] = '1'
os.environ['MKL_NUM_THREADS'] = '1'
os.environ['OPENBLAS_NUM_THREADS'] = '1'

from dotenv import load_dotenv
from pandas import Timestamp
from pandas_market_calendars import get_calendar

from app.python_models.forecast_components import COMPONENTS
from app.python_models.forecast_neural import pipeline
from app.python_models.forecast_workbench import required_symbols, run_component
from app.python_models.trading_forecast import _kronos_predictor, _timestamp

KRONOS = 'kronos-mini.ohlc'
REMOTES = {'jev.direction_sequence','llm.direction_sequence'}
MODELS_WITH_WEIGHTS = (KRONOS,'bolt.sequence','chronos2.sequence','timesfm.sequence')
NEURAL = {'patchtst.return','nbeats.return','nhits.return','dlinear.return','nlinear.return','tcn.quantiles'}
EASTERN = 'America/New_York'
SCOPE = {}
DATA = {}
SESSION_CLOSES = {}
CONNECTED_MODELS = ()


def read(path):
    return json.loads(path.read_bytes())


def persist(path, obj):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(obj,allow_nan=False,separators=(',',':'))+'\n',encoding='utf-8')
    temp.replace(path)


def load_market():
    global SCOPE, DATA, SESSION_CLOSES
    SCOPE = read(STUDY/'scope.json')
    for path in (STUDY/'market').glob('*.json'):
        symbol = path.name.split('-daily')[0]
        DATA[symbol] = read(path)['rows']
    calendar = get_calendar('NYSE').schedule(DATA['SPY'][0]['session'],'2026-12-18')
    SESSION_CLOSES = {str(date.date()):row.market_close.isoformat() for date,row in calendar.iterrows()}
    days = [row['session'] for row in DATA['SPY']]
    assert all([row['session'] for row in bars]==days for bars in DATA.values())
    assert days[-len(SCOPE['scoredSessions']):]==SCOPE['scoredSessions']
    load_dotenv(REPO/'apps/backend/.env',override=False)


def init_worker(models):
    global CONNECTED_MODELS
    load_market()
    CONNECTED_MODELS = tuple(models)
    if set(models)&(set(MODELS_WITH_WEIGHTS)|NEURAL):
        import torch
        torch.set_num_threads(1)
    for model in set(MODELS_WITH_WEIGHTS)&set(models):
        kind=COMPONENTS[model].method
        if model==KRONOS:
            _kronos_predictor('mini')
        else:
            positive = kind!='timesfm' or COMPONENTS[model].inputs not in ('returns','scaled_returns')
            pipeline(kind,positive)


def forecast(ticker, model, index, phase):
    rows=DATA[ticker]
    origin=rows[index]['availableAfter']
    keys=required_symbols(COMPONENTS[model],ticker)
    start=0 if model in SCOPE['volatilityModels'] else index-639
    frozen={key:dict(rows=DATA[key][start:index+1],slot=list(range(start,index+1))) for key in keys}
    result=run_component(ticker,'1Day',1,model,'current',origin,decision_cutoff=origin,
        frozen_market={'series':frozen},count_path_horizon=7 if model==KRONOS else None)
    observed=rows[index+1]
    result.update(studyIssue=origin,studyPhase=phase,reconstructedAt=result.get('issuedAt') or Timestamp.now(tz='UTC').isoformat(),
                   observedNextCandle=observed)
    if result['status']=='complete':
        assert _timestamp(result['cutoff'])==_timestamp(origin)
        assert _timestamp(result['targets'][0])==_timestamp(observed['timestamp'])
        result['marketData'].update(feed='sip',regularSession=True)
        result['targetAvailability']=[SESSION_CLOSES[str(_timestamp(label).tz_convert(EASTERN).date())] for label in result['targets']]
        for row in result['native'].get('countPath',()):
            row['availableAfter']=SESSION_CLOSES[str(_timestamp(row['target']).tz_convert(EASTERN).date())]
        result['history']=result['history'][-65:]
        result.update(issuedAt=origin,evidenceMode='issued')
    return ticker,model,result


def local_day(index, phase, jobs):
    assert all(model in CONNECTED_MODELS for _,model in jobs)
    return [forecast(ticker,model,index,phase) for ticker,model in jobs]


def path_for(ticker,model):
    return STUDY/'forecasts'/f'{ticker}-{model}.jsonl'

