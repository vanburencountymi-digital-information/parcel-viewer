"""Summarize accuracy.json from accuracy.py.  Run:  python analyze.py results/accuracy.json"""

import json
import sys
from pathlib import Path

import numpy as np

r = json.loads(Path(sys.argv[1]).read_text())
print("measurements:", len(r), "sites:", len({x["site"] for x in r}))
good = [
    x
    for x in r
    if x["score"] >= 0.30 and x["score"] / max(x["second"], 1e-6) >= 1.2 and not x["edge"]
]
print(
    "confident matches:",
    len(good),
    f"({100 * len(good) / len(r):.0f}%)",
    "hit search edge:",
    sum(x["edge"] for x in r),
)


def stats(label, xs):
    if len(xs) < 5:
        print(f"{label:46s} n={len(xs)} (too few)")
        return
    e = np.array([np.hypot(x["dx"], x["dy"]) for x in xs])
    dx, dy = np.median([x["dx"] for x in xs]), np.median([x["dy"] for x in xs])
    print(
        f"{label:46s} n={len(xs):3d} median {np.median(e):5.1f} ft  p90 {np.percentile(e, 90):5.1f}  max {e.max():5.1f}"
        f"  within 5 ft {100 * (e <= 5).mean():3.0f}%  within 10 ft {100 * (e <= 10).mean():3.0f}%  bias E {dx:+.1f} N {dy:+.1f}"
    )


def off(x):
    """0 = the point is at the frame centre, 1 = at an edge."""
    return max(abs(x["u"] - 0.5), abs(x["v"] - 0.5)) * 2


stats("all confident", good)
for lvl, nm in (("N", "neighborhood"), ("C", "community")):
    g = [x for x in good if x["level"] == lvl]
    stats(f"{nm}, viewer's first-choice frame", [x for x in g if x["first"]])
    stats(f"{nm}, other frame", [x for x in g if not x["first"]])
    for d in "NESW":
        stats(f"  {nm} looking {d} (first choice)", [x for x in g if x["first"] and x["dir"] == d])
for a, b in ((0, 0.33), (0.33, 0.66), (0.66, 1.01)):
    stats(
        f"point {a:.2f}-{b:.2f} of the way to the frame edge", [x for x in good if a <= off(x) < b]
    )
stats("in 3 inch ortho area", [x for x in good if x["fine"]])
stats("in 6 inch ortho area", [x for x in good if not x["fine"]])

# What the user sees: do the four directions put the marker on the same spot?
spread = []
for s in {x["site"] for x in good}:
    for lvl in "NC":
        g = [x for x in good if x["site"] == s and x["level"] == lvl and x["first"]]
        if len(g) >= 3:
            p = np.array([(x["dx"], x["dy"]) for x in g])
            spread.append(
                (lvl, float(np.max(np.hypot(*(p[:, None] - p[None]).transpose(2, 0, 1)))))
            )
for lvl in "NC":
    v = [s for lv, s in spread if lv == lvl]
    if v:
        print(
            f"largest disagreement between directions at one site, level {lvl}: n={len(v)} median {np.median(v):.1f} ft, p90 {np.percentile(v, 90):.1f}, max {max(v):.1f}"
        )
# low-confidence ones, for a look
bad = sorted((x for x in r if x not in good), key=lambda x: -np.hypot(x["dx"], x["dy"]))[:8]
for x in bad:
    print(
        "rejected:",
        x["site"],
        x["level"],
        x["dir"],
        round(x["dx"], 1),
        round(x["dy"], 1),
        round(x["score"], 2),
        round(x["second"], 2),
        x["edge"],
    )
big = sorted(good, key=lambda x: -np.hypot(x["dx"], x["dy"]))[:8]
for x in big:
    print(
        "largest accepted:",
        x["site"],
        x["level"],
        x["dir"],
        int(x["first"]),
        round(x["dx"], 1),
        round(x["dy"], 1),
        round(x["score"], 2),
        round(x["second"], 2),
        "off",
        round(off(x), 2),
    )
