# Entity: Trading
# Relationship: Prices qualified listed option packages, validates their deliverables and matches paper option settlement to its underlying transfer.

from datetime import date, datetime
from decimal import Decimal

from app.python_models import trading_paper_orders as paper
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_option_quotes import quote_time_preflight


OPTIONS = {'covered_call', 'protective_put', 'collar', 'cash_secured_put', 'count_condor',
           'bear_put', 'bear_put_spread', 'bear_call_spread', 'long_call','long_straddle','long_strangle'}
BEARISH = {'bear_put', 'bear_put_spread', 'bear_call_spread'}


def option_terms(strategy, legs, *, direction):
    """Compute coverage per package from its actual equity deliverable and executable limit."""
    if strategy not in OPTIONS or (direction != 'long' and strategy not in BEARISH):
        raise TradingBoundaryError('ticker_option_direction_not_permitted')
    if not legs or any(type(x['quantity']) is not int or x['quantity'] != 1 for x in legs):
        raise TradingBoundaryError('ticker_option_one_to_one_package_required')
    if len({x['contract'] for x in legs}) != len(legs):
        raise TradingBoundaryError('ticker_option_duplicate_leg')
    multipliers = {x['deliverableShares'] for x in legs}
    if len(multipliers) != 1 or type(next(iter(multipliers))) is not int or min(multipliers) <= 0:
        raise TradingBoundaryError('ticker_option_deliverables_mismatch')
    shares = min(multipliers)
    ordered = sorted(legs, key=lambda leg:(leg['strike'],leg['right']!='put'))
    if strategy=='long_straddle' and len({x['strike'] for x in ordered})!=1:
        raise TradingBoundaryError('ticker_straddle_requires_same_strike')
    if strategy!='long_straddle' and len({x['strike'] for x in ordered}) != len(ordered):
        raise TradingBoundaryError('ticker_option_strikes_must_be_distinct')
    shapes = {
        'covered_call': [('call','sell')], 'protective_put': [('put','buy')],
        'cash_secured_put': [('put','sell')], 'bear_put': [('put','buy')],'long_call':[('call','buy')],
        'collar': [('put','buy'),('call','sell')],
        'bear_call_spread': [('call','sell'),('call','buy')],
        'bear_put_spread': [('put','sell'),('put','buy')],
        'count_condor': [('put','buy'),('put','sell'),('call','sell'),('call','buy')],
        'long_straddle':[('put','buy'),('call','buy')],'long_strangle':[('put','buy'),('call','buy')],
    }
    if [(leg['right'],leg['side']) for leg in ordered] != shapes[strategy]:
        raise TradingBoundaryError('ticker_option_legs_do_not_match_strategy')
    net = sum(Decimal(str(x['premium']))*(1 if x['side']=='buy' else -1) for x in legs)
    if not net:
        raise TradingBoundaryError('ticker_zero_net_option_limit')
    if strategy in {'cash_secured_put','covered_call','count_condor','bear_call_spread'} and net>=0:
        raise TradingBoundaryError('ticker_option_credit_required')
    if strategy in {'bear_put','protective_put','bear_put_spread','long_call','long_straddle','long_strangle'} and net<=0:
        raise TradingBoundaryError('ticker_option_debit_required')
    collateral = max(Decimal(0),net*shares)
    if strategy=='cash_secured_put':
        collateral = Decimal(str(ordered[0]['strike']))*shares
    elif strategy in {'count_condor','bear_call_spread'}:
        strikes = [Decimal(str(x['strike'])) for x in ordered]
        collateral = (max(strikes[1]-strikes[0], strikes[-1]-strikes[-2])+net)*shares
        if collateral<=0:
            raise TradingBoundaryError('ticker_option_credit_exceeds_wing_width')
    return dict(limit=net, cash=collateral, shares=shares if strategy in {'covered_call','protective_put','collar'} else 0)


def expiry_loss_per_package(legs, entry_limit, covered_shares, stock_reference=None):
    """Worst signed payoff across zero, every strike and the upper tail at common expiry."""
    if covered_shares and stock_reference is None:
        raise TradingBoundaryError('ticker_covered_stock_risk_reference_required')
    multiplier=Decimal(legs[0]['deliverableShares'])
    basis=Decimal(covered_shares)*Decimal(str(stock_reference or 0))+entry_limit*multiplier
    signed=[(leg['right'],Decimal(str(leg['strike'])),
             Decimal(leg['quantity']*leg['deliverableShares'])*(1 if leg['side']=='buy' else -1)) for leg in legs]
    if covered_shares+sum(units for right,_,units in signed if right=='call')<0:
        raise TradingBoundaryError('ticker_unbounded_option_package_loss')
    def pnl(spot):
        return covered_shares*spot-basis+sum(units*max(Decimal(0),spot-strike if right=='call' else strike-spot)
                                              for right,strike,units in signed)
    return max(Decimal(0),-min(pnl(spot) for spot in {Decimal(0),*(strike for _,strike,_ in signed)}))


def qualified_legs(project, deck, card, symbol, strategy, specification, holdings):
    from app.python_models.count_condor import _standard, strategy_library
    from app.python_models.trading_market_evidence import option_chain, option_underlying
    from app.python_models.trading_option_quotes import read_option_review
    from zoneinfo import ZoneInfo

    if isinstance(specification,str) and specification.startswith('or1.'):
        saved = read_option_review(project,deck,card,specification)
        if saved['symbol']!=symbol:
            raise TradingBoundaryError('ticker_option_underlying_mismatch')
        specification = dict(expiry=saved['expiry'],legs=saved['legs'],feesPerContract=saved.get('feesPerContract'))
    if specification is not None and not isinstance(specification,dict):
        raise TradingBoundaryError('ticker_option_snapshot_invalid')
    specification = specification or {}
    expiry = date.fromisoformat(specification['expiry']) if specification.get('expiry') else None
    session = datetime.now(ZoneInfo('America/New_York')).date()
    bar, _ = option_underlying(symbol)
    if not bar:
        raise TradingBoundaryError('ticker_option_underlying_unavailable')
    chain = option_chain(symbol,bar['close'],session,expiry)
    expiry = chain.get('expiry')
    if not expiry or date.fromisoformat(expiry)<session:
        raise TradingBoundaryError('ticker_option_chain_unavailable')
    quoted = {r['contract']:r for r in chain.get('contracts',[]) if _standard(r,symbol,expiry)}
    chosen = specification.get('legs')
    range_evidence=None
    if not chosen or strategy=='count_condor':
        cloud = None
        if specification.get('forecastId') and strategy in {'count_condor','long_strangle','long_straddle'}:
            from app.python_models.option_vintages import attach_saved_cloud
            from app.python_models.trading_forecast_store import read_forecasts
            forecast = read_forecasts(project,deck,card,specification['forecastId'])
            if forecast.get('marketData',{}).get('symbol')!=symbol:
                raise TradingBoundaryError('ticker_option_forecast_scope_mismatch')
            cloud = attach_saved_cloud(project,deck,card,forecast)
        keys = {'bear_put':'long-put','bear_call_spread':'call-credit','count_condor':'count-condor',
                'cash_secured_put':'secured-put','long_straddle':'straddle','long_strangle':'strangle'}
        candidates = strategy_library(chain,session,cloud,holdings=holdings)
        candidate = next((x for x in candidates if x['id']==keys.get(strategy,strategy.replace('_','-'))),{})
        if strategy=='count_condor':
            range_evidence=candidate.get('rangeEvidence')
            if not range_evidence or not range_evidence.get('completePaths'):
                raise TradingBoundaryError('ticker_count_condor_qualified_forecast_range_required')
            if chosen and {(x.get('contract'),x.get('side')) for x in chosen}!={(x['contract'],x['side']) for x in candidate['legs']}:
                raise TradingBoundaryError('ticker_count_condor_legs_differ_from_qualified_range')
        chosen = candidate.get('legs')
    if not isinstance(chosen,list) or not 1<=len(chosen)<=4:
        raise TradingBoundaryError('ticker_no_matching_listed_option_package')
    rows = []
    for choice in chosen:
        r = quoted.get(choice.get('contract'))
        if not r or choice.get('side') not in ('buy','sell') or choice.get('quantity',1)!=1:
            raise TradingBoundaryError('ticker_option_leg_unavailable')
        side = choice['side']
        rows.append(dict(contract=r['contract'],side=side,quantity=1,right=r['right'],strike=r['strike'],
                         deliverableShares=int(r['multiplier']),premium=r['ask' if side=='buy' else 'bid'],
                         latestQuoteAt=r['latestQuoteAt']))
    return dict(symbol=symbol,expiry=expiry,legs=rows,feesPerContract=specification.get('feesPerContract'),
                **({'forecastId':specification['forecastId'],'rangeEvidence':range_evidence} if range_evidence else {}))


def live_option_quotes(symbols):
    from alpaca.data import OptionHistoricalDataClient
    from alpaca.data.requests import OptionLatestQuoteRequest
    from alpaca.data.enums import OptionsFeed
    from app.python_models.alpaca_market_data import _resolve_paper_creds

    credentials, error = _resolve_paper_creds(None,None)
    if error or not credentials:
        raise TradingBoundaryError('ticker_option_paper_data_unavailable')
    client = OptionHistoricalDataClient(credentials.key_id,credentials.secret_key)
    try:
        quotes = client.get_option_latest_quote(OptionLatestQuoteRequest(symbol_or_symbols=symbols,feed=OptionsFeed.OPRA))
    except Exception as error:
        raise TradingBoundaryError('ticker_executable_opra_quotes_unavailable') from error
    return {s:dict(bid=q.bid_price,ask=q.ask_price,at=q.timestamp.isoformat()) for s,q in quotes.items()}


def executable_package(api, review, strategy, direction, stale_seconds, *, closing=False):
    legs = review['legs']
    quotes = live_option_quotes([leg['contract'] for leg in legs])
    level = getattr(api.get_account(),'options_trading_level',None)
    threshold = 3 if len(legs)>1 else (1 if strategy in {'covered_call','cash_secured_put'} else 2)
    if level is None or level<threshold:
        raise TradingBoundaryError('ticker_option_permission_level_insufficient')
    priced=[]
    for leg in legs:
        symbol=leg['contract']
        raw=api.get_option_contract(symbol)
        if (raw.symbol!=symbol or not raw.tradable or paper._enum(raw.status)!='active'
                or str(raw.expiration_date)!=review['expiry'] or raw.underlying_symbol!=review['symbol']
                or Decimal(str(raw.strike_price))!=Decimal(str(leg['strike'])) or paper._enum(raw.type)!=leg['right']
                or Decimal(str(raw.size))!=leg['deliverableShares']):
            raise TradingBoundaryError('ticker_option_broker_contract_unavailable')
        quote=quotes.get(symbol) or {}
        if (not quote.get('bid') or not quote.get('ask') or not 0<quote['bid']<=quote['ask']
                or quote_time_preflight(symbol,quote.get('at'),stale_seconds)['status']!='within_policy'):
            raise TradingBoundaryError('ticker_option_executable_quote_unavailable')
        buy=(leg['side']=='buy')!=closing
        priced.append({**leg,'premium':quote['ask' if buy else 'bid'],'latestQuoteAt':quote['at']})
    if not closing:
        return {**review,'legs':priced},option_terms(strategy,priced,direction=direction)
    net=sum(Decimal(str(x['premium']))*(1 if x['side']=='sell' else -1) for x in priced)
    return {**review,'legs':priced},dict(limit=net,shares=0,cash=max(0,net)*priced[0]['deliverableShares'])


def package_ticket(review, quantity, price, *, closing=False):
    legs=[]
    for leg in review['legs']:
        buy=(leg['side']=='buy')!=closing
        legs.append((leg['contract'],1,('buy' if buy else 'sell')+('_to_close' if closing else '_to_open')))
    side=legs[0][2].split('_')[0] if len(legs)==1 else ('buy' if price>0 else 'sell')
    limit=paper._price(str(abs(price) if len(legs)==1 else price),options=True)
    return paper.Ticket(review['symbol'],quantity,side,limit,legs=tuple(legs))


def broker_activities(api, since):
    """Read every page. A missing day, unmatched transfer or ambiguous pair never releases collateral."""
    params=dict(activity_types='OPASN,OPEXC,OPEXP,OPTRD',after=since[:10],direction='asc',page_size=100)
    rows=[]
    while True:
        batch=api.get('/account/activities',data=params)
        if not isinstance(batch,list):
            raise TradingBoundaryError('ticker_option_broker_activity_unavailable')
        rows.extend(x for x in batch if x.get('status')=='executed')
        if len(batch)<100:
            return rows
        token=batch[-1]['id']
        if token==params.get('page_token'):
            raise TradingBoundaryError('ticker_option_broker_activity_incomplete')
        params['page_token']=token


def settle_options(assignment, activities, symbol, used_transfers):
    review=assignment['optionReview']
    legs={x['contract']:x for x in review['legs']}
    events=assignment.setdefault('settlements',[])
    known={(x['kind'],x['activityId']) for x in events}
    for row in activities:
        kind=row.get('activity_type')
        leg=legs.get(row.get('symbol'))
        since=(assignment.get('entryOrder') or {}).get('filledAt') or (assignment.get('entryOrder') or {}).get('submittedAt')
        if (kind not in {'OPASN','OPEXC','OPEXP'} or not leg or (kind,row['id']) in known
                or since and row.get('date','')<str(since)[:10]):
            continue
        count=abs(int(Decimal(row['qty'])))
        previous=sum(x['contracts'] for x in events if x['contract']==leg['contract'])
        if count<=0 or previous+count>assignment['filledQuantity']-assignment['closedQuantity']:
            continue
        event=dict(kind=kind,activityId=row['id'],contract=leg['contract'],contracts=count,date=row['date'])
        if kind!='OPEXP':
            if (kind=='OPASN')!=(leg['side']=='sell'):
                continue
            signed=count*leg['deliverableShares']*(1 if (leg['side']=='buy')==(leg['right']=='call') else -1)
            transfers=[x for x in activities if x.get('activity_type')=='OPTRD'
                       and x['id'] not in used_transfers and x.get('date')==row['date'] and x.get('symbol')==symbol
                       and Decimal(str(x.get('qty') or 0))==signed and Decimal(str(x.get('price') or 0))==Decimal(str(leg['strike']))]
            if len(transfers)!=1:
                continue
            transfer=transfers[0]
            used_transfers.add(transfer['id'])
            event.update(underlyingActivityId=transfer['id'],shares=signed,price=leg['strike'])
        events.append(event)
        known.add((kind,row['id']))
