# Entity: Trading
# Relationship: Reads frozen Quant fills, market observations, and forecast vintages for the Adaptive CountTrader research study.
import csv
import gzip
import json
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
from math import isfinite
from pathlib import Path
from zoneinfo import ZoneInfo

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
FORECAST = ROOT / 'outputs/forecast-workbench'
ANNUAL = FORECAST / 'confidence-trader-annual-2025-12-01-to-2026-11-30'
OPENING = FORECAST / 'CountTrader-ORB-20261210'
PUBLIC = OPENING / 'orb-source-comparison/annual-20251201-20261130/receipts'
PERIOD = ['2025-12-01','2026-11-30']
SUFFIX = '-20251201-20261130'
SYMBOLS = ('SPY','GLD','USO')
NY = ZoneInfo('America/New_York')
FEE = .0005
CAPITAL = 100_000
SPLIT = '2026-07-01'
NATIVE = {
    'Stocks in Play':'reference',
    'Pderer ORB':'public-orb-pderer-all-in-long-only',
    'Bateman ORB':'public-orb-bateman-source-directions',
    'Saarva ORB':'public-orb-saarva-source-directions',
    'Ascendro Break and Retest':'public-orb-ascendro-source-directions',
    'Brusco Opening Bias':'public-orb-brusco-all-in-long-only',
    'Existing CountTrader':'baseline',
    'Noise Area Momentum':'native-day-noise_area_momentum',
    'Gap Fade':'native-day-opening_gap_fade',
    'Gap Continuation':'native-day-opening_gap_continuation',
    'Opening Gap Reversal':'native-day-opening_gap_reversal',
    'Opening Session Momentum':'native-day-opening_session_momentum',
    'VWAP Trend':'native-day-vwap_trend',
    'VWAP Reclaim':'native-day-vwap_reclaim',
}


def read(path):
    if path.suffix=='.gz':
        with gzip.open(path,'rt',encoding='utf-8') as stream:
            return json.load(stream)
    return json.loads(path.read_bytes())


def write_csv(name, rows):
    rows=list(rows)
    keys=list(dict.fromkeys(key for row in rows for key in row))
    path=OUT/name
    temporary=path.with_suffix('.partial')
    with temporary.open('w',encoding='utf-8-sig',newline='') as stream:
        if keys:
            writer=csv.DictWriter(stream,fieldnames=keys)
            writer.writeheader()
            writer.writerows(rows)
    temporary.replace(path)


def write_json(name, value):
    path=OUT/name
    temporary=path.with_suffix('.partial')
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False),encoding='utf-8')
    temporary.replace(path)


def clock(value):
    return datetime.fromisoformat(value.replace('Z','+00:00'))


def stamp(value):
    return int(clock(value).timestamp())


def iso(value):
    return datetime.fromtimestamp(value,NY).isoformat()


def sign(value):
    return int(value>0)-int(value<0)


def finite(value):
    return type(value) in (int,float) and isfinite(value)


def divide(x,y):
    return x/y if y else None


def cutoff_sources():
    return {symbol:OPENING/f'{symbol}-forecast.json.gz' for symbol in ('SPY','GLD')} | {
        'USO':FORECAST/'tmp/USO_TRIX_FinalMedianReward_20261209/inputs/USO-shared-count-cutoffs.json.gz'}


def inputs():
    scope=read(ANNUAL/'scope.json')
    market={}
    for symbol, path in cutoff_sources().items():
        evidence=read(OPENING/f'{symbol}-evidence.json.gz')
        forecast=read(path)
        levels=read(ANNUAL/'market'/f'{symbol}-daily.json')['rows']
        mark={row['session']:row for row in levels}
        previous={levels[i]['session']:levels[i-1] for i in range(1,len(levels))}
        days={}
        for day in scope['scoredSessions']:
            source=evidence['days'].get(day)
            if source is None:
                continue
            raw=source['bars']
            bars={stamp(bar['timestamp']):bar for bar in raw}
            first=min(bars); close=stamp(mark[day]['availableAfter'])
            if list(bars)!=list(range(first,close,300)) or any(stamp(bar['availableAfter'])!=t+300 for t,bar in bars.items()):
                raise ValueError(f'Nonconsecutive completed five-minute data in {symbol} {day}')
            cutoff=source['cutoff']; state=forecast['fitness7Counts'].get(cutoff,{})
            votes={v['component']:v for v in state.get('votes',[]) if v['component'] in forecast['modelRoster']}
            days[day]=dict(source,bars=bars,first=first,close=close,officialClose=mark[day]['close'],
                           previous=previous[day],time=day,symbol=symbol,votes=votes,countState=state,
                           origin=forecast['origins'].get(cutoff,{}))
        market[symbol]=dict(days=days,daily=levels,forecast=forecast,forecastPath=path)
    return scope,market


def all_receipts(scope):
    files=sorted([*OPENING.glob(f'*{SUFFIX}.json.gz'),*PUBLIC.glob('*.json.gz'),
                  *(OUT/'additional-native'/'receipts').glob('*--source-study.json.gz')])
    for file in files:
        rec=read(file)
        if (rec.get('period')!=PERIOD or rec.get('sessions')!=scope['scoredSessions'] or
                rec.get('flatAtCutoff')!=rec['sessions'] or rec['summary']['startingCapital']!=CAPITAL):
            raise ValueError(f'Incomplete or incompatible execution receipt: {file.name}')
        mode=rec['mode'].removesuffix('--source-study').removesuffix(SUFFIX)
        fields=('symbol','period','sessions','mode','settings','sources','bot','summary','trades','decisions')
        yield rec['symbol'],mode,file,{key:rec[key] for key in fields if key in rec}


def episode(trade, symbol, family, mode):
    buys=trade['buys'] if 'buys' in trade else [trade['entry']]
    entry=buys[0]; exit=trade['exit']
    return dict(symbol=symbol,family=family,mode=mode,session=trade['session'],
                direction=trade.get('direction',1),entry=stamp(entry['time']),exit=stamp(exit['time']),
                entries=buys,closing=exit,entryPrice=entry['price'],exitPrice=exit['price'],
                stop=trade.get('initialStop') or entry.get('stop'),net=trade['net'],fees=trade['fees'])


def receipt_signals(rec, family, mode):
    trades=[episode(t,rec['symbol'],family,mode) for t in rec['trades']]
    # A working buy-stop's activation is different from the opening setup that armed it.
    if mode.startswith('reference'):
        return [dict(session=t['session'],time=t['entry'],side=t['direction'],source='filled breakout trigger') for t in trades]
    if family=='Existing CountTrader':
        return [dict(session=d['session'],time=stamp(d['time']),
                     side=1 if d.get('breakout') else -1,source='opening breakout candidate before gates')
                for d in rec['decisions'] if d.get('stage')=='originating' and (d.get('breakout') or d.get('opposite'))]
    unique={}
    for d in rec['decisions']:
        side=d.get('side')
        if side not in (-1,1):
            continue
        t=stamp(d.get('knownAt') or d['time'])
        unique[d['session'],t,side]=dict(session=d['session'],time=t,side=side,source='archived direction before account gates')
    return list(unique.values())


def position_at(day, when):
    if when==day['close']:
        return day['bars'][when-300]['close']
    bar=day['bars'].get(when)
    return bar['open'] if bar else None


def forecast_model_rows(scope,market):
    from statistics import fmean,median
    direction_tasks={'direction','direction_sequence','return','sequence','ohlc','quantiles'}
    output=[]
    for symbol in SYMBOLS:
        inputs=market[symbol]
        days=inputs['days']
        previous={row['session']:i for i,row in enumerate(inputs['daily'])}
        for path in sorted((ANNUAL/'forecasts').glob(f'{symbol}-*.jsonl')):
            model=path.stem.split('-',1)[1]
            best={}
            with path.open(encoding='utf8') as stream:
                for line in stream:
                    record=json.loads(line)
                    if record.get('status')!='complete' or record.get('horizon')!=1 or record.get('timeframe')!='1Day':
                        continue
                    targets=record.get('targets') or []
                    if not targets or targets[0][:10] not in days:
                        continue
                    target=targets[0][:10]; day=days[target]
                    issued=record.get('studyIssue') or record.get('cutoff')
                    if stamp(issued)!=stamp(day['cutoff']) or stamp(issued)>=day['first']:
                        continue
                    norm=record.get('normalized') or {}; task=record.get('task') or model.split('.')[-1]
                    origin=day['previous']['close']; realized=day['officialClose']
                    pred=norm.get('predictedReturn')
                    if not finite(pred) and task=='quantiles':
                        q=norm.get('quantiles') or []
                        pred=q[1] if len(q)>1 and finite(q[1]) else None
                    forecast_price=origin*(1+pred) if task in {'return','sequence','ohlc','quantiles'} and finite(pred) and pred>-1 else None
                    side={'BUY':1,'SELL':-1,'NO_TRADE':0}.get(norm.get('direction'))
                    if side is None and forecast_price is not None:
                        side=sign(forecast_price-origin)
                    vote=day['votes'].get(model,{})
                    i=previous[target]
                    priors=inputs['daily'][i-21:i]
                    returns=[abs(y['close']/x['close']-1) for x,y in zip(priors,priors[1:])]
                    recent=returns[-5:]
                    motion=priors[-1]['close']/priors[-6]['close']-1
                    vol_regime='high' if fmean(recent)>=median(returns) else 'low'
                    trend_regime='trending' if abs(motion)>=sum(recent)*.5 else 'directionless'
                    hclose=position_at(day,day['first']+6*3600)
                    recipe=sha256(json.dumps(record.get('modelRecipe'),sort_keys=True).encode()).hexdigest()[:16]
                    r=dict(symbol=symbol,session=target,model=model,configuration=recipe,task=task,
                        archivedDirectionalCandidate=task in direction_tasks,countRoster=model in inputs['forecast']['modelRoster'],
                        forecastCutoff=issued,archiveIssuedAt=record.get('issuedAt'),evidenceMode=record.get('evidenceMode'),
                        forecastTarget=targets[0],forecastAvailableByReplayCutoff=True,forecastClose=forecast_price,
                        predictionDirection=side,fitFactor=vote.get('fitFactor'),originClose=origin,actualClose=realized,
                        actualDirection=sign(realized-origin),end1530= hclose,
                        actualDirectionTo1530=sign(hclose-origin) if hclose else None,
                        trendDirection=sign(motion),prevVarianceRegime=vol_regime,prevTrendRegime=trend_regime,
                        forecastVariance=norm.get('variance'),count=day['count'],median=day['median'])
                    # Keep separately identified recipes at the same historical cutoff.
                    key=(target,recipe)
                    old=best.get(key)
                    if old is None:
                        best[key]=r
                    elif (old['forecastClose'],old['predictionDirection'],old['forecastVariance'])!=(
                            forecast_price,side,r['forecastVariance']):
                        raise ValueError(f'Conflicting completed {symbol} {model} recipe {recipe} at {issued}')
            output.extend(best.values())
    return output
