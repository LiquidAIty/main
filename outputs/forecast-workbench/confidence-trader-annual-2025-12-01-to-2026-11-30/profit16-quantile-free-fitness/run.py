# Entity: Trading
# Relationship: Reuses the annual forecast and original trade receipts with the owner's named quantile-free roster to compare four directional fitness settings offline.

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from importlib.util import module_from_spec, spec_from_file_location
from math import fsum
from pathlib import Path
import sys
from time import perf_counter


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREVIOUS = ROOT / 'winning-trade-fitness'


def load_module(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


replay = load_module('winning_fitness_replay', PREVIOUS / 'replay.py')


DIRECTIONAL = (
    'hmm.direction', 'chronos2.sequence', 'jev.direction_sequence', 'ets.return',
    'localtrend.return', 'locallevel.return', 'arima.return', 'gaussiannb.direction',
    'analogue.direction', 'nbeats.return', 'nlinear.return', 'dlinear.return',
    'nhits.return', 'bolt.sequence', 'timesfm.sequence', 'kronos-mini.ohlc',
)
VOLATILITY = ('garch.variance', 'gjr.variance')
MARKETS = ('SPY', 'GLD', 'USO')
ARMS = ('fixed', '7', '15', '30')


def configure_replay():
    replay.HERE = HERE


def build_inputs():
    from app.python_models.forecast_components import COMPONENTS
    from app.python_models.quant_study_archive import completed_archive
    from optimization_runs import engine
    from research_evidence import MarketEvidence

    previous_path = PREVIOUS / 'validated-inputs.json.gz'
    baseline = replay.read(previous_path)
    scope = replay.read(ROOT / 'scope.json')
    reference = completed_archive()['profile']['common']
    assert len(set(DIRECTIONAL)) == 16 and set(DIRECTIONAL) <= set(scope['models'])
    assert all(COMPONENTS[model].task != 'quantiles' for model in DIRECTIONAL)
    assert tuple(reference['volatilityModels']) == VOLATILITY
    assert baseline['sessions'] == scope['scoredSessions']
    policy = {**reference['policy'], 'omit': sorted(set(scope['models']) - set(DIRECTIONAL))}
    sessions = set(baseline['sessions'])
    baseline.update(studyId='profit16-quantile-free-fitness', fixedDirectionalWeight=1,
                    rosterDescription='The test uses the 16 directional model IDs named by the owner in the December 3 roster. '
                                      'The saved market data, costs, volatility agreement and pyramiding policy come from the annual study.',
                    retainedDirectional=DIRECTIONAL, volatility=VOLATILITY, policy=policy,
                    excluded=sorted(set(scope['models']) - set(DIRECTIONAL)), profiles={},
                    cohortSha256=replay.digest(previous_path), forecastCoverage={}, directionChecks={})
    for ticker in MARKETS:
        path = ROOT / 'research-evidence' / f'{ticker}.json.gz'
        evidence = replay.read(path)
        assert all(model in evidence['coverage'] for model in (*DIRECTIONAL, *VOLATILITY))
        engine.ticker_setup(ticker, write_cache=False)
        fit = MarketEvidence(ticker, source=evidence, volatility_models=VOLATILITY)
        counts = {arm: {} for arm in ARMS}
        coverage = {model: 0 for model in (*DIRECTIONAL, *VOLATILITY)}
        solved = {arm: {} for arm in ARMS}
        prices = {row['session']: float(row['close']) for row in engine.BARS}
        closes = list(prices)
        previous_close = {b:prices[a] for a,b in zip(closes,closes[1:])}
        for at, event in sorted(evidence['events'].items()):
            target = evidence['targets'].get(at)
            if target not in sessions:
                continue
            terms = [(model, int(lead), vote) for model in DIRECTIONAL
                     for lead,vote in event['votes'].get(model, {}).items()]
            for model, lead, _ in terms:
                if lead == 1:
                    coverage[model] += 1
            for model in VOLATILITY:
                if event['risk'].get(model, {}).get('change') is not None:
                    coverage[model] += 1
            frozen_vol = engine.RAW.get(at, {})
            for arm in ARMS:
                immediate, later = [], []
                for model, lead, vote in terms:
                    weight = 1. if arm == 'fixed' else fit.fit(
                        model, lead, at, policy['directional_fit'], policy['directional_weight'],
                        window=int(arm), half_life=policy['half_life'])
                    contribution = vote * (weight if weight is not None else 0.) * 2.**(1-lead)
                    (immediate if lead == 1 else later).append(contribution)
                direction = fsum(immediate) if immediate else None
                counts[arm][at] = dict(d=direction, s=fsum(immediate + later) if immediate or later else None,
                                       n=len(immediate), raw=frozen_vol.get('raw'), norm=frozen_vol.get('norm'),
                                       varRatio=frozen_vol.get('varRatio'))
                actual = prices[target] - previous_close[target]
                solved[arm][target] = ((direction > 0) - (direction < 0) if direction is not None else 0,
                                       (actual > 0) - (actual < 0))
        assert all(len(days)==len(sessions) for days in solved.values())
        assert all(coverage[model]>0 for model in coverage)
        baseline['profiles'][ticker] = dict(count=counts, evidenceSha256=replay.digest(path))
        baseline['forecastCoverage'][ticker] = coverage
        baseline['directionChecks'][ticker] = solved
        print(ticker, 'saved votes per model', min(coverage.values()), 'to', max(coverage.values()),
              'across', len(sessions), 'sessions', flush=True)
    replay.write(HERE / 'validated-inputs.json.gz', baseline)
    return baseline


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workers', type=int, default=5)
    args = parser.parse_args()
    started = perf_counter()
    configure_replay()
    inputs = HERE / 'validated-inputs.json.gz'
    bundle = replay.read(inputs) if inputs.exists() else build_inputs()
    assert tuple(bundle['retainedDirectional']) == DIRECTIONAL
    assert bundle['fixedDirectionalWeight'] == 1
    jobs = [(pos, [arm for arm in ARMS if not replay.completed_path(case, arm).exists()])
            for pos, case in enumerate(bundle['cases']) if case['fills'] and replay.eligible(case)]
    pending = sum(len(arms) for _,arms in jobs)
    (HERE / 'receipts').mkdir(exist_ok=True)
    print('Pending account-arm replays', pending, flush=True)
    completed = 0
    failures = []
    with ProcessPoolExecutor(max_workers=args.workers, initializer=configure_replay) as pool:
        submitted = {pool.submit(replay.account_batch, pos, arms): (pos, arms) for pos,arms in jobs if arms}
        for task in as_completed(submitted):
            try:
                for row in task.result():
                    completed += 1
                    if completed <= 4 or completed % 25 == 0 or completed == pending:
                        print(completed, '/', pending, row['ticker'], row['bot'], row['arm'],
                              round(row['metrics']['pnl'], 2), f'{perf_counter()-started:.1f}s', flush=True)
            except Exception as error:
                pos, arms = submitted[task]
                case = bundle['cases'][pos]
                failures.append([case['ticker'],case['bot'],arms,repr(error)])
                print('FAILED', failures[-1], flush=True)
    replay.write(HERE / 'replay-run.json', dict(completed=completed, failures=failures,
                                                elapsedSeconds=perf_counter()-started))
    if failures:
        raise RuntimeError(f'{len(failures)} account replays failed')
    report = load_module('quantile_free_fitness_report', PREVIOUS / 'report.py')
    report.HERE = HERE
    report.main()


if __name__ == '__main__':
    main()
