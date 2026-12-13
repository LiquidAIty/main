# Entity: Trading
# Relationship: Optimizes registered native LumiBot strategies on one dated market and saves each configuration, chronological receipt and Pareto frontier.

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import gzip
import hashlib
import json
from math import fsum, isclose
import os
from pathlib import Path
import sys
from time import monotonic
import traceback


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
ANNUAL = HERE.parent / 'confidence-trader-annual-2025-12-01-to-2026-11-30'
sys.path[:0] = [str(REPO / 'apps/python-models'), str(ANNUAL)]
FIRST, LAST = '2025-12-01', '2026-11-30'
CAPITAL, FEE, SLIPPAGE = 100000, 5, 0
FORMAT = 'native-parameter-search.v1'
for key in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS',
            'VECLIB_MAXIMUM_THREADS', 'BLIS_NUM_THREADS', 'NUMBA_NUM_THREADS'):
    os.environ[key] = '1'


def read(path):
    if path.suffix == '.gz':
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            return json.load(stream)
    return json.loads(path.read_bytes())


def write(path, value):
    tmp = path.with_name(path.name + '.' + str(os.getpid()) + '.tmp')
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(tmp, 'wt', encoding='utf-8') as stream:
        json.dump(value, stream, separators=(',', ':'), allow_nan=False)
    tmp.replace(path)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def configurations():
    from app.python_models.indicator_bot_rules import archived_daily_strategy, registered_daily_config, DAILY_RULES, TEMPLATES
    from app.python_models.quant_count_studies import daily_bot_roster
    from app.python_models.trading_backtest import _BOTS, TWO_SYMBOL_BOTS
    from app.python_models.workbench_bots import BotSettings

    scope = read(ANNUAL / 'scope.json')
    originals = read(ANNUAL / (scope['symbols'][0] + '-baseline.json'))['bots']
    excluded = {bot: 'requires multiple instruments' for bot in (*TWO_SYMBOL_BOTS, 'momentum_rotation')}
    excluded['custom_indicator'] = 'unconfigured engine; its named original configurations run individually'
    configs = {}
    for bot in dict.fromkeys([*daily_bot_roster(scope), *_BOTS]):
        if archived_daily_strategy(bot):
            excluded[bot] = 'archived daily rule'
        if bot in excluded:
            continue
        if bot in DAILY_RULES:
            item = registered_daily_config(bot)
        elif bot + '/long' in originals:
            source = originals[bot + '/long']['base']
            item = dict(bot=bot, engine=source['engine'], settings=source['settings'], allocation=None)
        else:
            template = TEMPLATES.get(bot, {}).get('template')
            item = dict(bot=bot, engine=bot, settings=BotSettings(strategy=template).model_dump(mode='json'), allocation=None)
        if bot in scope['cashSizingStudyBots']:
            item['allocation'] = scope['cashSizingStudyAllocation'] * 100
        if item['settings']:
            # Legacy JSON stores some continuous sizing values as integers.
            # The native mutation operator uses the declared parameter type when rounding.
            item['settings'] = BotSettings.model_validate(item['settings']).model_dump(mode='json')
        configs[bot] = item
    return configs, excluded


def dates_and_prices(rows):
    columns = ('open', 'high', 'low', 'close', 'volume')
    return [(r['session'], datetime.fromisoformat(r['timestamp']).astimezone(timezone.utc).isoformat(),
             datetime.fromisoformat(r['availableAfter']).astimezone(timezone.utc).isoformat(),
             *(float(r[k]) for k in columns)) for r in rows if r['session'] <= LAST]


def market(path, symbol):
    from app.python_models.quant_count_studies import bot_sessions

    data = read(path)
    rows = [r for r in data['rows'] if r['session'] <= LAST]
    days = [r['session'] for r in rows]
    if data['provenance']['symbol'] != symbol or len(set(days)) != len(days) or days != sorted(days):
        raise ValueError('Missing symbol match or nonunique chronological daily history')
    from pandas_market_calendars import get_calendar
    expected = [day.date().isoformat() for day in get_calendar('NYSE').valid_days(FIRST, LAST)]
    if not expected or [d for d in days if d >= FIRST] != expected or FIRST not in bot_sessions(days):
        raise ValueError('Selected NYSE sessions or full native signal warm-up unavailable')
    return rows, data['provenance'], digest(dates_and_prices(rows))


def comparable_sources(symbol, fingerprint, feed):
    path = ANNUAL / 'market' / f'{symbol}-daily.json'
    if not path.is_file():
        return False
    original = read(path)
    return (original['provenance']['feed'] == feed and
            digest(dates_and_prices(original['rows'])) == fingerprint)


def from_base(row):
    return dict(equity=row['equitySeries'], fills=row['allFills'], orders=row['orderEvents'],
                decisions=row['sessionDecisions'], positions=row['completedTrades'], openPosition=row['openTrade'],
                pnl=row['endingEquity'] - row['startingEquity'], originalMetrics={
                    key: value for key, value in row.items() if type(value) in (int, float)})


def from_quant(row):
    return dict(equity=row['equity'], fills=row['fills'], orders=row.get('orders'),
                decisions=row['decisions'], positions=row['positions'], openPosition=row['openPosition'],
                pnl=row['metrics']['pnl'], originalMetrics=row['metrics'])


def local_candidates(symbol, configs):
    from app.python_models.quant_study_policy import original_policy

    path = ANNUAL / f'{symbol}-baseline.json'
    for key, value in read(path)['bots'].items():
        bot, side = key.split('/')
        row = value['base']
        if (bot in configs and side == 'long' and row['mode'] == 'base' and not row['brokerOrdersSubmitted']
                and row['engine'] == configs[bot]['engine'] and row['settings'] == configs[bot]['settings']
                and row['startingEquity'] == CAPITAL):
            yield bot, from_base(row), f'{path}#bots/{key}/base'
    path = ANNUAL / 'winning-trade-fitness/original-extension-receipts.json.gz'
    group = read(path)[symbol]
    definition = group['definition']
    if (definition['first'], definition['last'], definition['ticker'], definition['periodMode']) != (FIRST, LAST, symbol, 'bot_only'):
        return
    for row in group['originals']:
        cfg = row['genome']['strategy']
        bot = cfg['bot']
        if (row['status'] == 'completed' and original_policy(row['genome']['policy']) and cfg == configs.get(bot)):
            yield bot, from_quant(row), f"{path}#{group['studyId']}/{row['id']}"


def database_candidates(symbol, trials, fingerprint, feed):
    from app.python_models.postgres import connect_postgres
    from app.python_models.quant_study_policy import original_policy

    with connect_postgres() as db, db.cursor() as cur:
        cur.execute("SET statement_timeout = '30s'")
        cur.execute("""SELECT lifecycle_run_id FROM ag_catalog.trading_lifecycle_runs
            WHERE status='completed' AND data_provenance->'definition'->>'periodMode'='bot_only'
              AND data_provenance->'definition'->>'ticker'=%s AND data_provenance->'definition'->>'first'=%s
              AND data_provenance->'definition'->>'last'=%s AND data_provenance ? 'screenBars'
              ORDER BY lifecycle_run_id""", (symbol, FIRST, LAST))
        for (study_id,) in cur.fetchall():
            cur.execute("""SELECT data_provenance->'candidates',data_provenance->'screenBars',
                data_provenance->>'marketFeed' FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s""", (study_id,))
            candidates, bars, source_feed = cur.fetchone()
            if source_feed != feed or digest(dates_and_prices(bars)) != fingerprint:
                continue
            matched = {}
            for item in candidates or []:
                cfg = item['strategy']
                effective = dict(bot=cfg['bot'], engine=cfg['engine'], settings=cfg['settings'],
                                 allocation=cfg.get('baseAllocationPercent'))
                key = digest(effective)[:20]
                if (key in trials and original_policy(item['policy']) and cfg['startingCapital']==CAPITAL
                        and cfg['feeBps']==FEE and cfg['slippagePerShare']==SLIPPAGE):
                    matched[item['id']] = key
            if not matched:
                continue
            cur.execute("""SELECT e FROM ag_catalog.trading_lifecycle_runs r,
                LATERAL jsonb_array_elements(r.lifecycle_events) e WHERE r.lifecycle_run_id=%s
                AND e->>'id'=ANY(%s) AND e->>'status'='completed'""", (study_id, list(matched)))
            for (event,) in cur.fetchall():
                yield matched[event['id']], from_quant(event), f"ag_catalog.trading_lifecycle_runs/{study_id}/{event['id']}"


def save_receipt(output, symbol, cfg, bars, fingerprint, provenance, packet, source, method):
    from app.python_models.quant_study_runner import commitment

    sessions = [r['session'] for r in bars]
    equity, fills, decisions = packet['equity'], packet['fills'], packet['decisions']
    if ([r['session'] for r in equity] != sessions or [r['session'] for r in decisions] != sessions
            or not isclose(equity[-1]['equity'] - CAPITAL, packet['pnl'], abs_tol=.005)):
        raise ValueError('Incomplete annual dates, native decision chronology or marked P&L mismatch')
    if any(f['symbol'] != symbol or f['session'] not in sessions
           or not isclose(f['tradeCost'], f['price'] * f['quantity'] * FEE / 10000, abs_tol=.005) for f in fills):
        raise ValueError('Incompatible fill, symbol, dates or transaction cost')
    start, end = datetime.fromisoformat(bars[0]['timestamp']), datetime.fromisoformat(bars[-1]['availableAfter'])
    avg, funding, peak = commitment(fills, start, end, include_peak=True)
    capital_days = avg * (end - start).total_seconds() / 86400
    positions = packet['positions']
    holdings = [sessions.index(p['closes'][-1]['session']) - sessions.index(p['open']['session']) + 1 for p in positions]
    metrics = dict(netProfit=packet['pnl'], grossRealizedProfit=fsum(max(p['pnl'], 0) for p in positions),
                   grossRealizedLoss=fsum(-min(p['pnl'], 0) for p in positions),
                   fees=fsum(f['tradeCost'] for f in fills), maxDrawdown=max(p['drawdown'] for p in equity),
                   peakCapitalCommitted=peak, averageCapitalCommitted=avg, peakFunding=funding,
                   capitalDays=capital_days, profitPerCapitalDay=packet['pnl'] / capital_days if capital_days else None,
                   fills=len(fills), completedTrades=len(positions), insufficientCompletedCycles=len(positions)<2,
                   cycleEvidence=('no_completed_cycle' if not positions else 'single_completed_cycle' if len(positions)==1 else 'multiple_completed_cycles'))
    path = output / 'receipts' / (cfg['bot'] + '--' + digest(cfg)[:20] + '.json.gz')
    key = receipt_key(cfg, fingerprint, provenance)
    write(path, dict(format=FORMAT, key=key, status='completed', symbol=symbol, bot=cfg['bot'], engine='LumiBot',
                     settings=cfg, source=source, method=method, first=FIRST, last=LAST, startingCapital=CAPITAL,
                     feeBpsPerSide=FEE, slippagePerShare=SLIPPAGE, count=False, market=provenance,
                     marketSha256=fingerprint, metrics=metrics, holdingSessions=holdings, **packet))
    return dict(bot=cfg['bot'], configurationId=digest(cfg)[:20], status='completed', method=method, receiptPath=str(path), metrics=metrics, key=key)


def receipt_key(cfg, fingerprint, provenance):
    return digest([FORMAT, cfg, fingerprint, provenance['feed'], FIRST, LAST, CAPITAL, FEE, SLIPPAGE])


class NeedChoice(Exception):
    pass


class MutationChoices:
    """Enumerate the existing optimizer's finite branch alternatives."""
    def __init__(self, sequence):
        self.sequence = iter(sequence)

    def select(self, count):
        index = next(self.sequence, None)
        if index is None:
            raise NeedChoice(count)
        return index

    def choice(self, values):
        return values[self.select(len(values))]

    def random(self):
        return (0., .999999)[self.select(2)]


def variants(defaults):
    from evolve_frogtrader import mutate
    from app.python_models.indicator_bot_rules import TEMPLATES
    from app.python_models.daily_strategy_rules import DAILY_RULES, DAILY_LENGTH_BOUNDS, FIXED_LOOKBACK_RULES

    # These are actual numeric domains from Quant's prior native studies. Do not
    # import donor signals, Count variations or portfolio allocations between bots.
    allocation_values, length_values, origins = set(), set(), []
    for f in sorted((ANNUAL/'evolution/project-studies').glob('*/definition.json')):
        d = read(f)
        evo = d.get('evolution') or {}
        if d.get('periodMode') == 'bot_only':
            allocation_values.update(evo.get('allocations', []))
        if evo.get('entryLengths') and d.get('periodMode') != 'saved_count':
            length_values.update(evo['entryLengths'])
        if evo.get('allocations') or evo.get('entryLengths'):
            origins.append(str(f))
    if not allocation_values:
        raise ValueError('The registered allocation alternatives are unavailable')
    by_id, labels = {}, {}
    for bot, base in defaults.items():
        unique_settings = []
        def add(cfg, author):
            if cfg in unique_settings:
                return
            unique_settings.append(cfg)
            identity = digest(cfg)[:20]
            by_id[identity] = cfg
            labels.setdefault(identity, author)
        add(base, 'Original native default')
        for val in sorted(allocation_values):
            add(dict(base, allocation=val), f'Opening allocation {val:g}%')
        if bot == 'channel_20_10':
            for system in (1,2):
                trial = deepcopy(base)
                trial['settings']['system'] = system
                add(trial, f'Turtle system {system}')
        if bot == 'buy_and_hold':
            continue
        paths = [()]
        while paths:
            seq = paths.pop()
            trial = deepcopy(base)
            try:
                mutate(trial, MutationChoices(seq))
            except NeedChoice as next_step:
                paths.extend(seq+(i,) for i in reversed(range(next_step.args[0])))
                continue
            add(trial, 'Registered native parameter mutation')
        # Quant's assemble() applies the saved entry lookback alternatives to the
        # first native rule when that rule implements length. Fixed study signals
        # have no lookback setter. Leave all other rule fields as saved.
        rules = base['settings'].get('strategy') or TEMPLATES.get(base['engine'],{}).get('template') or {}
        entry = (rules.get('entry') or {}).get('rules') or []
        if entry:
            rule = entry[0]
            name = rule['indicator']
            supported = {'ema','sma','donchian','rsi','bands','obv'} | (DAILY_RULES.keys()-FIXED_LOOKBACK_RULES)
            lo, hi = DAILY_LENGTH_BOUNDS.get(name,(2,120))
            for val in sorted(length_values):
                if name in supported and lo<=val<=hi and val>rule.get('fastLength',0):
                    trial = deepcopy(base)
                    trial['settings']['strategy'] = deepcopy(rules)
                    trial['settings']['strategy']['entry']['rules'][0]['length'] = val
                    add(trial, f'Registered entry lookback {val}')
    return by_id, labels, dict(nativeMutation=str(ANNUAL/'evolve_frogtrader.py')+'#mutate',
                               candidateDefinitions=origins, allocationPercents=sorted(allocation_values),
                               entryLookbacks=sorted(length_values), defaultTurtleSystems=[1,2],
                               search='Deduplicated one-step parameter neighborhood plus registered discrete alternatives; no cross-bot signal mixing.')


def worker_init(source, first, last):
    global FIRST,LAST,MARKET,SCORED,PROVENANCE,SIGNALS_READY
    import replay
    FIRST, LAST = first, last
    data = read(source)
    MARKET = [r for r in data['rows'] if r['session']<=last]
    SCORED = [r for r in MARKET if r['session']>=first]
    PROVENANCE = data['provenance']
    replay.manifest['scoredSessions'] = [r['session'] for r in SCORED]
    replay.fill_data.update(market=MARKET,start=FIRST,end=(date.fromisoformat(LAST)+timedelta(days=1)).isoformat())
    SIGNALS_READY = False


def simulate(cfg, symbol, source, output, fingerprint):
    global SIGNALS_READY
    import replay
    from app.python_models.workbench_bots import BotSettings
    from app.python_models.trading_backtest import _run
    if cfg['engine']=='custom_indicator' and not SIGNALS_READY:
        import baseline
        baseline.enable_study_signals(MARKET)
        SIGNALS_READY = True
    start = (date.fromisoformat(FIRST)-timedelta(days=1)).isoformat()
    end = (date.fromisoformat(LAST)+timedelta(days=1)).isoformat()
    out = _run(cfg['engine'], [symbol], start, end, CAPITAL, FEE, SLIPPAGE,
               market_rows={symbol:MARKET}, market_feed=PROVENANCE['feed'],
               settings=BotSettings.model_validate(cfg['settings']),base_allocation_percent=cfg['allocation'])
    if out['brokerOrdersSubmitted'] or out['engine']!='LumiBot':
        raise ValueError('Native replay execution boundary mismatch')
    result = replay.stats(out, MARKET, out['decisions'])
    packet = from_base(result)
    packet['execution'] = {k:out[k] for k in ('engine','version','startedAt','completedAt','inputSnapshotSha256',
                                               'sources','costs','parameters','fundingAdjustments','computeSeconds')}
    return save_receipt(output,symbol,cfg,SCORED,fingerprint,PROVENANCE,packet,str(source),'executed')


def frontier(results, defaults):
    from evolve_frogtrader import dominates
    all_rows=[r for r in results if r['status']=='completed']
    eligible = [r for r in all_rows if r['metrics']['completedTrades']>=2 and r['metrics']['profitPerCapitalDay'] is not None]
    def best(rows, include_drawdown=False):
        values = [(r,(r['metrics']['netProfit'],r['metrics']['profitPerCapitalDay']) +
                   ((-r['metrics']['maxDrawdown'],) if include_drawdown else ())) for r in rows]
        return [r['configurationId'] for r,v in values if not any(dominates(w,v) for _,w in values)]
    return dict(objectives={'netProfit':'maximize','profitPerCapitalDay':'maximize'},
                drawdownField='maxDrawdown', lossesField='grossRealizedLoss',
                history={'first':FIRST,'last':LAST,'selection':'Retrospective only',
                         'nextQuarterlyWitching':'2026-12-18','postWitchingBuffer':'unspecified'},
                eligibleConfigurations=len(eligible),insufficientCycleConfigurations=sum(r['metrics']['completedTrades']<2 for r in all_rows),
                frontier=best(eligible), riskAwareFrontier=best(eligible,include_drawdown=True), byBot={bot:best([r for r in eligible if r['bot']==bot]) for bot in defaults})


def run(symbol, source, output, workers, first, last):
    global FIRST,LAST
    FIRST,LAST=first,last
    defaults,excluded = configurations()
    trials,labels,domains=variants(defaults)
    paths=output/'receipts'
    paths.mkdir(parents=True,exist_ok=True)
    rows,provenance,fingerprint=market(source,symbol)
    scored=[r for r in rows if r['session']>=FIRST]
    path=output/'summary.json'
    results={}
    started=monotonic()
    default_ids={bot:digest(cfg)[:20] for bot,cfg in defaults.items()}
    write(output/'settings.json',dict(format=FORMAT,first=FIRST,last=LAST,symbol=symbol,domains=domains,
                                     defaultConfigurationByBot=default_ids,configurations=trials,
                                     labels=labels,excluded=excluded,marketSha256=fingerprint,market=provenance))
    def status(state,**extra):
        complete=[r for r in results.values() if r['status']=='completed']
        finished={r['bot'] for r in complete}
        outstanding={cfg['bot'] for key,cfg in trials.items() if results.get(key,{}).get('status')!='completed'}
        summary=dict(format=FORMAT,status=state,symbol=symbol,first=FIRST,last=LAST,sessions=len(scored),
                     bots=len(defaults),completedBots=len(finished-outstanding),total=len(trials),completed=len(complete),
                     reused=sum(r['method']=='reused' for r in complete),executed=sum(r['method']=='executed' for r in complete),
                     failed=len(results)-len(complete),workers=workers,elapsedSeconds=round(monotonic()-started,1),
                     settingsPath=str(output/'settings.json'),results=list(results.values()),**extra)
        write(path,summary)
        return summary
    def decorate(r, key):
        r.update(configurationId=key, label=labels[key],defaultComparator=default_ids[r['bot']])
        return r
    for key,cfg in trials.items():
        file=paths/(cfg['bot']+'--'+key+'.json.gz')
        if not file.exists():continue
        row=read(file)
        if row.get('key')!=receipt_key(cfg,fingerprint,provenance):
            raise ValueError(f'Completed receipt {file} has a different configuration or date/market input. Use its own dated output directory.')
        results[key]=decorate(dict(bot=cfg['bot'],status='completed',method=row['method'],
                                   metrics=row['metrics'],receiptPath=str(file)),key)
    status('running')
    if (FIRST,LAST)==('2025-12-01','2026-11-30') and comparable_sources(symbol,fingerprint,provenance['feed']):
        for bot,packet,reference in local_candidates(symbol,defaults):
            key=default_ids[bot]
            if key not in results:
                results[key]=decorate(save_receipt(output,symbol,defaults[bot],scored,fingerprint,provenance,packet,reference,'reused'),key)
    cache_warnings = []
    try:
        saved=database_candidates(symbol,trials,fingerprint,provenance['feed'])
        for key,packet,reference in saved:
            if key in results:
                continue
            try:
                results[key]=decorate(save_receipt(output,symbol,trials[key],scored,fingerprint,provenance,packet,reference,'reused'),key)
            except (KeyError,ValueError,TypeError) as exc:
                cache_warnings.append(dict(reference=reference,error=f'{type(exc).__name__}: {exc}'))
    except Exception as exc:
        cache_warnings.append(dict(source='Quant saved studies',error=f'{type(exc).__name__}: {exc}'))
    status('running',cacheWarnings=cache_warnings)
    pending=[key for key in trials if key not in results]
    if pending:
        with ProcessPoolExecutor(max_workers=min(workers,len(pending)),initializer=worker_init,initargs=(source,FIRST,LAST)) as pool:
            jobs={pool.submit(simulate,trials[key],symbol,source,output,fingerprint):key for key in pending}
            for job in as_completed(jobs):
                key=jobs[job]
                try:
                    r=job.result()
                except Exception as exc:
                    r=dict(bot=trials[key]['bot'],status='failed',error=''.join(traceback.format_exception(exc)))
                results[key]=decorate(r,key)
                status('running',cacheWarnings=cache_warnings)
    front=frontier(results.values(),defaults)
    front['partial']=any(r['status']!='completed' for r in results.values())
    write(output/'pareto.json',front)
    final=status('incomplete' if front['partial'] else 'completed',paretoPath=str(output/'pareto.json'),cacheWarnings=cache_warnings)
    print(json.dumps({k:final[k] for k in ('symbol','status','completed','total','failed')}),flush=True)
    return final['failed']==0


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--symbol',required=True)
    parser.add_argument('--market-data',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--start',required=True)
    parser.add_argument('--end',required=True)
    args=parser.parse_args()
    if not 1<=args.workers<=4:
        parser.error('--workers must be between one and four')
    sys.exit(0 if run(args.symbol.upper(),args.market_data.resolve(),args.output.resolve(),args.workers,args.start,args.end) else 1)
