import random
import time

import pytest

from planner.optimizer import InfeasibleRoute, Node, optimize

TANK, MPG = 500, 10.0


def nodes_from(pairs, penalty=0.0):
    out = [Node(mile=pairs[0][0], price=pairs[0][1], stop_cost=0.0, ref="start")]
    out += [Node(mile=m, price=p, stop_cost=penalty, ref=i) for i, (m, p) in enumerate(pairs[1:])]
    return out


def simulate(plan, nodes, total_miles):
    """Walk the route; return (min fuel on arrival, max fuel after buying) in gallons."""
    bought = {id(p.node): p.gallons for p in plan.purchases}
    fuel, pos, low, high = 0.0, 0.0, 0.0, 0.0
    for n in nodes:
        fuel -= (n.mile - pos) / MPG
        low = min(low, fuel)
        fuel += bought.get(id(n), 0.0)
        high = max(high, fuel)
        pos = n.mile
    fuel -= (total_miles - pos) / MPG
    return min(low, fuel), high, fuel


def exact_cost(nodes, total):
    """Reference: classic greedy (cheapest-ahead) minimum-cost refuelling."""
    pos = [n.mile for n in nodes] + [total]
    cost, fuel, i = 0.0, 0.0, 0
    cap = TANK / MPG
    while pos[i] < total:
        reach = pos[i] + TANK
        cheaper = next(
            (
                j
                for j in range(i + 1, len(nodes))
                if pos[j] <= reach and nodes[j].price < nodes[i].price
            ),
            None,
        )
        if cheaper is not None:
            target = cheaper
            need = (pos[target] - pos[i]) / MPG
            buy = max(0.0, need - fuel)
        elif total <= reach:
            target = len(nodes)
            buy = max(0.0, (total - pos[i]) / MPG - fuel)
        else:
            options = [j for j in range(i + 1, len(nodes)) if pos[j] <= reach]
            target = min(options, key=lambda j: nodes[j].price)
            buy = cap - fuel
        cost += buy * nodes[i].price
        fuel += buy - (pos[target] - pos[i]) / MPG
        i = target
        if i == len(nodes):
            break
    return cost


def random_case(rng, penalty):
    miles, pairs = 0, [(0, rng.uniform(2.5, 4.5))]
    for _ in range(rng.randint(4, 59)):
        miles += rng.randint(0, 450)
        pairs.append((miles, round(rng.uniform(2.5, 4.5), 3)))
    total = miles + rng.randint(1, 450)
    return nodes_from(pairs, penalty), total


def test_tank_never_over_or_under():
    rng = random.Random(7)
    for _ in range(300):
        penalty = rng.choice([0, 5, 10, 25])
        nodes, total = random_case(rng, penalty)
        plan = optimize(nodes, total, TANK, MPG)
        low, high, end = simulate(plan, nodes, total)
        assert low >= -1e-9 and high <= TANK / MPG + 1e-9 and abs(end) < 1e-9


def test_total_gallons_equals_distance():
    nodes, total = nodes_from([(0, 3.0), (300, 2.8), (700, 3.1)], 10), 1083.7
    plan = optimize(nodes, total, TANK, MPG)
    assert plan.total_gallons == pytest.approx(total / MPG)
    assert plan.total_cost == pytest.approx(sum(p.gallons * p.node.price for p in plan.purchases))


def test_zero_penalty_close_to_exact_optimum():
    rng = random.Random(11)
    for _ in range(200):
        nodes, total = random_case(rng, 0)
        plan = optimize(nodes, total, TANK, MPG)
        best = exact_cost(nodes, total)
        # the 0.1-mile arrival reserve costs at most 0.01 gal at the price spread per stop
        assert best - 1e-6 <= plan.total_cost <= best + 0.01 * 2.0 * len(plan.purchases) + 1e-6


def test_more_penalty_never_more_stops():
    rng = random.Random(3)
    for _ in range(50):
        base, total = random_case(rng, 0)
        stops, costs = [], []
        for penalty in (0, 5, 10, 25, 100):
            nodes = [base[0]] + [Node(n.mile, n.price, penalty, n.ref) for n in base[1:]]
            plan = optimize(nodes, total, TANK, MPG)
            stops.append(sum(p.node.ref != "start" for p in plan.purchases))
            costs.append(plan.total_cost)
        assert stops == sorted(stops, reverse=True)
        assert all(b >= a - 1e-6 for a, b in zip(costs, costs[1:], strict=False))


def test_long_route_reasonable_stops():
    rng = random.Random(5)
    pairs = [(m, 3.0 + rng.uniform(-0.3, 0.3)) for m in range(0, 3000, 20)]
    plan = optimize(nodes_from(pairs, 10), 3000, TANK, MPG)
    assert sum(p.node.ref != "start" for p in plan.purchases) <= 9


def test_start_far_from_first_station():
    nodes = nodes_from([(0, 3.5), (228, 2.9), (600, 3.0)], 10)
    plan = optimize(nodes, 900, TANK, MPG)
    first = plan.purchases[0]
    assert first.node.ref == "start" and first.gallons >= 22.8 - 1e-9
    low, high, _ = simulate(plan, nodes, 900)
    assert low >= -1e-9 and high <= 50 + 1e-9


def test_infeasible_gap():
    with pytest.raises(InfeasibleRoute) as e:
        optimize(nodes_from([(0, 3.0), (600, 3.0)]), 900, TANK, MPG)
    assert (e.value.gap_start, e.value.gap_end) == (0, 600)


def test_infeasible_tail():
    with pytest.raises(InfeasibleRoute) as e:
        optimize(nodes_from([(0, 3.0), (100, 3.0)]), 700, TANK, MPG)
    assert (e.value.gap_start, e.value.gap_end) == (100, 700)


def test_shared_positions_are_fine():
    nodes = nodes_from([(0, 3.0), (250, 3.2), (250, 2.7), (250, 3.5)], 10)
    plan = optimize(nodes, 600, TANK, MPG)
    assert [p.node.price for p in plan.purchases if p.node.ref != "start"] == [2.7]


def test_fast_enough():
    rng = random.Random(1)
    pairs = sorted((rng.uniform(0, 3000), rng.uniform(2.7, 4)) for _ in range(450))
    pairs[0] = (0, 3.0)
    start = time.perf_counter()
    optimize(nodes_from(pairs, 10), 3000, TANK, MPG)
    assert time.perf_counter() - start < 0.2


def test_fractional_miles_never_overfill_or_run_dry():
    rng = random.Random(23)
    tank = 50
    for _ in range(1500):
        miles, pairs = 0.0, [(0.0, rng.uniform(2.5, 4.5))]
        for _ in range(rng.randint(2, 12)):
            miles += rng.uniform(0, 49.4)
            pairs.append((miles, rng.uniform(2.5, 4.5)))
        total = miles + rng.uniform(0.1, 49.4)
        nodes = nodes_from(pairs, rng.choice([0, 1, 3]))
        try:
            plan = optimize(nodes, total, tank, MPG)
        except InfeasibleRoute:
            continue
        bought = {id(p.node): p.gallons for p in plan.purchases}
        fuel, pos = 0.0, 0.0
        for n in nodes:
            fuel -= (n.mile - pos) / MPG
            assert fuel >= -1e-9
            fuel += bought.get(id(n), 0.0)
            assert fuel <= tank / MPG + 1e-9
            pos = n.mile
        assert fuel - (total - pos) / MPG == pytest.approx(0, abs=1e-9)
        assert all(p.gallons > 0 for p in plan.purchases)


@pytest.mark.parametrize("leg", [499.4, 499.5, 499.8, 499.85])
def test_almost_full_tank_leg_is_feasible(leg):
    nodes = nodes_from([(0, 3.0), (leg, 2.0)])
    plan = optimize(nodes, leg + 300, TANK, MPG)
    low, high, end = simulate(plan, nodes, leg + 300)
    assert low >= -1e-9 and high <= TANK / MPG + 1e-9 and end == pytest.approx(0, abs=1e-9)


def test_gap_message_gives_exact_miles():
    with pytest.raises(InfeasibleRoute) as e:
        optimize(nodes_from([(0, 3.0), (120.4, 3.0)]), 640.7, TANK, MPG)
    assert "mile 120.4 and mile 640.7" in str(e.value)


def test_reserve_does_not_force_a_needless_stop():
    nodes = [Node(0, 3.0, 0, "start"), Node(100, 3.5, 10, "A"), Node(499.95, 2.0, 10, "B")]
    plan = optimize(nodes, 990, TANK, MPG)
    assert [p.node.ref for p in plan.purchases] == ["start", "B"]
    low, high, end = simulate(plan, nodes, 990)
    assert low >= -1e-9 and high <= TANK / MPG + 1e-9 and end == pytest.approx(0, abs=1e-9)
    assert plan.total_cost == pytest.approx(50 * 3.0 + 49.0 * 2.0)


def test_penalised_plans_never_carry_a_reserve_sized_stop():
    rng = random.Random(5)
    for _ in range(400):
        miles, pairs = 0.0, [(0.0, rng.uniform(2.5, 4.5))]
        for _ in range(rng.randint(2, 10)):
            miles += rng.choice([rng.uniform(0, 499.99), rng.uniform(499.8, 499.99)])
            pairs.append((miles, rng.uniform(2.5, 4.5)))
        total = miles + rng.uniform(1, 499.8)
        nodes = nodes_from(pairs, rng.choice([1, 10, 25]))
        try:
            plan = optimize(nodes, total, TANK, MPG)
        except InfeasibleRoute:
            continue
        low, high, end = simulate(plan, nodes, total)
        assert low >= -1e-9 and high <= TANK / MPG + 1e-9 and end == pytest.approx(0, abs=1e-9)
        assert all(p.gallons > 0.02 or p.node.ref == "start" for p in plan.purchases)


def test_large_tank_settings_still_plan():
    plan = optimize(nodes_from([(0, 3.0)]), 3500, 4000, MPG)
    assert plan.total_gallons == pytest.approx(350)
