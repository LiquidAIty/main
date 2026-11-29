# Entity: Trading
# Relationship: Implements fixed statistical, supervised, pattern and variance estimators for the market workbench and offline study.

from collections import Counter
from functools import lru_cache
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


def supervised_lead_directions(c, training, q, seed):
    """Use realized incremental returns at each lead, with features frozen at the origin."""
    from sklearn.linear_model import ElasticNet, QuantileRegressor, Ridge
    from sklearn.neural_network import MLPClassifier

    X, x, _ = design(c,training,q,None)
    increments = np.asarray([row['targets']['returnSteps'] for row in training])
    h = increments.shape[1]
    method = c['method']
    if method in ('ridge','elasticnet'):
        model = (Ridge(alpha=1,solver='svd') if method=='ridge' else
                 ElasticNet(alpha=.0001,l1_ratio=.5,max_iter=2000,random_state=seed))
        parameters = model.get_params()
        prediction = model.fit(X,increments).predict(x)[0]
        step_returns = [float(value) for value in prediction]
        directions = np.sign(prediction).astype(int).tolist()
    elif method=='quantile':
        parameters = dict(quantile=.5,alpha=.001,solver='highs-ipm',solver_options={'threads':1})
        step_returns = [float(QuantileRegressor(**parameters)
                        .fit(X,target).predict(x)[0]) for target in increments.T]
        directions = np.sign(step_returns).astype(int).tolist()
    else:
        classes = np.sign(increments).astype(int)+1
        targets = np.eye(3,dtype=int)[classes].reshape(len(X),3*h)
        model = MLPClassifier(hidden_layer_sizes=(32,16),activation='relu',solver='adam',alpha=.01,
                              batch_size=64,learning_rate_init=.001,max_iter=100,shuffle=False,random_state=seed)
        parameters = model.get_params()
        scores = model.fit(X,targets).predict_proba(x)[0].reshape(h,3)
        directions = [int(row.argmax())-1 if np.count_nonzero(row==row.max())==1 else 0 for row in scores]
        step_returns = None
    return directions,dict(implementation=method,parameters=parameters,trainingRows=len(X),features=X.shape[1],
                           steps=h,stepLogReturns=step_returns)


@lru_cache(maxsize=8)
def _markov_fit(returns):
    from statsmodels.tsa.regime_switching.markov_regression import MarkovRegression

    fit=MarkovRegression(100*np.frombuffer(returns),k_regimes=2,trend='c',switching_variance=True).fit(
        disp=False,maxiter=200,em_iter=10,search_reps=0)
    if not fit.mle_retvals.get('converged',True):
        raise ValueError('markov_optimizer_not_converged')
    params=dict(zip(fit.model.param_names,fit.params,strict=True))
    means=np.array([params[f'const[{i}]'] for i in range(2)])/100
    variances=np.array([params[f'sigma2[{i}]'] for i in range(2)])/10000
    return (np.asarray(fit.filtered_marginal_probabilities)[-1],
            fit.model.regime_transition_matrix(fit.params)[:,:,0],means,variances)


def statistical(c,q,h,all_data,*,history_limit=600,center_levels=True):
    d=all_data[f'{q["symbol"]}/{q["timeframe"]}'];lp=np.log(contiguous(d,history_limit));r=np.diff(lp)
    if len(r)<100:raise ValueError('requires_100_past_returns')
    m=c['method'];detail={'implementation':'statsmodels','observations':len(lp),'maxIterations':200}
    if m=='ar':
        from statsmodels.tsa.ar_model import AutoReg
        fit=AutoReg(r,lags=5,trend='c').fit()
        steps=fit.forecast(h)
        prediction=float(steps.sum())
        detail.update(stepLogReturns=steps.tolist(),logPricePath=(lp[-1]+np.cumsum(steps)).tolist())
    elif m=='arima':
        from statsmodels.tsa.arima.model import ARIMA
        anchor=lp[-1] if center_levels else 0.
        fit=ARIMA(lp-anchor,order=(1,1,0),trend='t').fit(method_kwargs={'maxiter':200})
        steps=fit.forecast(h)+anchor
        prediction=float(steps[-1]-lp[-1])
        detail.update(logPricePath=steps.tolist(),logLevelCenter=float(anchor) if center_levels else None,
                      order=[1,1,0],trend='t')
    elif m=='ets':
        from statsmodels.tsa.exponential_smoothing.ets import ETSModel
        fit=ETSModel(lp,error='add',trend='add',damped_trend=True,seasonal=None).fit(maxiter=200,disp=False);steps=fit.forecast(h);prediction=float(steps[-1]-lp[-1]);detail['logPricePath']=steps.tolist()
    elif m in ['locallevel','localtrend']:
        from statsmodels.tsa.statespace.structural import UnobservedComponents
        # Percentage log units keep the optimizer's variance parameters away from roundoff.
        anchor=lp[-1] if m=='localtrend' and center_levels else 0.
        scale=100. if m=='localtrend' else 1.
        fit=UnobservedComponents((lp-anchor)*scale,level='local level' if m=='locallevel' else 'local linear trend').fit(disp=False,maxiter=200)
        steps=fit.forecast(h)/scale+anchor
        prediction=float(steps[-1]-lp[-1])
        detail['logPricePath']=steps.tolist()
        if m=='localtrend':
            detail['logLevelCenter']=float(anchor) if center_levels else None
            detail['levelModel']='local linear trend'
            detail['logFitScale']=scale
    elif m=='markov':
        if len(r)<200:raise ValueError('requires_200_returns_for_regimes')
        state,P,means,variances=_markov_fit(np.asarray(r,dtype=np.float64).tobytes())
        detail['filteredEndpoint'] = state.tolist()
        steps=[];second_moments=[];regimes=[]
        for _ in range(h):
            state=P@state
            regimes.append(state.tolist())
            steps.append(float(state@means))
            second_moments.append(float(state@(variances+means**2)))
        detail.update(
            filteredStateOnly=True,transition=P.tolist(),stepForecasts=steps,regimeProbabilityPath=regimes,
            regimeMeanLogReturn=means.tolist(),regimeReturnVariance=variances.tolist())
        if c['task']=='variance':
            detail.update(stepVariance=second_moments,quantity='conditional raw second moment, aligned with squared-return proxy')
            prediction=float(np.mean(second_moments))
        else:
            detail['logPricePath']=(lp[-1]+np.cumsum(steps)).tolist()
            prediction=float(np.sum(steps))
        return prediction,{**detail,'method':m,'converged':True}
    else:raise NotImplementedError(m)
    convergence=getattr(fit,'mle_retvals',{}).get('converged',True)
    if not convergence:raise ValueError(f'{m}_optimizer_not_converged')
    return prediction,{**detail,'method':m,'converged':bool(convergence)}


def volatility(c,q,h,all_data,seed,*,ewma_decay=.94):
    d=all_data[f'{q["symbol"]}/{q["timeframe"]}'];r=np.diff(np.log(contiguous(d)));m=c['method']
    if len(r)<200:raise ValueError('requires_200_completed_returns')
    details={'observations':len(r),'units':'decimal_log_return_squared_per_observed_step','gapPolicy':'overnight return included in next bar close-to-close increment'}
    if m=='historical':steps=np.repeat(np.mean(r[-64:]**2),h)
    elif m=='ewma':
        # Exact zero-mean EWMA recursion, a declared analytical baseline.
        if not 0 < ewma_decay < 1:raise ValueError('EWMA decay must be between zero and one.')
        v=np.mean(r[:20]**2)
        for value in r[20:]:v=ewma_decay*v+(1-ewma_decay)*value**2
        steps=np.repeat(v,h);details['lambda']=ewma_decay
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


def analogue(c,training,q,h,*,lead_directions=False):
    pattern_start=q['shapeStart'] if c['inputs']=='shape' else q['patternStart']
    donors=[r for r in training if r['labelEnd']<pattern_start]
    if len(donors)<20:raise ValueError('insufficient_nonoverlapping_past_analogues')
    X,x,y=design(c,donors,q,None)
    if c['method']=='matrixprofile':
        import stumpy
        query = np.asarray(q['features']['shape'])
        patterns = np.asarray([row['features']['shape'] for row in donors])
        # Keep only windows starting at a donor boundary, excluding windows that cross patterns.
        distances = stumpy.mass(query, patterns.ravel())[::query.size].copy()
        order = np.argsort(distances, kind='stable')
        before, after = order[:-1], order[1:]
        # Recheck near ties with single-donor MASS so rounding cannot change the donor order.
        near_tie = np.isclose(distances[before], distances[after], rtol=1e-8, atol=1e-7)
        for index in np.unique(np.concatenate((before[near_tie], after[near_tie]))):
            distances[index] = stumpy.mass(query, patterns[index])[0]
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
    if lead_directions:
        directions=np.sign([r['targets']['returnSteps'] for r in chosen]).astype(int)
        prediction=[]
        for column in directions.T:
            counts=np.bincount(column+1,minlength=3)
            winners=np.flatnonzero(counts==counts.max())
            prediction.append(int(winners[0])-1 if len(winners)==1 else 0)
    elif task in CLASSES:prediction=((np.bincount(yy.astype(int),minlength=CLASSES[task])+.5)/(len(yy)+.5*CLASSES[task])).tolist()
    elif task=='quantiles':prediction=np.quantile(yy,[.1,.5,.9]).tolist()
    elif task=='time_event':prediction=[float(np.mean(yy>i)) for i in range(1,h+1)]
    else:prediction=float(np.mean(yy))
    return prediction,dict(implementation='stumpy MASS' if c['method']=='matrixprofile' else 'scipy cdist past-only kNN',donors=[{'symbol':r['symbol'],'origin':r['cutoff'],'labelEnd':r['labelEnd']} for r in chosen],queryPatternStart=pattern_start)


def hmm_direction(q,h,all_data,seed,*,lead_directions=False):
    from hmmlearn.hmm import GaussianHMM
    d=all_data[f'{q["symbol"]}/{q["timeframe"]}'];r=np.diff(np.log(contiguous(d)))
    if len(r)<200:raise ValueError('requires_200_returns_for_HMM')
    model=GaussianHMM(n_components=2,covariance_type='diag',n_iter=100,random_state=seed).fit((100*r)[:,None])
    _,posterior=model.score_samples((100*r)[:,None]);state=posterior[-1]
    if lead_directions:
        from scipy.special import ndtr

        endpoint=state.tolist()
        up=ndtr(model.means_[:,0]/np.sqrt(model.covars_[:,0,0]))
        directions=[];regimes=[];step_returns=[];probabilities=[]
        means=model.means_[:,0]/100
        for _ in range(h):
            state=state@model.transmat_
            regimes.append(state.tolist())
            step_returns.append(float(state@means))
            probabilities.append(float(state@up))
            directions.append(int(np.sign(step_returns[-1])))
        return directions,dict(implementation='Gaussian HMM lead marginals',states=2,filteredEndpoint=endpoint,
                               regimeProbabilityPath=regimes,regimeMeanLogReturn=means.tolist(),
                               stepLogReturns=step_returns,upProbabilities=probabilities,
                               regimeReturnVariance=(model.covars_[:,0,0]/10000).tolist())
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


def pattern_current(rows, timeframe, h, *, lead_directions=False):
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
            y.append([int(b>a)-int(b<a) for a,b in zip(closes[end:end+h],closes[end+1:end+h+1],strict=True)]
                     if lead_directions else one_tick_direction(closes[end],closes[end+h]))
    if query is None or not contiguous(len(rows)-20, len(rows)) or len(x) < 5:
        raise ValueError('Discontinuous query or fewer than five eligible labels.')
    if lead_directions:
        votes=[int(GaussianNB(var_smoothing=1e-9).fit(x,labels).predict([query])[0]) for labels in np.asarray(y).T]
        return votes,{'trainingCases':len(y),'steps':h}
    estimator = GaussianNB(var_smoothing=1e-9).fit(x, y)
    return int(estimator.predict([query])[0]), {'trainingCases': len(y), 'classCases': dict(Counter(y))}
