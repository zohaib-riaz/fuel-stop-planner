"""Small distance and geometry helpers used by the corridor search."""

import math

import numpy as np

EARTH_RADIUS_MILES = 3958.8
MILES_PER_DEG_LAT = 69.09


def haversine(lat1, lng1, lat2, lng2):
    """Distance in miles between two points on the Earth."""
    lat1, lng1, lat2, lng2 = map(np.radians, (lat1, lng1, lat2, lng2))
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def to_xyz(lat, lng):
    """Points on a unit sphere, so a k-d tree can search them."""
    lat, lng = np.radians(lat), np.radians(lng)
    return np.column_stack([np.cos(lat) * np.cos(lng), np.cos(lat) * np.sin(lng), np.sin(lat)])


def chord(miles):
    """Straight-line distance on the unit sphere for a given number of miles."""
    return 2 * math.sin(miles / EARTH_RADIUS_MILES / 2)


def densify(points, max_step_miles=1.0):
    """Insert points so no gap exceeds max_step_miles. Returns (points, cumulative miles)."""
    seg = haversine(points[:-1, 0], points[:-1, 1], points[1:, 0], points[1:, 1])
    parts = np.maximum(1, np.ceil(seg / max_step_miles).astype(int))
    starts = np.repeat(points[:-1], parts, axis=0)
    ends = np.repeat(points[1:], parts, axis=0)
    frac = np.concatenate([np.arange(n) / n for n in parts])[:, None]
    dense = np.vstack([starts + (ends - starts) * frac, points[-1:]])
    step = haversine(dense[:-1, 0], dense[:-1, 1], dense[1:, 0], dense[1:, 1])
    return dense, np.concatenate([[0.0], np.cumsum(step)])


def simplify(points, tolerance_miles=0.3):
    """Ramer-Douglas-Peucker on a local flat projection."""
    if len(points) < 3:
        return points
    xy = np.column_stack(
        [
            points[:, 1] * MILES_PER_DEG_LAT * math.cos(math.radians(points[:, 0].mean())),
            points[:, 0] * MILES_PER_DEG_LAT,
        ]
    )
    keep = np.zeros(len(points), dtype=bool)
    keep[[0, -1]] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg = xy[b] - xy[a]
        rel = xy[a + 1 : b] - xy[a]
        length = np.hypot(*seg)
        if length == 0:
            dist = np.hypot(rel[:, 0], rel[:, 1])
        else:
            dist = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / length
        i = int(np.argmax(dist))
        if dist[i] > tolerance_miles:
            mid = a + 1 + i
            keep[mid] = True
            stack += [(a, mid), (mid, b)]
    return points[keep]
