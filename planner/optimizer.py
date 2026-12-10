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
            or f"No fuel station between mile {gap_start:.0f} and mile {gap_end:.0f} "
            f"of the route, which is beyond the vehicle's range."
        )


def optimize(nodes, total_miles, tank_miles, mpg):
    dest = int(round(total_miles))
    pos = np.minimum(np.rint([n.mile for n in nodes]).astype(int), dest)
    legs = np.diff(np.append(pos, dest))
    if (too_far := np.flatnonzero(legs > tank_miles)).size:
        i = too_far[0]
        end = nodes[i + 1].mile if i + 1 < len(nodes) else total_miles
        raise InfeasibleRoute(nodes[i].mile, end)

    levels = np.arange(tank_miles + 1)
    choice = np.full((len(nodes), levels.size), -1, dtype=np.int16)
    after = np.zeros(levels.size)  # cost-to-go at the destination: arriving with any fuel is fine

    for i in range(len(nodes) - 1, -1, -1):
        node, d = nodes[i], legs[i]
        reach = np.full(levels.size, np.inf)  # cost-to-go when leaving node i with g units
        reach[d:] = after[: levels.size - d]
        per_unit = node.price / mpg
        best_g, best_val = _suffix_argmin(levels * per_unit + reach)
        buy = node.stop_cost - levels * per_unit + np.append(best_val[1:], np.inf)
        use = buy < reach
        choice[i] = np.where(use, np.append(best_g[1:], -1), -1)
        after = np.where(use, buy, reach)

    if not np.isfinite(after[0]):
        raise InfeasibleRoute(0, total_miles)

    purchases, fill_levels, fuel = [], [], 0
    for i, node in enumerate(nodes):
        g = int(choice[i, fuel])
        if g >= 0:
            gallons = (g - fuel) / mpg
            purchases.append([node, gallons])
            fill_levels.append(g)
            fuel = g
        fuel -= int(legs[i])

    # Whole-mile rounding leaves at most half a mile of fuel unaccounted for; put it
    # on the purchase with the most room left in the tank.
    remainder = (total_miles - dest) / mpg
    if remainder and purchases:
        k = (
            int(np.argmin(fill_levels))
            if remainder > 0
            else max(range(len(purchases)), key=lambda j: purchases[j][1])
        )
        purchases[k][1] += remainder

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
