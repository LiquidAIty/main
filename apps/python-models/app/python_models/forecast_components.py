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
        'quantiles':'Return quantiles','time_event':'Time to event','excess':'Excess return','ranking':'Relative rank'}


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
    family('Jev','Market observation','jev',None,[('direction','ohlcv','single')])
    family('LightGBM ranker','Cross-sectional','lambdarank','lightgbm',[('ranking','market','pooled')],
           'Requires a simultaneous multi-instrument universe and a ranking target.')
    return items


COMPONENTS = _catalog()


def catalog():
    result = []
    for item in COMPONENTS.values():
        reason = item.reason
        if not reason and item.dependency and find_spec(item.dependency) is None:
            reason = f'Missing Python package: {item.dependency}.'
        result.append({**asdict(item), 'unavailableReason': reason})
    return result
