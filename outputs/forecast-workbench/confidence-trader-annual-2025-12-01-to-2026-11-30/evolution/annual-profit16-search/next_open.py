# Entity: Trading
# Relationship: Reconciles evaluated Quant configurations with current completed candles and read-only shared Alpaca paper-account evidence for the next session.

import contextlib
import csv
import io
import json
import logging
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from pandas_market_calendars import get_calendar
from psycopg.rows import dict_row

from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
from app.python_models.indicator_bot_rules import StrategyRules, TEMPLATES, evaluate
from app.python_models.postgres import connect_postgres
from app.python_models.provider_config import ensure_env_loaded
from app.python_models.trading_broker_observation import _resolve_paper_observer, read_lumibot_paper_snapshot
from app.python_models.trading_paper_orders import paper_order_enabled
from app.python_models.workbench_bots import BotSettings, base_signal, true_range_average


HERE=Path(__file__).resolve().parent
DATA=HERE.parents[1]
sys.path.insert(0,str(DATA))
import candidates


def read_market(ticker,session,schedule,feed):
    old=json.loads((DATA/'market'/f'{ticker}-daily.json').read_bytes())
    rows=old['rows']
    last=rows[-1]['session']
    period=schedule.loc[last:session]
    history=get_historical_bars(AlpacaInstrumentRef(symbol=ticker),'30Min',start=period.iloc[0].market_open.isoformat(),
                                end=period.iloc[-1].market_close.isoformat(),limit=1000,feed=feed)
    if history.status!='available' or history.truncated:
        return None,dict(status=history.status,reason=history.diagnostics or 'truncated response',lastSaved=last)
    bars={pd.Timestamp(b.timestamp):b for b in history.bars}
    new=[]
    for day,window in period.iterrows():
        day=day.date().isoformat()
        stamps=pd.date_range(window.market_open,window.market_close,freq='30min',inclusive='left')
        if any(t not in bars for t in stamps):return None,dict(status='incomplete',missingSession=day)
        observed=[bars[t] for t in stamps]
        record=dict(session=day,timestamp=pd.Timestamp(day,tz='America/New_York').tz_convert('UTC').isoformat(),
                    availableAfter=window.market_close.isoformat(),open=observed[0].open,high=max(b.high for b in observed),
                    low=min(b.low for b in observed),close=observed[-1].close,volume=sum(b.volume for b in observed),observedHalfHourBars=len(stamps))
        if day==last:
            if any(abs(rows[-1][k]-record[k])>.005 for k in ('open','high','low','close')):
                return None,dict(status='overlap differs',session=day,savedClose=rows[-1]['close'],observedClose=record['close'])
        else:new.append(record)
    return rows+new,dict(status='complete',provider=history.provider,feed=history.feed,lastSaved=last,newSessions=new)


def main():
    ensure_env_loaded()
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        observer,unavailable=_resolve_paper_observer()
        if observer is None or not observer.broker.is_paper: raise RuntimeError('Verified paper connection unavailable.')
        api=observer.broker.api
        acct=api.get_account()
        clock=api.get_clock()
        snapshot=read_lumibot_paper_snapshot(observer=observer)
    positions=snapshot['positions']
    orders=snapshot['orders']
    open_buys=[o for o in orders if str(o['side']).lower() in ('buy','buy_to_open','buy_to_cover')]
    known=[o for o in open_buys if o['limitPrice'] is not None and o['assetClass']=='us_equity']
    reserved=sum((o['quantity']-o['filledQuantity'])*o['limitPrice'] for o in known)
    reserve_exact=len(known)==len(open_buys)
    now=datetime.now(timezone.utc)
    session=clock.next_open.astimezone(ZoneInfo('America/New_York')).date().isoformat()
    scope=json.loads((DATA/'scope.json').read_bytes())
    schedule=get_calendar('NYSE').schedule(start_date=scope['scoredSessions'][-1],end_date=session)
    complete=schedule[schedule.market_close<pd.Timestamp(now)].index[-1].date().isoformat()
    account=dict(paper=True,status=str(getattr(acct.status,'value',acct.status)),cash=float(acct.cash),equity=float(acct.equity),
                 buyingPower=float(acct.buying_power),optionsLevel=acct.options_trading_level,marketOpen=clock.is_open,
                 clock=clock.timestamp.isoformat(),nextOpen=clock.next_open.isoformat(),lastCompleted=complete,
                 currentPositions=[{k:v for k,v in o.items() if k in ('symbol','side','quantity','costBasisUsd','marketValueUsd')} for o in positions],
                 openOrders=[{k:v for k,v in o.items() if k in ('symbol','side','quantity','filledQuantity','status','assetClass','limitPrice')} for o in orders],
                 knownOpenBuyReserve=reserved,reserveExact=reserve_exact,projectPaperEnabled=paper_order_enabled('cc1deb71-d059-46b8-975d-e2473dacf132'))
    cash=max(0.,account['cash']-reserved) if reserve_exact else 0.
    dest=HERE/'paper-readiness'/session
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'account.json').write_text(json.dumps(account,indent=2)+'\n',encoding='utf-8')
    manifest=json.loads((HERE/'submitted.json').read_bytes())
    allocations=[]
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        for symbol,study in manifest.items():
            cur.execute("""SELECT e->>'id' AS id,e->'genome' AS genome,e->'metrics' AS m,e->'eligibility' AS reviewed,
                         e->>'phase' AS phase,(e->>'controlBaseline')::bool AS original
                         FROM ag_catalog.trading_lifecycle_runs,jsonb_array_elements(lifecycle_events) e
                         WHERE lifecycle_run_id=%s AND e->>'status'='completed'""",(study['id'],))
            events=cur.fetchall()
            candles,info=read_market(symbol,complete,schedule,scope['feed'])
            (dest/f'{symbol}-market.json').write_text(json.dumps(info,indent=2)+'\n',encoding='utf-8')
            readings=candidates.signals(candles) if candles else {}
            signals={}
            has_position=any(o['symbol']==symbol for o in positions)
            for e in events:
                g=e['genome'];bot=g['genes']['baseBot'];m=e['m'];review=e['reviewed'];policy=g['policy']
                settings=BotSettings.model_validate(g['strategy']['settings'])
                if candles and bot not in signals:
                    if 'study_'+bot in readings:
                        v=int(readings['study_'+bot].iloc[-1]);signal='entry' if v==1 else 'exit' if v==-1 else 'no entry'
                    elif bot in ('supertrend_long','channel_20_10'):
                        state=base_signal(bot,candles,settings);signal='exit' if state['exit'] else 'entry' if state['entry'] else 'no entry'
                    elif bot=='buy_and_hold':signal='entry if flat'
                    elif bot in TEMPLATES:
                        rules=settings.strategy or StrategyRules.model_validate(TEMPLATES[bot]['template'])
                        matches,_=evaluate([rules.entry,rules.exit],candles,settings.trendMultiplier)
                        signal='exit' if matches[1] else 'entry' if matches[0] else 'no entry'
                    else:signal='unavailable'
                    signals[bot]=signal
                signal=signals.get(bot,'unavailable')
                wants_entry=signal in ('entry','entry if flat') and not has_position
                requested=None;quantity=None
                if candles and reserve_exact:
                    close=candles[-1]['close']
                    cap=int(cash/close)
                    if bot not in scope['cashSizingStudyBots']:
                        n=true_range_average(candles,settings.atrLength)
                        cap=min(cap,int(account['equity']*settings.unitRiskPercent/100/n))
                    policy_allocation=g['strategy'].get('allocation')
                    if policy_allocation is None and bot in scope['cashSizingStudyBots']:policy_allocation=100*scope['cashSizingStudyAllocation']
                    if policy_allocation is not None:cap=min(cap,int(account['equity']*policy_allocation/100/close))
                    factor=Decimal(str(policy.get('opening_allocation',1)))
                    quantity=int(cap*factor) if wants_entry else 0
                    requested=round(quantity*close,2)
                reason=['full-year research; no independent qualification or pinned executable paper contract']
                if signal=='unavailable':reason.append('current matching daily candles or signal unavailable')
                elif not wants_entry:reason.append('position already open' if has_position else 'no fresh entry signal')
                if not e['original'] and not review['eligibleForValidation']:reason.append('Count improvement gate failed')
                if not reserve_exact:reason.append('open buy reservation not fully priced')
                allocations.append(dict(ticker=symbol,bot=bot,configuration=e['id'],studyId=study['id'],original=e['original'],
                    historicalNetPnl=m['pnl'],originalNetPnl=review['originalNetProfit'],countGate=review['eligibleForValidation'],
                    validation='in sample',phase=e['phase'],signal=signal,signalSession=complete if candles else None,
                    forecastEvidence='not required' if e['original'] else 'no verified current pinned forward evidence',
                    priceReference=candles[-1]['close'] if candles else None,requestedShares=quantity,requestedCapital=requested,
                    allowedCapital=0,allowedShares=0,exitPolicy=policy.get('exit','original'),stopPolicy='original strategy protections',
                    openingMultiplier=policy.get('opening_allocation',1),pyramidMultiplier=policy.get('agreement_multiplier'),reason='; '.join(reason)))
    with (dest/'candidate-allocations.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.DictWriter(stream,fieldnames=allocations[0]);writer.writeheader();writer.writerows(allocations)
    print('Session',session,'rows',len(allocations),'cash',account['cash'],'existing',account['currentPositions'],'open orders',len(orders),'reserved',reserved)
    print('Current candles',[(t,json.loads((dest/f'{t}-market.json').read_bytes())['status']) for t in manifest])
    for t in manifest:
        best=max((r for r in allocations if r['ticker']==t),key=lambda r:r['historicalNetPnl'])
        print(t,best['bot'],best['signal'],best['requestedCapital'],best['allowedCapital'])


if __name__=='__main__':
    logging.disable(logging.CRITICAL)
    main()
