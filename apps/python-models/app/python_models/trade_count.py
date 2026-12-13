# Entity: Trading
# Relationship: Sums verified position contributions, retains their market direction, and connects the position total to bounded investment management.
# Entity: Confidence Count
# Relationship: Weights eligible forecast votes by measured fit and uses count thresholds to calculate sizing and position management decisions.
# Entity: Kronos
# Relationship: Converts eligible forecast path steps into distance-weighted future votes using each lead's measured fit.

from datetime import datetime
from decimal import Decimal
from math import floor, fsum, isclose, isfinite
from zoneinfo import ZoneInfo

from app.python_models.forecast_components import COMPONENTS, supports_position_count
from app.python_models.frogtrader_agreement import (SCORING_VERSION, answer, fit_criterion_valid, kronos_count_path,
    kronos_future_directions, measured_fit)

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
        history = receipts.get(config['configurationId'],())
        path = kronos_count_path(row,criterion.get('countPathHorizon'))
        if criterion.get('countPathHorizon') and not path:
            continue
        if predicted is None and not path:
            continue
        member = {}
        if predicted is not None:
            fit = measured_fit(initial,history,criterion,as_of=row['cutoff'])
            vote, native_answer = predicted
            position_vote = exposure * vote
            member = dict(component=model,configurationId=config['configurationId'],
                 forecastId=row['forecastId'],family=COMPONENTS[model].family,use=initial['use'],countKind='directional',
                 origin=cutoff.isoformat(),referencePrice=row['history'][-1]['close'],prediction=native_answer,vote=position_vote,**fit,
                 contribution=position_vote*(fit['fitFactor'] or 0.0), marketVote=vote,
                 marketContribution=vote*(fit['fitFactor'] or 0.0))
        if path:
            future = []
            for lead,_,step,direction in kronos_future_directions(path):
                lead_vote = exposure*direction
                weight = criterion.get('countPathDecay',.5)**(lead-1)
                lead_fit = measured_fit(initial,history,criterion,as_of=row['cutoff'],lead=lead)
                future.append(dict(lead=lead,target=step['target'],availableAfter=step['availableAfter'],
                                   vote=lead_vote,distanceWeight=weight,
                                    contribution=weight*lead_vote*(lead_fit['fitFactor'] or 0.0),
                                    marketVote=direction,marketContribution=weight*direction*(lead_fit['fitFactor'] or 0.0),**lead_fit))
            member['futureVotes'] = future
        members[model] = member

    evidence = []
    latest = {}
    for frame,h,cutoff,_,_ in groups:
        latest[frame,h] = max(cutoff,latest.get((frame,h),cutoff))
    for (frame,h,cutoff,starts,ends),members in groups.items():
        if cutoff != latest[frame,h]:
            continue
        votes = [member for member in members.values() if 'vote' in member]
        immediate = fsum(v['contribution'] for v in votes)
        kronos = members.get('kronos-mini.ohlc') or {}
        future = kronos.get('futureVotes',[])
        later = fsum(v['contribution'] for v in future)
        kronos_now = kronos.get('contribution',0.0)
        count = immediate if votes else None
        investment = fsum((immediate,later)) if votes or future else None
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


def count_threshold_settings(settings=None, *, frogtrader=False):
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
        modes = ('adaptive','manual','raw') if action=='pyramid' else ('adaptive','manual')
        if (config['mode'] not in modes
                or type(value) not in (int,float) or not isfinite(value)
                or (value>0 if action=='exit' else value<=0)
                or type(history) is not int or history<=0
                or (half is not None and (type(half) not in (int,float) or not isfinite(half) or half<=0))):
            raise ValueError(f'Invalid {action} threshold settings.')
        result[action] = config
    if frogtrader:
        result['exit']['mode'] = 'adaptive'
        result['pyramid']['mode'] = 'raw'
    return result


def _action_threshold(action, config, opportunities, as_of):
    if action=='pyramid' and config['mode']=='raw':
        return dict(value=0.0,status='raw',score=None,decisionSteps=0,eligible=0)
    now = timestamp(as_of)
    expires = action == 'exit'
    resolved = {}
    for row in opportunities:
        if not row.get('resolvedAt'):
            continue
        cutoff, maturity = timestamp(row['cutoff']), timestamp(row['resolvedAt'])
        count, benefit = row['count'], row['benefit']
        if (cutoff < maturity <= now and type(count) in (int,float) and isfinite(count)
                and (count < 0 if expires else count > 0)
                and type(benefit) in (int,float) and isfinite(benefit)):
            resolved.setdefault((row['episode'],cutoff), (maturity,cutoff,row['episode'],count,benefit))
    sample = sorted(resolved.values())[-config['historyLength']:]
    half_life = config['halfLife']
    weighted = [(cutoff,episode,count,benefit,1.0 if half_life is None else 2**(-age/half_life))
                for age,(_,cutoff,episode,count,benefit) in enumerate(reversed(sample))]
    manual = config['mode']=='manual'
    decision = dict(value=config['manual'] if manual else None, status='manual' if manual else 'unsupported',
                    score=None, decisionSteps=len(sample), eligible=len(sample))
    total_weight = fsum(row[4] for row in weighted)
    if manual or not total_weight:
        return decision
    best_score = 0.0
    ordered = sorted(weighted)
    # A candidate acts on the first executable opportunity within the same native position.
    for candidate in sorted({row[3] for row in sample},reverse=not expires):
        first = {}
        for _,episode,count,benefit,weight in ordered:
            if count<=candidate if expires else count>=candidate:
                first.setdefault(episode,benefit*weight)
        if len(first)<2:
            continue
        support = None
        if expires:
            best_position = max(first, key=first.get, default=None)
            support = fsum(value for episode,value in first.items() if episode!=best_position) / total_weight
            if support <= 0:
                continue
        score = fsum(first.values()) / total_weight
        if score > best_score:
            best_score = score
            decision.update(value=candidate,status='calibrated',score=score,positions=len(first))
            if expires:
                decision['scoreWithoutBestPosition'] = support
    return decision


def action_thresholds(settings, opportunities, as_of):
    """Calibrate from mature, position-scoped exit and optional-add alternatives."""
    return {action:_action_threshold(action,config,opportunities.get(action,()),as_of)
            for action,config in settings.items()}


def native_action_opportunities(replay, bars):
    """Compare early liquidation or an extra lot at the same completed native exit."""
    zone = ZoneInfo('America/New_York')
    market = {timestamp(bar['timestamp']).astimezone(zone).date().isoformat():bar for bar in bars}
    steps = [row['countResolvedStep'] for row in replay['decisions'] if row.get('countResolvedStep')]
    episode, results = [], {'exit':[], 'pyramid':[]}
    held = 0.0
    for fill in replay['fills']:
        direction = 1 if fill['side'] in ('buy','buy_to_cover') else -1
        cost = fill.get('tradeCost')
        cash = -direction*fill['quantity']*fill['price']-cost if cost is not None else None
        held += direction*fill['quantity']
        episode.append((timestamp(fill['timestamp']), held, cash, fill))
        if abs(held)>1e-9:
            continue
        terminal = market.get(fill['session'])
        if terminal:
            maturity = timestamp(terminal['availableAfter'])
            for step in steps:
                cutoff = timestamp(step['cutoff'])
                base = step.get('baseInvestment')
                if (base is None or base<=0 or not episode[0][0]<=cutoff<episode[-1][0]
                        or timestamp(step['resolvedAt'])>maturity):
                    continue
                as_held = next(size for at,size,_,_ in reversed(episode) if at<=cutoff)
                if not isclose(as_held,step.get('held',0),abs_tol=1e-9):
                    continue
                common = dict(episode=str(fill['id']),cutoff=step['cutoff'],resolvedAt=maturity.isoformat(),
                              baseInvestment=base)
                immediate = step.get('directionalCount')
                if immediate is not None and immediate<0 and step.get('earlyExitCash') is not None:
                    future_cash = [amount for at,_,amount,_ in episode if at>cutoff]
                    if None not in future_cash:
                        native_cash = fsum(future_cash)
                        early = step['earlyExitCash']
                        results['exit'].append(dict(common,count=immediate,earlyExitCash=early,nativeExitCash=native_cash,
                                                    benefit=(early-native_cash)/base))
                addition = step.get('pricedAdd')
                if addition is None or immediate is None or immediate<=0 or cost is None:
                    continue
                side = 1 if as_held>0 else -1
                distance = step.get('stopDistance')
                if distance:
                    new_stop = round(addition['price']-side*distance,2)
                    old_stop = step.get('stop')
                    tighter = new_stop>0 and (old_stop is None or side*(new_stop-old_stop)>0)
                    if tighter and any(timestamp(step['resolvedAt'])<=timestamp(bar['availableAfter'])<=maturity and
                                       (bar['low'] if side>0 else -bar['high'])<=side*new_stop for bar in market.values()):
                        continue
                after_add = [receipt for at,_,_,receipt in episode if at>timestamp(step['resolvedAt'])
                             and receipt['side']==('buy' if side>0 else 'sell_short')]
                if after_add:
                    # The extra lot could change later native unit or capital eligibility.
                    continue
                closing = [receipt for _,_,_,receipt in episode if receipt['orderId']==fill['orderId']]
                if any(receipt.get('tradeCost') is None for receipt in closing):
                    continue
                terminal_qty = fsum(receipt['quantity'] for receipt in closing)
                terminal_cash = fsum(receipt['quantity']*receipt['price']*side-receipt['tradeCost']
                                     for receipt in closing)/terminal_qty
                quantity, add_cash = addition['quantity'], addition['cash']
                added_proceeds = quantity*terminal_cash
                results['pyramid'].append(dict(common,count=step['investmentCount'],additionCash=add_cash,
                                               addedExitCash=added_proceeds,benefit=(added_proceeds+add_cash)/base))
        episode = []
        held = 0.0
    return results


def resolve_count_step(step, bar, *, limit_fill, stop_fill):
    """Record prospective execution on the next bar without grading economic outcomes there."""
    at = bar['availableAfter']
    if timestamp(at)<=timestamp(step['cutoff']):
        return None
    row = {**step,'resolvedAt':at}
    if not step.get('held') or step.get('mandatoryExit') or not step.get('target') or timestamp(step['target'])!=timestamp(bar['timestamp']):
        return row
    if any(type(bar.get(k)) not in (int,float) or not isfinite(bar[k]) or bar[k]<=0 for k in ('open','high','low','close')):
        return row
    held = step['held']
    side = 1 if held>0 else -1
    close_side,add_side = ('sell','buy') if side>0 else ('buy','sell')
    o,h,l = (bar[k] for k in ('open','high','low'))
    fee, stop = step['feeRate'], step.get('stop')
    retained_stop = stop_fill(stop,close_side,o,h,l) if stop is not None else None
    if retained_stop==o:
        return row

    def price(order, direction):
        if order is None:
            return None
        return limit_fill(order['limit'],direction,o,h,l) if order.get('limit') is not None else o

    early = price(step.get('exitOrder'),close_side)
    if early is not None and early>0 and (retained_stop is None or early==o):
        row['earlyExitCash'] = abs(held)*early*(side-fee)
    proposal = step.get('addOrder')
    add = price(proposal,add_side)
    if add is not None and add>0 and (retained_stop is None or add==o):
        quantity = proposal['quantity']
        if side>0:
            cash = step.get('cash')
            if cash is None:
                return row
            unit_cost = Decimal(str(add))*(1+Decimal(str(fee)))
            quantity = min(quantity, floor(max(Decimal(0),Decimal(str(cash)))/unit_cost))
        if quantity>0:
            row['pricedAdd'] = dict(price=add,quantity=quantity,cash=-quantity*add*(side+fee))
    return row


def confidence_management(directional_count, *, held, can_manage, strategy_allows_add, decision_scope='position',
                          investment_count=None, thresholds=None, exits_enabled=True):
    if not held:
        return None
    exit_rule = (thresholds or {}).get('exit') or {}
    exit_threshold = exit_rule.get('value')
    pyramid_rule = (thresholds or {}).get('pyramid') or {}
    pyramid_threshold = pyramid_rule.get('value')
    if can_manage and directional_count is not None:
        if (exits_enabled and decision_scope=='position' and exit_rule.get('status') in ('calibrated','manual')
                and type(exit_threshold) in (int,float) and isfinite(exit_threshold)
                and directional_count<0 and directional_count<=exit_threshold):
            return 'EXIT'
        if (pyramid_rule.get('status') in ('calibrated','manual','raw') and type(pyramid_threshold) in (int,float)
                and isfinite(pyramid_threshold) and directional_count>0 and investment_count is not None
                and investment_count>=pyramid_threshold and strategy_allows_add):
            return 'PYRAMID'
    return 'STAY'
