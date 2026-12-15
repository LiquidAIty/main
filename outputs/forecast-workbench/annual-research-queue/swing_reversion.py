# Entity: Trading
# Relationship: Compares protective exits with retained pullbacks in the recorded swing host's cash and share ledger using only historical bars.
from collections import defaultdict
from datetime import datetime,timedelta
from math import floor,fsum,isclose
from statistics import median
from swing_alignment import records,export,read_gzip,ROOT,HOLDOUT,LAST
from session_inputs import observed,NY,read,calendar

FEE=.0005
# Fixed exploratory alternatives, not fitted thresholds.
POLICIES=('close_today','protected','retained','retained_trail','retained_half')
TIMING=('first_hourly_dip','momentum','day_signal')


def at(stamp):
    return datetime.fromisoformat(stamp).astimezone(NY)


def target_fill(bar,stop,target):
    # A pre-existing stop fills through an opening gap. Intrabar ties favor the stop.
    o=bar['open']
    if o<=stop:return o,'gap_stop'
    if o>=target:return o,'recovery'
    if bar['low']<=stop:return stop,'stop'
    if bar['high']>=target:return target,'recovery'
    return None,None


def prepare(host,source):
    symbol=host['ticker']
    orders=defaultdict(list)
    for f in host['fills']:
        assert f.get('orderType')=='market'
        orders[f['session']].append(f)
    equity={e['session']:e['equity'] for e in host['equity']}
    decision={d['session']:d for d in host['decisions']}
    prices={b['session']:b for b in read(ROOT/symbol/'market.json')['rows']}
    days=observed(symbol)['days']
    times=set()
    if source:
        saved=read_gzip(ROOT/symbol/'pullback-signals.json.gz')
        assert saved['receipt']==source['receipt']
        times={at(t) for t in saved['signals']}
    cash=host['initial']
    qty=0
    sessions=[]
    basis=0.
    for day,closing in equity.items():
        for f in orders[day]:
            assert isclose(f['price'],prices[day]['open'],abs_tol=.0001),(symbol,day,'non-opening fill')
            n=f['quantity'] if f['side']=='buy' else -f['quantity']
            basis+=n*f['price'] if n>0 else n*basis/qty
            cash-=n*f['price']+f['tradeCost']
            qty+=n
        assert qty>=0 and cash>=-.005
        assert isclose(cash+qty*prices[day]['close'],closing,abs_tol=.01),(symbol,day)
        if day<HOLDOUT:
            starting=closing
            continue
        candles=days[day]['bars']
        assert candles and at(decision[day]['cutoff'])<at(candles[0]['timestamp'])
        start=at(candles[0]['timestamp']).replace(hour=9,minute=30)
        assert at(candles[-1]['availableAfter'])==calendar()[day][1],(symbol,day,'missing closing bar')
        session=dict(day=day,clock=start,host_shares=qty,cash=cash,basis=basis,
            equity=closing,allowed=bool(qty and host['support'][day]),bars=candles,
            gaps=days[day]['complete']==False,signals=times,action=decision[day]['action'])
        sessions.append(session)
    return starting,sessions


def run(symbol,host,starting,sessions,timing,policy,source):
    half=policy in ('retained_half','close_half','close_half_trail','retained_half_trail')
    trail_enabled=policy in ('retained_trail','close_trail','close_half_trail','retained_half_trail')
    close_daily=policy in ('close_today','protected','close_half','close_trail','close_half_trail')
    if policy not in POLICIES and not (half or trail_enabled):raise ValueError(policy)
    # Fixed incremental sleeve consumes only uncommitted host funds. The transfer
    # changes management responsibility only. There is no second purchase or cost reset.
    cashflow=0.
    position=None
    trades=[]
    marks=[]
    transfers=[]
    peak=starting
    worst=peak_committed=max_total=0.
    min_available=starting
    gap_days=locked=0
    for index,s in enumerate(sessions):
        day=s['day']
        tape=s['bars']
        opening=tape[0]['open'] if at(tape[0]['timestamp'])==s['clock'] else None
        traded=position is not None
        armed=False
        pending=None
        if s['gaps']:gap_days+=1
        for j,b in enumerate(tape):
            stamp=at(b['timestamp'])
            close_time=at(b['availableAfter'])
            final=j==len(tape)-1
            op=b['open']
            if pending and not position:
                trigger,limit,goal,units,distance=pending
                pending=None
                if stamp==trigger and op<=limit:
                    assert s['allowed'] and units>0 and not traded
                    cost=units*op*(1+FEE)
                    assert cost<=s['cash']+cashflow+.005
                    cashflow-=cost
                    position=dict(day=day,entry=stamp.isoformat(),quantity=units,basis=cost,
                        entry_price=op,target=goal,stop=op-distance,initial_stop=op-distance,high=op,
                        low=op,retained=False,index=index,missing_interval=s['gaps'])
                    traded=True
                    peak_committed=max(peak_committed,units*op)
                    # An exit within the entry bar still consumed cash and principal.
                    min_available=min(min_available,s['cash']+cashflow)
                    max_total=max(max_total,s['basis']+units*op)
            if position:
                pos=position
                q=pos['quantity']
                risk_revoke=not s['allowed'] or s['cash']+cashflow<-.005
                if s['gaps']:pos['missing_interval']=True
                if j==0 and risk_revoke:
                    px,reason=op,'host_invalidated' if not s['allowed'] else 'capital_recalled'
                else:
                    px,reason=target_fill(b,pos['stop'],pos['target'])
                at_open=px is not None and px==op
                if px is None:
                    pos['high']=max(pos['high'],b['high'])
                    # A trailing level becomes active only after its bar has closed.
                    if trail_enabled:
                        floor_price=pos['basis']/(q*(1-FEE))
                        trail=pos['high']-.5*(pos['entry_price']-pos['initial_stop'])
                        if trail>floor_price:pos['stop']=max(pos['stop'],trail)
                    if final:
                        # Scheduled close or a resting limit-on-close at the round-trip cost.
                        if close_daily or index-pos['index']>=4 or b['close']>=pos['basis']/(q*(1-FEE)):
                            px=b['close']
                            reason='time_limit' if index-pos['index']>=4 else 'close'
                        elif not pos['retained']:
                            pos['retained']=True
                            transfers.append(dict(date=day,entry=pos['entry'],shares=q,basis=pos['basis'],
                               unrealized=q*b['close']-pos['basis'],host_cash_after_reservation=s['cash']+cashflow))
                # The full exit-bar low is conservative when the two extremes are unordered.
                pos['low']=min(pos['low'],min(op,px) if at_open else b['low'])
                if px is not None:
                    if reason=='stop' and px>pos['initial_stop']:reason='trailing'
                    proceeds=q*px*(1-FEE)
                    cashflow+=proceeds
                    exit_clock='open' if at_open else 'close' if reason in ('time_limit','close') else 'within_bar'
                    trades.append(dict(**pos,exit=(stamp if at_open else close_time).isoformat(),
                        exit_clock=exit_clock,exit_bar=stamp.isoformat(),exit_price=px,reason=reason,
                        net=proceeds-pos['basis'],fees=q*(pos['entry_price']+px)*FEE,
                        holding_sessions=1+index-pos['index'],adverse=pos['low']/pos['entry_price']-1))
                    position=None
            if not position and not traded and s['allowed'] and not final and opening is not None:
                prior=b['close']
                elapsed=(close_time-s['clock']).total_seconds()/60
                if prior<opening and elapsed%60==0:armed=True
                if prior>=opening:armed=False
                previous=tape[j-1] if j>0 else None
                confirmed=previous and at(previous['availableAfter'])==stamp and prior>previous['high']
                signal=(prior<opening and (close_time in s['signals'] if timing=='day_signal' else
                        armed and (confirmed if timing=='momentum' else elapsed%60==0)))
                if signal:
                    # Use only the completed bar for the buy limit, sizing and exit target.
                    goal=(opening+prior)/2 if half else opening
                    limit=min(prior*1.001,goal*(1-FEE)/(1+FEE))
                    distance=limit*(.0075 if policy=='protected' else .02)
                    room=min(host['initial']*.10,s['cash']+cashflow,s['host_shares']*prior*.25)
                    units=floor(min(room/(limit*(1+FEE)),host['initial']*.0025/(distance+2*limit*FEE)))
                    if units>0 and prior*(1+FEE)<goal*(1-FEE):
                        pending=(close_time,limit,goal,units,distance)
                    else:locked+=1
            min_available=min(min_available,s['cash']+cashflow)
            assert s['cash']+cashflow>=-.005,(symbol,day,policy)
            max_total=max(max_total,s['basis']+(position['entry_price']*position['quantity'] if position else 0.))
        mark=s['equity']+cashflow+(position['quantity']*tape[-1]['close'] if position else 0.)
        peak=max(peak,mark)
        worst=max(worst,1-mark/peak)
        marks.append(dict(session=day,host_equity=s['equity'],combined=mark,child_cash_change=cashflow,
            retained_quantity=position['quantity'] if position else 0,available_cash=s['cash']+cashflow,
            held_basis=position['basis'] if position else 0.,
            open_mark=position['quantity']*tape[-1]['close']-position['basis'] if position else 0.,
            host_principal=s['basis']))
    realized=fsum(t['net'] for t in trades)
    unrealized=position['quantity']*sessions[-1]['bars'][-1]['close']-position['basis'] if position else 0.
    incremental=marks[-1]['combined']-marks[-1]['host_equity']
    assert isclose(realized+unrealized,incremental,abs_tol=.005)
    assert isclose(realized-(position['basis'] if position else 0.),cashflow,abs_tol=.005)
    assert all(t['basis']==t['entry_price']*t['quantity']*(1+FEE) for t in trades)
    assert len(set(t['entry'] for t in trades))==len(trades)
    tag=dict(ticker=symbol,host=host['bot'],host_receipt=host['receipt'],timing=timing,policy=policy,
             source=source['bot'] if timing=='day_signal' and source else None)
    summary=dict(**tag,host_net=marks[-1]['host_equity']-starting,combined_net=marks[-1]['combined']-starting,
        incremental_net=incremental,realized=realized,unrealized=unrealized,open_positions=int(position is not None),
        closed=len(trades),retained=len(transfers),profitable=sum(t['net']>0 for t in trades),
        profitable_after_transfer=sum(t['retained'] and t['net']>0 for t in trades),
        still_open_basis=position['basis'] if position else 0.,gross_losses=fsum(-min(t['net'],0) for t in trades),
        fees=fsum(t['fees'] for t in trades)+(position['quantity']*position['entry_price']*FEE if position else 0),
        peak_entry_principal=peak_committed,peak_combined_basis=max_total,minimum_cash=min_available,
        capital_efficiency=incremental/peak_committed if peak_committed else None,
        maximum_combined_close_drawdown=worst,median_sessions=median(t['holding_sessions'] for t in trades) if trades else None,
        worst_adverse=min((t['adverse'] for t in trades),default=None),tape_gap_sessions=gap_days,
        trades_with_gap=sum(t['missing_interval'] for t in trades),blocked=locked,
        trailing_exits=sum(t['reason']=='trailing' for t in trades),target_exits=sum(t['reason']=='recovery' for t in trades),
        invalidations=sum(t['reason']=='host_invalidated' for t in trades))
    return summary,[dict(**tag,**t) for t in trades],[dict(**tag,**t) for t in transfers],[dict(**tag,**t) for t in marks]


def study():
    scores=[];fills=[];transfers=[];marks=[]
    signals={r['ticker']:r for r in records('day-entry-sources.csv') if r['selected']=='True'}
    for r in records('swing-hosts.csv'):
        t=r['ticker']
        host=read_gzip(ROOT/t/'host-evidence.json.gz')
        assert host['receipt']==r['receipt']
        source=signals.get(t)
        starting,sessions=prepare(host,source)
        for timing in TIMING:
            for policy in POLICIES:
                score,trades,retained,curve=run(t,host,starting,sessions,timing,policy,source)
                scores.append(score)
                fills.extend(trades)
                transfers.extend(retained)
                marks.extend(curve)
        print(t,len(fills),len(transfers),flush=True)
    export('hosted-results.csv',scores)
    export('hosted-trades.csv',fills)
    export('hosted-transfers.csv',transfers)
    export('hosted-equity.csv',marks)
    totals=[]
    for timing in TIMING:
        for policy in POLICIES:
            group=[r for r in scores if r['timing']==timing and r['policy']==policy]
            assert len(group)==18
            stats=dict(timing=timing,policy=policy,active_tickers=sum(r['closed']+r['open_positions']>0 for r in group))
            for k in ['closed','profitable','target_exits','trailing_exits','invalidations','retained','profitable_after_transfer',
                      'open_positions','incremental_net','realized','unrealized','fees','gross_losses','trades_with_gap']:
                stats[k]=round(fsum(r[k] for r in group),4)
            print(timing,policy,stats['closed'],stats['retained'],stats['incremental_net'],flush=True)
            totals.append(stats)
    export('hosted-summary.csv',totals)

if __name__=='__main__':study()
