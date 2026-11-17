"""Public established estimators for the isolated offline research runner."""
# Entity: Trading
# Relationship: Binds established statistical, supervised, pattern, volatility and cached foundation estimators to the offline study's frozen task contract.

from functools import lru_cache
import json
import math
from pathlib import Path
import hashlib
import numpy as np

CLASSES={'direction':3,'barrier':3,'breakout':2,'reversal':2,'tail':2}
FITS={}


def fitted(key,make,X,y):
    if key in FITS:return FITS[key],True
    model=make();model.fit(X,y)
    if len(FITS)>=16:FITS.pop(next(iter(FITS)))
    FITS[key]=model
    return model,False


def contiguous(d,maximum=601):
    end=len(d['close']);start=max(0,end-maximum)
    gaps=np.flatnonzero(np.diff(d['slot'][start:end])!=1)
    if len(gaps):start+=int(gaps[-1])+1
    return d['close'][start:end]


def yvalue(row,task):
    return row['targets']['return_' if task=='return' else task]


def probabilities(model,x,n):
    values=np.asarray(model.predict_proba(x))[0];result=np.zeros(n)
    for cls,value in zip(model.classes_,values):result[int(cls)]=value
    return result.tolist()


def design(c,training,q,ablation):
    feature=c['inputs'] if c['inputs'] in q['features'] else 'returns'
    X=np.array([r['features'][feature] for r in training]);x=np.asarray(q['features'][feature])[None]
    y=np.array([yvalue(r,c['task']) for r in training],dtype=float)
    if c['method'].startswith('change_'):
        # As-of two-block shift summary, not a retrospectively smoothed state.
        def change(r):
            f=r['features']['returns'];return [f[2]-2*f[1],f[4]-2*f[3],abs(f[0]),f[7]-f[10]]
        X=np.c_[X,np.array([change(r) for r in training])];x=np.c_[x,np.array(change(q))[None]]
    if ablation=='no_market' and feature=='market':X=X[:,:20];x=x[:,:20]
    if ablation=='block_shift':
        # Move labels within each symbol, preserving blocks and never importing future labels.
        shifted=y.copy()
        for symbol in set(r['symbol'] for r in training):
            idx=[i for i,r in enumerate(training) if r['symbol']==symbol]
            shifted[idx]=np.roll(y[idx],max(1,len(idx)//2))
        y=shifted
    mean=X.mean(axis=0);scale=X.std(axis=0);scale[scale<1e-12]=1
    return (X-mean)/scale,(x-mean)/scale,y


def supervised(c,training,q,h,seed,ablation):
    from sklearn.linear_model import Ridge,ElasticNet,LogisticRegression,QuantileRegressor
    m=c['method'];task=c['task'];X,x,y=design(c,training,q,ablation)
    details={'implementation':m,'trainingRows':len(y),'features':X.shape[1],'seed':seed,'probabilityCalibration':'none'}
    fitkey=(c['id'],seed,ablation,hashlib.sha256(X.tobytes()+y.tobytes()).hexdigest())
    if task in CLASSES:
        classes,counts=np.unique(y.astype(int),return_counts=True)
        if len(classes)<2 or min(counts)<5:raise ValueError(f'insufficient_class_support:{dict(zip(classes.tolist(),counts.tolist()))}')
        details['trainingClasses']=dict(zip(classes.tolist(),counts.tolist()))
    if task=='time_event':
        # Standard discrete-time hazard: one row per at-risk timestep; censored cases remain.
        xx=[];yy=[]
        for row,value in zip(X,y):
            for step in range(1,min(h,int(value))+1):xx.append(np.r_[row,step/h]);yy.append(int(step==value))
        model,reused=fitted(fitkey,lambda:LogisticRegression(C=1,solver='lbfgs',max_iter=300,random_state=seed),xx,yy)
        hazard=model.predict_proba(np.array([np.r_[x[0],step/h] for step in range(1,h+1)]))[:,list(model.classes_).index(1)]
        return np.cumprod(1-hazard).tolist(),{**details,'atRiskTrainingRows':len(yy),'fitReused':reused,'implementation':'sklearn LogisticRegression discrete-time hazard'}
    transformed=task in ['variance','range']
    if transformed:y=np.log(np.maximum(y,1e-12))
    if m in ['ridge','change_ridge']:model=Ridge(alpha=1,solver='svd')
    elif m=='elasticnet':model=ElasticNet(alpha=.0001,l1_ratio=.5,max_iter=2000,random_state=seed)
    elif m in ['logistic','change_logistic']:model=LogisticRegression(C=1,solver='lbfgs',max_iter=300,random_state=seed)
    elif m=='quantile':
        pred=[];reuse=[]
        for a in [.1,.5,.9]:
            model,reused=fitted((*fitkey,a),lambda:QuantileRegressor(quantile=a,alpha=.001,solver='highs'),X,y)
            pred.append(float(model.predict(x)[0]));reuse.append(reused)
        return pred,{**details,'implementation':'sklearn QuantileRegressor','alpha':.001,'crossedQuantiles':not(pred[0]<=pred[1]<=pred[2]),'fitReused':all(reuse)}
    elif m in ['randomforest','extratrees']:
        from sklearn.ensemble import RandomForestClassifier,RandomForestRegressor,ExtraTreesClassifier,ExtraTreesRegressor
        cls=(RandomForestClassifier if task in CLASSES else RandomForestRegressor) if m=='randomforest' else (ExtraTreesClassifier if task in CLASSES else ExtraTreesRegressor)
        model=cls(n_estimators=64,max_depth=4,min_samples_leaf=10,n_jobs=1,random_state=seed)
    elif m=='mlp':
        from sklearn.neural_network import MLPClassifier,MLPRegressor
        cls=MLPClassifier if task in CLASSES else MLPRegressor
        model=cls(hidden_layer_sizes=(32,16),activation='relu',solver='adam',alpha=.01,batch_size=64,
            learning_rate_init=.001,max_iter=100,shuffle=False,random_state=seed,early_stopping=False)
        if task not in CLASSES:
            ym=y.mean();ys=max(y.std(),1e-8);model,reused=fitted(fitkey,lambda:model,X,(y-ym)/ys)
            return float(model.predict(x)[0]*ys+ym),{**details,'implementation':'sklearn MLPRegressor','hidden':[32,16],'fitReused':reused}
    elif m=='catboost':
        from catboost import CatBoostClassifier,CatBoostRegressor
        options=dict(iterations=64,depth=4,learning_rate=.05,thread_count=1,random_seed=seed,verbose=False,allow_writing_files=False)
        model=(CatBoostClassifier(loss_function='MultiClass' if CLASSES.get(task,0)>2 else 'Logloss',**options)
               if task in CLASSES else CatBoostRegressor(loss_function='RMSE',**options))
    elif m=='lightgbm':
        import lightgbm as lgb
        params=dict(num_threads=1,num_leaves=7,min_data_in_leaf=20,learning_rate=.05,seed=seed,
            deterministic=True,force_col_wise=True,verbosity=-1,objective='multiclass' if task in CLASSES else 'regression')
        if task in CLASSES:params['num_class']=CLASSES[task]
        reused=fitkey in FITS
        if reused:model=FITS[fitkey]
        else:
            model=lgb.train(params,lgb.Dataset(X,label=y.astype(int) if task in CLASSES else y),num_boost_round=64)
            if len(FITS)>=16:FITS.pop(next(iter(FITS)))
            FITS[fitkey]=model
        pred=np.asarray(model.predict(x))[0]
        return (pred.tolist() if task in CLASSES else float(np.exp(pred) if transformed else pred)),{**details,'parameters':params,'rounds':64,'fitReused':reused}
    else:raise NotImplementedError(m)
    model,reused=fitted(fitkey,lambda:model,X,y.astype(int) if task in CLASSES else y)
    if task in CLASSES:return probabilities(model,x,CLASSES[task]),{**details,'parameters':model.get_params(),'fitReused':reused}
    pred=float(model.predict(x)[0])
    return float(np.exp(pred) if transformed else pred),{**details,'parameters':model.get_params(),'logTarget':transformed,'fitReused':reused}


def statistical(c,q,h,all_data):
    d=all_data[f'{q["symbol"]}/{q["timeframe"]}'];lp=np.log(contiguous(d,600));r=np.diff(lp)
    if len(r)<100:raise ValueError('requires_100_past_returns')
    m=c['method'];detail={'implementation':'statsmodels','observations':len(lp),'maxIterations':200}
    if m=='ar':
        from statsmodels.tsa.ar_model import AutoReg
        fit=AutoReg(r,lags=5,trend='c').fit();prediction=float(fit.forecast(h).sum())
    elif m=='arima':
        from statsmodels.tsa.arima.model import ARIMA
        fit=ARIMA(lp,order=(1,1,0),trend='t').fit(method_kwargs={'maxiter':200});prediction=float(fit.forecast(h)[-1]-lp[-1])
    elif m=='ets':
        from statsmodels.tsa.exponential_smoothing.ets import ETSModel
        fit=ETSModel(lp,error='add',trend='add',damped_trend=True,seasonal=None).fit(maxiter=200,disp=False);prediction=float(fit.forecast(h)[-1]-lp[-1])
    elif m in ['locallevel','localtrend']:
        from statsmodels.tsa.statespace.structural import UnobservedComponents
        fit=UnobservedComponents(lp,level='local level' if m=='locallevel' else 'local linear trend').fit(disp=False,maxiter=200);prediction=float(fit.forecast(h)[-1]-lp[-1])
    elif m=='markov':
        from statsmodels.tsa.regime_switching.markov_regression import MarkovRegression
        if len(r)<200:raise ValueError('requires_200_returns_for_regimes')
        fit=MarkovRegression(100*r,k_regimes=2,trend='c',switching_variance=True).fit(disp=False,maxiter=200,em_iter=10,search_reps=0)
        params=dict(zip(fit.model.param_names,fit.params));P=fit.model.regime_transition_matrix(fit.params)[:,:,0]
        state=np.asarray(fit.filtered_marginal_probabilities)[-1];means=np.array([params[f'const[{i}]'] for i in range(2)])
        variances=np.array([params[f'sigma2[{i}]'] for i in range(2)]);steps=[]
        for _ in range(h):
            state=P@state;mu=float(state@means)
            steps.append(float(state@(variances+means**2))/10000 if c['task']=='variance' else mu/100)
        prediction=float(np.mean(steps) if c['task']=='variance' else np.sum(steps));detail.update(filteredStateOnly=True,transition=P.tolist(),stepForecasts=steps)
        if c['task']=='variance':detail.update(stepVariance=steps,quantity='conditional raw second moment, aligned with squared-return proxy')
    else:raise NotImplementedError(m)
    convergence=getattr(fit,'mle_retvals',{}).get('converged',True)
    if not convergence:raise ValueError(f'{m}_optimizer_not_converged')
    return prediction,{**detail,'method':m,'converged':bool(convergence)}


def volatility(c,q,h,all_data,seed):
    d=all_data[f'{q["symbol"]}/{q["timeframe"]}'];r=np.diff(np.log(contiguous(d)));m=c['method']
    if len(r)<200:raise ValueError('requires_200_completed_returns')
    details={'observations':len(r),'units':'decimal_log_return_squared_per_observed_step','gapPolicy':'overnight return included in next bar close-to-close increment'}
    if m=='historical':steps=np.repeat(np.mean(r[-64:]**2),h)
    elif m=='ewma':
        # Exact zero-mean EWMA recursion, a declared analytical baseline.
        v=np.mean(r[:20]**2)
        for value in r[20:]:v=.94*v+.06*value**2
        steps=np.repeat(v,h);details['lambda']=.94
    elif m in ['garch','gjr','egarch']:
        from arch import arch_model
        fit=arch_model(100*r,mean='Zero',vol='EGARCH' if m=='egarch' else 'GARCH',p=1,o=int(m!='garch'),q=1,dist='normal',rescale=False).fit(disp='off',options={'maxiter':200})
        if fit.convergence_flag!=0:raise ValueError(f'volatility_optimizer_failed:{fit.convergence_flag}')
        kw=dict(horizon=h,reindex=False,method='analytic')
        if m=='egarch':kw.update(method='simulation',simulations=1000,rng=np.random.default_rng(seed).standard_normal)
        steps=fit.forecast(**kw).residual_variance.iloc[-1].to_numpy()/10000
        details.update(implementation='arch.arch_model',parameters=fit.params.to_dict(),simulation=m=='egarch',seed=seed)
    elif m=='student_t':
        from scipy.stats import t
        df,loc,scale=t.fit(r)
        # Terminal distribution is Monte Carlo convolution of fitted independent returns, not a fake candle path.
        samples=t.rvs(df,loc=loc,scale=scale,size=(2000,h),random_state=np.random.default_rng(seed)).sum(axis=1)
        probability=float(np.mean(samples< -q['barrier']))
        return [1-probability,probability],{**details,'units':'dimensionless probability','implementation':'scipy.stats.t.fit/rvs','df':df,'loc':loc,'scale':scale,
            'finiteFittedVariance':df>2,'monteCarloSE':math.sqrt(probability*(1-probability)/2000),'iidAssumption':True,'draws':2000,'seed':seed}
    elif m=='har_rv':raise ValueError('unavailable: no certified complete lower-timeframe realized-variance dataset; squared-return proxy not relabeled HAR-RV')
    else:raise NotImplementedError(m)
    return float(np.mean(steps)),{**details,'stepVariance':steps.tolist(),'implementation':details.get('implementation',m)}


def analogue(c,training,q,h):
    pattern_start=q['shapeStart'] if c['inputs']=='shape' else q['patternStart']
    donors=[r for r in training if r['labelEnd']<pattern_start]
    if len(donors)<20:raise ValueError('insufficient_nonoverlapping_past_analogues')
    X,x,y=design(c,donors,q,None)
    if c['method']=='matrixprofile':
        import stumpy
        # MASS measures z-normalized distance for each complete donor pattern; labels are earlier than query pattern.
        distances=np.array([float(stumpy.mass(np.asarray(q['features']['shape']),np.asarray(r['features']['shape']))[0]) for r in donors])
    else:
        from scipy.spatial.distance import cdist
        distances=cdist(x,X)[0]
    chosen=[]
    for idx in np.argsort(distances,kind='stable'):
        row=donors[int(idx)]
        if all(abs(row['cutoff']-other['cutoff'])>0 and (row['symbol']!=other['symbol'] or abs(row['i']-other['i'])>=max(20,h)) for other in chosen):chosen.append(row)
        if len(chosen)==20:break
    if len(chosen)<5:raise ValueError('fewer_than_5_distinct_past_analogues')
    yy=np.array([yvalue(r,c['task']) for r in chosen]);task=c['task']
    if task in CLASSES:prediction=((np.bincount(yy.astype(int),minlength=CLASSES[task])+.5)/(len(yy)+.5*CLASSES[task])).tolist()
    elif task=='quantiles':prediction=np.quantile(yy,[.1,.5,.9]).tolist()
    elif task=='time_event':prediction=[float(np.mean(yy>i)) for i in range(1,h+1)]
    else:prediction=float(np.mean(yy))
    return prediction,dict(implementation='stumpy MASS' if c['method']=='matrixprofile' else 'scipy cdist past-only kNN',donors=[{'symbol':r['symbol'],'origin':r['cutoff'],'labelEnd':r['labelEnd']} for r in chosen],queryPatternStart=pattern_start)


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
    if m=='hmm':
        from hmmlearn.hmm import GaussianHMM
        d=all_data[f'{q["symbol"]}/{q["timeframe"]}'];r=np.diff(np.log(contiguous(d)))
        if len(r)<200:raise ValueError('requires_200_returns_for_HMM')
        model=GaussianHMM(n_components=2,covariance_type='diag',n_iter=100,random_state=seed).fit((100*r)[:,None])
        _,posterior=model.score_samples((100*r)[:,None]);state=posterior[-1]
        rng=np.random.default_rng(seed);returns=[]
        for _ in range(2000):
            s=rng.choice(2,p=state);total=0.
            for step in range(h):
                s=rng.choice(2,p=model.transmat_[s]);total+=rng.normal(model.means_[s,0],math.sqrt(model.covars_[s,0,0]))/100
            returns.append(total)
        labels=[2 if r>q['threshold'] else 0 if r< -q['threshold'] else 1 for r in returns]
        return (np.bincount(labels,minlength=3)/len(labels)).tolist(),dict(implementation='hmmlearn GaussianHMM',states=2,filteredEndpoint=state.tolist(),draws=2000,seed=seed)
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
