"""Coverage audit of the 2025 oblique flight, from the vendor footprint tables.

Run:  python audit.py <output folder> [nofiles]
      ("nofiles" skips the check that every listed frame is on disk, about 2.5 minutes)
Needs: numpy, pillow, pyproj. Reads the library on D: only.
"""

import json
import math
import os
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # serve.py, the viewer service
import serve  # noqa: E402

OUT = Path(sys.argv[1])
FP = Path(r"D:/Supplemental Data/Image Polygon Shape Files/MIVANB25-WHS")
SP = "+proj=lcc +lat_0=41.5 +lon_0=-84.366666666667 +lat_1=43.666666666667 +lat_2=42.1 +x_0=4000000 +y_0=0 +ellps=GRS80 +units=ft +no_defs"
to_ll = Transformer.from_crs(SP, "EPSG:4326", always_xy=True)

rows = []
for k in ("NOB", "COB"):
    rows += list(serve.read_dbf(FP / f"MIVANB25-WHS_{k}.dbf"))
rows = [r for r in rows if r["ShotType"] == "Ob"]
print("oblique frames in tables:", len(rows))

res = {"frames": len(rows)}
by = Counter((r["ShotLevel"], r["ShotOrient"]) for r in rows)
res["by_level_dir"] = {f"{a}{b}": n for (a, b), n in sorted(by.items())}
for lvl in "NC":
    g = np.array([float(r["GSD"]) for r in rows if r["ShotLevel"] == lvl])
    d = sorted(r["ShotDate"][:10] for r in rows if r["ShotLevel"] == lvl)
    days = Counter(d)
    res[f"gsd_{lvl}"] = {
        "min_m": g.min(),
        "median_m": float(np.median(g)),
        "max_m": g.max(),
        "median_in": float(np.median(g)) / 0.0254,
        "max_in": g.max() / 0.0254,
    }
    res[f"dates_{lvl}"] = {"first": d[0], "last": d[-1], "days": dict(sorted(days.items()))}
    dims = Counter((r["ImageCols"], r["ImageRows"]) for r in rows if r["ShotLevel"] == lvl)
    res[f"dims_{lvl}"] = {f"{a}x{b}": n for (a, b), n in dims.items()}

# Sample grid over the ortho mosaic tiles (the area the county was delivered).
tiles = []
for name in ("src_coarse.txt", "src_fine.txt"):
    for line in Path(r"D:/cadastra-imagery/vanburen-2025", name).read_text().split("\n"):
        line = line.strip()
        if not line:
            continue
        stem = Path(line.replace("\\", "/")).name
        e, n = stem.split("E")[0], stem.split("E")[1].split("N")[0]
        tiles.append((name == "src_fine.txt", int(e), int(n)))
E0, N0, STEP = 12579360.40872082, 272976.0, 2640.0
cells = {}
for fine, e, n in tiles:
    j = math.ceil((e * 1000 - E0) / STEP)  # name carries the easting in thousands, rounded down
    i = round((n - N0) / STEP)
    cells[(j, i)] = cells.get((j, i), False) or fine
print("ortho tiles:", len(cells), "of which 3 inch:", sum(cells.values()))
K = 4
px, py, pf, pj, pi = [], [], [], [], []
for (j, i), fine in cells.items():
    for a in range(K):
        for b in range(K):
            px.append(E0 + (j + (a + 0.5) / K) * STEP)
            py.append(N0 + (i + (b + 0.5) / K) * STEP)
            pf.append(fine)
            pj.append(j * K + a)
            pi.append(i * K + b)
lon, lat = to_ll.transform(np.array(px), np.array(py))
pf = np.array(pf)
print("sample points:", len(lon), "spacing ft:", STEP / K)

idx = {(lvl, d): k for k, (lvl, d) in enumerate((a, b) for a in "NC" for b in "NESW")}
counts = np.zeros((8, len(lon)), dtype=np.int16)
t0 = time.time()
for r in rows:
    c = [(float(r[f"{k}x"]), float(r[f"{k}y"])) for k in ("UL", "UR", "LR", "LL")]
    xs, ys = [p[0] for p in c], [p[1] for p in c]
    m = np.nonzero((lon >= min(xs)) & (lon <= max(xs)) & (lat >= min(ys)) & (lat <= max(ys)))[0]
    if not len(m):
        continue
    x, y = lon[m], lat[m]
    sign = None
    inside = np.ones(len(m), bool)
    for q in range(4):
        (x1, y1), (x2, y2) = c[q], c[(q + 1) % 4]
        cr = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
        s = cr >= 0
        sign = s if sign is None else sign
        inside &= s == sign
    counts[idx[(r["ShotLevel"], r["ShotOrient"])], m[inside]] += 1
print("counted in", round(time.time() - t0, 1), "s")

n4 = (counts[:4] > 0).sum(0)
c4 = (counts[4:] > 0).sum(0)
any4 = ((counts[:4] + counts[4:]) > 0).sum(0)


def pct(mask, within=None):
    within = np.ones(len(mask), bool) if within is None else within
    return round(100 * mask[within].mean(), 1)


res["coverage"] = {
    "points": len(lon),
    "any_oblique_all_4_dirs": pct(any4 == 4),
    "no_oblique_at_all": pct(any4 == 0),
    "neighborhood_all_4_dirs": pct(n4 == 4),
    "neighborhood_any": pct(n4 > 0),
    "community_all_4_dirs": pct(c4 == 4),
    "neighborhood_all_4_dirs_in_3in_ortho_area": pct(n4 == 4, pf),
    "neighborhood_all_4_dirs_in_6in_only_area": pct(n4 == 4, ~pf),
    "share_of_area_with_3in_ortho": pct(pf),
}
tot = counts.sum(0)
res["views_per_point"] = {
    "median": float(np.median(tot)),
    "p10": float(np.percentile(tot, 10)),
    "p90": float(np.percentile(tot, 90)),
    "max": int(tot.max()),
}
res["neigh_views_where_covered"] = {"median": float(np.median(counts[:4].sum(0)[n4 == 4]))}
res["comm_views_where_covered"] = {"median": float(np.median(counts[4:].sum(0)[c4 == 4]))}

# Map: dark green = neighborhood 4 dirs, light green = community 4 dirs, orange = partial, red = none.
pj, pi = np.array(pj), np.array(pi)
W, H = pj.max() - pj.min() + 1, pi.max() - pi.min() + 1
img = np.full((H, W, 3), 255, np.uint8)
col = np.where(
    (n4 == 4)[:, None],
    (20, 110, 60),
    np.where(
        (c4 == 4)[:, None],
        (150, 205, 150),
        np.where((any4 > 0)[:, None], (240, 160, 40), (200, 40, 40)),
    ),
).astype(np.uint8)
img[pi.max() - pi, pj - pj.min()] = col
Image.fromarray(img).resize((W * 4, H * 4), Image.NEAREST).save(OUT / "coverage_map.png")

# Are the files there? One directory scan per folder named in the tables.
t0 = time.time()
want = {}
rows = [] if len(sys.argv) > 2 else rows
for r in rows:
    want.setdefault(r["ImagePath"].replace("\\", "/").strip("/"), []).append(
        r["ImageName"] + "." + r["ImageExt"]
    )
missing, size, n = [], 0, 0
for folder, names in want.items():
    d = Path("D:/MIVANB25-LIB/MIVANB25-WHS") / folder
    try:
        have = {e.name.lower(): e.stat().st_size for e in os.scandir(d)}
    except OSError:
        have = {}
    for nm in names:
        s = have.get(nm.lower())
        if s is None:
            missing.append(nm)
        else:
            size += s
            n += 1
res["files"] = {
    "found": n,
    "missing": len(missing),
    "missing_examples": missing[:5],
    "total_gb": round(size / 1e9, 1),
    "mean_mb": round(size / max(n, 1) / 1e6, 1),
    "scan_s": round(time.time() - t0, 1),
}
(OUT / "audit.json").write_text(json.dumps(res, indent=1, default=float))
print(json.dumps(res, indent=1, default=float))
