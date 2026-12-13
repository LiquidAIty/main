# Entity: Trading
# Relationship: Builds completed regular-session opening ranges and measures native two-minute opening-drive confirmations from observed bars.
from datetime import timedelta
from statistics import fmean, pstdev
from zoneinfo import ZoneInfo


NEW_YORK = ZoneInfo('America/New_York')


def opening_range_context(rows, cutoff, *, minute_rows=(), previous_day=None):
    from app.python_models.trading_forecast import _timestamp, _valid_bar

    end = _timestamp(cutoff)
    opening = end.tz_convert(NEW_YORK).replace(hour=9, minute=30, second=0, microsecond=0)
    premarket_start = opening.replace(hour=4, minute=0)
    completed = {_timestamp(row['timestamp']): row for row in rows if row.get('availableAfter')
                 and _timestamp(row['availableAfter']) <= end and _valid_bar(row)}
    ranges = []
    for minutes in (5, 15, 30):
        available = opening + timedelta(minutes=minutes)
        starts = [opening + timedelta(minutes=offset) for offset in range(0, minutes, 5)]
        if available <= end and all(at in completed for at in starts):
            ranges.append(dict(minutes=minutes, high=max(completed[at]['high'] for at in starts),
                               low=min(completed[at]['low'] for at in starts), availableAfter=available.isoformat()))
    premarket = [row for at, row in completed.items() if premarket_start <= at < opening]
    high = max((row['high'] for row in premarket), default=None)
    result = dict(session=opening.date().isoformat(), ranges=ranges, premarketHigh=high)
    if high is not None and previous_day and minute_rows:
        result['drive'] = native_opening_drive(minute_rows, opening, end, previous_day, high)
    return result


def native_opening_drive(rows, opening, cutoff, previous_day, premarket_high):
    from app.python_models.trading_forecast import _timestamp, _valid_bar

    by_time = {_timestamp(row['timestamp']).tz_convert(NEW_YORK): row for row in rows if row.get('availableAfter')
               and _timestamp(row['availableAfter']) <= cutoff and _valid_bar(row)}
    first = by_time.get(opening)
    if not first or first['open'] <= max(previous_day['high'], previous_day['close']):
        return None
    past = sorted({at.date() for at in by_time if at.date() < opening.date()
                   and (at.hour, at.minute) == (9, 30)})[-5:]
    if len(past) < 5:
        return None

    def pair(at):
        return by_time.get(at), by_time.get(at + timedelta(minutes=1))

    for offset in range(0, min(390, int((cutoff - opening).total_seconds() // 60)), 2):
        at = opening + timedelta(minutes=offset)
        if at + timedelta(minutes=2) > cutoff:
            break
        first_minute, second_minute = pair(at)
        if first_minute is None or second_minute is None:
            continue
        close, start = second_minute['close'], first_minute['open']
        if close <= max(start, premarket_high) or max(first_minute['high'], second_minute['high']) - close > (close - start) / 2:
            continue
        historical = [pair(at.replace(year=date.year, month=date.month, day=date.day)) for date in past]
        if any(first is None or second is None for first, second in historical):
            continue
        normal = [first['volume'] + second['volume'] for first, second in historical]
        typical, spread = fmean(normal), pstdev(normal)
        if spread <= 0:
            continue
        score = (first_minute['volume'] + second_minute['volume'] - typical) / spread
        if score >= 3:
            return dict(direction='up', availableAfter=(at + timedelta(minutes=2)).isoformat(),
                        close=close, invalidationLow=min(first_minute['low'], second_minute['low']), relativeVolumeZ=score)
    return None
