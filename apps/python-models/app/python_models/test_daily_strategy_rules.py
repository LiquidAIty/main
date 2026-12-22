# Entity: Trading
# Relationship: Checks daily strategy registration, dated signals, and prefix-only equivalence through the existing rule evaluator.

from unittest import TestCase

import numpy as np
import pandas as pd

from app.python_models.daily_strategy_rules import DAILY_RULES, daily_signal
from app.python_models.indicator_bot_rules import (
    IndicatorRule, RuleGroup, STARTER_BOT, StrategyRules, TEMPLATES, apply_template_parameters,
    evaluate, registered_daily_config, validate_template_parameters,
)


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

    def test_swing_starter_registers_executable_composite_rules_and_causal_readings(self):
        from app.python_models.trading_backtest import CARD_BACKTEST_BOTS, strategy_registry
        registry = strategy_registry()
        registered = registry[STARTER_BOT]
        self.assertEqual(registered['family'], 'swing')
        self.assertEqual(registered['timeframe'], '1Day')
        self.assertTrue(registered['cardBacktest'])
        self.assertIn(STARTER_BOT, CARD_BACKTEST_BOTS)
        self.assertIn('parameters', registered)
        self.assertEqual(registered['name'], 'Swing Starter · Trend / VWAP Reclaim')

        cfg = registered_daily_config(STARTER_BOT)
        rules = StrategyRules.model_validate(cfg['settings']['strategy'])
        self.assertEqual(rules.entry.match, 'all')
        self.assertEqual(rules.exit.match, 'any')
        self.assertFalse(rules.atrStop)
        self.assertFalse(rules.pyramid)
        self.assertEqual(rules.short.rules, [])
        self.assertEqual([rule.indicator for rule in rules.entry.rules],
                         ['ema', 'sma', 'macd', 'macd_histogram', 'bollinger_middle', 'anchored_vwap'])
        self.assertEqual([rule.indicator for rule in rules.exit.rules],
                         ['macd', 'bollinger_middle', 'anchored_vwap', 'atr_stop'])

        index = pd.bdate_range('2023-01-02', periods=420, tz='UTC')
        t = np.arange(len(index), dtype=float)
        rng = np.random.default_rng(37)
        close = 100 + .08 * t + 7 * np.sin(t / 9) + 3 * np.sin(t / 31)
        open_price = close - .15 + rng.normal(0, .3, len(index))
        frame = pd.DataFrame(dict(open=open_price, high=np.maximum(open_price, close) + 1.2,
                                  low=np.minimum(open_price, close) - 1.1, close=close,
                                  volume=1_200_000 + 250_000 * np.sin(t / 5)), index=index)
        bars = [dict(timestamp=stamp.isoformat(), availableAfter=(stamp + pd.Timedelta(hours=20)).isoformat(), **row)
                for stamp, row in zip(index, frame[['open','high','low','close','volume']].to_dict('records'))]
        groups = (rules.entry, rules.exit, RuleGroup(rules=rules.indicators))
        int(full_readings := evaluate(groups, bars, 3.0)[1].get('EMA 26', {}).get('value'))
        prefix_matches, prefix_readings = evaluate(groups, bars[:-1], 3.0)
        self.assertTrue(any('Anchored VWAP' in label for label in prefix_readings))
        self.assertTrue(all(reading['value'] is not None for reading in prefix_readings.values()))
        from app.python_models.indicator_bot_rules import indicator_reader_for
        full_reader = indicator_reader_for(bars, 3.0)
        prefix_reader = indicator_reader_for(bars[:-1], 3.0)
        full_line = full_reader(rules.entry.rules[5])[2]
        prefix_line = prefix_reader(rules.entry.rules[5])[2]
        self.assertEqual(full_line.iloc[-2], prefix_line.iloc[-1])

    def test_swing_starter_parameter_schema_applies_and_rejects_invalid_values(self):
        rules = StrategyRules.model_validate(TEMPLATES[STARTER_BOT]['template'])
        tuned = apply_template_parameters(STARTER_BOT, rules, {
            'macdFast': 8, 'macdSignal': 7, 'bollingerWindow': 18,
            'bollingerStdev': 2.2, 'vwapTolerance': 0.25, 'atrMultiple': 1.5,
        })
        self.assertEqual(tuned.entry.rules[2].fastLength, 8)
        self.assertEqual(tuned.entry.rules[2].signalLength, 7)
        self.assertEqual(tuned.entry.rules[3].fastLength, 8)
        self.assertEqual(tuned.exit.rules[0].signalLength, 7)
        self.assertEqual(tuned.entry.rules[4].length, 18)
        self.assertEqual(tuned.indicators[0].length, 18)
        self.assertEqual(tuned.entry.rules[5].level, 0.25)
        self.assertEqual(tuned.exit.rules[2].level, 0.25)
        self.assertEqual(tuned.exit.rules[3].level, 1.5)
        self.assertIsNone(validate_template_parameters(STARTER_BOT, {'emaFast': 20}))
        self.assertIn('greater than', validate_template_parameters(STARTER_BOT, {'emaFast': 20, 'emaSlow': 18}))
        self.assertIn('between', validate_template_parameters(STARTER_BOT, {'vwapTolerance': 3}))
