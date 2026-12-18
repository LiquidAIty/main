# Entity: Automated Trading Bots
# Relationship: Defines the executable indicator-bot rule presets (EMA, SMA, RSI, MACD, Bollinger, Donchian and volume trend) used by the registered strategy dispatch.
# Entity: Trading
# Relationship: Shares original completed-bar indicator comparisons with charts, trading and the Quant Optimizer.
# Entity: EMA crossover
# Relationship: Defines the 12/26 exponential moving average crossover entry and reverse crossover exit preset.
# Entity: SMA crossover
# Relationship: Defines the 20/50 simple moving average crossover entry and reverse crossover exit preset.
# Entity: RSI mean reversion
# Relationship: Defines the 14-period RSI preset with entry below 30 and exit above 55.
# Entity: MACD crossover
# Relationship: Defines the MACD crosses-above entry and crosses-below exit rules.
# Entity: Bollinger mean reversion
# Relationship: Pairs the 20-period two-deviation band entry with a 20-period moving average exit.
# Entity: Donchian breakout
# Relationship: Defines the 20-period upper channel and 10-period lower channel comparisons for the indicator preset.
# Entity: Volume trend
# Relationship: Defines the on-balance volume crossover entry and exit preset with a 20-period window.

from functools import lru_cache
from inspect import Parameter, signature
from math import isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from app.python_models.daily_strategy_rules import DAILY_LENGTH_BOUNDS, DAILY_RULES, DISABLED_DEFAULT_DAILY_BOTS, FIXED_LOOKBACK_RULES, daily_signal


class IndicatorRule(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    indicator: str = Field(pattern=r'^[a-z][a-z0-9_]{0,59}$')
    comparison: Literal['above', 'below', 'at_least', 'at_most', 'equals', 'crosses_above', 'crosses_below', 'changes']
    length: int = Field(20, ge=2, le=120)
    fastLength: int = Field(0, ge=0, le=119)
    level: float = Field(0, ge=-100000, le=100000, allow_inf_nan=False)
    output: int = Field(0, ge=0, le=63)
    inverted: bool = False


class RuleGroup(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    match: Literal['all', 'any'] = 'all'
    rules: list[IndicatorRule] = Field(default_factory=list, max_length=12)


class DirectionCondition(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    kind: Literal['direction_agrees'] = 'direction_agrees'
    component: str = Field(min_length=1, max_length=96)


class StrategyRules(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    entry: RuleGroup = Field(default_factory=RuleGroup)
    short: RuleGroup = Field(default_factory=RuleGroup)
    exit: RuleGroup = Field(default_factory=RuleGroup)
    atrStop: bool | None = None
    pyramid: bool | None = None
    forecast: DirectionCondition | None = None
    indicators: list[IndicatorRule] = Field(default_factory=list, max_length=12)


INDICATORS = {
    'supertrend': 'Supertrend', 'donchian': 'Donchian high/low', 'sma': 'SMA', 'ema': 'EMA', 'rsi': 'RSI',
    'macd': 'MACD', 'bands': 'Bollinger Bands', 'atr': 'ATR', 'obv': 'On-Balance Volume', 'adx': 'ADX trend strength',
}


def archived_daily_strategy(bot, strategy=None):
    if bot in DISABLED_DEFAULT_DAILY_BOTS:
        return True
    strategy = strategy or {}
    groups = [strategy.get(role, {}).get('rules', ()) for role in ('entry', 'short', 'exit')]
    return any(rule['indicator'] in DISABLED_DEFAULT_DAILY_BOTS
               for rules in [*groups, strategy.get('indicators', ())] for rule in rules)

_COLUMNS = {'open_':'open','open':'open','high':'high','low':'low','close':'close','volume':'volume','real':'close'}


@lru_cache(maxsize=1)
def discover_indicators():
    """Use the installed library categories and signatures without importing strategy examples."""
    import pandas_ta_classic as ta
    from pandas_ta_classic.candles.cdl_pattern import ALL_PATTERNS

    catalog = {}
    for category, names in ta.Category.items():
        for name in names:
            function = getattr(ta,name,None)
            if not callable(function):
                continue
            parameters = signature(function).parameters
            columns = [key for key in parameters if key in _COLUMNS]
            missing = [key for key,value in parameters.items() if key not in _COLUMNS and key!='length'
                       and value.default is Parameter.empty and value.kind in (Parameter.POSITIONAL_ONLY,Parameter.POSITIONAL_OR_KEYWORD,Parameter.KEYWORD_ONLY)]
            description = next((line.strip() for line in (function.__doc__ or '').splitlines() if line.strip()),name)
            supported = bool(columns) and not missing
            catalog[name] = dict(id=name,label=INDICATORS.get(name,name.upper()),category=category,
                                 description=description,fields=sorted({_COLUMNS[key] for key in columns}),
                                 parameters=[key for key,value in parameters.items() if key not in _COLUMNS and value.kind not in
                                             (Parameter.VAR_POSITIONAL,Parameter.VAR_KEYWORD)],
                                 configurableLength='length' in parameters,
                                 enabled=supported,reason=None if supported else 'Additional inputs: '+', '.join(missing or ['non-OHLCV source']),
                                 warmup=parameters['length'].default if 'length' in parameters and isinstance(parameters['length'].default,int) else None)
    for pattern in ALL_PATTERNS:
        key='cdl_'+pattern
        catalog[key]=dict(id=key,label=pattern.replace('_',' ').title(),category='candlestick pattern',
                          description='Installed candlestick pattern',fields=['open','high','low','close'],
                          parameters=[],configurableLength=False,enabled=True,reason=None,warmup=None)
    for name,label in INDICATORS.items():
        if name not in catalog:
            catalog[name]=dict(id=name,label=label,category='workbench',description=label,fields=['high','low','close'],
                               parameters=['length'],configurableLength=True,enabled=True,reason=None,warmup=None)
    for key,(name,family,length,level,description,source) in DAILY_RULES.items():
        if key in DISABLED_DEFAULT_DAILY_BOTS:
            continue
        variable_length=key not in FIXED_LOOKBACK_RULES
        catalog[key]=dict(id=key,label=name,category=family,description=description,fields=['open','high','low','close','volume'],
                          parameters=[p for p,used in [('length',variable_length),('level',level!=0)] if used],
                          configurableLength=variable_length,enabled=True,reason=None,warmup=255 if key=='negative_volume_regime' else None,source=source)
        if key in DAILY_LENGTH_BOUNDS:
            catalog[key]['lengthRange']=DAILY_LENGTH_BOUNDS[key]
    return catalog


def configured_indicator(bars, rule, catalog):
    import pandas as pd
    import pandas_ta_classic as ta

    item = catalog.get(rule.indicator)
    if not item or not item['enabled']:
        return None,None,None,rule.indicator,False
    if item['category']=='candlestick pattern':
        result = ta.cdl_pattern(bars.open,bars.high,bars.low,bars.close,name=rule.indicator[4:])
    else:
        function = getattr(ta,rule.indicator)
        params = signature(function).parameters
        arguments = {key:bars[_COLUMNS[key]] for key in params if key in _COLUMNS}
        if item['configurableLength']:
            arguments['length']=rule.length
        for option in ('talib','lookahead'):
            if option in params or any(p.kind==Parameter.VAR_KEYWORD for p in params.values()):
                arguments[option]=False
        try:
            result = function(**arguments)
        except (TypeError, ValueError, ImportError, ArithmeticError, IndexError):
            return None,None,None,item['label'],False
    # Some APIs return a pair of output frames and some return a scalar metric.
    # Only an aligned series can become a rule operand.
    if isinstance(result,tuple):
        result=result[0]
    if isinstance(result,pd.DataFrame) and result.shape[1]>rule.output:
        result=result.iloc[:,rule.output]
    if not isinstance(result,pd.Series) or len(result)!=len(bars) or not result.index.equals(bars.index):
        return None,None,None,item['label'],False
    return result,rule.level,result,str(result.name or item['label']),False


def _preset(name, entry=None, exit=None):
    def group(rule):
        return {'rules': [rule]} if rule else {}
    return dict(name=name, implementation='LumiBot indicator strategy', symbols='One US stock/ETF.',
                rules='Editable daily indicator rules.', template=dict(entry=group(entry),exit=group(exit)))


def _rule(indicator, comparison, **values):
    return dict(indicator=indicator,comparison=comparison,**values)


TEMPLATES = {
    'ema_crossover': _preset('EMA crossover', _rule('ema','crosses_above',length=26,fastLength=12),
                            _rule('ema','crosses_below',length=26,fastLength=12)),
    'sma_crossover': _preset('SMA crossover', _rule('sma','crosses_above',length=50,fastLength=20),
                            _rule('sma','crosses_below',length=50,fastLength=20)),
    'rsi_mean_reversion': _preset('RSI mean reversion', _rule('rsi','below',length=14,level=30),
                                 _rule('rsi','above',length=14,level=55)),
    'macd_trend': _preset('MACD crossover', _rule('macd','crosses_above'), _rule('macd','crosses_below')),
    'bollinger_reversion': _preset('Bollinger mean reversion', _rule('bands','below',length=20,level=2),
                                  _rule('sma','above',length=20)),
    'donchian_breakout': _preset('Donchian breakout', _rule('donchian','above',length=20), _rule('donchian','below',length=10)),
    'volume_trend': _preset('Volume trend', _rule('obv','crosses_above',length=20), _rule('obv','crosses_below',length=20)),
    'custom_indicator': _preset('Custom indicator bot'),
}
for key,(label,family,length,threshold,description,source) in DAILY_RULES.items():
    TEMPLATES[key]=dict(_preset(label,_rule(key,'above',length=length,level=threshold),_rule(key,'below',length=length,level=threshold)),
                        family=family,rules=description,source=source,timeframes=['1Day'],group='Daily and positional')


def registered_daily_config(bot):
    from app.python_models.workbench_bots import BotSettings
    if bot not in DAILY_RULES:raise ValueError('No registered daily strategy '+bot)
    rules=StrategyRules.model_validate(TEMPLATES[bot]['template'])
    return dict(bot=bot,engine=bot,settings=BotSettings(strategy=rules).model_dump(mode='json'),allocation=None)


@lru_cache(maxsize=96)
def _daily_line(symbol, series, length, operation):
    """One process-local, immutable column per exact sequence of dated daily prices."""
    import pandas as pd
    prices=pd.Series([value for _,value in series],dtype='float64')
    rolling=prices.rolling(length)
    if operation=='high':
        line=rolling.max().shift(1)
    elif operation=='low':
        line=rolling.min().shift(1)
    else:
        from pandas_ta_classic import sma
        line=sma(prices,length=length,talib=False) if len(prices)>=length else None
    return tuple(line) if line is not None else ()


def prepare_daily_rules(symbol, bars, groups):
    """Only trailing, prefix-equivalent lines qualify. Other rules use evaluate unchanged."""
    rules=[r for group in groups for r in group.rules]
    if not rules or any(r.indicator not in ('donchian','sma') or
                        (r.fastLength and not 2<=r.fastLength<r.length) for r in rules):
        return None
    columns={}
    def line(key,length):
        if key not in columns:
            columns[key]=tuple((row['timestamp'],row[key]) for row in bars)
        return _daily_line(symbol,columns[key],length,key)

    close=tuple(row['close'] for row in bars)
    prepared={}
    for rule in rules:
        above=rule.comparison in ('above','at_least','crosses_above')
        length=rule.length
        if rule.indicator=='donchian':
            key='high' if above else 'low'
            left,right=close,line(key,length)
            label=f"{INDICATORS['donchian']} {length} {key}"
        else:
            left=line('close',rule.fastLength) if rule.fastLength else close
            right=line('close',length)
            label=f"{INDICATORS['sma']} {length}"
        prepared[id(rule)]=(left,right,right,label,True)

    def read(end):
        if not 1<=end<=len(close):
            raise ValueError('Daily indicator index outside prepared history.')
        def number(column,step):
            index=end+step
            if 0<=index<len(column) and isfinite(column[index]):
                return float(column[index])
            return None
        return _match_groups(groups,lambda rule:prepared[id(rule)],number)
    return read


def indicator_reader_for(prefix, trend_multiplier, *, indicator_reader=None):
    """Return aligned rule inputs without evaluating a strategy or generating signals."""
    import pandas as pd
    from pandas_ta_classic import adx, atr, bbands, ema, macd, obv, rsi, sma

    bars = pd.DataFrame(prefix)
    if 'timestamp' in bars:
        times=pd.to_datetime(bars['timestamp'],utc=True,errors='coerce')
        if times.notna().all():
            bars.index=pd.DatetimeIndex(times)
    close = bars['close']

    def values(rule):
        name, length = rule.indicator, rule.length
        high, low = bars['high'], bars['low']
        above = rule.comparison in ('above','at_least','crosses_above')
        if name in DAILY_RULES:
            line=daily_signal(bars,rule)
            return line,0.,line,DAILY_RULES[name][0],False
        if name not in INDICATORS or (name=='macd' and rule.output):
            return (indicator_reader or configured_indicator)(bars,rule,discover_indicators())
        label, line = INDICATORS[name], None
        if name == 'supertrend':
            from app.python_models.trading_chart_context import supertrend
            points = supertrend(prefix, length, trend_multiplier).get('points', [])
            return (pd.Series([1 if p['direction']=='up' else -1 for p in points]), 0.,
                    pd.Series([p['value'] for p in points]), f'{label} {length}', True)
        if name == 'donchian':
            line = (high.rolling(length).max() if above else low.rolling(length).min()).shift(1)
            return close, line, line, f'{label} {length} '+('high' if above else 'low'), True
        if name in ('sma','ema'):
            average = ema if name == 'ema' else sma
            if rule.fastLength and not 2 <= rule.fastLength < length:
                return None, None, None, label, True
            line = average(close,length=length,talib=False)
            left = average(close,length=rule.fastLength,talib=False) if rule.fastLength else close
            return left, line, line, f'{label} {length}', True
        if name == 'macd':
            result = macd(close,fast=12,slow=26,signal=9,talib=False)
            if result is not None:
                return result['MACD_12_26_9'],result['MACDs_12_26_9'],result['MACD_12_26_9'],label,False
            return None,None,None,label,False
        if name == 'bands':
            width = rule.level if rule.level>0 else 2.
            result = bbands(close,length=length,std=width,ddof=0,mamode='sma',talib=False)
            if result is not None:
                line = result.iloc[:,2 if above else 0]
            return close,line,line,f'{label} {length}/{width:g} '+('upper' if above else 'lower'),True
        if name == 'obv':
            line = obv(close,bars['volume'],talib=False)
            return line,sma(line,length=length,talib=False),line,f'{label} / SMA {length}',False
        if name == 'rsi':
            line = rsi(close,length=length,talib=False)
        elif name == 'adx':
            result = adx(high,low,close,length=length,talib=False)
            line = result.iloc[:,0] if result is not None else None
        else:
            line = atr(high,low,close,length=length,mamode='rma',talib=False)
        return line, rule.level, line, f'{label} {length}', False

    return values


def evaluate(groups, prefix, trend_multiplier, *, indicator_reader=None):
    """Return matches and inspection values from the same completed candles."""
    import pandas as pd
    values = indicator_reader_for(prefix, trend_multiplier, indicator_reader=indicator_reader)

    def number(value, step):
        if isinstance(value, pd.Series):
            value = value.iloc[step] if len(value)>=-step else None
        if value is None:
            return None
        result = float(value)
        return result if isfinite(result) else None

    return _match_groups(groups,values,number)


def _match_groups(groups,values,number):
    readings,cache={},{}

    def match(rule):
        above = rule.comparison in ('above','at_least','crosses_above')
        key = (rule.indicator,rule.length,rule.fastLength,rule.level,rule.output,above)
        if key not in cache:
            cache[key] = values(rule)
        left, right, line, label, on_price = cache[key]
        observation = number(line,-1)
        if observation is not None:
            readings[label] = dict(value=observation,onPrice=on_price)
        a,b = number(left,-1),number(right,-1)
        if a is None or b is None:
            return False
        if rule.comparison=='equals':
            result = a==b
        elif rule.comparison=='at_least':
            result = a>=b
        elif rule.comparison=='at_most':
            result = a<=b
        else:
            result = a>b if above else a<b
        if rule.comparison=='changes':
            previous = number(left,-2)
            if previous is None:
                return False
            result = a!=previous
        if rule.comparison.startswith('crosses'):
            previous_a,previous_b = number(left,-2),number(right,-2)
            if previous_a is None or previous_b is None:
                return False
            result = result and (previous_a<=previous_b if above else previous_a>=previous_b)
        return not result if rule.inverted else result

    matches = []
    for group in groups:
        values_now = [match(rule) for rule in group.rules]
        matches.append((all(values_now) if group.match=='all' else any(values_now)) if values_now else None)
    return matches, readings
