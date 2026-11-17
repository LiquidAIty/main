"""Pinned public neural and foundation implementations for offline comparisons."""
# Entity: Trading
# Relationship: Executes isolated trained-neural and pretrained comparisons without altering operational forecast models or saved settings.

from functools import lru_cache
import math
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd


def retain_native(c,q,h,seed,payload):
    identity=dict(candidate=c['id'],symbol=q['symbol'],timeframe=q['timeframe'],cutoff=q['cutoff'],horizon=h,seed=seed,
        source=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    out=Path(__file__).resolve().parents[1]/'outputs/trader-kronos-study-2026-11-15/broad-discovery-2026-11-16/native-models'
    out.mkdir(exist_ok=True);path=out/f'{key}.json'
    record={**identity,**payload}
    # Nonfinite native outputs are explicitly strings; successful numeric outputs stay numbers.
    def clean(value):
        if isinstance(value,float) and not math.isfinite(value):return str(value)
        if isinstance(value,list):return [clean(v) for v in value]
        if isinstance(value,dict):return {k:clean(v) for k,v in value.items()}
        return value
    if not path.exists():
        with path.open('x',encoding='utf-8') as stream:json.dump(clean(record),stream,allow_nan=False)
    return str(path)


def series(c,q,all_data):
    symbols=sorted({k.split('/')[0] for k in all_data}) if c['policy']=='pooled' else [q['symbol']]
    result=[];covariates=[]
    for symbol in symbols:
        d=all_data[f'{symbol}/{q["timeframe"]}'];end=len(d['close'])
        if end<160:continue
        # A sequence model never silently compresses missing exchange slots.
        start=max(0,end-1000)
        gaps=np.flatnonzero(np.diff(d['slot'][start:end])!=1)
        if len(gaps):start+=int(gaps[-1])+1
        if end-start<160:continue
        close=d['close'][start:end];target=close.copy()
        if c['inputs'] in ['returns','scaled_returns']:
            target=np.r_[np.nan,np.diff(np.log(close))]
            if c['inputs']=='scaled_returns':
                # Each historical return is divided by volatility available BEFORE that return.
                scale=pd.Series(target).shift(1).rolling(64,min_periods=32).std().to_numpy()
                target=target/np.maximum(scale,1e-6)
        frame=pd.DataFrame({'unique_id':symbol,'ds':d['slot'][start:end].astype(int),'y':target})
        if c['inputs']=='market':
            market=all_data[f'SPY/{q["timeframe"]}'];lookup={int(slot):float(price) for slot,price in zip(market['slot'],market['close'])}
            frame['market_return']=[math.log(lookup[int(slot)]/lookup[int(slot)-1]) if int(slot) in lookup and int(slot)-1 in lookup else np.nan for slot in frame.ds]
            covariates=['market_return']
        frame=frame.dropna()
        if len(frame)<160 or np.any(np.diff(frame.ds)!=1):continue
        result.append(frame)
    if not result:raise ValueError('no_160_row_contiguous_neural_training_series')
    frame=pd.concat(result,ignore_index=True)
    if q['symbol'] not in set(frame.unique_id):raise ValueError('query_symbol_lacks_contiguous_neural_input')
    return frame,covariates


def trained(c,q,h,seed,all_data):
    import torch
    from neuralforecast import NeuralForecast
    from neuralforecast.models import DLinear,NLinear,TCN,NHITS,NBEATS,PatchTST
    from neuralforecast.losses.pytorch import MSE,MQLoss
    torch.set_num_threads(1)
    frame,covariates=series(c,q,all_data);m=c['method'];quantiles=c['task']=='quantiles'
    if quantiles and c['inputs']!='levels':raise ValueError('terminal_quantiles_require_level_target_not_sum_of_marginal_return_quantiles')
    options=dict(h=h,input_size=64,loss=MQLoss(quantiles=[.1,.5,.9]) if quantiles else MSE(),
        max_steps=100,val_check_steps=100,early_stop_patience_steps=-1,batch_size=6,windows_batch_size=64,
        inference_windows_batch_size=64,scaler_type='standard',random_seed=seed,accelerator='cpu',devices=1,
        logger=False,enable_checkpointing=False,enable_progress_bar=False,enable_model_summary=False,num_sanity_val_steps=0,limit_val_batches=0,
        dataloader_kwargs={'num_workers':0})
    if covariates:options['hist_exog_list']=covariates
    if m=='dlinear':model=DLinear(moving_avg_window=25,**options)
    elif m=='nlinear':model=NLinear(**options)
    elif m=='tcn':model=TCN(encoder_hidden_size=32,decoder_hidden_size=32,decoder_layers=1,**options)
    elif m=='nhits':model=NHITS(stack_types=['identity','identity'],n_blocks=[1,1],mlp_units=[[32,32],[32,32]],n_pool_kernel_size=[2,1],n_freq_downsample=[2,1],**options)
    elif m=='nbeats':model=NBEATS(stack_types=['identity'],n_blocks=[1],mlp_units=[[32,32]],**options)
    elif m=='patchtst':model=PatchTST(encoder_layers=1,n_heads=4,hidden_size=32,linear_hidden_size=64,patch_len=8,stride=4,**options)
    else:raise NotImplementedError(m)
    initial=[p.detach().clone() for p in model.parameters()]
    nf=NeuralForecast(models=[model],freq=1,local_scaler_type=None)
    nf.fit(df=frame,val_size=0)
    if nf.models[0].trainer.global_step!=100:raise ValueError('neural_training_did_not_complete_100_steps')
    prediction=nf.predict();prediction=prediction[prediction.unique_id==q['symbol']].sort_values('ds')
    expected=np.arange(all_data[f'{q["symbol"]}/{q["timeframe"]}']['slot'][-1]+1,all_data[f'{q["symbol"]}/{q["timeframe"]}']['slot'][-1]+h+1)
    if len(prediction)!=h or not np.array_equal(prediction.ds.to_numpy(),expected):raise ValueError('unexpected_neural_target_slots')
    cols=[col for col in prediction if col not in ['unique_id','ds']]
    native_path=retain_native(c,q,h,seed,dict(slots=prediction.ds.tolist(),columns=cols,values=prediction[cols].to_numpy().tolist()))
    if quantiles:
        # Native terminal level quantiles map monotonically to terminal returns.
        ordered=[]
        for tag in ['lo-80','median','hi-80']:
            matches=[col for col in cols if tag in col]
            if len(matches)!=1:raise ValueError(f'quantile_column_unresolved:{cols}')
            ordered.append(math.log(float(prediction[matches[0]].iloc[-1])/q['origin']))
        output=ordered
    else:
        values=prediction[cols[0]].to_numpy()
        output=float(values.sum()*(q['sigma'] if c['inputs']=='scaled_returns' else 1)) if c['inputs'] in ['returns','scaled_returns'] else math.log(float(values[-1])/q['origin'])
    changed=any(not torch.equal(a,b.detach()) for a,b in zip(initial,nf.models[0].parameters()))
    if not changed:raise ValueError('neural_weights_did_not_change')
    return output,dict(implementation=f'neuralforecast3.3.1.{type(model).__name__}',trainingSteps=100,
        actualTrainingRows=len(frame),trainingSymbols=sorted(set(frame.unique_id)),weightsChanged=changed,
        parameters=sum(p.numel() for p in model.parameters()),seed=seed,sourceColumns=cols,
        nativeOutput=native_path,scalePolicy='causal trailing64 return normalization; future inverse scale frozen at origin' if c['inputs']=='scaled_returns' else None,
        statistic='MSE level forecast' if not quantiles and c['inputs'] not in ['returns','scaled_returns'] else 'direct marginal quantiles' if quantiles else 'sum of per-step MSE return forecasts')


@lru_cache(maxsize=1)
def pipeline(kind):
    import torch
    torch.set_num_threads(1)
    if kind=='bolt':
        from chronos import ChronosBoltPipeline
        ref='amazon/chronos-bolt-tiny';revision='a0e552de83495b5c28c14c71c374f3e33280b340'
        return ChronosBoltPipeline.from_pretrained(ref,revision=revision,device_map='cpu',dtype=torch.float32,use_safetensors=True),ref,revision
    if kind=='chronos2':
        from chronos import Chronos2Pipeline
        ref='autogluon/chronos-2-small';revision='ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a'
        return Chronos2Pipeline.from_pretrained(ref,revision=revision,device_map='cpu',dtype=torch.float32,use_safetensors=True),ref,revision
    if kind=='timesfm':
        import timesfm
        ref='google/timesfm-2.5-200m-pytorch';revision='1d952420fba87f3c6dee4f240de0f1a0fbc790e3'
        model=timesfm.TimesFM_2p5_200M_torch.from_pretrained(ref,revision=revision,torch_compile=False)
        return model,ref,revision
    raise NotImplementedError(kind)


def pretrained(c,q,h,all_data):
    import torch
    length={'1Hour':80,'2Hour':60,'4Hour':90,'1Day':40,'1Week':48}[q['timeframe']] if c['method']=='bolt' else 256
    d=all_data[f'{q["symbol"]}/{q["timeframe"]}'];start=max(0,len(d['close'])-length)
    gaps=np.flatnonzero(np.diff(d['slot'][start:])!=1)
    if len(gaps):start+=int(gaps[-1])+1
    close=d['close'][start:];values=close.copy()
    if len(values)<min(64,length):raise ValueError('insufficient_contiguous_pretrained_context')
    transformed=c['inputs'] in ['returns','scaled_returns']
    if transformed:values=np.diff(np.log(values))
    scale=q['sigma'] if c['inputs']=='scaled_returns' else 1
    if c['inputs']=='scaled_returns':
        allreturns=np.r_[np.nan,np.diff(np.log(d['close']))]
        historical_scale=pd.Series(allreturns).shift(1).rolling(64,min_periods=32).std().to_numpy()[start+1:]
        if len(historical_scale)!=len(values) or not np.all(np.isfinite(historical_scale)):raise ValueError('insufficient_causal_scaling_history')
        values=values/np.maximum(historical_scale,1e-6)
    model,ref,revision=pipeline(c['method'])
    if c['method']=='bolt':
        tensor=model.predict(inputs=torch.tensor(values,dtype=torch.float32),prediction_length=h,limit_prediction_length=True)
        path=tensor[0,4].numpy();statistic='sum of per-step marginal medians, not terminal median or expectation' if transformed else 'terminal marginal median'
    elif c['method']=='chronos2':
        item={'target':values}
        if c['inputs']=='market':
            market=all_data[f'SPY/{q["timeframe"]}'];lookup={int(slot):float(price) for slot,price in zip(market['slot'],market['close'])}
            slots=d['slot'][-len(values):]
            cov=np.array([math.log(lookup[int(slot)]/lookup[int(slot)-1]) if int(slot) in lookup and int(slot)-1 in lookup else np.nan for slot in slots])
            item['past_covariates']={'market_return':cov}
        tensor=model.predict(inputs=[item],prediction_length=h,context_length=len(values),batch_size=1,cross_learning=False,limit_prediction_length=True)
        qs=model.model.config.chronos_config.quantiles if hasattr(model.model.config.chronos_config,'quantiles') else model.model.config.chronos_config['quantiles']
        path=tensor[0][0,qs.index(.5)].cpu().numpy();statistic='sum of marginal return medians' if transformed else 'terminal marginal median'
    else:
        import timesfm
        model.compile(timesfm.ForecastConfig(max_context=256,max_horizon=128,per_core_batch_size=1,normalize_inputs=True,
            use_continuous_quantile_head=True,force_flip_invariance=True,infer_is_positive=not transformed,fix_quantile_crossing=True))
        point,full=model.forecast(horizon=h,inputs=[values]);path=np.asarray(full)[0,:,0][:h]
        statistic='separate point/mean head index0; NOT returned median point array'
    native_path=retain_native(c,q,h,443,dict(model=ref,revision=revision,statistic=statistic,values=np.asarray(path).tolist(),inputContext=len(values)))
    prediction=float(np.sum(path)*scale) if transformed else math.log(float(path[-1])/q['origin'])
    return prediction,dict(implementation=c['method'],model=ref,revision=revision,statistic=statistic,steps=path.tolist(),
        context=len(values),nativeOutput=native_path,crossLearning=False,trainingContamination='full training inventory unknown; dates after pinned weight publication separately identifiable')
