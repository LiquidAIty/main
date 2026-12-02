# Entity: Trading
# Relationship: Independently checks calendar weights, economic cutoffs, the published DSR example and saved annual evidence.

import json
import math
import sqlite3
from pathlib import Path

from policy_experiments import economic_threshold
from research_evidence import history_groups,weighted_groups
from sharpe_evidence import null_sharpe,psr

ROOT=Path(__file__).resolve().parent


def main():
    # Published Exhibit 2. Daily SR uses 250 sessions for that specific numerical example.
    dsr=psr(2.5/math.sqrt(250),null_sharpe(math.sqrt(.5/250),100),1250,-3.,10.)
    assert abs(dsr-.9004)<.0001
    rows=[dict(episode=str(i),cutoff=f'2026-10-{i:02d}T20:00:00+00:00',resolvedAt=f'2026-10-{i+5:02d}T20:00:00+00:00',
               count=x,benefit=y) for i,(x,y) in enumerate([(-.4,.10),(-.8,.06),(-.9,-.02)],1)]
    rows.append(dict(rows[0],episode='future',resolvedAt='2026-11-30T21:00:00+00:00',benefit=100.))
    result=economic_threshold(rows,'exit','R30','equal','reference','2026-11-02','2026-10-30T20:00:00+00:00',None)
    assert result['value']==-.4 and result['decisionSteps']==3 and abs(result['score']-.14/3)<1e-12
    assert abs(result['scoreWithoutBestPosition']-.04/3)<1e-12
    history=[('2025-11-02',0),('2026-04-01',1),('2026-10-01',1),('2026-10-02',0)]
    mixed=weighted_groups(history_groups(history,'T5','2026-11-02','2026-10-30'),None)
    assert len({r[0] for r,_ in mixed})==4
    assert dict((r[0],w) for r,w in mixed)=={'2025-11-02':1/3,'2026-04-01':1/3,'2026-10-01':1/6,'2026-10-02':1/6}
    exact=history_groups(history,'T6','2026-11-02','2026-10-30')
    assert [r[0] for r in exact[0]]==['2025-11-02','2026-10-01','2026-10-02']
    no_date=history_groups(history,'T6','2026-11-03','2026-10-30')
    assert [r[0] for r in no_date[0]]==['2026-10-01','2026-10-02']
    db=sqlite3.connect((ROOT/'annual-research.sqlite').as_uri()+'?mode=ro',uri=True)
    assert dict(db.execute('SELECT status,COUNT(*) FROM forecast GROUP BY status'))=={'complete':21022,'error':62}
    assert db.execute("SELECT COUNT(*) FROM simulation WHERE mode='base'").fetchone()[0]==120
    pilot=json.loads((ROOT/'evolution/pilot-validation.json').read_bytes())
    assert pilot['train']['window'][1]<pilot['validation']['window'][0] and pilot['validation']['result']['fills']>0
    from count_first import matrix
    cells=matrix();assert len({c['id'] for c in cells})==20 and sum(c['source']=='count-first' for c in cells)==9
    exact_stats=db.execute('SELECT COUNT(*) FROM sharpe WHERE dsr_all IS NOT NULL').fetchone()[0]
    assert exact_stats>0
    print(json.dumps(dict(DSR_example=dsr,exit_threshold=result['value'],resolved_exit_observations=3,
                          annual_baselines=120,forecast_records=21084,focus_configurations=20,defined_DSRs=exact_stats,
                          frozen_pilot_fills=pilot['validation']['result']['fills'])))


if __name__=='__main__': main()
