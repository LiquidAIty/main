# Entity: Trading
# Relationship: Trains intraday specialists and issues opening, half-hour midday and hourly context forecasts from completed market observations.
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from statistics import fmean

import numpy as np

from app.python_models.forecast_estimators import one_tick_direction
from app.python_models.forecast_neural import PRETRAINED_MODELS
from counttrader_adaptive import saved_overnight
from counttrader_study import load


ANNUAL = Path(__file__).resolve().parents[1]
EVIDENCE = ANNUAL.parents[0] / 'CountTrader-ORB-20261210'
OUTPUT = ANNUAL / 'counttrader' / 'intraday-models'
TRAIN_SESSIONS = 201
SEED = 443


def read_market(symbol):
    scope = json.loads((ANNUAL/'scope.json').read_text(encoding='utf8'))
    saved = load(EVIDENCE/f'{symbol}-evidence.json.gz')['days']
    premarket = saved_overnight(symbol)
    sessions = scope['scoredSessions']
    if not all(day in saved and day in premarket for day in sessions):
        raise ValueError(f'{symbol} has incomplete annual opening inputs')
    return {day: (premarket[day], saved[day]['bars']) for day in sessions}, sessions[:TRAIN_SESSIONS], sessions[TRAIN_SESSIONS:]


def save_output(folder, name, output):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder/name
    pending = target.with_suffix('.partial')
    pending.write_text(json.dumps(output, allow_nan=False,separators=(',',':')),encoding='utf8')
    pending.replace(target)


def classify(values):
    classes, counts = np.unique(values,return_counts=True)
    best = classes[counts == counts.max()]
    return int(best[0]) if len(best)==1 else 0


def accuracy(rows, field='correct'):
    return dict(calls=len(rows),correct=sum(bool(row[field]) for row in rows),
                accuracy=sum(bool(row[field]) for row in rows)/len(rows) if rows else None)


def direction_windows(days, first30=False, morning70=False, continuation=False):
    result = defaultdict(dict)
    for day,(premarket,bars) in days.items():
        opening = 14 if morning70 else 6 if first30 else None
        slots = range(opening) if opening else range(0,len(bars)-5,6)
        if continuation:
            slots = range(12, min(72,len(bars)-11), 12)
        for index in slots:
            completed = [*premarket,*bars[:index]][-37:]
            if len(completed)<13:
                continue
            prices = np.array([bar['close'] for bar in completed])
            returns = np.diff(np.log(prices))*10000
            origin = float(prices[-1])
            features = [*returns[-6:], returns[-12:].mean(),returns[-12:].std(),
                        np.log(origin/completed[-7]['open'])*10000,
                        np.log1p(sum(bar['volume'] for bar in completed[-6:]))]
            future = bars[index:opening] if opening else bars[index:index+(12 if continuation else 6)]
            result[index][day] = dict(features=features,returns=returns,
                timestamp=bars[index]['timestamp'],target=future[-1]['availableAfter'],origin=origin,
                actual=one_tick_direction(origin,future[-1]['close']),steps=len(future))
    return result


def train_directions(symbol, days, training, held_out, folder, first30=False, morning70=False, continuation=False):
    from hmmlearn.hmm import GaussianHMM
    from sklearn.naive_bayes import GaussianNB
    from sklearn.neural_network import MLPClassifier
    from sklearn.preprocessing import StandardScaler

    # Each training session is a separate sequence, so the HMM never treats an overnight gap as one five-minute step.
    sequences = [np.diff(np.log([row['close'] for row in days[day][1]]))*100 for day in training]
    hmm = GaussianHMM(n_components=2,covariance_type='diag',min_covar=1e-5,n_iter=100,random_state=SEED)
    hmm.fit(np.concatenate(sequences)[:,None],[len(seq) for seq in sequences])
    models = ('HMM','MLP','GaussianNB','Historical analogue')
    results = {}
    for index, samples in direction_windows(days,first30,morning70,continuation).items():
        train = [samples[day] for day in training if day in samples]
        if len(train)<64:
            continue
        y = np.array([row['actual'] for row in train])
        scale = StandardScaler()
        X = scale.fit_transform([row['features'] for row in train])
        gnb = GaussianNB().fit(X,y)
        mlp = MLPClassifier(hidden_layer_sizes=(32,16),alpha=.01,batch_size=64,
                            max_iter=100,random_state=SEED).fit(X,y)
        rows = []
        for day in held_out:
            if day not in samples:
                continue
            row = samples[day]
            query = scale.transform([row['features']])
            state = hmm.predict_proba(row['returns'][:,None]/100)[-1]
            expected = 0.
            for _ in range(row['steps']):
                state = state@hmm.transmat_
                expected += float(state@hmm.means_[:,0]/100)
            trend = one_tick_direction(row['origin'],row['origin']*np.exp(expected))
            similar = np.argsort(np.sum((X-query[0])**2,axis=1),kind='stable')[:20]
            signals = dict(zip(models,(trend,int(mlp.predict(query)[0]),int(gnb.predict(query)[0]),classify(y[similar])),strict=True))
            rows.append(dict(day=day,timestamp=row['timestamp'],target=row['target'],origin=row['origin'],actual=row['actual'],
                signals=signals))
        results[str(index)] = dict(readings=rows,score={name:accuracy([{'correct':r['signals'][name]==r['actual']}
                                      for r in rows]) for name in models})
    artifact = dict(symbol=symbol,training=[training[0],training[-1]],heldOut=held_out,granularity='5Min',
                    method=('hourly checkpoints from 10:30, next full hour, one-cent neutral' if continuation else
                            'fixed per-slot models, 10:40 target, one-cent neutral' if morning70 else
                            'fixed per-slot models, 10:00 target, one-cent neutral' if first30 else
                            'fixed per-slot models, next-half-hour target, one-cent neutral'),slots=results)
    save_output(folder,'continuation-direction.json' if continuation else 'morning70-direction.json' if morning70 else 'opening-direction.json' if first30 else
                'granular-direction.json',artifact)
    totals = {name:accuracy([{'correct':r['signals'][name]==r['actual']}
              for slot in results.values() for r in slot['readings']]) for name in models}
    print(symbol,'directional',len(results),'slots',json.dumps(totals),flush=True)


def opening_examples(days, orientation, bar_minutes, first30=False, morning70=False):
    import torch

    examples = {}
    for day,(premarket,bars) in days.items():
        known = premarket if first30 or morning70 else [*premarket,*bars[:6]]
        if not known:
            continue
        reference = known[-1]['close']
        close_steps = bars[:14] if morning70 else bars[:6] if first30 else bars[6:18]
        if len(close_steps)!=(14 if morning70 else 6 if first30 else 12):
            continue
        if bar_minutes==30:
            slots = np.full(12,np.nan,dtype=np.float32)
            from counttrader_adaptive import NY
            for row in premarket:
                local = datetime.fromisoformat(row['timestamp']).astimezone(NY)
                slot = (local.hour*60+local.minute-240)//30
                if 0<=slot<11:
                    slots[slot] = row['close']
            slots[-1] = reference
            context = slots
            future = close_steps[5::6]
        elif bar_minutes==10:
            aligned = ten_minute_candles(known)
            context = np.array([row['close'] for row in aligned[-27:]],dtype=np.float32)
            if len(context)<27:
                context = np.pad(context,(27-len(context),0),constant_values=np.nan)
            future = close_steps[1::2]
        else:
            context = np.array([row['close'] for row in known[-54:]],dtype=np.float32)
            if len(context)<54:
                context = np.pad(context,(54-len(context),0),constant_values=np.nan)
            future = close_steps
        target = np.maximum(0,orientation*np.log(np.array([row['close'] for row in future])/reference)*10000)
        cutoff = bars[0]['timestamp'] if first30 or morning70 else known[-1]['availableAfter']
        examples[day] = (torch.tensor(orientation*np.log(context/reference)*10000),
            torch.tensor(target,dtype=torch.float32),reference,cutoff,[row['availableAfter'] for row in future])
    return examples


def train_specialist(kind, symbol, days, training, held_out, folder, bar_minutes=5, first30=False, morning70=False):
    import torch
    from chronos import Chronos2Pipeline, ChronosBoltPipeline

    torch.manual_seed(SEED)
    ref, revision = PRETRAINED_MODELS[kind]
    orientation = 1 if kind=='bolt' else -1
    constructor = ChronosBoltPipeline if kind=='bolt' else Chronos2Pipeline
    pipeline = constructor.from_pretrained(ref, revision=revision,device_map='cpu',dtype=torch.float32,
                                           use_safetensors=True,local_files_only=True)
    model = pipeline.model.eval()
    head = model.output_patch_embedding
    initial = {name: value.detach().clone() for name,value in head.state_dict().items()}
    model.requires_grad_(False)
    head.requires_grad_(True)
    if first30 and bar_minutes!=5:
        raise ValueError('First-30-minute paths use actual five-minute candles')
    if morning70 and bar_minutes!=10:
        raise ValueError('The 70-minute experiment uses native completed 10-minute candles')
    examples = opening_examples(days,orientation,bar_minutes,first30,morning70)
    horizon = (70 if morning70 else 30 if first30 else 60)//bar_minutes
    artifact = f'{kind}-morning70' if morning70 else f'{kind}-first30' if first30 else kind if bar_minutes==5 else f'{kind}-30min'
    optimizer = torch.optim.AdamW(head.parameters(),lr=2e-5)
    rng = np.random.default_rng(SEED)
    rows = [examples[day] for day in training if day in examples]
    quantiles = [float(value) for value in model.quantiles]
    median_index = min(range(len(quantiles)),key=lambda i:abs(quantiles[i]-.5))

    def run(x,y=None):
        if kind=='bolt':
            return model(context=x,target=y)
        patch = model.chronos_config.output_patch_size
        return model(context=x,future_target=y,num_output_patches=(horizon+patch-1)//patch)

    def predictions():
        readings = {}
        with torch.no_grad():
            for offset in range(0,len(held_out),8):
                dates = [day for day in held_out[offset:offset+8] if day in examples]
                if not dates:
                    continue
                x = torch.stack([examples[day][0] for day in dates])
                paths = run(x).quantile_preds[:,median_index,:horizon].clamp(min=0)
                for day,points in zip(dates,paths.tolist(),strict=True):
                    _, realized, reference, cutoff, targets = examples[day]
                    trigger = 10000 * np.log1p(.01/reference)
                    actual = float(realized[-1])>trigger
                    readings[day] = dict(cutoff=cutoff,origin=reference,side=orientation,targets=targets,
                        pricePath=(reference*np.exp(orientation*np.asarray(points)/10000)).tolist(),
                        predictedBps=points[-1],actualBps=float(realized[-1]),correct=bool((points[-1]>trigger)==actual))
        return readings

    zero_shot = predictions()
    losses = []
    folder.mkdir(parents=True,exist_ok=True)
    checkpoint = folder/f'{artifact}-opening-head.pt'
    recovered = checkpoint.is_file()
    if recovered:
        head.load_state_dict(torch.load(checkpoint,map_location='cpu',weights_only=True))
    else:
        for _ in range(24):
            batch = [rows[index] for index in rng.choice(len(rows),size=8,replace=False)]
            x,y = (torch.stack([item[i] for item in batch]) for i in (0,1))
            optimizer.zero_grad()
            loss = run(x,y).loss
            if not torch.isfinite(loss):
                raise ValueError(f'{symbol} {kind} nonfinite training loss')
            loss.backward()
            torch.nn.utils.clip_grad_norm_(head.parameters(),1.0)
            optimizer.step()
            losses.append(float(loss.detach()))
        torch.save(head.state_dict(),checkpoint)
    if not any(not torch.equal(before,head.state_dict()[name]) for name,before in initial.items()):
        raise RuntimeError(f'{kind} output head did not update')
    scored = predictions()
    output = dict(symbol=symbol,model=ref,revision=revision,side=orientation,cutoff='09:30 ET' if first30 or morning70 else '10:00 ET',
        description=f'Head-only fine-tuning on one-sided {horizon*bar_minutes}-minute paths at {bar_minutes}-minute intervals',
        training=[training[0],training[-1]],
        trainingLoss=losses,checkpointRecovered=recovered,heldOut=held_out,checkpointSha256=sha256(checkpoint.read_bytes()).hexdigest(),
        zeroShot=accuracy(list(zero_shot.values())),fineTuned=accuracy(list(scored.values())),readings=scored)
    save_output(folder,f'{artifact}-opening.json',output)
    print(symbol,artifact,json.dumps({k:output[k] for k in ('side','zeroShot','fineTuned')}),flush=True)


def hourly_candles(bars):
    fields = ('open','high','low','close','volume')
    for index in range(0,len(bars)-11,12):
        span = bars[index:index+12]
        yield dict(zip(fields,(span[0]['open'],max(row['high'] for row in span),min(row['low'] for row in span),
                               span[-1]['close'],sum(row['volume'] for row in span)),strict=True),
                   timestamp=span[0]['timestamp'],availableAfter=span[-1]['availableAfter'])


def ten_minute_candles(bars):
    by_time = {datetime.fromisoformat(row['timestamp']):row for row in bars}
    result = []
    for at,first in sorted(by_time.items()):
        if at.minute % 10:
            continue
        last = by_time.get(at+timedelta(minutes=5))
        if last is not None:
            result.append(dict(timestamp=first['timestamp'],availableAfter=last['availableAfter'],
                open=first['open'],high=max(first['high'],last['high']),low=min(first['low'],last['low']),
                close=last['close'],volume=first['volume']+last['volume']))
    return result


def native_kronos_candles(predictor, history, target_times, minutes):
    import pandas as pd
    import torch

    fields = ['open','high','low','close','volume']
    context_times = pd.Series(pd.to_datetime([bar['timestamp'] for bar in history],utc=True))
    observed = pd.DataFrame(history)[fields]
    torch.manual_seed(SEED)
    source = predictor.predict_batch([observed]*3,[context_times]*3,[target_times]*3,
        pred_len=len(target_times),sample_count=1,T=1.,top_p=.9,top_k=0,verbose=False)
    values = np.asarray([path[fields].to_numpy() for path in source])
    candles = []
    for index,target in enumerate(target_times):
        sample = values[:,index,:]
        valid = sample[np.isfinite(sample).all(axis=1) & (sample[:,:4]>0).all(axis=1)
            & (sample[:,1]>=sample[:,:4].max(axis=1)) & (sample[:,2]<=sample[:,:4].min(axis=1))
            & (sample[:,4]>=0)]
        if len(valid):
            candles.append(dict(timestamp=target.isoformat(),availableAfter=(target+pd.Timedelta(minutes=minutes)).isoformat(),
                **dict(zip(fields,valid.mean(axis=0).tolist(),strict=True)),validSamples=len(valid)))
    return candles


def run_hourly_kronos(symbol, days, held_out, folder, post_open=False):
    import pandas as pd
    from app.python_models.trading_forecast import _MODELS, _kronos_predictor

    predictor = _kronos_predictor('mini')
    complete = {day:list(hourly_candles(bars)) for day,(_,bars) in days.items()}
    evidence = {}
    for day in ('2026-09-28','2026-09-29','2026-09-30','2026-10-01','2026-10-02'):
        if day not in held_out:
            raise ValueError(f'{day} is outside the held-out Chronos comparison')
        historical = [bar for date,bars in complete.items() if date<day for bar in bars]
        if post_open:
            premarket, regular = days[day]
            from counttrader_adaptive import NY
            last_half = [bar for bar in premarket if datetime.fromisoformat(bar['timestamp']).astimezone(NY).hour==9]
            if len(last_half)!=6:
                continue
            historical += list(hourly_candles([*last_half,*regular[:6]]))
            actual = list(hourly_candles(regular[6:]))[:5]
        else:
            actual = complete[day][:6]
        history = historical[-48:]
        horizon = 5 if post_open else 6
        if len(history)!=48 or len(actual)!=horizon:
            continue
        origin = actual[0]['timestamp']
        target_times = pd.Series(pd.date_range(pd.Timestamp(origin),periods=horizon,freq='1h'))
        candles = native_kronos_candles(predictor,history,target_times,60)
        evidence[day] = dict(cutoff=origin,forecasts=candles,actual=actual)
        print(symbol,day,'native hourly Kronos candles',len(candles),flush=True)
    save_output(folder,'kronos-hourly-10am.json' if post_open else 'kronos-hourly.json',
        dict(symbol=symbol,model=_MODELS['mini'][0],revision=_MODELS['mini'][1],
             timeframe='1Hour',horizon=5 if post_open else 6,samples=3,readings=evidence))


def run_opening_kronos(symbol, days, held_out, folder):
    import pandas as pd
    from app.python_models.trading_forecast import _MODELS, _kronos_predictor

    model = _kronos_predictor('mini')
    dates = list(days)
    readings = {}
    errors = defaultdict(list)
    for day in ('2026-09-28','2026-09-29','2026-09-30','2026-10-01','2026-10-02'):
        if day not in held_out:
            raise ValueError(f'{day} is outside the held-out opening comparison')
        premarket, actual_day = days[day]
        prior = days[dates[dates.index(day)-1]][1]
        actual = actual_day[:6]
        cutoff = actual[0]['timestamp']
        target = pd.Series(pd.to_datetime([bar['timestamp'] for bar in actual],utc=True))
        reading = dict(cutoff=cutoff,actual=actual)
        for label, known in (('priorOnly',prior),('premarket',[*prior,*premarket])):
            candles = native_kronos_candles(model,known[-48:],target,5)
            reading[label] = dict(forecasts=candles)
            outcomes = {int(pd.Timestamp(bar['timestamp']).timestamp()):bar['close'] for bar in actual}
            errors[label].extend(abs(row['close']-outcomes[int(pd.Timestamp(row['timestamp']).timestamp())])
                                 for row in candles)
        readings[day] = reading
        print(symbol,day,'opening Kronos',len(reading['priorOnly']['forecasts']),len(reading['premarket']['forecasts']),flush=True)
    score = {kind:dict(candles=len(values),closeMAE=float(np.mean(values)) if values else None)
             for kind,values in errors.items()}
    save_output(folder,'kronos-opening-5min.json',dict(symbol=symbol,model=_MODELS['mini'][0],revision=_MODELS['mini'][1],
        timeframe='5Min',horizon=6,samples=3,score=score,readings=readings))
    print(symbol,'opening Kronos',json.dumps(score),flush=True)


def half_hour_candles(bars):
    for index in range(0,len(bars)-5,6):
        group=bars[index:index+6]
        first=datetime.fromisoformat(group[0]['timestamp'])
        if any(datetime.fromisoformat(b['timestamp'])!=first+timedelta(minutes=5*i) or
               datetime.fromisoformat(b['availableAfter'])!=first+timedelta(minutes=5*(i+1)) for i,b in enumerate(group)):
            continue
        yield dict(timestamp=group[0]['timestamp'],availableAfter=group[-1]['availableAfter'],open=group[0]['open'],
                   high=max(b['high'] for b in group),low=min(b['low'] for b in group),close=group[-1]['close'],
                   volume=sum(b['volume'] for b in group))


def run_lifecycle_paths(symbol, days, sessions, folder, *, midday_only=False):
    """Issue distinct opening, half-hour trading, and hourly context paths from completed observations."""
    import pandas as pd
    from app.python_models.trading_forecast import _MODELS, _kronos_predictor

    model = _kronos_predictor('mini')
    dates = sorted(days)
    products=[('midday-1030',30,6)] if midday_only else [('opening-hour',5,12),('midday-1030',30,6),('continuation-1030',60,5)]
    for name, minutes, horizon in products:
        target = folder/f'kronos-{name}.json'
        packet = dict(symbol=symbol, model=_MODELS['mini'][0], revision=_MODELS['mini'][1],
                      timeframe={5:'5Min',30:'30Min',60:'1Hour'}[minutes], horizon=horizon, samples=3, seed=SEED)
        readings = {}
        if target.exists():
            prior = json.loads(target.read_text(encoding='utf8'))
            if any(prior.get(key)!=value for key,value in packet.items()):
                raise ValueError('Different saved model settings for '+target.name)
            readings = prior['readings']
        for day in sessions:
            if day in readings:
                continue
            premarket, regular = days[day]
            if len(regular)<12 or not dates.index(day):
                continue
            if minutes == 5:
                history = [*days[dates[dates.index(day)-1]][1], *premarket][-48:]
                actual = regular[:12]
            elif minutes == 30:
                history=[c for d in dates if d<day for c in half_hour_candles(days[d][1])][-46:]
                history.extend(half_hour_candles(regular[:12]))
                actual=list(half_hour_candles(regular[12:]))[:horizon]
            else:
                history = [bar for d in dates if d<day for bar in hourly_candles(days[d][1])][-47:]
                history.extend(hourly_candles(regular[:12]))
                actual = list(hourly_candles(regular[12:]))[:horizon]
            if not actual or len(history)!=48:
                continue
            cutoff = pd.Timestamp(actual[0]['timestamp'])
            if max(pd.Timestamp(row['availableAfter']) for row in history)>cutoff:
                raise ValueError('Future context at '+day)
            if minutes==30:
                from app.python_models.trading_forecast import _bar_windows
                targets=[stamp for stamp,_ in _bar_windows(cutoff,cutoff,'30Min') if cutoff<=stamp<cutoff+pd.Timedelta(hours=3)]
                target_times=pd.Series(targets)
            else:
                target_times = pd.Series(pd.date_range(cutoff,periods=len(actual),freq=f'{minutes}min'))
            if any(pd.Timestamp(row['timestamp'])!=target for row,target in zip(actual,target_times[:len(actual)],strict=True)):
                raise ValueError('Non-contiguous market observations on '+day)
            forecasts = native_kronos_candles(model,history,target_times,minutes)
            if minutes==30 and len(forecasts)!=len(target_times):
                raise ValueError(f'{symbol} {day}: the single midday issuance produced {len(forecasts)} valid candles of {len(target_times)} scheduled')
            readings[day] = dict(cutoff=cutoff.isoformat(),contextEnd=history[-1]['availableAfter'],
                                 actual=actual,forecasts=forecasts,expected=len(target_times))
            save_output(folder,target.name,dict(packet,readings=readings))
            print(symbol,day,name,len(forecasts),'of',len(actual),flush=True)


def run_morning_kronos(symbol, days, held_out, folder):
    import pandas as pd
    from app.python_models.trading_forecast import _MODELS, _kronos_predictor

    model = _kronos_predictor('mini')
    dates = list(days)
    readings = {}
    for day in ('2026-09-28','2026-09-29','2026-09-30','2026-10-01','2026-10-02'):
        if day not in held_out:
            raise ValueError(f'{day} is outside the held-out opening comparison')
        premarket, actual_day = days[day]
        prior = days[dates[dates.index(day)-1]][1]
        history = ten_minute_candles([*prior,*premarket])[-48:]
        actual = ten_minute_candles(actual_day[:14])
        if len(history)!=48 or len(actual)!=7:
            continue
        target = pd.Series(pd.to_datetime([bar['timestamp'] for bar in actual],utc=True))
        forecast = native_kronos_candles(model,history,target,10)
        readings[day] = dict(cutoff=actual[0]['timestamp'],actual=actual,premarket=dict(forecasts=forecast))
        print(symbol,day,'10-minute Kronos opening candles',len(forecast),flush=True)
    save_output(folder,'kronos-morning70.json',dict(symbol=symbol,model=_MODELS['mini'][0],revision=_MODELS['mini'][1],
        timeframe='10Min',horizon=7,samples=3,readings=readings))


def compare_opening_confirmation(symbol, held_out, folder, bar_minutes=5):
    suffix = '' if bar_minutes==5 else '-30min'
    outcomes = {kind:json.loads((folder/f'{kind}{suffix}-opening.json').read_text(encoding='utf8'))['readings']
                for kind in ('bolt','chronos2')}
    archive = ANNUAL.parents[1]/'reports/spreadsheets/adaptive-counttrader-parametric-2026-12-10'
    with (archive/'unified-opening-direction-cross-checks.csv').open(encoding='utf-8-sig',newline='') as stream:
        observed = {row['session']:row for row in csv.DictReader(stream)
                    if row['ticker']==symbol and row['checkpoint']=='30m from open'}
    records = []
    for day in held_out:
        if day not in observed or not all(day in model for model in outcomes.values()):
            continue
        up, down = outcomes['bolt'][day], outcomes['chronos2'][day]
        if datetime.fromisoformat(observed[day]['time'])!=datetime.fromisoformat(up['cutoff']):
            continue
        threshold = float(10000*np.log1p(.01/up['origin']))
        records.append(dict(day=day,market=int(observed[day]['marketDirection']),actual=(
            1 if up['actualBps']>threshold else -1 if down['actualBps']>threshold else 0),
            bolt=up['predictedBps']>threshold,chronos2=down['predictedBps']>threshold))
    half = len(records)//2
    calibration, test = records[:half], records[half:]
    if not calibration or not test:
        raise ValueError('No matched chronological opening comparison')
    weights = {kind:max(0.,2*accuracy([{'correct':row[kind]==(row['actual']==side)}
                          for row in calibration])['accuracy']-1)
               for kind,side in (('bolt',1),('chronos2',-1))}
    for row in test:
        score = weights['bolt']*row['bolt']-weights['chronos2']*row['chronos2']
        row['confirmation'] = int(score>0)-int(score<0)
        row['confirmed'] = bool(row['market'] and row['market']==row['confirmation'])
    baseline = accuracy([{'correct':row['market']==row['actual']} for row in test if row['market']])
    confirmed = accuracy([{'correct':row['market']==row['actual']} for row in test if row['confirmed']])
    save_output(folder,f'opening-confirmation{suffix}.json',dict(symbol=symbol,weights=weights,
        calibration=[calibration[0]['day'],calibration[-1]['day']],baseline=baseline,confirmed=confirmed,readings=test))
    print(symbol,'opening confirmation',json.dumps(dict(weights=weights,baseline=baseline,confirmed=confirmed)),flush=True)


def test_first30_convergence(symbol, days, held_out, folder):
    from sklearn.ensemble import GradientBoostingClassifier
    from counttrader_adaptive import RESEARCH, five_minute_events
    if str(RESEARCH) not in sys.path:
        sys.path.insert(0,str(RESEARCH))
    from study_inputs import NATIVE

    side_paths = {kind:json.loads((folder/f'{kind}-first30-opening.json').read_text(encoding='utf8'))['readings']
                  for kind in ('bolt','chronos2')}
    count_days = load(EVIDENCE/f'{symbol}-evidence.json.gz')['days']
    observed = five_minute_events(symbol,{day:count_days[day] for day in days})
    evidence = defaultdict(dict)
    source = ANNUAL.parents[1]/'reports/spreadsheets/adaptive-counttrader-parametric-2026-12-10'
    with (source/'unified-opening-running-vote-events.csv').open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            day = row['session']
            if row['ticker']!=symbol or day not in held_out or row['source'] not in NATIVE:
                continue
            at = datetime.fromisoformat(row['time']).timestamp()
            cutoff = datetime.fromisoformat(days[day][1][5]['availableAfter']).timestamp()
            if at<=cutoff:
                evidence[day][row['source']] = int(row['vote'])
    samples = []
    def sign(value):
        return int(value>0)-int(value<0)

    def measured(row,bar):
        anchor = row['eventVwap']
        return [row['macdDirection'],row['trendDirection'] or 0,sign(bar['close']-anchor['value']) if anchor else 0]

    for day in held_out:
        if any(day not in readings for readings in side_paths.values()):
            continue
        bars = days[day][1]
        cutoff = int(datetime.fromisoformat(bars[5]['availableAfter']).timestamp())
        prior = int(datetime.fromisoformat(bars[4]['availableAfter']).timestamp())
        final = observed[day][cutoff]
        votes = measured(final,bars[5])
        previous_votes = measured(observed[day][prior],bars[4])
        up = side_paths['bolt'][day]['predictedBps']
        down = side_paths['chronos2'][day]['predictedBps']
        side = sign(up-down)
        if not side:
            continue
        native = [evidence[day].get(name,0) for name in NATIVE]
        count = count_days[day]['count'] or 0.
        entry, mark = bars[6]['open'],bars[17]['close']
        result = (side*(mark-entry)-.0005*(entry+mark))*10000/entry
        agreement, previous_agreement = votes.count(side),previous_votes.count(side)
        samples.append(dict(day=day,cutoff=bars[5]['availableAfter'],side=side,entry=entry,mark=mark,resultBps=result,
            context=[*native,*votes,*previous_votes,sign(count),side,sign(final['momentumDirection']),int(final['eventVwap'] is not None)],
            conditions=dict(forecastOnly=True,fastSlow=side==votes[0],emaWilder=side==votes[1],anchoredVWAP=side==votes[2],
                twoOfThree=agreement>=2,allThree=agreement==3,persistent=agreement>=2 and previous_agreement>=2,
                savedCountAndMeasured=side*count>0 and side*sum(native)>0 and agreement>=2)))
    half = len(samples)//2
    train, test = samples[:half],samples[half:]
    if not train or not test:
        raise ValueError('No chronological first-30-minute convergence split')
    labels = [row['resultBps']>0 for row in train]
    if len(set(labels))>1:
        model = GradientBoostingClassifier(max_depth=2,min_samples_leaf=4,n_estimators=20,random_state=SEED)
        model.fit([row['context'] for row in train],labels)
        for row,estimate in zip(test,model.predict_proba([row['context'] for row in test])[:,1],strict=True):
            row['conditions']['boostedEvidence'] = bool(estimate>=.5 and row['conditions']['savedCountAndMeasured'])
    summary = {}
    for method in test[0]['conditions']:
        accepted = [row['resultBps'] for row in test if row['conditions'][method]]
        summary[method]=dict(entries=len(accepted),positive=sum(value>0 for value in accepted),
            netBps=sum(accepted),lossBps=-sum(value for value in accepted if value<0))
    save_output(folder,'first30-convergence.json',dict(symbol=symbol,train=[train[0]['day'],train[-1]['day']],
        heldOut=[test[0]['day'],test[-1]['day']],decision='10:00 ET',mark='11:00 ET',feeBpsPerSide=5,
        kind='matched observed quote comparison',summary=summary,readings=test))
    print(symbol,'first-30 convergence',json.dumps(summary),flush=True)


def test_scalp_reversals(symbol, days, training, held_out, folder):
    from catboost import CatBoostClassifier
    from sklearn.ensemble import ExtraTreesClassifier,RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from app.python_models.native_intraday_rules import intraday_research_signals
    from counttrader_adaptive import five_minute_events

    saved = load(EVIDENCE/f'{symbol}-evidence.json.gz')['days']
    evidence = five_minute_events(symbol,{day:saved[day] for day in days})
    examples = {}
    for day,(_,bars) in days.items():
        for i in range(6,12):
            completed = bars[:i]
            cutoff = int(datetime.fromisoformat(completed[-1]['availableAfter']).timestamp())
            price = completed[-1]['close']
            movements = np.diff(np.log([bar['close'] for bar in completed]))*10000
            state = evidence[day][cutoff]
            avwap = state['eventVwap']
            measures = [*movements[-3:], float(np.std(movements)),i,
                (completed[-1]['volume']-fmean(bar['volume'] for bar in completed[:-1]))/
                    max(1.,fmean(bar['volume'] for bar in completed[:-1])),
                10000*(max(bar['high'] for bar in completed)-price)/price,
                state['macdDirection'],state['trendDirection'] or 0,state['momentumDirection'],
                int(avwap is not None),10000*(price-avwap['value'])/price if avwap else 0.]
            adverse = False
            for row in bars[i:min(i+3,12)]:
                move = (row['close']/price-1)*10000
                if abs(move)>=10:
                    adverse = move<0
                    break
            examples[day,i] = (measures,adverse)
    fitting = [example for (day,_),example in examples.items() if day in training]
    scale = StandardScaler()
    X = scale.fit_transform([row[0] for row in fitting])
    Y = [row[1] for row in fitting]
    classifiers = {
        'CatBoost':CatBoostClassifier(iterations=70,depth=3,thread_count=1,verbose=False,allow_writing_files=False,random_seed=SEED),
        'Extra Trees':ExtraTreesClassifier(n_estimators=80,max_depth=4,min_samples_leaf=10,random_state=SEED),
        'Random Forest':RandomForestClassifier(n_estimators=80,max_depth=4,min_samples_leaf=10,random_state=SEED),
        'Logistic Regression':LogisticRegression(random_state=SEED),
    }
    tested = [(key,row) for key,row in examples.items() if key[0] in held_out]
    query = scale.transform([row[0] for _,row in tested])
    probabilities = {name:dict(zip((key for key,_ in tested),candidate.fit(X,Y).predict_proba(query)[:,1].tolist(),strict=True))
                     for name,candidate in classifiers.items()}
    accuracy_rows = {}
    for name,scores in probabilities.items():
        expected = {key for key,(_,label) in tested if label}
        flagged = {key for key,value in scores.items() if value>=.5}
        hits = len(flagged & expected)
        accuracy_rows[name] = dict(positive=len(expected),flagged=len(flagged),truePositive=hits,
                                      precision=hits/len(flagged) if flagged else None,recall=hits/len(expected) if expected else None)
    daily = json.loads((ANNUAL/'market'/f'{symbol}-daily.json').read_text(encoding='utf8'))['rows']
    scalp = 'scalp_orb_vwap_retest'
    outcomes = []
    for day,bars,times,entries,targets,_ in intraday_research_signals(
            saved,daily,held_out[0],held_out[-1],include_scalpers=True):
        if scalp not in entries:
            continue
        start,order = entries[scalp][0]
        index = times.index(start)
        entry = bars[index]['open']
        if not 0<order['stop']<entry<order['target']:
            continue
        def simulate(scores):
            for j in range(index,13):
                row = bars[j]
                if row['open']<=order['stop']:
                    return j,row['open'],'stop-gap'
                if targets.get(times[j],{}).get(scalp)==0:
                    return j,row['open'],'time'
                if scores.get((day,j),0)>=.5 and row['open']-entry>.0005*(entry+row['open']):
                    return j,row['open'],'reversal-harvest'
                if row['low']<=order['stop']:
                    return j,order['stop'],'stop'
                if row['high']>=order['target']:
                    return j,max(row['open'],order['target']),'target'
            raise RuntimeError('The scalp baseline has no first-hour exit')
        cases = {}
        for name,scores in [('Preset',{}),*probabilities.items()]:
            j,price,reason = simulate(scores)
            cases[name] = dict(exit=times[j].isoformat(),reason=reason,
                netBps=(price-entry-.0005*(price+entry))*10000/entry)
        outcomes.append(dict(day=day,entry=start.isoformat(),cases=cases))
    economics = {name:dict(trades=len(outcomes),
                    netBps=sum(row['cases'][name]['netBps'] for row in outcomes),
                    grossLossBps=-sum(min(0.,row['cases'][name]['netBps']) for row in outcomes),
                    reversalExits=sum(row['cases'][name]['reason']=='reversal-harvest' for row in outcomes))
                 for name in ['Preset',*probabilities]}
    save_output(folder,'scalp-reversal.json',dict(symbol=symbol,training=[training[0],training[-1]],heldOut=held_out,
        estimation='completed five-minute observations, adverse 10 bp close before favorable continuation',
        decisionComparison='quote-path simulation. Exits are triggered on prior completed evidence. First-hour deadline.',
        classification=accuracy_rows,economics=economics,trades=outcomes))
    print(symbol,'scalp reversal',json.dumps(economics),flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('method',choices=['direction','bolt','chronos2','kronos','kronos-opening','confirmation','convergence','scalp-reversal','lifecycle','midday'])
    parser.add_argument('--first')
    parser.add_argument('--last')
    parser.add_argument('symbols',nargs='+',choices=['SPY','GLD','USO'])
    parser.add_argument('--bar-minutes',type=int,choices=[5,10,30],default=5)
    parser.add_argument('--post-open',action='store_true')
    parser.add_argument('--first30',action='store_true')
    parser.add_argument('--morning70',action='store_true')
    args = parser.parse_args()
    if args.method not in ('direction','confirmation','convergence','scalp-reversal'):
        import torch
        torch.set_num_threads(2)
    for symbol in args.symbols:
        if args.method=='midday':
            if not args.first or not args.last or args.first>args.last:
                raise ValueError('Choose a bounded period for the midday issuance')
            regular=load(EVIDENCE/f'{symbol}-evidence.json.gz')['days']
            days={day:([],info['bars']) for day,info in regular.items()}
            run_lifecycle_paths(symbol,days,[d for d in sorted(days) if args.first<=d<=args.last],OUTPUT/symbol,midday_only=True)
            continue
        days, training, held_out = read_market(symbol)
        output = OUTPUT/symbol
        print(symbol,args.method,len(training),'training sessions,',len(held_out),'held out',flush=True)
        if args.method=='lifecycle':
            if not args.first or not args.last or not training[-1]<args.first<=args.last<=held_out[-1]:
                raise ValueError('Choose a bounded held-out period for the lifecycle replay.')
            sessions=[day for day in held_out if args.first<=day<=args.last]
            run_lifecycle_paths(symbol,days,sessions,output)
            train_directions(symbol,days,training,held_out,output,continuation=True)
        elif args.method=='direction':
            train_directions(symbol,days,training,held_out,output,args.first30,args.morning70)
        elif args.method=='kronos':
            run_hourly_kronos(symbol,days,held_out,output,args.post_open)
        elif args.method=='kronos-opening':
            if args.morning70:
                run_morning_kronos(symbol,days,held_out,output)
            else:
                run_opening_kronos(symbol,days,held_out,output)
        elif args.method=='confirmation':
            compare_opening_confirmation(symbol,held_out,output,args.bar_minutes)
        elif args.method=='convergence':
            test_first30_convergence(symbol,days,held_out,output)
        elif args.method=='scalp-reversal':
            test_scalp_reversals(symbol,days,training,held_out,output)
        else:
            train_specialist(args.method,symbol,days,training,held_out,output,args.bar_minutes,args.first30,args.morning70)
