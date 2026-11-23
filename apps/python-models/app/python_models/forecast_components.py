# Entity: Trading
# Relationship: Defines selectable forecast uses and their fixed engineering profiles for the shared market workbench.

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
        'continuation':'Continuation or reversal','relative':'Benchmark-relative outcome'}


def _catalog():
    items = {}
    def family(name, group, method, dependency, recipes, reason=None):
        for task, inputs, policy in recipes:
            key = f'{method}.{task}'
            items[key] = ForecastComponent(key,name,group,method,task,inputs,policy,USES[task],dependency,reason)
    # Fixed preprocessing and pooling choices follow the study recipe, preferring native levels and
    # the single-market arm when both were tested. These profiles never depend on a performance rank.
    for name, method in [('Kronos Small','kronos-small'),('Kronos Mini','kronos-mini')]:
        family(name,'Foundation',method,'torch',[('ohlc','ohlcv','single')])
    for name,method,dep in [('Chronos-Bolt','bolt','chronos'),('Chronos-2','chronos2','chronos'),('TimesFM','timesfm','timesfm')]:
        family(name,'Foundation',method,dep,[('sequence','levels','single')])
    for name, method, inputs, policy in [('PatchTST','patchtst','levels','pooled'),('N-BEATS','nbeats','levels','pooled'),
            ('N-HiTS','nhits','levels','pooled'),('DLinear','dlinear','levels','single'),('NLinear','nlinear','levels','single'),
            ('TCN','tcn','market','pooled')]:
        recipes = [('return',inputs,policy)]
        if method == 'tcn': recipes.append(('quantiles','levels','pooled'))
        family(name,'Neural',method,'neuralforecast',recipes)
    for name,method,dep in [('LightGBM','lightgbm','lightgbm'),('CatBoost','catboost','catboost'),
            ('Random Forest','randomforest','sklearn'),('Extra Trees','extratrees','sklearn'),('MLP','mlp','sklearn')]:
        recipes = [('direction','returns' if method=='mlp' else 'market','pooled'),('return','returns','pooled'),
                   ('barrier','candle','pooled'),('tail','market','pooled')]
        if method != 'mlp': recipes.append(('reversal','candle','pooled'))
        else: recipes.append(('excess','market','pooled'))
        family(name,'Machine learning',method,dep,recipes)
    family('Ridge','Linear','ridge','sklearn',[('return','returns','single'),('excess','market','pooled'),
        *[(t,'candle','pooled') for t in ('mfe','mae','variance','range')]])
    family('Elastic Net','Linear','elasticnet','sklearn',[('return','returns','single')])
    family('Logistic Regression','Linear','logistic','sklearn',[('direction','returns','single'),('tail','market','pooled'),
        *[(t,'candle','pooled') for t in ('barrier','breakout','reversal','time_event')]])
    family('Quantile Regression','Linear','quantile','sklearn',[('quantiles','returns','pooled')])
    for name,method in [('Autoregression','ar'),('ARIMA','arima'),('ETS','ets'),('Local Level','locallevel'),('Local Trend','localtrend'),('Markov switching','markov')]:
        recipes = [('return','returns' if method in ('ar','markov') else 'levels','single')]
        if method=='markov': recipes.append(('variance','returns','single'))
        family(name,'Time series',method,'statsmodels',recipes)
    family('Hidden Markov Model','Regime','hmm','hmmlearn',[('direction','returns','single')])
    family('Gaussian naive Bayes','Pattern','gaussiannb','sklearn',[('direction','shape','single')])
    family('Historical Analogue','Pattern','analogue','scipy',[(t,'shape','single') for t in ('direction','quantiles','time_event')]
           + [('barrier','shape','pooled'),('return','market','pooled'),('excess','market','pooled')])
    family('Matrix Profile','Pattern','matrixprofile','stumpy',[(t,'shape','single') for t in ('return','reversal')])
    for name,method,dep in [('GARCH','garch','scipy'),('EGARCH','egarch','arch'),('GJR-GARCH','gjr','arch'),
            ('EWMA','ewma','numpy'),('HAR-RV','har_rv',None),('Student-t','student_t','scipy')]:
        family(name,'Risk and distribution',method,dep,[('tail' if method=='student_t' else 'variance','returns','single')])
    family('Jev','Market observation','jev',None,[(task,'ohlcv','single')
           for task in ('direction','continuation','barrier','relative')])
    family('LightGBM ranker','Cross-sectional','lambdarank','lightgbm',[('ranking','market','pooled')],
           'Requires a simultaneous multi-instrument universe and a ranking target.')
    return items


COMPONENTS = _catalog()


def directional_adapter(spec: ForecastComponent) -> str | None:
    if spec.task in ('return', 'sequence', 'ohlc'):
        return 'terminal-log-return'
    if spec.task == 'direction':
        return 'direction-class'
    if spec.method == 'jev' and spec.task in ('continuation', 'barrier'):
        return spec.task + '-direction'
    return None


def directional_family(spec: ForecastComponent) -> str:
    if spec.method in ('kronos-small', 'kronos-mini'):
        return 'kronos'
    if spec.method in ('bolt', 'chronos2'):
        return 'chronos'
    return spec.method


def forecast_recipe(spec: ForecastComponent, timeframe: str, *, benchmark='SPY', levels=None) -> dict:
    recipe = dict(profile=asdict(spec), version='workbench.forecast.v1')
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
    elif spec.method == 'jev' and spec.task != 'direction':
        from app.python_models.forecast_jev import question_recipe
        recipe['marketQuestion'] = question_recipe(spec.task, benchmark=benchmark, levels=levels)
    return recipe


def catalog():
    result = []
    for item in COMPONENTS.values():
        reason = item.reason
        if not reason and item.dependency and find_spec(item.dependency) is None:
            reason = f'Missing Python package: {item.dependency}.'
        result.append({**asdict(item), 'unavailableReason': reason,
                       'directionalAdapter': directional_adapter(item), 'directionalFamily': directional_family(item)})
    return result
