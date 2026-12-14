# Entity: Trading
# Relationship: Reuses Quant's daily Count receipts and computes per-lead rolling fitness for the annual market snapshots.
import sys
import json
import math
from uuid import uuid4
from psycopg.rows import dict_row
from .quant_forecast_batch import log, require_forecast_card, connect_postgres, DATA
from .quant_study_forecasts import forecast_dataset, retain_receipts, causal_evidence, COMPONENTS, forecast_recipe

MODEL='kronos-mini.ohlc'


def daily(db,scope,revision,root,ticker,market,first,last,*,pilot=False):
    from .forecast_workbench import required_symbols
    from .quant_study_archive import completed_archive, studied_profile

    sys.path.insert(0,str(DATA))
    from research_evidence import history_groups, weighted_groups

    bars=market['rows']
    start=next(i for i,b in enumerate(bars) if b['session']>=first)
    if start<647:
        raise ValueError('Insufficient completed history')
    seed=bars[start-7]['session']
    profile=studied_profile(completed_archive())
    models=[*profile['directional'],*profile['volatility']]
    feed=market['provenance']['feed']
    markets=forecast_dataset(ticker,bars,seed,last,feed,[MODEL])
    for peer in {peer for model in models for peer in required_symbols(COMPONENTS[model],ticker)}-{ticker}:
        snapshot=json.loads((root/'market'/peer/'market.json').read_bytes())
        if snapshot['provenance']['feed']!=feed or snapshot['provenance']['adjustment']!='raw':
            raise ValueError(f'Incompatible peer snapshot for {peer}')
        peer_data=forecast_dataset(peer,snapshot['rows'],seed,last,feed,[MODEL])[peer]
        # All peer and target slots must use one exchange calendar origin.
        from pandas_market_calendars import get_calendar
        calendar=get_calendar('NYSE')
        dates=calendar.valid_days(start_date=min(bars[0]['session'],peer_data['rows'][0]['session']),end_date=last)
        slots={d.date().isoformat():i for i,d in enumerate(dates)}
        shift=slots[bars[0]['session']]-markets[ticker]['slot'][0]
        peer_data['slot']=[slots[b['session']]-shift for b in peer_data['rows']]
        markets[peer]=peer_data
    total=sum(first<=bar['session']<=last for bar in bars)+7
    study_id=uuid4()
    def collect(selected,horizon):
        roster=[*selected['directional'],*selected['volatility']]
        plan=dict(definition=dict(ticker=ticker,first=first,last=last),studiedProfile=selected,
                  forecastFirst=seed,marketFeed=feed,coverage=dict(newForecasts=total*len(roster)))
        def checkpoint(progress):
            if progress['completed']%len(roster)==0:
                log(ticker,'horizon',horizon,progress)
            return True
        with db.cursor(row_factory=dict_row) as cur:
            return retain_receipts(cur,scope,study_id,revision,plan,markets,checkpoint,horizon=horizon)

    receipts=collect(profile,1)
    evidence=causal_evidence(ticker,bars,receipts,profile)
    fitted={}
    window=profile['policy']['fit_window']
    half_life=profile['policy']['half_life']
    for at,target in evidence['targets'].items():
        if target<first: continue
        fits={}
        for key,grades in evidence['grades'].items():
            weights=weighted_groups(history_groups(grades,'R30',target,at,window=window),half_life)
            fits[key]=dict(n=len(weights),fitness=math.fsum(w*r[1] for r,w in weights) if len(weights)>=2 else None)
        fitted[at]=dict(target=target,fitness=fits,**evidence['events'][at])
    def ids(rows):
        return {at:{model:item['forecastId'] for model,item in by_model.items()} for at,by_model in rows.items()}
    out=root/'market'/ticker/(f'count-pilot-{first}_to_{last}.json' if pilot else 'rolling-seven-fit.json')
    gaps={at:{model:item.get('reason') or item['status'] for model,item in by_model.items()
              if item['status']!='complete'} for at,by_model in receipts.items()}
    payload=dict(scope=scope,mode='reconstructed',evaluationWarmup=7,window=window,halfLife=half_life,
                 profile=profile['key'],models=models,countReceipts=ids(receipts),fits=fitted,
                 unavailable={at:items for at,items in gaps.items() if items})
    def publish():
        tmp=out.with_suffix('.tmp')
        tmp.write_text(json.dumps(payload,allow_nan=False),encoding='utf8')
        tmp.replace(out)
    publish()
    log(ticker,'fitted',len(fitted),'unavailable receipts',sum(map(len,gaps.values())))
    if pilot:
        return
    del receipts
    # Kronos already has a seven-session path in its Count receipt.
    seven=collect(dict(profile,directional=[m for m in profile['directional'] if m!=MODEL]),7)
    payload['sevenSessionReceipts']=ids(seven)
    publish()
    log(ticker,'saved seven-session receipts',len(seven))

def weekly(db,scope,revision,root,ticker,market,first,last,*,cadence):
    from datetime import date,timedelta
    from uuid import uuid5,NAMESPACE_URL
    from .quant_count_studies import digest
    from .forecast_workbench import run_component
    from .trading_forecast_store import save_forecast
    from .trading_forecast import _timestamp
    import pandas_market_calendars as calendars
    bars=market['rows']
    feed=market['provenance']['feed']
    data=forecast_dataset(ticker,bars,first,last,feed,[MODEL])[ticker]
    calendar=calendars.get_calendar('NYSE')
    dates=[s.date() for s in calendar.valid_days(start_date=date.fromisoformat(first)-timedelta(days=110),
                                               end_date=date.fromisoformat(last)+timedelta(days=110))]
    weeks={d.isocalendar()[:2]:d for d in dates}
    anchors=[d for d in weeks.values() if (d+timedelta(days=4-d.weekday())).month in (3,6,9,12)
             and 15<=(d+timedelta(days=4-d.weekday())).day<=21]
    origins=[d for d in weeks.values() if first<=str(d)<=last]
    by_day={b['session']:i for i,b in enumerate(bars)}
    if cadence=='repair':
        repairs={'QQQ':['2026-03-27','2026-03-30','2026-04-15','2026-04-16','2026-04-17','2026-05-08','2026-05-11'],
                 'XOM':[last],'OXY':[last],'USO':[last]}
        origins=list(map(date.fromisoformat,repairs[ticker]))
        feed='iex'
    log('scheduled',ticker,len(origins),feed,anchors)
    for day in origins:
        index=by_day[str(day)]
        cutoff=bars[index]['availableAfter']
        if cadence=='repair':
            from .trading_forecast import _bar_windows
            label=_timestamp(bars[index]['timestamp'])
            cutoff=dict(_bar_windows(label,label+timedelta(days=1),'1Day'))[label].isoformat()
        frozen=None if cadence=='repair' else dict(series={ticker:{k:v[index-639:index+1] for k,v in data.items()}})
        key=str(uuid5(NAMESPACE_URL,digest([*scope,MODEL,forecast_recipe(COMPONENTS[MODEL],'1Day'),ticker,feed,cutoff,63,frozen])))
        if db.execute('SELECT 1 FROM ag_catalog.trading_forecasts WHERE forecast_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s',
                      (key,*scope)).fetchone():
            log('reused',ticker,day,key)
            continue
        rejected=[]
        for seed in range(444 if cadence=='repair' else 443,451):
            log('sampling',ticker,day,seed)
            row=run_component(ticker,'1Day',63,MODEL,'current',cutoff,decision_cutoff=cutoff,
                              frozen_market=frozen,sample_seed=seed)
            chart=row.get('native',{}).get('candles',{}).get('chart',{})
            if row['status']=='complete':
                if _timestamp(row['cutoff'])!=_timestamp(cutoff) or len(row['targets'])!=63 or not chart['validPaths']:
                    raise ValueError('Invalid path')
                row['marketData']['feed']=feed
                row['native']['candles']['marketData']['feed']=feed
                row.update(kind='workbench',forecastId=key,rejectedSamples=rejected,
                           cadence=cadence,witchingStart=str(max(d for d in anchors if d<=day)),
                           witchingEnd=str(min(d for d in anchors if d>day)))
                save_forecast(*scope,row,revision,immutable_cache=True,grant='backtest_market_bars')
                log('saved',ticker,day,key,seed,chart['validPaths'],row['seconds'])
                break
            log('rejected',ticker,day,seed,row.get('reason'),chart.get('qualityIssues'))
            if chart.get('validPaths')!=0: break
            rejected.append(dict(seed=seed,issues=chart['qualityIssues']))
        else:
            log('exhausted',ticker,day)


def run(args):
    import torch
    torch.set_num_threads(1 if args.cadence=='pilot' else 2)
    torch.set_num_interop_threads(1)
    scope=(args.project,args.deck,args.card)
    card=require_forecast_card(*scope)
    if card['runtime_profile']!='quant-analyst' or not card['can_backtest']:
        raise PermissionError('Quant capability required')
    snapshot_span=args.snapshot or f'{args.first}_to_{args.last}'
    root=DATA.parent/'annual-research-queue'/f'recent-{snapshot_span}'
    with connect_postgres() as db:
        if args.cadence not in ('pilot','repair') and not db.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,31))',('|'.join((*scope,args.cadence)),)).fetchone()[0]:
            raise RuntimeError('Already running')
        for ticker in dict.fromkeys(args.symbols):
            if args.cadence in ('pilot','repair') and not db.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,31))',('|'.join((*scope,args.cadence,ticker)),)).fetchone()[0]:
                raise RuntimeError(f'{args.cadence} already running for {ticker}')
            market=json.loads((root/'market'/ticker/'market.json').read_bytes())
            if market['provenance']['symbol']!=ticker or market['provenance']['adjustment']!='raw' or not any(
                    bar['session']==args.last for bar in market['rows']):
                raise ValueError(ticker)
            log('starting',args.cadence,ticker)
            try:
                inputs=(db,scope,str(card['current_revision_id']),root,ticker,market,args.first,args.last)
                if args.cadence in ('daily','pilot'):
                    daily(*inputs,pilot=args.cadence=='pilot')
                else:
                    weekly(*inputs,cadence=args.cadence)
            except Exception:
                import traceback
                traceback.print_exc()
                log('failed',ticker)
    log('finished')


if __name__=='__main__':
    import argparse,re
    parser=argparse.ArgumentParser()
    for name in ('project','deck','card','first','last'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--cadence',choices=['daily','weekly','repair','pilot'],required=True)
    parser.add_argument('--snapshot')
    parser.add_argument('symbols',nargs='+')
    args=parser.parse_args()
    if args.snapshot and not re.fullmatch(r'\d{4}-\d{2}-\d{2}_to_\d{4}-\d{2}-\d{2}',args.snapshot):
        parser.error('Invalid snapshot date range')
    if not all(re.fullmatch(r'[A-Z][A-Z0-9.-]{0,14}',s) for s in args.symbols):
        parser.error('Invalid ticker')
    run(args)
