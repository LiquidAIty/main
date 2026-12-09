# Entity: Trading
# Relationship: Compares independently scored Count replays across fixed Donchian ATR distances and optional pressure acceleration.

import argparse
from dataclasses import asdict, dataclass
from statistics import median

from audit_harvest import capital_timeline, event_rows, financial
from corrected_harvest import fill_signature, market_inputs, verify_permissions
from current_zone_harvest import CASES, REFERENCE, run_variant, snapshots
import run
from app.python_models.quant_backtests import _read_report
from app.python_models.quant_study_policy import liquidity_pressure


DISTANCES = (0.,.125,.25,.375,.50)
ALL_DISTANCES = (*DISTANCES,.625)
CONTROL = 'harvest-sensitivity-existing-or-control'


@dataclass(frozen=True)
class Sensitivity:
    distance: float
    accelerate: bool = False
    threshold: float = .10
    visits: int = 3
    history: int = 20


def decision(settings, levels, side, extreme, profitable, *, count_exit=False, critical=()):
    reasons = list(critical)
    if count_exit:
        reasons.append('immediate-count-exit')
    boundary = levels.get(settings.distance)
    early = levels.get(settings.distance+.125)
    zone, prior, mark = levels.get('nearby',(None,(),None))
    raw = liquidity_pressure(zone,side,settings.visits)
    scale = median(prior) if len(prior)>=settings.history else None
    normalized = raw/scale if raw is not None and scale and scale>0 else None
    normal_contact = boundary is not None and extreme is not None and side*(extreme-boundary)>=0
    approach_contact = early is not None and extreme is not None and side*(extreme-early)>=0
    mark_in_approach = early is not None and mark is not None and side*(mark-early)>=0
    if profitable and normal_contact:
        reasons.append('structural-harvest')
    elif (profitable and settings.accelerate and approach_contact and mark_in_approach
          and normalized is not None and normalized>=settings.threshold):
        reasons.append('opposing-liquidity-pressure')
    return dict(triggered=bool(reasons),reasons=list(dict.fromkeys(reasons)),boundary=boundary,
                earlyBoundary=early,normalContact=normal_contact,approachContact=approach_contact,
                markInApproach=mark_in_approach,zone=zone,pressure=raw,normalizedPressure=normalized,
                priorIntensityCount=len(prior),referenceIntensity=scale,profitableAtDecision=profitable)


def save_comparison(ticker, arm, saved, control, market, start):
    trades,daily,_,fills = capital_timeline(saved,market)
    events = event_rows(saved,arm,fills,control,market)
    rows = []
    for period,from_day,end_day in (('full',start,None),('earlier',start,'2026-07-31'),
                                    ('reviewed-late','2026-08-01',None)):
        sample = saved
        sample_daily = daily
        relevant = events
        if end_day:
            sample = {**saved,'equity':[r for r in saved['equity'] if r['session']<=end_day],
                      'positions':[p for p in saved['positions'] if p['closes'][-1]['session']<=end_day]}
            sample_daily = {day:row for day,row in daily.items() if day<=end_day}
            relevant = [row for row in events if row['fillSession']<=end_day]
        end = sample['equity'][-1]['session']
        relevant = [row for row in relevant if row['fillSession']>=from_day]
        pure = [row for row in relevant if row['zoneOnly']]
        stat = financial(sample,trades,sample_daily,from_day)
        stat['fees'] = sum(f['tradeCost'] for trade in trades for f in (trade['open'],*trade['adds'],*trade['closes'])
                           if from_day<=f['session']<=end)
        rows.append(dict(ticker=ticker,arm=arm,period=period,**stat,
                         realizedAccountPnl=saved.get('realized') if period=='full' else None,
                         openAccountPnl=saved.get('unrealized') if period=='full' else None,
                         independentFills=len(pure),independentReleased=sum(r['releasedPrincipal'] for r in pure),
                         independentNet=sum(r['harvestNet'] for r in pure),
                         overlappingORFills=sum(r['overlappingOR'] for r in relevant)))
    return rows,events


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('case',choices=CASES)
    parser.add_argument('--threshold',type=float,default=.10)
    args = parser.parse_args()
    if not 0<args.threshold<=5:
        parser.error('Threshold must be in (0, 5].')
    ticker,bot = args.case.split('/')
    run.configure()
    bundle = run.replay.WORKER_INPUTS
    index,case = next((i,c) for i,c in enumerate(bundle['cases']) if (c['ticker'],c['bot'])==(ticker,bot))
    reference = run.replay.read(run.series(case,REFERENCE))
    data = market_inputs(ticker,bundle['profiles'][ticker]['count'][run.BASE])
    print(ticker,'verified archived rule inputs',verify_permissions(reference,data),flush=True)
    scope = _read_report(run.ANNUAL,'scope.json')
    retained,market = snapshots(ticker,scope['feed'],3,sensitivity_distances=ALL_DISTANCES)
    staged = [(CONTROL,None)]
    for distance in ALL_DISTANCES:
        for accelerate in (False,True) if distance in DISTANCES else (False,):
            mode = 'accelerate' if accelerate else 'unconditional'
            staged.append((f'harvest-sensitivity-{int(distance*1000):03d}-{mode}',
                           Sensitivity(distance,accelerate,args.threshold)))
    rows, all_events = [],[]
    for arm, settings in staged:
        path = run.series(case,arm)
        config = asdict(settings) if settings else None
        if path.exists():
            saved = run.replay.read(path)
            if saved.get('sensitivityPolicy') != config or saved.get('baselineReceipt') != reference['id']:
                raise ValueError(f'Existing receipt differs in settings or control: {path}')
        else:
            saved = run_variant(index,arm,settings,retained,reference,market_inputs=data,decision_rule=decision)
            if arm==CONTROL and (fill_signature(saved)!=fill_signature(reference) or saved['equity']!=reference['equity']):
                raise ValueError(f'{ticker}: recomputed control does not reproduce the archived Count baseline.')
            if any('missing-decision-evidence' in r['zonePermissions'].get('warningReasons',())
                   for r in saved['permissionDecisions']):
                raise ValueError(f'{ticker} {arm}: missing cutoff evidence.')
            saved.update(sensitivityPolicy=config,liveEnabled=False,baselineReceipt=reference['id'])
            run.replay.write(path,saved)
        if arm==CONTROL:
            control = saved
            original = {key:case[key] for key in ('positions','openPosition','equity')}
            for label,base in (('Original',original),('A',reference)):
                report,events = save_comparison(ticker,label,base,control,market,bundle['sessions'][0])
                rows.extend(report)
                all_events.extend(events)
        report,events = save_comparison(ticker,arm,saved,control,market,bundle['sessions'][0])
        rows.extend(report)
        all_events.extend(events)
        run.write_csv(f'harvest-sensitivity-{ticker}-capital.csv',rows)
        if all_events:
            run.write_csv(f'harvest-sensitivity-{ticker}-fills.csv',all_events)
        print(ticker,arm,saved['realized'],saved['metrics']['pnl'],flush=True)


if __name__=='__main__':
    main()
