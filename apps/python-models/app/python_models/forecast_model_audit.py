# Entity: Trading
# Relationship: Describes each Workbench model's native measurement and reads its model-review evidence without changing forecast or Count behavior.
# Entity: CodeGraph
# Relationship: Identifies the implementation file for each registered model without querying forecast receipts.

from functools import lru_cache
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path

from psycopg.rows import dict_row

from app.python_models.forecast_components import (
    COMPONENTS, catalog, forecast_recipe, supports_position_count,
)
from app.python_models.forecast_workbench import FRAMES
from app.python_models.postgres import connect_postgres


# The common measurements below follow forecast_features.make_example and
# forecast_workbench._inference. Each exceptional recipe identifies its own output.
MEASUREMENTS = {
    'direction_sequence': ('One native direction for each future bar.', 'Direction class by bar',
                           'Close-to-close from the completed origin', 'Independent directional evidence'),
    'ohlc': ('Sampled OHLCV paths and coherent ensemble prices. Native scalar is log(mean terminal close / origin close).',
             'Price and volume by bar, decimal log return for the scalar', 'Ordered sampled paths and terminal summary',
             'Trade movement and path-dependent stops or targets'),
    'sequence': ('Projected price at every target bar and marginal quantiles for each bar. Scalar is log(last projected price / origin).',
                 'Price by bar, decimal log return for the scalar', 'Marginal price summaries by bar and terminal summary',
                 'Projected price level and terminal movement'),
    'return': ('Estimate of log(terminal close / origin close). Some implementations retain their step forecasts.',
               'Decimal log return', 'Terminal over the requested horizon',
               'Expected movement and directional exposure'),
    'direction': ('Distribution over down, neutral and up at horizon end. Neutral uses max(0.002, 0.25 × trailing sigma × sqrt(horizon)).',
                  'Class probabilities', 'Terminal class over the requested horizon',
                  'Directional support for the proposed exposure'),
    'barrier': ('Lower first, upper first or neither. Levels equal origin × exp(±max(0.004, trailing sigma × sqrt(horizon))). On a dual-hit bar the open must establish order.',
                'First-hit probabilities and price levels', 'First event within the horizon',
                'Stop versus target scenario'),
    'reversal': ('Probability of a terminal move against the prior eight-bar direction beyond the adaptive direction band, or of no such reversal.',
                 'Event probabilities', 'Terminal event conditioned on an observed trend',
                 'Trend deterioration or support for a reversal trade'),
    'breakout': ('Probability an existing close beyond the prior 20-bar price channel remains beyond that level at horizon end.',
                 'Event probabilities', 'Terminal event conditioned on a qualified observed breakout',
                 'Continuation of an observed breakout'),
    'tail': ('Probability terminal log return is below −max(0.004, trailing sigma × sqrt(horizon)); complement is no such tail.',
             'Event probabilities', 'Lower-tail terminal event',
             'Downside scenario or downside exposure'),
    'variance': ('Forecast of the average squared close-to-close log increment over the horizon.',
                 'Squared decimal log return per observed bar', 'Mean of a per-bar target over the horizon',
                 'Movement opportunity and volatility context'),
    'quantiles': ('Estimated 10th, 50th and 90th percentiles of terminal log return.',
                  'Decimal log return quantiles', 'Terminal distribution summaries',
                  'Terminal downside and upside scenarios'),
    'mfe': ('Estimate of max(0, log(max future high / origin close)).',
            'Nonnegative decimal log excursion for a long', 'Extreme over the full horizon',
            'Upside target reach and short-side risk'),
    'mae': ('Estimate of min(0, log(min future low / origin close)).',
            'Nonpositive decimal log excursion for a long', 'Extreme over the full horizon',
            'Downside exit reach and short-side upside'),
    'range': ('Estimate of log(max future high / min future low).',
              'Nonnegative decimal log range', 'Range over the full horizon',
              'Range opportunity or risk context'),
    'time_event': ('Survival curve for the first close to cross either adaptive barrier. Runs with no crossing are censored.',
                   'Survival probability by bar', 'Cumulative event timing across the horizon',
                   'Timing and target-window selection'),
    'excess': ('Estimate of terminal symbol log return minus aligned SPY log return.',
               'Decimal difference in log returns', 'Terminal relative return',
               'Comparing candidates or paired positions'),
    'ranking': ('LightGBM relevance ranks across a simultaneous universe.', 'Relative rank score',
                'Cross-sectional at one reference date', 'Candidate selection in a simultaneous universe'),
}

OVERRIDES = {
    'jev.direction': ('Jev returns BUY, NO_TRADE or SELL; Workbench stores its class index.',
                      'Categorical choice', 'Terminal direction question'),
    'gaussiannb.direction': ('GaussianNB returns a class index. Neutral is within one tick of the origin close.',
                             'Categorical class', 'Terminal direction relative to one tick'),
    'jev.barrier': ('Jev choice and optional validated probabilities for lower first, upper first or neither. Explicit levels or the Workbench volatility band must bracket the origin.',
                    'Categorical choice, optional probabilities and price levels', 'First event within the horizon'),
    'jev.continuation': ('Jev choice and optional validated probabilities. A 12-bar trend requires a 0.005 log move; the terminal question also uses a 0.005 band.',
                         'Categorical choice or event probabilities', 'Terminal outcome relative to the established trend'),
    'jev.relative': ('Jev choice and optional validated probabilities versus the selected benchmark, with a 0.002 log-return neutral band.',
                     'Categorical choice or event probabilities', 'Terminal excess-return class'),
    'ridge.variance': ('Ridge predicts log(mean future squared close-to-close return); Workbench exponentiates to a per-bar second-moment proxy.',
                       'Squared decimal log return per bar', 'One horizon-average second moment'),
    'markov.variance': ('Regime-weighted E[r²] = E[variance + mean²], retained by bar. Scalar is the mean of those steps.',
                        'Squared decimal log return per bar', 'Per-bar raw second moments and horizon average'),
    'garch.variance': ('Gaussian GARCH(1,1) conditional variance around a fitted constant mean. Percent-squared steps are converted to decimal-squared, then averaged.',
                       'Squared decimal log return per bar', 'Per-bar conditional variance and horizon average'),
    'egarch.variance': ('Zero-mean EGARCH(1,1) residual variance, forecast with 1,000 simulated paths. Native scalar is the step average.',
                        'Squared decimal log return per bar', 'Per-bar conditional residual variance and horizon average'),
    'gjr.variance': ('Zero-mean asymmetric GJR-GARCH(1,1) residual variance with analytical forecasts. Native scalar is the step average.',
                     'Squared decimal log return per bar', 'Per-bar conditional residual variance and horizon average'),
    'ewma.variance': ('Zero-mean EWMA recursion with λ = 0.94 on squared close-to-close log returns, repeated across target bars.',
                      'Squared decimal log return per bar', 'Constant per-bar second-moment forecast across the horizon'),
    'har_rv.variance': ('HAR regression on daily, 5-day and 22-day realized variance, recursively predicted using complete regular-session IEX five-minute observations.',
                        'Squared decimal intraday log return per session', 'Per-session realized variance forecast and average'),
    'student_t.tail': ('Fitted Student-t returns summed over independent steps in 2,000 simulations; outputs lower-tail rate and its complement.',
                       'Terminal event probabilities', 'Terminal lower-tail event computed from independent increments'),
    'tcn.quantiles': ('Direct price quantiles by target bar. The terminal P10/P50/P90 are converted to log returns from the origin.',
                      'Per-bar price quantiles and terminal decimal log return quantiles', 'Marginal by bar and terminal quantiles'),
}

MODEL_SOURCE = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def _archive():
    return json.loads((MODEL_SOURCE / 'forecast_audit_archive.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=None)
def _source_hash(name):
    return sha256((MODEL_SOURCE / name).read_bytes()).hexdigest()


@lru_cache(maxsize=None)
def _installed_version(package):
    if package:
        try:
            return version({'sklearn': 'scikit-learn', 'chronos': 'chronos-forecasting'}.get(package, package))
        except PackageNotFoundError:
            return None
    return None


def _native_description(spec):
    task = 'direction' if spec.task == 'continuation' else 'excess' if spec.task == 'relative' else spec.task
    output, unit, timing, application = MEASUREMENTS[task]
    override = OVERRIDES.get(spec.id, ())
    if override:
        output, unit, timing = override[:3]
    if spec.method in ('chronos', 'bolt', 'chronos2', 'timesfm'):
        head = {'timesfm':'point head','chronos':'sample median'}.get(spec.method,'marginal median')
        output += f' The current {spec.family} level-input recipe uses the {head}.'
    if spec.task == 'return' and spec.group == 'Neural':
        output = 'MSE price levels by bar and log(last predicted level / origin close).'
        unit, timing = 'Price by bar and terminal decimal log return', 'Per-bar levels and terminal summary'
    if spec.task == 'return' and spec.group == 'Time series':
        output = ('Sum of forecast per-step log returns, with implied price path.'
                  if spec.method in ('ar', 'markov') else 'Forecast log price levels by bar, minus origin log close at the terminal bar.')
        timing = 'Per-bar estimates with a terminal log-return summary'
    scoring = ('Match the forecast answer to its original observed target interval.' if supports_position_count(spec) else None)
    return dict(nativeOutput=output, units=unit, temporal=timing, behaviorScoring=scoring, application=application)


def _requirements(spec):
    if spec.method == 'har_rv':
        return '60 consecutive daily realized-variance sessions with complete regular-session five-minute IEX data. Intraday frames are unsupported.'
    if spec.method == 'lambdarank':
        return 'Aligned multi-instrument universe and ranking target. The current single-instrument Workbench cannot run it.'
    requirements = ['65 consecutive completed bars at the origin']
    if spec.inputs == 'market':
        requirements.append('aligned SPY history')
    if spec.method.startswith('kronos'):
        requirements.append('pinned weights/tokenizer and contiguous fixed lookback for the timeframe')
    elif spec.group == 'Foundation':
        requirements.append('pinned weights and contiguous context')
    elif spec.group == 'Neural':
        requirements.append('at least 160 contiguous training rows per usable series and a verified 100-step fit')
    elif spec.method == 'jev':
        requirements.append('configured Jev provider')
        if spec.task == 'relative':
            requirements.append('65 aligned completed benchmark bars')
        elif spec.task in ('barrier', 'continuation'):
            requirements.append('valid bracketing levels' if spec.task == 'barrier' else 'an established 12-bar trend')
    elif spec.method in ('garch', 'markov', 'hmm', 'egarch', 'gjr', 'ewma', 'student_t'):
        requirements.append('200 contiguous returns minimum' if spec.method != 'garch' else '600 contiguous returns, or 200 weekly')
    elif spec.group == 'Time series':
        requirements.append('at least 100 past returns')
    elif spec.method == 'gaussiannb':
        requirements.append('20-bar pattern with at least five eligible labeled patterns')
    else:
        requirements.append('80 eligible training examples; class support or nonoverlapping donors where required')
    return '. '.join(requirements) + '.'


def model_implementation(spec):
    return ('forecast_neural.py' if spec.group in ('Neural', 'Foundation') and spec.task != 'ohlc' else
            'trading_forecast.py' if spec.task == 'ohlc' else
            'forecast_jev.py' if spec.task == 'direction_sequence' or spec.method == 'jev' else
            'trading_statistics.py' if spec.method == 'garch' else 'forecast_estimators.py')


def read_forecast_model_audit(project, deck, card):
    """One read-only view of the scoped Workbench evidence and the frozen study."""
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT DISTINCT ON (payload->>'component', payload->>'phase')
            forecast_id, payload->>'component' AS component, payload->>'phase' AS phase,
            payload->>'symbol' AS symbol, payload->>'timeframe' AS timeframe, payload->'horizon' AS horizon,
            payload->>'cutoff' AS cutoff, payload->'seconds' AS seconds, payload->'native'->'value' AS native_value,
            payload->'native'->>'label' AS label, payload->'normalized' AS normalized,
            jsonb_strip_nulls(jsonb_build_object('statistic', payload->'native'->'detail'->'statistic',
                'validPaths', payload->'native'->'detail'->'validPaths',
                'requestedPaths', payload->'native'->'detail'->'requestedPaths',
                'stepVariance', payload->'native'->'detail'->'stepVariance',
                'questionInputs', payload->'native'->'detail'->'input',
                'resolvedModel', payload->'native'->'detail'->'resolvedModel')) AS measurements,
            payload->'metrics' AS metrics, payload->'modelRecipe' AS recipe
            FROM ag_catalog.trading_forecasts
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'kind'='workbench'
              AND payload->>'status'='complete' AND payload->>'component'=ANY(%s)
            ORDER BY payload->>'component', payload->>'phase', created_at DESC, forecast_id DESC""",
            (project, deck, card, list(COMPONENTS)))
        receipts = {}
        for row in cursor.fetchall():
            receipts.setdefault(row['component'], []).append({**row, 'forecast_id': str(row['forecast_id'])})

    archive = _archive()
    rows = []
    for model in catalog(include_archived=True):
        spec = COMPONENTS[model['id']]
        saved = receipts.get(spec.id, [])
        evidence = archive['models'].get(spec.id, {})
        runs = evidence.get('workbenchRuns', [])
        study = evidence.get('study')
        if spec.task in ('excess', 'relative', 'ranking'):
            disposition, reason = 'SELECTION', 'Retain for benchmark or cross-sectional comparisons.'
        elif spec.task == 'variance':
            disposition, reason = 'VOLATILITY', 'Available as an independent forecast. Outside position Count.'
        elif supports_position_count(spec):
            disposition, reason = 'CANDIDATE', 'Candidate. Its native prediction must earn fit on its exact observed target.'
        else:
            disposition, reason = 'REFERENCE', 'The ensemble retains this measurement as forecast evidence.'
        status = ('Unavailable in current catalog' if model['unavailableReason'] else
                  'Completed Workbench evidence' if saved or any(run['status'] == 'complete' for run in runs) else
                  'Current recipe configured; completed run unverified')
        implementation = model_implementation(spec)
        frames = [] if spec.reason else [frame for frame in FRAMES
            if frame in model.get('supportedTimeframes', FRAMES)
            and (spec.method != 'har_rv' or frame == '1Day')]
        recipe = forecast_recipe(spec, '1Day' if '1Day' in frames or not frames else frames[0])
        if spec.id == 'jev.direction':
            from app.python_models.knowgraph_jev import JEV_MODEL
            recipe = {**recipe, 'requestedProviderModel': JEV_MODEL}
        suitability = ('Unsuitable' if spec.task == 'ranking' else
                       'Direct' if spec.task in ('return', 'direction') and spec.method not in ('jev', 'gaussiannb') else
                       'Derived' if spec.task in ('ohlc', 'sequence') else 'Conditional')
        rows.append({**model, **_native_description(spec), 'status': status, 'disposition': disposition, 'suitability': suitability,
                         'workingSetReason': reason, 'implementation': implementation,
                     'sourceSha256': _source_hash(implementation), 'recipe': recipe,
                     'dependencyVersion': _installed_version(spec.dependency), 'requirements': _requirements(spec),
                     'supportedFrames': frames,
                     'savedReceipts': saved, 'workbenchRuns': runs, 'study': study})
    return {'models': rows, 'study': archive['study'], 'archivedSources': archive['sources'],
            'proposal': [row['id'] for row in rows if row['disposition'] == 'CANDIDATE'],
            'modelCount': len(rows)}
