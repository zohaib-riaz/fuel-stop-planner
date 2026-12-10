import numpy as np
import pytest

from planner.geo import densify, haversine, simplify


def test_haversine_chicago_houston():
    assert haversine(41.88, -87.63, 29.76, -95.37) == pytest.approx(940, abs=5)


def test_haversine_vectorized():
    d = haversine(
        np.array([0.0, 0.0]), np.array([0.0, 0.0]), np.array([0.0, 1.0]), np.array([1.0, 0.0])
    )
    assert d == pytest.approx([69.1, 69.1], abs=0.2)


def test_densify_caps_spacing():
    pts = np.array([[35.0, -100.0], [35.0, -99.825]])  # ~9.9 mi
    dense, cum = densify(pts, max_step_miles=1.0)
    steps = haversine(dense[:-1, 0], dense[:-1, 1], dense[1:, 0], dense[1:, 1])
    assert steps.max() <= 1.0 + 1e-9
    assert cum[-1] == pytest.approx(haversine(35, -100, 35, -99.825))
    assert len(cum) == len(dense)


def test_simplify_straight_line():
    pts = np.column_stack([np.full(1000, 35.0), np.linspace(-100, -95, 1000)])
    assert len(simplify(pts, tolerance_miles=0.3)) == 2


def test_simplify_keeps_corner():
    pts = np.array([[35.0, -100.0], [35.0, -99.0], [36.0, -99.0]])
    assert len(simplify(pts, tolerance_miles=0.3)) == 3
