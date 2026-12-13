# Entity: Trading
# Relationship: Runs the fixed annual ORB controls and standalone CountTrader settings on the same archived ETF sessions.
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from multiprocessing import freeze_support
from pathlib import Path
import argparse
import json
import os
import sys
import traceback

DATA = Path(__file__).resolve().parent
STUDY = DATA.parent / 'confidence-trader-annual-2025-12-01-to-2026-11-30'
sys.path.insert(0, str(STUDY / 'liquidity-aware-count'))
sys.path.insert(0, str(DATA.parents[2] / 'apps/python-models'))
PERIOD = ('2025-12-01', '2026-11-30')
DATE_ID = '20251201-20261130'
CONFIGS = [('baseline', {}), ('orb15', {'opening_minutes': 15}), ('orb30', {'opening_minutes': 30}),
           ('trail075', {'trail_distance_factor': .75}), ('trail150', {'trail_distance_factor': 1.5}),
           ('trail200', {'trail_distance_factor': 2.})]


def write(path, obj):
    temp = path.with_suffix('.partial')
    temp.write_text(json.dumps(obj, indent=2, allow_nan=False), encoding='utf8')
    temp.replace(path)


def run_symbol(symbol, configs, output):
    import psutil
    psutil.Process().cpu_affinity([4, 5, 6, 7])
    from counttrader_replay import CountTraderSettings, load, observations, publish, run
    from orb_reference import run as reference
    days = None
    prepared = None
    previous_minutes = None
    result = []
    # Group matching opening ranges so all trailing-stop cases share the same causal observations.
    for kind, settings in configs:
        mode = f'{kind}-{DATE_ID}'
        path = DATA / f'{symbol}-{mode}.json.gz'
        try:
            if not path.is_file():
                if kind.startswith('reference'):
                    reference(symbol, DATA, all_in=kind.startswith('reference-all-in'), period=PERIOD, **settings)
                else:
                    cfg = CountTraderSettings(**settings)
                    if previous_minutes != cfg.opening_minutes:
                        if days is None:
                            days = load(DATA / f'{symbol}-evidence.json.gz')['days']
                        prepared = (days, *observations(days, cfg))
                        previous_minutes = cfg.opening_minutes
                    run(symbol, DATA, mode, cfg, prepared, PERIOD)
            record = load(path)
            if record['period'] != list(PERIOD) or len(record['sessions']) != 251 or record['sessions'] != record['flatAtCutoff']:
                raise ValueError('Unexpected completed session coverage')
            if not (STUDY / 'counttrader' / symbol / mode / 'index.json').exists():
                publish(record, DATA)
            result.append(dict(symbol=symbol, mode=mode, state='complete', file=str(path),
                               net=record['summary']['netProfit'], fees=record['summary']['fees'],
                               capitalDays=sum(b['quantity']*b['price']*(datetime.fromisoformat(t['exit']['time'])-
                                   datetime.fromisoformat(b['time'])).total_seconds()/86400
                                   for t in record['trades'] for b in t['buys'])))
        except Exception:
            result.append(dict(symbol=symbol, mode=mode, state='failed', error=traceback.format_exc()))
        write(output / f'{symbol}.json', result)
    return result


if __name__ == '__main__':
    freeze_support()
    parser=argparse.ArgumentParser()
    parser.add_argument('--range-controls',action='store_true')
    args=parser.parse_args()
    for name in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ[name] = '1'
    output=DATA/('annual-range-controls' if args.range_controls else 'annual-comparison')
    output.mkdir(exist_ok=True)
    symbols = ('SPY', 'USO', 'GLD')
    configs = [(f'reference-all-in-{minutes}min',dict(opening_minutes=minutes)) for minutes in (15,30,60)] \
        if args.range_controls else [('reference-all-in',{}),('reference',{}),
            *sorted(CONFIGS,key=lambda item:item[1].get('opening_minutes',5))]
    write(output/'run.json', dict(pid=os.getpid(), started=datetime.now(timezone.utc).isoformat(),
          symbols=symbols, period=PERIOD, configurations=[key for key,_ in configs],
          feesPerSide=.0005, slippage=0, startingCapital=100000, workers=2))
    with ProcessPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(run_symbol, symbol, configs, output) for symbol in symbols]
        records = [r for job in as_completed(jobs) for r in job.result()]
    write(output/'results.json', records)
