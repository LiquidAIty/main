# Entity: Trading
# Relationship: Reads the dated research queue's saved native configurations and causal forecast receipts into Quant Backtests and Candles.

from datetime import datetime
from functools import lru_cache
import gzip
import json
from pathlib import Path
import re

from app.python_models.forecast_components import ACTIVE_DIRECTIONAL_MODELS, ACTIVE_VOLATILITY_MODELS
from app.python_models.trading_contract import TradingBoundaryError


MODELS = (*ACTIVE_DIRECTIONAL_MODELS, *ACTIVE_VOLATILITY_MODELS)
PERIOD = re.compile(r'recent-(\d{4}-\d{2}-\d{2})_to_(\d{4}-\d{2}-\d{2})')
SYMBOL = re.compile(r'[A-Z][A-Z0-9.-]{0,14}')
BOT = re.compile(r'[a-z][a-z0-9_]{0,63}')
CONFIG = re.compile(r'[a-f0-9]{20}')


def _safe(root, *parts):
    path = root.joinpath(*parts).resolve()
    if not path.is_relative_to(root.resolve()):
        raise TradingBoundaryError('The saved research file is outside its study.')
    return path


def _read(path):
    try:
        with (gzip.open(path, 'rt', encoding='utf8') if path.suffix == '.gz'
              else path.open(encoding='utf8')) as stream:
            return json.load(stream)
    except (FileNotFoundError, OSError, EOFError, ValueError):
        return None


def _locate(queue_root, run_id):
    parts = run_id.split('/')
    if len(parts) != 3 or parts[0] != 'queue' or not PERIOD.fullmatch(parts[1]) or not SYMBOL.fullmatch(parts[2]):
        raise TradingBoundaryError('Select a saved research queue run.')
    period, symbol = parts[1:]
    root = _safe(Path(queue_root), period)
    manifest = _read(_safe(root, 'manifest.json')) or {}
    item = next((r for r in manifest.get('tickers', ()) if r.get('symbol') == symbol), None)
    if not item or not _safe(root, 'tickers', symbol).is_dir():
        raise TradingBoundaryError('No saved research output for that ticker and period.')
    return root, symbol, item, manifest


def queue_choices(queue_root):
    if queue_root is None:
        return []
    queue_root = Path(queue_root)
    choices = []
    for period in sorted(queue_root.glob('recent-*'), reverse=True):
        bounds = PERIOD.fullmatch(period.name)
        if not bounds or not period.resolve().is_relative_to(queue_root.resolve()):
            continue
        manifest = _read(_safe(period, 'manifest.json')) or {}
        for item in manifest.get('tickers', ()):
            symbol = item.get('symbol', '')
            if not SYMBOL.fullmatch(symbol) or not _safe(period, 'tickers', symbol).is_dir():
                continue
            choices.append(dict(id=f'queue/{period.name}/{symbol}', status=item.get('status','incomplete'),
                                title=f'{symbol} bot optimization · {bounds[1]} – {bounds[2]}',
                                createdAt=item.get('startedAt') or manifest.get('startedAt')))
    return choices


def _snapshot(root, symbol):
    data = _read(_safe(root, 'market', symbol, 'market.json')) or {}
    if data.get('provenance',{}).get('symbol') != symbol:
        return [], None
    return data.get('rows', []), data['provenance'].get('feed')


@lru_cache(maxsize=4)
def _dataset(path, mtime, size):
    result = {}
    with path.open(encoding='utf8') as stream:
        for line in stream:
            row = json.loads(line)
            result[row['session']] = row
    return result


def _published(folder):
    path = _safe(folder, 'dataset.jsonl')
    try:
        stat = path.stat()
        return _dataset(path,stat.st_mtime_ns,stat.st_size)
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _forecast_coverage(folder, origins, days):
    # The producer publishes each verified raw origin atomically. Listing its
    # directory once avoids inflating every model receipt for every strategy row.
    published = _published(folder)
    counts = dict.fromkeys(days, 0)
    for model in MODELS:
        files = {file.name[:-8] for file in _safe(folder, 'raw', model).glob('*.json.gz')}
        for day in days:
            if origins.get(day) in files:
                counts[day] += 1
    return dict(total=len(days), complete=sum(n == len(MODELS) for n in counts.values()),
                expectedModels=len(MODELS), savedModelOrigins=sum(counts.values()),
                expectedModelOrigins=len(MODELS)*len(days), qualifiedCountSessions=sum(day in published for day in days)), counts


def _receipt(native, symbol, row):
    bot, key = row.get('bot', ''), row.get('configurationId', '')
    if not BOT.fullmatch(bot) or not CONFIG.fullmatch(key):
        return None
    value = _read(_safe(native, 'receipts', f'{bot}--{key}.json.gz'))
    if (not value or value.get('status') != 'completed' or value.get('symbol') != symbol
            or value.get('bot') != bot or (row.get('key') is not None and value.get('key') != row['key'])):
        return None
    return value


def _period_details(replay, start, end):
    from app.python_models.quant_backtests import _equity
    points = replay['equity']
    previous = next((p['equity'] for p in reversed(points) if p['session'] < start), replay['startingCapital'])
    period = [p for p in points if start <= p['session'] <= end]
    if not period:
        return {}
    equity = _equity(period, previous)
    fills = [f for f in replay['fills'] if start <= f['session'] <= end]
    net = period[-1]['equity']-previous
    return dict(pnl=net, returnRate=net/previous if previous else None, fillCount=len(fills),
                drawdown=max((-p['drawdownPercent']/100 for p in equity),default=None),
                costs=sum(f['tradeCost'] for f in fills), details=dict(equity=equity, fills=fills, countHistory=[],
                decisions=[d for d in replay['decisions'] if start<=d['session']<=end],
                completedTrades=[t for t in replay['positions'] if t['closes'] and start<=t['closes'][-1]['session']<=end]))


def _settings_changed(original, current, path=''):
    if original == current:
        return {}
    if isinstance(original, dict) and isinstance(current, dict):
        changed = {}
        for field in sorted(original.keys() | current.keys()):
            changed.update(_settings_changed(original.get(field),current.get(field),f'{path}.{field}'.strip('.')))
        return changed
    if isinstance(original,list) and isinstance(current,list) and len(original)==len(current):
        changed = {}
        for index,(a,b) in enumerate(zip(original,current)):
            changed.update(_settings_changed(a,b,f'{path}[{index}]'))
        return changed
    return {path:dict(original=original,selected=current)}


def queue_view(queue_root, run_id, *, start=None, end=None, result_ids=()):
    root,symbol,item,manifest = _locate(queue_root,run_id)
    folder = _safe(root,'tickers',symbol)
    native = _safe(folder,'native')
    summary = _read(_safe(native,'summary.json')) or {}
    settings = _read(_safe(native,'settings.json')) or {}
    pareto = _read(_safe(native,'pareto.json')) or {}
    bars,_ = _snapshot(root,symbol)
    first,last = manifest['scoreStart'], item.get('scoreEnd') or manifest['scoreEnd']
    all_days = [r['session'] for r in bars if first<=r['session']<=last]
    start,end = start or first,end or last
    if start > end or start<first or end>last or all_days and (start not in all_days or end not in all_days):
        raise TradingBoundaryError('Choose saved sessions within this study.')
    days = [d for d in all_days if start<=d<=end]
    origins = {cur['session']:prior['session'] for prior,cur in zip(bars,bars[1:])}
    coverage,day_counts = _forecast_coverage(_safe(folder,'forecasts'),origins,days)
    rows = []
    details_ids = set(result_ids)
    whole_period = (start,end)==(first,last)
    receipt_files = {f.name for f in _safe(native,'receipts').glob('*.json.gz')}
    for entry in summary.get('results', ()):
        bot,key = entry.get('bot',''),entry.get('configurationId','')
        if not BOT.fullmatch(bot) or not CONFIG.fullmatch(key):
            continue
        rid = f'{symbol}/{bot}/{key}'
        m = entry.get('metrics') or {}
        params = settings.get('configurations',{}).get(key)
        base = settings.get('configurations',{}).get(entry.get('defaultComparator'))
        changes = _settings_changed(base,params) if base and params else {}
        label = entry.get('label',key).replace('Original native default','Original rules').replace('Registered native parameter mutation','Registered parameter mutation')
        if label=='Registered parameter mutation' and changes:
            label = ' · '.join(f"{field.removeprefix('settings.').removeprefix('strategy.').replace('.rules[0]','')} {values['selected']}"
                               for field,values in changes.items())
        status = entry.get('status','incomplete')
        if status=='completed' and f'{bot}--{key}.json.gz' not in receipt_files:
            status = 'unavailable'
        row = dict(id=rid,instrument=symbol,bot=bot,mode=label,modeKey='base' if
                   entry.get('defaultComparator')==key else key,configurationId=key,status=status,
                   defaultComparator=entry.get('defaultComparator'),parameters=params,parameterChanges=changes,
                   forecastCoverage=coverage,replayDate=days[-1] if days and status=='completed' else None,
                   pareto=(key in pareto.get('frontier',())) if pareto else None,
                   botPareto=(key in pareto.get('byBot',{}).get(bot,())) if pareto else None,
                   riskAwarePareto=(key in pareto.get('riskAwareFrontier',())) if pareto else None,
                   objectivePeriod=[first,last],objectives=m,reason=entry.get('error'))
        if not whole_period and rid not in details_ids:
            row['rangeMetricsStatus'] = 'available_on_selection'
        if status=='completed' and whole_period:
            profit = m.get('netProfit')
            row.update(pnl=profit,returnRate=profit/100000 if profit is not None else None,
                       costs=m.get('fees'),drawdown=m.get('maxDrawdown'),exposure=m.get('peakCapitalCommitted'),
                       capitalEfficiency=m.get('profitPerCapitalDay'),trades=m.get('completedTrades'),
                       fillCount=m.get('fills'),zeroTrades=m.get('fills')==0)
        if rid in details_ids and status=='completed':
            saved = _receipt(native,symbol,entry)
            if saved:
                row.update(_period_details(saved,start,end))
            else:
                row.update(status='unavailable',reason='The configuration receipt is unreadable.')
        rows.append(row)
    return dict(id=run_id,title=f'{symbol} bot optimization',start=first,end=last,rangeStart=start,rangeEnd=end,
                sessions=all_days,status=summary.get('status',item.get('status','incomplete')),rows=rows,
                forecastCoverage=coverage,forecastOriginsPerSession=day_counts,
                completedConfigurations=summary.get('completed',0),totalConfigurations=summary.get('total'),
                completedBots=summary.get('completedBots',0),strategyCount=summary.get('bots'),
                forecastState=item.get('forecasts',{}).get('state'),nativeState=item.get('native',{}).get('state'))


def _same_clock(a,b):
    try:
        return datetime.fromisoformat(a)==datetime.fromisoformat(b)
    except (TypeError,ValueError):
        return False


def _overlays(folder, symbol, origin, outcome, dataset):
    overlays,coverage = [],[]
    for model in MODELS:
        expected = f"raw/{model}/{origin['session']}.json.gz"
        if dataset and dataset.get('raw',{}).get(model) != expected:
            coverage.append(dict(component=model,status='unavailable',reason='Saved model reference differs from the selected origin.'))
            continue
        raw = _read(_safe(folder,'raw',model,origin['session']+'.json.gz'))
        if (not raw or raw.get('symbol')!=symbol or raw.get('component')!=model or raw.get('status')!='complete'
                or raw.get('timeframe')!='1Day' or not _same_clock(raw.get('cutoff'),origin['availableAfter'])
                or not raw.get('targets') or not _same_clock(raw['targets'][0],outcome['timestamp'])):
            coverage.append(dict(component=model,status='unavailable',reason='No matching saved model receipt for this decision.'))
            continue
        coverage.append(dict(component=model,status='complete'))
        allowed=('component','family','use','task','phase','status','cutoff','timeframe','horizon',
                 'origin','targets','native','normalized','seconds','forecastId','metrics')
        overlay={k:raw[k] for k in allowed if k in raw}
        overlay.update(history=[],actual=[outcome])
        overlays.append(overlay)
    return overlays,coverage


def queue_replay(queue_root, run_id, result_id, day):
    from app.python_models.trading_chart_context import read_chart_context, supertrend
    from app.python_models.trading_workbench_runs import _supercandle_payload
    root,symbol,item,manifest = _locate(queue_root,run_id)
    folder = _safe(root,'tickers',symbol)
    native = _safe(folder,'native')
    summary = _read(_safe(native,'summary.json')) or {}
    entry = next((r for r in summary.get('results',()) if r.get('status')=='completed' and
                  f"{symbol}/{r.get('bot')}/{r.get('configurationId')}"==result_id),None)
    saved = _receipt(native,symbol,entry) if entry else None
    if not saved or day not in {p['session'] for p in saved['equity']}:
        raise TradingBoundaryError('Select a completed configuration and a session in its receipt.')
    bars,feed = _snapshot(root,symbol)
    idx = next((i for i,r in enumerate(bars) if r['session']==day),None)
    if not idx:
        raise TradingBoundaryError('The observed origin and outcome candles are unavailable.')
    origin,outcome = bars[idx-1:idx+1]
    first = next((i for i,r in enumerate(bars) if r['session']==manifest['scoreStart']),idx)
    history = bars[max(0,first-30):idx]
    forecasts = _safe(folder,'forecasts')
    dataset = _published(forecasts).get(day)
    if dataset and (dataset.get('symbol')!=symbol or not _same_clock(dataset.get('cutoff'),origin['availableAfter'])
                    or not _same_clock(dataset.get('target'),outcome['timestamp'])):
        dataset = None
    overlays,coverage = _overlays(forecasts,symbol,origin,outcome,dataset)
    count,supercandle,risk = None,None,{}
    if dataset:
        votes = [dict(component=k,fitFactor=v.get('fitness'),vote=v.get('vote'),contribution=v.get('contribution'))
                 for k,v in dataset.get('directional',{}).items()]
        candle = dict(target=dataset['target'],directionalCount=dataset.get('immediateCount'),votes=votes)
        count = dict(cutoff=dataset['cutoff'],timeframe='1Day',horizon=1,votes=votes,candles=[candle])
        risk = dataset.get('volatility',{})
        members = [dict(component=k,fitFactor=v.get('fitness')) for k,v in risk.items()]
        aligned = [o for o in overlays if o.get('horizon')==1]
        if aligned:
            supercandle = _supercandle_payload((),aligned,overlays,[count],members)
    ctx = read_chart_context(bars[:idx],symbol,'1Day',feed,lambda *_:{},current_window=5,profile_window=48,read_profile=False)
    ctx['supertrend'] = supertrend(history)
    from app.python_models.trading_chart_context import add_replay_indicators
    add_replay_indicators(overlays, bars[:idx])
    equity = next(p['equity'] for p in saved['equity'] if p['session']==day)
    sim = dict(endingValue=equity,computeSeconds=(saved.get('execution') or {}).get('computeSeconds'),
               fills=[f for f in saved['fills'] if f['session']<=day],
               decisions=[d for d in saved['decisions'] if d['session']<=day])
    return dict(symbol=symbol,timeframe='1Day',feed=feed,date=day,cutoff=origin['availableAfter'],origin=origin,
                actual=[outcome],history=history,context=ctx,overlays=overlays,coverage=coverage,resultId=result_id,
                title=f"{entry['bot']} · {entry.get('label',entry['configurationId'])}",simulation=sim,
                capital=saved['startingCapital'],countEvidence=count,supercandle=supercandle,
                volatilityCount=None,volatilityModels=risk,parameters=saved['settings'])
