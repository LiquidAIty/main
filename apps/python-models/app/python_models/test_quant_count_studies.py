# Entity: Trading
# Relationship: Verifies effective study identity, strategy locks and elapsed-time capital accounting against independent expectations.

import random
import sys
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from unittest import TestCase

from app.python_models.quant_count_studies import DATA, effective_policies
from app.python_models.quant_study_policy import CountStudyPolicy
from app.python_models.quant_study_runner import commitment


class QuantStudyTests(TestCase):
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
