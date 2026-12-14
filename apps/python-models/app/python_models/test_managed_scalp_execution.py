"""Deterministic paper quotes and broker fill receipts for the production scalp strategy."""
# Entity: Trading
# Relationship: Verifies the managed scalp's signed execution decisions, partial-fill protection, capital occupation and session exits using labeled fixtures.

from datetime import datetime, timedelta
import json
from zoneinfo import ZoneInfo

import pytest

from app.python_models.counttrader import CountTraderSettings
from app.python_models.managed_scalp import ManagedScalp


NY = ZoneInfo('America/New_York')
OPEN = datetime(2026, 11, 23, 9, 30, tzinfo=NY)
START = OPEN + timedelta(minutes=30)


def assignment(side, *, budget=2_000, session_close=OPEN + timedelta(hours=6, minutes=30), **settings):
    configuration = CountTraderSettings(
        **{'short_opening_scalp': True, 'scalp_budget': budget, 'allow_short_scalps': True,
           'scalp_mode': 'trend-deviation',
           'scalp_initial_stop': 'fixed', 'scalp_fixed_stop_fraction': .015,
           'scalp_trailing_stop': 'fixed', 'scalp_touch_atr_fraction': .2, **settings}
    )
    return ManagedScalp(configuration, side=side, session_open=OPEN, session_close=session_close,
                        assignment_id='paper-fixture-assignment', budget=budget)


def observe(scalp, seconds, price, **changes):
    context = {'reference': 100., 'atr': 1., 'buying_power': 100_000., 'shortable': True, **changes}
    return scalp.observe(START + timedelta(seconds=seconds), price, **context)


def fill(scalp, command, count, price, seconds, fee=0.):
    return scalp.fill('fixture-' + command['stage'], command['stage'], count, price, fee,
                      now=START + timedelta(seconds=seconds))


@pytest.mark.parametrize('side', [1, -1], ids=['bullish', 'bearish'])
def test_first_adverse_touch_partial_fills_second_touch_and_third_exit(side):
    scalp = assignment(side)
    first_price, second_price = 100 - side * .30, 100 - side * .32
    opening = observe(scalp, 0, first_price)
    assert (opening['kind'], opening['stage'], opening['touch']) == ('entry', 'opening-scalp', 1)
    assert scalp.exit_at == START + timedelta(minutes=5)
    assert opening['quantity'] >= 2
    assert opening['quantity'] * first_price <= scalp.budget * scalp.cfg.scalp_first_fraction
    assert scalp.protection()['quantity'] == 0

    partial = fill(scalp, opening, 1, first_price, 1, .05)
    assert partial['quantity'] == 1 and side * (first_price - partial['stop']) > 0
    assert fill(scalp, opening, 1, first_price, 1, .05) == partial
    observed = fill(scalp, opening, opening['quantity'], first_price, 2, .10)
    assert observed['quantity'] == opening['quantity']
    assert observe(scalp, 3, first_price - side * .02)['kind'] == 'none'
    assert scalp.touches == 1
    assert observe(scalp, 4, 100.)['kind'] == 'none'

    add = observe(scalp, 5, second_price)
    assert (add['kind'], add['stage'], add['touch']) == ('entry', 'scalp-add', 2)
    assert scalp.exit_at == START + timedelta(minutes=10)
    assert side * (add['stop'] - partial['stop']) >= 0
    assert opening['quantity'] * first_price + add['quantity'] * second_price <= scalp.budget
    additional = fill(scalp, add, add['quantity'], second_price, 6, .10)
    expected_qty = opening['quantity'] + add['quantity']
    expected_basis = (opening['quantity'] * first_price + add['quantity'] * second_price) / expected_qty
    assert additional['quantity'] == expected_qty
    assert additional['weightedEntry'] == pytest.approx(expected_basis)
    assert additional['openRisk'] <= scalp.loss_limit

    observe(scalp, 7, 100.)
    close = observe(scalp, 8, second_price)
    assert (close['kind'], close['stage'], close['touch'], close['quantity']) == (
        'exit', 'scalp-third-touch', 3, expected_qty)
    assert not scalp.closed
    reduced = fill(scalp, close, 1, second_price, 10, .05)
    assert reduced['quantity'] == expected_qty - 1 and reduced['stop'] is not None
    closed = fill(scalp, close, expected_qty, second_price, 11, .10)
    assert scalp.closed and closed['quantity'] == 0 and closed['stop'] is None
    assert closed['realizedNet'] == pytest.approx(side * expected_qty * (second_price - expected_basis) - .30)
    assert closed['investedDollarDays'] == pytest.approx((first_price + 4 * opening['quantity'] * first_price
        + 4 * expected_qty * expected_basis + (expected_qty - 1) * expected_basis) / 86_400)
    assert observe(scalp, 12, second_price)['kind'] == 'none'


@pytest.mark.parametrize('side', [1, -1], ids=['bullish', 'bearish'])
@pytest.mark.parametrize('mode', ['volatility', 'structural', 'profit', 'hybrid'])
def test_live_ratcheting_preserves_executable_side_and_stops_on_cross(side, mode):
    scalp = assignment(side, scalp_initial_stop='atr', scalp_trailing_stop=mode)
    price = 100 - side * .30
    entry = observe(scalp, 0, price)
    assert side * (price - entry['stop']) == pytest.approx(1., abs=.011)
    protected = fill(scalp, entry, entry['quantity'], price, 1)
    favorable = price + 2 * side
    quote = observe(scalp, 2, favorable, levels=(favorable - .25 * side,), bid=favorable-.02, ask=favorable+.02)
    assert quote['kind'] == 'protect' and quote['quantity'] == protected['quantity']
    executable = favorable - side * .02
    assert side * (executable - quote['stop']) > 0 and side * (quote['stop'] - protected['stop']) > 0
    prior_stop = quote['stop']
    observe(scalp, 3, favorable - side * .04, levels=(price - side * 3,), atr=3.)
    assert side * (scalp.stop - prior_stop) >= 0
    triggered = observe(scalp, 4, scalp.stop - side * .03)
    assert (triggered['kind'], triggered['stage'], triggered['quantity']) == ('exit', 'trailing-stop', protected['quantity'])


@pytest.mark.parametrize('side', [1, -1], ids=['bullish', 'bearish'])
@pytest.mark.parametrize(('seconds', 'conviction', 'reason'), [
    (300, True, 'scalp-candle-end'), (1800, True, 'scalp-cutoff'), (6, False, 'scalp-conviction-failure')])
def test_observed_terminal_conditions_close_only_filled_exposure(side, seconds, conviction, reason):
    scalp = assignment(side)
    price = 100 - side * .30
    opening = observe(scalp, 0, price)
    fill(scalp, opening, 2, price, 1)
    close = observe(scalp, seconds, price, conviction=conviction)
    assert (close['kind'], close['stage'], close['quantity']) == ('exit', reason, 2)
    scalp.settle('opening-scalp')
    receipt = fill(scalp, close, 2, price, seconds + 1)
    assert receipt['quantity'] == 0 and scalp.closed


@pytest.mark.parametrize('side', [1, -1], ids=['bullish', 'bearish'])
def test_first_fill_and_exit_fees_apply_to_same_episode_after_closure(side):
    scalp = assignment(side)
    first = 100 - .30 * side
    command = observe(scalp, 0, first)
    quantity = command['quantity']
    fill(scalp, command, quantity, first, 1, .10)
    close = observe(scalp, 300, first)
    fill(scalp, close, quantity, first, 301, .10)
    updated = fill(scalp, command, quantity, first, 302, .25)
    assert scalp.closed and updated['quantity'] == 0
    assert updated['realizedNet'] == pytest.approx(-.35)
    assert fill(scalp, command, quantity, first, 302, .25) == updated


@pytest.mark.parametrize('side', [1, -1], ids=['bullish', 'bearish'])
def test_pending_remainder_and_add_share_only_the_reserved_scalp_budget(side):
    scalp = assignment(side)
    price = 100 - .30 * side
    first = observe(scalp, 0, price)
    fill(scalp, first, 1, price, 1)
    observe(scalp, 2, 100.)
    second = observe(scalp, 3, price)
    assert second['kind'] in ('entry', 'cancel')
    if second['kind'] == 'cancel':
        scalp.settle('opening-scalp')
        second = observe(scalp, 4, price)
    assert second['kind'] == 'entry' and second['stage'] == 'scalp-add'
    assert (first['quantity'] + second['quantity']) * price <= scalp.budget
    assert side * (second['stop'] - first['stop']) >= 0


def test_short_requires_eligibility_and_entries_require_actual_buying_power():
    assert observe(assignment(-1), 0, 100.30, shortable=False)['kind'] == 'none'
    assert observe(assignment(1), 0, 99.70, buying_power=0.)['kind'] == 'none'
    assert observe(assignment(1), 1800, 99.70)['kind'] != 'entry'


def overlay():
    configuration = CountTraderSettings(short_opening_scalp=True, scalp_budget=3_000.)
    assert configuration.scalp_mode == 'bullish-pullback-short'
    assert (configuration.scalp_first_fraction, configuration.scalp_add_fraction) == pytest.approx((2/3, 1/3))
    return ManagedScalp(configuration, side=-1, primary_side=1, session_open=OPEN,
                        session_close=OPEN + timedelta(hours=6, minutes=30), assignment_id='hedge-fixture')


def restart(scalp):
    return ManagedScalp.restore(scalp.cfg, json.loads(json.dumps(scalp.snapshot())))


@pytest.mark.parametrize('side', [1, -1])
def test_exchange_close_buffer_survives_restart_with_partial_exposure(side):
    scalp = assignment(side, session_close=START + timedelta(minutes=34))
    first = observe(scalp, 0, 100 - .30 * side)
    assert first['kind'] != 'entry'  # The planned five-minute exit would miss the deadline.
    scalp = assignment(side, session_close=START + timedelta(minutes=36))
    first = observe(scalp, 0, 100 - .30 * side)
    assert first['kind'] == 'entry'
    fill(scalp, first, 1, 100 - .30 * side, 1)
    scalp = restart(scalp)
    assert scalp.cutoff == START + timedelta(minutes=6)
    close = observe(scalp, 360, 100 - .30 * side)
    assert (close['kind'], close['stage'], close['quantity']) == ('exit', 'scalp-cutoff', 1)


@pytest.mark.parametrize('hours', [3.5, 6.5], ids=['13:00-close', '16:00-close'])
def test_existing_opening_cutoff_stays_earlier(hours):
    scalp = assignment(-1, session_close=OPEN + timedelta(hours=hours))
    assert restart(scalp).cutoff == START + timedelta(minutes=30)


@pytest.mark.parametrize('strategy, close_hour, hour, minute, stage', [
    ('opening', 0, 10, 15, 'scalp-cutoff'),
    ('midday', 13, 12, 30, 'midday-harvest'),
    ('harvest_runner', 13, 12, 30, 'runner-cutoff'),
    ('midday', 16, 13, 30, 'midday-harvest'),
    ('harvest_runner', 16, 14, 30, 'runner-cutoff'),
])
def test_paper_restart_uses_exchange_deadline_for_existing_exposure(monkeypatch, strategy, close_hour, hour, minute, stage):
    from types import SimpleNamespace as Record
    from unittest.mock import Mock
    from app.python_models import paper_scalp

    long = strategy != 'opening'
    scalp = assignment(1) if long else overlay()
    first = observe(scalp, 0, 99.70)
    fill(scalp, first, 1, 99.70, 1)
    now = START.replace(hour=hour, minute=minute)
    close_at = OPEN.replace(hour=close_hour, minute=0) if long else now + timedelta(minutes=30)
    if long:
        scalp.cutoff = close_at - timedelta(minutes=5)  # Legacy saved exposure.
    api = Mock()
    api.get_account.return_value = Record(id='fixture')
    api.get_clock.return_value = Record(next_close=close_at, is_open=True)
    observer = Record(broker=Record(is_paper=True, api=api))
    monkeypatch.setattr(paper_scalp, '_reconcile', Mock())
    observation = Mock(return_value=None)
    monkeypatch.setattr(paper_scalp, '_observation', observation)
    monkeypatch.setattr(paper_scalp, '_protect', Mock())
    close = Mock()
    monkeypatch.setattr(paper_scalp, '_close', close)
    saved = dict(assignmentId=scalp.id, session=OPEN.date().isoformat(), budgetUsd=scalp.budget,
                 scalpOrders=[], scalpState=scalp.snapshot())
    saved['strategy'] = strategy
    manage = paper_scalp.manage_paper_long if long else paper_scalp.manage_paper_scalp
    result = manage(saved, observer, symbol='SPY', available_cash=0, now=now, stale_seconds=5)
    close.assert_called_once()
    assert result['scalpState']['closing'] == stage
    assert result['scalpState']['cutoff'] == now.isoformat()
    assert result['openQuantity'] == 1  # Routing an exit is not confirmation of a fill.
    observation.assert_not_called()


def test_default_short_overlay_uses_two_bullish_pullbacks_and_lowers_actual_short_stop():
    scalp = overlay()
    assert observe(scalp, 0, 99.70, pullback_valid=False)['kind'] == 'none'
    first = observe(scalp, 1, 99.70)
    assert (first['kind'], first['stage'], first['touch']) == ('entry', 'opening-scalp', 1)
    assert first['sizing']['availableCash'] == pytest.approx(2_000)
    fill(scalp, first, first['quantity'], 99.70, 2)
    protected = observe(scalp, 300, 99.20)
    assert protected['kind'] == 'protect'
    scalp.confirm_protection(first['quantity'], protected['stop'])
    observe(scalp, 301, 99.55)
    second = observe(scalp, 302, 99.27, levels=(99.65,))
    assert (second['kind'], second['stage']) == ('entry', 'scalp-add')
    assert second['sizing']['availableCash'] == pytest.approx(1_000)
    assert first['quantity'] > second['quantity'] > 0
    assert 99.27 < second['stop'] < protected['stop']
    assert scalp.exit_at == START + timedelta(minutes=10)
    fill(scalp, second, second['quantity'], 99.27, 303)
    scalp = restart(scalp)
    observe(scalp, 304, 99.55)
    third = observe(scalp, 305, 99.27)
    assert (third['kind'], third['stage'], scalp.entries) == ('exit', 'scalp-third-touch', 2)
    assert third['quantity'] == first['quantity'] + second['quantity']


def test_post_flat_second_entry_and_single_release_survive_recovery():
    scalp = overlay()
    first = observe(scalp, 0, 99.70)
    quantity = first['quantity']
    fill(scalp, first, quantity, 99.70, 1)
    protected = observe(scalp, 4, 98.40, levels=(98.72,))
    assert protected['kind'] == 'protect' and protected['stop'] < first['stop']
    scalp.confirm_protection(quantity, protected['stop'])
    close = observe(scalp, 6, 98.80)
    assert close['kind'] == 'exit' and close['stage'] == 'trailing-stop'
    fill(scalp, close, quantity-1, 98.80, 7)
    assert not scalp.transfers and scalp.quantity == 1
    fill(scalp, close, quantity, 98.80, 8)
    assert scalp.quantity == 0 and len(scalp.transfers) == 1
    assert scalp.transfers[0]['status'] == 'awaiting-qualified-long'
    assert scalp.transfers[0]['releasedUsd'] == pytest.approx(quantity * (99.70 + .90))
    scalp = restart(scalp)
    fill(scalp, close, quantity, 98.80, 8)
    assert len(scalp.transfers) == 1 and scalp.entries == 1
    observe(scalp, 300, 99.15)
    second = observe(scalp, 310, 98.80)
    assert second['kind'] == 'entry' and second['stage'] == 'scalp-add'
    fill(scalp, second, second['quantity'], 98.80, 311)
    assert scalp.entries == 2 and scalp.transfers[0]['status'] == 'awaiting-qualified-long'
    cutoff = observe(scalp, 1800, 98.80)
    assert cutoff['kind'] == 'exit' and cutoff['stage'] == 'scalp-cutoff'
    fill(scalp, cutoff, second['quantity'], 98.80, 1801)
    assert scalp.closed and scalp.quantity == 0 and len(scalp.transfers) == 2
    assert {item['id'] for item in scalp.transfers} == {'hedge-fixture/reverse/1', 'hedge-fixture/reverse/2'}
    scalp = restart(scalp)
    assert observe(scalp, 1802, 98.40)['kind'] == 'none' and scalp.entries == 2


@pytest.mark.parametrize(('market', 'working', 'reason'), [(99.70, True, 'profit'), (99.37, False, 'protection')])
def test_losing_first_or_unconfirmed_ratchet_blocks_the_second_risk(market, working, reason):
    scalp = overlay()
    opening = observe(scalp, 0, 99.70)
    fill(scalp, opening, opening['quantity'], 99.70, 1, .30)
    ratchet = observe(scalp, 2, 99.20)
    if working:
        scalp.confirm_protection(opening['quantity'], ratchet['stop'])
    observe(scalp, 3, market+.30)
    denied = observe(scalp, 4, market)
    assert (denied['kind'],denied['stage'],scalp.entries) == ('none','scalp-second-risk-unqualified',1)
    if reason == 'profit':
        assert denied['firstNet'] < 0
    else:
        assert denied['firstNet'] > 0 and denied['workingProtection'] is False


def test_failed_primary_closes_without_a_long_reversal_or_new_short():
    scalp = overlay()
    first = observe(scalp, 0, 99.70)
    fill(scalp,first,first['quantity'],99.70,1)
    exit_order = observe(scalp,2,99.65,conviction=False)
    assert exit_order['stage'] == 'scalp-conviction-failure'
    fill(scalp,exit_order,first['quantity'],99.65,3)
    assert scalp.closed and not scalp.transfers
    assert observe(restart(scalp),4,99.30)['kind'] == 'none'


def test_hard_cutoff_overrides_a_triggered_stop_after_only_a_partial_broker_fill():
    scalp=overlay()
    first=observe(scalp,0,99.70)
    fill(scalp,first,first['quantity'],99.70,1)
    observed_stop=observe(scalp,2,first['stop']+.03)
    assert observed_stop['kind']=='exit' and observed_stop['stage']=='initial-stop'
    fill(scalp,observed_stop,first['quantity']-1,first['stop']+.04,3)
    assert scalp.quantity==1 and not scalp.closed and not scalp.transfers
    restored=restart(scalp)
    backup=observe(restored,1800,first['stop']+.05)
    assert backup['stage']=='scalp-cutoff' and backup['quantity']==1
    fill(restored,backup,1,first['stop']+.05,1801)
    assert restored.closed and restored.quantity==0
def test_restored_prepared_short_is_rechecked_with_working_stop_gap_fees_and_realized_loss(monkeypatch):
    from datetime import datetime,timedelta,timezone
    from types import SimpleNamespace as Record
    from app.python_models import paper_scalp
    from unittest.mock import Mock

    when=datetime.now(timezone.utc)
    prior=dict(stage='scalp-add',quantity=10,limitPrice=100,expiresAt=(when+timedelta(minutes=1)).isoformat())
    assignment=dict(exitPlan={'gapAllowanceBps':100,'feeBpsPerSide':10,'additionalCostAllowanceUsd':1},
        executionRiskPolicy={'assignmentBudgetUsd':1000,'maxPlanLossPercent':2,'permittedLossUsd':20},
        lastExecutableQuote={'bid':99.98,'ask':100},scalpPrepared=prior,
        scalpOrders=[dict(orderType='trailing_stop',status='new',stopPrice=101,side='buy',quantity=8,filledQuantity=0)])
    episode=Record(side=-1,stop=101.,protected_stop=101.,protected_quantity=8,quantity=8,
        weighted_entry=100.,entry_fees=.8,net=-2.,loss_limit=20.,cfg=Record(fee_rate=.001),
        pending={'scalp-add':10},pending_prices={'scalp-add':100.},settle=Mock())
    order=Mock()
    monkeypatch.setattr(paper_scalp,'_order',order)
    assert paper_scalp._submit_prepared(assignment,object(),episode,when,True)
    order.assert_not_called()
    episode.settle.assert_called_once_with('scalp-add')
    risk=assignment['riskAdmission']
    assert risk['status']=='blocked' and risk['permittedLossUsd']==20 and risk['quantity']==0
    assert risk['confirmedPositionRiskUsd']>17 and risk['consumedLossUsd']==3 and risk['requestedQuantity']==10
    assert risk['maximumRealizedLossUsd'] is None and risk['gapBeyondStop']=='uncapped'
