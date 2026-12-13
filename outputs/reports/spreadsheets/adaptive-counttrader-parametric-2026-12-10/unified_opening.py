# Entity: Trading
# Relationship: Resolves opening direction from completed market bars and time-ordered published confirmations before offering it for forecast validation.
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite

from study_inputs import FEE, NATIVE, sign, stamp


SUB_FIVE_MINUTE_SOURCES = {
    'Handschuh 3-minute range': ('1m observations', False),
    'Talley 1-minute close, gap and retest': ('1m observations', False),
    '1-minute opening scout': ('1m observations', False),
    '2-minute opening mechanism': ('2m observations', False),
}
LARGE = ('Saarva ORB', 'Noise Area Momentum', 'Bateman ORB')
PERSISTENCE = ('hold', 'Ascendro Break and Retest', 'VWAP Reclaim')


@dataclass(frozen=True)
class MarketSession:
    start: int
    close: int
    bars: dict
    memory: dict
    previous_close: float
    opening_rvol: float | None
    source_events: tuple
    lower_timeframe_events: tuple = ()


@dataclass(frozen=True)
class Direction:
    time: int
    side: int
    price: float
    reference: float
    checks: tuple


@dataclass(frozen=True)
class OpeningPolicy:
    name: str
    required: tuple = ()
    any_of: tuple = ()
    zone_minutes: int = 0
    occupied_bars: int = 3
    reversal: bool = False


INITIAL = ('bias', 'Pderer break')
ACTUAL = ('bias', 'Pderer break', 'hold')
STACK = ('bias', 'opening RVOL', 'Pderer break', 'Ascendro Break and Retest',
         'VWAP Trend', 'Saarva ORB', 'Noise Area Momentum', 'Bateman ORB')
POLICIES = (
    OpeningPolicy('A Brusco', ('bias',)),
    OpeningPolicy('B Brusco + opening RVOL', ('bias', 'opening RVOL')),
    OpeningPolicy('C Brusco + Pderer', INITIAL),
    OpeningPolicy('D add opening RVOL', STACK[:3]),
    *(OpeningPolicy(f'{label} add {STACK[i]}', STACK[:i+1]) for i,label in enumerate('EFGHI',3)),
    OpeningPolicy('J maximum compatible', STACK + ('VWAP Reclaim',)),
    OpeningPolicy('Opening continuation without zone', INITIAL, (PERSISTENCE,LARGE)),
    OpeningPolicy('Opening continuation 15m occupancy', INITIAL, (PERSISTENCE,LARGE),15),
    OpeningPolicy('Opening continuation 30m occupancy', INITIAL, (PERSISTENCE,LARGE),30),
    OpeningPolicy('Opening continuation 15m measured only', INITIAL, (PERSISTENCE,LARGE),15,1),
    OpeningPolicy('Opening continuation 30m measured only', INITIAL, (PERSISTENCE,LARGE),30,1),
    OpeningPolicy('Opening reversal 15m occupancy', ('failed breakout', 'reclaim'), (LARGE,),15,reversal=True),
    OpeningPolicy('Opening reversal 30m occupancy', ('failed breakout', 'reclaim'), (LARGE,),30,reversal=True),
    OpeningPolicy('Price acceptance only 30m occupancy', ACTUAL, (),30),
    *(OpeningPolicy(f'Full stack without {check}', tuple(x for x in STACK if x!=check), (),30) for check in STACK),
    *(OpeningPolicy(f'Continuation 30m without {check}', INITIAL, (
        tuple(x for x in PERSISTENCE if x!=check),tuple(x for x in LARGE if x!=check)),30)
      for check in (*PERSISTENCE, *LARGE)),
    *(OpeningPolicy(f'Continuation 30m require {check}', INITIAL+(check,), (PERSISTENCE,LARGE),30)
      for check in (*PERSISTENCE[1:], *LARGE, 'VWAP Trend', 'opening RVOL')),
)


def closes_at(session, end, minutes):
    return [session.bars[t] for t in range(end-minutes*60,end,300)]


def observed_at(session, t):
    bar=session.bars.get(t)
    return bar['open'] if bar else session.bars[t-300]['close'] if t==session.close else None


def no_forecasts(series):
    """Keep only the market, not the archived forecast-adjusted execution state."""
    for t,family,side in series:
        if family!='Existing CountTrader':
            yield t,family,side


def zone_at(session, at, clock):
    from app.python_models.trading_chart_context import measure_liquidity_intervals

    geometry=session.memory
    if geometry.get('status')!='available' or stamp(geometry['cutoff'])>session.start:
        return None
    regions=geometry['regions']
    if not regions or any(row['low']>=row['high'] for row in regions):
        return None
    # The shared allocation API uses upper/lower price-bin buckets. The center band's identity is restored below.
    intervals=[dict(r,side='upper' if r['side']=='middle' else r['side']) for r in regions]
    measured=measure_liquidity_intervals(closes_at(session,at,clock),intervals,include_visits=True)
    if measured['status']!='available':
        return None
    sides={r['id']:r['side'] for r in regions}
    bands=[dict(r,side=sides[r['id']]) for r in measured['candles'] if r['volume']>0 and r['occupiedIntervals']>0
           and r['delta'] is not None and isfinite(r['delta']) and r['intensity']>0 and isfinite(r['intensity'])]
    if not bands:
        return None
    return dict(time=at,minutes=clock,low=min(r['low'] for r in regions),high=max(r['high'] for r in regions),
                occupancy=max(r['occupiedIntervals'] for r in bands),harvestDepth=geometry.get('harvestDepth'),
                atr=geometry.get('atr'),bands=bands,sourceVolume=measured['sourceVolume'],
                allocatedVolume=measured['allocatedEdgeVolume'])


def zone_matches(region, minimum):
    return region is not None and region['occupancy']>=minimum


def validate_count(direction, forecasts, session_start):
    """Called with a finalized market direction. This cannot write to the opening engine."""
    if direction is None:
        return 'market direction unavailable', None
    cutoff,count,median=forecasts
    if not cutoff or stamp(cutoff)>=session_start or count is None or not isfinite(count):
        return 'forecast unavailable before open', None
    if direction.side*count<=0:
        return 'Count neutral' if count==0 else 'Count invalidated by opening', None
    if median is None or not isfinite(median) or median<=0:
        return 'predicted close unavailable', None
    reward=direction.side*(median-direction.price)-FEE*(median+direction.price)
    return ('validated' if reward>0 else 'insufficient net forecast room'),reward


def reaches(quote, boundary, direction):
    return direction*(quote-boundary)>0


def confirmed_bounds(session, at):
    clocks=(5,15,30)
    return {clock:(min(b['low'] for b in bars),max(b['high'] for b in bars)) for clock in clocks
            if at>=session.start+clock*60 and (bars := closes_at(session,session.start+clock*60,clock))}


def decision_stream(session, policies=POLICIES, *, opening_weights=None, minimum_sources=2,
                    entry_deadline=None, decision_minutes=None):
    """Return first market decision per policy and a causal observation ledger for review."""
    events=defaultdict(list)
    for t,family,side in no_forecasts(session.source_events):
        if session.start<=t<session.close:
            events[t].append((family,side))
    latest={}
    accepted={}
    ledger=[]
    zones={}
    readiness={}
    if session.lower_timeframe_events:
        ledger.append(dict(time=session.start,state='DISABLED',source='sub-five-minute research sources'))
    volume=weighted=0.
    first=session.bars[session.start]
    opening=sign(first['close']-first['open'])
    trigger_time=failed_time=0
    held=0
    last_state=None
    side=0
    for t in range(session.start+300,session.close,300):
        if entry_deadline is not None and t>entry_deadline:
            break
        elapsed=(t-session.start)//60
        b=session.bars[t-300]
        quote=session.bars[t]['open']
        volume+=b['volume']
        weighted+=b['volume']*(b['high']+b['low']+b['close'])/3
        session_vwap=weighted/volume if volume else None
        raw=events[t]
        # A source latch survives only while its own structural reference holds.
        bounds=confirmed_bounds(session,t)
        for family,clock in (('Ascendro Break and Retest',5),('Saarva ORB',15),('Bateman ORB',30)):
            if family in latest:
                _,prior_side=latest[family]
                edge=bounds[clock][int(prior_side>0)]
                if not reaches(b['close'],edge,prior_side):
                    ledger.append(dict(time=t,state='CONFIRMATION_INVALIDATED',side=prior_side,source=family,reference=edge))
                    latest.pop(family)
        if elapsed%30==0:
            latest.pop('Noise Area Momentum',None)
        if session_vwap is not None and b['close']!=session_vwap:
            latest['VWAP Trend']=(t,sign(b['close']-session_vwap))
            if ('VWAP Reclaim' in latest and not reaches(b['close'],session_vwap,latest['VWAP Reclaim'][1])):
                ledger.append(dict(time=t,state='CONFIRMATION_INVALIDATED',side=latest['VWAP Reclaim'][1],
                                   source='VWAP Reclaim',reference=session_vwap))
                latest.pop('VWAP Reclaim')
        for family,native_side in raw:
            latest[family]=(t,native_side)
            ledger.append(dict(time=t,state='SOURCE_OBSERVED',source=family,side=native_side,reference=quote))
        if elapsed==30:
            latest['Opening Session Momentum early return']=(t,sign(b['close']-session.previous_close))
        for tf in (15,30,60,240):
            if elapsed%tf!=0:
                continue
            zones[tf]=zone_at(session,t,tf)
            region=zones[tf]
            if region is not None:
                ledger.append(dict(time=t,state='LIQUIDITY_ZONE_READY',source=f'{tf}m Market Memory',
                                   occupancy=region['occupancy'],bands=region['bands']))
                for minimum in (1,3):
                    if zone_matches(region,minimum):
                        readiness.setdefault((tf,minimum),t)

        high,low=first['high'],first['low']
        broke_up=b['high']>high
        broke_down=b['low']<low
        original=high if opening>0 else low
        armed=latest.get('Pderer ORB',(0,0))[1]==opening
        if elapsed>5 and opening and armed and broke_up!=broke_down and (broke_up if opening>0 else broke_down):
            if not trigger_time:
                trigger_time=t
                ledger.append(dict(time=t,state='BREAKOUT_OBSERVED',source='Pderer ORB',side=opening,reference=original))
        if trigger_time and not reaches(b['close'],original,opening):
            if not failed_time or held:
                failed_time=t
                ledger.append(dict(time=t,state='REVERSAL_CANDIDATE',source='failed opening break',side=-opening,reference=original))
            held=0
        elif trigger_time and reaches(b['close'],original,opening):
            held=held+1 if t>trigger_time else 1
        side=sign(b['close']-high) if b['close']>high else -1 if b['close']<low else 0
        reliability = {}
        votes = {}
        contributions = {}
        if opening_weights is not None and (not decision_minutes or elapsed%decision_minutes==0):
            readings = {family:(known,vote) for family,(known,vote) in latest.items()
                        if known<=t and vote and t-known<3600}
            readings['Brusco Opening Bias'] = session.start+300,opening
            readings['Pderer ORB'] = trigger_time,opening if trigger_time and side==opening else 0
            early_momentum = readings.pop('Opening Session Momentum early return',None)
            if early_momentum:
                readings['Opening Session Momentum'] = early_momentum
            previous=session.bars[t-600]['close'] if elapsed>=10 else b['open']
            crossing=1 if previous<=high<b['close'] else -1 if previous>=low>b['close'] else 0
            if crossing:
                readings['Existing CountTrader'] = t,crossing
            votes = {family:vote for family,(_,vote) in readings.items() if vote}
            reliability = {family:opening_weights(family,readings[family][0]) for family in votes}
            contributions = {family:vote*reliability[family] for family,vote in votes.items()}
            if decision_minutes:
                ledger.append(dict(time=t,state='MEASURED_OPENING_BIN',priceSide=side,score=sum(contributions.values()),
                    votes=votes,weights=reliability,zoneReady=zone_matches(zones.get(30),3),holdingBars=held))
        if t>=session.close-1800:
            continue
        for p in policies:
            if decision_minutes and (elapsed<30 or elapsed%decision_minutes):
                continue
            key = (p.name,t) if decision_minutes else p.name
            if key in accepted:
                continue
            if p.required in (('bias',),('bias','opening RVOL')):
                opened=bool(opening and elapsed==5 and ('opening RVOL' not in p.required or
                                    session.opening_rvol is not None and session.opening_rvol>=1))
                if opened:
                    accepted[key]=Direction(t,opening,quote,original,p.required)
                continue
            direction=-opening if p.reversal else opening if 'bias' in p.required else side
            boundary=high if direction>0 else low
            if not direction or side!=direction or not reaches(quote,boundary,direction):
                continue
            checks={'bias'} if direction==opening else set()
            if trigger_time and direction==opening:
                checks.add('Pderer break')
            if session.opening_rvol is not None and session.opening_rvol>=1:
                checks.add('opening RVOL')
            if held>=2:
                checks.add('hold')
            if failed_time and t>failed_time and side==-opening:
                checks.update(('failed breakout','reclaim'))
            prerequisite=failed_time if p.reversal else trigger_time
            for family,(known,d) in latest.items():
                if d==direction and known>=prerequisite and (family not in PERSISTENCE[1:] or known>prerequisite):
                    checks.add(family)
            if not all(m in checks for m in p.required) or not all(checks.intersection(group) for group in p.any_of):
                continue
            if p.zone_minutes and not zone_matches(zones.get(p.zone_minutes),p.occupied_bars):
                continue
            if opening_weights is not None:
                if (direction * sum(contributions.values()) <= 0
                        or sum(direction * v > 0 for v in contributions.values()) < minimum_sources):
                    continue
                ledger.append(dict(time=t, state='EDGE_WEIGHTED_OPENING', source=p.name, side=direction,
                                   votes=votes, weights=reliability,
                                   score=sum(contributions.values())))
            accepted[key]=Direction(t,direction,quote,boundary,tuple(sorted(checks)))
            ledger.append(dict(time=t,state='DIRECTION_CONFIRMED',side=direction,source=p.name,reference=boundary))
            if p.name=='Opening continuation 30m occupancy':
                votes={name:latest.get(name,(0,0))[1] for name in NATIVE}
                votes['Brusco Opening Bias']=opening
                votes['Pderer ORB']=opening if trigger_time and side==opening else 0
                votes['Opening Session Momentum']=latest.get('Opening Session Momentum early return',(0,0))[1]
                # Recalculate just the existing raw five-minute crossing instead of reading its forecast-assisted order decision.
                previous=session.bars[t-600]['close'] if elapsed>=10 else b['open']
                votes['Existing CountTrader']=1 if previous<=high<b['close'] else -1 if previous>=low>b['close'] else 0
                ledger.append(dict(time=t,state='OPENING_VOTES',side=direction,source=p.name,votes=votes))
        state = 'INITIAL_BIAS' if elapsed==5 else 'BREAKOUT_HELD' if held>=2 else 'BREAKOUT_OBSERVED' if trigger_time else 'RANGE_ESTABLISHED'
        if state!=last_state:
            ledger.append(dict(time=t,state=state,side=opening,source='opening range',reference=original))
            last_state=state
    return accepted,ledger,readiness


