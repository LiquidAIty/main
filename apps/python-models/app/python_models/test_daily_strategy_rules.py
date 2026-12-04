# Entity: Trading
# Relationship: Checks daily strategy registration, dated signals, and prefix-only equivalence through the existing rule evaluator.

from unittest import TestCase

import numpy as np
import pandas as pd

from app.python_models.daily_strategy_rules import DAILY_RULES, daily_signal
from app.python_models.indicator_bot_rules import IndicatorRule, StrategyRules, evaluate, registered_daily_config


class DailyStrategyRulesTests(TestCase):
    def test_registered_strategies_use_completed_prefix(self):
        index=pd.bdate_range('2021-01-04',periods=640,tz='America/New_York')
        t=np.arange(len(index))
        rng=np.random.default_rng(698)
        close=95+.045*t+8*np.sin(t/7)+5*np.sin(t/36)
        close[365:390]=110+.2*np.sin(t[365:390])
        close[390]=115
        close[402:407]=[115,111,116,121,115]
        close[423:430]=[128,127,126,125,124,123,130]
        open_price=close-.2-.35*np.sin(t/3)+rng.normal(0,.3,len(t))
        data=pd.DataFrame(dict(open=open_price,high=np.maximum(close,open_price)+rng.uniform(.4,1.2,len(t)),
                               low=np.minimum(close,open_price)-rng.uniform(.4,1.2,len(t)),close=close,
                               volume=1000+t+150*np.sin(t/3)),index=index)
        for key in DAILY_RULES:
            with self.subTest(key=key):
                cfg=registered_daily_config(key)
                rules=StrategyRules.model_validate(cfg['settings']['strategy'])
                values=daily_signal(data,rules.entry.rules[0])
                self.assertTrue(set(values.unique())<={-1,0,1})
                if key not in {'confirmed_hikkake','anchored_volume_reclaim','full_gap_persistence','daily_weekly_rsi_agreement',
                               'mass_index_reversal','synthetic_volatility_recovery','preholiday_exposure','november_may_seasonal',
                               'darvas_closing_box','kaufman_wide_range','weinstein_weekly_breakout','vcp_closing_breakout',
                               'katsanos_fve_divergence','dual_thrust_close','ta4j_cci_correction','ta4j_macdv_momentum'}:
                    self.assertTrue((values>0).any(),key)
                    self.assertTrue((values<0).any(),key)
                for through in (209,301,430,640):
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

    def test_three_day_high_low_needs_both_price_extremes(self):
        close = np.r_[np.arange(80., 120., .2), [120., 119., 118., 117., 123.]]
        data = pd.DataFrame(dict(close=close, high=close+1, low=close-1))
        rule = IndicatorRule(indicator='connors_three_day_high_low', comparison='above', length=3)
        self.assertEqual(daily_signal(data, rule).iloc[-5:].tolist(), [-1, 0, 0, 1, -1])
        data.loc[data.index[-2], 'high'] = data.high.iloc[-3] + .1
        self.assertEqual(daily_signal(data, rule).iloc[-2], 0)

    def test_laguerre_lookback_changes_actual_decisions(self):
        t = np.arange(150.)
        data = pd.DataFrame(dict(close=105 + .03*t + 3*np.sin(t/4) + 2*np.sin(t/11)))
        short = IndicatorRule(indicator='ehlers_laguerre_filter_cross', comparison='above', length=9)
        slow = short.model_copy(update={'length': 19})
        self.assertTrue((daily_signal(data, short) != daily_signal(data, slow)).any())

    def test_darvas_waits_for_completed_box_before_breakout(self):
        close = [98.] * 252 + [105., 103., 102., 101., 97., 99., 100., 101., 106., 94.]
        data = pd.DataFrame(dict(close=close, high=np.array(close)+.5, low=np.array(close)-.5))
        rule = IndicatorRule(indicator='darvas_closing_box', comparison='above', length=3)
        self.assertEqual(daily_signal(data, rule).iloc[-10:].tolist(), [0, 0, 0, 0, 0, 0, 0, 0, 1, -1])

    def test_dual_thrust_bands_use_only_earlier_ranges(self):
        data=pd.DataFrame(dict(open=[100.]*6,high=[101.]*4+[104.,101.],low=[99.]*5+[94.],
                               close=[100.]*4+[103.,95.]))
        rule=IndicatorRule(indicator='dual_thrust_close',comparison='above',length=4,level=.5)
        self.assertEqual(daily_signal(data,rule).tolist(),[0,0,0,0,1,-1])
