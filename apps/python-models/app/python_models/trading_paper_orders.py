# Entity: Trading
# Relationship: Submits and reconciles an authenticated opening-auction order on the project's configured Alpaca paper account.

from decimal import Decimal, InvalidOperation
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request
from uuid import NAMESPACE_URL, UUID, uuid5

from psycopg.rows import dict_row

from app.python_models.alpaca_market_data import (
    MAX_RESPONSE_BYTES, _ALPACA_OPENER, _auth_headers, _default_get, _resolve_paper_creds,
)
from app.python_models.postgres import connect_postgres
from app.python_models.provider_config import DEFAULT_PAPER_TRADING_URL
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_jobs import require_trading_card

MODE = 'paper'
_EQUITY = re.compile(r'[A-Z][A-Z0-9.]{0,14}')


def paper_order_enabled(project_id):
    return bool(project_id and project_id == os.environ.get('ALPACA_PAPER_ORDER_PROJECT_ID') and _paper_budget())


def _paper_budget():
    try:
        value = Decimal(os.environ.get('ALPACA_PAPER_ORDER_BUDGET_USD', '0'))
    except InvalidOperation:
        return None
    return value if value.is_finite() and value > 0 else None


def _post_order(path, headers, body):
    request = Request(path, data=json.dumps(body, allow_nan=False).encode(),
                      headers={**headers, 'Content-Type': 'application/json'}, method='POST')
    with _ALPACA_OPENER.open(request, timeout=15) as reply:
        raw = reply.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError('paper_order_invalid_broker_response')
        return json.loads(raw)


def _order_id(project_id, deck_id, card_id, request_id):
    return 'liq-paper-' + uuid5(NAMESPACE_URL, json.dumps([project_id, deck_id, card_id, str(UUID(request_id))])).hex


def _get_order(get, headers, client_order_id):
    endpoint = DEFAULT_PAPER_TRADING_URL + '/v2/orders:by_client_order_id?' + urlencode({'client_order_id': client_order_id})
    try:
        return get(endpoint, headers)
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def _receipt(order, client_order_id, requested=None):
    if not isinstance(order, dict) or order.get('client_order_id') != client_order_id:
        raise TradingBoundaryError('paper_order_broker_identity_mismatch')
    try:
        order_id = str(UUID(order['id']))
        submitted_quantity = Decimal(str(order['qty']))
        if (not submitted_quantity.is_finite() or submitted_quantity <= 0
                or submitted_quantity != submitted_quantity.to_integral_value()):
            raise ValueError('Invalid paper order quantity.')
        quantity = int(submitted_quantity)
        limit_price = Decimal(str(order['limit_price']))
        filled = Decimal(str(order.get('filled_qty') or '0'))
        if not limit_price.is_finite() or limit_price <= 0 or not filled.is_finite() or not 0 <= filled <= quantity:
            raise ValueError('Invalid paper fill.')
    except (KeyError, ValueError, TypeError, InvalidOperation) as error:
        raise TradingBoundaryError('paper_order_invalid_broker_response') from error
    if (order.get('side'), order.get('type'), order.get('time_in_force'), order.get('extended_hours')) != (
        'buy', 'limit', 'opg', False
    ) or (requested and (order.get('symbol'), quantity, limit_price) != requested):
        raise TradingBoundaryError('paper_order_idempotency_conflict')
    return dict(mode=MODE, orderId=order_id, clientOrderId=client_order_id, symbol=order.get('symbol'),
                quantity=quantity, limitPrice=str(limit_price), filledQuantity=float(filled), status=order.get('status'),
                averageFillPrice=order.get('filled_avg_price'), submittedAt=order.get('submitted_at'),
                filledAt=order.get('filled_at'))


def _ensure_new_opening_order(get, headers, symbol, gross):
    base = DEFAULT_PAPER_TRADING_URL
    equity = get(base + '/v2/assets/' + quote(symbol, safe=''), headers)
    if equity.get('symbol') != symbol or equity.get('class') != 'us_equity' or equity.get('tradable') is not True:
        raise TradingBoundaryError('paper_order_requires_tradable_equity')
    try:
        get(base + '/v2/positions/' + quote(symbol, safe=''), headers)
    except HTTPError as error:
        if error.code != 404:
            raise
    else:
        raise TradingBoundaryError('paper_order_position_already_open')
    pending = get(base + '/v2/orders?' + urlencode({'status':'open', 'limit':100}), headers)
    if not isinstance(pending, list) or len(pending) >= 100 or not all(isinstance(row, dict) for row in pending):
        raise TradingBoundaryError('paper_order_open_orders_unverified')
    if any(order.get('symbol') == symbol for order in pending):
        raise TradingBoundaryError('paper_order_already_pending')
    positions = get(base + '/v2/positions', headers)
    if not isinstance(positions, list) or not all(isinstance(row, dict) for row in positions):
        raise TradingBoundaryError('paper_order_budget_unverified')
    try:
        held = sum((abs(Decimal(str(position['cost_basis']))) for position in positions), Decimal(0))
        reserved = sum(((Decimal(str(order['qty'])) - Decimal(str(order.get('filled_qty') or 0)))
                        * Decimal(str(order['limit_price'])) for order in pending if order['side']=='buy'), Decimal(0))
        committed = held + reserved
        budget = _paper_budget()
        if not budget or not committed.is_finite() or committed < 0:
            raise ValueError
    except (KeyError, InvalidOperation, ValueError, TypeError) as error:
        raise TradingBoundaryError('paper_order_budget_unverified') from error
    if committed + gross > budget:
        raise TradingBoundaryError('paper_order_budget_exceeded')


def _paper_headers():
    creds, blocked = _resolve_paper_creds(None, None)
    if blocked or not creds or creds.paper_trading_url != DEFAULT_PAPER_TRADING_URL:
        raise TradingBoundaryError('paper_order_credentials_unavailable')
    return _auth_headers(creds)


def submit_opening_order(project_id, deck_id, card_id, symbol, quantity, limit_price, request_id,
                         *, get=_default_get, post=_post_order):
    symbol = symbol.strip().upper()
    if not _EQUITY.fullmatch(symbol) or type(quantity) is not int or quantity < 1:
        raise TradingBoundaryError('paper_order_invalid_equity_quantity')
    try:
        price = Decimal(limit_price)
        if not price.is_finite() or price <= 0:
            raise ValueError
        tick = Decimal('.01') if price >= 1 else Decimal('.0001')
        if price != price.quantize(tick):
            raise ValueError
        price = price.quantize(tick)
    except (InvalidOperation, ValueError, TypeError) as error:
        raise TradingBoundaryError('paper_order_invalid_limit_price') from error
    if not paper_order_enabled(project_id):
        raise TradingBoundaryError('paper_order_project_not_configured')
    client_id = _order_id(project_id, deck_id, card_id, request_id)
    headers = _paper_headers()
    order = dict(symbol=symbol, qty=str(quantity), limit_price=format(price,'f'), side='buy', type='limit',
                 time_in_force='opg', extended_hours=False, client_order_id=client_id)
    expected = (symbol, quantity, price)
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        require_trading_card(cursor, project_id, deck_id, card_id)
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                       (json.dumps(['paper-opening-order',project_id]),))
        try:
            existing = _get_order(get, headers, client_id)
            if existing is not None:
                return _receipt(existing, client_id, expected)
            _ensure_new_opening_order(get, headers, symbol, quantity * price)
        except TradingBoundaryError:
            raise
        except (HTTPError, URLError, OSError, ValueError) as error:
            raise TradingBoundaryError('paper_order_precheck_unavailable') from error
        try:
            return _receipt(post(DEFAULT_PAPER_TRADING_URL + '/v2/orders', headers, order),
                            client_id, expected)
        except TradingBoundaryError:
            raise
        except (HTTPError, URLError, OSError, ValueError) as error:
            try:
                existing = _get_order(get, headers, client_id)
            except (HTTPError, URLError, OSError, ValueError):
                existing = None
            if existing is not None:
                return _receipt(existing, client_id, expected)
            raise TradingBoundaryError('paper_order_acknowledgement_unconfirmed:' + client_id) from error


def read_opening_order(project_id, deck_id, card_id, request_id, *, get=_default_get):
    if not paper_order_enabled(project_id):
        raise TradingBoundaryError('paper_order_project_not_configured')
    client_id = _order_id(project_id, deck_id, card_id, request_id)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        require_trading_card(cursor, project_id, deck_id, card_id)
    try:
        order = _get_order(get, _paper_headers(), client_id)
    except (HTTPError, URLError, OSError, ValueError) as error:
        raise TradingBoundaryError('paper_order_readback_unavailable') from error
    return _receipt(order, client_id) if order is not None else dict(mode=MODE,clientOrderId=client_id,status='not_found')
