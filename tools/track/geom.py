"""Railroader 0.6.3 track geometry, and cubic Bezier helpers, in numpy.

Matches Railroader 0.6.3's behaviour for a segment's curve from its two nodes (rr_curve), the curvature in
degrees it reads off a segment (game_degrees; posting_degrees, with a margin for the posted limit) and the speed it allows on a curve (curve_mph).
World axes: x east, y up, z north. A node's rotation is (pitch, yaw, roll) in degrees, Unity's Euler order; yaw 0
faces north, positive pitch tips the forward end down.
"""
import math

import numpy as np

FT_PER_M = 3.28084


def unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n < 1e-12, 1.0, n)


def angle_deg(a, b):
    """Vector3.Angle."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = math.sqrt(float(a @ a) * float(b @ b))
    if d < 1e-15:
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, float(a @ b) / d))))


def forward_of(pitch, yaw):
    p, y = math.radians(pitch), math.radians(yaw)
    return np.array([math.sin(y) * math.cos(p), -math.sin(p), math.cos(y) * math.cos(p)])


def rotation_of(fwd):
    """(pitch, yaw, roll) degrees for a unit forward vector, roll 0."""
    f = unit(fwd)
    yaw = math.degrees(math.atan2(f[0], f[2])) % 360.0
    pitch = -math.degrees(math.asin(max(-1.0, min(1.0, f[1]))))
    return pitch, yaw, 0.0


def toward(pos, fwd, target):
    """fwd or -fwd, whichever points from pos toward target."""
    if np.linalg.norm(pos + fwd - target) < np.linalg.norm(pos - fwd - target):
        return fwd
    return -fwd


def rr_curve(pa, fa, pb, fb):
    """The segment's curve as the game builds it, from node a (position, forward) to node b: the four control
    points. Handles grow with the turn, and the end that turns more gets the longer one."""
    pa, pb, fa, fb = (np.asarray(x, float) for x in (pa, pb, fa, fb))
    v = pb - pa
    m = float(np.linalg.norm(v))
    t0, t1 = toward(pa, fa, pb), toward(pb, fb, pa)
    u = v / m if m > 1e-6 else fa
    a0, a1 = angle_deg(t0, u), angle_deg(t1, -u)
    turn = a0 + a1
    k4 = 0.35 + 0.06 * min(1.0, max(0.0, (turn - 45.0) / 45.0))
    c = math.cos(math.radians(turn * 0.25))
    k = max(k4, 1.0 / (3.0 * c * c))
    skew = 0.1 * (a0 - a1) / turn if turn > 3.0 else 0.0
    return np.array([pa, pa + t0 * m * (k + skew), pb + t1 * m * (k - skew), pb])


def bez(P, t):
    P = np.asarray(P, float)
    t = np.asarray(t, float)[..., None]
    u = 1 - t
    return u ** 3 * P[0] + 3 * u * u * t * P[1] + 3 * u * t * t * P[2] + t ** 3 * P[3]


def bez_d(P, t):
    P = np.asarray(P, float)
    t = np.asarray(t, float)[..., None]
    u = 1 - t
    return 3 * u * u * (P[1] - P[0]) + 6 * u * t * (P[2] - P[1]) + 3 * t * t * (P[3] - P[2])


def arc_table(P, n=None):
    """(t, cumulative length) at n+1 evenly spaced parameters."""
    if n is None:
        n = max(64, int(np.linalg.norm(np.asarray(P[3], float) - np.asarray(P[0], float)) * 2))
    t = np.linspace(0, 1, n + 1)
    p = bez(P, t)
    c = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    return t, c


def length(P):
    return float(arc_table(P)[1][-1])


def t_at(P, d, table=None):
    t, c = table if table is not None else arc_table(P)
    return np.interp(d, c, t)


def raw_degrees(P):
    """game_degrees' five fifths before rounding: six points evenly spaced by length, each fifth
    2 asin(100 ft sin(turn/2) / horizontal chord), 0 where degenerate."""
    tab = arc_table(P)
    L = tab[1][-1]
    ts = t_at(P, L * np.arange(6) / 5.0, tab)
    pts, d = bez(P, ts), bez_d(P, ts)
    out = []
    for j in range(5):
        a, b = pts[j], pts[j + 1]
        dist = math.hypot(b[0] - a[0], b[2] - a[2])
        fa, fb = np.array([d[j][0], 0, d[j][2]]), np.array([d[j + 1][0], 0, d[j + 1][2]])
        if dist < 1e-4 or fa @ fa < 1e-8 or fb @ fb < 1e-8:
            out.append(0.0); continue
        ang = angle_deg(fa, fb)
        if ang < 0.001:
            out.append(0.0); continue
        x = 100.0 * math.sin(math.radians(ang * 0.5)) / (dist * FT_PER_M)
        out.append(180.0 if x >= 1 else 2 * math.degrees(math.asin(x)))
    return out


def game_degrees(P):
    """The curvature the game reads off a segment: each fifth (raw_degrees) rounded (banker's, as Mathf.RoundToInt);
    the largest, and all five."""
    out = [int(round(deg)) for deg in raw_degrees(P)]
    return max(out), out


# degrees: a fifth this close under the game's rounding edge is posted as if it read the next degree. The game
# measures curvature at run time in float32 (Graph.SampleCurvature, Mathf.RoundToInt) from the written, rounded
# poses, so a fifth right at the edge can read either way there.
POST_MARGIN = 0.05


def posting_degrees(P, margin=POST_MARGIN):
    """The degrees a segment's posted limit assumes: game_degrees, with a fifth within margin under x.5 taken as
    x + 1 (and x.5 itself as x + 1, whichever way the game's banker's rounding goes)."""
    return max(max(int(round(r)), int(math.floor(r + 0.5 + margin))) for r in raw_degrees(P))


def curve_mph(deg, equipment_limit=23.0):
    """The game's speed limit on a curve of deg degrees: 143 deg^-0.57, falling linearly to 5 mph at equipment
    limit + 15."""
    if deg == 0:
        return 1000.0
    v = 143.0 * deg ** -0.57
    if deg < equipment_limit:
        return v
    f = min(1.0, max(0.0, (deg - equipment_limit) / 15.0))
    return v + (5.0 - v) * f

