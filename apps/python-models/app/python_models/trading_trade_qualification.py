# Entity: Trading
# Relationship: Scores a trade's exact forecast recipes against separately observed targets and applies Quant's predeclared criteria.

import math

import numpy as np

from app.python_models.forecast_components import (
    ARCHIVED_VARIANTS, COMPONENTS, directional_family, forecast_recipe, qualification_uses,
)
from app.python_models.forecast_features import forecast_category, make_example
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast import _timestamp
from app.python_models.trading_forecast_qualification import non_overlapping_cases

RULE = 'trade.forecast.single-window-v3'
ACCURACY_METRICS=frozenset({'Category match','Path agreement','Quantile interval agreement'})
LOSS_METRICS=frozenset({'Terminal error in ATR','Excursion error in ATR','Range error',
                       'Volatility ratio error','Event-time error','Relative return error'})
DEFAULT_TOLERANCES=dict(pathPaddingAtr=.5,pathAgreement=.50,terminalErrorAtr=2.,excursionErrorAtr=2.,
                        rangeErrorAtr=2.,volatilityRatio=2.,quantileWidthAtr=4.,timingFraction=.30,relativeSigma=2.)


def _default_criterion(spec,use,rules):
    if use=='return' and spec.task in ('ohlc','sequence'):
        return dict(metric='Path agreement',threshold=rules['pathAgreement'],strict=True,requiresDirection=True)
    if use=='return' or use=='direction' and spec.task=='quantiles':
        return dict(metric='Terminal error in ATR',threshold=rules['terminalErrorAtr'],requiresDirection=True)
    if use=='variance':
        return dict(metric='Volatility ratio error',threshold=rules['volatilityRatio'])
    if use in ('mfe','mae'):
        return dict(metric='Excursion error in ATR',threshold=rules['excursionErrorAtr'])
    if use=='range':
        return dict(metric='Range error',threshold=rules['rangeErrorAtr'])
    if use=='quantiles':
        return dict(metric='Quantile interval agreement',threshold=1)
    if use=='time_event':
        return dict(metric='Event-time error',threshold=rules['timingFraction'])
    if use=='excess':
        return dict(metric='Relative return error',threshold=rules['relativeSigma'],requiresDirection=True)
    return dict(metric='Category match',threshold=1)


def _criteria(values, uses):
    result={}
    for use, item in (values or {}).items():
        if use not in uses or not isinstance(item,dict):
            raise TradingBoundaryError('trade_qualification_criterion_invalid')
        metric, threshold = item.get('metric'), item.get('threshold')
        if (metric not in ACCURACY_METRICS | LOSS_METRICS or type(threshold) not in (int,float)
                or not math.isfinite(threshold) or threshold<0 or metric in ACCURACY_METRICS and threshold>1
                or metric in {'Category match','Quantile interval agreement'} and threshold!=1
                or metric=='Volatility ratio error' and threshold<1):
            raise TradingBoundaryError('trade_qualification_criterion_invalid')
        result[use]=dict(metric=metric,threshold=threshold)
    return result


def qualification_plan(opportunity, side, frame, models, acceptance=None, *, tolerances=None, payoff=None):
    if not isinstance(opportunity,str) or not 1<=len(opportunity.strip())<=120 or side not in ('long','short'):
        raise TradingBoundaryError('trade_qualification_opportunity_invalid')
    rules={**DEFAULT_TOLERANCES,**(tolerances or {})}
    if set(rules)!=set(DEFAULT_TOLERANCES) or any(type(x) not in (int,float) or not math.isfinite(x) or x<=0 for x in rules.values()):
        raise TradingBoundaryError('trade_qualification_tolerances_invalid')
    if not 0<rules['pathAgreement']<1 or rules['volatilityRatio']<1:
        raise TradingBoundaryError('trade_qualification_tolerances_invalid')
    common=_criteria(acceptance,{use for spec in COMPONENTS.values() for use in qualification_uses(spec)})
    overrides={item['component']:item for item in (models or [])}
    if len(overrides)!=len(models or []) or set(overrides)-set(COMPONENTS):
        raise TradingBoundaryError('trade_qualification_model_or_use_invalid')
    models=[{'component':key,'uses':list(qualification_uses(spec)),**overrides.get(key,{})}
            for key,spec in COMPONENTS.items()]
    choices={}
    for item in models:
        component,uses=item.get('component'),item.get('uses')
        spec=COMPONENTS.get(component)
        if (spec is None or component in choices or not uses
                or len(set(uses))!=len(uses) or set(uses)-set(qualification_uses(spec))):
            raise TradingBoundaryError('trade_qualification_model_or_use_invalid')
        if (item.get('benchmark') and component!='jev.relative'
                or item.get('levels') is not None and component!='jev.barrier'):
            raise TradingBoundaryError('trade_qualification_model_settings_invalid')
        recipe=forecast_recipe(spec,frame,benchmark=(item.get('benchmark') or 'SPY').strip().upper(),
                               levels=item.get('levels'))
        criteria={use:_default_criterion(spec,use,rules) for use in uses}
        for use,criterion in criteria.items():
            if use in common and common[use]['metric']==criterion['metric']:
                criterion['threshold']=common[use]['threshold']
        for use,override in _criteria(item.get('acceptance'),set(uses)).items():
            if override['metric']!=criteria[use]['metric']:
                raise TradingBoundaryError('trade_qualification_criterion_does_not_measure_model_output')
            criteria[use]['threshold']=override['threshold']
        incompatible=spec.reason
        if component in ARCHIVED_VARIANTS:
            incompatible='Archived configuration. This family has one active configuration for trade qualification.'
        if not incompatible and spec.method=='har_rv' and frame!='1Day':
            incompatible='HAR-RV requires daily bars with matching five-minute observations.'
        choices[component]=dict(uses=list(uses),recipe=recipe,criteria=criteria,incompatible=incompatible)
    if not choices:
        raise TradingBoundaryError('trade_qualification_models_required')
    if payoff is not None and not isinstance(payoff,dict):
        raise TradingBoundaryError('trade_qualification_payoff_invalid')
    levels=(payoff or {}).get('levels')
    if levels is not None and (not isinstance(levels,list) or len(levels)!=2
            or not all(type(value) in (int,float) and math.isfinite(value) and value>0 for value in levels)
            or levels[0]==levels[1]):
        raise TradingBoundaryError('trade_qualification_payoff_levels_invalid')
    return dict(rule=RULE,opportunity=opportunity.strip(),side=side,models=choices,tolerances=rules,
                payoff=payoff or {})


def _vote(value, band):
    return int(value>band)-int(value< -band)


def _path(native):
    steps=(native.get('candles') or {}).get('chart',{}).get('steps',[])
    if steps:
        return ([{'timestamp':p['timestamp'],'value':p['mean']} for p in steps],'sampled OHLC mean')
    return (next(iter(native.get('lines',[])),[]),'native price path')


def qualification_trials(result, dataset, i, spec, uses, criteria, rules):
    """The forecast sees only the input prefix. This function scores the withheld actual bars."""
    from app.python_models.workbench_bots import true_range_average

    actual=result['actual']
    metrics=result.get('metrics',{})
    if metrics.get('value') is None or metrics.get('actual') is None:
        return {}
    origin=float(result['origin']['close'])
    terminal=float(actual[-1]['close'])
    h=result['horizon']
    sample=make_example(dataset,result['symbol'],result['timeframe'],i,h)
    if not sample or not sample['targets']:
        return {}
    atr=true_range_average(result['history'],14)
    tick=.01 if origin>=1 else .0001
    atr=max(atr,tick)
    band=sample['threshold']
    native=result['native']; value=native['value']
    scored={}
    for use in uses:
        criterion=criteria[use]
        metric=criterion['metric']
        if metric!=_default_criterion(spec,use,rules)['metric']:
            continue
        trial=dict(metric=metric,actual=metrics['actual'],prediction=value,atr=atr)
        if metric in ('Terminal error in ATR','Path agreement'):
            forecast_return=float(value[1] if spec.task=='quantiles' else value)
            predicted=origin*math.exp(forecast_return)
            actual_vote=_vote(math.log(terminal/origin),band)
            predicted_vote=_vote(forecast_return,band)
            trial.update(predictedPrice=predicted,actualPrice=terminal,predictedDirection=predicted_vote,
                         actualDirection=actual_vote,matchedDirection=predicted_vote==actual_vote)
            if metric=='Terminal error in ATR':
                trial['score']=abs(predicted-terminal)/atr
            else:
                path,path_kind=_path(native)
                if (len(path)!=h or any(not math.isfinite(p['value']) for p in path) or [_timestamp(p['timestamp']) for p in path]!=
                        [_timestamp(row['timestamp']) for row in actual]):
                    continue
                padding=rules['pathPaddingAtr']*atr
                matched=sum(row['low']-padding<=point['value']<=row['high']+padding
                            for row,point in zip(actual,path,strict=True))
                trial.update(score=matched/h,agreeingBars=matched,pathKind=path_kind)
        elif metric=='Category match':
            category=forecast_category(native,spec.task)
            if category is None:
                continue
            trial.update(score=float(category==metrics['actual']),predictedClass=category,
                         actualClass=metrics['actual'])
        elif metric=='Volatility ratio error':
            variance=float(value); realized=float(metrics['actual'])
            if variance<0 or realized<0:
                continue
            floor=tick/origin
            forecast_vol=max(math.sqrt(variance),floor)
            actual_vol=max(math.sqrt(realized),floor)
            ratio=forecast_vol/actual_vol
            trial.update(score=max(ratio,1/ratio),volatilityRatio=ratio,
                         forecastVolatility=forecast_vol,actualVolatility=actual_vol,resolutionFloor=floor)
        elif metric=='Excursion error in ATR':
            predicted=origin*math.exp(float(value))
            observed=origin*math.exp(float(metrics['actual']))
            trial.update(score=abs(predicted-observed)/atr,predictedPrice=predicted,actualPrice=observed)
        elif metric=='Range error':
            trial.update(score=abs(float(value)-float(metrics['actual'])),
                         effectiveThreshold=math.log1p(criterion['threshold']*atr/origin))
        elif metric=='Quantile interval agreement':
            prices=[origin*math.exp(float(x)) for x in value]
            if len(prices)!=3 or not prices[0]<=prices[1]<=prices[2]:
                continue
            width=prices[2]-prices[0]
            limit=rules['quantileWidthAtr']*atr*math.sqrt(h)
            trial.update(score=float(prices[0]<=terminal<=prices[2] and width<=limit),
                         predictedPrices=prices,actualPrice=terminal,intervalWidth=width,maximumWidth=limit)
        elif metric=='Event-time error':
            median=next((index for index,probability in enumerate(value,1) if probability<=.5),h+1)
            event=metrics['actual']
            trial.update(score=abs(median-event),effectiveThreshold=max(1,math.ceil(criterion['threshold']*h)),
                         predictedEventBar=median if median<=h else None,actualEventBar=event if event<=h else None,
                         matchedCensoring=(median<=h)==(event<=h))
        elif metric=='Relative return error':
            candidate=dataset[f"{result['symbol']}/{result['timeframe']}"]
            benchmark=dataset.get(f"SPY/{result['timeframe']}")
            if benchmark is None:
                continue
            closes={float(stamp):float(price) for stamp,price in zip(benchmark['available'],benchmark['close'])}
            prior=[]
            for j in range(i-h,max(-1,i-65),-h):
                start,end=candidate['available'][j],candidate['available'][j+h]
                if start in closes and end in closes:
                    prior.append(math.log(candidate['close'][j+h]/candidate['close'][j])-math.log(closes[end]/closes[start]))
            if len(prior)<2:
                continue
            score=abs(float(value)-float(metrics['actual']))
            trial.update(score=score,effectiveThreshold=criterion['threshold']*float(np.std(prior,ddof=1)),
                         matchedDirection=_vote(value,0)==_vote(metrics['actual'],0))
        else:
            continue
        scored[use]=trial
    return scored


def acceptance_result(trial,criterion):
    if not trial or not criterion or trial['metric']!=criterion['metric'] or not math.isfinite(trial['score']):
        return 'UNAVAILABLE'
    score=trial['score']
    threshold=trial.get('effectiveThreshold',criterion['threshold'])
    if trial['metric'] in ACCURACY_METRICS:
        passed=score>threshold if criterion.get('strict') else score>=threshold
    else:
        passed=score<=threshold
    if criterion.get('requiresDirection'):
        passed=passed and trial.get('matchedDirection',False)
    return 'PASS' if passed and trial.get('matchedCensoring',True) else 'FAIL'


def qualify_trade_forecasts(forecasts, config, events=()):
    from app.python_models.trading_workbench_runs import forecast_configuration

    reports=[]
    plan=config['setup']['tradeQualification']
    statuses={event['slot']:event for event in events}
    for component, choice in plan['models'].items():
        rows=[row for row in forecasts if row.get('component')==component and row.get('modelRecipe')==choice['recipe']
              and row.get('status')=='complete' and row.get('evidenceMode')=='reconstructed' and row.get('actual')
              and (row.get('symbol'),row.get('timeframe'),row.get('horizon'))==
                  (config['symbol'],config['timeframe'],config['horizon'])
              and (not plan.get('inputCutoff') or _timestamp(row['cutoff'])==_timestamp(plan['inputCutoff']))
              and (not plan.get('actualThrough') or (
                  len(row['actual'])==config['horizon']
                  and _timestamp(row['actual'][-1]['availableAfter'])==_timestamp(plan['actualThrough'])))
              and _timestamp(row['cutoff'])<_timestamp(row['actual'][-1]['availableAfter'])<=_timestamp(config['dataCutoff'])]
        identities={item['configurationId']:item for row in rows if (item:=forecast_configuration(row))}
        for use in choice['uses']:
            aligned=[
                dict(row['qualificationTrials'][use],cutoff=row['cutoff'],targetEnd=row['actual'][-1]['availableAfter'],
                     forecastId=row['forecastId'])
                for row in rows if use in row.get('qualificationTrials',{})] if len(identities)==1 else []
            cases=non_overlapping_cases(aligned)
            measure=choice.get('criteria',{}).get(use)
            fallback=statuses.get(f'{component}@1',{})
            reason=choice.get('incompatible') or fallback.get('reason')
            state=('INCOMPATIBLE' if choice.get('incompatible') or fallback.get('status')=='incompatible'
                   else 'EXECUTION_ERROR' if fallback.get('status')=='error' else 'UNAVAILABLE')
            report=dict(rule=RULE,status=state,reason=reason,coverage=len(cases),scheduled=1,
                        component=component,use=use,primitive=COMPONENTS[component].task,
                        criterion=measure,backtestReceiptIds=[row['forecastId'] for row in cases])
            if len(identities)==1:
                report.update(next(iter(identities.values())))
            if cases and len({row['metric'] for row in cases})==1:
                metric=cases[0]['metric']
                case=cases[0]
                score=float(case['score'])
                if math.isfinite(score):
                    report.update(metric=metric,score=score,measurement=case)
                    report['status']=acceptance_result(case,measure)
                    if measure and measure['metric']!=metric:
                        report['reason']='The declared metric differs from the native measure for these cases.'
                    elif not measure:
                        report['reason']='Quant did not declare an absolute passing criterion for this use.'
            reports.append(report)
    return reports


def validate_issued_forecast(row, configuration, observed_at, tolerances=None):
    """Validate the original prediction; incomplete observations never become a failed forecast."""
    from app.python_models.forecast_workbench import _daily_realized_variance, score_observed_component, series
    from app.python_models.trading_forecast_qualification import barrier_hit
    from app.python_models.workbench_bots import true_range_average

    uses={item['use']:item['criterion'] for item in configuration.get('qualifiedUses',[]) if item['status']=='PASS'}
    result=dict(component=row['component'],configurationId=row['configurationId'],forecastId=row['forecastId'],
                cutoff=row['cutoff'],outcomes=[])
    if row.get('evidenceMode')!='issued' or not row.get('targetAvailability'):
        return dict(result,status='UNAVAILABLE')
    target_dates=[_timestamp(value) for value in row['targetAvailability']]
    moment=_timestamp(observed_at)
    if not uses or len(target_dates)!=row['horizon'] or target_dates!=sorted(set(target_dates)):
        return dict(result,status='UNAVAILABLE',reason='The issued forecast has invalid targets or acceptance rules.')
    completed=sum(value<=moment for value in target_dates)
    if not completed:
        return dict(result,status='AWAITING_MATURITY')
    target_end=target_dates[-1]
    symbol,frame=(row[key] for key in ('symbol','timeframe'))
    native=COMPONENTS[row['component']]
    if completed<len(target_dates) and native.task not in ('ohlc','sequence','barrier','time_event'):
        return dict(result,status='AWAITING_MATURITY')
    needed=[symbol]
    if native.task=='excess':
        needed.append('SPY')
    question=row['modelRecipe'].get('marketQuestion',{})
    if native.task=='relative' and question.get('benchmark'):
        needed.append(question['benchmark'])
    database_at=target_dates[completed-1]
    dataset={f'{key}/{frame}':series(key,frame,database_at.isoformat()) for key in dict.fromkeys(needed)}
    data=dataset[f'{symbol}/{frame}']
    i=int(np.searchsorted(data['available'],_timestamp(row['cutoff']).timestamp(),side='left'))
    if i>=len(data['rows']) or _timestamp(data['rows'][i]['availableAfter'])!=_timestamp(row['cutoff']):
        return dict(result,status='UNAVAILABLE',reason='The issued origin was absent from the observed series.')
    actual=data['rows'][i+1:i+1+row['horizon']]
    if [_timestamp(bar['availableAfter']) for bar in actual]!=target_dates[:completed] or (
            [_timestamp(bar['timestamp']) for bar in actual]!=[_timestamp(x) for x in row['targets'][:completed]]):
        return dict(result,status='UNAVAILABLE',reason='The completed target bars did not align with the issued forecast.')
    history=row['history']
    first=max(0,i-len(history)+1)
    if [_timestamp(bar['availableAfter']) for bar in data['rows'][first:i+1]]!=[
            _timestamp(bar['availableAfter']) for bar in history]:
        return dict(result,status='UNAVAILABLE',reason='The observed source does not align to the retained input bars.')
    if data['rows'][first:i+1]!=history:
        data={**data,'rows':data['rows'][:first]+history+data['rows'][i+1:]}
        for field in ('open','high','low','close','volume'):
            data[field]=np.concatenate((data[field][:first],[bar[field] for bar in history],data[field][i+1:]))
        dataset[f'{symbol}/{frame}']=data
    if completed<len(target_dates):
        trials={}
        prediction=row['native']
        if native.task in ('ohlc','sequence'):
            path,_=_path(prediction)
            if len(path)==row['horizon'] and all(math.isfinite(point['value']) for point in path) and (
                    [_timestamp(point['timestamp']) for point in path]==[_timestamp(x) for x in row['targets']]):
                origin=row['origin']['close']
                atr=max(true_range_average(row['history'],14),.01 if origin>=1 else .0001)
                pad=(tolerances or DEFAULT_TOLERANCES)['pathPaddingAtr']*atr
                matches=sum(bar['low']-pad<=point['value']<=bar['high']+pad
                            for bar,point in zip(actual,path))
                maximum=(matches+row['horizon']-completed)/row['horizon']
                result.update(completedBars=completed,agreeingBars=matches,maximumAgreement=maximum)
                criterion=uses.get('return',{})
                threshold=criterion.get('threshold')
                if criterion.get('metric')=='Path agreement' and threshold is not None and (
                        maximum<threshold or criterion.get('strict') and maximum==threshold):
                    trials['return']=dict(metric='Path agreement',score=maximum,agreeingBars=matches,
                                          completedBars=completed,maximumAgreement=maximum,matchedDirection=True)
        elif native.task=='barrier':
            levels=prediction.get('levels') or []
            if len(levels)==2:
                outcome,index=barrier_hit(actual,*sorted(levels))
                category=forecast_category(prediction,'barrier')
                if index is not None and outcome is not None and category is not None:
                    trials['barrier']=dict(metric='Category match',score=float(category==outcome),
                                           actualClass=outcome,predictedClass=category,firstHitBar=index)
        else:
            closes=[bar['close'] for bar in row['history'][-65:]]
            if len(closes)==65:
                sigma=max(float(np.diff(np.log(closes)).std(ddof=1)),1e-6)
                band=max(.004,sigma*math.sqrt(row['horizon']))
                event=next((index for index,bar in enumerate(actual,1)
                            if abs(math.log(bar['close']/closes[-1]))>=band),None)
                if event:
                    median=next((index for index,p in enumerate(prediction['value'],1) if p<=.5),row['horizon']+1)
                    criterion=uses.get('time_event',{})
                    if criterion.get('metric')=='Event-time error':
                        trials['time_event']=dict(metric='Event-time error',score=abs(median-event),
                            effectiveThreshold=max(1,math.ceil(criterion['threshold']*row['horizon'])),
                            predictedEventBar=median if median<=row['horizon'] else None,
                            actualEventBar=event,matchedCensoring=median<=row['horizon'])
        if not trials:
            return dict(result,status='AWAITING_MATURITY')
        result['outcomes']=[dict(use=use,status=acceptance_result(trial,uses.get(use)),criterion=uses[use],
                                 measurement=trial) for use,trial in trials.items() if use in uses]
        return dict(result,status='EVALUATED',through=database_at.isoformat(),completedEarly=True)
    evaluated=dict(row,actual=actual)
    realized=(_daily_realized_variance(symbol,database_at.isoformat()) if native.method=='har_rv' else None)
    score_observed_component(evaluated,dataset,i,realized_days=realized)
    trials=qualification_trials(evaluated,dataset,i,native,uses,uses,tolerances or DEFAULT_TOLERANCES)
    result['outcomes']=[dict(use=use,status=acceptance_result(trials.get(use),rule),
                            criterion=rule,measurement=trials.get(use)) for use,rule in uses.items()]
    status='EVALUATED' if any(outcome['status'] in ('PASS','FAIL') for outcome in result['outcomes']) else 'UNAVAILABLE'
    return dict(result,status=status,through=target_end.isoformat())
