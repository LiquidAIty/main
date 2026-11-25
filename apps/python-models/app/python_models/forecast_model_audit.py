# Entity: Trading
# Relationship: Describes each Workbench model's native measurement and reads its model-review evidence without changing forecast or Count behavior.

from functools import lru_cache
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path

from psycopg.rows import dict_row

from app.python_models.forecast_components import COMPONENTS, catalog, forecast_recipe
from app.python_models.forecast_workbench import FRAMES
from app.python_models.postgres import connect_postgres


# The common measurements below follow forecast_features.make_example and
# forecast_workbench._inference. Each exceptional recipe identifies its own output.
MEASUREMENTS = {
    'ohlc': ('Sampled OHLCV paths and coherent ensemble prices. Native scalar is log(mean terminal close / origin close).',
             'Price and volume by bar, decimal log return for the scalar', 'Ordered sampled paths and terminal summary',
             'Use a terminal move or one path-based payoff contribution. Combine any same-path measurements before the sum.',
             'Trade movement and path-dependent stops or targets'),
    'sequence': ('Projected price at every target bar and marginal quantiles for each bar. Scalar is log(last projected price / origin).',
                 'Price by bar, decimal log return for the scalar', 'Marginal price summaries by bar and terminal summary',
                 'Compare the terminal projection with a same-horizon reference move. Marginal quantiles do not establish barrier order.',
                 'Projected price level and terminal movement'),
    'return': ('Estimate of log(terminal close / origin close). Some implementations retain their step forecasts.',
               'Decimal log return', 'Terminal over the requested horizon',
               'Orient the log return to the trade and divide by a same-horizon movement reference.',
               'Expected movement and directional exposure'),
    'direction': ('Distribution over down, neutral and up at horizon end. Neutral uses max(0.002, 0.25 × trailing sigma × sqrt(horizon)).',
                  'Class probabilities', 'Terminal class over the requested horizon',
                  'Subtract adverse from favorable probability for the actual trade. Retain the cutoff-specific class definition.',
                  'Directional support for the proposed exposure'),
    'barrier': ('Lower first, upper first or neither. Levels equal origin × exp(±max(0.004, trailing sigma × sqrt(horizon))). On a dual-hit bar the open must establish order.',
                'First-hit probabilities and price levels', 'First event within the horizon',
                'Target probability minus stop probability only if both predicted levels align with the trade and the horizon matches.',
                'Stop versus target scenario'),
    'reversal': ('Probability of a terminal move against the prior eight-bar direction beyond the adaptive direction band, or of no such reversal.',
                 'Event probabilities', 'Terminal event conditioned on an observed trend',
                 'Orient reversal relative to the observed trend and trade. The complementary class includes weak and flat outcomes.',
                 'Trend deterioration or support for a reversal trade'),
    'breakout': ('Probability an existing close beyond the prior 20-bar price channel remains beyond that level at horizon end.',
                 'Event probabilities', 'Terminal event conditioned on a qualified observed breakout',
                 'Map hold versus failure only when the trade uses the same breakout and time window.',
                 'Continuation of an observed breakout'),
    'tail': ('Probability terminal log return is below −max(0.004, trailing sigma × sqrt(horizon)); complement is no such tail.',
             'Event probabilities', 'Lower-tail terminal event',
             'Compare against an aligned tail reference only when the lower-tail event is meaningful for the payoff.',
             'Downside scenario or downside exposure'),
    'variance': ('Forecast of the average squared close-to-close log increment over the horizon.',
                 'Squared decimal log return per observed bar', 'Mean of a per-bar target over the horizon',
                 'Compare square roots of like-for-like moments. log2(forecast/reference) is a candidate for trades that benefit from movement.',
                 'Movement opportunity and volatility context'),
    'quantiles': ('Estimated 10th, 50th and 90th percentiles of terminal log return.',
                  'Decimal log return quantiles', 'Terminal distribution summaries',
                  'Use ordered terminal quantiles against an aligned return or payoff reference. Three quantiles do not define a full distribution.',
                  'Terminal downside and upside scenarios'),
    'mfe': ('Estimate of max(0, log(max future high / origin close)).',
            'Nonnegative decimal log excursion for a long', 'Extreme over the full horizon',
            'Compare with a measured same-horizon excursion reference. This is adverse excursion for a short.',
            'Upside target reach and short-side risk'),
    'mae': ('Estimate of min(0, log(min future low / origin close)).',
            'Nonpositive decimal log excursion for a long', 'Extreme over the full horizon',
            'Compare with a measured same-horizon excursion reference. This is favorable excursion for a short.',
            'Downside exit reach and short-side upside'),
    'range': ('Estimate of log(max future high / min future low).',
              'Nonnegative decimal log range', 'Range over the full horizon',
              'Compare with a matching range reference only for a payoff that benefits from range. Range has no direction.',
              'Range opportunity or risk context'),
    'time_event': ('Survival curve for the first close to cross either adaptive barrier. Runs with no crossing are censored.',
                   'Survival probability by bar', 'Cumulative event timing across the horizon',
                   'Use 1 − survival at a compatible deadline only when crossing either way is economically meaningful.',
                   'Timing and target-window selection'),
    'excess': ('Estimate of terminal symbol log return minus aligned SPY log return.',
               'Decimal difference in log returns', 'Terminal relative return',
               'Use only for a specifically defined relative-value exposure with the same benchmark and horizon.',
               'Comparing candidates or paired positions'),
    'ranking': ('Archived LightGBM relevance ranks across a simultaneous universe.', 'Relative rank score',
                'Cross-sectional at one reference date', 'Relative rank has no absolute directional interpretation.',
                'Candidate selection in a simultaneous universe'),
}

OVERRIDES = {
    'jev.direction': ('Jev returns BUY, NO_TRADE or SELL; Workbench stores its class index.',
                      'Categorical choice', 'Terminal direction question',
                      'Orient the class to the trade with an explicit coarse point mapping. No probability is inferred.'),
    'gaussiannb.direction': ('GaussianNB returns a class index. Neutral is within one tick of the origin close.',
                             'Categorical class', 'Terminal direction relative to one tick',
                             'Use an explicit coarse class mapping with the one-tick event definition. No probability is inferred.'),
    'jev.barrier': ('Jev choice and optional validated probabilities for lower first, upper first or neither. Explicit levels or the Workbench volatility band must bracket the origin.',
                    'Categorical choice, optional probabilities and price levels', 'First event within the horizon',
                    'Use only at the actual trade stop and target with matching expiry and horizon. Use a coarse class if only a choice is supplied.'),
    'jev.continuation': ('Jev choice and optional validated probabilities. A 12-bar trend requires a 0.005 log move; the terminal question also uses a 0.005 band.',
                         'Categorical choice or event probabilities', 'Terminal outcome relative to the established trend',
                         'Map continuation and reversal toward actual exposure using the recorded prior trend. Preserve neutral.'),
    'jev.relative': ('Jev choice and optional validated probabilities versus the selected benchmark, with a 0.002 log-return neutral band.',
                     'Categorical choice or event probabilities', 'Terminal excess-return class',
                     'Only for paired or relative exposure with the identical benchmark and horizon.'),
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
                        'Squared decimal intraday log return per session', 'Per-session realized variance forecast and average',
                        'Compare only with matching regular-session realized variance. Overnight-inclusive volatility is a different quantity.'),
    'student_t.tail': ('Fitted Student-t returns summed over independent steps in 2,000 simulations; outputs lower-tail rate and its complement.',
                       'Terminal event probabilities', 'Terminal lower-tail event computed from independent increments'),
    'tcn.quantiles': ('Direct price quantiles by target bar. The terminal P10/P50/P90 are converted to log returns from the origin.',
                      'Per-bar price quantiles and terminal decimal log return quantiles', 'Marginal by bar and terminal quantiles'),
}

WORKING_SET = {
    'ridge.return': ('KEEP', 'Direct terminal-return reference. The earlier 4H screen favored the matching single-symbol arm; results elsewhere varied.'),
    'kronos-small.ohlc': ('CONDITIONAL', 'Sampled paths can support one path-based calculation when coherent. Compare cost and valid-path coverage against Mini before selecting both.'),
    'bolt.sequence': ('CONDITIONAL', 'A terminal-level alternative for a matched comparison. The prior 4H study favored this level-input arm among the tested foundation candidates.'),
    'logistic.direction': ('CONDITIONAL', 'Direct directional distribution with a specified neutral band. Test incremental evidence alongside the point forecast.'),
    'lightgbm.barrier': ('CONDITIONAL', 'The related 1H screen showed useful first-hit evidence. Its volatility-defined barriers must match the trade before contributing.'),
    'jev.barrier': ('CONDITIONAL', 'Accepts exact levels and can answer the actual target-or-stop question. Review categorical versus distribution output and runtime.'),
    'jev.continuation': ('CONDITIONAL', 'May reveal deterioration of an established trend. Trend and exposure must be aligned before scoring.'),
    'ewma.variance': ('CONDITIONAL', 'Simple movement baseline when the trade benefits from movement. Compare like-for-like units before comparing other variance estimators.'),
    'ridge.mfe': ('CONDITIONAL', 'One favorable excursion view. Exclude sign-invalid predictions and compare with the adverse excursion instead of treating both as confidence votes.'),
    'ridge.mae': ('CONDITIONAL', 'One adverse excursion view. Historical results varied by timeframe, and sign-invalid estimates need an explicit diagnostic.'),
    'quantile.quantiles': ('CONDITIONAL', 'Inspect terminal outcomes at three percentiles with the actual trade payoff. Compare against analogue quantiles when there is relevant evidence.'),
}

COMPARISONS = {
    'kronos-mini.ohlc': 'Keep for matched path quality and cost comparisons against Small. Archive coverage for Mini was narrower.',
    'chronos2.sequence': 'Retain for comparisons with Bolt and TimesFM on matched symbols, horizons, and cutoffs. Marginal medians alone tell us little about barrier order.',
    'timesfm.sequence': 'Separate point head and marginal quantiles. Prior 2H evidence makes it a useful challenger to Bolt, with no universal winner established.',
    'garch.variance': 'Compare to EWMA with the same variance target. The related archived zero-mean GARCH arm is a different recipe than the current fitted-mean path.',
    'egarch.variance': 'Conditional-variance alternative. The runtime retest includes a nonfinite historical result; keep the failure alongside successful outputs.',
    'gjr.variance': 'Asymmetry is useful for variance research; compare with the simple baseline at the same cutoff and target.',
    'har_rv.variance': 'Needs 60 consecutive calendar-complete five-minute IEX sessions at a daily origin. Report missing coverage as a data limitation.',
    'ridge.range': 'The frozen archive retains an extreme weekly output. Review magnitude and path usefulness before proposing normalization.',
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
    output, unit, timing, normalization, application = MEASUREMENTS[task]
    override = OVERRIDES.get(spec.id, ())
    if override:
        output, unit, timing = override[:3]
        normalization = override[3] if len(override) == 4 else normalization
    if spec.method in ('bolt', 'chronos2', 'timesfm'):
        head = 'point head' if spec.method == 'timesfm' else 'marginal median'
        output += f' The current {spec.family} level-input recipe uses the {head}.'
    if spec.task == 'return' and spec.group == 'Neural':
        output = 'MSE price levels by bar and log(last predicted level / origin close).'
        unit, timing = 'Price by bar and terminal decimal log return', 'Per-bar levels and terminal summary'
    if spec.task == 'return' and spec.group == 'Time series':
        output = ('Sum of forecast per-step log returns, with implied price path.'
                  if spec.method in ('ar', 'markov') else 'Forecast log price levels by bar, minus origin log close at the terminal bar.')
        timing = 'Per-bar estimates with a terminal log-return summary'
    return dict(nativeOutput=output, units=unit, temporal=timing, proposedNormalization=normalization, application=application)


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
    for model in catalog():
        spec = COMPONENTS[model['id']]
        saved = receipts.get(spec.id, [])
        evidence = archive['models'].get(spec.id, {})
        runs = evidence.get('workbenchRuns', [])
        study = evidence.get('study')
        if model['unavailableReason']:
            disposition, reason = 'UNAVAILABLE', model['unavailableReason']
        elif spec.id in WORKING_SET:
            disposition, reason = WORKING_SET[spec.id]
        elif spec.task in ('excess', 'relative'):
            disposition, reason = 'SELECTION', 'Use benchmark-relative evidence for candidate selection. Revisit if a specific paired trade needs it.'
        else:
            disposition, reason = 'RESEARCH', COMPARISONS.get(spec.id,
                'Retain the native measurement for matched comparison. Its incremental value in the proposed trade Count is unproven.')
        status = ('Unavailable in current catalog' if model['unavailableReason'] else
                  'Completed Workbench evidence' if saved or any(run['status'] == 'complete' for run in runs) else
                  'Current recipe configured; completed run unverified')
        implementation = ('forecast_neural.py' if spec.group in ('Neural', 'Foundation') and spec.task != 'ohlc' else
                          'trading_forecast.py' if spec.task == 'ohlc' else
                          'forecast_jev.py' if spec.method == 'jev' else
                          'trading_statistics.py' if spec.method == 'garch' else 'forecast_estimators.py')
        recipe = forecast_recipe(spec, '1Day')
        if spec.id == 'jev.direction':
            from app.python_models.knowgraph_jev import JEV_MODEL
            recipe = {**recipe, 'requestedProviderModel': JEV_MODEL}
        suitability = ('Unsuitable' if spec.task == 'ranking' else
                       'Direct' if spec.task in ('return', 'direction') and spec.method not in ('jev', 'gaussiannb') else
                       'Derived' if spec.task in ('ohlc', 'sequence') else 'Conditional')
        rows.append({**model, **_native_description(spec), 'status': status, 'disposition': disposition, 'suitability': suitability,
                     'tradeCountUse': {'KEEP': 'COUNT', 'CONDITIONAL': 'CONDITIONAL COUNT'}.get(disposition, disposition),
                     'workingSetReason': reason, 'implementation': implementation,
                     'sourceSha256': _source_hash(implementation), 'recipe': recipe,
                     'dependencyVersion': _installed_version(spec.dependency), 'requirements': _requirements(spec),
                     'supportedFrames': list(FRAMES) if not spec.reason and spec.method != 'har_rv' else
                                        ['1Day'] if spec.method == 'har_rv' else [],
                     'savedReceipts': saved, 'workbenchRuns': runs, 'study': study})
    return {'models': rows, 'study': archive['study'], 'archivedSources': archive['sources'],
            'proposal': [row['id'] for row in rows if row['id'] in WORKING_SET and row['disposition'] != 'UNAVAILABLE'],
            'modelCount': len(rows)}
