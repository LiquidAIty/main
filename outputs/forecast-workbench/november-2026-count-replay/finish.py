# Entity: Trading
# Relationship: Saves terminal adaptive fitness receipts and ranked November replay results without running another forecast.

import json
import sys
from pathlib import Path

STUDY=Path(__file__).resolve().parent
sys.path.insert(0,str(STUDY.parents[2]/'apps/python-models'))

from app.python_models.frogtrader_agreement import SCORING_VERSION,measured_fit
from app.python_models.trade_count import action_thresholds,timestamp
from app.python_models.trading_trade_qualification import count_outcomes


def read(name):
    return json.loads((STUDY/name).read_bytes())


def save(name,payload):
    path=STUDY/name
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload,allow_nan=False,separators=(',',':'))+'\n',encoding='utf-8')
    temp.replace(path)


def compact_fit(metadata,receipts,cutoff,lead_count=1):
    criterion=metadata['criterion']
    fits={lead:measured_fit(metadata,receipts,criterion,as_of=cutoff,lead=lead) for lead in range(1,lead_count+1)}
    required={(e['forecastId'],lead,timestamp(e['target']))
              for lead,result in fits.items() for e in result['evidenceIds']}
    retained=[]
    for receipt in receipts:
        outcomes=[item for item in receipt['outcomes'] if (
            receipt['forecastId'],item['measurement'].get('lead',1),
            timestamp(item['measurement']['through'])) in required]
        if outcomes:
            retained.append(dict(receipt,outcomes=outcomes))
    resume=dict(metadata,fitnessReceipts=retained)
    for lead,fit in fits.items():
        assert measured_fit(resume,(),criterion,as_of=cutoff,lead=lead)==fit
    return dict(initialFit=resume,fitByLead=fits)


def direction_state(scope,ticker,report,market,cutoff):
    where={timestamp(row['availableAfter']):i for i,row in enumerate(market)}
    seed_close=next(timestamp(row['availableAfter']) for row in market
                    if row['session']==scope['calibrationOrigins'][0])
    latest_cutoff=max(report['counts'],key=timestamp)
    previous={vote['component']:vote for vote in report['counts'][latest_cutoff]['votes']}
    models={}
    for model in scope['models']:
        source=f'forecasts/{ticker}-{model}.jsonl'
        profile=report['models'][model]['scope']
        criterion=profile['criterion']
        recipe=profile['configuration']
        use=profile['use']
        horizons=criterion.get('countPathHorizon',1)
        with (STUDY/source).open(encoding='utf-8') as f:
            raw=[json.loads(line) for line in f if line.strip()]
        accepted=[row for row in raw if row['status']=='complete' and row['modelRecipe']==recipe
                  and (horizons==1 or len(row['native'].get('countPath',()))==horizons)]
        identity=next((row['native']['detail'].get('resolvedModel') for row in reversed(accepted)
                       if row['studyPhase']=='seed'),None)
        receipts=[]
        pending=[]
        for row in accepted:
            if identity and row['native']['detail'].get('resolvedModel')!=identity:
                continue
            stamp=timestamp(row['studyIssue'])
            i=where[stamp]
            mature=seed_close if row['studyPhase']=='seed' else timestamp(cutoff)
            actual=[bar for bar in market[i+1:i+1+horizons] if timestamp(bar['availableAfter'])<=mature]
            forecast_id=f'{ticker}/{model}/{stamp.isoformat()}'
            observation=dict(row,configurationId=model,forecastId=forecast_id)
            results=count_outcomes(observation,criterion,use,actual)
            receipts.append(dict(component=model,configurationId=model,symbol=ticker,modelRecipe=recipe,
                forecastId=forecast_id,cutoff=row['cutoff'],issuedAt=row['issuedAt'],scoringVersion=SCORING_VERSION,
                studyPhase=row['studyPhase'],outcomes=results))
            if row['studyPhase']!='seed':
                path=row['native'].get('countPath')
                targets=[step['availableAfter'] for step in path] if path else row['targetAvailability']
                unresolved=[i for i,at in enumerate(targets,1) if timestamp(at)>timestamp(cutoff)]
                if unresolved:
                    pending.append(dict(forecastId=forecast_id,origin=stamp.isoformat(),ledger=source,leads=unresolved))
        metadata=dict(criterion=criterion,modelRecipe=recipe,use=use)
        if model in previous:
            old=measured_fit(metadata,receipts,criterion,as_of=latest_cutoff)
            assert old['fitFactor']==previous[model]['fitFactor'],(ticker,model,old['fitFactor'],previous[model]['fitFactor'])
            for vote in previous[model].get('futureVotes',()):
                old_lead=measured_fit(metadata,receipts,criterion,as_of=latest_cutoff,lead=vote['lead'])
                assert old_lead['fitFactor']==vote['fitFactor'],(ticker,model,vote['lead'])
        fit=compact_fit(metadata,receipts,cutoff,horizons)
        models[model]=dict(fit,sourceLedger=source,modelIdentity=identity,pending=pending)
    return models


def variance_state(scope,ticker,cutoff):
    filename=f'{ticker}-volatility-count-active-ledger.json'
    ledger=read(filename)['rows']
    models={}
    for model in scope['volatilityModels']:
        history=[]
        config=None
        for at,row in sorted(ledger.items(),key=lambda r:timestamp(r[0])):
            record=row['models'].get(model)
            if not record or record.get('status')!='complete':
                continue
            config=record
            if record['realizedVote'] is None:
                continue
            history.append(dict(forecastId=record['forecastId'],symbol=ticker,component=model,cutoff=at,issuedAt=at,
                scoringVersion=SCORING_VERSION,outcomes=[dict(criterion=record['fitCriterion'],measurement=dict(
                    scoringVersion=SCORING_VERSION,through=record['plannedResolution'],
                    prediction=record['forecastVote'],actual=record['realizedVote']))]))
        if config is None:
            models[model]=dict(status='unavailable',sourceLedger=filename)
            continue
        fit=compact_fit({'criterion':config['fitCriterion']},history,cutoff)
        models[model]=dict(fit,sourceLedger=filename,modelRecipe=config['modelRecipe'])
    return models


def arm_summary(bot,run):
    return dict(bot=bot,netPnl=run['endingEquity']-run['startingEquity'],
                realizedPnl=run['realizedNet'],openPnl=run['unrealizedMark'],fills=len(run['allFills']),
                costs=run.get('costsPaid'),drawdown=run.get('maxDrawdown'),exposure=run.get('peakExposure'))


def compare_seasons(recent,seasonal):
    assert set(recent['modes'])==set(seasonal['availableModes'])
    markets={}
    for ticker,month in recent['markets'].items():
        old=seasonal['markets'][ticker]
        rows=[]
        for mode,current in month['ranked'].items():
            prior={row['bot'].split('/')[0]:row for row in old[mode]['ranked']}
            assert set(prior)=={row['bot'] for row in current}
            for row in current:
                same=prior[row['bot']]
                rows.append(dict(bot=row['bot'],mode=mode,november=row,december=same,
                    positiveBoth=row['fills']>0 and same['fills']>0 and row['netPnl']>0 and same['netPnl']>0))
        active=[row for row in rows if row['december']['fills']]
        best=max((round(row['december']['netPnl'],2) for row in active),default=None)
        markets[ticker]=dict(matched=rows,bestNovember=month['bestOverallActive'],
            bestDecember=[row for row in active if round(row['december']['netPnl'],2)==best])
    return dict(novemberSessions=recent['window'],decemberSessions=seasonal['scoredSessions'],
                capitalPerArm=recent['capitalPerArm'],modes=recent['modes'],markets=markets)


def main():
    scope=read('scope.json')
    assert read('progress.json')['stage']=='complete'
    output={}
    performance={}
    for ticker in scope['symbols']:
        report=read(f'{ticker}-20-session-results.json')
        market=read(f'market/{ticker}-daily.json')['rows']
        assert report['symbol']==ticker and report['scoredSessions']==20
        assert market[-1]['session']=='2026-11-30'
        cutoff=market[-1]['availableAfter']
        modes=scope['modeLabels'][scope['botRoster'][0]]
        ranked={mode:[] for mode in modes}
        for key,arms in report['bots'].items():
            assert set(arms)==set(modes)
            for mode,arm in arms.items():
                assert arm['brokerOrdersSubmitted'] is False
                assert [r['session'] for r in arm['equitySeries']]==scope['scoredSessions']
                ranked[mode].append(arm_summary(key.split('/')[0],arm))
        assert all(len(rows)==len(scope['botRoster']) for rows in ranked.values())
        for mode in modes:
            ranked[mode].sort(key=lambda r:r['netPnl'],reverse=True)
        active=[dict(row,mode=mode) for mode,rows in ranked.items() for row in rows if row['fills']]
        best=max((round(row['netPnl'],2) for row in active),default=None)
        performance[ticker]=dict(ranked=ranked,bestActive={mode:next((r for r in rows if r['fills']),None)
                                                           for mode,rows in ranked.items()},
            bestOverallActive=[row for row in active if round(row['netPnl'],2)==best])
        output[ticker]=dict(asOf=cutoff,directional=direction_state(scope,ticker,report,market,cutoff),
            volatility=variance_state(scope,ticker,cutoff),
            adaptiveThresholds={bot:action_thresholds(scope['thresholds'],training,cutoff)
                                for bot,training in report['thresholdTraining'].items()},
            thresholdTrainingSource=f'{ticker}-20-session-results.json')
    save('fitness-state-2026-11-30.json',dict(asOfSession='2026-11-30',scoringVersion=SCORING_VERSION,
          evidenceMode='reconstructed',rules=scope['thresholds'],instruments=output))
    recent=dict(window=scope['scoredSessions'],capitalPerArm=scope['startingCapital'],
                modes=scope['modeLabels'][scope['botRoster'][0]],markets=performance)
    save('november-bot-rankings.json',recent)
    save('recent-seasonal-comparison.json',compare_seasons(recent,read('december-2025-seasonal-reference.json')))
    print('Saved terminal fitness in all markets and ranked 150 completed comparison arms.',flush=True)


if __name__=='__main__':
    main()

