# Entity: Trading
# Relationship: Runs Quant's causal historical forecast and settles Trader's issued forecast against its matching target.

from app.python_models.forecast_components import ACTIVE_DIRECTIONAL_MODELS, COMPONENTS, KRONOS_COUNT_HORIZON, forecast_recipe, supports_position_count
from app.python_models.frogtrader_agreement import (FIT_HALF_LIFE, FIT_RESULTS, POSITION_HORIZON, SCORING_VERSION, fit_criterion_valid,
    fit_parameters_valid, kronos_count_path, kronos_future_directions, measured_fit, resolved_answer, sign)
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast import _timestamp

RULE = SCORING_VERSION


def qualification_plan(opportunity, side, frame, *, payoff=None, symbol=None,
                       fit_window=FIT_RESULTS, fit_half_life=FIT_HALF_LIFE,
                       thresholds=None, kronos=None, management=None, model_ids=None):
    if not isinstance(opportunity,str) or not 1<=len(opportunity.strip())<=120 or side not in ('long','short'):
        raise TradingBoundaryError('trade_qualification_opportunity_invalid')
    payoff = payoff or {}
    if not isinstance(payoff,dict) or payoff.get('decisionScope','position') not in ('position','add'):
        raise TradingBoundaryError('trade_qualification_payoff_invalid')
    if not fit_parameters_valid(fit_window,fit_half_life):
        raise TradingBoundaryError('trade_fitness_parameters_invalid')
    from app.python_models.trade_count import count_threshold_settings

    if management is not None:
        from math import isfinite

        if (not isinstance(management,dict) or set(management)-{'entry','exit','pyramid','baseInvestmentUsd'}
                or any(type(management.get(key,default)) is not bool
                       for key,default in (('entry',False),('exit',True),('pyramid',True)))):
            raise TradingBoundaryError('trade_count_management_settings_invalid')
        base = management.get('baseInvestmentUsd')
        if base is not None and (type(base) not in (int,float) or not isfinite(base) or not 0<base<=1e8):
            raise TradingBoundaryError('trade_count_base_investment_invalid')
    try:
        thresholds=count_threshold_settings(thresholds)
    except ValueError as error:
        raise TradingBoundaryError(str(error)) from error
    kronos={} if kronos is None else kronos
    if not isinstance(kronos,dict) or set(kronos)-{'horizon','decay'}:
        raise TradingBoundaryError('trade_kronos_count_settings_invalid')
    path_length,decay=kronos.get('horizon',KRONOS_COUNT_HORIZON),kronos.get('decay',.5)
    if (type(path_length) is not int or not 1<=path_length<=64 or type(decay) not in (int,float)
            or not 0<=decay<1):
        raise TradingBoundaryError('trade_kronos_count_settings_invalid')
    choices = {}
    for key in ACTIVE_DIRECTIONAL_MODELS:
        spec=COMPONENTS[key]
        if not supports_position_count(spec):
            continue
        criterion = dict(scoringVersion=SCORING_VERSION, symbol=symbol, component=key,
                         frame=frame, horizon=POSITION_HORIZON, fitWindow=fit_window, fitHalfLife=fit_half_life)
        if key == 'kronos-mini.ohlc':
            criterion.update(countPathHorizon=path_length,countPathDecay=decay)
        choices[key] = dict(uses=[spec.task], recipe=forecast_recipe(spec,frame), incompatible=None,
                            criteria={spec.task:criterion})
    if model_ids is not None:
        if (not isinstance(model_ids,list) or not model_ids or any(not isinstance(key,str) or key not in choices for key in model_ids)
                or len(model_ids)!=len(set(model_ids))):
            raise TradingBoundaryError('Select at least one eligible Confidence Count model.')
        choices = {key:choice for key,choice in choices.items() if key in model_ids}
    result = dict(rule=RULE,opportunity=opportunity.strip(),side=side,models=choices,payoff=payoff,thresholds=thresholds)
    if management is not None:
        result['management'] = {'entry':False,'exit':True,'pyramid':True,**management}
    return result


def count_outcomes(row, criterion, use, observed):
    """Grade only dated observations matching the issued prediction and its own forecast lead."""
    by_end = {_timestamp(bar['availableAfter']):bar for bar in observed}
    first = by_end.get(_timestamp(row['targetAvailability'][0]))
    path = kronos_count_path(row,criterion.get('countPathHorizon'))
    if criterion.get('countPathHorizon') and not path:
        return []
    measurement = resolved_answer(dict(row,actual=[first])) if first else None
    outcomes = [dict(use=use,criterion=criterion,measurement=dict(measurement,lead=1))] if measurement else []
    for lead,previous,step,predicted in kronos_future_directions(path):
        before = by_end.get(_timestamp(previous['availableAfter']))
        after = by_end.get(_timestamp(step['availableAfter']))
        if (not before or not after
                or _timestamp(before['timestamp'])!=_timestamp(previous['target'])
                or _timestamp(after['timestamp'])!=_timestamp(step['target'])):
            continue
        realized = sign(after['close']-before['close'])
        value = dict(scoringVersion=SCORING_VERSION,lead=lead,vote=predicted,prediction=predicted,
                     actual=realized,through=step['availableAfter'],target=step['target'])
        outcomes.append(dict(use=use,criterion=criterion,measurement=value))
    return outcomes


def bootstrap_receipts(row, frozen, choice, *, saved=None):
    """Run a fresh chronological backtest on the Quant snapshot and retain resolved answers."""
    from app.python_models.forecast_workbench import run_component

    use, = choice['uses']
    criterion = choice['criteria'][use]
    symbol, frame, horizon, component = (row[k] for k in ('symbol','timeframe','horizon','component'))
    observed = frozen['series'][symbol]['rows']
    path_length = criterion.get('countPathHorizon',1)
    if len(observed) <= horizon:
        return []
    through = observed[-1]['availableAfter']
    first = max(0,len(observed)-criterion.get('fitWindow', FIT_RESULTS)-path_length)
    receipts = []
    earlier={_timestamp(r['cutoff']):r for r in choice.get('previousFit',[]) if
             r.get('cutoff') and r.get('modelRecipe')==choice['recipe'] and r.get('scoringVersion')==SCORING_VERSION}
    latest = None
    for i in range(first,len(observed)-1):
        cutoff = observed[i]['availableAfter']
        settings = {'count_path_horizon':path_length} if 'countPathHorizon' in criterion else {}
        if saved is None:
            replay = run_component(symbol,frame,horizon,component,'current',through,decision_cutoff=cutoff,
                                   frozen_market=frozen,**settings)
        else:
            replay=saved.get(_timestamp(cutoff))
            if not replay:
                prior=earlier.get(_timestamp(cutoff))
                if prior:
                    outcomes=[o for o in prior.get('outcomes',[]) if o.get('use')==use and o.get('criterion')==criterion
                              and _timestamp(o['measurement']['through'])<=_timestamp(through)]
                    if outcomes: receipts.append(dict(prior,outcomes=outcomes))
                continue
            origin=replay.get('origin') or {}
            if any(origin.get(k)!=observed[i].get(k) for k in ('open','high','low','close','volume')): continue
            if _timestamp(replay['targets'][0])!=_timestamp(observed[i+1]['timestamp']): continue
            if settings and not kronos_count_path(replay,path_length): continue
        if (replay['status']!='complete' or replay['modelRecipe']!=choice['recipe']
                or _timestamp(replay['cutoff'])!=_timestamp(cutoff)):
            continue
        actual = observed[i+1:i+1+path_length]
        outcomes = count_outcomes(replay,criterion,use,actual)
        provider = replay['native'].get('detail',{}).get('resolvedModel')
        receipts.append(dict(symbol=symbol,component=component,modelRecipe=replay['modelRecipe'],
            forecastId=replay.get('forecastId') or f'{component}/{cutoff}',cutoff=cutoff,issuedAt=replay.get('issuedAt') or cutoff,scoringVersion=SCORING_VERSION,
            resolvedModel=provider,outcomes=outcomes))
        latest = dict(forecast={k:replay[k] for k in ('native','normalized','modelRecipe','marketData','origin','history',
                         'targets','targetAvailability')}, actual=actual[:horizon])
    if latest is None:
        return []
    # Never seed a pinned provider with answers from a different resolved revision.
    receipts = [r for r in receipts if r['resolvedModel']==receipts[-1]['resolvedModel']]
    receipts[-1].update(latest)
    return receipts


def initial_trade_fits(forecasts, config, events=()):
    from app.python_models.trading_workbench_runs import forecast_configuration

    plan=config['setup']['tradeQualification']
    if plan.get('rule')!=RULE:
        return []
    by_component={row['component']:row for row in forecasts if row.get('status')=='complete'
                  and row.get('evidenceMode')=='reconstructed' and row.get('actual')
                  and (row['symbol'],row['timeframe'],row['horizon'])==(config['symbol'],config['timeframe'],config['horizon'])
                  and row.get('bootstrapThrough')
                  and _timestamp(row['bootstrapThrough'])==_timestamp(plan['actualThrough'])}
    statuses={event['slot']:event for event in events}
    reports=[]
    for component, choice in plan['models'].items():
        use,=choice['uses']
        recipe=choice['recipe']
        row=by_component.get(component) or {}
        if row.get('modelRecipe')!=recipe:
            row={}
        measurement=next((x['measurement'] for r in reversed(row.get('fitnessReceipts',[]))
                          if r.get('scoringVersion')==SCORING_VERSION for x in r['outcomes']
                          if x['measurement'].get('lead',1)==1),None)
        scope=dict(component=component,symbol=config['symbol'],timeframe=config['timeframe'],horizon=config['horizon'],
                   modelRecipe=recipe,marketData=dict(symbol=config['symbol'],timeframe=config['timeframe'],
                                                     feed='iex',adjustment='raw'))
        report=forecast_configuration(row or scope)
        criterion=choice['criteria'][use]
        receipts=[{k:v for k,v in r.items() if k not in ('forecast','actual')} for r in row.get('fitnessReceipts',[])]
        fit=measured_fit(dict(criterion=criterion,modelRecipe=recipe),receipts,criterion,as_of=plan['actualThrough'])
        report.update(rule=RULE,use=use,criterion=choice['criteria'][use],measurement=measurement,
                      cutoff=plan['inputCutoff'],through=plan['actualThrough'],
                      status='MEASURED' if fit['resolved'] else 'INCOMPATIBLE' if choice['incompatible'] else 'PROVISIONAL',
                      reason=choice['incompatible'] or statuses.get(component+'@1',{}).get('reason'),
                      fitnessReceipts=receipts,**fit)
        reports.append(report)
    return reports


def validate_issued_forecast(row, configuration, observed_at):
    """Resolve only dated observations matching the original issue and native target interval."""
    from app.python_models.forecast_workbench import series

    initial = configuration.get('initialFit') or {}
    criterion = initial.get('criterion')
    result = dict(component=row['component'], configurationId=row['configurationId'],
                  forecastId=row['forecastId'], symbol=row.get('symbol'), modelRecipe=row.get('modelRecipe'),
                  cutoff=row['cutoff'], issuedAt=row.get('issuedAt'), outcomes=[], scoringVersion=SCORING_VERSION)
    if (not fit_criterion_valid(criterion) or row.get('evidenceMode')!='issued' or not row.get('issuedAt')
            or any(row.get(k)!=configuration.get(k) for k in ('component','symbol','timeframe','horizon',
                                                             'marketData','modelRecipe'))):
        return dict(result,status='UNAVAILABLE')
    path = kronos_count_path(row,criterion.get('countPathHorizon'))
    if criterion.get('countPathHorizon') and not path:
        return dict(result,status='UNAVAILABLE')
    ends = [_timestamp(step['availableAfter']) for step in path] if path else list(map(_timestamp,row.get('targetAvailability',())))
    if not ends or not _timestamp(row['cutoff'])<=_timestamp(row['issuedAt'])<ends[0]:
        return dict(result,status='UNAVAILABLE')
    mature = [end for end in ends if end<=_timestamp(observed_at)]
    if not mature:
        return dict(result,status='AWAITING_MATURITY')
    through = mature[-1].isoformat()
    observations = series(row['symbol'],row['timeframe'],through)['rows']
    if not observations or _timestamp(observations[-1]['availableAfter'])<mature[-1]:
        return dict(result,status='UNAVAILABLE')
    outcomes = count_outcomes(row,criterion,initial['use'],observations)
    status = 'EVALUATED' if len(mature)==len(ends) else 'PARTIALLY_EVALUATED'
    return dict(result,status=status,through=through,outcomes=outcomes)
