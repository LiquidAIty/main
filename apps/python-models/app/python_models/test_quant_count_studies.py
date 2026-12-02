# Entity: Trading
# Relationship: Verifies effective study identity, strategy locks and elapsed-time capital accounting against independent expectations.

import random
import sys
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from unittest import TestCase

from app.python_models.quant_count_studies import DATA
from app.python_models.quant_study_policy import CountStudyPolicy
from app.python_models.quant_study_runner import commitment


class QuantStudyTests(TestCase):
    def test_inactive_choices_do_not_charge_another_slot(self):
        original=CountStudyPolicy()
        other=replace(original,kronos='K1',pyramid_sensitivity=2,exit_sensitivity=.5,volatility_strength=.2,fit_window=45,half_life=7.5)
        self.assertEqual(original.effective(),other.effective())
        raw=replace(original,authorization='raw')
        self.assertEqual(raw.effective(),replace(raw,pyramid_sensitivity=2).effective())
        self.assertNotEqual(raw.effective(),replace(raw,kronos='K1').effective())
        self.assertNotEqual(replace(raw,authorization='adaptive').effective(),
                            replace(raw,authorization='adaptive',pyramid_sensitivity=2).effective())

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
