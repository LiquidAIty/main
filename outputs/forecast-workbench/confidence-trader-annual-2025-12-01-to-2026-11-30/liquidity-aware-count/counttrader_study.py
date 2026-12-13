# Entity: Trading
# Relationship: Replays standalone CountTrader on saved annual forecast and five-minute exchange-session evidence.
import argparse
import gzip
import hashlib
import json
import os
import sys
from bisect import bisect_right
from pathlib import Path
from time import perf_counter

def load(path):
    with gzip.open(path, 'rt', encoding='utf8') as f:
        return json.load(f)

def save(path, value):
    temp = path.with_suffix('.partial')
    with gzip.open(temp, 'wt', encoding='utf8', compresslevel=3) as f:
        json.dump(value, f, allow_nan=False, separators=(',', ':'))
    temp.replace(path)

def prepare(symbol, out):
    from annual_winners_replay import (ROOT, FITNESS7_ROSTER, fitness7, build_f_shared_inputs,
        build_intraday_momentum_inputs, retained_observations, as_timestamp, baseline)
    from zones import weekly_bars
    from app.python_models.trading_chart_context import market_memory_structure
    scope = baseline.read('scope.json')
    market = baseline.read(f'market/{symbol}-daily.json')['rows']
    retained = retained_observations(symbol, scope, market, include_local_pressure=False)
    shared_path = out / f'{symbol}-forecast.json.gz'
    previous = ROOT.parent / 'tmp/USO_TRIX_FinalMedianReward_20261209/inputs/USO-shared-count-cutoffs.json.gz'
    if symbol == 'USO' and previous.is_file():
        shared = load(previous)
        assert shared['ticker'] == symbol and shared['modelRoster'] == FITNESS7_ROSTER
    else:
        counts, state = fitness7(symbol, scope, market)
        build_f_shared_inputs(symbol, scope, counts, state, market, destination=shared_path, measure_current_zone=False)
        shared = load(shared_path)
    origins = shared['origins']
    week = list(weekly_bars(market))
    hourly = sorted((bar for bars in baseline.read(f'liquidity-aware-count/{symbol}-hourly.json')['sessions'].values()
                     for bar in bars), key=lambda b: as_timestamp(b['availableAfter']))
    ends = [as_timestamp(bar['availableAfter']) for bar in hourly]
    memories = {}
    for i in range(1,len(market)):
        if market[i]['session'] not in retained:
            continue
        prev = market[i-1]; key = as_timestamp(prev['availableAfter']).isoformat()
        end = bisect_right(ends, as_timestamp(key))
        memories[key] = market_memory_structure(market[:i],week,hourly[max(0,end-40):end],key)
    momentum = build_intraday_momentum_inputs(market,retained,memories,assessment_minutes=30)
    days = {}
    for i in range(1,len(market)):
        day = market[i]['session']
        if day not in retained:
            continue
        key = as_timestamp(market[i-1]['availableAfter']).isoformat()
        origin = origins.get(key,{})
        memory = memories[key]
        pressure = {d['completedThrough']:d['regionPressure'] for d in momentum.get(day,{}).get('decisions',[])
                    if d.get('status')=='complete'}
        days[day] = dict(cutoff=key, count=origin.get('d') if origin.get('immediateCountValid') else None,
            median=origin.get('predictedClose'), models=origin.get('forecastMedianPrices',{}),
            vol={k:v for k,v in origin.get('volatilityAudit',{}).items() if k in ('garch.variance','gjr.variance')},
            memory=memory, pressure=pressure, bars=[s[0] for s in retained[day][3]])
    save(out/f'{symbol}-evidence.json.gz',dict(symbol=symbol,roster=FITNESS7_ROSTER,fitnessWindow=7,days=days))
    print(f'{symbol} prepared {len(days)} sessions, {len(origins)} forecast cutoffs',flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('operation',choices=['prepare','short','annual','adaptive'])
    parser.add_argument('out',type=Path)
    parser.add_argument('symbols',nargs='+')
    parser.add_argument('--weighting', choices=['equal','accuracy64','boost64'], default='accuracy64')
    parser.add_argument('--no-witching', action='store_true')
    parser.add_argument('--five-minute-references', action='store_true')
    parser.add_argument('--scalp-opening', action='store_true')
    parser.add_argument('--short-opening-scalp',choices=['conviction','fixed-risk'])
    parser.add_argument('--scalp-budget',type=float,default=10000.)
    parser.add_argument('--allow-short-scalps',action='store_true')
    parser.add_argument('--first', default='2025-12-01')
    parser.add_argument('--last', default='2026-11-30')
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    for symbol in args.symbols:
        if args.operation=='prepare':
            prepare(symbol,args.out)
        elif args.operation=='adaptive':
            from dataclasses import asdict
            from app.python_models.counttrader import CountTraderSettings
            from counttrader_replay import run
            short_mode = args.short_opening_scalp
            settings = CountTraderSettings(weighting='boost64' if short_mode else args.weighting, witching_context=not args.no_witching,
                                           exit_minutes_before_close=30,
                                           five_minute_references=args.five_minute_references,
                                           opening_window_minutes=70 if short_mode or args.scalp_opening else 30,
                                           opening_bin_minutes=10 if short_mode or args.scalp_opening else 30,
                                           short_opening_scalp=bool(short_mode),
                                           scalp_sizing=short_mode or 'conviction',scalp_budget=args.scalp_budget,
                                           allow_short_scalps=args.allow_short_scalps)
            period = (args.first, args.last)
            inputs = ['saved-forecast-count-recent-accuracy-opening-30', period, asdict(settings)]
            premarket = Path(__file__).with_name(f'{symbol}-five-minute-premarket.json')
            if args.five_minute_references and premarket.is_file():
                inputs.append(hashlib.sha256(premarket.read_bytes()).hexdigest())
            identity = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:12]
            mode = 'q-'+identity
            if (args.out / f'{symbol}-{mode}.json.gz').is_file():
                print(f'{symbol} {mode} already has a saved receipt',flush=True)
                continue
            run(symbol,args.out,mode,settings,period=period)
        else:
            from counttrader_replay import run
            run(symbol,args.out,args.operation)

