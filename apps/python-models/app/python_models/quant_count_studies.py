# Entity: Trading
# Relationship: Persists bounded Quant study definitions and their individual simulation receipts in the Project's workbench runs.

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, timedelta
from functools import lru_cache
from importlib.metadata import version
from math import ceil, fsum, isclose, prod
from pathlib import Path
from statistics import median
from time import monotonic
from typing import Literal
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from app.python_models.postgres import connect_postgres
from app.python_models.quant_backtests import ANNUAL_STUDY, _attached_study, _read_report
from app.python_models.quant_optimization import METRICS, equity_curve, frontier, receipt_metrics
from app.python_models.indicator_bot_rules import DAILY_RULES, registered_daily_config
from app.python_models.quant_study_policy import EXIT_COUNT_RULES, CountStudyPolicy, PROFIT_GATE, constraint_failures, opportunity_impact, original_policy, study_comparisons
from app.python_models.quant_study_archive import (
    DIMS as STUDIED_DIMENSIONS, OBJECTIVES, archive_hash, archive_study, completed_archive, display_parameters,
    examples as archive_examples, matching_archived_receipt, studied_profile,
)
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _require_forecast_card


FORMAT = 'quant.count-study.v1'
PACKAGE = Path(__file__).resolve().parent
DATA = PACKAGE.parents[3] / 'outputs' / 'forecast-workbench' / ANNUAL_STUDY
EXIT_COUNT_EVIDENCE = DATA/'volatility-sensitivity'/'raw-pyramid-followup'/'exit-count-study'/'evidence.json.gz'
PROFIT16_DIMENSIONS = {**STUDIED_DIMENSIONS, 'pyramid_strength':[0.,.25,.5,.75,1.,1.5,2.],
                       'fit_window':[15,30,45,60]}
DIMENSIONS = {
    'entry': ['original', 'vol', 'direction', 'add', 'multiply'],
    'authorization': ['original', 'raw', 'adaptive'],
    'target': ['direction', 'multiply', 'add'],
    'exit': ['original', 'adaptive', 'add', 'joint'],
    'directional_fit': ['R30', 'T1', 'T2', 'T3', 'T4', 'T5', 'T6'],
    'volatility_fit': ['R30', 'T1', 'T2', 'T3', 'T4', 'T5', 'T6'],
    'directional_weight': ['decay', 'equal'],
    'volatility_weight': ['decay', 'equal'],
    'kronos': ['K1', 'K2', 'K3'],
    'fit_window': [15, 30, 45],
    'half_life': [7.5, 15, 30],
    'fitness_decay_unit': ['observations', 'minutes'],
    'fitness_latest_share': ['normalized', 'one_third'],
    'add_vol': ['norm', 'raw'], 'add_sign': [1, -1],
    'entry_vol': ['norm', 'raw'], 'entry_sign': [1, -1], 'exit_vol': ['norm', 'raw'], 'exit_sign': [1, -1],
    'exit_history': ['R30', 'T1', 'T2', 'T3', 'T4', 'T5'],
    'add_history': ['R30', 'T1', 'T2', 'T3', 'T4', 'T5'],
    'exit_weight': ['decay', 'equal'], 'add_weight': ['decay', 'equal'],
    'exit_window': [15, 30, 45], 'add_window': [15, 30, 45],
    'exit_half_life': [7.5, 15, 30], 'add_half_life': [7.5, 15, 30],
}
DEFAULTS = {name: value for name, value in asdict(CountStudyPolicy()).items() if name in DIMENSIONS}
PARAMETER_STATUS = {
    'fixed': ['The saved forecast recipes, model-specific input histories and archived model roster.',
              'The seven generated Kronos leads and their distance depreciation. The Kronos policy selects how saved leads are used.',
              'Existing studies retain their saved weighting settings. The default normalizes recency weights over resolved observations.',
              'Whole-bot studies retain the original entry signals, price exits, stops and base sizing.'],
    'researchOnly': ['Arbitrary model-specific weights, cross-period blend tuning and experimental volatility gates outside the listed policies.'],
    'requiresImplementation': ['Changing a model input or generated horizon requires matching forecast evidence.',
                               'Fixed study signals need executable parameter definitions before their internals can vary.'],
}
EXTRA = {'net_return': 'Net account return', 'avg_commitment': 'Time-weighted committed principal ($)',
         'commitment_return': 'Net P&L / average committed principal', 'peak_funding': 'Peak net cash funding ($)'}
EXTRA.update(peak_commitment='Peak committed principal ($)',turnover='Entry and add principal / starting capital',
             peak_efficiency='Net P&L / peak committed principal',minimum_cash='Minimum cash after fills ($)',
             positive_months='Fraction of profitable months',median_trade='Median closed trade P&L ($)',compute_seconds='Evaluation time (s)',
             dollar_drawdown='Maximum closing-equity drawdown ($)')
SCOPED = """project_id=%s AND deck_id=%s AND card_id=%s AND mode='workbench'
            AND data_provenance->>'format'='quant.count-study.v1'"""


class EvolutionSettings(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    population: int = Field(default=6, ge=2)
    generations: int = Field(default=3, ge=1)
    crossover: float = Field(default=.8, ge=0, le=1)
    mutation: float = Field(default=.35, ge=0, le=1)
    tournament: int = Field(default=2, ge=1)
    cores: int = Field(default=1, ge=1)
    seed: int = 443
    patience: int = Field(default=2, ge=0)
    validationStart: str | None = None
    offspring: int | None = Field(default=None,ge=1)
    rosterOmissions: list[str] = Field(default_factory=list)
    baseBots: list[str] = Field(default_factory=list)
    entrySources: list[str] = Field(default_factory=list)
    exitSources: list[str] = Field(default_factory=list)
    entryLengths: list[int] = Field(default_factory=list)
    exitLengths: list[int] = Field(default_factory=list)
    allocations: list[float] = Field(default_factory=list)
    stopMultiples: list[float] = Field(default_factory=list)


class VolatilityArm(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    opening: bool = False
    exit: Literal['original','protective','trailing'] = 'original'
    source: Literal['candles','saved'] = 'candles'
    weight: float = Field(default=0.,ge=0,le=1)
    rawAdditions: bool = False
    disableNativeAdditions: bool = False
    omitModels: list[str] = Field(default_factory=list,max_length=8)

    def policy(self):
        return CountStudyPolicy(authorization='raw' if self.rawAdditions else 'original',kronos='K3',
                                omit=tuple(sorted(set(self.omitModels))),volatility_opening=self.opening,
                                volatility_exit_mode=self.exit,volatility_exit_source=self.source,
                                volatility_exit_weight=self.weight,disable_native_additions=self.disableNativeAdditions)


class StudyDefinition(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=100)
    ticker: str
    bot: str
    first: str
    last: str
    alternatives: dict[str, list[str | int | float]]
    budget: int = Field(ge=1)
    evolution: EvolutionSettings | None = None
    objectives: dict[str, Literal['max','min']] = Field(default_factory=lambda: OBJECTIVES.copy(), min_length=1)
    limits: dict[str, tuple[float | None, float | None]] = Field(default_factory=dict)
    periodMode: Literal['saved_count', 'bot_only'] = 'saved_count'
    timeframe: str = Field(default='1Day',max_length=12)
    countProfile: Literal['legacy','profit16'] = 'profit16'
    evaluateLosingOriginals: bool = False
    screenBots: list[str] = Field(default_factory=list)
    parentStudyId: str | None = Field(default=None, max_length=36)
    volatilityArms: list[VolatilityArm] = Field(default_factory=list,max_length=8)
    calibrationThrough: str | None = None
    exitCountStudy: bool | None = None


class StudyRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    projectId: str
    deckId: str
    cardId: str
    ownerUserId: str = Field(min_length=1)
    action: Literal['catalog','evidence','plan','submit','read','stop','resume','save_solution']
    studyId: UUID | None = None
    solution: str | None = None
    definition: StudyDefinition | None = None
    portfolio: 'PortfolioStudyPlan | None' = None


class PortfolioReceiptReference(BaseModel):
    model_config=ConfigDict(extra='forbid')
    studyId: UUID
    solution: str = Field(min_length=1,max_length=128)


class PortfolioStudyPlan(BaseModel):
    model_config=ConfigDict(extra='forbid')
    receipts: list[PortfolioReceiptReference] = Field(min_length=2,max_length=100)
    first: date
    last: date
    validationStart: date
    weightPercents: list[int] = Field(min_length=1,max_length=16)
    trainingBudget: int = Field(ge=2)
    generations: int = Field(ge=2)
    validationBudget: int = Field(ge=1)


def portfolio_study_plan(selection,scope,receipts):
    """Resolve chronology and forecast coverage before admitting a shared-account experiment."""
    if not selection.first<selection.validationStart<=selection.last:
        raise TradingBoundaryError('Reserve a chronological portfolio holdout after the training starts.')
    if any(not 0<weight<100 for weight in selection.weightPercents):
        raise TradingBoundaryError('Portfolio constituent weights must be between 0 and 100 percent.')
    if 2*min(selection.weightPercents)>100:
        raise TradingBoundaryError('Choose weight alternatives that can fund at least two constituents.')
    markets=sorted({row['ticker'] for row in receipts})
    if len(markets)<2:
        raise TradingBoundaryError('A portfolio plan needs surviving configurations on at least two tickers.')
    cutoff=selection.validationStart.isoformat()
    for row in receipts:
        if row['trainedThrough']>=cutoff:
            raise TradingBoundaryError('A constituent was optimized using part of the proposed portfolio holdout.')
    days=set(scope['scoredSessions'])
    missing=[ticker for ticker in markets if ticker not in scope['symbols']
             or not {str(selection.first),str(selection.last),cutoff}<=days]
    return dict(method='portfolio evolution',startingCapital=100000,markets=markets,eligibleConstituents=len(receipts),
                trainingBudget=selection.trainingBudget,validationBudget=selection.validationBudget,
                generations=selection.generations,validationStart=cutoff,
                archivedForecastCoverageMissing=missing,
                executionBoundary='Plan only. Durable portfolio orchestration requires a separate study submission contract.')


def portfolio_receipts(cur,scope,selection):
    studies={}
    candidates=[]
    for item in selection.receipts:
        if item.studyId not in studies:
            cur.execute(f"""SELECT data_provenance AS plan,lifecycle_events AS receipts FROM ag_catalog.trading_lifecycle_runs
                         WHERE {SCOPED} AND lifecycle_run_id=%s AND status='completed'""",(*scope,item.studyId))
            study=cur.fetchone()
            if not study:
                raise TradingBoundaryError('A constituent study is unavailable in this Quant Card.')
            reviews=study_comparisons(study['plan'],study['receipts'])
            studies[item.studyId]=(study,reviews)
        study,reviews=studies[item.studyId]
        event=next((event for event in study['receipts'] if event['id']==item.solution),None)
        if (not event or event['status']!='completed' or event.get('phase')!='training'
                or not reviews[item.solution]['eligibleForValidation'] or not event.get('genome')):
            raise TradingBoundaryError('A constituent lacks a profitable matched Count training receipt.')
        d=study['plan']['definition']
        if d.get('countProfile')!='profit16':
            raise TradingBoundaryError('Choose constituents evaluated with the active Profit 16 profile.')
        generations=study['plan'].get('search',{}).get('generations',[])
        trained=generations[-1]['train_end'] if generations else d['last']
        policy=event['genome']['policy']
        if (policy.get('authorization')!='raw' or policy.get('entry')!='original' or policy.get('exit')!='original'
                or policy.get('target') not in ('direction','agreement_double') or policy.get('volatility_opening')
                or policy.get('volatility_exit_mode','original')!='original' or policy.get('disable_native_additions')):
            raise TradingBoundaryError('Shared replay needs raw Count adds with original entries and exits.')
        candidates.append(dict(ticker=d['ticker'],receiptId=event['id'],trainedThrough=trained))
    if len({row['receiptId'] for row in candidates})!=len(candidates):
        raise TradingBoundaryError('Choose distinct constituent receipts.')
    return candidates


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=300)
def file_digest(path, size, modified):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def evidence_version(ticker, *, bot_only=False, exit_count=False):
    # Hash the replay inputs, including executable study snapshots, model outputs and the as-of fitness evidence.
    research_modules=('annual_replay.py','replay.py','baseline.py','volatility.py','candidates.py','research_evidence.py',
                      'policy_experiments.py','optimization_runs.py','evolve_frogtrader.py','annual_ablation.py',
                      '.adaptive-count-replay.py','.anniversary-finish.py','.clean-confidence-bot-check.py')
    local_modules=('workbench_bots.py','indicator_bot_rules.py','daily_strategy_rules.py','trading_backtest.py','trade_count.py','volatility_count.py',
                   'quant_study_runner.py','quant_study_policy.py','frogtrader_agreement.py','trading_trade_qualification.py',
                   'forecast_components.py')
    inputs = [*(DATA/m for m in research_modules), *(PACKAGE/m for m in local_modules), DATA/'scope.json',
              DATA/'market'/f'{ticker}-daily.json', DATA/f'{ticker}-baseline.json']
    if not bot_only:
        inputs.extend([DATA/'research-evidence'/f'{ticker}.json.gz', *sorted((DATA/'forecasts').glob(f'{ticker}-*.jsonl'))])
        compact = DATA/'optimization'/'count-history'/f'{ticker}.json.gz'
        inputs.extend([compact] if compact.is_file() else [DATA/f'{ticker}-251-session-results.json', DATA/f'{ticker}-volatility-count-active-ledger.json'])
    if exit_count:
        inputs.append(EXIT_COUNT_EVIDENCE)
    refs = {}
    for p in inputs:
        stat = p.stat()
        refs[p.relative_to(PACKAGE.parents[3]).as_posix()] = file_digest(p, stat.st_size, stat.st_mtime_ns)
    return dict(files=refs, packages={name:version(name) for name in ('lumibot','pandas','numpy')})


def market_sessions(ticker):
    rows = _read_report(DATA, f'market/{ticker}-daily.json')['rows']
    return [bar['session'] for bar in rows]


def bot_sessions(days):
    # The longest locked signals use SMA(200) and a return between 13 completed
    # month-end closes. Supply both from the same saved market series.
    start = date.fromisoformat(days[0])
    first_month = start.year * 12 + start.month
    return [day for day in days[200:] if date.fromisoformat(day).year * 12 + int(day[5:7]) >= first_month + 13]


def effective_policies(alternatives, base=None, dimensions=None):
    # Visit selectors first so inactive dimensions produce one branch even in a large claimed grid.
    ordered = [(key, alternatives[key]) for key in (dimensions or DIMENSIONS) if key in alternatives]

    def visit(index, policy):
        if index == len(ordered):
            yield policy
            return
        key, values = ordered[index]
        seen = set()
        for value in values:
            candidate = replace(policy, **{key: value})
            identity = digest(candidate.effective())
            if identity in seen:
                continue
            seen.add(identity)
            yield from visit(index+1, candidate)

    return visit(0, base or CountStudyPolicy())


def ticker_evidence(d,scope):
    import pandas_market_calendars as calendars
    from re import fullmatch
    ticker=d.ticker.strip().upper()
    if not fullmatch(r'[A-Z][A-Z0-9.-]{0,14}',ticker):
        raise TradingBoundaryError('Enter a US equity or ETF symbol.')
    first,last=date.fromisoformat(d.first),date.fromisoformat(d.last)
    if last<first or (last-first).days>366:
        raise TradingBoundaryError('Choose a period of up to one year.')
    days=[v.date().isoformat() for v in calendars.get_calendar('NYSE').valid_days(start_date=first,end_date=last)]
    daily=d.timeframe=='1Day'
    bundle=completed_archive()
    profile=studied_profile(bundle) if bundle else None
    if not profile:
        raise TradingBoundaryError('The studied forecast profile is unavailable.')
    roster=[*profile['directional'],*profile['volatility']]
    model_counts=dict.fromkeys(roster,0)
    if daily and ticker in scope['symbols']:
        targets=set(days)
        for model in roster:
            path=DATA/'forecasts'/f'{ticker}-{model}.jsonl'
            if not path.is_file(): continue
            resolved=set()
            with path.open(encoding='utf-8') as stream:
                for row in map(json.loads,stream):
                    dates=row.get('targets') or []
                    if (dates and dates[0][:10] in targets and row.get('status')=='complete'
                            and row.get('modelRecipe')==profile['recipes'][model]):
                        resolved.add(dates[0][:10])
            model_counts[model]=len(resolved)
    cached_count=sum(model_counts.values())
    required=len(days)*len(roster) if daily else None
    missing=required-cached_count if daily else None
    count_available=(daily and ticker in scope['symbols'] and first.isoformat() in scope['scoredSessions']
                     and last.isoformat() in scope['scoredSessions'])
    message=('Count optimization can use the saved evidence for this period.' if count_available
             else 'Daily candle optimization is available. Count optimization needs compatible saved coverage.'
             if daily else 'Choose 1Day for the daily strategy optimizer.')
    timing=None
    if daily and missing:
        audit=_read_report(DATA,'volatility-sensitivity/model-audit.json') or {}
        times={row['model']:row['secondsP50'] for row in audit.get('rows',[]) if row['ticker']=='Pooled'
               and row['lead']==1 and row['model'] in roster and row.get('secondsP50') is not None}
        needed=[model for model in roster if model_counts[model]<len(days)]
        if all(model in times for model in needed):
            timing=fsum((len(days)-model_counts[model])*times[model] for model in needed)
    bots=list(dict.fromkeys([*scope['botRoster'],*DAILY_RULES]))
    return dict(ticker=ticker,timeframe=d.timeframe,sessions=len(days),requiredForecasts=required,
                cachedForecasts=cached_count,missingForecasts=missing,forecastSeconds=timing,
                bots=bots,replayBudget=len(bots),screenAvailable=daily,countAvailable=count_available,
                message=message,profile=profile['key'],
                forecastModels=[dict(model=model,role='volatility' if model in profile['volatility'] else 'directional',
                                     compatibleSaved=model_counts[model],missing=len(days)-model_counts[model])
                                for model in roster] if daily else [])


def validate_evolution(d,sessions,available_bots,profile):
    from app.python_models.indicator_bot_rules import TEMPLATES
    from psutil import Process
    e=d.evolution
    if e.validationStart is not None and (e.validationStart not in sessions or not d.first<e.validationStart<=d.last):
        raise TradingBoundaryError('Validation must begin after the first training session.')
    if e.rosterOmissions and (not profile or not set(e.rosterOmissions)<=set(profile['directional']) or 'kronos-mini.ohlc' in e.rosterOmissions):
        raise TradingBoundaryError('Choose optional models from the studied directional roster; Kronos remains in both variants.')
    if e.tournament>e.population or e.population>d.budget or d.budget<e.population+2 or e.cores>len(Process().cpu_affinity()):
        raise TradingBoundaryError('Check the population, tournament, available cores and validation budget.')
    if (e.entrySources or e.exitSources or e.entryLengths or e.exitLengths) and d.bot not in TEMPLATES:
        raise TradingBoundaryError('The selected base strategy has no verified component template.')
    if any(k not in TEMPLATES or k not in available_bots for k in e.entrySources+e.exitSources):
        raise TradingBoundaryError('Unknown or incompatible component source.')
    if any(b not in available_bots for b in e.baseBots): raise TradingBoundaryError('Unknown original bot alternative.')
    if any(not 2<=n<=120 for n in e.entryLengths+e.exitLengths):
        raise TradingBoundaryError('Rule lengths must be inside the executable template bounds (2–120).')
    if any(not 0<n<=100 for n in e.allocations): raise TradingBoundaryError('Opening allocation must be a positive percentage at most 100.')
    if e.stopMultiples and d.bot not in {*TEMPLATES,'channel_20_10'}: raise TradingBoundaryError('No verified ATR stop parameter for this bot.')
    if any(not 0<n<=10 for n in e.stopMultiples): raise TradingBoundaryError('Check the ATR stop multiples (over zero, up to 10).')


def screen_plan(d,scope):
    import pandas as pd
    import pandas_market_calendars as calendars
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef,get_historical_bars
    coverage=ticker_evidence(d,scope)
    request=d.model_dump()
    if d.evolution and not d.evolution.baseBots:
        options=d.evolution
        roster=[bot for bot in coverage['bots'] if bot!=d.bot]
        holdout=2 if options.validationStart else 0
        # Reserve the opening roster, the requested later generations and any holdout.
        minimum=len(roster)+1+(options.generations-1)*(options.offspring or options.population)+holdout
        budget=max(d.budget,minimum,options.population+2)
        d=d.model_copy(update={'budget':budget,'evolution':options.model_copy(update={'baseBots':roster})})
    bots=list(dict.fromkeys([d.bot,*d.screenBots,*(d.evolution.baseBots if d.evolution else []),*(d.evolution.entrySources+d.evolution.exitSources if d.evolution else [])]))
    if (not coverage['screenAvailable'] or not set(bots)<=set(coverage['bots']) or len(bots)>d.budget
            or d.alternatives or d.volatilityArms):
        raise TradingBoundaryError('Select original daily strategies within the candle-screening budget.')
    known=d.ticker in scope['symbols']
    if known:
        bars=_read_report(DATA,f'market/{d.ticker}-daily.json')['rows']
    elif (stored:=_read_report(DATA,f'market/{d.ticker}-daily-input.json')) and stored.get('provenance',{}).get('symbol')==d.ticker and stored['rows'][0]['session']<=d.first<=d.last<=stored['rows'][-1]['session']:
        bars=stored['rows']
    else:
        first=date.fromisoformat(d.first)-timedelta(days=600)
        last=date.fromisoformat(d.last)+timedelta(days=1)
        history=get_historical_bars(AlpacaInstrumentRef(symbol=d.ticker),timeframe='1Day',feed=scope['feed'],
            start=first.isoformat()+'T00:00:00-05:00',end=last.isoformat()+'T00:00:00-05:00',limit=1000)
        if history.status!='available' or history.truncated or not history.bars:
            raise TradingBoundaryError(f'Historical candles unavailable for {d.ticker}.')
        schedule=calendars.get_calendar('NYSE').schedule(start_date=first,end_date=last)
        closes={stamp.date().isoformat():row.market_close.isoformat() for stamp,row in schedule.iterrows()}
        bars=[]
        for bar in history.bars:
            session=pd.Timestamp(bar.timestamp).tz_convert('America/New_York').date().isoformat()
            if session in closes:
                bars.append(dict(timestamp=bar.timestamp,session=session,availableAfter=closes[session],
                                 open=bar.open,high=bar.high,low=bar.low,close=bar.close,volume=bar.volume))
    days=[b['session'] for b in bars]
    valid=bot_sessions(days)
    if d.first not in valid or d.last not in valid:
        raise TradingBoundaryError('The candle history must cover both selected sessions and the original indicator lookbacks.')
    if d.evolution:
        validate_evolution(d,valid,set(coverage['bots']),None)
        original_count=len(set([d.bot,*d.evolution.baseBots]))
        if d.budget<original_count+int(d.evolution.validationStart is not None):
            raise TradingBoundaryError('Set a budget that covers every original bot and any holdout evaluation.')
        if any(k not in METRICS|EXTRA for k in (*d.objectives,*d.limits)) or any(lo is not None and hi is not None and lo>hi for lo,hi in d.limits.values()):
            raise TradingBoundaryError('Unsupported candle-only objective or constraint.')
    source_ticker=d.ticker if known else scope['symbols'][0]
    saved=_read_report(DATA,f'{source_ticker}-baseline.json')['bots']
    candidates=[]
    provenance=evidence_version(source_ticker,bot_only=True)
    ref=digest([provenance,d.ticker,bars])
    for bot in bots:
        original=registered_daily_config(bot) if bot in DAILY_RULES else saved[bot+'/long']['base']
        strategy=dict(bot=bot,engine=original['engine'],settings=original['settings'],side='long',timeframe='1Day',
                      startingCapital=scope['startingCapital'],feeBps=scope['feeBps'],slippagePerShare=scope['slippagePerShare'],
                      baseAllocationPercent=scope['cashSizingStudyAllocation']*100 if bot in scope['cashSizingStudyBots'] else None)
        candidates.append(dict(id=digest([FORMAT,strategy,d.first,d.last,ref]),strategy=strategy,label='Original bot',
                               policy=asdict(CountStudyPolicy()),effective=CountStudyPolicy().effective(),comparisonKey=bot))
    return dict(format=FORMAT,profitGate=PROFIT_GATE,definition=d.model_dump(),requestedDefinition=request,strategy=candidates[0]['strategy'],
                candidates=candidates,methodology='evolution' if d.evolution else 'deterministic grid',submitted=d.budget if d.evolution else len(bots),locked=['original strategy signals'] if not d.evolution else ['original forecast-free execution'],
                evidence=provenance,reference=ref,screenBars=bars,screenSource=source_ticker,
                models=dict(directional=[],volatility=[]),coverage=dict(marketAvailable=[days[0],days[-1]],
                    forecastEvaluation=None,evaluationSessions=sum(d.first<=day<=d.last for day in days),
                    marketBarsBeforeStart=days.index(d.first),newForecasts=0))


def plan(definition, scope):
    d = definition
    if d.periodMode=='bot_only' and (d.screenBots or d.evolution or d.bot in DAILY_RULES or d.ticker not in scope['symbols']):
        return screen_plan(d,scope)
    available_bots=set(scope['botRoster'])|set(DAILY_RULES)
    if d.ticker not in scope['symbols'] or d.bot not in available_bots:
        raise TradingBoundaryError('Choose a saved market and base strategy.')
    market_days = market_sessions(d.ticker)
    bot_only = d.periodMode == 'bot_only'
    if d.timeframe!='1Day':
        raise TradingBoundaryError('The verified study evaluator supports daily candles.')
    bundle=completed_archive() if d.countProfile=='profit16' and not bot_only else None
    if d.countProfile=='profit16' and not bot_only and not bundle:
        raise TradingBoundaryError('The completed Profit 16 evidence is unavailable.')
    profile=studied_profile(bundle) if bundle else None
    if profile and (d.volatilityArms or d.exitCountStudy):
        raise TradingBoundaryError('Choose the studied profile alternatives for a Profit 16 comparison.')
    domains={**DIMENSIONS,**PROFIT16_DIMENSIONS} if profile else DIMENSIONS
    if d.exitCountStudy and (bot_only or d.alternatives or d.evolution or d.volatilityArms):
        raise TradingBoundaryError('The Exit Count comparison uses a fixed original entry and raw pyramid control.')
    if d.volatilityArms and (d.alternatives or d.evolution):
        raise TradingBoundaryError('Use explicit volatility research arms or a parameter search in one study.')
    if any(set(arm.omitModels)-set(scope['models']) or (arm.omitModels and not arm.rawAdditions) for arm in d.volatilityArms):
        raise TradingBoundaryError('Model removal applies only to registered directional models in a raw Count arm.')
    if bot_only and any(arm.rawAdditions or arm.exit!='original' and arm.source=='saved' for arm in d.volatilityArms):
        raise TradingBoundaryError('Saved forecasts are required by an explicit forecast or raw Count arm.')
    if bot_only and (d.alternatives or d.evolution):
        raise TradingBoundaryError('Bot-only screening uses one original whole bot and no Count alternatives.')
    sessions = bot_sessions(market_days) if bot_only else scope['scoredSessions']
    if d.first not in sessions or d.last not in sessions or d.last < d.first:
        raise TradingBoundaryError('Choose completed sessions within the selected evidence coverage.')
    if d.calibrationThrough and (d.calibrationThrough not in sessions or not d.first<=d.calibrationThrough<d.last):
        raise TradingBoundaryError('Calibration must end before the end of the continuous study period.')
    metrics = METRICS | EXTRA
    if any(k not in metrics for k in (*d.objectives, *d.limits)) or 'peak_funding' in d.objectives:
        raise TradingBoundaryError('Choose supported objectives; peak funding is a constraint.')
    if any(lo is not None and hi is not None and lo > hi for lo,hi in d.limits.values()):
        raise TradingBoundaryError('A lower constraint exceeds its upper bound.')
    for k,values in d.alternatives.items():
        if k not in domains or not values or len(values)>len(domains[k]) or any(
                isinstance(v, bool) or v not in domains[k] for v in values):
            raise TradingBoundaryError('Unsupported study alternative: '+k)
    if d.bot in DAILY_RULES and d.exitCountStudy:
        raise TradingBoundaryError('This strategy has no matched archived exit study.')
    base = registered_daily_config(d.bot) if d.bot in DAILY_RULES else _read_report(DATA,f'{d.ticker}-baseline.json')['bots'][d.bot+'/long']['base']
    execution = dict(bot=d.bot,engine=base['engine'],settings=base['settings'],side='long',timeframe='1Day',
                     startingCapital=scope['startingCapital'],feeBps=scope['feeBps'],slippagePerShare=scope['slippagePerShare'],
                     baseAllocationPercent=scope['cashSizingStudyAllocation']*100 if d.bot in scope['cashSizingStudyBots'] else None,
                     startingHoldings=[])
    provenance=evidence_version(d.ticker,exit_count=True) if d.exitCountStudy else evidence_version(d.ticker,bot_only=bot_only)
    reference=digest(provenance)
    coverage = dict(marketAvailable=[market_days[0], market_days[-1]],
                    forecastEvaluation=None if bot_only else [sessions[0], sessions[-1]],
                    evaluationSessions=sessions.index(d.last)-sessions.index(d.first)+1,
                    marketBarsBeforeStart=market_days.index(d.first), newForecasts=0)
    models = dict(directional=[] if bot_only else scope['models'], volatility=[] if bot_only else scope['volatilityModels'])
    if profile:
        models=dict(directional=profile['directional'],volatility=profile['volatility'])
    if d.evolution:
        validate_evolution(d,sessions,available_bots,profile)
        e=d.evolution
        return dict(format=FORMAT,profitGate=PROFIT_GATE,definition=d.model_dump(),locked=['side','timeframe']+([] if e.stopMultiples else ['risk'])+([] if e.allocations else ['base investment']),
                    strategy=execution,methodology='evolution',seed=e.seed,submitted=d.budget,candidates=[],
                    evidence=provenance,reference=reference,models=models,coverage=coverage,
                    **({'studiedProfile':profile} if profile else {}))
    if d.budget>8:
        raise TradingBoundaryError('Use an evolutionary search for larger spaces. A targeted comparison accepts up to eight evaluations.')
    if d.exitCountStudy:
        import gzip
        if (d.first,d.last)!=(sessions[0],sessions[-1]):
            raise TradingBoundaryError('Use the locked annual interval for the Exit Count comparison.')
        with gzip.open(EXIT_COUNT_EVIDENCE,'rt',encoding='utf-8') as stream:
            frozen=json.load(stream)
        if d.calibrationThrough!=frozen['calibration']['through'] or d.ticker not in frozen['markets']:
            raise TradingBoundaryError('The Exit Count calibration must match the frozen forecast evidence.')
        if d.budget<1+len(EXIT_COUNT_RULES):
            raise TradingBoundaryError('Include the matched raw control and all five Exit Count comparisons in the budget.')
        pnl=base['endingEquity']-execution['startingCapital']
        reliable=(base['startingEquity']==execution['startingCapital']
                  and [row['session'] for row in base['equitySeries']]==sessions
                  and isclose(base['equitySeries'][-1]['equity'],base['endingEquity'],rel_tol=0,abs_tol=.005)
                  and isclose(fsum(f['tradeCost'] for f in base['allFills']),base['costsPaid'],rel_tol=0,abs_tol=.005))
        native_gate=dict(eligible=reliable and pnl>0,pnl=pnl if reliable else None,
            source=f"{d.ticker}-baseline.json#{d.bot}/long/base")
        candidates=[]
        for mode in ('original',*EXIT_COUNT_RULES):
            policy=CountStudyPolicy(authorization='raw',kronos='K3',exit=mode)
            effective=policy.effective(scope['models'],scope['volatilityModels'])
            key=digest([FORMAT,d.ticker,d.first,d.last,d.periodMode,execution,effective,reference])
            candidates.append(dict(id=key,policy=asdict(policy)|{'omit':[]},effective=effective))
        return dict(format=FORMAT,profitGate=PROFIT_GATE,baselineId=candidates[0]['id'],baselineAdded=False,
                    definition=d.model_dump(),locked=['base bot','strategy entry','raw pyramiding','original protections'],
                    strategy=execution,methodology='deterministic grid',seed=None,submitted=len(candidates),
                    candidates=candidates,evidence=provenance,reference=reference,models=models,coverage=coverage,
                    nativeGate=native_gate,exitCountStudy={**frozen['definition'],'calibration':frozen['calibration'],
                        'forecastRecipes':frozen['recipes'][d.ticker]})
    if d.volatilityArms:
        candidates={}
        def add_arm(policy):
            effective=policy.effective(scope['models'],scope['volatilityModels'])
            key=digest([FORMAT,d.ticker,d.first,d.last,d.periodMode,execution,effective,reference])
            candidates.setdefault(key,dict(id=key,policy=asdict(policy)|{'omit':list(policy.omit)},effective=effective,
                                          comparisonKey=digest(policy.volatility_management())))
            return candidates[key]
        for arm in d.volatilityArms:
            policy=arm.policy()
            if arm.rawAdditions:
                control=add_arm(replace(policy,authorization='original',omit=()))
                add_arm(policy)['baselineId']=control['id']
            else:
                add_arm(policy)
        if len(candidates)>d.budget:
            raise TradingBoundaryError('The budget includes the matched Count-off controls.')
        return dict(format=FORMAT,profitGate=PROFIT_GATE,definition=d.model_dump(),locked=['base bot','strategy entry','risk'],
                    strategy=execution,methodology='deterministic grid',seed=None,submitted=len(d.volatilityArms),
                    candidates=list(candidates.values()),evidence=provenance,reference=reference,models=models,coverage=coverage,
                    baselineAdded=len(candidates)>len(d.volatilityArms))
    candidates={}
    submitted=prod(len(values) for values in d.alternatives.values())
    seed_policy=CountStudyPolicy(**profile['policy']) if profile else None
    for policy in effective_policies(d.alternatives,seed_policy,domains):
        if profile and policy.target=='agreement_double' and policy.agreement_multiplier==1.:
            policy=replace(policy,target='direction',agreement_multiplier=2.)
        effective=policy.effective(scope['models'],scope['volatilityModels'])
        key=digest([FORMAT,d.ticker,d.first,d.last,d.periodMode,execution,effective,reference])
        candidates.setdefault(key,dict(id=key, policy=asdict(policy)|{'omit':list(policy.omit)},effective=effective))
        if len(candidates)>d.budget:
            raise TradingBoundaryError('Distinct variations exceed the targeted budget. Narrow the grid or use evolution.')
    originals = [key for key, c in candidates.items() if original_policy(c['effective'])]
    baseline_added = not originals
    if baseline_added:
        original = CountStudyPolicy()
        effective = original.effective(scope['models'],scope['volatilityModels'])
        key = digest([FORMAT,d.ticker,d.first,d.last,d.periodMode,execution,effective,reference])
        candidates[key] = dict(id=key,policy=asdict(original)|{'omit': []},effective=effective)
        originals.append(key)
    if len(candidates)>d.budget:
        raise TradingBoundaryError('The evaluation budget must include the matched original and the distinct Count variations.')
    baseline_id = originals[0]
    candidates = {baseline_id:candidates[baseline_id]} | candidates
    if profile:
        for candidate in candidates.values():
            policy=CountStudyPolicy(**candidate['policy'])
            source=matching_archived_receipt(bundle,d,execution,policy,provenance)
            if source:
                candidate['archiveReceipt']=source
            candidate['display']=display_parameters(candidate['policy'])
    return dict(format=FORMAT,profitGate=PROFIT_GATE,baselineId=baseline_id,baselineAdded=baseline_added,
                definition=d.model_dump(),locked=['base bot','strategy entry','strategy exit','risk','base investment'],
                strategy=execution, methodology='deterministic grid',seed=None,submitted=submitted,
                candidates=list(candidates.values()),evidence=provenance,reference=reference,models=models,coverage=coverage,
                **({'studiedProfile':profile,'archiveHash':archive_hash(),
                    'references':{case['bot']:row['receipt']['metrics']['pnl'] for case in bundle['cases']
                                  if case['ticker']==d.ticker and [d.first,d.last]==bundle['period']
                                  for row in case['points'] if row['label']=='Studied default'}} if profile else {}))


def replay_timing(design):
    """Report measured replay times for a comparable length, excluding setup and queue."""
    definition = design['definition']
    length = design['coverage']['evaluationSessions']
    if definition['periodMode'] == 'bot_only' or not 10 <= length <= 260:
        return None
    path = DATA/'annual-research.sqlite'
    if not path.is_file():
        return None
    low, high = (10, 70) if length <= 50 else (round(length*.95), round(length*1.95))
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        rows = db.execute("""SELECT seconds FROM policy_result WHERE ticker=? AND seconds>0
            AND julianday(last)-julianday(first)+1 BETWEEN ? AND ?""", (definition['ticker'],low,high))
        times = sorted(s for s, in rows)
    if not times:
        return None
    return dict(samples=len(times), medianSeconds=round(median(times),2),
                p90Seconds=round(times[ceil(.9*len(times))-1],2), calendarDays=[low,high])


def cached(cursor, scope, key):
    cursor.execute(f"""SELECT lifecycle_run_id,event FROM ag_catalog.trading_lifecycle_runs
        CROSS JOIN LATERAL jsonb_array_elements(lifecycle_events) event WHERE {SCOPED}
        AND event->>'id'=%s AND event->>'status'='completed' ORDER BY created_at LIMIT 1""", (*scope,key))
    return cursor.fetchone()


def saved_view(study,query):
    p=study['design']; d=p['definition']
    metrics=METRICS|EXTRA
    if any(k not in metrics for k in (*query.objectives,*query.limits)):
        raise TradingBoundaryError('Unknown saved study metric.')
    if any(lo is not None and hi is not None and lo>hi for lo,hi in query.limits.values()):
        raise TradingBoundaryError('A lower constraint exceeds its upper bound.')
    configurations={}; rows=[]; detail=None
    choices={c['id']:c for c in p['candidates']}
    reviews = study_comparisons(p,study['receipts'])
    impact = opportunity_impact(p,study['receipts'],reviews) if query.solution else {}
    baselines = {event['id']:event['metrics']|{'id':event['id']} for event in study['receipts'] if event['status']=='completed'}
    pilot=p.get('pilot') or {}
    pilot_ids={cell['receipt'] for cells in pilot.get('cells',{}).values() for cell in cells if cell['receipt']}
    pilot_only=query.pilotOnly and pilot.get('ticker')==d['ticker'] and bool(pilot_ids)
    for event in study['receipts']:
        if event['status']!='completed': continue
        key=event['id']; choice=choices.get(key,{})
        if pilot_only and key not in pilot_ids: continue
        config=event.get('effective') if event.get('genome') else choice.get('display',choice.get('effective',{}))
        if event.get('genome'): config={**config,**event['genome']['genes'],'family':event['genome']['category']}
        configurations[key]=config
        if any(values and str(config.get(k,'unspecified')) not in values for k,values in query.parameters.items()): continue
        bot=(event.get('genome',{}).get('genes',{}).get('baseBot') or choice.get('strategy',{}).get('bot') or d['bot'])+'/long'
        label=choice.get('label',key)
        if query.bot and (p.get('archivedDemo') or d.get('screenBots') or d.get('evolution')) and query.bot!=bot: continue
        row={**receipt_metrics(event,p['strategy']['startingCapital']),'id':key,'ticker':d['ticker'],'bot':bot,'mode':label,'original':original_policy(choice.get('policy') or (event.get('genome') or {}).get('policy') or {})}
        if event.get('genome'):
            genes=event['genome']['genes']
            row['generation']=event['generation']+1 if event.get('phase')=='training' and isinstance(event.get('generation'),int) else None
            row['policyLabel']=('Original bot' if row['original'] else
                f"Count · {genes.get('opening_allocation',1):g}× entry · {genes.get('agreement_multiplier',1):g}× target · {genes.get('kronos','')}"+
                (f" · {genes['pyramid_strength']:g}× adds" if 'pyramid_strength' in genes else '')+
                (' · reduced roster' if genes.get('forecastRoster')=='reduced' else ''))
        if query.countMode and query.countMode!=label: continue
        if query.forecastModel and (row['original'] or query.forecastModel not in [*p['models']['directional'],*p['models']['volatility']] or
                query.forecastModel in (choice.get('policy') or (event.get('genome') or {}).get('policy') or {}).get('omit',())): continue
        if (query.population=='profitable' and row['pnl']<=0) or (query.population=='failed' and row['pnl']>0): continue
        row['comparisonFilterPass'] = all(row.get(k) is not None and (lo is None or row[k]>=lo) and (hi is None or row[k]<=hi)
                                          for k,(lo,hi) in query.limits.items())
        reference_pnl=p.get('references',{}).get(bot.removesuffix('/long'))
        if query.profitRetention is not None and reference_pnl is not None:
            row['comparisonFilterPass'] &= row['pnl']>=reference_pnl*query.profitRetention
        rows.append(row)
        if query.solution==key:
            baseline = baselines.get(reviews[key]['baselineId'])
            validation = ('Completed with no committed investment.' if not row.get('peak_commitment')
                          else 'Historical evaluation on the selected sessions.')
            detail=dict(simulation=row,configuration=config,strategy=event.get('genome',{}).get('strategy',choice.get('strategy',p['strategy'])),
                        startingCapital=p['strategy']['startingCapital'],
                        equity=equity_curve(p['strategy']['startingCapital'],[x['session'] for x in event['equity']],[x['equity'] for x in event['equity']]),
                        policy=(event.get('genome') or {}).get('policy',choice.get('policy')),sourceReceipt=event.get('sourceReceipt') or key,
                        baseline=baseline if baseline and baseline['id']!=key else None,
                        referenceModels=({'directional':[],'volatility':[]} if row['original'] else
                            {**p['models'],'directional':[m for m in p['models']['directional'] if m not in ((event.get('genome') or {}).get('policy') or choice.get('policy') or {}).get('omit',())]}),
                        validation=validation+' Independent trading qualification is outstanding.',
                        eligibility=reviews[key], savedCandidate=p.get('savedSolutions',{}).get(key),
                        impact=impact.get(reviews[key]['baselineId']),
                        realizedPnl=event.get('realized'),openPnl=event.get('unrealized'),
                        months=[dict(month=m,pnl=v,equity=next(x['equity'] for x in reversed(event['equity']) if x['session'].startswith(m)))
                                for m,v in event['months'].items()],
                        fills=[dict(order_id=f['orderId'],session=f['session'],side=f['side'],quantity=f['quantity'],price=f['price'],fee=f['tradeCost'])
                               for f in event['fills']],clock=event['clock'],effectiveId=key)
            if p.get('exitCountStudy'):
                detail['exitCountStudy']=dict(definition=p['exitCountStudy'],native=p['nativeGate'],
                    summary=event.get('exitCountSummary'),
                    fills=[{'session':row['session'],**row['exitCountResearch']} for row in event['decisions']
                           if row.get('exitCountResearch',{}).get('fillIds')])
            if event.get('sourceReceipt'):
                with closing(sqlite3.connect((DATA/'annual-research.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
                    db.row_factory=sqlite3.Row
                    stats=db.execute('SELECT sr_annual,dsr_all,trials,valid_trials,reason FROM sharpe WHERE trial=?',(event['sourceReceipt'],)).fetchone()
                detail['statistics']=dict(stats) if stats else None
            if event.get('genome'):
                from statistics import median
                center=event['genome']['genes']
                neighbors=[r['metrics'] for r in study['receipts'] if r.get('phase')=='training' and r['status']=='completed'
                    and sum(center.get(k)!=v for k,v in r['genome']['genes'].items())==1]
                detail['neighborhood']=dict(trainingNeighbors=len(neighbors),
                    medianTrainingPnl=median(m['pnl'] for m in neighbors) if neighbors else None,
                    worstTrainingDrawdown=max((m['drawdown'] for m in neighbors),default=None))
    search=p.get('search',{})
    if d.get('evolution'):
        # Keep training and frozen holdout rows in separate comparison cohorts.
        phases={r['id']:r.get('phase') for r in study['receipts']}
        holdout=query.cohort=='validation' if query.cohort else any(v=='validation' for v in phases.values())
        rows=[r for r in rows if phases[r['id']]==('validation' if holdout else 'training')]
        if detail and query.solution not in {r['id'] for r in rows}: detail=None
    first=d['evolution']['validationStart'] if d.get('evolution') and holdout else d['first']
    last=next((g['train_end'] for g in search.get('generations',[])),d['last']) if d.get('evolution') and not holdout else d['last']
    eligible = [row for row in rows if row['comparisonFilterPass'] and
                (reviews[row['id']]['eligibleForValidation'] or d.get('periodMode')=='bot_only'
                 and reviews[row['id']]['baselineEligible'] and not constraint_failures(row,d['limits']))]
    bots=list(dict.fromkeys(c['strategy']['bot']+'/long' for c in choices.values() if c.get('strategy'))) or [b+'/long' for b in dict.fromkeys([d['bot'],*(d.get('evolution') or {}).get('baseBots',[])])]
    if pilot_only:
        bots=[bot+'/long' for bot in pilot['cells']]
    market_studies={s['definition']['ticker']:s['id'] for s in archive_examples(completed_archive())} if p.get('archivedDemo') else {}
    feasible=[row for row in rows if row['comparisonFilterPass'] and not constraint_failures(row,d['limits'])]
    return dict(period=[first,last],markets=list(market_studies) or [d['ticker']],marketStudies=market_studies,bots=bots,metrics=metrics,
                parameters=list(STUDIED_DIMENSIONS if p.get('archivedDemo') else d['alternatives'])+(['entrySource','exitSource','family'] if d.get('evolution') else []),
                configurations=configurations,rows=rows,detail=detail,frontier=frontier(feasible,query.objectives),
                feasibleIds=[row['id'] for row in feasible],
                eligibility=reviews, eligibleIds=[row['id'] for row in eligible],
                outcomeCounts={status:sum(r['status']==status for r in study['receipts'])
                               for status in ('completed','excluded','failed')},
                generations=search.get('generations',[]),hasValidation=any(e.get('phase')=='validation' for e in study['receipts']),search=search,studyStatus=p.get('control','running') if study['status']=='running' else study['status'],
                expected=d['budget'] if d.get('evolution') else len(choices),settled=len(study['receipts']),
                 reused=sum(bool(e.get('reused')) for e in study['receipts']),coverage=p.get('coverage'),
                 studiedProfile=p.get('studiedProfile'),pilot=p.get('pilot'),references=p.get('references'),
                 archivedDemo=p.get('archivedDemo',False),research=p.get('research'),
                failures=[e.get('reason') for e in study['receipts'] if e['status']=='failed'],failure=study['error_code'])


def launch(study_id):
    subprocess.Popen([sys.executable,'-B','-m','app.python_models.quant_study_runner',str(study_id)],
                     cwd=PACKAGE.parents[1],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)


def read_study_summary(project, deck, card_id, study_id):
    try:
        identity = UUID(study_id)
    except ValueError:
        raise TradingBoundaryError('Invalid Quant study ID.') from None
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        _require_forecast_card(cur, project, deck, card_id, write=False)
        cur.execute(f"""SELECT data_provenance,lifecycle_events,status,error_code,created_at,finished_at
            FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s""",
                    (project,deck,card_id,identity))
        row = cur.fetchone()
    if not row:
        attached,_=_attached_study(project)
        archived=archive_study(identity) if attached and attached.parent==DATA.parent else None
        if not archived:
            raise TradingBoundaryError('Study unavailable in this Quant Card.')
        row=dict(data_provenance=archived['design'],lifecycle_events=archived['receipts'],status='completed',
                 error_code=None,created_at=None,finished_at=None)
    design = row['data_provenance']
    variants = {c['id']:c['effective'] for c in design['candidates']}
    reviews = study_comparisons(design,row['lifecycle_events'])
    solutions = []
    for event in row['lifecycle_events']:
        genome = event.get('genome', {})
        solutions.append(dict(id=event['id'],status=event['status'],phase=event.get('phase'),
            metrics=event.get('metrics'),policy=event.get('effective',variants.get(event['id'])),
            strategy=genome.get('strategy',next((c['strategy'] for c in design['candidates']
                if c['id']==event['id'] and 'strategy' in c),design['strategy'])),reused=event.get('reused',False),
            failure=event.get('reason'),eligibility=reviews[event['id']],
            saved=event['id'] in design.get('savedSolutions',{})))
    return dict(id=study_id,status=design.get('control',row['status']),definition=design['definition'],
                coverage=design.get('coverage'),evidenceReference=design['reference'],modelRoster=design['models'],
                solutions=solutions,impact=opportunity_impact(design,row['lifecycle_events'],reviews),
                submittedAt=row['created_at'].isoformat() if row['created_at'] else None,
                finishedAt=row['finished_at'].isoformat() if row['finished_at'] else None,
                timing=design.get('timing'),qualification='Historical research only',failure=row['error_code'])


def study_action(req, *, source_turn=None):
    started=monotonic()
    scope=(req.projectId,req.deckId,req.cardId)
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        card=_require_forecast_card(cur,*scope)
        if card['runtime_profile']!='quant-analyst' or not card['can_backtest']:
            raise TradingBoundaryError('A saved Quant Card with backtesting enabled is required.')
        attached,_=_attached_study(req.projectId)
        if not attached or attached.parent!=DATA.parent:
            raise TradingBoundaryError('No matching annual study is attached to this Project.')
        manifest=_read_report(DATA,'scope.json')
        if req.portfolio:
            if req.action!='plan' or req.definition is not None:
                raise TradingBoundaryError('Portfolio selection is available through plan only.')
            return portfolio_study_plan(req.portfolio,manifest,portfolio_receipts(cur,scope,req.portfolio))
        if req.action=='evidence':
            if not req.definition: raise TradingBoundaryError('A ticker, timeframe and study period are required.')
            return ticker_evidence(req.definition,manifest)
        if req.action=='catalog':
            cur.execute(f"""SELECT lifecycle_run_id AS id,data_provenance->'definition'->>'name' AS name,
                data_provenance->'definition' AS definition,COALESCE(data_provenance->>'control',status) AS status
                FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} ORDER BY created_at DESC""",scope)
            from app.python_models.indicator_bot_rules import TEMPLATES
            examples = _read_report(DATA, 'evolution/project-studies/bounded-demo.json') or {}
            studies = [row | {'referenceExample': str(row['id']) in examples.values()} for row in cur.fetchall()]
            bundle=completed_archive()
            if bundle:
                studies=[*archive_examples(bundle),*studies]
            return dict(studies=studies,annualName=manifest['title'],domains=DIMENSIONS,defaults=DEFAULTS,parameterStatus=PARAMETER_STATUS,
                        templates=[b for b in TEMPLATES if b in set(manifest['botRoster'])|set(DAILY_RULES)],
                        markets=manifest['symbols'],bots=list(dict.fromkeys([*manifest['botRoster'],*DAILY_RULES])),
                        sessions=manifest['scoredSessions'],metrics=METRICS|EXTRA,objectives=OBJECTIVES,
                        studiedDomains={**DIMENSIONS,**PROFIT16_DIMENSIONS} if bundle else None,
                        studiedProfile=studied_profile(bundle) if bundle else None,
                        botSessions={ticker: bot_sessions(market_sessions(ticker)) for ticker in manifest['symbols']})
        if req.action in ('stop','resume'):
            with db.transaction():
                cur.execute(f'SELECT data_provenance,status FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s FOR UPDATE',(*scope,req.studyId))
                row=cur.fetchone()
                if not row or row['status']!='running':
                    raise TradingBoundaryError('Choose a running or paused study.')
                previous=row['data_provenance'].get('control','running')
                if req.action=='resume' and previous!='paused': raise TradingBoundaryError('The study has not checkpointed a pause.')
                state='running' if req.action=='resume' else ('paused' if previous=='paused' else 'stopping')
                if state=='stopping':
                    cur.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,1)) AS idle',(str(req.studyId),))
                    if cur.fetchone()['idle']: state='paused'
                cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{control}',%s) WHERE lifecycle_run_id=%s",(Jsonb(state),req.studyId))
            if req.action=='resume':
                try:
                    launch(req.studyId)
                except OSError:
                    cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{control}','\"paused\"') WHERE lifecycle_run_id=%s",(req.studyId,))
                    raise TradingBoundaryError('Could not resume the study evaluator.') from None
            return dict(id=req.studyId,status=state)
        if req.action=='save_solution':
            with db.transaction():
                cur.execute(f'SELECT data_provenance,lifecycle_events FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s FOR UPDATE',(*scope,req.studyId))
                row=cur.fetchone()
                event=next((e for e in row['lifecycle_events'] if e['id']==req.solution and e['status']=='completed'),None) if row else None
                if not event: raise TradingBoundaryError('Select a completed solution from this Project study.')
                p=row['data_provenance']
                review=study_comparisons(p,row['lifecycle_events'])[req.solution]
                if not review['eligibleForValidation']:
                    raise TradingBoundaryError(review['reason'])
                config=event.get('genome') or next(c for c in p['candidates'] if c['id']==req.solution)|{'strategy':p['strategy']}
                saved=dict(study=str(req.studyId),receipt=req.solution,reference=p['reference'],configuration=config,
                           ticker=p['definition']['ticker'],models=p['models'],status='selected_for_validation',
                           qualification='insufficient_independent_evidence',executionEligible=False,
                           selection=review,definition=p['definition'],execution=p['strategy'],coverage=p.get('coverage'),
                           criteria={'rule':PROFIT_GATE,'independentEvidence':True,'limits':p['definition']['limits']})
                cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{savedSolutions}',%s) WHERE lifecycle_run_id=%s",
                            (Jsonb({**p.get('savedSolutions',{}),req.solution:saved}),req.studyId))
            return saved
        if req.action=='read':
            cur.execute(f"""SELECT lifecycle_run_id AS id,status,data_provenance AS design,lifecycle_events AS receipts,error_code
                FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s""",(*scope,req.studyId))
            row=cur.fetchone()
            if not row:
                row=archive_study(req.studyId)
            if not row: raise TradingBoundaryError('Study unavailable in this Quant Card.')
            d=row['design']['definition']
            row['eligibility']=study_comparisons(row['design'],row['receipts'])
            feasible=[r['metrics']|{'id':r['id']} for r in row['receipts']
                      if row['eligibility'][r['id']]['eligibleForValidation']]
            row['frontier']=frontier(feasible,d['objectives'])
            return row
        if req.definition is None: raise TradingBoundaryError('A study definition is required.')
        parent = req.definition.parentStudyId
        if parent and parent != 'annual-study':
            try:
                parent_id = UUID(parent)
            except ValueError:
                raise TradingBoundaryError('Choose a valid parent study.') from None
            if not archive_study(parent_id):
                cur.execute(f'SELECT 1 FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s',(*scope,parent_id))
                if not cur.fetchone():
                    raise TradingBoundaryError('Parent study unavailable in this Quant Card.')
        if req.action=='plan':
            cur.execute(f"""SELECT lifecycle_run_id,data_provenance->'definition' AS definition,
                data_provenance->'requestedDefinition' AS requested FROM ag_catalog.trading_lifecycle_runs
                WHERE {SCOPED} AND status='completed' AND data_provenance->'definition'->>'ticker'=%s
                AND data_provenance->'definition'->>'bot'=%s ORDER BY created_at DESC""",(*scope,req.definition.ticker,req.definition.bot))
            for existing in cur.fetchall():
                retained=StudyDefinition.model_validate(existing['requested'] or existing['definition'])
                if retained.model_dump(exclude={'name'})==req.definition.model_dump(exclude={'name'}):
                    return dict(existingStudyId=str(existing['lifecycle_run_id']),existingName=retained.name,method='saved')
        if req.action=='submit' and req.studyId:
            cur.execute(f'SELECT data_provenance,status FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s',(*scope,req.studyId))
            existing=cur.fetchone()
            if existing:
                recorded=existing['data_provenance']
                if StudyDefinition.model_validate(recorded.get('requestedDefinition',recorded['definition']))!=req.definition:
                    raise TradingBoundaryError('Submission ID already used for a different definition.')
                return dict(id=req.studyId,status=existing['status'],alreadySubmitted=True)
        p=plan(req.definition,manifest)
        reused=sum(bool(c.get('archiveReceipt')) or cached(cur,scope,c['id']) is not None for c in p['candidates'])
        preview=dict(requested=p['submitted'],distinct=len(p['candidates']),reused=reused,new=len(p['candidates'])-reused,
                     profitGate=p['profitGate'],baselineAdded=p.get('baselineAdded',False))
        if p['methodology']=='evolution':
            budget=p['definition']['budget']
            preview=dict(requested=budget,distinct=None,reused=None,new=None,budget=budget,method='evolution')
            if 'screenBars' in p:
                preview['initialBots']=len(set([p['definition']['bot'],*p['definition']['evolution']['baseBots']]))
        preview.update(coverage=p['coverage'], timing=replay_timing(p) if req.action=='plan' else None)
        if req.action=='plan': return preview
        if not req.studyId: raise TradingBoundaryError('Missing submission ID.')
        p['timing']={'planningSeconds':monotonic()-started}
        cur.execute("""INSERT INTO ag_catalog.trading_lifecycle_runs
            (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,mode,status,symbols,data_provenance,source_execution)
            VALUES (%s,%s,%s,%s,%s,%s,'workbench','running',%s,%s,%s) ON CONFLICT DO NOTHING RETURNING lifecycle_run_id""",
            (req.studyId,*scope,card['current_revision_id'],str(req.studyId),Jsonb([req.definition.ticker]),Jsonb(p),
             Jsonb(dict(runtime='workbench',ownerUserId=req.ownerUserId,**({'hermesTurn':source_turn} if source_turn else {})))))
        if cur.fetchone():
            try:
                launch(req.studyId)
            except OSError:
                cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',error_code='evaluator_launch_failed',finished_at=now() WHERE lifecycle_run_id=%s",(req.studyId,))
                raise TradingBoundaryError('Could not start the study evaluator.') from None
        else:
            cur.execute(f'SELECT data_provenance FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s',(*scope,req.studyId))
            prior=cur.fetchone()
            if not prior or any(prior['data_provenance'].get(k)!=v for k,v in p.items() if k!='timing'):
                raise TradingBoundaryError('Submission ID already used for a different study.')
        return dict(id=req.studyId,**preview)
