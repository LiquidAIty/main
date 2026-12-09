# Entity: Trading
# Relationship: Reads saved dynamic-zone and volatility evidence into independently selectable Count research permissions.

import csv
from collections import defaultdict, deque
from json import loads
from statistics import median

from dynamic_zones import ANNUAL, HERE, MARKETS
from zones import weekly_bars
from app.python_models.trading_chart_context import supertrend

FULL_HARVEST='harvest-all-count'
INTEGRATED='dynamic-outer-zones-stacked-full-harvest'
NEW_HARVESTS=('consolidated-harvest-observed','consolidated-harvest-forecast','consolidated-harvest-or',FULL_HARVEST)
SYSTEM='consolidated-system'
HARVESTS=('harvest-negative','harvest-contact','harvest-combined',*NEW_HARVESTS,SYSTEM,INTEGRATED)
MODULATION=('volatility-none','volatility-single-fit7','consolidated-volatility-one','consolidated-volatility-both')
KRONOS_FRACTION='kronos-equal-fraction'
DYNAMIC_ARMS=(*HARVESTS,'suppress-dynamic-contact',*MODULATION,KRONOS_FRACTION)


def csv_rows(name):
    with (HERE/name).open(encoding='utf8',newline='') as stream:
        return list(csv.DictReader(stream))


def load(bundle, *, integrated=False):
    flags=defaultdict(dict)
    path=HERE/'dynamic-forecast-origins.csv'
    if path.is_file():
        for row in csv_rows(path.name):
            if row['horizon']=='1':
                flags[row['ticker'],row['origin']][int(row['side'])]=(
                    None if not row['unweightedWarning'] else row['unweightedWarning']=='True')
    new_flags=defaultdict(dict)
    if (HERE/'consolidated-price-origins.csv').is_file():
        for row in csv_rows('consolidated-price-origins.csv'):
            new_flags[row['ticker'],row['origin']][int(row['side'])]=(
                row['observedPreZone']=='True',row['weightedPriceWarning']=='True')
    factors={(r['ticker'],r['origin']):r for r in csv_rows('consolidated-volatility-origins.csv')} if (
        HERE/'consolidated-volatility-origins.csv').is_file() else {}
    volatility={(r['ticker'],r['origin']):r for r in csv_rows('candidate-volatility-multipliers.csv')}
    single_path=HERE/'single-volatility-multipliers.csv'
    single={(r['ticker'],r['origin']):r for r in csv_rows(single_path.name)} if single_path.is_file() else {}
    kronos_path=HERE/'kronos-equal-fraction-origins.csv'
    later={(r['ticker'],r['origin']):float(r['laterContribution'])
           for r in csv_rows(kronos_path.name)} if kronos_path.is_file() else {}
    if integrated:
        from app.python_models.trading_chart_context import structural_zones
        prices={(r['ticker'],r['origin']):r for r in csv_rows('consolidated-price-origins.csv')
                if r['side']=='1' and r['horizon']=='1'}
        agreements={(r['ticker'],r['origin']):r['agrees']=='True' for r in csv_rows(kronos_path.name)}
        qualified=defaultdict(float)
        for r in csv_rows('single-volatility-candidates.csv'):
            if r['qualified']=='True':
                qualified[r['ticker'],r['origin']]+=int(r['vote'])*float(r['fit'])
    result={}
    for ticker in MARKETS:
        market=loads((ANNUAL/'market'/f'{ticker}-daily.json').read_bytes())['rows']
        known={a['availableAfter']:(a['close'],b['session']) for a,b in zip(market,market[1:])}
        if integrated:
            daily={r['availableAfter']:r for r in market}
            hourly=loads((HERE/f'{ticker}-hourly.json').read_bytes())['sessions']
            zones={r['timestamp']:r for r in structural_zones(
                market,list(weekly_bars(market)),5,1,[r for bars in hourly.values() for r in bars])}
            atr={r['timestamp']:r['atr'] for r in supertrend(market,length=14)['points']}
            path={}
            with (ANNUAL/'forecasts'/f'{ticker}-kronos-mini.ohlc.jsonl').open(encoding='utf8') as stream:
                for row in map(loads,stream):
                    if row['status']=='complete' and row['studyIssue'] in known:
                        path[row['studyIssue']]=[bar['close'] for bar in row['native'].get('countPath',[])[1:7]
                                                 if bar['close'] is not None]
            recent_errors=deque(maxlen=30)
            forecast_to_resolve=None
        result[ticker]={}
        for at,ctx in sorted(bundle['profiles'][ticker]['count']['7-A'].items()):
            mark,session=known[at]
            vol=volatility[ticker,at]
            result[ticker][at]=dict(mark=mark,session=session,d=ctx['d'],warnings=flags[ticker,at],
                                    bothContract=vol['prediction']=='1',single=single.get((ticker,at)),
                                    kronosLater=later.get((ticker,at)),consolidatedWarnings=new_flags[ticker,at],
                                    consolidatedVolatility=factors.get((ticker,at)))
            if integrated:
                # The previous decision's next close has now settled. Today's forecast has not.
                if forecast_to_resolve and forecast_to_resolve[0]==daily[at]['session']:
                    recent_errors.append(abs(mark-forecast_to_resolve[1])/forecast_to_resolve[2])
                stamp=daily[at]['timestamp']
                band=zones[stamp]
                magnitude=atr[stamp]
                price=prices.get((ticker,at),{}).get('weightedPrice')
                consensus=float(price) if price else None
                forecast_to_resolve=(session,consensus,magnitude) if consensus is not None and magnitude>0 else None
                result[ticker][at].update(
                    band=band,atr=magnitude,consensus=consensus,
                    consensusError=median(recent_errors) if len(recent_errors)>=7 else None,
                    alignedPath=path.get(at,[]) if agreements.get((ticker,at)) else [],
                    qualifiedVolatility=min(2.,max(.5,2**qualified[ticker,at])),
                )
    return result


def integrated_permission(row, side):
    directional=None if row['d'] is None else side*row['d']
    kronos=1.+side*(row['kronosLater'] or 0.)
    volatility=row['qualifiedVolatility']
    band=row['band']['resistance' if side>0 else 'support']
    distance=effective=consensus=kronos_distance=None
    zone_factor=1.
    reasons=[]
    if directional is None or directional<=0:
        reasons.append('immediate-count-not-renewed')
    if band is not None:
        near=band['low' if side>0 else 'high']
        distance=side*(near-row['mark'])/row['atr']-.25
        effective=distance
        error=row['consensusError']
        if row['consensus'] is not None and error is not None:
            consensus=side*(near-row['consensus'])/row['atr']+error
            effective=min(effective,.5*distance+.5*consensus)
            if 0.<distance<=.5 and consensus<=0:
                reasons.append('near-zone-and-consensus-contact')
        if row['alignedPath']:
            kronos_distance=min(side*(near-price)/row['atr'] for price in row['alignedPath'])
            # Later closes can brake an add; their longer-lead error has not qualified a harvest.
            effective=min(effective,.75*distance+.25*kronos_distance)
        if distance<=0:
            reasons.append('observed-zone-proximity')
        if effective<=.75:
            zone_factor=1.-(1.-min(1.,max(0.,effective/.75)))**2
        else:
            zone_factor=1.+min(1.,(effective-.75)/1.25)
        if zone_factor==0 and not reasons:
            reasons.append('zero-zone-adjusted-target')
    return dict(allowPyramid=not reasons,allowVolatilityBoost=volatility>1,
                allowReversePyramid=bool(reasons),targetMultiplier=volatility,
                positionRelativeCount=directional,baseSizingCount=directional,
                kronosMultiplier=kronos,zoneMultiplier=zone_factor,mark=row['mark'],
                warningReasons=reasons,opposingZone=band,safeDistanceAtr=distance,
                effectiveDistanceAtr=effective,consensusDistanceAtr=consensus,kronosDistanceAtr=kronos_distance)


def permission(arm, rows, cutoff, held, baseline_multiplier):
    row=rows.get(cutoff)
    if row is None:
        if arm==INTEGRATED:
            return dict(allowPyramid=False,allowVolatilityBoost=False,allowReversePyramid=True,
                        warningReasons=['missing-decision-evidence'],targetMultiplier=1.)
        return dict(allowPyramid=True,allowVolatilityBoost=True,allowReversePyramid=False,
                    warning='missing-history',targetMultiplier=baseline_multiplier)
    side=1 if held>0 else -1
    if arm==INTEGRATED:
        return integrated_permission(row,side)
    negative=row['d'] is not None and side*row['d']<0
    contact=row['warnings'].get(side)
    harvest=(negative if arm=='harvest-negative' else contact is True if arm=='harvest-contact'
             else negative or contact is True if arm=='harvest-combined' else False)
    observed,forecast=row['consolidatedWarnings'].get(side,(False,False))
    reasons=[]
    if arm in (*NEW_HARVESTS,SYSTEM):
        combined=arm in ('consolidated-harvest-or',SYSTEM)
        if combined and negative:
            reasons.append('negative-immediate')
        if (combined or arm=='consolidated-harvest-observed') and observed:
            reasons.append('observed-pre-zone')
        if (combined or arm in ('consolidated-harvest-forecast',FULL_HARVEST)) and forecast:
            reasons.append('consensus-contact')
        harvest=bool(reasons)
    selected = row['single'] if arm=='volatility-single-fit7' else None
    if arm=='volatility-single-fit7' and selected is None:
        raise ValueError(f'Missing single-model volatility decision {cutoff}.')
    factor=1. if arm=='volatility-none' else float(selected['multiplier']) if selected else baseline_multiplier
    fields={'consolidated-volatility-one':'oneModelMultiplier','consolidated-volatility-both':'jointMultiplier',
            SYSTEM:'jointMultiplier'}
    if arm in fields:
        value=row['consolidatedVolatility']
        if not value:
            raise ValueError(f'Missing validated independent volatility decision {cutoff}.')
        factor=float(value[fields[arm]])
    later=row['kronosLater'] if arm in (KRONOS_FRACTION,SYSTEM) else 0.
    if later is None:
        raise ValueError(f'Missing verified later Kronos contribution {cutoff}.')
    return dict(allowPyramid=not (arm=='suppress-dynamic-contact' and contact is True or reasons),
                allowVolatilityBoost=factor>1,allowReversePyramid=harvest,targetMultiplier=factor,
                warning='take-profit' if harvest else 'none',contact=contact,
                positionRelativeCount=side*row['d'] if row['d'] is not None else None,mark=row['mark'],
                selectedVolatilityModel=selected['model'] if selected else None,sizingDelta=side*later,
                warningReasons=reasons)
