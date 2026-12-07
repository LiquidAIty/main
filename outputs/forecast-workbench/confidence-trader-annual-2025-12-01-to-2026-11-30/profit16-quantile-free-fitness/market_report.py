# Entity: Trading
# Relationship: Reports market-level fitness results against the original accounts and checks directional accuracy and capital efficiency separately.

from collections import defaultdict
import csv
from math import fsum
from pathlib import Path
from statistics import median

from run import ARMS, HERE, MARKETS, ROOT, configure_replay, load_module, replay


LABELS = {'fixed': 'No fitness, full votes', '7': '7 outcomes', '15': '15 outcomes', '30': '30 outcomes'}


def rows_from(name):
    with (HERE / name).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def ratio(a, b):
    return a / b if b else None


def money(amount):
    return ('−' if amount < 0 else '') + f'${abs(amount):,.0f}'


def percent(value):
    return f'{value:.2%}' if value is not None else '—'


def edge_measure(accounts, ticker):
    by_bot = defaultdict(dict)
    for row in accounts:
        if row['ticker'] == ticker:
            by_bot[row['bot']][row['arm']] = row
    kept = []
    for arms in by_bot.values():
        peaks = [float(arms[arm]['peakCapital']) for arm in ARMS]
        if min(peaks) > 0 and max(peaks) - min(peaks) <= .01 * max(peaks):
            kept.append(arms)
    returns = {}
    for arm in ARMS[1:]:
        changes = [float(row[arm]['pnl']) - float(row['fixed']['pnl']) for row in kept]
        returns[arm] = {'accounts':len(changes), 'deltaVersusFullVotes':fsum(changes),
                        'medianDeltaVersusFullVotes':median(changes) if changes else None}
    return returns


def main():
    configure_replay()
    report = load_module('corrected_fitness_market_support', ROOT / 'winning-trade-fitness' / 'report.py')
    bundle = replay.read(HERE / 'validated-inputs.json.gz')
    summary = replay.read(HERE / 'summary.json')
    originals = rows_from('original-trades.csv')
    accounts = rows_from('full-accounts.csv')
    cash = bundle['startingCapital']
    baseline_peaks = defaultdict(float)
    for row in originals:
        key = row['ticker'], row['bot']
        baseline_peaks[key] = max(baseline_peaks[key], float(row['peakPrincipal']))
    output, coverage_rows, direction_rows = [], [], []
    lines = ['# Fitness comparison on the named quantile-free roster', '',
             'December 1, 2025 through November 30, 2026. All accounts are separate $100,000 simulations. '
             'The market totals add their results for comparison. Drawdown uses their aligned sum of daily equity.', '',
             'The no-fitness arm takes each available directional vote at −1, 0, or +1 before existing Kronos lead decay. '
             'The 7-, 15-, and 30-outcome arms weight the same forecasts by the saved causal fitness method. '
             'All four keep the same saved GARCH and GJR-GARCH records and pyramid agreement rule.', '']
    for ticker in MARKETS:
        base = [case for case in bundle['cases'] if case['ticker']==ticker and replay.eligible(case)]
        original_pnl = fsum(case['pnl'] for case in base)
        original_peak = fsum(baseline_peaks[ticker, case['bot']] for case in base)
        original_gross = fsum(float(row['grossInvestedPrincipal']) for row in originals if row['ticker']==ticker)
        original_drawdown = report.portfolio_drawdown([[day['equity'] for day in case['equity']] for case in base], cash)[1]
        original_losses = [float(row['pnl']) for row in originals
                           if row['ticker']==ticker and row['closed']=='True' and float(row['pnl'])<0]
        original = dict(ticker=ticker, arm='original', originalPnl=original_pnl, pnl=original_pnl,
                        deltaPct=0., peakPrincipal=original_peak, additionalPeakPrincipal=0.,
                        pnlPerPeakDollar=ratio(original_pnl, original_peak),
                        pnlPerGrossDollar=ratio(original_pnl, original_gross), maxDrawdown=original_drawdown,
                        convertedWinners=0, winnerPnl=fsum(float(r['pnl']) for r in originals
                                                          if r['ticker']==ticker and r['originalWinner']=='True'),
                        winnerIncrement=0., countAdds=0, countAddedPrincipal=0.,
                        closedLosses=len(original_losses), closedLossPnl=fsum(original_losses))
        market_rows = [original]
        for arm in ARMS:
            row = next(r for r in summary['summary'] if r['group']==ticker and r['arm']==arm)
            assert row['allAccountCount']==len(base)
            market_rows.append(dict(ticker=ticker, arm=arm, originalPnl=original_pnl, pnl=row['allPnl'],
                                    deltaPct=ratio(row['allPnl']-original_pnl, abs(original_pnl)),
                                    peakPrincipal=row['allPeakPrincipalSum'],
                                    additionalPeakPrincipal=row['allPeakPrincipalSum']-original_peak,
                                    pnlPerPeakDollar=row['allNetPerPeakDollar'], pnlPerGrossDollar=row['allNetPerGrossDollar'],
                                    maxDrawdown=row['sumEquityDrawdown'], convertedWinners=row['winnersTurnedLosses'],
                                    winnerPnl=row['winnerReplayPnl'], winnerIncrement=row['winnerIncrement'],
                                    countAdds=row['allCountAdds'], countAddedPrincipal=row['allCountPrincipal'],
                                    closedLosses=row['allClosedLosses'], closedLossPnl=row['allClosedLossPnL']))
        output.extend(market_rows)
        lines += [f'## {ticker}', '',
                  '| Mode | Net P&L | Change vs original | Additional peak principal | Profit per peak dollar | Max drawdown | Winners closed at a loss | Count adds | Added principal | Closed losses |',
                  '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
        for row in market_rows:
            label = 'Original bot' if row['arm']=='original' else LABELS[row['arm']]
            lines.append(f"| {label} | {money(row['pnl'])} | {percent(row['deltaPct'])} | "
                         f"{money(row['additionalPeakPrincipal'])} | {percent(row['pnlPerPeakDollar'])} | "
                         f"{percent(row['maxDrawdown'])} | {row['convertedWinners']} | {row['countAdds']} | "
                         f"{money(row['countAddedPrincipal'])} | {row['closedLosses']} |")
        paired = edge_measure(accounts, ticker)
        checks = bundle['directionChecks'][ticker]
        common_days = [day for day in bundle['sessions'] if all(checks[a][day][0] and checks[a][day][1] for a in ARMS)]
        for arm in ARMS:
            predictions = checks[arm]
            direction_rows.append(dict(ticker=ticker, arm=arm, sessions=len(predictions),
                                       signedCalls=sum(bool(v[0]) for v in predictions.values()),
                                       commonNonzeroDates=len(common_days),
                                       correctCommonDates=sum(predictions[day][0]==predictions[day][1] for day in common_days),
                                       commonAccuracy=ratio(sum(predictions[day][0]==predictions[day][1] for day in common_days),len(common_days))))
        paired_change = paired['7']['deltaVersusFullVotes']
        lines += ['', f"Among the {paired['7']['accounts']} accounts with peak principal within 1% across all four arms, "
                  f"switching from full votes to 7 outcomes changed net P&L by {money(paired_change)}. "
                  'The direction check compares the sign of immediate Count with the next close-to-close direction '
                  'on dates with a nonzero call in all four arms. These diagnostics can distinguish exposure from '
                  'directional skill without establishing a causal attribution for the profit difference.', '']
        for model, available in bundle['forecastCoverage'][ticker].items():
            coverage_rows.append(dict(ticker=ticker, model=model, availableSavedVotes=available,
                                      scoredSessions=len(bundle['sessions']), missing=len(bundle['sessions'])-available))
    lines += ['Percentage change uses the absolute original P&L as the denominator, so improving a loss appears positive. '
              'Additional peak principal compares the sums of each account’s own peak, even when their peak dates differ. '
              'Profit includes recorded costs and year-end marks. The winner file contains the same original trade keys in each arm.', '',
              '[Per-market numbers](per-market.csv) · [Direction check](direction-check.csv) · '
              '[Saved vote coverage](forecast-coverage.csv) · [Full trade and budget report](results.md)']
    report.save_csv('per-market.csv',output)
    report.save_csv('direction-check.csv',direction_rows)
    report.save_csv('forecast-coverage.csv',coverage_rows)
    (HERE / 'market-results.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    for row in output:
        print(row['ticker'],row['arm'],money(row['pnl']),percent(row['deltaPct']),
              money(row['additionalPeakPrincipal']),percent(row['pnlPerPeakDollar']),
              percent(row['maxDrawdown']),row['convertedWinners'])


if __name__ == '__main__':
    main()
