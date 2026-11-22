# Entity: Trading
# Relationship: Verifies paper order scope, principal limits, and exact broker acknowledgement recovery with controlled broker responses.

from contextlib import nullcontext
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from uuid import uuid4

import pytest

from app.python_models import trading_paper_orders as paper
from app.python_models.trading_contract import TradingBoundaryError


class Broker:
    def __init__(self):
        self.orders = {}
        self.positions = []
        self.posts = 0
        self.lose_acknowledgement = False
        self.base = paper.DEFAULT_PAPER_TRADING_URL

    def get(self,url,headers):
        assert url.startswith(self.base + '/')
        route = urlparse(url)
        if route.path == '/v2/orders:by_client_order_id':
            existing = self.orders.get(route.query.split('=')[1])
            if existing:
                return existing
            raise HTTPError(url,404,'No order',None,None)
        if route.path.startswith('/v2/assets/'):
            return dict(symbol=route.path.rsplit('/',1)[1],tradable=True,**{'class':'us_equity'})
        if route.path.startswith('/v2/positions/'):
            raise HTTPError(url,404,'No position',None,None)
        if route.path == '/v2/orders':
            return list(self.orders.values())
        if route.path == '/v2/positions':
            return self.positions
        raise AssertionError(url)

    def post(self,url,headers,body):
        assert url == self.base+'/v2/orders'
        assert (body['side'],body['type'],body['time_in_force'],body['extended_hours']) == ('buy','limit','opg',False)
        self.posts += 1
        order = dict(body,id=str(uuid4()),filled_qty='0',status='accepted')
        self.orders[body['client_order_id']] = order
        if self.lose_acknowledgement:
            raise URLError('Connection dropped after acceptance.')
        return order

    def submit(self, key, symbol='RKLB', quantity=2, limit='50.25'):
        return paper.submit_opening_order('space','deck','trader',symbol,quantity,limit,key,
                                          get=self.get,post=self.post)


@pytest.fixture
def broker(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    cursor = Mock()
    connection = SimpleNamespace(cursor=lambda **_:nullcontext(cursor))
    monkeypatch.setattr(paper,'connect_postgres',lambda **_:nullcontext(connection))
    monkeypatch.setattr(paper,'require_trading_card',lambda *_args:None)
    credentials = SimpleNamespace(key_id='test',secret_key='test',paper_trading_url=paper.DEFAULT_PAPER_TRADING_URL)
    monkeypatch.setattr(paper,'_resolve_paper_creds',lambda *_:(credentials,None))
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID','space')
    monkeypatch.setenv('ALPACA_PAPER_ORDER_BUDGET_USD','2500')
    return Broker()


def test_opening_order_readback_and_exact_retry_after_lost_acknowledgement(broker):
    key = str(uuid4())
    broker.lose_acknowledgement = True
    first = broker.submit(key)
    assert first['mode']=='paper' and first['status']=='accepted' and first['filledQuantity']==0
    assert broker.submit(key)==first
    assert paper.read_opening_order('space','deck','trader',key,get=broker.get)==first
    assert broker.posts==1
    with pytest.raises(TradingBoundaryError,match='idempotency_conflict'):
        broker.submit(key,limit='51')
    simulated = broker.orders[first['clientOrderId']]
    simulated.update(status='filled', filled_qty='2', filled_avg_price='50.15', filled_at='2026-11-23T14:30:00Z')
    filled = paper.read_opening_order('space','deck','trader',key,get=broker.get)
    assert (filled['orderId'], filled['status'], filled['filledQuantity'], filled['averageFillPrice']) == (
        first['orderId'], 'filled', 2, '50.15')
    assert broker.posts==1


def test_pending_order_conflict_and_portfolio_ceiling(broker):
    with pytest.raises(TradingBoundaryError,match='invalid_equity_quantity'):
        broker.submit(str(uuid4()),symbol='RKLB261218P00045000')
    broker.submit(str(uuid4()),quantity=20,limit='40')
    with pytest.raises(TradingBoundaryError,match='already_pending'):
        broker.submit(str(uuid4()))
    broker.positions=[{'cost_basis':'750'}]
    with pytest.raises(TradingBoundaryError,match='budget_exceeded'):
        broker.submit(str(uuid4()),symbol='RDW',quantity=100,limit='10')
    assert broker.posts==1


def test_cannot_reach_live_or_unscoped_endpoint(broker,monkeypatch):
    key = str(uuid4())
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID','another-project')
    with pytest.raises(TradingBoundaryError,match='project_not_configured'):
        broker.submit(key)
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID','space')
    from types import SimpleNamespace
    monkeypatch.setattr(paper,'_resolve_paper_creds',lambda *_:(SimpleNamespace(paper_trading_url='https://api.alpaca.markets'),None))
    with pytest.raises(TradingBoundaryError,match='credentials_unavailable'):
        broker.submit(key)
    assert broker.posts==0 and not broker.orders
