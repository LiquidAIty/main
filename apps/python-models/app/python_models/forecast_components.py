# Entity: Trading
# Relationship: Defines fixed forecast model profiles and the specific current-forecast operations that expose them.

from dataclasses import asdict, dataclass
from importlib.util import find_spec


@dataclass(frozen=True)
class ForecastComponent:
    id: str
    family: str
    group: str
    method: str
    task: str
    inputs: str
    policy: str
    use: str
    dependency: str | None
    reason: str | None = None
    type: str = 'forecast'


USES = {'ohlc':'Candles and paths','return':'Return','sequence':'Price path','direction':'Direction',
        'barrier':'Barrier order','reversal':'Reversal','breakout':'Breakout','tail':'Downside tail',
        'mfe':'Favorable excursion','mae':'Adverse excursion','range':'Range width','variance':'Volatility',
        'quantiles':'Return quantiles','time_event':'Time to event','excess':'Excess return','ranking':'Relative rank',
        'continuation':'Continuation or reversal','relative':'Benchmark-relative outcome',
        'direction_sequence':'Bar-by-bar direction'}


# One working forecast per mathematical model. The input, target, and training policy
# belong to that model's output semantics, including the separate logistic hazard estimator.
COMPONENTS = {
    f'{method}.{task}': ForecastComponent(f'{method}.{task}',name,group,method,task,inputs,policy,
                                         USES[task],dependency,reason)
    for name,group,method,task,inputs,policy,dependency,reason in (
        ('Kronos Mini', 'Foundation', 'kronos-mini', 'ohlc', 'ohlcv', 'single', 'torch', None),
        ('Kronos Base', 'Foundation', 'kronos-base', 'ohlc', 'ohlcv', 'single', 'torch', None),
        ('Chronos', 'Foundation', 'chronos', 'sequence', 'levels', 'single', 'chronos', 'Archived Original Chronos; existing study evidence remains readable.'),
        ('Chronos-Bolt', 'Foundation', 'bolt', 'sequence', 'levels', 'single', 'chronos', None),
        ('Chronos-2', 'Foundation', 'chronos2', 'sequence', 'ohlcv', 'single', 'chronos', None),
        ('TimesFM', 'Foundation', 'timesfm', 'sequence', 'levels', 'single', 'timesfm', None),
        ('PatchTST', 'Neural', 'patchtst', 'return', 'levels', 'pooled', 'neuralforecast', None),
        ('N-BEATS', 'Neural', 'nbeats', 'return', 'levels', 'pooled', 'neuralforecast', None),
        ('N-HiTS', 'Neural', 'nhits', 'return', 'levels', 'pooled', 'neuralforecast', None),
        ('DLinear', 'Neural', 'dlinear', 'return', 'levels', 'single', 'neuralforecast', None),
        ('NLinear', 'Neural', 'nlinear', 'return', 'levels', 'single', 'neuralforecast', None),
        ('TCN', 'Neural', 'tcn', 'quantiles', 'levels', 'pooled', 'neuralforecast', None),
        ('LightGBM', 'Machine learning', 'lightgbm', 'barrier', 'candle', 'pooled', 'lightgbm', None),
        ('CatBoost', 'Machine learning', 'catboost', 'reversal', 'candle', 'pooled', 'catboost', None),
        ('Random Forest', 'Machine learning', 'randomforest', 'reversal', 'candle', 'pooled', 'sklearn', None),
        ('Extra Trees', 'Machine learning', 'extratrees', 'reversal', 'candle', 'pooled', 'sklearn', None),
        ('MLP', 'Machine learning', 'mlp', 'direction', 'returns', 'pooled', 'sklearn', None),
        ('Ridge', 'Linear', 'ridge', 'return', 'returns', 'single', 'sklearn', None),
        ('Elastic Net', 'Linear', 'elasticnet', 'return', 'returns', 'single', 'sklearn', None),
        ('Logistic Regression', 'Linear', 'logistic', 'reversal', 'candle', 'pooled', 'sklearn', None),
        ('Logistic Regression', 'Linear', 'logistic', 'time_event', 'candle', 'pooled', 'sklearn', None),
        ('Quantile Regression', 'Linear', 'quantile', 'quantiles', 'returns', 'pooled', 'sklearn', None),
        ('Autoregression', 'Time series', 'ar', 'return', 'returns', 'single', 'statsmodels', None),
        ('ARIMA', 'Time series', 'arima', 'return', 'levels', 'single', 'statsmodels', None),
        ('ETS', 'Time series', 'ets', 'return', 'levels', 'single', 'statsmodels', None),
        ('Local Level', 'Time series', 'locallevel', 'return', 'levels', 'single', 'statsmodels', None),
        ('Local Trend', 'Time series', 'localtrend', 'return', 'levels', 'single', 'statsmodels', None),
        ('Markov switching', 'Time series', 'markov', 'return', 'returns', 'single', 'statsmodels', None),
        ('Markov switching', 'Time series', 'markov', 'variance', 'returns', 'single', 'statsmodels', None),
        ('Hidden Markov Model', 'Regime', 'hmm', 'direction', 'returns', 'single', 'hmmlearn', None),
        ('Gaussian naive Bayes', 'Pattern', 'gaussiannb', 'direction', 'shape', 'single', 'sklearn', None),
        ('Historical Analogue', 'Pattern', 'analogue', 'direction', 'shape', 'single', 'scipy', None),
        ('Matrix Profile', 'Pattern', 'matrixprofile', 'reversal', 'shape', 'single', 'stumpy', None),
        ('GARCH', 'Risk and distribution', 'garch', 'variance', 'returns', 'single', 'scipy', None),
        ('EGARCH', 'Risk and distribution', 'egarch', 'variance', 'returns', 'single', 'arch', None),
        ('GJR-GARCH', 'Risk and distribution', 'gjr', 'variance', 'returns', 'single', 'arch', None),
        ('EWMA', 'Risk and distribution', 'ewma', 'variance', 'returns', 'single', 'numpy', None),
        ('HAR-RV', 'Risk and distribution', 'har_rv', 'variance', 'returns', 'single', None, None),
        ('Student-t', 'Risk and distribution', 'student_t', 'tail', 'returns', 'single', 'scipy', None),
        ('Jev', 'Market observation', 'jev', 'direction_sequence', 'ohlcv', 'single', None, None),
        ('Independent LLM', 'Market observation', 'llm', 'direction_sequence', 'ohlcv', 'single', None, None),
        ('LightGBM ranker', 'Cross-sectional', 'lambdarank', 'ranking', 'market', 'pooled', 'lightgbm', 'Requires a simultaneous multi-instrument universe and a ranking target.'),
    )
}

# Relative ranking is an independent multi-symbol research operation, outside the ensemble.
RELATIVE_BASKET = ForecastComponent('jev.relative','Jev','Market observation','jev',
                                    'relative','ohlcv','single',USES['relative'],None)

# Exact directional and volatility rosters from the completed Profit 16 evidence.
ACTIVE_DIRECTIONAL_MODELS = (
    'chronos2.sequence','bolt.sequence','kronos-mini.ohlc','jev.direction_sequence','hmm.direction',
    'mlp.direction','ets.return','localtrend.return','gaussiannb.direction','nbeats.return',
    'locallevel.return','nlinear.return','arima.return','nhits.return','quantile.quantiles','tcn.quantiles',
)
ACTIVE_VOLATILITY_MODELS = ('garch.variance','gjr.variance')
ACTIVE_DAILY_MODELS = frozenset((*ACTIVE_DIRECTIONAL_MODELS,*ACTIVE_VOLATILITY_MODELS))
OPTIONS_MODELS = frozenset({'kronos-base.ohlc'})
INTRADAY_ONLY_MODELS = frozenset({'analogue.direction'})
INTRADAY_FRAMES = frozenset({'5Min','15Min','30Min','1Hour'})


def active_forecast_model(component: str, *, options: bool = False, intraday: bool = False) -> bool:
    return component in ACTIVE_DAILY_MODELS or (options and component in OPTIONS_MODELS) or (intraday and component in INTRADAY_ONLY_MODELS)


def directional_family(spec: ForecastComponent) -> str:
    if spec.method.startswith('kronos-'):
        return 'Kronos'
    if spec.method=='logistic' and spec.task=='time_event':
        return 'Logistic survival'
    return spec.family


def qualification_uses(spec: ForecastComponent) -> tuple[str, ...]:
    if spec.task=='ohlc':
        return ('return',)
    if spec.task in ('sequence','return'):
        return ('return',)
    return (spec.task,)


KRONOS_COUNT_HORIZON = 7


def supports_position_count(spec: ForecastComponent) -> bool:
    return not spec.reason and (spec.id == 'kronos-mini.ohlc' or spec.task in (
        'sequence', 'quantiles', 'direction', 'direction_sequence', 'reversal',
    ) or (spec.task == 'return' and spec.inputs == 'levels'))


FORECAST_TOOL_PURPOSES = {
    'ohlc': ('forecast_candles', 'Forecast open, high, low and close paths using Kronos. Select Kronos Base for optional underlying-price range scenarios and specify a horizon covering the option expiry.'),
    'sequence': ('forecast_price_path', 'Forecast a price sequence using a pretrained time-series model.'),
    'return': ('forecast_return', 'Forecast the terminal price return over a completed-bar horizon.'),
    'direction': ('forecast_direction', 'Estimate down, neutral or up terminal movement.'),
    'reversal': ('forecast_reversal', 'Estimate whether a reversal occurs within the forecast horizon.'),
    'barrier': ('forecast_barrier', 'Estimate which bands the price reaches first over a fixed horizon.'),
    'tail': ('forecast_downside_tail', 'Estimate the probability of a downside tail move.'),
    'variance': ('forecast_volatility', 'Estimate price-return variance over the forecast horizon.'),
    'quantiles': ('forecast_return_distribution', 'Estimate return quantiles over the forecast horizon.'),
    'time_event': ('forecast_time_to_event', 'Estimate the distribution of time until the defined price event.'),
    'jev.direction_sequence': ('jev_market_direction_sequence', 'Independently forecast each future close-to-close direction with Jev.'),
    'direction_sequence': ('forecast_direction_sequence', 'Independently forecast each future close-to-close direction with an LLM.'),
}


def forecast_tool_id(component: str, *, intraday: bool = False) -> str | None:
    spec = COMPONENTS.get(component)
    if spec is None or spec.reason or not active_forecast_model(component,options=True,intraday=intraday):
        return None
    key = component if spec.method == 'jev' else spec.task
    return 'trading.' + FORECAST_TOOL_PURPOSES[key][0]


def current_forecast_grants() -> tuple[str, ...]:
    return tuple(dict.fromkeys(tool for key in COMPONENTS if (tool := forecast_tool_id(key))))


LEAD_DIRECTION_MODELS = frozenset({
    'ridge.return', 'elasticnet.return', 'mlp.direction', 'quantile.quantiles',
    'hmm.direction', 'gaussiannb.direction', 'analogue.direction',
})


def forecast_recipe(spec: ForecastComponent, timeframe: str, *, benchmark='SPY', levels=None, lead_directions=False) -> dict:
    recipe = dict(profile=asdict(spec), version='workbench.forecast.v1')
    if spec.method=='chronos':
        return recipe
    if spec.method=='localtrend':
        recipe['parameters']=dict(logFitScale=100)
    if lead_directions and spec.id in LEAD_DIRECTION_MODELS:
        recipe['countEvidence'] = 'bar-directions.v2' if spec.method=='hmm' else 'bar-directions.v1'
    if spec.method.startswith('kronos-'):
        from app.python_models.trading_forecast import KRONOS_SOURCE_REVISION, _MODELS, price_forecast_defaults
        variant = spec.method.split('-')[1]
        ref, revision, tokenizer, tokenizer_revision, _ = _MODELS[variant]
        defaults = price_forecast_defaults(timeframe)
        recipe.update(modelRef=ref, modelRevision=revision, tokenizerRef=tokenizer,
                      tokenizerRevision=tokenizer_revision, sourceRevision=KRONOS_SOURCE_REVISION,
                      parameters=dict(historyLimit=defaults['history_limit'], seed=443,
                                      sampleCount=defaults['sample_count'], modelVariant=variant))
    elif spec.group == 'Foundation':
        from app.python_models.forecast_neural import PRETRAINED_MODELS
        ref, revision = PRETRAINED_MODELS[spec.method]
        recipe.update(modelRef=ref, modelRevision=revision)
        if spec.method=='chronos2':
            recipe['parameters']=dict(targetChannels=['close','log1p_volume'])
    elif spec.task == 'direction_sequence':
        from app.python_models.forecast_jev import DIRECTION_LLM, JEV_MODEL
        recipe.update(modelRef=JEV_MODEL if spec.method=='jev' else DIRECTION_LLM,
                      sequenceProtocol='anonymous-close-direction.v1')
    elif spec.method == 'jev' and spec.task != 'direction':
        from app.python_models.forecast_jev import question_recipe
        recipe['marketQuestion'] = question_recipe(spec.task, benchmark=benchmark, levels=levels)
    return recipe


def catalog(*, include_archived=False):
    result = []
    for item in COMPONENTS.values():
        active=active_forecast_model(item.id,options=True,intraday=True)
        if not active and not include_archived:
            continue
        reason = item.reason
        if not reason and item.dependency and find_spec(item.dependency) is None:
            reason = f'Missing Python package: {item.dependency}.'
        count_role = 'candle' if supports_position_count(item) else 'other'
        result.append({**asdict(item), 'qualificationUses': qualification_uses(item),
                       'group':'Options' if item.id in OPTIONS_MODELS else item.group,
                       'directionalFamily': directional_family(item),'countRole': count_role,
                       'unavailableReason': reason, 'archiveOnly':not active,
                       'optionsOnly':item.id in OPTIONS_MODELS,
                       **({'supportedTimeframes':sorted(INTRADAY_FRAMES)} if item.id in INTRADAY_ONLY_MODELS else {}),
                       'countQuarantined':False})
    return result
