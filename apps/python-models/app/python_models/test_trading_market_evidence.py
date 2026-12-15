# Entity: Trading
# Relationship: Verifies dated option levels, quote availability in the chain, and quote-inferred equity flow.

from datetime import date

from app.python_models import trading_market_evidence as evidence


def test_options_keep_source_contracts_and_discard_stale_interest(monkeypatch):
    common = dict(underlying_symbol='SPY', expiration_date='2026-11-27', open_interest_date='2026-11-20',
                  open_interest='91', strike_price='768', multiplier='100', type='call')
    monkeypatch.setattr(evidence.alpaca, 'read_option_open_interest', lambda *_a, **_kw: dict(
        status='available', fetchedAt='2026-11-21T21:00:00Z', rows=[
            dict(common, symbol='a'), dict(common, symbol='b'), dict(common, symbol='b'),
            dict(common, symbol='stale', open_interest_date='2026-10-01'),
            dict(common, symbol='other', underlying_symbol='SPX')]))
    monkeypatch.setattr(evidence.alpaca, 'read_indicative_option_snapshots', lambda _: dict(
        fetchedAt='2026-11-21T21:00:00Z',rows={
            'a':dict(latestQuote={'t':'2026-11-20T21:00:00Z'},greeks={'gamma':.01},impliedVolatility=.2),
            'b':dict(latestQuote={'t':'2026-10-01T21:00:00Z'},greeks={'gamma':.01})}))
    result = evidence.option_levels('SPY', 765, date(2026, 11, 21))
    assert result['status'] == 'available'
    assert len(result['levels']) == 1
    level = result['levels'][0]
    assert (level['label'], level['price'], level['openInterest']) == ('Call open interest', 768, 182)
    assert [row['contract'] for row in level['contributors']] == ['a','b']
    assert level['gammaCoverage'] == 1
    assert level['grossGammaUsdPer1pct'] == .01 * 91 * 100 * 765**2 * .01


def test_gamma_ranks_covered_strikes_independently_and_retains_expiration_evidence(monkeypatch):
    common = dict(underlying_symbol='SPY', expiration_date='2026-11-27', open_interest_date='2026-11-20',
                  multiplier='100', type='call')
    contracts=[dict(common,symbol=str(i),strike_price=str(760+i),open_interest=str(10-i)) for i in range(3)]
    contracts.append(dict(contracts[2],symbol='p',type='put'))
    monkeypatch.setattr(evidence.alpaca,'read_option_open_interest',lambda *a,**k:
                        dict(status='available',fetchedAt='2026-11-21T21:00:00Z',rows=contracts))
    monkeypatch.setattr(evidence.alpaca,'read_indicative_option_snapshots',lambda ids:
                        dict(fetchedAt='2026-11-21T21:00:00Z',rows={k:dict(
                            latestQuote={'t':'2026-11-20T21:00:00Z'},
                            greeks={'gamma':.3 if k=='2' else .01,'delta':-.2 if k=='p' else .2}) for k in ids}))
    snapshot=evidence.option_levels('SPY',765,date(2026,11,21))
    assert snapshot['levels'][0]['price']==760
    assert snapshot['gammaLevels'][0]['price']==762
    assert snapshot['gammaLevels'][-1]['contributors'][0]['delta']==-.2
    assert snapshot['gammaLevels'][-1]['grossGammaUsdPer1pct']>0
    assert snapshot['gammaLevels'][0]['contributors'][0]['expires']=='2026-11-27'
    assert snapshot['zeroGamma'] is None and snapshot['dealerPositioning']=='unavailable'


def test_option_chain_keeps_listed_contracts_with_missing_or_crossed_quotes(monkeypatch):
    common = dict(underlying_symbol='RDW', expiration_date='2026-12-18', strike_price='5.50', multiplier='100')
    monkeypatch.setattr(evidence.alpaca, 'read_option_open_interest', lambda *_a, **_kw: dict(
        status='available', rows=[dict(common, symbol='RDW261218C00005500', type='call'),
                                 dict(common, symbol='RDW261218P00005500', type='put')]))
    monkeypatch.setattr(evidence.alpaca, 'read_indicative_option_snapshots', lambda _: dict(
        fetchedAt='2026-11-22T05:00:00Z', rows={
            'RDW261218C00005500': dict(latestQuote={'t': '2026-11-20T21:00:00Z', 'bp': 0.6, 'ap': 0.5},
                                      greeks={'gamma': .05})}))
    chain = evidence.option_chain('RDW', 5.65, date(2026, 11, 22))
    assert chain['expiry'] == '2026-12-18'
    assert [row['right'] for row in chain['contracts']] == ['call', 'put']
    assert all('bid' not in row and 'ask' not in row for row in chain['contracts'])


def test_tape_never_uses_same_time_quote_and_keeps_unclassified_volume(monkeypatch):
    trades = [dict(t=f'2026-11-20T15:00:0{i}Z', x='V', i=i, p=price, s=10, c=['@'])
              for i,price in enumerate((100.2,100.2,100.0,100.1))]
    quotes = [dict(t='2026-11-20T15:00:00Z',bp=100,ap=100.2),
              dict(t='2026-11-20T15:00:02Z',bp=100,ap=100.2)]
    monkeypatch.setattr(evidence.alpaca, 'read_equity_tape', lambda *_a, **_kw: dict(
        trades=dict(status='available',rows=trades), quotes=dict(status='available',rows=quotes)))
    result = evidence.candle_tape('SPY','iex','2026-11-20T15:00:00Z','2026-11-20T15:01:00Z')
    assert result['totals'] == dict(volume=40.,buy=10.,sell=10.,unclassified=20.)
    assert result['delta'] == 0 and result['classifiedShare'] == .5
    assert sum(row['volume'] for row in result['footprint']) == 40
