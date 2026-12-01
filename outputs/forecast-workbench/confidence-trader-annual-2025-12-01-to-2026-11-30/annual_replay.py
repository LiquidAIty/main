# Entity: Trading
# Relationship: Scores the shared annual forecasts and runs the five approved offline replay modes for every candidate.

import json
import sys
from collections import defaultdict, deque
from pathlib import Path

STUDY=Path(__file__).resolve().parent
sys.path.insert(0,str(STUDY.parents[2]/'apps/python-models'))

import baseline
import replay
import volatility
from app.python_models.frogtrader_agreement import SCORING_VERSION
from app.python_models.trade_count import action_thresholds,native_action_opportunities,qualified_trade_evidence,timestamp
from app.python_models.trading_trade_qualification import qualification_plan,count_outcomes

MODES={'base':(False,False), 'raw_adds':(False,False),
       'raw_adds_exits':(True,False), 'volatility_adds':(False,True),
       'volatility_adds_exits':(True,True)}


def grade(ticker,scope,market):
    offsets={timestamp(row['availableAfter']):i for i,row in enumerate(market)}
    as_of=[timestamp(market[i-1]['availableAfter']) for i,row in enumerate(market) if row['session'] in scope['scoredSessions']]
    accepted_at=set(as_of)
    plan=qualification_plan('Annual daily replay','long','1Day',symbol=ticker,model_ids=scope['models'])
    observed=defaultdict(list)
    resolved=defaultdict(list)
    configuration=[]
    audits={}
    for model,option in plan['models'].items():
        with (STUDY/'forecasts'/f'{ticker}-{model}.jsonl').open(encoding='utf8') as stream:
            rows=sorted(map(json.loads,stream),key=lambda row:timestamp(row['studyIssue']))
        use,=option['uses']
        criterion=option['criteria'][use]
        horizon=criterion.get('countPathHorizon',1)
        config=dict(component=model,configurationId=model,symbol=ticker,timeframe='1Day',horizon=1,modelRecipe=option['recipe'],
            marketData=dict(symbol=ticker,feed='sip',regularSession=True,adjustment='raw',timeframe='1Day'),
            initialFit=dict(criterion=criterion,modelRecipe=option['recipe'],use=use,fitnessReceipts=[]))
        configuration.append(config)
        identity=None
        audit=[]
        for row in rows:
            origin=timestamp(row['studyIssue'])
            if origin not in accepted_at:
                continue
            if row['status']!='complete' or row['modelRecipe']!=option['recipe']:
                audit.append(dict(cutoff=row['cutoff'],status=row['status'],reason=row.get('reason')))
                continue
            native_id=row['native']['detail'].get('resolvedModel')
            if identity is None and native_id:
                identity=native_id
            if identity and identity!=native_id:
                audit.append(dict(cutoff=row['cutoff'],status='incompatible_model_identity',resolvedModel=native_id))
                continue
            if horizon>1 and len(row['native'].get('countPath',()))!=horizon:
                audit.append(dict(cutoff=row['cutoff'],status='incomplete_path'))
                continue
            forecast_id=f'{ticker}/{model}/{origin.isoformat()}'
            forecast=dict(row,configurationId=model,forecastId=forecast_id)
            observed[origin].append(forecast)
            i=offsets[origin]
            outcomes=count_outcomes(forecast,criterion,use,market[i+1:i+1+horizon])
            audit.append(dict(cutoff=row['cutoff'],status='complete',forecastId=forecast_id,outcomes=outcomes))
            parent=dict(component=model,configurationId=model,symbol=ticker,modelRecipe=option['recipe'],
                forecastId=forecast_id,cutoff=row['cutoff'],issuedAt=row['issuedAt'],scoringVersion=SCORING_VERSION)
            for outcome in outcomes:
                measurement=outcome['measurement']
                at=timestamp(measurement['through'])
                resolved[at].append((model,measurement.get('lead',1),dict(parent,outcomes=[outcome])))
        audits[model]=audit
    recent=defaultdict(lambda:deque(maxlen=30))
    counts={}
    for cutoff in as_of:
        for model,lead,receipt in resolved.get(cutoff,()):
            recent[model,lead].append(receipt)
        receipts=[receipt for history in recent.values() for receipt in history]
        evidence=qualified_trade_evidence(configuration,observed[cutoff],'long',validations=receipts)
        if evidence:
            counts[cutoff]=evidence[0]
    final=timestamp(market[-1]['availableAfter'])
    for model,lead,receipt in resolved.get(final,()):
        recent[model,lead].append(receipt)
    state=dict(asOf=final.isoformat(),configurations=configuration,resolvedFitness=[
        receipt for history in recent.values() for receipt in history])
    return counts,audits,state


def summary(bot,mode,arm):
    equity=arm['equitySeries']
    start=arm['startingEquity']
    previous=start
    monthly={}
    for i,row in enumerate(equity):
        month=row['session'][:7]
        if i+1<len(equity) and equity[i+1]['session'].startswith(month):
            continue
        monthly[month]=row['equity']-previous
        previous=row['equity']
    pnl=arm['endingEquity']-start
    deployed=arm.get('grossCommittedCapital',0)
    return dict(bot=bot,mode=mode,netPnl=pnl,monthlyPnl=monthly,
        realizedPnl=arm['realizedNet'],openPnl=arm['unrealizedMark'],
        tradeCount=len(arm['completedTrades']),fills=len(arm['allFills']),
        holdingSessions=arm['holdingSessions'],drawdown=arm['maxDrawdown'],
        grossCommitted=deployed,returnOnGrossCommitted=pnl/deployed if deployed else None,
        peakExposure=arm['peakExposure'],fees=arm['costsPaid'])


def main():
    scope=baseline.read('scope.json')
    assert baseline.read('forecast-progress.json')['stage']=='complete'
    assert baseline.read('baseline-progress.json')['phase']=='complete'
    market_summaries={}
    replay.fill_data.update(start=scope['executionStart'],end=scope['executionEndExclusive'])
    total=0
    for ticker in scope['symbols']:
        bars=replay.data[ticker]['rows']
        replay.fill_data['market']=bars
        counts,outcomes,terminal=grade(ticker,scope,bars)
        volatility.market(ticker)
        risk={timestamp(cutoff):val for cutoff,val in baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows'].items()}
        baseline.enable_study_signals(bars)
        path=f'{ticker}-{len(scope["scoredSessions"])}-session-results.json'
        frozen=baseline.read(f'{ticker}-baseline.json')
        report=baseline.read(path) if (STUDY/path).exists() else dict(symbol=ticker,scoredSessions=len(scope['scoredSessions']),
            counts={origin.isoformat():row for origin,row in counts.items()},models=outcomes,bots={},thresholdTraining={},
            finalDirectionalFitness=terminal)
        def count_at(cutoff,action):
            row=counts.get(timestamp(cutoff))
            return {} if not row else {key:row[key] for key in ('directionalCount','investmentCount','countProjection','participating')} | {
                'decisionScope':'add' if action.startswith('ADD') else 'position'}
        def risk_at(cutoff):
            row=risk.get(timestamp(cutoff))
            return row.get('volatilityCount') if row else None
        for bot in scope['botRoster']:
            name=bot+'/long'
            old=frozen['bots'][name]['base']
            arms=report['bots'].setdefault(name,{'base':old})
            engine=old['engine']
            settings=replay.BotSettings.model_validate(old['settings'])
            options=dict(settings=settings)
            if bot in scope['cashSizingStudyBots']:
                options['base_allocation_percent']=scope['cashSizingStudyAllocation']*100
            if name not in report['thresholdTraining']:
                training_run=replay.simulate(engine,ticker,scope['executionStart'],scope['executionEndExclusive'],
                    count_at=count_at,count_thresholds=scope['thresholds'],**options)
                training=native_action_opportunities(training_run,bars)
                report['thresholdTraining'][name]=training
            else:
                training=report['thresholdTraining'][name]
            for mode,(exits,vol) in MODES.items():
                if mode not in arms:
                    result=replay.simulate(engine,ticker,scope['executionStart'],scope['executionEndExclusive'],
                        count_at=count_at,count_entries=False,count_exits=exits,count_adds=True,
                        count_thresholds=scope['thresholds'],action_opportunities=training,
                        volatility_pyramid_at=risk_at if vol else None,**options)
                    assert result['brokerOrdersSubmitted'] is False
                    arm=replay.stats(result,bars,result['decisions'])
                    assert [row['session'] for row in arm['equitySeries']]==scope['scoredSessions']
                    arm.update(bot=bot,mode=mode,engine=engine,brokerOrdersSubmitted=False,settings=result['botSettings'],
                              differenceFromBase=replay.differences(arm,old))
                    arms[mode]=arm
                    baseline.save(path,report)
                total+=1
            progress=dict(stage='replaying',market=ticker,bot=bot,completed=total,
                          expected=len(scope['symbols'])*len(scope['botRoster'])*len(MODES))
            baseline.save('replay-progress.json',progress)
            print(json.dumps(progress),flush=True)
        rankings=[summary(name.split('/')[0],mode,arm) for name,arms in report['bots'].items()
                  for mode,arm in arms.items()]
        rankings.sort(key=lambda row:row['netPnl'],reverse=True)
        report['finalAdaptiveThresholds']={bot:action_thresholds(scope['thresholds'],training,terminal['asOf'])
                                           for bot,training in report['thresholdTraining'].items()}
        baseline.save(path,report)
        market_summaries[ticker]=rankings
    assert total==len(scope['symbols'])*len(scope['botRoster'])*len(MODES)
    baseline.save('annual-rankings.json',dict(window=scope['scoredSessions'],markets=market_summaries))
    baseline.save('replay-progress.json',dict(stage='complete',completed=total,expected=total))


if __name__=='__main__':
    main()

