"""Oblique imagery viewer: a small local service over a Pictometry (EagleView) library.

Reads the vendor's image-polygon tables (the NOB and COB .dbf files: one row per oblique
frame, with its ground corners), answers "which frames show this point?", and serves the
frames. A .psi file is a JPEG with Pictometry metadata appended, so it is served as is
for full resolution; a reduced copy is made on first use for the quick first view.

View-only. Measurement stays in the vendor's software: the point marker is placed by a
four-corner fit, which is approximate.

    python tools/oblique-viewer/serve.py --port 8150

The imagery is licensed to the county. This binds to 127.0.0.1 unless told otherwise.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
DEFAULT_LIBRARY = Path("D:/MIVANB25-LIB/MIVANB25-WHS")
DEFAULT_FOOTPRINTS = Path("D:/Supplemental Data/Image Polygon Shape Files/MIVANB25-WHS")
DEFAULT_CACHE = Path("D:/cadastra-imagery/oblique-cache")
PREVIEW_WIDTH = 2816  # a quarter of the 11270 px frame: one fast scaled decode
UNIT_SQUARE = ((0, 0), (1, 0), (1, 1), (0, 1))  # image corners, clockwise from upper left
LEVELS = {"N": "Neighborhood", "C": "Community"}


# ── Footprint index ─────────────────────────────────────────────────────────
def read_dbf(path: Path):
    """Yield each row of a dBase III table as a dict of stripped strings."""
    with path.open("rb") as f:
        head = f.read(32)
        count, head_len, row_len = struct.unpack("<IHH", head[4:12])
        fields = []
        while True:
            d = f.read(32)
            if d[0] == 0x0D:
                break
            fields.append((d[:11].split(b"\0")[0].decode("ascii"), d[16]))
        f.seek(head_len)
        for _ in range(count):
            row = f.read(row_len)
            if len(row) < row_len:
                break
            if row[:1] == b"*":  # deleted
                continue
            out, o = {}, 1
            for name, length in fields:
                out[name] = row[o : o + length].decode("latin-1").strip()
                o += length
            yield out


def solve(a, b):
    """Solve a·x = b by Gaussian elimination with partial pivoting (8 unknowns)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-14:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(c + 1, n):
            k = m[r][c] / m[c][c]
            for j in range(c, n + 1):
                m[r][j] -= k * m[c][j]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][j] * x[j] for j in range(r + 1, n))) / m[r][r]
    return x


class Frame:
    __slots__ = (
        "name",
        "file",
        "level",
        "dir",
        "date",
        "gsd",
        "rows",
        "cols",
        "corners",
        "bbox",
        "origin",
        "kx",
        "h",
    )

    def __init__(self, row, library: Path):
        self.name = row["ImageName"]
        rel = row["ImagePath"].replace("\\", "/").strip("/")
        self.file = library / rel / f"{self.name}.{row['ImageExt']}"
        self.level = row["ShotLevel"]
        self.dir = row["ShotOrient"]
        self.date = row["ShotDate"]
        self.gsd = float(row["GSD"] or 0)
        self.rows = int(row["ImageRows"])
        self.cols = int(row["ImageCols"])
        # Ground position of the image's corners, clockwise from upper left.
        self.corners = [
            (float(row[k + "x"]), float(row[k + "y"])) for k in ("UL", "UR", "LR", "LL")
        ]
        xs = [c[0] for c in self.corners]
        ys = [c[1] for c in self.corners]
        self.bbox = (min(xs), min(ys), max(xs), max(ys))
        self.origin = (sum(xs) / 4, sum(ys) / 4)
        self.kx = math.cos(math.radians(self.origin[1]))
        self.h = None

    def _local(self, lon, lat):
        return (lon - self.origin[0]) * self.kx, lat - self.origin[1]

    def contains(self, lon, lat):
        b = self.bbox
        if not (b[0] <= lon <= b[2] and b[1] <= lat <= b[3]):
            return False
        inside, c = False, self.corners
        j = 3
        for i in range(4):
            xi, yi = c[i]
            xj, yj = c[j]
            if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
        return inside

    def locate(self, lon, lat):
        """Where the ground point falls in the image, as fractions (u right, v down)."""
        if self.h is None:
            a, b = [], []
            for (gx, gy), (u, v) in zip(self.corners, UNIT_SQUARE, strict=True):
                x, y = self._local(gx, gy)
                a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
                b.append(u)
                a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
                b.append(v)
            self.h = solve(a, b) or False
        if not self.h:
            return None
        x, y = self._local(lon, lat)
        h = self.h
        w = h[6] * x + h[7] * y + 1
        if abs(w) < 1e-12:
            return None
        return (h[0] * x + h[1] * y + h[2]) / w, (h[3] * x + h[4] * y + h[5]) / w


class Library:
    def __init__(self, library: Path, footprints: Path):
        self.frames: dict[str, Frame] = {}
        for dbf in sorted(footprints.glob("*_?OB.dbf")):
            for row in read_dbf(dbf):
                if row.get("ShotType") == "Ob":
                    f = Frame(row, library)
                    self.frames[f.name] = f
        boxes = [f.bbox for f in self.frames.values()]
        self.extent = (
            [
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            ]
            if boxes
            else None
        )

    def at(self, lon, lat):
        out = []
        for f in self.frames.values():
            if not f.contains(lon, lat):
                continue
            uv = f.locate(lon, lat)
            if not uv or not (0 <= uv[0] <= 1 and 0 <= uv[1] <= 1):
                continue
            out.append(
                {
                    "name": f.name,
                    "dir": f.dir,
                    "level": f.level,
                    "date": f.date,
                    "gsd": f.gsd,
                    "w": f.cols,
                    "h": f.rows,
                    "u": round(uv[0], 5),
                    "v": round(uv[1], 5),
                    # 0 = the point is dead centre, 1 = at an edge
                    "off": round(max(abs(uv[0] - 0.5), abs(uv[1] - 0.5)) * 2, 3),
                }
            )
        out.sort(key=lambda r: (r["level"] != "N", r["off"]))
        return out


# ── Reduced copies ──────────────────────────────────────────────────────────
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def preview_path(frame: Frame, cache: Path) -> Path:
    out = cache / str(PREVIEW_WIDTH) / f"{frame.name}.jpg"
    if out.exists():
        return out
    with _locks_guard:
        lock = _locks.setdefault(frame.name, threading.Lock())
    with lock:
        if out.exists():
            return out
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = None  # the county's own 92-megapixel frames, not uploads
        out.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(frame.file) as im:
            im.draft("RGB", (PREVIEW_WIDTH, PREVIEW_WIDTH))  # decode at 1/4 scale
            im = im.convert("RGB")
            if im.width > PREVIEW_WIDTH:
                im = im.resize(
                    (PREVIEW_WIDTH, round(im.height * PREVIEW_WIDTH / im.width)), Image.LANCZOS
                )
            tmp = out.with_suffix(".part")
            im.save(tmp, "JPEG", quality=85, optimize=True)
        tmp.replace(out)
    return out


# ── HTTP ────────────────────────────────────────────────────────────────────
def make_handler(lib: Library, cache: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ObliqueViewer/1"

        def log_message(self, fmt, *args):
            if not self.path.startswith("/img/"):
                super().log_message(fmt, *args)

        def _send(self, body: bytes, ctype: str, status=HTTPStatus.OK, cache_secs=0):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header(
                "Cache-Control", f"private, max-age={cache_secs}" if cache_secs else "no-store"
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, status=HTTPStatus.OK):
            self._send(json.dumps(obj).encode(), "application/json", status)

        def _file(self, path: Path):
            size = path.stat().st_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "private, max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command == "HEAD":
                return
            with path.open("rb") as f:
                while chunk := f.read(1 << 20):
                    self.wfile.write(chunk)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            try:
                self._route()
            except (BrokenPipeError, ConnectionError):
                # The browser went away mid-response (a newer frame was asked for).
                return
            except Exception as e:  # one bad frame must not take the service down
                self.log_error("%s: %r", self.path, e)
                try:
                    self._json({"error": "server error"}, HTTPStatus.INTERNAL_SERVER_ERROR)
                except OSError:
                    # The response had already started or the connection is gone.
                    return

        def _route(self):
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if url.path in ("/", "/index.html"):
                self._send((HERE / "viewer.html").read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/api/info":
                self._json({"frames": len(lib.frames), "extent": lib.extent, "levels": LEVELS})
            elif url.path == "/api/frames":
                try:
                    lon, lat = float(q["lon"][0]), float(q["lat"][0])
                except (KeyError, ValueError):
                    lon = lat = math.nan
                if math.isfinite(lon) and math.isfinite(lat):
                    self._json({"lon": lon, "lat": lat, "frames": lib.at(lon, lat)})
                else:
                    self._json({"error": "lon and lat are required"}, HTTPStatus.BAD_REQUEST)
            elif url.path.startswith("/img/"):
                # The name is only ever a key into the index, never a path.
                frame = lib.frames.get(url.path[5:])
                if not frame or not frame.file.is_file():
                    self._json({"error": "no such frame"}, HTTPStatus.NOT_FOUND)
                elif q.get("size", ["preview"])[0] == "full":
                    self._file(frame.file)
                else:
                    self._file(preview_path(frame, cache))
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8150)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument(
        "--library", type=Path, default=DEFAULT_LIBRARY, help="folder holding the cluster folders"
    )
    ap.add_argument(
        "--footprints",
        type=Path,
        default=DEFAULT_FOOTPRINTS,
        help="folder holding the *_NOB.dbf and *_COB.dbf tables",
    )
    ap.add_argument(
        "--cache", type=Path, default=DEFAULT_CACHE, help="where reduced copies are kept"
    )
    args = ap.parse_args()

    lib = Library(args.library, args.footprints)
    if not lib.frames:
        raise SystemExit(f"No oblique footprints found in {args.footprints}")
    print(f"{len(lib.frames):,} oblique frames indexed; cache at {args.cache}", flush=True)
    srv = ThreadingHTTPServer((args.bind, args.port), make_handler(lib, args.cache))
    print(f"Oblique viewer on http://{args.bind}:{args.port}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.", flush=True)


if __name__ == "__main__":
    main()
