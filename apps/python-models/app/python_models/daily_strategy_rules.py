# Entity: Automated Trading Bots
# Relationship: Defines source-attributed executable daily signal rules consumed by the shared indicator bot evaluator.
# Entity: Trading
# Relationship: Defines source-attributed single-instrument daily signal rules for the shared indicator bot evaluator.

from functools import lru_cache
from math import cos, exp, isfinite, pi, sin, sqrt

import numpy as np
import pandas as pd


# Parameters here are rule inputs. Trade sizing, fees, orders and stops belong to the existing simulator.
DAILY_RULES = {
    'double_seven_pullback': ('Double Seven pullback','Mean reversion',7,0,
        'Buy a closing low above the 200-day SMA. Exit at the rolling closing high.',
        'https://github.com/fja05680/pinkfish/tree/master/examples/strategies/double-7s'),
    'displaced_ma_ribbon': ('Displaced moving-average ribbon','Trend',15,5,
        'Six successively delayed SMA readings must be strictly rising to enter and falling to exit.',
        'https://github.com/QuantConnect/Lean/blob/master/Algorithm.Python/DisplacedMovingAverageRibbon.py'),
    'monthly_sma_timing': ('Month-end moving-average timing','Trend',10,0,
        'At the final exchange session of the month compare its close with the average of completed monthly closes.',
        'https://github.com/fja05680/pinkfish/tree/master/examples/strategies/monthly-sma'),
    'percentage_reversal_filter': ('Percentage reversal filter','Price action',20,2,
        'Enter on a percentage recovery from the running low. Exit on a percentage decline from the subsequent running high.',
        'https://eprints.lse.ac.uk/119144/1/dp303.pdf'),
    'wave_trend_turn': ('WaveTrend oscillator turn','Mean reversion',21,20,
        'Trade a WaveTrend 10/length oscillator crossing its four-bar signal at opposing extremes; long/cash closing-signal adaptation.',
        'https://github.com/casoon/pine-scripts/tree/main/strategies/wavetrend'),
    'chandelier_close_flip': ('Chandelier close flip','Volatility',30,4.5,
        'Use ratcheting closing-extreme ATR bands. Enter or exit when the close breaks the prior opposing band; long/cash adaptation.',
        'https://github.com/casoon/pine-scripts/tree/main/strategies/chandelier_flip_radar'),
    'compressed_channel_break': ('Compressed channel breakout','Breakout',20,5,
        'Require a narrow prior closing-price channel, then a higher closing breakout. Exit below the previous channel low.',
        'https://eprints.lse.ac.uk/119144/1/dp303.pdf'),
    'rsi_pivot_divergence': ('Confirmed RSI pivot divergence','Reversal',14,7,
        'Enter on a confirmed lower price pivot with higher RSI. Exit on the corresponding bearish divergence.',
        'https://github.com/casoon/pine-scripts/blob/main/strategies/oscillator_divergence_zones/oscillator_divergence_zones_strategy.pine'),
    'negative_volume_regime': ('Negative Volume Index regime','Volume',20,0,
        'Compound price returns on lower-volume sessions. Hold when the index is above its exponential average.',
        'https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/nvi'),
    'ease_of_movement_zero': ('Ease of Movement zero crossing','Volume',14,0,
        'Enter when the smoothed volume-adjusted midpoint movement crosses above zero. Exit on a crossing below zero.',
        'https://ta-lib.org/functions/emv'),
    'two_day_false_break': ('Two-day false-break reversal','Price action',2,0,
        'After closing below a previous low, enter on a close above the breakdown bar’s high. Exit on the symmetric failed upside break.',
        'https://tradingmarkets.com/recent/Predicting_Stock_Direction_with_the_False_Break_Buy_and_Sell_Pattern-678213'),
    'confirmed_hikkake': ('Confirmed Hikkake','Price action',3,0,
        'After an inside bar breaks one way, require a close through the opposite inside-bar boundary within the confirmation window.',
        'https://www.chesler.us/resources/articles/TechAnalyst_Nov04.pdf'),
    'anchored_volume_reclaim': ('Anchored volume-weighted price reclaim','Volume',20,0,
        'Anchor the daily volume-weighted typical price to the highest-volume completed session in the lookback and trade crossings of the same anchor.',
        'https://www.tradingview.com/support/solutions/43000652199-vwap-auto-anchored/'),
    'full_gap_persistence': ('Full-gap persistence','Price action',5,0,
        'Enter after a bullish gap above the previous high survives the full session. Exit when the close fills the gap or the holding window expires.',
        'https://pmc.ncbi.nlm.nih.gov/articles/PMC10017064/'),
    'daily_weekly_rsi_agreement': ('Daily and weekly RSI agreement','Momentum',30,70,
        'Require completed weekly RSI above daily RSI, both above threshold, with the moving averages aligned. Exit below 98% of SMA(10).',
        'https://github.com/kernc/backtesting.py/blob/master/doc/examples/Multiple%20Time%20Frames.py'),
    'preholiday_exposure': ('Preholiday session exposure','Seasonal',2,0,
        'Schedule ownership from the open before a known weekday exchange holiday until the next available open.',
        'https://doi.org/10.1111/j.1540-6261.1990.tb03731.x'),
    'november_may_seasonal': ('November to May exposure','Seasonal',2,0,
        'Enter at the first regular November open and exit at the first regular May open.',
        'https://github.com/fja05680/pinkfish/tree/master/examples/strategies/sell-in-may'),
    'mass_index_reversal': ('Mass Index reversal','Volatility',25,27,
        'Arm on a high range-ratio reading. On its contraction below the release level, trade a reversal of the prevailing price trend.',
        'https://store.traders.com/v10939tradti.html'),
    'synthetic_volatility_recovery': ('Synthetic volatility recovery','Volatility',22,95,
        'After a peak-to-low volatility spike, enter when the measure falls through the prior trailing percentile and exit after five sessions.',
        'https://www.x-trader.net/wp-content/uploads/2022/01/VIXFix.pdf'),
    'connors_three_day_high_low': ('Three-Day High/Low','Mean reversion',3,0,
        'Enter after consecutive lower daily highs and lows below the five-day SMA and above the 200-day SMA. Exit above the five-day SMA. Next-open long variant.',
        'https://hpetff.s3.amazonaws.com/High_Probability_ETF_Trading_For_All_2.6.pdf'),
    'connors_multiple_days_down': ('Multiple Days Down','Mean reversion',5,4,
        'Require four lower closes in five comparisons below the five-day SMA and above the 200-day SMA. Exit above the five-day SMA. Next-open long variant.',
        'https://tradingmarkets.com/recent/high_probability_etf_trading_strategies_up_days_down_days_in_ewy_kre_vnq-640098'),
    'connors_r3': ('R3 pullback','Mean reversion',2,10,
        'Above the 200-day SMA, require three falling Wilder RSI readings starting below 60 and finishing below 10. Exit on RSI above 70. Next-open long variant.',
        'https://hpetff.s3.amazonaws.com/High_Probability_ETF_Trading_For_All_2.6.pdf'),
    'radge_pullback_open': ('Radge pullback at the open','Mean reversion',3,0,
        'Require consecutive lower lows above the 100-day SMA and below the five-day SMA. Exit after a higher close. Published next-open single-symbol variant.',
        'https://alvarezquanttrading.com/blog/simple-ideas-for-a-mean-reversion-strategy-with-good-results-part-2/'),
    'alvarez_pullback_open': ('Alvarez RSI pullback at the open','Mean reversion',2,40,
        'Single-symbol adaptation of the next-open study. Require RSI below 15 above a rising 100-day SMA. Exit on RSI above 40. Omits the SPX and universe filters.',
        'https://alvarezquanttrading.com/blog/mean-reversion-entry-timing/'),
    'ehlers_reflex_turn': ('Reflex zero crossing','Cycle',20,0,
        'Daily long/cash strategy using the zero crossing of Ehlers’ detrended Reflex oscillator.',
        'https://traders.com/Documentation/FEEDbk_docs/2020/02/TradersTips.html'),
    'ehlers_trendflex_cross': ('TrendFlex crossover','Trend',50,0,
        'A 20-bar TrendFlex crosses a slower TrendFlex. Long/cash version of the published next-bar strategy.',
        'https://technical.traders.com/traderstips/implementation-files/tradestation/contents-0000007690-001-tradestation/traders-tips-extracted.html'),
    'ehlers_cyber_cycle': ('Cyber Cycle turn','Cycle',20,0,
        'Cross the prior value of the one-two-two-one smoothed two-pole high-pass cycle. Uses alpha = 2 / (period + 1).',
        'https://www.wiley.com/en-se/shop/general-finance-investments/cybernetic-analysis-for-stocks-and-futures-cutting-edge-dsp-technology-to-improve-your-trading-p-9780471463078'),
    'ehlers_center_gravity': ('Center of Gravity turn','Cycle',10,0,
        'Daily long/cash strategy using the Ehlers price center-of-gravity oscillator crossing its one-bar trigger.',
        'https://www.mesasoftware.com/TechnicalArticles.htm'),
    'ehlers_relative_vigor': ('Relative Vigor crossover','Momentum',10,0,
        'Divide smoothed close-open by smoothed high-low over the lookback and trade crossings of the four-tap trigger.',
        'https://www.wiley.com/en-se/shop/general-finance-investments/cybernetic-analysis-for-stocks-and-futures-cutting-edge-dsp-technology-to-improve-your-trading-p-9780471463078'),
    'ehlers_decycler_cross': ('Decycler oscillator zero crossing','Trend',100,0,
        'Remove high frequencies, then high-pass the de-cycled price at half the cutoff. Trade its zero crossings.',
        'https://technical.traders.com/traderstips/implementation-files/microsoft-excel/contents-0000006755-010-microsoft-excel/traders-tips-extracted.html'),
    'ehlers_laguerre_filter_cross': ('Laguerre filter crossover','Trend',9,0,
        'Cross close against a four-stage Laguerre filter. Gamma is (period − 1) / (period + 1); the default period gives 0.8.',
        'https://www.mesasoftware.com/TechnicalArticles.htm'),
    'ehlers_instantaneous_trendline': ('Instantaneous Trendline crossover','Trend',28,0,
        'Cross the lead trigger against the recursive trendline. Next-open long/cash adaptation of the published limit-order reversal strategy.',
        'https://www.wiley.com/en-se/shop/general-finance-investments/cybernetic-analysis-for-stocks-and-futures-cutting-edge-dsp-technology-to-improve-your-trading-p-9780471463078'),
    'ehlers_voss_cross': ('Voss predictive filter crossover','Cycle',20,0,
        'Trade the published next-bar crossings of the three-bar Voss predictor and its causal bandpass filter.',
        'https://traders.com/Documentation/FEEDbk_docs/2019/08/TradersTips.html'),
    'ehlers_autolength_cci': ('AutoLength CCI','Cycle',3,80,
        'Use the autocorrelation-periodogram cycle as the CCI length. Enter on a cross below +80 and exit on a cross above +20. Long/cash variant.',
        'https://traders.com/Documentation/FEEDbk_docs/2016/09/TradersTips.html'),
    'darvas_closing_box': ('Darvas closing box','Breakout',3,0,
        'Confirm the top and bottom after a new 52-week high. Enter on a closing breakout; exit below the confirmed floor. Next-open adaptation.',
        'https://studylib.net/doc/28307290/nicolas-darvas-how-i-made-%242-million-in-the-stock-market-en'),
    'kaufman_gap_momentum': ('Kaufman gap momentum','Momentum',40,0,
        'Follow the slope of the 20-day average of the ratio of positive to negative opening gaps.',
        'https://financial-hacker.com/the-gap-momentum-system/'),
    'kaufman_key_reversal': ('Kaufman key reversal','Reversal',40,0,
        'Buy a lower low with a higher close in an uptrend; exit on a higher high with a lower close in a downtrend. Next-open long/cash variant.',
        'https://traders.com/Documentation/FEEDbk_docs/2021/01/TradersTips.html'),
    'kaufman_island_reversal': ('Kaufman island reversal','Reversal',40,0,
        'Buy a green candle entirely below the previous low in an uptrend. Exit on a red candle entirely above the previous high in a downtrend.',
        'https://traders.com/Documentation/FEEDbk_docs/2021/01/TradersTips.html'),
    'kaufman_wide_range': ('Kaufman wide range outside day','Price action',20,1.5,
        'Outside days must exceed an ATR multiple and close in the upper or lower quartile to signal a next-open order.',
        'https://traders.com/Documentation/FEEDbk_docs/2021/01/TradersTips.html'),
    'kaufman_range_compression': ('Kaufman range compression breakout','Breakout',3,0,
        'Following a wide true-range bar and three individually narrower days, trade a closing break of those days’ range.',
        'https://traders.com/Documentation/FEEDbk_docs/2021/01/TradersTips.html'),
    'pendergast_high_low_channel': ('Pendergast moving-average channel','Breakout',5,0,
        'Trade a close above the prior average high when the prior close is above EMA(50). Exit below the prior average low. Next-open variant.',
        'https://traders.com/documentation/feedbk_docs/2013/12/TradersTips.html'),
    'ehlers_fisher_deviation': ('Fisherized deviation oscillator','Mean reversion',40,2,
        'Smooth two-bar price changes and apply Fisher to the RMS-scaled result. Enter above the oversold boundary and exit below zero.',
        'https://traders.com/Documentation/FEEDbk_docs/2018/10/TradersTips.html'),
    'ehlers_quotient_onset': ('Quotient trend onset','Trend',30,0,
        'Normalize filtered prices by a decaying peak. Enter on the upward −0.9 crossing and exit on the downward −0.4 crossing.',
        'https://traders.com/documentation/feedbk_docs/2014/08/TradersTips.html'),
    'calhoun_vwma_cross': ('Volume-weighted versus simple moving average','Volume',70,0,
        'Trade VWMA(50) crossings of SMA(70), the published daily variant.',
        'https://traders.com/Documentation/FEEDbk_docs/2017/04/TradersTips.html'),
    'ehlers_reverse_ema': ('Reverse EMA trend and cycle','Trend',6,0,
        'Require positive slow Reverse EMA trend and an upward zero-cross in the faster cycle. Exit on a downward cross in either.',
        'https://traders.com/Documentation/FEEDbk_docs/2017/09/TradersTips.html'),
    'elder_impulse': ('Elder Impulse','Momentum',13,0,
        'Enter when the EMA and MACD histogram rise above the trend filter. Exit on the inverse impulse below the trend filter.',
        'https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-types/elder-impulse-system#entries_and_exits'),
    'ehlers_correlation_trend': ('Correlation trend','Trend',20,.5,
        'Enter when price-to-time correlation crosses above 0.5. Exit when correlation over twice the length crosses below zero.',
        'https://traders.com/Documentation/FEEDbk_docs/2020/05/TradersTips.html'),
    'ehlers_super_passband': ('Super Passband recovery','Cycle',40,0,
        'Enter on recovery above the negative rolling RMS envelope; exit at zero or a fall back below the envelope.',
        'https://traders.com/Documentation/FEEDbk_docs/2016/07/TradersTips.html'),
    'ehlers_fourier_cycle': ('Fourier Series Cycle','Cycle',20,0,
        'Combine three causal bandpass harmonics using rolling power ratios. Trade zero crossings of the resulting two-bar change.',
        'https://traders.com/Documentation/FEEDbk_docs/2019/06/TradersTips.html'),
    'rich_simple_trend_channel': ('Rich simple trend channel','Breakout',8,0,
        'Require bullish 20/50/200 alignment and a cross above averaged highs. Exit on a cross below averaged lows.',
        'https://traders.com/Documentation/FEEDbk_docs/2016/01/TradersTips.html'),
    'leavitt_convolution_acceleration': ('Leavitt convolution acceleration','Momentum',50,0,
        'Enter when the second regression slope and its change turn positive. After a trailing slope peak, exit on negative acceleration.',
        'https://traders.com/Documentation/FEEDbk_docs/2020/01/TradersTips.html'),
    'black_swingline': ('Ron Black SwingLine','Price action',2,0,
        'Change trend when a completed candle entirely clears the opposing running swing boundary.',
        'https://traders.com/Documentation/FEEDbk_docs/2010/09/TradersTips.html'),
    'kestrel_williams_recovery': ('Kestrel Williams recovery','Mean reversion',14,0,
        'After an oversold excursion, require a recovering Williams reading and a 0.25 ATR rebound from the episode low. Twelve-bar exit.',
        'https://github.com/casoon/pine-scripts/blob/ab123bfa4436f7855824b0126fed00e09e582371/strategies/kestrel_opportunity_lens/kestrel_opportunity_lens_strategy.pine'),
    'weinstein_weekly_breakout': ('Weinstein weekly breakout','Breakout',30,1.5,
        'Use completed exchange weeks. Enter above prior resistance and a rising weekly average on strong volume; exit below that average. Single-symbol variant.',
        'https://github.com/dayfine/trading/blob/e74bc1681eabca456e9408c3b9636db577649380/trading/trading/weinstein/strategy/lib/spy_only_weinstein_strategy.mli'),
    'vcp_closing_breakout': ('Volatility contraction breakout','Breakout',10,1.4,
        'Require three progressively narrower ranges, declining average volume, and a high-volume breakout near the yearly high. Exit on a close below the final base.',
        'https://github.com/sofus-nl/swing-trading-strategies/blob/1b7cf1ce3784c233f247b33b741e9c541693cbb6/strategies/01-vcp.md'),
    'sma_percent_band': ('SMA percent band','Trend',40,5,
        'Use separate upper and lower percent bands around the SMA. Keep the position while close remains between the bands.',
        'https://github.com/fja05680/pinkfish/blob/46e9c69258623d500c1cc5d2898dc5fcf4c83563/examples/strategies/sma-percent-band/strategy.py'),
    'katsanos_fve_divergence': ('Finite Volume Elements divergence','Volume',22,.3,
        'Enter on a rise through −5 with positive FVE slope and falling prices. Exit on falling FVE slope. Daily signal variant.',
        'https://technical.traders.com/traderstips/implementation-files-geometry/tradestation/geom-contents-0000002347-001-tradestation/index.html'),
    'dual_thrust_close': ('Dual Thrust closing breakout','Breakout',4,.5,
        'Anchor the range from earlier high, low and closing extremes at the opening price. Use closing breaks and next-open fills.',
        'https://github.com/vnpy/vnpy_ctastrategy/blob/7a8768de9784dda35a7b261a7ade1dbfbff50919/vnpy_ctastrategy/strategies/dual_thrust_strategy.py'),
    'ehlers_mama_fama': ('MESA adaptive moving-average crossover','Trend',3,0,
        'Trade the adaptive MAMA/FAMA crossover. Fast alpha is 2 / (period + 1); slow alpha is 0.05.',
        'https://github.com/JTAmos/Strategems.jl/blob/d7126264c7639a611162f98fcf33f69e464dcb8c/examples/mama.jl'),
    'alvarez_low_hv_trend': ('Alvarez low-volatility trend','Volatility',20,1,
        'Enter a rising 100-day trend when realized volatility is modest relative to its two-year distribution. Exit on a declining trend or exceptional volatility.',
        'https://alvarezquanttrading.com/blog/avoiding-volatile-trades/'),
    'ta4j_cci_correction': ('CCI trend correction','Mean reversion',5,100,
        'Enter on deeply negative fast CCI in a strongly positive 200-day CCI regime. Exit on the opposite two conditions.',
        'https://github.com/ta4j/ta4j/blob/bc7157ed2100ff5567022c81eae5bc37c4d1640d/ta4j-examples/src/main/java/ta4jexamples/strategies/CCICorrectionStrategy.java'),
    'ta4j_macdv_momentum': ('MACD-V momentum state','Momentum',26,25,
        'Normalize the 12/26 EMA spread by ATR. Enter a positive momentum signal crossing above its average; exit on a negative histogram or weak momentum.',
        'https://github.com/ta4j/ta4j/blob/bc7157ed2100ff5567022c81eae5bc37c4d1640d/ta4j-examples/src/main/java/ta4jexamples/strategies/MACDVMomentumStateStrategy.java'),
    'ta4j_moving_momentum': ('Moving Momentum','Momentum',14,20,
        'Require EMA and MACD trend agreement with a stochastic pullback. Exit when the three signals align in the opposite direction.',
        'https://github.com/ta4j/ta4j/blob/bc7157ed2100ff5567022c81eae5bc37c4d1640d/ta4j-examples/src/main/java/ta4jexamples/strategies/MovingMomentumStrategy.java'),
}

FIXED_LOOKBACK_RULES = frozenset({'percentage_reversal_filter','negative_volume_regime','two_day_false_break',
                                  'preholiday_exposure','november_may_seasonal','black_swingline'})

# No positive original-bot result in SPY, GLD or USO from 2025-12-01 to 2026-11-30.
DISABLED_DEFAULT_DAILY_BOTS = frozenset({
    'november_may_seasonal', 'radge_pullback_open', 'vcp_closing_breakout',
})
DAILY_LENGTH_BOUNDS = {
    'connors_multiple_days_down': (4,120),
    'ehlers_trendflex_cross': (21,120),
    'ehlers_decycler_cross': (10,120),
    'ehlers_super_passband': (6,120),
    'ehlers_fourier_cycle': (10,120),
    'ehlers_mama_fama': (2,38),
}


def _cross_up(left, right=0):
    distance = left - right
    return (distance.shift(1) <= 0) & (distance > 0)


def _cross_down(left, right=0):
    return _cross_up(-left, -right)


def _linear_slope(series, length):
    time = np.arange(length) - (length - 1) / 2
    return series.rolling(length).apply(lambda window: window @ time / (time @ time), raw=True)


def _wilder_rsi(close, period):
    change = close.diff().iloc[1:].to_numpy()
    result = np.full(len(close), np.nan)
    if len(change) < period:
        return pd.Series(result, index=close.index)
    gains, losses = np.maximum(change, 0.), np.maximum(-change, 0.)
    gain, loss = gains[:period].mean(), losses[:period].mean()
    for i in range(period, len(close)):
        if i > period:
            gain += (gains[i - 1] - gain) / period
            loss += (losses[i - 1] - loss) / period
        result[i] = 100 * gain / (gain + loss) if gain + loss else 50.
    return pd.Series(result, index=close.index)


def _four_tap(series):
    return (series + 2 * series.shift(1) + 2 * series.shift(2) + series.shift(3)) / 6


def _super_smoother(prices, period):
    smooth = np.array(prices, copy=True, dtype=float)
    frequency = sqrt(2) * pi / period
    pole = exp(-frequency)
    feedback = 2 * pole * cos(frequency)
    input_weight = 1 - feedback + pole**2
    for i in range(2, len(prices)):
        smooth[i] = input_weight * (prices[i] + prices[i - 1]) / 2 + feedback * smooth[i - 1] - pole**2 * smooth[i - 2]
    return smooth


def _reflex(close, period, *, detrend):
    smooth = _super_smoother(close.to_numpy(), period / 2)
    result = np.full(len(close), np.nan)
    mean_square = 0.
    for i in range(period, len(smooth)):
        difference = smooth[i] - smooth[i - period:i].mean()
        if detrend:
            difference += (smooth[i - period] - smooth[i]) * (period + 1) / (2 * period)
        mean_square += .04 * (difference**2 - mean_square)
        result[i] = difference / sqrt(mean_square) if mean_square > 0 else 0.
    return pd.Series(result, index=close.index)


def _reverse_ema(close, alpha):
    average = close.ewm(alpha=alpha, adjust=False).mean()
    filtered = average
    for stage in range(8):
        filtered = (1 - alpha)**(2**stage) * filtered + filtered.shift(1)
    return (average - alpha * filtered).where(np.arange(len(close)) >= 40)


def _decycler_high_pass(values, period):
    angle = sqrt(.5) * 2 * pi / period
    # This is (cos(angle) + sin(angle) - 1) / cos(angle) in a stable form.
    alpha = 2 * sin(angle / 2) / (cos(angle / 2) + sin(angle / 2))
    pole = 1 - alpha
    result = np.zeros(len(values))
    for i in range(2, len(values)):
        difference = values[i] - 2 * values[i - 1] + values[i - 2]
        result[i] = (1 - alpha / 2)**2 * difference + 2 * pole * result[i - 1] - pole**2 * result[i - 2]
    return result


def _laguerre_filter(close, gamma):
    result = np.empty(len(close))
    stages = np.full(4, close.iat[0])
    for i, price in enumerate(close):
        prior = stages.copy()
        stages[0] = (1 - gamma) * price + gamma * prior[0]
        for k in range(1, 4):
            stages[k] = prior[k - 1] + gamma * (prior[k] - stages[k - 1])
        result[i] = (stages[0] + 2 * stages[1] + 2 * stages[2] + stages[3]) / 6
    return pd.Series(result, index=close.index)


def _cyber_cycle(price, period):
    alpha = 2 / (period + 1)
    pole = 1 - alpha
    source = _four_tap(price).to_numpy()
    cycle = np.zeros(len(source))
    for i in range(5, len(source)):
        bend = source[i] - 2 * source[i - 1] + source[i - 2]
        cycle[i] = (1 - alpha / 2)**2 * bend + 2 * pole * cycle[i - 1] - pole**2 * cycle[i - 2]
    cycle[:max(5, period)] = np.nan
    return pd.Series(cycle, index=price.index)


def _instantaneous_trendline(price, period):
    values = price.to_numpy()
    trend = values.copy()
    alpha = 2 / (period + 1)
    pole = 1 - alpha
    weights = np.array([alpha - alpha**2 / 4, alpha**2 / 2, .75 * alpha**2 - alpha])
    for i in range(2, len(values)):
        current, previous, earlier = values[i - 2:i + 1][::-1]
        trend[i] = ((current + 2 * previous + earlier) / 4 if i < 7 else
                    weights @ (current, previous, earlier) + pole * (2 * trend[i - 1] - pole * trend[i - 2]))
    trend[:max(7, period)] = np.nan
    return pd.Series(trend, index=price.index)


def _voss_difference(close, period):
    # The three-bar predictor uses a nine-tap feedback filter.
    order = 9
    band = _cycle_bandpass(close.to_numpy(), period, .25, order)
    prediction = np.zeros(len(close))
    weights = np.arange(1, order + 1) / order
    for i in range(order, len(close)):
        prediction[i] = (order + 3) / 2 * band[i] - weights @ prediction[i - order:i]
    difference = prediction - band
    difference[:order + period] = np.nan
    return pd.Series(difference, index=close.index)


def _cycle_bandpass(values, period, bandwidth, start=2):
    band = np.zeros(len(values))
    gain = 1 / cos(bandwidth * 2 * pi / period)
    pole = gain - sqrt(max(0., gain**2 - 1))
    feedforward = (1 - pole) / 2
    feedback = cos(2 * pi / period) * (1 + pole)
    for i in range(start, len(values)):
        band[i] = feedforward * (values[i] - values[i - 2]) + feedback * band[i - 1] - pole * band[i - 2]
    return band


def _swingline(bars, signals):
    if bars.empty:
        return signals
    boundary = bars.high.iat[0]
    upward = False
    for i, (high, low) in enumerate(zip(bars.high, bars.low)):
        if upward and high < boundary:
            upward, boundary = False, high
            signals.iat[i] = -1
        elif not upward and low > boundary:
            upward, boundary = True, low
            signals.iat[i] = 1
        else:
            boundary = max(boundary, low) if upward else min(boundary, high)
    return signals


def _kestrel_williams(bars, length, signals):
    low = bars.low.rolling(length).min()
    high = bars.high.rolling(length).max()
    williams = 100 * (bars.close - low) / (high - low).replace(0, np.nan)
    previous_close = bars.close.shift()
    spreads = pd.concat([bars.high-bars.low,(bars.high-previous_close).abs(),(bars.low-previous_close).abs()],axis=1)
    atr = spreads.max(axis=1).rolling(20).mean()
    last_episode, deadline, exit_bar = -12, None, None
    for i in range(1, len(bars)):
        value = williams.iat[i]
        if i == exit_bar:
            signals.iat[i], exit_bar = -1, None
        if exit_bar is not None or signals.iat[i] == -1:
            continue
        if deadline is not None and i <= deadline:
            extreme = min(extreme, value)
            floor = min(floor, bars.low.iat[i])
            if (value >= extreme + 5 and value > williams.iat[i-1] and bars.close.iat[i] > bars.close.iat[i-1]
                    and bars.close.iat[i] >= floor + .25 * atr.iat[i]):
                signals.iat[i], exit_bar, deadline = 1, i + 12, None
        elif i - last_episode >= 12 and value <= 20 and williams.iat[i-1] > 20:
            last_episode, deadline = i, i + 6
            extreme, floor = value, bars.low.iat[i]
    return signals


def _autolength_cci(bars, correlation_length):
    close = bars.close.to_numpy(dtype=float)
    typical = (bars.high.to_numpy() + bars.low.to_numpy() + close) / 3
    result = np.full(len(close), np.nan)
    first = 48 + correlation_length
    if len(close) <= first:
        return pd.Series(result, index=bars.index)

    roof = np.zeros(len(close))
    angle = 2 * pi / 48
    high_pole = (1 - sin(angle)) / cos(angle)
    low_pole = exp(-sqrt(2) * pi / 8)
    feedback = 2 * low_pole * cos(sqrt(2) * pi / 8)
    input_weight = (1 - feedback + low_pole**2) / 2
    high_pass = 0.
    for i in range(2, len(close)):
        high = high_pole * high_pass + (1 + high_pole) / 2 * (close[i] - close[i - 1])
        roof[i] = input_weight * (high + high_pass) + feedback * roof[i - 1] - low_pole**2 * roof[i - 2]
        high_pass = high

    # Each correlation compares two trailing windows known on the same signal bar.
    samples = np.lib.stride_tricks.sliding_window_view(roof, correlation_length)
    centered = samples - samples.mean(axis=1, keepdims=True)
    norms = np.linalg.norm(centered, axis=1)
    windows = np.arange(first - correlation_length + 1, len(centered))
    lags = np.arange(3, 49)
    delayed = windows[:, None] - lags
    denominator = norms[windows, None] * norms[delayed]
    numerator = np.einsum('ij,ikj->ik', centered[windows], centered[delayed])
    correlations = np.divide(numerator, denominator, out=np.zeros_like(numerator), where=denominator > 0)
    periods = np.arange(8, 49)
    phase = np.outer(lags, 2 * pi / periods)
    real = np.einsum('ij,jk->ik', correlations, np.cos(phase))
    imaginary = np.einsum('ij,jk->ik', correlations, np.sin(phase))
    power = np.zeros(len(periods))
    for i, spectrum in enumerate((real**2 + imaginary**2)**2, start=first):
        power += .2 * (spectrum - power)
        if not power.any():
            continue
        significant = power >= .25 * power.max()
        span = int(np.ceil(np.average(periods[significant], weights=power[significant])))
        sample = typical[i - span + 1:i + 1]
        mean = sample.mean()
        deviation = np.abs(sample - mean).mean()
        result[i] = (typical[i] - mean) / (.015 * deviation) if deviation else 0.
    return pd.Series(result, index=bars.index)


def _darvas_closing_box(bars, confirmations, signals):
    prior_year_high = bars.high.rolling(252).max().shift(1)
    ceiling = floor = active_floor = None
    top_bar = bottom_bar = 0
    for i, (high, low, close, record) in enumerate(zip(bars.high, bars.low, bars.close, prior_year_high)):
        if active_floor is not None and close < active_floor:
            signals.iat[i] = -1
            active_floor = None
        if ceiling is None:
            if high > record:
                ceiling, top_bar = high, i
            continue
        if floor is not None and i - bottom_bar > confirmations and close > ceiling:
            active_floor = floor if active_floor is None else max(floor, active_floor)
            signals.iat[i] = 1
            ceiling, top_bar, floor = high, i, None
        elif i - top_bar <= confirmations:
            if high > ceiling:
                ceiling, top_bar = high, i
        elif floor is None or low < floor:
            floor, bottom_bar = low, i
    return signals


@lru_cache(maxsize=24)
def _month_ends(year):
    from pandas_market_calendars import get_calendar
    days=get_calendar('NYSE').valid_days(f'{year}-01-01',f'{year}-12-31').tz_localize(None)
    return set(pd.Series(days,index=days).groupby(days.month).last().dt.date)


@lru_cache(maxsize=24)
def _week_ends(year):
    from pandas_market_calendars import get_calendar
    days=get_calendar('NYSE').valid_days(f'{year-1}-12-26',f'{year+1}-01-07').tz_localize(None)
    return set(pd.Series(days,index=days).groupby(days.to_period('W-FRI')).last().dt.date)


@lru_cache(maxsize=24)
def _scheduled_sessions(year):
    from pandas_market_calendars import get_calendar
    calendar=get_calendar('NYSE')
    start,end=f'{year-1}-12-15',f'{year+1}-01-15'
    days=calendar.valid_days(start,end).tz_localize(None)
    next_session=dict(zip(days[:-1],days[1:]))
    closures=set(calendar.regular_holidays.holidays(start,end))
    preholiday={day for day,following in next_session.items()
                if any(closed in closures for closed in pd.bdate_range(day,following,inclusive='neither'))}
    return {
        'preholiday_exposure':({day.date() for day,next_day in next_session.items() if next_day in preholiday},
                               {day.date() for day in preholiday}),
        'november_may_seasonal':({day.date() for day,next_day in next_session.items() if day.month!=11 and next_day.month==11},
                                 {day.date() for day,next_day in next_session.items() if day.month!=5 and next_day.month==5}),
    }


def daily_signal(bars,rule):
    name,length=rule.indicator,rule.length
    close=bars['close'].astype(float)
    neutral=pd.Series(0,index=close.index,dtype='int8')
    minimum, maximum = DAILY_LENGTH_BOUNDS.get(name, (2,120))
    if not minimum <= length <= maximum:
        return neutral
    if name=='double_seven_pullback':
        entry=(close>close.rolling(200).mean()) & (close==close.rolling(length).min())
        exit=close==close.rolling(length).max()
    elif name=='displaced_ma_ribbon':
        delay=int(rule.level)
        if delay<1 or delay!=rule.level:return neutral
        mean=close.rolling(length).mean()
        steps=pd.concat([mean.shift(delay*i) for i in range(1,7)],axis=1)
        differences=steps.diff(axis=1).iloc[:,1:]
        entry=differences.lt(0).all(axis=1)
        exit=differences.gt(0).all(axis=1)
    elif name=='monthly_sma_timing':
        dates=close.index.tz_convert('America/New_York') if close.index.tz is not None else close.index
        last=close[[d.date() in _month_ends(d.year) for d in dates]]
        average=last.rolling(length).mean()
        entry=(last>average).reindex(close.index,fill_value=False)
        exit=(last<average).reindex(close.index,fill_value=False)
    elif name=='percentage_reversal_filter':
        threshold=rule.level/100
        if not 0<threshold<1 or close.empty:return neutral
        active=False
        extreme=close.iloc[0]
        for i,price in enumerate(close):
            extreme=max(extreme,price) if active else min(extreme,price)
            if (active and price<=extreme*(1-threshold)) or (not active and price>=extreme*(1+threshold)):
                active=not active
                extreme=price
            neutral.iat[i]=1 if active else -1
        return neutral
    elif name=='wave_trend_turn':
        typical=(bars.high+bars.low+close)/3
        mean=typical.ewm(span=10,adjust=False,min_periods=10).mean()
        deviation=(typical-mean).abs().ewm(span=10,adjust=False,min_periods=10).mean()
        osc=((typical-mean)/(.015*deviation.replace(0,np.nan))).ewm(span=length,adjust=False,min_periods=length).mean()
        signal=osc.rolling(4).mean()
        entry=(osc.shift(1)<=signal.shift(1)) & (osc>signal) & (osc<-rule.level)
        exit=(osc.shift(1)>=signal.shift(1)) & (osc<signal) & (osc>rule.level)
    elif name=='chandelier_close_flip':
        from pandas_ta_classic import atr
        spread=atr(bars.high,bars.low,close,length=length,talib=False)
        if spread is None:return neutral
        floor=close.rolling(length).max()-rule.level*spread
        ceiling=close.rolling(length).min()+rule.level*spread
        last_low=last_high=None
        active=False
        previous=None
        for i,(price,low,high) in enumerate(zip(close,floor,ceiling)):
            if not isfinite(low) or not isfinite(high):continue
            if last_low is not None:
                if price>last_high:active=True
                elif price<last_low:active=False
                if previous>last_low:low=max(low,last_low)
                if previous<last_high:high=min(high,last_high)
            last_low,last_high,previous=low,high,price
            neutral.iat[i]=1 if active else -1
        return neutral
    elif name=='compressed_channel_break':
        high=close.rolling(length).max().shift(1)
        low=close.rolling(length).min().shift(1)
        entry=((high/low-1)*100<=rule.level) & (close>high)
        exit=close<low
    elif name=='rsi_pivot_divergence':
        from pandas_ta_classic import rsi
        width=int(rule.level)
        if width<1 or width!=rule.level or len(close)<max(2*width+1,length+1):
            return neutral
        osc=rsi(close,length=length,talib=False)
        if osc is None:return neutral
        previous_low=previous_high=None
        low,high=bars.low.to_numpy(),bars.high.to_numpy()
        for i in range(2*width,len(close)):
            pivot=i-width
            reading=osc.iloc[pivot]
            if not isfinite(reading):continue
            if low[pivot]<min(low[i-2*width:pivot].min(),low[pivot+1:i+1].min()):
                if previous_low:
                    earlier,price,previous_rsi=previous_low
                    if 10<=pivot-earlier<=100 and low[pivot]<price and reading>previous_rsi:neutral.iat[i]=1
                previous_low=pivot,low[pivot],reading
            if high[pivot]>max(high[i-2*width:pivot].max(),high[pivot+1:i+1].max()):
                if previous_high:
                    earlier,price,previous_rsi=previous_high
                    if 10<=pivot-earlier<=100 and high[pivot]>price and reading<previous_rsi:neutral.iat[i]=-1
                previous_high=pivot,high[pivot],reading
        return neutral
    elif name=='negative_volume_regime':
        # The typed lookback is 2–120. Pin the reference's long default inside
        # this rule rather than advertising the unrelated generic length field.
        change=close.pct_change(fill_method=None).where(bars.volume<bars.volume.shift(1),0.)
        nvi=(1+change).cumprod()
        average=nvi.ewm(span=255,adjust=False,min_periods=255).mean()
        entry=nvi>average
        exit=nvi<average
    elif name=='ease_of_movement_zero':
        midpoint=(bars.high+bars.low)/2
        ease=(midpoint.diff()*(bars.high-bars.low)/bars.volume.replace(0,np.nan)).rolling(length).mean()
        entry=(ease.shift(1)<=0)&(ease>0)
        exit=(ease.shift(1)>=0)&(ease<0)
    elif name=='two_day_false_break':
        prior_close=close.shift(1)
        entry=(prior_close<bars.low.shift(2))&(close>bars.high.shift(1))
        exit=(prior_close>bars.high.shift(2))&(close<bars.low.shift(1))
    elif name=='confirmed_hikkake':
        pending=None
        high,low=bars.high.to_numpy(),bars.low.to_numpy()
        for i in range(2,len(close)):
            if pending:
                expires,side,bound=pending
                if i>expires:
                    pending=None
                elif side*(close.iat[i]-bound)>0:
                    neutral.iat[i]=side
                    pending=None
            if high[i-1]<high[i-2] and low[i-1]>low[i-2]:
                if high[i]<high[i-1] and low[i]<low[i-1]:
                    pending=i+length,1,high[i-1]
                elif high[i]>high[i-1] and low[i]>low[i-1]:
                    pending=i+length,-1,low[i-1]
        return neutral
    elif name=='anchored_volume_reclaim':
        volume=bars.volume.to_numpy(dtype=float)
        typical=(bars.high+bars.low+close).to_numpy(dtype=float)/3
        weight=np.r_[0.,np.cumsum(volume)]
        turnover=np.r_[0.,np.cumsum(typical*volume)]
        previous=None
        for i in range(length-1,len(close)):
            start=i-length+1
            anchor=start+int(np.argmax(volume[start:i+1]))
            total=weight[i+1]-weight[anchor]
            if total<=0:
                previous=None
                continue
            distance=close.iat[i]-(turnover[i+1]-turnover[anchor])/total
            if previous and previous[0]==anchor:
                if previous[1]<=0<distance:neutral.iat[i]=1
                elif previous[1]>=0>distance:neutral.iat[i]=-1
            previous=anchor,distance
        return neutral
    elif name=='full_gap_persistence':
        prior=bars.high.shift(1)
        opens=(bars.open>prior)&(bars.low>prior)&(close>bars.open)
        gap=None
        for i,price in enumerate(close):
            if gap:
                started,level=gap
                if price<=level or i-started>=length:
                    neutral.iat[i]=-1
                    gap=None
            elif opens.iat[i]:
                gap=i,prior.iat[i]
                neutral.iat[i]=1
        return neutral
    elif name=='daily_weekly_rsi_agreement':
        from pandas_ta_classic import rsi
        if not isinstance(close.index,pd.DatetimeIndex):
            return neutral
        dates=close.index.tz_convert('America/New_York') if close.index.tz is not None else close.index
        weekly=close[[d.date() in _week_ends(d.year) for d in dates]]
        if len(weekly)<=length:
            return neutral
        weekly_rsi=rsi(weekly,length=length,talib=False).reindex(close.index).ffill()
        daily_rsi=rsi(close,length=length,talib=False)
        short,medium,long,slow=(close.rolling(n).mean() for n in (10,20,50,100))
        entry=(weekly_rsi>daily_rsi)&(daily_rsi>rule.level)&(close>short)&(short>medium)&(medium>long)&(long>slow)
        exit=close<.98*short
    elif name in ('preholiday_exposure','november_may_seasonal'):
        if not isinstance(close.index,pd.DatetimeIndex):
            return neutral
        dates=close.index.tz_convert('America/New_York') if close.index.tz is not None else close.index
        entry=np.array([day.date() in _scheduled_sessions(day.year)[name][0] for day in dates])
        exit=np.array([day.date() in _scheduled_sessions(day.year)[name][1] for day in dates])
        return pd.Series(np.select([exit,entry],[-1,1],default=0),index=close.index)
    elif name=='mass_index_reversal':
        height=(bars.high-bars.low).ewm(span=9,adjust=False,min_periods=9).mean()
        ratio=height/height.ewm(span=9,adjust=False,min_periods=9).mean().replace(0,np.nan)
        mass=ratio.rolling(length).sum()
        trend=close.ewm(span=9,adjust=False,min_periods=9).mean()
        armed=False
        for i,value in enumerate(mass):
            if value>=rule.level:
                armed=True
            elif armed and value<rule.level-.5:
                neutral.iat[i]=1 if close.iat[i]<trend.iat[i] else -1
                armed=False
        return neutral
    elif name=='synthetic_volatility_recovery':
        if not 0<rule.level<100:
            return neutral
        maximum=close.rolling(length).max()
        volatility=100*(maximum-bars.low)/maximum
        ceiling=volatility.rolling(100).quantile(rule.level/100).shift(1)
        recovery=(volatility.shift(1)>=ceiling.shift(1))&(volatility<ceiling)
        close_after=None
        for i,signal in enumerate(recovery):
            if i==close_after:
                neutral.iat[i]=-1
                close_after=None
            elif close_after is None and signal:
                neutral.iat[i]=1
                close_after=i+5
        return neutral
    elif name in ('connors_three_day_high_low', 'connors_multiple_days_down', 'radge_pullback_open'):
        fast = close.rolling(5).mean()
        slow = close.rolling(100 if name == 'radge_pullback_open' else 200).mean()
        if name == 'connors_multiple_days_down':
            if not 0 < rule.level <= length or not rule.level.is_integer():
                return neutral
            pullback = close.diff().lt(0).where(close.diff().notna()).rolling(length).sum() >= rule.level
        else:
            lower = bars.low.diff().lt(0)
            if name == 'connors_three_day_high_low':
                lower = lower & bars.high.diff().lt(0)
            pullback = lower.rolling(length).sum() == length
        entry = (close > slow) & (close < fast) & pullback
        exit = close.diff() > 0 if name == 'radge_pullback_open' else close > fast
    elif name in ('connors_r3', 'alvarez_pullback_open'):
        rsi = _wilder_rsi(close, length)
        if name == 'connors_r3':
            if not 0 < rule.level < 60:
                return neutral
            declines = rsi.diff().lt(0).rolling(3).sum() == 3
            entry = (close > close.rolling(200).mean()) & declines & (rsi.shift(2) < 60) & (rsi < rule.level)
            exit = rsi > 70
        else:
            if not 15 < rule.level < 100:
                return neutral
            average = close.rolling(100).mean()
            entry = (close > average) & (average > average.shift(21)) & (rsi < 15)
            exit = rsi > rule.level
    elif name == 'darvas_closing_box':
        return _darvas_closing_box(bars, length, neutral)
    elif name == 'ehlers_autolength_cci':
        if rule.level <= 20:
            return neutral
        cci = _autolength_cci(bars, length)
        entry = (cci.shift(1) >= rule.level) & (cci < rule.level)
        exit = (cci.shift(1) <= 20) & (cci > 20)
    elif name == 'kaufman_gap_momentum':
        gap = bars.open - close.shift(1)
        positive = gap.clip(lower=0).rolling(length).sum()
        negative = -gap.clip(upper=0).rolling(length).sum()
        ratio = (100 * positive / negative).mask(negative == 0, 1.)
        slope = ratio.rolling(20).mean().diff()
        entry, exit = slope > 0, slope < 0
    elif name in ('kaufman_key_reversal', 'kaufman_island_reversal'):
        slope = close.ewm(span=length, adjust=False, min_periods=length).mean().diff()
        if name == 'kaufman_key_reversal':
            entry = (bars.low < bars.low.shift(1)) & (close > close.shift(1)) & (slope > 0)
            exit = (bars.high > bars.high.shift(1)) & (close < close.shift(1)) & (slope < 0)
        else:
            entry = (bars.high < bars.low.shift(1)) & (close > bars.open) & (slope > 0)
            exit = (bars.low > bars.high.shift(1)) & (close < bars.open) & (slope < 0)
    elif name in ('kaufman_wide_range', 'kaufman_range_compression'):
        spread = bars.high - bars.low
        previous = close.shift(1)
        true_range = pd.concat([spread,(bars.high - previous).abs(),(bars.low - previous).abs()],axis=1).max(axis=1)
        if name == 'kaufman_wide_range':
            average = true_range.rolling(length).mean().shift(1)
            wide = (bars.high > bars.high.shift(1)) & (bars.low < bars.low.shift(1)) & (true_range > rule.level * average)
            entry = wide & (close > bars.high - .25 * spread)
            exit = wide & (close < bars.low + .25 * spread)
        else:
            narrowed = true_range.rolling(length).max().shift(1) < true_range.shift(length + 1)
            entry = narrowed & (close > bars.high.rolling(length).max().shift(1))
            exit = narrowed & (close < bars.low.rolling(length).min().shift(1))
    elif name == 'pendergast_high_low_channel':
        trend = close.ewm(span=50, adjust=False, min_periods=50).mean().shift(1)
        entry = (close.shift(1)>trend) & (close > bars.high.rolling(length).mean().shift(1))
        exit = close < bars.low.rolling(length).mean().shift(1)
    elif name == 'calhoun_vwma_cross':
        volume = bars.volume.rolling(50).sum()
        weighted = (close * bars.volume).rolling(50).sum() / volume.replace(0, np.nan)
        delta = weighted - close.rolling(length).mean()
        entry = (delta.shift(1) <= 0) & (delta > 0)
        exit = (delta.shift(1) >= 0) & (delta < 0)
    elif name == 'ehlers_fisher_deviation':
        scaled = pd.Series(_super_smoother(close.diff(2).fillna(0).to_numpy(), length / 2), index=close.index)
        rms = scaled.pow(2).rolling(length).mean().pow(.5)
        normalized = scaled / (2 * rms.replace(0, np.nan))
        fisher = np.arctanh(normalized.where(normalized.abs() < 1)).ffill()
        entry = (fisher.shift(1) <= -rule.level) & (fisher > -rule.level)
        exit = (fisher.shift(1) >= 0) & (fisher < 0)
    elif name == 'ehlers_quotient_onset':
        filtered = _decycler_high_pass(close.to_numpy(), 100)
        smooth = _super_smoother(filtered, length)
        scaled = np.full(len(close), np.nan)
        peak = 0.
        for i, value in enumerate(smooth):
            peak = max(abs(value), .991 * peak)
            if i >= length and peak:
                scaled[i] = value / peak
        quotient = pd.Series(scaled, index=close.index)
        entry = (quotient.shift(1) <= -.9) & (quotient > -.9)
        exit = (quotient.shift(1) >= -.4) & (quotient < -.4)
    elif name == 'ehlers_reverse_ema':
        slow, cycle = _reverse_ema(close, .05), _reverse_ema(close, 2 / (length + 1))
        entry = (slow > 0) & (cycle.shift(1) <= 0) & (cycle > 0)
        exit = ((cycle.shift(1) >= 0) & (cycle < 0)) | ((slow.shift(1) >= 0) & (slow < 0))
    elif name == 'elder_impulse':
        fast = close.ewm(span=length, adjust=False, min_periods=length).mean()
        trend = close.ewm(span=5*length, adjust=False, min_periods=5*length).mean()
        macd = close.ewm(span=12, adjust=False, min_periods=12).mean() - close.ewm(span=26, adjust=False, min_periods=26).mean()
        change = (macd - macd.ewm(span=9, adjust=False, min_periods=9).mean()).diff()
        entry = (close > trend) & (fast.diff() > 0) & (change > 0)
        exit = (close < trend) & (fast.diff() < 0) & (change < 0)
    elif name == 'ehlers_correlation_trend':
        def correlation(span):
            deviation = close.rolling(span).std().replace(0, np.nan)
            return _linear_slope(close, span) * np.arange(span).std(ddof=1) / deviation
        entry = _cross_up(correlation(length), rule.level)
        exit = _cross_down(correlation(2 * length))
    elif name == 'ehlers_super_passband':
        band = close.ewm(alpha=5/length, adjust=False).mean() - close.ewm(alpha=5/(1.5*length), adjust=False).mean()
        lower = -band.pow(2).rolling(50).mean().pow(.5)
        entry = _cross_up(band, lower)
        exit = _cross_up(band) | _cross_down(band, lower)
    elif name == 'ehlers_fourier_cycle':
        values = close.to_numpy()
        bands = [pd.Series(_cycle_bandpass(values, length/n, .1), index=close.index) for n in (1,2,3)]
        powers = [(band.pow(2) + (band.diff() * length/(2*pi*n)).pow(2)).rolling(length).sum()
                  for n, band in enumerate(bands, start=1)]
        fundamental = powers[0].replace(0, np.nan)
        wave = bands[0] + (powers[1]/fundamental).pow(.5)*bands[1] + (powers[2]/fundamental).pow(.5)*bands[2]
        entry, exit = _cross_up(wave.diff(2)), _cross_down(wave.diff(2))
    elif name == 'rich_simple_trend_channel':
        near, middle, far = (close.rolling(n).mean() for n in (20,50,200))
        entry = (close > middle) & (near > middle) & (middle > far) & _cross_up(close, bars.high.rolling(length).mean())
        exit = _cross_down(close, bars.low.rolling(length).mean())
    elif name == 'leavitt_convolution_acceleration':
        slope = _linear_slope(close, length)
        fitted_next = close.rolling(length).mean() + slope * (length+1)/2
        velocity = _linear_slope(fitted_next, max(2, int(sqrt(length))))
        acceleration = velocity.diff()
        positive = (velocity > 0) & (acceleration > 0)
        entries = positive & ~positive.shift(1, fill_value=False)
        peaks = velocity == velocity.rolling(20).max()
        turns = _cross_down(acceleration)
        held = armed = False
        for i, (enters, peak, turns_down) in enumerate(zip(entries, peaks, turns)):
            if held:
                armed = armed or peak
                if armed and turns_down:
                    neutral.iat[i] = -1
                    held = armed = False
            elif enters:
                neutral.iat[i] = 1
                held, armed = True, peak
        return neutral
    elif name == 'black_swingline':
        return _swingline(bars, neutral)
    elif name == 'kestrel_williams_recovery':
        return _kestrel_williams(bars, length, neutral)
    elif name == 'weinstein_weekly_breakout':
        if not isinstance(close.index, pd.DatetimeIndex):
            return neutral
        dates = close.index.tz_convert('America/New_York').tz_localize(None) if close.index.tz else close.index
        grouped = bars.groupby(dates.to_period('W-FRI'))
        week_volume = grouped.volume.transform('sum')
        week_high = grouped.high.transform('max')
        completed = [day.date() in _week_ends(day.year) for day in dates]
        weekly = close[completed]
        average = weekly.rolling(length).mean()
        resistance = week_high[completed].rolling(12).max().shift(1)
        volume = week_volume[completed]
        entry = ((weekly > resistance) & (weekly > average) & (average > average.shift(1)) &
                 (volume > rule.level * volume.rolling(20).mean().shift(1))).reindex(close.index, fill_value=False)
        exit = (weekly < average).reindex(close.index, fill_value=False)
    elif name == 'vcp_closing_breakout':
        high, low = (bars.high.rolling(length).max(),bars.low.rolling(length).min())
        ranges = ((high-low)/low.replace(0,np.nan)).shift(1)
        consolidation = (ranges < ranges.shift(length)) & (ranges.shift(length) < ranges.shift(2*length))
        volume = bars.volume.rolling(length).mean().shift(1)
        quiet = (volume < volume.shift(length)) & (volume.shift(length) < volume.shift(2*length))
        prior_high = bars.high.rolling(252).max().shift(1)
        trend = (close > close.rolling(50).mean()) & (close > close.rolling(150).mean()) & (close > close.rolling(200).mean())
        entries = consolidation & quiet & trend & (close > .75*prior_high) & (close > high.shift(1)) & (bars.volume > rule.level*bars.volume.rolling(50).mean().shift(1))
        floor = None
        for i, (price, enters) in enumerate(zip(close, entries)):
            if floor is not None and price < floor:
                neutral.iat[i], floor = -1, None
            elif floor is None and enters:
                neutral.iat[i], floor = 1, low.iat[i - 1]
        return neutral
    elif name == 'sma_percent_band':
        average = close.rolling(length).mean()
        entry = _cross_up(close, average * (1 + rule.level/100))
        exit = close < average * (1 - rule.level/100)
    elif name == 'katsanos_fve_divergence':
        typical = (bars.high + bars.low + close)/3
        flow = close - (bars.high+bars.low)/2 + typical.diff()
        cutoff = close * rule.level/100
        signed_volume = bars.volume * np.select([flow > cutoff, flow < -cutoff],[1,-1],0)
        volume = bars.volume.rolling(length).sum()
        fve = 100 * signed_volume.rolling(length).sum() / volume.replace(0,np.nan)
        entry = _cross_up(fve,-5) & (_linear_slope(fve,35) > 0) & (_linear_slope(close,35) < 0)
        exit = _linear_slope(fve,25) < 0
    elif name == 'dual_thrust_close':
        top = bars.high.rolling(length).max() - close.rolling(length).min()
        bottom = close.rolling(length).max() - bars.low.rolling(length).min()
        band = rule.level * pd.concat([top,bottom],axis=1).max(axis=1).shift(1)
        entry = close > bars.open + band
        exit = close < bars.open - band
    elif name == 'ehlers_mama_fama':
        from pandas_ta_classic import mama
        fast = 2 / (length+1)
        averages = mama(close, fastlimit=fast, slowlimit=.05, talib=False)
        if averages is None:
            return neutral
        trend, following = averages.iloc[:,0], averages.iloc[:,1]
        entry, exit = _cross_up(trend, following), _cross_down(trend, following)
    elif name == 'alvarez_low_hv_trend':
        volatility = np.log(close).diff().rolling(length).std()*sqrt(252)
        median = volatility.rolling(504).median()
        deviation = volatility.rolling(504).std()
        trend = close.rolling(100).mean().diff()
        ready = median.notna()
        entry = ready & (trend.rolling(5).min() > 0) & (volatility < median + rule.level*deviation)
        exit = ready & ((trend.rolling(5).max() < 0) | (volatility > median + 2*rule.level*deviation))
    elif name == 'ta4j_cci_correction':
        from pandas_ta_classic import cci
        fast = cci(bars.high,bars.low,close,length=length,talib=False)
        slow = cci(bars.high,bars.low,close,length=200,talib=False)
        if fast is None or slow is None:
            return neutral
        entry = (slow > rule.level) & (fast < -rule.level)
        exit = (slow < -rule.level) & (fast > rule.level)
    elif name == 'ta4j_macdv_momentum':
        from pandas_ta_classic import atr
        spread = atr(bars.high,bars.low,close,length=length,talib=False)
        if spread is None:
            return neutral
        fast = close.ewm(span=12,adjust=False,min_periods=12).mean()
        slow = close.ewm(span=26,adjust=False,min_periods=26).mean()
        value = 100 * (fast-slow) / spread.replace(0,np.nan)
        signal = value.rolling(9).mean()
        entry = _cross_up(value, signal) & (value >= rule.level)
        exit = (value < signal) | (value < -rule.level)
    elif name == 'ta4j_moving_momentum':
        fast = close.ewm(span=9,adjust=False,min_periods=9).mean()
        slow = close.ewm(span=26,adjust=False,min_periods=26).mean()
        macd = fast - slow
        signal = macd.ewm(span=18,adjust=False,min_periods=18).mean()
        recent_low,recent_high = bars.low.rolling(length).min(),bars.high.rolling(length).max()
        stochastic = 100 * (close-recent_low) / (recent_high-recent_low).replace(0,np.nan)
        entry = (macd > 0) & (macd > signal) & _cross_down(stochastic,rule.level)
        exit = (macd < 0) & (macd < signal) & _cross_up(stochastic,100-rule.level)
    elif name.startswith('ehlers_'):
        if name == 'ehlers_reflex_turn':
            difference = _reflex(close, length, detrend=True)
        elif name == 'ehlers_trendflex_cross':
            difference = _reflex(close, 20, detrend=False) - _reflex(close, length, detrend=False)
        elif name == 'ehlers_cyber_cycle':
            cycle = _cyber_cycle((bars.high + bars.low) / 2, length)
            difference = cycle.diff()
        elif name == 'ehlers_center_gravity':
            price = (bars.high + bars.low) / 2
            ages = np.arange(length, 0, -1)
            moment = price.rolling(length).apply(lambda window: window @ ages, raw=True)
            center = (length + 1) / 2 - moment / price.rolling(length).sum().replace(0, np.nan)
            difference = center.diff()
        elif name == 'ehlers_relative_vigor':
            move = _four_tap(close - bars.open).rolling(length).sum()
            spread = _four_tap(bars.high - bars.low).rolling(length).sum()
            vigor = move / spread.replace(0, np.nan)
            difference = vigor - _four_tap(vigor)
        elif name == 'ehlers_decycler_cross':
            prices = close.to_numpy()
            decycled = prices - _decycler_high_pass(prices, length)
            oscillator = _decycler_high_pass(decycled, length / 2)
            difference = pd.Series(oscillator, index=close.index) / close.replace(0, np.nan)
            difference.iloc[:length] = np.nan
        elif name == 'ehlers_laguerre_filter_cross':
            if close.empty:
                return neutral
            difference = close - _laguerre_filter(close, (length - 1) / (length + 1))
            difference.iloc[:max(20, length)] = np.nan
        elif name == 'ehlers_instantaneous_trendline':
            trend = _instantaneous_trendline((bars.high + bars.low) / 2, length)
            difference = trend.diff(2)
        elif name == 'ehlers_voss_cross':
            difference = _voss_difference(close, length)
        else:
            raise ValueError('Unknown Ehlers strategy rule: ' + name)
        entry = (difference.shift(1) <= 0) & (difference > 0)
        exit = (difference.shift(1) >= 0) & (difference < 0)
    else:
        raise ValueError('Unknown daily strategy rule: '+name)
    return pd.Series(np.select([exit.fillna(False),entry.fillna(False)],[-1,1],default=0),index=close.index)
