"""Pinned public neural and foundation implementations for offline comparisons."""
# Entity: Trading
# Relationship: Executes isolated trained-neural and pretrained comparisons without altering operational forecast models or saved settings.

from functools import lru_cache
import math
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd


def retain_native(c,q,h,seed,payload):
    identity=dict(candidate=c['id'],symbol=q['symbol'],timeframe=q['timeframe'],cutoff=q['cutoff'],horizon=h,seed=seed,
        source=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    out=Path(__file__).resolve().parents[1]/'outputs/trader-kronos-study-2026-11-15/broad-discovery-2026-11-16/native-models'
    out.mkdir(exist_ok=True);path=out/f'{key}.json'
    record={**identity,**payload}
    # Nonfinite native outputs are explicitly strings; successful numeric outputs stay numbers.
    def clean(value):
        if isinstance(value,float) and not math.isfinite(value):return str(value)
        if isinstance(value,list):return [clean(v) for v in value]
        if isinstance(value,dict):return {k:clean(v) for k,v in value.items()}
        return value
    if not path.exists():
        with path.open('x',encoding='utf-8') as stream:json.dump(clean(record),stream,allow_nan=False)
    return str(path)


import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'apps/python-models'))
from app.python_models import forecast_neural as native
series = native.series
pipeline = native.pipeline


def trained(c,q,h,seed,all_data):
    return native.trained(c,q,h,seed,all_data,retain_native)


def pretrained(c,q,h,all_data):
    return native.pretrained(c,q,h,all_data,retain_native)
