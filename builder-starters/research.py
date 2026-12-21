# Entity: Builder Card
# Relationship: Supplies an offline walk-forward forecast baseline for Builder to adapt to dated Project observations.
# Entity: Trading
# Relationship: Measures one-step model error from historical prefixes without making orders or writing study evidence.
from math import isfinite
from statistics import fmean


def moving_average(closes):
    return fmean(closes[-5:])


def walk_forward(observations, model=moving_average, warmup=5):
    """Input is a strictly increasing sequence of (timestamp, observed close)."""
    if not 1 <= warmup < len(observations):
        raise ValueError("Insufficient observations")
    times, closes = zip(*observations)
    if any(a >= b for a, b in zip(times, times[1:])) or any(not isfinite(p) or p <= 0 for p in closes):
        raise ValueError("Require ordered observations and positive prices")
    rows = []
    for i in range(warmup, len(closes)):
        forecast = model(closes[:i])
        if not isfinite(forecast):
            raise ValueError("Invalid model output")
        rows.append(dict(cutoff=times[i-1], target=times[i], forecast=forecast,
                         actual=closes[i], absolute_error=abs(forecast-closes[i])))
    return rows
