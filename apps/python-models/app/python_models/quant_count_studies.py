# Entity: Trading
# Relationship: Persists bounded Quant study definitions and their individual simulation receipts in the Project's workbench runs.

import hashlib
import itertools
import json
import os
import subprocess
import sys
from dataclasses import asdict
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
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
    'authorization': ['original', 'raw', 'adaptive'],
    'target': ['direction', 'multiply'],
    'exit': ['original', 'adaptive'],
    'kronos': ['K1', 'K2', 'K3'],
    'fit_window': [15, 30, 45],
    'half_life': [7.5, 15, 30],
}
EXTRA = {'net_return': 'Net account return', 'avg_commitment': 'Time-weighted committed principal ($)',
         'commitment_return': 'Net P&L / average committed principal', 'peak_funding': 'Peak net cash funding ($)'}
OBJECTIVES = {'net_return': 'max', 'avg_commitment': 'min', 'drawdown': 'min'}
SCOPED = """project_id=%s AND deck_id=%s AND card_id=%s AND mode='workbench'
            AND data_provenance->>'format'='quant.count-study.v1'"""


class StudyDefinition(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=100)
    ticker: str
    bot: str
    first: str
    last: str
    alternatives: dict[str, list[str | int | float]]
    budget: int = Field(ge=1, le=8)
    objectives: dict[str, Literal['max','min']] = Field(default_factory=lambda: OBJECTIVES.copy(), min_length=1)
    limits: dict[str, tuple[float | None, float | None]] = Field(default_factory=dict)


class StudyRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    projectId: str
    deckId: str
    cardId: str
    ownerUserId: str = Field(min_length=1)
    action: Literal['catalog','plan','submit','read']
    studyId: UUID | None = None
    definition: StudyDefinition | None = None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=300)
def file_digest(path, size, modified):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def evidence_version(ticker):
    # Hash the replay inputs, including executable study snapshots, model outputs and the as-of fitness evidence.
    inputs = [*DATA.glob('*.py'), *PACKAGE.glob('*.py'), DATA/'scope.json', DATA/'market'/f'{ticker}-daily.json',
              DATA/f'{ticker}-baseline.json', DATA/'research-evidence'/f'{ticker}.json.gz',
              *sorted((DATA/'forecasts').glob(f'{ticker}-*.jsonl'))]
    compact = DATA/'optimization'/'count-history'/f'{ticker}.json.gz'
    inputs.extend([compact] if compact.is_file() else [DATA/f'{ticker}-251-session-results.json', DATA/f'{ticker}-volatility-count-active-ledger.json'])
    refs = {}
    for p in inputs:
        stat = p.stat()
        refs[p.relative_to(PACKAGE.parents[3]).as_posix()] = file_digest(p, stat.st_size, stat.st_mtime_ns)
    return dict(files=refs, packages={name:version(name) for name in ('lumibot','pandas','numpy')})


def plan(definition, scope):
    d = definition
    if d.ticker not in scope['symbols'] or d.bot not in scope['botRoster']:
        raise TradingBoundaryError('Choose a saved market and base strategy.')
    sessions = scope['scoredSessions']
    if d.first not in sessions or d.last not in sessions or d.last < d.first:
        raise TradingBoundaryError('Choose completed sessions within the attached study.')
    metrics = METRICS | EXTRA
    if any(k not in metrics for k in (*d.objectives, *d.limits)) or 'peak_funding' in d.objectives:
        raise TradingBoundaryError('Choose supported objectives; peak funding is a constraint.')
    if any(lo is not None and hi is not None and lo > hi for lo,hi in d.limits.values()):
        raise TradingBoundaryError('A lower constraint exceeds its upper bound.')
    for k,values in d.alternatives.items():
        if k not in DIMENSIONS or not values or len(values)>len(DIMENSIONS[k]) or any(v not in DIMENSIONS[k] for v in values):
            raise TradingBoundaryError('Unsupported study alternative: '+k)
    base = _read_report(DATA,f'{d.ticker}-baseline.json')['bots'][d.bot+'/long']['base']
    execution = dict(bot=d.bot,engine=base['engine'],settings=base['settings'],side='long',timeframe='1Day',
                     startingCapital=scope['startingCapital'],feeBps=scope['feeBps'],slippagePerShare=scope['slippagePerShare'],
                     baseAllocationPercent=scope['cashSizingStudyAllocation']*100 if d.bot in scope['cashSizingStudyBots'] else None)
    provenance=evidence_version(d.ticker)
    reference=digest(provenance)
    candidates={}
    submitted=0
    for values in itertools.product(*d.alternatives.values()):
        submitted+=1
        policy=CountStudyPolicy(**dict(zip(d.alternatives,values)))
        effective=policy.effective(scope['models'],scope['volatilityModels'])
        key=digest([FORMAT,d.ticker,d.first,d.last,execution,effective,reference])
        candidates.setdefault(key,dict(id=key, policy={**asdict(policy),'omit':list(policy.omit)},effective=effective))
    if len(candidates)>d.budget:
        raise TradingBoundaryError(f'{len(candidates)} distinct evaluations exceed the budget of {d.budget}.')
    return dict(format=FORMAT,definition=d.model_dump(),locked=['base bot','strategy entry','strategy exit','risk','base investment'],
                strategy=execution, methodology='deterministic grid',seed=None,submitted=submitted,
                candidates=list(candidates.values()),evidence=provenance,reference=reference,
                models=dict(directional=scope['models'],volatility=scope['volatilityModels']))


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
    for event in study['receipts']:
        if event['status']!='completed': continue
        key=event['id']; config=choices[key]['effective']
        configurations[key]=config
        row={**event['metrics'],'id':key,'bot':d['bot']+'/long','mode':key}
        if any(row.get(k) is None or (lo is not None and row[k]<lo) or (hi is not None and row[k]>hi)
               for k,(lo,hi) in query.limits.items()): continue
        rows.append(row)
        if query.solution==key:
            detail=dict(simulation=row,configuration=config,strategy=p['strategy'],baseline=None,referenceModels=p['models'],
                        validation='Historical evaluation on the selected sessions. Independent qualification is outstanding.',
                        months=[dict(month=m,pnl=v,equity=next(x['equity'] for x in reversed(event['equity']) if x['session'].startswith(m)))
                                for m,v in event['months'].items()],
                        fills=[dict(order_id=f['orderId'],session=f['session'],side=f['side'],quantity=f['quantity'],price=f['price'],fee=f['tradeCost'])
                               for f in event['fills']],clock=event['clock'],effectiveId=key)
    return dict(period=[d['first'],d['last']],markets=[d['ticker']],bots=[d['bot']+'/long'],metrics=metrics,
                parameters=[],configurations=configurations,rows=rows,detail=detail,frontier=frontier(rows,query.objectives),
                generations=[],studyStatus=study['status'],expected=len(choices),settled=len(study['receipts']),
                reused=sum(bool(e.get('reused')) for e in study['receipts']),
                failures=[e.get('reason') for e in study['receipts'] if e['status']=='failed'],failure=study['error_code'])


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
                data_provenance->'definition' AS definition,status
                FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} ORDER BY created_at DESC""",scope)
            return dict(studies=cur.fetchall(),domains=DIMENSIONS,markets=manifest['symbols'],bots=manifest['botRoster'],
                        sessions=manifest['scoredSessions'],metrics=METRICS|EXTRA,objectives=OBJECTIVES)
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
        p=plan(req.definition,manifest)
        reused=sum(cached(cur,scope,c['id']) is not None for c in p['candidates'])
        preview=dict(requested=p['submitted'],distinct=len(p['candidates']),reused=reused,new=len(p['candidates'])-reused)
        if req.action=='plan': return preview
        if not req.studyId: raise TradingBoundaryError('Missing submission ID.')
        cur.execute("""INSERT INTO ag_catalog.trading_lifecycle_runs
            (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,mode,status,symbols,data_provenance,source_execution)
            VALUES (%s,%s,%s,%s,%s,%s,'workbench','running',%s,%s,%s) ON CONFLICT DO NOTHING RETURNING lifecycle_run_id""",
            (req.studyId,*scope,card['current_revision_id'],str(req.studyId),Jsonb([req.definition.ticker]),Jsonb(p),
             Jsonb(dict(runtime='workbench',ownerUserId=req.ownerUserId,**({'hermesTurn':source_turn} if source_turn else {})))))
        if cur.fetchone():
            try:
                subprocess.Popen([sys.executable,'-B','-m','app.python_models.quant_study_runner',str(req.studyId)],
                                 cwd=PACKAGE.parents[1],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            except OSError:
                cur.execute("UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',error_code='evaluator_launch_failed',finished_at=now() WHERE lifecycle_run_id=%s",(req.studyId,))
                raise TradingBoundaryError('Could not start the study evaluator.') from None
        else:
            cur.execute(f'SELECT data_provenance FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s',(*scope,req.studyId))
            prior=cur.fetchone()
            if not prior or prior['data_provenance']!=p: raise TradingBoundaryError('Submission ID already used for a different study.')
        return dict(id=req.studyId,**preview)
