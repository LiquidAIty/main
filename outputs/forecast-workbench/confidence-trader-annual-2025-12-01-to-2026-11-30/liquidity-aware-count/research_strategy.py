# Entity: Trading
# Relationship: Applies optional price-zone permissions at the existing historical Count add and reduction decision points.

from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from app.python_models.volatility_count import volatility_multiplier

BASE = '7-A'
ARMS = ('boost-touch', 'adds-touch', 'adds-rejection', 'reduce-rejection', 'contraction-only')
TOUCH = ('structure', 2)
REJECTION = ('combined', 7)


def permissions(records, cutoff, held, modes, agreement_required, factor):
    side = 1 if held > 0 else -1

    def evidence(kind):
        row = records.get((cutoff, side, *kind))
        if row is None or not row['predicted']:
            return 'unavailable'
        if agreement_required and row['agreement'] != 'agree':
            return row['agreement']
        return row['predicted']

    contact, rejection = evidence(TOUCH), evidence(REJECTION)
    touches = contact in ('continuation','rejection','consolidation')
    rejects = rejection == 'rejection'
    return dict(allowPyramid=not (touches and contact!='continuation' and 'adds-touch' in modes
                                 or rejects and 'adds-rejection' in modes
                                 or factor<=1 and 'contraction-only' in modes),
                allowVolatilityBoost=not (touches and 'boost-touch' in modes),
                allowReversePyramid=rejects and 'reduce-rejection' in modes,
                contact=contact, rejection=rejection)


def old_lots(lots, quantity):
    left = Decimal(str(quantity))
    for units,basis in lots:
        take = min(units,left)
        if take:
            yield take,basis
        left -= take
        if not left:
            break
    if left:
        raise ValueError('Reduction exceeded recorded Count-added inventory.')


def profit_limit(lots, side, mark, rate):
    quantity = Decimal(0)
    limit = None
    for units,basis in lots:
        breakeven = basis*(1+side*rate)/(1-side*rate)
        ticks = breakeven*100
        rounding = ROUND_FLOOR if side>0 else ROUND_CEILING
        price = (ticks.to_integral_value(rounding=rounding)+side)/100
        if side*(mark-price)<0 or price<=0:
            break
        quantity += units
        limit = price if limit is None else (max if side>0 else min)(limit,price)
    return quantity,limit


def research_strategy(factory, records, modes, agreement_required, reductions, *, policy=None, harvest=False,
                      full_harvest=False, independent_count=False, harvest_rule=None, intraday_monitor=None,
                      entry_guard=None,native_count_adjustment=None):
    def compose(*args,**kwargs):
        trims = harvest or 'reduce-rejection' in modes
        if trims:
            kwargs['volatility_research'] = {**(kwargs.get('volatility_research') or {}),
                                             'reverse_pyramid':{'mode':'zone-rejection'}}
        if independent_count:
            kwargs['volatility_research'].update(independent_count=True,executed_opening=True)
        strategy = factory(*args,**kwargs)
        original_boost = kwargs.get('volatility_pyramid_at')
        rate = Decimal(str(kwargs.get('fee_bps',0)))/Decimal(10000)

        class ZoneResearchStrategy(strategy):
            def initialize(self,*init_args,**init_kwargs):
                super().initialize(*init_args,**init_kwargs)
                self.native_count_adjustment_fills=set()
                self.native_adjusted_native_fills=set()
                if intraday_monitor:
                    intraday_monitor(self,args[6],rate)

            def observe_count_step(self,row,signal_day,held,price,mandatory,add_eligible):
                self.current_count_cutoff=row.get('cutoff')
                self.current_count_session=row.get('session')
                self.current_count_step_row=row
                self.zone_original_add_cutoff = None if add_eligible else row['cutoff']
                return super().observe_count_step(row,signal_day,held,price,mandatory,add_eligible)

            def count_add_order(self,row,session,held,price,scored):
                if independent_count and self.reduction_fill_day==session:
                    row['orderStatus']='count_add_blocked_after_same_day_count_release'
                    return None
                cutoff = self.count_step['cutoff']
                factor = volatility_multiplier(original_boost(cutoff)) if original_boost else 1.
                permission = (policy(cutoff,held,factor) if policy else
                              permissions(records,cutoff,held,modes,agreement_required,factor))
                if entry_guard is not None and row.get('session'):
                    permission.update(entry_guard(cutoff,held,price,permission,row))
                    if row.get('countIntradayExecution') is None:
                        self.daily_count_authorization=dict(cutoff=cutoff,session=row['session'],held=held,
                            scored=scored,dailyAuthorized=bool(permission.get('dailyAuthorized')),
                            openingPrice=permission.get('openingPrice'))
                    if permission.get('executableReferencePrice') is not None:
                        price=permission['executableReferencePrice']
                row['zonePermissions'] = permission
                if not permission['allowPyramid'] or (trims and self.reduction_fill_day and permission['allowReversePyramid']):
                    row['orderStatus'] = 'count_declined_zone_add'
                    return None
                sizing = scored.get('investmentCount')
                target_factor = permission.get('targetMultiplier',factor if permission['allowVolatilityBoost'] else 1.)
                sizing_delta = permission.get('sizingDelta',0.)
                if independent_count:
                    immediate=permission['baseSizingCount']
                    adjusted={**scored,'directionalCount':immediate,'investmentCount':
                                  immediate*permission['kronosMultiplier']*target_factor/factor}
                else:
                    adjusted = ({**scored,'investmentCount':(sizing+sizing_delta)*target_factor/factor}
                                if sizing is not None and (target_factor!=factor or sizing_delta) else scored)
                tactical_lots=self.count_lots
                try:
                    fill=super().count_add_order(row,session,held,price,adjusted)
                finally:
                    self.count_lots=tactical_lots
                if row.get('countIntradayExecution') is True and fill:
                    authorized=Decimal(str(row.get('unfilledAuthorizedDailyTarget') or 0))
                    allowed=max(0,int(authorized//Decimal(str(price))))
                    quantity,order_side,options=fill
                    if allowed<=0:
                        row['orderStatus']='intraday-blocked-by-opening-daily-ceiling'
                        return None
                    if quantity>allowed:
                        quantity=allowed
                        fill=(quantity,order_side,options)
                        row['additionalInvestment']=float(Decimal(quantity)*Decimal(str(price)))
                        row['intradayCeilingApplied']=True
                if row.get('countIntradayExecution') is not True:
                    row['countOwner']='independent-day-trading'
                if row.get('session') and row.get('countIntradayExecution') is not True:
                    authorization=getattr(self,'daily_count_authorization',{}) or {}
                    if authorization.get('session')==row['session']:
                        authorization.update(dailyTargetPrincipal=row.get('targetInvestment'),
                            committedPrincipal=row.get('currentInvestment'),
                            pendingPrincipal=row.get('pendingInvestment'),
                            openingCountMultiplier=permission.get('combinedMultiplier'),
                            openingExecutablePrice=permission.get('executableReferencePrice'),
                            predictedNetOpportunityPerShare=permission.get('predictedNetOpportunityPerShare'))
                        self.daily_count_authorization=authorization
                if target_factor!=factor:
                    row.update(volatilityMultiplier=target_factor,zoneSuppressedMultiplier=factor,countSizing=scored)
                return fill

            def execute_intraday_count_target(self,row,session,held,price):
                """Submit one momentum-confirmed addition against the authorized daily target."""
                if self.reduction_fill_day==session:
                    row['orderStatus']='intraday_blocked_after_count_release'
                    return None
                if getattr(self,'momentum_add_session',None)==session:
                    row['orderStatus']='one_supplemental_add_already_submitted'
                    return None
                self.pending_count_adds=[order for order in self.pending_count_adds if order.is_active()]
                if self.pending_count_adds:
                    row['orderStatus']='intraday_blocked_pending_count_add'
                    return None
                action='ADD' if held>0 else 'ADD_SHORT'
                scored=kwargs['count_at'](self.count_step['cutoff'],action)
                previous_options=self.limit_options
                self.limit_options=lambda *args,**options:{}
                try:
                    proposal=self.count_add_order(row,session,held,price,scored)
                finally:
                    self.limit_options=previous_options
                if not proposal:
                    return None
                quantity,order_side,options=proposal
                order=self.submit_intent(quantity,order_side,action,**options)
                self.pending_count_adds.append(order)
                if not hasattr(self,'count_add_ids'):
                    self.count_add_ids=set()
                self.count_add_ids.add(str(order.identifier))
                self.momentum_add_session=session
                row.update(action=action,addPath='count_target',orderId=str(order.identifier),
                    countOwner='independent-day-trading',quantity=quantity,sizedQuantity=quantity)
                return order

            def manage_count_reduction(self,row,session,cutoff,previous_cutoff,held):
                if not independent_count and getattr(self,'zone_original_add_cutoff',None)==cutoff:
                    return self.reduction_order is not None and not self.cancel_pending(self.reduction_order)
                factor=volatility_multiplier(original_boost(cutoff)) if original_boost else 1.
                permission=(policy(cutoff,held,factor) if policy else
                    permissions(records,cutoff,held,modes,agreement_required,factor))
                row['zonePermissions']=permission
                room=self.count_reduction_room(held)
                permission['countSleeveQuantity']=float(room)
                side=1 if held>0 else -1
                if full_harvest and harvest_rule is not None:
                    mark=permission.get('mark')
                    profitable=False
                    if room and mark is not None and mark>0:
                        basis=sum(units*cost for units,cost in old_lots(self.count_lots,room))
                        value=room*Decimal(str(mark))
                        profitable=side*(value-basis)-rate*(value+basis)>0
                    scored=kwargs['count_at'](cutoff,'EXIT' if side>0 else 'COVER') if kwargs.get('count_at') else {}
                    from app.python_models.trade_count import confidence_management
                    count_exit=confidence_management(scored.get('directionalCount'),held=True,can_manage=True,
                        strategy_allows_add=False,decision_scope=scored.get('decisionScope','position'),
                        thresholds=self.threshold_state)=='EXIT'
                    evidence=harvest_rule(cutoff,side,mark,profitable,count_exit,permission)
                    row['liquidityHarvest']=evidence
                    permission['allowReversePyramid']=evidence['triggered']
                pending=getattr(self,'count_harvest_pending',False)
                self.count_harvest_pending=bool(room and (pending or permission.get('allowReversePyramid')))
                if self.count_harvest_pending:
                    row['countExposureTarget']=0.
                if self.reduction_order is not None and self.reduction_order.is_active():
                    return (permission.get('allowReversePyramid',False) or
                        full_harvest and self.count_harvest_pending or not self.cancel_pending(self.reduction_order))
                if self.reduction_fill_day==row['session']:
                    return False
                if not (permission.get('allowReversePyramid',False) or full_harvest and self.count_harvest_pending):
                    return False
                row['countHarvestRoom']=float(room)
                if not room:
                    return False
                if full_harvest:
                    quantity,limit=room,None
                else:
                    mark=Decimal(str(permission['mark'] if policy else records[(cutoff,side,*REJECTION)]['mark']))
                    quantity,limit=profit_limit(old_lots(self.count_lots,room),side,mark,rate)
                row['countHarvestEligible']=float(quantity)
                if not quantity:
                    return False
                last,_=self.reduction_reading
                if last==cutoff:
                    return True
                if not all([self.cancel_pending(order) for order in self.pending_count_adds]):
                    row['orderStatus']='reduction_entry_cancel_pending'
                    return True
                close_side='sell' if held>0 else 'buy_to_cover'
                options=self.limit_options(row,session,close_side)
                if options is None:
                    return True
                if limit is not None:
                    observed_limit=Decimal(str(options.get('limit_price',limit)))
                    limit=(max if side>0 else min)(limit,observed_limit)
                    options.update(order_type='limit',time_in_force='day',limit_price=float(limit))
                action='REDUCE' if held>0 else 'REDUCE_SHORT'
                self.reduction_order=self.submit_intent(float(quantity),close_side,action,**options)
                if harvest_rule is not None and row.get('liquidityHarvest'):
                    if not hasattr(self,'liquidity_harvest_orders'):
                        self.liquidity_harvest_orders={}
                    self.liquidity_harvest_orders[str(self.reduction_order.identifier)]={
                        **row['liquidityHarvest'],'cutoff':cutoff,'targetQuantity':float(quantity)}
                self.reduction_reading=(cutoff,0)
                row.update(action=action,countOwner='independent-day-trading',orderId=str(self.reduction_order.identifier),quantity=float(quantity),
                    limitPrice=options.get('limit_price'),zoneCountRoom=float(room),
                    protectedOriginalQuantity=abs(held)-float(room))
                return True

            def observe_fill(self,position,order,price,quantity):
                identity=str(order.identifier)
                intent=self.intents.get(identity)
                held=float(position.quantity)
                if intent in ('COUNT_NATIVE_ADD','COUNT_NATIVE_REDUCE'):
                    if intent=='COUNT_NATIVE_ADD':
                        self.invested_orders[identity]=order
                    self.protect_position(held)
                    return
                is_native=(intent in ('ENTER','SHORT','ADD','ADD_SHORT') and identity not in self.count_add_ids)
                native_side=(1 if intent in ('ENTER','ADD') else -1) if is_native else 0
                if trims and intent in ('REDUCE','REDUCE_SHORT'):
                    assert quantity<=sum(units for units,_ in self.count_lots)
                    size,actual=Decimal(str(quantity)),Decimal(str(price))
                    basis=sum(units*cost for units,cost in old_lots(self.count_lots,size))
                    side=1 if intent=='REDUCE' else -1
                    gross=side*(size*actual-basis)
                    net=gross-rate*(size*actual+basis)
                    assert full_harvest or net>0, 'Filled reduction failed the after-cost profit limit.'
                    evidence=getattr(self,'liquidity_harvest_orders',{}).get(identity)
                    reasons=set(evidence.get('reasons',())) if evidence else set()
                    kind=evidence.get('kind') if evidence else None
                    if not kind and evidence:
                        kind=('profitable-structural-harvest' if 'structural-harvest' in reasons or
                              any(reason.startswith(('profitable-','early-profitable-','end-of-session-profitable-'))
                                  for reason in reasons) else
                              'negative-immediate-count-protection' if 'negative-immediate-count-protection' in reasons else
                              'morning-forecast-renewal-failure' if 'morning-forecast-renewal-failure' in reasons else
                              'count-exposure-release')
                    reductions.append(dict(orderId=identity,quantity=float(size),price=float(actual),basis=float(basis),
                        cashValue=float(size*actual),incrementalGross=float(gross),incrementalNet=float(net),
                        remainingPosition=abs(float(position.quantity)),protectedOpening=float(self.opening_fill),
                        **({'liquidityEvidence':evidence,'harvestKind':kind,
                            'economicResult':'profit' if net>0 else 'loss'} if evidence is not None else {})))
                result=super().observe_fill(position,order,price,quantity)
                if is_native and native_count_adjustment is not None and not order.is_active():
                    fill_index='completed-order'
                    token=(identity,fill_index)
                    if token not in self.native_adjusted_native_fills:
                        self.native_adjusted_native_fills.add(token)
                        fill_quantity=sum(float(tx.quantity) for tx in order.transactions)
                        native_principal=sum(float(tx.quantity)*float(tx.price) for tx in order.transactions)
                        native_count_adjustment(self,self.current_count_step_row,order,identity,fill_index,
                            native_side,fill_quantity,native_principal,float(price))
                return result

        return ZoneResearchStrategy
    return compose


