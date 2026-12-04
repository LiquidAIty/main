# Entity: Trading
# Relationship: Runs and reads the explicitly budgeted volatility research arms through the existing Project study runner.

import argparse
import gzip
import json
import math
import sys
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid5

from app.python_models.postgres import connect_postgres
from app.python_models.quant_count_studies import StudyRequest, study_action


OUTPUT = Path(__file__).resolve().parent
FIRST, CALIBRATION, LAST = '2025-12-01', '2026-05-29', '2026-11-30'
BUDGET = 48
PROJECT = 'cc1deb71-d059-46b8-975d-e2473dacf132'
DECK = 'deck_builder'
QUANT = 'card_da2591b04e8e41e7'
SCREEN = [
    {},
    {'opening': True},
    {'exit': 'protective', 'weight': .5},
    {'exit': 'protective', 'weight': 1.},
    {'exit': 'trailing', 'weight': .5},
    {'exit': 'trailing', 'weight': 1.},
]


def write(name, value):
    path = OUTPUT/name
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value,indent=2,default=str,allow_nan=False)+'\n',encoding='utf-8')
    temp.replace(path)


def load(name):
    return json.loads((OUTPUT/name).read_bytes())


def identity(name):
    return uuid5(UUID(PROJECT), 'annual-volatility-sensitivity-v1/'+name)


def request(action, **payload):
    with connect_postgres() as db:
        owner=db.execute('SELECT owner_user_id FROM ag_catalog.projects WHERE id=%s',(PROJECT,)).fetchone()[0]
    return study_action(StudyRequest(projectId=PROJECT,deckId=DECK,cardId=QUANT,ownerUserId=str(owner),
                                     action=action,**payload))


def prepare(cases):
    selected=json.loads(Path(cases).read_bytes())
    order=list(dict.fromkeys((row['symbol'],row['bot']) for row in selected))
    if len(order)>5:
        raise ValueError('This declared study reserves six original-screen arms for each of five bot scopes.')
    manifest=dict(first=FIRST,last=LAST,calibrationThrough=CALIBRATION,budget=BUDGET,
                  screenArms=SCREEN,caseScopes=order,selectedPositions=selected,
                  sample='624 closed original-bot positions in the annual archive. One representative per ticker and entry date.',
                  selection='Within each sign rank after-fee position dollars. Choose the two positive original bot scopes with strongest isolated exit uplift on the predeclared fit period.',
                  restrictions='Daily long. Retrospective continuous annual replays. No inference, forecast fitting, or acquisition.',
                  funding='100000 USD per arm, flat starting holdings, original limits, 5 bps cost, zero configured slippage.',
                  priceVolatility='20 completed-candle mean true range divided by close. Median of prior 20 fractions as reference. Clip log2(reference / current) to [-1,1].',
                  forecastVolatility='Exact saved normalized weighted variance contraction/expansion Count. Positive means contraction.',
                  entry='Candle score v. Requested multiplier 2^v, then original risk, funding and quantity limits.',
                  exit='Original entries and protections. Extra stop distance is opening ATR distance times 2^(weight × v). For expansion the extra stop tightens. Trailing anchor uses completed closes and ratchets protectively.',
                  additions='Raw K3 positive immediate Count. Seven saved leads with their ordinary causal fitness and depreciation for sizing. Anchor is unadjusted planned principal, with actual invested and pending cash deducted.',
                  ablations='One fixed eligible setup. Up to five removals against the complete roster, selected from the prereplay accuracy and runtime audit.')
    if (OUTPUT/'manifest.json').exists() and load('manifest.json')!=json.loads(json.dumps(manifest)):
        raise ValueError('The declared experiment already has a different manifest.')
    write('manifest.json',manifest)
    print('Predeclared',order,'from',FIRST,'through',LAST,'fit through',CALIBRATION,flush=True)


def submit(tag, ticker, bot, arms, *, bot_only):
    name=f'Annual volatility {tag} · {ticker} · {bot}'
    identifier=identity(name)
    definition=dict(name=name,ticker=ticker,bot=bot,first=FIRST,last=LAST,
        alternatives={},volatilityArms=arms,budget=len(arms),periodMode='bot_only' if bot_only else 'saved_count',
        calibrationThrough=CALIBRATION)
    ledger=load('jobs.json') if (OUTPUT/'jobs.json').exists() else {}
    if name in ledger:
        print('Retained',name,ledger[name]['id'],flush=True)
        return
    preview=request('plan',definition=definition)
    new=preview.get('new',0)
    accuracy_count=len(load('accuracy-replays.json')['rows']) if (OUTPUT/'accuracy-replays.json').exists() else 0
    if sum(job['new'] for job in ledger.values())+new+accuracy_count>BUDGET:
        raise ValueError('The remaining replay budget is insufficient for this planned stage.')
    if preview.get('existingStudyId'):
        study=preview['existingStudyId']
    else:
        if preview['coverage']['newForecasts']!=0:
            raise ValueError('This experiment only accepts the saved forecast archive.')
        study=request('submit',studyId=identifier,definition=definition)['id']
    ledger[name]=dict(id=str(study),tag=tag,ticker=ticker,bot=bot,definition=definition,
                      new=new,reused=preview.get('reused',0),effective=preview.get('distinct'))
    write('jobs.json',ledger)
    print('Submitted or reopened',name,study,preview,flush=True)


def read():
    found={}
    for name,job in load('jobs.json').items():
        record=request('read',studyId=job['id'])
        plan=record['design']
        arms={candidate['id']:candidate['effective'] for candidate in plan['candidates']}
        rows=[]
        for event in record['receipts']:
            equity=event.get('equity',[])
            prefix=next((row['equity'] for row in reversed(equity) if row['session']<=CALIBRATION),None)
            final=equity[-1]['equity'] if equity else None
            initial=plan['strategy']['startingCapital']
            rows.append(dict(id=event['id'],settings=arms[event['id']],status=event['status'],reason=event.get('reason'),
                reused=event.get('reused'),metrics=event.get('metrics'),
                fitNet=prefix-initial if prefix is not None else None,
                laterNet=final-prefix if prefix is not None and final is not None else None,
                eligibility=record['eligibility'].get(event['id']),positions=event.get('positions'),
                opening=[step|{'row':decision['session'],'cutoff':decision['cutoff'],'orderId':decision.get('orderId')}
                         for decision in event.get('decisions',[]) if (step:=decision.get('volatilityOpening'))],
                exits=[{k:decision[k] for k in ('session','cutoff','volatilityExit','exitReason','protectiveFills','orderId','action')
                        if k in decision} for decision in event.get('decisions',[])
                       if any(k in decision for k in ('volatilityExit','protectiveFills','exitReason'))],
                addDecisions=[{k:decision[k] for k in ('session','cutoff','countSizing','quantity','baseInvestment','additionalInvestment',
                        'targetInvestment','currentInvestment','pendingInvestment','orderStatus','orderId') if k in decision}
                              for decision in event.get('decisions',[]) if 'countSizing' in decision],
                fills=event.get('fills'),pyramidProfit=event.get('pyramidProfit'),equity=equity,
                clock=event.get('clock'),orders=event.get('orders'),openPosition=event.get('openPosition'),
                training=event.get('training'),turnoverUsd=event.get('turnoverUsd')))
        print(job['tag'],job['ticker'],job['bot'],record['status'],
              [(row['status'],(row['metrics'] or {}).get('pnl'),row['reason']) for row in rows],flush=True)
        found[name]=job|dict(status=record['status'],rows=rows,timing=plan.get('timing'),failure=record.get('error_code'))
    write('results.json',found)
    return found


def settings_arm(row):
    values=row['settings']
    return dict(opening=values.get('volatility_opening',False),exit=values.get('volatility_exit_mode','original'),
                weight=values.get('volatility_exit_weight',0.),source=values.get('volatility_exit_source','candles'),
                disableNativeAdditions=values.get('disable_native_additions',False))


def select():
    ranked=[]
    for job in read().values():
        if job['tag']!='historical screen' or job['status']!='completed':
            continue
        rows=[row for row in job['rows'] if row['status']=='completed']
        base=next((row for row in rows if settings_arm(row)==settings_arm({'settings':{}})),None)
        exits=[row for row in rows if settings_arm(row)['exit']!='original' and settings_arm(row)['weight']>0]
        entry=next((row for row in rows if settings_arm(row)['opening']),None)
        if not base or base['metrics']['pnl']<=0 or not exits:
            continue
        best=max(exits,key=lambda r:(r['fitNet'],-settings_arm(r)['weight'],r['id']))
        setting=settings_arm(best)
        combine=bool(entry and entry['fitNet']>base['fitNet'] and best['fitNet']>base['fitNet'])
        ranked.append(dict(ticker=job['ticker'],bot=job['bot'],best=setting,fitUplift=best['fitNet']-base['fitNet'],
                           historicalStudy=job['id'],exitSolution=best['id'],combine=combine))
    ranked.sort(key=lambda row:(-row['fitUplift'],row['ticker'],row['bot']))
    finalists=ranked[:2]
    if (OUTPUT/'finalists.json').is_file() and load('finalists.json')!=finalists:
        raise ValueError('Finalists already frozen.')
    write('finalists.json',finalists)
    print('Frozen historical selections',finalists,flush=True)
    for row in finalists:
        if row['combine']:
            submit('combined fit check',row['ticker'],row['bot'],[row['best']|{'opening':True}],bot_only=True)


def transfer():
    reports=read()
    finalists=[]
    for row in load('finalists.json'):
        ticker,bot=row['ticker'],row['bot']
        chosen=row['best']
        previous=next(r for job in reports.values() if job['id']==row['historicalStudy'] for r in job['rows'] if r['id']==row['exitSolution'])
        combined=next((job for job in reports.values() if job['tag']=='combined fit check' and job['ticker']==ticker and job['bot']==bot),None)
        if combined and combined['status']=='running':
            raise ValueError('The predeclared combined fit check is still running.')
        if combined and combined['rows'] and combined['rows'][0]['status']=='completed' and combined['rows'][0]['fitNet']>previous['fitNet']:
            chosen=chosen|{'opening':True}
        # The native Turtle reference remains in the price-only screen. Both matched replacement arms disable its native adds.
        chosen=chosen|{'disableNativeAdditions':bot=='channel_20_10'}
        arms=[chosen,chosen|{'rawAdditions':True},chosen|{'source':'saved'},chosen|{'source':'saved','rawAdditions':True}]
        submit('matched Count and transfer',ticker,bot,arms,bot_only=False)
        finalists.append(row|{'matchedHistorical':chosen})
    write('matched-policies.json',finalists)


def matched_reference(reports):
    for frozen in load('matched-policies.json'):
        ticker,bot=frozen['ticker'],frozen['bot']
        study=next((job for job in reports.values() if job['tag']=='matched Count and transfer'
                    and job['ticker']==ticker and job['bot']==bot and job['status']=='completed'),None)
        if not study: continue
        candidate=next((row for row in study['rows'] if row['status']=='completed'
                        and row['settings'].get('authorization')=='raw'
                        and row['settings'].get('volatility_exit_source','candles')=='candles'
                        and row['eligibility']['baselineEligible']),None)
        if candidate:
            return ticker,bot,frozen['matchedHistorical'],candidate,study
    return None


def ablate(sets):
    chosen=matched_reference(read())
    if not chosen:
        print('No matched profitable Count-off finalist supports model removal.',flush=True)
        return
    ticker,bot,control,_,_=chosen
    arms=[control,control|{'rawAdditions':True}]+[control|{'rawAdditions':True,'omitModels':row['models']}
          for row in load(sets) if row['models']]
    submit('matched raw roster tests',ticker,bot,arms,bot_only=False)


def accuracy_replays():
    from app.python_models.quant_study_policy import compare_profit
    from app.python_models.quant_study_runner import receipt

    if (OUTPUT/'accuracy-replays.json').exists():
        print('Retained completed accuracy replays.',flush=True)
        return
    jobs=load('jobs.json')
    if sum(job['new'] for job in jobs.values())+2>BUDGET:
        raise ValueError('The two accuracy tests exceed the declared total replay budget.')
    chosen=matched_reference(load('results.json'))
    if not chosen:
        print('No matched profitable Count-off finalist supports accuracy rules.',flush=True)
        return
    sys.path.insert(0,str(OUTPUT.parent))
    import optimization_runs as evaluator

    ticker,bot,_,reference,study=chosen
    control=next(row for row in study['rows'] if row['id']==reference['eligibility']['baselineId'])
    audit=load('model-audit.json')
    if any(value for key,value in audit['checks'].items() if key.endswith('_mismatch')):
        raise ValueError('The audited forecasts and saved fit evidence disagree.')
    with gzip.open(OUTPUT/'accuracy-count-series.json.gz','rt',encoding='utf-8') as stream:
        gated=json.load(stream)[ticker]
    engine=evaluator.engine
    engine.ticker_setup(ticker,write_cache=False)
    cfg=evaluator.baseline_config(bot)
    policy=evaluator.Policy(**reference['settings'])
    raw=engine.scores(policy)
    if set(raw)!=set(gated):
        raise ValueError('The alternate Count series must cover the exact matched reference origins.')
    full=[abs(row['s']) for row in raw.values() if row['s'] is not None]
    output=[]
    for method,label in [('gate','50% gate, retain existing weights'),('skill','Weight only excess over 50%')]:
        series={at:row | {column:gated[at][method][column] for column in ('d','s','n')} for at,row in raw.items()}
        with patch.object(engine,'scores',return_value=series):
            row=evaluator.extended_result(cfg,policy,FIRST,LAST,starting_capital=100000,
                                          stage='accuracy-'+method,publish=False)
        identifier=evaluator.stable_id([reference['id'],method,'binary-R30-decay'])
        result=dict(id=identifier,status='completed',**receipt(row,engine.BARS))
        comparable=(result['clock']==control['clock']
                    and [r['session'] for r in result['equity']]==[r['session'] for r in control['equity']])
        if not comparable or any(row['thresholdTraining'].values()):
            raise ValueError('The accuracy replay changed dates, execution settings, or trained economic thresholds.')
        good=[abs(row['s']) for row in series.values() if row['s'] is not None]
        checks=dict(meanAbsoluteFullCountReference=math.fsum(full)/len(full),
                    meanAbsoluteFullCount=math.fsum(good)/len(good) if good else None,
                    filteredSignedVotes=sum(row[method]['filtered'] for row in gated.values()),
                    positiveImmediateOrigins=sum(r['d'] is not None and r['d']>0 for r in series.values()))
        result.update(method=method,label=label,referenceId=reference['id'],settings=reference['settings'],
                      eligibility=compare_profit(control,result,capital=100000,limits={},compatible=True),
                      countImpact=checks)
        close=next(r['equity'] for r in result['equity'] if r['session']==CALIBRATION)
        result.update(fitNet=close-100000,laterNet=result['equity'][-1]['equity']-close)
        output.append(result)
        print(label,ticker,bot,result['metrics'],flush=True)
    write('accuracy-replays.json',dict(ticker=ticker,bot=bot,rows=output))


def original_exit_control():
    chosen=matched_reference(load('results.json'))
    if not chosen:
        return
    ticker,bot,control,_,_=chosen
    original={key:control[key] for key in ('opening','disableNativeAdditions')}
    submit('original exits comparison',ticker,bot,[original,original|{'rawAdditions':True}],bot_only=False)


def top_roster_replay():
    from app.python_models.quant_study_policy import compare_profit
    from app.python_models.quant_study_runner import receipt

    if (OUTPUT/'top-roster-replay.json').exists():
        return
    jobs=load('jobs.json')
    spent=sum(job['new'] for job in jobs.values())+len(load('accuracy-replays.json')['rows'])
    if spent+1>BUDGET:
        raise ValueError('The final roster replay exceeds the declared budget.')
    ticker,bot,_,reference,study=matched_reference(load('results.json'))
    control=next(row for row in study['rows'] if row['id']==reference['eligibility']['baselineId'])
    rows=[r for r in load('model-audit.json')['rows'] if r['ticker']=='Pooled' and r['lead']==1
          and not r['target'].startswith('variance')]
    kept=[r['model'] for r in rows if r['binaryN']>=100 and r['binaryAccuracy']>max(.5,r['benchmark'])]
    omitted=sorted({r['model'] for r in rows}-set(kept))
    recipe=dict(kept=kept,omitted=omitted,decision='Retrospective selection from annual pooled next-candle binary hit rate strictly above both 50% and the matched always-up benchmark, with at least 100 comparable forecasts.')
    write('top-roster-plan.json',recipe)
    sys.path.insert(0,str(OUTPUT.parent))
    import optimization_runs as evaluator

    engine=evaluator.engine
    engine.ticker_setup(ticker,write_cache=False)
    cfg=evaluator.baseline_config(bot)
    policy=evaluator.Policy(**(reference['settings']|{'omit':tuple(omitted)}))
    record=evaluator.extended_result(cfg,policy,FIRST,LAST,starting_capital=100000,
                                     stage='top-roster',publish=False)
    result=dict(id=evaluator.stable_id([reference['id'],recipe]),status='completed',**receipt(record,engine.BARS))
    comparable=(result['clock']==control['clock']
                and [r['session'] for r in result['equity']]==[r['session'] for r in control['equity']])
    if not comparable or any(record['thresholdTraining'].values()):
        raise ValueError('The final roster replay changed the account dates or trained economic thresholds.')
    close=next(r['equity'] for r in result['equity'] if r['session']==CALIBRATION)
    result.update(label='Only models beating matched always-up',method='top-roster',referenceId=reference['id'],
                  settings=reference['settings']|{'omit':omitted},fitNet=close-100000,
                  laterNet=result['equity'][-1]['equity']-close,
                  eligibility=compare_profit(control,result,capital=100000,limits={},compatible=True))
    write('top-roster-replay.json',dict(ticker=ticker,bot=bot,rows=[result]))
    print('Kept',kept,'net P&L',result['metrics']['pnl'],'add fills',result['metrics']['pyramid_fills'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','screen','read','select','transfer','ablate','accuracy','original-exits','top-roster'])
    parser.add_argument('items',nargs='*')
    args=parser.parse_args()
    if args.action=='prepare': prepare(args.items[0])
    if args.action=='screen':
        for index in (int(value) for value in args.items):
            ticker,bot=load('manifest.json')['caseScopes'][index]
            submit('historical screen',ticker,bot,SCREEN,bot_only=True)
    if args.action=='read': read()
    if args.action=='select': select()
    if args.action=='transfer': transfer()
    if args.action=='ablate': ablate(args.items[0])
    if args.action=='accuracy': accuracy_replays()
    if args.action=='original-exits': original_exit_control()
    if args.action=='top-roster': top_roster_replay()
