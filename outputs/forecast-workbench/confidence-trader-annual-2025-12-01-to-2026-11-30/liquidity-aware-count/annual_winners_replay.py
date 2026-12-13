# Entity: Trading
# Relationship: Reproduces saved annual winners and exports matched offline Count sleeve replays.

import gzip
import csv
import json
import mmap
import os
import re
import sqlite3
import sys
import zipfile
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import partial
from math import fsum, isclose, isfinite, log, sqrt
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
import annual_replay as annual
import baseline
import dynamic_policy
from intraday_harvest import (
    adverse_execution_price, monitor, pressure_protective_reset, retained_observations, structural_profit_harvest,
)
from research_strategy import research_strategy
from app.python_models import workbench_bots
from app.python_models.forecast_components import (
    ACTIVE_DIRECTIONAL_MODELS, ACTIVE_VOLATILITY_MODELS, COMPONENTS, supports_position_count,
)
from app.python_models.trade_count import timestamp

FITNESS_WINDOW = 7
_FITNESS7 = {}
_FITNESS7_STATE = {}
FITNESS7_ROSTER = [model for model in ACTIVE_DIRECTIONAL_MODELS if supports_position_count(COMPONENTS[model])]
_LIQUIDITY = {}
_PRICE_TASKS = {'return','sequence','ohlc'}
_F_INPUT_VERSION = 'current-donchian30-wilder10-fitness7-price-median.v1'


def fitness7(ticker, scope, market):
    if ticker not in _FITNESS7:
        _FITNESS7[ticker],_,_FITNESS7_STATE[ticker]=annual.grade(
            ticker,scope,market,fitness_window=FITNESS_WINDOW,model_roster=FITNESS7_ROSTER)
    return _FITNESS7[ticker],_FITNESS7_STATE[ticker]


def as_timestamp(value):
    return value if isinstance(value,datetime) else timestamp(value)


def fee_rate_from_bps(value):
    try:
        basis_points=Decimal(str(value))
    except Exception as error:
        raise ValueError('Transaction fee basis points must be numeric.') from error
    if not basis_points.is_finite() or basis_points<0:
        raise ValueError('Transaction fee basis points must be finite and nonnegative.')
    return basis_points/Decimal(10000)


def archive_fields(path, fields):
    result = {}
    with path.open('rb') as stream, mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as raw:
        for key in fields:
            pattern = re.compile(rb'"'+key.encode()+rb'"\s*:\s*')
            matches = pattern.finditer(raw)
            match = next(matches) if key=='counts' else None
            if match is None:
                for match in matches:
                    pass
            if match is None:
                raise ValueError(f'{key} missing in {path.name}')
            stop = raw.find(b',"bots":',match.end()) if key=='counts' else -1
            result[key] = json.JSONDecoder().raw_decode(raw[match.end():] .decode('utf-8')
                if stop<0 else raw[match.end():stop].decode('utf-8'))[0]
    return result


def winners():
    with (ROOT/'optimization-manifest.json').open(encoding='utf-8') as stream:
        manifest=json.load(stream)
    modes = [c['mode'] for s in manifest['stages'].values() for c in s['configurations']]
    with sqlite3.connect((ROOT/'annual-research.sqlite').as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        rows=list(db.execute('SELECT * FROM simulation WHERE mode IN ('+','.join('?' for _ in modes)+')',modes))
    if len(rows)!=3600 or len({(r['ticker'],r['bot'],r['mode']) for r in rows})!=3600:
        raise ValueError('The annual archive does not contain the complete 3,600 distinct runs.')
    selected=[]
    for ticker in ('SPY','GLD','USO'):
        market=[r for r in rows if r['ticker']==ticker]
        originals={r['bot']:r for r in market if r['mode']=='base'}
        candidates={}
        for r in market:
            if r['mode']=='base' or not originals[r['bot']]['pnl']>0 or not r['pnl']>originals[r['bot']]['pnl']:
                continue
            if r['bot'] not in candidates or (r['pnl'],-modes.index(r['mode'])) > (
                    candidates[r['bot']]['pnl'],-modes.index(candidates[r['bot']]['mode'])):
                candidates[r['bot']]=r
        selected.extend((dict(winner),dict(originals[bot])) for bot,winner in candidates.items())
    return selected


def fill_signature(rows):
    return [(r['session'],r['side'],r['quantity'],r['price'],r['tradeCost']) for r in rows]


def saved_fills(identity):
    with sqlite3.connect((ROOT/'annual-research.sqlite').as_uri()+'?mode=ro',uri=True) as db:
        return db.execute("""SELECT session,side,quantity,price,fee FROM fill WHERE simulation=?
          ORDER BY session,CAST(substr(id,length(simulation)+2) AS INTEGER)""",(identity,)).fetchall()


def save(path,obj):
    with gzip.open(path,'wt',encoding='utf-8') as stream:
        json.dump(obj,stream,ensure_ascii=False,allow_nan=False,default=float)


def evaluate(job):
    winner, original, directory, phase = job
    ticker,name,mode = (winner[k] for k in ('ticker','bot','mode'))
    mode_config = {**annual.MODES,**annual.ADDITIVE_MODES,**annual.KRONOS_MODES}[mode]
    bot=name.removesuffix('/long')
    scope=baseline.read('scope.json')
    old=baseline.read(f'{ticker}-baseline.json')['bots'][name]['base']
    primary=ROOT/f'{ticker}-{len(scope["scoredSessions"])}-session-results.json'
    original_fields=archive_fields(primary,('counts','thresholdTraining'))
    training=original_fields['thresholdTraining'][name]
    if winner['source']!=primary.name:
        training=archive_fields(ROOT/winner['source'],('thresholdTraining',))['thresholdTraining'][name]
    risk={}
    for cutoff,row in baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows'].items():
        normalized=row['volatilityCount']
        risk[as_timestamp(cutoff)]=dict(normalized=normalized,additive=fsum(
            row['models'][m]['forecastVote']*row['models'][m]['fit']['fitFactor']
            for m in scope['volatilityModels']) if normalized is not None else None)
    saved_counts,_=fitness7(ticker,scope,annual.replay.data[ticker]['rows'])
    counts=dict(saved_counts)
    if set(counts)!=set(risk):
        raise ValueError(f'{ticker}: saved Count and volatility dates differ.')
    annual.prepare_ticker(ticker,scope,counts,risk)
    out=Path(directory)/'liquidity-aware-count'/'receipts'
    out.mkdir(exist_ok=True)
    if phase=='baseline':
        if fill_signature(old['allFills'])!=saved_fills(original['id']):
            raise ValueError(f'{ticker}: archived original fill discrepancy')
        receipt_base=dict(ticker=ticker,bot=bot,arm='annual-winner-original',
            positions=old['completedTrades'],openPosition=old.get('openTrade'),
            equity=old['equitySeries'],fills=old['allFills'],reductions=[],
            metrics={'pnl':old['endingEquity']-scope['startingCapital'],
                     'dollar_drawdown':old['maxDrawdown'],'peak_commitment':old['peakExposure']},
            realized=old['realizedNet'],unrealized=old['unrealizedMark'])
        save(out/f'{ticker}--{bot}--annual-winner-original.json.gz',receipt_base)
        _,arms=annual.compare_bot(bot,old,set(),training.copy(),{mode:mode_config})
        result=arms[mode]
        archived_match=(fill_signature(result['allFills'])==saved_fills(winner['id']) and isclose(
            result['endingEquity']-scope['startingCapital'],winner['pnl'],rel_tol=0,abs_tol=.005))
        base=dict(ticker=ticker,bot=bot,arm='annual-winner-count-b',positions=result['completedTrades'],
                  openPosition=result.get('openTrade'),equity=result['equitySeries'],fills=result['allFills'],
                  reductions=[],metrics={'pnl':result['endingEquity']-scope['startingCapital'],
                  'dollar_drawdown':result['maxDrawdown'],'peak_commitment':result['peakExposure']},
                  realized=result['realizedNet'],unrealized=result['unrealizedMark'],rawResult=result,
                  fitnessWindow=FITNESS_WINDOW,archivedFitnessWindow=30,archivedWinnerPnl=winner['pnl'],
                  archivedPolicyReproduced=archived_match,archive=winner)
        save(out/f'{ticker}--{bot}--annual-winner-count-b.json.gz',base)
        save(out.parent/f'annual-winner-settings-{ticker}-{bot.replace("/","-")}.json.gz',
             dict(archive=winner,scope=scope,botSettings=old['settings'],mode=mode,
             modeConfiguration=mode_config,thresholdTraining=training,fitnessWindow=FITNESS_WINDOW,
             fitness7ModelRoster=FITNESS7_ROSTER,savedForecastsOnly=True,retainedCount=original_fields['counts'],
             retainedVolatility={k.isoformat():v for k,v in risk.items()}))
        print(ticker,bot,'B Fitness 7',
              'archive fill/P&L match' if archived_match else
              f'Fitness 7 re-score differs from Fitness 30 archive ({winner["pnl"]:.2f} to {base["metrics"]["pnl"]:.2f})',flush=True)
        return f'{ticker}/{bot} B saved'

    reproduced=json.load(gzip.open(out/f'{ticker}--{bot}--annual-winner-count-b.json.gz','rt',encoding='utf-8'))
    if reproduced.get('archive',{}).get('id')!=winner['id'] or reproduced.get('fitnessWindow')!=FITNESS_WINDOW:
        raise ValueError(f'{ticker}: C/D blocked because B does not match the selected winner and Fitness 7 inputs.')
    if ticker not in _LIQUIDITY:
        _LIQUIDITY[ticker]=retained_observations(ticker,scope,annual.replay.data[ticker]['rows'])
    evidence=_LIQUIDITY[ticker]
    existing=workbench_bots.strategy_for
    for arm,protection in (('C-fixed-25-atr',False),('D-count-protection',True)):
        receipt_arm='annual-winner-count-c' if protection is False else 'annual-winner-count-d'
        receipt_path=out/f'{ticker}--{bot}--{receipt_arm}.json.gz'
        if receipt_path.exists():
            continue
        reductions=[]
        def strategy(*args,**kwargs):
            callback=partial(monitor,ticker,evidence,.25,False,count_protection=protection)
            return research_strategy(existing,{},(),True,reductions,harvest=True,full_harvest=True,
                                     intraday_monitor=callback)(*args,**kwargs)
        with patch.object(workbench_bots,'strategy_for',strategy):
            _,arms=annual.compare_bot(bot,old,set(),training.copy(),{mode:mode_config})
        result=arms[mode]
        fills={r['orderId']:r for r in result['allFills']}
        for reduction in reductions:
            ev=reduction.get('liquidityEvidence')
            if not ev or not isclose(ev['targetQuantity'],reduction['quantity']) or reduction['orderId'] not in fills:
                raise ValueError(f'{ticker}/{arm}: unreconciled reduction')
            if reduction['remainingPosition']<reduction['protectedOpening']:
                raise ValueError(f'{ticker}/{arm}: native shares were reduced')
        receipt=dict(ticker=ticker,bot=bot,arm=receipt_arm,
             positions=result['completedTrades'],openPosition=result.get('openTrade'),equity=result['equitySeries'],
             fills=result['allFills'],reductions=reductions,
             metrics={'pnl':result['endingEquity']-scope['startingCapital'],
                      'dollar_drawdown':result['maxDrawdown'],'peak_commitment':result['peakExposure']},
             realized=result['realizedNet'],unrealized=result['unrealizedMark'],
             fitnessWindow=FITNESS_WINDOW,
             addedCondition=dict(profitableHarvestATR=.25,losingSleeveProtection=protection,
             normalizedPressureThreshold=.10,minimumOccupancy=3),liveEnabled=False,archive=winner)
        save(receipt_path,receipt)
    return f'{ticker}/{bot} C and D saved'


def build_f_shared_inputs(ticker,scope,counts,state,market,*,destination=None,version=_F_INPUT_VERSION,
                          measure_current_zone=True):
    from app.python_models.trading_chart_context import (
        LIQUIDITY_ATR_LENGTH,LIQUIDITY_WINDOWS,_structural_level,current_liquidity_intervals,
        measure_liquidity_intervals,supertrend,
    )
    from os import getenv

    configurations=({row['component']:row['modelRecipe'] for row in state['configurations']}
                    if state is not None else None)
    market_by_cutoff={timestamp(row['availableAfter']):i for i,row in enumerate(market)}
    targets={timestamp(row['availableAfter']):market[i+1] for i,row in enumerate(market[:-1])}
    forecasts={}
    saved_kronos_paths={}
    for model in FITNESS7_ROSTER:
        if COMPONENTS[model].task not in _PRICE_TASKS:
            continue
        path=ROOT/'forecasts'/f'{ticker}-{model}.jsonl'
        if not path.is_file():
            continue
        with path.open(encoding='utf-8') as stream:
            for record in map(json.loads,stream):
                if record.get('status')!='complete':
                    continue
                at=as_timestamp(record.get('studyIssue'))
                if configurations is not None and record.get('modelRecipe')!=configurations.get(model):
                    continue
                if model=='kronos-mini.ohlc' and record.get('timeframe')=='1Day' and record.get('horizon')==1:
                    history_row=record.get('history') or []
                    path_points=[]
                    for lead,point in enumerate((record.get('native') or {}).get('countPath',()),start=1):
                        close=point.get('close')
                        available_after=point.get('availableAfter')
                        path_points.append(dict(lead=lead,
                            close=float(close) if type(close) in (int,float) and isfinite(close) and close>0 else None,
                            availableAfter=available_after,target=point.get('target')))
                    origin_close=(record.get('origin') or {}).get('close')
                    if origin_close is None and history_row:
                        origin_close=history_row[-1].get('close')
                    if type(origin_close) in (int,float) and isfinite(origin_close) and origin_close>0:
                        saved_kronos_paths[at]=dict(originClose=float(origin_close),points=path_points)
                if at not in counts:
                    continue
                if record.get('timeframe')!='1Day' or record.get('horizon')!=1:
                    continue
                target=record.get('targetAvailability') or []
                history=record.get('history') or []
                normalized=record.get('normalized') or {}
                predicted_return=normalized.get('predictedReturn')
                if (not target or not history or type(predicted_return) not in (int,float)
                        or not isfinite(predicted_return) or predicted_return<=-1):
                    continue
                issued_target=as_timestamp(target[0])
                expected_target=as_timestamp(targets[at]['availableAfter']) if at in targets else None
                mark=float(history[-1]['close'])
                if expected_target is None or issued_target!=expected_target:
                    continue
                if abs(mark-float(counts[at].get('referencePrice',mark)))>.005:
                    continue
                closes=[point.get('close') for point in (record.get('native') or {}).get('countPath',())]
                path_closes=[float(value) for value in closes if type(value) in (int,float) and isfinite(value) and value>0]
                predicted_close=(path_closes[0] if model=='kronos-mini.ohlc' and path_closes
                                 else mark*(1+predicted_return))
                path_points=[point for point in (record.get('native') or {}).get('countPath',())
                    if type(point.get('close')) in (int,float) and isfinite(point['close']) and point['close']>0]
                forecasts.setdefault(at,{})[model]=dict(close=predicted_close,path=path_closes,
                    horizonPoints=path_points if model=='kronos-mini.ohlc' else [])

    from research_evidence import weighted_groups
    kronos_fitness_policy=json.load(gzip.open(
        ROOT/'standardized-kronos-count'/'validated-inputs.json.gz','rt',encoding='utf-8'))['policy']
    half_life=float(kronos_fitness_policy['half_life'])
    weight_unit=kronos_fitness_policy.get('fitness_decay_unit','observations')
    latest_share=(1/3 if kronos_fitness_policy.get('fitness_latest_share')=='one_third' else None)
    kronos_outcomes={lead:[] for lead in range(1,8)}
    for issue,forecast in saved_kronos_paths.items():
        for point in forecast['points']:
            lead=point['lead']
            if lead>7 or point.get('close') is None or not point.get('availableAfter'):
                continue
            target_time=timestamp(point['availableAfter'])
            target_index=market_by_cutoff.get(target_time)
            if target_index is None or target_time<=issue:
                continue
            actual=float(market[target_index]['close'])
            predicted_direction=(forecast['originClose']<point['close'])-(forecast['originClose']>point['close'])
            actual_direction=(forecast['originClose']<actual)-(forecast['originClose']>actual)
            kronos_outcomes[lead].append(dict(issue=issue,target=target_time,
                correct=int(predicted_direction==actual_direction)))
    for outcomes in kronos_outcomes.values():
        outcomes.sort(key=lambda row:(row['target'],row['issue']))

    def horizon_fitness(cutoff,lead,saved_value):
        evidences=(saved_value or {}).get('evidenceIds') or []
        saved_fit=(saved_value or {}).get('fitFactor')
        resolved=(saved_value or {}).get('resolved',0)
        causal_evidence=bool(evidences) and all(
            evidence.get('target') and as_timestamp(evidence['target'])<=cutoff for evidence in evidences)
        if (type(saved_fit) in (int,float) and isfinite(saved_fit) and 0<=saved_fit<=1
                and resolved>=7 and len(evidences)>=7 and causal_evidence):
            return float(saved_fit),'saved-horizon-fitness7',7
        history=[row for row in kronos_outcomes[lead]
                 if row['target']<=cutoff and row['issue']<cutoff][-7:]
        if len(history)<7:
            return None,'insufficient-seven-resolved-horizon-outcomes',len(history)
        rows=[(row['target'].isoformat(),row['correct'],row['issue'].isoformat()) for row in history]
        weighted=weighted_groups([rows],half_life,unit=weight_unit,latest_share=latest_share)
        value=fsum(float(item[1])*weight for item,weight in weighted)
        return min(1.,max(0.,value)),'calculated-saved-horizon-fitness7',7

    five_minute={}
    for suffix in ('','-holdout','-annual-prefix'):
        path=ROOT/'liquidity-aware-count'/f'{ticker}-five-minute-liquidity-observations{suffix}.json'
        if not path.is_file():
            continue
        archive=json.loads(path.read_text(encoding='utf-8'))
        if tuple(archive.get(key) for key in ('symbol','feed','sourceTimeframe','adjustment'))!=(
                ticker,scope['feed'],'5Min','raw'):
            continue
        for day,bars in archive.get('sessions',{}).items():
            five_minute.setdefault(day,bars)

    volatility_path=ROOT/'liquidity-aware-count'/'single-volatility-candidates.csv'
    volatility_rows={}
    with volatility_path.open(newline='',encoding='utf-8') as stream:
        for row in csv.DictReader(stream):
            if row.get('ticker')==ticker and row.get('model') in ACTIVE_VOLATILITY_MODELS:
                volatility_rows.setdefault(timestamp(row['origin']),{})[row['model']]=row

    from collections import deque
    recent_errors=deque(maxlen=30)
    forecast_to_resolve=None
    output={}
    try: approach_percent=float(getenv('QUANT_LIQUIDITY_APPROACH_PERCENT','25'))
    except ValueError: approach_percent=25.
    if not 0<approach_percent<=100: approach_percent=25.
    try: approach_split=float(getenv('QUANT_LIQUIDITY_APPROACH_SPLIT','.50'))
    except ValueError: approach_split=.50
    if not 0<approach_split<1: approach_split=.50
    for cutoff,count in sorted(counts.items()):
        index=market_by_cutoff.get(as_timestamp(cutoff))
        if index is None:
            output[as_timestamp(cutoff).isoformat()]={'status':'missing','reason':'No saved completed daily bar at Count cutoff.'}
            continue
        market_row=market[index]
        if forecast_to_resolve and forecast_to_resolve['session']==market_row['session']:
            recent_errors.append(abs(float(market_row['close'])-forecast_to_resolve['price'])/forecast_to_resolve['atr'])

        votes={row['component']:row for row in count.get('votes',()) if row.get('component') in FITNESS7_ROSTER}
        available_fitness_weight=fsum(float(vote['fitFactor']) for vote in votes.values()
            if type(vote.get('fitFactor')) in (int,float) and isfinite(vote['fitFactor'])
            and vote['fitFactor']>0 and vote.get('prediction') in (-1,0,1)
            and type(vote.get('contribution')) in (int,float) and isfinite(vote['contribution']))
        price_values=forecasts.get(as_timestamp(cutoff),{})
        saved_prices=[]
        for model in FITNESS7_ROSTER:
            if COMPONENTS[model].task not in _PRICE_TASKS:
                continue
            price=price_values.get(model,{}).get('close')
            if type(price) in (int,float) and isfinite(price) and price>0:
                saved_prices.append((model,float(price)))
        predicted_close=median(price for _,price in saved_prices) if saved_prices else None
        median_models=[model for model,_ in saved_prices]
        median_prices={model:price for model,price in saved_prices}
        other=[row for model,row in votes.items() if model!='kronos-mini.ohlc'
               and type(row.get('fitFactor')) in (int,float) and isfinite(row['fitFactor'])
               and row['fitFactor']>0 and type(row.get('prediction')) in (int,float)
               and isfinite(row['prediction'])]
        other_weight=fsum(float(row['fitFactor']) for row in other)
        other_normalized=(fsum(float(row['contribution']) for row in other)/other_weight if other_weight else None)
        consensus_side=1 if other_normalized is not None and other_normalized>0 else (
            -1 if other_normalized is not None and other_normalized<0 else 0)
        kronos=votes.get('kronos-mini.ohlc',{})
        later={str(row['lead']):row.get('vote') for row in kronos.get('futureVotes',())
               if row.get('lead') in range(2,8) and row.get('vote') in (-1,0,1)}
        saved_future={str(row['lead']):row for row in kronos.get('futureVotes',())
                      if row.get('lead') in range(2,8)}
        kronos_horizon_fitness={}
        kronos_horizon_fitness_sources={}
        kronos_horizon_fitness_observations={}
        decision_cutoff=as_timestamp(cutoff)
        for lead in range(1,8):
            saved_value=kronos if lead==1 else saved_future.get(str(lead))
            fit_value,fit_source,fit_observations=horizon_fitness(decision_cutoff,lead,saved_value)
            kronos_horizon_fitness[str(lead)]=fit_value
            kronos_horizon_fitness_sources[str(lead)]=fit_source
            kronos_horizon_fitness_observations[str(lead)]=fit_observations
        kronos_fit=kronos_horizon_fitness['1']
        kronos_fit_valid=type(kronos_fit) in (int,float) and isfinite(kronos_fit) and 0<=kronos_fit<=1
        kronos_fit=float(kronos_fit) if kronos_fit_valid else 0.
        kronos_lead1=kronos.get('vote')
        path_closes=price_values.get('kronos-mini.ohlc',{}).get('path',[])
        mark=float(market_row['close'])
        aligned_path=[price for price in path_closes[1:7] if consensus_side and
                      (1 if price>mark else -1 if price<mark else 0)==consensus_side]

        selected=market[max(0,index-LIQUIDITY_WINDOWS['current']+1):index+1]
        current,current_selected=_structural_level(selected,'1Day',LIQUIDITY_WINDOWS['current'])
        # ATR stays continuous from the saved warmup history; Donchian only selects the boundary.
        atr_history=market[:index+1]
        atr_result=supertrend(atr_history,length=LIQUIDITY_ATR_LENGTH) if current['status']=='available' else None
        atr=(atr_result['points'][-1]['atr'] if atr_result and atr_result.get('status')=='available' else None)
        zone_audit=dict(status='unavailable',reason=current.get('reason','Donchian/ATR unavailable'),
                        donchianBars=LIQUIDITY_WINDOWS['current'],atrLength=LIQUIDITY_ATR_LENGTH,
                        atrSmoothing='Wilder RMA',approachPercent=approach_percent,approachSplit=approach_split)
        band={'resistance':None,'support':None}
        if current.get('status')=='available' and atr is not None and atr>0:
            start=timestamp(current_selected[0]['timestamp'])
            bars=[]
            for daily in current_selected:
                for bar in five_minute.get(daily['session'],()):
                    bar_start=timestamp(bar['timestamp'])
                    bar_end=timestamp(bar['availableAfter'])
                    if bar_start>=start and bar_end<=as_timestamp(cutoff) and bar_end-bar_start==timedelta(minutes=5):
                        bars.append(bar)
            floor=min((float(row['low']) for row in bars),default=float(current['low']))
            ceiling=max((float(row['high']) for row in bars),default=float(current['high']))
            band={'resistance':dict(low=float(current['high']),high=float(current['high']),source='current Donchian HH'),
                  'support':dict(low=float(current['low']),high=float(current['low']),source='current Donchian LL')}
            if measure_current_zone:
                intervals=current_liquidity_intervals(current,atr,floor,ceiling)
                measurements=(measure_liquidity_intervals(bars,intervals,include_visits=True)['candles']
                              if bars and intervals else [])
                zone_audit=dict(status='available',donchianBars=LIQUIDITY_WINDOWS['current'],
                    atrLength=LIQUIDITY_ATR_LENGTH,atrSmoothing='Wilder RMA',approachPercent=approach_percent,
                    approachSplit=approach_split,donchianHigh=float(current['high']),donchianLow=float(current['low']),
                    atr=float(atr),actualHigh=ceiling,actualLow=floor,fiveMinuteBars=len(bars),
                    intervals=intervals,measurements=measurements,bufferAppliedAtr=.25,bufferAppliedOnce=True)
            else:
                zone_audit=dict(status='available',donchianBars=LIQUIDITY_WINDOWS['current'],
                    atrLength=LIQUIDITY_ATR_LENGTH,atrSmoothing='Wilder RMA',approachPercent=approach_percent,
                    approachSplit=approach_split,donchianHigh=float(current['high']),donchianLow=float(current['low']),
                    atr=float(atr),actualHigh=ceiling,actualLow=floor,fiveMinuteBars=len(bars),
                    intervals=[],measurements=[],bufferAppliedAtr=.25,bufferAppliedOnce=True,
                    measurementDeferred='shared multi-structure zone calculation')
        vol=volatility_rows.get(as_timestamp(cutoff),{})
        volatility_audit={}
        exponent=0.
        for model in ACTIVE_VOLATILITY_MODELS:
            candidate=vol.get(model)
            if candidate is None:
                volatility_audit[model]=dict(qualified=False,missing=True,contribution=0.)
                continue
            qualified=candidate.get('qualified')=='True'
            vote,fit=candidate.get('vote'),candidate.get('fit')
            if qualified and (not vote or not fit):
                raise ValueError(f'{ticker}: qualified {model} lacks vote/fitness at {cutoff}')
            contribution=float(vote)*float(fit) if qualified else 0.
            exponent+=contribution
            volatility_audit[model]=dict(qualified=qualified,missing=False,vote=int(vote),
                fitness=float(fit),weightedVote=contribution)
        volatility=max(.5,min(2.,2.**exponent))
        if predicted_close is not None and atr is not None and atr>0 and index+1<len(market):
            forecast_to_resolve=dict(session=market[index+1]['session'],price=predicted_close,atr=atr)
        output[as_timestamp(cutoff).isoformat()]=dict(
            status='available' if band['resistance'] and band['support'] else 'partial',
            d=count.get('directionalCount'),mark=mark,atr=atr,band=band,
            predictedClose=predicted_close,
            availableFitnessWeight=available_fitness_weight,
            immediateCountValid=(type(count.get('directionalCount')) in (int,float)
                and isfinite(count['directionalCount'])
                and any(type(v.get('fitFactor')) in (int,float) and isfinite(v['fitFactor'])
                        and v.get('prediction') is not None for v in votes.values())),
            consensusError=median(recent_errors) if len(recent_errors)>=7 else None,
            other15Normalized=other_normalized,consensusSide=consensus_side,kronosFitness=kronos_fit,
            kronosFitnessValid=kronos_fit_valid,kronosLead1Vote=kronos_lead1,
            kronosLaterVotes=later,kronosLead1Close=(path_closes[0] if path_closes else None),
            kronosForecastPath=path_closes[1:7],
            kronosHorizonFitness=kronos_horizon_fitness,
            kronosHorizonFitnessSources=kronos_horizon_fitness_sources,
            kronosHorizonFitnessObservations=kronos_horizon_fitness_observations,
            qualifiedVolatility=volatility,alignedPath=aligned_path,
            forecastMedianModels=median_models,forecastMedianPrices=median_prices,
            forecastMedianMissingPriceModels=[m for m in FITNESS7_ROSTER
                if COMPONENTS[m].task in _PRICE_TASKS and m not in median_prices],
            forecastPriceMethod='ordinary median of eligible saved 1Day horizon-1 closing prices',
            zoneAudit=zone_audit,
            volatilityAudit={**volatility_audit,'weightedTotal':exponent,'combinedMultiplier':volatility},
        )
    destination=Path(destination) if destination is not None else (
        ROOT/'liquidity-aware-count'/f'annual-winner-F-shared-inputs-{ticker}.json.gz')
    destination.parent.mkdir(parents=True,exist_ok=True)
    save(destination,dict(version=version,ticker=ticker,fitnessWindow=FITNESS_WINDOW,
        modelRoster=FITNESS7_ROSTER,priceOutputModels=[m for m in FITNESS7_ROSTER if COMPONENTS[m].task in _PRICE_TASKS],
        noPointPriceModels=[m for m in FITNESS7_ROSTER if COMPONENTS[m].task not in _PRICE_TASKS],
        savedForecastsOnly=True,fitness7Counts={as_timestamp(key).isoformat():value for key,value in counts.items()},
        origins=output))
    return destination


def attach_saved_kronos_lead1_close(ticker,market,shared):
    """Attach lead-1 price from the already saved Kronos path; never infer a forecast."""
    path=ROOT/'forecasts'/f'{ticker}-kronos-mini.ohlc.jsonl'
    if not path.is_file():
        return {'status':'unavailable','reason':'saved-kronos-price-path-missing','attached':0}
    next_bar={as_timestamp(row['availableAfter']):market[index+1]
        for index,row in enumerate(market[:-1])}
    attached=0
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            record=json.loads(line)
            if (record.get('component')!='kronos-mini.ohlc' or record.get('status')!='complete'
                    or record.get('timeframe')!='1Day' or record.get('horizon')!=1):
                continue
            cutoff=as_timestamp(record.get('cutoff'))
            origin=shared.get('origins',{}).get(cutoff.isoformat())
            if origin is None:
                continue
            expected=next_bar.get(cutoff)
            targets=record.get('targetAvailability') or []
            if (expected is None or not targets or as_timestamp(targets[0])!=as_timestamp(expected['availableAfter'])
                    or as_timestamp(record.get('issuedAt'))!=cutoff):
                continue
            closes=[point.get('close') for point in (record.get('native') or {}).get('countPath',())]
            closes=[float(value) for value in closes if type(value) in (int,float) and isfinite(value) and value>0]
            if len(closes)<2:
                continue
            origin['kronosLead1Close']=closes[0]
            saved_later=origin.get('kronosForecastPath') or []
            if saved_later and not isclose(float(saved_later[0]),closes[1],rel_tol=0,abs_tol=1e-8):
                raise ValueError(f'{ticker}: saved Kronos lead-2 price does not reconcile at {cutoff.isoformat()}')
            attached+=1
    return {'status':'available','path':str(path.relative_to(ROOT)),'attached':attached,
        'semantics':'saved current-origin Kronos countPath[0] lead 1 and [1] lead 2; no new inference'}


def select_nearest_structure(candidates,side,price):
    eligible=[row for row in candidates if row.get('price') is not None
              and isfinite(row['price']) and (row['price']>=price if side>0 else row['price']<=price)]
    if not eligible:
        return dict(wall=None,sources=[],eligible=[])
    wall=min(row['price'] for row in eligible) if side>0 else max(row['price'] for row in eligible)
    coincident=[row for row in eligible if isclose(row['price'],wall,rel_tol=0,abs_tol=1e-8)]
    return dict(wall=wall,sources=[row['source'] for row in coincident],eligible=eligible)


def final_structural_zones(upper,lower,atr):
    if type(atr) not in (int,float) or not isfinite(atr) or atr<=0:
        return []
    harvest_depth=.25*float(atr)
    liquidity_depth=.125*float(atr)
    zones=[]
    for candidate in upper:
        level=candidate.get('price')
        if level is None or not isfinite(level):
            continue
        source=candidate['source']
        zones.extend([
            dict(id=f'{source}:upper-harvest',source=source,direction='upper',zoneType='harvest',
                 rawLevel=level,low=level-harvest_depth,high=level-liquidity_depth,
                 harvestEntryBoundary=level-harvest_depth,structuralAvailableAfter=candidate.get('availableAfter')),
            dict(id=f'{source}:upper-liquidity',source=source,direction='upper',zoneType='liquidity',
                 rawLevel=level,low=level-liquidity_depth,high=level,
                 structuralAvailableAfter=candidate.get('availableAfter')),
        ])
    for candidate in lower:
        level=candidate.get('price')
        if level is None or not isfinite(level):
            continue
        source=candidate['source']
        zones.extend([
            dict(id=f'{source}:lower-liquidity',source=source,direction='lower',zoneType='liquidity',
                 rawLevel=level,low=level,high=level+liquidity_depth,
                 structuralAvailableAfter=candidate.get('availableAfter')),
            dict(id=f'{source}:lower-harvest',source=source,direction='lower',zoneType='harvest',
                 rawLevel=level,low=level+liquidity_depth,high=level+harvest_depth,
                 harvestEntryBoundary=level+harvest_depth,structuralAvailableAfter=candidate.get('availableAfter')),
        ])
    return zones


def final_outer_breakout_zones(upper,lower,floor,ceiling):
    highs=[row['price'] for row in upper if row.get('price') is not None and isfinite(row['price'])]
    lows=[row['price'] for row in lower if row.get('price') is not None and isfinite(row['price'])]
    if not highs or not lows:
        return []
    outer_high=max(highs)
    outer_low=min(lows)
    zones=[]
    if ceiling is not None and isfinite(ceiling) and ceiling>outer_high:
        zones.append(dict(id='OuterHigh:breakout',source='OuterHigh',direction='upper',zoneType='breakout',
            rawLevel=outer_high,low=outer_high,high=ceiling,
            constituentSources=sorted(row['source'] for row in upper if row.get('price')==outer_high)))
    if floor is not None and isfinite(floor) and floor<outer_low:
        zones.append(dict(id='OuterLow:breakout',source='OuterLow',direction='lower',zoneType='breakout',
            rawLevel=outer_low,low=floor,high=outer_low,
            constituentSources=sorted(row['source'] for row in lower if row.get('price')==outer_low)))
    return zones


def attach_final_zone_reference_intensities(origins):
    from collections import defaultdict, deque
    histories=defaultdict(lambda:deque(maxlen=60))
    for cutoff,row in sorted(origins.items(),key=lambda item:as_timestamp(item[0])):
        structure=row.get('structures') or {}
        groups={group['id']:group for group in structure.get('zoneMeasurementGroups',())}
        samples=[]
        seen=set()
        for zone in structure.get('zones',()):
            key=(zone.get('source'),zone.get('direction'),zone.get('zoneType'))
            history=histories[key]
            zone['referenceIntensity']=median(history) if len(history)>=20 else None
            zone['referenceIntensityObservations']=len(history)
            group_id=zone.get('measurementGroupId')
            group=groups.get(group_id) or {}
            measure=group.get('sharedMeasurement') or {}
            intensity=measure.get('intensity')
            occupancy=measure.get('occupiedIntervals')
            sample_key=(key,group_id)
            if (group_id and sample_key not in seen and type(intensity) in (int,float)
                    and isfinite(intensity) and intensity>0 and type(occupancy) in (int,float) and occupancy>=3):
                seen.add(sample_key)
                samples.append((key,float(intensity)))
        for key,intensity in samples:
            histories[key].append(intensity)


def merge_final_zone_intervals(zone_descriptors):
    groups=[]
    for descriptor in sorted(zone_descriptors,key=lambda zone:(zone['low'],zone['high'],zone['id'])):
        if groups and descriptor['low']<groups[-1]['high'] and not isclose(
                descriptor['low'],groups[-1]['high'],rel_tol=0,abs_tol=1e-9):
            group=groups[-1]
            group['high']=max(group['high'],descriptor['high'])
            group['members'].append(descriptor['id'])
            group['sources']=sorted(set(group['sources']+[descriptor['source']]))
            group['directions']=sorted(set(group['directions']+[descriptor['direction']]))
        else:
            groups.append(dict(id=f'zone-union-{len(groups)}',low=descriptor['low'],high=descriptor['high'],
                members=[descriptor['id']],sources=[descriptor['source']],directions=[descriptor['direction']]))
    return groups


def select_active_harvest_zone(structure,side,price):
    """Select the nearest not-yet-crossed structural wall and its shared measured Harvest zone."""
    candidates=structure.get('upperCandidates' if side>0 else 'lowerCandidates',())
    selected=select_nearest_structure(candidates,side,price)
    if selected['wall'] is None:
        return None
    direction='upper' if side>0 else 'lower'
    active=next((zone for zone in structure.get('zones',())
        if zone.get('direction')==direction and zone.get('zoneType')=='harvest'
        and zone.get('source') in selected['sources']
        and isclose(zone.get('rawLevel',float('nan')),selected['wall'],rel_tol=0,abs_tol=1e-8)),None)
    if active is None:
        raise ValueError(f"Structural wall {selected['wall']} has no corresponding {direction} Harvest zone.")
    groups={group['id']:group for group in structure.get('zoneMeasurementGroups',())}
    return {**active,'sharedMeasurementGroup':groups.get(active.get('measurementGroupId'))}


def build_final_structure_inputs(ticker,market,shared,feed):
    from zones import weekly_bars
    from app.python_models.trading_chart_context import (
        LIQUIDITY_ATR_LENGTH, LIQUIDITY_WINDOWS, market_memory_structure, measure_liquidity_intervals,
    )
    study=ROOT/'liquidity-aware-count'
    five_minute={}
    for suffix in ('','-holdout','-annual-prefix'):
        path=study/f'{ticker}-five-minute-liquidity-observations{suffix}.json'
        if not path.is_file():
            continue
        archive=json.loads(path.read_text(encoding='utf-8'))
        if tuple(archive.get(key) for key in ('symbol','feed','sourceTimeframe','adjustment'))!=(
                ticker,feed,'5Min','raw'):
            continue
        for day,bars in archive.get('sessions',{}).items():
            five_minute.setdefault(day,bars)

    hourly_path=study/f'{ticker}-hourly.json'
    if not hourly_path.is_file():
        raise ValueError(f'{ticker}: saved hourly structural observations are unavailable.')
    hourly_archive=json.loads(hourly_path.read_text(encoding='utf-8'))
    if (hourly_archive.get('symbol'),hourly_archive.get('feed'),hourly_archive.get('profileTimeframe'))!=(
            ticker,feed,'1Hour'):
        raise ValueError(f'{ticker}: saved hourly structural archive does not match the annual feed.')
    hourly=[bar for sessions in hourly_archive.get('sessions',{}).values() for bar in sessions]
    hourly.sort(key=lambda bar:as_timestamp(bar['timestamp']))
    weeks=list(weekly_bars(market))
    memory_by_cutoff={}
    for index,daily in enumerate(market):
        if index<LIQUIDITY_WINDOWS['current']-1:
            continue
        cutoff=as_timestamp(daily['availableAfter'])
        memory=market_memory_structure(market[:index+1],weeks,hourly,cutoff.isoformat())
        if memory.get('status')!='available':
            memory_by_cutoff[cutoff.isoformat()]={**memory,'observedPrice':float(daily['close']),
                'fiveMinuteBars':0,'zoneMeasurementStatus':'unavailable'}
            continue
        start=as_timestamp(memory['measurementStart'])
        bars=[bar for session_rows in five_minute.values() for bar in session_rows
            if as_timestamp(bar['timestamp'])>=start and as_timestamp(bar['availableAfter'])<=cutoff
            and as_timestamp(bar['availableAfter'])-as_timestamp(bar['timestamp'])==timedelta(minutes=5)]
        groups=memory['measurementGroups']
        intervals=[dict(id=group['id'],
            side='lower' if 'lower' in group['directions'] and 'upper' not in group['directions'] else 'upper',
            low=group['low'],high=group['high']) for group in groups]
        measured=(measure_liquidity_intervals(bars,intervals,include_visits=True)
                  if bars and intervals else dict(status='unavailable',reason='No completed five-minute measurements.',candles=[]))
        measured_by_id={item['id']:item for item in measured.get('candles',())}
        for group in groups:
            item=measured_by_id.get(group['id'])
            group['sharedMeasurement']=item
            group['measurementStatus']='available' if item else measured.get('reason','No observed occupancy.')
        for region in memory['regions']:
            group=next(group for group in groups if group['id']==region['measurementGroupId'])
            region['sharedMeasurementGroup']=group
        memory_by_cutoff[cutoff.isoformat()]={**memory,
            'observedPrice':float(daily['close']),
            'donchianHigh':memory['currentHigh'],'donchianLow':memory['currentLow'],
            'previousDailySession':daily['session'],'previousDailyHigh':float(daily['high']),
            'previousDailyLow':float(daily['low']),
            'swingHigh':(memory.get('confirmedSwingHigh') or {}).get('price'),
            'swingHighConfirmedAt':(memory.get('confirmedSwingHigh') or {}).get('availableAfter'),
            'swingLow':(memory.get('confirmedSwingLow') or {}).get('price'),
            'swingLowConfirmedAt':(memory.get('confirmedSwingLow') or {}).get('availableAfter'),
            'previousWeeklySession':memory.get('previousWeekAvailableAfter'),
            'previousWeeklyHigh':memory.get('previousWeekHigh'),
            'previousWeeklyLow':memory.get('previousWeekLow'),
            'selectedLong':select_nearest_structure(
                memory.get('upperCandidates',()),1,float(daily['close'])),
            'selectedShort':select_nearest_structure(
                memory.get('lowerCandidates',()),-1,float(daily['close'])),
            'zoneMeasurementStatus':measured.get('status'),
            'fiveMinuteBars':len(bars),
            'measurementSource':'saved-five-minute-OHLCV-overlap-allocation'}

    for cutoff_key,row in shared['origins'].items():
        structure=memory_by_cutoff.get(as_timestamp(cutoff_key).isoformat())
        if structure is None:
            row['structures']=dict(status='missing',reason='No causal Market Memory structure at cutoff.')
        else:
            row['structures']=structure
        row['fDonchianBand']=row.get('band')
    shared['version']='confidence-count-final-market-memory-v3'
    shared['structuresPerCutoff']=True
    shared['marketMemoryHistoryByCutoff']=memory_by_cutoff
    shared['zoneGeometry']='8 weekly / 30 daily / 30 hourly; inner liquidity from lower, yesterday, swing and previous-week candidates; 25% ATR Harvest; structural outer Breakout; Trade Zone between harvest boundaries'
    return shared

def independent_intensity_reference(previous_measurements):
    valid=[float(row['intensity']) for row in previous_measurements
        if type(row.get('intensity')) in (int,float) and isfinite(row['intensity']) and row['intensity']>0]
    return float(median(valid[-20:])) if len(valid)>=20 else None


def qualified_volume_pressure_state(qualified,position_aligned_pressure):
    if not qualified or position_aligned_pressure is None or not isfinite(position_aligned_pressure):
        return 'UNQUALIFIED'
    if position_aligned_pressure>=.10:
        return 'AGREEING'
    if position_aligned_pressure<=-.10:
        return 'OPPOSING'
    return 'NEUTRAL'


def build_intraday_momentum_inputs(market,retained,memory_by_cutoff,*,assessment_minutes=None):
    from collections import defaultdict, deque
    from datetime import time
    from zoneinfo import ZoneInfo
    from app.python_models.trading_chart_context import measure_liquidity_intervals

    zone=ZoneInfo('America/New_York')
    by_session={row['session']:index for index,row in enumerate(market)}
    decision_times=[time(h,m) for h,m in ((10,30),(11,0),(11,30),(12,0),(12,30),(13,0),
        (13,30),(14,0),(14,30),(15,0),(15,30))]
    if assessment_minutes is not None:
        decision_times=[time(*divmod(minute,60)) for minute in range(570+assessment_minutes,960,assessment_minutes)]
    pressure_history=defaultdict(lambda:deque(maxlen=20))
    opening_volume_history=deque(maxlen=20)
    opening_volatility_history=deque(maxlen=20)
    output={}

    def prefix_measurement(bars,regions,session,window_key):
        intervals=[dict(id=region['id'],side=region['side'] if region.get('side') in ('upper','lower') else 'upper',
            low=float(region['low']),high=float(region['high'])) for region in regions]
        measured=measure_liquidity_intervals(bars,intervals,include_visits=True) if intervals else {'candles':[]}
        by_id={row['id']:row for row in measured.get('candles',())}
        pressure={}
        trade_diagnostic=None
        for region in regions:
            item=by_id.get(region['id'])
            width=float(region['high'])-float(region['low'])
            occupancy=int(item.get('occupiedIntervals',0)) if item else 0
            volume=float(item.get('volume',0.)) if item else 0.
            buy=float(item.get('upVolume',0.)) if item else 0.
            sell=float(item.get('downVolume',0.)) if item else 0.
            denominator=occupancy*width
            intensity=volume/denominator if denominator>0 and volume>0 else None
            metric=dict(regionId=region['id'],zoneIdentity=f"{region['side']}-{region['regionType']}",
                regionType=region['regionType'],side=region['side'],low=float(region['low']),
                high=float(region['high']),width=width,buyVolume=buy,sellVolume=sell,
                totalVolume=volume,netDirectionalVolume=buy-sell,occupancy=occupancy,
                exposureDenominator=denominator,intensity=intensity,
                measurementValid=bool(item and width>0 and volume>0),
                intensityMethod='allocated volume / summed zone width for occupied observations')
            if region['regionType']=='trade-zone':
                metric['usage']='diagnostic-only; no execution pressure status'
                trade_diagnostic=metric
                continue
            identity=(window_key,region['side'],region['regionType'])
            history=pressure_history[identity]
            reference=independent_intensity_reference(history)
            relative=intensity/reference if intensity is not None and reference is not None and reference>0 else None
            occupancy_ok=bool(item and width>0 and volume>0 and occupancy>=3)
            direction_ok=bool(item and volume>0 and buy>=0 and sell>=0 and buy+sell>0)
            intensity_ok=bool(occupancy_ok and reference is not None and relative is not None and relative>=1.0)
            qualified=bool(occupancy_ok and intensity_ok and direction_ok)
            reasons=[]
            if not item or width<=0 or volume<=0: reasons.append('missing-current-zone-volume-or-width')
            if occupancy<3: reasons.append('insufficient-occupancy')
            if len(history)<20: reasons.append('insufficient-history')
            if reference is None: reasons.append('invalid-independent-reference')
            if relative is None: reasons.append('relative-intensity-unavailable')
            elif relative<1.0: reasons.append('below-independent-reference-intensity')
            if not direction_ok: reasons.append('invalid-directional-volume')
            imbalance=(buy-sell)/(buy+sell) if direction_ok else None
            metric.update(referenceStatus='qualified' if reference is not None else 'insufficient-history',
                referenceSampleCount=len(history),
                referenceSamples=[dict(session=x['session'],intensity=x['intensity']) for x in history],
                relativeIntensity=relative,occupancyQualified=occupancy_ok,
                intensityQualified=intensity_ok,validDirectionalVolume=direction_ok,qualified=qualified,
                marketDirectionalPressure=imbalance,
                pressureStateLong=qualified_volume_pressure_state(qualified,imbalance),
                pressureStateShort=qualified_volume_pressure_state(qualified,-imbalance if imbalance is not None else None),
                qualificationReasons=reasons)
            pressure[region['id']]=metric
            # Add this observation only after calculating its own reference.
            if occupancy_ok and direction_ok and intensity is not None and isfinite(intensity) and intensity>0:
                history.append(dict(session=session,intensity=float(intensity)))
        return pressure,trade_diagnostic,measured

    def contacts_for(prefix,regions):
        contacts=[]
        for region in regions:
            touched=[sample for sample in prefix if sample[0]['high']>=region['low'] and sample[0]['low']<=region['high']]
            if touched:
                contacts.append(dict(regionId=region['id'],regionType=region['regionType'],side=region['side'],
                    occupiedBars=len(touched),firstContact=touched[0][1].isoformat(),lastContact=touched[-1][2].isoformat()))
        return contacts

    for session,index in sorted(by_session.items(),key=lambda item:item[1]):
        if index<1 or session not in retained:
            continue
        cutoff=as_timestamp(market[index-1]['availableAfter']).isoformat()
        memory=memory_by_cutoff.get(cutoff)
        if not memory or memory.get('status')!='available':
            output[session]=dict(status='missing-market-memory',cutoff=cutoff)
            continue
        samples=retained[session][3]
        regular=[sample for sample in samples if sample[1].astimezone(zone).time()>=time(9,30)
            and sample[2].astimezone(zone).time()<=time(16,0)]
        opening=[sample for sample in regular if sample[1].astimezone(zone).time()>=time(9,30)
            and sample[2].astimezone(zone).time()<=time(10,0)]
        if len(opening)!=6 or opening[0][1].astimezone(zone).time()!=time(9,30) or opening[-1][2].astimezone(zone).time()!=time(10,0):
            output[session]=dict(status='incomplete-opening-range',cutoff=cutoff,openingBars=len(opening))
            continue
        previous_close=float(market[index-1]['close'])
        opening_open=float(opening[0][0]['open'])
        opening_close=float(opening[-1][0]['close'])
        opening_returns=[]
        prior=opening_open
        for sample in opening:
            close=float(sample[0]['close'])
            if prior>0 and close>0: opening_returns.append(log(close/prior))
            prior=close
        opening_variance=fsum(value*value for value in opening_returns)
        opening_volatility=sqrt(opening_variance)
        opening_volume=fsum(float(sample[0]['volume']) for sample in opening)
        volume_reference=median(opening_volume_history) if len(opening_volume_history)>=20 else None
        volatility_reference=median(opening_volatility_history) if len(opening_volatility_history)>=20 else None
        opening_range=dict(start='09:30',end='10:00',completedBars=6,previousOfficialClose=previous_close,
            actualOpen=opening_open,high=max(float(sample[0]['high']) for sample in opening),
            low=min(float(sample[0]['low']) for sample in opening),completionPrice=opening_close,
            openingMomentum=(opening_close-previous_close)/previous_close if previous_close else None,
            openToCompletionReturn=(opening_close-opening_open)/opening_open if opening_open else None,
            actualVolume=opening_volume,realizedVariance=opening_variance,
            realizedVolatility=sqrt(opening_variance),previous20VolumeMedian=volume_reference,
            relativeVolume=opening_volume/volume_reference if volume_reference and volume_reference>0 else None,
            previous20RealizedVolatilityMedian=volatility_reference,
            relativeRealizedVolatility=opening_volatility/volatility_reference
                if volatility_reference and volatility_reference>0 else None,
            volumeReferenceCount=len(opening_volume_history),volatilityReferenceCount=len(opening_volatility_history),
            diagnosticOnly=True,currentSampleExcludedFromReferences=True)
        if opening_volume>0: opening_volume_history.append(opening_volume)
        if opening_volatility>0: opening_volatility_history.append(opening_volatility)

        regions=memory.get('regions',())
        regular_close=regular[-1][2].astimezone(zone).time() if regular else None
        if regular_close is None:
            output[session]=dict(status='missing-regular-session-bars',cutoff=cutoff,openingRange=opening_range)
            continue
        end_time=(datetime.combine(as_timestamp(market[index]['timestamp']).astimezone(zone).date(),regular_close)
            -timedelta(minutes=5)).time()
        checkpoints=[(stamp.strftime('%H:%M'),stamp,'30-minute') for stamp in decision_times if stamp<end_time]
        eod_key=f'end-of-session-{end_time.strftime("%H:%M")}'
        checkpoints.append((eod_key,end_time,'end-of-session'))
        decisions=[]
        end_event=None
        for key,checkpoint,decision_type in checkpoints:
            prefix=[sample for sample in regular if sample[2].astimezone(zone).time()<=checkpoint]
            expected=int((checkpoint.hour*60+checkpoint.minute-(9*60+30))/5)
            if len(prefix)!=expected or not prefix or prefix[0][1].astimezone(zone).time()!=time(9,30) or prefix[-1][2].astimezone(zone).time()!=checkpoint:
                item=dict(status='incomplete-window',time=key,decisionType=decision_type,completedBars=len(prefix))
                if decision_type=='end-of-session': end_event=item
                else: decisions.append(item)
                continue
            executable=next((sample for sample in regular if sample[1].astimezone(zone).time()==checkpoint),None)
            if executable is None:
                item=dict(status='no-next-executable-bar',time=key,decisionType=decision_type,completedBars=len(prefix))
                if decision_type=='end-of-session': end_event=item
                else: decisions.append(item)
                continue
            bars=[sample[0] for sample in prefix]
            total_volume=fsum(float(bar['volume']) for bar in bars)
            vwap=(fsum(((float(bar['high'])+float(bar['low'])+float(bar['close']))/3)*float(bar['volume'])
                for bar in bars)/total_volume if total_volume>0 else None)
            pressure,trade_diagnostic,measured=prefix_measurement(bars,regions,session,key)
            item=dict(status='complete',time=key,decisionType=decision_type,
                windowStart=prefix[0][1].isoformat(),windowEnd=prefix[-1][2].isoformat(),
                completedThrough=prefix[-1][2].isoformat(),completedBars=len(prefix),
                decisionClose=float(bars[-1]['close']),executableTime=executable[1].isoformat(),
                executablePrice=float(executable[0]['open']),sessionVWAP=vwap,
                openingRangeHigh=opening_range['high'],openingRangeLow=opening_range['low'],
                regionPressure=pressure,tradeZoneDiagnostic=trade_diagnostic,
                regionContacts=contacts_for(prefix,regions),
                volumeAllocation=dict(sourceVolume=measured.get('sourceVolume'),
                    allocatedVolume=measured.get('allocatedEdgeVolume'),
                    allocationDifference=measured.get('allocationDifference')))
            if decision_type=='end-of-session': end_event=item
            else: decisions.append(item)
        full_returns=[]
        previous=float(regular[0][0]['open']) if regular else None
        for sample in regular:
            close=float(sample[0]['close'])
            if previous and previous>0 and close>0: full_returns.append(log(close/previous))
            previous=close
        full_variance=fsum(value*value for value in full_returns)
        output[session]=dict(status='complete',session=session,cutoff=cutoff,openingRange=opening_range,
            decisions=decisions,endOfSession=end_event,
            regularSessionRealizedVariance=full_variance,regularSessionRealizedVolatility=sqrt(full_variance),
            regularSessionVolatilityDiagnosticOnly=True,
            overnightGap=(opening_open-previous_close)/previous_close if previous_close else None,
            actualOpenToCloseReturn=(float(regular[-1][0]['close'])-opening_open)/opening_open if regular and opening_open else None)
    return output
def final_kronos_sizing(row,side,adjustment_direction=None):
    direction=side if adjustment_direction is None else adjustment_direction
    other=row.get('other15Normalized')
    consensus_side=1 if type(other) in (int,float) and isfinite(other) and other>0 else (
        -1 if type(other) in (int,float) and isfinite(other) and other<0 else 0)
    lead1=row.get('kronosLead1Vote')
    fitness=row.get('kronosFitness')
    valid_consensus=consensus_side!=0
    valid_fitness=bool(row.get('kronosFitnessValid')) and type(fitness) in (int,float) and isfinite(fitness)
    gate=valid_consensus and valid_fitness and lead1==consensus_side and consensus_side==direction
    votes=row.get('kronosLaterVotes') or {}
    prices=row.get('kronosForecastPath') or []
    horizon_fitness=row.get('kronosHorizonFitness') or {}
    contributions={}
    qualified_prices=[]
    future_bonus=0.
    for lead in range(2,8):
        identity=str(lead)
        horizon_fit=horizon_fitness.get(identity)
        vote=votes.get(identity)
        price=prices[lead-2] if len(prices)>=lead-1 else None
        valid_horizon_fit=(type(horizon_fit) in (int,float) and isfinite(horizon_fit)
                           and 0<=horizon_fit<=1)
        valid_price=(type(price) in (int,float) and isfinite(price) and price>0)
        favorable=bool(valid_price and (price>row['mark'] if direction>0 else price<row['mark']))
        agreement=int(bool(gate and valid_horizon_fit and vote==direction and favorable))
        contribution=float(horizon_fit)*agreement if valid_horizon_fit else 0.
        future_bonus+=contribution
        contributions[identity]=dict(fitness=horizon_fit if valid_horizon_fit else None,
            vote=vote,agreement=agreement,contribution=contribution,
            predictedClose=price if valid_price else None)
        if agreement:
            qualified_prices.append(price)
    future_bonus/=7.
    multiplier=1.+future_bonus
    return dict(consensusSide=consensus_side,firstVote=lead1,fitnessValid=valid_fitness,
                agreementGate=gate,alignedLaterVoteCount=sum(row['agreement'] for row in contributions.values()),
                kronosMultiplier=multiplier,qualifiedLaterPrices=qualified_prices,
                futureBonus=future_bonus,futureContributions=contributions,
                signedLaterContribution=direction*future_bonus,
                adjustmentDirection=direction)


def final_zone_protection(structure,price):
    if type(price) not in (int,float) or not isfinite(price):
        return [dict(reason='invalid-executable-price')]
    blocked=[]
    for zone in structure.get('regions',()):
        if zone.get('regionType') not in ('harvest','liquidity','breakout'):
            continue
        if zone.get('low') is not None and zone.get('high') is not None and zone['low']<=price<=zone['high']:
            blocked.append(dict(zoneId=zone.get('id'),zoneType=zone.get('regionType'),
                sources=zone.get('sources',()),low=zone['low'],high=zone['high'],
                measurementGroupId=zone.get('measurementGroupId')))
    return blocked


def final_market_memory_membership(structure,price):
    trade=structure.get('tradeZone') or {}
    protected=final_zone_protection(structure,price)
    in_trade=bool(structure.get('status')=='available' and structure.get('tradeZoneExists')
        and type(price) in (int,float) and isfinite(price)
        and type(trade.get('low')) in (int,float) and type(trade.get('high')) in (int,float)
        and trade['low']<price<trade['high'])
    region=('trade-zone' if in_trade else protected[0]['zoneType'] if protected else
            'price-discovery' if structure.get('status')=='available' else 'unknown')
    return dict(inTradeZone=in_trade,regionType=region,protectedZones=protected,
        tradeZoneLow=trade.get('low'),tradeZoneHigh=trade.get('high'))


def final_count_permission(row,side,price=None):
    structure=row.get('structures') or {}
    price=float(row['mark'] if price is None else price)
    d=row.get('d')
    immediate=side*d if type(d) in (int,float) and isfinite(d) else None
    available_weight=row.get('availableFitnessWeight')
    count_valid=bool(row.get('immediateCountValid')) and immediate is not None
    atr=structure.get('atr')
    memory_valid=(structure.get('status')=='available'
        and type(atr) in (int,float) and isfinite(atr) and atr>0
        and structure.get('tradeZoneExists') is True)
    vol=row.get('qualifiedVolatility')
    vol_valid=type(vol) in (int,float) and isfinite(vol) and .5<=vol<=2.
    adjustment_direction=side if immediate is None or immediate>=0 else -side
    kronos=final_kronos_sizing({**row,'mark':price},side,adjustment_direction)
    membership=final_market_memory_membership(structure,price)
    valid=bool(count_valid and immediate>0 and memory_valid and vol_valid)
    allow=bool(valid and membership['inTradeZone'] and not membership['protectedZones'])
    reasons=[]
    if not count_valid:
        reasons.append('invalid-immediate-count')
    elif immediate<=0:
        reasons.append('nonpositive-immediate-count')
    if not memory_valid:
        reasons.append('market-memory-or-trade-zone-unavailable')
    elif membership['protectedZones']:
        reasons.append('inside-protected-structural-region')
    elif not membership['inTradeZone']:
        reasons.append('outside-trade-zone')
    if not vol_valid:
        reasons.append('qualified-volatility-unavailable')
    remaining=(float(membership['tradeZoneHigh'])-price if side>0 else
               price-float(membership['tradeZoneLow'])) if membership['inTradeZone'] else None
    harvest_depth=.25*float(atr) if memory_valid else None
    return dict(allowPyramid=allow,allowVolatilityBoost=vol_valid and vol>1.,
        allowReversePyramid=False,baseSizingCount=immediate if immediate is not None else 0.,
        positionRelativeCount=immediate,immediateCount=immediate,immediateCountValid=count_valid,
        availableFitnessWeight=available_weight,
        targetMultiplier=vol if vol_valid else 1.,volatilityMultiplier=vol if vol_valid else None,
        kronosMultiplier=kronos['kronosMultiplier'],kronosFitness=row.get('kronosFitness'),
        kronosFirstVote=row.get('kronosLead1Vote'),kronosAgreementGate=kronos['agreementGate'],
        alignedKronosLaterVotes=kronos['alignedLaterVoteCount'],
        combinedMultiplier=(immediate*(vol if vol_valid else 1.)*kronos['kronosMultiplier']
                            if immediate is not None else None),
        executableReferencePrice=price,dailyAuthorized=allow,
        marketMemoryValid=memory_valid,tradeZoneExists=bool(structure.get('tradeZoneExists')),
        inTradeZone=membership['inTradeZone'],marketRegion=membership['regionType'],
        tradeZone=structure.get('tradeZone'),protectedZones=membership['protectedZones'],
        zoneProtection=membership['protectedZones'],zoneProtectionBlocked=bool(membership['protectedZones']),
        remainingRoomBeforeHarvest=remaining,minimumRoomForLatePyramid=harvest_depth,
        innerHigh=structure.get('innerHigh'),innerLow=structure.get('innerLow'),
        higherHigh=structure.get('higherHigh'),higherLow=structure.get('higherLow'),
        upperStructuralSources=structure.get('innerHighSources',()),
        lowerStructuralSources=structure.get('innerLowSources',()),
        selectedWall=structure.get('innerHigh' if side>0 else 'innerLow'),
        selectedWallStatus=structure.get('status'),marketMemoryVersion=structure.get('marketMemoryVersion'),
        sizingWarnings=reasons,zoneAudit=structure)


def predicted_net_opportunity(row,side,entry_price,fee_rate):
    forecast=float(row['predictedClose']) if type(row.get('predictedClose')) in (int,float) and isfinite(row['predictedClose']) else None
    models=row.get('forecastMedianModels') or ()
    valid=bool(models and forecast is not None and forecast>0 and type(entry_price) in (int,float)
        and isfinite(entry_price) and entry_price>0 and type(fee_rate) in (int,float)
        and isfinite(fee_rate) and fee_rate>=0)
    if not valid:
        return dict(valid=False,predictedClose=forecast,netOpportunityPerShare=None,
            missingPriceModels=row.get('forecastMedianMissingPriceModels',()),
            forecastModels=list(models),forecastPriceMethod=row.get('forecastPriceMethod'))
    net=side*(forecast-float(entry_price))-float(fee_rate)*(float(entry_price)+forecast)
    return dict(valid=True,predictedClose=forecast,netOpportunityPerShare=net,
        missingPriceModels=row.get('forecastMedianMissingPriceModels',()),
        forecastModels=list(models),forecastPriceMethod=row.get('forecastPriceMethod'))


def forecast_accuracy_metrics(market,origins):
    by_cutoff={as_timestamp(row['availableAfter']).isoformat():i for i,row in enumerate(market)}
    samples={name:dict(correct=0,observations=0) for name in (
        'countCloseToClose','medianCloseToClose','medianOpenToClose','countMedianAgreementCloseToClose')}
    def sign(value):
        return 1 if value>0 else -1 if value<0 else 0
    for cutoff,row in origins.items():
        index=by_cutoff.get(as_timestamp(cutoff).isoformat())
        if index is None or index+1>=len(market):
            continue
        target=market[index+1]
        close=float(target['close']); open_price=float(target['open'])
        mark=row.get('mark'); predicted=row.get('predictedClose'); count=row.get('d')
        actual_close=sign(close-float(mark)) if type(mark) in (int,float) and isfinite(mark) else 0
        count_direction=sign(float(count)) if type(count) in (int,float) and isfinite(count) else 0
        median_close=(sign(float(predicted)-float(mark))
            if type(predicted) in (int,float) and isfinite(predicted)
            and type(mark) in (int,float) and isfinite(mark) else 0)
        median_open=(sign(float(predicted)-open_price)
            if type(predicted) in (int,float) and isfinite(predicted) else 0)
        actual_open=sign(close-open_price)
        for name,prediction,actual in (
                ('countCloseToClose',count_direction,actual_close),
                ('medianCloseToClose',median_close,actual_close),
                ('medianOpenToClose',median_open,actual_open)):
            if prediction and actual:
                samples[name]['observations']+=1
                samples[name]['correct']+=int(prediction==actual)
        if count_direction and median_close and count_direction==median_close and actual_close:
            samples['countMedianAgreementCloseToClose']['observations']+=1
            samples['countMedianAgreementCloseToClose']['correct']+=int(count_direction==actual_close)
    return {name:{**value,'accuracy':value['correct']/value['observations']
            if value['observations'] else None} for name,value in samples.items()}


def native_count_investment_factor(adjusted_count):
    if type(adjusted_count) not in (int,float) or not isfinite(adjusted_count):
        return None
    strength=abs(float(adjusted_count))
    return min(2.,1.+strength) if adjusted_count>0 else 1./(1.+strength) if adjusted_count<0 else 1.


def native_count_adjustment_plan(row,side,native_decision_principal,executable_price):
    price_valid=type(executable_price) in (int,float) and isfinite(executable_price) and executable_price>0
    principal_valid=(type(native_decision_principal) in (int,float)
        and isfinite(native_decision_principal) and native_decision_principal>0)
    if not price_valid or not principal_valid:
        return dict(permission=None,valid=False,reason='missing-or-invalid-native-principal-or-executable-price',
            nativeDecisionPrincipal=native_decision_principal,targetPrincipalForThisDecision=None,
            requestedAdjustmentQuantity=None,action=None)
    permission=final_count_permission(row,side,executable_price)
    immediate=permission.get('immediateCount')
    volatility=permission.get('volatilityMultiplier')
    kronos=permission.get('kronosMultiplier')
    valid=bool(permission.get('immediateCountValid') and type(immediate) in (int,float)
        and isfinite(immediate) and type(volatility) in (int,float) and isfinite(volatility)
        and type(kronos) in (int,float) and isfinite(kronos))
    adjusted=float(immediate)*float(volatility)*float(kronos) if valid else None
    factor=native_count_investment_factor(adjusted) if adjusted is not None else None
    target=(float(native_decision_principal)*factor if factor is not None else None)
    delta=target-float(native_decision_principal) if target is not None else None
    action=('COUNT_NATIVE_ADD' if delta>0 else 'COUNT_NATIVE_REDUCE' if delta<0 else None) if delta is not None else None
    adjustment_shares=(abs(delta)/float(executable_price) if delta is not None else None)
    return dict(permission=permission,valid=valid,immediateCount=immediate,
        volatilityFactor=volatility,kronosFactor=kronos,adjustedCount=adjusted,
        nativeInvestmentFactor=factor,nativeDecisionPrincipal=float(native_decision_principal),
        targetPrincipalForThisDecision=target,incrementalAdjustmentPrincipal=delta,
        targetSharesAtExecutablePrice=(target/float(executable_price) if target is not None and executable_price>0 else None),
        incrementalAdjustmentShares=adjustment_shares,action=action,
        requestedAdjustmentQuantity=int(adjustment_shares) if adjustment_shares is not None else None)


def final_harvest_decision(row,side,permission):
    valid=bool(row.get('immediateCountValid'))
    immediate=permission.get('immediateCount')
    protective=(permission.get('countSleeveQuantity',0)>0 and valid
                and type(immediate) in (int,float) and isfinite(immediate) and immediate<0)
    renewal=bool(permission.get('dailyRenewalFailure') and permission.get('countSleeveQuantity',0)>0)
    reasons=[]
    if protective: reasons.append('negative-immediate-count-protection')
    if renewal: reasons.append('morning-forecast-renewal-failure')
    return dict(triggered=bool(protective or renewal),
        kind='negative-immediate-count-protection' if protective else 'morning-forecast-renewal-failure' if renewal else None,
        reasons=reasons,
        liquidationNotAuthorizedBySizing=True)


def validate_final_math():
    # Deterministic long/short structure, multiplier, Kronos-gate and no-sizing-exit fixtures.
    from app.python_models.trading_chart_context import supertrend
    from zones import confirmed_pivots

    pivot_bars=[]
    high_values=(10.,11.,15.,12.,11.)
    low_values=(5.,4.,1.,4.,5.)
    for index,(high,low) in enumerate(zip(high_values,low_values)):
        stamp=f'2026-01-{index+1:02d}T00:00:00+00:00'
        available=f'2026-01-{index+1:02d}T20:00:00+00:00'
        pivot_bars.append(dict(timestamp=stamp,availableAfter=available,open=(high+low)/2,
                               high=high,low=low,close=(high+low)/2,volume=100.))
    assert next(confirmed_pivots(pivot_bars[:4],'high'),None) is None
    confirmed_high=next(confirmed_pivots(pivot_bars,'high'),None)
    confirmed_low=next(confirmed_pivots(pivot_bars,'low'),None)
    assert confirmed_high==(15.,pivot_bars[4]['availableAfter'])
    assert confirmed_low==(1.,pivot_bars[4]['availableAfter'])

    atr_bars=[]
    closes=(100.,100.5,101.,100.,102.,102.5,101.,103.,105.,104.,107.,108.)
    widths=(1.,1.5,.5,2.,1.,2.5,.75,1.25,3.,.5,2.25,1.75)
    for index,(close,width) in enumerate(zip(closes,widths)):
        stamp=f'2026-02-{index+1:02d}T00:00:00+00:00'
        available=f'2026-02-{index+1:02d}T20:00:00+00:00'
        atr_bars.append(dict(timestamp=stamp,availableAfter=available,open=close,high=close+width/2,
                             low=close-width/2,close=close,volume=100.))
    ranges=[]
    for index,bar in enumerate(atr_bars):
        previous=atr_bars[index-1]['close'] if index else bar['close']
        ranges.append(max(bar['high']-bar['low'],abs(bar['high']-previous),abs(bar['low']-previous)))
    expected_atr=sum(ranges[:10])/10
    for true_range in ranges[10:]: expected_atr=(expected_atr*9+true_range)/10
    continuous=supertrend(atr_bars,length=10)['points'][-1]['atr']
    rolling=supertrend(atr_bars[-10:],length=10)['points'][-1]['atr']
    assert isclose(continuous,expected_atr,rel_tol=0,abs_tol=1e-12)
    assert not isclose(continuous,rolling,rel_tol=0,abs_tol=1e-8)

    long_wall=select_nearest_structure([
        dict(source='PreviousSessionHigh',price=102.),dict(source='ConfirmedSwingHigh',price=105.),
        dict(source='PreviousWeeklyHigh',price=108.),dict(source='DonchianHigh',price=112.)],1,100.)
    assert long_wall['wall']==102. and long_wall['sources']==['PreviousSessionHigh']
    advanced=select_nearest_structure([
        dict(source='PreviousSessionHigh',price=102.),dict(source='ConfirmedSwingHigh',price=105.),
        dict(source='PreviousWeeklyHigh',price=108.),dict(source='DonchianHigh',price=112.)],1,103.)
    assert advanced['wall']==105. and advanced['sources']==['ConfirmedSwingHigh']
    short_wall=select_nearest_structure([
        dict(source='PreviousSessionLow',price=98.),dict(source='ConfirmedSwingLow',price=95.),
        dict(source='PreviousWeeklyLow',price=92.),dict(source='DonchianLow',price=88.)],-1,100.)
    assert short_wall['wall']==98. and short_wall['sources']==['PreviousSessionLow']
    long_kronos=final_kronos_sizing(dict(other15Normalized=1.,kronosFitness=.7,kronosFitnessValid=True,
        kronosLead1Vote=1,kronosLaterVotes={'2':1,'3':1,'4':1,'5':1,'6':-1,'7':-1},
        kronosHorizonFitness={str(h):.7 for h in range(2,8)},
        kronosForecastPath=[101.1,101.2,101.3,101.4,101.5,101.6],mark=100.),1)
    assert long_kronos['kronosMultiplier']==1.4 and len(long_kronos['qualifiedLaterPrices'])==4
    short_kronos=final_kronos_sizing(dict(other15Normalized=-1.,kronosFitness=.7,kronosFitnessValid=True,
        kronosLead1Vote=-1,kronosLaterVotes={'2':-1,'3':-1,'4':-1,'5':-1,'6':1,'7':1},
        kronosHorizonFitness={str(h):.7 for h in range(2,8)},
        kronosForecastPath=[98.9,98.8,98.7,98.6,98.5,98.4],mark=100.),1,adjustment_direction=-1)
    assert short_kronos['agreementGate'] and short_kronos['kronosMultiplier']==1.4
    assert native_count_investment_factor(2.)==2.
    assert native_count_investment_factor(3.)==2.
    assert native_count_investment_factor(-2.)==1./3.
    assert native_count_investment_factor(0.)==1.
    assert fee_rate_from_bps('5')==Decimal('0.0005')
    native_count_fixture=dict(d=2.,immediateCountValid=True,mark=100.,qualifiedVolatility=1.,
        other15Normalized=1.,kronosFitness=.7,kronosFitnessValid=True,kronosLead1Vote=1,
        kronosLaterVotes={},kronosForecastPath=[],
        structures=dict(status='available',atr=4.,tradeZoneExists=True,
            tradeZone=dict(low=90.,high=110.),regions=[]))
    native_increase=native_count_adjustment_plan(native_count_fixture,1,1000.,100.)
    assert native_increase['targetPrincipalForThisDecision']==2000.
    assert native_increase['incrementalAdjustmentPrincipal']==1000.
    assert native_increase['requestedAdjustmentQuantity']==10
    native_short_adverse=dict(native_count_fixture,d=2.,other15Normalized=1.,kronosLead1Vote=1)
    native_short_reduction=native_count_adjustment_plan(native_short_adverse,-1,1000.,100.)
    assert native_short_reduction['adjustedCount']<0
    assert native_short_reduction['targetPrincipalForThisDecision']<1000.
    assert native_short_reduction['action']=='COUNT_NATIVE_REDUCE'
    native_neutral=dict(native_count_fixture,d=0.)
    assert native_count_adjustment_plan(native_neutral,1,1000.,100.)['action'] is None
    native_unavailable=dict(native_count_fixture,immediateCountValid=False)
    assert not native_count_adjustment_plan(native_unavailable,1,1000.,100.)['valid']
    exhausted=predicted_net_opportunity(dict(predictedClose=104.,forecastMedianModels=['model']),1,104.2,.0005)
    assert exhausted['valid'] and exhausted['netOpportunityPerShare']<0
    disagreement=final_kronos_sizing(dict(other15Normalized=1.,kronosFitness=.7,kronosFitnessValid=True,
        kronosLead1Vote=-1,kronosLaterVotes={'2':1,'3':1,'4':1,'5':1,'6':1,'7':1},
        kronosForecastPath=[101.,102.,103.,104.,105.,106.],mark=100.),1)
    assert disagreement['kronosMultiplier']==1. and not disagreement['qualifiedLaterPrices']
    too_close=final_count_permission(dict(d=1.,immediateCountValid=True,mark=100.,atr=4.,
        band={'resistance':dict(low=100.5,high=100.5),'support':None},consensus=100.5,
        consensusError=.0,predictedClose=100.5,forecastMedianModels=['model'],
        qualifiedVolatility=1.,other15Normalized=1.,kronosFitness=.7,
        kronosFitnessValid=True,kronosLead1Vote=1,kronosLaterVotes={},kronosForecastPath=[],
        structures=dict(status='available',atr=4.,donchianHigh=112.,donchianLow=88.,
            selectedLong=dict(wall=100.5,sources=['PreviousSessionHigh']))),1)
    assert not too_close['allowPyramid'] and not too_close['allowReversePyramid']
    assert 'normalizedCount' not in too_close
    assert 'intradayPressureMultiplier' not in too_close
    structure_fixture=dict(upperCandidates=[dict(source='PreviousSessionHigh',price=102.),
        dict(source='ConfirmedSwingHigh',price=105.)],lowerCandidates=[dict(source='PreviousSessionLow',price=98.)],
        zones=[dict(source='PreviousSessionHigh',direction='upper',zoneType='harvest',rawLevel=102.,
                    harvestEntryBoundary=101.,measurementGroupId='zone-union-1'),
               dict(source='ConfirmedSwingHigh',direction='upper',zoneType='harvest',rawLevel=105.,
                    harvestEntryBoundary=104.,measurementGroupId='zone-union-2'),
               dict(source='PreviousSessionLow',direction='lower',zoneType='harvest',rawLevel=98.,
                    harvestEntryBoundary=99.,measurementGroupId='zone-union-3')])
    assert select_active_harvest_zone(structure_fixture,1,100.)['measurementGroupId']=='zone-union-1'
    assert select_active_harvest_zone(structure_fixture,1,103.)['measurementGroupId']=='zone-union-2'
    assert select_active_harvest_zone(structure_fixture,-1,100.)['measurementGroupId']=='zone-union-3'
    protection_fixture=dict(zoneMeasurementGroups=[dict(id='breakout-group',sharedMeasurement={
        'volume':100.,'intensity':10.,'occupiedIntervals':3})],zones=[
        dict(id='yesterday-harvest',zoneType='harvest',source='PreviousSessionHigh',low=101.,high=102.),
        dict(id='swing-liquidity',zoneType='liquidity',source='ConfirmedSwingHigh',low=103.,high=104.),
        dict(id='measured-breakout',zoneType='breakout',source='DonchianHigh',low=105.,high=106.,
             measurementGroupId='breakout-group')])
    protection_fixture['regions']=[{**zone,'regionType':zone['zoneType']} for zone in protection_fixture['zones']]
    assert final_zone_protection(protection_fixture,101.5)[0]['zoneType']=='harvest'
    assert final_zone_protection(protection_fixture,103.5)[0]['zoneType']=='liquidity'
    assert final_zone_protection(protection_fixture,105.5)[0]['zoneType']=='breakout'
    assert not final_zone_protection(protection_fixture,107.)
    protection_fixture=dict(regions=[dict(id='upper-harvest',regionType='harvest',low=101.,high=102.),
        dict(id='upper-liquidity',regionType='liquidity',low=102.,high=106.),
        dict(id='upper-breakout',regionType='breakout',low=106.,high=112.)])
    assert not final_zone_protection(protection_fixture,100.99)
    assert [row['zoneType'] for row in final_zone_protection(protection_fixture,101.5)]==['harvest']
    assert [row['zoneType'] for row in final_zone_protection(protection_fixture,104.)]==['liquidity']
    assert [row['zoneType'] for row in final_zone_protection(protection_fixture,108.)]==['breakout']
    assert adverse_execution_price(100.,1,0.)==100.
    assert adverse_execution_price(100.,-1,0.)==100.
    assert independent_intensity_reference([dict(session=str(i),intensity=float(i+1)) for i in range(19)]) is None
    assert independent_intensity_reference([dict(session=str(i),intensity=float(i+1)) for i in range(20)])==10.5
    assert qualified_volume_pressure_state(False,-.5)=='UNQUALIFIED'
    assert qualified_volume_pressure_state(True,.10)=='AGREEING'
    assert qualified_volume_pressure_state(True,-.10)=='OPPOSING'
    assert qualified_volume_pressure_state(True,.099)=='NEUTRAL'
    assert not final_harvest_decision({'immediateCountValid':True},1,
        dict(immediateCount=1.,zoneMultiplier=0.,countSleeveQuantity=10.))['triggered']
    assert final_harvest_decision({'immediateCountValid':True},1,
        dict(immediateCount=-.1,zoneMultiplier=0.,countSleeveQuantity=10.))['triggered']
    assert structural_profit_harvest(True,True)
    assert not structural_profit_harvest(False,True)
    return dict(longWall=long_wall['wall'],nextWall=advanced['wall'],shortWall=short_wall['wall'],
        kronosLead1Disagreement='neutral 1x',
        reducedSizingDoesNotLiquidate=True,continuousWilderAtr=True,confirmedSwingNoLookahead=True,
        structuralProfitHarvestAndNegativeCountExitIndependent=True,
        sharedYesterdaySwingAndDonchianZones=True,sharedHarvestZoneUsedForSizingAndExecution=True,
        pyramidingProtectionHarvestLiquidityAndBreakoutZones=True,
        intradayDecisionSchedule='30-minute completed decisions plus 15:55 end-of-session; no five-minute pressure trading',
        sixIndependentStructuralPressureZones=True,
        twentyPriorSameZoneIntensityReference=True,tradeZonePressureTradingRemoved=True,
        independentPressureLiquidationRemoved=True,openingCountHasNoPressureGate=True,modeledSlippageZero=True)


def evaluate_e(job):
    return _evaluate_integrated(job,'e')


def evaluate_f(job):
    return _evaluate_integrated(job,'f')


def _evaluate_integrated(job,arm):
    winner, original, directory = job
    ticker,name,mode=(winner[k] for k in ('ticker','bot','mode'))
    bot=name.removesuffix('/long')
    scope=baseline.read('scope.json')
    old=baseline.read(f'{ticker}-baseline.json')['bots'][name]['base']
    primary=ROOT/f'{ticker}-{len(scope["scoredSessions"])}-session-results.json'
    original_fields=archive_fields(primary,('thresholdTraining',))
    training=original_fields['thresholdTraining'][name]
    if winner['source']!=primary.name:
        training=archive_fields(ROOT/winner['source'],('thresholdTraining',))['thresholdTraining'][name]
    risk={}
    for cutoff,row in baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows'].items():
        value=row['volatilityCount']
        risk[as_timestamp(cutoff)]=dict(normalized=value,additive=fsum(
            row['models'][m]['forecastVote']*row['models'][m]['fit']['fitFactor']
            for m in scope['volatilityModels']) if value is not None else None)
    shared_inputs=None
    if arm=='f':
        shared_path=ROOT/'liquidity-aware-count'/f'annual-winner-F-shared-inputs-{ticker}.json.gz'
        shared_inputs=json.load(gzip.open(shared_path,'rt',encoding='utf-8'))
        if shared_inputs.get('version')!=_F_INPUT_VERSION or shared_inputs.get('fitnessWindow')!=FITNESS_WINDOW:
            raise ValueError(f'{ticker}: corrected F shared inputs have the wrong version or Fitness window.')
        counts={as_timestamp(key):value for key,value in shared_inputs['fitness7Counts'].items()}
    else:
        saved_counts,_=fitness7(ticker,scope,annual.replay.data[ticker]['rows'])
        counts=dict(saved_counts)
    annual.prepare_ticker(ticker,scope,counts,risk)
    saved_count=json.load(gzip.open(ROOT/'liquidity-aware-count'/'receipts'/
        f'{ticker}--{bot}--annual-winner-count-b.json.gz','rt',encoding='utf-8'))
    if saved_count.get('archive',{}).get('id')!=winner['id'] or saved_count.get('fitnessWindow')!=7:
        raise ValueError(f'{ticker}/{bot}: saved Fitness 7 B receipt does not match the selected winner.')

    input_meta={}
    if arm=='e':
        source=ROOT/'liquidity-aware-count'/'integrated-outer-zones-forecast-origins.csv'
        numeric=('mark','fitnessWeightedMeanPrice','atr','consensusErrorBufferAtr','other15Normalized','kronosFit',
                 'qualifiedVolatilityMultiplier','garchSignedWeightedVote','gjrGarchSignedWeightedVote',
                 'supportLow','supportHigh','resistanceLow','resistanceHigh',
                 'kronosLead2Close','kronosLead3Close','kronosLead4Close','kronosLead5Close',
                 'kronosLead6Close','kronosLead7Close')
        origins={}
        with source.open(newline='',encoding='utf-8') as stream:
            for item in csv.DictReader(stream):
                if item['ticker']!=ticker: continue
                values={key:float(item[key]) if item.get(key) else None for key in numeric}
                count=counts.get(timestamp(item['origin']))
                if not count: continue
                volatility_exponent=fsum(
                    values[field] or 0. for field,qualified in (
                        ('garchSignedWeightedVote',item.get('garchQualified')=='True'),
                        ('gjrGarchSignedWeightedVote',item.get('gjrGarchQualified')=='True'))
                    if qualified)
                volatility=max(.5,min(2.,2.**volatility_exponent))
                if not isclose(volatility,values['qualifiedVolatilityMultiplier'],rel_tol=0,abs_tol=1e-10):
                    raise ValueError(f'{ticker}: saved GARCH/GJR multiplier does not reconcile at {item["origin"]}')
                other15=values['other15Normalized']
                consensus_side=1 if other15 is not None and other15>0 else -1 if other15 is not None and other15<0 else 0
                later=json.loads(item['kronosLaterVotes']) if item.get('kronosLaterVotes') else {}
                kronos_fit=values['kronosFit'] or 0.
                band={}
                for side,prefix in ((1,'resistance'),(-1,'support')):
                    lo,hi=values[prefix+'Low'],values[prefix+'High']
                    band['resistance' if side>0 else 'support']=dict(low=lo,high=hi) if lo is not None and hi is not None else None
                origins[item['origin']]=dict(
                    d=count.get('directionalCount'),mark=values['mark'],atr=values['atr'],
                    band=band,consensus=values['fitnessWeightedMeanPrice'],
                    consensusError=values['consensusErrorBufferAtr'],
                    other15Normalized=other15,consensusSide=consensus_side,kronosFitness=kronos_fit,
                    kronosLaterVotes=later,qualifiedVolatility=volatility,
                    alignedPath=[values[f'kronosLead{i}Close'] for i in range(2,8)
                                 if values[f'kronosLead{i}Close'] is not None
                                 and consensus_side
                                 and (1 if values[f'kronosLead{i}Close']>values['mark'] else
                                      -1 if values[f'kronosLead{i}Close']<values['mark'] else 0)==consensus_side],
                )
        input_meta=dict(version='legacy-integrated-outer-zones',path=str(source.relative_to(ROOT)))
    else:
        input_path=ROOT/'liquidity-aware-count'/f'annual-winner-F-shared-inputs-{ticker}.json.gz'
        origins=shared_inputs['origins']
        input_meta=dict(version=shared_inputs['version'],path=str(input_path.relative_to(ROOT)),
                        inputSha256=__import__('hashlib').sha256(input_path.read_bytes()).hexdigest(),
                        priceMeanRoster=shared_inputs['modelRoster'])
    def permission(cutoff,held,factor):
        row=origins.get(as_timestamp(cutoff).isoformat())
        if row is None: raise ValueError(f'{ticker}: missing saved sizing evidence for {cutoff}')
        if row['d'] is None or row['atr'] is None or row['qualifiedVolatility'] is None:
            raise ValueError(f'{ticker}: incomplete saved sizing evidence for {cutoff}')
        side=1 if held>0 else -1
        aligned=[vote for vote in row['kronosLaterVotes'].values()
                 if row['consensusSide']==side and int(vote)==side]
        row['kronosLater']=row['kronosFitness']*fsum(aligned)/7.
        decision=dynamic_policy.integrated_permission(row,side)
        decision.update(
            volatilityMultiplier=row['qualifiedVolatility'],
            kronosFitness=row['kronosFitness'],
            alignedKronosLaterVotes=len(aligned),
            kronosMultiplier=1.+row['kronosFitness']*len(aligned)/7.,
            liquidityDistanceMultiplier=decision['zoneMultiplier'],
            combinedMultiplier=(decision['baseSizingCount']*decision['kronosMultiplier']
                                *decision['zoneMultiplier']*decision['targetMultiplier']),
            liquidityInputVersion=input_meta['version'],
            zoneAudit=row.get('zoneAudit'),
            forecastMeanModels=row.get('forecastMeanModels'),
            forecastMeanMissingPriceModels=row.get('forecastMeanMissingPriceModels'),
        )
        sizing_checks.append(dict(cutoff=as_timestamp(cutoff).isoformat(),side=side,**decision))
        return decision

    evidence=retained_observations(ticker,scope,annual.replay.data[ticker]['rows'])
    mode_config={**annual.MODES,**annual.ADDITIVE_MODES,**annual.KRONOS_MODES}[mode]
    pyramid,exits,_,reference=mode_config
    e_config=(pyramid or 'raw',exits,False,reference)
    reductions=[]
    sizing_checks=[]
    from app.python_models import workbench_bots
    from functools import partial
    from unittest.mock import patch
    existing=workbench_bots.strategy_for
    def strategy(*args,**kwargs):
        return research_strategy(existing,{},(),True,reductions,policy=permission,harvest=True,
            full_harvest=True,independent_count=True,
            intraday_monitor=partial(monitor,ticker,evidence,.25,False,count_protection=True))(*args,**kwargs)
    with patch.object(workbench_bots,'strategy_for',strategy):
        _,arms=annual.compare_bot(bot,old,set(),training.copy(),{mode:e_config})
    result=arms[mode]
    fills={f['orderId']:f for f in result['allFills']}
    for reduction in reductions:
        ev=reduction.get('liquidityEvidence')
        if reduction['orderId'] not in fills:
            raise ValueError(f'{ticker}/{bot}: unmatched E reduction fill')
        if ev and not isclose(ev['targetQuantity'],reduction['quantity']):
            raise ValueError(f'{ticker}/{bot}: E pressure Harvest target does not match its fill')
        if reduction['remainingPosition']<reduction['protectedOpening']:
            raise ValueError(f'{ticker}/{bot}: E reduced native exposure')
    receipt_arm=f'annual-winner-count-{arm}'
    receipt=dict(ticker=ticker,bot=bot,arm=receipt_arm,
        positions=result['completedTrades'],openPosition=result.get('openTrade'),
        equity=result['equitySeries'],fills=result['allFills'],reductions=reductions,
        metrics=dict(pnl=result['endingEquity']-scope['startingCapital'],
            dollar_drawdown=result['maxDrawdown'],peak_commitment=result['peakExposure']),
        realized=result['realizedNet'],unrealized=result['unrealizedMark'],rawResult=result,
        sizingChecks=sizing_checks,
        fitnessWindow=FITNESS_WINDOW,fitness7ModelRoster=FITNESS7_ROSTER,savedForecastsOnly=True,
        countAddsFilled=result.get('pyramidFillCount',0),
        stackedAnd=dict(immediateCount=True,volatility=dynamic_policy.INTEGRATED,
            volatilityModels=['garch.variance','gjr.variance'],volatilityFormula='clip(2 ** sum(qualified vote * fitness), 0.5, 2.0)',
            kronosFormula='1 + kronosFitness * alignedLaterVoteCount / 7',
            kronosAlignment='later Kronos direction agrees with the normalized consensus of the other 15 models and position',
            liquidityDistance=True,investmentReference='executed original opening principal',
            investmentFormula='opening principal * position-relative Fitness 7 Count * volatility * Kronos * liquidity distance'),
        harvestOr=dict(existingCountRules=True,
            profitableHarvestAtr=.25,pressureLossReset=True,pressureThreshold=.10,occupancy=3),
        nativeExposurePreserved=True,liveEnabled=False,liquidityInput=input_meta,archive=winner)
    out=ROOT/'liquidity-aware-count'/'receipts'
    save(out/f'{ticker}--{bot}--{receipt_arm}.json.gz',receipt)
    save(out.parent/f'annual-winner-settings-{arm.upper()}-{ticker}-{bot.replace("/","-")}.json.gz',dict(
        archive=winner,botSettings=old['settings'],selectedMode=mode,originalModeConfiguration=mode_config,
        effectiveModeConfiguration=e_config,fitnessWindow=FITNESS_WINDOW,fitness7ModelRoster=FITNESS7_ROSTER,
        savedForecastsOnly=True,liveEnabled=False,liquidityInput=input_meta,
        stackedAnd=receipt['stackedAnd'],harvestOr=receipt['harvestOr']))
    return f'{ticker}/{bot} {arm.upper()} saved'


def run_e_only(output):
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    target=output/'liquidity-aware-count'
    target.mkdir(parents=True,exist_ok=True)
    receipts=target/'receipts'
    receipts.mkdir(parents=True,exist_ok=True)
    chosen=winners()
    status={}
    for winner,original in chosen:
        key=f'{winner["ticker"]}/{winner["bot"]}'
        b_path=receipts/f'{winner["ticker"]}--{winner["bot"].removesuffix("/long")}--annual-winner-count-b.json.gz'
        if not b_path.is_file():
            raise ValueError(f'{key}: saved Fitness 7 B receipt is missing; E cannot run.')
        b=json.load(gzip.open(b_path,'rt',encoding='utf-8'))
        if b.get('archive',{}).get('id')!=winner['id'] or b.get('fitnessWindow')!=FITNESS_WINDOW:
            raise ValueError(f'{key}: saved B receipt does not match this Fitness 7 annual winner.')
        e_path=receipts/f'{winner["ticker"]}--{winner["bot"].removesuffix("/long")}--annual-winner-count-e.json.gz'
        valid=False
        if e_path.is_file():
            try:
                e=json.load(gzip.open(e_path,'rt',encoding='utf-8'))
                valid=(e.get('archive',{}).get('id')==winner['id'] and e.get('fitnessWindow')==FITNESS_WINDOW)
            except (OSError,ValueError,json.JSONDecodeError):
                valid=False
        status[key]=dict(selectedMode=winner['mode'],status='complete' if valid else 'pending')
    expected=len(chosen)
    progress=target/'annual-winner-progress-e.json'
    failures=target/'annual-winner-failures-e.jsonl'
    completed=target/'annual-winner-completed-e.jsonl'
    def checkpoint():
        tmp=progress.with_suffix('.tmp')
        done=sum(item['status']=='complete' for item in status.values())
        tmp.write_text(json.dumps(dict(processId=os.getpid(),arm='E',expected=expected,completed=done,status=status),
                                  indent=2),'utf-8')
        tmp.replace(progress)
    checkpoint()

    # Repair only the two missing C/D pairs; existing receipts are retained and skipped.
    control_progress=target/'annual-winner-progress-f7.json'
    if control_progress.is_file():
        prior=json.loads(control_progress.read_text('utf-8'))
        missing=[]
        for winner,original in chosen:
            ticker,bot=winner['ticker'],winner['bot'].removesuffix('/long')
            c=receipts/f'{ticker}--{bot}--annual-winner-count-c.json.gz'
            d=receipts/f'{ticker}--{bot}--annual-winner-count-d.json.gz'
            if not c.is_file() or not d.is_file():
                missing.append((winner,original,output,'treatment'))
        if missing:
            repair_failures=0
            with ProcessPoolExecutor(max_workers=min(2,len(missing))) as pool:
                futures={pool.submit(evaluate,job):job for job in missing}
                for future in as_completed(futures):
                    winner,_,_,_=futures[future]
                    key=f'{winner["ticker"]}/{winner["bot"]}'
                    try:
                        result=future.result()
                        with completed.open('a',encoding='utf-8') as stream:
                            stream.write(json.dumps(dict(pair=key,phase='C-D-repair',result=result))+'\n')
                    except Exception as error:
                        repair_failures+=1
                        with failures.open('a',encoding='utf-8') as stream:
                            stream.write(json.dumps(dict(pair=key,phase='C-D-repair',error=repr(error)))+'\n')
            if repair_failures==0:
                for winner,_ in chosen:
                    key=f'{winner["ticker"]}/{winner["bot"]}'
                    if key in prior.get('status',{}):
                        prior['status'][key]['status']='complete'
                prior['completed']=sum(v.get('status')=='complete' for v in prior.get('status',{}).values())
                tmp=control_progress.with_suffix('.tmp')
                tmp.write_text(json.dumps(prior,indent=2),'utf-8')
                tmp.replace(control_progress)

    pending=[(w,o,output) for w,o in chosen if status[f'{w["ticker"]}/{w["bot"]}']['status']!='complete']
    if not pending:
        checkpoint()
        print(f'E already complete: {expected}/{expected}',flush=True)
        return
    # Execute one replay first and inspect its multiplier trace/fills before scaling out.
    probe=next((job for job in pending if json.load(gzip.open(
        receipts/f'{job[0]["ticker"]}--{job[0]["bot"].removesuffix("/long")}--annual-winner-count-b.json.gz',
        'rt',encoding='utf-8')).get('rawResult',{}).get('pyramidFillCount',0)>0),pending[0])
    def run_one(job):
        winner,_,_=job
        key=f'{winner["ticker"]}/{winner["bot"]}'
        try:
            result=evaluate_e(job)
            e_path=receipts/f'{winner["ticker"]}--{winner["bot"].removesuffix("/long")}--annual-winner-count-e.json.gz'
            e=json.load(gzip.open(e_path,'rt',encoding='utf-8'))
            if not e.get('sizingChecks') or e.get('rawResult') is None:
                raise ValueError(f'{key}: E receipt lacks applied multiplier decisions or replay fills.')
            for check in e['sizingChecks']:
                expected_count=(check['baseSizingCount']*check['kronosMultiplier']
                                *check['liquidityDistanceMultiplier']*check['volatilityMultiplier'])
                if not isclose(expected_count,check['combinedMultiplier'],rel_tol=0,abs_tol=1e-9):
                    raise ValueError(f'{key}: stacked multiplier did not reconcile at {check["cutoff"]}.')
            status[key]['status']='complete'
            with completed.open('a',encoding='utf-8') as stream:
                stream.write(json.dumps(dict(pair=key,phase='E',result=result,
                    countAddsFilled=e.get('countAddsFilled'),sizingChecks=len(e['sizingChecks'])))+'\n')
            checkpoint()
            print(f'{result}; adds={e.get("countAddsFilled")}; audited decisions={len(e["sizingChecks"])}',flush=True)
            return job
        except Exception as error:
            status[key]['status']='failed'
            with failures.open('a',encoding='utf-8') as stream:
                stream.write(json.dumps(dict(pair=key,phase='E',error=repr(error)))+'\n')
            checkpoint()
            print(key,'E FAILED',repr(error),flush=True)
            raise
    run_one(probe)
    rest=[job for job in pending if job is not probe]
    with ProcessPoolExecutor(max_workers=6) as pool:
        futures={pool.submit(evaluate_e,job):job for job in rest}
        for future in as_completed(futures):
            winner,_,_=futures[future]
            key=f'{winner["ticker"]}/{winner["bot"]}'
            try:
                result=future.result()
                e_path=receipts/f'{winner["ticker"]}--{winner["bot"].removesuffix("/long")}--annual-winner-count-e.json.gz'
                e=json.load(gzip.open(e_path,'rt',encoding='utf-8'))
                for check in e['sizingChecks']:
                    expected_count=(check['baseSizingCount']*check['kronosMultiplier']
                                    *check['liquidityDistanceMultiplier']*check['volatilityMultiplier'])
                    if not isclose(expected_count,check['combinedMultiplier'],rel_tol=0,abs_tol=1e-9):
                        raise ValueError(f'{key}: stacked multiplier did not reconcile at {check["cutoff"]}.')
                status[key]['status']='complete'
                with completed.open('a',encoding='utf-8') as stream:
                    stream.write(json.dumps(dict(pair=key,phase='E',result=result,
                        countAddsFilled=e.get('countAddsFilled'),sizingChecks=len(e['sizingChecks'])))+'\n')
                print(f'{result}; adds={e.get("countAddsFilled")}; audited decisions={len(e["sizingChecks"])}',flush=True)
            except Exception as error:
                status[key]['status']='failed'
                with failures.open('a',encoding='utf-8') as stream:
                    stream.write(json.dumps(dict(pair=key,phase='E',error=repr(error)))+'\n')
                print(key,'E FAILED',repr(error),flush=True)
            checkpoint()
    checkpoint()
    print('E completed',sum(v['status']=='complete' for v in status.values()),'of',expected,flush=True)


def resume_e_only(output):
    output=Path(output)
    target=output/'liquidity-aware-count'
    receipts=target/'receipts'
    chosen=winners()
    status={}
    for winner,_ in chosen:
        key=f'{winner["ticker"]}/{winner["bot"]}'
        bot=winner['bot'].removesuffix('/long')
        b=json.load(gzip.open(receipts/f'{winner["ticker"]}--{bot}--annual-winner-count-b.json.gz',
                              'rt',encoding='utf-8'))
        if b.get('archive',{}).get('id')!=winner['id'] or b.get('fitnessWindow')!=FITNESS_WINDOW:
            raise ValueError(f'{key}: saved B no longer matches the selected Fitness 7 winner.')
        e_path=receipts/f'{winner["ticker"]}--{bot}--annual-winner-count-e.json.gz'
        valid=False
        if e_path.is_file():
            e=json.load(gzip.open(e_path,'rt',encoding='utf-8'))
            valid=(e.get('archive',{}).get('id')==winner['id'] and e.get('fitnessWindow')==FITNESS_WINDOW
                   and e.get('rawResult') is not None and e.get('sizingChecks') is not None)
        status[key]=dict(selectedMode=winner['mode'],status='complete' if valid else 'pending')
    progress=target/'annual-winner-progress-e.json'
    failures=target/'annual-winner-failures-e.jsonl'
    completed=target/'annual-winner-completed-e.jsonl'
    def checkpoint():
        tmp=progress.with_suffix('.tmp')
        count=sum(row['status']=='complete' for row in status.values())
        tmp.write_text(json.dumps(dict(processId=os.getpid(),arm='E',inputVersion='legacy-integrated-outer-zones',
            resumed=True,expected=len(chosen),completed=count,status=status),indent=2),'utf-8')
        tmp.replace(progress)
    checkpoint()
    pending=[(w,o,output) for w,o in chosen if status[f'{w["ticker"]}/{w["bot"]}']['status']!='complete']
    print(f'E resume: {len(chosen)-len(pending)}/{len(chosen)} preserved; {len(pending)} pending.',flush=True)
    with ProcessPoolExecutor(max_workers=6) as pool:
        futures={pool.submit(evaluate_e,job):job for job in pending}
        for future in as_completed(futures):
            winner,_,_=futures[future]
            key=f'{winner["ticker"]}/{winner["bot"]}'
            try:
                result=future.result()
                bot=winner['bot'].removesuffix('/long')
                e=json.load(gzip.open(receipts/f'{winner["ticker"]}--{bot}--annual-winner-count-e.json.gz',
                                      'rt',encoding='utf-8'))
                if not e.get('rawResult') or not e.get('sizingChecks'):
                    raise ValueError(f'{key}: E receipt lacks replay/fill trace.')
                status[key]['status']='complete'
                with completed.open('a',encoding='utf-8') as stream:
                    stream.write(json.dumps(dict(pair=key,phase='E-resume',result=result,
                        countAddsFilled=e.get('countAddsFilled'),sizingChecks=len(e['sizingChecks'])))+'\n')
                print(f'{result}; adds={e.get("countAddsFilled")}; checks={len(e["sizingChecks"])}',flush=True)
            except Exception as error:
                status[key]['status']='failed'
                with failures.open('a',encoding='utf-8') as stream:
                    stream.write(json.dumps(dict(pair=key,phase='E-resume',error=repr(error)))+'\n')
                print(key,'E FAILED',repr(error),flush=True)
            checkpoint()
    print('E resumed',sum(v['status']=='complete' for v in status.values()),'of',len(status),flush=True)


def run_f_only(output):
    output=Path(output)
    target=output/'liquidity-aware-count'
    receipts=target/'receipts'
    receipts.mkdir(parents=True,exist_ok=True)
    chosen=winners()
    status={}
    for winner,_ in chosen:
        key=f'{winner["ticker"]}/{winner["bot"]}'
        bot=winner['bot'].removesuffix('/long')
        b=json.load(gzip.open(receipts/f'{winner["ticker"]}--{bot}--annual-winner-count-b.json.gz',
                              'rt',encoding='utf-8'))
        if b.get('archive',{}).get('id')!=winner['id'] or b.get('fitnessWindow')!=FITNESS_WINDOW:
            raise ValueError(f'{key}: F blocked because saved B is not the matched F7 winner.')
        f_path=receipts/f'{winner["ticker"]}--{bot}--annual-winner-count-f.json.gz'
        valid=False
        if f_path.is_file():
            try:
                f=json.load(gzip.open(f_path,'rt',encoding='utf-8'))
                valid=(f.get('archive',{}).get('id')==winner['id'] and f.get('fitnessWindow')==FITNESS_WINDOW
                       and f.get('liquidityInput',{}).get('version')==_F_INPUT_VERSION)
            except (OSError,ValueError,json.JSONDecodeError):
                valid=False
        status[key]=dict(selectedMode=winner['mode'],status='complete' if valid else 'pending')
    progress=target/'annual-winner-progress-f.json'
    failures=target/'annual-winner-failures-f.jsonl'
    completed=target/'annual-winner-completed-f.jsonl'
    def checkpoint(stage='running'):
        tmp=progress.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(processId=os.getpid(),arm='F',inputVersion=_F_INPUT_VERSION,
            expected=len(chosen),completed=sum(v['status']=='complete' for v in status.values()),
            stage=stage,status=status),indent=2),'utf-8')
        tmp.replace(progress)
    checkpoint('building-shared-inputs')
    scope=baseline.read('scope.json')
    shared_paths={}
    for ticker in ('SPY','GLD','USO'):
        path=target/f'annual-winner-F-shared-inputs-{ticker}.json.gz'
        valid=False
        if path.is_file():
            try:
                data=json.load(gzip.open(path,'rt',encoding='utf-8'))
                valid=(data.get('version')==_F_INPUT_VERSION and data.get('fitnessWindow')==FITNESS_WINDOW
                       and data.get('modelRoster')==FITNESS7_ROSTER)
            except (OSError,ValueError,json.JSONDecodeError):
                valid=False
        if not valid:
            market=annual.replay.data[ticker]['rows']
            counts,state=fitness7(ticker,scope,market)
            path=build_f_shared_inputs(ticker,scope,counts,state,market)
        shared_paths[ticker]=dict(path=str(path.resolve().relative_to(ROOT)),
            sha256=__import__('hashlib').sha256(path.read_bytes()).hexdigest())
    checkpoint('running')
    pending=[(w,o,output) for w,o in chosen if status[f'{w["ticker"]}/{w["bot"]}']['status']!='complete']
    if not pending:
        print(f'F already complete: {len(chosen)}/{len(chosen)}',flush=True)
        return
    preferred=next((job for job in pending if (job[0]['ticker'],job[0]['bot'])==('SPY','supertrend_long/long')),
                   next((job for job in pending if job[0]['ticker']=='SPY'),pending[0]))
    def verify_f(job,result):
        winner,_,_=job
        key=f'{winner["ticker"]}/{winner["bot"]}'
        bot=winner['bot'].removesuffix('/long')
        f=json.load(gzip.open(receipts/f'{winner["ticker"]}--{bot}--annual-winner-count-f.json.gz',
                              'rt',encoding='utf-8'))
        if not f.get('sizingChecks') or f.get('rawResult') is None:
            raise ValueError(f'{key}: F receipt lacks applied multipliers or replay receipts.')
        count_fills={row['fill']['orderId'] for row in result['pyramidFillOrders']}
        fills={row['orderId'] for row in result['allFills'] if row.get('status')=='fill'}
        if not count_fills.issubset(fills):
            raise ValueError(f'{key}: one or more F Count adds have no execution fill.')
        for check in f['sizingChecks']:
            if not set(check.get('forecastMeanModels') or ()).issubset(set(FITNESS7_ROSTER)):
                raise ValueError(f'{key}: F price mean includes a removed or ineligible model.')
            if {'dlinear.return','timesfm.sequence'} & set(check.get('forecastMeanModels') or ()):
                raise ValueError(f'{key}: F price mean includes DLinear or TimesFM.')
            expected=(check['baseSizingCount']*check['kronosMultiplier']
                      *check['liquidityDistanceMultiplier']*check['volatilityMultiplier'])
            if not isclose(expected,check['combinedMultiplier'],rel_tol=0,abs_tol=1e-9):
                raise ValueError(f'{key}: F stack does not reconcile at {check["cutoff"]}.')
            audit=check.get('zoneAudit') or {}
            band=check.get('opposingZone')
            if check['liquidityDistanceMultiplier']<0 or check['liquidityDistanceMultiplier']>2:
                raise ValueError(f'{key}: F liquidity multiplier is outside the existing 0x-2x curve.')
            if audit.get('status')=='available' and band:
                near=band['low'] if check['side']>0 else band['high']
                expected_distance=check['side']*(near-check['mark'])/audit['atr']-.25
                if not isclose(expected_distance,check['safeDistanceAtr'],rel_tol=0,abs_tol=1e-9):
                    raise ValueError(f'{key}: F ATR buffer was not applied exactly once at {check["cutoff"]}.')
        return f
    def execute_probe(job):
        winner,_,_=job
        key=f'{winner["ticker"]}/{winner["bot"]}'
        try:
            evaluate_f(job)
            bot=winner['bot'].removesuffix('/long')
            result=json.load(gzip.open(receipts/f'{winner["ticker"]}--{bot}--annual-winner-count-f.json.gz',
                                       'rt',encoding='utf-8'))['rawResult']
            f=verify_f(job,result)
            status[key]['status']='complete'
            with completed.open('a',encoding='utf-8') as stream:
                stream.write(json.dumps(dict(pair=key,phase='F-probe',result=f'{key} F saved',
                    countAddsFilled=f.get('countAddsFilled'),sizingChecks=len(f['sizingChecks'])))+'\n')
            checkpoint()
            print(f'{key} F probe verified; adds={f.get("countAddsFilled")}; audited decisions={len(f["sizingChecks"])}',flush=True)
        except Exception as error:
            status[key]['status']='failed'
            with failures.open('a',encoding='utf-8') as stream:
                stream.write(json.dumps(dict(pair=key,phase='F-probe',error=repr(error)))+'\n')
            checkpoint()
            raise
    execute_probe(preferred)
    remaining=[job for job in pending if (job[0]['ticker'],job[0]['bot'])!=(preferred[0]['ticker'],preferred[0]['bot'])]
    with ProcessPoolExecutor(max_workers=6) as pool:
        futures={pool.submit(evaluate_f,job):job for job in remaining}
        for future in as_completed(futures):
            winner,_,_=futures[future]
            key=f'{winner["ticker"]}/{winner["bot"]}'
            try:
                future.result()
                result=json.load(gzip.open(receipts/f'{winner["ticker"]}--{winner["bot"].removesuffix("/long")}--annual-winner-count-f.json.gz',
                                           'rt',encoding='utf-8'))['rawResult']
                f=verify_f(futures[future],result)
                status[key]['status']='complete'
                with completed.open('a',encoding='utf-8') as stream:
                    stream.write(json.dumps(dict(pair=key,phase='F',result=f'{key} F saved',
                        countAddsFilled=f.get('countAddsFilled'),sizingChecks=len(f['sizingChecks'])))+'\n')
                print(f'{key} F saved; adds={f.get("countAddsFilled")}; audited decisions={len(f["sizingChecks"])}',flush=True)
            except Exception as error:
                status[key]['status']='failed'
                with failures.open('a',encoding='utf-8') as stream:
                    stream.write(json.dumps(dict(pair=key,phase='F',error=repr(error)))+'\n')
                print(key,'F FAILED',repr(error),flush=True)
            checkpoint()
    print('F completed',sum(v['status']=='complete' for v in status.values()),'of',len(status),flush=True)


def run_final_confidence_count_case(ticker,bot,output,*,validation_sessions=None):
    validate_final_math()
    output=Path(output)
    input_path=output/'inputs'/f'{ticker}-shared-count-cutoffs.json.gz'
    receipt_path=output/'receipts'/f'{ticker}--{bot}--confidence-count-complete.json.gz'
    if receipt_path.exists():
        raise FileExistsError(f'The corrected receipt already exists: {receipt_path}')
    name=bot+'/long'
    full_scope=baseline.read('scope.json')
    scope=dict(full_scope)
    full_market=annual.replay.data[ticker]['rows']
    measurement_scope=scope
    market=full_market
    validation_only=validation_sessions is not None
    if validation_only:
        selected=list(validation_sessions)
        scored=list(full_scope['scoredSessions'])
        if (not selected or selected!=sorted(selected)
                or any(day not in scored for day in selected)):
            raise ValueError('Short validation sessions must be a nonempty ordered subset of saved scored sessions.')
        first=scored.index(selected[0]); last=scored.index(selected[-1])
        if scored[first:last+1]!=selected:
            raise ValueError('Short validation sessions must be contiguous in the saved trading calendar.')
        warmup_start=first-20
        if warmup_start<0:
            raise ValueError('Short validation needs 20 prior completed pressure sessions.')
        measurement_scope=dict(full_scope)
        measurement_scope['scoredSessions']=scored[warmup_start:last+1]
        measurement_scope['executionStart']=measurement_scope['scoredSessions'][0]
        measurement_scope['executionEndExclusive']=(datetime.fromisoformat(selected[-1]).date()+timedelta(days=1)).isoformat()
        scope['scoredSessions']=list(measurement_scope['scoredSessions'])
        scope['executionStart']=measurement_scope['executionStart']
        scope['executionEndExclusive']=measurement_scope['executionEndExclusive']
        final_market_index=next((i for i,row in enumerate(full_market) if row['session']==selected[-1]),None)
        if final_market_index is None:
            raise ValueError('Short validation end session is missing from saved daily market data.')
        market=full_market[:final_market_index+1]
    if input_path.is_file():
        shared=json.load(gzip.open(input_path,'rt',encoding='utf-8'))
        if (shared.get('version') not in ('confidence-count-final-fitness7-multistructure.v1',
                                          'confidence-count-final-market-memory-v3')
                or shared.get('ticker')!=ticker or shared.get('modelRoster')!=FITNESS7_ROSTER):
            raise ValueError(f'Existing corrected {ticker} Count inputs do not match the requested Fitness 7 system.')
        counts={as_timestamp(key):value for key,value in shared['fitness7Counts'].items()}
        shared_file=input_path
    else:
        counts,state=fitness7(ticker,measurement_scope,market)
        shared_file=build_f_shared_inputs(ticker,measurement_scope,counts,state,market,destination=input_path,
            version='confidence-count-final-fitness7-current-inputs.v1',measure_current_zone=False)
        shared=json.load(gzip.open(shared_file,'rt',encoding='utf-8'))
        shared=build_final_structure_inputs(ticker,market,shared,scope['feed'])
        save(shared_file,shared)

    if shared.get('forecastPriceMethod')!='ordinary median of eligible saved 1Day horizon-1 closing prices':
        saved_origins=shared.get('origins',{})
        saved_memory=shared.get('marketMemoryHistoryByCutoff')
        saved_zone_geometry=shared.get('zoneGeometry')
        median_shared_path=build_f_shared_inputs(ticker,measurement_scope,counts,None,market,
            destination=input_path,version='confidence-count-final-market-memory-v3',measure_current_zone=False)
        median_shared=json.load(gzip.open(median_shared_path,'rt',encoding='utf-8'))
        for cutoff_key,row in median_shared.get('origins',{}).items():
            previous=saved_origins.get(cutoff_key,{})
            if previous.get('structures') is not None:
                row['structures']=previous['structures']
            if previous.get('fDonchianBand') is not None:
                row['fDonchianBand']=previous['fDonchianBand']
        median_shared['structuresPerCutoff']=True
        median_shared['marketMemoryHistoryByCutoff']=saved_memory
        median_shared['zoneGeometry']=saved_zone_geometry
        median_shared['forecastPriceMethod']='ordinary median of eligible saved 1Day horizon-1 closing prices'
        shared=median_shared
        shared_file=input_path
        save(shared_file,shared)

    if (shared.get('version')!='confidence-count-final-market-memory-v3'
            or not shared.get('marketMemoryHistoryByCutoff')):
        shared=build_final_structure_inputs(ticker,market,shared,scope['feed'])
        save(shared_file,shared)
    kronos_price_path_audit=attach_saved_kronos_lead1_close(ticker,market,shared)
    save(shared_file,shared)

    a_path=ROOT/'liquidity-aware-count'/'receipts'/f'{ticker}--{bot}--annual-winner-original.json.gz'
    if not a_path.is_file():
        raise ValueError('The preserved original A receipt is required; it will not be regenerated.')
    original=json.load(gzip.open(a_path,'rt',encoding='utf-8'))
    old=baseline.read(f'{ticker}-baseline.json')['bots'][name]['base']
    start=scope['startingCapital']
    if ticker=='USO' and bot=='trix_signal' and not isclose(
            original['metrics']['pnl'],50178.70,rel_tol=0,abs_tol=.005):
        raise ValueError(f"USO/TRIX original A does not match the requested $50,178.70 receipt: {original['metrics']['pnl']}")
    if not isclose(original['metrics']['pnl'],old['endingEquity']-start,rel_tol=0,abs_tol=.005):
        raise ValueError('The preserved A receipt does not match the saved original baseline.')
    if fill_signature(original['fills'])!=fill_signature(old['allFills']):
        raise ValueError('The preserved A fills do not match the saved original bot research.')

    origins=shared['origins']
    forecast_accuracy=forecast_accuracy_metrics(market,origins)

    primary=ROOT/f'{ticker}-{len(full_scope["scoredSessions"])}-session-results.json'
    saved_training=archive_fields(primary,('thresholdTraining',))['thresholdTraining'][name]
    if 'base' not in saved_training:
        raise ValueError('The saved original native authorization evidence is unavailable.')
    training={'base':saved_training['base']}
    risk={}
    for cutoff,row in baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows'].items():
        normalized=row['volatilityCount']
        risk[as_timestamp(cutoff)]=dict(normalized=normalized,additive=fsum(
            row['models'][model]['forecastVote']*row['models'][model]['fit']['fitFactor']
            for model in scope['volatilityModels']) if normalized is not None else None)
    annual.prepare_ticker(ticker,scope,counts,risk)

    sizing_checks=[]
    entry_protection_checks=[]
    slippage_rate=0.
    market_index={as_timestamp(bar['availableAfter']):index for index,bar in enumerate(market)}
    def permission(cutoff,held,factor):
        key=as_timestamp(cutoff).isoformat()
        row=origins.get(key)
        if row is None:
            return dict(allowPyramid=False,allowVolatilityBoost=False,allowReversePyramid=False,
                        baseSizingCount=0.,positionRelativeCount=None,targetMultiplier=1.,
                        zoneMultiplier=1.,kronosMultiplier=1.,warningReasons=['missing-decision-evidence'],
                        sizingDataStatus='missing-current-cutoff')
        decision=final_count_permission(row,1 if held>0 else -1)
        decision.update(cutoff=key,currentReference='nearest-opposing-completed-structure',
                        targetPrincipalReference='executed-original-opening-principal')
        sizing_checks.append(dict(decision))
        return decision

    def opportunity_sizing(origin,side,entry_price,index):
        estimate=predicted_net_opportunity(origin,side,entry_price,float(fee_rate_from_bps(scope['feeBps'])))
        net_return=(estimate['netOpportunityPerShare']/entry_price
            if estimate.get('valid') and entry_price>0 else None)
        return {**estimate,'netPredictedReturn':net_return,
            'valid':bool(estimate.get('valid') and type(net_return) in (int,float)
                and isfinite(net_return))}

    def entry_guard(cutoff,held,signal_price,current_permission,decision_row):
        key=as_timestamp(cutoff).isoformat()
        origin=origins.get(key)
        momentum=decision_row.get('momentumDecision')
        if momentum is not None:
            side=1 if held>0 else -1
            executable=float(decision_row['executablePrice'])
            if origin is None:
                return dict(allowPyramid=False,entryProtectionValid=False,
                    protectionReasons=['missing-saved-forecast-origin'])
            at_execution=final_count_permission(origin,side,executable)
            index=market_index.get(as_timestamp(cutoff))
            opportunity=opportunity_sizing(origin,side,executable,index)
            reasons=[]
            if not decision_row.get('dailyAuthorizationValid'):
                reasons.append('no-valid-daily-investment-authorization')
            if not momentum.get('momentumConfirmed'):
                reasons.append('momentum-not-confirmed')
            if not decision_row.get('countSleeveProfitableAfterCosts'):
                reasons.append('existing-count-sleeve-not-profitable-after-costs')
            if not at_execution.get('inTradeZone') or at_execution.get('zoneProtectionBlocked'):
                reasons.append('executable-price-outside-trade-zone')
            if at_execution.get('remainingRoomBeforeHarvest') is None or at_execution[
                    'remainingRoomBeforeHarvest']<.25*float(origin.get('structures',{}).get('atr') or 0.):
                reasons.append('insufficient-room-before-harvest')
            if not opportunity['valid']:
                reasons.append('predicted-closing-price-unavailable')
            elif opportunity['netOpportunityPerShare']<=0:
                reasons.append('predicted-net-opportunity-exhausted')
            if decision_row.get('unfilledAuthorizedDailyTarget',0)<=0:
                reasons.append('no-unfilled-authorized-daily-target')
            allowed=bool(not reasons and current_permission.get('immediateCountValid')
                and current_permission.get('immediateCount',0)>0)
            entry_protection_checks.append(dict(cutoff=key,session=decision_row.get('session'),
                decisionPrice=signal_price,executablePrice=executable,momentumDecision=momentum,
                predictedClose=opportunity.get('predictedClose'),
                predictedNetOpportunityPerShare=opportunity.get('netOpportunityPerShare'),
                predictedNetReturn=opportunity.get('netPredictedReturn'),
                medianForecastModels=opportunity.get('forecastModels'),
                remainingRoom=at_execution.get('remainingRoomBeforeHarvest'),
                unfilledAuthorizedDailyTarget=decision_row.get('unfilledAuthorizedDailyTarget'),
                blocked=not allowed,reasons=reasons))
            return {**at_execution,'allowPyramid':allowed,'dailyAuthorized':allowed,
                'predictedNetReturn':opportunity.get('netPredictedReturn'),
                'adjustedCount':at_execution.get('combinedMultiplier'),
                'targetMultiplier':at_execution.get('volatilityMultiplier') or 1.,
                'entryProtectionValid':True,'executableReferencePrice':executable,
                'predictedClose':opportunity.get('predictedClose'),
                'predictedNetOpportunityPerShare':opportunity.get('netOpportunityPerShare'),
                'medianForecastModels':opportunity.get('forecastModels'),
                'momentumAuthorized':allowed,'protectionReasons':reasons}
        index=market_index.get(as_timestamp(cutoff))
        side=1 if held>0 else -1
        if origin is None or index is None or index+1>=len(market):
            return dict(allowPyramid=False,protectionReasons=['missing-executable-market-data'],
                entryProtectionValid=False)
        execution_bar=market[index+1]
        if execution_bar['session']!=decision_row.get('session'):
            return dict(allowPyramid=False,protectionReasons=['executable-session-mismatch'],
                entryProtectionValid=False)
        reference_open=float(execution_bar['open'])
        executable_price=adverse_execution_price(reference_open,side,slippage_rate)
        decision_price=float(origin['mark'])
        at_decision=final_count_permission(origin,side,decision_price)
        at_execution=final_count_permission(origin,side,executable_price)
        opportunity=opportunity_sizing(origin,side,executable_price,index)
        reasons=list(at_execution.get('sizingWarnings') or [])
        if at_execution.get('zoneProtectionBlocked'):
            reasons.append('actual-executable-price-inside-structural-zone')
        if not opportunity['valid']:
            reasons.append('predicted-closing-price-unavailable')
        elif opportunity['netOpportunityPerShare']<=0:
            reasons.append('predicted-net-opportunity-exhausted')
        allowed=bool(current_permission.get('immediateCountValid')
            and current_permission.get('immediateCount',0)>0 and at_execution.get('allowPyramid')
            and opportunity['valid'] and opportunity['netOpportunityPerShare']>0)
        check=dict(cutoff=key,session=execution_bar['session'],signalReferencePrice=signal_price,
            decisionPrice=decision_price,executionOpen=reference_open,
            executablePrice=executable_price,decisionZoneProtection=at_decision.get('zoneProtection',()),
            executableZoneProtection=at_execution.get('zoneProtection',()),
            predictedClose=opportunity.get('predictedClose'),
            predictedNetOpportunityPerShare=opportunity.get('netOpportunityPerShare'),
            predictedNetReturn=opportunity.get('netPredictedReturn'),
            blocked=not allowed,reasons=reasons)
        entry_protection_checks.append(check)
        return {**at_execution, 'allowPyramid':allowed,'entryProtectionValid':True,
            'dailyAuthorized':allowed,'openingPrice':reference_open,
            'predictedClose':opportunity.get('predictedClose'),
            'predictedNetOpportunityPerShare':opportunity.get('netOpportunityPerShare'),
            'predictedNetReturn':opportunity.get('netPredictedReturn'),
            'adjustedCount':at_execution.get('combinedMultiplier'),
            'targetMultiplier':at_execution.get('volatilityMultiplier') or 1.,
            'medianForecastModels':opportunity.get('forecastModels'),
            'signalReferencePrice':signal_price,'decisionReferencePrice':decision_price,
            'executionSession':execution_bar['session'],'executionOpen':reference_open,
            'modeledSlippagePerShare':0.,
            'executableReferencePrice':executable_price,
            'decisionZoneProtection':at_decision.get('zoneProtection',()),
            'protectionReasons':reasons}

    def harvest_rule(cutoff,side,mark,profitable,count_exit,permission_value):
        key=as_timestamp(cutoff).isoformat()
        row=origins.get(key,{})
        index=market_index.get(as_timestamp(cutoff))
        opening=market[index+1] if index is not None and index+1<len(market) else None
        opening_price=float(opening['open']) if opening else None
        opportunity=(predicted_net_opportunity(row,side,opening_price,float(fee_rate_from_bps(scope['feeBps'])))
            if opening_price is not None else dict(valid=False,predictedClose=row.get('predictedClose'),
                netOpportunityPerShare=None,missingPriceModels=row.get('forecastMedianMissingPriceModels',()),
                forecastModels=row.get('forecastMedianModels',())))
        renewal_failure=(permission_value.get('countSleeveQuantity',0)>0
            and (not opportunity.get('valid') or opportunity.get('netOpportunityPerShare') is None
                 or opportunity['netOpportunityPerShare']<=0))
        permission_value.update(dailyRenewalFailure=renewal_failure,
            dailyRenewalFailureReason=('missing-predicted-close' if not opportunity.get('valid') else
                'no-favorable-remaining-predicted-opportunity' if renewal_failure else None),
            renewalExecutablePrice=opening_price,predictedClose=opportunity.get('predictedClose'),
            predictedNetOpportunityPerShare=opportunity.get('netOpportunityPerShare'),
            validPredictedClose=opportunity.get('valid'))
        return {**final_harvest_decision(row,side,permission_value),
                'cutoff':key,'referencePrice':mark,
                'openingRenewalAssessment':dict(eligible=bool(permission_value.get('countSleeveQuantity',0)),
                    executablePrice=opening_price,predictedClose=opportunity.get('predictedClose'),
                    predictedNetOpportunityPerShare=opportunity.get('netOpportunityPerShare'),
                    failed=renewal_failure,reason=permission_value.get('dailyRenewalFailureReason')),
                'profitableStructuralHarvestHandledBy':'completed-intraday-momentum-or-end-session-assessment',
                'volumePressureRole':'same-zone continuation evidence for a profitable Harvest only'}

    def native_count_adjustment(strategy,native_order,native_order_id,fill_index,side,native_quantity,price):
        cutoff=getattr(strategy,'current_count_cutoff',None)
        row=origins.get(as_timestamp(cutoff).isoformat()) if cutoff else None
        native_fill_time=strategy.broker.data_source.get_datetime()
        event=dict(owner='native-count-adjusted',parentNativeOrderId=native_order_id,nativeFillIndex=fill_index,
            fillTime=native_fill_time.isoformat(),
            cutoff=as_timestamp(cutoff).isoformat() if cutoff else None,side='LONG' if side>0 else 'SHORT',
            nativeFillTime=native_fill_time.isoformat(),nativeFillQuantity=float(native_quantity),
            nativeFillPrice=float(price))
        if row is None:
            event.update(status='unavailable',reason='missing-saved-count-origin')
        else:
            native_decision_principal=fsum(float(tx.quantity)*float(tx.price) for tx in native_order.transactions)
            plan=native_count_adjustment_plan(row,side,native_decision_principal,price)
            permission=plan['permission']
            immediate=plan['immediateCount']
            volatility=plan['volatilityFactor']
            kronos=plan['kronosFactor']
            valid=plan['valid']
            adjusted=plan['adjustedCount']
            factor=plan['nativeInvestmentFactor']
            event.update(immediateCount=immediate,volatilityFactor=volatility,kronosFactor=kronos,
                kronosAdjustmentDirection=permission.get('kronosAdjustmentDirection'),adjustedCount=adjusted,
                nativeInvestmentFactor=factor,
                formula='1 + abs(AdjustedCount) when positive; 1 / (1 + abs(AdjustedCount)) when negative')
            adjustment_delta=plan['incrementalAdjustmentPrincipal']
            event.update(nativeDecisionFillQuantity=float(native_quantity),
                nativeDecisionPrincipal=native_decision_principal,
                nativeTargetPrincipalForThisDecision=plan['targetPrincipalForThisDecision'],
                targetSharesAtExecutablePrice=plan['targetSharesAtExecutablePrice'],
                requestedIncrementalAdjustmentPrincipal=adjustment_delta)
            if not valid:
                event.update(status='unavailable',reason='invalid-count-volatility-or-kronos-evidence')
            else:
                requested=plan['requestedAdjustmentQuantity']
                quantity=requested
                position=strategy.get_position(ticker)
                held=float(position.quantity) if position else 0.
                day_count_quantity=sum((Decimal(str(lot[0])) for lot in strategy.count_lots),Decimal(0))
                native_available_quantity=max(Decimal(0),abs(Decimal(str(held)))-day_count_quantity)
                event.update(lumibotPositionQuantity=held,dayCountOwnedQuantity=float(day_count_quantity),
                    nativeAvailableQuantityForAdjustment=float(native_available_quantity))
                if adjusted<0:
                    quantity=min(quantity,int(native_available_quantity))
                if adjusted>0 and requested:
                    cash=Decimal(str(strategy.get_cash()))
                    equity=cash+Decimal(str(held))*Decimal(str(price))
                    limit=equity*Decimal(str(scope.get('capitalLimitPercent') or 100.))/100
                    available=max(Decimal(0),min(cash,limit-abs(Decimal(str(held))*Decimal(str(price)))))
                    reserved=Decimal(0)
                    opening_actions={'ENTER','SHORT','ADD','ADD_SHORT','COUNT_NATIVE_ADD'}
                    for pending_order in strategy.get_tracked_orders():
                        pending_id=str(pending_order.identifier)
                        if (not pending_order.is_active()
                                or strategy.intents.get(pending_id) not in opening_actions):
                            continue
                        filled_pending=sum((Decimal(str(tx.quantity)) for tx in pending_order.transactions),Decimal(0))
                        remaining_pending=max(Decimal(0),Decimal(str(pending_order.quantity))-filled_pending)
                        pending_price=Decimal(str(pending_order.limit_price or price))
                        reserved+=remaining_pending*pending_price*(Decimal(1)+fee_rate_from_bps(scope['feeBps']))
                    affordable=int(max(Decimal(0),available-reserved)//(Decimal(str(price))*(Decimal(1)+
                        fee_rate_from_bps(scope['feeBps']))))
                    quantity=min(requested,affordable)
                    event.update(availableCapital=float(available),reservedPendingCapital=float(reserved))
                event.update(requestedAdjustmentQuantity=requested,permittedAdjustmentQuantity=quantity)
                if quantity<=0:
                    event.update(status='not-required' if requested==0 else 'blocked',
                        reason='zero-whole-share-adjustment-or-capital-limit')
                else:
                    increase=adjusted>0
                    action=plan['action']
                    order_side=('buy' if side>0 else 'sell_short') if increase else ('sell' if side>0 else 'buy_to_cover')
                    order=strategy.create_order(ticker,quantity,order_side)
                    identity=str(order.identifier)
                    strategy.intents[identity]=action
                    strategy.submit_order(order)
                    source=strategy.broker.data_source
                    previous=source.get_datetime()
                    try:
                        strategy.broker._execute_filled_order(order,float(price),float(quantity),strategy)
                        strategy._executor.process_queue(skip_first_iteration_events=False)
                        filled=sum(float(tx.quantity) for tx in order.transactions)
                        if not filled:
                            strategy.cancel_pending(order)
                            strategy._executor.process_queue(skip_first_iteration_events=False)
                            event.update(status='not-filled',orderId=identity,orderStatus=str(order.status))
                        else:
                            fill_price=sum(float(tx.price)*float(tx.quantity) for tx in order.transactions)/filled
                            if not isclose(filled,float(quantity),rel_tol=0,abs_tol=1e-8):
                                raise ValueError('Native Count adjustment did not fill its authorized quantity.')
                            if not isclose(fill_price,float(price),rel_tol=0,abs_tol=.005):
                                raise ValueError('Native Count adjustment did not fill at the native decision price.')
                            event.update(status='filled',orderId=identity,action=action,filledQuantity=filled,fillPrice=fill_price,
                                incrementalAdjustment=(filled if increase else -filled))
                            event['permittedIncrementalAdjustment']=(filled if increase else -filled)
                            count_step_row=getattr(strategy,'current_count_step_row',None)
                            if count_step_row is None:
                                raise ValueError('Native Count adjustment fill has no current decision ledger row.')
                            record={**event,'orderId':identity,'addPath':'native_count_adjustment',
                                'countOwner':'native-count-adjusted'}
                            count_step_row.setdefault('nativeCountAdjustmentOrders',[]).append(record)
                            count_step_row.setdefault('intradayOrders',[]).append(record)
                    finally:
                        source._datetime=previous
        count_step_row=getattr(strategy,'current_count_step_row',None)
        if count_step_row is None:
            raise ValueError('Native Count adjustment decision has no current decision ledger row.')
        count_step_row.setdefault('nativeCountAdjustments',[]).append(event)

    evidence=retained_observations(ticker,measurement_scope,market,include_local_pressure=False)
    momentum_inputs=build_intraday_momentum_inputs(
        market,evidence,shared['marketMemoryHistoryByCutoff'])
    from app.python_models import workbench_bots
    from functools import partial
    from unittest.mock import patch
    existing=workbench_bots.strategy_for
    slippage_events=[]
    def strategy(*args,**kwargs):
        return research_strategy(existing,{},(),True,None,policy=permission,harvest=True,
            full_harvest=True,independent_count=True,harvest_rule=harvest_rule,entry_guard=entry_guard,
            native_count_adjustment=native_count_adjustment,
            intraday_monitor=partial(monitor,ticker,evidence,None,False,count_protection=False,
                shared_zones={key:row['structures'] for key,row in origins.items() if row.get('structures')},
                zone_selector=select_active_harvest_zone,require_shared_zones=True,
                slippage_events=slippage_events,
                slippage_rate=slippage_rate,momentum_inputs=momentum_inputs,
                forecast_origins=origins,market_rows=market,count_permission=final_count_permission,
                kronos_sizing=final_kronos_sizing,predicted_opportunity=predicted_net_opportunity))(*args,**kwargs)
    fixed_config=('raw',None,False,'base')
    mode='confidence_count_complete'
    previous_replay_sessions=annual.replay.manifest.get('scoredSessions')
    if validation_only:
        annual.replay.manifest['scoredSessions']=list(scope['scoredSessions'])
    print(json.dumps(dict(status='running',processId=os.getpid(),ticker=ticker,bot=bot,mode=mode,
        sessions=len(scope['scoredSessions']),fitnessWindow=FITNESS_WINDOW,
        dailyOpeningPressureGate=False,intradayDecisionSchedule='completed 30-minute decisions 10:30-15:30 Eastern; end-of-session decision at 15:55',
        intradayDecision='momentum invalidation, qualified structural Harvest, target investment and overnight renewal',
        historicalIntensityReference='previous 20 valid measurements per same side and zone type',
        tradeZonePressureTrading=False,independentPressureLiquidation=False,
        feeBps=scope['feeBps'],slippagePerShare=scope['slippagePerShare'],
        originalARerun=False,newForecastInference=False),indent=2),flush=True)
    try:
        with patch.object(workbench_bots,'strategy_for',strategy):
            _,arms=annual.compare_bot(bot,old,set(),training,{mode:fixed_config})
    finally:
        if validation_only:
            annual.replay.manifest['scoredSessions']=previous_replay_sessions
    result=arms[mode]
    intraday_rows=[{**session,'intradayDecision':decision} for session in result.get('sessionDecisions',())
        for decision in session.get('intradayDecisions',())]
    native_count_adjustment_ledger=[event for session in result.get('sessionDecisions',())
        for event in session.get('nativeCountAdjustments',())]
    native_count_adjustment_orders=[event for session in result.get('sessionDecisions',())
        for event in session.get('nativeCountAdjustmentOrders',())]

    fills_by_order={row['orderId']:row for row in result['allFills'] if row.get('status')=='fill'}
    investment_decisions=[]
    seen_investment_decisions=set()
    count_add_order_ids=sorted({event['fill']['orderId'] for event in result.get('pyramidFillOrders',())
        if (event.get('decision') or {}).get('addPath')=='count_target'})
    market_by_session={row['session']:row for row in market}
    for event in result.get('pyramidFillOrders',()):
        decision=event['decision']; fill=event['fill']
        if decision.get('addPath')!='count_target':
            continue
        if fill['orderId'] in seen_investment_decisions:
            continue
        seen_investment_decisions.add(fill['orderId'])
        audit=decision.get('zonePermissions',{})
        side=1 if fill.get('side') in ('buy','buy_to_cover') else -1
        day_bar=market_by_session.get(fill.get('session'))
        actual_close_mark=(side*(float(day_bar['close'])-float(fill['price']))
            -float(fee_rate_from_bps(scope['feeBps']))*(float(day_bar['close'])+float(fill['price']))
            if day_bar else None)
        investment_decisions.append(dict(cutoff=decision.get('cutoff'),session=fill.get('session'),
            orderId=fill['orderId'],immediateCount=audit.get('immediateCount'),
            countIntradayExecution=bool(decision.get('countIntradayExecution')),
            volatilityMultiplier=audit.get('volatilityMultiplier'),kronosMultiplier=audit.get('kronosMultiplier'),
            combinedMultiplier=audit.get('combinedMultiplier'),
            medianPredictedClose=audit.get('predictedClose'),
            medianForecastModels=audit.get('medianForecastModels'),
            predictedNetReturn=audit.get('predictedNetReturn'),
            predictedNetRewardPerShare=audit.get('predictedNetOpportunityPerShare'),
            decisionPrice=audit.get('decisionReferencePrice'),executablePrice=audit.get('executableReferencePrice'),
            decisionZoneProtection=audit.get('decisionZoneProtection'),
            executableZoneProtection=audit.get('zoneProtection'),
            targetPrincipal=decision.get('targetInvestment'),requestedAdditional=decision.get('additionalInvestment'),
            committedPrincipal=decision.get('currentInvestment'),pendingPrincipal=decision.get('pendingInvestment'),
            permittedInvestment=decision.get('additionalInvestment'),executedInvestment=fill['quantity']*fill['price'],
            actualEntrySessionMarkedNetRewardPerShare=actual_close_mark,
            actualEntrySessionMarkedNetReward=(actual_close_mark*float(fill['quantity'])
                if actual_close_mark is not None else None),
            fill=fill))
    combined_pnl=result['endingEquity']-start
    count_exit_order_ids=set()
    for session_row in result.get('sessionDecisions',()):
        for order in ([session_row['intradayOrder']] if session_row.get('intradayOrder') else [])+list(
                session_row.get('intradayOrders',())):
            if order.get('action') in ('REDUCE','REDUCE_SHORT') and order.get('orderId'):
                count_exit_order_ids.add(order['orderId'])
        if session_row.get('action') in ('REDUCE','REDUCE_SHORT') and session_row.get('orderId'):
            count_exit_order_ids.add(session_row['orderId'])
    daycount_order_ids=set(count_add_order_ids)|count_exit_order_ids
    daycount_fills=[fill for fill in result.get('allFills',())
        if fill.get('status')=='fill' and fill.get('orderId') in daycount_order_ids]
    daycount_fees=fsum(float(fill.get('tradeCost') or 0.) for fill in daycount_fills)
    daycount_release_rows=[row for row in intraday_rows
        if type(row['intradayDecision'].get('realizedCountGross')) in (int,float)
        and type(row['intradayDecision'].get('realizedCountNet')) in (int,float)]
    daycount_release_events=[row['intradayDecision'] for row in daycount_release_rows]
    daycount_gross_profit=fsum(max(0.,float(event['realizedCountGross'])) for event in daycount_release_events)
    daycount_gross_loss=fsum(min(0.,float(event['realizedCountGross'])) for event in daycount_release_events)
    daycount_marked_net=fsum(float(event['realizedCountNet']) for event in daycount_release_events)
    account_trades=result.get('completedTrades',())
    account_gross_profit=fsum(max(0.,float(trade.get('pnl') or 0.)) for trade in account_trades)
    account_gross_loss=fsum(min(0.,float(trade.get('pnl') or 0.)) for trade in account_trades)
    daycount_actions=Counter(event.get('action','UNKNOWN') for event in (row['intradayDecision'] for row in intraday_rows))
    daycount_entry_sessions={row.get('session') for row in investment_decisions}
    daycount_same_session_exits=sum(row.get('session') in daycount_entry_sessions
        for row in daycount_release_rows if row['intradayDecision'].get('executionStatus')=='count-release-filled')
    next_session_by_session={bar['session']:market[i+1]['session'] for i,bar in enumerate(market[:-1])}
    retained_sessions={row['session'] for row in intraday_rows
        if row['intradayDecision'].get('action')=='RETAIN_OVERNIGHT_FRACTION'}
    investment_sessions={row.get('session') for row in investment_decisions
        if not row.get('countIntradayExecution')}
    next_morning_renewals=sum(next_session_by_session.get(day) in investment_sessions
        for day in retained_sessions)
    filled_release_events=[event for event in daycount_release_events
        if event.get('executionStatus')=='count-release-filled']
    daycount_capital_constrained=sum(row.get('orderStatus') in (
        'allocation_below_one_share','count_no_positive_predicted_net_return')
        for row in result.get('sessionDecisions',()))
    daycount_lumibot_net=daycount_gross_profit+daycount_gross_loss-daycount_fees
    deferred_harvests=[row['intradayDecision'] for row in intraday_rows
        if row['intradayDecision'].get('deferredHarvest')]
    for deferred in deferred_harvests:
        if not deferred.get('subsequentActualHarvest'):
            deferred['deferredHarvestStatus']='not-followed-by-actual-structural-harvest-in-period'
    account_executed_turnover=fsum(float(fill['quantity'])*float(fill['price'])
        for fill in result.get('allFills',()) if fill.get('status')=='fill')
    zone_pressure_counts=Counter()
    zone_failure_reasons=Counter()
    zone_pressure_by_identity=defaultdict(Counter)
    scored_sessions=set(scope['scoredSessions'])
    for session in scored_sessions:
        session_input=momentum_inputs.get(session,{})
        measures=list(session_input.get('decisions',()))
        if session_input.get('endOfSession'):
            measures.append(session_input['endOfSession'])
        for decision in measures:
            for metric in decision.get('regionPressure',{}).values():
                zone=metric.get('zoneIdentity','unknown')
                zone_pressure_by_identity[zone]['measurements']+=1
                zone_pressure_by_identity[zone]['occupancyQualified']+=int(metric.get('occupancyQualified',False))
                zone_pressure_by_identity[zone]['intensityQualified']+=int(metric.get('intensityQualified',False))
                zone_pressure_by_identity[zone]['qualified']+=int(metric.get('qualified',False))
                if metric.get('referenceStatus')=='insufficient-history':
                    zone_pressure_counts['insufficientHistoricalReferences']+=1
                    zone_pressure_by_identity[zone]['insufficientHistoricalReferences']+=1
                if metric.get('qualified'):
                    zone_pressure_counts['qualifiedMeasurements']+=1
                    imbalance=metric.get('marketDirectionalPressure')
                    if imbalance is not None and imbalance>=.10:
                        zone_pressure_counts['qualifiedPositiveMarketPressure']+=1
                    elif imbalance is not None and imbalance<=-.10:
                        zone_pressure_counts['qualifiedNegativeMarketPressure']+=1
                    else:
                        zone_pressure_counts['qualifiedNeutralPressure']+=1
                else:
                    zone_pressure_counts['unqualifiedMeasurements']+=1
                    for reason in metric.get('qualificationReasons',()):
                        zone_failure_reasons[reason]+=1
                        zone_pressure_by_identity[zone][f'unqualified:{reason}']+=1
    actual_decision_pressure=Counter(
        row['intradayDecision'].get('pressureStatus','UNQUALIFIED') for row in intraday_rows
        if row['intradayDecision'].get('countOwnedQuantity',0)>0
        and row['intradayDecision'].get('currentRegionType') in ('harvest','liquidity','breakout')
        and row['intradayDecision'].get('currentRegionSide')==(
            'upper' if row['intradayDecision'].get('positionSide')=='LONG' else 'lower'))
    pressure_decision_samples=[]
    for row in intraday_rows:
        event=row['intradayDecision']
        if event.get('countOwnedQuantity',0)>0 and event.get('currentRegionType') in (
                'harvest','liquidity','breakout'):
            pressure_decision_samples.append(dict(session=row['session'],decisionTime=event.get('time'),
                regionId=event.get('currentRegionId'),regionType=event.get('currentRegionType'),
                regionSide=event.get('currentRegionSide'),
                status=event.get('pressureStatus'),pressure=(event.get('currentRegionPressure') or {}).get('marketDirectionalPressure'),
                countOwnedQuantity=event.get('countOwnedQuantity')))
    deferred_harvests=[row['intradayDecision'] for row in intraday_rows
        if row['intradayDecision'].get('deferredHarvest')]
    legacy_raw_count=None
    if ticker=='USO' and bot=='trix_signal':
        legacy_archive=json.load((ROOT/f'{ticker}-{len(full_scope["scoredSessions"])}-session-results.json').open(encoding='utf-8'))
        legacy=legacy_archive['bots'][name]['raw_adds']
        legacy_raw_count=dict(netProfit=float(legacy['realizedNet'])+float(legacy['unrealizedMark']),
            realizedNet=float(legacy['realizedNet']),unrealizedMark=float(legacy['unrealizedMark']),
            maximumDrawdown=float(legacy['maxDrawdown']),peakCapitalExposure=float(legacy['peakExposure']),
            transactionCosts=float(legacy['costsPaid']),countAddFillCount=len(legacy['addsFilled']),
            fills=legacy['addsFilled'],source=str((ROOT/f'{ticker}-{len(full_scope["scoredSessions"])}-session-results.json').relative_to(ROOT)))
    superseded_path=output/'receipts'/f'{ticker}--{bot}--confidence-count-complete-superseded-four-hour-raw-pressure.json.gz'
    superseded_count=None
    if superseded_path.is_file():
        previous=json.load(gzip.open(superseded_path,'rt',encoding='utf-8'))
        superseded_count=dict(netProfit=previous.get('comparison',{}).get('combinedNativePlusCountProfit'),
            incrementalProfitVsOriginal=previous.get('comparison',{}).get('incrementalProfitVsOriginal'),
            maximumDrawdown=previous.get('comparison',{}).get('drawdown'),
            peakCapitalExposure=previous.get('comparison',{}).get('peakCapitalExposure'),
            originalReceipt=str(superseded_path.relative_to(Path(__file__).resolve().parents[4])))
    protected_decisions=[row for row in result.get('sessionDecisions',())
        if row.get('orderStatus')=='count_declined_zone_add']
    blocked_by_reason=Counter(reason for row in protected_decisions
        for reason in (row.get('zonePermissions',{}).get('protectionReasons') or ()))
    start_session=scope['scoredSessions'][0]
    end_session=scope['scoredSessions'][-1]
    if [row['session'] for row in result['equitySeries']]!=scope['scoredSessions']:
        raise ValueError('The Count replay did not use the saved annual session window.')
    original_pnl=original['metrics']['pnl']
    combined_pnl=result['endingEquity']-start
    receipt=dict(
        study='Original Bot vs Confidence Count',arm='confidence-count-complete',validationOnly=validation_only,
        validationTargetSessions=(list(validation_sessions) if validation_only else []),
        validationWarmupSessions=(measurement_scope['scoredSessions'][:-len(validation_sessions)]
            if validation_only else []),
        ticker=ticker,bot=bot,period=dict(start=start_session,end=end_session),
        equity=result['equitySeries'],
        originalReceipt=str(a_path.relative_to(ROOT)),
        originalBaseline=dict(netProfit=original_pnl,metrics=original['metrics'],
            fills=original['fills'],equity=original['equity']),
        forecastAccuracy=forecast_accuracy,
        forecastPriceMethod='ordinary median of eligible saved 1Day horizon-1 closes, without fitness weights',
        lumiBotAccountPerformance=dict(grossProfits=account_gross_profit,grossLosses=account_gross_loss,
            fees=result.get('costsPaid'),netProfit=combined_pnl,drawdown=result.get('maxDrawdown'),
            peakExposure=result.get('peakExposure'),averageExposure=result.get('averageClosingExposure')),
        dayCountTraderPerformance=dict(openingInvestments=sum(not row.get('countIntradayExecution')
                for row in investment_decisions),
            sameDayExitFills=daycount_same_session_exits,
            momentumInvalidations=sum(bool(row['intradayDecision'].get('initialMomentumInvalidation')
                or row['intradayDecision'].get('failedMomentumBreakout')) for row in intraday_rows),
            momentumPyramids=daycount_actions['MOMENTUM_ADD'],
            structuralHarvestFills=sum(event.get('action') in (
                'EARLY_HARVEST','END_OF_SESSION_HARVEST') for event in filled_release_events),
            endOfDayReleaseFills=sum(event.get('decisionType')=='end-of-session'
                for event in filled_release_events),
            fractionalOvernightContinuations=daycount_actions['RETAIN_OVERNIGHT_FRACTION'],
            nextMorningRenewals=next_morning_renewals,grossProfits=daycount_gross_profit,
            grossLosses=daycount_gross_loss,fees=daycount_fees,
            netProfitAfterLumiBotFees=daycount_lumibot_net,
            realizedCountNetAtTradingDecision=daycount_marked_net,
            CountOwnedOrderFills=len(daycount_fills),
            capitalConstrainedInvestments=daycount_capital_constrained,
            predictedRewardVsActualEntrySessionMark=[
                {key:row.get(key) for key in ('orderId','session','predictedNetReturn',
                    'predictedNetRewardPerShare','actualEntrySessionMarkedNetRewardPerShare',
                    'actualEntrySessionMarkedNetReward')} for row in investment_decisions]),
        legacyRawCountBenchmark=legacy_raw_count,
        supersededPreviousCompleteCountBenchmark=superseded_count,
        comparison=dict(periodAligned=not validation_only,combinedNativePlusCountProfit=combined_pnl,
            incrementalProfitVsOriginal=(None if validation_only else combined_pnl-original_pnl),
            profitRetainedRelativeToLegacyRawCount=(None if validation_only else combined_pnl/legacy_raw_count['netProfit']
                if legacy_raw_count and legacy_raw_count['netProfit'] else None),
            incrementalProfitRetentionVsLegacyCountUplift=(
                None if validation_only else
                (combined_pnl-original_pnl)/(legacy_raw_count['netProfit']-original_pnl)
                if legacy_raw_count and legacy_raw_count['netProfit']!=original_pnl else None),
            transactionCosts=result.get('costsPaid'),drawdown=result.get('maxDrawdown'),
            peakCapitalExposure=result.get('peakExposure'),
            averageClosingExposure=result.get('averageClosingExposure'),
            executedTurnover=account_executed_turnover,
            countAddsFilled=len(count_add_order_ids),
            intradayDecisionCount=len(intraday_rows),
            nativeCountAdjustments=dict(total=len(native_count_adjustment_ledger),
                increases=sum(e.get('action')=='COUNT_NATIVE_ADD' and e.get('status')=='filled' for e in native_count_adjustment_ledger),
                reductions=sum(e.get('action')=='COUNT_NATIVE_REDUCE' and e.get('status')=='filled' for e in native_count_adjustment_ledger),
                unavailable=sum(e.get('status')=='unavailable' for e in native_count_adjustment_ledger),
                blocked=sum(e.get('status')=='blocked' for e in native_count_adjustment_ledger)),
            intradayActions=dict(Counter(row['intradayDecision'].get('action','UNKNOWN')
                for row in intraday_rows)),
            volumePressureQualifiedMeasurements=zone_pressure_counts['qualifiedMeasurements'],
            volumePressureOccupancyQualified=fsum(v['occupancyQualified'] for v in zone_pressure_by_identity.values()),
            volumePressureIntensityQualified=fsum(v['intensityQualified'] for v in zone_pressure_by_identity.values()),
            volumePressureInsufficientHistory=zone_pressure_counts['insufficientHistoricalReferences'],
            volumePressureUnqualifiedMeasurements=zone_pressure_counts['unqualifiedMeasurements'],
            volumePressureUnqualifiedReasons=dict(zone_failure_reasons),
            volumePressureByStructuralRegion={key:dict(value) for key,value in sorted(zone_pressure_by_identity.items())},
            volumePressureByPositionAtActualDecision=pressure_decision_samples,
            qualifiedCurrentDecisionPressure=dict(actual_decision_pressure),
            blockedCountInvestments=len(protected_decisions),blockedInvestmentReasons=dict(blocked_by_reason),
            actualFavorablePressureHarvestDeferrals=len(deferred_harvests),
            deferralsFollowedByActualHarvest=sum(bool(row.get('subsequentActualHarvest')) for row in deferred_harvests),
            estimatedIncrementalProceedsAfterDeferral=fsum(
                float(row['subsequentActualHarvest']['estimatedIncrementalProceeds'])
                for row in deferred_harvests if row.get('subsequentActualHarvest')),
            pressureProtectiveResets=0),
        settings=dict(nativeSettings=old['settings'],nativeEntryAndExitUnchanged=True,
            executionAssumptions=dict(startingCapital=scope['startingCapital'],feeBps=scope['feeBps'],
                slippagePerShare=scope['slippagePerShare'],executionStart=scope['executionStart'],
                executionEndExclusive=scope['executionEndExclusive']),
            modeConfiguration=dict(name=mode,
                openingPyramid='ordinary daily Count investment; positive immediate Fitness 7 Count, valid Market Memory Trade Zone, capital and risk approval; no pressure, occupancy or intensity gate',
                intradayManagement='completed 30-minute decision intervals from 10:30 through 15:30 Eastern; 5-minute bars provide completed VWAP and volume inputs; 15:55 Eastern end-of-session decision',
                intradayPyramid='one supplemental day-trading addition only when profitable, positive Count, ORB and VWAP confirmed, inside Trade Zone, positive forecast opportunity remains, room to Harvest and capital permits',
                structuralPressure='six structural regions measured independently; same-zone, same-window prior 20 intensity reference',
                structuralHarvest='independent day-trading allocation only; qualified opposing pressure in applicable profit-side structure harvests profitable exposure; agreeing pressure lets winners run',
                countExitOverlay='negative immediate Count remains independent; native exits and mandatory risk remain active',
                pyramidCycle='daily opening Count authorization only; no same-day repyramid after complete Count release'),
            fitnessWindow=FITNESS_WINDOW,fitnessModelRoster=FITNESS7_ROSTER,
            pointPriceModels=shared['priceOutputModels'],pointPriceModelsWithoutPointOutput=shared['noPointPriceModels'],
            volatilityModels=list(ACTIVE_VOLATILITY_MODELS),
            volatilityFormula='CLAMP(2 ** sum(qualified vote * fitness), 0.5, 2.0)',
            kronosFormula='1 + KronosFitness * aligned leads 2-7 / 7; lead 1 agreement gate required',
            sizingFormula='native: NativeOrderInvestment * MIN(2,1+AdjustedCount) when positive or / (1+ABS(AdjustedCount)) when negative; DayCountTrader: MIN(AvailableCapital,AvailableCapital*MAX(0,PredictedNetReturn)*MAX(0,ImmediateCount*VolatilityFactor*KronosFactor)); no historical-movement denominator',
            forecastPriceMethod='ordinary median of eligible saved daily close forecasts; direction-only models excluded; no fitness weighting',
            structuralReferences=['previous completed daily session','causally confirmed swing','previous completed NYSE week','Donchian 30'],
            preinvestmentZoneProtection='Daily opening Count remains qualified by existing Market Memory Trade Zone and actual executable price; structural zones do not provide sizing multipliers.',
            breakoutZones='Existing measured zone geometry only; no breakout qualification or retest logic.',
            atr=dict(length=10,smoothing='continuous Wilder/RMA',warmup='saved actual daily history'),
            forecastErrorBuffer=dict(previousResolvedErrors=30,minimumValid=7,normalization='absolute error / ATR at origin'),
            profitableHarvest='At completed 30-minute assessments, qualified opposing pressure can harvest a profitable independent day-trading allocation in its applicable profit-side structure; 15:55 assessment releases unsuccessful positions and tests continuation.',
            structuralPressure=dict(window='regular-session prefix through each decision; full session prefix at 15:55 Eastern',minimumOccupancy=3,
                executionRegions=['upper-harvest','upper-liquidity','upper-breakout','lower-harvest','lower-liquidity','lower-breakout'],
                intensityGate='region intensity >= median of previous 20 valid completed comparable session-prefix measurements for same side and structural region',
                direction='(BuyVolume-SellVolume)/(BuyVolume+SellVolume), aligned to held position',
                thresholds=dict(agreeing=0.10,opposing=-0.10),
                referenceMethod='median of prior 20; current observation excluded; corresponding region type; no same-day pooling; insufficient history remains UNQUALIFIED',
                tradeZone='diagnostic volume and occupancy only; no pressure status or trading action'),
            intradayDecisionCount=len(intraday_rows),
            separateZoneMeasurement=True,volumeDoubleCountGuard='non-overlapping independent structural intervals; source volume allocation checked',
            noTradeZonePressureTrading=True,noIndependentPressureLiquidation=True,noIntradayPressureMultiplier=True,
            marketMemorySizingMultiplier=False,
            negativeImmediateCountProtection=True,liveTrading=False),
        deterministicChecks=validate_final_math(),
        originalBaselineRerun=False,newForecastInference=False,rawResult=result,
        sizingDecisions=sizing_checks,executedCountAddDecisions=investment_decisions,
        intradayPressureInputs=momentum_inputs,intradayDecisions=intraday_rows,
        nativeCountAdjustmentLedger=native_count_adjustment_ledger,
        nativeCountAdjustmentOrderLedger=native_count_adjustment_orders,
        actualFavorablePressureHarvestDeferrals=deferred_harvests,
        entryProtectionChecks=entry_protection_checks,
        sharedInputPath=str(input_path.resolve().relative_to(Path(__file__).resolve().parents[4])),
        sharedInputSha256=__import__('hashlib').sha256(input_path.read_bytes()).hexdigest(),
        createdAt=__import__('datetime').datetime.now().isoformat())
    output.mkdir(parents=True,exist_ok=True)
    (output/'inputs').mkdir(exist_ok=True)
    receipt_path.parent.mkdir(parents=True,exist_ok=True)
    save(receipt_path,receipt)
    print(json.dumps(dict(status='completed',receipt=str(receipt_path),originalRerun=False,
        CountPnl=combined_pnl,originalPnl=original_pnl,incremental=combined_pnl-original_pnl,
        adds=result.get('pyramidFillCount',0),blockedInvestments=len(protected_decisions),
        decisions=len(sizing_checks)),indent=2),flush=True)


def run_final_confidence_count_spy(output):
    return run_final_confidence_count_case('SPY','supertrend_long',output)


def main():
    output=Path(sys.argv[1])
    output.mkdir(parents=True,exist_ok=True)
    chosen=winners()
    # The user-facing Quant study loader reads receipts from its attached annual study root.
    target=output/'liquidity-aware-count'
    target.mkdir(parents=True,exist_ok=True)
    progress=target/'annual-winner-progress-f7.json'
    failures=target/'annual-winner-failures-f7.jsonl'
    status={f'{w["ticker"]}/{w["bot"]}':{'selectedMode':w['mode'],'selectedPnl':w['pnl'],
        'originalPnl':o['pnl'],'status':'pending'} for w,o in chosen}
    def checkpoint():
        tmp=progress.with_suffix('.tmp')
        tmp.write_text(json.dumps({'processId':os.getpid(),'fitnessWindow':FITNESS_WINDOW,
                                   'expected':len(chosen),'completed':sum(v['status']=='complete' for v in status.values()),
                                   'status':status},indent=2),'utf-8')
        tmp.replace(progress)
    checkpoint()
    if failures.exists():
        with failures.open('a',encoding='utf-8') as stream:
            stream.write(json.dumps({'event':'new-run-started','at':__import__('datetime').datetime.now().isoformat()})+'\n')
    completed_path=target/'annual-winner-completed-f7.jsonl'
    with ProcessPoolExecutor(max_workers=6) as pool:
        for phase in ('baseline','treatment'):
            eligible=[(w,o,output,phase) for w,o in chosen if phase=='baseline' or
                      status[f'{w["ticker"]}/{w["bot"]}']['status']=='B matched']
            futures={pool.submit(evaluate,job):job for job in eligible}
            for future in as_completed(futures):
                winner,original,directory,job_phase=futures[future]
                key=f'{winner["ticker"]}/{winner["bot"]}'
                try:
                    result=future.result()
                    status[key]['status']='B matched' if job_phase=='baseline' else 'complete'
                    with completed_path.open('a',encoding='utf-8') as stream:
                        stream.write(json.dumps({'bot':key,'phase':job_phase,'result':result})+'\n')
                    print(result,flush=True)
                except Exception as error:
                    status[key]['status']='failed'
                    with failures.open('a',encoding='utf-8') as stream:
                        stream.write(json.dumps({'bot':key,'phase':job_phase,'mode':winner['mode'],
                                                 'error':repr(error)})+'\n')
                    print(key,job_phase,'FAILED',repr(error),flush=True)
                checkpoint()
    print('Completed',sum(v['status']=='complete' for v in status.values()),'of',len(status),output,flush=True)


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--final-confidence-count-case':
        run_final_confidence_count_case(sys.argv[2],sys.argv[3],sys.argv[4])
    elif len(sys.argv)>1 and sys.argv[1]=='--final-confidence-count':
        run_final_confidence_count_spy(sys.argv[2])
    elif len(sys.argv)>1 and sys.argv[1]=='--resume-arm-e':
        resume_e_only(sys.argv[2])
    elif len(sys.argv)>1 and sys.argv[1]=='--arm-f':
        run_f_only(sys.argv[2])
    elif len(sys.argv)>1 and sys.argv[1]=='--arm-e':
        run_e_only(sys.argv[2])
    else:
        main()
