# Entity: Trading
# Relationship: Defines the Count replay policy and identifies its executable parameters for bounded Quant studies.

from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class CountStudyPolicy:
    entry: str = 'original'
    entry_vol: str = 'norm'
    entry_sign: int = 1
    authorization: str = 'original'
    target: str = 'direction'
    add_vol: str = 'norm'
    add_sign: int = 1
    exit: str = 'original'
    exit_vol: str = 'norm'
    exit_sign: int = 1
    signal: str = 'change'
    kronos: str = 'K2'
    directional_fit: str = 'R30'
    volatility_fit: str = 'R30'
    add_history: str = 'R30'
    exit_history: str = 'R30'
    vol_history: str = 'R30'
    directional_weight: str = 'decay'
    volatility_weight: str = 'decay'
    add_weight: str = 'decay'
    exit_weight: str = 'decay'
    vol_weight: str = 'decay'
    rank: str = 'reference'
    omit: tuple = ()
    fit_window: int = 30
    half_life: float = 15.
    pyramid_sensitivity: float = 1.
    exit_sensitivity: float = 1.
    volatility_strength: float = 1.
    exit_window: int = 30
    add_window: int = 30
    exit_half_life: float = 15.
    add_half_life: float = 15.

    def active(self, directional_models=(), volatility_models=()):
        spec=asdict(self)
        for field,base in (('fit_window',30),('half_life',15.),('pyramid_sensitivity',1.),('exit_sensitivity',1.),('volatility_strength',1.)):
            if spec[field]==base: spec.pop(field)
        entry_uses_v=self.entry not in ('original','direction')
        add_uses_v=self.authorization!='original' and (self.target!='direction' or self.authorization in ('joint','raw_gate','conditional'))
        exit_uses_v=self.exit in ('add','joint','conditional','protect')
        uses_d=self.entry in ('direction','add','multiply') or self.authorization!='original' or self.exit!='original'
        uses_v=entry_uses_v or add_uses_v or exit_uses_v
        if not entry_uses_v: spec.pop('entry_vol'); spec.pop('entry_sign')
        if not add_uses_v: spec.pop('add_vol'); spec.pop('add_sign')
        elif self.target in ('inverse_vol','inverse_var') and self.authorization in ('raw','adaptive'): spec.pop('add_vol')
        if not exit_uses_v or self.exit=='conditional':
            spec.pop('exit_vol'); spec.pop('exit_sign')
        if self.authorization=='conditional' and self.target=='direction':
            spec.pop('add_vol',None);spec.pop('add_sign',None)
        if self.authorization=='original': spec.pop('target')
        if self.authorization not in ('adaptive','joint','conditional'):
            spec.pop('add_history'); spec.pop('add_weight')
        if self.exit in ('original','fixed','protect'):
            spec.pop('exit_history'); spec.pop('exit_weight'); spec.pop('rank')
        if not (self.entry=='authorize' or self.authorization in ('joint','raw_gate','conditional') or self.exit in ('joint','conditional')):
            spec.pop('vol_history'); spec.pop('vol_weight')
        if not uses_d:
            for field in ('kronos','directional_fit','directional_weight'): spec.pop(field)
        if not uses_v:
            for field in ('volatility_fit','volatility_weight','signal'): spec.pop(field)
        # Preserve the identity of existing research receipts at their original settings.
        for role in ('exit', 'add'):
            if f'{role}_history' not in spec or spec[f'{role}_window'] == 30:
                spec.pop(f'{role}_window')
            if f'{role}_history' not in spec or spec[f'{role}_half_life'] == 15.:
                spec.pop(f'{role}_half_life')
        spec['omit']=sorted(m for m in self.omit if (uses_d and m in directional_models) or (uses_v and m in volatility_models))
        return spec

    def effective(self, directional_models=(), volatility_models=()):
        """Canonical behavior for new evaluations; historical receipt identities stay readable."""
        spec = self.active(directional_models, volatility_models)
        if not any(spec.get(f'{kind}_fit') == 'R30' for kind in ('directional', 'volatility')):
            spec.pop('fit_window', None)
        if not any(spec.get(f'{kind}_weight') == 'decay' for kind in ('directional', 'volatility')):
            spec.pop('half_life', None)
        for role in ('exit', 'add'):
            if spec.get(f'{role}_history') != 'R30':
                spec.pop(f'{role}_window', None)
            if spec.get(f'{role}_weight') != 'decay':
                spec.pop(f'{role}_half_life', None)
        if self.authorization not in ('adaptive', 'joint', 'conditional'):
            spec.pop('pyramid_sensitivity', None)
        if self.exit not in ('adaptive', 'add', 'conditional', 'joint'):
            spec.pop('exit_sensitivity', None)
        if self.authorization == 'original' or self.target not in ('add', 'multiply'):
            spec.pop('volatility_strength', None)
        return spec


def principal_balances(fills):
    from collections import deque
    lots=deque()
    invested=cash_used=0.
    for f in fills:
        qty=float(f['quantity'])
        amount=qty*f['price']
        if qty<=0 or f['price']<=0: raise ValueError('Invalid simulated fill.')
        if f['side']=='buy':
            lots.append([qty,f['price']])
            invested+=amount
            cash_used+=amount
        elif f['side']=='sell':
            cash_used-=amount
            while qty>1e-9:
                if not lots: raise ValueError('Sell exceeds the recorded long inventory.')
                units,price=lots[0]
                sold=min(units,qty)
                invested-=sold*price
                qty-=sold
                lots[0][0]-=sold
                if lots[0][0]<=1e-9: lots.popleft()
        else: raise ValueError('Unsupported simulated fill side.')
        cash_used+=f['tradeCost']
        yield f,invested,cash_used
