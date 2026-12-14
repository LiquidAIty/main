# Entity: Trading
# Relationship: Runs finite daily Kronos requests for a saved Quant card, separating completed-bar reconstructions from current forecasts.
import argparse
import asyncio
import json
import os
from datetime import datetime, timezone
from time import monotonic
from uuid import uuid5,NAMESPACE_URL

from app.python_models.postgres import connect_postgres
from app.python_models.trading_forecast_store import require_forecast_card,save_forecast
from app.python_models.trading_forecast import forecast_market_bars
from app.python_models.forecast_workbench import run_component
from app.python_models.quant_count_studies import DATA
from app.python_models.option_signals import readings


def signal_dates(symbol,first,last):
    path=DATA.parent/'annual-research-queue'/f'recent-{first}_to_{last}'/'market'/symbol/'market.json'
    market=json.loads(path.read_bytes())
    assert market['provenance']['symbol']==symbol and market['provenance']['adjustment']=='raw'
    bars=market['rows']
    return [bar['availableAfter'] for bar,p in zip(bars,readings(bars),strict=True)
            if first<=bar['session']<=last and p and p['signal']]


def log(*fields):
    print(datetime.now(timezone.utc).isoformat(),*fields,flush=True)


async def run(args):
    scope=(args.project,args.deck,args.card)
    model='kronos-mini.ohlc'
    card=require_forecast_card(*scope)
    if card['runtime_profile']!='quant-analyst' or not card['can_backtest']:
        raise PermissionError('Quant capability required')
    batch=[(args.replay,day) for day in signal_dates(args.replay,args.first,args.last)] if args.replay else []
    batch.extend((symbol,None) for symbol in dict.fromkeys(args.symbols))
    log('started',os.getpid(),len(batch),model,args.horizon)
    with connect_postgres() as db:
        if not db.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,31))',('|'.join(scope),)).fetchone()[0]:
            raise RuntimeError('Quant forecast batch already running')
        for symbol,day in batch:
            mode='reconstructed' if day else 'issued'
            start=monotonic()
            try:
                existing=db.execute("""SELECT forecast_id FROM ag_catalog.trading_forecasts WHERE
                  project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'component'=%s
                  AND payload#>>'{marketData,symbol}'=%s AND payload#>>'{marketData,timeframe}'='1Day'
                  AND payload->>'status'='complete' AND payload->>'evidenceMode'=%s
                  AND payload->>'horizon'=%s AND CASE WHEN %s::text IS NULL THEN created_at>=%s::timestamptz
                  ELSE (payload->>'cutoff')::timestamptz=%s::timestamptz END LIMIT 1""",
                  (*scope,model,symbol,mode,str(args.horizon),day,args.since,day)).fetchone()
                if existing:
                    log('reused',symbol,mode,day,existing[0]);continue
                log('processing',symbol,mode,day)
                if day:
                    result=run_component(symbol,'1Day',args.horizon,model,'current',day,decision_cutoff=day)
                    if result['status']=='complete':
                        if result['evidenceMode']!=mode or result['cutoff']!=day:
                            raise ValueError('Inconsistent reconstruction cutoff')
                        identity=uuid5(NAMESPACE_URL,'|'.join([*scope,model,mode,symbol,day,str(args.horizon)]))
                        result.update(kind='workbench',forecastId=str(identity))
                        save_forecast(*scope,result,str(card['current_revision_id']),immutable_cache=True,grant='backtest_market_bars')
                else:
                    result=await forecast_market_bars(symbol,'1Day',projectId=args.project,deckId=args.deck,
                        _callerCardId=args.card,component=model,horizon=args.horizon)
                log(symbol,mode,day,result.get('status'),result.get('forecastId'),round(monotonic()-start,1),str(result.get('reason',''))[:145])
            except Exception as error:
                log(symbol,mode,day,'failed',type(error).__name__,round(monotonic()-start,1))
    log('finished')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('project','deck','card','since','first','last'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--horizon',type=int,choices=range(1,65),default=63)
    parser.add_argument('--replay')
    parser.add_argument('symbols',nargs='*')
    args=parser.parse_args()
    import re
    if not all(re.fullmatch(r'[A-Z][A-Z0-9.-]{0,14}',s) for s in [*args.symbols,*([args.replay] if args.replay else [])]):
        parser.error('Invalid ticker')
    asyncio.run(run(args))
