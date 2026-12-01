# Entity: Trading
# Relationship: Runs the preserved annual offline bot-only comparisons and saves each independently simulated result.

import json
import os
import sys
from pathlib import Path

STUDY=Path(__file__).resolve().parent
sys.path.insert(0,str(STUDY.parents[2]/'apps/python-models'))
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
os.environ.setdefault('OMP_NUM_THREADS','1')
os.environ.setdefault('MKL_NUM_THREADS','1')

import replay
from app.python_models import indicator_bot_rules
from app.python_models.indicator_bot_rules import StrategyRules


def read(name):
    return json.loads((STUDY/name).read_bytes())


def save(name,data):
    path=STUDY/name
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n',encoding='utf-8')
    temp.replace(path)


def enable_study_signals(bars):
    from candidates import signals
    source=signals(bars)
    def configured(bars,rule,catalog):
        if rule.indicator not in source:
            return original_indicator(bars,rule,catalog)
        series=source[rule.indicator].reindex(bars.index)
        return series,rule.level,series,rule.indicator,False
    indicator_bot_rules.configured_indicator=configured


original_indicator=indicator_bot_rules.configured_indicator


def main():
    scope=read('scope.json')
    assert (scope['executionStart'],scope['executionEndExclusive'],len(scope['scoredSessions']))==('2025-12-01','2026-12-01',251)
    candidates=read('strategy-candidates.json')['compatible'] if '--candidates' in sys.argv else []
    configs=[dict(id=bot,engine=bot) for bot in scope['originalBotRoster']]
    configs.extend(candidates)
    done=0
    for ticker in scope['symbols']:
        path=f'{ticker}-baseline.json'
        full=read(path) if (STUDY/path).exists() else dict(symbol=ticker,scoredSessions=251,bots={})
        bars=replay.data[ticker]['rows']
        replay.fill_data['market']=bars
        if candidates:
            enable_study_signals(bars)
        for config in configs:
            bot=config['id']
            key=f'{bot}/long'
            if key in full['bots']:
                done+=1
                continue
            options={}
            if bot in scope['cashSizingStudyBots']:
                options['base_allocation_percent']=scope['cashSizingStudyAllocation']*100
            if config.get('rules') is not None:
                options['settings']=replay.BotSettings(strategy=StrategyRules.model_validate(config['rules']))
            out=replay.simulate(config['engine'],ticker,scope['executionStart'],scope['executionEndExclusive'],**options)
            assert out['brokerOrdersSubmitted'] is False
            result=replay.stats(out,bars,out['decisions'])
            assert [d['session'] for d in result['equitySeries']]==scope['scoredSessions']
            result.update(bot=bot,engine=config['engine'],settings=out['botSettings'],
                brokerOrdersSubmitted=False,mode='base')
            full['bots'][key]={'base':result}
            save(path,full)
            done+=1
            summary=dict(pid=os.getpid(),phase='original_baselines' if not candidates else 'candidate_baselines',
                ticker=ticker,bot=bot,completed=done,expected=len(configs)*len(scope['symbols']),
                pnl=round(result['endingEquity']-result['startingEquity'],2),fills=len(result['allFills']))
            save('baseline-progress.json',summary)
            print(json.dumps(summary),flush=True)
    save('baseline-progress.json',dict(phase='complete' if candidates else 'original_baselines_complete',
        completed=done,expected=len(configs)*len(scope['symbols'])))


if __name__=='__main__':
    main()

