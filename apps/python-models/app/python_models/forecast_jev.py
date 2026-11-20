# Entity: Trading
# Relationship: Submits bounded observed-market questions to the existing Jev choices provider without including model outputs or bot decisions.

import os
import httpx
from app.python_models.knowgraph_jev import JEV_ENDPOINT, JEV_MODEL, JEV_PROVIDER_TIMEOUT_SECONDS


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
