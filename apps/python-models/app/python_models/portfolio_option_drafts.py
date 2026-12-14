# Entity: Trading
# Relationship: Retains analysis-only option draft revisions as scoped Portfolio evidence and screens quoted structures through Quant's Pareto function.

from math import isclose
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_option_scenarios import ScenarioLeg, ScenarioDraft, option_scenarios
from app.python_models.count_condor import _standard, _terms

FORMAT='portfolio.option-draft.v1'


class DraftRevision(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    id:UUID|None=None
    expected:int=Field(ge=0)
    title:str=Field(min_length=1,max_length=100)
    template:str=Field(min_length=1,max_length=80)
    legs:list[dict]=Field(min_length=1,max_length=4)
    hedge:dict|None=None
    quoteRows:list[dict]=Field(min_length=1,max_length=5)
    expiry:str
    spot:float=Field(gt=0)
    fees:str
    rate:str
    dividend:str
    asOf:str
    iv:dict[str,str]
    shock:float=Field(ge=-50,le=50)
    basis:Literal['market','mid']
    forecastId:str|None=None


class Screen(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    families:list[Literal['credit-condor','broken-fly','count-condor']]=Field(min_length=1,max_length=3)
    budget:float=Field(gt=0,le=1e9)
    minInterest:int=Field(ge=0)
    maxLots:int=Field(ge=1,le=10)


def drafts(cursor,project,deck,symbol):
    cursor.execute("""SELECT data_provenance->'setup'->'optionDraft' AS draft FROM ag_catalog.trading_lifecycle_runs
        WHERE project_id=%s AND deck_id=%s AND mode='workbench' AND data_provenance->>'format'=%s
        AND symbols->>0=%s ORDER BY created_at DESC LIMIT 40""",(project,deck,FORMAT,symbol))
    return [row['draft'] for row in cursor.fetchall()]


def portfolio_index(project,deck,card):
    from app.python_models.trading_evidence import require_evidence_card
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        require_evidence_card(cur,project,deck,card,'trading.read_evidence')
        cur.execute("""SELECT DISTINCT ON (data_provenance #>> '{setup,optionDraft,id}')
            lifecycle_run_id::text AS "runId",symbols->>0 AS symbol,
            data_provenance #>> '{setup,optionDraft,title}' AS title,
            data_provenance #>> '{setup,optionDraft,expiry}' AS expiry,
            data_provenance #> '{setup,optionDraft,revision}' AS revision
            FROM ag_catalog.trading_lifecycle_runs WHERE project_id=%s AND deck_id=%s AND mode='workbench'
            AND data_provenance->>'format'=%s ORDER BY data_provenance #>> '{setup,optionDraft,id}',created_at DESC LIMIT 40""",
                    (project,deck,FORMAT))
        return cur.fetchall()


def save_draft(payload,valuation):
    from app.python_models.trading_evidence import require_evidence_card
    v=payload.saveDraft
    entries=[*payload.legs,*([payload.hedge] if payload.hedge else [])]
    if not payload.underlying or v.expiry!=payload.expiry or v.spot!=payload.spot or len(v.quoteRows)!=len(entries):
        raise TradingBoundaryError('Draft and priced contracts differ.')
    legs=[]
    for i,(row,leg) in enumerate(zip(v.quoteRows,entries,strict=True)):
        expiry=leg.expiry or v.expiry
        if not _standard(row,payload.underlying,expiry) or any(row.get(key)!=getattr(leg,key)
                for key in ('contract','right','strike','multiplier','style')):
            raise TradingBoundaryError('Verify the contract and its share deliverable before saving.')
        raw=v.iv.get(str(i))
        original=float(raw)/100 if raw and raw.strip() else row.get('impliedVolatility')
        vol=None if original is None else max(.001,original+v.shock/100)
        if (vol is None)!=(leg.volatility is None) or vol is not None and not isclose(vol,leg.volatility):
            raise TradingBoundaryError('IV and the displayed contract revision differ.')
        premium=(row['bid']+row['ask'])/2 if v.basis=='mid' else row['ask' if leg.side=='buy' else 'bid']
        if not isclose(leg.premium,premium):raise TradingBoundaryError('Premium does not match the selected basis.')
        legs.append(dict(contract=leg.contract,side=leg.side,right=leg.right,quantity=leg.quantity,strike=leg.strike,expiry=expiry))
    if len(set(r['contract'] for r in v.quoteRows))!=len(entries):
        raise TradingBoundaryError('Combine duplicate listed legs first.')
    if (v.asOf!=payload.asOf or v.forecastId!=payload.forecastId or float(v.fees)!=payload.feesPerContract
        or float(v.rate)/100!=payload.rate or float(v.dividend)/100!=payload.dividendYield):
        raise TradingBoundaryError('Valuation inputs changed before saving.')
    project,deck,card=payload.projectId,payload.deckId,payload.cardId
    identity=str(v.id or uuid4())
    revision=v.expected+1
    run_id=uuid5(NAMESPACE_URL,'|'.join([project,deck,FORMAT,identity,str(revision)]))
    record=v.model_dump(mode='json',exclude={'expected','hedge'})
    record.update(id=identity,runId=str(run_id),revision=revision,legs=legs[:len(payload.legs)])
    if payload.hedge:record['hedge']=legs[-1]
    with connect_postgres() as db,db.transaction(),db.cursor(row_factory=dict_row) as cur:
        caller=require_evidence_card(cur,project,deck,card,'trading.read_evidence')
        cur.execute('SELECT owner_user_id FROM ag_catalog.projects WHERE id=%s',(project,))
        owner=cur.fetchone()
        if not owner or not owner['owner_user_id']:raise TradingBoundaryError('Project owner unavailable.')
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,13))",(identity,))
        cur.execute("""SELECT data_provenance->'setup'->'optionDraft' AS draft FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND mode='workbench' AND data_provenance->>'format'=%s
            AND symbols->>0=%s AND data_provenance #>> '{setup,optionDraft,id}'=%s ORDER BY created_at DESC LIMIT 1""",
                    (project,deck,FORMAT,payload.underlying,identity))
        last=cur.fetchone()
        if bool(last)!=bool(v.id) or (last['draft']['revision'] if last else 0)!=v.expected:
            raise TradingBoundaryError('Reopen the latest revision before saving or duplicate this draft.')
        config=dict(format=FORMAT,expectedSlots=['option-draft'],setup=dict(optionDraft=record),symbol=payload.underlying)
        event=dict(slot='option-draft',status='complete',purpose='Analysis only',terms=payload.model_dump(
            mode='json',exclude={'screen','saveDraft'}),risk=valuation['combined'] or valuation['idea'])
        cur.execute("""INSERT INTO ag_catalog.trading_lifecycle_runs
            (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,mode,status,symbols,
             data_provenance,source_execution,lifecycle_events,snapshot,finished_at)
            VALUES (%s,%s,%s,%s,%s,%s,'workbench','completed',%s,%s,%s,%s,%s,now())""",
            (run_id,project,deck,card,caller['current_revision_id'],run_id,Jsonb([payload.underlying]),Jsonb(config),
             Jsonb(dict(runtime='workbench',ownerUserId=str(owner['owner_user_id']),purpose='Portfolio analysis only')),
             Jsonb([event]),Jsonb(dict(format=FORMAT,planId=identity,revision=revision))))
    return record


def screen_structures(payload,chain):
    from app.python_models.quant_optimization import frontier
    req=payload.screen
    rows=[c for c in chain['contracts'] if _standard(c,payload.underlying,payload.expiry)
          and (not req.minInterest or (c.get('openInterest') or 0)>=req.minInterest)]
    by_id={c['contract']:c for c in rows}
    book={(c['right'],c['strike']):c for c in rows}
    unique={}
    for family in req.families:
        ref=next((s for s in chain['strategies'] if s['id']==family and s['legs']),None)
        if not ref or not all(l['contract'] in by_id for l in ref['legs']):continue
        original=[by_id[l['contract']] for l in ref['legs']]
        base=[l['strike'] for l in original]
        increments=sorted(set(c['strike'] for c in rows))
        if len(increments)<3:continue
        step=min(y-x for x,y in zip(increments,increments[1:]))
        for shift in (-1,0,1):
            for left in (-1,0,1):
                for right in (-1,0,1):
                    strikes=[round(k+shift*step,6) for k in base]
                    strikes[0]=round(strikes[0]-left*step,6)
                    strikes[-1]=round(strikes[-1]+right*step,6)
                    if any(a>=b for a,b in zip(strikes,strikes[1:])):continue
                    if family=='broken-fly' and abs(strikes[0]+strikes[2]-2*strikes[1])<1e-7:continue
                    contracts=[book.get((c['right'],k)) for c,k in zip(original,strikes)]
                    if not all(contracts) or len({_terms(c) for c in contracts})!=1:continue
                    for lots in range(1,req.maxLots+1):
                        legs=[ScenarioLeg(**{**l,'strike':c['strike'],'contract':c['contract'],'quantity':lots*l['quantity']},
                            multiplier=c['multiplier'],premium=c['ask' if l['side']=='buy' else 'bid']) for c,l in zip(contracts,ref['legs'])]
                        draft=ScenarioDraft(projectId=payload.projectId,deckId=payload.deckId,cardId=payload.cardId,
                            legs=legs,expiry=payload.expiry,feesPerContract=payload.feesPerContract,spot=chain['underlyingPrice'])
                        valuation=option_scenarios(draft)
                        q=valuation['idea']
                        if q['maxLoss'] is None or q['maxProfit'] is None or q['maxLoss']>req.budget or q['maxProfit']<=0:continue
                        if 'condor' in family and not valuation.get('condor'):continue
                        identity='|'.join(f'{l.contract}:{l.quantity}:{l.side}' for l in legs)
                        unique[identity]=dict(id=identity,label=ref['label']+' × '+str(lots)+' · '+' / '.join(f'{k:g}' for k in strikes),
                            legs=[l.model_dump(include={'strike','side','right','contract','quantity'}) for l in legs],
                            spread=sum((c['ask']-c['bid'])*l.quantity*l.multiplier for c,l in zip(contracts,legs)),
                            expiry=payload.expiry,profit=q['maxProfit'],loss=q['maxLoss'],cost=q['entryCost'])
    front=frontier(list(unique.values()),{'profit':'max','loss':'min'})
    return dict(evaluated=len(unique),front=[unique[k] for k in front])
