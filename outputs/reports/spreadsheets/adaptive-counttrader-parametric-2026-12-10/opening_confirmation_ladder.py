# Entity: Trading
# Relationship: Replays native-clock opening confirmation rungs and scores their dated market and forecast votes with prior-session fitness.
import csv
import gzip
import json
from collections import Counter, defaultdict, deque
from math import fsum, isfinite

from opening_direction_cross_checks import ANALOGUE, DIRECT, archive_heads
from study_inputs import ANNUAL, FEE, NATIVE, OPENING, OUT, SPLIT, SYMBOLS, divide, iso, read, sign, stamp, write_csv
from app.python_models.frogtrader_agreement import FIT_HALF_LIFE


RUNGS = (
    (('Brusco Opening Bias', 'Gap Continuation', 'Gap Fade'), None),
    (('Opening Gap Reversal', 'Pderer ORB', 'Stocks in Play'), DIRECT[0]),
    (('Existing CountTrader', 'VWAP Trend', 'VWAP Reclaim'), DIRECT[1]),
    (('Ascendro Break and Retest', 'Saarva ORB', 'Noise Area Momentum'), DIRECT[2]),
    (('Bateman ORB', 'Opening Session Momentum'), ANALOGUE),
)
PRIMARY = 'Opening continuation 30m occupancy'
FORECAST_HEADS = (*DIRECT, ANALOGUE)
SHORT_CLOCK_UNAVAILABLE = {'Opening Gap Reversal'}
INTERVAL = {'Saarva ORB': 900, 'Noise Area Momentum': 1800, 'Opening Session Momentum': 1800}
assert {source for names, _ in RUNGS for source in names} == set(NATIVE)

# Each active opening rung starts with three equally sized card slots. The learned fitness still weights each vote.
OPENING_TRIPLETS = (
    ('Brusco Opening Bias', 'Gap Continuation', 'Gap Fade'),
    ('Pderer ORB', 'Stocks in Play', 'VWAP Trend'),
    ('Existing CountTrader', 'Ascendro Break and Retest', 'VWAP Reclaim'),
    ('Saarva ORB', 'Noise Area Momentum', 'Bateman ORB'),
)
TRIPLET_POLICIES = (('positive weighted rung', 1, True), ('two-of-three weighted rung', 2, True),
                    ('positive rung without floor', 1, False), ('two-of-three without floor', 2, False))
MINIMUM_FIT = .50
ABLATION_REVIEW_FIT = .51


def rows(name):
    with (OUT / name).open(encoding='utf-8-sig', newline='') as stream:
        yield from csv.DictReader(stream)


def source_observations():
    observed = defaultdict(lambda: defaultdict(list))
    for row in rows('unified-opening-running-vote-events.csv'):
        source = row['source']
        if source in SHORT_CLOCK_UNAVAILABLE or source == 'Opening Session Momentum':
            continue
        key = row['ticker'], row['session']
        observed[key][stamp(row['time'])].append((source, int(row['vote']), row['newConfirmation'] == 'True'))
    return observed


def invalidations(zone_reads=None):
    expired = defaultdict(lambda: defaultdict(set))
    with gzip.open(OUT / 'unified-opening-state.jsonl.gz', 'rt', encoding='utf-8') as stream:
        for line in stream:
            day = json.loads(line)
            key = day['ticker'], day['session']
            for event in day['observations']:
                at = event['time']
                if event['state'] == 'CONFIRMATION_INVALIDATED':
                    expired[key][at].add(event['source'])
                elif event['state'] == 'REVERSAL_CANDIDATE':
                    expired[key][at].update(('Pderer ORB', 'Existing CountTrader'))
                elif (zone_reads is not None and event['state'] == 'LIQUIDITY_ZONE_READY'
                      and event['source'] == '30m Market Memory'):
                    zone_reads[key][at] = event['occupancy'] >= 3
    return expired


def fitness(history, source):
    scored = [(2 ** (-age / FIT_HALF_LIFE), results[source])
              for age, (_, results) in enumerate(reversed(history)) if source in results]
    weight = fsum(w * hits / calls for w, (hits, calls) in scored) / fsum(w for w, _ in scored) if len(scored) >= 2 else None
    return weight, len(scored), sum(calls for _, (_, calls) in scored)


def votes_for(sources, active, weights, at):
    votes = {}
    for source in sources:
        issued, vote = active.get(source, (0, 0))
        if not issued or at - issued >= 3600:
            continue
        votes[source] = (vote, weights[source][0], issued)
    return votes


def total(votes):
    return fsum(vote * weight for vote, weight, _ in votes.values() if weight is not None)


def side(value):
    return sign(value) if abs(value) > 1e-12 else 0


def fit_floor(weight):
    return 0. if weight is not None and weight < MINIMUM_FIT else weight


def grade(aggregate, key, direction, quote, targets):
    for target, price in targets.items():
        if price is None:
            continue
        group = aggregate[*key, target]
        group['opportunities'] += 1
        if direction:
            move = direction * (price - quote)
            group.update(calls=1, correct=int(move > 0), longs=int(direction > 0), shorts=int(direction < 0),
                         netBps=10000 * (move - FEE * (quote + price)) / quote)


def carry_positive_rungs(rungs, minimum_support):
    direction = side(total(rungs[0]))
    carried = 0.
    passed = 0
    for votes in rungs:
        subtotal = direction * total(votes)
        matching = sum(weight is not None and weight > 0 and vote == direction for vote, weight, _ in votes.values())
        if subtotal <= 1e-12 or matching < minimum_support:
            break
        carried += subtotal
        passed += 1
    return direction, carried, passed


def read_forecast_check(forecasts, weights, start):
    usable = {}
    for source in FORECAST_HEADS:
        issued, vote = forecasts.get(source, (0, 0))
        if issued and issued < start and vote in (-1, 0, 1):
            usable[source] = (vote, weights[source][0], issued)
    return total(usable)


def check_entry(ticker, date, at, raw, entry, active, forecasts, weights, scores, receipts):
    rung_votes = [votes_for(sources, active, weights, at) for sources, _ in RUNGS]
    market = {k: v for votes in rung_votes for k, v in votes.items()}
    equal_total = sum(v for v, _, _ in market.values())
    weighted_total = total(market)
    market_side, confirmed_side = side(weighted_total), int(entry['side'])
    start = raw['first']
    models = {}
    # A market direction supported by the confirmed range is required before opening the saved forecast bundle.
    if market_side and market_side == confirmed_side:
        for source in FORECAST_HEADS:
            issued, forecast_vote = forecasts.get(source, (0, 0))
            if issued and issued < start and forecast_vote in (-1, 0, 1):
                models[source] = (forecast_vote, weights[source][0], issued)
    forecast_total = total(models)
    combined_total = weighted_total + forecast_total
    fitted_models = sum(vote != 0 and weight is not None for vote, weight, _ in models.values())
    for index, ((sources, head), votes) in enumerate(zip(RUNGS, rung_votes, strict=True), 1):
        value = total(votes)
        model = models.get(head)
        receipts.append(dict(ticker=ticker, session=date, time=iso(at), rung=index, marketSources=' | '.join(sources),
            directionalMarketVotes=sum(vote != 0 for vote, _, _ in votes.values()), weightedMarketVote=value, forecastBuddy=head,
            forecastVote=model[0] if model else None, forecastWeight=model[1] if model else None,
            finalRungVote=value + total({head: model} if model else {}),
            sourceVotes=json.dumps({source: dict(vote=vote, weight=weight, observedAt=iso(issued),
                scoredSessions=weights[source][1], resolvedCalls=weights[source][2])
                for source, (vote, weight, issued) in votes.items()}, sort_keys=True)))
    quote = raw['quotes'][at]
    targets = {'next 60 minutes': raw['quotes'].get(at + 3600), 'official close': raw['officialClose']}
    choices = {
        'original confirmed direction': confirmed_side,
        'equal market cards': side(equal_total),
        'Fitness 7 market cards': market_side,
        'Fitness 7 and confirmed range': market_side if market_side == confirmed_side else 0,
        'Fitness 7 and agreeing forecast buddies': market_side if side(forecast_total) == market_side else 0,
        'paired score after forecast check': market_side if fitted_models and side(combined_total) == market_side else 0,
    }
    filtered_count = side(total({k: (v, fit_floor(w), t) for k, (v, w, t) in market.items()}))
    filtered_models = total({k: (v, fit_floor(w), t) for k, (v, w, t) in models.items()})
    filtered_side = filtered_count if filtered_count == confirmed_side else 0
    choices['50% floor, market only'] = filtered_side
    choices['50% floor, separate models agree'] = filtered_side if filtered_side == side(filtered_models) else 0
    cumulative = 0.
    prefixes = {}
    for index, votes in enumerate(rung_votes, 1):
        cumulative += total(votes)
        prefixes[f'Fitness 7 through market rung {index}'] = side(cumulative)
    for scope in (ticker, 'ALL', 'ALL Jul-Nov' if date >= SPLIT else 'ALL Dec-Jun'):
        for method, direction in (choices | prefixes).items():
            grade(scores, (scope, method), direction, quote, targets)
    cutoff, median = raw.get('cutoff'), raw.get('median')
    priced = models and cutoff and stamp(cutoff) < start and isinstance(median, (int, float)) and isfinite(median)
    return dict(ticker=ticker, session=date, time=iso(at), quote=quote, confirmedRange=confirmed_side,
        marketCards=equal_total, weightedOpeningCount=weighted_total, forecastCards=forecast_total,
        afterForecast=combined_total, medianForecastClose=median if priced else None,
        medianRoomAfterFees=market_side * (median - quote) - FEE * (median + quote) if priced else None,
        availableMarketVotes=sum(vote != 0 for vote, _, _ in market.values()),
        weightedMarketVotes=sum(vote != 0 and weight is not None for vote, weight, _ in market.values()),
        availableForecastVotes=sum(vote != 0 for vote, _, _ in models.values()), weightedForecastVotes=fitted_models,
        **choices)


def main():
    sessions = read(ANNUAL / 'scope.json')['scoredSessions']
    zone_reads = defaultdict(dict)
    observed, expired, heads = source_observations(), invalidations(zone_reads), archive_heads()
    original = {(r['ticker'], r['session']): r for r in rows('unified-opening-decisions.csv')
                if r['method'] == PRIMARY and r['confirmed'] == 'True'}
    scores = defaultdict(Counter)
    checks, receipts, source_stats, timeline = [], [], [], []
    qualified_scores = defaultdict(Counter)
    chain_timeline, chain_decisions = [], []
    reach = defaultdict(Counter)
    for ticker in SYMBOLS:
        history = deque(maxlen=7)
        archived = read(OPENING / f'{ticker}-evidence.json.gz')['days']
        daily = read(ANNUAL / 'market' / f'{ticker}-daily.json')['rows']
        indices = {row['session']: index for index, row in enumerate(daily)}
        for date in sessions:
            key = ticker, date
            raw = archived[date]
            position = indices[date]
            day, prior = daily[position], daily[position - 1]
            bars = {stamp(row['timestamp']): row for row in raw['bars']}
            first, finish = min(bars), stamp(day['availableAfter'])
            quotes = {at: row['open'] for at, row in bars.items()} | {finish: day['close']}
            if tuple(quotes) != tuple(range(first, finish + 1, 300)):
                raise ValueError(f'Incomplete five-minute quotes for {key}')
            forecasts = {name: vote for name, vote in heads[key].items() if name in FORECAST_HEADS}
            weights = {source: fitness(history, source) for source in (*NATIVE, *FORECAST_HEADS)}
            floor_weights = {source: (fit_floor(weight), count, calls) for source, (weight, count, calls) in weights.items()}
            active = {}
            pending = defaultdict(list)
            hits, total_calls = Counter(), Counter()
            entry = original.get(key)
            entry_at = stamp(entry['time']) if entry else None
            late = finish - 1800
            ready_zone = False
            first_pass = set()
            greatest = Counter()
            for at, quote in quotes.items():
                for source, direction, entry_price in pending.pop(at, ()):
                    total_calls[source] += 1
                    hits[source] += direction * (quote - entry_price) > 0
                for source in expired[key].get(at, ()):
                    active.pop(source, None)
                batch = observed[key].get(at, ())
                if at == late:
                    direction = sign(bars[first + 1500]['close'] - prior['close'])
                    batch = [*batch, ('Opening Session Momentum', direction, True)]
                for source, direction, new_observation in batch:
                    if source == 'Existing CountTrader' and not direction:
                        continue  # No crossing on this bar. Explicit range failure invalidates prior crossings.
                    active[source] = at, direction
                    target = at + INTERVAL.get(source, 300)
                    if new_observation and direction and target <= finish:
                        pending[target].append((source, direction, quote))
                if first < at < finish:
                    rung_totals = [total(votes_for(sources, active, weights, at)) for sources, _ in RUNGS]
                    timeline.append(dict(ticker=ticker, session=date, time=iso(at),
                        weightedOpeningCount=fsum(rung_totals), **{f'rung{index}': value
                        for index, value in enumerate(rung_totals, 1)}))
                    if (at - first) % 1800 == 0:
                        ready_zone = zone_reads[key].get(at, False)
                    triplets = {floor: [votes_for(names, active, selected, at) for names in OPENING_TRIPLETS]
                                for floor, selected in ((True, floor_weights), (False, weights))}
                    for policy, support, use_floor in TRIPLET_POLICIES:
                        rung_votes = triplets[use_floor]
                        direction, carry, passed = carry_positive_rungs(rung_votes, support)
                        greatest[policy] = max(greatest[policy], passed)
                        chain_timeline.append(dict(ticker=ticker, session=date, time=iso(at), policy=policy,
                            side=direction, rungsPassed=passed, earnedCount=direction * carry, zoneReady=ready_zone,
                            lateSessionVote=active.get('Opening Session Momentum', (0, None))[1]))
                        if (policy in first_pass or passed != len(OPENING_TRIPLETS) or not ready_zone
                                or entry_at is None or at < entry_at or at >= late or direction != int(entry['side'])):
                            continue
                        reference = float(entry['reference'])
                        if direction * (quote - reference) <= 0 or direction * (bars[at - 300]['close'] - reference) <= 0:
                            continue
                        first_pass.add(policy)
                        forecast_vote = read_forecast_check(forecasts, floor_weights if use_floor else weights, first)
                        forecast_approved = direction == side(forecast_vote)
                        cutoff, base = raw.get('cutoff'), raw.get('count')
                        available_base = (isinstance(base, (int, float)) and isfinite(base) and cutoff
                                          and stamp(cutoff) < first)
                        chain_decisions.append(dict(ticker=ticker, session=date, time=iso(at), policy=policy,
                            side=direction, quote=quote, marketCarry=direction * carry, forecastCheck=forecast_vote,
                            modelAgreement=forecast_approved, scheduledEntry=iso(entry_at), delayMinutes=(at-entry_at)/60,
                            existingCount=base if available_base else None,
                            joinedCount=base + direction * carry if available_base and forecast_approved else None,
                            rungs=json.dumps([dict(score=total(votes), sources={name: dict(vote=vote, weight=weight,
                                observedAt=iso(issued)) for name, (vote, weight, issued) in votes.items()})
                                for votes in rung_votes], sort_keys=True)))
                        targets = {'next 60 minutes': quotes.get(at + 3600), 'official close': day['close']}
                        for scope in (ticker, 'ALL', 'Jul-Nov' if date >= SPLIT else 'Dec-Jun'):
                            grade(qualified_scores, (scope, policy), direction, quote, targets)
                            grade(qualified_scores, (scope, policy + ' then models agree'),
                                  direction if forecast_approved else 0, quote, targets)
                if at == entry_at:
                    checks.append(check_entry(ticker, date, at, dict(raw, first=first, quotes=quotes, officialClose=day['close']),
                                              entry, active, forecasts, weights, scores, receipts))
            for source, (issued, vote) in forecasts.items():
                if issued < first and vote in (-1, 1):
                    total_calls[source] += 1
                    hits[source] += vote * (day['close'] - prior['close']) > 0
            history.append((date, {k: (hits[k], calls) for k, calls in total_calls.items()}))
            for policy, _, _ in TRIPLET_POLICIES:
                reach[ticker, policy][greatest[policy]] += 1
            for source in (*NATIVE, *FORECAST_HEADS):
                weight, resolved_sessions, resolved_calls = weights[source]
                source_stats.append(dict(ticker=ticker, session=date, source=source, weight=weight,
                    priorScoredSessions=resolved_sessions, priorResolvedCalls=resolved_calls,
                    resolvedToday=total_calls[source], correctToday=hits[source],
                    effectiveWeight=fit_floor(weight), mutedBelow50=weight is not None and weight < MINIMUM_FIT,
                    considerAblation=weight is not None and weight <= ABLATION_REVIEW_FIT,
                    status='native two-minute observations absent' if source in SHORT_CLOCK_UNAVAILABLE else 'observed when available'))
        print(ticker, len(sessions), 'sessions', flush=True)
    if len(checks) != len(original):
        raise ValueError('The ladder missed one or more benchmark entry times')
    write_csv('unified-opening-ladder-counts.csv', checks)
    write_csv('unified-opening-ladder-rungs.csv', receipts)
    write_csv('unified-opening-ladder-fitness.csv', source_stats)
    write_csv('unified-opening-ladder-timeline.csv', timeline)
    write_csv('unified-opening-positive-rungs-timeline.csv', chain_timeline)
    write_csv('unified-opening-positive-rungs-entries.csv', chain_decisions)
    write_csv('unified-opening-positive-rungs-reach.csv', (dict(ticker=t, policy=p, maximumRung=r, sessions=n)
        for (t, p), values in sorted(reach.items()) for r, n in sorted(values.items())))
    write_csv('unified-opening-positive-rungs-results.csv', (dict(ticker=t, policy=p, target=h, **n,
        accuracy=divide(n['correct'], n['calls']), averageNetBps=divide(n['netBps'], n['calls']))
        for (t, p, h), n in sorted(qualified_scores.items())))
    write_csv('unified-opening-ladder-summary.csv', (dict(ticker=t, method=m, target=h, **n,
        accuracy=divide(n['correct'], n['calls']), averageNetBps=divide(n['netBps'], n['calls']))
        for (t, m, h), n in sorted(scores.items())))
    print('Confirmed entry snapshots:', len(checks), 'rung receipts:', len(receipts), flush=True)


if __name__ == '__main__':
    main()
