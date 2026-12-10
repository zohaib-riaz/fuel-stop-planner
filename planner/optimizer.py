"""Choose where to buy fuel and how much.

Dynamic programming over (node, fuel on arrival), with fuel counted in miles of
range (1 unit = 1 mile, so a 500-mile tank has 501 levels). Each node either gets
skipped or we buy up to some level g; buying costs fuel plus the node's fixed
stop cost (the per-stop penalty and any detour). Minimizing fuel + stop costs
avoids plans with a dozen tiny top-ups, and with a zero penalty it is the exact
cheapest plan.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Node:
    mile: float
    price: float
    stop_cost: float
    ref: object = None


@dataclass(frozen=True)
class Purchase:
    node: Node
    gallons: float
    cost: float


@dataclass(frozen=True)
class FuelPlan:
    purchases: list
    total_gallons: float
    total_cost: float


class InfeasibleRoute(Exception):
    def __init__(self, gap_start, gap_end, message=None):
        self.gap_start, self.gap_end = gap_start, gap_end
        super().__init__(
            message
            or f"The price data has no station between mile {gap_start:.0f} and mile {gap_end:.0f} "
            f"of the route, which is beyond the vehicle's range."
        )


def optimize(nodes, total_miles, tank_miles, mpg):
    miles = np.array([n.mile for n in nodes], dtype=float)
    exact = np.diff(np.append(miles, total_miles))
    legs = np.diff(np.rint(np.append(miles, total_miles)).astype(int))
    # Whole-mile positions can be off by up to a mile per leg, so every arrival keeps
    # one unit in reserve; purchases below are worked out in exact miles.
    if (too_far := np.flatnonzero(legs >= tank_miles)).size:
        i = too_far[0]
        end = nodes[i + 1].mile if i + 1 < len(nodes) else total_miles
        raise InfeasibleRoute(nodes[i].mile, end)

    levels = np.arange(tank_miles + 1)
    choice = np.full((len(nodes), levels.size), -1, dtype=np.int16)
    after = np.zeros(levels.size)  # cost-to-go at the destination: arriving with any fuel is fine

    for i in range(len(nodes) - 1, -1, -1):
        node, d = nodes[i], legs[i]
        reach = np.full(levels.size, np.inf)  # cost-to-go when leaving node i with g units
        reach[d + 1 :] = after[1 : levels.size - d]
        per_unit = node.price / mpg
        best_g, best_val = _suffix_argmin(levels * per_unit + reach)
        buy = node.stop_cost - levels * per_unit + np.append(best_val[1:], np.inf)
        use = buy < reach
        choice[i] = np.where(use, np.append(best_g[1:], -1), -1)
        after = np.where(use, buy, reach)

    if not np.isfinite(after[0]):
        raise InfeasibleRoute(0, total_miles)

    purchases, level, fuel = [], 0, 0.0
    for i, node in enumerate(nodes):
        g = int(choice[i, level])
        if g >= 0:
            if g > fuel:
                purchases.append([node, (g - fuel) / mpg])
                fuel = float(g)
            level = g
        level -= int(legs[i])
        fuel -= exact[i]

    # The reserve leaves a little fuel at the end; take it back from the last purchases.
    spare = fuel / mpg
    for p in reversed(purchases):
        cut = min(spare, p[1])
        p[1] -= cut
        spare -= cut
    purchases = [p for p in purchases if p[1] > 1e-9]

    result = [Purchase(n, gal, gal * n.price) for n, gal in purchases]
    return FuelPlan(
        purchases=result,
        total_gallons=sum(p.gallons for p in result),
        total_cost=sum(p.cost for p in result),
    )


def _suffix_argmin(values):
    """For each f: the smallest g >= f minimizing values[g], and that minimum."""
    rev = values[::-1]
    best = np.minimum.accumulate(rev)
    idx = np.maximum.accumulate(np.where(rev == best, np.arange(rev.size), 0))
    return (values.size - 1 - idx)[::-1], best[::-1]
