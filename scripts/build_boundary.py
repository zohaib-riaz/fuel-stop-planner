"""Build data/us_boundary.json from the Census cartographic boundary shapefile.

Usage: python scripts/build_boundary.py cb_2024_us_nation_5m.shp
Source: https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_nation_5m.zip
"""

import json
import struct
import sys
from pathlib import Path


def read_rings(path):
    data = Path(path).read_bytes()
    pos, rings = 100, []
    while pos < len(data):
        _, length = struct.unpack(">ii", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length * 2]
        pos += 8 + length * 2
        if struct.unpack("<i", body[:4])[0] != 5:
            continue
        n_parts, n_points = struct.unpack("<ii", body[36:44])
        parts = list(struct.unpack(f"<{n_parts}i", body[44 : 44 + 4 * n_parts])) + [n_points]
        start = 44 + 4 * n_parts
        pts = struct.unpack(f"<{2 * n_points}d", body[start : start + 16 * n_points])
        for a, b in zip(parts, parts[1:], strict=False):
            rings.append([[round(pts[2 * i], 4), round(pts[2 * i + 1], 4)] for i in range(a, b)])
    return rings


if __name__ == "__main__":
    rings = read_rings(sys.argv[1])
    out = Path(__file__).resolve().parent.parent / "data" / "us_boundary.json"
    out.write_text(json.dumps(rings, separators=(",", ":")))
    print(f"{len(rings)} rings, {sum(map(len, rings))} points -> {out}")
