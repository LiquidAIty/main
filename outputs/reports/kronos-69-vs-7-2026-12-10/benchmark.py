# Entity: Trading
# Relationship: Scores two saved-history Kronos forecasts per market against completed regular-session prices.
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from statistics import fmean
import sys
from time import perf_counter

import pandas as pd
import pandas_market_calendars as calendars
import torch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'apps/python-models'))
from app.python_models.trading_forecast import _MODELS, _kronos_predictor, _predict_history

FIELDS = ('open', 'high', 'low', 'close', 'volume')
SETTINGS = dict(model_variant='mini', sample_count=10, seed=443, temperature=.6, top_p=.9, top_k=0)
HISTORY = 40


def metrics(rows, reference):
    usable = [row for row in rows if row['predictedClose'] is not None]
    directional = [row for row in usable if row['directionCorrect'] is not None]
    return dict(
        sessions=len(rows), scored=len(usable),
        closeMaePct=fmean(abs(row['predictedClose'] / row['actualClose'] - 1) * 100 for row in usable) if usable else None,
        flatCloseMaePct=fmean(abs(reference / row['actualClose'] - 1) * 100 for row in usable) if usable else None,
        correctDirections=sum(row['directionCorrect'] for row in directional), directionalSteps=len(directional),
    )


def compare(observed, horizon, model):
    origin = observed[-horizon-1]
    history = observed[-horizon-HISTORY:-horizon]
    targets = observed[-horizon:]
    model_input = [{key: bar[key] for key in ('timestamp', *FIELDS)} for bar in history]
    target_times = pd.Series(pd.to_datetime([bar['timestamp'] for bar in targets], utc=True))
    print(f'{origin["session"]}: computing {horizon} sessions', flush=True)
    start = perf_counter()
    forecast = _predict_history(model_input, target_times, **SETTINGS)
    seconds = perf_counter() - start
    scores = []
    prior_prediction = prior_actual = origin['close']
    for point, actual in zip(forecast['points'], targets, strict=True):
        prediction = point.get('close')
        if prediction is not None and (not isfinite(prediction) or prediction <= 0):
            prediction = None
        realized_change = actual['close'] - prior_actual
        predicted_change = prediction - prior_prediction if prediction is not None and prior_prediction is not None else None
        comparable = predicted_change is not None and bool(predicted_change) and bool(realized_change)
        scores.append(dict(session=actual['session'], predictedClose=prediction, actualClose=actual['close'],
                           validOhlcv=point['valid'], directionCorrect=(predicted_change > 0) == (realized_change > 0) if comparable else None))
        prior_prediction, prior_actual = prediction, actual['close']
    return dict(horizon=horizon, origin=origin['session'], originClose=origin['close'], firstTarget=targets[0]['session'],
                lastTarget=targets[-1]['session'], historyStart=history[0]['session'], seconds=seconds,
                checkpoint=model, validPaths=sum(path['valid'] for path in forecast['samplePaths']),
                whole=metrics(scores, origin['close']), firstSeven=metrics(scores[:7], origin['close']),
                finalSeven=metrics(scores[-7:], origin['close']), scores=scores, forecast=forecast)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('symbol', choices=('SPY', 'GLD', 'USO'))
    parser.add_argument('input', type=Path)
    parser.add_argument('--through', default='2026-12-09')
    parser.add_argument('--threads', type=int, default=2)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    observed = [row for row in json.loads(raw)['rows'] if row['session'] <= args.through]
    observed = observed[-(69+HISTORY):]
    expected = calendars.get_calendar('NYSE').schedule(observed[0]['session'], args.through).index.strftime('%Y-%m-%d').tolist()
    if len(observed)<64+HISTORY or [row['session'] for row in observed] != expected:
        raise ValueError(f'{args.symbol}: input lacks consecutive complete sessions through {args.through}')
    if any(datetime.fromisoformat(row['availableAfter']) > datetime.now(timezone.utc) for row in observed):
        raise ValueError('An observed session has not completed')
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    start = perf_counter()
    _kronos_predictor('mini')
    load_seconds = perf_counter() - start
    result = dict(symbol=args.symbol, source=str(args.input.resolve()), sourceHash=sha256(raw).hexdigest(),
                  settings=SETTINGS, historyLength=HISTORY, threads=args.threads, resolvedThrough=args.through,
                  modelLoadSeconds=load_seconds, actual=observed, runs=[])
    path = HERE / f'{args.symbol}-{args.through}.json'
    # Save each completed comparison before starting the next model call.
    for case, data, horizon in (
            ('same_origin_7', observed[:-(64-7)], 7), ('long_64', observed, 64), ('recent_7', observed, 7)):
        run = dict(case=case, **compare(data, horizon, _MODELS['mini']))
        result['runs'].append(run)
        pending = path.with_suffix('.partial')
        pending.write_text(json.dumps(result, allow_nan=False), encoding='utf8')
        pending.replace(path)
        print(args.symbol, horizon, round(run['seconds'], 2), run['whole'], run['finalSeven'], flush=True)


if __name__ == '__main__':
    main()
