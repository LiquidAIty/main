# Entity: Trading
# Relationship: Implements fixed statistical, supervised, pattern and variance estimators for the market workbench and offline study.

from collections import Counter
import hashlib
import math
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
        fit=AutoReg(r,lags=5,trend='c').fit();steps=fit.forecast(h);prediction=float(steps.sum());detail['logPricePath']=(lp[-1]+np.cumsum(steps)).tolist()
    elif m=='arima':
        from statsmodels.tsa.arima.model import ARIMA
        fit=ARIMA(lp,order=(1,1,0),trend='t').fit(method_kwargs={'maxiter':200});steps=fit.forecast(h);prediction=float(steps[-1]-lp[-1]);detail['logPricePath']=steps.tolist()
    elif m=='ets':
        from statsmodels.tsa.exponential_smoothing.ets import ETSModel
        fit=ETSModel(lp,error='add',trend='add',damped_trend=True,seasonal=None).fit(maxiter=200,disp=False);steps=fit.forecast(h);prediction=float(steps[-1]-lp[-1]);detail['logPricePath']=steps.tolist()
    elif m in ['locallevel','localtrend']:
        from statsmodels.tsa.statespace.structural import UnobservedComponents
        fit=UnobservedComponents(lp,level='local level' if m=='locallevel' else 'local linear trend').fit(disp=False,maxiter=200);steps=fit.forecast(h);prediction=float(steps[-1]-lp[-1]);detail['logPricePath']=steps.tolist()
    elif m=='markov':
        from statsmodels.tsa.regime_switching.markov_regression import MarkovRegression
        if len(r)<200:raise ValueError('requires_200_returns_for_regimes')
        fit=MarkovRegression(100*r,k_regimes=2,trend='c',switching_variance=True).fit(disp=False,maxiter=200,em_iter=10,search_reps=0)
        params=dict(zip(fit.model.param_names,fit.params));P=fit.model.regime_transition_matrix(fit.params)[:,:,0]
        state=np.asarray(fit.filtered_marginal_probabilities)[-1];means=np.array([params[f'const[{i}]'] for i in range(2)])
        detail['filteredEndpoint'] = state.tolist()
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
        df,loc,scale=map(float,t.fit(r))
        # Terminal distribution is Monte Carlo convolution of fitted independent returns, not a fake candle path.
        samples=t.rvs(df,loc=loc,scale=scale,size=(2000,h),random_state=np.random.default_rng(seed)).sum(axis=1)
        probability=float(np.mean(samples< -q['barrier']))
        return [1-probability,probability],{**details,'units':'dimensionless probability','implementation':'scipy.stats.t.fit/rvs','df':df,'loc':loc,'scale':scale,
            'finiteFittedVariance':df>2,'monteCarloSE':math.sqrt(probability*(1-probability)/2000),'iidAssumption':True,'draws':2000,'seed':seed}
    elif m=='har_rv':raise ValueError('unavailable: no certified complete lower-timeframe realized-variance dataset; squared-return proxy not relabeled HAR-RV')
    else:raise NotImplementedError(m)
    return float(np.mean(steps)),{**details,'stepVariance':steps.tolist(),'implementation':details.get('implementation',m)}


def har_realized_variance(realized, horizon):
    # Corsi's daily, weekly and monthly averages. Fit in squared percent returns.
    def features(values):
        return [1., values[-1], np.mean(values[-5:]), np.mean(values[-22:])]

    values = list(np.asarray(realized, dtype=float) * 10000)
    if len(values) < 60 or not np.isfinite(values).all():
        raise ValueError('HAR-RV requires 60 consecutive sessions with complete five-minute coverage.')
    design = [features(values[:i]) for i in range(22, len(values))]
    coefficients, _, rank, _ = np.linalg.lstsq(design, values[22:], rcond=None)
    if rank != 4:
        raise ValueError('HAR-RV regressors are singular at this cutoff.')
    for _ in range(horizon):
        prediction = float(np.dot(features(values), coefficients))
        if not math.isfinite(prediction) or prediction <= 0:
            raise ValueError('HAR-RV produced nonpositive or nonfinite variance.')
        values.append(prediction)
    return np.asarray(values[-horizon:]) / 10000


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


def hmm_direction(q,h,all_data,seed):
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


def one_tick_direction(start, end):
    move=end-start
    tick=.01 if start>=1 else .0001
    return 0 if abs(move)<=tick or math.isclose(abs(move),tick,abs_tol=1e-12) else (1 if move>0 else -1)


def pattern_current(rows, timeframe, h):
    from sklearn.naive_bayes import GaussianNB
    from app.python_models.trading_forecast import _bar_windows, _timestamp
    rows = rows[-1000:]
    if len(rows) < 20 + h + 5:
        raise ValueError('Insufficient completed observations for the fixed pattern model.')
    labels = _bar_windows(_timestamp(rows[0]['timestamp']), _timestamp(rows[-1]['availableAfter']), timeframe)
    positions = {t: i for i, (t, _) in enumerate(labels)}
    indices = [positions.get(_timestamp(r['timestamp']), -10_000) for r in rows]
    def contiguous(start, end):
        return indices[start] >= 0 and all(b == a + 1 for a, b in zip(indices[start:end-1], indices[start+1:end]))
    closes = [r['close'] for r in rows]
    def shape(values):
        sample = np.log(values)
        scale = sample.std()
        return (sample - sample.mean()) / scale if scale > 1e-12 else None
    query = shape(closes[-20:])
    x, y = [], []
    for end in range(19, len(rows) - 20 - h, h):
        if not contiguous(end - 19, end + h + 1) or _timestamp(rows[end + h]['availableAfter']) > _timestamp(rows[-20]['timestamp']):
            continue
        vector = shape(closes[end-19:end+1])
        if vector is not None:
            x.append(vector)
            y.append(one_tick_direction(closes[end],closes[end+h]))
    if query is None or not contiguous(len(rows)-20, len(rows)) or len(x) < 5:
        raise ValueError('Discontinuous query or fewer than five eligible labels.')
    estimator = GaussianNB(var_smoothing=1e-9).fit(x, y)
    return int(estimator.predict([query])[0]), {'trainingCases': len(y), 'classCases': dict(Counter(y))}
