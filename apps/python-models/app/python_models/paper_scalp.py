# Entity: Trading
# Relationship: Reconciles assignment-owned Alpaca paper orders, native working protection and released scalp capital against the selected broker account.
from datetime import datetime, timedelta
from decimal import Decimal
from math import floor
from uuid import NAMESPACE_URL, uuid5

from alpaca.trading.requests import MarketOrderRequest, ReplaceOrderRequest, StopOrderRequest, TrailingStopOrderRequest

from app.python_models import trading_paper_orders as paper
from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_market_snapshot
from app.python_models.counttrader import CountTraderSettings
from app.python_models.managed_scalp import ENTRY_STAGES, NY, ManagedScalp
from app.python_models.trading_contract import TradingBoundaryError


def _client(assignment, stage, serial=0):
    return uuid5(NAMESPACE_URL,f"{assignment['assignmentId']}/{stage}/{serial}").hex


def _date(value):
    return datetime.fromisoformat(str(value).replace('Z','+00:00'))


def _json_receipt(order):
    row = paper._receipt(order)
    for key in ('submittedAt','filledAt'):
        if row.get(key):
            row[key] = str(row[key])
    row['updatedAt'] = str(order.updated_at) if getattr(order,'updated_at',None) else None
    row['highWaterMark'] = float(order.hwm) if getattr(order,'hwm',None) else None
    row['trailPrice'] = float(order.trail_price) if getattr(order,'trail_price',None) else None
    if getattr(order,'commission',None) is not None:
        row['commissionUsd']=float(order.commission)
    return row


def _active(row):
    return row.get('status') not in paper._TERMINAL


def _order(assignment, observer, stage, kind, quantity, *, price=None, replace=None):
    api = observer.broker.api
    book = assignment.setdefault('scalpOrders',[])
    still = next((r for r in reversed(book) if r['stage']==stage and _active(r)), None)
    if still and replace is None:
        return still
    # The revision and client ID are deterministic across a broker success followed by database rollback.
    serial = sum(r['stage']==stage for r in book)
    client_id = _client(assignment,stage,serial)
    symbol = assignment['instrument']
    entry = stage in ENTRY_STAGES
    side = ('sell' if entry else 'buy') if assignment['executionSide']<0 else ('buy' if entry else 'sell')
    known = paper._lookup(api,client_id)
    if known is None:
        if kind=='limit':
            ticket=paper.Ticket(symbol,quantity,side,Decimal(str(price)))
            paper._send(observer,ticket,client_id)
        elif replace:
            fields = dict(qty=quantity, client_order_id=client_id)
            fields['trail' if kind=='trailing_stop' else 'stop_price'] = price
            api.replace_order_by_id(replace['orderId'],order_data=ReplaceOrderRequest(**fields))
        else:
            request=dict(symbol=symbol,qty=quantity,side=side,time_in_force='day',client_order_id=client_id)
            if kind=='stop':
                candidate=StopOrderRequest(**request,stop_price=price)
            elif kind=='trailing_stop':
                candidate=TrailingStopOrderRequest(**request,trail_price=price)
            else:
                candidate=MarketOrderRequest(**request)
            api.submit_order(order_data=candidate)
        known = paper._lookup(api,client_id)
    if known is None:
        raise TradingBoundaryError(f'paper_scalp_order_acknowledgement_unconfirmed:{client_id}')
    receipt = _json_receipt(known)
    if receipt['symbol']!=symbol or receipt['side']!=side or receipt['quantity']!=quantity or receipt['orderType']!=kind:
        raise TradingBoundaryError('paper_scalp_broker_identity_mismatch')
    receipt['stage']=stage
    if assignment.get('lastExecutableQuote'):
        receipt['arrivalQuote']=dict(assignment['lastExecutableQuote'])
    book.append(receipt)
    if replace:
        replace['status']='replaced'
    return receipt


def _reconcile(assignment, episode, api, now):
    changes=[]
    for row in assignment.setdefault('scalpOrders',[]):
        if not _active(row):
            if row.get('filledQuantity') or row['stage'] in episode.pending:
                changes.append(row)
            continue
        broker = paper._lookup(api,row['clientOrderId'])
        if broker is None:
            raise TradingBoundaryError('paper_scalp_acknowledged_order_missing')
        actual = _json_receipt(broker)
        if row['orderId']!=actual['orderId'] or actual['filledQuantity']<row['filledQuantity']:
            raise TradingBoundaryError('paper_scalp_broker_fill_conflict')
        row.update(actual)
        changes.append(row)
    # Confirmations may arrive out of order. Apply cumulative executions in their broker-reported order.
    for row in sorted(changes,key=lambda r:(r.get('filledAt') or r.get('updatedAt') or now.isoformat(), r['stage'] not in ENTRY_STAGES)):
        if row['filledQuantity']:
            stamp = _date(row.get('filledAt') or row.get('updatedAt') or now)
            # Cumulative snapshots can batch several executions. This marks the latest broker observation explicitly.
            if episode.occupied_at is not None:
                stamp = max(stamp,episode.occupied_at)
            average=float(row['averageFillPrice'])
            fee=row.get('commissionUsd')
            row['feeBasis']='reported' if fee is not None else 'configured estimate'
            row['executionFeesUsd']=float(fee) if fee is not None else episode.cfg.fee_rate*row['filledQuantity']*average
            quote=row.get('arrivalQuote')
            if quote and 0<=(stamp-_date(quote['time'])).total_seconds()<=assignment.get('quoteMaxAgeSeconds',0):
                direction=1 if row['side']=='buy' else -1
                midpoint=(quote['bid']+quote['ask'])/2
                row['effectiveSpreadBps']=20000*direction*(average-midpoint)/midpoint
                row['slippageVsExecutableUsd']=direction*(average-(quote['ask'] if direction>0 else quote['bid']))*row['filledQuantity']
            episode.fill(row['orderId'],row['stage'],row['filledQuantity'],average,row['executionFeesUsd'],now=stamp)
        if row['stage'] in ENTRY_STAGES and not _active(row):
            if row['stage'] in episode.pending:
                episode.settle(row['stage'],now=now)
    working_stops=[r for r in changes if _active(r) and r['orderType'] in ('trailing_stop','stop')]
    for row in working_stops:
        if row.get('stopPrice') and episode.quantity:
            broker_stop=float(row['stopPrice'])
            if row['status'] in ('new','accepted','partially_filled'):
                episode.confirm_protection(int(row['quantity']-row['filledQuantity']),broker_stop)
            if episode.stop is None or episode.side*(broker_stop-episode.stop)>0:
                episode.stop=broker_stop
    first=[r for r in assignment['scalpOrders'] if r['stage']==ENTRY_STAGES[0] and r.get('filledQuantity') and r.get('averageFillPrice')]
    if first:
        episode.first_quantity=sum(int(r['filledQuantity']) for r in first)
        episode.first_principal=sum(int(r['filledQuantity'])*float(r['averageFillPrice']) for r in first)


def _protect(assignment, observer, episode, market):
    rows=assignment['scalpOrders']
    working=next((r for r in reversed(rows) if _active(r) and r['orderType'] in ('stop','trailing_stop')),None)
    if not episode.quantity or episode.closing or working and working['status'] in ('pending_replace','pending_cancel'):
        return
    tick = .01 if market>=1 else .0001
    kind='stop' if episode.cfg.scalp_trailing_stop=='fixed' else 'trailing_stop'
    if episode.side*(market-episode.stop)<=0:
        episode._exit('trailing-stop')
        return
    if kind=='trailing_stop':
        mark = working.get('highWaterMark') if working else None
        distance=episode.side*((mark or market)-episode.stop)
        offset=max(tick,round(distance,2 if tick==.01 else 4))
        if working and working.get('trailPrice'):
            offset=min(offset,working['trailPrice'])
        desired=offset
        same=working and working.get('trailPrice')==desired
    else:
        desired=episode.stop
        same=working and float(working['stopPrice'])==desired
    total=episode.quantity + (int(working['filledQuantity']) if working else 0)
    if not working or working['quantity']!=total or not same:
        try:
            receipt=_order(assignment,observer,'trailing-stop' if kind=='trailing_stop' else 'initial-stop',kind,total,
                           price=desired,replace=working)
        except paper.APIError as error:
            if paper._status(error) not in (400,403,422):
                raise
            assignment['protectionFailure']=f'broker rejected protective order ({paper._status(error)})'
            episode._exit('scalp-protection-rejected')
            return
        if receipt['status'] in ('rejected','expired','canceled','cancelled'):
            assignment['protectionFailure']=receipt['status']
            episode._exit('scalp-protection-rejected')


def _close(assignment, observer, episode, now):
    active=[r for r in assignment['scalpOrders'] if _active(r)]
    triggered=episode.closing in ('initial-stop','trailing-stop')
    protected=any(r['orderType'] in ('stop','trailing_stop') for r in active)
    market_working=any(r['orderType']=='market' for r in active)
    cancellations=[r for r in active if r['stage'] in ENTRY_STAGES or
                   (not triggered and r['orderType'] in ('stop','trailing_stop'))]
    for row in cancellations:
        if row['status'] not in ('pending_cancel','pending_replace'):
            observer.broker.api.cancel_order_by_id(row['orderId'])
    if cancellations:
        _reconcile(assignment,episode,observer.broker.api,now)
        if any(_active(row) for row in cancellations):
            return
        protected=any(_active(row) and row['orderType'] in ('stop','trailing_stop') for row in assignment['scalpOrders'])
    if market_working or triggered and protected or not episode.quantity:
        return
    net=next((Decimal(str(pos.qty)) for pos in observer.broker.api.get_all_positions() if pos.symbol==assignment['instrument']),Decimal(0))
    closeable=max(0,min(episode.quantity,int(episode.side*net)))
    if not closeable:
        assignment['lastDecision']='broker inventory no longer matches the outstanding assignment; reconciliation required'
        return
    _order(assignment,observer,episode.closing or 'scalp-cutoff','market',closeable)
    _reconcile(assignment,episode,observer.broker.api,now)


def _observation(symbol, now, stale_seconds):
    q=get_market_snapshot(AlpacaInstrumentRef(symbol))
    if not q.quoteObservedAt or not q.latestQuoteBid or not q.latestQuoteAsk or not 0<q.latestQuoteBid<=q.latestQuoteAsk:
        return None
    stamp=_date(q.quoteObservedAt)
    if not 0 <= (now-stamp).total_seconds() <= stale_seconds:
        return None
    return dict(time=stamp,bid=float(q.latestQuoteBid),ask=float(q.latestQuoteAsk),price=(q.latestQuoteBid+q.latestQuoteAsk)/2)


def _conflicting_orders(assignment,api,side):
    owned={row['clientOrderId'] for row in assignment['scalpOrders']}
    return any(order.client_order_id not in owned and paper._enum(order.side)==side
               for order in paper._recent(api,'open',symbols=[assignment['instrument']]))


def _write(assignment, episode):
    rows=assignment['scalpOrders']
    filled=sum(r['filledQuantity'] for r in rows if r['stage'] in ENTRY_STAGES)
    occupied=episode.quantity*episode.weighted_entry
    remaining=max(0.,episode.budget-episode.released_principal)
    # Broker cash increases on a short sale. Keep those proceeds restricted in addition to the
    # original cash sleeve; a long purchase already debits cash for its filled notional.
    restricted=occupied if episode.side<0 else 0.
    reserve=remaining+restricted if episode.side<0 else max(0.,remaining-occupied)
    assignment.update(scalpState=episode.snapshot(),openQuantity=episode.quantity,filledQuantity=filled,
        closedQuantity=filled-episode.quantity,averageFillPrice=episode.weighted_entry if filled else None,
        transferIntents=episode.transfers.copy(),realizedNetUsd=episode.net,investedDollarDays=episode.dollar_days,
        lossAdjustedEfficiency=(max(0.,episode.net)+2*min(0.,episode.net))/episode.dollar_days if episode.closed and episode.dollar_days>0 else None,
        reportedFeesUsd=sum(r.get('executionFeesUsd',0.) for r in rows if r.get('feeBasis')=='reported'),
        estimatedFeesUsd=sum(r.get('executionFeesUsd',0.) for r in rows if r.get('feeBasis')=='configured estimate'),
        methodology='Actual cumulative fill prices include execution spread and slippage. Unreported commissions use the configured per-side fee estimate.',
        reservedCashUsd=0. if episode.closed or not episode.entries and not assignment.get('fundingSource') else reserve,
        restrictedShortProceedsUsd=restricted,
        status=('closed' if filled else 'no_fill') if episode.closed else 'open' if episode.quantity else
               'working' if episode.pending else 'qualified')
    return assignment


def _recover_prepared(assignment,observer,episode,now):
    prepared=assignment.get('scalpPrepared')
    if not prepared:
        return
    stage=prepared['stage']
    client_id=_client(assignment,stage)
    known=paper._lookup(observer.broker.api,client_id)
    if known is None:
        return
    if not any(row['clientOrderId']==client_id for row in assignment['scalpOrders']):
        receipt=_order(assignment,observer,stage,'limit',prepared['quantity'],price=prepared['limitPrice'])
        receipt['expiresAt']=prepared['expiresAt']
    assignment.pop('scalpPrepared',None)
    _reconcile(assignment,episode,observer.broker.api,now)


def _submit_prepared(assignment,observer,episode,now,permitted):
    prior=assignment.get('scalpPrepared')
    if not prior:
        return False
    if permitted:
        policy=assignment.get('executionRiskPolicy') or {}
        approved=policy.get('permittedLossUsd')
        stop=episode.stop
        plan=assignment.get('exitPlan') or {}
        quote=assignment.get('lastExecutableQuote') or {}
        market=quote.get('bid' if episode.side>0 else 'ask')
        if approved is None or not stop or not market or episode.side*(market-stop)<=0:
            assignment['riskAdmission']=dict(status='blocked',reason='scalp_executable_stop_and_saved_loss_budget_required')
            permitted=False
        else:
            from app.python_models.trading_contract import risk_amount
            gap=risk_amount(plan.get('gapAllowanceBps',0),'gap_allowance_bps')/10000
            slip=risk_amount(plan.get('slippagePerShare',0),'slippage_allowance')
            fee=max(Decimal(str(episode.cfg.fee_rate)),risk_amount(plan.get('feeBpsPerSide',plan.get('feeBps',0)),'fee_bps')/10000)
            def risk(price,quantity,threshold,opening_fee):
                stressed=max(Decimal(0),Decimal(str(threshold))*(1-episode.side*gap)-episode.side*slip)
                return max(Decimal(0),quantity*(episode.side*(Decimal(str(price))-stressed)+fee*stressed)
                           +Decimal(str(opening_fee)))
            stops=[r for r in assignment.get('scalpOrders',[]) if r['orderType'] in ('stop','trailing_stop')
                   and r['status'] in ('new','accepted','partially_filled') and r.get('stopPrice')
                   and r['side']==('sell' if episode.side>0 else 'buy')]
            held_stop=(min if episode.side>0 else max)((float(r['stopPrice']) for r in stops),default=None)
            working_qty=sum(r['quantity']-r['filledQuantity'] for r in stops)
            covered=not episode.quantity or bool(held_stop and working_qty>=episode.quantity and episode.side*(market-held_stop)>0)
            held_risk=risk(episode.weighted_entry,episode.quantity,held_stop,episode.entry_fees) if episode.quantity and covered else Decimal(0)
            pending_risk=sum((risk(p,episode.pending[s],stop,fee*Decimal(str(p))*episode.pending[s])
                              for s,p in episode.pending_prices.items() if s!=prior['stage']),Decimal(0))
            entry=risk_amount(prior['limitPrice'],'entry_limit')
            unit=risk(entry,1,stop,entry*fee)
            consumed=max(0,-Decimal(str(episode.net)))+risk_amount(plan.get('additionalCostAllowanceUsd',0),'additional_cost_allowance')
            remaining=max(Decimal(0),min(Decimal(str(episode.loss_limit)),Decimal(str(approved)))-held_risk-pending_risk-consumed)
            before=prior['quantity']
            allowed=min(before,int(remaining//unit)) if unit else before
            sufficient=bool(covered) and allowed>0 and (not prior.get('attempted') or allowed==before)
            assignment['riskAdmission']=dict(status='admitted' if sufficient else 'blocked',basis='planned_native_stop',
                **policy,workingProtectionConfirmed=bool(episode.quantity and covered),intendedStopPrice=stop,
                confirmedPositionRiskUsd=float(held_risk),otherPendingRiskUsd=float(pending_risk),consumedLossUsd=float(consumed),
                requestedQuantity=before,quantity=allowed if sufficient else 0,riskPerShareUsd=float(unit),
                plannedStressLossUsd=float(held_risk+pending_risk+consumed+unit*(allowed if sufficient else before)),
                estimatedFeeBpsPerSide=float(fee*10000),modeledGapAllowanceBps=float(gap*10000) if 'gapAllowanceBps' in plan else None,
                gapBeyondStop='uncapped',maximumRealizedLossUsd=None)
            permitted=sufficient
            if permitted:
                prior['quantity']=allowed
                episode.pending[prior['stage']]=allowed
    if not permitted or now>=_date(prior['expiresAt']):
        # A timed-out broker request still owns this ID until its outcome is known.
        if prior.get('attempted'):
            assignment['lastDecision']='paper entry acknowledgement pending'
            return True
        episode.settle(prior['stage'])
        assignment.pop('scalpPrepared',None)
        return True
    prior['attempted']=True
    try:
        received=_order(assignment,observer,prior['stage'],'limit',prior['quantity'],price=prior['limitPrice'])
    except TradingBoundaryError as error:
        if not str(error).startswith('paper_order_broker_rejected:'):
            raise
        episode.settle(prior['stage'],now=now)
        assignment['lastDecision']=str(error)
        assignment.pop('scalpPrepared',None)
        return True
    received['expiresAt']=prior['expiresAt']
    assignment.pop('scalpPrepared',None)
    _reconcile(assignment,episode,observer.broker.api,now)
    return True


def manage_paper_scalp(assignment, observer, *, symbol, available_cash, now, stale_seconds, observe_only=False):
    return _manage(assignment,observer,symbol,available_cash,now,stale_seconds,is_long=False,observe_only=observe_only)


def manage_paper_long(assignment, observer, *, symbol, available_cash, now, stale_seconds, observe_only=False):
    return _manage(assignment,observer,symbol,available_cash,now,stale_seconds,is_long=True,observe_only=observe_only)


def _manage(assignment,observer,symbol,available_cash,now,stale_seconds,*,is_long,observe_only=False):
    if not getattr(observer.broker,'is_paper',False):
        raise TradingBoundaryError('paper_scalp_requires_paper_account')
    api=observer.broker.api
    account=api.get_account()
    account_id=str(account.id)
    if not account.id or assignment.get('accountId') and assignment['accountId']!=account_id:
        raise TradingBoundaryError('paper_scalp_assignment_account_mismatch')
    assignment.update(accountId=account_id,instrument=symbol,executionSide=1 if is_long else -1)
    local=now.astimezone(NY)
    clock=api.get_clock()
    session=assignment.get('session',local.date().isoformat())
    start=_date(session+'T09:30:00').replace(tzinfo=NY)
    close=clock.next_close.astimezone(NY)
    try:
        settings=dict(assignment.get('scalpSettings') or {})
        plan=assignment.get('exitPlan') or {}
        if plan.get('feeBpsPerSide',plan.get('feeBps')) is not None:
            from app.python_models.trading_contract import risk_amount
            plan_rate=float(risk_amount(plan.get('feeBpsPerSide',plan.get('feeBps')),'fee_bps')/10000)
            settings['fee_rate']=max(settings.get('fee_rate',CountTraderSettings.fee_rate),plan_rate)
        if settings.get('scalp_mode','bullish-pullback-short')!='bullish-pullback-short':
            raise ValueError('the active paper mandate requires bullish-primary pullback shorts')
        settings.update(short_opening_scalp=True,scalp_budget=min(float(assignment['budgetUsd']),float(settings.get('scalp_budget',assignment['budgetUsd']))))
        risk_policy=assignment.get('executionRiskPolicy') or {}
        if risk_policy.get('assignmentBudgetUsd'):
            settings['scalp_budget']=min(settings['scalp_budget'],risk_policy['assignmentBudgetUsd'])
        approved=risk_policy.get('permittedLossUsd')
        if approved and approved>0:
            settings['scalp_max_loss']=min(approved,settings.get('scalp_max_loss') or approved)
        cfg=CountTraderSettings(**settings)
    except (TypeError,ValueError) as error:
        raise TradingBoundaryError(f'paper_scalp_settings_invalid:{error}') from None
    episode=(ManagedScalp.restore(cfg,assignment['scalpState']) if assignment.get('scalpState') else
             ManagedScalp(cfg,side=1 if is_long else -1,primary_side=1,session_open=start,
                          session_close=close,assignment_id=assignment['assignmentId']))
    if is_long:
        strategy_cutoff=start.replace(hour=14 if assignment['strategy']=='harvest_runner' else 13,minute=30)
        episode.cutoff=min(episode.cutoff,strategy_cutoff) if assignment.get('scalpState') else strategy_cutoff
    if close.date() == start.date():
        episode.cutoff=min(episode.cutoff,close-timedelta(minutes=30))
    if observe_only:
        _reconcile(assignment,episode,api,now)
        return _write(assignment,episode)
    if assignment.get('exitRequested'):
        episode._exit('ticker-exit')
    elif not is_long and paper_signal(assignment,symbol,now).get('primaryValid') is False:
        episode._exit('scalp-conviction-failure')
    _reconcile(assignment,episode,api,now)
    _recover_prepared(assignment,observer,episode,now)
    for row in assignment['scalpOrders']:
        if (row['stage'] in ENTRY_STAGES and _active(row) and row['status'] not in ('pending_cancel','pending_replace')
                and row.get('expiresAt') and now>=_date(row['expiresAt'])):
            api.cancel_order_by_id(row['orderId'])
            _reconcile(assignment,episode,api,now)
    if episode.closed:
        return _write(assignment,episode)
    cutoff=now>=episode.cutoff or session<local.date().isoformat()
    if cutoff and not assignment.get('exitRequested'):
        episode._exit(('runner-cutoff' if assignment.get('strategy')=='harvest_runner' else 'midday-harvest') if is_long else 'scalp-cutoff')
    if episode.closing:
        _submit_prepared(assignment,observer,episode,now,False)
        _close(assignment,observer,episode,now)
        _reconcile(assignment,episode,api,now)
        return _write(assignment,episode)
    if not clock.is_open or not is_long and now<episode.start:
        return _write(assignment,episode)
    q=_observation(symbol,now,stale_seconds)
    # Reconciled fills receive protection even while a new forecast/quote is unavailable.
    if episode.quantity:
        _protect(assignment,observer,episode,(q['bid'] if is_long else q['ask']) if q else episode.weighted_entry)
        if episode.closing:
            _close(assignment,observer,episode,now)
            return _write(assignment,episode)
    if not q:
        assignment['lastDecision']='fresh executable quote unavailable'
        return _write(assignment,episode)
    assignment['lastExecutableQuote']=dict(time=q['time'].isoformat(),bid=q['bid'],ask=q['ask'])
    assignment['quoteMaxAgeSeconds']=stale_seconds
    if is_long:
        return _long(assignment,observer,episode,q,available_cash,now)
    facts=paper_signal(assignment,symbol,q['time'])
    assignment['signalEvidence']=facts
    opening=facts.get('openingConviction') or {}
    pullback=facts.get('pullbackEvidence') or {}
    stats=facts.get('scalpStatistics') or {}
    known=opening.get('qualified') is True and opening.get('primarySide')==1
    if facts.get('primaryValid') is False or opening.get('qualified') is True and opening.get('primarySide')!=1:
        episode._exit('scalp-conviction-failure')
        _submit_prepared(assignment,observer,episode,now,False)
        _close(assignment,observer,episode,now)
        return _write(assignment,episode)
    if not known and episode.quantity:
        assignment['lastDecision']='working stop remains active while current Quant confirmation is unavailable'
        return _write(assignment,episode)
    if not known and not episode.quantity:
        assignment['lastDecision']=opening.get('status','opening conviction unavailable')
        return _write(assignment,episode)
    shares=next((Decimal(str(pos.qty)) for pos in api.get_all_positions() if pos.symbol==symbol),Decimal(0))
    if shares>0:
        _submit_prepared(assignment,observer,episode,now,False)
        assignment['lastDecision']='short overlay unavailable: selected account holds a net long in this equity'
        return _write(assignment,episode)
    if _conflicting_orders(assignment,api,'buy'):
        _submit_prepared(assignment,observer,episode,now,False)
        assignment['lastDecision']='a separate working buy would net against the short overlay'
        return _write(assignment,episode)
    asset=api.get_asset(symbol)
    eligible=all(getattr(asset,k,False) for k in ('tradable','shortable','easy_to_borrow')) and getattr(account,'shorting_enabled',False)
    if not eligible and not episode.quantity:
        assignment['lastDecision']='paper instrument or account shorting unavailable'
        return _write(assignment,episode)
    if assignment.get('scalpPrepared'):
        prepared=assignment['scalpPrepared']
        funded=prepared['quantity']*prepared['limitPrice']*(1+cfg.fee_rate)<=min(float(available_cash),float(account.buying_power))
        _submit_prepared(assignment,observer,episode,now,known and facts.get('primaryValid',True) and eligible and funded)
        if episode.quantity:
            _protect(assignment,observer,episode,q['ask'])
        return _write(assignment,episode)
    result=episode.observe(q['time'],q['price'],bid=q['bid'],ask=q['ask'],reference=stats.get('reference'),
        atr=stats.get('atr'),levels=stats.get('levels',()),conviction=known and facts.get('primaryValid',True),
        pullback_valid=pullback.get('qualified') is True,shortable=eligible,
        buying_power=min(float(available_cash),float(account.buying_power)))
    assignment['lastDecision']=result
    return _apply(assignment,observer,episode,result,q,now)


def _apply(assignment,observer,episode,decision,q,now):
    if decision['kind']=='entry':
        boundary=now.replace(minute=now.minute//5*5,second=0,microsecond=0)+timedelta(minutes=5)
        assignment['scalpPrepared']=dict(stage=decision['stage'],quantity=decision['quantity'],limitPrice=decision['limitPrice'],
                                         expiresAt=min(boundary,episode.cutoff).isoformat())
    if episode.quantity and not episode.closing:
        _protect(assignment,observer,episode,q['bid'] if episode.side>0 else q['ask'])
    if episode.closing:
        _close(assignment,observer,episode,now)
    return _write(assignment,episode)


def _long(assignment,observer,episode,q,cash,now):
    from app.python_models.scalp_market import midday_long_signal
    if now<episode.start.replace(hour=10,minute=30):
        facts=paper_signal(assignment,assignment['instrument'],q['time'])
        opening=facts.get('openingConviction') or {}; stats=facts.get('scalpStatistics') or {}
        levels=[v for v in (stats.get('vwap'),stats.get('ema9'),stats.get('anchoredVwap'),stats.get('lower'))
                if v is not None and v<q['bid']]
        technical=(stats.get('trendDirection')==1 or stats.get('macdDirection')==1 or (stats.get('directionalVolume') or 0)>0)
        confirmed=(opening.get('qualified') is True and opening.get('primarySide')==1 and facts.get('primaryValid') is True
                   and stats.get('vwap') is not None and q['bid']>=stats['vwap'] and technical)
        proof=dict(qualified=confirmed,primarySide=1,session=now.astimezone(NY).date().isoformat(),observedAt=q['time'].isoformat(),
                   target=(now.replace(minute=now.minute//5*5,second=0,microsecond=0)+timedelta(minutes=5)).isoformat(),
                   materialFailure=facts.get('primaryValid') is False,statistics=dict(stats,supportLevels=levels),
                   reviewMinutes=5,openingConviction=opening,status='opening long confirmed' if confirmed else 'opening long unconfirmed')
    else:
        proof=midday_long_signal(assignment,assignment['instrument'],now)
    exhaustion=proof.get('exhaustion') or {}
    if exhaustion and episode.quantity:
        history=assignment.setdefault('longExhaustion',dict(touches=0,active=False,observedAt=None))
        if exhaustion['observedAt']!=history['observedAt']:
            if exhaustion['candleRejected'] and not history['active']:
                history['touches']+=1
            history.update(active=exhaustion['candleRejected'],observedAt=exhaustion['observedAt'])
        exhaustion['adverseTouches']=history['touches']
        exhaustion['confirmed']=bool(exhaustion['confirmed'] or history['active'] and history['touches']>=2 and
                                      exhaustion['negativePressure'] and not proof['qualified'])
    assignment['longQualification']=proof
    valid=(proof.get('qualified') is True and proof.get('primarySide')==1 and proof.get('session')==now.astimezone(NY).date().isoformat()
           and proof.get('observedAt') and _date(proof['observedAt'])<=now and proof.get('target') and now<_date(proof['target']))
    if not valid or assignment.get('exitRequested'):
        _submit_prepared(assignment,observer,episode,now,False)
        if episode.quantity and (proof.get('materialFailure') or assignment.get('exitRequested') or (proof.get('exhaustion') or {}).get('confirmed')):
            episode._exit('midday-conviction-failure')
            _close(assignment,observer,episode,now)
        assignment['lastDecision']='independent current long qualification unavailable'
        return _write(assignment,episode)
    if assignment.get('strategy')=='harvest_runner' and now<episode.start.replace(hour=13,minute=30):
        return _write(assignment,episode)
    stats=proof.get('statistics') or {}
    atr=stats.get('atr') or q['bid']*episode.cfg.scalp_fixed_stop_fraction
    tick=.01 if q['bid']>=1 else .0001
    if not episode.quantity:
        api=observer.broker.api
        net=next((Decimal(str(p.qty)) for p in api.get_all_positions() if p.symbol==assignment['instrument']),Decimal(0))
        if net<0 or _conflicting_orders(assignment,api,'sell'):
            _submit_prepared(assignment,observer,episode,now,False)
            assignment['lastDecision']='reversal long awaits flat broker inventory and closure of other short orders'
            return _write(assignment,episode)
    if assignment.get('scalpPrepared'):
        prepared=assignment['scalpPrepared']
        _submit_prepared(assignment,observer,episode,now,prepared['quantity']*prepared['limitPrice']*(1+episode.cfg.fee_rate)<=float(cash))
        if episode.quantity:
            _protect(assignment,observer,episode,q['bid'])
        return _write(assignment,episode)
    if episode.quantity:
        episode._trail(q['bid'],atr,stats.get('supportLevels',()),tick)
        exhaustion=proof.get('exhaustion') or {}
        if exhaustion.get('confirmed') is True and exhaustion.get('adverseTouches',0)>=1:
            episode._exit('midday-exhaustion')
            _close(assignment,observer,episode,now)
        else:
            _protect(assignment,observer,episode,q['bid'])
    elif not episode.entries and not episode.pending:
        episode._tighten(q['bid']-atr,q['bid'],tick)
        for level in stats.get('supportLevels',()):
            episode._tighten(level-tick,q['bid'],tick)
        if not episode.stop:
            return _write(assignment,episode)
        risk=q['ask']-episode.stop+episode.cfg.fee_rate*(q['ask']+episode.stop)
        quantity=floor(min(episode.budget,float(cash))/(q['ask']*(1+episode.cfg.fee_rate)))
        quantity=min(quantity,floor(episode.loss_limit/risk))
        if quantity>0:
            episode.initial_stop=episode.stop
            episode.entries=1
            episode.pending[ENTRY_STAGES[0]]=quantity
            episode.pending_prices[ENTRY_STAGES[0]]=q['ask']
            assignment['scalpPrepared']=dict(stage=ENTRY_STAGES[0],quantity=quantity,limitPrice=q['ask'],
                expiresAt=min(episode.cutoff,now+timedelta(minutes=5)).isoformat())
    return _write(assignment,episode)


def paper_signal(assignment,symbol,now):
    envelope=assignment.get('scalpObservation') or {}
    local=now.astimezone(NY)
    slot=local.replace(minute=local.minute//5*5,second=0,microsecond=0)
    payload=envelope.get('payload') or {}
    if (envelope.get('symbol')==symbol and envelope.get('session')==local.date().isoformat() and
        envelope.get('slot') and _date(envelope['slot'])==slot and envelope.get('knownAt') and
        _date(envelope['knownAt'])<=now and payload.get('asOf') and _date(payload['asOf'])<=now):
        return payload
    return dict(openingConviction=dict(qualified=False,status='current published Quant scalp observation unavailable'))
