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
from datetime import date
from functools import lru_cache
from importlib.metadata import version
from math import ceil, prod
from pathlib import Path
from statistics import median
from typing import Literal
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from app.python_models.postgres import connect_postgres
from app.python_models.quant_backtests import ANNUAL_STUDY, _attached_study, _read_report
from app.python_models.quant_optimization import METRICS, frontier
from app.python_models.quant_study_policy import CountStudyPolicy
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _require_forecast_card


FORMAT = 'quant.count-study.v1'
PACKAGE = Path(__file__).resolve().parent
DATA = PACKAGE.parents[3] / 'outputs' / 'forecast-workbench' / ANNUAL_STUDY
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
    'fixed': ['The saved forecast recipes, model-specific input histories, 25 directional and 3 volatility models.',
              'The seven generated Kronos leads and their distance depreciation. The Kronos policy selects how saved leads are used.',
              'No special latest-result share. Fitness normalizes the chosen observation weights once.',
              'Whole-bot studies retain the original entry signals, price exits, stops and base sizing.'],
    'researchOnly': ['Arbitrary model-specific weights, cross-period blend tuning and experimental volatility gates outside the listed policies.'],
    'requiresImplementation': ['Changing a model input or generated horizon requires matching forecast evidence.',
                               'Fixed study signals need executable parameter definitions before their internals can vary.'],
}
EXTRA = {'net_return': 'Net account return', 'avg_commitment': 'Time-weighted committed principal ($)',
         'commitment_return': 'Net P&L / average committed principal', 'peak_funding': 'Peak net cash funding ($)'}
EXTRA.update(peak_commitment='Peak committed principal ($)',turnover='Entry and add principal / starting capital',
             positive_months='Fraction of profitable months',median_trade='Median closed trade P&L ($)',compute_seconds='Evaluation time (s)')
OBJECTIVES = {'pnl': 'max', 'peak_commitment': 'min', 'drawdown': 'min'}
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
    validationStart: str
    baseBots: list[str] = Field(default_factory=list)
    entrySources: list[str] = Field(default_factory=list)
    exitSources: list[str] = Field(default_factory=list)
    entryLengths: list[int] = Field(default_factory=list)
    exitLengths: list[int] = Field(default_factory=list)
    allocations: list[float] = Field(default_factory=list)
    stopMultiples: list[float] = Field(default_factory=list)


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
    parentStudyId: str | None = Field(default=None, max_length=36)


class StudyRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    projectId: str
    deckId: str
    cardId: str
    ownerUserId: str = Field(min_length=1)
    action: Literal['catalog','plan','submit','read','stop','resume','save_solution']
    studyId: UUID | None = None
    solution: str | None = None
    definition: StudyDefinition | None = None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=300)
def file_digest(path, size, modified):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def evidence_version(ticker, *, bot_only=False):
    # Hash the replay inputs, including executable study snapshots, model outputs and the as-of fitness evidence.
    research_modules=('annual_replay.py','replay.py','baseline.py','volatility.py','candidates.py','research_evidence.py',
                      'policy_experiments.py','optimization_runs.py','evolve_frogtrader.py','annual_ablation.py',
                      '.adaptive-count-replay.py','.anniversary-finish.py','.clean-confidence-bot-check.py')
    local_modules=('workbench_bots.py','indicator_bot_rules.py','trading_backtest.py','trade_count.py','volatility_count.py',
                   'quant_study_runner.py','quant_study_policy.py','frogtrader_agreement.py','trading_trade_qualification.py',
                   'forecast_components.py')
    inputs = [*(DATA/m for m in research_modules), *(PACKAGE/m for m in local_modules), DATA/'scope.json',
              DATA/'market'/f'{ticker}-daily.json', DATA/f'{ticker}-baseline.json']
    if not bot_only:
        inputs.extend([DATA/'research-evidence'/f'{ticker}.json.gz', *sorted((DATA/'forecasts').glob(f'{ticker}-*.jsonl'))])
        compact = DATA/'optimization'/'count-history'/f'{ticker}.json.gz'
        inputs.extend([compact] if compact.is_file() else [DATA/f'{ticker}-251-session-results.json', DATA/f'{ticker}-volatility-count-active-ledger.json'])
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


def effective_policies(alternatives):
    # Visit selectors first so inactive dimensions produce one branch even in a large claimed grid.
    ordered = [(key, alternatives[key]) for key in DIMENSIONS if key in alternatives]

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

    return visit(0, CountStudyPolicy())


def plan(definition, scope):
    d = definition
    if d.ticker not in scope['symbols'] or d.bot not in scope['botRoster']:
        raise TradingBoundaryError('Choose a saved market and base strategy.')
    market_days = market_sessions(d.ticker)
    bot_only = d.periodMode == 'bot_only'
    if bot_only and (d.alternatives or d.evolution):
        raise TradingBoundaryError('Bot-only screening uses one original whole bot and no Count alternatives.')
    sessions = bot_sessions(market_days) if bot_only else scope['scoredSessions']
    if d.first not in sessions or d.last not in sessions or d.last < d.first:
        raise TradingBoundaryError('Choose completed sessions within the selected evidence coverage.')
    metrics = METRICS | EXTRA
    if any(k not in metrics for k in (*d.objectives, *d.limits)) or 'peak_funding' in d.objectives:
        raise TradingBoundaryError('Choose supported objectives; peak funding is a constraint.')
    if any(lo is not None and hi is not None and lo > hi for lo,hi in d.limits.values()):
        raise TradingBoundaryError('A lower constraint exceeds its upper bound.')
    for k,values in d.alternatives.items():
        if k not in DIMENSIONS or not values or len(values)>len(DIMENSIONS[k]) or any(
                isinstance(v, bool) or v not in DIMENSIONS[k] for v in values):
            raise TradingBoundaryError('Unsupported study alternative: '+k)
    base = _read_report(DATA,f'{d.ticker}-baseline.json')['bots'][d.bot+'/long']['base']
    execution = dict(bot=d.bot,engine=base['engine'],settings=base['settings'],side='long',timeframe='1Day',
                     startingCapital=scope['startingCapital'],feeBps=scope['feeBps'],slippagePerShare=scope['slippagePerShare'],
                     baseAllocationPercent=scope['cashSizingStudyAllocation']*100 if d.bot in scope['cashSizingStudyBots'] else None)
    provenance=evidence_version(d.ticker, bot_only=bot_only)
    reference=digest(provenance)
    coverage = dict(marketAvailable=[market_days[0], market_days[-1]],
                    forecastEvaluation=None if bot_only else [sessions[0], sessions[-1]],
                    evaluationSessions=sessions.index(d.last)-sessions.index(d.first)+1,
                    marketBarsBeforeStart=market_days.index(d.first), newForecasts=0)
    models = dict(directional=[] if bot_only else scope['models'], volatility=[] if bot_only else scope['volatilityModels'])
    if d.evolution:
        from app.python_models.indicator_bot_rules import TEMPLATES
        from psutil import Process
        e=d.evolution
        if e.validationStart not in sessions or not d.first<e.validationStart<=d.last:
            raise TradingBoundaryError('Validation must begin after the first training session.')
        if e.tournament>e.population or e.population>d.budget or d.budget<e.population+1 or e.cores>len(Process().cpu_affinity()):
            raise TradingBoundaryError('Check the population, tournament, available cores and validation budget.')
        if (e.entrySources or e.exitSources or e.entryLengths or e.exitLengths) and d.bot not in TEMPLATES:
            raise TradingBoundaryError('The selected base strategy has no verified component template.')
        if any(k not in TEMPLATES or k not in scope['botRoster'] for k in e.entrySources+e.exitSources):
            raise TradingBoundaryError('Unknown or incompatible component source.')
        if any(b not in scope['botRoster'] for b in e.baseBots): raise TradingBoundaryError('Unknown original bot alternative.')
        if any(not 2<=n<=120 for n in e.entryLengths+e.exitLengths):
            raise TradingBoundaryError('Rule lengths must be inside the executable template bounds (2–120).')
        if any(not 0<n<=100 for n in e.allocations): raise TradingBoundaryError('Opening allocation must be a positive percentage at most 100.')
        if e.stopMultiples and d.bot not in {*TEMPLATES,'channel_20_10'}: raise TradingBoundaryError('No verified ATR stop parameter for this bot.')
        if any(not 0<n<=10 for n in e.stopMultiples): raise TradingBoundaryError('Check the ATR stop multiples (over zero, up to 10).')
        return dict(format=FORMAT,definition=d.model_dump(),locked=['side','timeframe']+([] if e.stopMultiples else ['risk'])+([] if e.allocations else ['base investment']),
                    strategy=execution,methodology='evolution',seed=e.seed,submitted=d.budget,candidates=[],
                    evidence=provenance,reference=reference,models=models,coverage=coverage)
    if d.budget>8:
        raise TradingBoundaryError('Use an evolutionary search for larger spaces. A targeted comparison accepts up to eight evaluations.')
    candidates={}
    submitted=prod(len(values) for values in d.alternatives.values())
    for policy in effective_policies(d.alternatives):
        effective=policy.effective(scope['models'],scope['volatilityModels'])
        key=digest([FORMAT,d.ticker,d.first,d.last,d.periodMode,execution,effective,reference])
        candidates.setdefault(key,dict(id=key, policy=asdict(policy)|{'omit':list(policy.omit)},effective=effective))
        if len(candidates)>d.budget:
            raise TradingBoundaryError('Distinct variations exceed the targeted budget. Narrow the grid or use evolution.')
    return dict(format=FORMAT,definition=d.model_dump(),locked=['base bot','strategy entry','strategy exit','risk','base investment'],
                strategy=execution, methodology='deterministic grid',seed=None,submitted=submitted,
                candidates=list(candidates.values()),evidence=provenance,reference=reference,models=models,coverage=coverage)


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
    configurations={}; rows=[]; detail=None
    choices={c['id']:c for c in p['candidates']}
    baseline = next((event['metrics'] | {'id':event['id']} for event in study['receipts']
                     if event['status']=='completed' and event['id'] in choices
                     and all(choices[event['id']]['policy'][k]=='original' for k in ('entry','authorization','exit'))),None)
    for event in study['receipts']:
        if event['status']!='completed': continue
        key=event['id']; config=event.get('effective') if event.get('genome') else choices[key]['effective']
        if event.get('genome'): config={**config,**event['genome']['genes'],'family':event['genome']['category']}
        configurations[key]=config
        if any(values and str(config.get(k,'unspecified')) not in values for k,values in query.parameters.items()): continue
        row={**event['metrics'],'id':key,'bot':(event.get('genome',{}).get('genes',{}).get('baseBot') or d['bot'])+'/long','mode':key}
        if any(row.get(k) is None or (lo is not None and row[k]<lo) or (hi is not None and row[k]>hi)
               for k,(lo,hi) in query.limits.items()): continue
        rows.append(row)
        if query.solution==key:
            validation = ('Completed with no committed investment.' if not row.get('peak_commitment')
                          else 'Historical evaluation on the selected sessions.')
            detail=dict(simulation=row,configuration=config,strategy=event.get('genome',{}).get('strategy',p['strategy']),
                        baseline=baseline if baseline and baseline['id']!=key else None,referenceModels=p['models'],
                        validation=validation+' Independent trading qualification is outstanding.',
                        months=[dict(month=m,pnl=v,equity=next(x['equity'] for x in reversed(event['equity']) if x['session'].startswith(m)))
                                for m,v in event['months'].items()],
                        fills=[dict(order_id=f['orderId'],session=f['session'],side=f['side'],quantity=f['quantity'],price=f['price'],fee=f['tradeCost'])
                               for f in event['fills']],clock=event['clock'],effectiveId=key)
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
    return dict(period=[first,last],markets=[d['ticker']],bots=[d['bot']+'/long'],metrics=metrics,
                parameters=list(d['alternatives'])+(['entrySource','exitSource','family'] if d.get('evolution') else []),
                configurations=configurations,rows=rows,detail=detail,frontier=frontier(rows,query.objectives),
                generations=search.get('generations',[]),search=search,studyStatus=p.get('control','running') if study['status']=='running' else study['status'],
                expected=d['budget'] if d.get('evolution') else len(choices),settled=len(study['receipts']),
                 reused=sum(bool(e.get('reused')) for e in study['receipts']),coverage=p.get('coverage'),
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
        cur.execute(f"""SELECT data_provenance,lifecycle_events,status,error_code
            FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s""",
                    (project,deck,card_id,identity))
        row = cur.fetchone()
    if not row:
        raise TradingBoundaryError('Study unavailable in this Quant Card.')
    design = row['data_provenance']
    variants = {c['id']:c['effective'] for c in design['candidates']}
    solutions = []
    for event in row['lifecycle_events']:
        genome = event.get('genome', {})
        solutions.append(dict(id=event['id'],status=event['status'],phase=event.get('phase'),
            metrics=event.get('metrics'),policy=event.get('effective',variants.get(event['id'])),
            strategy=genome.get('strategy',design['strategy']),reused=event.get('reused',False),
            failure=event.get('reason'),saved=event['id'] in design.get('savedSolutions',{})))
    return dict(id=study_id,status=design.get('control',row['status']),definition=design['definition'],
                coverage=design.get('coverage'),evidenceReference=design['reference'],modelRoster=design['models'],
                solutions=solutions,qualification='Historical research only',failure=row['error_code'])


def study_action(req, *, source_turn=None):
    scope=(req.projectId,req.deckId,req.cardId)
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        card=_require_forecast_card(cur,*scope)
        if card['runtime_profile']!='quant-analyst' or not card['can_backtest']:
            raise TradingBoundaryError('A saved Quant Card with backtesting enabled is required.')
        attached,_=_attached_study(req.projectId)
        if not attached or attached.parent!=DATA.parent:
            raise TradingBoundaryError('No matching annual study is attached to this Project.')
        manifest=_read_report(DATA,'scope.json')
        if req.action=='catalog':
            cur.execute(f"""SELECT lifecycle_run_id AS id,data_provenance->'definition'->>'name' AS name,
                data_provenance->'definition' AS definition,COALESCE(data_provenance->>'control',status) AS status
                FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} ORDER BY created_at DESC""",scope)
            from app.python_models.indicator_bot_rules import TEMPLATES
            examples = _read_report(DATA, 'evolution/project-studies/bounded-demo.json') or {}
            studies = [row | {'referenceExample': str(row['id']) in examples.values()} for row in cur.fetchall()]
            return dict(studies=studies,domains=DIMENSIONS,defaults=DEFAULTS,parameterStatus=PARAMETER_STATUS,
                        templates=[b for b in manifest['botRoster'] if b in TEMPLATES],
                        markets=manifest['symbols'],bots=manifest['botRoster'],
                        sessions=manifest['scoredSessions'],metrics=METRICS|EXTRA,objectives=OBJECTIVES,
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
                config=event.get('genome') or next(c for c in p['candidates'] if c['id']==req.solution)|{'strategy':p['strategy']}
                saved=dict(study=str(req.studyId),receipt=req.solution,reference=p['reference'],configuration=config,
                           ticker=p['definition']['ticker'],models=p['models'],status='research_candidate')
                cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=jsonb_set(data_provenance,'{savedSolutions}',%s) WHERE lifecycle_run_id=%s",
                            (Jsonb({**p.get('savedSolutions',{}),req.solution:saved}),req.studyId))
            return saved
        if req.action=='read':
            cur.execute(f"""SELECT lifecycle_run_id AS id,status,data_provenance AS design,lifecycle_events AS receipts,error_code
                FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s""",(*scope,req.studyId))
            row=cur.fetchone()
            if not row: raise TradingBoundaryError('Study unavailable in this Quant Card.')
            d=row['design']['definition']
            rows=[r['metrics']|{'id':r['id']} for r in row['receipts'] if r['status']=='completed']
            feasible=[r for r in rows if all(r.get(k) is not None and (lo is None or r[k]>=lo) and
                      (hi is None or r[k]<=hi) for k,(lo,hi) in d['limits'].items())]
            row['frontier']=frontier(feasible,d['objectives'])
            return row
        if req.definition is None: raise TradingBoundaryError('A study definition is required.')
        parent = req.definition.parentStudyId
        if parent and parent != 'annual-study':
            try:
                parent_id = UUID(parent)
            except ValueError:
                raise TradingBoundaryError('Choose a valid parent study.') from None
            cur.execute(f'SELECT 1 FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s',(*scope,parent_id))
            if not cur.fetchone():
                raise TradingBoundaryError('Parent study unavailable in this Quant Card.')
        if req.action=='plan':
            cur.execute(f"""SELECT lifecycle_run_id,data_provenance->'definition' AS definition FROM ag_catalog.trading_lifecycle_runs
                WHERE {SCOPED} AND status='completed' AND data_provenance->'definition'->>'ticker'=%s
                AND data_provenance->'definition'->>'bot'=%s ORDER BY created_at DESC""",(*scope,req.definition.ticker,req.definition.bot))
            for existing in cur.fetchall():
                retained=StudyDefinition.model_validate(existing['definition'])
                if retained.model_dump(exclude={'name'})==req.definition.model_dump(exclude={'name'}):
                    return dict(existingStudyId=str(existing['lifecycle_run_id']),existingName=retained.name,method='saved')
        if req.action=='submit' and req.studyId:
            cur.execute(f'SELECT data_provenance,status FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s',(*scope,req.studyId))
            existing=cur.fetchone()
            if existing:
                if StudyDefinition.model_validate(existing['data_provenance']['definition'])!=req.definition:
                    raise TradingBoundaryError('Submission ID already used for a different definition.')
                return dict(id=req.studyId,status=existing['status'],alreadySubmitted=True)
        p=plan(req.definition,manifest)
        reused=sum(cached(cur,scope,c['id']) is not None for c in p['candidates'])
        preview=dict(requested=p['submitted'],distinct=len(p['candidates']),reused=reused,new=len(p['candidates'])-reused)
        if p['methodology']=='evolution':
            preview=dict(requested=req.definition.budget,distinct=None,reused=None,new=None,
                         budget=req.definition.budget,method='evolution')
        preview.update(coverage=p['coverage'], timing=replay_timing(p) if req.action=='plan' else None)
        if req.action=='plan': return preview
        if not req.studyId: raise TradingBoundaryError('Missing submission ID.')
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
            if not prior or any(prior['data_provenance'].get(k)!=v for k,v in p.items()): raise TradingBoundaryError('Submission ID already used for a different study.')
        return dict(id=req.studyId,**preview)
