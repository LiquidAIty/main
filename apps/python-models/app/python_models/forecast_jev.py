# Entity: Trading
# Relationship: Defines and submits versioned Jev market questions and labels their subsequent outcomes using completed market observations.

from math import exp, isfinite, log
import json
import os
import httpx
from app.python_models.knowgraph_jev import JEV_ENDPOINT, JEV_MODEL, JEV_PROVIDER_TIMEOUT_SECONDS
from app.python_models.jev_validation import validate_rounded_choice_winner, validate_rounded_probability_distribution


QUESTION_RECIPES = {
    'continuation': ('CONTINUE', 'REVERSE', 'NEITHER'),
    'barrier': ('LOWER_FIRST', 'UPPER_FIRST', 'NEITHER'),
    'relative': ('UNDERPERFORM', 'NEITHER', 'OUTPERFORM'),
}
TREND_LOOKBACK = 12
TREND_BAND = .005
RELATIVE_BAND = .002
BAR_FIELDS = ('timestamp', 'availableAfter', 'open', 'high', 'low', 'close', 'volume')
DIRECTION_LLM = 'openai/gpt-6-luna'


def direction_sequence(model, horizon, rows):
    """Send anonymous, completed OHLC ratios only. Each question describes one future bar."""
    history = rows[-65:]
    origin = history[-1]['close']
    state = dict(completedBars=[[round(row[key]/origin,6) for key in ('open','high','low','close')]
                                for row in history], horizon=horizon)
    instruction = ('Forecast each future bar close relative to its immediately preceding close. '
                   'For bar 1, the preceding close is the last supplied close. Use the supplied data only.')
    if model==JEV_MODEL:
        classes={'down':'Future close is lower than its preceding close.',
                 'flat':'Future close is unchanged from its preceding close.',
                 'up':'Future close is higher than its preceding close.'}
        keys=[f'bar_{i}' for i in range(1,horizon+1)]
        payload=dict(model=model,state=state,questions={key:dict(type='choice',criteria=classes,
            instructions=f'{instruction} Answer for future bar {i}.') for i,key in enumerate(keys,1)})
        result=observed_decisions(payload)
        directions=[]
        for key in keys:
            found=result['answers'][key]
            if found['type']!='choice' or found['choice'] not in classes:
                raise ValueError('Provider did not return a valid per-bar Jev choice.')
            directions.append(('down','flat','up').index(found['choice'])-1)
    else:
        key=os.environ.get('OPENROUTER_API_KEY')
        if not key:
            raise ValueError('Independent direction provider credential unavailable.')
        schema=dict(type='object',properties={'direction':dict(type='array',minItems=horizon,maxItems=horizon,
            items=dict(type='integer',enum=[-1,0,1]))},required=['direction'],additionalProperties=False)
        result=httpx.post('https://openrouter.ai/api/v1/chat/completions',
            headers={'Authorization':'Bearer '+key},timeout=JEV_PROVIDER_TIMEOUT_SECONDS,follow_redirects=False,
            json=dict(model=model,max_tokens=max(512,8*horizon),
                      reasoning={'effort':'low','exclude':True},
                      provider={'require_parameters':True,'allow_fallbacks':False},
                      messages=[dict(role='system',content=instruction+' Return -1 for down, 0 for flat, or +1 for up.'),
                                dict(role='user',content=json.dumps(state))],
                      response_format=dict(type='json_schema',json_schema=dict(name='bar_direction',strict=True,schema=schema))))
        result.raise_for_status()
        result=result.json()
        directions=json.loads(result['choices'][0]['message']['content'])['direction']
    if (not isinstance(directions,list) or len(directions)!=horizon
            or any(type(value) is not int or value not in (-1,0,1) for value in directions)):
        raise ValueError('Provider direction sequence does not match the forecast horizon.')
    return directions,dict(resolvedModel=result.get('model') or model, input='anonymous completed OHLC ratios')


def observed_decisions(payload, transport=None):
    if transport:
        return transport(payload)
    key = os.environ.get('OPENROUTER_API_KEY')
    if not key:
        raise ValueError('Jev provider credential unavailable.')
    result = httpx.post(JEV_ENDPOINT,headers={'Authorization':'Bearer '+key},json=payload,
                        timeout=JEV_PROVIDER_TIMEOUT_SECONDS,follow_redirects=False)
    result.raise_for_status()
    return result.json()


def direction_choice(symbol, timeframe, horizon, rows):
    body = dict(model=JEV_MODEL, state=dict(symbol=symbol,timeframe=timeframe,horizonBars=horizon,
        observed=[{k:r[k] for k in ('timestamp','availableAfter','open','high','low','close','volume')} for r in rows[-65:]]),
        questions={'direction':dict(type='choice',instructions='Forecast the net direction over the requested horizon from observed bars.',
            criteria={'BUY':'Bullish terminal direction.','SELL':'Bearish terminal direction.','NO_TRADE':'Neutral or ambiguous direction.'})})
    answer = observed_decisions(body)['answers']['direction']
    if answer.get('type')!='choice' or answer.get('choice') not in body['questions']['direction']['criteria']:
        raise ValueError('Invalid Jev market direction response.')
    return answer


def question_recipe(task, *, benchmark='SPY', levels=None):
    recipe = {'version': 'jev.market.v1', 'modelRevision': JEV_MODEL,
              'question': task, 'classes': list(QUESTION_RECIPES[task])}
    if task == 'relative':
        recipe.update(benchmark=benchmark, neutralLogReturnBand=RELATIVE_BAND)
    elif task == 'continuation':
        recipe.update(trendLookback=TREND_LOOKBACK, neutralLogReturnBand=TREND_BAND)
    else:
        if levels is not None and (set(levels) != {'lower', 'upper'}
                or not all(type(value) in (float, int) and isfinite(value) for value in levels.values())
                or not 0 < levels['lower'] < levels['upper']):
            raise ValueError('First-hit levels require positive and ordered lower and upper prices.')
        recipe.update(levels=levels, levelRule='explicit' if levels else 'workbench-volatility-band',
                      sameBar='unresolved unless the open establishes first hit')
    return recipe


def market_question(task, symbol, frame, horizon, rows, recipe, *, benchmark_rows=(), band=None, position=None, transport=None):
    origin = rows[-1]['close']
    state = {'symbol': symbol, 'timeframe': frame, 'horizonBars': horizon,
             'cutoff': rows[-1]['availableAfter'], 'origin': origin,
             'observed': [{key: bar[key] for key in BAR_FIELDS} for bar in rows[-65:]]}
    classes = recipe['classes']
    if task == 'continuation':
        trend_return = log(origin / rows[-TREND_LOOKBACK - 1]['close'])
        if abs(trend_return) < TREND_BAND:
            raise ValueError('No established pre-cutoff trend at the stated threshold.')
        state.update(trend='up' if trend_return > 0 else 'down', trendLogReturn=trend_return,
                     trendLookback=TREND_LOOKBACK, neutralLogReturnBand=TREND_BAND)
        descriptions = ('Future terminal move continues the preceding trend by at least the band.',
                        'Future terminal move reverses the preceding trend by at least the band.',
                        'Future terminal move is within the neutral band.')
    elif task == 'barrier':
        levels = recipe.get('levels') or {'lower': origin * exp(-band), 'upper': origin * exp(band)}
        if not levels['lower'] < origin < levels['upper']:
            raise ValueError('First-hit levels must bracket the completed origin price.')
        state.update(levels=levels, sameBar=recipe['sameBar'])
        if position is not None:
            state['position'] = position
        descriptions = ('Lower price level is reached first.', 'Upper price level is reached first.',
                        'Neither price level is reached within the horizon.')
    else:
        if len(benchmark_rows) < 65 or [bar['availableAfter'] for bar in rows[-65:]] != [
                bar['availableAfter'] for bar in benchmark_rows[-65:]]:
            raise ValueError('Candidate and benchmark need the same 65 completed exchange bars.')
        state.update(benchmark=recipe['benchmark'], benchmarkOrigin=benchmark_rows[-1]['close'],
                     benchmarkCloses=[bar['close'] for bar in benchmark_rows[-65:]], neutralLogReturnBand=RELATIVE_BAND)
        descriptions = ('Candidate terminal log return is lower than the benchmark by at least the band.',
                        'Difference in terminal log returns is within the neutral band.',
                        'Candidate terminal log return is higher than the benchmark by at least the band.')
    criteria = dict(zip(classes, descriptions, strict=True))
    payload = {'model': JEV_MODEL, 'state': state, 'questions': {task: {
        'type': 'choice', 'criteria': criteria,
        'instructions': 'Forecast the defined future outcome over horizonBars using only observations at or before cutoff.',
    }}}
    response = observed_decisions(payload, transport)
    answer = response['answers'][task]
    if answer.get('type') != 'choice' or answer.get('choice') not in criteria:
        raise ValueError('Invalid Jev market question choice.')
    probabilities = None
    if 'probabilities' in answer and answer['probabilities'] is not None:
        probabilities = validate_rounded_probability_distribution(answer['probabilities'], classes)
        validate_rounded_choice_winner(answer['choice'], probabilities)
    return {'choice': answer['choice'], 'probabilities': probabilities, 'response': answer,
            'resolvedModel': response.get('model'), 'recipe': recipe,
            'input': {key: value for key, value in state.items() if key not in {'observed', 'benchmarkCloses'}}}


def market_label(task, question_input, future, benchmark_future=()):
    from app.python_models.trading_forecast_qualification import barrier_hit

    if task == 'barrier':
        levels = question_input['levels']
        label, bar = barrier_hit(future, levels['lower'], levels['upper'])
        return {'actual': label, 'firstHitBar': bar}
    move = log(future[-1]['close'] / question_input['origin'])
    if task == 'continuation':
        return {'actual': 2 if abs(move) < TREND_BAND else
                0 if (move > 0) == (question_input['trend'] == 'up') else 1}
    if [row['availableAfter'] for row in future] != [row['availableAfter'] for row in benchmark_future]:
        return {'actual': None}
    move -= log(benchmark_future[-1]['close'] / question_input['benchmarkOrigin'])
    return {'actual': 1 if abs(move) < RELATIVE_BAND else 2 if move > 0 else 0}
