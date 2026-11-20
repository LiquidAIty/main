"""Versioned model-use catalogue. Eligibility is evaluated separately."""
# Entity: Trading
# Relationship: Defines immutable live model profiles and maps saved study tasks to legitimate Count or evidence-only uses.

from types import MappingProxyType
from typing import Literal, TypedDict
from importlib.util import find_spec
from app.python_models.trading_forecast import price_forecast_defaults
from app.python_models.trading_forecast_qualification import PRIMITIVE_TESTS

PROFILE_VERSION = 'fixed-factor-evidence-v1'
PROFILES = MappingProxyType({timeframe: MappingProxyType({**price_forecast_defaults(timeframe),
    'temperature': .5 if timeframe == '1Week' else .6, 'top_k': 0, 'seed': 443, 'model_variant': 'small'})
    for timeframe in ('1Hour', '2Hour', '4Hour', '1Day', '1Week')})
TASK_USES = MappingProxyType({
    'return': ('DIRECTION', 'Terminal point return'),
    'direction': ('DIRECTION', 'Directional class or distribution'),
    'barrier': ('BARRIER', 'Upper first / lower first / neither'),
    'breakout': ('CONTINUATION', 'Conditional breakout continuation outcome'),
    'reversal': ('CONTINUATION', 'Reversal/continuation label relative to observed direction'),
    'variance': ('VOLATILITY_SIZE', 'Conditional variance or second moment'),
    'mfe': ('EXCURSION_SIZE', 'Favorable excursion'),
    'mae': ('EXCURSION_SIZE', 'Adverse excursion'),
    'tail': ('TAIL_SIZE', 'Tail-event probability'),
    'time_event': ('TIMING', 'Censored time to event or survival distribution'),
    'excess': (None, 'Relative return; not absolute direction'),
    'quantiles': (None, 'Marginal return quantiles; no joint path or position rule'),
    'range': (None, 'Price range without a qualified position-sizing rule'),
    'ranking': (None, 'Relative rank score; not absolute direction'),
})
PRIMITIVE_SLOTS = MappingProxyType({'DIRECTION': 'count', 'BARRIER': 'count', 'CONTINUATION': 'count',
    'VOLATILITY_SIZE': 'size', 'EXCURSION_SIZE': 'size', 'TAIL_SIZE': 'size'})


LIVE_STUDY_PROFILES = frozenset({
    'ridge-return-returns-single', 'ridge-return-returns-pooled', 'ridge-mfe-candle-pooled', 'ridge-mae-candle-pooled',
    'lightgbm-barrier-candle-pooled', 'catboost-barrier-candle-pooled', 'logistic-barrier-candle-pooled',
    'ewma-variance-returns-single', 'historical-variance-returns-single',
})


class StudyUse(TypedDict):
    modelProfileId: str
    modelFamily: str
    oldTask: str
    nativeOutput: str
    supportedPrimitives: list[str]
    countTargets: list[str]
    qualificationMetric: str | None
    baseline: str | None
    runtimeAdapter: Literal['LIVE', 'RESEARCH_ONLY', 'UNAVAILABLE']
    studyEvidence: list[str]
    notes: str


def study_use(candidate) -> StudyUse:
    """Classify by the actual task and implementation, never the author's family name alone."""
    task, method, identifier = candidate['task'], candidate['method'], candidate['id']
    primitive, output = TASK_USES[task]
    slot = PRIMITIVE_SLOTS.get(primitive)
    test = PRIMITIVE_TESTS.get(primitive)
    runtime = 'RESEARCH_ONLY'
    if identifier in LIVE_STUDY_PROFILES or identifier == 'chronos2-return-levels-zero_shot':
        dependency = {'lightgbm': 'lightgbm', 'catboost': 'catboost', 'chronos2': 'chronos',
                      'ridge': 'sklearn', 'logistic': 'sklearn'}.get(method)
        runtime = 'LIVE' if dependency is None or find_spec(dependency) else 'UNAVAILABLE'
    return dict(modelProfileId=identifier, modelFamily=method, oldTask=task, nativeOutput=output,
                supportedPrimitives=[primitive] if primitive else [],
                countTargets=[f'{side} {slot.title()}' for side in ('Bull', 'Bear')] if slot else [],
                qualificationMetric=test.metric if test else candidate.get('primaryMetric'),
                baseline=test.baseline if test else candidate.get('baseline'), runtimeAdapter=runtime,
                studyEvidence=['broad-discovery-2026-11-16/manifest-v4.json', 'broad-discovery-2026-11-16/raw/'],
                notes='Qualification is evaluated for the requested market and horizon.')


def live_uses():
    rows = []
    for timeframe in PROFILES:
        returns = 200 if timeframe == '1Week' else 600
        rows.extend([
            dict(modelProfileId=f'kronos/small/{timeframe}/{PROFILE_VERSION}', modelFamily='Kronos-small',
                 nativeOutput='Coherent sampled OHLC paths and ensemble mean', profile=dict(PROFILES[timeframe]),
                 supportedPrimitives=['DIRECTION', 'BARRIER', 'CONTINUATION', 'EXCURSION_SIZE'],
                 countTargets=['Bull Count', 'Bear Count', 'Bull Size', 'Bear Size'],
                 qualificationMetric='Primitive-specific paired skill', baseline='Pre-origin empirical outcomes',
                 studyEvidence=['comparison-lock.json', 'trials/', 'path-rejections.csv'], runtimeAdapter='LIVE_ADAPTER',
                 notes='Direction, barrier, continuation and excursion share one native path lineage.'),
            dict(modelProfileId=f'garch/gaussian-1-1/{timeframe}/{returns}-returns/{PROFILE_VERSION}', modelFamily='Gaussian GARCH(1,1)',
                 nativeOutput='Conditional variance per target bar with fitted mean', profile={'timeframe': timeframe, 'returns': returns},
                 supportedPrimitives=['VOLATILITY_SIZE'], countTargets=['Bull Size', 'Bear Size'],
                 qualificationMetric='Per-step QLIKE', baseline='Same-window constant sample variance',
                 studyEvidence=['garch-method.json', 'garch/', 'garch-benchmark.csv'], runtimeAdapter='LIVE_ADAPTER',
                 notes='Variance only. The broad discovery zero-mean arch model is a different recipe.'),
        ])
    return rows
