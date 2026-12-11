"""Choose where to buy fuel and how much.

Dynamic programming over (node, fuel on arrival), with fuel counted in tenths of a
mile of range (a 500-mile tank has 5,001 levels). Each node either gets skipped or
we buy up to some level g; buying costs fuel plus the node's fixed stop cost (the
per-stop penalty and any detour). With a zero penalty that is the cheapest fuel, which
can mean frequent small top-ups; a penalty trades a little fuel cost for fewer stops.
With a zero penalty the plan is within about a cent per stop of the exact cheapest
one; the gap comes from the 0.1-mile reserve below.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Node:
    """A place to buy fuel: its mile on the route, price, and the fixed cost of stopping."""

    mile: float
    price: float
    stop_cost: float
    ref: object = None


@dataclass(frozen=True)
class Purchase:
    """How much fuel to buy at a node, and what it costs."""

    node: Node
    gallons: float
    cost: float


@dataclass(frozen=True)
class FuelPlan:
    """All purchases for the trip, with totals."""

    purchases: list
    total_gallons: float
    total_cost: float


class InfeasibleRoute(Exception):
    """Part of the route is longer than the tank with no station."""

    def __init__(self, gap_start, gap_end, message=None):
        self.gap_start, self.gap_end = gap_start, gap_end
        start, end = round(gap_start, 1), round(gap_end, 1)
        super().__init__(
            message
            or f"The price data has no station between mile {start:g} and mile {end:g} "
            f"of the route, which is beyond the vehicle's range."
        )


UNITS_PER_MILE = 10


def optimize(nodes, total_miles, tank_miles, mpg):
    """Cheapest purchases to finish the trip without running dry or overfilling."""
    miles = np.array([n.mile for n in nodes], dtype=float)
    exact = np.diff(np.append(miles, total_miles))
    tank = int(round(tank_miles * UNITS_PER_MILE))
    legs = np.diff(np.rint(np.append(miles, total_miles) * UNITS_PER_MILE).astype(int))
    # Rounded positions can be off by up to one unit per leg, so every arrival keeps
    # one unit (0.1 mile) in reserve; purchases below are worked out in exact miles.
    if (too_far := np.flatnonzero(legs >= tank)).size:
        i = too_far[0]
        end = nodes[i + 1].mile if i + 1 < len(nodes) else total_miles
        raise InfeasibleRoute(nodes[i].mile, end)

    levels = np.arange(tank + 1)
    choice = np.full((len(nodes), levels.size), -1, dtype=np.int32)
    after = np.zeros(levels.size)  # cost-to-go at the destination: arriving with any fuel is fine

    for i in range(len(nodes) - 1, -1, -1):
        node, d = nodes[i], legs[i]
        reach = np.full(levels.size, np.inf)  # cost-to-go when leaving node i with g units
        reach[d + 1 :] = after[1 : levels.size - d]
        per_unit = node.price / (mpg * UNITS_PER_MILE)
        best_g, best_val = _suffix_argmin(levels * per_unit + reach)
        buy = node.stop_cost - levels * per_unit + np.append(best_val[1:], np.inf)
        use = buy < reach
        choice[i] = np.where(use, np.append(best_g[1:], -1), -1)
        after = np.where(use, buy, reach)

    bought, level, fuel = {}, 0, 0.0
    for i in range(len(nodes)):
        g = int(choice[i, level])
        if g >= 0:
            target = g / UNITS_PER_MILE
            if target > fuel:
                bought[i] = (target - fuel) / mpg
                fuel = target
            level = g
        level -= int(legs[i])
        fuel -= exact[i]

    _drop_reserve_stops(nodes, bought, exact, mpg)
    # The reserve leaves a little fuel at the end; take it back from the last purchases.
    spare = (sum(bought.values()) * mpg - exact.sum()) / mpg
    for i in sorted(bought, reverse=True):
        cut = min(spare, bought[i])
        bought[i] -= cut
        spare -= cut

    result = [
        Purchase(nodes[i], gal, gal * nodes[i].price)
        for i, gal in sorted(bought.items())
        if gal > 1e-9
    ]
    return FuelPlan(
        purchases=result,
        total_gallons=sum(p.gallons for p in result),
        total_cost=sum(p.cost for p in result),
    )


def _drop_reserve_stops(nodes, bought, exact, mpg):
    """Remove stops that buy no more than two reserve units (0.2 mile) when skipping is cheaper.

    The skipped fuel is bought at the next stop instead, so its fill level is unchanged;
    the drop is kept only if the tank stays above empty on the way there.
    """
    reserve_gallons = 2 / UNITS_PER_MILE / mpg
    changed = True
    while changed:
        changed = False
        arrive, fuel = [], 0.0
        for i, leg in enumerate(exact):
            fuel += bought.get(i, 0.0) * mpg - leg
            arrive.append(fuel)
        stops = sorted(bought)
        for k, i in enumerate(stops[1:], 1):
            gal = bought[i]
            if gal > reserve_gallons:
                continue
            nxt = stops[k + 1] if k + 1 < len(stops) else None
            until = nxt if nxt is not None else len(exact)
            if min(arrive[i:until]) < gal * mpg - 1e-9:
                continue
            later_price = nodes[nxt].price if nxt is not None else 0.0
            if gal * (later_price - nodes[i].price) - nodes[i].stop_cost >= 0:
                continue
            del bought[i]
            if nxt is not None:
                bought[nxt] += gal
            changed = True
            break


def _suffix_argmin(values):
    """For each f: the smallest g >= f minimizing values[g], and that minimum."""
    rev = values[::-1]
    best = np.minimum.accumulate(rev)
    idx = np.maximum.accumulate(np.where(rev == best, np.arange(rev.size), 0))
    return (values.size - 1 - idx)[::-1], best[::-1]
