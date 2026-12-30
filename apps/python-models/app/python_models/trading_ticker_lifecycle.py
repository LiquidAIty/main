# Entity: Trading
# Relationship: Binds Quant's selected Works and first ticker registrations to Trader's restartable paper monitor, cash allocations and lot reservations.

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from math import isfinite
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from alpaca.common.exceptions import APIError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.python_models import ticker_option_positions as options
from app.python_models import trading_paper_orders as paper
from app.python_models.postgres import connect_postgres
from app.python_models.trading_bot_contracts import _trader
from app.python_models.trading_contract import TradingBoundaryError, assignment_loss_budget, paper_account_limit, risk_amount
from app.python_models.trading_evidence import require_evidence_card
from app.python_models.trading_jobs import _execution_reference
from app.python_models.trading_portfolio_plans import _portfolio_settings


ADD='trading.add_ticker'
READ='trading.ticker_status'
ADVANCE='trading.advance_ticker'
EXIT='trading.request_ticker_exit'
TERMINAL={'closed','no_fill','withdrawn'}
NY=ZoneInfo('America/New_York')


def _now():
    return datetime.now(timezone.utc)


def _json(value):
    return json.loads(json.dumps(value,default=str,allow_nan=False))


def _symbol(value):
    symbol=str(value or '').strip().upper()
    if not paper._EQUITY.fullmatch(symbol):
        raise TradingBoundaryError('ticker_invalid_symbol')
    return symbol


def _id(*parts):
    return str(uuid5(NAMESPACE_URL,json.dumps([str(x) for x in parts],separators=(',',':'))))


def _amount(value):
    try:
        number=Decimal(str(value))
        if not number.is_finite() or number<0:
            raise InvalidOperation()
        return number
    except (InvalidOperation,TypeError,ValueError) as error:
        raise TradingBoundaryError('ticker_invalid_amount') from error


def _bullish_confidence(forecast):
    raw=forecast.get('native',{}).get('value')
    if forecast.get('task')=='direction' and isinstance(raw,list) and len(raw)==3 and all(
            type(x) in (int,float) and isfinite(x) and 0<=x<=1 for x in raw) and abs(sum(raw)-1)<1e-5:
        return raw[2],'native_direction_probability'
    origin=(forecast.get('origin') or {}).get('close')
    samples=(forecast.get('native',{}).get('candles') or {}).get('samplePaths',[])
    paths=[]
    for sample in samples:
        points=sample.get('points') or []
        if (origin and len(points)==forecast.get('horizon') and all(
                p.get('valid') is not False and type(p.get('close')) in (int,float) and isfinite(p['close']) for p in points)):
            paths.append(points[-1]['close']>origin)
    if paths:
        return sum(paths)/len(paths),'share_of_complete_underlying_paths_above_origin'
    return None,'native_up_probability_unavailable'


def _lock(cursor,project):
    cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(f'paper-order/{project}',))


def _row(cursor,project,deck,symbol):
    cursor.execute('SELECT * FROM ag_catalog.trading_ticker_mandates WHERE project_id=%s AND deck_id=%s AND symbol=%s',
                   (project,deck,_symbol(symbol)))
    return cursor.fetchone()


def _save(cursor,row):
    cursor.execute('''UPDATE ag_catalog.trading_ticker_mandates AS m
        SET status=v.status,mandate=v.mandate,assignments=v.assignments,updated_at=now()
        FROM (VALUES (%s::text,%s::jsonb,%s::jsonb)) AS v(status,mandate,assignments)
        WHERE m.ticker_id=%s AND (m.status,m.mandate,m.assignments) IS DISTINCT FROM (v.status,v.mandate,v.assignments)''',
        (row['status'],Jsonb(_json(row['mandate'])),Jsonb(_json(row['assignments'])),row['ticker_id']))


def _assignment(ticker_id,strategy,sleeve,run_id,budget,exit_plan):
    return dict(assignmentId=_id(ticker_id,strategy,run_id or 'one initial share'),strategy=strategy,sleeve=sleeve,
                qualificationRunId=run_id,budgetUsd=budget,exitPlan=exit_plan,status='awaiting_qualification',
                quantity=0,filledQuantity=0,closedQuantity=0,openQuantity=0,reservedCashUsd=0.,reservedShares=0,
                entryOrder=None,exitOrders=[],settlements=[],createdAt=_now().isoformat())


def automation_assignments(project, deck, card, ids=None, running=None):
    """Read assigned bots or atomically change their automation flags without contacting the broker."""
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        if ids is not None:
            _lock(cur, project)
            _trade_authority(cur, project, deck, card)
        cur.execute("""SELECT * FROM ag_catalog.trading_ticker_mandates
            WHERE project_id=%s AND deck_id=%s AND trader_card_id=%s AND status!='closed' ORDER BY symbol""",
            (project, deck, card))
        rows = cur.fetchall()
        eligible = [(row, a) for row in rows for a in row['assignments'] if _assigned_bot(a)]
        if ids is not None:
            requested = {str(identifier) for identifier in ids}
            if not requested <= {a['assignmentId'] for _, a in eligible}:
                raise TradingBoundaryError('An assignment changed. Refresh Bots and try again.')
            changed = {}
            for row, a in eligible:
                if a['assignmentId'] in requested and running != (not a.get('automationPaused', False)):
                    a['automationPaused'] = not running
                    changed[row['ticker_id']] = row
            for row in changed.values():
                _save(cur, row)
        return [_automation_assignment(row, a) for row, a in eligible]


def _assigned_bot(a):
    return (a['strategy'] != 'retained_core' and a['status'] not in TERMINAL and
            (a.get('openQuantity', 0) > 0 or a['status'] in ('qualified', 'waiting_for_entry', 'working', 'risk_blocked')))


def _automation_assignment(row, a, *, detail=False):
    entry = a.get('entryOrder') or {}
    position_basis = a.get('averageFillPrice') or (a.get('stockTransfer') or {}).get('price') or entry.get('averageFillPrice')
    side = a.get('side') or entry.get('side')
    direction = ('Short' if a.get('executionSide') == -1 or side in ('sell','sell_short') else
                 'Long' if a.get('executionSide') == 1 or side in ('buy','buy_to_open') else None)
    result = dict(id=a['assignmentId'], instrument=row['symbol'], strategy=a['strategy'],
                  bot=(a.get('backtestWork') or {}).get('botName') or a['strategy'], status=a['status'],
                  running=not a.get('automationPaused', False), openQuantity=a.get('openQuantity', 0),
                  sleeve=a['sleeve'], accountMode='paper', accountEnding=str(a['accountId'])[-4:] if a.get('accountId') else None,
                  direction=direction, allocationUsd=a.get('budgetUsd'), realizedPnlUsd=a.get('realizedNetUsd'),
                  averageEntryPrice=float(position_basis) if position_basis is not None else None,
                  timeframe='5Min' if a['sleeve'] in ('scalp', 'intraday') else '1Day',
                  lastDecision=a.get('lastDecision'), error=a.get('error'))
    if not detail:
        return result
    from app.python_models.managed_scalp import ENTRY_STAGES

    source = a.get('optimizationSource') or {}
    parameters = {key: value for key, value in (
        ('strategy', source.get('effectiveSettings')), ('intraday', a.get('scalpSettings')),
        ('allocationPercent', source.get('baseAllocationPercent')), ('budgetUsd', a.get('budgetUsd')),
        ('exitPlan', a.get('exitPlan')), ('costs', a.get('costs')),
    ) if value is not None}
    receipts = [(a.get('entryOrder') or {}, 'entry'), *((r, 'exit') for r in a.get('exitOrders', ())),
                *((r, 'entry' if r.get('stage') in ENTRY_STAGES else 'exit')
                  for r in a.get('scalpOrders', ()))]
    fills = [dict(orderId=r['orderId'], timestamp=r['filledAt'], symbol=r.get('symbol') or row['symbol'],
                  side=r['side'], price=float(r['averageFillPrice']), quantity=r['filledQuantity'],
                  orderType=r.get('orderType'), action=action)
             for receipt, action in receipts for r in (receipt.get('legs') or [receipt])
             if r.get('filledQuantity') and r.get('averageFillPrice') is not None and r.get('filledAt')]
    fills.sort(key=lambda fill: fill['timestamp'])
    orders=[{key:r[key] for key in ('orderId','symbol','side','status','orderType','quantity','stopPrice','limitPrice') if key in r}
            for r,_ in receipts if r.get('orderId')]
    return dict(result, parameters=parameters, fills=fills, orders=orders, signal=a.get('nativeDecision'))


def read_automation_assignment(project, deck, card, identifier):
    with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT symbol, a AS assignment FROM ag_catalog.trading_ticker_mandates,
            LATERAL jsonb_array_elements(assignments) a
            WHERE project_id=%s AND deck_id=%s AND trader_card_id=%s AND status!='closed'
              AND a->>'assignmentId'=%s""", (project, deck, card, str(identifier)))
        row = cur.fetchone()
        if not row or not _assigned_bot(row['assignment']):
            raise TradingBoundaryError('This bot assignment is no longer active.')
        a = row['assignment']
        detail = _automation_assignment(row, a, detail=True)
        source = a.get('optimizationSource') or {}
        study = source.get('studyId')
        feed = a.get('marketFeed')
        history = []
        if study and detail['timeframe']=='1Day':
            cur.execute("""SELECT data_provenance->'screenBars' AS history
                FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s
                AND data_provenance->'definition'->>'ticker'=%s
                AND data_provenance->'definition'->>'marketFeed'=%s""", (study, project, deck, row['symbol'], feed))
            history = (cur.fetchone() or {}).get('history') or []
        cur.execute("""SELECT payload->'history' AS history, payload#>>'{marketData,feed}' AS feed
            FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s
              AND payload#>>'{marketData,symbol}'=%s AND payload#>>'{marketData,timeframe}'=%s
              AND (%s::text IS NULL OR payload#>>'{marketData,feed}'=%s)
              AND jsonb_typeof(payload->'history')='array' AND payload->'history'!='[]'::jsonb
            ORDER BY created_at DESC LIMIT 1""", (project, deck, row['symbol'], detail['timeframe'], feed, feed))
        saved = cur.fetchone()
        if saved:
            history = sorted({bar['timestamp']: bar for bar in [*history, *saved['history']]}.values(),
                             key=lambda bar: bar['timestamp'])
        return dict(detail, history=history[-400:], feed=feed or (saved or {}).get('feed'))


def _intent_key(assignment,stage):
    return 'liq-tkr-'+UUID(_id(assignment['assignmentId'],stage)).hex


def _mandates(cursor,project):
    cursor.execute("SELECT symbol,assignments FROM ag_catalog.trading_ticker_mandates WHERE project_id=%s AND status!='closed'",
                   (project,))
    return [(r['symbol'],a) for r in cursor.fetchall() for a in r['assignments'] if a['status'] not in TERMINAL]


def _pending_cost(order,api):
    kind=paper._enum(getattr(order,'asset_class',None))
    if paper._enum(getattr(order,'order_class',None))=='mleg':
        raise TradingBoundaryError('ticker_external_option_package_reservation_unverified')
    side=paper._enum(order.side)
    if side!='buy':
        if kind=='us_option' and paper._enum(getattr(order,'position_intent',None)) in ('sell_to_open',None):
            contract=api.get_option_contract(order.symbol)
            if paper._enum(contract.type)=='put':
                return max(0,Decimal(order.qty)-Decimal(order.filled_qty or 0))*_amount(contract.size)*_amount(contract.strike_price)
        return Decimal(0)
    price=getattr(order,'limit_price',None)
    if not price:
        raise TradingBoundaryError('ticker_unpriced_pending_buy')
    multiplier=_amount(api.get_option_contract(order.symbol).size) if kind=='us_option' else 1
    return max(0,Decimal(order.qty)-Decimal(order.filled_qty or 0))*_amount(price)


def _core_cash_targets(cursor,project,account):
    cursor.execute("""SELECT ticker_id,symbol,mandate,assignments FROM ag_catalog.trading_ticker_mandates
                   WHERE project_id=%s AND status='monitoring' AND mandate->>'direction'='long'""",(project,))
    per_ticker={}
    for r in cursor.fetchall():
        own={a['assignmentId'] for a in r['assignments'] if a.get('accountId')==str(account.id)}
        count=sum(x['quantity'] for x in r['mandate'].get('coreLots',[]) if x['lotId'] in own)
        if count:
            physical=sum(x['quantity'] for x in _lots(r) if x['assignmentId'] in own)
            goal=count if r['mandate'].get('authorizedBlocks',1)>=2 else 0
            if not goal:
                continue
            flexible=min(goal,max(0,physical-count))
            bid,ask=equity_quote(r['symbol'],60)
            mark=(bid+ask)/2
            target=mark*(goal-flexible)
            secured=sum((_amount(a['reservedCashUsd']) for a in r['assignments'] if
                        a['assignmentId'] in own and a['strategy']=='cash_secured_put'),Decimal(0))
            pledged=min(target,secured)
            per_ticker[str(r['ticker_id'])]=(target-pledged,flexible,pledged)
    return per_ticker


def _core_cash_target(cursor,project,account):
    return sum((portion[0] for portion in _core_cash_targets(cursor,project,account).values()),Decimal(0))


def _position_capital(position, multiplier=1):
    values=[abs(Decimal(str(v))) for v in (getattr(position,'market_value',None),getattr(position,'cost_basis',None)) if v is not None]
    qty=abs(Decimal(str(position.qty)))*multiplier
    for field in ('avg_entry_price','current_price'):
        price=getattr(position,field,None)
        if price is not None:
            values.append(qty*_amount(price))
    if not values or not all(v.is_finite() for v in values):
        raise TradingBoundaryError('ticker_broker_position_capital_unverified')
    return max(values)


def _account_commitment(allocated,positions,orders,api,exclude=None):
    """Count positions, working openings and other already-promised sleeves once on this account."""
    book={p.symbol:p for p in positions}
    working={o.client_order_id:o for o in orders}
    managed_contracts=set()
    handled_orders=set()
    covered={}
    packages=local_pending=unused_sleeves=Decimal(0)
    for symbol,a in allocated:
        own=a['assignmentId']==exclude
        entry_key=_intent_key(a,'entry')
        limit_ticket=(a.get('prepared') or {}).get('ticket') or {}
        if a['sleeve']=='options' and (a.get('entryOrder') or a.get('prepared')):
            legs=a['optionReview']['legs']
            managed_contracts.update(l['contract'] for l in legs)
            covered[symbol]=covered.get(symbol,0)+a.get('reservedShares',0)
            units=[(Decimal(book[l['contract']].qty) if l['contract'] in book else Decimal(0))*
                   (1 if l['side']=='buy' else -1)/l['quantity'] for l in legs]
            if any(v<0 for v in units) or len(set(units))>1:
                raise TradingBoundaryError('ticker_broker_option_package_exposure_unverified')
            held=max(units,default=Decimal(0))
            if held>a['quantity']:
                raise TradingBoundaryError('ticker_broker_option_ownership_unverified')
            if held and not a.get('entryOrder') and entry_key not in working and paper._lookup(api,entry_key) is None:
                raise TradingBoundaryError('ticker_broker_option_ownership_unverified')
            pending=Decimal(0)
            if entry_key in working:
                order=working[entry_key]
                pending=max(0,Decimal(order.qty)-Decimal(order.filled_qty or 0))
            elif not own and (a.get('prepared') or {}).get('stage')=='entry':
                pending=max(0,a['quantity']-held)
            elif a.get('entryOrder') and a['entryOrder']['status'] not in paper._TERMINAL:
                pending=max(0,a['quantity']-max(held,a['entryOrder']['filledQuantity']))
            packages+=_amount(a.get('cashPerUnit'))*(held+Decimal(str(pending)))
            handled_orders.add(entry_key)
            handled_orders.update(r['clientOrderId'] for r in a.get('exitOrders',[]))
        elif a['sleeve'] in ('core','swing') and not own and (a.get('prepared') or {}).get('stage')=='entry' and entry_key not in working:
            local_pending+=(_amount(a['reservedCashUsd']) if a.get('automaticEntry')
                            else limit_ticket['quantity']*_amount(limit_ticket['limit']))
        elif a['sleeve'] in ('scalp','intraday'):
            scalp_orders=a.get('scalpOrders',[])
            entry_ids={r['clientOrderId'] for r in scalp_orders if r.get('stage') in ('opening-scalp','scalp-add')}
            handled_orders.update(r['clientOrderId'] for r in scalp_orders if r['clientOrderId'] not in entry_ids)
            if own:
                continue
            prepared=a.get('scalpPrepared')
            awaiting=Decimal(0)
            if prepared:
                from app.python_models.paper_scalp import _client
                if _client(a,prepared['stage']) not in working:
                    awaiting=_amount(prepared['limitPrice'])*prepared['quantity']
                    local_pending+=awaiting
            broker_pending=sum((_amount(working[k].limit_price)*(Decimal(working[k].qty)-Decimal(working[k].filled_qty or 0))
                                for k in entry_ids if k in working),Decimal(0))
            occupied=_amount(a.get('averageFillPrice') or 0)*a.get('openQuantity',0)
            reserve=_amount(a['reservedCashUsd'])
            if a.get('executionSide')==-1:
                reserve-=occupied+_amount(a.get('restrictedShortProceedsUsd',0))
            unused_sleeves+=max(Decimal(0),reserve-awaiting-broker_pending)
    held_capital=Decimal(0)
    for p in positions:
        if paper._enum(getattr(p,'asset_class',None))!='us_option':
            held_capital+=_position_capital(p)
        elif p.symbol not in managed_contracts:
            contract=api.get_option_contract(p.symbol)
            multiplier=_amount(contract.size)
            if Decimal(p.qty)>=0:
                held_capital+=_position_capital(p,multiplier)
            elif paper._enum(contract.type)=='put':
                held_capital+=abs(Decimal(p.qty))*multiplier*_amount(contract.strike_price)
            else:
                covered[contract.underlying_symbol]=covered.get(contract.underlying_symbol,0)+abs(Decimal(p.qty))*multiplier
    for symbol,shares in covered.items():
        if shares>max(0,Decimal(book[symbol].qty) if symbol in book else 0):
            raise TradingBoundaryError('ticker_broker_option_coverage_unverified')
    broker_pending=Decimal(0)
    reducible={(p.symbol,'sell' if Decimal(p.qty)>0 else 'buy'):abs(Decimal(p.qty)) for p in positions}
    for order in orders:
        if order.client_order_id in handled_orders:
            continue
        intent=paper._enum(getattr(order,'position_intent',None))
        if intent in ('buy_to_close','sell_to_close'):
            continue
        if paper._enum(getattr(order,'asset_class',None))=='us_option' or paper._enum(getattr(order,'order_class',None))=='mleg':
            broker_pending+=_pending_cost(order,api)
            if intent=='sell_to_open' and paper._enum(api.get_option_contract(order.symbol).type)=='call':
                contract=api.get_option_contract(order.symbol)
                covered[contract.underlying_symbol]=covered.get(contract.underlying_symbol,0)+(Decimal(order.qty)-Decimal(order.filled_qty or 0))*_amount(contract.size)
                if covered[contract.underlying_symbol]>max(0,Decimal(book[contract.underlying_symbol].qty) if contract.underlying_symbol in book else 0):
                    raise TradingBoundaryError('ticker_broker_option_coverage_unverified')
            continue
        if getattr(order,'notional',None) is not None and paper._enum(order.side)=='buy':
            broker_pending+=_amount(order.notional)
            continue
        remaining=max(Decimal(0),Decimal(order.qty)-Decimal(order.filled_qty or 0))
        key=(order.symbol,paper._enum(order.side))
        reduction=min(reducible.get(key,0),remaining) if intent not in ('sell_to_open','buy_to_open') else 0
        reducible[key]=reducible.get(key,0)-reduction
        if remaining>reduction:
            broker_pending+=(remaining-reduction)*risk_amount(getattr(order,'limit_price',None),'working_order_limit')
    cost_reserves=sum((_amount(a.get('workingCostReserveUsd',0)) for _,a in allocated if a['assignmentId']!=exclude),Decimal(0))
    return held_capital+packages+broker_pending+local_pending+unused_sleeves+cost_reserves


def available_paper_cash(cursor,api,*,project=None,exclude_assignment=None,account=None,working=None,core_target=None,detail=False,account_ceiling=None):
    import os
    project=project or os.environ.get('ALPACA_PAPER_ORDER_PROJECT_ID')
    if not paper.paper_order_enabled(project):
        raise TradingBoundaryError('paper_order_project_not_configured')
    account=account or paper._account(api)
    account_id=str(account.id)
    allocated=[(s,a) for s,a in _mandates(cursor,project) if str(a.get('accountId'))==account_id]
    owned={_intent_key(a,'entry') for _,a in allocated}
    owned.update(o['clientOrderId'] for _,a in allocated for o in a.get('exitOrders',[]) if o.get('clientOrderId'))
    owned.update(o.get('clientOrderId') for _,a in allocated for o in a.get('scalpOrders',[]) if isinstance(o,dict))
    orders=paper._recent(api,'open') if working is None else working
    pending=sum((_pending_cost(o,api) for o in orders if o.client_order_id not in owned),Decimal(0))
    reserved=sum((_amount(a['reservedCashUsd'])+_amount(a.get('workingCostReserveUsd',0))
                  for _,a in allocated if a['assignmentId']!=exclude_assignment),Decimal(0))
    contracts={l['contract'] for _,a in allocated for l in (a.get('optionReview') or {}).get('legs',[])}
    external_collateral=Decimal(0)
    positions=api.get_all_positions()
    for position in positions:
        if paper._enum(getattr(position,'asset_class',None))!='us_option' or position.symbol in contracts or Decimal(position.qty)>=0:
            continue
        contract=api.get_option_contract(position.symbol)
        if paper._enum(contract.type)=='put':
            external_collateral+=abs(Decimal(position.qty))*_amount(contract.size)*_amount(contract.strike_price)
    try:
        cash=Decimal(str(account.cash))
        bp=Decimal(str(account.buying_power))
        if not cash.is_finite() or not bp.is_finite():
            raise InvalidOperation()
    except (InvalidOperation,AttributeError) as error:
        raise TradingBoundaryError('ticker_broker_cash_unavailable') from error
    if core_target is None:
        core_target=_core_cash_target(cursor,project,account) if allocated else Decimal(0)
    usable=max(Decimal(0),min(bp,cash-reserved-pending-core_target-external_collateral))
    account_committed=account_room=None
    if account_ceiling is not None:
        account_committed=_account_commitment(allocated,positions,orders,api,exclude_assignment)
        account_room=max(Decimal(0),_amount(account_ceiling)-account_committed)
        usable=min(usable,account_room)
    if detail:
        return dict(availableCashUsd=float(usable),reservedCapitalUsd=float(reserved+pending+core_target+external_collateral),
                    tickerReservedCashUsd=float(reserved),externalOrderReserveUsd=float(pending),
                    externalOptionCollateralUsd=float(external_collateral),
                    flexibleBlockCashTargetUsd=float(core_target),accountId=account_id,
                    accountCeilingUsd=float(account_ceiling) if account_ceiling is not None else None,
                    accountCommittedUsd=float(account_committed) if account_committed is not None else None,
                    accountHeadroomUsd=float(account_room) if account_room is not None else None)
    return usable


def portfolio_reserved_capital(project,broker):
    from app.python_models.portfolio_policy import pending_entry_capital

    ordinary=pending_entry_capital(broker)
    if not paper.paper_order_enabled(project) or broker['connection']['status']!='available':
        return ordinary
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        if not _mandates(cur,project):
            return ordinary
        try:
            values=available_paper_cash(cur,paper._observer().broker.api,project=project,detail=True)
        except (TradingBoundaryError,APIError,OSError):
            return None
        return values['reservedCapitalUsd']


def require_unreserved_order(cursor,project,api,ticket,account,*,closing=False,settings=None,budget=None,held=0,reference_price=None,
                             realized_before_fees=0,closed_fills=()):
    active=[a for _,a in _mandates(cursor,project) if a.get('accountId')==str(account.id)]
    if active and ticket.side=='sell' and closing:
        reserved=sum(a['reservedShares'] for a in active if (a.get('optionReview') or {}).get('symbol')==ticket.symbol)
        held=paper._position_quantities(api).get(ticket.symbol,0)
        if ticket.quantity>held-reserved:
            raise TradingBoundaryError('ticker_stock_exit_would_break_option_coverage')
        cursor.execute("SELECT * FROM ag_catalog.trading_ticker_mandates WHERE project_id=%s AND symbol=%s AND status='monitoring'",
                       (project,ticket.symbol))
        for r in cursor.fetchall():
            view=_holdings(cursor,project,r,api)
            if ticket.quantity>view['discretionarySellableShares']:
                raise TradingBoundaryError('ticker_stock_exit_would_break_core_or_coverage')
    if closing:
        return None
    account_limit=paper_account_limit(settings or {})
    if risk_amount(budget,'explicit_assignment_budget')>account_limit:
        raise TradingBoundaryError('ticker_assignment_budget_exceeds_account_ceiling')
    if realized_before_fees is None:
        raise TradingBoundaryError('paper_assignment_realized_loss_unverified')
    position=dict(side=ticket.side,budgetUsd=budget,exitPlan={})
    price=max(ticket.limit,_amount(reference_price or 0))
    wanted=int(held)+ticket.quantity
    quantity=_entry_risk_units(settings,position,wanted,price)
    if closed_fills:
        rate=_amount(position['riskAdmission']['feeBpsPerSide'])/10000
        costs=sum((rate*Decimal(str(reference_price))*Decimal(o.filled_qty)+
            (risk_amount(o.commission,'commission') if getattr(o,'commission',None) is not None else
             rate*Decimal(str(o.filled_avg_price))*Decimal(o.filled_qty)) for o in closed_fills),Decimal(0))
        consumed=max(Decimal(0),costs-Decimal(str(realized_before_fees)))
        position['exitPlan']['additionalCostAllowanceUsd']=float(consumed)
        quantity=_entry_risk_units(settings,position,wanted,price)
    if quantity<wanted:
        raise TradingBoundaryError('ticker_assignment_loss_exceeds_limit')
    fee=_amount(position['riskAdmission']['estimatedRoundTripCostsPerUnitUsd'])
    room=available_paper_cash(cursor,api,project=project,account=account,account_ceiling=account_limit)
    if (ticket.limit+fee)*ticket.quantity>room:
        raise TradingBoundaryError('ticker_paper_account_capital_or_cash_limit')
    return {**position['riskAdmission'],'status':'admitted','quantity':wanted,'plannedStressLossUsd':float(
        _amount(position['riskAdmission']['lossPerUnitUsd'])*wanted+_amount(position['riskAdmission']['additionalCostAllowanceUsd'])),
        'accountCeilingUsd':float(account_limit),
        'availableBeforeOrderUsd':float(room)}


def require_legacy_entry_scope(cursor,project,deck,symbol):
    cursor.execute("""SELECT ticker_id FROM ag_catalog.trading_ticker_mandates
                WHERE project_id=%s AND deck_id=%s AND symbol=%s AND status!='closed'""",(project,deck,symbol))
    if cursor.fetchone():
        raise TradingBoundaryError('ticker_active_mandate_requires_trading.advance_ticker')


def _lots(row):
    lots=[]
    for a in row['assignments']:
        if a['sleeve'] in ('swing','core') and a.get('side','buy')=='buy' and a['openQuantity']>0:
            receipt=a.get('entryOrder') or {}
            lots.append(dict(lotId=a['assignmentId'],assignmentId=a['assignmentId'],symbol=row['symbol'],
                             quantity=a['openQuantity'],source=(a.get('stockTransfer') or {}).get('kind','paper_order_fill'),
                             sourceActivityId=(a.get('stockTransfer') or {}).get('underlyingActivityId'),
                             orderId=receipt.get('orderId'),averageFillPrice=(a.get('stockTransfer') or {}).get('price',receipt.get('averageFillPrice'))))
    return lots


def _reserved_lots(allocated,exclude=None):
    reserved={}
    for _,a in allocated:
        if a['assignmentId']==exclude:
            continue
        remaining=a['reservedShares']
        for part in a.get('coveredLots',[]):
            count=min(remaining,part['quantity']-part.get('delivered',0))
            reserved[part['lotId']]=reserved.get(part['lotId'],0)+count
            remaining-=count
    return reserved


def _sync_core(row):
    """Designate physical stock once a qualified swing fills its first complete option block."""
    allocated={p['lotId']:p['quantity'] for p in row['mandate'].get('coreLots',[])}
    separate={a['assignmentId'] for a in row['assignments'] if a.get('oneShare') or a.get('automaticEntry')}
    lots=[lot for lot in _lots(row) if lot['lotId'] not in separate]
    by_id={x['lotId']:x for x in lots}
    kept={key:min(count,by_id[key]['quantity']) for key,count in allocated.items() if key in by_id}
    if row['mandate']['direction']=='long' and row['status']=='monitoring':
        starters={x['assignmentId'] for x in row['assignments'] if x['strategy'] in ('initializer','core_replacement')}
        swings={x['assignmentId'] for x in row['assignments'] if x['sleeve']=='swing' and x['filledQuantity']>0 and x['assignmentId'] not in separate}
        acquired=[x for x in lots if x['lotId'] in starters|swings]
        requested=int(row['mandate'].get('designatedBlocks',0))
        if swings and sum(x['quantity'] for x in acquired)>=100:
            requested=max(1,requested)
        row['mandate']['designatedBlocks']=requested
        if row['mandate'].get('overnightRetention') and row['mandate'].get('workingInventoryBlocks',1)==1:
            eligible={x['assignmentId'] for x in row['assignments'] if x['sleeve']=='swing' and x.get('optimizationSource')
                      and x['openQuantity'] and not x.get('nativeExitRequested')}
            for lot_id in list(kept):
                if lot_id not in eligible|starters:
                    kept.pop(lot_id)
            if not eligible:
                first=next((x for x in lots if x['lotId'] in starters),next(iter(lots),None))
                kept={first['lotId']:1} if first else {}
            row['mandate']['coreLots']=[dict(lotId=k,quantity=n) for k,n in kept.items() if n]
            return
        target=requested*100 if requested else min(1,sum(x['quantity'] for x in acquired if x['lotId'] in starters))
        for x in sorted(acquired,key=lambda x:x['lotId'] not in starters):
            add=min(max(0,target-sum(kept.values())),x['quantity']-kept.get(x['lotId'],0))
            if add:
                kept[x['lotId']]=kept.get(x['lotId'],0)+add
    row['mandate']['coreLots']=[dict(lotId=k,quantity=n) for k,n in kept.items() if n]


def _reserve_lots(cursor,project,row,a,quantity,available_shares):
    reserved=_reserved_lots(_mandates(cursor,project),a['assignmentId'])
    core={p['lotId'] for p in row['mandate'].get('coreLots',[])}
    owned=sorted(_lots(row),key=lambda lot:(lot['lotId'] not in core,-lot['quantity']))
    portions=[]
    remaining=quantity
    for lot in owned:
        count=min(remaining,max(0,lot['quantity']-reserved.get(lot['lotId'],0)))
        if count:
            portions.append(dict(lotId=lot['lotId'],quantity=count,delivered=0))
            remaining-=count
    if remaining:
        if remaining>available_shares-sum(p['quantity'] for p in portions):
            raise TradingBoundaryError('ticker_option_stock_lots_insufficient')
        portions.append(dict(lotId='broker:'+_id(a['accountId'],row['symbol']),quantity=remaining,delivered=0))
    a['coveredLots']=portions


def _deliver_shares(row,a):
    for event in a.get('settlements',[]):
        if not event.get('shares') or event.get('allocated'):
            continue
        if event['shares']>0:
            # The stock delivery is a new broker-confirmed lot, independently saleable under the ticker plan.
            assigned=_assignment(row['ticker_id'],'option_assignment','core',event['underlyingActivityId'],
                                 event['shares']*event['price'],{'kind':'ticker_exit'})
            assigned.update(status='open',side='buy',accountId=a['accountId'],stockTransfer=event.copy(),
                            quantity=event['shares'],filledQuantity=event['shares'],openQuantity=event['shares'])
            row['assignments'].append(assigned)
        else:
            left=abs(event['shares'])
            for lot in a.get('coveredLots',[]):
                count=min(left,lot['quantity']-lot.get('delivered',0))
                if not count:
                    continue
                lot['delivered']=lot.get('delivered',0)+count
                owner=next((x for x in row['assignments'] if x['assignmentId']==lot['lotId']),None)
                if owner:
                    owner['deliveredQuantity']=owner.get('deliveredQuantity',0)+count
                    owner['openQuantity']-=count
                    if owner['openQuantity']==0:
                        owner['status']='closed'
                left-=count
            event['unallocatedShares']=left
            if row['status']=='monitoring' and row['mandate']['direction']=='long' and not _lots(row):
                original=next((x for x in row['assignments'] if x['strategy']=='initializer' and x.get('qualifiedBy')),None)
                if original:
                    approved=original.get('budgetUsd') if original.get('riskBudgetSource')=='quant_assignment' else None
                    replacement=_assignment(row['ticker_id'],'core_replacement','core',event['underlyingActivityId'],approved,dict(original['exitPlan']))
                    replacement.update(status='qualified' if approved else 'awaiting_budget',riskBudgetSource=original.get('riskBudgetSource'),
                                       qualifiedBy=original['qualifiedBy'],qualificationSource=original.get('qualificationSource'))
                    if not any(x['assignmentId']==replacement['assignmentId'] for x in row['assignments']):
                        row['assignments'].append(replacement)
        event['allocated']=True


def _holdings(cursor,project,row,api,exclude=None,*,include_cash=True,account=None,account_ceiling=None):
    positions=api.get_all_positions()
    position=next((x for x in positions if x.symbol==row['symbol']),None)
    total=Decimal(position.qty) if position else Decimal(0)
    account=account or paper._account(api)
    allocated=[(s,a) for s,a in _mandates(cursor,project) if str(a.get('accountId'))==str(account.id)]
    reserved=sum(a['reservedShares'] for symbol,a in allocated if symbol==row['symbol'] and a['assignmentId']!=exclude)
    working=paper._recent(api,'open')
    live_ids={o.client_order_id for o in working}
    excluded=next((_intent_key(a,'entry') for _,a in allocated if a['assignmentId']==exclude),None)
    pending_buys=sum(max(0,Decimal(o.qty or 0)-Decimal(o.filled_qty or 0)) for o in working
                     if o.symbol==row['symbol'] and paper._enum(o.side)=='buy' and o.client_order_id!=excluded)
    for symbol,other in allocated:
        prepared=other.get('prepared') or {}
        ticket=prepared.get('ticket') or {}
        if (other['assignmentId']!=exclude and symbol==row['symbol'] and prepared.get('stage')=='entry'
                and not ticket.get('legs') and ticket.get('side')=='buy' and prepared['clientOrderId'] not in live_ids):
            pending_buys+=ticket['quantity']
    assignment_shares=sum((max(0,a['quantity']-a['closedQuantity']-sum(e['contracts'] for e in a.get('settlements',[])))
                           *a['optionReview']['legs'][0]['deliverableShares']) for s,a in allocated
                           if s==row['symbol'] and a['assignmentId']!=exclude and a['strategy']=='cash_secured_put'
                           and (a.get('entryOrder') or a.get('prepared')))
    sell_pending=sum((max(Decimal(0),Decimal(o.qty)-Decimal(o.filled_qty or 0)) for o in working
                      if o.symbol==row['symbol'] and paper._enum(o.side)=='sell'),Decimal(0))
    available=max(Decimal(0),total-_amount(reserved)-sell_pending)
    local_ids={a['assignmentId'] for a in row['assignments']}
    reserved_by_lot=_reserved_lots(allocated,exclude)
    foreign_owned=sum(max(0,a['openQuantity']-reserved_by_lot.get(a['assignmentId'],0))
                      for s,a in allocated if s==row['symbol'] and a['sleeve'] in ('core','swing')
                      and a['assignmentId'] not in local_ids and a.get('side','buy')=='buy')
    available=max(Decimal(0),available-_amount(foreign_owned))
    intraday=sum(a['openQuantity'] for s,a in allocated if s==row['symbol'] and a['sleeve']=='intraday' and a.get('side')=='buy')
    available=max(Decimal(0),available-intraday)
    # Unmanaged short calls on this underlying may already encumber its shares.
    managed_contracts={leg['contract'] for _,a in allocated if a.get('entryOrder') or a.get('prepared')
                       for leg in (a.get('optionReview') or {}).get('legs',[])}
    managed_ids={_intent_key(a,'entry') for _,a in allocated}
    for order in working:
        legs=order.legs if paper._enum(getattr(order,'order_class',None))=='mleg' else [order]
        if order.client_order_id in managed_ids:
            continue
        for leg in legs or []:
            if (paper._enum(getattr(leg,'asset_class',None))!='us_option' or paper._enum(leg.side)!='sell'
                    or paper._enum(getattr(leg,'position_intent',None))=='sell_to_close'):
                continue
            contract=api.get_option_contract(leg.symbol)
            if contract.underlying_symbol==row['symbol'] and paper._enum(contract.type)=='call':
                available=max(0,available-max(0,Decimal(leg.qty)-Decimal(leg.filled_qty or 0))*Decimal(contract.size))
    for pos in positions:
        if paper._enum(getattr(pos,'asset_class',None))!='us_option' or Decimal(pos.qty)>=0 or pos.symbol in managed_contracts:
            continue
        contract=api.get_option_contract(pos.symbol)
        if contract.underlying_symbol==row['symbol'] and paper._enum(contract.type)=='call':
            available=max(0,available-abs(Decimal(pos.qty))*Decimal(contract.size))
    available_field=getattr(position,'qty_available',None)
    if available_field is not None:
        available=min(available,max(Decimal(0),Decimal(available_field)))
    reserved_lots=reserved_by_lot
    core={p['lotId']:p['quantity'] for p in row['mandate'].get('coreLots',[])} if row['status']=='monitoring' else {}
    designated=sum(core.values())
    own_single=sum((_amount(a['openQuantity']) for a in row['assignments']
                    if (a.get('oneShare') or a.get('automaticEntry')) and a.get('accountId')==str(account.id)),Decimal(0))
    minimum=max(designated,1) if row['status']=='monitoring' and row['mandate']['direction']=='long' and total>own_single else designated
    covered_core=sum(min(n,reserved_lots.get(key,0)) for key,n in core.items())
    if not core and reserved>=total and total>0:
        covered_core=minimum
    discretionary=max(0,int(available)-minimum+covered_core)
    cash_collateral=sum(a['reservedCashUsd'] for _,a in allocated if a['sleeve']=='options')
    commitments={}
    core_target=flexible_cash=pledged=Decimal(0)
    flexible_shares=0
    cash_issue=None
    if include_cash:
        try:
            targets=_core_cash_targets(cursor,project,account)
            core_target=sum((x[0] for x in targets.values()),Decimal(0))
            flexible_cash,flexible_shares,pledged=targets.get(str(row.get('ticker_id','')),(Decimal(0),0,Decimal(0)))
            commitments=available_paper_cash(cursor,api,project=project,exclude_assignment=exclude,account=account,
                                           working=working,core_target=core_target,detail=True,account_ceiling=account_ceiling)
        except (TradingBoundaryError,APIError,OSError) as error:
            cash_issue=str(error)
    return dict(status='available',symbol=row['symbol'],direction=row['mandate']['direction'],brokerShares=float(total),
                brokerUnrealizedUsd=float(position.unrealized_pl) if position and getattr(position,'unrealized_pl',None) is not None else None,
                pendingEquityBuyShares=float(pending_buys),pendingAssignmentShares=assignment_shares,
                maximumBlocks=row['mandate'].get('authorizedBlocks',1),brokerCashUsd=float(account.cash),brokerBuyingPowerUsd=float(account.buying_power),
                brokerOptionsBuyingPowerUsd=float(account.options_buying_power) if getattr(account,'options_buying_power',None) is not None else None,
                brokerInitialMarginUsd=float(account.initial_margin) if getattr(account,'initial_margin',None) is not None else None,
                ownedShares=sum(lot['quantity'] for lot in _lots(row)),reservedShares=reserved,availableShares=int(available),
                designatedCoreShares=designated,minimumCoreShares=minimum,coverEligibleShares=int(available),discretionarySellableShares=discretionary,
                flexibleBlockShares=flexible_shares if not cash_issue else None,flexibleBlockCashTargetUsd=float(flexible_cash+pledged) if not cash_issue else None,
                flexibleBlockIdleCashUsd=float(flexible_cash) if not cash_issue else None,flexibleBlockPledgedCashUsd=float(pledged) if not cash_issue else None,
                averageEntryPrice=float(position.avg_entry_price) if position and getattr(position,'avg_entry_price',None) else None,
                cashCollateralUsd=cash_collateral,coreCashReserveTargetUsd=float(core_target) if not cash_issue else None,cashDiagnostic=cash_issue,
                coreCashReserveDeficitUsd=max(0,commitments['reservedCapitalUsd']-float(account.cash)) if commitments else None,
                externalOrderReserveUsd=commitments.get('externalOrderReserveUsd'),externalOptionCollateralUsd=commitments.get('externalOptionCollateralUsd'),
                accountCeilingUsd=commitments.get('accountCeilingUsd'),accountCommittedUsd=commitments.get('accountCommittedUsd'),
                accountHeadroomUsd=commitments.get('accountHeadroomUsd'),
                availableCashUsd=commitments.get('availableCashUsd'),observedAt=_now().isoformat())


def _view(cursor,project,row,*,observe=True):
    from app.python_models.trading_broker_observation import paper_accounts
    a=_json(row['assignments'])
    for item in a:
        if item.get('accountId'):
            item['accountId']='…'+str(item['accountId'])[-4:]
        if handoff:=item.get('forecastHandoff'):
            handoff['forecastConfigurations']=[{k:v for k,v in configuration.items() if k in
                ('configurationId','component','timeframe','horizon','symbol','resolvedModel')}
                for configuration in handoff.get('forecastConfigurations',[])]
        item.pop('forecastInputs',None)
        item.pop('scalpObservation',None)
        if item['sleeve']=='options':
            entry=item.get('entryOrder') or {}
            basis={l['contract']:l['deliverableShares'] for l in (item.get('optionReview') or {}).get('legs',[])}
            fills=entry.get('legs') or [entry]
            if item['filledQuantity'] and all(f.get('symbol') in basis and f.get('averageFillPrice') is not None for f in fills):
                item['filledPremiumCashflowBeforeFeesUsd']=sum((1 if f['side']=='sell' else -1)*basis[f['symbol']]*
                    float(f['averageFillPrice'])*f['filledQuantity'] for f in fills)
            else:
                item['filledPremiumCashflowBeforeFeesUsd']=None
    holdings=dict(status='unavailable',symbol=row['symbol'],direction=row['mandate']['direction'],brokerShares=None,
                  ownedShares=sum(x['quantity'] for x in _lots(row)),reservedShares=sum(x['reservedShares'] for x in a),
                  availableShares=None,coverEligibleShares=None,discretionarySellableShares=None,minimumCoreShares=None,designatedCoreShares=None,
                  averageEntryPrice=None,cashCollateralUsd=None,coreCashReserveTargetUsd=None,coreCashReserveDeficitUsd=None,
                  availableCashUsd=None,observedAt=None)
    accounts=None
    if observe and paper.paper_order_enabled(project):
        try:
            observer=paper._observer()
            account=paper._account(observer.broker.api)
            accounts=paper_accounts(observer,account)
            settings=_portfolio_settings(cursor,project,str(row['deck_id']),row['trader_card_id'])
            holdings=_holdings(cursor,project,row,observer.broker.api,account=account,account_ceiling=settings.get('paperBudgetUsd'))
        except (TradingBoundaryError,APIError,OSError) as error:
            holdings['reason']=str(error)
    return {**row['mandate'],'tickerId':str(row['ticker_id']),'symbol':row['symbol'],'status':row['status'],
            'traderCardId':row['trader_card_id'],'assignments':a,'lots':_lots(row),'holdings':holdings,
            'capitalAllocations':[{k:x[k] for k in ('assignmentId','strategy','sleeve','budgetUsd','reservedCashUsd','reservedShares','status')} for x in a],
            'optionPositions':[{**x,'legs':(x.get('optionReview') or {}).get('legs',[]),
                                'expiry':(x.get('optionReview') or {}).get('expiry')} for x in a if x['sleeve']=='options'],
            'tradingPerformance':_performance(a),'paperAccounts':accounts or paper_accounts(),'paperOnly':True}


def _performance(assignments):
    episodes=[]
    for a in assignments:
        if a['status']!='closed' or not a['filledQuantity']:
            continue
        receipt=a.get('entryOrder') or {}
        closes=[r for r in a['exitOrders'] if r['filledQuantity']]
        missing=[]
        gross=None
        days=None
        released=None
        fees=None
        if a['sleeve'] in ('scalp','intraday'):
            days=a.get('investedDollarDays')
            fills=[r for r in a.get('scalpOrders',[]) if r.get('filledQuantity')]
            if fills and all(r.get('averageFillPrice') is not None for r in fills):
                gross=sum((1 if r['side']=='sell' else -1)*float(r['averageFillPrice'])*r['filledQuantity'] for r in fills)
                released=sum(float(r['averageFillPrice'])*r['filledQuantity'] for r in fills if
                             r['stage'] in ('opening-scalp','scalp-add'))
            if fills and all(r.get('commissionUsd') is not None for r in fills):
                fees=sum(float(r['commissionUsd']) for r in fills)
            else:
                missing.append('broker commissions and fees')
            if a.get('side')=='sell':
                missing.append('borrow and financing charges')
        elif a.get('stockTransfer') or a.get('deliveredQuantity') or a.get('retainedCoreHandoffQuantity') or a.get('settlements'):
            missing.append('cost basis and final cash proceeds across stock delivery or internal retention')
        elif closes and receipt.get('averageFillPrice') is not None and all(r.get('averageFillPrice') is not None for r in closes):
            side=1 if receipt['side']=='buy' else -1
            multiplier=(a.get('optionReview') or {}).get('legs',[{'deliverableShares':1}])[0]['deliverableShares']
            if len((a.get('optionReview') or {}).get('legs',[]))>1:
                def net_fill(r):
                    if not r.get('legs') or any(l.get('averageFillPrice') is None for l in r['legs']):
                        return None
                    return sum((1 if l['side']=='buy' else -1)*float(l['averageFillPrice'])*l['filledQuantity'] for l in r['legs'])
                flows=[net_fill(r) for r in [receipt,*closes]]
                gross=-sum(flows)*multiplier if all(v is not None for v in flows) else None
            else:
                gross=sum(side*(float(r['averageFillPrice'])-float(receipt['averageFillPrice']))*r['filledQuantity']*multiplier
                          for r in closes)
            amounts=[r.get('commissionUsd') for r in [receipt,*closes]]
            if all(x is not None for x in amounts):
                fees=sum(float(x) for x in amounts)
            else:
                missing.append('broker commissions and fees')
            if a.get('side')=='sell':
                missing.append('borrow and financing charges')
            if a['sleeve']=='options':
                history=a.get('reservationHistory',[])
                if len(history)>=2 and history[-1]['amountUsd']==0:
                    days=sum(x['amountUsd']*(datetime.fromisoformat(y['observedAt'])-datetime.fromisoformat(x['observedAt'])).total_seconds()/86400
                             for x,y in zip(history,history[1:]))
            elif receipt.get('filledAt') and all(r.get('filledAt') for r in closes) and not a.get('partialFillObserved'):
                opened=datetime.fromisoformat(receipt['filledAt'])
                days=sum(float(receipt['averageFillPrice'])*r['filledQuantity']*
                         (datetime.fromisoformat(r['filledAt'])-opened).total_seconds()/86400 for r in closes)
            released=(float(a.get('cashPerUnit',0))*a['filledQuantity'] if a['sleeve']=='options' else
                      float(receipt['averageFillPrice'])*sum(r['filledQuantity'] for r in closes))
        if gross is None:
            missing.append('complete attributed broker cash flows')
        if not days:
            missing.append('nonzero dated attributable capital occupation')
        net=gross-fees if gross is not None and fees is not None and not any('financ' in item for item in missing) else None
        episodes.append(dict(assignmentId=a['assignmentId'],strategy=a['strategy'],grossPnlBeforeFeesUsd=gross,
                             netProfitUsd=net,feesUsd=fees,investedDollarDays=days,releasedPrincipalUsd=released,
                             missing=missing))
    observed=[r['grossPnlBeforeFeesUsd'] for r in episodes if r['grossPnlBeforeFeesUsd'] is not None]
    complete=bool(episodes) and all(not r['missing'] for r in episodes)
    net=[r['netProfitUsd'] for r in episodes if r['netProfitUsd'] is not None]
    days=sum(r['investedDollarDays'] or 0 for r in episodes)
    wins=sum(max(0,x) for x in net)
    losses=sum(max(0,-x) for x in net)
    return dict(status='complete' if complete else 'unavailable',closedAssignments=len(episodes),episodes=episodes,
                grossPnlBeforeFeesUsd=sum(observed) if observed and len(observed)==len(episodes) else None,
                attributedGrossPnlBeforeFeesUsd=sum(observed) if observed else None,
                grossWinningProfit=wins if complete else None,grossLosses=losses if complete else None,
                netProfit=sum(net) if complete else None,investedDollarDays=days if episodes and all(
                    r['investedDollarDays'] is not None for r in episodes) else None,
                lossAdjustedEfficiency=(wins-2*losses)/days if complete and days>0 else None,
                reason=None if complete else 'No closed assignments.' if not episodes else 'See missing broker observations for each episode.',
                priceBasis='Executed fill prices include the realized spread and slippage. Independent arrival-price attribution is unavailable.')


def ticker_status(project,deck,card,symbol):
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        require_evidence_card(cur,project,deck,card,READ)
        row=_row(cur,project,deck,symbol)
        if not row:
            raise TradingBoundaryError('ticker_not_registered')
        return _view(cur,project,row)


def ticker_holdings(project,deck,card,symbol):
    """Observe actual holdings for the existing Options page even before a ticker mandate exists."""
    from app.python_models.forecast_components import current_forecast_grants
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        require_evidence_card(cur,project,deck,card,(READ,'trading.options_get_chain','trading.read_execution',*current_forecast_grants()))
        paper._scope(project,deck,card)
        row=_row(cur,project,deck,symbol) or dict(symbol=_symbol(symbol),mandate={'direction':None},assignments=[],status='unregistered')
        return _holdings(cur,project,row,paper._observer().broker.api)


def list_tickers(project,deck,card):
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        role=require_evidence_card(cur,project,deck,card,READ)['runtime_profile']
        cur.execute("""SELECT ticker_id::text AS "tickerId",symbol,status,trader_card_id AS "traderCardId",
            (SELECT jsonb_agg(jsonb_build_object('assignmentId',a->'assignmentId','strategy',a->'strategy',
                'status',a->'status','budgetUsd',a->'budgetUsd','nextOpen',a->'nextOpen','lastDecision',a->'lastDecision',
                'error',a->'error','filledQuantity',a->'filledQuantity','openQuantity',a->'openQuantity',
                'entryStatus',a#>'{entryOrder,status}','botName',a#>'{backtestWork,botName}'))
             FROM jsonb_array_elements(assignments) a WHERE a->>'automaticEntry'='true'
                AND a->>'status' NOT IN ('withdrawn','closed','no_fill')) AS "marketOrders",
            mandate->>'direction' AS direction,mandate->'pipeline'->>'status' AS "qualificationStatus",
            (SELECT jsonb_agg(jsonb_build_object('assignmentId',a->'assignmentId','strategy',a->'strategy',
                'budgetUsd',a->'budgetUsd','status',a->'status','nextOpen',a->'nextOpen',
                'lastDecision',a->'lastDecision','error',a->'error','backtestWork',a->'backtestWork'))
             FROM jsonb_array_elements(assignments) a WHERE a->>'oneShare'='true'
                AND a->>'status' NOT IN ('withdrawn','closed','no_fill')) AS "oneShare",
            jsonb_array_length(assignments) AS "assignmentCount",updated_at AS "updatedAt"
            FROM ag_catalog.trading_ticker_mandates WHERE project_id=%s AND deck_id=%s ORDER BY symbol""",(project,deck))
        result=dict(tickers=_json(cur.fetchall()))
        if role=='trading':
            policy=_portfolio_settings(cur,project,deck,card)
            result['maxPlanLossPercent']=policy.get('maxPlanLossPercent')
        return result


def _register(cur,project,deck,card,role,source,symbol,thesis,evidence,direction):
    trader=_trader(cur,project,deck)
    ticker_id=_id(project,deck,symbol)
    mandate=dict(thesis=thesis.strip(),evidence=evidence,direction=direction,defaultMaximumBlocks=1,submittedBy=card,sourceExecution=source,
                 pipeline=dict(status='awaiting_quant',qualificationRunIds=[]))
    items=[]
    if direction=='long':
        starter=_assignment(ticker_id,'initializer','core',None,None,{'kind':'ticker_exit'})
        if role=='quant-analyst':
            starter.update(status='awaiting_budget',qualifiedBy=card,qualificationSource=source,
                           riskAdmission={'status':'unavailable','reason':'trading_explicit_assignment_budget_required'})
        items.append(starter)
    cur.execute('''INSERT INTO ag_catalog.trading_ticker_mandates
        (ticker_id,project_id,deck_id,trader_card_id,symbol,mandate,assignments,status)
        VALUES (%s,%s,%s,%s,%s,%s,%s,'monitoring') RETURNING *''',
        (ticker_id,project,deck,trader,symbol,Jsonb(mandate),Jsonb(items)))
    return cur.fetchone()


def add_ticker(project,deck,card,execution,symbol,thesis,evidence,direction):
    symbol=_symbol(symbol)
    if direction not in {'long','short','bearish_only'} or not isinstance(thesis,str) or not 0<len(thesis.strip())<=8000:
        raise TradingBoundaryError('ticker_invalid_investment_mandate')
    if not isinstance(evidence,list) or not 1<=len(evidence)<=64 or any(not x or not isinstance(x,(dict,str)) for x in evidence):
        raise TradingBoundaryError('ticker_supporting_evidence_required')
    with connect_postgres(autocommit=False) as db,db.cursor(row_factory=dict_row) as cur:
        authority=require_evidence_card(cur,project,deck,card,ADD)
        source=_execution_reference(execution,authority['runtime_profile'])
        _lock(cur,project)
        row=_row(cur,project,deck,symbol)
        if not row:
            row=_register(cur,project,deck,card,authority['runtime_profile'],source,symbol,thesis,evidence,direction)
            if direction=='long' and _automatic_policy(cur,project,deck,row['trader_card_id']):
                _trade_authority(cur,project,deck,row['trader_card_id'])
                api=paper._observer().broker.api
                account=paper._account(api)
                starter=row['assignments'][0]
                if paper._position_quantities(api).get(symbol) or any(symbol in paper._symbols(o) for o in paper._recent(api,'open')):
                    starter.update(status='withdrawn',lastDecision='already_held_or_pending')
                    row['mandate']['pipeline']['status']='already_held_or_pending'
                else:
                    _queue_market(starter,row,account,api.get_clock(),source)
                _save(cur,row)
        elif (row['mandate']['direction'],row['mandate']['thesis'],row['mandate']['evidence'])!=(direction,thesis.strip(),evidence):
            raise TradingBoundaryError('ticker_existing_mandate_conflict')
        return _view(cur,project,row,observe=False)


def equity_quote(symbol,stale_seconds):
    """Use the last valid provider observation for swing/core sizing.

    Swing assignments decide from completed daily bars and may prepare while
    the exchange is closed; options research uses its own forecast horizon. The
    sub-minute quote-age preflight is a real-time scalp/hybrid requirement
    (paper_scalp._observation retains it), not a condition for this reference
    price. A crossed or implausibly wide quote is not used as a reference even
    when its age is acceptable.
    """
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef,get_market_snapshot

    q=get_market_snapshot(AlpacaInstrumentRef(symbol))
    if q.status!='available':
        raise TradingBoundaryError('ticker_executable_equity_quote_unavailable')
    bid,ask=q.latestQuoteBid,q.latestQuoteAsk
    if bid and ask and 0<bid<=ask and q.quoteObservedAt:
        midpoint=(bid+ask)/2
        if midpoint>0 and (ask-bid)/midpoint<=.05:
            return _amount(bid),_amount(ask)
    if q.latestTradePrice and q.latestTradePrice>0 and q.observedAt:
        price=_amount(q.latestTradePrice)
        return price,price
    raise TradingBoundaryError('ticker_executable_equity_quote_unavailable')


def _automatic_policy(cursor, project, deck, trader):
    if not paper.paper_order_enabled(project):
        return False
    policy=_portfolio_settings(cursor,project,deck,trader)
    return (policy.get('strategyParameters') or {}).get('automaticPaperEntries') is True


def _queue_market(a,row,account,clock,source,*,basket=None):
    a.update(automaticEntry=True,accountId=str(account.id),side='buy',quantity=0 if basket else 1,
             status='waiting_for_entry',executionAuthority=dict(runtime='lumibot',profile='trading',
             cardId=row['trader_card_id']),orderInstruction=source,riskAdmission={'status':'waiting'})
    if basket:
        a['cashBasket']=basket
    if not clock.is_open:
        a.update(lastDecision='exchange_closed',nextOpen=clock.next_open.isoformat())
    row['mandate']['pipeline']['status']='waiting_for_entry'


def _queue_cash_basket(cur,project,deck,card,source,symbol,basket):
    """Bind one explicit Quant allocation to the selected Works. Funding follows broker settlement."""
    pairs={_symbol(v['symbol']):v['strategy'] for v in basket}
    if not pairs or len(pairs)!=len(basket) or _symbol(symbol) not in pairs:
        raise TradingBoundaryError('ticker_exact_basket_required')
    trader=_trader(cur,project,deck)
    _trade_authority(cur,project,deck,trader)
    require_evidence_card(cur,project,deck,card,ADD)
    if not _automatic_policy(cur,project,deck,trader):
        raise TradingBoundaryError('ticker_automatic_paper_not_enabled')
    adopt={_symbol(v['symbol']):v['adoptQuantity'] for v in basket if 'adoptQuantity' in v}
    batch=_id(project,deck,card,sorted(pairs.items()),sorted(adopt.items()))
    prior=[(s,a) for s,a in _mandates(cur,project) if (a.get('cashBasket') or {}).get('id')==batch]
    if prior:
        if {s for s,a in prior}!=set(pairs):
            raise TradingBoundaryError('ticker_existing_basket_incomplete')
        return dict(paperOnly=True,symbols=sorted(pairs),alreadyQueued=True)
    api=paper._observer().broker.api
    account=paper._account(api)
    clock=api.get_clock()
    exits={}
    for o in paper._recent(api,'open'):
        if (o.symbol not in pairs or paper._enum(o.side)!='sell' or not o.client_order_id.startswith('liq-exit-')
                or o.symbol in exits):
            raise TradingBoundaryError('ticker_conflicting_working_order')
        exits[o.symbol]=o.client_order_id
    held={}
    for p in api.get_all_positions():
        if p.symbol in adopt and p.symbol not in exits and paper._enum(p.asset_class)=='us_equity':
            if (type(adopt[p.symbol])!=int or adopt[p.symbol]<=0 or Decimal(p.qty)!=adopt[p.symbol]
                    or Decimal(p.qty_available or 0)!=adopt[p.symbol]):
                raise TradingBoundaryError('ticker_existing_holding_changed')
            held[p.symbol]=p
        elif p.symbol not in exits or Decimal(p.qty)<=0:
            raise TradingBoundaryError('ticker_existing_unassigned_exposure')
    if set(held)!=set(adopt):
        raise TradingBoundaryError('ticker_exact_existing_shares_required')
    allocation=dict(id=batch,symbols=sorted(pairs),sales=exits)
    for ticker,strategy in pairs.items():
        row=_row(cur,project,deck,ticker)
        if row and (row['status']!='closed' or row['trader_card_id']!=trader
                or row['mandate']['direction']!='long' or any(
                    a['status']!='withdrawn' or a.get('entryOrder') or a.get('prepared') or a.get('filledQuantity')
                    or a.get('cashBasket') for a in row['assignments'])):
            raise TradingBoundaryError('ticker_existing_mandate_conflict')
        evidence=_selected_winner(cur,project,deck,card,ticker,strategy)
        work=evidence['backtestWork']
        thesis=f"{work['botName']} · swing allocation by realized profit"
        if not row:
            row=_register(cur,project,deck,card,'quant-analyst',source,ticker,thesis,[work],'long')
            row['assignments']=[]
        else:
            row['status']='monitoring'
            row['mandate']=dict(thesis=thesis,evidence=[work],direction='long',defaultMaximumBlocks=1,
                submittedBy=card,sourceExecution=source,previousMandate=row['mandate'],pipeline={})
        study=evidence['optimizationSource']['studyId']
        a=_assignment(row['ticker_id'],strategy,'swing',study,None,{'kind':'native_exit'})
        evidence.pop('oneShare')
        a.update(**evidence,qualifiedBy=card,qualificationSource=source)
        _queue_market(a,row,account,clock,source,basket=allocation)
        if ticker in held:
            p=held[ticker]
            qty=adopt[ticker]
            a.update(status='open',quantity=qty,openQuantity=qty,budgetUsd=float(_position_capital(p)),
                     lastDecision='existing_position_managed',
                     stockTransfer=dict(kind='existing_paper_position',quantity=qty,
                         price=str(p.avg_entry_price),observedAt=_now().isoformat()))
            row['mandate']['pipeline']['status']='open'
        row['assignments'].append(a)
        row['mandate']['pipeline']['qualificationRunIds']=[study]
        _save(cur,row)
    return dict(paperOnly=True,symbols=sorted(pairs),status='waiting_for_entry',afterSales=sorted(exits),
                managedShares=adopt,nextOpen=None if clock.is_open else clock.next_open.isoformat())


def _prepare_market(cur,project,deck,row,a,api,closing):
    symbol=row['symbol']
    account=paper._account(api)
    if a.get('accountId')!=str(account.id) or not _automatic_policy(cur,project,deck,row['trader_card_id']):
        raise TradingBoundaryError('ticker_paper_account_or_instruction_changed')
    working=paper._recent(api,'open')
    holdings=api.get_all_positions()
    held=next((p for p in holdings if p.symbol==symbol),None)
    asset=api.get_asset(symbol)
    if not asset.tradable or paper._enum(asset.asset_class)!='us_equity':
        raise TradingBoundaryError('paper_order_requires_tradable_equity')
    notional=None
    basket=a.get('cashBasket')
    if closing:
        qty=a['openQuantity']
        if (not held or Decimal(held.qty_available or 0)<_amount(qty) or qty<=0
                or any(symbol in paper._symbols(o) for o in working)):
            raise TradingBoundaryError('paper_order_position_quantity_unavailable')
        if any(paper._enum(p.asset_class)=='us_option' and Decimal(p.qty)<0
               and api.get_option_contract(p.symbol).underlying_symbol==symbol for p in holdings):
            raise TradingBoundaryError('ticker_stock_exit_would_break_option_coverage')
    else:
        if basket:
            for sold,key in basket['sales'].items():
                receipt=paper._lookup(api,key)
                if (not receipt or receipt.symbol!=sold or paper._enum(receipt.side)!='sell'
                        or paper._enum(receipt.status)!='filled'):
                    raise TradingBoundaryError('ticker_waiting_for_prior_sale')
        if held or any(symbol in paper._symbols(o) for o in working):
            raise TradingBoundaryError('ticker_existing_or_pending_initial_share')
        settings=_portfolio_settings(cur,project,deck,row['trader_card_id'])
        free=available_paper_cash(cur,api,project=project,exclude_assignment=a['assignmentId'],account=account,
                                  working=working,account_ceiling=paper_account_limit(settings))
        if basket:
            if not asset.fractionable or working:
                raise TradingBoundaryError('ticker_waiting_for_cash_or_fractionable_stock')
            remaining=[x for _,x in _mandates(cur,project) if (x.get('cashBasket') or {}).get('id')==basket['id']
                       and not x.get('entryOrder') and not x.get('stockTransfer')]
            if not remaining or any(x.get('prepared') and x['assignmentId']!=a['assignmentId'] for x in remaining):
                raise TradingBoundaryError('ticker_waiting_for_prior_order')
            # Reprice only unfunded entries and use no anticipated sale proceeds.
            _,ask=equity_quote(symbol,settings['staleDataSeconds'])
            weights={x['assignmentId']:_amount(x['backtestWork']['realizedUsd']).sqrt()
                     for x in remaining if not x.get('previousAssignmentId')}
            if a.get('previousAssignmentId'):
                target=min(free,_amount(a['reentryBudgetUsd']))
            else:
                target=free*weights[a['assignmentId']]/sum(weights.values())
            notional=max(ask*Decimal('1.02'),target).quantize(Decimal('.01'),rounding='ROUND_DOWN')
            if notional>free:
                if ask>free:
                    raise TradingBoundaryError('ticker_one_share_cash_unavailable')
                notional=free.quantize(Decimal('.01'),rounding='ROUND_DOWN')
            if notional<1:
                raise TradingBoundaryError('ticker_authorized_capital_insufficient')
            qty=0
            cost=notional
        else:
            qty=1
            _,cost=equity_quote(symbol,settings['staleDataSeconds'])
            if cost>free:
                raise TradingBoundaryError('ticker_authorized_capital_insufficient')
        a.update(budgetUsd=float(cost),reservedCashUsd=float(cost),cashPerUnit=float(cost),
                 riskAdmission=dict(status='admitted',basis='paper_cash',plannedStressLossUsd=float(cost)))
    stage='exit' if closing else 'entry'
    suffix='exit'+str(len(a['exitOrders'])) if closing else 'entry'
    ticket=dict(symbol=symbol,quantity=qty,side='sell' if closing else 'buy',limit=None,duration='day',
                legs=[],orderType='market',notional=str(notional) if notional is not None else None)
    a.update(status='closing' if closing else 'working',prepared=dict(stage=stage,clientOrderId=_intent_key(a,suffix),
             review=None,ticket=ticket,preparedAt=_now().isoformat()))


def _selected_winner(cursor, project, deck, card, symbol, strategy):
    """Pin the selected Work to its own daily study, never to a similarly named optimization."""
    from app.python_models.quant_work_view import _selections, ranked
    from app.python_models.quant_works import ORIGIN
    from app.python_models.quant_pine import ENGINE
    from app.python_models.workbench_bots import BotSettings

    selected = _selections(cursor, project, deck)
    categories = ['original','composed','composed_count'] if str(strategy).startswith('custom_') else ['original']
    cursor.execute("""SELECT record_id::text AS id, details->'result' AS result,
        details->'subjectRef' AS ticker, details->'botRef' AS bot
        FROM ag_catalog.agent_records WHERE project_id=%s AND deck_id=%s AND card_id=%s
          AND record_kind='subject_work' AND details->>'origin'=%s
          AND details#>>'{result,ticker}'=%s AND details#>>'{result,category}'=ANY(%s)
          AND details#>>'{result,status}'='completed' AND details#>>'{result,timeframe}'='1Day'""",
        (project, deck, card, ORIGIN, symbol, categories))
    works = cursor.fetchall()
    picks = [w for w in works if w['result']['bot']==strategy and
             selected.get((w['ticker']['entityId'],w['bot']['entityId']))==w['id']]
    if len(picks)!=1:
        raise TradingBoundaryError('ticker_exact_selected_work_required')
    pick = picks[0]
    r = pick['result']
    cohort = [dict(w['result'], workId=w['id']) for w in works
              if w['ticker']==pick['ticker'] and w['result']['comparable']==r['comparable']]
    leaders = ranked(cohort, by_bot=False, metric='realized', top='winner')['groups']
    if not leaders or leaders[0]['works'][0]['workId']!=pick['id']:
        raise TradingBoundaryError('ticker_selected_work_is_not_realized_winner')
    cursor.execute("""SELECT data_provenance->'strategy' terms, e->'genome'->'strategy' native,
        e->>'realized' realized, finished_at FROM ag_catalog.trading_lifecycle_runs
        CROSS JOIN LATERAL jsonb_array_elements(lifecycle_events) e
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND lifecycle_run_id=%s
        AND mode='workbench' AND status='completed' AND finished_at<=now()
        AND data_provenance#>>'{definition,ticker}'=%s AND data_provenance#>>'{definition,periodMode}'='bot_only'
        AND data_provenance#>>'{definition,timeframe}'='1Day'
        AND data_provenance#>>'{definition,first}'=%s AND data_provenance#>>'{definition,last}'=%s
        AND data_provenance->>'marketFeed'=%s AND data_provenance->>'executionEngine'=%s
        AND e->>'id'=%s AND e->>'status'='completed' AND e->>'phase'=%s
        AND e#>>'{genome,category}'=ANY(%s) AND e#>>'{genome,strategy,bot}'=%s""",
        (project, deck, card, r['study'], symbol, r['first'], r['last'], r['feed'], ENGINE, r['solution'], r['phase'], categories, strategy))
    rows = cursor.fetchall()
    if len(rows)!=1:
        raise TradingBoundaryError('ticker_exact_daily_receipt_required')
    saved = rows[0]
    terms, native = saved['terms'], saved['native']
    if (r['feed'] not in ('sip','iex') or r['engine']!=ENGINE or native['engine'] not in (strategy,'custom_indicator')
            or native['engine']!=r['rule'] or terms.get('side')!='long' or terms.get('slippagePerShare')!=0
            or terms.get('feeBps') is None or not saved['realized'] or float(saved['realized'])!=r['metrics']['realized']):
        raise TradingBoundaryError('ticker_exact_daily_receipt_required')
    config = BotSettings.model_validate(native['settings']).model_dump(mode='json')
    source = dict(studyId=r['study'], solutionId=r['solution'], engine=native['engine'],
                  effectiveSettings=config, baseAllocationPercent=native.get('allocation'),
                  publishedAt=saved['finished_at'].isoformat())
    work = dict(workId=pick['id'], tickerEntity=pick['ticker'], botEntity=pick['bot'], botName=r['botName'],
                first=r['first'], last=r['last'], realizedUsd=r['metrics']['realized'], endingPnlUsd=r['metrics']['pnl'],
                basis='original_backtest', independentlyValidated=False)
    return dict(optimizationSource=source, backtestWork=work, oneShare=True, projectId=project, deckId=deck,
                marketFeed=r['feed'], executionEngine=ENGINE,
                costs=dict(feeBpsPerSide=float(_amount(terms['feeBps'])), slippagePerSharePerSide=0))


def _single_share_validation(cursor, project, deck, card, symbol, strategy, study_id, solution_id):
    """Bind one published forecast-free holdout, without re-ranking it on later bars."""
    from app.python_models.trading_forward_scenarios import validated_native_solution
    from app.python_models.indicator_bot_rules import archived_daily_strategy
    from app.python_models.quant_pine import ENGINE
    now = _now()
    if not isinstance(solution_id, str) or not solution_id or len(solution_id) > 128:
        raise TradingBoundaryError('ticker_exact_solution_required')
    source = validated_native_solution(cursor, project, deck, card, symbol, strategy, study_id, solution_id, now)
    cursor.execute("""SELECT data_provenance->'definition' definition,
        data_provenance #>> '{search,generations,-1,train_end}' train_end,
        data_provenance->>'marketFeed' feed, data_provenance->>'executionEngine' engine,
        data_provenance->'strategy' terms, e->'metrics'->>'pnl' net,
        e->'metrics'->>'gross_losses' losses, e->'metrics'->>'drawdown' drawdown,
        e->'clock'->>'start' first_bar, jsonb_array_length(e->'positions') closed
        FROM ag_catalog.trading_lifecycle_runs r CROSS JOIN LATERAL jsonb_array_elements(r.lifecycle_events) e
        WHERE r.project_id=%s AND r.deck_id=%s AND r.card_id=%s AND r.lifecycle_run_id=%s
        AND r.status='completed' AND e->>'id'=%s AND e->>'phase'='validation' AND e->>'status'='completed'""",
        (project, deck, card, source['studyId'], solution_id))
    rows = cursor.fetchall()
    if len(rows) != 1:
        raise TradingBoundaryError('ticker_ambiguous_validation')
    saved = rows[0]
    definition, terms = saved['definition'], saved['terms']
    holdout = (definition.get('evolution') or {}).get('validationStart')
    try:
        starts = datetime.fromisoformat(saved['first_bar']).astimezone(NY).date().isoformat()
        ends = datetime.fromisoformat(source['validationThrough']).astimezone(NY).date().isoformat()
        net = float(saved['net'])
        if (definition['ticker'] != symbol or definition['periodMode'] != 'bot_only'
                or definition['timeframe'] != '1Day' or saved['engine'] != ENGINE
                or saved['feed'] not in ('sip', 'iex') or not holdout or not saved['train_end']
                or saved['train_end'] >= holdout or starts != holdout or ends != definition['last']
                or source['historicalLossAdjustedEfficiency'] <= 0 or not isfinite(net) or net <= 0
                or not saved['closed'] or terms.get('slippagePerShare') != 0
                or terms.get('side') != 'long' or terms.get('feeBps') is None
                or archived_daily_strategy(strategy, source['effectiveSettings'].get('strategy'))):
            raise ValueError()
        fee = float(_amount(terms['feeBps']))
    except (KeyError, TypeError, ValueError) as exc:
        raise TradingBoundaryError('ticker_completed_profitable_native_holdout_required') from exc
    return dict(optimizationSource=source, oneShare=True, projectId=project, deckId=deck, marketFeed=saved['feed'], executionEngine=saved['engine'],
                validation=dict(first=starts, last=ends, trainedThrough=saved['train_end'], profitUsd=net,
                                closedTrades=saved['closed'], grossLossesUsd=float(saved['losses']), drawdown=float(saved['drawdown'])),
                costs=dict(feeBpsPerSide=fee, slippagePerSharePerSide=0))


def _select_one_share(cursor, project, deck, card, source, row, strategy, study_id, solution_id, budget, exit_plan, winner=None):
    """Quant may select. Only the saved Trader can release this exact assignment."""
    if (row['status'] != 'monitoring' or row['mandate']['direction'] != 'long'
            or not strategy or strategy in ('initializer', 'count_intraday', 'managed_scalp', 'frogtrader')
            or exit_plan != {'kind': 'native_exit'} or _amount(budget) <= 0):
        raise TradingBoundaryError('ticker_native_one_share_terms_required')
    evidence = winner or _single_share_validation(cursor, project, deck, card, row['symbol'], strategy, study_id, solution_id)
    identity = f"{study_id}/{solution_id}"
    item = _assignment(row['ticker_id'], strategy, 'swing', identity, float(_amount(budget)), exit_plan)
    prior = next((a for a in row['assignments'] if a['assignmentId'] == item['assignmentId']), None)
    if prior:
        if prior['budgetUsd'] != item['budgetUsd'] or prior.get('qualifiedBy') != card:
            raise TradingBoundaryError('ticker_assignment_already_bound')
        return prior
    replace = [a for a in row['assignments'] if a['status'] not in TERMINAL]
    def replaceable(a):
        starter = a['strategy']=='initializer' and a['status'] in ('awaiting_qualification','awaiting_budget')
        proposal = (winner and a.get('oneShare') and a.get('qualifiedBy')==card and a['status']=='awaiting_trader')
        return (starter or proposal) and not any(a.get(k) for k in (
            'traderApproval','prepared','entryOrder','filledQuantity','openQuantity','reservedShares','reservedCashUsd'))
    if any(not replaceable(a) for a in replace):
        raise TradingBoundaryError('ticker_initial_share_already_assigned')
    for a in replace:
        a.update(status='withdrawn', lastDecision='superseded_by_native_assignment')
    item.update(**evidence, status='awaiting_trader', qualifiedBy=card, qualificationSource=source,
                quantity=1, side='buy', qualificationRunId=study_id)
    row['assignments'].append(item)
    pipeline = row['mandate']['pipeline']
    if study_id not in pipeline['qualificationRunIds']:
        pipeline['qualificationRunIds'].append(study_id)
    pipeline['status'] = 'awaiting_trader'
    return item


def _authorize_one_share(cursor, project, deck, row, item, actor, account, budget):
    if item.get('traderApproval'):
        if budget is not None and _amount(budget) != _amount(item['budgetUsd']):
            raise TradingBoundaryError('ticker_assignment_already_bound')
        return
    if (item['status'] != 'awaiting_trader' or actor.get('runtime') != 'hermes' or actor.get('profile') != 'trading'
            or not budget or _amount(budget) != _amount(item['budgetUsd'])):
        raise TradingBoundaryError('ticker_trader_must_confirm_exact_budget')
    policy = _portfolio_settings(cursor, project, deck, row['trader_card_id'])
    if _amount(budget) > paper_account_limit(policy):
        raise TradingBoundaryError('ticker_assignment_budget_exceeds_account_ceiling')
    permitted = assignment_loss_budget(policy, budget)
    item.update(status='waiting_for_entry', accountId=str(account.id),
                traderApproval=dict(cardId=row['trader_card_id'], assignmentId=item['assignmentId'],
                                    quantity=1, budgetUsd=item['budgetUsd'], source=actor, at=_now().isoformat()),
                riskAdmission=dict(status='waiting', permittedLossUsd=float(permitted)))
    row['mandate']['pipeline']['status'] = 'waiting_for_entry'


def _qualification(cursor,project,deck,quant,symbol,run_id,strategy):
    if not run_id:
        raise TradingBoundaryError('ticker_retained_quant_qualification_required')
    try:
        identifier=UUID(str(run_id))
    except ValueError as error:
        raise TradingBoundaryError('ticker_qualification_id_invalid') from error
    cursor.execute('''SELECT r.* FROM ag_catalog.trading_lifecycle_runs r
        JOIN ag_catalog.agent_card_revisions c ON c.revision_id=r.card_revision_id
        WHERE r.project_id=%s AND r.deck_id=%s AND r.card_id=%s AND r.lifecycle_run_id=%s
          AND r.status='completed' AND c.runtime_profile='quant-analyst' AND r.symbols ? %s''',
        (project,deck,quant,identifier,symbol))
    row=cursor.fetchone()
    if not row:
        raise TradingBoundaryError('ticker_qualification_scope_mismatch')
    if strategy in ('managed_scalp','count_intraday'):
        from app.python_models.trading_workbench_runs import qualified_forecast_handoff
        if row['mode']!='workbench':
            raise TradingBoundaryError('ticker_opening_qualification_required')
        plan=(row['data_provenance'].get('setup') or {}).get('tradeQualification') or {}
        handoff=qualified_forecast_handoff(cursor,project,deck,quant,str(identifier),symbol,plan.get('side'),
                                          opportunity=plan.get('opportunity'))
        return dict(qualificationRunId=str(identifier),side=plan['side'],forecastHandoff=handoff)
    result=(row.get('snapshot') or {}).get('result') or {}
    forward=result.get('syntheticForward') or {}
    historical=result.get('historicalPerformance') or {}
    if (row['mode']!='local_backtest' or result.get('bot')!=strategy or result.get('symbols')!=[symbol]
            or result.get('brokerOrdersSubmitted') is not False or not result.get('fills')
            or forward.get('status')!='complete' or not forward.get('completedPaths')
            or not forward.get('paths') or forward.get('lossAdjustedEfficiency') is None):
        raise TradingBoundaryError('ticker_native_historical_and_synthetic_forward_required')
    if any(type(v) not in (int,float) or not isfinite(v) or v<=0 for v in
           (historical.get('lossAdjustedEfficiency'),forward['lossAdjustedEfficiency'])):
        raise TradingBoundaryError('ticker_positive_historical_and_synthetic_efficiency_required')
    optimization=forward.get('optimizationSource')
    return dict(qualificationRunId=str(identifier),forecastId=forward.get('forecastId'),
                historicalBacktestId=forward.get('historicalBacktestId'),metrics=result.get('metrics',{}),
                historicalFills=len(result['fills']),costs=result.get('costs') or {},expectedNetProfit=forward.get('expectedNetProfit'),
                expectedLossUsd=forward.get('expectedLossUsd'),expectedCapitalUsd=forward.get('expectedCapitalUsd'),
                lossAdjustedEfficiency=forward['lossAdjustedEfficiency'],completedPaths=forward['completedPaths'],
                **({'optimizationSource':optimization} if optimization else {}))


def _qualify(cursor,project,deck,card,source,row,strategy,run_id,budget,exit_plan,snapshot,maximum_blocks=None):
    if row['status']!='monitoring' or not isinstance(strategy,str):
        raise TradingBoundaryError('ticker_active_mandate_and_strategy_required')
    direction=row['mandate']['direction']
    if strategy=='initializer':
        if direction!='long':
            raise TradingBoundaryError('ticker_equity_direction_not_permitted')
        a=next(x for x in row['assignments'] if x['strategy']=='initializer')
        if budget is not None:
            assigned=_amount(budget)
            if not assigned or not isinstance(exit_plan,dict) or not exit_plan:
                raise TradingBoundaryError('ticker_budget_and_exit_plan_required')
            if (a.get('entryOrder') or a.get('prepared')) and (float(assigned)!=a['budgetUsd'] or a['exitPlan']!=exit_plan):
                raise TradingBoundaryError('ticker_assignment_already_bound')
            if not a.get('entryOrder') and not a.get('prepared'):
                a.update(budgetUsd=float(assigned),exitPlan=dict(exit_plan),status='qualified',qualifiedBy=card,qualificationSource=source,
                         riskBudgetSource='quant_assignment')
        elif not a.get('budgetUsd'):
            a.update(status='awaiting_budget',qualifiedBy=card,qualificationSource=source,
                     riskAdmission={'status':'unavailable','reason':'trading_explicit_assignment_budget_required'})
        return a
    capital=_amount(budget)
    if capital<=0 or not isinstance(exit_plan,(str,dict)) or not exit_plan:
        raise TradingBoundaryError('ticker_budget_and_exit_plan_required')
    plan={'kind':'ticker_exit','instruction':exit_plan} if isinstance(exit_plan,str) else dict(exit_plan)
    if 'exitAt' in plan:
        try:
            if datetime.fromisoformat(plan['exitAt']).tzinfo is None:
                raise ValueError()
        except (TypeError,ValueError) as error:
            raise TradingBoundaryError('ticker_timed_exit_timezone_required') from error
    option=strategy in options.OPTIONS
    sleeve='options' if option else 'scalp' if strategy=='managed_scalp' else 'intraday' if strategy=='count_intraday' else 'swing'
    if maximum_blocks is not None and (sleeve!='swing' and strategy!='cash_secured_put' or type(maximum_blocks) is not int or not 1<=maximum_blocks<=10000):
        raise TradingBoundaryError('ticker_invalid_qualified_swing_blocks')
    if direction=='bearish_only' and strategy not in options.BEARISH or direction=='short' and sleeve=='swing':
        raise TradingBoundaryError('ticker_equity_direction_not_permitted')
    if option:
        if strategy=='long_call':
            if not isinstance(snapshot,dict) or not snapshot.get('forecastId'):
                raise TradingBoundaryError('ticker_long_call_requires_scoped_bullish_forecast')
            try:
                forecast_id=UUID(str(snapshot['forecastId']))
            except ValueError as error:
                raise TradingBoundaryError('ticker_long_call_requires_scoped_bullish_forecast') from error
            cursor.execute("""SELECT payload FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s AND card_id=%s
                AND forecast_id=%s AND payload->>'symbol'=%s AND payload->>'status'='complete'
                AND payload->>'evidenceMode'='issued' AND payload#>>'{normalized,direction}'='BUY'""",
                (project,deck,card,forecast_id,row['symbol']))
            receipt=cursor.fetchone()
            forecast=receipt['payload'] if receipt else {}
            targets=forecast.get('targetAvailability') or []
            if not targets or not datetime.fromisoformat(forecast['issuedAt'])<=_now()<datetime.fromisoformat(targets[-1]):
                raise TradingBoundaryError('ticker_long_call_current_bullish_evidence_unavailable')
            confidence,confidence_basis=_bullish_confidence(forecast)
            minimum=_portfolio_settings(cursor,project,deck,row['trader_card_id']).get('minimumConfidencePercent',0)/100
            if confidence is None or confidence<=.5 or confidence<minimum:
                raise TradingBoundaryError('ticker_long_call_native_bullish_confidence_insufficient')
        holdings=_holdings(cursor,project,row,paper._observer().broker.api)
        if maximum_blocks is not None:
            holdings['maximumBlocks']=maximum_blocks
        review=options.qualified_legs(project,deck,card,row['symbol'],strategy,snapshot,holdings)
        options.option_terms(strategy,review['legs'],direction=direction)
        identity=json.dumps([review['expiry'],[(x['contract'],x['side']) for x in review['legs']],run_id],separators=(',',':'))
        evidence=dict(qualificationRunId=run_id,optionReview=review)
        if strategy=='long_call':
            evidence.update(bullishForecastId=snapshot['forecastId'],bullishEvidenceExpiresAt=targets[-1],
                            bullishConfidence=confidence,confidenceBasis=confidence_basis,requiredConfidence=minimum)
    else:
        evidence=_qualification(cursor,project,deck,card,row['symbol'],run_id,strategy)
        if sleeve=='swing':
            from app.python_models.trading_forward_scenarios import validated_native_solution
            optimized=evidence.get('optimizationSource') or {}
            if not all(optimized.get(k) for k in ('studyId','solutionId','effectiveSettings','validationThrough','publishedAt')):
                raise TradingBoundaryError('ticker_awaiting_native_optimization')
            cursor.execute("""SELECT payload->>'issuedAt' AS issued FROM ag_catalog.trading_forecasts
                    WHERE forecast_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s""",
                    (evidence['forecastId'],project,deck,card))
            forecast=cursor.fetchone()
            try:
                issued=datetime.fromisoformat((forecast or {})['issued'])
                if any(datetime.fromisoformat(optimized[k])>issued for k in ('validationThrough','publishedAt')):
                    raise ValueError()
            except (ValueError,TypeError,KeyError) as error:
                raise TradingBoundaryError('ticker_optimization_not_available_at_forecast_issue') from error
            verified=validated_native_solution(cursor,project,deck,card,row['symbol'],strategy,
                    optimized['studyId'],optimized['solutionId'],issued)
            if verified!=optimized:
                raise TradingBoundaryError('ticker_optimization_receipt_mismatch')
        identity=run_id
        if sleeve in ('scalp','intraday'):
            session=_now().astimezone(NY).date().isoformat()
            identity=session
            evidence.update(session=session)
            if sleeve in ('scalp','intraday') and (direction!='long' or evidence['side']!='long'):
                raise TradingBoundaryError('ticker_scalp_requires_bullish_primary')
    a=_assignment(row['ticker_id'],strategy,sleeve,identity,float(capital),plan)
    existing=next((x for x in row['assignments'] if x['assignmentId']==a['assignmentId']),None)
    if existing:
        unchanged=(existing['budgetUsd']==float(capital) and existing['exitPlan']==plan
                   and existing.get('qualificationRunId')==run_id and existing.get('maximumBlocks')==maximum_blocks)
        if unchanged:
            return existing
        if (existing['status']!='risk_blocked' or existing.get('qualificationRunId')!=run_id or existing.get('entryOrder')
                or existing.get('prepared') or existing.get('filledQuantity') or existing.get('scalpOrders')):
            raise TradingBoundaryError('ticker_assignment_already_bound')
        a['priorRiskDecisions']=[*existing.get('priorRiskDecisions',[]),existing['riskAdmission']]
    a.update(**evidence)
    if maximum_blocks is not None:
        a['maximumBlocks']=maximum_blocks
        row['mandate'].update(authorizedBlocks=maximum_blocks,blockAuthorization=dict(cardId=card,assignmentId=a['assignmentId'],
                              qualificationRunId=run_id,source=source))
        if strategy=='cash_secured_put':
            row['mandate']['putAssignmentBlocks']=maximum_blocks
        else:
            row['mandate']['workingInventoryBlocks']=maximum_blocks
    a.update(status='qualified',qualifiedBy=card,qualificationSource=source,qualificationRunId=run_id,
             side=('sell' if sleeve=='scalp' or direction=='short' else 'buy'))
    if existing:
        row['assignments'][row['assignments'].index(existing)]=a
    else:
        row['assignments'].append(a)
    if run_id and run_id not in row['mandate']['pipeline']['qualificationRunIds']:
        row['mandate']['pipeline']['qualificationRunIds'].append(run_id)
    row['mandate']['pipeline']['status']='qualified'
    return a


def _receipt(api,client_id,prior):
    order=paper._lookup(api,client_id)
    if order is None:
        if prior and prior.get('orderId'):
            raise TradingBoundaryError('ticker_previously_acknowledged_order_unavailable')
        return None
    receipt=_json(paper._receipt(order))
    if prior and (prior['orderId']!=receipt['orderId'] or prior['filledQuantity']>receipt['filledQuantity']):
        raise TradingBoundaryError('ticker_broker_order_identity_or_fill_regressed')
    return receipt


def _reconcile(cursor,project,row,a,api):
    if a['sleeve']=='scalp' or a['status'] in TERMINAL:
        return
    current=a.get('entryOrder')
    stock=a.get('stockTransfer')
    if not current and not a.get('prepared') and not stock:
        return
    entry=None if stock else _receipt(api,_intent_key(a,'entry'),current)
    if not entry and not stock:
        return
    if entry:
        a['entryOrder']=entry
        a['filledQuantity']=entry['filledQuantity'] if a.get('automaticEntry') else int(entry['filledQuantity'])
        a['quantity']=entry['quantity']
        if 0<entry['filledQuantity']<entry['quantity']:
            a['partialFillObserved']=True
    if a.get('prepared',{}).get('stage')=='entry':
        a.pop('prepared')
    prepared=a.get('prepared') or {}
    closing_ids=[r['clientOrderId'] for r in a['exitOrders']]
    if prepared.get('stage')=='exit' and prepared['clientOrderId'] not in closing_ids:
        closing_ids.append(prepared['clientOrderId'])
    for key in closing_ids:
        prior=next((r for r in a['exitOrders'] if r['clientOrderId']==key),None)
        receipt=_receipt(api,key,prior)
        if receipt:
            if 0<receipt['filledQuantity']<receipt['quantity']:
                a['partialFillObserved']=True
            if prior:
                prior.update(receipt)
            else:
                a['exitOrders'].append(receipt)
            if prepared.get('clientOrderId')==key:
                a.pop('prepared',None)
    leg_names={l['contract'] for l in (a.get('optionReview') or {}).get('legs',[])}
    partial_legs=len(leg_names)>1
    package_closes=[r for r in a['exitOrders'] if not partial_legs or r.get('legs') or r.get('symbol') not in leg_names]
    a['closedQuantity']=sum((r['filledQuantity'] if a.get('automaticEntry') else int(r['filledQuantity']))
                            for r in package_closes)+a.get('deliveredQuantity',0)
    closed=a['closedQuantity']+a.get('retainedCoreHandoffQuantity',0)
    settled=0
    if a['sleeve']=='options' and a['filledQuantity']>closed:
        # Limit activity to this position's broker lifetime. Contract admission prevents overlapping owners.
        since=entry.get('filledAt') or entry['submittedAt']
        events=options.broker_activities(api,since)
        cursor.execute("""SELECT ev->>'kind' AS kind,ev->>'activityId' AS activity,ev->>'underlyingActivityId' AS transfer
            FROM ag_catalog.trading_ticker_mandates m CROSS JOIN LATERAL jsonb_array_elements(m.assignments) item
            CROSS JOIN LATERAL jsonb_array_elements(coalesce(item->'settlements','[]'::jsonb)) ev
            WHERE m.project_id=%s AND item->>'accountId'=%s AND item->>'assignmentId'<>%s""",
            (project,a['accountId'],a['assignmentId']))
        settled_elsewhere=cursor.fetchall()
        used={e['transfer'] for e in settled_elsewhere if e['transfer']}
        used.update(e['underlyingActivityId'] for e in a.get('settlements',[]) if e.get('underlyingActivityId'))
        claimed={(e['kind'],e['activity']) for e in settled_elsewhere}
        admitted=[e for e in events if e.get('date','')>=since[:10] and (e.get('activity_type'),e.get('id')) not in claimed]
        options.settle_options(a,admitted,row['symbol'],used)
        _deliver_shares(row,a)
        outstanding=[a['filledQuantity']-closed-sum(e['contracts'] for e in a['settlements'] if e['contract']==leg['contract'])
                     -sum(int(r['filledQuantity']) for r in a['exitOrders'] if partial_legs and not r.get('legs')
                          and r.get('symbol')==leg['contract']) for leg in a['optionReview']['legs']]
        if min(outstanding)<0:
            raise TradingBoundaryError('ticker_option_leg_quantity_mismatch')
        settled=a['filledQuantity']-closed-max(outstanding)
        a['legOpenQuantities']={leg['contract']:n for leg,n in zip(a['optionReview']['legs'],outstanding)}
    owned=stock['quantity'] if stock and stock.get('kind')=='existing_paper_position' else a['filledQuantity']
    a['openQuantity']=round(owned-closed-settled,9)
    terminal=bool(stock) or entry['status'] in paper._TERMINAL
    working=not terminal or any(r['status'] not in paper._TERMINAL for r in a['exitOrders'])
    if not working and not a['openQuantity']:
        a.update(status='closed' if owned else 'no_fill',reservedCashUsd=0.,reservedShares=0,workingCostReserveUsd=0.)
    else:
        a['status']='open' if a['openQuantity'] else 'working'
        open_or_pending=a['openQuantity']+(0 if terminal else a['quantity']-a['filledQuantity'])
        cash_per=_amount(a.get('cashPerUnit',0))
        # Paid debit premiums and filled equity are already reflected in the observed broker cash.
        retained=a['strategy'] in {'cash_secured_put','count_condor','bear_call_spread'}
        reserve=open_or_pending if retained else max(0,a['quantity']-a['filledQuantity']) if not terminal else 0
        a.update(reservedCashUsd=float(cash_per*_amount(reserve)),
                 reservedShares=a['sharesPerUnit']*open_or_pending if a.get('sharesPerUnit') else 0)
        if a.get('cashBasket') and not terminal:
            a['reservedCashUsd']=a['budgetUsd']
    if a['sleeve']=='options':
        _record_reservation(a)


def _record_reservation(a):
    history=a.setdefault('reservationHistory',[])
    value=a['reservedCashUsd']
    if not history or history[-1]['amountUsd']!=value:
        history.append(dict(observedAt=_now().isoformat(),amountUsd=value))


def _entry_risk_units(settings,a,quantity,price,*,review=None,shares=0,stock_reference=None):
    plan=a['exitPlan']
    parameters=settings.get('strategyParameters') or {}
    approved=assignment_loss_budget(settings,a.get('budgetUsd'))
    if plan.get('maxLossUsd') is not None:
        approved=min(approved,risk_amount(plan['maxLossUsd'],'assignment_loss_limit'))
    recorded=dict(status='unavailable',assignmentBudgetUsd=a['budgetUsd'],maxPlanLossPercent=settings['maxPlanLossPercent'],
                  permittedLossUsd=float(approved),requestedQuantity=quantity)
    a['riskAdmission']=recorded
    if review:
        fees=[risk_amount(x,'option_fee_per_contract') for x in
              (plan.get('feesPerContract'),review.get('feesPerContract'),parameters.get('options_fee_per_contract')) if x is not None]
        if not fees:
            raise TradingBoundaryError('ticker_option_fee_assumption_required')
        expiry=options.expiry_loss_per_package(review['legs'],price,shares,stock_reference)
        cost=2*max(fees)*sum(l['quantity'] for l in review['legs'])
        if plan.get('exerciseFeePerContract') is not None:
            cost+=risk_amount(plan['exerciseFeePerContract'],'exercise_fee')*sum(l['quantity'] for l in review['legs'])
        basis='common_expiry_with_verified_share_deliverables' if shares else 'common_expiry_option_package'
        recorded.update(maximumExpiryLossPerPackageUsd=float(expiry),coveredSharesPerPackage=shares,
                        stockReferencePrice=float(stock_reference) if shares else None,feePerContractPerSideUsd=float(max(fees)))
    else:
        if a.get('side','buy')!='buy':
            raise TradingBoundaryError('ticker_short_requires_executable_protective_risk_plan')
        costs=a.get('costs') or {}
        rates=[risk_amount(x,'stock_fee_bps')/10000 for x in
               (plan.get('feeBps'),plan.get('feeBpsPerSide'),costs.get('feeBpsPerSide'),parameters.get('equity_fee_bps')) if x is not None]
        if parameters.get('fee_rate') is not None:
            rates.append(risk_amount(parameters['fee_rate'],'stock_fee_rate'))
        if not rates:
            raise TradingBoundaryError('ticker_stock_fee_assumption_required')
        friction=max((risk_amount(x,'slippage_allowance') for x in
                      (plan.get('slippagePerShare'),costs.get('slippagePerSharePerSide')) if x is not None),default=Decimal(0))
        cost=2*(price*max(rates)+friction)
        expiry=price
        basis='unhedged_long_stock_to_zero'
        # A polled exit threshold is descriptive. It never replaces this position's full downside.
        if plan.get('stopPrice') is not None:
            stop=risk_amount(plan['stopPrice'],'stop_price')
            gap=risk_amount(plan.get('gapAllowanceBps',0),'gap_allowance_bps')/10000
            recorded['plannedAtStopPerShareUsd']=float(max(0,price-max(0,stop*(1-gap)))+cost)
            recorded['stopBasis']='observed_threshold_only'
            recorded['modeledGapAllowanceBps']=float(10000*gap) if 'gapAllowanceBps' in plan else None
        recorded.update(maximumStockPrincipalLossPerShareUsd=float(price),feeBpsPerSide=float(max(rates)*10000))
    per_unit=expiry+cost
    fixed=risk_amount(plan.get('additionalCostAllowanceUsd',0),'additional_cost_allowance')
    units=quantity if not per_unit else int(max(0,approved-fixed)//per_unit)
    units=min(quantity,units) if fixed<=approved else 0
    recorded.update(basis=basis,estimatedRoundTripCostsPerUnitUsd=float(cost),additionalCostAllowanceUsd=float(fixed),
                    requestedStressLossUsd=float(per_unit*quantity+fixed),lossPerUnitUsd=float(per_unit),maximumQuantityByRisk=units)
    if units<1:
        recorded.update(status='blocked',reason='ticker_assignment_loss_exceeds_limit')
        raise TradingBoundaryError('ticker_assignment_loss_exceeds_limit')
    return units


def _prepare(cursor,project,deck,row,a,observer,*,closing):
    api=observer.broker.api
    if not api.get_clock().is_open:
        raise TradingBoundaryError('ticker_exchange_closed')
    if a.get('automaticEntry'):
        return _prepare_market(cursor,project,deck,row,a,api,closing)
    if not closing and a.get('oneShare'):
        approval=a.get('traderApproval') or {}
        if (approval.get('cardId')!=row['trader_card_id'] or approval.get('quantity')!=1
                or approval.get('assignmentId')!=a['assignmentId'] or approval.get('budgetUsd')!=a['budgetUsd']
                or a.get('quantity')!=1 or a.get('side')!='buy' or a.get('entryOrder')
                or not _native_swing_signal(a,row['symbol'],'entry')):
            raise TradingBoundaryError('ticker_single_share_approval_or_entry_unavailable')
    settings=_portfolio_settings(cursor,project,deck,row['trader_card_id'])
    limit=None
    if not closing:
        a['riskAdmission']=dict(status='pending',assignmentBudgetUsd=a.get('budgetUsd'),maxPlanLossPercent=settings.get('maxPlanLossPercent'),
                                permittedLossUsd=None)
        if a['strategy'] in ('initializer','core_replacement') and a.get('riskBudgetSource')!='quant_assignment':
            raise TradingBoundaryError('trading_explicit_assignment_budget_required')
        limit=paper_account_limit(settings)
        risk_cap=assignment_loss_budget(settings,a.get('budgetUsd'))
        if _amount(a['budgetUsd'])>limit:
            raise TradingBoundaryError('ticker_assignment_budget_exceeds_account_ceiling')
        a['riskAdmission']['permittedLossUsd']=float(risk_cap)
    holdings=_holdings(cursor,project,row,api,exclude=a['assignmentId'],include_cash=not closing,account_ceiling=limit)
    if not closing and holdings['ownedShares']>max(0,holdings['brokerShares']):
        raise TradingBoundaryError('ticker_owned_lots_exceed_observed_shares')
    if not closing and holdings.get('cashDiagnostic'):
        raise TradingBoundaryError(holdings['cashDiagnostic'])
    if not closing:
        a['accountCapital']={k:holdings[k] for k in ('accountCeilingUsd','accountCommittedUsd','accountHeadroomUsd')}
    liquid=_amount(holdings['availableCashUsd']) if not closing else Decimal(0)
    account=paper._account(api)
    if a.get('accountId') and a['accountId']!=str(account.id):
        raise TradingBoundaryError('ticker_broker_account_changed')
    a['accountId']=str(account.id)
    from app.python_models.portfolio_policy import normalize_allocation_policy
    policy=normalize_allocation_policy(settings.get('allocationPolicy'))
    equity=_amount(account.equity)
    liquid=max(0,liquid-equity*_amount(policy['minimumLiquidReservePercent'])/100)
    ceiling=_amount(a['budgetUsd']) if a['budgetUsd'] is not None else liquid
    if 'paperBudgetUsd' in settings:
        ceiling=min(ceiling,_amount(settings['paperBudgetUsd']))
    if not closing and policy['maximumPositionWeightPercent'] is not None:
        position=next((p for p in api.get_all_positions() if p.symbol==row['symbol']),None)
        if position is not None and getattr(position,'market_value',None) is None:
            raise TradingBoundaryError('ticker_portfolio_position_value_unavailable')
        current=abs(Decimal(str(position.market_value))) if position is not None else 0
        ceiling=min(ceiling,max(0,equity*_amount(policy['maximumPositionWeightPercent'])/100-current))
    if policy['maximumPositionLossPercent'] is not None:
        ceiling=min(ceiling,equity*_amount(policy['maximumPositionLossPercent'])/100)
    capital=min(liquid,ceiling)
    option=a['sleeve']=='options'
    if ('option' if option else 'equity') not in policy['permittedInstrumentTypes'] and not closing:
        raise TradingBoundaryError('ticker_saved_portfolio_instrument_restricted')
    symbol=row['symbol']
    shares=0
    cash=Decimal(0)
    review=None
    if option:
        if a['strategy']=='long_call' and not closing and _now()>=datetime.fromisoformat(a['bullishEvidenceExpiresAt']):
            raise TradingBoundaryError('ticker_long_call_bullish_evidence_expired')
        selected=a['optionReview']
        quantity=a['openQuantity'] if closing else 0
        if closing and any(n!=quantity for n in a.get('legOpenQuantities',{}).values()):
            live=sorted((l for l in selected['legs'] if a['legOpenQuantities'][l['contract']]>0),
                        key=lambda l:l['side']!='sell')
            if not live:
                raise TradingBoundaryError('ticker_option_no_remaining_broker_leg')
            leg=live[0]
            selected={**selected,'legs':[leg]}
            quantity=a['legOpenQuantities'][leg['contract']]
        review,terms=options.executable_package(api,selected,a['strategy'],row['mandate']['direction'],
                                               settings['staleDataSeconds'],closing=closing)
        positions=paper._position_quantities(api)
        if not closing:
            contracts={x['contract'] for x in review['legs']}
            if any(positions.get(c,0) for c in contracts) or any(
                other['assignmentId']!=a['assignmentId'] and (other.get('entryOrder') or other.get('prepared'))
                and any(leg['contract'] in contracts for leg in (other.get('optionReview') or {}).get('legs',[]))
                for _,other in _mandates(cursor,project)):
                raise TradingBoundaryError('ticker_option_contract_already_allocated')
            if any(paper._symbols(o)&contracts for o in paper._recent(api,'open')):
                raise TradingBoundaryError('ticker_option_contract_order_pending')
        shares,cash=terms['shares'],terms['cash']
        if closing:
            for leg in review['legs']:
                pos=positions.get(leg['contract'],0)
                if abs(pos)<quantity or (pos>0)!=(leg['side']=='buy'):
                    raise TradingBoundaryError('ticker_option_close_quantity_unavailable')
            if cash:
                paper._funding(account,cash*quantity,options=True)
        else:
            limits=[]
            if cash:
                funding=capital
                if a['strategy']=='cash_secured_put':
                    funding=min(ceiling,liquid+_amount(holdings['flexibleBlockIdleCashUsd']),_amount(holdings['accountHeadroomUsd']))
                limits.append(int(min(funding,_amount(account.options_buying_power))//cash))
            if shares:
                limits.append(holdings['availableShares']//shares)
            if a['strategy']=='cash_secured_put':
                maximum=a.get('maximumBlocks',row['mandate'].get('putAssignmentBlocks',row['mandate'].get('authorizedBlocks',1)))*100
                committed=max(0,holdings['brokerShares'])+holdings['pendingEquityBuyShares']+holdings['pendingAssignmentShares']
                if not committed and any(x['strategy']=='initializer' and x['status'] not in TERMINAL for x in row['assignments']):
                    committed=1
                capacity=max(0,int(maximum-committed))//review['legs'][0]['deliverableShares']
                if not capacity:
                    raise TradingBoundaryError('ticker_put_assignment_exceeds_authorized_share_cap')
                limits.append(capacity)
            quantity=min(limits) if limits else 0
        if quantity<1:
            raise TradingBoundaryError('ticker_option_coverage_or_cash_insufficient')
        if not closing:
            reference=None
            if shares:
                bases=[_amount(l['averageFillPrice']) for l in _lots(row) if l.get('averageFillPrice') is not None]
                reference=max(_amount(holdings['averageEntryPrice']),equity_quote(symbol,settings['staleDataSeconds'])[1],*bases)
            quantity=_entry_risk_units(settings,a,quantity,terms['limit'],review=review,shares=shares,stock_reference=reference)
        ticket=options.package_ticket(review,quantity,terms['limit'],closing=closing)
    else:
        bid,ask=equity_quote(symbol,settings['staleDataSeconds'])
        entry_side=a.get('side','buy')
        side=('sell' if entry_side=='buy' else 'buy') if closing else entry_side
        price=ask if side=='buy' else bid
        if closing:
            quantity=a['openQuantity']
            if side=='sell':
                reserved=_reserved_lots(_mandates(cursor,project)).get(a['assignmentId'],0)
                core=next((p['quantity'] for p in row['mandate'].get('coreLots',[]) if p['lotId']==a['assignmentId']),0)
                if row['status']=='monitoring':
                    reserved=max(reserved,core)
                quantity=min(quantity,max(0,a['openQuantity']-reserved),holdings['discretionarySellableShares'])
                if row['status']=='monitoring' and a['strategy'] in ('initializer','core_replacement'):
                    raise TradingBoundaryError('ticker_minimum_active_core_share')
                if not quantity:
                    raise TradingBoundaryError('ticker_stock_exit_would_break_option_coverage')
        else:
            quantity=1 if a['strategy'] in ('initializer','core_replacement') else int(capital//price)
            blocks=a.get('maximumBlocks',1)
            extra_core=1 if a['strategy'] in ('initializer','core_replacement') and blocks>=2 else 0
            if a.get('oneShare'):
                if holdings['brokerShares'] or holdings['pendingEquityBuyShares'] or holdings['pendingAssignmentShares']:
                    raise TradingBoundaryError('ticker_existing_or_pending_initial_share')
                quantity=1
            elif a['sleeve']=='swing':
                total=int(max(0,holdings['brokerShares'])+holdings['pendingEquityBuyShares'])
                toward_block=total%100
                share_capacity=max(0,100*blocks-total-int(holdings['pendingAssignmentShares']))
                released=_amount(holdings['flexibleBlockIdleCashUsd']) if blocks>=2 else Decimal(0)
                spendable=min(liquid+released,_amount(holdings['accountHeadroomUsd']))
                ceiling=min(ceiling,spendable)
                quantity=max(0,(min(int(ceiling//price),share_capacity)+toward_block)//100*100-toward_block)
                core=max(100,holdings['designatedCoreShares'])
                post_flexible=min(core,max(0,holdings['ownedShares']+quantity-core))
                required_cash=price*(core-post_flexible) if blocks>=2 else Decimal(0)
                if quantity*price+required_cash>spendable:
                    raise TradingBoundaryError('ticker_flexible_block_capital_insufficient')
                extra_core=max(0,core-post_flexible-int(released//price)) if blocks>=2 else 0
                capital=ceiling
                liquid=spendable
            if quantity<1 or price*quantity>capital or price*(quantity+extra_core)>liquid:
                raise TradingBoundaryError('ticker_authorized_capital_insufficient')
            maximum=_entry_risk_units(settings,a,quantity,price)
            if a['sleeve']=='swing' and not a.get('oneShare'):
                maximum=max(0,(maximum+toward_block)//100*100-toward_block)
                if maximum<1:
                    a['riskAdmission'].update(status='blocked',reason='ticker_swing_block_exceeds_assignment_loss_limit')
                    raise TradingBoundaryError('ticker_swing_block_exceeds_assignment_loss_limit')
            quantity=maximum
            cash=price
            if extra_core:
                cash+=price*extra_core/quantity
        position=Decimal(str(holdings['brokerShares']))
        if not closing and position and (position>0)!=(side=='buy'):
            raise TradingBoundaryError('ticker_opposite_exposure_would_net_existing_holding')
        purpose='close' if closing else 'add' if position else 'short' if side=='sell' else 'open'
        ticket=paper.Ticket(symbol,quantity,side,paper._price(str(price)))
        paper._equity(api,ticket,purpose,{symbol:position},account)
        if not closing or side=='buy':
            paper._funding(account,price*quantity)
    if not closing:
        risk=a['riskAdmission']
        modeled_cost=_amount(risk['estimatedRoundTripCostsPerUnitUsd'])*quantity+_amount(risk['additionalCostAllowanceUsd'])
        headroom=_amount(holdings['accountHeadroomUsd'])
        cash_for_order=liquid
        if a['strategy']=='cash_secured_put' or a['sleeve']=='swing' and a.get('maximumBlocks',1)>=2:
            cash_for_order+=_amount(holdings['flexibleBlockIdleCashUsd'])
        if cash*quantity+modeled_cost>min(cash_for_order,headroom):
            a['riskAdmission'].update(status='blocked',reason='ticker_paper_account_capital_or_cash_limit')
            raise TradingBoundaryError('ticker_paper_account_capital_or_cash_limit')
        a['workingCostReserveUsd']=float(modeled_cost)
        a.update(quantity=quantity,cashPerUnit=float(cash),sharesPerUnit=shares,reservedCashUsd=float(cash*quantity),
                 reservedShares=shares*quantity)
        admission=a['riskAdmission']
        admission.update(status='admitted',quantity=quantity,plannedStressLossUsd=float(
            _amount(admission['lossPerUnitUsd'])*quantity+_amount(admission['additionalCostAllowanceUsd'])))
        if option:
            _record_reservation(a)
        if shares:
            _reserve_lots(cursor,project,row,a,shares*quantity,holdings['availableShares'])
    suffix='exit'+str(len(a['exitOrders'])) if closing else 'entry'
    a['prepared']=dict(stage='exit' if closing else 'entry',clientOrderId=_intent_key(a,suffix),review=review,
        ticket=dict(symbol=ticket.symbol,quantity=ticket.quantity,side=ticket.side,limit=str(ticket.limit),
                    duration=ticket.duration,legs=[list(leg) for leg in ticket.legs]),preparedAt=_now().isoformat())
    a['status']='working' if not closing else 'closing'


def _trade_authority(cur,project,deck,trader):
    for operation in (ADVANCE,'trading.open_paper_order'):
        identity=require_evidence_card(cur,project,deck,trader,operation)
        if identity['runtime_profile']!='trading':
            raise TradingBoundaryError('ticker_execution_requires_saved_trader')
    paper._scope(project,deck,trader)


def _send_prepared(cur,project,deck,row,a,observer):
    prepared=a['prepared']
    data=prepared['ticket']
    ticket=paper.Ticket(data['symbol'],data['quantity'],data['side'],
                        Decimal(data['limit']) if data['limit'] is not None else None,data['duration'],
                        tuple(tuple(leg) for leg in data['legs']),order_type=data.get('orderType','limit'),
                        notional=Decimal(data['notional']) if data.get('notional') else None)
    api=observer.broker.api
    current=paper._lookup(api,prepared['clientOrderId'])
    if current:
        paper._assert_ticket(current,ticket)
        receipt=paper._receipt(current)
    else:
        closing=prepared['stage']=='exit'
        # A restart can occur between saving the exact order intent and broker submission.
        # Revalidate current eligibility and coverage without ever replacing an ambiguous client ID.
        old_intent=dict(prepared)
        frozen=_json(a) if old_intent.get('attempted') else None
        try:
            _prepare(cur,project,deck,row,a,observer,closing=closing)
        except (TradingBoundaryError,APIError,OSError):
            if frozen:
                a.clear()
                a.update(frozen)
            raise
        refreshed=a['prepared']
        if refreshed['ticket']!=old_intent['ticket']:
            if old_intent.get('attempted'):
                a.clear()
                a.update(frozen)
                a['lastDecision']='market_or_capacity_changed_before_submission'
                return False
            data=refreshed['ticket']
            ticket=paper.Ticket(data['symbol'],data['quantity'],data['side'],
                                Decimal(data['limit']) if data['limit'] is not None else None,data['duration'],
                                tuple(tuple(leg) for leg in data['legs']),order_type=data.get('orderType','limit'),
                                notional=Decimal(data['notional']) if data.get('notional') else None)
            prepared=refreshed
        refreshed['attempted']=True
        receipt=paper._send(observer,ticket,refreshed['clientOrderId'],refreshed.get('review'))
    if prepared['stage']=='entry':
        a['entryOrder']=_json(receipt)
    else:
        a['exitOrders'].append(_json(receipt))
    a.pop('prepared',None)
    _reconcile(cur,project,row,a,api)
    return True


def _deadline(assignment,api):
    plan=assignment['exitPlan']
    now=_now()
    if plan.get('exitAt') and now>=datetime.fromisoformat(plan['exitAt']):
        return True
    if assignment['sleeve']=='intraday':
        local=now.astimezone(NY)
        clock=api.get_clock()
        if not clock.is_open or str(assignment.get('session',''))<local.date().isoformat():
            return True
        target_hour=14 if assignment['strategy']=='harvest_runner' else 13
        target=local.replace(hour=target_hour,minute=30,second=0,microsecond=0)
        return now>=min(target,clock.next_close-timedelta(minutes=5))
    if assignment['sleeve']=='options':
        return now.astimezone(NY).date().isoformat()>(assignment.get('optionReview') or {}).get('expiry','9999')
    return False


def _phase_rules_triggered(rules, phase, bars, trend_multiplier):
    """Evaluate one StrategyRules entry or exit check exactly as the LumiBot rule lane does."""
    from app.python_models.indicator_bot_rules import evaluate
    (entry_rule, exit_rule), _ = evaluate((rules.entry, rules.exit), bars, trend_multiplier)
    return bool(entry_rule if phase == 'entry' else exit_rule) and (phase != 'entry' or not exit_rule)


def _daily_native_signal(a, symbol, phase):
    """Use the same PineWASM input rules and raw feed as the frozen study."""
    from app.python_models.quant_pine import _signals, ENGINE
    from app.python_models.quant_study_forecasts import daily_bars
    from pandas_market_calendars import get_calendar
    now = _now()
    local = now.astimezone(NY)
    today = local.date() + timedelta(days=int(local.hour >= 20))
    saved = a['optimizationSource']
    prior = a.get('nativeDecision', {})
    if prior.get('phase') == phase and prior.get('decisionSession') == today.isoformat():
        return prior['triggered']
    if a.get('executionEngine') != ENGINE:
        raise TradingBoundaryError('ticker_unverified_signal_engine')
    try:
        with connect_postgres() as db, db.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT data_provenance->'screenBars' bars FROM ag_catalog.trading_lifecycle_runs
                           WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s AND status='completed'
                           AND data_provenance->'definition'->>'ticker'=%s AND data_provenance->>'marketFeed'=%s""",
                        (saved['studyId'], a['projectId'], a['deckId'], a['qualifiedBy'], symbol, a['marketFeed']))
            bars = cur.fetchone()['bars']
        end = datetime.fromisoformat(bars[-1]['session']).date()
        if end >= today:
            raise ValueError()
        updates = daily_bars(symbol, end, today, a['marketFeed'])
        required = [d.date().isoformat() for d in get_calendar('NYSE').valid_days(end, today-timedelta(days=1))]
        if (not required or [row['session'] for row in updates] != required
                or datetime.fromisoformat(updates[-1]['availableAfter']) > now):
            raise ValueError()
        # Same-feed corrections affect today's signal only. Leave the original Work untouched.
        corrected = any(float(bars[-1][k]) != float(updates[0][k]) for k in ('open','low','high','close'))
        if corrected and not a.get('backtestWork'):
            raise ValueError()
        if a.get('backtestWork'):
            bars[-1] = updates[0]
        bars.extend(updates[1:])
        config = dict(bot=a['strategy'], engine=saved['engine'], settings=saved['effectiveSettings'],
                      allocation=saved['baseAllocationPercent'])
        from app.python_models.workbench_bots import BotSettings
        from app.python_models.indicator_bot_rules import evaluate
        settings = BotSettings.model_validate(saved['effectiveSettings'])
        rules = settings.strategy
        if rules and (rules.atrStop or rules.pyramid or rules.forecast):
            triggered = _phase_rules_triggered(rules, phase, bars, settings.trendMultiplier)
        else:
            program, _ = _signals(symbol, bars, len(bars), config)
            triggered = bool(program[phase][-1]) and (phase != 'entry' or not program['exit'][-1])
    except (TypeError, KeyError, ValueError, IndexError, OSError) as error:
        raise TradingBoundaryError('ticker_complete_native_signal_history_required') from error
    a['nativeDecision'] = dict(phase=phase, observedAt=now.isoformat(), decisionSession=today.isoformat(),
                               cutoff=bars[-1]['availableAfter'], marketFeed=a['marketFeed'], triggered=triggered,
                               correctedSession=updates[0]['session'] if corrected else None)
    return triggered


def _native_swing_signal(a,symbol,phase):
    if a.get('oneShare') or a.get('cashBasket'):
        return _daily_native_signal(a,symbol,phase)
    from app.python_models.forecast_workbench import series
    from app.python_models.indicator_bot_rules import RuleGroup,StrategyRules,TEMPLATES,evaluate
    from app.python_models.workbench_bots import BotSettings,base_signal

    now=_now()
    prior=a.get('nativeDecision',{})
    if prior.get('phase')==phase and now-datetime.fromisoformat(prior['observedAt'])<timedelta(minutes=5):
        return prior['triggered']
    configured=(a.get('optimizationSource') or {}).get('effectiveSettings') or {}
    settings=BotSettings.model_validate(configured)
    bars=series(symbol,'1Day',now.isoformat(),count=160)['rows']
    if not bars:
        raise TradingBoundaryError('ticker_native_signal_observations_unavailable')
    bot=a['strategy']
    if bot in {'channel_20_10','supertrend_long'} and not settings.strategy:
        result=base_signal(bot,bars,settings)[phase]
    elif bot=='frogtrader' or settings.strategy or bot in TEMPLATES:
        if bot=='frogtrader':
            rules=StrategyRules.model_validate(TEMPLATES['donchian_breakout']['template'])
            native=getattr(rules,phase).rules[0].model_copy(update={'length':settings.donchianEntryLength if phase=='entry' else settings.donchianExitLength})
            group=RuleGroup(rules=[native])
        else:
            rules=settings.strategy or StrategyRules.model_validate(TEMPLATES[bot]['template'])
            group=getattr(rules,phase)
        (result,),_=evaluate((group,),bars,settings.trendMultiplier)
    elif bot=='buy_and_hold':
        result=phase=='entry'
    else:
        raise TradingBoundaryError('ticker_native_signal_execution_unavailable')
    a['nativeDecision']=dict(phase=phase,observedAt=now.isoformat(),cutoff=bars[-1]['availableAfter'],triggered=bool(result))
    return bool(result)


def _swing_exit(a,symbol,stale_seconds):
    plan=a['exitPlan']
    acquired=(a.get('stockTransfer') or {}).get('observedAt') or (a.get('entryOrder') or {}).get('filledAt')
    if a.get('cashBasket') and acquired and datetime.fromisoformat(acquired).astimezone(NY).date()>=_now().astimezone(NY).date():
        return False
    if plan.get('stopPrice') or plan.get('targetPrice'):
        bid,_=equity_quote(symbol,stale_seconds)
        if (plan.get('stopPrice') and bid<=_amount(plan['stopPrice']) or
                plan.get('targetPrice') and bid>=_amount(plan['targetPrice'])):
            return True
    triggered=plan.get('kind')=='native_exit' and _native_swing_signal(a,symbol,'exit')
    if triggered and a.get('cashBasket') and acquired and a.get('nativeDecision'):
        return datetime.fromisoformat(a['nativeDecision']['cutoff'])>datetime.fromisoformat(acquired)
    return triggered


def _retain_core(row,a):
    part=next((p for p in row['mandate'].get('coreLots',[]) if p['lotId']==a['assignmentId']),None)
    if not part or not a['entryOrder'] or a['openQuantity']<part['quantity']:
        return
    count=part['quantity']
    owned=_assignment(row['ticker_id'],'retained_core','core',a['assignmentId'],count*float(a['entryOrder']['averageFillPrice']),
                      {'kind':'ticker_exit_or_physical_assignment'})
    source=dict(kind='qualified_swing_core_retention',quantity=count,price=a['entryOrder']['averageFillPrice'],
                entryOrderId=a['entryOrder']['orderId'],sourceAssignmentId=a['assignmentId'])
    owned.update(stockTransfer=source,accountId=a['accountId'],status='open',quantity=count,filledQuantity=count,openQuantity=count)
    a['openQuantity']-=count
    a['retainedCoreHandoffQuantity']=a.get('retainedCoreHandoffQuantity',0)+count
    a['retainedCoreAssignmentId']=owned['assignmentId']
    if not a['openQuantity']:
        a['status']='closed'
    part['lotId']=owned['assignmentId']
    for other in row['assignments']:
        for lot in other.get('coveredLots',[])[:]:
            if lot['lotId']!=a['assignmentId']:
                continue
            moved=min(count,lot['quantity']-lot.get('delivered',0))
            if moved:
                lot['quantity']-=moved
                other['coveredLots'].append(dict(lotId=owned['assignmentId'],quantity=moved,delivered=0))
    row['assignments'].append(owned)


def _advance_one(cur,project,deck,row,a,observer,*,action,actor):
    api=observer.broker.api
    if a['status'] in TERMINAL or a['status'] in ('awaiting_qualification','awaiting_budget','awaiting_trader'):
        if a['status'] not in TERMINAL and (action=='close' or row['status']=='exit_requested'):
            a.update(status='withdrawn',reservedCashUsd=0.,reservedShares=0)
        return False
    paused = a.get('automationPaused', False) and action != 'close' and row['status'] != 'exit_requested'
    if paused and a['sleeve'] not in ('scalp', 'intraday'):
        _reconcile(cur,project,row,a,api)
        return False
    if a.get('oneShare') and action=='execute' and not a.get('traderApproval') and not a.get('entryOrder'):
        raise TradingBoundaryError('ticker_trader_must_confirm_exact_budget')
    if a['strategy']=='count_intraday' and not a.get('scalpState') and not a.get('scalpOrders') and not a.get('openQuantity'):
        a['lastDecision']='count_research_only'
        return False
    if a['sleeve'] in ('scalp','intraday'):
        from app.python_models.paper_scalp import manage_paper_scalp,manage_paper_long
        from app.python_models.ticker_forecast_pipeline import forecast_inputs
        from app.python_models.trading_broker_observation import scalp_paper_observer
        settings=_portfolio_settings(cur,project,deck,row['trader_card_id'])
        hedge=scalp_paper_observer(observer) if a['sleeve']=='scalp' else observer
        hedge_account=paper._account(hedge.broker.api)
        if a.get('accountId') and a['accountId']!=str(hedge_account.id):
            raise TradingBoundaryError('ticker_sleeve_paper_account_changed')
        a['accountId']=str(hedge_account.id)
        manage=manage_paper_scalp if a['strategy']=='managed_scalp' else manage_paper_long
        if paused:
            if a.get('scalpState') or a.get('scalpOrders') or a.get('scalpPrepared'):
                manage(a,hedge,symbol=row['symbol'],available_cash=0,now=_now(),
                       stale_seconds=settings['staleDataSeconds'],observe_only=True)
            return False
        a['exitRequested']=action=='close' or row['status']=='exit_requested'
        if a['exitRequested'] and not a.get('scalpOrders') and not a.get('scalpPrepared') and not a.get('openQuantity'):
            a.update(status='withdrawn',reservedCashUsd=0.,reservedShares=0)
            return False
        try:
            account_limit=paper_account_limit(settings,scalp=a['sleeve']=='scalp')
            capacity_view=available_paper_cash(cur,hedge.broker.api,project=project,exclude_assignment=a['assignmentId'],
                                               account=hedge_account,account_ceiling=account_limit,detail=True)
            capacity=_amount(capacity_view['availableCashUsd'])
            a['accountCapital']={k:capacity_view[k] for k in ('accountCeilingUsd','accountCommittedUsd','accountHeadroomUsd')}
            risk_budget=min(_amount(a['budgetUsd']),account_limit)
            a['executionRiskPolicy']=dict(assignmentBudgetUsd=float(risk_budget),maxPlanLossPercent=settings.get('maxPlanLossPercent'),
                                          permittedLossUsd=float(assignment_loss_budget(settings,risk_budget)))
            a.pop('allocationDiagnostic',None)
        except (TradingBoundaryError,APIError,OSError) as error:
            capacity=Decimal(0)
            a.pop('executionRiskPolicy',None)
            a['allocationDiagnostic']=str(error)
        if not (a.get('scalpState') or {}).get('entries') and not a.get('scalpPrepared') and not a.get('scalpOrders') and not a.get('openQuantity'):
            if not capacity:
                raise TradingBoundaryError(a.get('allocationDiagnostic') or 'ticker_paper_account_capital_or_cash_limit')
            a.setdefault('proposedBudgetUsd',a['budgetUsd'])
            a['budgetUsd']=float(min(_amount(a['proposedBudgetUsd']),capacity))
            a['executionRiskPolicy'].update(assignmentBudgetUsd=a['budgetUsd'],
                                         permittedLossUsd=float(assignment_loss_budget(settings,a['budgetUsd'])))
        saved=row['mandate']['pipeline']
        a['forecastInputs']=saved.get('forecastInputs') or {}
        if not a['forecastInputs'] and not a.get('scalpState'):
            a['forecastInputs']=forecast_inputs(cur,project,deck,a,row['symbol'],_now())
        a['scalpObservation']=saved.get('scalpObservation')
        if a['strategy']=='count_intraday' and not a.get('scalpState'):
            from app.python_models.trade_count import opening_size_preview
            count=a['forecastInputs'].get('countEvidence') or {}
            if not count.get('referencePrice'):
                a['lastDecision']='current fitted Count unavailable for primary entry'
                return False
            ceiling=int(_amount(a['budgetUsd'])/_amount(count['referencePrice']))
            base=(a.get('forecastHandoff') or {}).get('countManagement',{}).get('baseInvestmentUsd',a['budgetUsd'])
            sizing=opening_size_preview(dict(forecastEvidence=[count],tradeSide='buy'),None,ceiling,base_investment=base)
            a['openingSize']=sizing
            if not sizing.get('quantity'):
                return False
            a['budgetUsd']=float(_amount(count['referencePrice'])*sizing['quantity'])
            a['executionRiskPolicy'].update(assignmentBudgetUsd=a['budgetUsd'],
                                         permittedLossUsd=float(assignment_loss_budget(settings,a['budgetUsd'])))
        manage(a,hedge,symbol=row['symbol'],available_cash=capacity,now=_now(),stale_seconds=settings['staleDataSeconds'])
        if a['openQuantity']==0 and not a['exitRequested']:
            intents=a.get('transferIntents',[]) if a['strategy']=='managed_scalp' else []
            target='scalp_reversal_long'
            if a['strategy'] in ('scalp_reversal_long','count_intraday') and a['status']=='closed' and a.get('realizedNetUsd',0)>0:
                caps=settings.get('strategyParameters',{})
                fraction=min(Decimal('.1'),_amount(caps.get('runner_fraction',.1)))
                principal=sum(_amount(r['averageFillPrice'])*_amount(r['filledQuantity']) for r in a.get('scalpOrders',[])
                              if r.get('side')=='buy' and r.get('averageFillPrice') and r.get('filledQuantity'))
                if fraction and principal and any(r.get('stage') in ('hourly-harvest','midday-harvest') and r['filledQuantity'] for r in a.get('scalpOrders',[])):
                    intents=[dict(id=a['assignmentId']+'/harvest',releasedUsd=float(principal*fraction))]
                    target='harvest_runner'
            _save(cur,row)
            freed=available_paper_cash(cur,hedge.broker.api,project=project,account_ceiling=paper_account_limit(settings,scalp=a['sleeve']=='scalp'))
            for intent in intents:
                key=_id(row['ticker_id'],intent['id'],'proven-long')
                if any(x['assignmentId']==key for x in row['assignments']):
                    continue
                released=min(_amount(intent.get('releasedUsd',0)),freed)
                if not released:
                    continue
                long=_assignment(row['ticker_id'],target,a['sleeve'],a['qualificationRunId'],float(released),
                                 {'kind':'trailing_exhaustion_or_harvest','harvest':'13:30','hardExit':'14:30'})
                long.update(assignmentId=key,accountId=a['accountId'],side='buy',session=a['session'],
                            fundingSource=intent['id'],sourceAssignmentId=a['assignmentId'],status='qualified',
                            qualifiedBy=a['qualifiedBy'],qualificationSource=a.get('qualificationSource'),forecastHandoff=a.get('forecastHandoff'),
                            reservedCashUsd=float(released))
                row['assignments'].append(long)
                freed-=released
        return False
    _reconcile(cur,project,row,a,api)
    if a['status'] in TERMINAL:
        return False
    closing=action=='close' or row['status']=='exit_requested' or _deadline(a,api)
    if (row['mandate'].get('overnightRetention') and row['mandate'].get('workingInventoryBlocks',1)==1
            and a['sleeve'] in ('core','swing') and a['strategy'] not in ('initializer','core_replacement')):
        keep=a['sleeve']=='swing' and a.get('optimizationSource') and not a.get('nativeExitRequested')
        closing=closing or not keep
    if (not closing and a['sleeve']=='swing' and a['openQuantity']>0
            and _swing_exit(a,row['symbol'],_portfolio_settings(cur,project,deck,row['trader_card_id'])['staleDataSeconds'])):
        closing=True
        a['nativeExitRequested']=True
    closing=closing or a.get('nativeExitRequested',False)
    if closing and a['sleeve']=='swing' and not a.get('oneShare') and not a.get('automaticEntry') and row['status']=='monitoring' and a['openQuantity']>0:
        _retain_core(row,a)
        if not a['openQuantity']:
            return False
    if closing:
        entry=a.get('entryOrder')
        if entry and entry['status'] not in paper._TERMINAL:
            api.cancel_order_by_id(entry['orderId'])
            a['lastDecision']='opening_order_cancel_requested'
            return False
        if not entry and not a.get('stockTransfer'):
            intent=a.get('prepared')
            if intent and intent.get('attempted'):
                a['lastDecision']='entry_acknowledgement_pending'
                return False
            a.pop('prepared',None)
            a.update(status='withdrawn',reservedCashUsd=0.,reservedShares=0)
            return False
    if action=='reconcile' and not closing or any(o['status'] not in paper._TERMINAL for o in a['exitOrders']):
        return False
    if a.get('prepared'):
        return True
    if a.get('previousAssignmentId') and not a.get('entryOrder') and _now().astimezone(NY).date().isoformat()<=a['closedSession']:
        return False
    if not closing and (not a.get('automaticEntry') or a.get('previousAssignmentId')) and a.get('optimizationSource') and not a.get('entryOrder') and not _native_swing_signal(a,row['symbol'],'entry'):
        a['lastDecision']='qualified entry condition has not triggered'
        return False
    if (closing and a['openQuantity']>0) or (not closing and not a.get('entryOrder') and not a.get('stockTransfer')):
        a['executionAuthority']=actor
        _prepare(cur,project,deck,row,a,observer,closing=closing)
        return True
    return False


def _finish_status(row):
    if row['status']=='monitoring':
        # A native exit retires one lot. A later entry owns a new order identity and preserves that lot's fills.
        for prior in list(row['assignments']):
            if (prior['status']!='closed' or not prior.get('cashBasket') or not prior.get('nativeExitRequested')
                    or prior.get('nextAssignmentId') or prior.get('openQuantity')):
                continue
            item=_assignment(row['ticker_id'],prior['strategy'],'swing',prior['qualificationRunId'],None,prior['exitPlan'])
            item.update({key:prior[key] for key in ('cashBasket','automaticEntry','accountId','optimizationSource',
                'qualifiedBy','qualificationSource','orderInstruction','backtestWork','projectId','deckId',
                'executionEngine','marketFeed','costs','side')})
            if prior.get('automationPaused'):
                item['automationPaused'] = True
            item.update(assignmentId=_id(prior['assignmentId'],'next'),previousAssignmentId=prior['assignmentId'],
                        closedSession=_now().astimezone(NY).date().isoformat(),reentryBudgetUsd=prior['budgetUsd'],
                        status='waiting_for_entry',lastDecision='waiting_for_next_native_entry')
            prior['nextAssignmentId']=item['assignmentId']
            row['assignments'].append(item)
    if row['status']=='exit_requested' and all(x['status'] in TERMINAL for x in row['assignments']):
        if not _lots(row):
            row['status']='closed'


def _operate(project,deck,trader,symbol,action,assignment_id,actor,observer=None,*,return_view=True):
    observer=observer or paper._observer()
    with connect_postgres(autocommit=False) as db,db.cursor(row_factory=dict_row) as cur:
        _lock(cur,project)
        _trade_authority(cur,project,deck,trader)
        row=_row(cur,project,deck,symbol)
        if not row or trader!=row['trader_card_id']:
            raise TradingBoundaryError('ticker_execution_scope_mismatch')
        clock=observer.broker.api.get_clock()
        if clock.is_open and getattr(clock,'next_close',None):
            row['mandate']['overnightRetention']=_now()>=clock.next_close-timedelta(minutes=30)
            _sync_core(row)
        if assignment_id and not any(a['assignmentId']==assignment_id for a in row['assignments']):
            raise TradingBoundaryError('ticker_assignment_not_found')
        selected=[a for a in row['assignments'] if not assignment_id or a['assignmentId']==assignment_id]
        selected.sort(key=lambda a:a['sleeve']!='options' if row['status']=='exit_requested' else False)
        ids=[]
        for a in selected:
            if (a.get('oneShare') or a.get('automaticEntry')) and a['status'] not in TERMINAL and action=='execute' and not a.get('entryOrder') and not a.get('prepared') and row['status']=='monitoring':
                if not a.get('traderApproval') and not a.get('automaticEntry'):
                    continue
                if not clock.is_open:
                    a.update(lastDecision='exchange_closed', nextOpen=clock.next_open.isoformat())
                    continue
                if a.get('status')=='risk_blocked' and actor.get('runtime')!='hermes':
                    continue
                a.pop('nextOpen',None)
                if a.get('lastDecision')=='exchange_closed':
                    a.pop('lastDecision')
            try:
                if _advance_one(cur,project,deck,row,a,observer,action=action,actor=actor):
                    ids.append(a['assignmentId'])
                a.pop('error',None)
            except (TradingBoundaryError,APIError,OSError) as error:
                a['error']=str(error)
                if (a.get('oneShare') and not a.get('entryOrder') and not a.get('prepared')
                        and str(error) in ('ticker_exchange_closed','ticker_executable_equity_quote_unavailable')):
                    a.update(status='waiting_for_entry',lastDecision=str(error))
                    a['riskAdmission']['status']='waiting'
                if (a.get('riskAdmission') or {}).get('status') in ('pending','unavailable','blocked'):
                    a['riskAdmission'].update(status='blocked',reason=str(error))
                    if not a.get('entryOrder') and not a.get('prepared'):
                        a['status']='risk_blocked'
            _sync_core(row)
            _save(cur,row)
        _finish_status(row)
        _save(cur,row)
    # Commit the reserved shares/capital and stable order identity before transmitting to Alpaca.
    for identifier in ids:
        with connect_postgres(autocommit=False) as db,db.cursor(row_factory=dict_row) as cur:
            _lock(cur,project)
            _trade_authority(cur,project,deck,trader)
            row=_row(cur,project,deck,symbol)
            a=next(x for x in row['assignments'] if x['assignmentId']==identifier)
            if not a.get('prepared') or a['status'] in TERMINAL:
                continue
            if a.get('automationPaused') and (a['prepared']['stage']=='entry' or
                    action!='close' and row['status']!='exit_requested'):
                continue
            if row['status']=='exit_requested' and a['prepared']['stage']=='entry':
                continue
            try:
                if actor.get('automation') and a['prepared']['stage']=='entry':
                    from app.python_models.adaptive_trade_forecasts import automation_entry
                    with automation_entry() as allowed:
                        if not allowed:
                            continue
                        _send_prepared(cur,project,deck,row,a,observer)
                else:
                    _send_prepared(cur,project,deck,row,a,observer)
                a.pop('error',None)
            except (TradingBoundaryError,APIError,OSError) as error:
                a['error']=str(error)
                intent=a.get('prepared') or {}
                if a.get('automaticEntry') and not intent.get('attempted'):
                    a.pop('prepared',None)
                    a.update(status='open' if a['openQuantity'] else 'waiting_for_entry',reservedCashUsd=0.)
                    _save(cur,row)
                    continue
                if intent.get('stage')=='entry' and not a.get('entryOrder') and (
                        not intent.get('attempted') or str(error).startswith('paper_order_broker_rejected:')):
                    a.pop('prepared',None)
                    a.update(status='risk_blocked',reservedCashUsd=0.,reservedShares=0,workingCostReserveUsd=0.)
                    a.setdefault('riskAdmission',{}).update(status='blocked',reason=str(error))
            _sync_core(row)
            _finish_status(row)
            _save(cur,row)
    if return_view:
        with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
            return _view(cur,project,_row(cur,project,deck,symbol))


def monitor_tickers(project,*,on_fill=None):
    import logging
    from app.python_models.trading_broker_observation import scalp_paper_observer,subscribe_paper_fills
    if not paper.paper_order_enabled(project):
        return
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        cur.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS claimed',(f'ticker-paper-monitor/{project}',))
        if not cur.fetchone()['claimed']:
            return
        cur.execute("""SELECT deck_id,trader_card_id,symbol,EXISTS (
                        SELECT 1 FROM jsonb_array_elements(assignments) a WHERE a->>'sleeve'='scalp'
                          AND a->>'status' NOT IN ('closed','no_fill','withdrawn')) AS has_scalp FROM ag_catalog.trading_ticker_mandates
                    WHERE project_id=%s AND status!='closed' AND (status='exit_requested' OR EXISTS (
                        SELECT 1 FROM jsonb_array_elements(assignments) a
                        WHERE a->>'status' NOT IN ('closed','no_fill','withdrawn','awaiting_qualification','awaiting_budget','awaiting_trader')
                        AND ((a->>'oneShare' IS DISTINCT FROM 'true' AND a->>'automaticEntry' IS DISTINCT FROM 'true') OR a->>'entryOrder' IS NOT NULL
                             OR a->>'prepared' IS NOT NULL OR a->>'nextOpen' IS NULL
                             OR (a->>'nextOpen')::timestamptz<=%s)))
                    ORDER BY created_at""",(project,_now()))
        rows=cur.fetchall()
        if not rows:
            return
        observer=paper._observer()
        if on_fill:
            try:
                subscribe_paper_fills(observer,on_fill)
                if any(r['has_scalp'] for r in rows):
                    subscribe_paper_fills(scalp_paper_observer(observer),on_fill,scalp=True)
            except (TradingBoundaryError,APIError,OSError) as error:
                logging.getLogger(__name__).debug('Broker push unavailable: %s',error)
        for row in rows:
            actor=dict(runtime='lumibot',profile='trading',cardId=row['trader_card_id'],automation=True)
            try:
                _operate(project,row['deck_id'],row['trader_card_id'],row['symbol'],'execute',None,actor,observer,return_view=False)
            except (TradingBoundaryError,APIError,OSError) as error:
                logging.getLogger(__name__).warning('Paper ticker unavailable for %s: %s',row['symbol'],error)


def advance_ticker(project,deck,card,execution,symbol,*,action='reconcile',qualification_run_id=None,strategy=None,
                   allocated_budget_usd=None,exit_plan=None,option_snapshot=None,assignment_id=None,maximum_blocks=None,
                   solution_id=None,cash_basket=None):
    with connect_postgres(autocommit=False) as db,db.cursor(row_factory=dict_row) as cur:
        role=require_evidence_card(cur,project,deck,card,ADVANCE)['runtime_profile']
        source=_execution_reference(execution,role)
        _lock(cur,project)
        if cash_basket is not None:
            if (role!='quant-analyst' or action!='qualify' or any(x is not None for x in
                    (strategy,qualification_run_id,solution_id,allocated_budget_usd,exit_plan,option_snapshot,assignment_id,maximum_blocks))):
                raise TradingBoundaryError('ticker_explicit_quant_basket_required')
            return _queue_cash_basket(cur,project,deck,card,source,symbol,cash_basket)
        row=_row(cur,project,deck,symbol)
        winner=None
        if (action=='qualify' and role=='quant-analyst' and strategy and exit_plan=={'kind':'native_exit'}
                and solution_id is None and qualification_run_id is None and assignment_id is None):
            symbol=_symbol(symbol)
            winner=_selected_winner(cur,project,deck,card,symbol,strategy)
            qualification_run_id=winner['optimizationSource']['studyId']
            solution_id=winner['optimizationSource']['solutionId']
            if not row:
                require_evidence_card(cur,project,deck,card,ADD)
                work=winner['backtestWork']
                row=_register(cur,project,deck,card,role,source,symbol,
                              f"One share on paper with {work['botName']} selected by net realized profit.",
                              [work],'long')
        if not row:
            raise TradingBoundaryError('ticker_not_registered')
        if action=='qualify':
            if role!='quant-analyst':
                raise TradingBoundaryError('ticker_qualification_requires_saved_quant')
            if solution_id is not None:
                if maximum_blocks is not None or option_snapshot is not None:
                    raise TradingBoundaryError('ticker_one_share_cannot_use_blocks')
                item=_select_one_share(cur,project,deck,card,source,row,strategy,qualification_run_id,solution_id,allocated_budget_usd,exit_plan,winner)
                if item['status']=='awaiting_trader' and _automatic_policy(cur,project,deck,row['trader_card_id']):
                    _trade_authority(cur,project,deck,row['trader_card_id'])
                    api=paper._observer().broker.api
                    _queue_market(item,row,paper._account(api),api.get_clock(),source)
                    item.pop('oneShare',None)
                _save(cur,row)
                if winner:
                    return dict(symbol=symbol,paperOnly=True,**{k:item[k] for k in (
                        'assignmentId','strategy','status','quantity','budgetUsd','backtestWork')})
                return _view(cur,project,row,observe=False)
            if strategy=='count_intraday':
                raise TradingBoundaryError('ticker_count_research_only')
            if any(a.get('oneShare') and a['status'] not in TERMINAL for a in row['assignments']):
                raise TradingBoundaryError('ticker_initial_share_already_assigned')
            _qualify(cur,project,deck,card,source,row,strategy or 'initializer',qualification_run_id,
                     allocated_budget_usd,exit_plan,option_snapshot,maximum_blocks)
            _save(cur,row)
            return _view(cur,project,row,observe=False)
        if action not in {'execute','close','reconcile'} or role!='trading' or card!=row['trader_card_id']:
            raise TradingBoundaryError('ticker_execution_requires_saved_trader')
        if action=='execute' and assignment_id:
            item=next((a for a in row['assignments'] if a['assignmentId']==assignment_id),None)
            if item and item.get('oneShare') and item['status'] not in TERMINAL:
                _trade_authority(cur,project,deck,card)
                api=paper._observer().broker.api
                account=paper._account(api)
                if not item.get('traderApproval'):
                    holdings=_holdings(cur,project,row,api,account=account,
                        account_ceiling=paper_account_limit(_portfolio_settings(cur,project,deck,card)))
                    if (holdings['brokerShares'] or holdings['pendingEquityBuyShares'] or holdings['pendingAssignmentShares']
                            or holdings['availableCashUsd'] is None or _amount(item['budgetUsd'])>_amount(holdings['availableCashUsd'])):
                        raise TradingBoundaryError('ticker_initial_share_or_budget_unavailable')
                _authorize_one_share(cur,project,deck,row,item,source,account,allocated_budget_usd)
                _save(cur,row)
    return _operate(project,deck,card,symbol,action,assignment_id,source)


def request_ticker_exit(project,deck,card,execution,symbol):
    with connect_postgres(autocommit=False) as db,db.cursor(row_factory=dict_row) as cur:
        role=require_evidence_card(cur,project,deck,card,EXIT)['runtime_profile']
        if role not in {'trading','quant-analyst'}:
            raise TradingBoundaryError('ticker_exit_requires_quant_or_trader')
        source=_execution_reference(execution,role)
        _lock(cur,project)
        row=_row(cur,project,deck,symbol)
        if not row:
            raise TradingBoundaryError('ticker_not_registered')
        if row['status']=='monitoring':
            row['status']='exit_requested'
            row['mandate']['exitRequestedBy']=source
            for a in row['assignments']:
                if a['status'] in ('awaiting_qualification','awaiting_budget'):
                    a['status']='withdrawn'
            _save(cur,row)
        return _view(cur,project,row,observe=False)
