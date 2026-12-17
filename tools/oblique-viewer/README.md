# Oblique imagery viewer

A small local service that shows the county's oblique aerial photographs (Pictometry / EagleView, 2025 flight) for a point on the map. Cadastra View opens it from the map's right-click menu: **Oblique imagery here**.

## Run it

```powershell
python tools/oblique-viewer/serve.py
```

It listens on `http://127.0.0.1:8150/`. Needs Python 3.10+ and Pillow. Open `http://127.0.0.1:8150/?lat=42.21779&lon=-85.89085` to try it without the map.

| Option | Default | What it is |
|---|---|---|
| `--library` | `D:/MIVANB25-LIB/MIVANB25-WHS` | The folder of cluster folders holding the `.psi` frames |
| `--footprints` | `D:/Supplemental Data/Image Polygon Shape Files/MIVANB25-WHS` | The vendor's `*_NOB.dbf` and `*_COB.dbf` tables |
| `--cache` | `D:/cadastra-imagery/oblique-cache` | Where reduced copies are kept |
| `--port`, `--bind` | `8150`, `127.0.0.1` | Where it listens |

## How it works

- The footprint tables list every oblique frame with the ground position of its four corners. They are read at start (22,402 frames, under a second).
- For a point, the service returns the frames whose footprint contains it, the neighborhood flight first, then the frames where the point is nearest the middle of the picture.
- A `.psi` file is a JPEG with vendor metadata after the image data, so full resolution is the file itself. The first view of a frame uses a quarter-size copy, made on first request (about a second) and kept in the cache folder at about 1 MB per frame viewed.
- The marker is placed by fitting the four ground corners to the picture's corners. That ignores terrain and lens geometry, so it is approximate. Measuring stays in the vendor's software.

## Who can see it

The imagery is licensed to the county. The service binds to this machine only, and the viewer shows the menu item only when it is itself opened on `localhost` (`PS_CONFIG.OBLIQUE_URL` in `frontend/public/js/pv-runtime-config.js`). Check the license terms before putting it in front of anyone outside the county.
