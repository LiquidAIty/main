# Entity: Trading
# Relationship: Reconciles annual evolutionary evaluations to their matched bot controls and compares the five previously studied configurations at fill level.

import csv
import gzip
import json
from math import isclose
from pathlib import Path

from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.quant_study_archive import completed_archive


def fill_signature(fill):
    return (fill['session'],fill['side'],fill['quantity'],fill['price'],fill['tradeCost'])


def main():
    folder=Path(__file__).resolve().parent
    jobs=json.loads((folder/'submitted.json').read_bytes())
    old=completed_archive()
    controls={(case['ticker'],case['bot']):next(s['receipt'] for s in case['points'] if s['label']=='Studied default') for case in old['cases']}
    report={}
    comparisons=[]
    matches=[]
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        for ticker,job in jobs.items():
            cur.execute("""SELECT status,error_code,data_provenance->'search' AS search,jsonb_array_length(lifecycle_events) AS n
                           FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s""",(job['id'],))
            state=cur.fetchone()
            print(ticker,state['status'],state['n'],state['error_code'],flush=True)
            if state['status']!='completed': raise SystemExit(2)
            cur.execute("""SELECT e->>'id' AS id,e->'genome' AS genome,e->'eligibility' AS review,e->'metrics' AS metrics,
                 e->>'status' AS status,(e->>'generation')::int AS generation,(e->>'controlBaseline')::bool AS control,
                 (e->>'reused')::bool AS reused,e->>'reason' AS reason
                 FROM ag_catalog.trading_lifecycle_runs,jsonb_array_elements(lifecycle_events) e WHERE lifecycle_run_id=%s""",(job['id'],))
            events=cur.fetchall()
            seeds=[e for e in events if not e['control'] and e['generation']==0]
            originals={e['genome']['genes']['baseBot']:e for e in events if e['control']}
            assert len(seeds)==len(originals)==job['definition']['evolution']['population']
            for e in seeds:
                bot=e['genome']['genes']['baseBot']
                if (ticker,bot) not in controls: continue
                old_event=controls[ticker,bot]
                cur.execute("""SELECT e->'fills' AS fills FROM ag_catalog.trading_lifecycle_runs,jsonb_array_elements(lifecycle_events) e
                    WHERE lifecycle_run_id=%s AND e->>'id'=%s""",(job['id'],e['id']))
                fills=cur.fetchone()['fills']
                old_m=old_event['metrics']; new_m=e['metrics']
                match=dict(ticker=ticker,bot=bot,originalReceipt=old_event['id'],optimizationReceipt=e['id'],
                           savedPnl=old_m['pnl'],replayedPnl=new_m['pnl'],fees=new_m['fees'],fillCount=len(fills),
                           metricsMatch=all(isclose(new_m[k],old_m[k],rel_tol=0,abs_tol=1e-6) for k in ('pnl','fees','peak_commitment','dollar_drawdown','trades')),
                           fillsMatch=[fill_signature(f) for f in fills]==[fill_signature(f) for f in old_event['fills']])
                matches.append(match)
            completed=[e for e in events if e['status']=='completed']
            candidates=[e for e in completed if not e['control']]
            for bot,control in originals.items():
                measured=[e for e in candidates if e['genome']['genes']['baseBot']==bot]
                if not measured: continue
                seed=next(e for e in measured if e['generation']==0)
                best=max(measured,key=lambda e:e['metrics']['pnl'])
                m=best['metrics']; pnl=control['metrics']['pnl']
                comparisons.append(dict(market=ticker,bot=bot,originalPnl=pnl,profit16Pnl=seed['metrics']['pnl'],bestTestedCountPnl=m['pnl'],
                    improvementAgainstOriginal=m['pnl']-pnl,peakCapital=m['peak_commitment'],maxDrawdown=m['dollar_drawdown'],closedTrades=m['trades'],
                    eligibleForValidation=best['review']['eligibleForValidation'],generation=best['generation']+1,study=job['id'],solution=best['id'],
                    parameters=json.dumps(best['genome']['genes'],sort_keys=True),evaluatedCountSettings=len(measured)))
            parents={p for g in state['search']['generations'] for p in g['parents']}
            assert all(e['metrics']['pnl']>0 and e['review']['eligibleForValidation'] for e in completed if e['genome']['id'] in parents and not e['control'])
            report[ticker]=dict(study=job['id'],evaluated=len(completed),reused=sum(bool(e['reused']) for e in completed),seeds=len(seeds),
               offspring=sum(e['generation']>0 for e in candidates),withLineage=sum(bool(e['genome']['parents']) for e in candidates),
               profitable=sum(e['metrics']['pnl']>0 for e in candidates),passed=sum(e['review']['eligibleForValidation'] for e in candidates),
               failed=[(e['id'],e['reason']) for e in events if e['status']!='completed'],generations=state['search']['generations'],
               highestNetProfit=max(completed,key=lambda r:r['metrics']['pnl']),qualification='full-year historical research')
    assert len(matches)==5
    (folder/'results.json').write_text(json.dumps(dict(markets=report,reconciliation=matches),indent=2)+'\n',encoding='utf-8')
    with (folder/'before-after-by-bot.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(comparisons[0]));writer.writeheader();writer.writerows(comparisons)
    print('Matched fills and metrics',sum(m['metricsMatch'] and m['fillsMatch'] for m in matches),'of',len(matches))
    for ticker,r in report.items():
        print(ticker,{k:r[k] for k in ('evaluated','seeds','offspring','withLineage','profitable','passed')},r['highestNetProfit']['metrics']['pnl'])


if __name__=='__main__':
    main()
