"""Direct, purged cross-sectional ranking experiment on the shared frozen screen."""
# Entity: Trading
# Relationship: Evaluates a native LambdaRank model against momentum ranks and date-block-shift controls on the offline study's shared market windows.

from collections import defaultdict
import hashlib
import importlib.util
import json
from pathlib import Path
import time
import numpy as np
from scipy.stats import rankdata,spearmanr

HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('discovery',HERE/'trading-model-discovery.py')
s=importlib.util.module_from_spec(spec);spec.loader.exec_module(s)


def run():
    import lightgbm as lgb
    candidate=dict(id='lightgbm-ranking-market-pooled',implementation='LightGBM4.6.0 native LambdaRank',
        target='same-origin cross-sectional terminal log-return rank',inputs='market/candle/return features as of origin',
        training='six-symbol complete chronological groups, target availability <= cutoff; train-only standardization',
        task='ranking',baseline='past-H momentum ranks',falsifier='No positive date-paired RankIC improvement; shifted-label control or later held-out failure defeats promotion.',
        parameters=dict(objective='lambdarank',label_gain=[0,1,2,3,4,5],num_threads=1,num_leaves=7,min_data_in_leaf=20,
            learning_rate=.05,deterministic=True,force_col_wise=True,verbosity=-1),rounds=64,
        stageA=[1,4,7,9],seeds=[443,444,445],negativeControl='rotate historical relevance groups by half their date count, without using future labels',
        sourceHash=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    s.save(s.OUT/'ranking-manifest.json',candidate)
    windows=s.read(s.OUT/'windows.json')
    for tf in s.FRAMES:
        h=s.HORIZONS[tf];groups=defaultdict(list)
        for row in s.examples(tf,h):
            if 'market' in row['features']:groups[row['cutoff']].append(row)
        complete=[sorted(rows,key=lambda r:r['symbol']) for at,rows in sorted(groups.items()) if len(rows)==6 and len({r['symbol'] for r in rows})==6]
        for wi in candidate['stageA']:
            window=windows[tf][wi];cutoff=s.epoch(window['cutoff']);test=[]
            for symbol in s.SYMBOLS:
                d=s.data()[f'{symbol}/{tf}'];i=d['index'].get(s.pd.Timestamp(window['origin']).isoformat())
                q=s.make_example(symbol,tf,i,h) if i is not None else None
                if q and q['targets'] and 'market' in q['features']:test.append(q)
            train=[group for group in complete if max(r['labelEnd'] for r in group)<=cutoff][-1000:]
            for seed,control in [(443,False),(444,False),(445,False),(443,True)]:
                ident=dict(candidate=candidate['id'],sourceHash=candidate['sourceHash'],timeframe=tf,window=window['id'],horizon=h,seed=seed,blockShift=control)
                path=s.OUT/'ranking'/f'{s.sha(ident)}.json'
                if path.exists():continue
                start=time.perf_counter();result={**ident,'status':'unavailable','stage':'A','cutoff':window['cutoff']}
                try:
                    if len(test)!=6 or len(train)<20:raise ValueError(f'incomplete_cross_sections:test={len(test)},training={len(train)}')
                    X=np.array([r['features']['market'] for group in train for r in group]);x=np.array([r['features']['market'] for r in test])
                    center=X.mean(axis=0);scale=np.maximum(X.std(axis=0),1e-8);X=(X-center)/scale;x=(x-center)/scale
                    relevance=np.array([rankdata([r['targets']['return_'] for r in group],method='min')-1 for group in train]).astype(int)
                    if control:relevance=np.roll(relevance,len(relevance)//2,axis=0)
                    params={**candidate['parameters'],'seed':seed}
                    model=lgb.train(params,lgb.Dataset(X,label=relevance.ravel(),group=[6]*len(train)),num_boost_round=64)
                    scores=model.predict(x);actual=np.array([r['targets']['return_'] for r in test]);momentum=np.array([r['momentum'] for r in test]);order=np.argsort(scores,kind='stable')
                    result.update(status='ok',symbols=[r['symbol'] for r in test],scores=scores.tolist(),actualLogReturns=actual.tolist(),
                        rankIC=float(spearmanr(scores,actual).statistic) if len(set(scores))>1 and len(set(actual))>1 else None,
                        baselineRankIC=float(spearmanr(momentum,actual).statistic) if len(set(momentum))>1 and len(set(actual))>1 else None,
                        top=test[int(order[-1])]['symbol'],bottom=test[int(order[0])]['symbol'],topMinusBottomLogReturn=float(actual[order[-1]]-actual[order[0]]),
                        trainingDateGroups=len(train),latestTrainingLabel=max(r['labelEnd'] for group in train for r in group),
                        meaning='unconstrained ranking scores, not prices or probabilities; six-asset pilot, no trading-edge claim')
                except Exception as error:result['reason']=f'{type(error).__name__}: {error}'
                result['seconds']=time.perf_counter()-start;s.save(path,result)
                print(json.dumps({k:result.get(k) for k in ['timeframe','window','seed','blockShift','status','rankIC','baselineRankIC','seconds']}),flush=True)


if __name__=='__main__':run()
