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
