# Entity: Trading
# Relationship: Runs bounded Quant variations in an isolated historical evaluator and records each outcome in its owning study.

import sys
from collections import deque
from datetime import datetime
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.python_models.postgres import connect_postgres
from app.python_models.quant_count_studies import DATA, FORMAT, cached, digest, evidence_version


def commitment(fills, start, end):
    """Integrate FIFO open principal over elapsed simulator time, including overnight holds."""
    lots=deque()
    previous=start
    invested=cash_used=peak=area=0.
    for f in fills:
        at=datetime.fromisoformat(f['timestamp'])
        if not previous<=at<=end: raise ValueError('Fill outside the recorded evaluation clock.')
        area+=invested*(at-previous).total_seconds()
        previous=at
        qty=float(f['quantity'])
        amount=qty*f['price']
        if qty<=0 or f['price']<=0: raise ValueError('Invalid simulated fill.')
        if f['side']=='buy':
            lots.append([qty,f['price']])
            invested+=amount
            cash_used+=amount
        elif f['side']=='sell':
            cash_used-=amount
            while qty>1e-9:
                if not lots: raise ValueError('Sell exceeds the recorded long inventory.')
                units,price=lots[0]
                sold=min(units,qty)
                invested-=sold*price
                qty-=sold
                lots[0][0]-=sold
                if lots[0][0]<=1e-9: lots.popleft()
        else: raise ValueError('Unsupported simulated fill side.')
        cash_used+=f['tradeCost']
        peak=max(peak,cash_used)
    area+=invested*(end-previous).total_seconds()
    return area/(end-start).total_seconds(),peak


def receipt(record, bars):
    s=record['result']
    days={b['session']:b for b in bars}
    start=datetime.fromisoformat(days[record['first']]['timestamp'])
    end=datetime.fromisoformat(days[record['last']]['availableAfter'])
    fills=record['fills']
    average,funding=commitment(fills,start,end)
    capital=record['startingCapital']
    if not isclose(record['dailyEquity'][-1]['equity']-capital,s['netPnl'],abs_tol=.005):
        raise ValueError('Final equity and reported net profit disagree.')
    metrics=dict(pnl=s['netPnl'],net_return=s['netPnl']/capital,drawdown=s['drawdown'],
                 avg_commitment=average,commitment_return=s['netPnl']/average if average>0 else None,
                 peak_funding=funding,capital_return=s['returnOnGrossCommitted'],exposure=s['peakExposure'],
                 fees=s['fees'],trades=s['closedTrades'],pyramid_fills=s['pyramidFills'],count_exits=s['countExits'])
    return dict(metrics=metrics,fills=fills,equity=record['dailyEquity'],months=s['monthlyPnl'],
                orders=record['orders'],decisions=record['decisions'],training=record['thresholdTraining'],
                clock=dict(start=start.isoformat(),end=end.isoformat(),principal='FIFO at recorded fill prices; elapsed seconds'),
                realized=s['realizedPnl'],unrealized=s['openPnl'])


def execute(study_id):
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT project_id,deck_id,card_id,data_provenance AS plan FROM ag_catalog.trading_lifecycle_runs
            WHERE lifecycle_run_id=%s AND data_provenance->>'format'=%s AND status='running'""",(study_id,FORMAT))
        row=cur.fetchone()
        if not row: return
        plan=row['plan']; definition=plan['definition']; ticker=definition['ticker']
        scope=(row['project_id'],row['deck_id'],row['card_id'])
        try:
            if digest(evidence_version(ticker))!=plan['reference']:
                raise ValueError('Saved input or evaluator versions changed since submission.')
            sys.path.insert(0,str(DATA))
            import optimization_runs as evaluator
            with TemporaryDirectory(prefix='quant-count-') as directory:
                evaluator.STORE=Path(directory)
                initialized=False
                failures=0
                for c in plan['candidates']:
                    with db.transaction():
                        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(str(scope)+c['id'],))
                        match=cached(cur,scope,c['id'])
                        if match:
                            event=match['event']|dict(reused=True,sourceStudy=str(match['lifecycle_run_id']))
                        else:
                            try:
                                if not initialized:
                                    evaluator.engine.ticker_setup(ticker,write_cache=False)
                                    initialized=True
                                policy=evaluator.Policy(**c['policy'])
                                cfg=evaluator.baseline_config(definition['bot'])
                                if cfg['settings']!=plan['strategy']['settings'] or cfg['engine']!=plan['strategy']['engine']:
                                    raise ValueError('Locked strategy changed.')
                                record=evaluator.extended_result(cfg,policy,definition['first'],definition['last'],
                                            stage='quant-study',starting_capital=plan['strategy']['startingCapital'],publish=False)
                                event=dict(id=c['id'],status='completed',reused=False,**receipt(record,evaluator.engine.BARS))
                            except Exception as error:
                                failures+=1
                                event=dict(id=c['id'],status='failed',reason=f'{type(error).__name__}: {error}'[:500])
                        cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s
                            WHERE lifecycle_run_id=%s""",(Jsonb([event]),study_id))
                if failures: raise ValueError(f'{failures} candidate evaluation(s) failed.')
            cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='completed',finished_at=now(),snapshot=%s
                WHERE lifecycle_run_id=%s""",(Jsonb(dict(format=FORMAT)),study_id))
        except Exception as error:
            cur.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',finished_at=now(),error_code=%s
                WHERE lifecycle_run_id=%s""",(f'{type(error).__name__}: {error}'[:500],study_id))


if __name__=='__main__':
    execute(UUID(sys.argv[1]))
