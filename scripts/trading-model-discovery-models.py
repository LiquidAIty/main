"""Public established estimators for the isolated offline research runner."""
# Entity: Trading
# Relationship: Binds established statistical, supervised, pattern, volatility and cached foundation estimators to the offline study's frozen task contract.

from functools import lru_cache
import json
import math
from pathlib import Path
import hashlib
import numpy as np

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'apps/python-models'))
from app.python_models.forecast_estimators import (CLASSES, FITS, fitted, contiguous, yvalue, probabilities, design,
    supervised, statistical, volatility, analogue, hmm_direction)


@lru_cache(maxsize=2)
def cached_index(control,kind):
    result={}
    for path in (Path(control)/('trials' if kind=='kronos' else 'bolt')).glob('*.json'):
        row=json.loads(path.read_text())
        if kind=='kronos' and row.get('arm')!='fixed':continue
        variant=row.get('configuration',{}).get('model_variant','bolt')
        result[(row['symbol'],row['timeframe'],row['cutoff'],variant)]=(row,str(path))
    return result


def foundation(c,q,h,control):
    from datetime import datetime
    kind='kronos' if c['method'].startswith('kronos') else 'bolt';variant=c['method'].split('-')[-1] if kind=='kronos' else 'bolt'
    matches=[v for (symbol,tf,cutoff,var),v in cached_index(str(control),kind).items() if symbol==q['symbol'] and tf==q['timeframe'] and var==variant and datetime.fromisoformat(cutoff).timestamp()==q['cutoff']]
    if not matches:raise ValueError('no_compatible_saved_control')
    row,path=matches[0];task=c['task'];origin=q['origin']
    details=dict(cached=True,source=path,prefixOfLongerForecast=h<(row['record']['horizon'] if kind=='kronos' else row['horizon']))
    if kind=='bolt':
        if c['inputs']!='levels':raise NotImplementedError('transformed_Bolt_requires_separate_inference_not_cached_level_output')
        if row['status']!='available' and not row.get('median'):raise ValueError('saved_Bolt_unavailable')
        if task=='quantiles':
            qs=row['quantileLevels'];prediction=[math.log(row['quantiles'][qs.index(a)][h-1]/origin) for a in [.1,.5,.9]]
        else:prediction=math.log(row['median'][h-1]/origin)
        return prediction,{**details,'statistic':'marginal median, not arithmetic mean','modelRevision':row['revision']}
    record=row.get('record')
    if not record or not record.get('points'):raise ValueError('saved_Kronos_unavailable')
    details.update(modelRevision=record['modelRevision'],aggregation=record['aggregation'],quality=row['metrics'].get('quality'))
    if c['inputs']=='ohlcv':
        prediction=math.log(record['points'][h-1]['close']/origin)
        if task=='excess':
            paired=[v for (symbol,tf,cutoff,var),v in cached_index(str(control),kind).items() if symbol=='SPY' and tf==q['timeframe'] and var==variant and datetime.fromisoformat(cutoff).timestamp()==q['cutoff']]
            if not paired or not paired[0][0].get('record'):raise ValueError('missing_paired_SPY_Kronos_output')
            mr=paired[0][0]['record'];prediction-=math.log(mr['points'][h-1]['close']/mr['history'][-1]['close']);details['marketSource']=paired[0][1]
        return prediction,{**details,'statistic':'unchanged upstream arithmetic ensemble mean close'}
    paths=[p for p in record['samplePaths'] if p['valid'] and len(p['points'])>=h]
    if not paths:raise ValueError('no_fully_valid_sample_paths')
    if task=='direction':
        returns=[math.log(p['points'][h-1]['close']/origin) for p in paths]
        labels=[2 if r>q['threshold'] else 0 if r< -q['threshold'] else 1 for r in returns]
        prediction=(np.bincount(labels,minlength=3)/len(labels)).tolist()
    elif task=='mfe':prediction=float(np.mean([max(0.,math.log(max(r['high'] for r in p['points'][:h])/origin)) for p in paths]))
    elif task=='barrier':
        labels=[];ambiguous=0;upper=origin*np.exp(q['barrier']);lower=origin*np.exp(-q['barrier'])
        for p in paths:
            label=2
            for b in p['points'][:h]:
                if b['open']>=upper:label=1;break
                if b['open']<=lower:label=0;break
                up=b['high']>=upper;down=b['low']<=lower
                if up and down:label=None;break
                if up or down:label=1 if up else 0;break
            if label is None:ambiguous+=1
            else:labels.append(label)
        if ambiguous:raise ValueError(f'sampled_barrier_order_ambiguous:{ambiguous}/{len(paths)}')
        prediction=(np.bincount(labels,minlength=3)/len(labels)).tolist()
    else:raise NotImplementedError(task)
    return prediction,{**details,'retainedValidPaths':len(paths),'storedTotalPaths':len(record['samplePaths'])}


def predict(c,training,q,h,seed,ablation,control,all_data):
    m=c['method']
    if m in ['ridge','elasticnet','logistic','quantile','change_ridge','change_logistic','lightgbm','catboost','randomforest','extratrees','mlp']:
        return supervised(c,training,q,h,seed,ablation)
    if m in ['ar','arima','ets','locallevel','localtrend','markov']:return statistical(c,q,h,all_data)
    if m in ['historical','ewma','garch','gjr','egarch','student_t','har_rv']:return volatility(c,q,h,all_data,seed)
    if m in ['analogue','matrixprofile']:return analogue(c,training,q,h)
    if m=='hmm':return hmm_direction(q,h,all_data,seed)
    if m=='empirical':return np.quantile([yvalue(r,c['task']) for r in training],[.1,.5,.9]).tolist(),{'implementation':'numpy empirical past-target quantiles'}
    if m in ['equal','shrinkage','stack','bias','regime_combo','frozen_inversion']:return combination(c,q,h,control)
    if m.startswith('kronos') or (m=='bolt' and c['inputs']=='levels'):return foundation(c,q,h,control)
    if m in ['dlinear','nlinear','tcn','nhits','nbeats','patchtst','bolt','chronos2','timesfm']:
        module=neural_module()
        if m in ['bolt','chronos2','timesfm']:return module.pretrained(c,q,h,all_data)
        return module.trained(c,q,h,seed,all_data)
    raise NotImplementedError(f'{m}: isolated implementation/smoke not yet executed; no fallback model substituted')


@lru_cache(maxsize=1)
def neural_module():
    import importlib.util
    path=Path(__file__).with_name('trading-model-discovery-neural.py')
    spec=importlib.util.spec_from_file_location('discovery_neural',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def combination(c,q,h,control):
    """Only chronologically generated, completed OOS receipts may train a correction."""
    components=list(q['componentRecipes']);groups={}
    for path in (Path(control)/'broad-discovery-2026-11-16/raw').glob('*.json'):
        row=json.loads(path.read_text())
        if row.get('status')!='ok' or row['candidate'] not in components or row['tf']!=q['timeframe'] or row['h']!=h or row.get('ablation') is not None or row.get('seed')!=443:continue
        if row.get('recipeHash')!=q['componentRecipes'][row['candidate']]:continue
        key=(row['symbol'],row['window']);groups.setdefault(key,{})[row['candidate']]=row
    complete=[v for v in groups.values() if len(v)==len(components)]
    current=[v for v in complete if v[components[0]]['symbol']==q['symbol'] and abs(__import__('datetime').datetime.fromisoformat(v[components[0]]['cutoff']).timestamp()-q['cutoff'])<.1]
    if len(current)!=1:raise ValueError('missing_current_component_forecasts')
    x=np.array([current[0][key]['prediction'] for key in components]);m=c['method']
    prior=[v for v in complete if v[components[0]]['labelEnd']<=q['cutoff'] and (c['policy']!='single' or v[components[0]]['symbol']==q['symbol'])]
    detail=dict(implementation=m,components=components,componentPredictions=x.tolist(),oosTrainingRows=len(prior),cached=True)
    if m=='equal':prediction=float(x.mean())
    elif m=='shrinkage':prediction=float(.5*x.mean())
    else:
        dates={v[components[0]]['window'] for v in prior}
        if len(dates)<3 or len(prior)<12:raise ValueError(f'insufficient_prior_OOS_receipts:{len(prior)} rows/{len(dates)} dates')
        X=np.array([[v[key]['prediction'] for key in components] for v in prior]);y=np.array([v[components[0]]['actual'] for v in prior])
        if m=='stack':
            from sklearn.linear_model import Ridge
            s=np.maximum(X.std(axis=0),1e-6);model=Ridge(alpha=1,solver='svd').fit(X/s,y);prediction=float(model.predict((x/s)[None])[0]);detail['coefficients']=model.coef_.tolist()
        elif m=='bias':prediction=float(x.mean()+np.mean(y-X.mean(axis=1)))
        elif m=='regime_combo':
            mask=np.array([np.sign(v[components[0]]['momentum'])==np.sign(q['momentum']) for v in prior])
            if mask.sum()<12:raise ValueError('insufficient_prior_same_regime_OOS_receipts')
            weights=1/np.maximum(np.mean(abs(X[mask]-y[mask,None]),axis=0),1e-6);weights/=weights.sum();prediction=float(x@weights);detail['weights']=weights.tolist()
        elif m=='frozen_inversion':
            # Select once from the first three completed development dates, never from final outcomes.
            first=sorted(dates)[:3];eligible=np.array([v[components[0]]['window'] in first for v in prior]);base=X[eligible].mean(axis=1)
            direction=np.sign(y[eligible]);normal=np.mean(np.sign(base)==direction);inverted=np.mean(-np.sign(base)==direction)
            multiplier=-1 if inverted>normal else 1;value=multiplier*x.mean();prediction=[0.,0.,0.];prediction[2 if value>q['threshold'] else 0 if value< -q['threshold'] else 1]=1
            detail.update(frozenDevelopmentDates=first,multiplier=multiplier,developmentNormalHit=float(normal),developmentInvertedHit=float(inverted))
        else:raise NotImplementedError(m)
        detail['latestTrainingLabelEnd']=max(v[components[0]]['labelEnd'] for v in prior)
    return prediction,detail


def source_owners(method,inputs):
    common=['yvalue','probabilities','design','contiguous','fitted']
    if method in ['ridge','elasticnet','logistic','quantile','change_ridge','change_logistic','lightgbm','catboost','randomforest','extratrees','mlp']:return common+['supervised']
    if method in ['ar','arima','ets','locallevel','localtrend','markov']:return common+['statistical']
    if method in ['historical','ewma','garch','gjr','egarch','student_t','har_rv']:return common+['volatility']
    if method in ['analogue','matrixprofile']:return common+['analogue']
    if method.startswith('kronos') or (method=='bolt' and inputs=='levels'):return common+['foundation','cached_index']
    if method in ['equal','shrinkage','stack','bias','regime_combo','frozen_inversion']:return common+['combination']
    return common+['predict']
