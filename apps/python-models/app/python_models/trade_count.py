# Entity: Trading
# Relationship: Sums verified position contributions and connects their signed total to bounded investment management.

from datetime import datetime
from decimal import Decimal
from math import floor, fsum, isfinite

from app.python_models.forecast_components import COMPONENTS, supports_position_count
from app.python_models.frogtrader_agreement import SCORING_VERSION, answer, fit_criterion_valid, kronos_count_path, measured_fit, sign

COUNT_PROJECTION = 'position-count.adaptive.v1'


def timestamp(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError('Market evidence requires a timezone.')
    return result


def count_kind(component, criterion):
    spec = COMPONENTS.get(component)
    if spec and supports_position_count(spec) and fit_criterion_valid(criterion) and criterion['component']==component:
        return 'directional'
    return None


def qualified_trade_evidence(configurations, observations, side, *, payoff=None, validations=()):
    if side not in ('long','short','buy','sell'):
        return []
    exposure = -1 if side in ('short','sell') else 1
    current = {}
    for row in observations:
        if row.get('status')!='complete' or row.get('evidenceMode')!='issued' or not row.get('issuedAt'):
            continue
        key = row['configurationId']
        if key not in current or timestamp(row['cutoff']) > timestamp(current[key]['cutoff']):
            current[key] = row

    receipts = {}
    for validation in validations:
        receipts.setdefault(validation['configurationId'], []).append(validation)

    groups = {}
    for config in configurations:
        initial = config.get('initialFit') or {}
        criterion = initial.get('criterion')
        model = config['component']
        if not count_kind(model,criterion):
            continue
        row = current.get(config['configurationId'])
        if not row or any(row.get(k)!=config.get(k) for k in ('component','symbol','timeframe',
                                                             'horizon','marketData','modelRecipe')):
            continue
        frame, h = row['timeframe'], row['horizon']
        cutoff = timestamp(row['cutoff'])
        ends = list(map(timestamp,row.get('targetAvailability',())))
        starts = list(map(timestamp,row.get('targets',())))
        if (not ends or h != len(ends) or h != len(starts) or ends != sorted(set(ends)) or starts != sorted(set(starts))
                or not cutoff <= timestamp(row['issuedAt']) < ends[0]):
            continue
        if (criterion['symbol'],criterion['frame'],criterion['horizon']) != (row['symbol'],frame,h):
            continue
        key = (frame,h,cutoff,tuple(starts),tuple(ends))
        members = groups.setdefault(key,{})
        if model in members:
            continue
        try:
            predicted = answer(row)
        except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
            continue
        if predicted is None:
            continue
        history = receipts.get(config['configurationId'],())
        path = kronos_count_path(row,criterion.get('countPathHorizon'))
        if criterion.get('countPathHorizon') and not path:
            continue
        fit = measured_fit(initial,history,criterion,as_of=row['cutoff'])
        vote, native_answer = predicted
        position_vote = exposure * vote
        members[model] = dict(component=model,configurationId=config['configurationId'],
             forecastId=row['forecastId'],family=COMPONENTS[model].family,use=initial['use'],countKind='directional',
             origin=cutoff.isoformat(),referencePrice=row['history'][-1]['close'],prediction=native_answer,vote=position_vote,**fit,
             contribution=position_vote*(fit['fitFactor'] or 0.0))
        if path:
            future = []
            for lead,(previous,step) in enumerate(zip(path,path[1:]),2):
                lead_vote = exposure*sign(step['close']-previous['close'])
                weight = criterion.get('countPathDecay',.5)**(lead-1)
                lead_fit = measured_fit(initial,history,criterion,as_of=row['cutoff'],lead=lead)
                future.append(dict(lead=lead,target=step['target'],availableAfter=step['availableAfter'],
                                   vote=lead_vote,distanceWeight=weight,
                                   contribution=weight*lead_vote*(lead_fit['fitFactor'] or 0.0),**lead_fit))
            members[model]['futureVotes'] = future

    evidence = []
    latest = {}
    for frame,h,cutoff,_,_ in groups:
        latest[frame,h] = max(cutoff,latest.get((frame,h),cutoff))
    for (frame,h,cutoff,starts,ends),members in groups.items():
        if cutoff != latest[frame,h]:
            continue
        votes = list(members.values())
        immediate = fsum(v['contribution'] for v in votes)
        kronos = members.get('kronos-mini.ohlc') or {}
        future = kronos.get('futureVotes',[])
        later = fsum(v['contribution'] for v in future)
        kronos_now = kronos.get('contribution',0.0)
        count = immediate if votes else None
        investment = fsum((immediate,later)) if votes else None
        candles = [dict(target=t.isoformat(),availableAfter=end.isoformat(),votes=[],
                        count=None,directionalCount=None,volatilityCount=None,investmentCount=None)
                   for t,end in zip(starts,ends,strict=True)]
        candles[-1].update(count=count,directionalCount=count,investmentCount=investment,votes=votes)
        evidence.append(dict(timeframe=frame,horizon=h,cutoff=cutoff.isoformat(),candles=candles,
             target=starts[-1].isoformat(),availableAfter=ends[-1].isoformat(),votes=votes,
             directionalCount=count,volatilityCount=None,investmentCount=investment,count=count,
             referencePrice=votes[0]['referencePrice'] if votes else None,
             kronosImmediateContribution=float(kronos_now),kronosFutureContribution=float(later),
             kronosTotalContribution=float(kronos_now+later),kronosFutureVotes=future,
             decisionScope=(payoff or {}).get('decisionScope','position'),
             countProjection=COUNT_PROJECTION,scoringVersion=SCORING_VERSION,
             supporting=sum(v['vote']>0 for v in votes),opposing=sum(v['vote']<0 for v in votes),
             neutral=sum(v['vote']==0 for v in votes),participating=len(votes),
             sizeEvidence=[],managementEvidence=[],unavailableModels=[],intervalModels=[],referenceModels=[]))
    return evidence


def confidence_quantity(base, maximum, count, participating, side, *, directional_count=None, reference_price=None,
                        base_investment=None):
    supported = type(count) in (int,float) and isfinite(count)
    multiplier = max(Decimal(0),Decimal(1)+Decimal(str(count))) if supported else Decimal(1)
    price = Decimal(str(reference_price)) if reference_price is not None else None
    basis = Decimal(str(base_investment)) if base_investment is not None else Decimal(str(base))*price if price else None
    units = basis/price if basis is not None and price else Decimal(str(base)) if base is not None else None
    requested = units*multiplier if units is not None else None
    quantity = None if requested is None else floor(min(Decimal(str(maximum)),requested) if maximum is not None else requested)
    return dict(baseQuantity=base,maximumQuantity=maximum,count=count,directionalCount=directional_count,
                participating=participating,side=side,multiplier=float(multiplier),quantity=quantity,
                status='below_executable_quantity' if quantity==0 else 'sized' if supported else 'original_size',
                referencePrice=reference_price,requestedQuantity=float(requested) if requested is not None else None,
                baseInvestmentUsd=float(basis) if basis is not None else None,
                requestedInvestmentUsd=float(basis*multiplier) if basis is not None else None)


def opening_size_preview(result, base, maximum, *, base_investment=None):
    evidence = next(iter(result.get('forecastEvidence', ())), {})
    supported = (evidence.get('countProjection') == COUNT_PROJECTION
                 and evidence.get('decisionScope', 'position') == 'position')
    price=evidence.get('referencePrice')
    if base_investment is not None and price:
        base=floor(Decimal(str(base_investment))/Decimal(str(price)))
    sizing = confidence_quantity(base, maximum, evidence.get('investmentCount') if supported else None,
        evidence.get('sizingPopulation', evidence.get('participating', 0)), result.get('tradeSide', 'buy'),
        directional_count=evidence.get('directionalCount') if supported else None,
        reference_price=price,base_investment=base_investment)
    return dict(sizing, riskMeasurements=evidence.get('sizeEvidence', []),
                populationVersion=evidence.get('populationVersion'))


def investment_addition(base_investment, invested, pending_investment, directional_count, sizing_count):
    """Return the dollar target and additional dollars before instrument sizing."""
    if directional_count is None or directional_count<=0 or sizing_count is None or sizing_count<=0:
        return Decimal(0), Decimal(0)
    target = Decimal(str(base_investment))*Decimal(str(sizing_count))
    additional = target-Decimal(str(invested))-Decimal(str(pending_investment))
    return target, max(Decimal(0),additional)


def count_diagnostics(history, validations, current, side):
    resolved = {(r['forecastId'],o['measurement'].get('lead',1)):o['measurement'] for r in validations if r.get('scoringVersion')==SCORING_VERSION
                for o in r.get('outcomes',())}
    counted = {}
    weights = {}
    for group in (*current, *(g for event in history for g in event.get('evidence',()))):
        if group.get('countProjection')!=COUNT_PROJECTION:
            continue
        for vote in group['votes']:
            counted[vote['forecastId']] = (group,vote)
    totals = {}
    for fid,(group,vote) in counted.items():
        component,frame,h = vote['component'],group['timeframe'],group['horizon']
        row = totals.setdefault((component,frame,h),dict(component=component,timeframe=frame,lead=h,
                                             correct=0,incorrect=0,neutral=0,unresolved=0))
        actual = resolved.get((fid,1))
        row['neutral'] += vote['vote']==0
        row['unresolved' if actual is None else 'correct' if actual['prediction']==actual['actual'] else 'incorrect'] += 1
        weights.setdefault((component,frame),{})[group['cutoff']] = vote['fitFactor']
    return dict(byLead=list(totals.values()),correlations=[],outcomes=[],
                fitHistory=[dict(component=model,timeframe=frame,points=[
                    dict(origin=at,fitFactor=value) for at,value in sorted(points.items())])
                            for (model,frame),points in weights.items()])


def count_threshold_settings(settings=None):
    """Validate the pinned manual defaults and the two independent calibration windows."""
    settings = {} if settings is None else settings
    if not isinstance(settings,dict) or set(settings)-{'exit','pyramid'}:
        raise ValueError('Invalid action threshold settings.')
    result = {}
    for action, default in (('exit',-.5),('pyramid',1.0)):
        config = dict(mode='adaptive',manual=default,historyLength=30,halfLife=15)
        selected = settings.get(action,{})
        if not isinstance(selected,dict) or set(selected)-config.keys():
            raise ValueError(f'Invalid {action} threshold settings.')
        config.update(selected)
        value,history,half = config['manual'],config['historyLength'],config['halfLife']
        if (config['mode'] not in ('adaptive','manual')
                or type(value) not in (int,float) or not isfinite(value)
                or (value>0 if action=='exit' else value<=0)
                or type(history) is not int or history<=0
                or (half is not None and (type(half) not in (int,float) or not isfinite(half) or half<=0))):
            raise ValueError(f'Invalid {action} threshold settings.')
        result[action] = config
    return result


def action_thresholds(settings, history, as_of, *, previous=None):
    """Choose thresholds on uniquely resolved prior market steps and their as-issued Counts."""
    now = timestamp(as_of)
    resolved = {}
    for row in history:
        cutoff, settled = timestamp(row['cutoff']),timestamp(row['resolvedAt'])
        if cutoff < settled <= now:
            resolved.setdefault(cutoff,row)
    ordered = [resolved[key] for key in sorted(resolved)]
    result = {}
    for action, config in settings.items():
        sample = ordered[-config['historyLength']:]
        half = config['halfLife']
        field = 'directionalCount' if action=='exit' else 'investmentCount'
        prior = (previous or {}).get(action) or {}
        last_valid = prior.get('lastCalibrated')
        calibratable = lambda value: type(value) in (int,float) and isfinite(value) and (
            value<0 if action=='exit' else value>0)
        if not calibratable(last_valid) or prior.get('updatedAt') and timestamp(prior['updatedAt'])>now:
            last_valid = None
        rows = []
        for age,row in enumerate(reversed(sample)):
            immediate = row.get('directionalCount')
            value = row.get(field)
            if type(value) not in (int,float) or not isfinite(value):
                continue
            if action=='pyramid' and (type(immediate) not in (int,float) or not isfinite(immediate) or immediate<=0):
                continue
            advantage = row.get(action+'Advantage')
            if type(advantage) not in (int,float) or not isfinite(advantage):
                continue
            share = 1.0 if half is None else 2**(-age/half)
            rows.append((value,advantage,share))
        decision = dict(value=config['manual'],status='manual' if config['mode']=='manual' else 'unsupported',
                        score=None,decisionSteps=len(sample),eligible=len(rows),
                        lastCalibrated=last_valid,updatedAt=prior.get('updatedAt') if last_valid is not None else None)
        if config['mode']=='adaptive':
            if last_valid is not None:
                decision.update(value=last_valid,status='stale')
            denominator = fsum(r[2] for r in rows)
            candidates = {x[0] for x in rows if calibratable(x[0])}
            candidates.update(x for x in (config['manual'],last_valid) if calibratable(x))
            best_score = 0.0
            for threshold in sorted(candidates,reverse=action=='pyramid') if denominator else ():
                if action=='exit':
                    included = (a*w for value,a,w in rows if calibratable(value) and value<=threshold)
                else:
                    included = (a*w for value,a,w in rows if calibratable(value) and value>=threshold)
                score = fsum(included)/denominator
                if score>best_score:
                    best_score = score
                    decision.update(value=threshold,status='calibrated',score=score,
                                    lastCalibrated=threshold,updatedAt=as_of)
        result[action] = decision
    return result


def resolve_count_step(step, bar, *, limit_fill, stop_fill):
    """Grade one decision on its next completed bar using the replay's execution rules."""
    at = bar['availableAfter']
    if timestamp(at)<=timestamp(step['cutoff']):
        return None
    row = {**step,'resolvedAt':at,'exitAdvantage':None,'pyramidAdvantage':None}
    if not step.get('held') or step.get('mandatoryExit') or not step.get('target') or timestamp(step['target'])!=timestamp(bar['timestamp']):
        return row
    if any(type(bar.get(k)) not in (int,float) or not isfinite(bar[k]) or bar[k]<=0 for k in ('open','high','low','close')):
        return row
    held,initial = step['held'],step['initialInvestment']
    if initial<=0:
        return row
    side = 1 if held>0 else -1
    qty = abs(held)
    close_side,add_side = ('sell','buy') if side>0 else ('buy','sell')
    o,h,l,end = (bar[k] for k in ('open','high','low','close'))
    fee = step['feeRate']
    stop = step.get('stop')
    retained_stop = stop_fill(stop,close_side,o,h,l) if stop is not None else None
    retained = qty*(side*(retained_stop if retained_stop is not None else end)
                    -(fee*retained_stop if retained_stop is not None else 0))

    def order_price(order, direction):
        if order is not None:
            return limit_fill(order['limit'],direction,o,h,l) if order.get('limit') is not None else o
        return None

    exit_order = step.get('exitOrder')
    close = order_price(exit_order,close_side)
    if close is not None:
        row['exitAdvantage'] = (qty*close*(side-fee)-retained)/initial
    order = step.get('addOrder')
    if not order:
        return row
    add = order_price(order,add_side)
    if add is None or retained_stop==o:
        row['pyramidAdvantage']=0.0
        return row
    # Intrabar OHLC cannot order an add and a protective stop when both may have triggered.
    if retained_stop is not None and add!=o:
        return row
    after_stop = retained_stop
    if step.get('stopDistance'):
        new = round(add-side*step['stopDistance'],2)
        if new>0:
            if stop is not None:
                new = max(stop,new) if side>0 else min(stop,new)
            after_stop = stop_fill(new,close_side,o,h,l)
            if after_stop is not None and add!=o:
                return row
    shares = order['quantity']
    reached = after_stop if after_stop is not None else end
    with_add = (qty+shares)*(side*reached-(fee*reached if after_stop is not None else 0))
    row['pyramidAdvantage'] = (with_add-retained-shares*add*(side+fee))/initial
    return row


def confidence_management(directional_count, *, held, can_manage, strategy_allows_add, decision_scope='position',
                          investment_count=None, thresholds=None, exits_enabled=True):
    if not held:
        return None
    exit_threshold = thresholds['exit']['value'] if thresholds else -.5
    pyramid_threshold = thresholds['pyramid']['value'] if thresholds else 1.0
    if can_manage and directional_count is not None:
        if exits_enabled and directional_count<0 and directional_count<=exit_threshold and decision_scope=='position':
            return 'EXIT'
        if (directional_count>0 and investment_count is not None
                and investment_count>=pyramid_threshold and strategy_allows_add):
            return 'PYRAMID'
    return 'STAY'
