# Entity: Trading
# Relationship: Reuses compatible daily model receipts and fills missing annual and warm-up predictions from causal market snapshots in the research queue.

import argparse
import gzip
import json
import math
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKBENCH = HERE.parent
ANNUAL = WORKBENCH / 'confidence-trader-annual-2025-12-01-to-2026-11-30'
sys.path.insert(0, str(WORKBENCH.parents[1] / 'apps/python-models'))
for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS', 'NUMEXPR_NUM_THREADS', 'TORCH_NUM_THREADS'):
    os.environ[key] = '1'
os.environ.setdefault('TORCH_DEVICE_BACKEND_AUTOLOAD', '0')
os.environ.setdefault('HF_HUB_OFFLINE', '1')

from app.python_models.forecast_components import (
    ACTIVE_DIRECTIONAL_MODELS, ACTIVE_VOLATILITY_MODELS, COMPONENTS, forecast_recipe,
)

KRONOS = 'kronos-mini.ohlc'
START, END = '2026-09-09', '2026-12-09'
VERSION = 'daily-forecast-fitness7.v2'
MODELS = (*ACTIVE_DIRECTIONAL_MODELS, *ACTIVE_VOLATILITY_MODELS)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f'.{os.getpid()}.tmp')
    payload = json.dumps(value, separators=(',', ':'), allow_nan=False).encode()
    temp.write_bytes(gzip.compress(payload, compresslevel=1) if path.suffix == '.gz' else payload)
    os.replace(temp, path)


def read(path):
    with (gzip.open(path, 'rb') if path.suffix == '.gz' else path.open('rb')) as stream:
        return json.load(stream)


def watch(path, **fields):
    write(path, dict(**fields, updatedAt=datetime.now(timezone.utc).isoformat()))


def calendar(rows):
    from pandas_market_calendars import get_calendar
    first = rows[0]['session']
    last = datetime.fromisoformat(rows[-1]['session']) + timedelta(days=20)
    sessions = get_calendar('NYSE').schedule(first, last.date())
    return {day.date().isoformat(): (day.tz_localize('America/New_York').tz_convert('UTC').isoformat(),
                                    session.market_close.isoformat()) for day, session in sessions.iterrows()}


def market(path, symbol):
    data = read(path)
    if not isinstance(data, dict):
        raise ValueError(f'{symbol} market input requires recorded source provenance')
    provenance = data.get('provenance', {})
    if (provenance.get('symbol'), provenance.get('feed'), provenance.get('adjustment'),
            provenance.get('regularSession')) != (symbol, 'sip', 'raw', True):
        raise ValueError(f'{symbol} market input lacks matching raw regular-session SIP provenance')
    rows = data.get('rows') or data.get('bars')
    days = [row['session'] for row in rows]
    if len(days) != len(set(days)) or days != sorted(days):
        raise ValueError(f'{symbol} duplicate or unordered market sessions')
    return rows


def raw_path(out, model, bar):
    return out / 'raw' / model / (bar['session'] + '.json.gz')


def next_session_label(bars, schedule):
    days = list(schedule)
    next_day = days[days.index(bars[-1]['session']) + 1]
    start, end = schedule[next_day]
    return dict(session=next_day, timestamp=start, availableAfter=end)


def same_time(a, b):
    return isinstance(a, str) and isinstance(b, str) and datetime.fromisoformat(a) == datetime.fromisoformat(b)


def prepare(row, symbol, model, recipe, bars, i, schedule, days, day_indices, full_candles):
    origin, target = bars[i:i+2]
    source = row.get('marketData') or {}
    horizon = row.get('horizon')
    long_kronos = model == KRONOS and type(horizon) is int and horizon >= 7
    if (row.get('status') != 'complete' or row.get('symbol') != symbol or row.get('component') != model
            or row.get('timeframe') != '1Day' or (horizon != 1 and not long_kronos) or row.get('modelRecipe') != recipe
            or source.get('feed') != 'sip' or source.get('adjustment') != 'raw' or not source.get('regularSession')
            or not same_time(row.get('cutoff'), origin['availableAfter'])
            or not same_time(row.get('studyIssue', row.get('issuedAt')), origin['availableAfter'])
            or not same_time(next(iter(row.get('targets', [])), None), target['timestamp'])
            or not same_time(next(iter(row.get('targetAvailability', [])), None), target['availableAfter'])):
        return None
    native = row.get('native') or {}
    history = row.get('history') or []
    if history:
        last = history[-1]
        if not same_time(last.get('timestamp'), origin['timestamp']) or any(
                last.get(k) != origin[k] for k in ('open', 'high', 'low', 'close', 'volume')):
            return None
    elif model not in ACTIVE_VOLATILITY_MODELS or not row.get('sourceVolatilityEvidence'):
        return None
    if model in ACTIVE_VOLATILITY_MODELS:
        variance = (native.get('detail') or {}).get('stepVariance') or []
        return row if variance and math.isfinite(variance[0]) and variance[0] >= 0 else None
    if long_kronos:
        # A longer path from the same model call can supply the seven leads without fresh inference.
        # Preserve all raw samples along with their original targets and creation identity.
        from app.python_models.forecast_workbench import normalized_result, project_kronos_count
        starts = row['targets'][:7]
        ends = row['targetAvailability'][:7]
        if len(starts) != 7 or len(ends) != 7 or not (native.get('candles') or {}).get('samplePaths'):
            return None
        native = dict(native)
        if not project_kronos_count(native, starts, ends, origin['close']):
            return None
        row = dict(row, originalForecastHorizon=horizon, originalTargets=row['targets'],
                   originalTargetAvailability=row['targetAvailability'], originalNativeValue=row['native']['value'],
                   originalNormalized=row.get('normalized'), native=native, horizon=1, targets=starts[:1],
                   targetAvailability=ends[:1], normalized=normalized_result(COMPONENTS[model],native))
    from app.python_models.frogtrader_agreement import answer
    if model == 'jev.direction_sequence' and not native.get('detail', {}).get('resolvedModel'):
        return None
    if answer(row) is None:
        return None
    if model != KRONOS:
        return row
    from app.python_models.frogtrader_agreement import kronos_count_path
    path = native.get('countPath', [])[:7]
    projected = dict(row, native=dict(native, countPath=path))
    if len(path) != 7 or not kronos_count_path(projected, 7):
        return None
    predicted = (native.get('candles') or {}).get('points', [])[:7]
    if full_candles and len(predicted) != 7:
        return None
    slot = day_indices[target['session']]
    for n, step in enumerate(path):
        expected = schedule[days[slot+n]]
        if not (same_time(step.get('target'), expected[0]) and same_time(step.get('availableAfter'), expected[1])
                and isinstance(step.get('close'), (float, int)) and step['close'] > 0):
            return None
        if full_candles:
            candle = predicted[n]
            if (candle.get('valid') is False or not same_time(candle.get('timestamp'), step['target'])
                    or not all(isinstance(candle.get(k), (float, int)) and math.isfinite(candle[k])
                               for k in ('open', 'high', 'low', 'close', 'volume'))
                    or not 0 < candle['low'] <= min(candle['open'], candle['close'])
                    <= max(candle['open'], candle['close']) <= candle['high'] or candle['volume'] < 0):
                return None
    return projected


def inventory(model, symbol, out, bars, indexes, first, schedule):
    needs = set(indexes)
    positions = {bars[i]['availableAfter']: i for i in needs}
    days = list(schedule)
    day_indices = {day: i for i, day in enumerate(days)}
    recipe = forecast_recipe(COMPONENTS[model], '1Day')
    stats = Counter()

    def accept(row, i, source):
        try:
            record = prepare(row, symbol, model, recipe, bars, i, schedule, days, day_indices, i >= first)
        except (KeyError, IndexError, ValueError, TypeError, ArithmeticError):
            record = None
        if record is None:
            stats['incompatible'] += 1
            return False
        if source:
            write(raw_path(out, model, bars[i]), dict(record, datasetSource=str(source)))
        needs.remove(i)
        stats['reused'] += 1
        return True

    for i in list(needs):
        cached = raw_path(out, model, bars[i])
        if cached.is_file():
            accept(read(cached), i, None)
    for archive in (ANNUAL, WORKBENCH/'anniversary-count-study', WORKBENCH/'november-2026-count-replay',
                    WORKBENCH/'preconflict-count-study', WORKBENCH/'latest-third-study',
                    WORKBENCH/'adaptive-count-study'):
        if not needs:
            break
        candidates = [p for directory in (archive/'forecasts', archive/'100-session-forecasts', archive)
                      for p in [directory/f'{symbol}-{model}.jsonl']]
        if model == KRONOS:
            candidates.extend(p for directory in (archive/'forecasts', archive/'100-session-forecasts', archive)
                              for p in directory.glob(f'{symbol}-{model}-h*.jsonl'))
        for path in (p for p in candidates if needs and p.is_file()):
            with path.open(encoding='utf-8') as stream:
                for line in stream:
                    row = json.loads(line)
                    i = positions.get(row.get('cutoff'))
                    if i in needs:
                        accept(row, i, path)
        if needs and model in ACTIVE_VOLATILITY_MODELS:
            path = archive / f'{symbol}-volatility-count-active-ledger.json'
            if path.is_file():
                bundle = read(path)
                source = bundle.get('provenance') or {}
                if (source.get('feed'), source.get('adjustment'), source.get('regularSession'), source.get('symbol')) != (
                        'sip', 'raw', True, symbol):
                    continue
                archive_rows = bundle['rows']
                for i in list(needs):
                    at = bars[i]['availableAfter']
                    target = bars[i+1]
                    entry = archive_rows.get(at, {})
                    item = entry.get('models', {}).get(model, {})
                    if (entry.get('target') != target['session'] or item.get('status') != 'complete'
                            or not same_time(item.get('plannedResolution'), target['availableAfter'])):
                        continue
                    evidence = dict(component=model, symbol=symbol, timeframe='1Day', horizon=1, status='complete',
                        cutoff=at, issuedAt=at, studyIssue=at, reconstructedAt=item.get('reconstructionTime'),
                        modelRecipe=item['modelRecipe'], marketData=dict(symbol=symbol, timeframe='1Day',
                            feed='sip', adjustment='raw', regularSession=True), targets=[target['timestamp']],
                        targetAvailability=[target['availableAfter']], sourceVolatilityEvidence=item,
                        native=dict(value=item['forecast'], detail=item['modelDetails']))
                    accept(evidence, i, path)
    return sorted(needs), stats


def generate(symbol, model, bars, i, sources, schedule, peer_paths):
    from app.python_models.forecast_workbench import required_symbols, run_component
    origin = bars[i]
    past = bars[:i+1] if model in ACTIVE_VOLATILITY_MODELS else bars[max(0, i-639):i+1]
    slots = {bar['session']: n for n, bar in enumerate(past)}
    frozen = {}
    for peer in required_symbols(COMPONENTS[model], symbol):
        if peer == symbol:
            rows = past
        else:
            if peer not in sources:
                candidates = [ANNUAL/'market'/f'{peer}-daily-input.json', ANNUAL/'market'/f'{peer}-daily.json']
                if peer in peer_paths:
                    candidates.insert(0, peer_paths[peer])
                path = next((p for p in candidates if p.is_file()), None)
                if path is None:
                    raise ValueError(f'Pooled model input unavailable: {peer}')
                sources[peer] = {r['session']:r for r in market(path, peer)}
            rows = [sources[peer][day] for day in slots if day in sources[peer]]
            if len(rows) != len(past):
                raise ValueError(f'Pooled training history incomplete for {peer} at {origin["session"]}')
        frozen[peer] = dict(rows=rows, slot=[slots[r['session']] for r in rows])
    at = origin['availableAfter']
    result = run_component(symbol, '1Day', 1, model, 'current', at, decision_cutoff=at,
        frozen_market={'series':frozen}, count_path_horizon=7 if model == KRONOS else None)
    if result.get('status') != 'complete':
        raise ValueError(result.get('reason') or result.get('diagnostics') or str(result.get('status')))
    result.update(reconstructedAt=result.get('issuedAt') or datetime.now(timezone.utc).isoformat(),
                  issuedAt=at, studyIssue=at, evidenceMode='issued', datasetSource='historical-cutoff reconstruction')
    result['marketData'].update(feed='sip', regularSession=True)
    result['targetAvailability'] = [schedule[t[:10]][1] for t in result['targets']]
    for point in result['native'].get('countPath', ()):
        point['availableAfter'] = schedule[point['target'][:10]][1]
    return result


def build_model(symbol, model, market_path, out, first, last, peer_paths):
    from dotenv import load_dotenv
    load_dotenv(WORKBENCH.parents[1]/'apps/backend/.env', override=False)
    bars = market(market_path, symbol)
    schedule = calendar(bars)
    if last == len(bars)-1:
        bars.append(next_session_label(bars,schedule))
    days = list(schedule)
    day_indices = {day:i for i, day in enumerate(days)}
    recipe = forecast_recipe(COMPONENTS[model], '1Day')
    # Seven prior answers for lead seven require thirteen prior forecast origins.
    indexes = range(first - (13 if model == KRONOS else 7), last + 1)
    marker = out/'models'/f'{model}.json'
    watch(marker, model=model, state='reading caches', total=len(indexes))
    needs, stats = inventory(model, symbol, out, bars, indexes, first, schedule)
    generated = 0
    failures = []
    sources = {}
    watch(marker, model=model, state='filling missing', total=len(indexes), missing=len(needs), **stats)
    if needs and (COMPONENTS[model].group in ('Neural', 'Foundation')):
        import torch
        torch.set_num_threads(1)
    for i in needs:
        try:
            result = generate(symbol, model, bars, i, sources, schedule, peer_paths)
            record = prepare(result, symbol, model, recipe, bars, i, schedule, days, day_indices, i >= first)
            if record is None:
                raise ValueError('Generated forecast did not supply the requested native evidence or session provenance')
            write(raw_path(out, model, bars[i]), record)
            generated += 1
        except Exception as error:
            failures.append(dict(cutoff=bars[i]['availableAfter'], error=f'{type(error).__name__}: {error}'))
        watch(marker, model=model, state='filling missing', total=len(indexes), generated=generated,
              failing=len(failures), lastCutoff=bars[i]['availableAfter'], **stats)
        # Stop hammering an unavailable provider; keep all unattempted dates explicit for the next attempt.
        if len(failures) >= 3 and len({f['error'] for f in failures[-3:]}) == 1 and failures[-1]['cutoff'] == bars[i]['availableAfter']:
            break
    result = dict(model=model, total=len(indexes), generated=generated, failures=failures,
                  remaining=len(needs)-generated, **stats)
    watch(marker, state='complete' if not result['remaining'] else 'incomplete', **result)
    return result


def run(args):
    from forecast_dataset import publish
    symbol, out = args.symbol.upper(), args.output.resolve()
    bars = market(args.market_data, symbol)
    by_day = {bar['session']: i for i, bar in enumerate(bars)}
    dates = list(calendar(bars))
    required = [day for day in dates if args.start <= day <= args.end]
    if not required or required[0] != args.start or required[-1] != args.end or not all(d in by_day for d in required):
        raise ValueError(f'{symbol} missing required trading sessions in {args.start} through {args.end}')
    # Score every requested session and also save the forecast issued at the final close.
    first, last = by_day[required[0]]-1, by_day[required[-1]]
    if first-13 < 639:
        raise ValueError(f'{symbol} requires the 640-candle model training prefix plus 13 fitness origins')
    preceding = dates[:dates.index(args.start)]
    if [b['session'] for b in bars[first-652:first+1]] != preceding[-653:]:
        raise ValueError(f'{symbol} lacks the complete 640-session training and 13-origin fitness prefix')
    peer_paths = {}
    for mapping in args.peer_market:
        peer, sep, name = mapping.partition('=')
        if not sep or not peer or not name:
            raise ValueError('Provide --peer-market SYMBOL=path/to/market.json')
        peer_paths[peer.upper()] = Path(name).resolve()
    workers = min(max(1, args.workers), 2)
    common = dict(version=VERSION, symbol=symbol, sessions=len(required), models=len(MODELS),
                  dateRange=[args.start,args.end], pid=os.getpid(), modelProgress=str(out/'models'), workers=workers)
    watch(out/'progress.json', **common, state='building raw forecasts', completedModels=0)
    counts = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        tasks = {pool.submit(build_model,symbol,model,args.market_data,out,first,last,peer_paths):model for model in MODELS}
        for future in as_completed(tasks):
            model = tasks[future]
            try:
                counts[model] = future.result()
            except Exception as exc:
                counts[model] = dict(model=model, error=f'{type(exc).__name__}: {exc}')
            watch(out/'progress.json', **common,state='building raw forecasts',
                  completedModels=sum(v.get('remaining') == 0 for v in counts.values()), counts=counts)
    if any(v.get('remaining') != 0 for v in counts.values()):
        watch(out/'receipt.json', **common,status='incomplete', complete=False, counts=counts)
        raise RuntimeError('Incomplete model coverage; see model-specific receipts')
    if last == len(bars)-1:
        bars.append(next_session_label(bars,calendar(bars)))
    stats = publish(symbol, bars, first, last, out, final_close=last)
    watch(out/'receipt.json', **common, status='complete', complete=True, counts=counts, **stats)
    watch(out/'progress.json', **common, state='complete', completedModels=len(MODELS), **stats)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--symbol', required=True)
    parser.add_argument('--market-data', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--start', default=START, help='First scored target session (inclusive)')
    parser.add_argument('--end', default=END, help='Last scored target session (inclusive)')
    parser.add_argument('--peer-market', action='append', default=[], metavar='SYMBOL=PATH')
    args = parser.parse_args()
    try:
        run(args)
    except Exception as error:
        watch(args.output/'progress.json', state='failed', symbol=args.symbol, error=f'{type(error).__name__}: {error}')
        raise
