# Entity: Trading
# Relationship: Joins annual trade receipts to the saved forecasts and Count decisions for matched loss and winner diagnostics.

from collections import Counter, defaultdict
from math import fsum, isclose, log, sqrt
from statistics import median

from dynamic_policy import INTEGRATED, csv_rows, load
from run import ANNUAL, BASE, INPUTS, count_lots, replay, series, write_csv
from dynamic_forecasts import KRONOS, DirectionalFitness, read_price
from trade_risk_reward import trades
from zones import weekly_bars
from app.python_models.trading_chart_context import allocate_price_volume

PREFIX = 'integrated-outer-zones'


def numeric(value, cast=float):
    return cast(value) if value not in (None, '') else None


def limits(band, mark, atr, side):
    if not band:
        return (None,) * 5
    near = band['low' if side > 0 else 'high']
    distance = side * (near - mark)
    return band['low'], band['high'], band['anchor'], distance, distance / atr


def observed_volatility(rows):
    if not rows:
        return 0.
    prices = [rows[0]['open'], *(r['close'] for r in rows)]
    return sqrt(fsum(log(b/a)**2 for a,b in zip(prices,prices[1:])))


def local_mass(rows, band):
    if band is None:
        return None
    bucket = dict(low=band['low'], high=band['high'], volume=0., upVolume=0., downVolume=0.)
    allocate_price_volume(rows, [bucket], exponent=.7)
    return bucket['volume']


def origin_evidence(bundle):
    market_rows = load(bundle, integrated=True)
    price = {(r['ticker'], r['origin']): r for r in csv_rows('consolidated-price-origins.csv') if r['side'] == '1'}
    kronos = {(r['ticker'], r['origin']): r for r in csv_rows('kronos-equal-fraction-origins.csv')}
    vol = {(r['ticker'], r['origin'], r['model']): r for r in csv_rows('single-volatility-candidates.csv')}
    result, models = {}, {}
    roster = bundle['retainedDirectional']
    for ticker, origins in market_rows.items():
        daily = replay.read(ANNUAL/'market'/f'{ticker}-daily.json')['rows']
        lower = replay.read(ANNUAL/'liquidity-aware-count'/f'{ticker}-hourly.json')['sessions']
        market_days = {r['availableAfter']: i for i,r in enumerate(daily)}
        weekly = list(weekly_bars(daily))
        daily_lower = [lower.get(r['session'],[]) for r in daily]
        variability = [observed_volatility(rows) for rows in daily_lower]
        prior_bands = {}
        volatility_ledger = replay.read(ANNUAL/f'{ticker}-volatility-count-active-ledger.json')['rows']
        evidence = replay.read(ANNUAL / 'research-evidence' / f'{ticker}.json.gz')
        votes = {at: event['votes'] for at, event in evidence['events'].items()}
        estimates = {model: read_price(ticker, model, set(origins), votes) for model in roster}
        grades = {model: {at: (resolved, correct) for resolved, correct, at in evidence['grades'].get(f'{model}@1', ())}
                  for model in roster}
        kronos_grades = {lead:{at:correct for _,correct,at in evidence['grades'].get(f'{KRONOS}@{lead}',())}
                         for lead in range(1,8)}
        fitness = DirectionalFitness(evidence, roster, bundle['sessions'][0], bundle['policy'])
        for at, signal in origins.items():
            p, k = price[ticker, at], kronos[ticker, at]
            weights = fitness.observe(at)
            immediate = fsum((weights[model] or 0.)*(votes.get(at,{}).get(model,{}).get('1') or 0.) for model in roster)
            assert isclose(immediate,float(k['immediateCount']),rel_tol=0.,abs_tol=1e-9),(ticker,at,immediate)
            other_weight=fsum(weights[model] or 0. for model in roster
                             if model!=KRONOS and votes.get(at,{}).get(model,{}).get('1') not in (None,0))
            i = market_days[at]
            bar = daily[i]
            weeks = [past for past in weekly if past['availableAfter']<=at]
            recent = daily[max(0,i-4):i+1]
            prior_vols = [v for v in variability[max(0,i-19):i] if v>0]
            relative = variability[i]/median(prior_vols) if prior_vols and variability[i] else 1.
            local = [lower for bar_rows in daily_lower[max(0,i-19):i+1] for lower in bar_rows]
            row = dict(ticker=ticker, origin=at, session=signal['session'], mark=signal['mark'],
                       realizedNextClose=float(p['actualNextClose']), arithmeticMeanPrice=float(p['unweightedPrice']),
                       fitnessWeightedMeanPrice=float(p['weightedPrice']), priceModels=p['eligibleModels'],
                       immediateCount=float(k['immediateCount']), other15Count=numeric(k['otherModelsCount']),
                       other15Normalized=float(k['otherModelsCount'])/other_weight if other_weight else None,
                       kronosNextVote=numeric(k['kronosVote'],int), kronosFit=numeric(k['kronosFit']),
                       kronosAligned=k['agrees']=='True', kronosLaterVotes=k['laterVotes'],
                       kronosLaterContribution=numeric(k['laterContribution']), atr=signal['atr'])
            row.update(currentHigh=max(r['high'] for r in recent),currentLow=min(r['low'] for r in recent),
                       higherHigh=weeks[-1]['high'] if weeks else None,higherLow=weeks[-1]['low'] if weeks else None,
                       realizedLowerVolatility=variability[i],relativeLowerVolatility=relative,
                       consensusErrorBufferAtr=signal['consensusError'],
                       weightedPriceError=row['fitnessWeightedMeanPrice']-row['realizedNextClose'],
                       arithmeticPriceError=row['arithmeticMeanPrice']-row['realizedNextClose'])
            row.update(weightedPriceErrorPct=100*row['weightedPriceError']/row['realizedNextClose'],
                       weightedPriceErrorAtr=row['weightedPriceError']/row['atr'])
            for name, side in (('support', -1), ('resistance', 1)):
                band=signal['band'][name]
                values = limits(band, signal['mark'], signal['atr'], side)
                row.update({name+field: value for field, value in zip(('Low','High','Anchor','Distance','DistanceAtr'),values)})
                row[name+'WeightedLocalVolumeMass']=local_mass(local,band)
                row[name+'WeightedForecastDistance']=limits(band,row['fitnessWeightedMeanPrice'],row['atr'],side)[3]
                prior = prior_bands.get(name)
                row[name+'PriorBoundary'] = limits(prior,row['mark'],row['atr'],side)[3]
                row[name+'PriorBandTouched'] = (side*(bar['high' if side>0 else 'low']-
                                                    prior['low' if side>0 else 'high'])>=0) if prior else None
                row[name+'AnchorChanged'] = bool(prior and band and prior['anchor']!=band['anchor'])
                prior_bands[name]=band
            path = estimates[KRONOS].get(at, {}).get('path', [])
            row.update({f'kronosLead{lead}Close': path[lead-1] if len(path)>=lead else None for lead in range(1,8)})
            for lead in range(1,8):
                row[f'kronosLead{lead}Actual']=daily[i+lead]['close'] if i+lead<len(daily) else None
                row[f'kronosLead{lead}Correct']=kronos_grades[lead].get(at)
            for name,side in (('support',-1),('resistance',1)):
                available=[limits(signal['band'][name],p,row['atr'],side)[3] for p in signal['alignedPath']]
                row[name+'AlignedPathDistance']=min((x for x in available if x is not None),default=None)
            for model, name in (('garch.variance','garch'), ('gjr.variance','gjrGarch')):
                v = vol[ticker, at, model]
                row.update({name+field: v[key] for field,key in (('Vote','vote'),('Fit','fit'),
                           ('Qualified','qualified'),('Actual','actual'),('Benchmark','benchmark'))})
                item=volatility_ledger.get(at,{}).get('models',{}).get(model,{})
                effect=(numeric(v['vote'],int) or 0)*(numeric(v['fit']) or 0.) if v['qualified']=='True' else 0.
                row.update({name+'ForecastVariance':item.get('forecast'),name+'RealizedVariance':item.get('realized'),
                            name+'ReferenceVariance':item.get('forecastRisk',{}).get('referenceVariance'),
                            name+'SignedWeightedVote':effect,name+'IndividualMultiplier':2**effect})
            row['qualifiedVolatilityMultiplier'] = signal['qualifiedVolatility']
            result[ticker, signal['session']] = row
            models[ticker, at] = {}
            for model in roster:
                vote = votes.get(at,{}).get(model,{}).get('1')
                resolved, correct = grades[model].get(at, (None, None))
                status = ('unavailable' if vote is None else 'neutral' if vote == 0 else 'unresolved'
                          if correct is None else 'correct' if correct else 'wrong')
                weighted=(weights[model] or 0.)*(vote or 0)
                models[ticker, at][model] = dict(ticker=ticker, origin=at, session=signal['session'], model=model,
                                                vote=vote, fit=weights[model], targetResolvedAt=resolved,
                                                grade=status, weightedContribution=weighted,
                                                otherModelsCount=immediate-weighted,
                                                predictedClose=(path[0] if model==KRONOS and path else estimates[model].get(at,{}).get('close')))
    return result, models


def decision_fields(row):
    z = row.get('zonePermissions', {})
    factor, target = z.get('zoneMultiplier'), row.get('targetInvestment')
    kronos, vol = z.get('kronosMultiplier'), z.get('targetMultiplier')
    quantity = row.get('sizedQuantity')
    price = row.get('limitPrice') or z.get('mark')
    return dict(action=row.get('action'), orderStatus=row.get('orderStatus'), orderId=row.get('orderId'),
                zoneMultiplier=factor, kronosMultiplier=kronos, volatilityMultiplier=vol,
                safeOpposingDistanceAtr=z.get('safeDistanceAtr'), effectiveOpposingDistanceAtr=z.get('effectiveDistanceAtr'),
                consensusOpposingDistanceAtr=z.get('consensusDistanceAtr'), alignedPathOpposingDistanceAtr=z.get('kronosDistanceAtr'),
                warningReasons='|'.join(z.get('warningReasons', ())), targetPrincipal=target,
                targetWithNoZoneFactor=target/factor if target is not None and factor else None,
                targetExtraFromZone=target-target/factor if target is not None and factor else None,
                targetWithNoKronosFactor=target/kronos if target is not None and kronos else None,
                targetWithNoVolatilityFactor=target/vol if target is not None and vol else None,
                pendingPrincipal=row.get('pendingInvestment'), requestedAdditional=row.get('additionalInvestment'),
                authorizedAdditional=quantity*price if quantity is not None and price is not None else None,
                fullHarvestTarget=row.get('countExposureTarget')==0)


def cohort_rates(samples, evidence):
    for (ticker, cohort), origins in sorted(samples.items()):
        roster = next(iter(evidence.values())).keys()
        for model in roster:
            records = [(side, evidence[ticker, at][model]) for at, side in origins]
            counts = Counter(r['grade'] for _, r in records)
            n = counts['correct'] + counts['wrong']
            agree = [(side,r) for side,r in records if r['vote'] and r['vote']*r['otherModelsCount']>0]
            disagree = [(side,r) for side,r in records if r['vote'] and r['vote']*r['otherModelsCount']<0]
            yield dict(ticker=ticker, cohort=cohort, model=model, uniqueOriginSides=len(origins),
                       correct=counts['correct'], wrong=counts['wrong'], neutral=counts['neutral'],
                       unavailable=counts['unavailable'], unresolved=counts['unresolved'],
                       wrongRate=counts['wrong']/n if n else None,
                       opposedPosition=sum(r['vote']==-side for side,r in records),
                       wrongFavorable=sum(r['vote']==side and r['grade']=='wrong' for side,r in records),
                       wrongAdverse=sum(r['vote']==-side and r['grade']=='wrong' for side,r in records),
                       agreedEligible=sum(r['grade'] in ('wrong','correct') for _,r in agree),
                       agreedWrong=sum(r['grade']=='wrong' for _,r in agree),
                       disagreedEligible=sum(r['grade'] in ('wrong','correct') for _,r in disagree),
                       disagreedWrong=sum(r['grade']=='wrong' for _,r in disagree))


def main():
    bundle = replay.read(INPUTS)
    sources, votes = origin_evidence(bundle)
    sessions = bundle['sessions']
    by_date = {date: i for i, date in enumerate(sessions)}
    steps, ledger, losses, fills, samples = [], [], [], [], defaultdict(set)
    cycles=defaultdict(list)
    for cycle in csv_rows(f'{PREFIX}-pyramid-cycle-sequences.csv'):
        key=(cycle['ticker'],cycle['bot'],cycle['arm'],cycle['originalEntry'],cycle['side'])
        cycles[key].append(cycle)
    executed_decisions = {}
    for case in bundle['cases']:
        ticker, bot = case['ticker'], case['bot']
        if not replay.eligible(case) or not case['fills']:
            continue
        original = trades(case)
        for arm in ('original', BASE, INTEGRATED):
            saved = case if arm == 'original' else replay.read(series(case, arm))
            active = {row['session']: row for row in saved.get('permissionDecisions', ())}
            orders = {row['orderId']: row for row in active.values() if row.get('orderId')}
            if arm == INTEGRATED:
                executed_decisions[ticker,bot] = active
            native = saved.get('countAddOrderIds', ())
            reductions = defaultdict(list)
            for release in saved.get('reductions', ()):
                reductions[release['orderId']].append(release)
            for key, (trade,closed) in trades(saved).items():
                opened, direction = key
                side = 1 if direction == 'buy' else -1
                end = trade['closes'][-1]['session'] if closed else sessions[-1]
                win = original.get(key)
                original_win = bool(win and win[1] and win[0]['pnl']>0)
                lost = closed and trade['pnl']<0
                trade_id=f'{ticker}/{bot}/{opened}/{direction}'
                final_close=sources[ticker,end]['realizedNextClose']
                timeline=[]
                count_lots(trade,native,final_close,reductions,timeline=timeline)
                trade_cycles=cycles[ticker,bot,arm,opened,direction]
                entry_equity=bundle['startingCapital'] if not by_date[opened] else saved['equity'][by_date[opened]-1]['equity']
                peak=max((f['native']+f['count'] for f in timeline),default=0.)
                ledger.append(dict(tradeId=trade_id,ticker=ticker,bot=bot,arm=arm,receipt=saved.get('id',case['source']),
                                   side=direction,entry=opened,exit=end,closed=closed,netPnl=trade.get('pnl'),
                                   originalNet=win[0].get('pnl') if win else None,originalWinner=original_win,
                                   openingEquity=entry_equity,peakPrincipal=peak,peakFractionOfEntryEquity=peak/entry_equity,
                                   peakCountPrincipal=max((f['count'] for f in timeline),default=0.)))
                if lost:
                    losses.append(dict(ticker=ticker, bot=bot, arm=arm, receipt=saved.get('id',case['source']),
                                       entry=opened, exit=end, side=direction, netPnl=trade['pnl'],
                                       originalNet=win[0]['pnl'] if win else None, originalWinner=original_win,
                                       countAdditionFills=sum(f['orderId'] in native for f in trade['adds']),
                                       harvestFills=sum(f['orderId'] in reductions for f in trade['closes'])))
                trade_fills = defaultdict(list)
                for fill in [trade['open'], *trade['adds'], *trade['closes']]:
                    trade_fills[fill['session']].append(fill)
                pointer=0
                basis=dict(native=0.,count=0.)
                for day in sessions[by_date[opened]:by_date[end]+1]:
                    origin = sources[ticker, day]
                    at = origin['origin']
                    held_before = day != opened
                    group = votes[ticker, at]
                    if held_before and arm=='original' and closed:
                        samples[ticker,'Original winning trades' if original_win else 'Original losing trades'].add((at,side))
                    if held_before and lost:
                        samples[ticker,f'{arm} closing losses'].add((at,side))
                    today = trade_fills[day]
                    adds = [f for f in today if f['orderId'] in native]
                    harvests = [f for f in today if f['orderId'] in reductions]
                    if lost and adds:
                        samples[ticker,f'{arm} filled additions in closing losses'].add((at,side))
                    cycle = next((r for r in trade_cycles if r['cycleStart'] <= day <= r['cycleEnd']),None)
                    if cycle and cycle['settled']=='True':
                        samples[ticker,f"{arm} {'profitable' if float(cycle['countPnl'])>0 else 'losing'} Count cycles"].add((at,side))
                    while pointer<len(timeline) and timeline[pointer]['time']<day:
                        basis=timeline[pointer]
                        pointer+=1
                    observed = active.get(day,{})
                    details = decision_fields(observed)
                    opposition = '|'.join(model for model,r in group.items() if r['vote']==-side)
                    wrong = '|'.join(model for model,r in group.items() if r['grade']=='wrong')
                    meta = dict(tradeId=trade_id,ticker=ticker, bot=bot, arm=arm, entry=opened, side=direction, exit=end,
                                cycleId=cycle['openingOrder'] if cycle else None,
                                cycleNet=cycle['countPnl'] if cycle else None,
                                originalWinner=original_win, closedAtLoss=lost, closed=closed,
                                tradeNet=trade.get('pnl'), session=day, origin=at, heldBeforeDecision=held_before,
                                nativePrincipalBefore=basis['native'],countPrincipalBefore=basis['count'],
                                wrongNextCandleModels=wrong, opposedPositionModels=opposition,
                                arithmeticMeanPrice=origin['arithmeticMeanPrice'], fitnessWeightedMeanPrice=origin['fitnessWeightedMeanPrice'],
                                realizedNextClose=origin['realizedNextClose'], decisionMark=origin['mark'],
                                supportDistance=origin['supportDistance'], resistanceDistance=origin['resistanceDistance'],
                                supportDistanceAtr=origin['supportDistanceAtr'], resistanceDistanceAtr=origin['resistanceDistanceAtr'],
                                kronosAligned=origin['kronosAligned'],
                                kronosLaterDirectionUsedOnFill=bool(adds and details['kronosMultiplier'] not in (None,1.)),
                                kronosPathUsedForBoundaryOnFill=bool(adds and details['alignedPathOpposingDistanceAtr'] is not None),
                                countAddShares=fsum(f['quantity'] for f in adds),
                                countExecutedAdditional=fsum(f['quantity']*f['price'] for f in adds),
                                harvestedShares=fsum(f['quantity'] for f in harvests))
                    steps.append({**meta, **details})
                    if arm==INTEGRATED and (adds or harvests):
                        for actually in (*adds,*harvests):
                            fill_price=actually['price']
                            order=orders[actually['orderId']]
                            evidence=sources[ticker,order['session']]
                            fills.append(dict({**meta,**decision_fields(order)},fillOrderId=actually['orderId'],
                                              fillKind='Count addition' if actually in adds else 'Full harvest',
                                              executedDecisionOrigin=order['cutoff'],
                                              fillPrice=fill_price,fillQuantity=actually['quantity'],
                                              fillToSupport=None if evidence['supportHigh'] is None else fill_price-evidence['supportHigh'],
                                              fillToResistance=None if evidence['resistanceLow'] is None else evidence['resistanceLow']-fill_price,
                                              garchVote=evidence['garchVote'],garchFit=evidence['garchFit'],garchQualified=evidence['garchQualified'],
                                              garchActual=evidence['garchActual'],gjrVote=evidence['gjrGarchVote'],gjrFit=evidence['gjrGarchFit'],
                                              gjrQualified=evidence['gjrGarchQualified'],gjrActual=evidence['gjrGarchActual']))
    gaps=[]
    for r in csv_rows(f'{PREFIX}-missing-baseline-adds.csv'):
        if r['arm']!=INTEGRATED:
            continue
        origin=sources[r['ticker'],r['addDate']]
        decision=executed_decisions[r['ticker'],r['bot']].get(r['addDate'],{})
        detail=decision_fields(decision)
        effects=[name for name,key in (('boundary brake','zoneMultiplier'),('Kronos reduction','kronosMultiplier'),
                 ('volatility reduction','volatilityMultiplier')) if detail[key] is not None and detail[key]<1.]
        if detail['pendingPrincipal']:
            effects.append('pending Count principal')
        if detail['requestedAdditional'] is not None and detail['authorizedAdditional'] is not None and +                detail['requestedAdditional']-detail['authorizedAdditional']>origin['mark']:
            effects.append('account funding or exposure constraint')
        gaps.append(dict(r,**detail,observedSimultaneousEffects='|'.join(effects),countDecisionRecorded=bool(decision),
                         origin=origin['origin'],mark=origin['mark'],
                         arithmeticMeanPrice=origin['arithmeticMeanPrice'],weightedMeanPrice=origin['fitnessWeightedMeanPrice'],
                         realizedNextClose=origin['realizedNextClose'],kronosAligned=origin['kronosAligned'],
                         supportDistance=origin['supportDistance'],resistanceDistance=origin['resistanceDistance']))
    rates=list(cohort_rates(samples,votes))
    for suffix, rows in (('forecast-origins',list(sources.values())),('model-votes',[r for group in votes.values() for r in group.values()]),
                         ('losses',losses),('all-trades-ledger',ledger),('trade-decisions',steps),('count-sizing-and-harvest-fills',fills),
                         ('add-only-pyramid-gaps',gaps),('model-error-cohorts',rates)):
        write_csv(f'{PREFIX}-{suffix}.csv',rows)
    print(len(losses),'closed losses,',len(steps),'trade-decision rows,',len(fills),'actual Count fill rows,',
          len(gaps),'add-only lot gaps,',len(sources),'deduplicated forecast origins',flush=True)


if __name__ == '__main__':
    main()
