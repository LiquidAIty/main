# Entity: Trading
# Relationship: Builds editable listed strategy legs and scenario diagrams using CountCondor ranges, verified share coverage and assignment cash.

from collections import defaultdict
from datetime import date
from math import fsum, isfinite, sqrt
from statistics import median


def _standard(row, symbol, expiry):
    delivery = row.get('deliverables') or []
    bid, ask = row.get('bid'), row.get('ask')
    if not (row.get('rootSymbol') == symbol and row.get('expiry') == expiry
            and row.get('style') in ('american', 'european') and len(delivery) == 1
            and row.get('latestQuoteAt') and row.get('multiplier', 0) > 0
            and type(bid) in (float, int) and type(ask) in (float, int)
            and isfinite(ask) and 0 < bid <= ask):
        return False
    item = delivery[0]
    try:
        return bool(item['type'] == 'equity' and item['symbol'] == symbol
                    and float(item['amount']) == row['multiplier'] and not item.get('delayed_settlement')
                    and item.get('settlement_method') and item.get('settlement_type'))
    except (TypeError, ValueError, KeyError):
        return False


def _terms(row):
    delivery = row['deliverables'][0]
    return (row['multiplier'], row['style'], delivery.get('settlement_type'), delivery.get('settlement_method'))


def _leg(row, side, quantity=1):
    return dict(right=row['right'], side=side, quantity=quantity, strike=row['strike'], contract=row['contract'])


def condor_risk(legs, credit):
    """Expiration payoff for one complete structure. Broker buying power is a separate observation."""
    if len(legs) != 4 or credit <= 0:
        return None
    ordered = sorted(legs, key=lambda leg: leg.strike)
    if [(leg.right, leg.side) for leg in ordered] != [
        ('put', 'buy'), ('put', 'sell'), ('call', 'sell'), ('call', 'buy')
    ] or len({(leg.quantity, leg.multiplier, leg.style) for leg in legs}) != 1:
        return None
    left, put, call, right = ordered
    units = put.multiplier * put.quantity
    widths = [put.strike-left.strike, right.strike-call.strike]
    if min(widths) <= 0 or put.strike >= call.strike or credit >= max(widths)*units:
        return None
    return dict(putWidth=widths[0], callWidth=widths[1], multiplier=put.multiplier,
                maxProfit=credit, maxLoss=max(widths)*units-credit, shortPut=put.strike,
                shortCall=call.strike, brokerCollateral=None, lowerBreakeven=put.strike-credit/units
                if credit <= widths[0]*units else None, upperBreakeven=call.strike+credit/units
                if credit <= widths[1]*units else None)


def range_evidence(cloud, expiry, legs):
    """Keep a sample's identity through every session. Reweight at expiry, once per origin."""
    targets = [item for item in cloud['targets'] if item['date'] <= expiry]
    if not targets or targets[-1]['date'] != expiry or targets[-1]['lead'] != len(targets):
        return None
    paths = defaultdict(dict)
    for target in targets:
        for row in target['origins']:
            for point in row['samples']:
                paths[row['origin'], point['sample']][target['date']] = point
    terminal = targets[-1]
    weighted = []
    for vintage in terminal['origins']:
        complete = [paths[vintage['origin'], sample['sample']] for sample in vintage['samples']
                    if len(paths[vintage['origin'], sample['sample']]) == len(targets)]
        for path in complete:
            weighted.append((vintage['weight']/len(complete), min(row['low'] for row in path.values()),
                             max(row['high'] for row in path.values()), path[expiry]['close']))
    total = fsum(w for w, *_ in weighted)
    if not total:
        return None
    lower, put, call, upper = sorted(leg.strike for leg in legs)
    return dict(completePaths=len(weighted), coveredWeight=total,
        containment=fsum(w for w, _, _, close in weighted if put <= close <= call)/total,
        terminalMean=fsum(w*close for w, _, _, close in weighted)/total,
        expectedBreach=fsum(w*max(0., put-low, high-call) for w, low, high, _ in weighted)/total,
        touches=[dict(strike=strike, fraction=fsum(w for w, low, high, _ in weighted
            if (low <= strike if strike <= put else high >= strike))/total)
            for strike in (lower, put, call, upper)],
        calibration=cloud['calibration'], independentSessions=cloud['trainingSessions'],
        distribution={k:terminal[k] for k in ('p10','p90','median','outerHigh','outerLow','dispersion',
                                              'effectiveOrigins','unweighted','empirical','persistence','realizedMove')})


def _condor(puts, calls, lower, upper, *, asymmetric=False, reverse=False):
    short_puts = [r for r in puts if r['strike'] <= lower]
    short_calls = [r for r in calls if r['strike'] >= upper]
    if len(short_puts) < 2 or len(short_calls) < 2:
        return []
    put, call = short_puts[-1], short_calls[0]
    if put['strike'] >= call['strike']:
        return []
    wings = []
    for left in reversed(short_puts[:-1]):
        for right in short_calls[1:]:
            rows = [left, put, call, right]
            if len({_terms(r) for r in rows}) != 1:
                continue
            a, b = put['strike'] - left['strike'], right['strike'] - call['strike']
            unequal = abs(a-b) >= 1e-7
            if asymmetric != unequal:
                continue
            credit = put['bid'] + call['bid'] - left['ask'] - right['ask']
            if reverse:
                debit = put['ask'] + call['ask'] - left['bid'] - right['bid']
                if not 0 < debit < max(a, b):
                    continue
            elif not 0 < credit < max(a, b):
                continue
            wings.append((max(a, b), a + b, rows))
    if not wings:
        return []
    rows = min(wings, key=lambda choice: choice[:2])[2]
    sides = ('sell', 'buy', 'buy', 'sell') if reverse else ('buy', 'sell', 'sell', 'buy')
    return [_leg(row, side) for row, side in zip(rows, sides, strict=True)]


def strategy_library(chain, session, cloud=None, *, holdings=None):
    """An inspectable draft requires listed, compatible legs. No strategy here can place orders."""
    symbol, expiry = chain['symbol'], chain.get('expiry')
    spot = chain.get('underlyingPrice')
    eligible = [row for row in chain.get('contracts', []) if _standard(row, symbol, expiry)]
    by_id = {row['contract']: row for row in eligible}
    groups = {}
    for row in eligible:
        groups.setdefault(_terms(row), {})[row['right'], row['strike']] = row
    book = max(groups.values(), key=len, default={})
    puts = sorted((r for r in book.values() if spot and r['right'] == 'put' and r['strike'] < spot), key=lambda r: r['strike'])
    calls = sorted((r for r in book.values() if spot and r['right'] == 'call' and r['strike'] > spot), key=lambda r: r['strike'])
    result = []

    def add(key, family, label, legs=None, reason=None):
        record = dict(id=key, family=family, label=label, legs=legs or [], execution='research-only')
        if not legs:
            record['reason'] = reason or 'No compatible quoted strikes at this expiry.'
        else:
            rows = [by_id[leg['contract']] for leg in legs]
            record['spreads'] = [r['ask'] - r['bid'] for r in rows]
            record['grossPremium'] = fsum(
                (r['bid'] if leg['side'] == 'sell' else -r['ask']) * r['multiplier'] * leg['quantity']
                for r, leg in zip(rows, legs, strict=True))
            record['quoteBasis'] = chain.get('quoteFeed')
            record['quoteTimes'] = [row['latestQuoteAt'] for row in rows]
            if family == 'Condors' and record['grossPremium'] > 0:
                from app.python_models.trading_option_scenarios import ScenarioLeg
                contracts = [ScenarioLeg(**leg, multiplier=row['multiplier'], style=row['style'],
                                         premium=row['ask' if leg['side']=='buy' else 'bid'])
                             for row, leg in zip(rows, legs, strict=True)]
                record['beforeFees'] = condor_risk(contracts, record['grossPremium'])
                if cloud:
                    record['rangeEvidence'] = range_evidence(cloud, expiry, contracts)
        result.append(record)
        return record

    def condor(key, label, bounds, **options):
        legs = _condor(puts, calls, *bounds, **options) if bounds else []
        reason = None if bounds else 'Required range or model inputs are unavailable for this expiry.'
        if key.startswith('count-') and band and not band.get('calibratedOrigins'):
            reason='No calibrated Kronos origins for this expiry.'
        elif bounds and not legs:
            reason='Quoted strikes cannot cover the selected range with valid wing prices.'
        add(key, 'Condors', label, legs, reason)

    band = next((item for item in (cloud or {}).get('targets', []) if item['date'] == expiry), None)
    calibrated = band and band['calibratedOrigins'] >= 1
    bounds = (band['p10'], band['p90']) if calibrated else None
    condor('count-condor', 'CountCondor · weighted forecast', bounds)
    skewed = bounds and abs((spot-bounds[0])-(bounds[1]-spot)) > .01
    condor('count-asymmetric', 'CountCondor · asymmetric wings', bounds if skewed else None, asymmetric=True)
    condor('raw-forecast-condor', 'Equal-origin forecast condor', band.get('unweighted') if band else None)
    native = (spot, spot) if spot else None
    condor('credit-condor', 'Credit iron condor', native)
    condor('unequal-condor', 'Asymmetric iron condor', native, asymmetric=True)
    condor('reverse-condor', 'Reverse iron condor', native, reverse=True)
    add('multiple-condor', 'Condors', 'Multiple-entry iron condor', reason='Requires dated entry windows and independent spread exits.')
    put_deltas = [r for r in puts if r.get('delta') is not None and -.15 <= r['delta'] < 0]
    call_deltas = [r for r in calls if r.get('delta') is not None and 0 < r['delta'] <= .15]
    delta = (min(put_deltas, key=lambda r: r['delta'])['strike'],
             max(call_deltas, key=lambda r: r['delta'])['strike']) if put_deltas and call_deltas else None
    condor('delta-condor', 'Delta-selected condor · 0.15', delta)
    ivs = [r['impliedVolatility'] for r in sorted(book.values(), key=lambda r: abs(r['strike'] - spot))[:4]
           if r.get('impliedVolatility')]
    days = (date.fromisoformat(expiry) - session).days if expiry else 0
    move = spot * median(ivs) * sqrt(days / 365) if days > 0 and ivs else None
    implied = (spot - move, spot + move) if move else None
    condor('implied-condor', 'IV expected-move condor', implied)
    empirical = band.get('empirical') if band else None
    condor('empirical-condor', 'Historical return condor', empirical)
    combined = (min(bounds[0], implied[0]), max(bounds[1], implied[1])) if bounds and implied else None
    condor('blended-condor', 'CountCondor · wider of IV and forecast', combined)
    add('regime-condor', 'Condors', 'Volatility-regime condor', reason='Requires a qualified volatility regime and comparable dated IV observations.')

    for side, rows, label in [('put', puts[-2:], 'Bull put credit spread'), ('call', calls[:2], 'Bear call credit spread')]:
        legs = []
        if len(rows) == 2:
            far, near = rows if side == 'put' else rows[::-1]
            if 0 < near['bid'] - far['ask'] < abs(far['strike'] - near['strike']):
                legs = [_leg(far, 'buy'), _leg(near, 'sell')]
        add(side + '-credit', 'Verticals', label, legs)
    common = sorted(k for (right, k) in book if right == 'call' and ('put', k) in book)
    center = min(common, key=lambda k: abs(k - spot)) if common else None
    straddle = []
    fly, broken, iron, reverse_iron = [], [], [], []
    if center is not None:
        put, call = book['put', center], book['call', center]
        straddle = [_leg(put, 'buy'), _leg(call, 'buy')]
        lower = [k for k in common if k < center]
        upper = [k for k in common if k > center]
        for left in reversed(lower):
            for right in upper:
                butterfly = [_leg(book['call', left], 'buy'), _leg(call, 'sell', 2), _leg(book['call', right], 'buy')]
                if abs(2 * center - left - right) < 1e-7 and not fly:
                    fly = butterfly
                    wings = [book['put', left], put, call, book['call', right]]
                    iron = [_leg(r, side) for r, side in zip(wings, ('buy', 'sell', 'sell', 'buy'), strict=True)]
                    reverse_iron = [_leg(r, side) for r, side in zip(wings, ('sell', 'buy', 'buy', 'sell'), strict=True)]
                elif abs(2 * center - left - right) >= 1e-7 and not broken:
                    broken = butterfly
    add('iron-fly', 'Butterflies', 'Iron butterfly', iron)
    add('reverse-fly', 'Butterflies', 'Reverse iron butterfly', reverse_iron)
    add('balanced-fly', 'Butterflies', 'Balanced call butterfly', fly)
    add('broken-fly', 'Butterflies', 'Broken-wing call butterfly', broken)
    cloud_put = max((r for r in puts if band and r['strike']<=band['p10']),key=lambda r:r['strike'],default=None)
    cloud_call = min((r for r in calls if band and r['strike']>=band['p90']),key=lambda r:r['strike'],default=None)
    for key,label,legs in (
        ('straddle','Long straddle',straddle),
        ('strangle','Long strangle',[_leg(cloud_put,'buy'),_leg(cloud_call,'buy')] if cloud_put and cloud_call else []),
    ):
        record=add(key,'Time and volatility',label,legs,
                   'Requires matching listed cloud-width puts and calls.' if key=='strangle' else None)
        if not legs:
            continue
        multiplier=by_id[legs[0]['contract']]['multiplier']
        debit=-record['grossPremium']
        lower,upper=sorted(leg['strike'] for leg in legs)
        record['beforeFees']=dict(maxLoss=debit,maxProfit=None,lowerBreakeven=lower-debit/multiplier,
                                 upperBreakeven=upper+debit/multiplier)
        samples=[]
        path_targets=[t for t in (cloud or {}).get('targets',[]) if t['date']<=expiry]
        if band and len(path_targets)==band.get('lead'):
            full=None
            for t in path_targets:
                seen={(v['origin'],s['sample']) for v in t['origins'] for s in v['samples']}
                full=seen if full is None else full & seen
            for vintage in band['origins']:
                compatible=[s for s in vintage['samples'] if (vintage['origin'],s['sample']) in full]
                samples.extend((vintage['weight']/len(compatible),s['close']) for s in compatible)
        weight=fsum(w for w,_ in samples)
        record['forecastPayoff']=dict(status='available' if weight else 'unavailable',completePaths=len(samples),
            expectedPayoffBeforeFeesUsd=fsum(w*(multiplier*(max(0.,lower-x)+max(0.,x-upper))-debit)
                                             for w,x in samples)/weight if weight else None,
            probabilityBeyondBreakevens=fsum(w for w,x in samples if
               x<record['beforeFees']['lowerBreakeven'] or x>record['beforeFees']['upperBreakeven'])/weight if weight else None)
    for key, label in [('calendar', 'Calendar spread'), ('diagonal', 'Diagonal spread')]:
        add(key, 'Time and volatility', label, reason='Requires two expirations and a near-expiry mark for the far leg.')
    shares = (holdings or {}).get('availableShares')
    cash = (holdings or {}).get('availableCashUsd')
    basis = (holdings or {}).get('averageEntryPrice')
    direction = (holdings or {}).get('direction')
    nearest_put, nearest_call = puts[-1:] or [], calls[:1]
    for key, label, potential in (
        ('covered-call', 'Covered call', [(row,'sell') for row in nearest_call]),
        ('protective-put', 'Protective put', [(row,'buy') for row in nearest_put]),
        ('collar', 'Collar', [(row,'buy') for row in nearest_put]+[(row,'sell') for row in nearest_call]),
        ('secured-put', 'Cash-secured put', [(row,'sell') for row in nearest_put]),
    ):
        reason = None
        capacity = 0
        cash_per_contract = 0.
        deliverable = 0
        if len(potential) != (2 if key=='collar' else 1):
            reason = 'No matching listed, quoted contract for this expiry.'
        elif direction in ('bearish_only','short') or key=='secured-put' and holdings is not None and direction!='long':
            reason = 'The ticker mandate does not authorize stock ownership.'
        else:
            deliverable = potential[0][0]['multiplier']
            if key=='secured-put':
                cash_per_contract = potential[0][0]['strike']*deliverable
                capacity = int(cash//cash_per_contract) if cash is not None else 0
                if holdings and 'maximumBlocks' in holdings:
                    physical=max(0,holdings.get('brokerShares') or 0)+holdings.get('pendingEquityBuyShares',0)+holdings.get('pendingAssignmentShares',0)
                    capacity=min(capacity,max(0,int(100*holdings['maximumBlocks']-max(1,physical)))//deliverable)
                if not capacity:
                    reason = 'Requires the full strike cash and room for the assigned shares under the ticker mandate.'
            else:
                debit = sum((row['ask'] if side=='buy' else -row['bid'])*deliverable for row,side in potential)
                cash_per_contract = max(0.,debit)
                capacity = int(shares//deliverable) if shares is not None else 0
                if debit>0:
                    capacity = min(capacity,int(cash//debit) if cash is not None else 0)
                if not capacity or not basis:
                    reason = 'Requires free deliverable shares, their observed basis and any debit premium.'
        record = add(key,'Stock and income',label,
                     [_leg(row,side) for row,side in potential] if reason is None else [],reason)
        record.update(maximumContracts=max(0,capacity) if not reason else 0,
                      reservedSharesPerContract=0 if key=='secured-put' else deliverable,
                      collateralPerContractUsd=cash_per_contract)
        if not reason and key!='secured-put':
            record['stockLeg'] = dict(symbol=symbol,quantity=deliverable,entryPrice=basis)
    add('wheel','Stock and income','Wheel',reason='Follow the assigned put lot with a separately qualified covered call.')
    add('long-put','Directional','Purchased put',[_leg(row,'buy') for row in nearest_put])
    add('long-call','Directional','Purchased call',[_leg(row,'buy') for row in nearest_call] if direction not in ('short','bearish_only') else [],
        'The ticker direction does not authorize a purchased call.' if direction in ('short','bearish_only') else None)
    # Research templates share the same validated contract book and scenario payoffs.
    def recipe(key, group, label, specs):
        rows=[book.get((right,k)) for right,k,_ in specs]
        add(key,group,label,[_leg(row,'buy' if qty>0 else 'sell',abs(qty))
                             for row,(_,_,qty) in zip(rows,specs)] if all(rows) else [])

    if center is not None:
        lo=[k for k in reversed(common) if k<center]
        hi=[k for k in common if k>center]
        below,above=next(iter(lo),None),next(iter(hi),None)
        for right,edge,group in [('call',above,'Bullish'),('put',below,'Bearish')]:
            recipe('bull' if right=='call' else 'bear',group,'Bull call spread' if right=='call' else 'Bear put spread',
                   [(right,center,1),(right,edge,-1)])
            recipe(right+'-backspread',group,right.title()+' backspread',[(right,center,-1),(right,edge,2)])
            recipe(right+'-ratio','Bearish' if right=='call' else 'Bullish',right.title()+' ratio spread',
                   [(right,center,1),(right,edge,-2)])
        pairs=sorted((r-l,l,r) for l in lo for r in hi)
        for key,right,label,group,sign in [
            ('put-fly','put','Put butterfly','Neutral',0),
            ('bull-broken','put','Bullish broken-wing butterfly','Bullish',-1),
            ('bear-broken','call','Bearish broken-wing butterfly','Bearish',1)]:
            strikes=next(((l,r) for _,l,r in pairs if (abs(r+l-2*center)<1e-7 if not sign else sign*(r+l-2*center)>1e-7)),None)
            if strikes:
                l,r=strikes
                recipe(key,group,label,[(right,l,1),(right,center,-2),(right,r,1)])
            else:
                add(key,group,label)
        for sign,name in ((1,'Long'),(-1,'Short')):
            if len(lo)>=2 and len(hi)>=2:
                recipe(name.lower()+'-condor','Neutral',name+' condor',
                       [('call',k,q*sign) for k,q in zip([lo[1],lo[0],hi[0],hi[1]],[1,-1,-1,1])])
            recipe('synthetic-'+name.lower(),'Portfolio','Synthetic '+name.lower(),
                   [('call',center,sign),('put',center,-sign)])
            recipe(name.lower()+'-strangle','Volatility',name+' strangle', [('put',below,sign),('call',above,sign)])
        recipe('short-straddle','Volatility','Short straddle',[('call',center,-1),('put',center,-1)])
        if lo:
            recipe('replacement','Portfolio','Stock replacement · ITM call',[('call',lo[-1],1)])
    if puts and calls:
        shorts=[min((row for row in side if isinstance(row.get('delta'),(float,int)) and isfinite(row['delta'])),
                    key=lambda row:abs(abs(row['delta'])-.30),default=None) for side in (puts,calls)]
        if all(shorts):
            put,call=shorts
            wings=[(p,c) for p in puts for c in calls if p['strike']<put['strike'] and c['strike']>call['strike']
                   and abs(put['strike']-p['strike']-(c['strike']-call['strike']))<1e-7
                   and put['bid']+call['bid']>p['ask']+c['ask']]
            if wings:
                p,c=min(wings,key=lambda pair:pair[1]['strike']-pair[0]['strike'])
                recipe('delta-30','Neutral','30 delta iron condor',[('put',p['strike'],1),('put',put['strike'],-1),
                       ('call',call['strike'],-1),('call',c['strike'],1)])
    add('naked-call','Disabled','Naked call',reason='Undefined risk. Disabled.')
    from app.python_models.trading_option_scenarios import ScenarioDraft, ScenarioLeg, option_scenarios
    for item in result:
        if not item['legs']:
            continue
        legs=[]
        for leg in item['legs']:
            row=by_id[leg['contract']]
            legs.append(ScenarioLeg(**leg,multiplier=row['multiplier'],style=row['style'],
                                    premium=row['ask' if leg['side']=='buy' else 'bid']))
        draft=ScenarioDraft(projectId='',deckId='',cardId='',spot=spot,expiry=expiry,legs=legs,feesPerContract=0)
        terms=option_scenarios(draft,stock=item.get('stockLeg'))
        item['diagram']=[[p['price'],p['idea']] for p in terms['curve']]
    return result
