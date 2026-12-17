# What the 2025 oblique imagery can do: two tests

Run on 2026-12-17 against the county's 2025 EagleView (Pictometry) library on `D:`, to
learn what we can do with the imagery ourselves and what to ask for in the next imagery
contract. Internal use only.

## Results

### 1. Coverage audit (`audit.py`)

Read from the vendor's footprint tables, sampled every 660 ft across the 2,782 ortho
mosaic tiles (44,512 points).

| Measure | Result |
|---|---|
| Oblique frames listed / found on disk | 22,402 / 22,402 (429 GB) |
| Any oblique, all four directions | 100% of the county |
| Community obliques (median 4.8 in/pixel), all four directions | 93.7% |
| Neighborhood obliques (median 2.7 in/pixel), all four directions | 41.1% |
| Neighborhood, all four directions, inside the 3 inch ortho area | 99.9% |
| Neighborhood, all four directions, outside it | 18.3% |
| Frames covering a typical point | 20 (median), 14 to 33 for most points |
| Flight dates | April 3 to 6, 2025 (leaf-off) |

![coverage](results/coverage_map.png)

Dark green: neighborhood obliques from all four directions. Light green: community
obliques only. Orange: fewer than four directions.

### 2. Placement accuracy (`accuracy.py`, `analyze.py`)

The frames carry their precise camera data in a proprietary block that we cannot read.
The only open positioning is the ground coordinate of each frame's four corners. The
viewer places a map point in a frame from those four corners. This test measures how far
off that is: it flattens the oblique onto the ground with the same four-corner transform
and finds where the county's 2025 ortho mosaic actually matches.

| Flight | Median error | 90% within | Within 5 ft | Within 10 ft | Measurements |
|---|---|---|---|---|---|
| Neighborhood | 10.1 ft | 31.9 ft | 17% | 49% | 35 |
| Community | 13.8 ft | 37.8 ft | 22% | 33% | 36 |

(Frame the viewer would choose, the one with the point nearest its centre.)

- The four directions disagree with each other at the same spot: median 28 ft for
  neighborhood frames (6 sites), 35 ft for community frames (8 sites).
- There is no overall offset (median under 1 ft east and north), so one county-wide
  correction would not help. The error changes from frame to frame.
- Good enough to show the right building for most parcels. Not good enough to say which
  side of a lot line something is on, and on lots 50 ft wide or less the worst cases
  land on the neighbour.

How solid this is:

- 60 sites were tried (35 in the 3 inch ortho area, 25 outside); 47 produced measurements.
- 96 of 422 measurements were confident matches (score at least 0.30, at least 1.2 times
  the next best). Rural sites mostly failed for lack of pavement to match on.
- Four matches were checked by eye and were correct. The medians stayed between 8 and
  14 ft when the threshold was tightened.
- Outliers above 50 ft were not checked one by one.
- The ortho mosaic is the reference, so its own error is included.

Examples (ortho, where the corners put the oblique, where it belongs):
[2 ft off](results/example_2ft_off.jpg), [36 ft off](results/example_36ft_off.jpg).

### Also found

- Each `.psi` frame is a plain JPEG with a 164 KB proprietary Pictometry block after the
  image (one frame checked). No vendor software is needed to view the pictures.
- Matching a frame against the ortho, as test 2 does, is a way to correct the placement
  ourselves wherever there is pavement. Not built.

## For the contract

- Camera position, angles and calibration for every frame in a documented open format,
  or a stated accuracy for the oblique georeferencing.
- Where 3 inch neighborhood coverage is flown: 41% today, in vendor-chosen blocks.
- Images stay in a standard format readable without the vendor's software.
- Rights to host on county cloud storage and to run our own software and AI on them.

## Running the tests again

```
pip install opencv-python-headless numpy pillow pyproj
python audit.py <output folder>
python accuracy.py <output folder> 35 25
python analyze.py <output folder>/accuracy.json
```

The paths to the library, footprint tables and ortho tiles on `D:` are set at the top of
each script. `audit.py` and `accuracy.py` take the list of ortho tiles from
`D:\cadastra-imagery\vanburen-2025\src_fine.txt` and `src_coarse.txt`, written by the
ortho processing job. The accuracy run takes about 35 minutes and only reads from `D:`.
The full outputs of the 2026-12-17 run, with comparison pictures, are in
`D:\cadastra-imagery\oblique-tests\2026-12-17`.
