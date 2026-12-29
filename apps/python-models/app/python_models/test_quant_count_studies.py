# Entity: Trading
# Relationship: Verifies project-bound Quant discovery and deduplication, campaign identity, strategy locks and elapsed-time capital accounting.

import random
import sys
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from itertools import product
from unittest import TestCase
from unittest.mock import patch

from app.python_models.quant_count_studies import DATA, effective_policies
from app.python_models.quant_study_policy import (
    COUNT_PROFILE_NAMES, ENTRY_VOLATILITY_MODELS, EXIT_QUANTILE_MODELS, EXECUTED_OPENING, CountStudyPolicy,
    adverse_closing_quantile, compare_profit, count_profile_rosters, exit_count_decision,
    position_reversal, signed_count, study_comparisons, volatility_agreement,
)
from app.python_models.quant_study_runner import commitment, investment_metrics, realized_sessions, account_history, purchase_history


class QuantStudyTests(TestCase):
    def test_named_study_reference_requires_grant_and_exact_project_match(self):
        import asyncio
        from app.application_tool_error import ApplicationToolError
        from app.python_models.trading_tool_operations import trading_tool_operation_definitions
        op, = [o for o in trading_tool_operation_definitions() if o.canonical_id == 'trading.get_backtest']
        self.assertEqual(op.access, 'read')
        self.assertIn('evidenceReference', op.parameters_schema['properties'])
        self.assertIn('studyName', op.parameters_schema['properties'])
        scope = dict(projectId='p', deckId='d', _callerCardId='q', mode='reference')
        identity = '11111111-2222-4333-a444-555555555555'
        row = dict(id=identity, name='October SPY Turtle')
        with patch('app.python_models.quant_count_studies.connect_postgres') as connect, \
             patch('app.python_models.quant_count_studies._require_forecast_card') as check, \
             patch('app.python_models.quant_count_studies.study_action') as submit:
            cur = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cur.fetchall.return_value = [row]
            for key, value in [('evidenceReference','a'*64), ('studyName',row['name']), ('studyId',identity)]:
                result = asyncio.run(op.handler(**scope, **{key: value}))
                self.assertEqual(result, {'status': 'resolved', 'chatReference': {
                    'name': row['name'], 'markdown': f'[October SPY Turtle](study:{identity})'}})
                check.assert_called_with(cur, 'p','d','q', grant='trading.get_backtest')
                query, params = cur.execute.call_args.args
                self.assertIn('project_id=%s AND deck_id=%s', query)
                self.assertIn('LIMIT 2', query)
                self.assertNotIn(value, query)
                self.assertEqual(tuple(map(str,params)), ('p','d',value))
            for rows, status in [([], 'not_found'), ([row, row], 'ambiguous'), ([dict(row,name='')], 'unnamed')]:
                cur.fetchall.return_value = rows
                self.assertEqual(asyncio.run(op.handler(**scope, studyName='Same name')), dict(status=status))
            with self.assertRaises(ApplicationToolError):
                asyncio.run(op.handler(**scope, studyId=identity, studyName=row['name']))
            with self.assertRaises(ApplicationToolError):
                asyncio.run(op.handler(**dict(scope, mode='comparison'), studyName=row['name']))
            cur.execute.reset_mock()
            check.side_effect = ApplicationToolError('forbidden')
            with self.assertRaises(ApplicationToolError):
                asyncio.run(op.handler(**scope, studyId=identity))
            cur.execute.assert_not_called()
            submit.assert_not_called()

    def test_single_original_uses_same_pinned_candles_costs_and_engine_as_batch(self):
        import json
        from app.python_models.quant_count_studies import StudyDefinition, plan
        from app.python_models.quant_pine import ENGINE
        scope=json.loads((DATA/'scope.json').read_bytes())
        dates=scope['scoredSessions']
        study=StudyDefinition(name='Original',ticker='SPY',bot='channel_20_10',first=dates[0],
            last=dates[-1],periodMode='bot_only',budget=1,alternatives={})
        single=plan(study,scope)
        batch=plan(study.model_copy(update={'screenBots':['supertrend_long'],'budget':2}),scope)
        self.assertEqual(single['executionEngine'],ENGINE)
        self.assertEqual(single['reference'],batch['reference'])
        self.assertEqual(single['candidates'][0],batch['candidates'][0])
        self.assertEqual(single['coverage']['newForecasts'],0)

    def test_quant_catalog_and_session_planner_use_one_intraday_inventory(self):
        import asyncio
        from app.python_models.quant_count_studies import session_roster, SESSION_ENGINE
        from app.python_models.trading_tool_operations import workbench_catalog
        roster=[]
        with patch('app.python_models.quant_count_studies._attached_study',return_value=(DATA,None)):
            for family in ('intraday','scalping','opening'):
                catalog=asyncio.run(workbench_catalog(projectId='project',family=family,compact=True))
                optimizer=catalog['optimization']
                self.assertEqual(optimizer['timeframe'],'5Min')
                self.assertEqual(optimizer['executionEngine'],SESSION_ENGINE)
                self.assertTrue(optimizer['ids'])
                roster.extend(optimizer['ids'])
        self.assertCountEqual(roster,session_roster())
        self.assertEqual(len(roster),len(set(roster)))

    def test_comparison_distinguishes_supplements_validation_and_day_trading(self):
        from app.python_models.quant_optimization import _comparison_member
        d = dict(first='2025-12-15',last='2026-12-11',timeframe='1Day',periodMode='bot_only',
                 ticker='IRDM',budget=4,bot='a',evolution=dict(generations=1,baseBots=['b','c','d']))
        self.assertTrue(_comparison_member(d))
        for change in (dict(periodMode='saved_count'),dict(countWindow={'period':7}),
                       dict(volatilityArms=[{}]),dict(alternatives={'length':[2,3]}),
                       dict(first='2026-11-30'),dict(timeframe='5Min'),dict(budget=5)):
            self.assertFalse(_comparison_member(dict(d,**change)))
        for change in (dict(validationStart='2026-09-22'),dict(generations=2),dict(entryLengths=[10]),
                       dict(parameterValues={'emaFast':15}),dict(parameterAlternatives={'emaSlow':[30]})):
            self.assertFalse(_comparison_member(dict(d,evolution=dict(d['evolution'],**change))))
        self.assertTrue(_comparison_member(dict(d,evolution=None,timeframe='5Min',screenBots=['b','c','d'])))

    def test_comparison_counts_newest_receipt_once_keeps_losses_and_paginates(self):
        from app.python_models.quant_optimization import _comparison_page
        studies={s:dict(definition=dict(ticker=t),engine='saved') for s,t in
                 [('new','IRDM'),('other','GLD'),('old','IRDM')]}
        def entry(study,bot,pnl):
            return dict(studyId=study,bot=bot,pnl=pnl,solution=study+bot,trades=0 if pnl==0 else 3,drawdown=.08)
        rows=[entry('new','A',5),entry('new','B',5),entry('other','A',-1),entry('other','B',0),
              entry('old','A',999)]
        def read(offset=0,bot=''):
            return _comparison_page(studies,rows,'1Day',('2025-12-15','2026-12-11'),offset,2,bot)
        result=read()
        self.assertEqual((result['completedPairs'],result['duplicatesExcluded'],result['profitablePairs']),(4,1,2))
        self.assertEqual(result['byTicker']['IRDM']['best']['solution'],'newA')
        self.assertEqual(result['byTicker']['GLD']['best']['trades'],0)
        second=read(result['nextOffset'])
        self.assertEqual([r['pnl'] for r in second['ranking']],[0,-1])
        self.assertIsNone(second['nextOffset'])
        self.assertEqual(read(bot='A')['byTicker']['GLD']['best']['pnl'],-1)
        self.assertEqual(read(bot='missing')['completedPairs'],0)

    def test_quant_reads_original_study_and_nonfrontier_result_without_running(self):
        import asyncio
        from app.python_models.trading_tool_operations import quant_result
        from app.application_tool_error import ApplicationToolError
        scope=dict(projectId='p',deckId='d',_callerCardId='q',studyId='saved')
        with patch('app.python_models.quant_count_studies.read_study_summary',return_value={'status':'completed'}) as read, \
             patch('app.python_models.quant_count_studies.study_action') as start:
            asyncio.run(quant_result(**scope,mode='study'))
            read.assert_called_once_with(project='p',deck='d',card_id='q',study_id='saved')
            asyncio.run(quant_result(**scope,solution='loss',limit=2,offset=3))
            read.assert_called_with(project='p',deck='d',card_id='q',study_id='saved',solution='loss',limit=2,offset=3)
            with self.assertRaises(ApplicationToolError):
                asyncio.run(quant_result(**scope,mode='study',symbol='TST'))
            start.assert_not_called()

    def test_registered_comparison_uses_saved_read_grant_without_starting_studies(self):
        import asyncio
        from app.application_tool_error import ApplicationToolError
        from app.python_models.trading_tool_operations import trading_tool_operation_definitions
        op,=[o for o in trading_tool_operation_definitions() if o.canonical_id=='trading.get_backtest']
        self.assertEqual(op.access,'read')
        self.assertFalse(op.grant_profiles)
        self.assertFalse(op.parameters_schema['additionalProperties'])
        self.assertIn('comparison',op.description)
        backtest,=[o for o in trading_tool_operation_definitions() if o.canonical_id=='trading.backtest']
        self.assertEqual(backtest.grant_profiles,{'quant-analyst'})
        scope=dict(projectId='p',deckId='d',_callerCardId='q')
        with patch('app.python_models.quant_optimization.connect_postgres') as connect, \
             patch('app.python_models.quant_optimization._require_forecast_card',
                   return_value={'runtime_profile':'trading'}) as check, \
             patch('app.python_models.quant_count_studies.study_action') as start:
            for invalid in [dict(mode='comparison',studyId='bad'),dict(mode='recent',first='2025-10-01'),
                            dict(mode='comparison',limit=41),dict(mode='recent',bot='x')]:
                with self.assertRaises(ApplicationToolError):
                    asyncio.run(op.handler(**scope,**invalid))
            connect.assert_not_called()
            cursor=connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value=[]
            result=asyncio.run(op.handler(**scope,mode='recent'))
            self.assertEqual(result['studies'],[])
            self.assertEqual(check.call_args.args[1:],('p','d','q'))
            self.assertEqual(check.call_args.kwargs,{'grant':'trading.get_backtest'})
            query=cursor.execute.call_args_list[-1].args[0]
            self.assertIn('project_id=%s AND deck_id=%s',query)
            self.assertNotIn('card_id=%s',query)
            start.assert_not_called()

    def test_agent_page_projects_the_optimizer_frontier_without_rescoring(self):
        from app.python_models.trading_tool_operations import _optimizer_page
        rows=[dict(id=k,studyId='study-'+k,pnl=v,drawdown=.2,trades=1) for k,v in [('a',5),('b',9),('c',5)]]
        rows[2].update(realized_pnl=7,unrealized_pnl=-2,openAtCutoff=True,accounting='PineWASM',engineVersion='27.0.0')
        view=dict(rows=rows,period=['2025-12-15','2026-12-11'],frontier=['c','a'],
                  studyProgress={'RKLB':{'completed':2},'IRDM':{'completed':1}})
        first=_optimizer_page(view,{'pnl':'max','drawdown':'min'},0,1)
        self.assertEqual([first['frontier'][0][k] for k in ('realized_pnl','unrealized_pnl','openAtCutoff','accounting','engineVersion')],
                         [7,-2,True,'PineWASM','27.0.0'])
        second=_optimizer_page(view,first['objectives'],first['nextOffset'],1)
        self.assertEqual([first['frontier'][0]['id'],second['frontier'][0]['id']],['c','a'])
        self.assertEqual(first['frontier'][0]['studyId'],'study-c')
        self.assertEqual(first['evaluated'],3)
        self.assertIsNone(second['nextOffset'])
        view['studyProgress']['RKLB']['completed']=9
        updated=_optimizer_page(view,first['objectives'],0,20)
        self.assertEqual((updated['evaluated'],updated['profitable'],updated['frontierCount']),(10,3,2))
        self.assertEqual([row['id'] for row in updated['frontier']],['c','a'])

    def test_optimizer_roster_is_separate_from_card_inventory_and_requires_attachment(self):
        import asyncio
        from app.python_models.trading_tool_operations import workbench_catalog
        from app.python_models.quant_count_studies import optimizer_roster
        def read():
            return asyncio.run(workbench_catalog(projectId='desk',family='swing',compact=True))
        with patch('app.python_models.quant_count_studies._attached_study',return_value=(None,None)):
            self.assertEqual(optimizer_roster('other')['status'],'unavailable')
        with patch('app.python_models.quant_count_studies._attached_study',return_value=(DATA,{})):
            result=read()
        ids=result['optimization']['ids']
        catalog={key for group in result['groups'] for key in group['ids']}
        self.assertEqual(len(ids),len(set(ids)))
        self.assertEqual(len(ids),101)
        self.assertIn('swing_trend_vwap',ids)
        self.assertIn('swing_trend_vwap',catalog)
        self.assertEqual(len(set(ids)-catalog),30)
        self.assertNotIn('frogtrader',ids)
        self.assertFalse(set(ids).intersection(result['optimization']['archived']))

    def test_original_campaign_rejects_tuning_or_incomplete_roster(self):
        import json
        from app.python_models.quant_count_studies import daily_bot_roster,_matches_original,_original_definition
        ids=daily_bot_roster(json.loads((DATA/'scope.json').read_bytes()))
        d=_original_definition('RKLB','2025-12-15','2026-12-11',ids,None).model_dump(mode='json')
        self.assertTrue(_matches_original(d,ids))
        self.assertEqual(d['objectives'],dict(pnl='max',drawdown='min'))
        for key,value in [('generations',2),('entryLengths',[9]),('allocations',[20]),
                          ('baseBots',ids[2:]),('validationStart','2026-10-01')]:
            self.assertFalse(_matches_original(dict(d,evolution={**d['evolution'],key:value}),ids))
        self.assertFalse(_matches_original(dict(d,periodMode='saved_count'),ids))
        self.assertFalse(_matches_original(dict(d,objectives={'pnl':'max'}),ids))

    def test_original_campaign_never_reuses_studies_from_another_root(self):
        from app.python_models.quant_count_studies import _original_campaign_rows
        from app.python_models.trading_contract import TradingBoundaryError

        def row(identifier, campaign, ticker):
            return dict(id=identifier, campaign=campaign, definition=dict(ticker=ticker))

        root_a = row('root-a', 'root-a', 'SPY')
        root_b = row('root-b', 'root-b', 'QQQ')
        member = row('member-a', 'root-a', 'IWM')
        other = row('member-b', 'root-b', 'IWM')
        known = [root_b, other, member, root_a]
        self.assertEqual(_original_campaign_rows(known, 'root-a', ['IWM', 'TLT']),
                         ('root-a', [member, root_a]))
        self.assertEqual(_original_campaign_rows([member, root_a], None, ['TLT']),
                         ('root-a', [member, root_a]))
        self.assertEqual(_original_campaign_rows([], None, ['TLT']), (None, []))
        with self.assertRaisesRegex(TradingBoundaryError, 'Choose an existing'):
            _original_campaign_rows(known, None, ['IWM'])
        with self.assertRaisesRegex(TradingBoundaryError, 'another campaign: QQQ'):
            _original_campaign_rows(known, 'root-a', ['IWM', 'QQQ'])
        with self.assertRaisesRegex(TradingBoundaryError, 'must match'):
            _original_campaign_rows(known, 'member-a', ['IWM'])

    def test_swing_starter_declares_bounded_optimizer_parameters(self):
        from app.python_models.indicator_bot_rules import STARTER_BOT
        from app.python_models.quant_count_studies import StudyDefinition, validate_evolution, optimizer_daily_roster
        from app.python_models.trading_contract import TradingBoundaryError
        study=StudyDefinition(name='Starter parameter study',ticker='SPY',bot=STARTER_BOT,first='2025-01-02',
            last='2026-11-30',alternatives={},budget=24,periodMode='bot_only',
             evolution={'generations':2,'population':4,'baseBots':[], 'parameterAlternatives':{
                 'emaFast':[8,12],'macdFast':[8,12],'macdSignal':[7,9],'bollingerWindow':[18,20],
                 'vwapTolerance':[0.0,0.25],'atrMultiple':[1.5,2.0]}})
        validate_evolution(study,[],set(optimizer_daily_roster({'botRoster':[]})),None)
        bad=study.model_copy(update={'evolution':study.evolution.model_copy(update={
            'parameterAlternatives':{'vwapTolerance':[3.0]}})})
        with self.assertRaises(TradingBoundaryError):
            validate_evolution(bad,[],set(optimizer_daily_roster({'botRoster':[]})),None)
        with patch.object(sys,'path',[str(DATA),*sys.path]):
            from evolve_frogtrader import next_population
        children=next_population(study.model_dump(),0,[],4)
        self.assertTrue(children)
        tuned=[child for child in children if child['genes'].get('param:emaFast')==8]
        self.assertTrue(tuned)
        self.assertEqual(tuned[0]['strategy']['bot'],STARTER_BOT)
        self.assertEqual(tuned[0]['strategy']['engine'],STARTER_BOT)
        self.assertEqual(tuned[0]['strategy']['settings']['strategy']['entry']['rules'][0]['fastLength'],8)

    def test_parameter_combinations_are_validated_together_and_diagnostic_fields_stay_fixed(self):
        from app.python_models.indicator_bot_rules import STARTER_BOT, parameter_contract
        from app.python_models.quant_count_studies import StudyDefinition, validate_evolution, optimizer_daily_roster
        from app.python_models.trading_contract import TradingBoundaryError
        study=StudyDefinition(name='Starter parameter validation',ticker='SPY',bot=STARTER_BOT,first='2025-01-02',
            last='2026-11-30',alternatives={},budget=24,periodMode='bot_only',
            evolution={'generations':2,'population':4,'baseBots':[]})
        roster=set(optimizer_daily_roster({'botRoster':['ema_crossover','donchian_breakout']}))
        for single in ({'smaFast':[40]},{'smaSlow':[35]}):
            candidate=study.model_copy(update={'evolution':study.evolution.model_copy(
                update={'parameterAlternatives':single})})
            validate_evolution(candidate,[],roster,None)
        bad=study.model_copy(update={'evolution':study.evolution.model_copy(update={
            'parameterAlternatives':{'smaFast':[40],'smaSlow':[35]}})})
        with self.assertRaisesRegex(TradingBoundaryError,'smaSlow must be greater than smaFast'):
            validate_evolution(bad,[],roster,None)
        diagnostic=next(field for field in parameter_contract(STARTER_BOT)['fields']
                        if field['key']=='bollingerStdev')
        self.assertFalse(diagnostic['searchable'])
        self.assertIn('not the strategy decision',diagnostic['reason'])
        bad=study.model_copy(update={'evolution':study.evolution.model_copy(update={
            'parameterAlternatives':{'bollingerStdev':[1.8]}})})
        with self.assertRaisesRegex(TradingBoundaryError,'fixed only'):
            validate_evolution(bad,[],roster,None)

    def test_fixed_non_default_parameters_survive_genome_assembly_without_search_genes(self):
        from app.python_models.indicator_bot_rules import STARTER_BOT
        from app.python_models.quant_count_studies import StudyDefinition
        with patch.object(sys,'path',[str(DATA),*sys.path]):
            from evolve_frogtrader import next_population
        study=StudyDefinition(name='Fixed starter settings',ticker='SPY',bot=STARTER_BOT,first='2025-01-02',
            last='2026-11-30',alternatives={},budget=24,periodMode='bot_only',
            evolution={'generations':1,'population':4,'baseBots':[],
                       'parameterValues':{'emaFast':15,'emaSlow':30}})
        children=next_population(study.model_dump(),0,[],4)
        self.assertEqual(len(children),1)
        child=children[0]
        self.assertEqual(child['parameters']['emaFast'],15)
        self.assertEqual(child['parameters']['emaSlow'],30)
        self.assertNotIn('param:emaFast',child['genes'])
        rule=child['strategy']['settings']['strategy']['entry']['rules'][0]
        self.assertEqual((rule['fastLength'],rule['length']),(15,30))

    def test_fixed_parameters_survive_saved_view_as_effective_configuration(self):
        from app.python_models.indicator_bot_rules import STARTER_BOT
        from app.python_models.quant_count_studies import StudyDefinition, saved_view
        from app.python_models.quant_optimization import DesignQuery
        with patch.object(sys,'path',[str(DATA),*sys.path]):
            from evolve_frogtrader import next_population
        definition=StudyDefinition(name='Fixed readback',ticker='SPY',bot=STARTER_BOT,first='2026-01-02',
            last='2026-11-30',alternatives={},budget=24,periodMode='bot_only',
            evolution={'generations':1,'population':4,'baseBots':[],
                       'parameterValues':{'emaFast':15,'emaSlow':30}}).model_dump(mode='json')
        child=next_population(definition,0,[],4)[0]
        event={'id':'r','status':'completed','phase':'training','generation':0,'genome':child,
               'metrics':{'pnl':100.,'drawdown':.01,'peak_commitment':1000.,'fees':1.},
               'equity':[{'session':'2026-11-30','equity':100100.}],'months':{'2026-11':100.},'fills':[],
               'clock':{'start':'2026-11-01','end':'2026-11-30'}}
        plan={'methodology':'evolution','definition':definition,'candidates':[],
              'strategy':{'startingCapital':100000,'bot':STARTER_BOT},'models':{'directional':[],'volatility':[]},
              'coverage':{},'reference':'x','search':{'generations':[]}}
        study={'id':'study','status':'completed','design':plan,'receipts':[event],'error_code':None}
        view=saved_view(study,DesignQuery(projectId='p',deckId='d',cardId='c',ticker='SPY',
                                          objectives={'pnl':'max'}))
        self.assertEqual(view['configurations']['r']['emaFast'],15)
        self.assertEqual(view['configurations']['r']['emaSlow'],30)
        self.assertNotIn('param:emaFast',view['configurations']['r'])
        self.assertIn('emaFast',view['parameters'])
        self.assertEqual(view['parameterLabels']['emaFast'],'EMA fast')
        self.assertEqual([row['id'] for row in view['rows']],['r'])

    def test_parameter_contract_covers_a_registered_template_and_rejects_donor_mixing(self):
        from app.python_models.indicator_bot_rules import parameter_contract
        from app.python_models.quant_count_studies import StudyDefinition, validate_evolution, optimizer_daily_roster
        from app.python_models.trading_contract import TradingBoundaryError
        self.assertEqual([field['key'] for field in parameter_contract('ema_crossover')['fields']],
                         ['length','fastLength'])
        study=StudyDefinition(name='EMA fixed fast length',ticker='SPY',bot='ema_crossover',first='2025-01-02',
            last='2026-11-30',alternatives={},budget=24,periodMode='bot_only',
            evolution={'generations':2,'population':4,'baseBots':[],
                       'parameterValues':{'fastLength':10},'parameterAlternatives':{'length':[20,30]}})
        roster=set(optimizer_daily_roster({'botRoster':['ema_crossover','donchian_breakout']}))
        validate_evolution(study,[],roster,None)
        mixed=study.model_copy(update={'evolution':study.evolution.model_copy(
            update={'entrySources':['donchian_breakout']})})
        with self.assertRaisesRegex(TradingBoundaryError,'cannot be combined'):
            validate_evolution(mixed,[],roster,None)

    def test_evolution_plan_versions_new_method_without_changing_the_requested_definition(self):
        import json
        from app.python_models.indicator_bot_rules import STARTER_BOT
        from app.python_models.quant_count_studies import StudyDefinition, plan
        scope=json.loads((DATA/'scope.json').read_bytes())
        sessions=scope['scoredSessions']
        study=StudyDefinition(name='Versioned starter study',ticker='SPY',bot=STARTER_BOT,
            first=sessions[-30],last=sessions[-1],alternatives={},budget=24,periodMode='bot_only',
            evolution={'generations':2,'population':4,'baseBots':[],'parameterValues':{'emaFast':15}})
        preview=plan(study,scope)
        self.assertEqual(preview['definition']['evolution']['algorithmVersion'],2)
        self.assertIsNone(preview['requestedDefinition']['evolution'].get('algorithmVersion'))
        self.assertEqual(preview['definition']['evolution']['parameterValues'],{'emaFast':15})
        self.assertEqual(preview['definition']['evolution']['baseBots'],[])

    def test_every_searchable_parameter_has_a_signal_or_exit_witness(self):
        import json
        from app.python_models.indicator_bot_rules import (
            TEMPLATES, apply_template_parameters, parameter_contract, registered_daily_config,
        )
        from app.python_models.quant_pine import _signals
        root=DATA/'market'
        markets={path.stem.split('-')[0]:json.loads(path.read_text())['rows']
                 for path in sorted(root.glob('*-daily.json'))}
        starts=(300,400,600,800)
        def candidates(field):
            default=field['default']; low,high=field['bounds']
            steps=((1,-1,2,-2,3,-3,4,-4,5,-5) if field['type']=='integer'
                   else (default*.1+.1,-(default*.1+.1),.5,-.5,1,-1,2,-2,5,-5))
            values=[]
            for step in steps:
                value=round(default+step) if field['type']=='integer' else default+step
                if low<=value<=high and value!=default and value not in values:
                    values.append(value)
            return values
        missing=[]; bases={}
        for bot in TEMPLATES:
            contract=parameter_contract(bot)
            for field in contract['fields']:
                if not field['searchable']:
                    continue
                base=registered_daily_config(bot)
                found=None
                for symbol,bars in markets.items():
                    for start in starts:
                        if len(bars)-start<40:
                            continue
                        key=(bot,symbol,start)
                        if key not in bases:
                            try:
                                bases[key]=_signals(symbol,bars,start,base)[0]
                            except Exception:
                                bases[key]=None
                        before=bases[key]
                        if before is None:
                            continue
                        for value in candidates(field):
                            try:
                                rules=apply_template_parameters(bot,base['settings']['strategy'],
                                                                {field['key']:value})
                            except (TypeError,ValueError):
                                continue
                            config=dict(base);config['settings']=dict(
                                base['settings'],strategy=rules.model_dump(mode='json'))
                            try:
                                after,_=_signals(symbol,bars,start,config)
                            except (TypeError,ValueError):
                                continue
                            if after['entry']!=before['entry'] or after['exit']!=before['exit']:
                                found=(symbol,start,value);break
                        if found:
                            break
                    if found:
                        break
                if not found:
                    missing.append((bot,field['key']))
        self.assertEqual(missing,[])

    def test_builtin_setting_parameter_contracts_change_the_actual_program_or_sizing(self):
        import json
        from app.python_models.indicator_bot_rules import (
            apply_setting_parameters, parameter_contract,
        )
        from app.python_models.quant_pine import _signals
        from app.python_models.workbench_bots import BotSettings
        bars=json.loads((DATA/'market'/'GLD-daily.json').read_text())['rows']
        changes={
            'channel_20_10':{'system':2,'atrLength':21,'unitRiskPercent':1.5,
                             'stopN':3.0,'addN':1.0,'maxUnits':5},
            'supertrend_long':{'trendLength':12,'trendMultiplier':4.0},
        }
        for bot in changes:
            base={'bot':bot,'engine':bot,'settings':BotSettings().model_dump(mode='json'),'allocation':None}
            before,_=_signals('GLD',bars,300,base)
            for field in parameter_contract(bot)['fields']:
                after_config=dict(base)
                after_config['settings']=apply_setting_parameters(
                    bot,base['settings'],{field['key']:changes[bot][field['key']]})
                after,_=_signals('GLD',bars,300,after_config)
                self.assertTrue(any(before.get(key)!=after.get(key) for key in
                                    ('entry','exit','atr','risk','units','addN','stopN')),
                                (bot,field['key']))

    def test_stop_alternatives_and_contract_stop_parameter_cannot_both_apply(self):
        from app.python_models.quant_count_studies import StudyDefinition, validate_evolution, optimizer_daily_roster
        from app.python_models.trading_contract import TradingBoundaryError
        study=StudyDefinition(name='Turtle stop conflict',ticker='SPY',bot='channel_20_10',first='2026-01-02',
            last='2026-11-30',alternatives={},budget=24,periodMode='bot_only',
            evolution={'generations':2,'population':4,'baseBots':[],
                       'parameterValues':{'stopN':3.0},'stopMultiples':[2.0]})
        with self.assertRaisesRegex(TradingBoundaryError,'instead of ATR stop'):
            validate_evolution(study,[],set(optimizer_daily_roster(
                {'botRoster':['channel_20_10']})),None)

    def test_mcp_campaign_requires_quant_and_declines_mixed_arguments(self):
        import asyncio
        from app.application_tool_error import ApplicationToolError
        from app.python_models.trading_tool_operations import quant_backtest_operation
        args=dict(projectId='p',deckId='d',_callerCardId='c',_sourceExecution={},study=dict(
            action='submit',originals=dict(tickers=['IRDM'],first='2025-12-15',last='2026-12-11')))
        with self.assertRaises(ApplicationToolError):
            asyncio.run(quant_backtest_operation(**args))
        with self.assertRaises(ApplicationToolError):
            asyncio.run(quant_backtest_operation(**args,capital=1))

    def test_default_roster_retains_three_disabled_strategies_for_explicit_research(self):
        import json
        from app.python_models.quant_count_studies import daily_bot_roster

        scope=json.loads((DATA/'scope.json').read_bytes())
        default=set(daily_bot_roster(scope))
        complete=set(daily_bot_roster(scope,include_disabled=True))
        self.assertEqual(len(default),100)
        self.assertEqual(complete-default,{'november_may_seasonal','radge_pullback_open','vcp_closing_breakout'})

    def test_account_history_recognizes_only_booked_fills_and_gross_losses(self):
        def f(day,side,price):
            return dict(session=day,side=side,orderId=day,price=price,quantity=1,tradeCost=1)
        fills=[f('2026-02-02','buy',100),f('2026-02-03','sell',92),
               f('2026-02-03','buy',150),f('2026-02-03','sell',165),f('2026-02-05','buy',200)]
        positions=[dict(closes=[fills[1]],pnl=-10),dict(closes=[fills[3]],pnl=13)]
        self.assertEqual(purchase_history(fills),[100,250,450])
        self.assertEqual(account_history(fills,positions),[
            ['2026-02-02',100,1,0,0,0],['2026-02-03',150,4,3,10,2],['2026-02-05',200,5,3,10,2]])

    def test_realized_sessions_are_sparse_and_net_all_closures_on_the_booked_day(self):
        def trade(date, pnl):
            return dict(open=dict(price=50,quantity=3),adds=[],closes=[dict(session=date)],pnl=pnl)
        self.assertEqual(realized_sessions([trade('2026-03-06',-24),trade('2026-03-02',2),trade('2026-03-06',16)]),[
            dict(session='2026-03-02',profit=2,capital=150,trades=1),
            dict(session='2026-03-06',profit=-8,capital=150,trades=2)])
        self.assertEqual(realized_sessions([]),[])

    def test_annual_investment_metrics_integrate_union_of_filled_intervals(self):
        start=datetime.fromisoformat('2026-01-01T00:00:00+00:00')
        end=datetime.fromisoformat('2026-01-08T12:00:00+00:00')
        def fill(day,side,quantity,symbol='SPY'):
            return dict(timestamp=f'2026-01-{day:02}T00:00:00+00:00',side=side,quantity=quantity,symbol=symbol)
        fills=[fill(1,'buy',2),fill(2,'buy',3),fill(2,'buy',1,'QQQ'),
               fill(3,'sell',3),fill(4,'sell',2),fill(5,'sell',1,'QQQ'),fill(8,'buy',1)]
        metrics=investment_metrics(dict(invested_dollar_days=9000,peak_commitment=5000,pnl=-125),fills,start,end)
        self.assertEqual(metrics,dict(avg_active_capital=2000,invested_days=4.5,pnl_per_1000=-25.))
        self.assertEqual(investment_metrics(dict(peak_commitment=0,pnl=0),[],start,end),
                         dict(avg_active_capital=None,invested_days=0.,pnl_per_1000=None))
        same=[fill(3,'buy',3),fill(3,'sell',3)]
        self.assertEqual(investment_metrics(dict(peak_commitment=500,pnl=5),same,start,end),
                         dict(avg_active_capital=None,invested_days=None,pnl_per_1000=10.))
        self.assertIsNone(investment_metrics(dict(peak_commitment=500,pnl=5),None,start,end)['invested_days'])

    def test_invested_days_clip_inherited_position_and_measure_elapsed_hours(self):
        start=datetime.fromisoformat('2026-11-01T00:00:00-04:00')
        end=datetime.fromisoformat('2026-11-03T00:00:00-05:00')
        opening=dict(timestamp='2026-10-30T10:00:00-04:00',quantity=1,side='buy')
        closing=dict(timestamp='2026-11-02T00:00:00-05:00',quantity=1,side='sell')
        actual=investment_metrics(dict(pnl=0,peak_commitment=100),[closing],start,end,opening_fills=[opening])
        self.assertEqual(actual,dict(avg_active_capital=None,invested_days=25/24,pnl_per_1000=0.))

    def test_commitment_includes_inherited_principal_before_the_first_new_fill(self):
        start=datetime.fromisoformat('2026-11-02T00:00:00-05:00')
        end=datetime.fromisoformat('2026-11-04T00:00:00-05:00')
        opening=dict(timestamp='2026-10-30T09:30:00-04:00',quantity=4,price=25.,side='buy',tradeCost=0.)
        closing=dict(timestamp='2026-11-03T00:00:00-05:00',quantity=4,price=32.,side='sell',tradeCost=0.)
        actual=commitment([closing],start,end,include_peak=True,opening_fills=[opening])
        self.assertEqual(actual,(50.,100.,100.))

    def test_continuing_control_compares_pnl_from_the_actual_opening_equity(self):
        study=dict(candidates=[],definition={'limits':{}},strategy={'startingCapital':100000})
        original={'entry':'original','authorization':'original','exit':'original'}
        base=dict(id='base',status='completed',phase='training',genome={'strategy':{},'policy':original},fills=[],
                  clock={'start':'2026-11-02'},startingState={'equity':108000.,'shares':40.,'fillIdentity':'matched'},
                  metrics=dict(pnl=1000.,fees=0.,peak_commitment=4000.,drawdown=0.),
                  equity=[dict(session='2026-11-30',equity=109000.)])
        candidate=deepcopy(base)
        candidate.update(id='candidate',genome={'strategy':{},'policy':{**original,'authorization':'raw'}})
        candidate['equity'][0]['equity']=110000.
        candidate['metrics']['pnl']=2000.
        self.assertTrue(study_comparisons(study,[base,candidate])['candidate']['eligibleForValidation'])
        candidate['startingState']['shares']=41.
        self.assertEqual(study_comparisons(study,[base,candidate])['candidate']['status'],'incomparable')

    def test_portfolio_validation_without_fills_reports_insufficient_activity(self):
        study=dict(portfolio=True,candidates=[],definition={'limits':{}},strategy={'startingCapital':100000})
        event=dict(id='flat',status='completed',phase='validation',fills=[],
                   clock={'end':'2026-11-30'},metrics=dict(pnl=0.,fees=0.,peak_commitment=0.,drawdown=0.),
                   equity=[dict(session='2026-11-30',equity=100000.)])
        outcome=study_comparisons(study,[event])['flat']
        self.assertEqual(outcome['status'],'validation_no_fills')
        self.assertFalse(outcome['eligibleForValidation'])
        self.assertFalse(outcome['qualified'])

    def test_count_inherits_exact_profitable_training_strategy_from_swarm(self):
        from dataclasses import asdict
        from app.python_models.quant_count_studies import StudyDefinition, retained_screen_survivors

        settings={'strategy':{'entry':{'rules':[{'indicator':'ema','length':17}]}}}
        config=dict(bot='evolved',engine='custom_indicator',settings=settings,allocation=25.)
        genome=dict(id='chosen',strategy=config,policy=asdict(CountStudyPolicy()),category='composed',genes={'baseBot':'turtle'})
        entry=dict(id='receipt',status='completed',phase='training',genome=genome,clock={'end':'2026-09-30'},
                   metrics=dict(pnl=100.,drawdown=.01,peak_commitment=25000.,fees=5.),
                   equity=[dict(session='2026-09-30',equity=100100.)],fills=[{'tradeCost':5.}])
        parent=dict(plan=dict(methodology='evolution',candidates=[],strategy={'startingCapital':100000},
            definition=dict(periodMode='bot_only',ticker='SPY',timeframe='1Day',limits={}),
            search=dict(generations=[dict(train_end='2026-09-30',parents=['chosen'])])),receipts=[entry])
        definition=StudyDefinition(name='FrogTrader',ticker='SPY',bot='turtle',first='2026-08-01',last='2026-10-31',
                                   budget=8,alternatives={},evolution={'validationStart':'2026-10-01'})
        pinned=retained_screen_survivors(parent,definition)
        self.assertEqual(pinned,{'receipt':{'strategy':config,'baseBot':'turtle','composed':True}})
        with patch.object(sys,'path',[str(DATA),*sys.path]):
            from evolve_frogtrader import next_population
        genome,=next_population(definition.model_dump()|dict(screenSurvivors=pinned,seedPolicy={'authorization':'raw'}),0,[],1)
        self.assertEqual(genome['strategy'],config)
        self.assertEqual(genome['genes']['sourceReceipt'],'receipt')
        self.assertEqual(genome['policy']['authorization'],'raw')

    def test_archived_pilot_switches_markets_and_ranks_the_selected_population(self):
        from app.python_models.quant_optimization import DesignQuery
        from app.python_models.quant_count_studies import saved_view
        from app.python_models.quant_study_archive import archive_study, completed_archive, examples
        markets=examples(completed_archive())
        self.assertEqual({entry['definition']['ticker'] for entry in markets},{'SPY','GLD','USO'})
        for entry in markets:
            ticker=entry['definition']['ticker']
            study=archive_study(entry['id'])
            query=DesignQuery(projectId='project',deckId='deck',cardId='quant',ticker=ticker,pilotOnly=True,objectives={'peak_commitment':'min','pnl':'max'})
            view=saved_view(study,query)
            self.assertEqual(set(view['marketStudies']),{'SPY','GLD','USO'})
            points=[row for row in view['rows'] if row['id'] in view['feasibleIds']]
            self.assertEqual(len(points),12 if ticker=='USO' else len(study['receipts']))
            expected=[r['id'] for r in points if not any(
                s['pnl']>=r['pnl'] and s['peak_commitment']<=r['peak_commitment'] and
                (s['pnl']>r['pnl'] or s['peak_commitment']<r['peak_commitment']) for s in points)]
            self.assertEqual(set(expected),set(view['frontier']))
            if ticker=='USO':
                single=saved_view(study,query.model_copy(update={'bot':'aroon_trend/long','profitRetention':.95}))
                self.assertTrue(all(r['bot']=='aroon_trend/long' for r in single['rows']))
                self.assertTrue(all(r['pnl']>=.95*single['references']['aroon_trend'] for r in
                                    single['rows'] if r['id'] in single['eligibleIds']))

    def test_named_role_profiles_have_exact_overlap_and_no_duplicate_forecasts(self):
        import json
        with (DATA/'scope.json').open(encoding='utf-8') as source:
            models=json.load(source)['models']
        rosters=count_profile_rosters(models)
        self.assertEqual(list(rosters),list(COUNT_PROFILE_NAMES))
        self.assertEqual([len(set(r)) for r in rosters.values()],[15,17,25])
        self.assertEqual(set(rosters['profit-17'])-set(rosters['lean-15']),{'tcn.quantiles','quantile.quantiles'})
        self.assertEqual(len(set(rosters['lean-15']+ENTRY_VOLATILITY_MODELS+EXIT_QUANTILE_MODELS)),18)

    def test_group_normalization_keeps_neutral_and_distinguishes_unknown(self):
        self.assertEqual(signed_count([(1,.6),(-1,.3),(0,.1),(None,None)]),
                         dict(raw=.3,normalized=.3,weight=1.,measured=3,unknown=1))
        self.assertIsNone(signed_count([(1,0),(None,None)])['normalized'])
        self.assertAlmostEqual(signed_count([(-1,.7),(-1,.8)])['normalized'],-1)

    def test_garch_agreement_and_opening_basis_identity_are_explicit(self):
        a,b=ENTRY_VOLATILITY_MODELS
        up=dict(status='complete',forecastVote=1,fit={'fitFactor':.6})
        down=dict(status='complete',forecastVote=-1,fit={'fitFactor':.6})
        self.assertTrue(volatility_agreement({a:up,b:up},1))
        self.assertFalse(volatility_agreement({a:up,b:down},1))
        self.assertIsNone(volatility_agreement({a:up},1))
        raw=CountStudyPolicy(authorization='raw')
        self.assertNotIn('opening_basis',raw.effective())
        self.assertEqual(replace(raw,opening_basis=EXECUTED_OPENING).effective()['opening_basis'],EXECUTED_OPENING)
        self.assertNotIn('opening_basis',CountStudyPolicy(opening_basis=EXECUTED_OPENING).effective())

    def test_raw_pyramid_strength_keeps_reference_identity_and_deduplicates_inactive_values(self):
        from app.python_models.quant_count_studies import PROFIT16_DIMENSIONS
        from app.python_models.quant_study_archive import completed_archive, studied_profile

        policy=studied_profile(completed_archive())['policy']
        reference=CountStudyPolicy(**policy)
        strengths=PROFIT16_DIMENSIONS['pyramid_strength']
        variants=list(effective_policies({'pyramid_strength':strengths},reference,PROFIT16_DIMENSIONS))
        self.assertEqual([p.pyramid_strength for p in variants],strengths)
        self.assertNotIn('pyramid_strength',CountStudyPolicy(**{**policy,'pyramid_strength':1.}).effective())
        self.assertEqual(variants[0].effective()['pyramid_strength'],0.)
        original=list(effective_policies({'pyramid_strength':strengths},CountStudyPolicy(),PROFIT16_DIMENSIONS))
        self.assertEqual(len(original),1)

    def test_ticker_evidence_distinguishes_available_replay_from_forecast_coverage(self):
        import json
        from app.python_models.quant_count_studies import StudyDefinition, ticker_evidence

        scope=json.loads((DATA/'scope.json').read_bytes())
        first,last=scope['scoredSessions'][0],scope['scoredSessions'][-1]
        study=StudyDefinition(name='Evidence check',ticker='SPY',bot=scope['botRoster'][0],
                              first=first,last=last,alternatives={},budget=2)
        saved=ticker_evidence(study,scope)
        fresh=ticker_evidence(study.model_copy(update={'ticker':'AAPL'}),scope)
        self.assertTrue(saved['countAvailable'])
        self.assertGreater(saved['cachedForecasts'],0)
        self.assertFalse(fresh['countAvailable'])
        self.assertTrue(fresh['screenAvailable'])
        self.assertEqual(fresh['replayBudget'],len(fresh['bots']))

    def test_candle_swarm_plans_without_reading_forecast_ledgers(self):
        import json
        from app.python_models.quant_count_studies import StudyDefinition, plan

        scope=json.loads((DATA/'scope.json').read_bytes())
        sessions=scope['scoredSessions']
        study=StudyDefinition(name='Bot swarm',ticker='SPY',bot=scope['botRoster'][0],first=sessions[0],
            last=sessions[-1],periodMode='bot_only',budget=3,alternatives={},evolution={'validationStart':sessions[-20]})
        with patch('app.python_models.quant_count_studies.ticker_evidence',side_effect=AssertionError('forecast ledger read')):
            result=plan(study,scope)
        self.assertEqual(result['coverage']['newForecasts'],0)
        self.assertEqual(result['definition']['budget'],len(result['candidates'])+14)

    def test_fixed_research_generation_preserves_defaults_and_sizes_the_stock_signal(self):
        import json
        from app.python_models.quant_count_studies import (
            StudyDefinition, daily_bot_roster, fixed_bot_selection, plan,
        )
        from app.python_models.option_signals import UNDERLYING

        scope=json.loads((DATA/'scope.json').read_bytes())
        sessions=scope['scoredSessions']
        ids=[*daily_bot_roster(scope,include_disabled=True),UNDERLYING]
        study=StudyDefinition(name='Original research',ticker='SPY',bot=ids[0],first=sessions[0],
            last=sessions[-1],periodMode='bot_only',budget=len(ids)+2,alternatives={},
            objectives={'pnl':'max','peak_commitment':'min'},
            evolution=dict(baseBots=ids[1:],generations=1,mutation=0,crossover=0,validationStart=sessions[-58]))
        result=plan(study,scope)
        self.assertTrue(fixed_bot_selection(result['definition'],ids))
        self.assertEqual([item['strategy']['bot'] for item in result['candidates']],ids)
        self.assertEqual(result['candidates'][-1]['strategy']['baseAllocationPercent'],scope['cashSizingStudyAllocation']*100)
        self.assertEqual(result['coverage']['newForecasts'],0)
        self.assertEqual(len(daily_bot_roster(scope)),100)
        self.assertEqual(len(ids),104)
        for update in (dict(allocations=[25]),dict(generations=2),dict(entryLengths=[10])):
            changed=study.model_copy(update={'evolution':study.evolution.model_copy(update=update)})
            self.assertFalse(fixed_bot_selection(changed.model_dump(),ids))

    def test_daily_history_ends_at_last_completed_label_and_excludes_next_session(self):
        from datetime import date
        from types import SimpleNamespace
        from app.python_models.quant_study_forecasts import daily_bars

        def bar(timestamp):
            return SimpleNamespace(timestamp=timestamp, open=10., high=11., low=9., close=10., volume=100.)

        response = SimpleNamespace(status='available', truncated=False,
                                   bars=[bar('2025-12-04T05:00:00Z'), bar('2025-12-05T05:00:00Z')])
        with patch('app.python_models.quant_study_forecasts.get_historical_bars', return_value=response) as history:
            rows = daily_bars('FSLR', date(2025, 12, 4), date(2025, 12, 5), 'sip')
        self.assertEqual(history.call_args.kwargs['end'], '2025-12-04T05:00:00+00:00')
        self.assertEqual(history.call_args.kwargs['feed'], 'sip')
        self.assertEqual([row['session'] for row in rows], ['2025-12-04'])

    def test_new_ticker_forecast_budget_separates_fit_and_kronos_leads(self):
        import json
        from app.python_models.quant_count_studies import StudyDefinition, plan

        scope=json.loads((DATA/'scope.json').read_bytes())
        bars=json.loads((DATA/'market'/'SPY-daily.json').read_bytes())['rows']
        parent={'screenBars':bars,'screenSource':'SPY','marketFeed':scope['feed']}
        study=StudyDefinition(name='Month',ticker='AAPL',bot=scope['botRoster'][0],periodMode='saved_count',
            first=bars[-20]['session'],last=bars[-1]['session'],budget=24,alternatives={'kronos':['K3','K1']},evolution={})
        coverage=plan(study,scope,parent=parent)['coverage']
        self.assertEqual((coverage['scoredForecasts'],coverage['initializationForecasts'],coverage['kronosInitializationForecasts']),
                         (360,540,6))
        self.assertEqual(coverage['newForecasts'],906)
        immediate=plan(study.model_copy(update={'alternatives':{'kronos':['K1']}}),scope,parent=parent)['coverage']
        self.assertEqual(immediate['newForecasts'],900)

    def test_exit_count_requires_two_independent_groups(self):
        for r,q,v in product((False,True),repeat=3):
            votes=dict(R=r,Q=q,V=v)
            with self.subTest(votes=votes):
                result=exit_count_decision('count_two',votes)
                self.assertEqual(result['score'],sum(votes.values()))
                self.assertEqual(result['triggered'],sum(votes.values())>=2)
                for rule,expected in [('count_rq',r and q),('count_rv',r and v),('count_qv',q and v),
                                      ('count_quantile',q)]:
                    self.assertEqual(exit_count_decision(rule,votes)['triggered'],expected)

    def test_exit_count_missing_evidence_does_not_enable_a_pair_fallback(self):
        for missing in ('R','Q','V'):
            votes=dict(R=True,Q=True,V=True)
            votes[missing]=None
            for rule in ('count_two','count_rq','count_rv','count_qv'):
                result=exit_count_decision(rule,votes)
                self.assertFalse(result['triggered'])
                self.assertIsNone(result['score'])
                self.assertEqual(result['missing'],[missing])
        self.assertTrue(exit_count_decision('count_quantile',dict(R=None,Q=True,V=None))['triggered'])
        self.assertFalse(exit_count_decision('count_quantile',dict(R=True,Q=None,V=True))['triggered'])

    def test_exit_probability_and_closing_quantile_invert_by_position(self):
        self.assertTrue(position_reversal(1,1,.4,.35))
        self.assertFalse(position_reversal(-1,1,.4,.35))
        self.assertTrue(position_reversal(-1,-1,.4,.35))
        self.assertFalse(position_reversal(1,-1,.4,.35))
        self.assertIsNone(position_reversal(1,1,.4,None))
        self.assertTrue(adverse_closing_quantile(1,100,95,103,5))
        self.assertFalse(adverse_closing_quantile(-1,100,95,103,5))
        self.assertTrue(adverse_closing_quantile(-1,100,97,106,5))
        self.assertIsNone(adverse_closing_quantile(-1,100,108,106,5))

    def test_saved_exit_count_compares_against_the_raw_pyramid_control(self):
        def event(key,pnl,valid=0,exits=0):
            return dict(id=key,status='completed',clock={'start':'a','end':'b'},fills=[],
                equity=[dict(session='2026-11-02',equity=100000+pnl)],
                metrics=dict(pnl=pnl,drawdown=0,peak_commitment=100,fees=0,count_exits=exits,minimum_cash=0),
                exitCountSummary={'valid':valid})
        raw=CountStudyPolicy(authorization='raw',kronos='K3')
        plan=dict(exitCountStudy={'study':True},baselineId='control',strategy={'startingCapital':100000},
          definition={'limits':{'minimum_cash':(0,None)}},candidates=[
              dict(id='control',policy=raw.effective()),
              dict(id='exit',policy=replace(raw,exit='count_two').effective())])
        base=event('control',100)
        self.assertEqual(study_comparisons(plan,[base,event('exit',120)])['exit']['status'],'exit_evidence_insufficient')
        result=study_comparisons(plan,[base,event('exit',120,valid=8,exits=1)])['exit']
        self.assertEqual(result['incrementalNetProfit'],20)
        self.assertTrue(result['eligibleForValidation'])
        self.assertFalse(study_comparisons(plan,[base,event('exit',100,valid=8,exits=1)])['exit']['eligibleForValidation'])

    def test_profit_screen_requires_a_valid_profitable_matched_original(self):
        def evaluation(pnl):
            return dict(id=str(pnl),status='completed',clock={'start':'a','end':'b'},fills=[],
                        equity=[dict(session='2026-11-02',equity=100000+pnl)],
                        metrics=dict(pnl=pnl,drawdown=0,peak_commitment=100,fees=0))
        def review(original, candidate, **kwargs):
            return compare_profit(original,candidate,capital=100000,limits=kwargs.pop('limits',{}),**kwargs)
        for base in (-10,0):
            self.assertEqual(review(evaluation(base),evaluation(15))['status'],'baseline_failed')
        self.assertEqual(review(None,evaluation(15))['status'],'baseline_missing')
        self.assertEqual(review({'status':'failed','reason':'Bar unavailable'},evaluation(15))['reason'],'Bar unavailable')
        self.assertEqual(review(evaluation(10),evaluation(10))['status'],'no_improvement')
        self.assertEqual(review(evaluation(10),evaluation(9))['status'],'no_improvement')
        advance=review(evaluation(10),evaluation(10.0001))
        self.assertTrue(advance['eligibleForValidation'])
        self.assertFalse(advance['qualified'])
        self.assertEqual(review(evaluation(10),evaluation(11),limits={'peak_commitment':(None,90)})['status'],'constraint_failed')
        plan=dict(strategy={'startingCapital':100000},definition={'limits':{}},
                  candidates=[dict(id='10',policy={'entry':'original','exit':'original','authorization':'original'}),
                              dict(id='11',policy={'entry':'original','exit':'original','authorization':'raw'})])
        changed=evaluation(11)|{'clock':{'start':'different','end':'b'}}
        self.assertEqual(study_comparisons(plan,[evaluation(10),changed])['11']['status'],'incomparable')

    def test_fitness_minutes_and_explicit_latest_allocation(self):
        sys.path.insert(0,str(DATA))
        try:
            from research_evidence import weighted_groups
            rows=[(f'2026-11-02T00:{minute:02}:00+00:00',correct) for minute,correct in [(0,False),(15,True),(30,True)]]
            minute_weights=dict(weighted_groups([rows],15,unit='minutes'))
            self.assertAlmostEqual(minute_weights[rows[0]],1/7)
            self.assertAlmostEqual(minute_weights[rows[-1]],4/7)
            explicit=dict(weighted_groups([rows],15,unit='minutes',latest_share=1/3))
            self.assertAlmostEqual(explicit[rows[-1]],1/3)
            self.assertAlmostEqual(explicit[rows[0]],2/9)
            self.assertAlmostEqual(sum(explicit.values()),1)
            self.assertEqual(weighted_groups([[rows[-1]]],15,latest_share=1/3),[(rows[-1],1.)])
        finally:
            sys.path.remove(str(DATA))

    def test_evolution_samples_only_allowed_components_and_preserves_original(self):
        from unittest.mock import patch
        from app.python_models.workbench_bots import BotSettings
        sys.path.insert(0,str(DATA))
        try:
            import evolve_frogtrader as evo
            def config(bot):
                return dict(bot=bot,engine=bot,settings=BotSettings().model_dump(mode='json'),allocation=None)
            d=dict(bot='ema_crossover',ticker='SPY',alternatives={'authorization':['original','raw']},
                   objectives={'pnl':'max'},limits={},evolution=dict(population=4,tournament=2,seed=443,mutation=.5,crossover=.8,
                   entrySources=[],exitSources=['donchian_breakout'],entryLengths=[32],exitLengths=[]))
            with patch.object(evo.runs,'baseline_config',side_effect=config):
                g=evo.next_population(d,0,[],4)
                self.assertEqual({x['category'] for x in g},set(evo.CLASSES))
                self.assertEqual(len({x['id'] for x in g}),4)
                self.assertEqual(g[0]['strategy'],config('ema_crossover'))
                self.assertEqual(g[2]['strategy']['settings']['strategy']['exit']['rules'][0]['indicator'],'donchian')
                self.assertEqual([e['id'] for e in g],[e['id'] for e in evo.next_population(d,0,[],4)])
                d['evolution']['entrySources']=[];d['evolution']['exitSources']=[];d['evolution']['entryLengths']=[]
                self.assertTrue(all(x['strategy']==config('ema_crossover') for x in evo.next_population(d,0,[],4)))
        finally: sys.path.remove(str(DATA))
    def test_objectives_constraints_and_ties_control_parent_selection(self):
        sys.path.insert(0,str(DATA))
        try:
            import evolve_frogtrader as evo
            records=[dict(genome={'id':name},status='completed',metrics={'pnl':pnl,'peak_commitment':capital})
                     for name,pnl,capital in [('small',8,20),('large',12,80),('wasteful',7,90)]]
            def select(objectives,limits):
                return [r['genome']['id'] for r in evo.select_parents(evo.selectable(records,objectives,limits),1,include_zero_fills=True)]
            self.assertEqual(select({'pnl':'max'},{}),['large'])
            self.assertEqual(select({'peak_commitment':'min'},{}),['small'])
            self.assertEqual(select({'pnl':'max'},{'peak_commitment':(None,50)}),['small'])
            self.assertEqual({r['genome']['id'] for r in next(evo.fronts(evo.selectable(records,{'pnl':'max','peak_commitment':'min'},{})))},{'large','small'})
        finally:
            sys.path.remove(str(DATA))
    def test_training_objectives_change_offspring_but_validation_rows_never_do(self):
        sys.path.insert(0,str(DATA))
        try:
            import evolve_frogtrader as evo
            records=[
                dict(genome={'id':'profit','genes':{'x':0}},status='completed',metrics={'pnl':10.,'risk':5.}),
                dict(genome={'id':'safer','genes':{'x':1}},status='completed',metrics={'pnl':9.,'risk':1.}),
            ]
            definition={'ticker':'SPY','evolution':{'seed':443,'population':1,'tournament':2,
                                                     'crossover':0,'mutation':0},'limits':{}}
            def run(objectives,extra=()):
                return evo.breed_population(dict(definition,objectives=objectives),{'x':[0,1]},[],1,
                    [*records,*extra],1,lambda genes,parents:{'id':'child-'+str(genes['x']),'genes':dict(genes),'parents':parents})
            profit=run({'pnl':'max'})
            self.assertEqual(profit[0]['genes'],{'x':0})
            self.assertEqual(profit[0]['parents'],['profit'])
            self.assertEqual(run({'risk':'min'})[0]['genes'],{'x':1})
            holdout=dict(records[1],phase='validation',genome={'id':'held-out','genes':{'x':1}},
                         metrics={'pnl':100.,'risk':0.})
            self.assertEqual(run({'pnl':'max'},[holdout]),profit)
            self.assertEqual(run({'pnl':'max'}),profit)
        finally:
            sys.path.remove(str(DATA))
    def test_split_front_crowding_keeps_extremes_and_a_default_search_value_adds_no_candidate(self):
        from app.python_models.indicator_bot_rules import STARTER_BOT
        from app.python_models.quant_count_studies import StudyDefinition
        sys.path.insert(0,str(DATA))
        try:
            import evolve_frogtrader as evo
            records=[dict(genome={'id':name},status='completed',
                          metrics={'pnl':pnl,'risk':risk})
                     for name,pnl,risk in [('a',10.,1.),('b',8.,4.),('c',1.,10.)]]
            selected=evo.selectable(records,{'pnl':'max','risk':'max'}, {})
            first=next(evo.fronts(selected))
            self.assertEqual({row['genome']['id'] for row in first},{'a','b','c'})
            survivors=evo.select_parents(selected,2,include_zero_fills=True)
            self.assertEqual([row['genome']['id'] for row in survivors],['a','c'])
            study=StudyDefinition(name='Default search duplicate',ticker='SPY',bot=STARTER_BOT,first='2025-01-02',
                last='2026-11-30',alternatives={},budget=24,periodMode='bot_only',
                evolution={'generations':1,'population':4,'baseBots':[],
                           'parameterAlternatives':{'emaFast':[12,13]}})
            children=evo.next_population(study.model_dump(),0,[],4)
            self.assertEqual(len(children),2)
            self.assertEqual(len({child['id'] for child in children}),2)
            self.assertEqual({child['parameters']['emaFast'] for child in children},{12,13})
        finally:
            sys.path.remove(str(DATA))
    def test_inactive_choices_do_not_charge_another_slot(self):
        original=CountStudyPolicy()
        other=replace(original,kronos='K1',pyramid_sensitivity=2,exit_sensitivity=.5,volatility_strength=.2,fit_window=45,half_life=7.5)
        self.assertEqual(original.effective(),other.effective())
        raw=replace(original,authorization='raw')
        self.assertEqual(raw.effective(),replace(raw,pyramid_sensitivity=2).effective())
        self.assertNotEqual(raw.effective(),replace(raw,kronos='K1').effective())
        self.assertNotEqual(replace(raw,authorization='adaptive').effective(),
                            replace(raw,authorization='adaptive',pyramid_sensitivity=2).effective())

    def test_calendar_and_equal_weight_policies_ignore_inactive_numeric_choices(self):
        variants = list(effective_policies({
            'add_window':[15,30,45], 'half_life':[7.5,15,30], 'fit_window':[15,30,45],
            'authorization':['original','adaptive'], 'directional_fit':['T2'], 'directional_weight':['equal'],
            'add_history':['T2'], 'add_weight':['equal'], 'add_half_life':[7.5,15,30],
        }))
        self.assertEqual([p.authorization for p in variants],['original','adaptive'])
        self.assertEqual(variants[1].effective(),replace(variants[1],half_life=30,fit_window=45,add_window=45).effective())
        self.assertNotEqual(variants[1].effective(),replace(variants[1],add_weight='decay').effective())

    def test_threshold_scores_first_crossing_per_position_after_resolution(self):
        sys.path.insert(0,str(DATA))
        try:
            from policy_experiments import economic_threshold
            def timestamp(day):
                return f'2026-01-{day:02}T21:00:00+00:00'
            def opportunity(episode, decision, resolved, count, payoff):
                return dict(episode=episode,cutoff=timestamp(decision),resolvedAt=timestamp(resolved),count=count,benefit=payoff)
            observations = [
                opportunity('first',2,8,-.7,.1), opportunity('first',3,8,-1.2,.2),
                opportunity('second',9,12,-1.4,.1), opportunity('third',13,16,-.7,-.1),
                opportunity('fourth',19,27,-1.2,-10.),
            ]
            args=(observations,'exit','R30','equal','reference','2026-01-21',timestamp(20),None)
            result=economic_threshold(*args)
            self.assertEqual((result['value'],result['positions'],result['eligible']),(-1.2,2,4))
            self.assertAlmostEqual(result['score'],.075)
            self.assertAlmostEqual(result['scoreWithoutBestPosition'],.025)
            self.assertEqual(economic_threshold(*args,window=2)['status'],'unsupported')
        finally:
            sys.path.remove(str(DATA))

    def test_public_backtest_keeps_calendar_limit(self):
        from app.application_tool_error import ApplicationToolError
        from app.python_models.trading_backtest import _inputs
        args=('channel_20_10',['SPY'],'2023-10-02','2025-12-01',100000,5,0)
        with self.assertRaises(ApplicationToolError):
            _inputs(*args)
        self.assertEqual(str(_inputs(*args,completed_window=True,continuous_bot_history=True)[1]),'2023-10-02')

    def test_locked_parent_does_not_change_or_alias(self):
        sys.path.insert(0,str(DATA))
        try:
            import evolve_frogtrader as evo
            parent={'strategy':{'engine':'buy_and_hold','bot':'buy_and_hold','settings':{},'allocation':None}}
            donor={'strategy':{'engine':'channel_20_10','bot':'channel_20_10','settings':{},'allocation':None}}
            original=deepcopy(parent)
            child=evo.crossover(parent,donor,random.Random(1),locked_strategy=True)
            evo.mutate(child,random.Random(1),locked_strategy=True)
            self.assertEqual(child,original['strategy'])
            self.assertIsNot(child['settings'],parent['strategy']['settings'])
            self.assertIsNone(evo.crossover(parent,donor,random.Random(1)))
            self.assertEqual(parent,original)
        finally:
            sys.path.remove(str(DATA))

    def test_capital_uses_time_at_each_open_cost_basis(self):
        def at(h): return datetime(2026,1,5,h,tzinfo=timezone.utc)
        def fill(h,side,price): return dict(timestamp=at(h).isoformat(),side=side,price=price,quantity=1,tradeCost=1)
        # 0 for one hour, 100 for two, 300 for one, 200 for two. Net cash drawn peaks at 302.
        self.assertEqual(commitment([fill(10,'buy',100),fill(12,'buy',200),fill(13,'sell',150)],at(9),at(15)),(150.,302.))
        self.assertEqual(commitment([],at(9),at(15)),(0.,0.))
