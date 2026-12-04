# Entity: Trading
# Relationship: Prepares causal saved Exit Count calibration and submits the matched annual runs through Quant.

import argparse
import json
from math import ceil, fsum, isclose, isfinite
from uuid import UUID, uuid5

import numpy as np

from app.python_models.forecast_features import make_example
from app.python_models.quant_count_studies import EXIT_COUNT_EVIDENCE

import top_pyramid_cases as lab
from replay_study import DECK, PROJECT, QUANT, request


annual = lab.annual
a = lab.ablation
timestamp = annual.timestamp
OUT = EXIT_COUNT_EVIDENCE.parent
CALIBRATION_END = '2026-01-30'
PAIR = ('garch.variance', 'gjr.variance')
QUANTILE = 'chronos2.sequence'
REVERSAL = 'logistic.reversal'


def saved_forecasts(ticker, model, bars, origins):
    seen = set()
    with (lab.STUDY/'forecasts'/f'{ticker}-{model}.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            at = timestamp(row['studyIssue'])
            if at not in origins or row['status'] != 'complete':
                continue
            target = bars[origins[at]+1]
            settled = timestamp(target['availableAfter'])
            if (timestamp(row['cutoff']) != at or timestamp(row['targets'][0]) != timestamp(target['timestamp'])
                    or timestamp(row['targetAvailability'][0]) != settled
                    or not at <= timestamp(row['issuedAt']) < settled or at in seen):
                raise ValueError(f'Invalid saved forecast alignment: {ticker}/{model}/{at}')
            seen.add(at)
            yield at, target['session'], settled, row


def source(row, ticker, model):
    return dict(model=model, id=row.get('forecastId') or f"{ticker}/{model}/{row['studyIssue']}",
                origin=row['cutoff'], issuedAt=row['issuedAt'], target=row['targets'][0],
                availableAfter=row['targetAvailability'][0])


def market_evidence(ticker):
    bars = annual.replay.data[ticker]['rows']
    sessions = set(lab.SESSIONS)
    origins = {timestamp(row['availableAfter']): i for i,row in enumerate(bars[:-1])
               if bars[i+1]['session'] in sessions}
    evidence = {at.isoformat(): {} for at in origins}
    recipes = {}
    for at, _, _, row in saved_forecasts(ticker, QUANTILE, bars, origins):
        values = row['native']['detail']['nativeOutput']['quantiles']
        lower, upper = values['0.1'][0], values['0.9'][0]
        if not (isfinite(lower) and isfinite(upper) and 0 < lower <= upper):
            continue
        evidence[at.isoformat()]['quantile'] = dict(source(row,ticker,QUANTILE),lower=lower,upper=upper)
        recipes.setdefault(QUANTILE,row['modelRecipe'])

    dataset = {f'{ticker}/1Day': dict(rows=bars,slot=np.arange(len(bars)),
        available=np.array([timestamp(row['availableAfter']).timestamp() for row in bars]),
        **{name:np.array([row[name] for row in bars]) for name in ('open','high','low','close','volume')})}
    outcomes = []
    for at, day, settled, row in saved_forecasts(ticker, REVERSAL, bars, origins):
        i = origins[at]
        price, prior = bars[i]['close'], bars[i-8]['close']
        trend = int(price>prior)-int(price<prior)
        p = row['native']['value'][1]
        if not 0<=p<=1:
            continue
        evidence[at.isoformat()]['reversal'] = dict(source(row,ticker,REVERSAL),probability=p,trend=trend)
        recipes.setdefault(REVERSAL,row['modelRecipe'])
        if trend:
            example=make_example(dataset,ticker,'1Day',i,1)
            actual=example['targets']['reversal']
            outcomes.append(dict(date=day,settled=settled.isoformat(),probability=p,actual=actual))
    ledger=a.load(lab.STUDY/f'{ticker}-volatility-count-active-ledger.json')['rows']
    for cutoff, reading in ledger.items():
        at=timestamp(cutoff)
        if at not in origins:
            continue
        target=bars[origins[at]+1]
        if reading['target']!=target['session'] or timestamp(reading['asOf'])!=at:
            raise ValueError(f'Volatility ledger is not aligned: {ticker}/{cutoff}')
        terms=[]
        for model in PAIR:
            row=reading['models'].get(model,{})
            if (row.get('status')!='complete' or row.get('fit',{}).get('fitFactor') is None
                    or timestamp(row['plannedResolution'])!=timestamp(target['availableAfter'])):
                continue
            recipes.setdefault(model,row['modelRecipe'])
            terms.append(dict(model=model,id=row['forecastId'],origin=cutoff,target=target['session'],
                              availableAfter=row['plannedResolution'],variance=row['forecast'],
                              units=row['target'],condition=row['forecastRisk'],vote=row['forecastVote']))
        evidence[at.isoformat()]['volatility']=terms
    return evidence,outcomes,recipes


def threshold_metrics(rows, cutoff):
    positive=sum(row['actual'] for row in rows)
    negative=len(rows)-positive
    signals=[row for row in rows if cutoff is not None and row['probability']>=cutoff]
    tp=sum(row['actual'] for row in signals)
    return dict(resolved=len(rows),events=positive,signals=len(signals),
                precision=tp/len(signals) if signals else None,
                balancedAccuracy=(tp/positive + (negative-len(signals)+tp)/negative)/2
                if positive and negative else None)


def calibration(outcomes):
    fit=[row for row in outcomes if row['date']<=CALIBRATION_END]
    known_at=max(timestamp(row['settled']) for row in fit)
    scored=[(threshold_metrics(fit,p)['balancedAccuracy'],p) for p in {row['probability'] for row in fit}]
    best, probability=max((v for v in scored if v[0] is not None),default=(.5,None))
    cutoff=probability if best>.5 else None
    later=[row for row in outcomes if timestamp(row['settled'])>known_at]
    return dict(through=CALIBRATION_END,knownAt=known_at.isoformat(),probabilityCutoff=cutoff,
                fit=threshold_metrics(fit,cutoff),later=threshold_metrics(later,cutoff))


def prepare():
    if EXIT_COUNT_EVIDENCE.is_file():
        return a.load(EXIT_COUNT_EVIDENCE)
    markets, outcomes, recipes = {}, [], {}
    for ticker in a.SCOPE['symbols']:
        markets[ticker], labels, recipes[ticker] = market_evidence(ticker)
        outcomes.extend(labels)
    data=dict(markets=markets,calibration=calibration(outcomes),recipes=recipes,definition={
        'entry':'Original bot investment and entry timing.',
        'pyramid':'Full roster, raw K3 immediate authorization, saved seven-lead Kronos sizing.',
        'reversal':'Logistic Reversal probability at the frozen cutoff, with prior eight-bar trend in the position direction. Probability cutoff maximizes balanced accuracy on resolved December and January outcomes, choosing the higher cutoff on ties.',
        'quantile':'Chronos-2 next-close q10 for longs and q90 for shorts. Adverse closing move must span the bot’s stopN times current Wilder ATR(atrLength). This is a declared closing-risk tolerance, distinct from any live stop order.',
        'volatility':'Both GARCH variance forecasts must signal expansion. Each compares the projected next rolling 20-session variance against current rolling variance, using the median paired change over the preceding 40 completed variance observations as the stable band. The models retain their own variance units and contribute one point together.',
        'missing':'The combined and pair policies require all three votes. The explicit quantile-only policy requires Q. The common original-policy prefix lasts through calibration.',
    })
    a.save(EXIT_COUNT_EVIDENCE,data)
    return data


def definitions():
    frozen=prepare()
    cases=lab.plans()['cases']
    return [dict(name=f'Exit Count study · {case["ticker"]} · {case["bot"]}',
                 ticker=case['ticker'],bot=case['bot'],first=lab.SESSIONS[0],last=lab.SESSIONS[-1],
                 alternatives={},budget=6,exitCountStudy=True,calibrationThrough=frozen['calibration']['through'],
                 objectives=dict(pnl='max',drawdown='min',peak_efficiency='max'),
                 limits={'minimum_cash':[0,None]}) for case in cases]


def submit():
    rows=[]
    for d in definitions():
        preview=request('plan',definition=d)
        identity=str(uuid5(UUID(PROJECT),f'paired-exit-count-v1/{d["ticker"]}/{d["bot"]}'))
        rows.append(dict(id=preview.get('existingStudyId',identity),definition=d,preview=preview))
    if sum(row['preview'].get('new',0) for row in rows)>30:
        raise ValueError('The plan exceeds the 30 permitted replay slots.')
    a.save(OUT/'project-studies.json',rows)
    for row in rows:
        if not row['preview'].get('existingStudyId'):
            request('submit',studyId=row['id'],definition=row['definition'])
        print(row['id'],row['definition']['ticker'],row['definition']['bot'],row['preview'],flush=True)


def collect():
    jobs=a.load(OUT/'project-studies.json')
    studies=[]
    for job in jobs:
        data=request('read',studyId=job['id'])
        studies.append(dict(data,id=str(data['id'])))
        print(str(data['id']),data['status'],len(data['receipts']),data.get('error_code'),flush=True)
    if all(s['status'] in ('completed','failed') for s in studies):
        if not (OUT/'project-receipts.json.gz').exists():
            a.save(OUT/'project-receipts.json.gz',studies)
        summarize(studies)


def timing_shape(event, mark):
    m=event['metrics']
    return dict(endingEquity=event['equity'][-1]['equity'],realizedNet=event['realized'],unrealizedMark=event['unrealized'],
        maxDrawdown=m['drawdown'],peakExposure=m['exposure'],costsPaid=m['fees'],pyramidFillCount=m['pyramid_fills'],
        filledEntryRequests=len(event['positions'])+bool(event['openPosition']),filledCountExitOrders=m['count_exits'],
        completedTrades=event['positions'],openTrade=event['openPosition'],finishedAtPrice=mark,
        side='long',mode='exit_count',sessionDecisions=event['decisions'])


def reentry_fees(event):
    filled={row['exitCountResearch']['orderId'] for row in event['decisions']
            if row.get('exitCountResearch',{}).get('fillIds')}
    entries={row['orderId'] for row in event['decisions'] if row.get('orderId') and row.get('action') in ('ENTER','SHORT')}
    pending=False
    fees={}
    for fill in event['fills']:
        key=fill['orderId']
        if key in filled:
            pending=True
        elif key in entries:
            if pending or key in fees:
                fees[key]=fees.get(key,0.)+fill['tradeCost']
            pending=False
    return len(fees),fsum(fees.values())


def summarize(studies):
    rows, sample, matched = [], [], {}
    for study in studies:
        design=study['design']
        definition=design['definition']
        ticker,bot=definition['ticker'],definition['bot']
        control=next((e for e in study['receipts'] if e['id']==design['baselineId'] and e['status']=='completed'),None)
        variants={c['id']:c for c in design['candidates']}
        if control:
            for p in control['positions']:
                sample.append(dict(ticker=ticker,bot=bot,entry=p['open']['session'],
                                   exit=p['closes'][-1]['session'],pnl=p['pnl']))
        for event in study['receipts']:
            policy=variants[event['id']]['effective']['exit']
            result=dict(ticker=ticker,bot=bot,mode=policy,status=event['status'],
                        reused=event.get('reused',False),reason=event.get('reason'),
                        study=study['id'],receipt=event['id'],qualification=study['eligibility'][event['id']])
            if control and event['status']=='completed':
                prefix=next(row['equity'] for row in event['equity'] if row['session']==CALIBRATION_END)
                control_prefix=next(row['equity'] for row in control['equity'] if row['session']==CALIBRATION_END)
                assert isclose(prefix,control_prefix,rel_tol=0,abs_tol=.005)
                before=lambda f:[(x['session'],x['side'],x['quantity'],x['price'],x['tradeCost'])
                                 for x in f['fills'] if x['session']<=CALIBRATION_END]
                assert before(event)==before(control)
                assert isclose(fsum(f['tradeCost'] for f in event['fills']),event['metrics']['fees'],rel_tol=0,abs_tol=.005)
                assert not any(row.get('exitCountResearch',{}).get('fillIds') and row['action'] in ('ADD','ADD_SHORT')
                               for row in event['decisions'])
                mark=annual.replay.data[ticker]['rows'][-1]['close']
                diff=annual.replay.differences(timing_shape(event,mark),timing_shape(control,mark))
                reentries,reentry_cost=reentry_fees(event)
                result.update(metrics=event['metrics'],nativePnl=design['nativeGate']['pnl'],
                    change=event['metrics']['pnl']-control['metrics']['pnl'],
                    prefixPnl=prefix-design['strategy']['startingCapital'],
                    laterPnl=event['equity'][-1]['equity']-prefix,
                    evaluation=event.get('exitCountSummary'),exitTiming=diff['matchedExitTiming'],
                    lossAvoided=diff['lossAvoided'],prematureExitCost=diff['prematureExitCost'],
                    feeChange=diff['costsPaid'],reentries=reentries,reentryFees=reentry_cost)
                matched[ticker,bot,policy]={p['open']['session']:p for p in event['positions']}
            rows.append(result)
    groups=[]
    for direction,label in ((1,'winner'),(-1,'loss')):
        ordered=sorted((x for x in sample if direction*x['pnl']>0),key=lambda x:-direction*x['pnl'])
        for selected in ordered[:ceil(len(ordered)*.2)]:
            key=selected['ticker'],selected['bot']
            variants={}
            for (ticker,bot,mode),trades in matched.items():
                if (ticker,bot)==key:
                    p=trades.get(selected['entry'])
                    variants[mode]=dict(exit=p['closes'][-1]['session'],pnl=p['pnl']) if p else None
            groups.append(dict(group=label,groupSize=len(ordered),**selected,variants=variants))
    a.save(OUT/'summary.json',dict(rows=rows,top20PercentControls=groups,
        outcome='Top and bottom samples rank closed trades from the matched raw-pyramiding controls after fees. Every model arm uses a full account replay.',
        totalClosedControls=len(sample),finishedStudies=len(studies)))


def verify_saved():
    from app.python_models.quant_optimization import DesignQuery, quant_optimization
    from app.python_models.quant_count_studies import read_study_summary
    from app.python_models.postgres import connect_postgres

    studies=a.load(OUT/'project-receipts.json.gz')
    checks=[]
    with connect_postgres() as db:
        owner=str(db.execute('SELECT owner_user_id FROM ag_catalog.projects WHERE id=%s',(PROJECT,)).fetchone()[0])
    for study in studies:
        design=study['design']
        candidate=next(c for c in design['candidates'] if c['effective']['exit']=='count_two')
        primary=next(e for e in study['receipts'] if e['id']==candidate['id'])
        if primary['status']!='completed':
            checks.append(dict(study=study['id'],status=primary['status']))
            continue
        query=DesignQuery(projectId=PROJECT,deckId=DECK,cardId=QUANT,ownerUserId=owner,studyId=study['id'],
                          solution=candidate['id'],objectives=design['definition']['objectives'])
        view=quant_optimization(query)
        detail=view['detail']
        assert view['expected']==6 and view['settled']==6 and view['coverage']['newForecasts']==0
        assert detail['exitCountStudy']['summary']==primary.get('exitCountSummary')
        assert detail['baseline']['id']==design['baselineId']
        persisted=read_study_summary(PROJECT,DECK,QUANT,study['id'])
        checks.append(dict(study=study['id'],status=view['studyStatus'],receipts=view['settled'],
                           exitAudit=detail['exitCountStudy']['summary'],
                           submittedAt=persisted['submittedAt'],finishedAt=persisted['finishedAt']))
    a.save(OUT/'quant-readback.json',checks)
    for row in checks:
        print(row,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','submit','collect','verify'))
    args=parser.parse_args()
    if args.action=='prepare':
        print(json.dumps(prepare()['calibration'],indent=2))
    elif args.action=='submit':
        submit()
    elif args.action=='collect':
        collect()
    else:
        verify_saved()
