# Entity: Trading
# Relationship: Matches replayed positions to the fixed annual original-trade cohort and reports trade, account, risk, and forecast-budget evidence.

import csv
import json
from collections import defaultdict, deque
from math import fsum, isclose
from statistics import median
import sys

if 'winning_fitness_replay' in sys.modules:
    from winning_fitness_replay import ARMS, HERE, MARKETS, ROOT, completed_path, eligible, read, write
else:
    from replay import ARMS, HERE, MARKETS, ROOT, completed_path, eligible, read, write


def save_csv(name, rows):
    if not rows:
        return
    with (HERE / name).open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(key for row in rows for key in row)))
        writer.writeheader()
        writer.writerows(rows)


def positions(closed, open_position):
    trades = {entry_key(trade): (trade, True) for trade in closed}
    assert len(trades) == len(closed), 'Duplicate daily entry identity'
    if open_position:
        key = entry_key(open_position)
        assert key not in trades
        trades[key] = (open_position, False)
    return trades


def entry_key(trade):
    fill = trade['open']
    return fill['session'], fill['side']


def exposure(trade, is_closed, prices, count_orders):
    open_fill = trade['open']
    adds = trade['adds']
    closes = trade['closes']
    open_sessions = defaultdict(list)
    opening = [open_fill, *adds]
    for fill in sorted([*opening, *closes], key=lambda row: (row['timestamp'], row['id'])):
        open_sessions[fill['session']].append(fill)
    opening_ids = {fill['id'] for fill in opening}
    direction = 1 if open_fill['side'] in ('buy', 'buy_to_open') else -1
    end = closes[-1]['session'] if is_closed else max(prices)
    capacity = 0.
    lots = deque()
    cash = 0.
    shares = 0.
    high_mark = 0.
    drawdown = 0.
    for date, mark in prices.items():
        if not open_fill['session'] <= date <= end:
            continue
        for fill in open_sessions.get(date, []):
            quantity, price = fill['quantity'], fill['price']
            cash -= fill['tradeCost']
            if fill['id'] in opening_ids:
                shares += quantity
                cash -= direction * quantity * price
                lots.append((quantity, price))
                capacity = max(capacity, fsum(q*p for q, p in lots))
            else:
                cash += direction * quantity * price
                shares -= quantity
                remaining = quantity
                while remaining > 1e-8:
                    size, basis = lots.popleft()
                    if size > remaining + 1e-8:
                        lots.appendleft((size-remaining, basis))
                    remaining -= size
        equity = cash + direction * shares * mark
        high_mark = max(high_mark, equity)
        drawdown = max(drawdown, high_mark - equity)
    pnl = trade['pnl'] if is_closed else equity
    if is_closed:
        assert isclose(equity, pnl, rel_tol=0, abs_tol=.02), (open_fill, equity, pnl)
    count = [fill for fill in adds if fill['orderId'] in count_orders]
    gross = fsum(fill['quantity']*fill['price'] for fill in opening)
    return dict(pnl=pnl, exit=end, closed=is_closed, peakPrincipal=capacity,
                profitPerPeakDollar=pnl/capacity if capacity else None,
                grossInvestedPrincipal=gross, profitPerGrossDollar=pnl/gross if gross else None,
                dollarDrawdown=drawdown, openingShares=open_fill['quantity'],
                allAdds=len(adds), countAdds=len(count),
                allAddSizes=json.dumps([[fill['session'],fill['quantity'],fill['price'],fill['orderId'] in count_orders]
                                        for fill in adds]),
                countShares=fsum(fill['quantity'] for fill in count),
                countPrincipal=fsum(fill['quantity']*fill['price'] for fill in count),
                countAddSizes=json.dumps([[fill['session'],fill['quantity'],fill['price']] for fill in count]))


def portfolio_drawdown(accounts, starting_capital):
    equity = [fsum(values) for values in zip(*accounts, strict=True)]
    top = starting_capital * len(accounts)
    max_dollars = max_ratio = 0.
    for value in equity:
        top = max(top, value)
        max_dollars = max(max_dollars, top - value)
        max_ratio = max(max_ratio, 1-value/top)
    return max_dollars, max_ratio


def budgets(bundle):
    models = bundle['retainedDirectional']
    volatility = bundle['volatility']
    # Preserve the frozen two-GARCH volatility history independently of the tested directional weights.
    vol_history = 30
    sample = read(ROOT / 'volatility-sensitivity' / 'model-audit.json')['rows']
    times = {row['model']:row['secondsP50'] for row in sample if row['ticker']=='Pooled' and row['lead']==1
             and row.get('secondsP50') is not None}
    assert set([*models, *volatility]) <= set(times)
    scored_days = 21
    results = []
    for arm in ARMS:
        w = 0 if arm == 'fixed' else int(arm)
        earlier = 6 if w else 0
        a = len(models)*(scored_days+w)+earlier
        b = len(volatility)*scored_days
        constant = len(volatility)*vol_history
        seconds = fsum(times[m] for m in models)*(scored_days+w)+earlier*times['kronos-mini.ohlc']
        seconds += fsum(times[m] for m in volatility)*scored_days
        results.append(dict(arm=arm, directionalResolvedPerLead=w, scoredDays=scored_days,
                            scoredForecasts=scored_days*(len(models)+len(volatility)),
                            directionalInitialization=w*len(models)+earlier,
                            constantVolatilityInitialization=constant,
                            slotsWithCachedVolFitness=a+b, slotsColdAllModels=a+b+constant,
                            serialMinutesWithCachedVolFitness=seconds/60,
                            serialMinutesColdAllModels=(seconds+vol_history*fsum(times[m] for m in volatility))/60))
    control = results[-1]
    for row in results:
        row['slotsSavedVs30'] = control['slotsColdAllModels']-row['slotsColdAllModels']
        row['estimatedMinutesSavedVs30'] = control['serialMinutesColdAllModels']-row['serialMinutesColdAllModels']
    return results


def write_report(bundle, summary, forecasts, original_rows, exclusions):
    fixed_weight = bundle.get('fixedDirectionalWeight', .5)
    labels = {'fixed':f'No fitness, {fixed_weight:.2f} per vote', '7':'7 outcomes', '15':'15 outcomes', '30':'30 outcomes'}
    rows = [row for row in summary if row['group']=='ALL']
    control = next(row for row in rows if row['arm']=='30')
    original_loss_count = sum(row['closed'] and row['pnl']<0 for row in original_rows)
    original_loss_pnl = fsum(row['pnl'] for row in original_rows if row['closed'] and row['pnl']<0)
    lines = ['# Confidence Count fitness on the saved annual study', '',
             f"{bundle['sessions'][0]} through {bundle['sessions'][-1]}. SPY, GLD, and USO. "
             f"{control['allAccountCount']} independently simulated ${bundle['startingCapital']:,.0f} accounts. "
             f"Fees {bundle['feeBps']:g} bp per side. Slippage ${bundle['slippagePerShare']:g} per share. "
             'Zero new forecasts and zero broker orders.', '',
             f"The saved original comparison held {len(bundle['cases'])} accounts. "
             f"The current evaluator rejects {len(exclusions)} archived bot–ticker accounts before replay. "
             'Their original trade counts and identifiers are retained in the eligibility export.', '', '## Fixed original winning trades', '',
             f"The saved original receipts contain {control['baselineWinnerCount']:,} closed trades with positive net P&L. "
             f"Their original net P&L totals ${control['winnerOriginalPnl']:,.2f}. "
             'Each arm is matched to the same original opening session and side within the same bot and ticker.', '',
             '| Directional fitness | Matched | Missed entries | Net P&L | Change vs original | Sum of peak principal | P&L / peak principal | Worst trade drawdown | Count adds | Added principal | Winners closed at a loss |',
             '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for row in rows:
        lines.append(f"| {labels[row['arm']]} | {row['matchedWinners']} | {row['missedWinningEntries']} | "
                     f"${row['winnerReplayPnl']:,.2f} | ${row['winnerIncrement']:,.2f} | "
                     f"${row['winnerPeakPrincipalSum']:,.2f} | {row['winnerNetPerPeakDollar']:.2%} | "
                     f"${row['worstWinnerTradeDrawdown']:,.2f} | {row['winnerCountAdds']} | "
                     f"${row['winnerCountPrincipal']:,.2f} | {row['winnersTurnedLosses']} |")
    lines += ['', 'Missed entries stay on the original list. They contribute no simulated profit for that arm and forgo the original winner’s profit. '
              'Positions still open at the annual cutoff are marked at the last saved close. The original winner list includes only trades with completed exits. '
              'The trade file retains changed exit dates, share counts, prices and quantities for every Count addition.', '',
              '## Full original cohort', '',
              f"Original accounts earned ${control['allOriginalPnl']:,.2f}. Their {original_loss_count:,} closed losses totaled ${original_loss_pnl:,.2f}. "
              'Each arm replays entire accounts chronologically, preserving capital and risk constraints throughout.', '',
              '| Directional fitness | Net P&L | Sum of peak principal | P&L / peak principal | Drawdown on summed equity | Worst account drawdown | Closed losses | Closed loss P&L | Count adds | Added principal |',
              '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for row in rows:
        lines.append(f"| {labels[row['arm']]} | ${row['allPnl']:,.2f} | ${row['allPeakPrincipalSum']:,.2f} | "
                     f"{row['allNetPerPeakDollar']:.2%} | {row['sumEquityDrawdown']:.2%} | {row['worstAccountDrawdown']:.2%} | "
                     f"{row['allClosedLosses']} | ${row['allClosedLossPnL']:,.2f} | {row['allCountAdds']} | ${row['allCountPrincipal']:,.2f} |")
    lines += ['', 'Summed equity aligns independent accounts on each date. It measures the combined historical series of those accounts. '
              'The sum of peak principal adds each separate account’s peak, which may occur on a different date.', '', '## Rankings', '']
    rankings = [('Original winners by net profit','winnerReplayPnl',True), ('Full cohort by net profit','allPnl',True),
                ('Full cohort by profit per peak dollar','allNetPerPeakDollar',True),
                ('Full cohort by lower drawdown on summed equity','sumEquityDrawdown',False)]
    for name, field, reverse in rankings:
        order = sorted(rows,key=lambda row:row[field],reverse=reverse)
        lines.append('- ' + name + ' — ' + ' → '.join(labels[row['arm']] for row in order))
    for row in rows:
        if row['arm']=='fixed':
            continue
        lines.append(f"- {labels[row['arm']]} compared with fixed weights — "
                     f"${row['totalDeltaVsFixed']:,.2f} full-cohort P&L change. "
                     f"{row['betterThanFixed']} accounts improved, {row['worseThanFixed']} declined, "
                     f"and {row['equalToFixed']} tied to the nearest cent. "
                     f"Median account change ${row['medianDeltaVsFixed']:,.2f}.")
    lines += ['- Lowest forecast requirement — ' + ' → '.join(labels[row['arm']] for row in forecasts), '',
              '## Forecast requirements per new ticker', '',
              'For 21 scored sessions. Directional initialization uses the arm’s own limit of 0, 7, 15 or 30 resolved outcomes per lead. '
              'Each adaptive arm budgets six earlier Kronos paths so seven-lead outcomes can resolve. '
              'The unchanged volatility policy has its own 30-outcome history for each of two GARCH models, shown separately as 60 cold volatility forecasts. '
              'Historical fitting candles are inputs and excluded from forecast counts. These figures assume continuous valid outcomes. '
              'Missing or unresolved outcomes can extend an initialization period.', '',
              '| Arm | Scored slots | Directional initialization | Total with saved volatility fitness | Total starting cold | Est. cold serial minutes | Slots saved vs 30 |',
              '| --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for row in forecasts:
        lines.append(f"| {labels[row['arm']]} | {row['scoredForecasts']} | {row['directionalInitialization']} | "
                     f"{row['slotsWithCachedVolFitness']} | {row['slotsColdAllModels']} | "
                     f"{row['serialMinutesColdAllModels']:.1f} | {row['slotsSavedVs30']} |")
    lines += ['', 'Serial estimates use archived per-model median durations. They do not include study setup, execution replays, or machine pauses.', '',
              '## Roster and method', '',
              'Directional IDs — ' + ', '.join(f'`{model}`' for model in bundle['retainedDirectional']) + '.', '',
              'Volatility IDs — ' + ', '.join(f'`{model}`' for model in bundle['volatility']) + '.', '',
              bundle.get('rosterDescription', 'The archived Profit 16 roster listed two quantile models. '
                         'This earlier comparison omitted both and used its other 14 directional models.') + ' '
              'Each arm used the same raw pyramiding policy, executed opening basis, seven-lead Kronos path and geometric lead decay. '
              'The existing chronological fitter uses only resolved outcomes available by the observation cutoff and retains its 15-observation half-life. '
              f'The no-fitness arm assigns multiplier {fixed_weight:g} to every available directional vote. '
              'All four read the same saved volatility records and agreement rule.', '',
              'These are retrospective results from a single annual period. Conditional performance on historical winners describes management of those opportunities. '
              'It supplies neither an entry-selection rule nor independent evidence of future returns.', '',
              '[Trade matches for original winners](matched-winners.csv) · [All original trade matches](full-trade-cohort.csv) · '
              '[Account results](full-accounts.csv) · [By-market aggregates](summary.csv) · [Forecast budget](forecast-budget.csv)']
    (HERE / 'results.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')


def main():
    bundle = read(HERE / 'validated-inputs.json.gz')
    markets = {ticker:{bar['session']:bar['close'] for bar in read(ROOT/'market'/f'{ticker}-daily.json')['rows']
                       if bar['session'] in bundle['sessions']} for ticker in MARKETS}
    accounts = defaultdict(list)
    winners = defaultdict(list)
    original_rows, trade_rows, full_rows, new_trades, exclusions = [], [], [], [], []
    for case in bundle['cases']:
        ticker, bot = case['ticker'], case['bot']
        if not eligible(case):
            exclusions.append(dict(ticker=ticker,bot=bot,source=case['source'],reason='backtest_strategy_archived',
                                   originalPnl=case['pnl'],closedTrades=len(case['positions']),
                                   originalWinners=sum(trade['pnl']>0 for trade in case['positions'])))
            continue
        prices = markets[ticker]
        originals = positions(case['positions'], case['openPosition'])
        originals_info = {key:exposure(*trade, prices, ()) for key, trade in originals.items()}
        assert isclose(fsum(r['pnl'] for r in originals_info.values()), case['pnl'], rel_tol=0, abs_tol=.03)
        for key, original in originals_info.items():
            original_rows.append(dict(ticker=ticker, bot=bot, source=case['source'], entry=key[0], side=key[1],
                                      originalWinner=original['closed'] and original['pnl']>0, **original))
        for arm in ARMS:
            path = completed_path(case, arm)
            if case['fills'] and not path.exists():
                raise ValueError(f'Unsettled account {ticker}/{bot}/{arm}')
            if case['fills']:
                saved = read(path)
                assert saved['source'] == case['source']
                records = positions(saved['positions'], saved['openPosition'])
                actual = {key:exposure(*trade, prices, saved['countAddOrderIds']) for key, trade in records.items()}
                assert isclose(fsum(r['pnl'] for r in actual.values()), saved['metrics']['pnl'], rel_tol=0, abs_tol=.03)
                equity = [row['equity'] for row in saved['equity']]
                m = saved['metrics']
                assert m['count_exits'] == 0
            else:
                assert not originals and abs(case['pnl']) < .005
                m = {'pnl':0., 'peak_commitment':0., 'drawdown':0., 'dollar_drawdown':0., 'fees':0.}
                actual, saved = {}, {'id':'no-original-entry', 'processSeconds':0.}
                equity = [bundle['startingCapital']]*len(bundle['sessions'])
            row = dict(ticker=ticker, bot=bot, arm=arm, receipt=saved['id'], originalSource=case['source'],
                       originalPnl=case['pnl'], pnl=m['pnl'], additionalPnl=m['pnl']-case['pnl'],
                       peakCapital=m['peak_commitment'], maxDrawdown=m['drawdown'],
                       dollarDrawdown=m['dollar_drawdown'], fees=m['fees'],
                       grossInvestedPrincipal=fsum(r['grossInvestedPrincipal'] for r in actual.values()),
                       closedTrades=sum(r['closed'] for r in actual.values()),
                       closedLosses=sum(r['closed'] and r['pnl']<0 for r in actual.values()),
                       closedLossPnL=fsum(r['pnl'] for r in actual.values() if r['closed'] and r['pnl']<0),
                       playedButNoneOriginal=len(set(actual)-set(originals)),
                       originalEntriesMissed=len(set(originals)-set(actual)),
                       pyramidFills=sum(r['allAdds'] for r in actual.values()),
                       countAdds=sum(r['countAdds'] for r in actual.values()),
                       countShares=fsum(r['countShares'] for r in actual.values()),
                       countPrincipal=fsum(r['countPrincipal'] for r in actual.values()), processSeconds=saved['processSeconds'])
            full_rows.append(row)
            accounts[arm].append((row,equity))
            for key in set(actual)-set(originals):
                new_trades.append(dict(ticker=ticker,bot=bot,arm=arm,entry=key[0],side=key[1],**actual[key]))
            for key, original in originals_info.items():
                replayed = actual.get(key)
                is_winner = original['closed'] and original['pnl']>0
                reference = {'ticker':ticker,'bot':bot,'arm':arm,'originalSource':case['source'],
                             'variantReceipt':saved['id'],'entry':key[0],'side':key[1],
                             'originalWinner':is_winner,'originalClosed':original['closed'],
                             'originalExit':original['exit'],'originalPnl':original['pnl'],
                             'originalPeakPrincipal':original['peakPrincipal']}
                if replayed is None:
                    paired = dict(reference, status='entry_not_executed', additionalPnl=None,
                                  opportunityDelta=-original['pnl'])
                else:
                    paired = dict(reference, **replayed, status='observed',
                                  additionalPnl=replayed['pnl']-original['pnl'],
                                  opportunityDelta=replayed['pnl']-original['pnl'],
                                  originalExitMatched=original['closed']==replayed['closed'] and original['exit']==replayed['exit'],
                                  winnerBecameClosedLoss=is_winner and replayed['closed'] and replayed['pnl']<0)
                trade_rows.append(paired)
                if is_winner:
                    winners[arm].append(paired)
    summary=[]
    reference_arm = bundle.get('controlArm', 'fixed')
    fixed_results = {(row['ticker'],row['bot']):row['pnl'] for row, _ in accounts[reference_arm]}
    for group in ('ALL', *MARKETS):
        for arm in ARMS:
            win = [row for row in winners[arm] if group=='ALL' or row['ticker']==group]
            projected = [row for row in win if row['status']=='observed']
            win_pnl = fsum(r['pnl'] for r in projected)
            principal = fsum(r['peakPrincipal'] for r in projected)
            winner_gross = fsum(r['grossInvestedPrincipal'] for r in projected)
            full = [(row, eq) for row, eq in accounts[arm] if group=='ALL' or row['ticker']==group]
            table = [p[0] for p in full]
            full_peak = fsum(row['peakCapital'] for row in table)
            full_pnl = fsum(row['pnl'] for row in table)
            full_gross = fsum(row['grossInvestedPrincipal'] for row in table)
            paired_delta = [row['pnl']-fixed_results[row['ticker'],row['bot']] for row in table]
            dd, ratio = portfolio_drawdown([p[1] for p in full], bundle['startingCapital'])
            summary.append(dict(group=group, arm=arm, baselineWinnerCount=len(win), matchedWinners=len(projected),
                                missedWinningEntries=len(win)-len(projected),
                                differentWinnerExits=sum(not r['originalExitMatched'] for r in projected),
                                winnersTurnedLosses=sum(r['winnerBecameClosedLoss'] for r in projected),
                                winnerOriginalPnl=fsum(r['originalPnl'] for r in win),winnerReplayPnl=win_pnl,
                                winnerIncrement=fsum(r['opportunityDelta'] for r in win),winnerPeakPrincipalSum=principal,
                                winnerNetPerPeakDollar=win_pnl/principal if principal else None,
                                winnerGrossInvestedPrincipal=winner_gross,
                                winnerNetPerGrossDollar=win_pnl/winner_gross if winner_gross else None,
                                worstWinnerTradeDrawdown=max((r['dollarDrawdown'] for r in projected),default=0.),
                                winnerCountAdds=sum(r['countAdds'] for r in projected),
                                winnerCountPrincipal=fsum(r['countPrincipal'] for r in projected),
                                allAccountCount=len(table),allOriginalPnl=fsum(r['originalPnl'] for r in table),allPnl=full_pnl,
                                allPeakPrincipalSum=full_peak,allNetPerPeakDollar=full_pnl/full_peak,
                                allGrossInvestedPrincipal=full_gross,allNetPerGrossDollar=full_pnl/full_gross,
                                totalDeltaVsFixed=fsum(paired_delta),medianDeltaVsFixed=median(paired_delta),
                                betterThanFixed=sum(delta>.005 for delta in paired_delta),
                                worseThanFixed=sum(delta<-.005 for delta in paired_delta),
                                equalToFixed=sum(abs(delta)<=.005 for delta in paired_delta),
                                allFees=fsum(r['fees'] for r in table),allClosedTrades=sum(r['closedTrades'] for r in table),
                                allClosedLosses=sum(r['closedLosses'] for r in table),allClosedLossPnL=fsum(r['closedLossPnL'] for r in table),
                                sumEquityDrawdown=ratio,sumEquityDollarDrawdown=dd,
                                worstAccountDrawdown=max(r['maxDrawdown'] for r in table),
                                medianAccountDrawdown=median(r['maxDrawdown'] for r in table),
                                allCountAdds=sum(r['countAdds'] for r in table),
                                allCountPrincipal=fsum(r['countPrincipal'] for r in table)))
    save_csv('original-trades.csv', original_rows)
    save_csv('matched-winners.csv', [row for row in trade_rows if row['originalWinner']])
    save_csv('full-trade-cohort.csv', trade_rows)
    save_csv('other-executed-trades.csv', new_trades)
    save_csv('full-accounts.csv', full_rows)
    save_csv('summary.csv', summary)
    slots = budgets(bundle)
    save_csv('forecast-budget.csv', slots)
    save_csv('excluded-archived-accounts.csv', exclusions)
    write(HERE / 'summary.json', {'summary':summary,'budgets':slots,'scoredSessions':len(bundle['sessions']),
                                 'directionalModels':bundle['retainedDirectional'],'volatilityModels':bundle['volatility'],
                                 'omitted':bundle['excluded'],'originalTrades':len(original_rows),
                                 'originalClosedLosses':sum(row['closed'] and row['pnl']<0 for row in original_rows),
                                 'originalClosedLossPnL':fsum(row['pnl'] for row in original_rows if row['closed'] and row['pnl']<0),
                                 'excludedAccounts':exclusions,'newForecasts':0,'brokerOrders':0})
    write_report(bundle, summary, slots, original_rows, exclusions)
    print(json.dumps([row for row in summary if row['group']=='ALL'], indent=2))


if __name__ == '__main__':
    main()
