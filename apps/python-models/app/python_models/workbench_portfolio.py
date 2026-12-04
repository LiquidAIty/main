# Entity: Trading
# Relationship: Tracks each pinned bot's decisions, positions and order reservations inside one shared LumiBot account.

from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from math import isfinite
from types import SimpleNamespace

from app.application_tool_error import ApplicationToolError
from app.python_models.workbench_bots import BotSettings, strategy_for


def amount(value):
    return Decimal(str(value))


@dataclass
class PortfolioBuyingPower:
    limits: dict
    fee_rate: Decimal
    pending: dict = field(default_factory=dict)

    def available(self, symbol, cash, quantity, price, *, order_id=None, include_own=True):
        self.pending={key:value for key,value in self.pending.items() if value[0].is_active()}
        reserved=Decimal(0)
        sleeve_reserved=Decimal(0)
        for key,(order,owner,reference) in self.pending.items():
            if key==order_id or (owner==symbol and not include_own):
                continue
            remaining=max(Decimal(0),amount(order.quantity)-sum(amount(fill.quantity) for fill in order.transactions))
            cost=remaining*reference*(1+self.fee_rate)
            reserved+=cost
            if owner==symbol:
                sleeve_reserved+=cost
        exposure=amount(quantity)*amount(price)
        return max(Decimal(0),min(amount(cash)-reserved,self.limits[symbol]-exposure-sleeve_reserved))

    def reserve(self, order, symbol, price, available):
        price=amount(price)
        qty=min(amount(order.quantity),available//(price*(1+self.fee_rate)))
        if qty<=0:
            return False
        order.quantity=qty
        self.pending[str(order.identifier)]=(order,symbol,price)
        return True


def portfolio_strategy(base, constituents, market_rows, capital, fee_bps, trace):
    from app.python_models.trading_backtest import INDICATOR_BOTS
    weights={key:config['weight'] for key,config in constituents.items()}
    if not weights or any(not isfinite(w) or w<=0 for w in weights.values()) or sum(map(amount,weights.values()))>1:
        raise ApplicationToolError('portfolio_allocation_exceeds_shared_capital')
    if any(config['bot'] not in (*INDICATOR_BOTS,'buy_and_hold') for config in constituents.values()):
        raise ApplicationToolError('portfolio_requires_symbol_scoped_bot_rules')
    sessions={symbol:[date.fromisoformat(row['session']) for row in rows] for symbol,rows in market_rows.items()}

    class SymbolHost:
        def __init__(self,owner,key,symbol):
            self.owner,self.key,self.symbol=owner,key,symbol
            self.broker=owner.broker

        def get_datetime(self):
            return self.owner.get_datetime()

        def get_position(self,symbol):
            return SimpleNamespace(quantity=self.owner.quantities[self.key]) if symbol==self.symbol else None

        def get_cash(self):
            return float(self.owner.available_for(self.key,include_own=False))

        def create_order(self,symbol,quantity,side,**options):
            return self.owner.create_order(symbol,quantity,side,**options)

        def cancel_order(self,order):
            return self.owner.cancel_order(order)

        def submit_order(self,order):
            identifier=str(order.identifier)
            self.owner.intents[identifier]=self.intents[identifier]
            self.owner.order_owners[identifier]=self.key
            if str(getattr(order.side,'value',order.side)) in ('buy','buy_to_open'):
                reference=order.limit_price or self.owner.completed_close(self.symbol)
                if not self.owner.buying_power.reserve(order,self.key,reference,self.owner.available_for(self.key)):
                    order.status='canceled'
                    self.owner.funding_rejections.append(identifier)
                    return None
            try:
                return self.owner.submit_order(order)
            except Exception:
                self.owner.buying_power.pending.pop(identifier,None)
                raise

    class PortfolioStrategy(base):
        def initialize(self):
            self.sleeptime='1D'
            self.intents={}
            self.order_owners={}
            self.quantities=dict.fromkeys(constituents,Decimal(0))
            self.funding_rejections=[]
            self.buying_power=PortfolioBuyingPower({s:amount(capital)*amount(w) for s,w in weights.items()},amount(fee_bps)/10000)
            self.components={}
            self.component_traces={}
            for key,config in sorted(constituents.items()):
                symbol=config.get('symbol',key)
                rows=[]
                settings=BotSettings.model_validate(config['settings'])
                options=dict(config.get('options',{}))
                if config['bot']=='buy_and_hold' and not any(options.get(key) is not None for key in
                         ('enable_pyramiding','base_allocation_percent','volatility_research')):
                    options['enable_pyramiding']=False
                Component=strategy_for(SymbolHost,config['bot'],symbol,market_rows[symbol],settings,None,rows,**options)
                self.components[key]=Component(self,key,symbol)
                self.components[key].initialize()
                self.component_traces[key]=rows

        def completed_close(self,symbol):
            index=bisect_left(sessions[symbol],self.get_datetime().date())
            if index==0:
                raise ApplicationToolError('portfolio_constituent_lacks_completed_price')
            return market_rows[symbol][index-1]['close']

        def available_for(self,key,*,include_own=True):
            symbol=constituents[key].get('symbol',key)
            return self.buying_power.available(key,self.get_cash(),self.quantities[key],self.completed_close(symbol),include_own=include_own)

        def constituent_quantity(self,order):
            return self.quantities[self.order_owners[str(order.identifier)]]

        def constituent_fill_cash(self,order,price,held):
            identifier=str(order.identifier)
            return self.buying_power.available(self.order_owners[identifier],self.cash,held,price,order_id=identifier)

        def on_trading_iteration(self):
            for key,component in self.components.items():
                rows=self.component_traces[key]
                before=len(rows)
                component.on_trading_iteration()
                trace.extend(dict(row,symbol=component.symbol,constituentId=key) for row in rows[before:])

        def dispatch_fill(self,callback,order,price,quantity,multiplier):
            key=self.order_owners[str(order.identifier)]
            buy=str(getattr(order.side,'value',order.side)) in ('buy','buy_to_open')
            position=self.quantities[key]+amount(quantity)*(1 if buy else -1)
            if position<0:
                raise ApplicationToolError('portfolio_fill_exceeds_constituent_position')
            self.quantities[key]=position
            getattr(self.components[key],callback)(SimpleNamespace(quantity=position),order,price,quantity,multiplier)

        def on_partially_filled_order(self,position,order,price,quantity,multiplier):
            self.dispatch_fill('on_partially_filled_order',order,price,quantity,multiplier)

        def on_filled_order(self,position,order,price,quantity,multiplier):
            self.dispatch_fill('on_filled_order',order,price,quantity,multiplier)

        def count_reduction_room(self,held):
            # The portfolio study currently admits long-only policies without reductions.
            raise ApplicationToolError('portfolio_count_reduction_not_supported')

    return PortfolioStrategy
