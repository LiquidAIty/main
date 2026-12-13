# Entity: Trading
# Relationship: Compares saved whole-candle direction heads and completed observed trend readings with the timestamped opening vote.
import csv
from bisect import bisect_right
from collections import Counter, defaultdict

from opening_direction_lifecycle import hourly_indicators
from study_inputs import FEE, OUT, SYMBOLS, cutoff_sources, divide, inputs, read, sign, stamp, write_csv
from unified_opening import Direction, validate_count


DIRECT=('hmm.direction','mlp.direction','gaussiannb.direction')
ANALOGUE='analogue.direction'
JEV='jev.direction_sequence'
CHECKS=('30m from open','60m from open','240m from open','existing confirmed entry')
PRIMARY='Opening continuation 30m occupancy'


def csv_rows(path):
    with (OUT/path).open(encoding='utf-8-sig',newline='') as handle:
        yield from csv.DictReader(handle)


def archive_heads():
    forecasts=defaultdict(dict)
    for row in csv_rows('individual-model-forecast-observations.csv'):
        if row['model'] not in (*DIRECT,ANALOGUE) or row['forecastAvailableByReplayCutoff']!='True':
            continue
        name=row['model']; key=row['symbol'],row['session']
        direction=int(row['predictionDirection']) if row['predictionDirection'] else None
        saved=(stamp(row['forecastCutoff']),direction)
        if name in forecasts[key] and forecasts[key][name]!=saved:
            raise ValueError(f'Ambiguous archived direction for {key} {name}')
        forecasts[key][name]=saved
    return forecasts


def after_close(check,actual,category):
    if check is None or not check:
        return
    category['calls']+=1
    category['callsLong']+=check>0
    category['callsShort']+=check<0
    category['correct']+=actual==check


def measured_direction(r,trends,setup):
    when=int(r['time']); score=int(r['score'])
    row=next(((minutes,v) for minutes,rows in trends for v in reversed(rows) if v['time']<=when),(None,{}))
    minutes,reading=row
    st=reading.get('supertrend'); efficiency=reading.get('efficiency')
    trend_votes=(1 if st and st['direction']=='up' else -1 if st else 0,
                 sign(efficiency) if efficiency is not None else 0)
    final_score=score+sum(trend_votes)
    # A tally can support the observed breakout or veto it. Order direction still needs an actual range break.
    side=sign(final_score); breakout_side=int(setup['side'])
    direction=Direction(when,side,float(r['quote']),float(setup['reference']),('opening votes','observed trend')) if side==breakout_side else None
    return direction,dict(trendMinutes=minutes,trendTime=reading.get('time'),supertrendVote=trend_votes[0],signedERVote=trend_votes[1],
        scoreBeforeTrend=score,scoreAfterTrend=final_score,confirmedRangeBreak=breakout_side,rangeStillSupported=direction is not None,
        trendStrength=abs(efficiency) if efficiency is not None else None)


def evaluate_stages(r,raw,measured,setup,consensus,with_analogue,summary):
    direction,market=measured
    policies={
        'original confirmed 30m breakout':int(setup['side']),
        'running vote supports confirmed range':int(r['side']) if int(r['side'])==int(setup['side']) else 0,
        'running vote and observed trend':direction.side if direction else 0,
        'market then three direct heads':direction.side if direction and direction.side==consensus else 0,
        'market then three plus analogue':direction.side if direction and direction.side==with_analogue else 0,
    }
    state,_=validate_count(direction,(raw.get('cutoff'),raw.get('count'),raw.get('median')),raw['first'])
    policies['market then Count and economic room']=direction.side if direction and state=='validated' else 0
    policies['market then both forecast checks']=direction.side if direction and state=='validated' and direction.side==consensus else 0
    when=int(r['time']); quote=float(r['quote']); next_hour=when+3600
    targets={'official close':raw['officialClose'],'next 60 minutes':raw['bars'].get(next_hour,{}).get('open')}
    for policy,side in policies.items():
        for label,target in targets.items():
            if target is None:
                continue
            for ticker in (r['ticker'],'ALL'):
                cell=summary[ticker,policy,label]
                cell['baseEntries']+=1
                if side:
                    signed=side*(target-quote)
                    cell.update(calls=1,buy=int(side>0),sell=int(side<0),correct=int(signed>0),
                                netBps=10000*(signed-FEE*(target+quote))/quote)
    return dict(ticker=r['ticker'],session=r['session'],time=r['timeET'],**market,
                measuredDirection=direction.side if direction else 0,directModelDirection=consensus,
                analogueIncludedDirection=with_analogue,countValidation=state,**policies)


def main():
    _,markets=inputs()
    forecast=archive_heads()
    ongoing={}
    for ticker,path in cutoff_sources().items():
        saved=read(path)['fitness7Counts']
        for session,day in markets[ticker]['days'].items():
            active=next((v.get('vote') for v in saved.get(day['cutoff'],{}).get('votes',[]) if v['component']==JEV),None)
            if active in (-1,0,1):
                ongoing[ticker,session]=(stamp(day['cutoff']),active)
    hourly={ticker:hourly_indicators(ticker,markets[ticker]['days']) for ticker in SYMBOLS}
    half_hour={ticker:hourly_indicators(ticker,markets[ticker]['days'],30) for ticker in SYMBOLS}
    original={(r['ticker'],r['session']):r for r in csv_rows('unified-opening-decisions.csv')
              if r['method']==PRIMARY and r['confirmed']=='True'}
    output=[]; metrics=defaultdict(Counter); staged=[]; stage_metrics=defaultdict(Counter)
    for r in csv_rows('unified-opening-running-vote-count-checks.csv'):
        if r['method']!='new confirmations' or r['checkpoint'] not in CHECKS:
            continue
        ticker,date,clock=r['ticker'],r['session'],r['checkpoint']
        key=ticker,date
        raw=markets[ticker]['days'][date]
        when=int(r['time']); quote=float(r['quote']); direction=int(r['side'])
        rows=hourly[ticker][date]
        measured=None
        if clock=='existing confirmed entry':
            choices=((60,rows),(30,half_hour[ticker][date]))
            measured=measured_direction(r,choices,original[key])
        active=dict(forecast[key]); jev=ongoing.get(key)
        if jev:
            active[JEV]=jev
        votes={k:v for k,(at,v) in active.items() if at<raw['first']}
        consensus=sign(sum(votes[k] or 0 for k in DIRECT if k in votes))
        with_analogue=sign(sum(votes[k] or 0 for k in (*DIRECT,ANALOGUE) if k in votes))
        j=bisect_right([b['time'] for b in rows],when)-1
        trend=rows[j] if j>=0 else {}
        st=trend.get('supertrend')
        supertrend_side=1 if st and st['direction']=='up' else -1 if st else None
        signed_er=trend.get('efficiency')
        er_side=sign(signed_er) if signed_er is not None else None
        actual=sign(raw['officialClose']-quote)
        daily_actual=sign(raw['officialClose']-raw['previous']['close'])
        if measured is not None:
            staged.append(evaluate_stages(r,raw,measured,original[key],consensus,with_analogue,stage_metrics))
        output.append(dict(ticker=ticker,session=date,checkpoint=clock,time=r['timeET'],marketScore=int(r['score']),
            marketDirection=direction,fullCount=r['preOpenCount'],**votes,directThree=consensus,plusAnalogue=with_analogue,
            observedHourlySupertrend=supertrend_side,observedHourlySignedER=signed_er,
            observedHourlyTrendAvailableAfter=trend.get('time'),actualFromQuote=actual,actualFromPriorClose=daily_actual))
        for pool in (ticker,'ALL'):
            for label,value in (*[(k,votes.get(k)) for k in (*DIRECT,ANALOGUE,JEV)],('three direct heads',consensus),
                                ('three plus analogue',with_analogue),('running market vote',direction),
                                ('observed hourly Supertrend',supertrend_side),('observed hourly ER sign',er_side)):
                if label in ('observed hourly Supertrend','observed hourly ER sign') and value is None:
                    continue
                relation='agrees' if value and direction==value else 'opposes' if value and direction==-value else 'no comparison'
                for base,outcome in (('from checkpoint quote',actual),('from prior close',daily_actual)):
                    for group in ('all',relation):
                        metric=metrics[pool,clock,label,base,group]
                        metric['observations']+=1
                        after_close(value,outcome,metric)
                        if value and direction and group==relation:
                            metric['marketRight']+=direction==outcome
                            if signed_er is not None:
                                metric['absoluteERSum']+=abs(signed_er);metric['erSamples']+=1
    write_csv('unified-opening-direction-cross-checks.csv',output)
    write_csv('unified-opening-direction-cross-check-summary.csv',(dict(ticker=t,checkpoint=k,method=m,reference=b,
        relation=g,**totals,accuracy=divide(totals['correct'],totals['calls']),
        marketAccuracyOnJointCalls=divide(totals['marketRight'],totals['calls']) if g in ('agrees','opposes') else None,
        meanAbsoluteER=divide(totals['absoluteERSum'],totals['erSamples'])) for (t,k,m,b,g),totals in sorted(metrics.items())))
    write_csv('unified-opening-ordered-confirmations.csv',staged)
    write_csv('unified-opening-ordered-confirmation-summary.csv',(dict(ticker=t,policy=p,target=h,**n,
        accuracy=divide(n['correct'],n['calls']),meanNetBps=divide(n['netBps'],n['calls']))
        for (t,p,h),n in sorted(stage_metrics.items())))
    print('Forecast and trend cross-checks',len(output),'ordered entry checks',len(staged),flush=True)


if __name__=='__main__':
    main()
