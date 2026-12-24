"""The rock shell of the game's tunnel portal, as the tools model it: its size, its top and its pose at a segment's
end. Shared by tools/track/convert.py (a bore joint's exposure) and tools/dvpack/terrain.py (portal covers), so
the graph step needs nothing of the terrain step's.

Railroader stands one portal prefab at each end of every tunnel segment: its origin on the railhead at the end
node, turned LookRotation(tangent, up) so it pitches with the grade; at end b turned again by Euler(0, 180, 0), so
it faces back into the segment with the pitch the track has leaving it (pose). Its rock shell reaches ROCK_Z m in
and ROCK_X m each side, up to 15.5 m over the rail.
The shell's top, m over the rail at prefab-local (x across, z in): ROCK_A(z) * ROCK_B(|x|), each interpolated
linearly, no rock past ROCK_Z in or ROCK_X across (top). A fit, measured against the game's portal rock: never more
than 0.35 m under its top anywhere. Its front, the least z it reaches at each x across: ROCK_FRONT (front), up to
0.8 m out in front of the frame. Only these numbers are in the tools; no game data is shipped.
"""
import math

import numpy as np

ROCK_A = ((0, 7.4), (2, 9.4), (4, 10.6), (6, 12.6), (8, 13.9), (10, 14.6), (14, 15.5), (26, 15.5), (28, 14.5),
          (30, 12.5), (31, 11.0))
ROCK_B = ((0, 1.0), (6, 1.0), (12, 0.92), (18, 0.66), (21, 0.5), (23.5, 0.25))
ROCK_Z, ROCK_X = 31.5, 23.5
# The shell's front: at |x| across, the least z any of its rock reaches. Beside the frame it stands up to 0.8 m out in
# front of the face, and it draws back to 3.1 m in at 21 m across. Measured as ROCK_A and ROCK_B, each point the
# least within 0.75 m across of it.
ROCK_FRONT = ((0, -0.3), (2, -0.8), (3, -0.8), (4, -0.6), (5, -0.4), (6, -0.3), (7, -0.2), (8, -0.1), (9, 0.1),
              (10, 0.2), (11, 0.3), (12, 0.4), (13, 0.5), (14, 0.7), (15, 0.8), (16, 0.9), (17, 1.4), (18, 1.8),
              (19, 2.2), (20, 2.6), (21, 3.1), (23.5, 3.1))


def top(z, x):
    """The shell's top, m over the rail, at prefab-local z in and x across (arrays)."""
    return np.interp(z, *zip(*ROCK_A)) * np.interp(np.abs(x), *zip(*ROCK_B))


def front(x):
    """The shell's front, m in (less than 0: out in front of the frame), at prefab-local x across (arrays)."""
    return np.interp(np.abs(x), *zip(*ROCK_FRONT))


def pose(tangent, end):
    """The prefab's axis at a segment's end: `tangent` the segment's tangent there (a to b, x y z), `end` "a" or
    "b". Returns (nx, nz, sin pitch, cos pitch): the axis into the hill flattened (a unit vector in plan) and its
    pitch. At end b the tangent is turned 180 degrees about the vertical: back into the segment, its y kept, so the
    shell rises (or falls) along the axis as the track does leaving the segment, not as it does going in."""
    f = np.asarray(tangent, dtype=np.float64).ravel()
    f = f / np.linalg.norm(f)
    if end == "b":
        f = np.array([-f[0], f[1], -f[2]])
    hz = math.hypot(f[0], f[2])
    return f[0] / hz, f[2] / hz, f[1], hz
