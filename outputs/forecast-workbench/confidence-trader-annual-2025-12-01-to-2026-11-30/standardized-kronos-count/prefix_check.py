# Entity: Trading
# Relationship: Verifies the pinned Kronos Mini first-candle result across horizons using three saved histories and local model weights.

import argparse
import json
from math import isclose
from pathlib import Path
import sys
from time import perf_counter


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT.parents[2] / 'apps' / 'python-models'))
MARKETS = ('SPY', 'GLD', 'USO')


def main():
    import pandas as pd
    from app.python_models.forecast_workbench import project_kronos_count
    from app.python_models.frogtrader_agreement import answer, sign
    from app.python_models.trading_forecast import _MODELS, _predict_history, price_forecast_defaults

    parser = argparse.ArgumentParser()
    parser.parse_args()
    rows = []
    defaults = price_forecast_defaults('1Day')
    for ticker in MARKETS:
        path = ROOT / 'forecasts' / f'{ticker}-kronos-mini.ohlc.jsonl'
        with path.open(encoding='utf-8') as stream:
            sample = next(row for row in map(json.loads, stream)
                          if row['status'] == 'complete'
                          and len(row['native'].get('countPath', ()))==7
                          and row['native']['countPath'][0]['close'] is not None)
        recipe = sample['modelRecipe']
        _, revision, _, tokenizer, context = _MODELS['mini']
        assert (recipe['modelRevision'],recipe['tokenizerRevision'])==(revision,tokenizer)
        assert recipe['parameters']['historyLimit'] == defaults['history_limit']
        assert recipe['parameters']['historyLimit'] + 7 < context
        history = sample['history'][-recipe['parameters']['historyLimit']:]
        path = sample['native']['countPath']
        first = history[-1]['close']
        controls = []
        for size in (1, 7):
            targets = [step['target'] for step in path[:size]]
            ready = [step['availableAfter'] for step in path[:size]]
            started = perf_counter()
            prediction = _predict_history(history, pd.Series(pd.to_datetime(targets, utc=True)), 'mini',
                                          recipe['parameters']['sampleCount'], recipe['parameters']['seed'],
                                          temperature=defaults['temperature'], top_p=defaults['top_p'], top_k=0)
            native = {'candles':prediction}
            assert project_kronos_count(native, targets, ready, first)
            head = native['countPath'][0]
            controls.append(dict(pathLength=size, firstValidSamples=head['validSamples'],
                                 firstClose=head['close'], vote=sign(native['value']) if native['value'] is not None else None,
                                 seconds=perf_counter()-started))
        single, seven = controls
        paired = (single['vote']==seven['vote'] and single['firstClose'] is not None and seven['firstClose'] is not None
                  and single['firstValidSamples']==seven['firstValidSamples']
                  and isclose(single['firstClose'],seven['firstClose'],rel_tol=0.,abs_tol=.0001))
        row = dict(ticker=ticker, cutoff=sample['cutoff'], target=sample['targets'][0],
                   modelRevision=revision, tokenizerRevision=tokenizer,
                   savedFirstVote=answer(sample)[0] if answer(sample) is not None else None,
                   savedFirstClose=path[0]['close'], compatible=paired, runs=controls)
        rows.append(row)
        print(json.dumps(row), flush=True)
    (HERE / 'kronos-prefix.json').write_text(json.dumps({'pairedOrigins':rows,'localDiagnosticCalls':6},indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
