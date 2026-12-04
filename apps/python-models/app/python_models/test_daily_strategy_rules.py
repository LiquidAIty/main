# Entity: Trading
# Relationship: Checks daily strategy registration, dated signals, and prefix-only equivalence through the existing rule evaluator.

from unittest import TestCase

import numpy as np
import pandas as pd

from app.python_models.daily_strategy_rules import DAILY_RULES, daily_signal
from app.python_models.indicator_bot_rules import IndicatorRule, StrategyRules, evaluate, registered_daily_config


class DailyStrategyRulesTests(TestCase):
    def test_registered_strategies_use_completed_prefix(self):
        index=pd.bdate_range('2021-01-04',periods=430,tz='America/New_York')
        t=np.arange(len(index))
        close=95+.045*t+8*np.sin(t/7)+5*np.sin(t/36)
        close[365:390]=110+.2*np.sin(t[365:390])
        close[390]=115
        close[402:407]=[115,111,116,121,115]
        data=pd.DataFrame(dict(open=close-.25,high=close+1,low=close-1,close=close,volume=1000+t+150*np.sin(t/3)),index=index)
        for key in DAILY_RULES:
            with self.subTest(key=key):
                cfg=registered_daily_config(key)
                rules=StrategyRules.model_validate(cfg['settings']['strategy'])
                values=daily_signal(data,rules.entry.rules[0])
                self.assertTrue(set(values.unique())<={-1,0,1})
                if key not in {'confirmed_hikkake','anchored_volume_reclaim','full_gap_persistence','daily_weekly_rsi_agreement',
                               'mass_index_reversal','synthetic_volatility_recovery','preholiday_exposure','november_may_seasonal'}:
                    self.assertTrue((values>0).any())
                    self.assertTrue((values<0).any())
                for through in (209,301,430):
                    prefix=data.iloc[:through]
                    self.assertEqual(values.iloc[through-1],daily_signal(prefix,rules.entry.rules[0]).iloc[-1])
                    bars=prefix.assign(timestamp=prefix.index).to_dict('records')
                    observed,_=evaluate([rules.entry,rules.exit],bars,3)
                    self.assertEqual(observed,[bool(values.iloc[through-1]>0),bool(values.iloc[through-1]<0)])

    def test_percentage_filter_threshold_changes_signal(self):
        data=pd.DataFrame({'close':[100.,95.,98.,101.,99.,96.]})
        def readings(percent):
            rule=IndicatorRule(indicator='percentage_reversal_filter',comparison='above',level=percent)
            return daily_signal(data,rule).tolist()
        self.assertEqual(readings(2),[-1,-1,1,1,1,-1])
        self.assertEqual(readings(5),[-1,-1,-1,1,1,1])

    def test_failed_break_requires_the_second_close(self):
        data=pd.DataFrame(dict(close=[100.,95.,102.,109.,101.],high=[101.,96.,103.,110.,102.],
                               low=[99.,94.,101.,108.,100.]))
        rule=IndicatorRule(indicator='two_day_false_break',comparison='above',length=2)
        self.assertEqual(daily_signal(data,rule).tolist(),[0,0,1,0,-1])
