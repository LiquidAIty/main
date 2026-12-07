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
                      full_harvest=False, independent_count=False):
    def compose(*args,**kwargs):
        trims = harvest or 'reduce-rejection' in modes
        if trims:
            kwargs['volatility_research'] = {**(kwargs.get('volatility_research') or {}),
                                             'reverse_pyramid':{'mode':'zone-rejection'}}
        if independent_count:
            kwargs['volatility_research'].update(independent_count=True,executed_opening=True)
        strategy = factory(*args,**kwargs)
        original_boost = kwargs.get('volatility_pyramid_at')
        rate = Decimal(str(kwargs.get('fee_bps',0)))/10000

        class ZoneResearchStrategy(strategy):
            def observe_count_step(self,row,signal_day,held,price,mandatory,add_eligible):
                self.zone_original_add_cutoff = None if add_eligible else row['cutoff']
                return super().observe_count_step(row,signal_day,held,price,mandatory,add_eligible)

            def count_add_order(self,row,session,held,price,scored):
                cutoff = self.count_step['cutoff']
                factor = volatility_multiplier(original_boost(cutoff)) if original_boost else 1.
                permission = (policy(cutoff,held,factor) if policy else
                              permissions(records,cutoff,held,modes,agreement_required,factor))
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
                              immediate*permission['kronosMultiplier']*permission['zoneMultiplier']*target_factor/factor}
                else:
                    adjusted = ({**scored,'investmentCount':(sizing+sizing_delta)*target_factor/factor}
                                if sizing is not None and (target_factor!=factor or sizing_delta) else scored)
                fill = super().count_add_order(row,session,held,price,adjusted)
                if target_factor!=factor:
                    row.update(volatilityMultiplier=target_factor,zoneSuppressedMultiplier=factor,countSizing=scored)
                return fill

            def manage_count_reduction(self,row,session,cutoff,previous_cutoff,held):
                if not independent_count and getattr(self,'zone_original_add_cutoff',None)==cutoff:
                    return self.reduction_order is not None and not self.cancel_pending(self.reduction_order)
                factor = volatility_multiplier(original_boost(cutoff)) if original_boost else 1.
                permission = (policy(cutoff,held,factor) if policy else
                              permissions(records,cutoff,held,modes,agreement_required,factor))
                row['zonePermissions'] = permission
                room = self.count_reduction_room(held)
                if full_harvest:
                    if independent_count and room and permission['allowPyramid']:
                        native=[sum(Decimal(str(fill.quantity))*Decimal(str(fill.price)) for fill in order.transactions)
                                for identifier,order in self.invested_orders.items() if identifier not in self.count_add_ids]
                        sizing=(permission['baseSizingCount']*permission['kronosMultiplier']
                                *permission['zoneMultiplier']*permission['targetMultiplier'])
                        if native and native[0]*Decimal(str(sizing))<=sum(native):
                            permission.update(allowPyramid=False,allowReversePyramid=True,
                                              warningReasons=['renewed-target-at-or-below-native'])
                    pending = getattr(self,'count_harvest_pending',False)
                    self.count_harvest_pending = bool(room and (pending or permission['allowReversePyramid']))
                    if self.count_harvest_pending:
                        row['countExposureTarget']=0.
                if self.reduction_order is not None and self.reduction_order.is_active():
                    return (permission['allowReversePyramid'] or full_harvest and self.count_harvest_pending
                            or not self.cancel_pending(self.reduction_order))
                if self.reduction_fill_day==row['session']:
                    return True
                if not (permission['allowReversePyramid'] or full_harvest and self.count_harvest_pending):
                    return False
                row['countHarvestRoom']=float(room)
                if not room:
                    return False
                side = 1 if held>0 else -1
                if full_harvest:
                    quantity,limit=room,None
                else:
                    mark = Decimal(str(permission['mark'] if policy else records[(cutoff,side,*REJECTION)]['mark']))
                    quantity,limit = profit_limit(old_lots(self.count_lots,room),side,mark,rate)
                row['countHarvestEligible']=float(quantity)
                if not quantity:
                    return False
                last, _ = self.reduction_reading
                if last==cutoff:
                    return True
                if not all([self.cancel_pending(order) for order in self.pending_count_adds]):
                    row['orderStatus'] = 'reduction_entry_cancel_pending'
                    return True
                close_side = 'sell' if held>0 else 'buy_to_cover'
                options = self.limit_options(row,session,close_side)
                if options is None:
                    return True
                if limit is not None:
                    observed_limit = Decimal(str(options.get('limit_price',limit)))
                    limit = (max if side>0 else min)(limit,observed_limit)
                    options.update(order_type='limit',time_in_force='day',limit_price=float(limit))
                action = 'REDUCE' if held>0 else 'REDUCE_SHORT'
                self.reduction_order = self.submit_intent(float(quantity),close_side,action,**options)
                self.reduction_reading = (cutoff,0)
                row.update(action=action,orderId=str(self.reduction_order.identifier),quantity=float(quantity),
                           limitPrice=options.get('limit_price'),
                           zoneCountRoom=float(room),protectedOriginalQuantity=abs(held)-float(room))
                return True

            def observe_fill(self,position,order,price,quantity):
                identity = str(order.identifier)
                if trims and self.intents.get(identity) in ('REDUCE','REDUCE_SHORT'):
                    assert quantity<=sum(units for units,_ in self.count_lots)
                    size, actual = Decimal(str(quantity)), Decimal(str(price))
                    basis = sum(units*cost for units,cost in old_lots(self.count_lots,size))
                    side = 1 if self.intents[identity]=='REDUCE' else -1
                    net = side*(size*actual-basis)-rate*(size*actual+basis)
                    assert full_harvest or net>0, 'Filled reduction failed the after-cost profit limit.'
                    reductions.append(dict(orderId=identity,quantity=float(size),price=float(actual),
                                           basis=float(basis),cashValue=float(size*actual),
                                           incrementalNet=float(net),
                                           remainingPosition=abs(float(position.quantity)),
                                           protectedOpening=float(self.opening_fill)))
                return super().observe_fill(position,order,price,quantity)

        return ZoneResearchStrategy
    return compose
