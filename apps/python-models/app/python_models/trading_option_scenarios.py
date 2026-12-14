# Entity: Trading
# Relationship: Calculates contractual expiration payoffs, front-expiration marks and price-by-date scenarios on shared underlying forecasts.

from datetime import date, timedelta
from math import exp, fsum, isfinite, sqrt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_proposals import option_intrinsic


class ScenarioLeg(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    right: Literal['call', 'put']
    side: Literal['buy', 'sell']
    expiry: str | None = None
    strike: float = Field(gt=0, le=1e6)
    quantity: int = Field(gt=0, le=10000)
    multiplier: int = Field(gt=0, le=10000)
    premium: float = Field(ge=0, le=1e6)
    style: Literal['american', 'european'] | None = None
    volatility: float | None = Field(default=None, gt=0, le=5)
    contract: str | None = Field(default=None, max_length=40)


class ScenarioDraft(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    projectId: str
    deckId: str
    cardId: str
    legs: list[ScenarioLeg] = Field(min_length=1, max_length=4)
    hedge: ScenarioLeg | None = None
    expiry: str
    spot: float | None = Field(default=None, gt=0, le=1e6)
    feesPerContract: float = Field(ge=0, le=1e5)
    asOf: str | None = None
    rate: float | None = Field(default=None, ge=-.5, le=1)
    dividendYield: float | None = Field(default=None, ge=0, le=1)
    underlying: str | None = Field(default=None, max_length=32)
    quoteBasis: Literal['market', 'mid'] | None = None


def _units(leg):
    return leg.quantity * leg.multiplier * (1 if leg.side == 'buy' else -1)


def _modeled_option(leg, spot, days, rate, dividend):
    """CRR, 100 steps, continuous rates and dividend yield. Evaluate a column of prices together."""
    import numpy as np
    s=np.asarray(spot,dtype=float)[...,None]
    sign=1 if leg.right=='call' else -1
    if days==0:
        return np.maximum(sign*(s[...,0]-leg.strike),0.)
    if not leg.volatility or not leg.style or rate is None or dividend is None:
        raise ValueError('Time value needs exercise style, IV, rate and dividend yield.')
    steps=100
    dt=days/(365*steps)
    u=exp(leg.volatility*sqrt(dt))
    if u==1:
        raise ValueError('IV is too small for the scenario model.')
    q=(exp((rate-dividend)*dt)-1/u)/(u-1/u)
    if not 0<=q<=1:
        raise ValueError('Rate, dividend yield and IV are incompatible with the scenario model.')
    discount=exp(-rate*dt)
    assets=s*(u**np.arange(-steps,steps+1))
    exercise=np.maximum(sign*(assets-leg.strike),0.)
    values=exercise[...,::2]
    for offset in range(1,steps+1):
        values=discount*(q*values[...,1:]+(1-q)*values[...,:-1])
        if leg.style=='american':
            np.maximum(values,exercise[...,offset:-offset:2],out=values)
    return values[...,0]


def _marks(legs, prices, day, draft, stock, entry, fraction=0.):
    import numpy as np
    spots=np.asarray(prices,dtype=float)
    pnl=(stock['quantity']*(spots-stock['entryPrice']) if stock else np.zeros_like(spots))-entry
    for leg in legs:
        remain=(date.fromisoformat(leg.expiry or draft.expiry)-day).days+fraction
        pnl+=_modeled_option(leg,spots,remain,draft.rate,draft.dividendYield)*_units(leg)
    if not np.isfinite(pnl).all():
        raise ValueError('Nonfinite option valuation.')
    return pnl.tolist()


def forecast_expiry_scenarios(draft, forecast, valuation):
    from app.python_models.forecast_components import COMPONENTS

    market=forecast.get('marketData',{})
    component=COMPONENTS.get(forecast.get('component'))
    if (forecast.get('status')!='complete' or not component or component.task!='ohlc' or not component.method.startswith('kronos-')
            or market.get('timeframe')!='1Day' or not draft.underlying
            or market.get('symbol')!=draft.underlying.upper()):
        raise TradingBoundaryError('Choose a saved daily Kronos forecast for the draft underlying.')
    if draft.asOf and (forecast.get('cutoff') or '')[:10]>draft.asOf:
        raise TradingBoundaryError('The forecast cutoff is after the requested scenario date.')
    targets=forecast.get('targets',[])
    try:
        lead=[stamp[:10] for stamp in targets].index(draft.expiry)+1
    except ValueError as error:
        raise TradingBoundaryError('The selected forecast does not cover the exact expiry session.') from error
    paths=forecast.get('native',{}).get('candles',{}).get('samplePaths',[])
    if not paths:
        raise TradingBoundaryError('The selected forecast has no sampled candles.')

    ranges=[]
    closes=[]
    legs=[*draft.legs,draft.hedge] if draft.hedge else draft.legs
    strikes=sorted({(leg.right,leg.strike) for leg in legs})
    touches={strike:[0,0] for strike in strikes}
    paths_grid=[]
    for path in paths:
        points=[None]*lead
        for cell in path.get('points',[]):
            step=cell.get('step')
            if type(step) is not int or not 1<=step<=lead or cell.get('valid') is False:
                continue
            bounds=[cell.get(k) for k in ('low','open','close','high')]
            if (all(type(v) in (int,float) and isfinite(v) and v>0 for v in bounds)
                    and bounds[0]<=min(bounds[1:3])<=max(bounds[1:3])<=bounds[-1]
                    and cell.get('timestamp','')[:10]==targets[step-1][:10]):
                points[step-1]=bounds
        if len(paths_grid)<48:
            paths_grid.append([dict(date=targets[i][:10],close=pt[2]) for i,pt in enumerate(points) if pt])
        observed=[point for point in points if point is not None]
        incomplete=len(observed)<lead
        if not incomplete:
            ranges.append((min(point[0] for point in observed),max(point[-1] for point in observed)))
        if points[-1] is not None:
            closes.append(points[-1][2])
        for right,strike in strikes:
            hit=any(point[-1]>=strike if right=='call' else point[0]<=strike for point in observed)
            touches[right,strike][0]+=int(hit)
            touches[right,strike][1]+=int(incomplete and not hit)

    entry=valuation['combined' if draft.hedge else 'idea']['entryCost']
    stock=valuation.get('stockLeg')
    payoffs=_marks(legs,closes,date.fromisoformat(draft.expiry),draft,stock,entry)
    limits=valuation['combined' if draft.hedge else 'idea']['breakevens']
    breaches=[dict(price=k,below=sum(p<k for p in closes),above=sum(p>k for p in closes)) for k in limits]
    adverse=[dict(maxRise=max(0.,hi-draft.spot),maxDecline=max(0.,draft.spot-lo)) for lo,hi in ranges] if draft.spot else []
    candles=forecast['native']['candles']
    view=candles.get('chart',{})
    chart=None
    if view.get('status')=='available':
        sessions={target[:10] for target in targets[:lead]}

        def through_expiry(rows):
            return [row for row in rows if row['timestamp'][:10] in sessions]

        chart={key:value for key,value in candles.items() if key not in ('samplePaths','chart','points')}
        chart.update(forecastId=forecast['forecastId'],horizon=lead,points=through_expiry(candles['points']),chart={**view,
            **{key:through_expiry(view[key]) for key in ('candles','steps')},
            'trajectories':[{**path,'points':through_expiry(path['points'])} for path in view['trajectories']]})
        if view.get('cloud'):
            chart['chart']['cloud'] = {**view['cloud'], 'targets':through_expiry(view['cloud']['targets'])}
            if valuation.get('condor'):
                from app.python_models.count_condor import range_evidence
                valuation['rangeEvidence'] = range_evidence(view['cloud'], draft.expiry, draft.legs)
    return dict(forecastId=forecast.get('forecastId'),model=component.family,cutoff=forecast.get('cutoff'),expiry=draft.expiry,lead=lead,
                samples=len(paths),completeRangeSamples=len(ranges),validTerminalSamples=len(closes),
                sampledLows=[low for low,_ in ranges],sampledHighs=[high for _,high in ranges],terminalCloses=closes,paths=paths_grid,
                touches=[dict(right=right,strike=strike,observed=touches[right,strike][0],unknown=touches[right,strike][1])
                         for right,strike in strikes],
                terminalBreaches=[dict(strike=l.strike,side=l.side,right=l.right,
                    breached=sum(p>l.strike if l.right=='call' else p<l.strike for p in closes)) for l in legs],
                breakevenBreaches=breaches,adverse=adverse,
                expiryPayoffs=payoffs,positivePayoffs=sum(value>0 for value in payoffs),chart=chart,targets=targets[:lead],
                basis='Sample frequencies and expiry scenarios using the draft premium and fees')


def option_scenarios(draft: ScenarioDraft, *, stock=None) -> dict:
    try:
        expiry = date.fromisoformat(draft.expiry)
        as_of = date.fromisoformat(draft.asOf) if draft.asOf else None
    except ValueError as exc:
        raise TradingBoundaryError('Enter valid scenario dates.') from exc
    idea = draft.legs
    total = [*idea, draft.hedge] if draft.hedge else idea
    try:
        ends=[date.fromisoformat(leg.expiry or draft.expiry) for leg in total]
    except ValueError as error:
        raise TradingBoundaryError('Invalid contract expiration.') from error
    if min(ends)!=expiry or (max(ends)-expiry).days>730:
        raise TradingBoundaryError('Use the earliest listed expiry as the scenario horizon.')
    later=max(ends)>expiry
    strikes = sorted({leg.strike for leg in total})
    centers = [*strikes, draft.spot] if draft.spot else strikes
    low, high = min(centers) * .65, max(centers) * 1.35

    def debit(legs):
        return sum(leg.premium * _units(leg) for leg in legs)

    def costs(legs):
        return debit(legs) + draft.feesPerContract * sum(leg.quantity for leg in legs)

    def pnl(legs, price):
        stock_profit=stock['quantity']*(price-stock['entryPrice']) if stock else 0
        return stock_profit + sum(option_intrinsic(leg.right, leg.strike, price) * _units(leg) for leg in legs) - costs(legs)

    def bounds(legs):
        breakpoints = [0, *sorted({leg.strike for leg in legs})]
        values = [pnl(legs, price) for price in breakpoints]
        tail = sum(_units(leg) for leg in legs if leg.right == 'call') + (stock['quantity'] if stock else 0)
        roots = []
        for x, y, a, b in zip(breakpoints, breakpoints[1:], values, values[1:]):
            if a * b < 0:
                roots.append(x - a * (y - x) / (b - a))
        roots.extend(x for x, y in zip(breakpoints, values) if abs(y) < 1e-8)
        if tail * values[-1] < 0:
            roots.append(breakpoints[-1] - values[-1] / tail)
        return dict(netPremium=debit(legs), entryCost=costs(legs),
                    maxLoss=None if tail < 0 else max(0, -min(values)),
                    maxProfit=None if tail > 0 else max(0, max(values)), breakevens=sorted(set(roots)))

    result = dict(idea=bounds(idea), combined=bounds(total) if draft.hedge else None)
    if stock:
        result['stockLeg'] = stock
    if len(idea) == 4 and not draft.hedge:
        from app.python_models.count_condor import condor_risk
        result['condor'] = condor_risk(idea, -result['idea']['entryCost'])
    extremes = [low, high, *result['idea']['breakevens']]
    if result['combined']:
        extremes.extend(result['combined']['breakevens'])
    low, high = max(0, min(extremes) * .95), max(extremes) * 1.05
    prices = sorted({low, high, *centers, *result['idea']['breakevens'],
                     *(result['combined'] or {}).get('breakevens', [])})
    result.update(curve=[dict(price=price, idea=pnl(idea, price),
                             combined=pnl(total, price) if draft.hedge else None) for price in prices], heatmap=None)
    # The historical payoff breakpoints stay exact. Use a tighter grid around the tradable strikes.
    landmarks=sorted({*centers,*result['idea']['breakevens'],*(result.get('combined') or {}).get('breakevens',[])})
    pad=max((landmarks[-1]-landmarks[0])*.35, (draft.spot or strikes[0])*.015, .01)
    start=max(0.,landmarks[0]-pad)
    end=landmarks[-1]+pad
    entry=costs(total)
    if later:
        import numpy as np
        if stock or draft.hedge:
            raise TradingBoundaryError('Separate stock and hedge overlays require a single expiration.')
        # Close the back contracts at their theoretical marks on the front expiration.
        # Sampled extrema are not contractual bounds.
        xs=sorted({*centers,*np.linspace(start,end,81).tolist()})
        try:
            vals=_marks(total,xs,expiry,draft,None,entry)
        except ValueError as error:
            raise TradingBoundaryError(str(error)) from error
        zeros=[a-u*(b-a)/(v-u) for a,b,u,v in zip(xs,xs[1:],vals,vals[1:]) if u*v<0]
        zeros.extend(x for x,y in zip(xs,vals) if abs(y)<1e-8)
        result.pop('condor',None)
        result.update(frontExpiry=True,curve=[dict(price=x,idea=y,combined=None) for x,y in zip(xs,vals)])
        result['idea'].update(maxLoss=None,maxProfit=None,breakevens=sorted(set(zeros)))
    if (not as_of or as_of > expiry or draft.rate is None or draft.dividendYield is None
            or any(leg.volatility is None or leg.style is None for leg in total)):
        result['heatmapReason'] = 'Pre-expiry modeling requires a date before expiry, each leg’s IV and exercise style, a rate and a dividend yield.'
        return result
    span = (expiry - as_of).days
    if span > 730:
        result['heatmapReason'] = 'The scenario model supports valuation dates within two years of expiry.'
        return result
    dates = [as_of + timedelta(days=offset) for offset in sorted({round(span * i / 10) for i in range(11)})]
    stamps=[d.isoformat() for d in dates]
    fractions=[0.]*len(dates)
    if not span:
        from pandas_market_calendars import get_calendar
        session=get_calendar('NYSE').schedule(start_date=expiry,end_date=expiry)
        if session.empty:
            result['heatmapReason']='No regular session on this expiration date.'
            return result
        opening,closing=session.iloc[0].market_open,session.iloc[0].market_close
        times=[opening+timedelta(minutes=30*i) for i in range(int((closing-opening).total_seconds()/1800))]+[closing]
        stamps=[t.tz_convert('America/New_York').isoformat() for t in times]
        dates=[expiry]*len(times)
        fractions=[(closing-t).total_seconds()/86400 for t in times]
    prices = sorted({*centers,*(start+(end-start)*i/10 for i in range(11))},reverse=True)
    try:
        columns=[_marks(total,prices,day,draft,stock,entry,f) for day,f in zip(dates,fractions)]
        result['heatmap'] = dict(dates=stamps,rows=[
            dict(price=price,values=list(values)) for price,values in zip(prices,zip(*columns))])
    except ValueError as error:
        result['heatmapReason'] = str(error)
    return result
