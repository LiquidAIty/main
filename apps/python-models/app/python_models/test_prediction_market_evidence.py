# Entity: Trading
# Relationship: Verifies the read-only prediction market projection and its explicit unavailable states.

import httpx
import pytest

from app.python_models import prediction_market_evidence as events


def test_event_and_exact_slug_preserve_rules_without_inventing_quote_time(monkeypatch):
    market = {'id': '123', 'slug': 'test-event', 'question': 'Will the event occur?', 'active': True,
              'closed': False, 'outcomes': '["Yes","No"]', 'outcomePrices': '["0.24","0.76"]',
              'bestBid': 0.23, 'bestAsk': 0.25, 'description': 'Resolve from the public announcement.',
              'updatedAt': '2026-11-22T12:00:00Z'}
    urls = []

    def fetch(url, **kwargs):
        urls.append(url)
        body = {'events': [{'slug': 'test-series', 'markets': [market]}]} if 'public-search' in url else market
        return httpx.Response(200, request=httpx.Request('GET', url), json=body)

    events._read.cache_clear()
    monkeypatch.setattr(events.httpx, 'get', fetch)
    search = events.read_event_markets(query='test announcement')
    same = events.read_event_markets(market_slug=search['markets'][0]['marketSlug'])
    first = same['markets'][0]
    assert first['marketId'] == '123' and first['resolutionRules'] == market['description']
    assert first['outcomes'][0] == {'outcome': 'Yes', 'indicativePrice': 0.24}
    assert first['quoteTimestamp'] is None and first['quoteStatus'] == 'indicative_unverified_time'
    assert first['providerUpdatedAt'] == market['updatedAt'] and same['readOnly']
    assert urls == ['https://gamma-api.polymarket.com/public-search', 'https://gamma-api.polymarket.com/markets/slug/test-event']


@pytest.mark.parametrize(('status', 'payload', 'expected'), [(200, {'events': []}, 'no_market_found'),
                                                             (503, {}, 'provider_unavailable')])
def test_absent_market_and_provider_error_are_distinct(monkeypatch, status, payload, expected):
    events._read.cache_clear()
    monkeypatch.setattr(events.httpx, 'get', lambda url, **kwargs: httpx.Response(status,
        request=httpx.Request('GET', url), json=payload))
    result = events.read_event_markets(query='specific unavailable catalyst')
    assert result['status'] == expected and result['markets'] == []


def test_history_uses_exact_outcome_tokens_and_discards_invalid_prices(monkeypatch):
    market = {"id":"123","slug":"actual-market","question":"Will it happen?","active":True,"closed":False,
              "outcomes":'["Yes","No"]',"outcomePrices":'["0.4","0.6"]',"clobTokenIds":'["100","200"]'}
    tokens = []

    def fetch(url, *, params=None, **kwargs):
        if url.startswith("https://clob.polymarket.com/"):
            tokens.append(params["market"])
            price = 0.4 if params["market"] == "100" else 0.6
            body = {"history":[{"t":1700000000,"p":price},{"t":1700000900,"p":4}]}
        else:
            body = market
        return httpx.Response(200, request=httpx.Request("GET",url), json=body)

    events._read.cache_clear()
    events._price_points.cache_clear()
    monkeypatch.setattr(events.httpx, "get", fetch)
    result = events.read_event_markets(market_slug="actual-market", include_history=True)["markets"][0]["priceHistory"]
    assert tokens == ["100","200"] and result["status"] == "available"
    assert [(row["outcome"],row["points"][0]["value"],len(row["points"])) for row in result["series"]] == [
        ("Yes",0.4,1),("No",0.6,1)]


def test_subject_scope_excludes_unrelated_and_expired_contracts(monkeypatch):
    def market(slug, question, **details):
        return {"id":slug,"slug":slug,"question":question,"active":True,"closed":False,**details}

    rows = [market("solar-active","Will First Solar reach its shipment target?"),
            market("solar-expired","Will First Solar reach its 2023 target?",endDate="2023-12-31T00:00:00Z"),
            market("solar-closed","Will First Solar meet the earlier target?",closed=True),
            market("oil-active","Will crude oil reach its price target?")]
    events._read.cache_clear()
    monkeypatch.setattr(events.httpx,"get",lambda url,**kwargs:httpx.Response(200, request=httpx.Request("GET",url),
        json={"events":[{"slug":"market-research","markets":rows}]}))
    active=events.read_event_markets(query="First Solar",subject="First Solar",scope="active",include_history=True)
    history=events.read_event_markets(query="First Solar",subject="First Solar",scope="historical",include_history=True)
    assert [row["marketSlug"] for row in active["markets"]] == ["solar-active"]
    assert [row["marketSlug"] for row in history["markets"]] == ["solar-closed"]
