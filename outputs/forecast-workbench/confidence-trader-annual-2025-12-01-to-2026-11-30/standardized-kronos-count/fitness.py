# Entity: Trading
# Relationship: Applies the saved recency weighting to seven resolved single-candle outcomes per directional model in this research study.

from collections import deque
from math import fsum

from research_evidence import weighted_groups


WINDOW = 7


class DirectionalFitness:
    def __init__(self, evidence, roster, first_target, policy):
        origins = sorted(evidence['targets'].items())
        self.first = next(at for at, target in origins if target == first_target)
        self.seed = {at for at, _ in [item for item in origins if item[0] < self.first][-WINDOW:]}
        if len(self.seed) != WINDOW:
            raise ValueError('Seven shared initialization targets are required.')
        self.targets = [target for at, target in origins if at in self.seed]
        self.half_life = policy['half_life'] if policy['directional_weight'] == 'decay' else None
        self.unit = policy['fitness_decay_unit']
        self.latest_share = 1/3 if policy['fitness_latest_share'] == 'one_third' else None
        self.eligible = {}
        self.windows = {model: deque(maxlen=WINDOW) for model in roster}
        self.position = dict.fromkeys(roster, 0)
        self.seed_available = {}
        self.ready_at = {}
        self.cutoff = None
        for model in roster:
            graded = evidence['grades'].get(model + '@1', ())
            rows = [row for row in graded if row[2] in self.seed or row[2] >= self.first]
            if len({row[0] for row in rows}) != len(rows) or any(row[2] >= row[0] for row in rows):
                raise ValueError(f'Invalid chronological next-candle answers for {model}.')
            self.eligible[model] = sorted(rows)
            self.seed_available[model] = sum(row[0] <= self.first and row[2] in self.seed for row in rows)

    def observe(self, at):
        if self.cutoff is not None and at < self.cutoff:
            raise ValueError('Fitness decisions must be processed chronologically.')
        self.cutoff = at
        factors = {}
        for model, rows in self.eligible.items():
            index = self.position[model]
            window = self.windows[model]
            while index < len(rows) and rows[index][0] <= at:
                window.append(rows[index])
                index += 1
            self.position[model] = index
            if len(window) == WINDOW:
                self.ready_at.setdefault(model, at)
                weighted = weighted_groups([list(window)], self.half_life, unit=self.unit,
                                           latest_share=self.latest_share)
                factors[model] = fsum(weight * correct for (_, correct, _), weight in weighted)
                if not -1e-12 <= factors[model] <= 1 + 1e-12:
                    raise ValueError(f'Invalid Fit Factor for {model}.')
                factors[model] = min(1., max(0., factors[model]))
            else:
                factors[model] = None
        return factors
