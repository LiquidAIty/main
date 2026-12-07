# Entity: Trading
# Relationship: Replays four directional fitness arms on the saved annual original-bot cohort through the existing LumiBot evaluator.

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from copy import deepcopy
from dataclasses import replace
import gzip
import hashlib
import json
from math import fsum
from pathlib import Path
import sys
from time import perf_counter, process_time


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = ROOT.parents[2]
sys.path[:0] = [str(ROOT), str(REPO / 'apps' / 'python-models')]
ARMS = ('fixed', '7', '15', '30')
MARKETS = ('SPY', 'GLD', 'USO')
RETIRED = {'quantile.quantiles', 'tcn.quantiles'}
WORKER_MARKET = None
WORKER_INPUTS = None


def read(path):
    if path.suffix == '.gz':
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            return json.load(stream)
    return json.loads(path.read_bytes())


def write(path, result):
    temporary = path.with_name(path.name + '.tmp')
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(temporary, 'wt', encoding='utf-8') as stream:
        json.dump(result, stream, separators=(',', ':'), allow_nan=False)
    temporary.replace(path)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def original_cohort(scope, extension):
    for ticker in MARKETS:
        archive = read(ROOT / f'{ticker}-baseline.json')
        assert archive['scoredSessions'] == len(scope['scoredSessions'])
        assert len(archive['bots']) == 40
        for key, row in sorted(archive['bots'].items()):
            control = row['base']
            bot, side = key.split('/')
            assert side == 'long' and not control['brokerOrdersSubmitted']
            assert [point['session'] for point in control['equitySeries']] == scope['scoredSessions']
            yield dict(ticker=ticker, bot=bot, source=f'{ticker}-baseline.json#{key}/base',
                       config=dict(bot=bot, engine=control['engine'], settings=control['settings'], allocation=None),
                       positions=control['completedTrades'], openPosition=control['openTrade'],
                       fills=control['allFills'], equity=control['equitySeries'],
                       pnl=control['endingEquity']-control['startingEquity'], fees=control['costsPaid'])
        added = extension[ticker]
        assert added['definition']['first'] == scope['scoredSessions'][0]
        assert added['definition']['last'] == scope['scoredSessions'][-1]
        assert len(added['originals']) == 63
        for row in added['originals']:
            config = row['genome']['strategy']
            bot = row['genome']['genes']['baseBot']
            assert config['bot'] == bot
            assert [point['session'] for point in row['equity']] == scope['scoredSessions']
            yield dict(ticker=ticker, bot=bot, source=f"{added['studyId']}/{row['id']}", config=config,
                       positions=row['positions'], openPosition=row['openPosition'], fills=row['fills'],
                       equity=row['equity'], pnl=row['metrics']['pnl'], fees=row['metrics']['fees'])


def build_inputs():
    from app.python_models.forecast_components import ACTIVE_DIRECTIONAL_MODELS, ACTIVE_VOLATILITY_MODELS
    from app.python_models.quant_study_archive import completed_archive
    from optimization_runs import engine
    from research_evidence import MarketEvidence

    scope = read(ROOT / 'scope.json')
    frozen = completed_archive()['profile']['common']
    assert tuple(frozen['roster']) == tuple(ACTIVE_DIRECTIONAL_MODELS)
    directional = tuple(model for model in ACTIVE_DIRECTIONAL_MODELS if model not in RETIRED)
    volatility = tuple(ACTIVE_VOLATILITY_MODELS)
    assert len(directional) == 14 and len(volatility) == 2
    assert tuple(frozen['volatilityModels']) == volatility
    policy = {**frozen['policy'], 'omit': sorted(set(scope['models']) - set(directional))}
    ext_path = HERE / 'original-extension-receipts.json.gz'
    cases = list(original_cohort(scope, read(ext_path)))
    assert len(cases) == len({(case['ticker'], case['bot']) for case in cases}) == 309
    archived = {}
    for ticker in MARKETS:
        path = ROOT / 'research-evidence' / f'{ticker}.json.gz'
        evidence = read(path)
        assert all(model in evidence['coverage'] for model in directional)
        engine.ticker_setup(ticker, write_cache=False)
        study_range = set(scope['scoredSessions'])
        counts = {arm: {} for arm in ARMS}
        fit_source = MarketEvidence(ticker, source=evidence, volatility_models=volatility)
        for at, event in sorted(evidence['events'].items()):
            if evidence['targets'].get(at) not in study_range:
                continue
            votes = {model: leads for model, leads in event['votes'].items() if model in directional}
            other = engine.RAW.get(at, {})
            for arm in ARMS:
                immediate, later = [], []
                for model, leads in votes.items():
                    for number, vote in leads.items():
                        lead = int(number)
                        weight = .5 if arm == 'fixed' else fit_source.fit(
                            model, lead, at, policy['directional_fit'], policy['directional_weight'],
                            window=int(arm), half_life=policy['half_life'])
                        term = vote * (weight if weight is not None else 0) * 2.**(1-lead)
                        (immediate if lead == 1 else later).append(term)
                counts[arm][at] = dict(d=fsum(immediate) if immediate else None,
                                       s=fsum(immediate + later) if immediate or later else None,
                                       n=len(immediate), raw=other.get('raw'), norm=other.get('norm'),
                                       varRatio=other.get('varRatio'))
        archived[ticker] = dict(count=counts, evidenceSha256=digest(path))
    bundle = dict(cases=cases, profiles=archived, retainedDirectional=directional, volatility=volatility,
                  excluded=sorted(RETIRED), policy=policy, sessions=scope['scoredSessions'],
                  startingCapital=scope['startingCapital'], feeBps=scope['feeBps'],
                  slippagePerShare=scope['slippagePerShare'], extensionSha256=digest(ext_path))
    write(HERE / 'validated-inputs.json.gz', bundle)
    return bundle


def completed_path(case, arm):
    return HERE / 'receipts' / f"{case['ticker']}--{case['bot']}--{arm}.json.gz"


def eligible(case):
    from app.python_models.indicator_bot_rules import archived_daily_strategy

    return not archived_daily_strategy(case['bot'], case['config']['settings'].get('strategy'))


def worker(job, *, persist=True):
    from optimization_runs import engine, extended_result
    from policy_experiments import Policy
    from app.python_models.quant_study_runner import receipt

    global WORKER_INPUTS, WORKER_MARKET
    pos, arm = job
    if WORKER_INPUTS is None:
        WORKER_INPUTS = read(HERE / 'validated-inputs.json.gz')
    bundle = WORKER_INPUTS
    case = bundle['cases'][pos]
    ticker = case['ticker']
    if WORKER_MARKET != ticker:
        engine.ticker_setup(ticker, write_cache=False)
        WORKER_MARKET = ticker
    original_scores = engine.scores
    count = bundle['profiles'][ticker]['count']
    if arm == 'raw':
        # The saved fixed arm used 0.5 on every available directional vote.
        # Doubling its binary sums restores unit votes and keeps missing values,
        # the Kronos lead decay, and the separate volatility values intact.
        count_rows = {at: {**row, **{key: None if row[key] is None else 2 * row[key]
                                     for key in ('d', 's')}}
                      for at, row in count['fixed'].items()}
    else:
        count_rows = count[arm]
    engine.scores = lambda _policy, _freeze=None: count_rows
    engine.RESEARCH_CONTEXT = bundle.get('studyId', 'annual-winning-trade-fitness') + '-' + arm
    policy = Policy(**bundle['policy'])
    fit_window = bundle.get('fitnessWindows', {}).get(arm, arm)
    if fit_window not in (None, 'fixed', 'raw'):
        policy = replace(policy, fit_window=int(fit_window))
    try:
        start = process_time()
        run = extended_result(case['config'], policy, bundle['sessions'][0], bundle['sessions'][-1],
                              starting_capital=bundle['startingCapital'], publish=False,
                              stage='annual-winning-trade-fitness')
        event = receipt(run, engine.BARS)
        assert not run['brokerOrdersSubmitted'] and event['metrics']['count_exits'] == 0
        assert [row['session'] for row in event['equity']] == bundle['sessions']
        result = dict(id=run['id'], ticker=ticker, bot=case['bot'], arm=arm,
                      source=case['source'], processSeconds=process_time()-start,
                      **{key:event[key] for key in ('metrics','positions','openPosition','equity','realized','unrealized')},
                      countAddOrderIds=[row['orderId'] for row in event['decisions']
                                        if row.get('addPath') == 'count_target' and row.get('orderId')])
        if persist:
            write(completed_path(case, arm), result)
        return result
    finally:
        engine.scores = original_scores


def account_batch(pos, arms, *, persist=True):
    from app.python_models import workbench_bots

    # All arms request the same completed market prefixes. Reuse only an exact
    # stateless signal evaluation. Positions, funding and fills still run per arm.
    original = workbench_bots.evaluate
    signals = {}
    bar_keys = {}

    def read_signal(groups, prefix, trend_multiplier, *, indicator_reader=None):
        if indicator_reader is not None:
            return original(groups, prefix, trend_multiplier, indicator_reader=indicator_reader)
        key = (tuple(group.model_dump_json() for group in groups), trend_multiplier,
               tuple(bar_keys.setdefault(tuple(bar.items()), len(bar_keys)) for bar in prefix))
        if key not in signals:
            signals[key] = original(groups, prefix, trend_multiplier)
        return deepcopy(signals[key])

    workbench_bots.evaluate = read_signal
    try:
        return [worker((pos, arm), persist=persist) for arm in arms]
    finally:
        workbench_bots.evaluate = original


def prove_cache(bundle):
    choices = ('adx_trend', 'negative_volume_regime', 'chandelier_close_flip')
    for pos, case in enumerate(bundle['cases']):
        if case['ticker'] != 'SPY' or case['bot'] not in choices:
            continue
        paths = [completed_path(case, arm) for arm in ARMS]
        if not all(path.is_file() for path in paths):
            continue
        old = [read(path) for path in paths]
        fresh = account_batch(pos, ARMS, persist=False)
        for before, after in zip(old, fresh, strict=True):
            before['metrics'].pop('compute_seconds')
            after['metrics'].pop('compute_seconds')
            before.pop('processSeconds')
            after.pop('processSeconds')
            assert before == after, (case['bot'], before['arm'])
        print('Identical cached receipts for', case['bot'], *ARMS, flush=True)


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--workers', type=int, default=5)
    args.add_argument('--prepare-only', action='store_true')
    args.add_argument('--prove-cache', action='store_true')
    args.add_argument('--raw-control', action='store_true')
    options = args.parse_args()
    started = perf_counter()
    prior = HERE / 'validated-inputs.json.gz'
    bundle = read(prior) if prior.exists() else build_inputs()
    active = [(pos, case) for pos, case in enumerate(bundle['cases']) if eligible(case)]
    arms_to_run = ('raw',) if options.raw_control else ARMS
    jobs = [(pos, arm) for pos, case in active if case['fills'] for arm in arms_to_run
            if not completed_path(case, arm).is_file()]
    no_fills = sum(not case['fills'] for _, case in active)
    print(f"Original accounts {len(bundle['cases'])}, eligible {len(active)}, no fills {no_fills}, "
          f"pending replays {len(jobs)}.", flush=True)
    if options.prepare_only:
        return
    if options.prove_cache:
        prove_cache(bundle)
        return
    (HERE / 'receipts').mkdir(exist_ok=True)
    failures = []
    batches = {}
    for pos, arm in jobs:
        batches.setdefault(pos, []).append(arm)
    number = 0
    with ProcessPoolExecutor(max_workers=options.workers) as pool:
        submitted = {pool.submit(account_batch, pos, arms): (pos, arms) for pos, arms in batches.items()}
        for task in as_completed(submitted):
            try:
                for result in task.result():
                    number += 1
                    if number <= 8 or number % 25 == 0 or number == len(jobs):
                        print(number, '/', len(jobs), result['ticker'], result['bot'], result['arm'],
                              result['metrics']['pnl'], f'{perf_counter()-started:.1f}s', flush=True)
            except Exception as error:
                case, arms = submitted[task]
                message = [bundle['cases'][case]['ticker'], bundle['cases'][case]['bot'], arms, repr(error)]
                failures.append(message)
                print('FAILED', message, flush=True)
    run_log = 'raw-control-run.json' if options.raw_control else 'replay-run.json'
    write(HERE / run_log, {'completed':number, 'failures':failures,
                                     'elapsedSeconds':perf_counter()-started})
    if failures:
        raise RuntimeError(f'{len(failures)} replay errors. See {run_log}.')


if __name__ == '__main__':
    main()
