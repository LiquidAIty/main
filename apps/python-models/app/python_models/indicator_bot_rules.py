# Entity: Automated Trading Bots
# Relationship: Defines executable indicator-bot rule presets, their optimizer parameter contracts, and the registered strategy dispatch.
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

import copy
from itertools import product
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
    signalLength: int = Field(0, ge=0, le=120)
    lookback: int = Field(0, ge=0, le=120)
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
    'macd_histogram': 'MACD histogram', 'bollinger_middle': 'Bollinger middle band',
    'bollinger_width': 'Bollinger width', 'anchored_vwap': 'Anchored VWAP', 'atr_stop': 'ATR trailing stop',
}

# One registered default template is also offered to the existing Quant Optimizer
# parameter-study path. The original annual roster and its saved evidence stay unchanged.
STARTER_BOT = 'swing_trend_vwap'
OPTIMIZER_TEMPLATE_BOTS = (STARTER_BOT,)
STARTER_PARAMETERS = {
    'emaFast': {'default': 12, 'bounds': [5, 20], 'targets': [['entry', 0, 'fastLength']]},
    'emaSlow': {'default': 26, 'bounds': [15, 60], 'targets': [['entry', 0, 'length']]},
    'smaFast': {'default': 20, 'bounds': [10, 40], 'targets': [['entry', 1, 'fastLength']]},
    'smaSlow': {'default': 50, 'bounds': [30, 100], 'targets': [['entry', 1, 'length']]},
    'macdFast': {'default': 12, 'bounds': [5, 20], 'targets': [
        ['entry', 2, 'fastLength'], ['entry', 3, 'fastLength'], ['exit', 0, 'fastLength']]},
    'macdSlow': {'default': 26, 'bounds': [15, 45], 'targets': [
        ['entry', 2, 'length'], ['entry', 3, 'length'], ['exit', 0, 'length']]},
    'macdSignal': {'default': 9, 'bounds': [5, 15], 'targets': [
        ['entry', 2, 'signalLength'], ['entry', 3, 'signalLength'], ['exit', 0, 'signalLength']]},
    'bollingerWindow': {'default': 20, 'bounds': [10, 50], 'targets': [
        ['entry', 4, 'length'], ['exit', 1, 'length'], ['indicators', 0, 'length']]},
    'bollingerStdev': {'default': 2.0, 'bounds': [1.5, 3.0], 'targets': [
        ['entry', 4, 'level'], ['exit', 1, 'level'], ['indicators', 0, 'level']]},
    'bollingerLookback': {'default': 5, 'bounds': [3, 10], 'targets': [['indicators', 0, 'lookback']]},
    'vwapTolerance': {'default': 0.0, 'bounds': [0.0, 2.0], 'targets': [['entry', 5, 'level'], ['exit', 2, 'level']]},
    'atrLength': {'default': 14, 'bounds': [10, 30], 'targets': [['exit', 3, 'length']]},
    'atrChannel': {'default': 20, 'bounds': [10, 60], 'targets': [['exit', 3, 'fastLength']]},
    'atrMultiple': {'default': 2.0, 'bounds': [1.0, 4.0], 'targets': [['exit', 3, 'level']]},
}


def _starter_rules():
    def rule(indicator, comparison, **values):
        return dict(indicator=indicator, comparison=comparison, **values)
    return {
        'entry': {'match': 'all', 'rules': [
            rule('ema', 'above', fastLength=12, length=26),
            rule('sma', 'above', fastLength=20, length=50),
            rule('macd', 'crosses_above', fastLength=12, length=26, signalLength=9),
            rule('macd_histogram', 'above', fastLength=12, length=26, signalLength=9, level=0.0),
            rule('bollinger_middle', 'above', length=20, level=2.0),
            rule('anchored_vwap', 'above', level=0.0),
        ]},
        'short': {},
        'exit': {'match': 'any', 'rules': [
            rule('macd', 'crosses_below', fastLength=12, length=26, signalLength=9),
            rule('bollinger_middle', 'below', length=20, level=2.0),
            rule('anchored_vwap', 'below', level=0.0),
            rule('atr_stop', 'below', length=14, fastLength=20, level=2.0),
        ]},
        'indicators': [rule('bollinger_width', 'below', length=20, level=2.0, lookback=5)],
        'atrStop': False,
        'pyramid': False,
    }


PARAMETER_CONTRACT_VERSION = 'quant.parameters.v1'
MAX_PARAMETERS_PER_STUDY = 8
MAX_ALTERNATIVES_PER_PARAMETER = 6
_PARAMETER_INTEGER_FIELDS = frozenset({'length', 'fastLength', 'signalLength', 'lookback', 'output'})
_PARAMETER_INTEGER_LEVEL_INDICATORS = frozenset({
    'displaced_ma_ribbon', 'rsi_pivot_divergence', 'connors_multiple_days_down',
})
_PARAMETER_LEVEL_BOUNDS = {
    'rsi': (0.0, 100.0),
    'bands': (0.25, 10.0),
    'percentage_reversal_filter': (0.1, 99.9),
    'displaced_ma_ribbon': (1.0, 30.0),
    'wave_trend_turn': (0.5, 100.0),
    'chandelier_close_flip': (0.1, 10.0),
    'compressed_channel_break': (0.1, 50.0),
    'rsi_pivot_divergence': (1.0, 60.0),
    'daily_weekly_rsi_agreement': (1.0, 99.0),
    'mass_index_reversal': (1.0, 100.0),
    'synthetic_volatility_recovery': (0.1, 99.9),
    'connors_multiple_days_down': (1.0, 120.0),
    'connors_r3': (0.1, 59.9),
    'alvarez_pullback_open': (15.1, 99.9),
    'ehlers_autolength_cci': (20.1, 200.0),
    'kaufman_wide_range': (0.1, 10.0),
    'ehlers_fisher_deviation': (0.1, 10.0),
    'ehlers_correlation_trend': (0.0, 1.0),
    'weinstein_weekly_breakout': (0.1, 10.0),
    'vcp_closing_breakout': (0.1, 10.0),
    'sma_percent_band': (0.1, 50.0),
    'katsanos_fve_divergence': (0.01, 10.0),
    'dual_thrust_close': (0.01, 5.0),
    'alvarez_low_hv_trend': (0.1, 5.0),
    'ta4j_cci_correction': (1.0, 200.0),
    'ta4j_macdv_momentum': (0.1, 100.0),
    'ta4j_moving_momentum': (0.1, 99.9),
}
_STARTER_PARAMETER_LABELS = {
    'emaFast': 'EMA fast', 'emaSlow': 'EMA slow', 'smaFast': 'SMA fast', 'smaSlow': 'SMA slow',
    'macdFast': 'MACD fast', 'macdSlow': 'MACD slow', 'macdSignal': 'MACD signal',
    'bollingerWindow': 'Bollinger window', 'bollingerStdev': 'Bollinger standard deviations',
    'bollingerLookback': 'Bollinger width lookback', 'vwapTolerance': 'VWAP tolerance (%)',
    'atrLength': 'ATR length', 'atrChannel': 'ATR channel', 'atrMultiple': 'ATR multiple',
}
_STARTER_FIXED_ONLY = {
    'bollingerStdev': 'Changes displayed Bollinger readings only, not the strategy decision.',
    'bollingerLookback': 'Changes the displayed Bollinger-width comparison only, not the strategy decision.',
}
_SETTING_PARAMETER_BOTS = frozenset({'channel_20_10', 'supertrend_long', 'frogtrader'})
_SETTING_PARAMETERS = {
    'channel_20_10': (
        ('system', 'Turtle channel system', 'integer', 1, [1, 2]),
        ('atrLength', 'ATR length', 'integer', 20, [2, 60]),
        ('unitRiskPercent', 'Unit risk (%)', 'number', 1.0, [0.001, 5.0]),
        ('stopN', 'Stop N', 'number', 2.0, [0.001, 10.0]),
        ('addN', 'Add N', 'number', 0.5, [0.001, 5.0]),
        ('maxUnits', 'Maximum units', 'integer', 4, [1, 8]),
    ),
    'supertrend_long': (
        ('trendLength', 'Supertrend length', 'integer', 10, [2, 60]),
        ('trendMultiplier', 'Supertrend multiplier', 'number', 3.0, [0.001, 12.0]),
    ),
    'frogtrader': (
        ('donchianEntryLength', 'Breakout sessions', 'integer', 20, [2, 120]),
        ('donchianExitLength', 'Exit channel sessions', 'integer', 10, [2, 120]),
        ('atrLength', 'ATR length', 'integer', 20, [2, 60]),
        ('unitRiskPercent', 'Unit risk (%)', 'number', 1.0, [0.001, 5.0]),
    ),
}


def _parameter_label(key):
    if key in _STARTER_PARAMETER_LABELS:
        return _STARTER_PARAMETER_LABELS[key]
    prefix = ''
    name = key
    for role in ('entry', 'exit', 'short', 'indicators'):
        if key.startswith(role) and len(key) > len(role) and key[len(role)].isupper():
            prefix = role.capitalize() + ' '
            name = key[len(role):]
            break
    return prefix + {
        'length': 'lookback', 'fastLength': 'fast lookback',
        'signalLength': 'signal lookback', 'level': 'level',
    }.get(name, name[:1].lower() + name[1:].replace('_', ' '))


def _integer_parameter(field, indicator):
    return field in _PARAMETER_INTEGER_FIELDS or (
        field == 'level' and indicator in _PARAMETER_INTEGER_LEVEL_INDICATORS
    )


def _used_rule_fields(indicator, rule, *, generic=False):
    """Return only fields the executing indicator or daily-rule branch consumes.

    ``generic`` is set for saved Project strategy definitions, whose rules may name any
    registered daily-rule indicator: those read their lookback fields and, when set, a level.
    """
    if indicator in DAILY_RULES:
        used = [] if indicator in FIXED_LOOKBACK_RULES else ['length']
        if DAILY_RULES[indicator][3] != 0:
            used.append('level')
        return used
    if indicator in ('ema', 'sma'):
        return ['length'] + (['fastLength'] if rule.get('fastLength', 0) >= 2 else [])
    if indicator in ('macd', 'macd_histogram'):
        used = ['length']
        if rule.get('fastLength', 0) >= 2:
            used.append('fastLength')
        if rule.get('signalLength', 0) >= 2:
            used.append('signalLength')
        return used
    if indicator in ('rsi', 'bands', 'adx'):
        return ['length'] + (['level'] if rule.get('level', 0) != 0 else [])
    if indicator in ('donchian', 'obv'):
        return ['length']
    if not generic:
        return []
    used = ['length'] if (rule.get('length') or 0) >= 2 else []
    if (rule.get('fastLength') or 0) >= 2:
        used.append('fastLength')
    if (rule.get('signalLength') or 0) >= 2:
        used.append('signalLength')
    if rule.get('level') not in (None, 0, 0.0):
        used.append('level')
    return used


def _parameter_bounds(indicator, field, default):
    if field in ('length', 'fastLength', 'signalLength'):
        if field == 'length' and indicator in DAILY_LENGTH_BOUNDS:
            return list(DAILY_LENGTH_BOUNDS[indicator])
        return [2, 120]
    if field == 'level':
        return list(_PARAMETER_LEVEL_BOUNDS.get(indicator, (default, default)))
    return [default, default]


def _template_parameter_fields(bot, template=None):
    template = template if template is not None else (TEMPLATES.get(bot, {}).get('template') or {})
    occurrences = {}
    for group in ('entry', 'short', 'exit', 'indicators'):
        value = template.get(group) or {}
        for index, rule in enumerate(value.get('rules', []) if isinstance(value, dict) else value):
            indicator = rule['indicator']
            for field in _used_rule_fields(indicator, rule, generic=template is not None and str(bot).startswith('custom_')):
                occurrences.setdefault(field, []).append(
                    (group, index, field, rule[field], indicator)
                )
    fields = {}

    def add(key, rows):
        first = rows[0]
        field = first[2]
        indicator = first[4]
        bounds = _parameter_bounds(indicator, field, first[3])
        searchable = field != 'level' or indicator in _PARAMETER_LEVEL_BOUNDS
        fields[key] = {
            'key': key,
            'label': _parameter_label(key),
            'type': 'integer' if _integer_parameter(field, indicator) else 'number',
            'default': first[3],
            'bounds': bounds,
            'targets': [[row[0], row[1], row[2]] for row in rows],
            'searchable': searchable,
            'reason': None if searchable else 'No verified executable search domain for this field.',
        }

    for field, rows in occurrences.items():
        distinct = {row[3] for row in rows}
        if len(distinct) == 1:
            add(field, rows)
            continue
        by_role = {}
        for row in rows:
            by_role.setdefault(row[0], []).append(row)
        if all(len({row[3] for row in role_rows}) == 1 for role_rows in by_role.values()):
            for role, role_rows in by_role.items():
                add(role + field[0].upper() + field[1:], role_rows)
        else:
            for row in rows:
                add(f'{row[0]}{row[1]}{field[0].upper()}{field[1:]}', [row])
    return fields


def _parameter_fields(bot, template=None):
    if bot == STARTER_BOT:
        fields = {}
        for key, spec in STARTER_PARAMETERS.items():
            first = spec['targets'][0]
            field = first[2]
            template = TEMPLATES[STARTER_BOT]['template']
            rule = (template['indicators'][first[1]] if first[0] == 'indicators'
                    else template[first[0]]['rules'][first[1]])
            indicator = rule['indicator']
            reason = _STARTER_FIXED_ONLY.get(key)
            fields[key] = {
                'key': key,
                'label': _parameter_label(key),
                'type': 'integer' if _integer_parameter(field, indicator) else 'number',
                'default': spec['default'],
                'bounds': list(spec['bounds']),
                'targets': [list(target) for target in spec['targets']],
                'searchable': reason is None,
                'reason': reason,
            }
        return fields
    if bot in _SETTING_PARAMETERS:
        return {
            key: {
                'key': key,
                'label': label,
                'type': kind,
                'default': default,
                'bounds': list(bounds),
                'targets': [['settings', 0, key]],
                'searchable': True,
                'reason': None,
            }
            for key, label, kind, default, bounds in _SETTING_PARAMETERS[bot]
        }
    return _template_parameter_fields(bot, template)


def default_parameter_values(bot, template=None):
    return {key: spec['default'] for key, spec in _parameter_fields(bot, template).items()}


def parameter_contract(bot, template=None):
    fields = list(_parameter_fields(bot, template).values())
    return {
        'version': PARAMETER_CONTRACT_VERSION,
        'bot': bot,
        'evaluator': 'pinewasm.daily.v1',
        'searchable': any(field['searchable'] for field in fields),
        'fields': fields,
        'maxParametersPerStudy': MAX_PARAMETERS_PER_STUDY,
        'maxAlternativesPerParameter': MAX_ALTERNATIVES_PER_PARAMETER,
        **({'reason': 'No executable rule-parameter contract is registered for this strategy.'}
           if not fields else {}),
    }


def _parameter_value_reason(key, spec, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(float(value)):
        return 'Parameter values must be finite numbers.'
    if spec['type'] == 'integer' and float(value) != int(value):
        return f'{key} must be an integer.'
    low, high = spec['bounds']
    if not low <= float(value) <= high:
        return f'{key} must be between {low:g} and {high:g}.'
    return None


def _apply_template_values(bot, data, values, template=None):
    fields = _parameter_fields(bot, template)
    for key, value in values.items():
        if fields[key]['type'] == 'integer':
            value = int(value)
        for group, index, field in fields[key]['targets']:
            if group == 'indicators':
                data['indicators'][index][field] = value
            else:
                data.setdefault(group, {}).setdefault('rules', [])[index][field] = value


def _rule_constraint_reason(bot, rule):
    indicator = rule['indicator']
    fast = rule.get('fastLength', 0)
    if (indicator in ('ema', 'sma') and fast or indicator in ('macd', 'macd_histogram')) and not 2 <= fast < rule['length']:
        if bot == STARTER_BOT:
            name = 'macd' if indicator == 'macd_histogram' else indicator
            return f'{name}Slow must be greater than {name}Fast.'
        return 'The fast length must be smaller than the slow length.'
    if indicator in ('macd', 'macd_histogram') and rule.get('signalLength', 0) < 2:
        return 'The MACD signal length must be at least 2.'
    level = rule.get('level', 0)
    if indicator in ('bands', 'atr_stop') and level <= 0:
        return f'{indicator} multiplier must be positive.'
    if indicator == 'connors_multiple_days_down' and not 0 < level <= rule['length']:
        return 'connors_multiple_days_down level must be no greater than its length.'
    if indicator == 'synthetic_volatility_recovery' and not 0 < level < 100:
        return 'synthetic_volatility_recovery level must be between 0 and 100.'
    if indicator == 'connors_r3' and not 0 < level < 60:
        return 'connors_r3 level must be between 0 and 60.'
    if indicator == 'alvarez_pullback_open' and not 15 < level < 100:
        return 'alvarez_pullback_open level must be between 15 and 100.'
    if indicator == 'ehlers_autolength_cci' and level <= 20:
        return 'ehlers_autolength_cci level must be greater than 20.'
    return None


def _parameter_rules(bot, fixed, template=None):
    if bot in _SETTING_PARAMETERS:
        return {}
    data = copy.deepcopy(template if template is not None else TEMPLATES[bot]['template'])
    _apply_template_values(bot, data, fixed, template)
    rules = {(role, i): rule for role in ('entry', 'short', 'exit')
             for i, rule in enumerate(data.get(role, {}).get('rules', []))}
    rules.update({('indicators', i): rule for i, rule in enumerate(data.get('indicators', []))})
    return rules


def parameter_seed(bot, fixed, alternatives, template=None):
    """Find one complete feasible seed, joining small per-rule value tables."""
    fields = _parameter_fields(bot, template)
    result = {key: values[0] for key, values in alternatives.items()}
    restrictions = []
    for target, rule in _parameter_rules(bot, fixed, template).items():
        bound = {key: field for key in alternatives for group, index, field in fields[key]['targets']
                 if (group, index) == target}
        keys = tuple(sorted(bound))
        valid = []
        reason = None
        for values in product(*(alternatives[key] for key in keys)):
            candidate = {**rule, **{bound[key]: value for key, value in zip(keys, values)}}
            problem = _rule_constraint_reason(bot, candidate)
            if problem is None:
                valid.append(values)
            else:
                reason = problem
        if not valid:
            raise ValueError(reason)
        if keys and reason:
            restrictions.append((keys, valid))

    def join(index, selected):
        if index == len(restrictions):
            return selected
        keys, choices = restrictions[index]
        for choice in choices:
            assignment = dict(zip(keys, choice))
            if all(selected.get(key, value) == value for key, value in assignment.items()):
                seed = join(index + 1, selected | assignment)
                if seed is not None:
                    return seed
        return None

    selected = join(0, {})
    if selected is None:
        raise ValueError('No complete parameter combination satisfies the strategy rules.')
    return result | selected


def validate_parameterization(bot, fixed, alternatives, template=None):
    """Validate fixed/search parameter domains, including interacting fields."""
    fields = _parameter_fields(bot, template)
    if not fields:
        return 'This bot has no declared optimizable rule parameters.'
    if not isinstance(fixed, dict) or not isinstance(alternatives, dict):
        return 'Parameter values and alternatives must be objects.'
    if set(fixed) & set(alternatives):
        return 'A parameter must be fixed or searched, not both.'
    if len(set(fixed) | set(alternatives)) > MAX_PARAMETERS_PER_STUDY:
        return f'Choose at most {MAX_PARAMETERS_PER_STUDY} parameters for one study.'
    for key, value in fixed.items():
        spec = fields.get(key)
        if spec is None:
            return 'Unknown parameter: ' + str(key)
        reason = _parameter_value_reason(key, spec, value)
        if reason:
            return reason
    for key, values in alternatives.items():
        spec = fields.get(key)
        if spec is None:
            return 'Unknown parameter: ' + str(key)
        if not spec['searchable']:
            return f'{key} is fixed only: {spec["reason"]}'
        if not isinstance(values, list) or not values or len(values) > MAX_ALTERNATIVES_PER_PARAMETER:
            return f'{key} needs between 1 and {MAX_ALTERNATIVES_PER_PARAMETER} alternatives.'
        for value in values:
            reason = _parameter_value_reason(key, spec, value)
            if reason:
                return reason
    try:
        parameter_seed(bot, fixed, alternatives, template)
    except ValueError as error:
        return str(error)
    return None


def validate_template_parameters(bot, values, template=None):
    """Return a concise reason when a template assignment is outside its contract."""
    fields = _parameter_fields(bot, template)
    if not fields:
        return 'This bot has no declared optimizable rule parameters.'
    if not isinstance(values, dict):
        return 'Parameter values must be an object.'
    for key, value in values.items():
        spec = fields.get(key)
        if spec is None:
            return 'Unknown parameter: ' + str(key)
        reason = _parameter_value_reason(key, spec, value)
        if reason:
            return reason
    for rule in _parameter_rules(bot, values, template).values():
        if reason := _rule_constraint_reason(bot, rule):
            return reason
    return None


def apply_template_parameters(bot, rules, values, *, template=None):
    """Apply only declared template parameters and return strict StrategyRules."""
    reason = validate_template_parameters(bot, values, template)
    if reason:
        raise ValueError(reason)
    data = rules.model_dump(mode='json') if isinstance(rules, StrategyRules) else copy.deepcopy(rules)
    _apply_template_values(bot, data, values, template)
    return StrategyRules.model_validate(data)


def apply_setting_parameters(bot, settings, values):
    """Apply declared setting targets and return the strict BotSettings payload."""
    reason = validate_template_parameters(bot, values)
    if reason:
        raise ValueError(reason)
    from app.python_models.workbench_bots import BotSettings
    data = copy.deepcopy(settings)
    for key, value in values.items():
        data[key] = value
    return BotSettings.model_validate(data).model_dump(mode='json')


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
    for name, fields, parameters, configurable in (
        ('macd_histogram', ['close'], ['length','fastLength','signalLength'], True),
        ('bollinger_middle', ['close'], ['length','level'], True),
        ('bollinger_width', ['close'], ['length','level','lookback'], True),
        ('anchored_vwap', ['open','high','low','close','volume'], ['level'], False),
        ('atr_stop', ['high','low','close'], ['length','fastLength','level'], True),
    ):
        catalog[name].update(fields=fields,parameters=parameters,configurableLength=configurable,
                             category='workbench',enabled=True,reason=None,warmup=34 if name=='anchored_vwap' else None)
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
    'macd_trend': _preset('MACD crossover', _rule('macd','crosses_above',length=26,fastLength=12,signalLength=9),
                          _rule('macd','crosses_below',length=26,fastLength=12,signalLength=9)),
    'bollinger_reversion': _preset('Bollinger mean reversion', _rule('bands','below',length=20,level=2),
                                  _rule('sma','above',length=20)),
    'donchian_breakout': _preset('Donchian breakout', _rule('donchian','above',length=20), _rule('donchian','below',length=10)),
    'volume_trend': _preset('Volume trend', _rule('obv','crosses_above',length=20), _rule('obv','crosses_below',length=20)),
    'custom_indicator': _preset('Custom indicator bot'),
    STARTER_BOT: {
        'name': 'Swing Starter · Trend / VWAP Reclaim',
        'implementation': 'PineWASM daily indicator strategy',
        'symbols': 'One US stock/ETF.',
        'rules': 'Long-only default swing starter: EMA(12) above EMA(26) and SMA(20) above SMA(50); '
                 'MACD(12,26,9) crosses above its signal with positive histogram; close holds above the '
                 'reclaimed Bollinger(20,2) middle band while above swing-anchored VWAP. Exit on MACD cross below, '
                 'close below the middle band, close below anchored VWAP, or close below the ATR(14) '
                 '20-session-high trailing stop at 2.0 ATR. Bollinger width versus 5 sessions earlier is tracked.',
        'template': _starter_rules(),
        'parameters': STARTER_PARAMETERS,
        'optimization': {
            'method': 'Fixed-template parameter alternatives; existing Quant evolution samples the declared bounds.',
            'maxParametersPerStudy': 8,
            'fixedNote': 'MACD histogram > 0 confirmation and the long-only Swing timeframe are fixed.',
            'unsupportedComponents': [
                'Market Memory liquidity zones require the 5-minute source profile and chart-context clock; '
                'they are not available to this single-timeframe daily rule engine.',
                'Higher-timeframe confirmation is not supported by the daily indicator rule engine; no '
                'resampling or future-bar claim is included.',
            ],
        },
    },
}
for key,(label,family,length,threshold,description,source) in DAILY_RULES.items():
    TEMPLATES[key]=dict(_preset(label,_rule(key,'above',length=length,level=threshold),_rule(key,'below',length=length,level=threshold)),
                        family=family,rules=description,source=source,timeframes=['1Day'],group='Daily and positional')


def registered_daily_config(bot):
    from app.python_models.workbench_bots import BotSettings
    if bot not in DAILY_RULES and bot not in TEMPLATES:
        raise ValueError('No registered daily strategy '+bot)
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
            explicit = bool(rule.fastLength or rule.signalLength or length != 20)
            fast = rule.fastLength if rule.fastLength >= 2 else 12
            slow = length if explicit else 26
            signal_length = rule.signalLength if rule.signalLength >= 2 else 9
            result = macd(close,fast=fast,slow=slow,signal=signal_length,talib=False)
            if result is not None and slow > fast:
                return (result.iloc[:,0],result.iloc[:,2],result.iloc[:,0],
                        f'{label} {fast}/{slow}/{signal_length}' if explicit else label,False)
            return None,None,None,label,False
        if name == 'macd_histogram':
            fast = rule.fastLength if rule.fastLength >= 2 else 12
            slow = length if length > fast else 26
            signal_length = rule.signalLength if rule.signalLength >= 2 else 9
            result = macd(close,fast=fast,slow=slow,signal=signal_length,talib=False)
            if result is not None:
                histogram = result.iloc[:,1]
                return histogram, pd.Series(0.,index=close.index), histogram, \
                    f'{label} {fast}/{slow}/{signal_length}', False
            return None,None,None,label,False
        if name == 'bands':
            width = rule.level if rule.level>0 else 2.
            result = bbands(close,length=length,std=width,ddof=0,mamode='sma',talib=False)
            if result is not None:
                line = result.iloc[:,2 if above else 0]
            return close,line,line,f'{label} {length}/{width:g} '+('upper' if above else 'lower'),True
        if name in ('bollinger_middle','bollinger_width'):
            width = rule.level if rule.level>0 else 2.
            result = bbands(close,length=length,std=width,ddof=0,mamode='sma',talib=False)
            if result is None:
                return None,None,None,label,True
            if name == 'bollinger_middle':
                middle = result.iloc[:,1]
                return close,middle,middle,f'{label} {length}/{width:g}',True
            bandwidth = result.iloc[:,3]
            lookback = rule.lookback if rule.lookback >= 1 else 5
            return bandwidth,bandwidth.shift(lookback),bandwidth, \
                f'{label} {length}/{width:g} vs {lookback}',False
        if name == 'anchored_vwap':
            rows = list(prefix.to_dict('records') if hasattr(prefix,'to_dict') else prefix)
            values = [None] * len(rows)
            anchor = None
            cumulative_volume = cumulative_weighted = 0.
            def reset_anchor(p, i):
                volume = weighted = 0.
                for j in range(p, i + 1):
                    qty = rows[j].get('volume')
                    if isinstance(qty,(int,float)) and isfinite(qty) and qty >= 0:
                        volume += float(qty)
                        weighted += float(qty) * (rows[j]['high'] + rows[j]['low'] + rows[j]['close']) / 3
                return volume, weighted
            for i, row in enumerate(rows):
                p = i - 2
                new_anchor = False
                if p >= 2:
                    window = rows[p-2:p+3]
                    hp, lp = rows[p]['high'], rows[p]['low']
                    highs = [item['high'] for item in window]
                    lows = [item['low'] for item in window]
                    if (hp == max(highs) and highs.count(hp) == 1) or (lp == min(lows) and lows.count(lp) == 1):
                        anchor = p
                        cumulative_volume, cumulative_weighted = reset_anchor(p, i)
                        new_anchor = True
                if new_anchor:
                    # The confirming bar changes the anchor; leave this bar unreadable so a
                    # crossover cannot compare two different anchors. Later bars use the new one.
                    continue
                if anchor is not None:
                    qty = row.get('volume')
                    if isinstance(qty,(int,float)) and isfinite(qty) and qty >= 0:
                        cumulative_volume += float(qty)
                        cumulative_weighted += float(qty) * (row['high'] + row['low'] + row['close']) / 3
                    if cumulative_volume > 0:
                        values[i] = cumulative_weighted / cumulative_volume
            vwap = pd.to_numeric(pd.Series(values,index=close.index),errors='coerce')
            tolerance = max(0., float(rule.level or 0.)) / 100.
            threshold = vwap * (1. + tolerance if above else 1. - tolerance)
            return close, threshold, vwap, f'{label} ±{tolerance*100:g}%' if tolerance else label, True
        if name == 'atr_stop':
            atr_length = length if length >= 2 else 14
            channel = rule.fastLength if rule.fastLength >= 2 else 20
            multiple = rule.level if rule.level > 0 else 2.
            atr_line = atr(high,low,close,length=atr_length,mamode='rma',talib=False)
            if atr_line is None:
                return None,None,None,label,True
            stop_line = high.rolling(channel).max() - multiple * atr_line
            return close, stop_line, stop_line, f'{label} {atr_length}/{channel}/{multiple:g}', True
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
