"""How far off is the corner-only placement of a ground point in an oblique frame?

Run:  python accuracy.py <output folder> <3 inch sites> <6 inch sites> [debug]
      (the 2025-12-17 run used 35 and 25; "debug" saves a comparison picture for every frame)
Needs: opencv-python-headless, numpy, pillow, pyproj. Reads the library on D: only.

For each test site: flatten the oblique onto the ground with the same four-corner
transform the viewer uses, then find where the county ortho mosaic (the reference)
actually matches. The shift between the two is the placement error on the ground.
"""

import json
import math
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # serve.py, the viewer service
import serve  # noqa: E402

Image.MAX_IMAGE_PIXELS = None
OUT = Path(sys.argv[1])
N_FINE, N_COARSE = int(sys.argv[2]), int(sys.argv[3])
DEBUG = len(sys.argv) > 4
SP = "+proj=lcc +lat_0=41.5 +lon_0=-84.366666666667 +lat_1=43.666666666667 +lat_2=42.1 +x_0=4000000 +y_0=0 +ellps=GRS80 +units=ft +no_defs"
to_ll = Transformer.from_crs(SP, "EPSG:4326", always_xy=True)
TILES = Path(r"D:/MIVANB25-LIB/Ortho Mosaic Tiles")
E0, N0, STEP = 12579360.40872082, 272976.0, 2640.0
RES = 0.5  # ft per pixel of the comparison
TPL, SEARCH = 240.0, 560.0  # template and search window sizes, ft (search reach = 160 ft each way)


def tile_path(fine, j, i):
    e, n = E0 + j * STEP, N0 + i * STEP
    d = "MIVANB25-TIF-TILES-3INCH" if fine else "MIVANB25-TIF-TILES-6INCH"
    return TILES / d / f"{int(e // 1000)}E{round(n)}NOrthoSectorTile.tif", e, n + STEP


_maps = {}


def ortho(fine, j, i):
    key = (fine, j, i)
    if key not in _maps:
        p, left, top = tile_path(fine, j, i)
        im = Image.open(p)
        off = im.tag_v2[273][0]
        w, h = im.size
        im.close()
        _maps[key] = (np.memmap(p, np.uint8, "r", off, (h, w, 3)), left, top, STEP / w)
    return _maps[key]


def ortho_window(fine, j, i, cx, cy, size_ft):
    mm, left, top, px = ortho(fine, j, i)
    n = round(size_ft / px)
    c0, r0 = round((cx - size_ft / 2 - left) / px), round((top - (cy + size_ft / 2)) / px)
    a = np.array(mm[r0 : r0 + n, c0 : c0 + n])
    out = round(size_ft / RES)
    return cv2.resize(a, (out, out), interpolation=cv2.INTER_AREA)


def road_score(rgb):
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    gray = ((hsv[..., 1] < 40) & (hsv[..., 2] > 70) & (hsv[..., 2] < 215)).mean()
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(g, 60, 150).mean() / 255
    if gray < 0.06 or gray > 0.8:
        return 0
    return edges * min(gray, 0.4)


def grad(rgb):
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    g = cv2.createCLAHE(2.0, (8, 8)).apply(g)
    g = cv2.GaussianBlur(g, (0, 0), 1.2).astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
    return cv2.magnitude(gx, gy)


def homography(frame):
    lon0, lat0 = frame.origin
    src = np.float32([((x - lon0) * frame.kx * 1e3, (y - lat0) * 1e3) for x, y in frame.corners])
    dst = np.float32([(0, 0), (frame.cols, 0), (frame.cols, frame.rows), (0, frame.rows)])
    return cv2.getPerspectiveTransform(src, dst), lon0, lat0


def flatten(frame, cx, cy, size_ft, scale):
    """The oblique resampled north-up on the ground, by the four-corner transform."""
    n = round(size_ft / RES)
    xs = cx - size_ft / 2 + (np.arange(n) + 0.5) * RES
    ys = cy + size_ft / 2 - (np.arange(n) + 0.5) * RES
    gx, gy = np.meshgrid(xs, ys)
    lon, lat = to_ll.transform(gx, gy)
    H, lon0, lat0 = homography(frame)
    pts = (
        np.stack([(lon - lon0) * frame.kx * 1e3, (lat - lat0) * 1e3], -1)
        .reshape(-1, 1, 2)
        .astype(np.float64)
    )
    uv = cv2.perspectiveTransform(pts, H.astype(np.float64)).reshape(n, n, 2)
    im = Image.open(frame.file)
    if scale > 1:
        im.draft("RGB", (frame.cols // scale, frame.rows // scale))
    a = np.asarray(im.convert("RGB"))
    s = a.shape[1] / frame.cols
    mx, my = (uv[..., 0] * s).astype(np.float32), (uv[..., 1] * s).astype(np.float32)
    ok = (mx.min() >= 0) and (my.min() >= 0) and (mx.max() < a.shape[1]) and (my.max() < a.shape[0])
    return cv2.remap(a, mx, my, cv2.INTER_LINEAR), ok


def match(tpl_rgb, search_rgb):
    r = cv2.matchTemplate(grad(search_rgb), grad(tpl_rgb), cv2.TM_CCOEFF_NORMED)
    _, best, _, loc = cv2.minMaxLoc(r)
    r2 = r.copy()
    cv2.circle(r2, loc, 24, -1.0, -1)
    second = float(r2.max())
    c = (r.shape[1] - 1) / 2
    dx, dy = (loc[0] - c) * RES, -(loc[1] - c) * RES  # east, north, in feet
    edge = min(loc[0], loc[1], r.shape[1] - 1 - loc[0], r.shape[0] - 1 - loc[1]) < 3
    return dx, dy, float(best), second, edge, loc


def main():
    lib = serve.Library(Path(serve.DEFAULT_LIBRARY), Path(serve.DEFAULT_FOOTPRINTS))
    rng = random.Random(2025)
    cells = []
    for name, fine in (("src_fine.txt", True), ("src_coarse.txt", False)):
        for line in Path(r"D:/cadastra-imagery/vanburen-2025", name).read_text().split("\n"):
            if line.strip():
                stem = Path(line.strip().replace("\\", "/")).name
                e, n = int(stem.split("E")[0]), int(stem.split("E")[1].split("N")[0])
                cells.append((fine, math.ceil((e * 1000 - E0) / STEP), round((n - N0) / STEP)))
    fine_cells = [c for c in cells if c[0]]
    coarse_cells = [c for c in cells if not c[0]]
    rng.shuffle(fine_cells)
    rng.shuffle(coarse_cells)
    picks = fine_cells[:N_FINE] + coarse_cells[:N_COARSE]
    results, t0 = [], time.time()
    for k, (fine, j, i) in enumerate(picks):
        try:
            _, left, top, _ = ortho(fine, j, i)
        except OSError as e:
            print("skip tile", fine, j, i, e, flush=True)
            continue
        best = (0, None)
        for _ in range(24):  # the most road-like of 24 random spots in the tile
            cx = left + rng.uniform(SEARCH / 2 + 20, STEP - SEARCH / 2 - 20)
            cy = top - rng.uniform(SEARCH / 2 + 20, STEP - SEARCH / 2 - 20)
            sc = road_score(ortho_window(fine, j, i, cx, cy, TPL))
            if sc > best[0]:
                best = (sc, (cx, cy))
        if not best[1]:
            print(f"site {k}: no road-like spot in tile", flush=True)
            continue
        cx, cy = best[1]
        lon, lat = to_ll.transform(cx, cy)
        tpl = ortho_window(fine, j, i, cx, cy, TPL)
        frames = lib.at(lon, lat)
        for lvl in "NC":
            for d in "NESW":
                cand = [
                    lib.frames[f["name"]] for f in frames if f["level"] == lvl and f["dir"] == d
                ]
                if not cand:
                    continue
                # cand[0] is the viewer's first choice (point nearest the frame centre); for
                # neighborhood frames also test one other frame, to see how the error grows off-centre.
                tests = [(cand[0], True)]
                if lvl == "N" and len(cand) > 1:
                    tests.append((rng.choice(cand[1:]), False))
                for f, first in tests:
                    measure(f, first, lon, lat, cx, cy, tpl, lvl, d, k, fine, results)
        print(
            f"site {k + 1}/{len(picks)} done, {len(results)} measurements, {time.time() - t0:.0f} s",
            flush=True,
        )
        (OUT / "accuracy.json").write_text(json.dumps(results))
    print("finished", len(results))


def measure(f, first, lon, lat, cx, cy, tpl, lvl, d, k, fine, results):
    u, v = f.locate(lon, lat)
    try:
        flat, ok = flatten(f, cx, cy, SEARCH, 2 if lvl == "N" else 1)
    except OSError as e:
        print("  unreadable", f.name, e, flush=True)
        return
    dx, dy, score, second, edge, loc = match(tpl, flat)
    results.append(
        dict(
            site=k,
            first=first,
            fine=fine,
            lon=lon,
            lat=lat,
            level=lvl,
            dir=d,
            frame=f.name,
            u=u,
            v=v,
            gsd=f.gsd,
            dx=dx,
            dy=dy,
            score=score,
            second=second,
            edge=edge,
            whole=bool(ok),
        )
    )
    if DEBUG or k < 6:
        n = tpl.shape[0]
        c = (flat.shape[0] - n) // 2
        exp = flat[c : c + n, c : c + n]
        got = flat[loc[1] : loc[1] + n, loc[0] : loc[0] + n]
        cv2.imwrite(
            str(OUT / f"site{k:02d}_{lvl}{d}{int(first)}.jpg"),
            cv2.cvtColor(np.hstack([tpl, exp, got]), cv2.COLOR_RGB2BGR),
        )


if __name__ == "__main__":
    main()
