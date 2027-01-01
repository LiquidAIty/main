# Entity: Trading
# Relationship: Binds Quant campaigns to their original roster, dated market evidence and evaluator versions and persists individual receipts in Project workbench runs.
# Entity: Main Chat
# Relationship: Resolves scoped study names and evidence to named Project references and exposes the same evidence key in the chat catalog.

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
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
from app.python_models.chat_references import chat_reference
from app.python_models.quant_backtests import ANNUAL_STUDY, _attached_study, _read_report
from app.python_models.quant_optimization import METRICS, equity_curve, frontier, receipt_metrics
from app.python_models.quant_pine import SESSION_ENGINE
from app.python_models.daily_strategy_rules import DISABLED_DEFAULT_DAILY_BOTS
from app.python_models.indicator_bot_rules import (
    DAILY_RULES, OPTIMIZER_TEMPLATE_BOTS, TEMPLATES, parameter_contract,
    registered_daily_config, validate_parameterization,
)
from app.python_models.quant_study_policy import EXIT_COUNT_RULES, CountStudyPolicy, PROFIT_GATE, constraint_failures, opportunity_impact, original_policy, study_comparisons
from app.python_models.quant_study_archive import (
    DIMS as STUDIED_DIMENSIONS, OBJECTIVES, archive_hash, archive_study, completed_archive, display_parameters,
    examples as archive_examples, matching_archived_receipt, studied_profile,
)
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _require_forecast_card


FORMAT = 'quant.count-study.v1'
ALGORITHM_VERSION = 2
ALGORITHM_ID = 'archive-genetic-nsga2'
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
EXTRA = {'net_return': 'Net account return', 'avg_commitment': 'Average capital committed ($)',
         'commitment_return': 'Net P&L / average committed principal', 'peak_funding': 'Peak net cash funding ($)'}
EXTRA.update(peak_commitment='Maximum capital committed ($)',turnover='Entry and add principal / starting capital',
             peak_efficiency='Net P&L / peak committed principal',minimum_cash='Minimum cash after fills ($)',
             positive_months='Fraction of profitable months',median_trade='Median closed trade P&L ($)',compute_seconds='Evaluation time (s)',
             dollar_drawdown='Maximum closing-equity drawdown ($)',
             loss_adjusted_efficiency='Loss-adjusted capital efficiency',gross_losses='Gross losses ($)')
SCOPED = """project_id=%s AND deck_id=%s AND card_id=%s AND mode='workbench'
            AND data_provenance->>'format'='quant.count-study.v1'"""
PROJECT_READ_SCOPED = """project_id=%s AND deck_id=%s AND mode='workbench'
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
    parameterAlternatives: dict[str, list[int | float]] = Field(default_factory=dict, max_length=8)
    parameterValues: dict[str, int | float] = Field(default_factory=dict, max_length=8)
    algorithmVersion: Literal[1, 2] | None = None
    searchMethod: Literal['genetic', 'tpe'] = 'genetic'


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


class CountWindow(BaseModel):
    model_config = ConfigDict(extra='forbid')
    first: date
    last: date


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
    countWindow: CountWindow | None = None
    replayFrom: str | None = None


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
    extendBudget: int | None = Field(default=None,ge=1)
    extendGenerations: int | None = Field(default=None,ge=1)


class PortfolioReceiptReference(BaseModel):
    model_config=ConfigDict(extra='forbid')
    studyId: UUID
    solution: str = Field(min_length=1,max_length=128)


class PortfolioStudyPlan(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name: str = Field(default='Portfolio optimization',min_length=1,max_length=100)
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
    needed={str(selection.first),str(selection.last),cutoff}
    missing=sorted({row['ticker'] for row in receipts if not (needed<=set(row['forecastSessions'])
             if row.get('forecastReference') else row['ticker'] in scope['symbols'] and needed<=days)})
    return dict(method='portfolio evolution',startingCapital=100000,markets=markets,eligibleConstituents=len(receipts),
                trainingBudget=selection.trainingBudget,validationBudget=selection.validationBudget,
                generations=selection.generations,validationStart=cutoff,
                archivedForecastCoverageMissing=missing,submittable=not missing)


def portfolio_receipts(cur,scope,selection):
    from app.python_models.indicator_bot_rules import archived_daily_strategy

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
        strategy=event['genome']['strategy']
        if archived_daily_strategy(strategy['bot'],strategy.get('settings',{}).get('strategy')):
            raise TradingBoundaryError('Choose constituents that use active daily strategies.')
        if d.get('countProfile')!='profit16':
            raise TradingBoundaryError('Choose constituents evaluated with the active Profit 16 profile.')
        generations=study['plan'].get('search',{}).get('generations',[])
        trained=generations[-1]['train_end'] if generations else d['last']
        policy=event['genome']['policy']
        if (policy.get('authorization')!='raw' or policy.get('entry')!='original' or policy.get('exit')!='original'
                or policy.get('target') not in ('direction','agreement_double') or policy.get('volatility_opening')
                or policy.get('volatility_exit_mode','original')!='original' or policy.get('disable_native_additions')):
            raise TradingBoundaryError('Shared replay needs raw Count adds with original entries and exits.')
        candidates.append(dict(ticker=d['ticker'],receiptId=event['id'],sourceStudy=str(item.studyId),trainedThrough=trained,
                               config=strategy, policy=policy,phase='training',
                               metrics=event['metrics'],eligibility=reviews[item.solution]))
        if reference:=study['plan'].get('forecastInputReference'):
            candidates[-1].update(forecastReference=reference,forecastSessions=sorted({day['session'] for day in
                study['plan']['forecastMarket'][d['ticker']]['rows'] if d['first']<=day['session']<=d['last']}))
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
    if bot_only:
        from app.python_models.quant_pine import BRIDGE, PACKAGE as pine
        inputs.extend([BRIDGE,BRIDGE.with_suffix('.py'),PACKAGE/'option_signals.py'])
        inputs.extend(pine/name for name in ('package.json','pinewasm.js','pinewasm_bg.wasm') if (pine/name).is_file())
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


def study_interval(d):
    from re import fullmatch
    ticker=d.ticker.strip().upper()
    if not fullmatch(r'[A-Z][A-Z0-9.-]{0,14}',ticker):
        raise TradingBoundaryError('Enter a US equity or ETF symbol.')
    first,last=date.fromisoformat(d.first),date.fromisoformat(d.last)
    if last<first or (last-first).days>366:
        raise TradingBoundaryError('Choose a period of up to one year.')
    return ticker,first,last


def daily_bot_roster(scope, *, include_disabled=False):
    return [bot for bot in dict.fromkeys([*scope['botRoster'],*DAILY_RULES])
            if include_disabled or bot not in DISABLED_DEFAULT_DAILY_BOTS]


def optimizer_daily_roster(scope, *, include_disabled=False):
    return list(dict.fromkeys([*daily_bot_roster(scope, include_disabled=include_disabled), *OPTIMIZER_TEMPLATE_BOTS,'frogtrader']))


def _saved_strategy_rows(project, deck=None):
    from app.python_models.trading_strategy_definitions import saved_strategy_rows
    return saved_strategy_rows(project, deck)


def _candle_definitions(project, deck):
    return {row['bot_id']:row for row in _saved_strategy_rows(project,deck)
            if not (isinstance(row['rules'],dict) and row['rules'].get('kind')=='settings')
            and not any(row['rules'].get(key) for key in ('atrStop','pyramid','forecast'))}


def optimizer_roster(project, family='swing', deck=None):
    from app.python_models.trading_strategy_definitions import saved_contract
    attached,_=_attached_study(project)
    if not attached or attached.parent!=DATA.parent:
        return dict(status='unavailable',reason='No matching annual study attached to this Project.')
    if family in ('intraday','scalping','opening'):
        from app.python_models.native_intraday_rules import SCALP_RESEARCH_BOTS
        ids=[bot for bot in session_roster() if ('scalping' if bot in SCALP_RESEARCH_BOTS else
             'opening' if bot in SESSION_ORBS else 'intraday')==family]
        return dict(status='available',ids=ids,total=len(ids),timeframe='5Min',executionEngine=SESSION_ENGINE,
                    source='Quant Optimization',method='trading.backtest with study.definition and periodMode=bot_only')
    manifest=_read_report(DATA,'scope.json')
    ids=optimizer_daily_roster(manifest)
    from app.python_models.option_signals import UNDERLYING
    from app.python_models.quant_pine import ENGINE
    return dict(status='available',ids=ids,total=len(ids),timeframe='1Day',executionEngine=ENGINE,
                archived=[b for b in daily_bot_roster(manifest,include_disabled=True) if b not in ids],
                researchIds=[*daily_bot_roster(manifest,include_disabled=True),UNDERLYING],
                parameterContracts={bot: parameter_contract(bot) for bot in ids},
                parameterStudies={bot:TEMPLATES[bot].get('optimization') for bot in OPTIMIZER_TEMPLATE_BOTS},
                savedBots=[dict(botId=row['bot_id'], name=row['name'],
                                **({'baseBot':row['rules']['baseBot'], 'settings':row['rules']['settings']}
                                   if isinstance(row['rules'],dict) and row['rules'].get('kind')=='settings' else {}),
                                parameterContract=saved_contract(row))
                           for row in _saved_strategy_rows(project, deck)],
                source='Quant Optimization',method='trading.backtest with study.action plan or submit and study.originals')


class OriginalCampaign(BaseModel):
    model_config=ConfigDict(extra='forbid')
    tickers:list[str]=Field(min_length=1,max_length=100)
    first:date
    last:date
    campaignId:UUID|None=None
    continueRemaining:bool=Field(default=False,strict=True)


def _original_definition(ticker, first, last, roster, parent=None):
    # Generation zero evaluates every saved base once. No mutating generations or forecast continuation.
    return StudyDefinition(name=f'{ticker} · Original swing · {first} – {last}',ticker=ticker,
        first=str(first),last=str(last),timeframe='1Day',periodMode='bot_only',
        bot=roster[0],budget=len(roster),alternatives={},objectives={'pnl':'max','drawdown':'min'},
        parentStudyId=parent,evolution=EvolutionSettings(population=min(6,len(roster)-2),generations=1,
            crossover=0,mutation=0,cores=1,baseBots=roster[1:]))


def fixed_bot_selection(d,roster):
    """A single original generation with bot identity as the only variable."""
    e=d.get('evolution') or {}
    return (d.get('periodMode')=='bot_only' and d.get('timeframe')=='1Day'
            and e.get('generations')==1 and d.get('budget')==len(roster)+(2 if e.get('validationStart') else 0)
            and len(e.get('baseBots',[]))==len(roster)-1
            and {d.get('bot'),*e.get('baseBots',[])}==set(roster)
            and not any(d.get(k) for k in ('alternatives','volatilityArms','countWindow','replayFrom'))
            and not any(e.get(k) for k in ('entrySources','exitSources','entryLengths',
                                          'exitLengths','stopMultiples','allocations','rosterOmissions',
                                          'parameterAlternatives','parameterValues')))


def _matches_original(d,roster):
    return (fixed_bot_selection(d,roster) and not d['evolution'].get('validationStart')
            and d.get('objectives')=={'pnl':'max','drawdown':'min'})


def _original_campaign_rows(known, parent, tickers):
    roots = {row['campaign'] for row in known if str(row['id']) == row['campaign']}
    if parent:
        if parent not in roots:
            raise TradingBoundaryError('The campaign root must match this Project, roster, dates and objectives.')
    elif len(roots) == 1:
        parent = next(iter(roots))
    elif known:
        raise TradingBoundaryError('Choose an existing original-swing campaign root for these dates and roster.')
    members = [row for row in known if row['campaign'] == parent]
    other_tickers = {row['definition']['ticker'] for row in known if row['campaign'] != parent}
    member_tickers = {row['definition']['ticker'] for row in members}
    collisions = sorted((set(tickers) & other_tickers) - member_tickers)
    if collisions:
        raise TradingBoundaryError('Original-swing ticker already belongs to another campaign: ' + ', '.join(collisions))
    return parent, members


def original_campaign(project,deck,card,owner,turn,action,selection):
    """Use the existing project study rows, locks, receipts and evaluator. No background queue."""
    from uuid import NAMESPACE_URL,uuid5
    from app.python_models.quant_pine import ENGINE
    if action not in ('plan','submit'):
        raise TradingBoundaryError('An original campaign requires plan or submit.')
    request=OriginalCampaign.model_validate(selection)
    tickers=list(dict.fromkeys(t.strip().upper() for t in request.tickers))
    roster=optimizer_roster(project)
    if roster['status']!='available':
        raise TradingBoundaryError(roster['reason'])
    ids=[bot for bot in roster['ids'] if bot not in OPTIMIZER_TEMPLATE_BOTS]
    first,last=str(request.first),str(request.last)
    for t in tickers:
        study_interval(_original_definition(t,first,last,ids))
    scope=(project,deck,card)
    parent=str(request.campaignId) if request.campaignId else None
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        saved=_require_forecast_card(cur,*scope)
        if saved['runtime_profile']!='quant-analyst' or not saved['can_backtest']:
            raise TradingBoundaryError('A saved Quant Card with backtesting enabled is required.')
        # Serialize short admissions only, not the actual backtests. A second caller reopens the first receipt.
        cur.execute('SELECT pg_advisory_lock(hashtextextended(%s,2))',(digest([scope,first,last]),))
        cur.execute(f"""SELECT lifecycle_run_id AS id,data_provenance->'definition' AS definition,
            data_provenance->>'campaignId' AS campaign,COALESCE(data_provenance->>'control',status) AS state,
            jsonb_array_length(lifecycle_events) AS settled,
            (SELECT count(*) FROM jsonb_array_elements(lifecycle_events) e WHERE e->>'status'='completed') AS completed,
            error_code AS error FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED}
            AND data_provenance->'definition'->>'first'=%s AND data_provenance->'definition'->>'last'=%s
            AND data_provenance->'definition'->>'periodMode'='bot_only'
            AND data_provenance->>'executionEngine'=%s ORDER BY created_at DESC""",(*scope,first,last,ENGINE))
        known=[r for r in cur.fetchall() if _matches_original(r['definition'],ids)]
        parent,campaign_rows=_original_campaign_rows(known,parent,tickers)
        members=[]
        active=sum(r['state'] in ('running','stopping') for r in known)
        for ticker in tickers:
            row=next((r for r in campaign_rows if r['definition']['ticker']==ticker),None)
            if row and row['state']=='failed' and not row['settled']:
                # Retain the rejected batch for inspection. A fresh submission gets its own
                # deterministic identity and must never replace a partially settled member.
                members.append(dict(ticker=ticker,status='not_submitted',previousFailure=str(row['id']),reason=row['error']))
            elif row:
                members.append(dict(ticker=ticker,studyId=str(row['id']),campaignId=row['campaign'],
                                    status=row['state'],settled=row['settled'],completed=row['completed'],error=row['error']))
            else:
                members.append(dict(ticker=ticker,status='not_submitted'))
        for offset,item in enumerate(members):
            if item['status']!='not_submitted':continue
            if action=='submit' and active>=2:break
            d=_original_definition(item['ticker'],first,last,ids,parent)
            identity=uuid5(NAMESPACE_URL,digest([ENGINE,scope,first,last,d.ticker,ids,d.objectives]))
            if item.get('previousFailure'):
                identity=uuid5(identity,item['previousFailure'])
            req=StudyRequest(projectId=project,deckId=deck,cardId=card,ownerUserId=owner,
                             action=action,studyId=identity,definition=d)
            try:
                remaining=[r['ticker'] for r in members[offset+1:] if r['status']=='not_submitted']
                result=study_action(req,source_turn=turn,
                    remaining_originals=remaining if request.continueRemaining and action=='submit' else None)
            except TradingBoundaryError as exc:
                item.update(status='unavailable',reason=str(exc))
                continue
            if action=='submit':
                parent=parent or str(result['id'])
                item.update(status=result['status'],studyId=str(result['id']),campaignId=parent,
                            alreadySubmitted=result.get('alreadySubmitted',False))
            else:
                item.update(status='planned',coverage=result.get('coverage'))
            break
        return dict(campaignId=parent,action=action,first=first,last=last,strategyCount=len(ids),executionEngine=ENGINE,
                    continueRemaining=request.continueRemaining,
                    fixedSettings=True,objectives={'pnl':'max','drawdown':'min'},members=members,
                    blockedByCapacity=action=='submit' and active>=2,orders=False)


def suggested_daily_windows():
    from pandas import DateOffset, Timestamp
    from pandas_market_calendars import get_calendar

    now=Timestamp.now(tz='America/New_York')
    day=now.date() if now.hour>=20 else now.date()-timedelta(days=1)
    sessions=[stamp.date() for stamp in get_calendar('NYSE').valid_days(start_date=day-timedelta(days=375),end_date=day)]
    last=sessions[-1]
    annual=next(session for session in sessions if session>(Timestamp(last)-DateOffset(years=1)).date())
    recent=next(session for session in sessions if session>(Timestamp(last)-DateOffset(months=1)).date())
    return dict(candles=dict(first=annual.isoformat(),last=last.isoformat()), count=dict(first=recent.isoformat(),last=last.isoformat()))


def ticker_evidence(d,scope):
    import pandas_market_calendars as calendars

    ticker,first,last=study_interval(d)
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
    timing=None; suggested_budget=None
    suggested=suggested_daily_windows() if daily and ticker not in scope['symbols'] else None
    if daily and missing:
        audit=_read_report(DATA,'volatility-sensitivity/model-audit.json') or {}
        times={row['model']:row['secondsP50'] for row in audit.get('rows',[]) if row['ticker']=='Pooled'
               and row['lead']==1 and row['model'] in roster and row.get('secondsP50') is not None}
        needed=[model for model in roster if model_counts[model]<len(days)]
        if all(model in times for model in needed):
            timing=fsum((len(days)-model_counts[model])*times[model] for model in needed)
        if suggested:
            count_days=len(calendars.get_calendar('NYSE').valid_days(start_date=suggested['count']['first'],end_date=suggested['count']['last']))
            init=profile['policy'].get('fit_window',30)
            suggested_budget=dict(scored=count_days*len(roster), initialization=init*len(roster),extraKronos=6,
                seconds=(round((count_days+init)*fsum(times[model] for model in roster)+6*times['kronos-mini.ohlc'])
                         if all(model in times for model in roster) else None))
    bots=daily_bot_roster(scope)
    return dict(ticker=ticker,timeframe=d.timeframe,sessions=len(days),requiredForecasts=required,
                cachedForecasts=cached_count,missingForecasts=missing,forecastSeconds=timing,
                bots=bots,replayBudget=len(bots),screenAvailable=daily,countAvailable=count_available,
                message=message,profile=profile['key'],
                suggestedWindows=suggested,suggestedForecastBudget=suggested_budget,
                forecastModels=[dict(model=model,role='volatility' if model in profile['volatility'] else 'directional',
                                     compatibleSaved=model_counts[model],missing=len(days)-model_counts[model])
                                for model in roster] if daily else [])


def validate_evolution(d,sessions,available_bots,profile,templates=None):
    from app.python_models.indicator_bot_rules import TEMPLATES
    from psutil import Process
    e=d.evolution
    templates=templates or {}
    donors=set(TEMPLATES)|set(templates)|{'frogtrader'}
    if e.validationStart is not None and (e.validationStart not in sessions or not d.first<e.validationStart<=d.last):
        raise TradingBoundaryError('Validation must begin after the first training session.')
    if e.rosterOmissions and (not profile or not set(e.rosterOmissions)<=set(profile['directional']) or 'kronos-mini.ohlc' in e.rosterOmissions):
        raise TradingBoundaryError('Choose optional models from the studied directional roster; Kronos remains in both variants.')
    fixed_run=bool(e.parameterValues and not e.parameterAlternatives and d.budget==1 and e.generations==1)
    if not fixed_run and (e.tournament>e.population or e.population>d.budget or d.budget<e.population+2 or e.cores>len(Process().cpu_affinity())):
        raise TradingBoundaryError('Check the population, tournament, available cores and validation budget.')
    if e.searchMethod=='tpe' and (d.periodMode!='bot_only' or not e.parameterAlternatives or e.allocations or e.stopMultiples):
        raise TradingBoundaryError('Bayesian TPE searches declared parameter ranges in a candle-only study.')
    if (e.entrySources or e.exitSources or e.entryLengths or e.exitLengths) and d.bot not in donors:
        raise TradingBoundaryError('The selected base strategy has no verified component template.')
    if any(k not in donors or k not in available_bots for k in e.entrySources+e.exitSources):
        raise TradingBoundaryError('Unknown or incompatible component source.')
    if any(b not in available_bots for b in e.baseBots): raise TradingBoundaryError('Unknown original bot alternative.')
    if any(not 2<=n<=120 for n in e.entryLengths+e.exitLengths):
        raise TradingBoundaryError('Rule lengths must be inside the executable template bounds (2–120).')
    if any(not 0<n<=100 for n in e.allocations): raise TradingBoundaryError('Opening allocation must be a positive percentage at most 100.')
    if e.stopMultiples and d.bot != 'channel_20_10':
        raise TradingBoundaryError('ATR stop alternatives apply only to the Turtle engine.')
    if any(not 0<n<=10 for n in e.stopMultiples): raise TradingBoundaryError('Check the ATR stop multiples (over zero, up to 10).')
    if e.parameterAlternatives or e.parameterValues:
        reason=validate_parameterization(d.bot,e.parameterValues,e.parameterAlternatives,templates.get(d.bot))
        if reason: raise TradingBoundaryError(reason)
        if d.screenBots or e.baseBots or e.entrySources or e.exitSources or e.entryLengths or e.exitLengths:
            raise TradingBoundaryError(
                'Rule parameters cannot be combined with alternative base bots or donor rule groups.')
        if e.stopMultiples:
            raise TradingBoundaryError(
                'Use a fixed or searched stop parameter instead of ATR stop alternatives in one study.')


def retained_screen_survivors(parent, definition):
    """Pin the profitable training parents selected by a completed candle study."""
    source=parent['plan']
    prior=source['definition']
    if (source.get('methodology')!='evolution' or prior.get('periodMode')!='bot_only'
            or prior['ticker']!=definition.ticker or prior['timeframe']!=definition.timeframe
            or definition.countProfile!='profit16' or not definition.evolution):
        raise TradingBoundaryError('Use an evolutionary Profit 16 study on the same market and timeframe as the original swarm.')
    options=definition.evolution
    if any(getattr(options, field) for field in ('baseBots','entrySources','exitSources','entryLengths','exitLengths','allocations','stopMultiples','parameterAlternatives','parameterValues')):
        raise TradingBoundaryError('The inherited bot rules and allocation are pinned. Vary Count or forecast management in this study.')
    generations=source.get('search',{}).get('generations',[])
    if not generations:
        raise TradingBoundaryError('The original swarm has no completed training generation.')
    final=generations[-1]
    if options.validationStart and final['train_end']>=options.validationStart:
        raise TradingBoundaryError('The original bots already trained on part of the requested Count holdout.')
    reviews=study_comparisons(source,parent['receipts'])
    by_genome={event['genome']['id']:event for event in parent['receipts']
               if event.get('phase')=='training' and event['status']=='completed' and event.get('genome')
               and reviews[event['id']]['status']=='baseline_eligible' and not event.get('controlBaseline')}
    survivors={event['id']:{'strategy':event['genome']['strategy'],'baseBot':event['genome']['genes']['baseBot'],
                            'composed':event['genome']['category']=='composed'}
               for key in final['parents'] if (event:=by_genome.get(key)) is not None}
    if not survivors:
        raise TradingBoundaryError('The original swarm has no profitable training parents to advance.')
    minimum=2*len(survivors)+(2 if options.validationStart else 0)
    if definition.budget<minimum:
        raise TradingBoundaryError(f'Allow at least {minimum} evaluations for the inherited strategies, matched controls and holdout.')
    return survivors


def screen_plan(d,scope,templates=None,versions=None):
    from app.python_models.option_signals import UNDERLYING
    from app.python_models.quant_study_forecasts import daily_bars
    request=d.model_dump(mode='json')
    templates=templates or {}
    versions=versions or {}
    ticker,first,last=study_interval(d)
    d=d.model_copy(update={'ticker':ticker})
    if d.evolution and d.evolution.algorithmVersion is None:
        d=d.model_copy(update={'evolution':d.evolution.model_copy(
            update={'algorithmVersion':ALGORITHM_VERSION})})
    if d.evolution and d.evolution.searchMethod=='tpe':
        from importlib.util import find_spec
        if find_spec('optuna') is None:
            raise TradingBoundaryError('Bayesian TPE is unavailable because Optuna is not installed.')
        d=d.model_copy(update={'evolution':d.evolution.model_copy(update={
            'generations':d.budget, 'patience':0})})
    roster=[*optimizer_daily_roster(scope),*templates]
    if not d.evolution and UNDERLYING in [d.bot,*d.screenBots]:
        roster=[*roster,UNDERLYING]
    if d.evolution and not (d.evolution.baseBots or d.evolution.parameterAlternatives or d.evolution.parameterValues):
        options=d.evolution
        additional=[bot for bot in roster if bot!=d.bot]
        holdout=2 if options.validationStart else 0
        # Reserve the opening roster, the requested later generations and any holdout.
        minimum=len(additional)+1+(options.generations-1)*(options.offspring or options.population)+holdout
        budget=max(d.budget,minimum,options.population+2)
        d=d.model_copy(update={'budget':budget,'evolution':options.model_copy(update={'baseBots':additional})})
    bots=list(dict.fromkeys([d.bot,*d.screenBots,*(d.evolution.baseBots if d.evolution else []),*(d.evolution.entrySources+d.evolution.exitSources if d.evolution else [])]))
    # Explicit research selections can compare archived originals and the
    # Options Studio stock signal. Default campaigns still use the active roster.
    if d.evolution and fixed_bot_selection(d.model_dump(),bots):
        roster=[*daily_bot_roster(scope,include_disabled=True),UNDERLYING,'frogtrader',*templates]
    if (d.timeframe!='1Day' or not set(bots)<=set(roster) or len(bots)>d.budget
            or d.alternatives or d.volatilityArms):
        raise TradingBoundaryError('Select original daily strategies within the candle-screening budget.')
    known=d.ticker in scope['symbols']
    dated=_read_report(DATA.parent/'annual-research-queue',f'recent-{d.first}_to_{d.last}/market/{ticker}/market.json')
    if not dated and UNDERLYING in bots:
        for folder in sorted((DATA.parent/'annual-research-queue').glob('recent-*_to_*'),reverse=True):
            if folder.name[7:17]<=d.first and folder.name[-10:]>=d.last:
                source=_read_report(folder,f'market/{ticker}/market.json')
                if source:
                    dated=dict(source,rows=[b for b in source['rows'] if b['session']<=d.last])
                    break
    if dated:
        from pandas_market_calendars import get_calendar
        source=dated.get('provenance',{})
        bars=dated['rows']
        expected=[s.date().isoformat() for s in get_calendar('NYSE').valid_days(first,last)]
        days=[b['session'] for b in bars]
        if (source.get('symbol')!=ticker or source.get('feed')!=scope['feed'] or source.get('adjustment')!='raw'
                or days!=sorted(set(days)) or [day for day in days if day>=d.first]!=expected):
            raise TradingBoundaryError('Market snapshot does not match the symbol, feed, or completed sessions.')
    elif known:
        bars=_read_report(DATA,f'market/{d.ticker}-daily.json')['rows']
    elif (stored:=_read_report(DATA,f'market/{d.ticker}-daily-input.json')) and stored.get('provenance',{}).get('symbol')==d.ticker and stored['rows'][0]['session']<=d.first<=d.last<=stored['rows'][-1]['session']:
        bars=stored['rows']
    else:
        bars=daily_bars(d.ticker,first-timedelta(days=1000),last+timedelta(days=1),scope['feed'])
    if not bars:
        raise TradingBoundaryError(f'Completed candles are unavailable for {d.ticker}.')
    days=[b['session'] for b in bars]
    valid=bot_sessions(days)
    if d.first not in valid or d.last not in valid:
        raise TradingBoundaryError('The candle history must cover both selected sessions and the original indicator lookbacks.')
    if d.countWindow:
        start,end=map(str,(d.countWindow.first,d.countWindow.last))
        if not d.evolution or not {start,end}<=set(valid) or not d.first<=start<=end<=d.last:
            raise TradingBoundaryError('Automatic Count needs an evolutionary swarm and a Count window inside its completed candle dates.')
    if any(k not in METRICS|EXTRA for k in (*d.objectives,*d.limits)) or any(
            lo is not None and hi is not None and lo>hi for lo,hi in d.limits.values()):
        raise TradingBoundaryError('Unsupported candle-only objective or constraint.')
    if d.evolution:
        validate_evolution(d,valid,set(roster),None,templates)
        original_count=len(set([d.bot,*d.evolution.baseBots]))
        if d.budget<original_count+int(d.evolution.validationStart is not None):
            raise TradingBoundaryError('Set a budget that covers every original bot and any holdout evaluation.')
    source_ticker=d.ticker if known else scope['symbols'][0]
    saved=_read_report(DATA,f'{source_ticker}-baseline.json')['bots']
    candidates=[]
    provenance=evidence_version(source_ticker,bot_only=True)
    ref=digest([provenance,d.ticker,bars])
    for bot in bots:
        original=(dict(engine='custom_indicator',settings=dict(strategy=templates[bot])) if bot in templates else
                  dict(engine='frogtrader',settings={}) if bot=='frogtrader' else
                  dict(engine=UNDERLYING,settings={}) if bot==UNDERLYING else
                  registered_daily_config(bot) if bot in DAILY_RULES or bot in OPTIMIZER_TEMPLATE_BOTS else saved[bot+'/long']['base'])
        strategy=dict(bot=bot,engine=original['engine'],settings=original['settings'],side='long',timeframe='1Day',
                      startingCapital=scope['startingCapital'],feeBps=scope['feeBps'],slippagePerShare=scope['slippagePerShare'],
                      baseAllocationPercent=scope['cashSizingStudyAllocation']*100 if bot in scope['cashSizingStudyBots'] or bot==UNDERLYING else None)
        if bot in versions:
            strategy['strategyVersion']=versions[bot]
        candidates.append(dict(id=digest([FORMAT,strategy,d.first,d.last,ref]),strategy=strategy,label='Original bot',
                               policy=asdict(CountStudyPolicy()),effective=CountStudyPolicy().effective(),comparisonKey=bot))
    from app.python_models.quant_pine import ENGINE
    return dict(format=FORMAT,executionEngine=ENGINE,profitGate=PROFIT_GATE,definition=d.model_dump(mode='json'),requestedDefinition=request,strategy=candidates[0]['strategy'],
                strategyTemplates={bot:templates[bot] for bot in bots if bot in templates},
                strategyVersions={bot:versions[bot] for bot in bots if bot in versions},
                candidates=candidates,methodology='evolution' if d.evolution else 'deterministic grid',submitted=d.budget if d.evolution else len(bots),locked=['original strategy signals'] if not d.evolution else ['original forecast-free execution'],
                evidence=provenance,reference=ref,screenBars=bars,screenSource=source_ticker,marketFeed=scope['feed'],
                models=dict(directional=[],volatility=[]),coverage=dict(marketAvailable=[days[0],days[-1]],
                    forecastEvaluation=None,evaluationSessions=sum(d.first<=day<=d.last for day in days),
                    marketBarsBeforeStart=days.index(d.first),newForecasts=0))


SESSION_ORBS = ('bateman','saarva','ascendro','brusco','pderer','orb_reference','orb_reference_memory')
SESSION_PERIOD=('2025-12-15','2026-12-11')
SESSION_ROOT=DATA.parent/'annual-research-queue'/f'recent-{SESSION_PERIOD[0]}_to_{SESSION_PERIOD[1]}'


def session_coverage():
    return {row['ticker']:row for row in _read_report(SESSION_ROOT,'session-coverage.json') or []}


def session_roster():
    from app.python_models.native_intraday_rules import NATIVE_INTRADAY_BOTS, SESSION_RESEARCH_BOTS
    return [*NATIVE_INTRADAY_BOTS,*SESSION_RESEARCH_BOTS,*SESSION_ORBS]


def session_plan(d):
    from app.python_models.quant_pine import BRIDGE, PACKAGE as pine
    from app.python_models.native_intraday_rules import SCALP_RESEARCH_BOTS
    from importlib.metadata import version as package_version
    queue=DATA.parent/'annual-research-queue'
    market=SESSION_ROOT/'market'
    available=session_coverage()
    roster=session_roster()
    bots=[d.bot,*d.screenBots]
    if (d.ticker not in available or (d.first,d.last)!=SESSION_PERIOD or d.timeframe!='5Min'
            or d.periodMode!='bot_only' or d.evolution or d.countWindow or d.volatilityArms or d.alternatives
            or d.exitCountStudy or d.parentStudyId or d.replayFrom or d.calibrationThrough or d.limits
            or len(bots)!=len(set(bots)) or d.budget!=len(bots) or not set(bots)<=set(roster)):
        raise TradingBoundaryError('Choose fixed five-minute controls and the matched annual study period.')
    coverage=available[d.ticker]
    source=DATA.parent/'CountTrader-ORB-20261210'/'orb-source-comparison'
    files=[market/d.ticker/f for f in ('sessions-5min-sip.json.gz','market.json')]
    files.extend([BRIDGE,BRIDGE.with_suffix('.py'),pine/'package.json',pine/'pinewasm_bg.wasm',pine/'pinewasm.js'])
    files.extend([source/'annual_public_orbs.py',DATA/'liquidity-aware-count'/'orb_reference.py',
                  queue/'session_controls.py',queue/'session_inputs.py',PACKAGE/'native_intraday_rules.py',
                  PACKAGE/'trading_chart_context.py',PACKAGE/'count_harvest.py',PACKAGE/'quant_study_runner.py'])
    evidence=dict(lumibot=package_version('lumibot'),files={
        str(path.relative_to(PACKAGE.parents[3])):file_digest(path,path.stat().st_size,path.stat().st_mtime_ns)
        for path in files})
    ref=digest(evidence)
    candidates=[]
    for bot in bots:
        category='Scalping' if bot in SCALP_RESEARCH_BOTS else 'Opening range' if bot in SESSION_ORBS else 'Day trading'
        strategy=dict(bot=bot,engine=SESSION_ENGINE,startingCapital=100000.,feeBps=5.,slippagePerShare=0.,
            settings=dict(category=category,side='long',timeframe='5Min',marketMemory=bot=='orb_reference_memory',
                          sizing='source risk cap' if bot in SESSION_ORBS and bot not in ('brusco','pderer') else 'cash limited'))
        candidates.append(dict(id=digest([ref,strategy]),label='Original rules',strategy=strategy,comparisonKey=bot,
            policy=asdict(CountStudyPolicy()),effective={}))
    return dict(format=FORMAT,profitGate=PROFIT_GATE,definition=d.model_dump(mode='json'),
        strategy=candidates[0]['strategy'],candidates=candidates,methodology='session controls',
        executionEngine=SESSION_ENGINE,submitted=len(bots),locked=['original strategy signals'],
        evidence=evidence,reference=ref,marketFeed='sip',models=dict(directional=[],volatility=[]),
        coverage=dict(marketAvailable=[d.first,d.last],forecastEvaluation=None,marketBarsBeforeStart=None,
                      evaluationSessions=coverage['complete'],excludedSessions=coverage['sessions']-coverage['complete'],newForecasts=0))


def plan(definition, scope, *, parent=None, templates=None, versions=None):
    d = definition
    if d.periodMode=='bot_only' and d.timeframe=='5Min':
        return session_plan(d)
    if d.replayFrom and d.periodMode!='saved_count':
        raise TradingBoundaryError('A starting replay date applies to a Count comparison.')
    if d.periodMode=='bot_only' and (d.screenBots or d.evolution or d.bot in DAILY_RULES or d.bot in OPTIMIZER_TEMPLATE_BOTS or d.ticker not in scope['symbols']
            or (d.timeframe=='1Day' and not (d.volatilityArms or d.exitCountStudy or d.calibrationThrough or d.alternatives))):
        if not d.evolution and 'peak_funding' in d.objectives:
            raise TradingBoundaryError('Peak funding is a constraint.')
        return screen_plan(d,scope,templates,versions)
    if d.periodMode=='saved_count' and d.countProfile!='profit16':
        raise TradingBoundaryError('New Count studies use the active Profit 16 profile.')
    if d.countWindow:
        raise TradingBoundaryError('Configure a follow-up Count window on a candle-only swarm.')
    available_bots=set(optimizer_daily_roster(scope))-{'frogtrader'}
    new_evidence=(d.periodMode=='saved_count' and
                  (d.ticker not in scope['symbols'] or not {d.first,d.last}<=set(scope['scoredSessions'])))
    if d.bot not in available_bots or (new_evidence and not parent):
        raise TradingBoundaryError('Choose a compatible strategy and advance a completed candle swarm for a new market or period.')
    market_days = [bar['session'] for bar in parent['screenBars']] if new_evidence else market_sessions(d.ticker)
    bot_only = d.periodMode == 'bot_only'
    if d.timeframe!='1Day':
        raise TradingBoundaryError('The verified study evaluator supports daily candles.')
    bundle=completed_archive() if d.countProfile=='profit16' and not bot_only else None
    if d.countProfile=='profit16' and not bot_only and not bundle:
        raise TradingBoundaryError('The completed Profit 16 evidence is unavailable.')
    profile=studied_profile(bundle) if bundle else None
    if d.replayFrom:
        if (not profile or new_evidence or not d.evolution or d.evolution.validationStart or d.calibrationThrough
                or d.replayFrom!=scope['scoredSessions'][0] or d.first<=d.replayFrom
                or set(d.alternatives)-{'pyramid_strength','agreement_multiplier'}
                or any(getattr(d.evolution,key) for key in ('entrySources','exitSources','entryLengths','exitLengths','allocations','stopMultiples','rosterOmissions','parameterAlternatives','parameterValues'))):
            raise TradingBoundaryError('Continuous Profit 16 starts at the saved annual open and varies only pyramid sizing during the comparison period.')
    if profile and (d.volatilityArms or d.exitCountStudy):
        raise TradingBoundaryError('Choose the studied profile alternatives for a Profit 16 comparison.')
    domains={**DIMENSIONS,**PROFIT16_DIMENSIONS} if profile else DIMENSIONS
    if new_evidence:
        domains={key:domains[key] for key in ('opening_allocation','agreement_multiplier','pyramid_strength','kronos','fit_window','half_life')}
        if not profile or d.exitCountStudy or d.volatilityArms or d.calibrationThrough:
            raise TradingBoundaryError('The new-market study uses Profit 16 with original entry and exit rules.')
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
    sessions = bot_sessions(market_days) if bot_only or new_evidence else scope['scoredSessions']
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
    source_ticker=parent['screenSource'] if new_evidence else d.ticker
    base = (registered_daily_config(d.bot) if d.bot in DAILY_RULES or d.bot in OPTIMIZER_TEMPLATE_BOTS
            else _read_report(DATA,f'{source_ticker}-baseline.json')['bots'][d.bot+'/long']['base'])
    execution = dict(bot=d.bot,engine=base['engine'],settings=base['settings'],side='long',timeframe='1Day',
                     startingCapital=scope['startingCapital'],feeBps=scope['feeBps'],slippagePerShare=scope['slippagePerShare'],
                     baseAllocationPercent=scope['cashSizingStudyAllocation']*100 if d.bot in scope['cashSizingStudyBots'] else None,
                     startingHoldings=[])
    provenance=evidence_version(source_ticker,exit_count=bool(d.exitCountStudy),bot_only=bot_only or new_evidence)
    reference=digest(provenance)
    coverage = dict(marketAvailable=[market_days[0], market_days[-1]],
                    forecastEvaluation=None if bot_only else [sessions[0], sessions[-1]],
                    evaluationSessions=sessions.index(d.last)-sessions.index(d.first)+1,
                    marketBarsBeforeStart=market_days.index(d.first), newForecasts=0)
    if d.replayFrom:
        coverage.update(replayFrom=d.replayFrom,startingCondition='continuing_positions')
    models = dict(directional=[] if bot_only else scope['models'], volatility=[] if bot_only else scope['volatilityModels'])
    if profile:
        models=dict(directional=profile['directional'],volatility=profile['volatility'])
    fresh={}
    if new_evidence:
        init=max([profile['policy'].get('fit_window',30),*d.alternatives.get('fit_window',[])])
        additional_kronos=6 if any(value!='K1' for value in d.alternatives.get('kronos',[profile['policy']['kronos']])) else 0
        cutoff=market_days.index(d.first)
        if cutoff<=init+additional_kronos:
            raise TradingBoundaryError('The swarm needs more preceding daily candles to initialize Count fitness.')
        fit_first=market_days[cutoff-init]
        first_forecast=market_days[cutoff-init-additional_kronos]
        daily_models=sum(map(len,models.values()))
        coverage.update(forecastEvaluation=[d.first,d.last],fitnessInitialization=[fit_first,market_days[cutoff-1]],
                        scoredForecasts=coverage['evaluationSessions']*daily_models,initializationForecasts=init*daily_models,
                        kronosInitializationForecasts=additional_kronos,
                        newForecasts=(coverage['evaluationSessions']+init)*daily_models+additional_kronos)
        fresh=dict(forecastBars=parent['screenBars'],marketFeed=parent.get('marketFeed',scope['feed']),
                   screenSource=source_ticker,forecastFirst=first_forecast,fitnessFirst=fit_first)
        reference=digest([provenance,d.ticker,parent['screenBars'],profile['recipes'],first_forecast,fit_first])
    if d.evolution and d.evolution.algorithmVersion is None:
        d=d.model_copy(update={'evolution':d.evolution.model_copy(
            update={'algorithmVersion':ALGORITHM_VERSION})})
    if d.evolution:
        validate_evolution(d,sessions,available_bots,profile)
        e=d.evolution
        return dict(format=FORMAT,profitGate=PROFIT_GATE,definition=d.model_dump(),locked=['side','timeframe']+([] if e.stopMultiples else ['risk'])+([] if e.allocations else ['base investment']),
                    requestedDefinition=definition.model_dump(mode='json'),
                    strategy=execution,methodology='evolution',seed=e.seed,submitted=d.budget,candidates=[],
                    evidence=provenance,reference=reference,models=models,coverage=coverage,
                    **({'studiedProfile':profile} if profile else {}),**fresh)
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


def saved_view(study,query,*,frontier_only=False):
    from app.python_models.trading_backtest import _BOTS

    p=study['design']; d=p['definition']
    metrics=METRICS|EXTRA
    if any(k not in metrics for k in (*query.objectives,*query.limits)):
        raise TradingBoundaryError('Unknown saved study metric.')
    if any(lo is not None and hi is not None and lo>hi for lo,hi in query.limits.values()):
        raise TradingBoundaryError('A lower constraint exceeds its upper bound.')
    configurations={}; rows=[]; detail=None; parameter_columns=set()
    choices={c['id']:c for c in p['candidates']}
    # The Optimizer's feasible frontier uses measured metrics and constraints.
    # Validation eligibility and opportunity impact require complete accounts.
    reviews = {} if frontier_only else study_comparisons(p,study['receipts'])
    selected_baseline = reviews.get(query.solution, {}).get('baselineId')
    impact = opportunity_impact(p,study['receipts'],reviews, baseline_id=selected_baseline) if selected_baseline else {}
    baselines = {event['id']:event['metrics']|{'id':event['id']} for event in study['receipts'] if event['status']=='completed'}
    pilot=p.get('pilot') or {}
    pilot_ids={cell['receipt'] for cells in pilot.get('cells',{}).values() for cell in cells if cell['receipt']}
    pilot_only=query.pilotOnly and pilot.get('ticker')==d['ticker'] and bool(pilot_ids)
    def effective_dimensions(genome):
        genes={key:value for key,value in genome.get('genes',{}).items() if not key.startswith('param:')}
        parameters=dict(genome.get('parameters') or {})
        for key,value in genome.get('genes',{}).items():
            if key.startswith('param:') and key[6:] not in parameters:
                parameters[key[6:]]=value
        return genes,parameters
    def changed_dimensions(left,right):
        left_genes,left_parameters=effective_dimensions(left)
        right_genes,right_parameters=effective_dimensions(right)
        return (sum(left_genes.get(key)!=right_genes.get(key) for key in set(left_genes)|set(right_genes))+
                sum(left_parameters.get(key)!=right_parameters.get(key)
                    for key in set(left_parameters)|set(right_parameters)))
    for event in study['receipts']:
        if event['status']!='completed': continue
        key=event['id']; choice=choices.get(key,{})
        if query.detailOnly and key!=query.solution: continue
        if pilot_only and key not in pilot_ids: continue
        config=event.get('effective') if event.get('genome') else choice.get('display',choice.get('effective',{}))
        config=dict(config or {})
        if event.get('genome'):
            genome=event['genome']
            config={**config,**{k:v for k,v in genome['genes'].items() if not k.startswith('param:')},
                    'family':genome['category']}
            for parameter_key,value in genome['genes'].items():
                if parameter_key.startswith('param:') and value is not None:
                    config[parameter_key[6:]]=value
                    parameter_columns.add(parameter_key[6:])
            for parameter_key,value in (genome.get('parameters') or {}).items():
                config[parameter_key]=value
                parameter_columns.add(parameter_key)
        configurations[key]=config
        if any(values and str(config.get(k,'unspecified')) not in values for k,values in query.parameters.items()): continue
        bot=(event.get('genome',{}).get('genes',{}).get('baseBot') or choice.get('strategy',{}).get('bot') or d['bot'])+'/long'
        label=choice.get('label',key)
        if query.bot and (p.get('archivedDemo') or d.get('screenBots') or d.get('evolution')) and query.bot!=bot: continue
        bot_id=bot.removesuffix('/long')
        row={**receipt_metrics(event,p['strategy']['startingCapital']),'id':key,'ticker':d['ticker'],'bot':bot,'mode':label,
             'studyId':str(study['id']),
             'botLabel':'Bollinger RSI Reversion' if bot_id=='bollinger_rsi_reversion' else _BOTS.get(bot_id,{}).get('name',bot_id.replace('_',' ').title()),
             'original':original_policy(choice.get('policy') or (event.get('genome') or {}).get('policy') or {})}
        row['strategyFamily']=('Portfolio' if p.get('portfolio') else 'Evolved original'
            if row['original'] and event.get('genome',{}).get('category')=='composed' else 'Original bot'
            if row['original'] else 'Count-enhanced bot')
        if event.get('genome'):
            genes=event['genome']['genes']
            row['generation']=event['generation']+1 if event.get('phase')=='training' and isinstance(event.get('generation'),int) else None
            row['policyLabel']=('Original bot' if row['original'] else
                    f"Count · {genes.get('opening_allocation',1):g}× entry · {genes.get('agreement_multiplier',1):g}× target · {genes.get('kronos','')}"+
                (f" · {genes['pyramid_strength']:g}× adds" if 'pyramid_strength' in genes else '')+
                (' · reduced roster' if genes.get('forecastRoster')=='reduced' else ''))
            if p.get('portfolio'):
                row['policyLabel']=' · '.join(f"{member['ticker']} {member['weight']:.0%}" for member in event['genome']['members'])
        execution=event.get('executionPath') or {}
        if execution.get('accounting'):
            row['accounting']=execution['accounting']
            row['engineVersion']=execution.get('version')
            row['signalSource']=execution.get('signals')
        if 'openPosition' in event:
            row['openAtCutoff']=event['openPosition'] is not None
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
                        parameters=event.get('genome',{}).get('parameters',{}),
                        impact=impact.get(reviews[key]['baselineId']),
                        realizedPnl=event.get('realized'),openPnl=event.get('unrealized'),
                        months=[dict(month=m,pnl=v,equity=next(x['equity'] for x in reversed(event['equity']) if x['session'].startswith(m)))
                                for m,v in event['months'].items()],
                        fills=[dict(order_id=f['orderId'],session=f['session'],side=f['side'],quantity=f['quantity'],price=f['price'],fee=f['tradeCost'],
                                    **({'symbol':f['symbol'],'constituentId':f['constituentId']} if 'constituentId' in f else {}))
                               for f in event['fills']],clock=event['clock'],effectiveId=key)
            if p.get('portfolio'):
                detail.update(constituents=event['genome']['members'],underlyingReturnCorrelation=event['underlyingReturnCorrelation'])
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
            if event.get('genome') and not p.get('executionEngine'):
                from statistics import median
                neighbors=[r['metrics'] for r in study['receipts'] if r.get('phase')=='training' and r['status']=='completed'
                    and changed_dimensions(event['genome'],r['genome'])==1]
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
    eligible = [] if frontier_only else [row for row in rows if row['comparisonFilterPass'] and
                (reviews[row['id']]['eligibleForValidation'] or d.get('periodMode')=='bot_only'
                 and reviews[row['id']]['baselineEligible'] and not constraint_failures(row,d['limits']))]
    bots=list(dict.fromkeys(c['strategy']['bot']+'/long' for c in choices.values() if c.get('strategy'))) or [b+'/long' for b in dict.fromkeys([d['bot'],*(d.get('evolution') or {}).get('baseBots',[])])]
    if pilot_only:
        bots=[bot+'/long' for bot in pilot['cells']]
    market_studies=({s['definition']['ticker']:s['id'] for s in archive_examples(completed_archive())}
                    if p.get('archivedDemo') else study.get('marketStudies',{}))
    feasible=[row for row in rows if row['comparisonFilterPass'] and not constraint_failures(row,d['limits'])]
    contract_fields={field['key']:field['label'] for field in parameter_contract(d['bot'])['fields']}
    return dict(period=[first,last],markets=list(market_studies) or [d['ticker']],marketStudies=market_studies,bots=bots,metrics=metrics,
                accountBasis=('Shared account' if p.get('portfolio') else 'Carried positions' if d.get('replayFrom') else 'Separate cash accounts'),
                parameters=list(dict.fromkeys([
                    *(STUDIED_DIMENSIONS if p.get('archivedDemo') else d['alternatives']),
                    *(['entrySource','exitSource','family'] if d.get('evolution') else []),
                    *sorted(parameter_columns),
                ])),
                parameterLabels={key:contract_fields.get(key,key.replace('_',' '))
                                 for key in sorted(parameter_columns)},
                configurations=configurations,rows=rows,detail=detail,frontier=frontier(feasible,query.objectives),
                feasibleIds=[row['id'] for row in feasible],
                eligibility=reviews, eligibleIds=[row['id'] for row in eligible],
                outcomeCounts={status:sum(r['status']==status for r in study['receipts'])
                               for status in ('completed','excluded','failed')},
                generations=search.get('generations',[]),hasValidation=any(e.get('phase')=='validation' for e in study['receipts']),search=search,studyStatus=p.get('control','running') if study['status']=='running' else study['status'],
                elapsedSeconds=study.get('elapsed_seconds'),
                expected=d['budget'] if d.get('evolution') else len(choices),settled=len(study['receipts']),
                 reused=sum(bool(e.get('reused')) for e in study['receipts']),coverage=p.get('coverage'),
                 studiedProfile=p.get('studiedProfile'),pilot=p.get('pilot'),references=p.get('references'),
                 archivedDemo=p.get('archivedDemo',False),research=p.get('research'),
                failures=[e.get('reason') for e in study['receipts'] if e['status']=='failed'],failure=study['error_code'])


def launch(study_id):
    subprocess.Popen([sys.executable,'-B','-m','app.python_models.quant_study_runner',str(study_id)],
                     cwd=PACKAGE.parents[1],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)


def read_study_reference(project, deck, card_id, *, studyId=None, studyName=None, evidenceReference=None):
    """Resolve metadata only, without materializing any executions or starting a study."""
    if sum(value is not None for value in (studyId, studyName, evidenceReference)) != 1:
        raise TradingBoundaryError('Choose one saved study, exact name or evidence reference.')
    if studyId is not None:
        try:
            value = UUID(str(studyId))
        except ValueError:
            raise TradingBoundaryError('Invalid Quant study ID.') from None
        condition = 'lifecycle_run_id=%s'
    elif studyName is not None:
        condition, value = "data_provenance->'definition'->>'name'=%s", studyName
    else:
        condition, value = "data_provenance->>'reference'=%s", evidenceReference
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        _require_forecast_card(cur, project, deck, card_id, grant='trading.get_backtest')
        cur.execute(f"""SELECT lifecycle_run_id AS id, data_provenance->'definition'->>'name' AS name
            FROM ag_catalog.trading_lifecycle_runs WHERE {PROJECT_READ_SCOPED} AND {condition} LIMIT 2""",
            (project, deck, value))
        rows = cur.fetchall()
    if len(rows) != 1:
        return {'status': 'ambiguous' if rows else 'not_found'}
    ref = chat_reference('study', rows[0]['id'], rows[0]['name'])
    return {'status': 'resolved', 'chatReference': ref} if ref else {'status': 'unnamed'}


def read_study_summary(project, deck, card_id, study_id, *, solution=None, offset=0, limit=5):
    try:
        identity = UUID(study_id)
    except ValueError:
        raise TradingBoundaryError('Invalid Quant study ID.') from None
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        if solution:
            _require_forecast_card(cur,project,deck,card_id,grant='trading.get_backtest')
            if offset<0 or not 1<=limit<=40:
                raise TradingBoundaryError('Choose an exact saved Quant backtest and a valid fill page.')
            cur.execute(f"""SELECT data_provenance->'definition' AS definition,data_provenance->>'campaignId' AS campaign,
                data_provenance->>'executionEngine' AS engine,data_provenance->'candidates' AS candidates,
                data_provenance->'strategy' AS strategy,data_provenance->'coverage' AS coverage,
                data_provenance->>'marketFeed' AS feed,finished_at,
                data_provenance #>> '{{search,generations,-1,train_end}}' AS trained_through,
                (data_provenance->'search'->'frozen') ? (e->'genome'->>'id') AS frozen,
                e - ARRAY['decisions','equity','orders','months','positions','training'] AS event
                FROM ag_catalog.trading_lifecycle_runs CROSS JOIN LATERAL jsonb_array_elements(lifecycle_events) e
                WHERE {PROJECT_READ_SCOPED} AND lifecycle_run_id=%s AND e->>'id'=%s LIMIT 1""",
                (project,deck,identity,solution))
            row=cur.fetchone()
            if not row:
                raise TradingBoundaryError('No such result in the requested Project study.')
            event=row['event']
            definition=row['definition']
            config=next((c for c in row['candidates'] or [] if c['id']==solution),{})
            genome=event.get('genome') or {}
            metrics={k:v for k,v in (event.get('metrics') or {}).items() if isinstance(v,(int,float))}
            fills=event.get('fills') or []
            return dict(studyId=study_id,campaignId=row['campaign'],solution=solution,status=event['status'],
                chatReference=chat_reference('study', identity, definition.get('name')),
                reason=event.get('reason'),ticker=definition['ticker'],timeframe=definition.get('timeframe'),
                period=[definition['first'],definition['last']],phase=event.get('phase'),coverage=row['coverage'],
                evaluationClock=event.get('clock'),marketFeed=row.get('feed'),
                publishedAt=row['finished_at'].isoformat() if row.get('finished_at') else None,
                holdout=dict(validationStart=(definition.get('evolution') or {}).get('validationStart'),
                             trainedThrough=row.get('trained_through'),frozenMember=row.get('frozen'))
                        if event.get('phase')=='validation' else None,
                costAssumptions={key:(row.get('strategy') or {}).get(key) for key in ('feeBps','slippagePerShare')},
                engine=row['engine'],executionPath=event.get('executionPath'),metrics=metrics,
                strategy=genome.get('strategy') or config.get('strategy') or row['strategy'],
                policy=event.get('effective',config.get('effective')),parameters=genome.get('genes'),
                effectiveParameters=genome.get('parameters'),
                realizedPnl=event.get('realized'),unrealizedPnl=event.get('unrealized'),
                fillCount=len(fills),fills=fills[offset:offset+limit],
                nextOffset=offset+limit if offset+limit<len(fills) else None)
        _require_forecast_card(cur, project, deck, card_id, write=False, grant='trading.get_backtest')
        cur.execute(f"""SELECT data_provenance,lifecycle_events,status,error_code,created_at,finished_at
            FROM ag_catalog.trading_lifecycle_runs WHERE {PROJECT_READ_SCOPED} AND lifecycle_run_id=%s""",
                    (project,deck,identity))
        row = cur.fetchone()
    ref = chat_reference('study', identity, row['data_provenance']['definition'].get('name')) if row else None
    if not row:
        attached,_=_attached_study(project)
        archived=archive_study(identity) if attached and attached.parent==DATA.parent else None
        if not archived:
            raise TradingBoundaryError('Study unavailable in this Project.')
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
            startingState=event.get('startingState'),
            strategy=genome.get('strategy',next((c['strategy'] for c in design['candidates']
                if c['id']==event['id'] and 'strategy' in c),design['strategy'])),reused=event.get('reused',False),
            executionPath=event.get('executionPath'),failure=event.get('reason'),eligibility=reviews[event['id']],
            saved=event['id'] in design.get('savedSolutions',{})))
    return dict(id=study_id,status=design.get('control',row['status']),settled=len(solutions),
                chatReference=ref,
                expected=design['definition']['budget'] if design['definition'].get('evolution') else len(design['candidates']),
                definition=design['definition'],
                coverage=design.get('coverage'),evidenceReference=design['reference'],modelRoster=design['models'],
                campaignId=design.get('campaignId'),countContinuation=design.get('countContinuation'),
                forecastProgress=design.get('forecastProgress'),
                solutions=solutions,impact=opportunity_impact(design,row['lifecycle_events'],reviews),
                submittedAt=row['created_at'].isoformat() if row['created_at'] else None,
                finishedAt=row['finished_at'].isoformat() if row['finished_at'] else None,
                runtimeSeconds=round(((row['finished_at'] or datetime.now(row['created_at'].tzinfo))-row['created_at']).total_seconds(),3)
                if row['created_at'] else None,
                timing=design.get('timing'),qualification='Historical research only',failure=row['error_code'])


def submit_study(cur,req,scope,card,design,preview,symbols,source_turn,started):
    if not req.studyId:
        raise TradingBoundaryError('Missing submission ID.')
    design['timing']={'planningSeconds':monotonic()-started}
    cur.execute("""INSERT INTO ag_catalog.trading_lifecycle_runs
        (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,mode,status,symbols,data_provenance,source_execution)
        VALUES (%s,%s,%s,%s,%s,%s,'workbench','running',%s,%s,%s) ON CONFLICT DO NOTHING RETURNING lifecycle_run_id""",
        (req.studyId,*scope,card['current_revision_id'],str(req.studyId),Jsonb(symbols),Jsonb(design),
         Jsonb(dict(runtime='workbench',ownerUserId=req.ownerUserId,**({'hermesTurn':source_turn} if source_turn else {})))))
    if cur.fetchone():
        try:
            launch(req.studyId)
        except OSError:
            cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',error_code='evaluator_launch_failed',finished_at=now() WHERE lifecycle_run_id=%s",(req.studyId,))
            raise TradingBoundaryError('Could not start the study evaluator.') from None
    else:
        cur.execute(f'SELECT data_provenance,status FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s',(*scope,req.studyId))
        prior=cur.fetchone()
        if not prior or any(prior['data_provenance'].get(k)!=v for k,v in design.items() if k!='timing'):
            raise TradingBoundaryError('Submission ID already used for a different study.')
        return dict(id=req.studyId,status=prior['status'],alreadySubmitted=True)
    return dict(id=req.studyId,status='running',**preview)


def campaign_members(cur,scope,study):
    design=study['design']
    campaign=design.get('campaignId')
    if not campaign:
        return {}
    d=design['definition']
    cur.execute(f"""SELECT DISTINCT ON (data_provenance->'definition'->>'ticker') lifecycle_run_id,
        data_provenance->'definition'->>'ticker' AS ticker FROM ag_catalog.trading_lifecycle_runs
        WHERE {SCOPED} AND data_provenance->>'campaignId'=%s AND data_provenance->'definition'->>'periodMode'=%s
          AND (data_provenance ? 'portfolio')=%s
          AND data_provenance->'definition'->>'first'=%s AND data_provenance->'definition'->>'last'=%s
          AND (data_provenance->'definition'->>'replayFrom') IS NOT DISTINCT FROM %s
          AND (data_provenance->'definition'->'evolution'->>'validationStart') IS NOT DISTINCT FROM %s
          AND (data_provenance->'definition'->>'countProfile') IS NOT DISTINCT FROM %s
          AND data_provenance->'strategy'->'startingCapital'=%s
          AND coalesce(data_provenance->>'control','')<>'paused'
        ORDER BY data_provenance->'definition'->>'ticker',created_at DESC""",
        (*scope,campaign,d['periodMode'],bool(design.get('portfolio')),d['first'],d['last'],d.get('replayFrom'),
         (d.get('evolution') or {}).get('validationStart'),d.get('countProfile'),Jsonb(design['strategy']['startingCapital'])))
    return {**{row['ticker']:str(row['lifecycle_run_id']) for row in cur.fetchall()}, d['ticker']:str(study['id'])}


def annual_campaign_members(cur,scope,manifest):
    first,last=manifest['scoredSessions'][0],manifest['scoredSessions'][-1]
    cur.execute(f"""SELECT lifecycle_run_id AS id,data_provenance->>'campaignId' campaign,
        data_provenance->'definition'->>'ticker' ticker
        FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND status='completed'
        AND data_provenance ? 'campaignId' AND data_provenance->'definition'->>'periodMode'='bot_only'
        AND data_provenance->'definition'->>'timeframe'='1Day'
        AND data_provenance->'definition'->>'first'=%s AND data_provenance->'definition'->>'last'=%s
        AND data_provenance->'definition'->'evolution'->>'validationStart' IS NULL
        AND data_provenance->>'marketFeed'=%s AND data_provenance->'strategy'->'startingCapital'=%s
        AND data_provenance->'strategy'->'feeBps'=%s AND data_provenance->'strategy'->'slippagePerShare'=%s
        ORDER BY created_at DESC""",(*scope,first,last,manifest['feed'],Jsonb(manifest['startingCapital']),
                                      Jsonb(manifest['feeBps']),Jsonb(manifest['slippagePerShare'])))
    campaigns={}
    for row in cur.fetchall():
        if row['ticker'] in manifest['symbols']:
            campaigns.setdefault(row['campaign'],{}).setdefault(row['ticker'],str(row['id']))
    return max(campaigns.items(),key=lambda item:len(item[1]),default=(None,{}))


def extend_evolution(plan, receipts, budget, generations):
    d=plan['definition']; options=d.get('evolution')
    if (not options or plan.get('search',{}).get('holdout') is not None
            or any(row.get('phase')=='validation' for row in receipts)):
        raise TradingBoundaryError('Extend training before holdout evaluation, or derive a study with a new holdout.')
    previous=dict(budget=d['budget'],generations=options['generations'])
    budget=previous['budget'] if budget is None else budget
    generations=previous['generations'] if generations is None else generations
    if budget<previous['budget'] or generations<previous['generations'] or (budget,generations)==tuple(previous.values()):
        raise TradingBoundaryError('Increase the training budget or generation limit without reducing either.')
    plan.setdefault('requestedDefinition',json.loads(json.dumps(d)))
    d['budget']=budget; options['generations']=generations
    plan['submitted']=budget
    if portfolio:=plan.get('portfolio'):
        portfolio.setdefault('requestedSelection',dict(portfolio['selection']))
        portfolio['selection'].update(trainingBudget=budget-portfolio['selection']['validationBudget'],generations=generations)
    plan.setdefault('extensions',[]).append(previous)
    plan['continueThrough']=len(plan.get('search',{}).get('generations',[]))


def continue_ticker_into_count(cur, study_id, scope, plan):
    from psycopg import Error
    from uuid import NAMESPACE_URL, uuid5

    source=plan['definition']; window=source.get('countWindow')
    if not window:
        return
    cur.execute('SELECT source_execution FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s',(study_id,))
    requester=cur.fetchone()['source_execution']
    identity=uuid5(NAMESPACE_URL,digest([str(study_id),'profit16-count-window',window]))
    definition=StudyDefinition(name=f"{source['ticker']} · Profit 16",ticker=source['ticker'],bot=source['bot'],
        first=window['first'],last=window['last'],parentStudyId=str(study_id),budget=max(24,2*source['evolution']['population']),
        evolution=EvolutionSettings(),objectives=source['objectives'],limits=source['limits'],
        alternatives={'pyramid_strength':[1.,0.,.25,.5,.75,1.5,2.],'opening_allocation':[1.,.75,.5],
                      'agreement_multiplier':[2.,1.,1.5],'kronos':['K3','K1']})
    request=StudyRequest(projectId=str(scope[0]),deckId=scope[1],cardId=scope[2],ownerUserId=str(requester['ownerUserId']),
                         action='submit',studyId=identity,definition=definition)
    try:
        response=study_action(request,source_turn=requester.get('hermesTurn'))
        outcome=dict(id=str(response['id']),status=response.get('status','running'))
    except (TradingBoundaryError,ValueError,OSError,Error) as error:
        outcome=dict(status='unavailable',reason=str(error))
    cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{countContinuation}',%s) WHERE lifecycle_run_id=%s",
                (Jsonb(outcome),study_id))


def study_action(req, *, source_turn=None, remaining_originals=None, overview=False, campaign=None, frontier_only=False,
                 detail_receipt=''):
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
            if req.action not in ('plan','submit') or req.definition is not None:
                raise TradingBoundaryError('Supply a portfolio selection for plan or submit.')
            selection=req.portfolio.model_dump(mode='json')
            if req.action=='submit' and req.studyId:
                cur.execute(f'SELECT data_provenance,status FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s',(*scope,req.studyId))
                existing=cur.fetchone()
                if existing:
                    prior=existing['data_provenance'].get('portfolio',{})
                    if prior.get('requestedSelection',prior.get('selection'))!=selection:
                        raise TradingBoundaryError('Submission ID already used for a different study.')
                    return dict(id=req.studyId,status=existing['status'],alreadySubmitted=True)
            pinned=portfolio_receipts(cur,scope,req.portfolio)
            preview=portfolio_study_plan(req.portfolio,manifest,pinned)
            if req.action=='plan': return preview
            if not preview['submittable']:
                raise TradingBoundaryError('Portfolio forecast coverage is unavailable for: '+', '.join(preview['archivedForecastCoverageMissing']))
            markets=preview['markets']
            evidence={ticker:evidence_version(ticker) for ticker in sorted({row['ticker'] for row in pinned if not row.get('forecastReference')})}
            forecast_refs={row['sourceStudy']:row['forecastReference'] for row in pinned if row.get('forecastReference')}
            population=min(6,max(2,req.portfolio.trainingBudget//req.portfolio.generations))
            evolution=EvolutionSettings(population=population,generations=req.portfolio.generations,
                                        validationStart=selection['validationStart']).model_dump()
            definition=StudyDefinition(name=req.portfolio.name,ticker='PORTFOLIO',bot='portfolio',first=selection['first'],
                last=selection['last'],budget=req.portfolio.trainingBudget+req.portfolio.validationBudget,alternatives={},
                evolution=evolution).model_dump()
            profile=studied_profile(completed_archive())
            design=dict(format=FORMAT,methodology='evolution',definition=definition,candidates=[],coverage=preview,
                        strategy=dict(startingCapital=100000,bot='portfolio',feeBps=manifest['feeBps'],
                                      slippagePerShare=manifest['slippagePerShare']),
                        reference=digest([evidence,forecast_refs]),evidence=evidence,
                        models=dict(directional=profile['directional'],volatility=profile['volatility']),studiedProfile=profile,
                        portfolio=dict(selection=selection,pinned=pinned,forecastReferences=forecast_refs))
            return submit_study(cur,req,scope,card,design,preview,markets,source_turn,started)
        if req.action=='evidence':
            if not req.definition: raise TradingBoundaryError('A ticker, timeframe and study period are required.')
            return ticker_evidence(req.definition,manifest)
        if req.action=='catalog':
            cur.execute(f"""SELECT lifecycle_run_id AS id,data_provenance->'definition'->>'name' AS name,
                data_provenance->>'reference' AS "evidenceReference",
                data_provenance->>'campaignId' AS "campaignId",
                ARRAY(SELECT member->>'sourceStudy' FROM jsonb_array_elements(
                    coalesce(data_provenance->'portfolio'->'pinned','[]')) AS members(member)) AS "portfolioSources",
                data_provenance->'countContinuation' AS "countContinuation",
                data_provenance->'definition' AS definition,COALESCE(data_provenance->>'control',status) AS status
                FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} ORDER BY created_at DESC""",scope)
            from app.python_models.indicator_bot_rules import TEMPLATES
            examples = _read_report(DATA, 'evolution/project-studies/bounded-demo.json') or {}
            studies = [row | {'referenceExample': str(row['id']) in examples.values()} for row in cur.fetchall()]
            campaign,annual_studies=annual_campaign_members(cur,scope,manifest)
            sources={str(row['id']):row['campaignId'] for row in studies}
            for row in studies:
                portfolio_sources={sources.get(source) for source in row.pop('portfolioSources')}
                if len(portfolio_sources)==1 and not row['campaignId']:
                    row['campaignId']=next(iter(portfolio_sources))
            bundle=completed_archive()
            if bundle:
                studies=[*archive_examples(bundle),*studies]
            coverage=session_coverage()
            templates={key:row['rules'] for key,row in _candle_definitions(req.projectId,req.deckId).items()}
            optimizer_bots=[*optimizer_daily_roster(manifest),*templates]
            recent={}
            for symbol in coverage:
                snapshot=_read_report(SESSION_ROOT,f'market/{symbol}/market.json')
                if snapshot:
                    recent[symbol]=[b['session'] for b in snapshot['rows']
                                    if SESSION_PERIOD[0]<=b['session']<=SESSION_PERIOD[1]]
            return dict(studies=studies,annualName=manifest['title'],domains=DIMENSIONS,defaults=DEFAULTS,parameterStatus=PARAMETER_STATUS,
                        defaultCampaignId=campaign,annualStudies=annual_studies,
                        templates=[b for b in optimizer_bots if b in TEMPLATES or b in templates or b=='frogtrader'],
                        markets=manifest['symbols'],bots=optimizer_bots,
                        parameterContracts={bot: parameter_contract(bot,templates.get(bot)) for bot in optimizer_bots},
                        intraday=dict(bots=session_roster(),period=SESSION_PERIOD,coverage=coverage,engine=SESSION_ENGINE),
                        recentSessions=recent,
                        disabledBots=sorted(DISABLED_DEFAULT_DAILY_BOTS),
                        sessions=manifest['scoredSessions'],metrics=METRICS|EXTRA,objectives=OBJECTIVES,
                        studiedDomains={**DIMENSIONS,**PROFIT16_DIMENSIONS} if bundle else None,
                        studiedProfile=studied_profile(bundle) if bundle else None,
                        botSessions={ticker: bot_sessions(market_sessions(ticker)) for ticker in manifest['symbols']})
        if req.action in ('stop','resume'):
            extend=req.extendBudget is not None or req.extendGenerations is not None
            if extend and req.action!='resume':
                raise TradingBoundaryError('Use resume to extend a study.')
            with db.transaction():
                cur.execute(f'SELECT data_provenance,status,lifecycle_events FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s FOR UPDATE',(*scope,req.studyId))
                row=cur.fetchone()
                if not row or (row['status']!='running' and not (extend and row['status']=='completed')):
                    raise TradingBoundaryError('Choose a running or paused study.')
                previous=row['data_provenance'].get('control','running')
                if req.action=='resume' and previous!='paused' and row['status']!='completed':
                    raise TradingBoundaryError('The study has not checkpointed a pause.')
                state='running' if req.action=='resume' else ('paused' if previous=='paused' else 'stopping')
                if state=='stopping':
                    cur.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,1)) AS idle',(str(req.studyId),))
                    if cur.fetchone()['idle']: state='paused'
                if extend:
                    p=row['data_provenance']
                    extend_evolution(p,row['lifecycle_events'],req.extendBudget,req.extendGenerations)
                    cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET status='running',finished_at=NULL,data_provenance=%s WHERE lifecycle_run_id=%s",
                                (Jsonb(dict(p,control=state)),req.studyId))
                else:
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
            # A ranking needs the actual fills, equity, policies and positions for
            # reconciliation, but never the per-bar decision or order transcripts.
            # Keep the original event order and read the full record for chart detail.
            receipts = """(SELECT coalesce(json_agg(e - ARRAY['decisions','orders','months'] ORDER BY ord),'[]')
                FROM jsonb_array_elements(lifecycle_events) WITH ORDINALITY AS events(e,ord))""" if overview else 'lifecycle_events'
            if detail_receipt:
                receipts = """(SELECT coalesce(json_agg(CASE WHEN e->>'id'=%s OR
                    COALESCE(e->'genome'->>'category','') IN ('','original') THEN e - 'orders'
                    ELSE e - ARRAY['decisions','orders','months'] END ORDER BY ord),'[]')
                    FROM jsonb_array_elements(lifecycle_events) WITH ORDINALITY AS events(e,ord))"""
            if frontier_only:
                # A constraint may depend on ratios computed from the full path.
                # Never trim paths in that case, or for a requested derived objective.
                receipts = f"""CASE WHEN data_provenance->'definition'->'limits'='{{}}'::jsonb THEN
                    (SELECT coalesce(json_agg(e - ARRAY['decisions','orders','months','equity','positions','fills']
                         ORDER BY ord),'[]') FROM jsonb_array_elements(lifecycle_events) WITH ORDINALITY AS events(e,ord))
                    ELSE {receipts} END"""
            cur.execute(f"""SELECT lifecycle_run_id AS id,status,data_provenance AS design,{receipts} AS receipts,error_code,
                            EXTRACT(EPOCH FROM coalesce(finished_at,clock_timestamp())-created_at)::float AS elapsed_seconds
                FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s""",
                (*([detail_receipt] if detail_receipt else []),*scope,req.studyId))
            row=cur.fetchone()
            if not row:
                row=archive_study(req.studyId)
            if not row: raise TradingBoundaryError('Study unavailable in this Quant Card.')
            row['marketStudies']=campaign if campaign is not None else {} if detail_receipt else campaign_members(cur,scope,row)
            if overview:
                # saved_view applies the comparison policy and requested objectives once.
                return row
            d=row['design']['definition']
            row['eligibility']=study_comparisons(row['design'],row['receipts'])
            feasible=[r['metrics']|{'id':r['id']} for r in row['receipts']
                      if row['eligibility'][r['id']]['eligibleForValidation']]
            row['frontier']=frontier(feasible,d['objectives'])
            return row
        if req.definition is None: raise TradingBoundaryError('A study definition is required.')
        survivors=None; source=None
        parent = req.definition.parentStudyId
        if parent and parent != 'annual-study':
            try:
                parent_id = UUID(parent)
            except ValueError:
                raise TradingBoundaryError('Choose a valid parent study.') from None
            if not archive_study(parent_id):
                cur.execute(f'''SELECT status,data_provenance AS plan,lifecycle_events AS receipts
                    FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s''',(*scope,parent_id))
                source=cur.fetchone()
                if not source:
                    raise TradingBoundaryError('Parent study unavailable in this Quant Card.')
                if (source['plan']['definition'].get('periodMode')=='bot_only'
                        and req.definition.periodMode=='saved_count'):
                    if source['status']!='completed':
                        raise TradingBoundaryError('Finish the original swarm before advancing its training parents.')
                    survivors=retained_screen_survivors(source,req.definition)
        if req.action=='plan':
            from app.python_models.quant_pine import ENGINE
            cur.execute(f"""SELECT lifecycle_run_id,data_provenance->'definition' AS definition,
                data_provenance->>'executionEngine' AS engine,
                data_provenance->'requestedDefinition' AS requested FROM ag_catalog.trading_lifecycle_runs
                WHERE {SCOPED} AND status='completed' AND data_provenance->'definition'->>'ticker'=%s
                AND data_provenance->'definition'->>'bot'=%s ORDER BY created_at DESC""",(*scope,req.definition.ticker,req.definition.bot))
            for existing in cur.fetchall():
                expected_engine=SESSION_ENGINE if req.definition.timeframe=='5Min' else ENGINE
                if req.definition.periodMode=='bot_only' and existing.get('engine')!=expected_engine:
                    continue
                retained=StudyDefinition.model_validate(existing['requested'] or existing['definition'])
                saved_evolution=existing['definition'].get('evolution') or {}
                if (req.definition.periodMode=='bot_only' and req.definition.evolution and not req.definition.evolution.baseBots
                        and set([existing['definition']['bot'],*saved_evolution.get('baseBots',())])!=set(daily_bot_roster(manifest))):
                    continue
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
        definitions=_candle_definitions(req.projectId,req.deckId) if req.definition.periodMode=='bot_only' else {}
        p=plan(req.definition,manifest,parent=source['plan'] if survivors is not None else None,
               templates={key:row['rules'] for key,row in definitions.items()},
               versions={key:row.get('version',1) for key,row in definitions.items()})
        if survivors is not None:
            p['screenSurvivors']=survivors
        if p['methodology']=='evolution':
            budget=p['definition']['budget']
            preview=dict(requested=budget,distinct=None,reused=None,new=None,budget=budget,method='evolution')
            if 'screenBars' in p:
                original_roster=list(dict.fromkeys([p['definition']['bot'],*p['definition']['evolution']['baseBots']]))
                preview.update(initialBots=len(original_roster),initialBotRoster=original_roster)
            elif survivors is not None:
                preview['inheritedConfigurations']=len(survivors)
        elif p['methodology']=='session controls':
            preview=dict(requested=p['submitted'],distinct=p['submitted'],method=p['methodology'],
                         reused=0,new=p['submitted'])
        else:
            reused=sum(bool(c.get('archiveReceipt')) or cached(cur,scope,c['id']) is not None for c in p['candidates'])
            preview=dict(requested=p['submitted'],distinct=len(p['candidates']),reused=reused,new=len(p['candidates'])-reused,
                         profitGate=p['profitGate'],baselineAdded=p.get('baselineAdded',False))
        preview.update(coverage=p['coverage'],executionEngine=p.get('executionEngine'),
                       timing=replay_timing(p) if req.action=='plan' else None)
        if req.action=='plan': return preview
        if p['methodology']=='evolution' and req.studyId:
            p['campaignId']=(source['plan'].get('campaignId') or parent) if source else str(req.studyId)
        if remaining_originals:
            if not source_turn or not _matches_original(p['definition'],daily_bot_roster(manifest)):
                raise TradingBoundaryError('Only an authorized fixed Original campaign can continue across stocks.')
            p['remainingOriginals']=remaining_originals
        return submit_study(cur,req,scope,card,p,preview,[req.definition.ticker],source_turn,started)


def continue_originals(cur,study_id,scope,plan):
    """Follow this authorized finite stock list once, after the current member completes."""
    from psycopg import Error
    from app.python_models.quant_pine import ENGINE
    remaining=plan.get('remainingOriginals')
    if not remaining or plan.get('executionEngine')!=ENGINE:return
    cur.execute(f"""SELECT source_execution FROM ag_catalog.trading_lifecycle_runs
        WHERE lifecycle_run_id=%s AND {SCOPED} AND status='completed'""",(study_id,*scope))
    row=cur.fetchone()
    if not row:return
    user=row['source_execution']
    d=plan['definition']
    try:
        if not user.get('hermesTurn') or not _matches_original(d,optimizer_roster(str(scope[0]))['ids']):
            raise TradingBoundaryError('Original campaign authority or roster changed.')
        result=original_campaign(str(scope[0]),scope[1],scope[2],str(user['ownerUserId']),user['hermesTurn'],'submit',
            dict(first=d['first'],last=d['last'],campaignId=plan['campaignId'],tickers=remaining,continueRemaining=True))
        outcome=dict(members=result['members'],blockedByCapacity=result['blockedByCapacity'])
    except (TradingBoundaryError,KeyError,ValueError,OSError,Error) as error:
        outcome=dict(status='unavailable',reason=str(error)[:400])
    cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{originalContinuation}',%s)
                   WHERE lifecycle_run_id=%s""",(Jsonb(outcome),study_id))
