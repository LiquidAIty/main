# Entity: Trading
# Relationship: Scores repaired annual forecasts and compares raw and adaptive Count pyramiding with exit and volatility options.

import json
import os
import sys
from collections import defaultdict, deque
from concurrent.futures import ProcessPoolExecutor, as_completed
from math import fsum
from pathlib import Path
from statistics import median

import psutil

STUDY=Path(__file__).resolve().parent
sys.path.insert(0,str(STUDY.parents[2]/'apps/python-models'))

import baseline
import replay
import volatility
from app.python_models import trade_count, volatility_count as volatility_math
from app.python_models.frogtrader_agreement import SCORING_VERSION
from app.python_models.trade_count import action_thresholds,native_action_opportunities,qualified_trade_evidence,timestamp
from app.python_models.trading_trade_qualification import qualification_plan,count_outcomes

MODES = {
    'raw_adds': ('raw', None, False, 'base'),
    'raw_adds_exits': ('raw', 'directional', False, 'raw_adds'),
    'volatility_adds': ('raw', None, True, 'base'),
    'volatility_adds_exits': ('raw', 'directional', True, 'volatility_adds'),
    'adaptive_adds': ('adaptive', None, False, 'base'),
    'adaptive_adds_exits': ('adaptive', 'directional', False, 'adaptive_adds'),
    'adaptive_volatility_adds': ('adaptive', None, True, 'base'),
    'adaptive_volatility_adds_exits': ('adaptive', 'directional', True, 'adaptive_volatility_adds'),
    'raw_adds_volatility_exits': ('raw', 'volatility', False, 'raw_adds'),
    'volatility_adds_volatility_exits': ('raw', 'volatility', True, 'volatility_adds'),
    'adaptive_adds_volatility_exits': ('adaptive', 'volatility', False, 'adaptive_adds'),
    'adaptive_volatility_adds_volatility_exits': ('adaptive', 'volatility', True, 'adaptive_volatility_adds'),
    'directional_exits_only': (None, 'directional', False, 'base'),
    'volatility_exits_only': (None, 'volatility', False, 'base'),
}
ADDITIVE_MODES = {
    'additive_raw': ('raw', None, 'additive', 'base'),
    'additive_adaptive': ('adaptive', None, 'additive', 'base'),
    'additive_raw_directional_exits': ('raw', 'directional', 'additive', 'additive_raw'),
    'additive_adaptive_directional_exits': ('adaptive', 'directional', 'additive', 'additive_adaptive'),
    'raw_adds_additive_exits': ('raw', 'additive', False, 'raw_adds'),
    'adaptive_adds_additive_exits': ('adaptive', 'additive', False, 'adaptive_adds'),
    'additive_raw_additive_exits': ('raw', 'additive', 'additive', 'additive_raw'),
    'additive_adaptive_additive_exits': ('adaptive', 'additive', 'additive', 'additive_adaptive'),
    'additive_exits_only': (None, 'additive', False, 'base'),
    'normalized_volatility_entry_only': (None, None, False, 'base'),
    'additive_volatility_entry_only': (None, None, False, 'base'),
}
KRONOS_MODES = {
    'k1_volatility_adds': ('raw', None, True, 'base'),
    'k1_volatility_adds_exits': ('raw', 'directional', True, 'k1_volatility_adds'),
    'k3_volatility_adds': ('raw', None, True, 'base'),
    'k3_volatility_adds_exits': ('raw', 'directional', True, 'k3_volatility_adds'),
}
ENTRY_MODES = {'normalized_volatility_entry_only': 'normalized', 'additive_volatility_entry_only': 'additive'}
ORIGINAL_INVESTMENT_ADDITION = trade_count.investment_addition
ORIGINAL_CONFIDENCE_MANAGEMENT = trade_count.confidence_management
ORIGINAL_VOLATILITY_MULTIPLIER = volatility_math.volatility_multiplier


def grade(ticker,scope,market,*,fitness_window=30,model_roster=None):
    offsets={timestamp(row['availableAfter']):i for i,row in enumerate(market)}
    as_of=[timestamp(market[i-1]['availableAfter']) for i,row in enumerate(market) if row['session'] in scope['scoredSessions']]
    accepted_at=set(as_of)
    plan=qualification_plan('Annual daily replay','long','1Day',symbol=ticker,
                            model_ids=model_roster or scope['models'])
    for config in plan['models'].values():
        for criterion in config['criteria'].values():
            criterion['fitWindow']=fitness_window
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
    recent=defaultdict(lambda:deque(maxlen=fitness_window))
    counts={}
    for cutoff in as_of:
        for model,lead,receipt in resolved.get(cutoff,()):
            recent[model,lead].append(receipt)
        receipts=[receipt for history in recent.values() for receipt in history]
        evidence=qualified_trade_evidence(configuration,observed[cutoff],'long',validations=receipts)
        if evidence:
            row=evidence[0]
            kronos_now=row.get('kronosImmediateContribution') or 0.
            other_models=(row.get('directionalCount') or 0.)-kronos_now
            aligned=(kronos_now!=0 and other_models!=0 and
                     (kronos_now>0)==(other_models>0))
            if not aligned:
                row={**row,'investmentCount':row.get('directionalCount'),
                     'kronosAgreement':False,'kronosFutureContributionSuppressed':row.get('kronosFutureContribution')}
            else:
                row={**row,'kronosAgreement':True}
            counts[cutoff]=row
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
    trades = arm['completedTrades']
    return dict(bot=bot,mode=mode,netPnl=pnl,monthlyPnl=monthly,
        startingEquity=start,endingEquity=arm['endingEquity'],accountReturn=pnl/start,
        realizedPnl=arm['realizedNet'],openPnl=arm['unrealizedMark'],
        tradeCount=len(trades),entryCount=arm['filledEntryRequests'],fills=len(arm['allFills']),
        winRate=arm['profitableTrades']/len(trades) if trades else None,
        medianTradePnl=median(trade['pnl'] for trade in trades) if trades else None,
        pyramidFills=arm['pyramidFillCount'],pyramidRealized=arm['pyramidRealizedNet'],
        pyramidOpen=arm['pyramidUnrealizedMark'],profitableAdds=arm['profitableAdds'],losingAdds=arm['unprofitableAdds'],
        countExits=arm['filledCountExitOrders'],exitLossAvoided=arm.get('differenceFromBase',{}).get('lossAvoided'),
        exitProfitSacrificed=arm.get('differenceFromBase',{}).get('prematureExitCost'),
        holdingSessions=arm['holdingSessions'],drawdown=arm['maxDrawdown'],
        grossCommitted=deployed,returnOnGrossCommitted=pnl/deployed if deployed else None,
        peakExposure=arm['peakExposure'],averageClosingExposure=arm['averageClosingExposure'],fees=arm['costsPaid'])


def prepare_ticker(ticker, scope, counts, risk):
    global prepared
    bars = replay.data[ticker]['rows']
    replay.fill_data.update(start=scope['executionStart'], end=scope['executionEndExclusive'], market=bars)
    baseline.enable_study_signals(bars)
    prepared = (ticker, scope, bars, counts, risk)


def compare_bot(bot, old, known_modes, saved_training, modes):
    ticker, scope, bars, counts, risk = prepared
    issued_at = None
    kronos = 'K2'

    def count_at(cutoff, action):
        nonlocal issued_at
        issued_at = timestamp(cutoff)
        row = counts.get(issued_at)
        if not row:
            return {}
        reading = {key:row[key] for key in ('directionalCount','investmentCount','countProjection','participating')} | {
            'decisionScope':'add' if action.startswith('ADD') else 'position'}
        if kronos == 'IMMEDIATE_ONLY':
            reading['investmentCount'] = reading['directionalCount']
        elif kronos != 'K2':
            near = fsum(vote['contribution'] for vote in row['votes']) if row['votes'] else None
            reading['directionalCount'] = near
            if kronos == 'K1':
                reading['investmentCount'] = near
        return reading

    def risk_at(cutoff, kind='normalized'):
        return risk.get(timestamp(cutoff), {}).get(kind)

    engine = old['engine']
    options = dict(settings=replay.BotSettings.model_validate(old['settings']))
    if bot in scope['cashSizingStudyBots']:
        options['base_allocation_percent'] = scope['cashSizingStudyAllocation']*100
    window = (ticker, scope['executionStart'], scope['executionEndExclusive'])
    if saved_training is None:
        reference = replay.simulate(engine, *window, count_at=count_at, count_thresholds=scope['thresholds'], **options)
        training = {'base':native_action_opportunities(reference, bars)}
    else:
        training = saved_training
    arms = {}
    for mode, (pyramid, exits, vol, reference_mode) in modes.items():
        if mode in known_modes:
            continue
        kronos = 'IMMEDIATE_ONLY' if mode=='confidence_count_complete' else (
            mode[:2].upper() if mode in KRONOS_MODES else 'K2')
        entry = ENTRY_MODES.get(mode)
        thresholds = {**scope['thresholds'], 'pyramid': {**scope['thresholds']['pyramid'], 'mode': pyramid or 'raw'}}
        opportunities = dict(exit=training[reference_mode]['exit'],pyramid=training['base']['pyramid'])
        # These hooks are scoped to this offline comparison. Trader's execution policy stays untouched.
        if vol == 'additive':
            def additive_investment(base, invested, pending, directional, sizing):
                value = risk.get(issued_at, {}).get('additive')
                adjusted = max(0, sizing + value) if value is not None else 0
                return ORIGINAL_INVESTMENT_ADDITION(base, invested, pending, directional, adjusted)

            trade_count.investment_addition = additive_investment
        if exits == 'volatility':
            volatility_exits = []
            for opportunity in opportunities['exit']:
                value = risk_at(opportunity['cutoff'])
                if value is not None:
                    volatility_exits.append(dict(opportunity,count=value))

            def volatility_exit_thresholds(policy, evidence, cutoff):
                result = action_thresholds(policy, evidence, cutoff)
                gate = action_thresholds({'exit':policy['exit']}, {'exit':volatility_exits}, cutoff)['exit']
                value = risk_at(cutoff)
                passes = (gate['status']=='calibrated' and value is not None and value <= gate['value'])
                result['volatilityExit'] = dict(gate, count=value, passes=passes)
                if not passes:
                    result['exit'] = dict(result['exit'], value=None, status='volatility_gate_closed',
                                          directionalThreshold=result['exit']['value'])
                return result

            trade_count.action_thresholds = volatility_exit_thresholds
        elif exits == 'additive':
            opportunities['exit'] = [dict(row, count=row['count'] - value) for row in opportunities['exit']
                                     if (value := risk_at(row['cutoff'], 'additive')) is not None]

            def additive_exit_thresholds(policy, evidence, cutoff):
                result = action_thresholds(policy, evidence, cutoff)
                value = risk_at(cutoff, 'additive')
                reading = counts.get(timestamp(cutoff), {}).get('directionalCount')
                result['additiveExit'] = dict(volatilityCount=value, directionalCount=reading,
                    evidence=reading-value if reading is not None and value is not None else None)
                return result

            def additive_management(directional, **conditions):
                reading = (conditions.get('thresholds') or {}).get('additiveExit')
                if reading is not None:
                    directional = reading['evidence'] if directional is not None and directional < 0 else None
                return ORIGINAL_CONFIDENCE_MANAGEMENT(directional, **conditions)

            trade_count.action_thresholds = additive_exit_thresholds
            trade_count.confidence_management = additive_management
        if entry == 'additive':
            volatility_math.volatility_multiplier = lambda value: 1.0 if value is None else max(0, 1 + value)
        try:
            flags = (dict(volatility_entry_at=lambda cutoff: risk_at(cutoff, entry)) if entry else
                     dict(count_at=count_at, count_entries=False, count_exits=exits is not None,
                          count_adds=pyramid is not None, count_thresholds=thresholds, action_opportunities=opportunities,
                          volatility_pyramid_at=risk_at if vol is True else None))
            result = replay.simulate(engine, *window, **flags, **options)
        finally:
            trade_count.action_thresholds = action_thresholds
            trade_count.investment_addition = ORIGINAL_INVESTMENT_ADDITION
            trade_count.confidence_management = ORIGINAL_CONFIDENCE_MANAGEMENT
            volatility_math.volatility_multiplier = ORIGINAL_VOLATILITY_MULTIPLIER
        if exits is None and not entry:
            training[mode] = native_action_opportunities(result,bars)
        assert result['brokerOrdersSubmitted'] is False
        arm = replay.stats(result,bars,result['decisions'])
        assert [row['session'] for row in arm['equitySeries']] == scope['scoredSessions']
        arm.update(bot=bot, side='long', mode=mode, engine=engine, brokerOrdersSubmitted=False, settings=result['botSettings'],
                   countConfiguration=dict(entry=False, exit=exits, pyramid=pyramid, volatilityPyramid=vol,
                                           volatilityEntry=entry, exitTrainingReference=reference_mode,
                                           thresholds=thresholds, kronos=kronos))
        arm['differenceFromBase'] = replay.differences(arm, old)
        arm['performance'] = summary(bot, mode, arm)
        arms[mode] = arm
    return training, arms


def run_phase(scope, repair, phase, modes, ranking_file):
    market_summaries={}
    workers = max(1, min(6, len(psutil.Process().cpu_affinity()) // 2))
    symbols = scope['symbols']
    expected = len(symbols)*len(scope['botRoster'])*len(modes)
    total = 0
    for ticker in scope['symbols']:
        prefix = f'{ticker}-{len(scope["scoredSessions"])}-session'
        primary_path = f'{prefix}-results.json'
        path = primary_path if phase == 'primary' else f'{prefix}-{phase}-results.json'
        frozen=baseline.read(f'{ticker}-baseline.json')
        primary = baseline.read(primary_path) if (STUDY/primary_path).exists() else None
        if primary:
            assert primary.get('verifiedForecastRepair') == repair['final'] and primary.get('kronosConfiguration') == 'K2', (
                'Existing result uses different forecast evidence or Count routing.')
        else:
            assert phase == 'primary'
            baseline.save('replay-progress.json', dict(pid=os.getpid(),stage='calculating_count',phase=phase,market=ticker,
                                                      completed=total,expected=expected))
            counts,outcomes,terminal=grade(ticker,scope,replay.data[ticker]['rows'])
            for evidence in counts.values():
                unified = evidence['investmentCount']
                evidence.update(count=unified,directionalCount=unified)
                evidence['candles'][-1].update(count=unified,directionalCount=unified)
            risk_path = f'{ticker}-volatility-count-active-ledger.json'
            if not (STUDY/risk_path).exists():
                volatility.market(ticker)
            primary = dict(symbol=ticker,scoredSessions=len(scope['scoredSessions']),
                          counts={origin.isoformat():row for origin,row in counts.items()},models=outcomes,bots={},thresholdTraining={},
                          finalDirectionalFitness=terminal,verifiedForecastRepair=repair['final'],
                          kronosConfiguration='K2')
            baseline.save(path,primary)
        terminal = primary['finalDirectionalFitness']
        counts = {timestamp(origin):row for origin,row in primary['counts'].items()}
        risk = {}
        for cutoff,row in baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows'].items():
            normalized = row['volatilityCount']
            measured = row['models']
            additive = fsum(measured[model]['forecastVote'] * measured[model]['fit']['fitFactor']
                            for model in scope['volatilityModels']) if normalized is not None else None
            risk[timestamp(cutoff)] = dict(normalized=normalized,additive=additive)
        assert len(risk)==len(scope['scoredSessions']) and set(counts)==set(risk)
        if phase == 'primary':
            report = primary
        else:
            report = (baseline.read(path) if (STUDY/path).exists() else
                      dict(symbol=ticker,scoredSessions=len(scope['scoredSessions']),sourceCountEvidence=primary_path,
                           bots={},thresholdTraining={},verifiedForecastRepair=repair['final']))
        historical = {}
        history_path = STUDY/f'K3-{primary_path}'
        if phase == 'kronos' and history_path.exists():
            historical = baseline.read(history_path)['bots']
        jobs = []
        for bot in scope['botRoster']:
            name=bot+'/long'
            old=frozen['bots'][name]['base']
            arms=report['bots'].setdefault(name,{'base':old})
            training = report['thresholdTraining'].get(name) or primary['thresholdTraining'].get(name)
            historical_arm = historical.get(name,{}).get('volatility_adds')
            if historical_arm is not None:
                assert historical_arm['countConfiguration']['exit'] is False and historical_arm['countConfiguration']['pyramid'] == 'raw'
                arms.setdefault('k3_volatility_adds',dict(historical_arm,mode='k3_volatility_adds',
                    countConfiguration=dict(historical_arm['countConfiguration'],kronos='K3')))
                if 'k3_volatility_adds' not in training:
                    training['k3_volatility_adds'] = native_action_opportunities(
                        dict(decisions=historical_arm['sessionDecisions'],fills=historical_arm['allFills']),replay.data[ticker]['rows'])
            existing = set(arms).intersection(modes)
            total += len(existing)
            if len(existing) < len(modes):
                jobs.append((bot, old, existing, training, modes))
        baseline.save('replay-progress.json',dict(pid=os.getpid(),stage='replaying',phase=phase,market=ticker,completed=total,expected=expected))
        if jobs:
            with ProcessPoolExecutor(max_workers=workers, initializer=prepare_ticker,
                                     initargs=(ticker,scope,counts,risk)) as pool:
                pending = {pool.submit(compare_bot,*job): job[0] for job in jobs}
                for future in as_completed(pending):
                    bot = pending[future]
                    name = bot+'/long'
                    training, arms = future.result()
                    report['thresholdTraining'][name] = training
                    report['bots'][name].update(arms)
                    baseline.save(path,report)
                    total += len(arms)
                    progress = dict(pid=os.getpid(),stage='replaying',phase=phase,market=ticker,bot=bot,completed=total,expected=expected)
                    baseline.save('replay-progress.json',progress)
                    print(json.dumps(progress),flush=True)
        rankings=[summary(name.split('/')[0],mode,arm) for name,arms in report['bots'].items()
                  for mode,arm in arms.items()]
        rankings.sort(key=lambda row:row['netPnl'],reverse=True)
        adaptive = {**scope['thresholds'], 'pyramid': {**scope['thresholds']['pyramid'], 'mode':'adaptive'}}
        if phase == 'primary':
            report['finalAdaptiveThresholds']={bot:action_thresholds(adaptive,training['base'],terminal['asOf'])
                                               for bot,training in report['thresholdTraining'].items()}
        baseline.save(path,report)
        market_summaries[ticker]=rankings
        baseline.save(ranking_file,dict(window=scope['scoredSessions'],markets=market_summaries))
    assert total == expected
    baseline.save('replay-progress.json',dict(pid=os.getpid(),stage='complete',phase=phase,completed=total,expected=expected))


def main():
    scope=baseline.read('scope.json')
    assert baseline.read('forecast-progress.json')['stage']=='complete'
    assert baseline.read('baseline-progress.json')['phase']=='complete'
    repair = baseline.read('forecast-repair-audit.json')
    assert repair['status'] == 'complete' and repair['verifiedOriginalForecasts'] == 20860 and repair.get('kronosProjection')
    assert set(scope['modes']) == {'base', *MODES}
    run_phase(scope,repair,'primary',MODES,'annual-rankings.json')
    run_phase(scope,repair,'additive-volatility',ADDITIVE_MODES,'additive-volatility-rankings.json')
    run_phase(scope,repair,'kronos',KRONOS_MODES,'kronos-comparison-rankings.json')


if __name__=='__main__':
    main()

