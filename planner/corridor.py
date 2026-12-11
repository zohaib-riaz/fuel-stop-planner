"""Finds the fuel stations close to the route and their mile marker along it."""

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from planner.geo import chord, densify, haversine, to_xyz


@dataclass(frozen=True)
class Candidate:
    """A station near the route: which one, at what mile, and how far off the road."""

    index: int
    mile: float
    offset_miles: float


def stations_along(route, stations, corridor_miles):
    """Stations within corridor_miles of the route, sorted by mile."""
    if len(stations.prices) == 0:
        return []
    dense, cum = densify(route.points)
    tree = cKDTree(to_xyz(dense[:, 0], dense[:, 1]))
    dist, idx = tree.query(
        to_xyz(stations.lat, stations.lng), distance_upper_bound=chord(corridor_miles)
    )
    near = np.flatnonzero(np.isfinite(dist))
    scale = route.distance_miles / cum[-1] if cum[-1] else 1.0
    offsets = haversine(stations.lat[near], stations.lng[near], *dense[idx[near]].T)
    found = [
        Candidate(index=int(i), mile=float(cum[j] * scale), offset_miles=float(off))
        for i, j, off in zip(near, idx[near], offsets, strict=True)
    ]
    return sorted(found, key=lambda c: (c.mile, c.index))
