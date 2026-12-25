"""Which switches Railroader 0.6.3 builds: its own switch pass, step by step, on a graph JSON or a Map.json.

Copied 2026-12-21 from the Cajon project's tools/switchcheck.py (never imported from it) and rechecked line by line
against the 0.6.3 decompile, scratch-cajon/compat-do-now/decomp/rr (Railroader.dll), and research/dv/core.cs
(Core.dll, the installed 0.6.3 build, byte-identical to a fresh ilspycmd decompile). Each step and where it is:

  order     TrackObjectManager.cs:478 builds from Graph.Nodes (Graph.cs:140, insertion order), filled in
            GraphSerializer.cs:72-84 from GraphDTO.nodes, an OrdinalSortedDictionary (GraphDTO.cs:15): node-id ordinal
            order, which sorted() of ASCII ids reproduces. Segments likewise (GraphDTO.cs:17), so a node's three
            segments come in segment-id order.
  pass      TrackDescriptorBuilder.cs:25 (every node), :128 (exactly three segments and DecodeSwitchAt), :139-176
            (the legs' proxies found by endpoint among the unused; "Could not find segment proxies" at :176),
            :177-185 (taken from the unused and the endpoint index, SwitchGeometry.Calculate), :186-202 (the legs'
            remainders put back under their endpoints), :206-220 (on failure back among the unused but not into the
            endpoint index: "spatial index not restored").
  decode    GraphView.cs:107-169 (enter by TrackNode.SegmentCanReachSegment, TrackNode.cs:81-86; leg a by priority,
            else the smaller Graph.DivergingAnglesOf, Graph.cs:570-594).
  curves    TrackSegment.cs:182-229 (CreateBezier, ComputeBezierHandles, TangentDirToward).
  frog      SwitchGeometry.cs:236-302 LayOutLegs ("Switch tracks do not intersect" :251, heels frog + 1.5 m :263-264),
            :578-587 MakeTrackLineSegments (40 m approximation, rails at +-gauge/2), :589-622 Intersects (0.02 m :614),
            core.cs:696-728 BezierCurve.Approximate, :674-694 ParameterClosestTo, :1281 LineCurve.Parallel,
            :1826-1840 LineSegment.Intersects.
  zones     SwitchGeometry.cs:335-421 LayLongTies, :430-443 LegLimit, JunctionTies.cs:11-29 (TieWidth, HaveParted,
            LegTieSetback, ZoneLength), SwitchGeometry.cs:109-149 Calculate (remainder kept where over 0.1 m).
Nothing in 0.6.3 differs from the 0.6.2 pass this copy was first written against. Turntable nodes take no part
(a turntable node never joins three segments here).

Not CC0 (see LICENSE): it reproduces Railroader's own switch build. move.py (convert.py) needs it.

The original's notes follow.
Which switches the game builds: its own switch pass, step by step, on a section file or a Map.json.

The game lays its switches one node at a time, in node-id order (TrackObjectManager.BuildDescriptors, over the
ordinal-sorted nodes), at every node that joins exactly three segments.
Graph.DecodeSwitchAt picks the two legs: the two segments whose far nodes lie the same way along the node's heading;
with all three the same way, the first by segment id is the entry.
SwitchGeometry.LayOutLegs then needs the left rail of one leg within 0.02 m of the right rail of the other (or the
reverse) in 3D, each rail offset half the gauge from the leg's centreline along its banked right axis; where they
never come that close, the switch is drawn as two plain tracks laid through each other and Player.log says
"Switch tracks do not intersect".
A switch that builds keeps its legs' first stretch, to past the frog, for its turnout and leaves only the rest of
each leg for the next switch, so where two switches face each other across one segment, the one later in id order
gets that segment cut short by the other's turnout, and fails the same way if its frog lies in the part taken.
A switch whose leg a failed switch earlier in id order also used finds no leg there and fails too,
"Could not find segment proxies".
See the Cajon project's docs/track-and-terrain-format.md, Track geometry.

Checked 2026-11-08: it finds the pack's 44 switches as the game does, and fails exactly Np10015 and Np10140 there,
each on a leg cut short by the switch it faces; all 320 base-map switches build.
Diamonds and track groups disabled by a save aren't modelled; the map's own group flags are.

Usage:
  python -I tools/switchcheck.py <section.json or Map.json>       every switch that fails, and a summary
  python -I tools/switchcheck.py <file> --all                     every switch, with its gap at the frog
  python -I tools/switchcheck.py <file> --near X,Z,R              only switches within R m of X, Z
  python -I tools/switchcheck.py <file> --set NODE=Y              try a node at another height first
"""
import bisect, json, math, sys

TOLERANCE = 0.02           # m, SwitchGeometry.FrogTolerance
GAUGE = 1.435              # m, Gauge.Standard.Inside
HALF_GAUGE = GAUGE / 2
TIE_WIDTH = GAUGE + 1.0    # JunctionTies.TieWidth
HEEL = 1.5                 # m past the frog, LayOutLegs' heel distance
MARGIN = 0.015             # m; switches between this and the tolerance are listed as close
UP = (0.0, 1.0, 0.0)
CELL = 4.0                 # m, the grid used to find segments that may cross


def _add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def _mul(a, k): return (a[0] * k, a[1] * k, a[2] * k)
def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def _cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def _lerp(a, b, t): return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def _unit(a):
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-12 else (0.0, 0.0, 0.0)


def _flat(a):
    return _unit((a[0], 0.0, a[2]))


def _angle(a, b):
    """Vector3.Angle, degrees."""
    d = math.sqrt(_dot(a, a) * _dot(b, b))
    return 0.0 if d < 1e-15 else math.degrees(math.acos(max(-1.0, min(1.0, _dot(a, b) / d))))


def _rot(n):
    r = n.get("rotation", [0, 0, 0])
    return r if isinstance(r, list) else [r.get("x", 0), r.get("y", 0), r.get("z", 0)]


def _forward(n):
    pitch, yaw = (math.radians(v) for v in _rot(n)[:2])
    return (math.sin(yaw) * math.cos(pitch), -math.sin(pitch), math.cos(yaw) * math.cos(pitch))


def _up(n):
    """Unity's Euler order, roll then pitch then yaw, applied to (0, 1, 0)."""
    p, y, r = (math.radians(v) for v in _rot(n))
    x0, y0 = -math.sin(r), math.cos(r)
    y1, z1 = y0 * math.cos(p), y0 * math.sin(p)
    return (x0 * math.cos(y) + z1 * math.sin(y), y1, -x0 * math.sin(y) + z1 * math.cos(y))


# Curves are (P0, P1, P2, P3, up0, up3), as Core.BezierCurve.

def _toward(pos, fwd, target):
    """TrackSegment.TangentDirToward: the node's heading, or its reverse, whichever end is nearer the target."""
    return fwd if math.dist(_add(pos, fwd), target) < math.dist(_sub(pos, fwd), target) else _mul(fwd, -1.0)


def _segment_curve(N, seg):
    """TrackSegment.CreateBezier, from node a to node b."""
    A, B = N[seg["a"]], N[seg["b"]]
    pa, pb = tuple(A["position"]), tuple(B["position"])
    fa, fb = _forward(A), _forward(B)
    v = _sub(pb, pa)
    m = math.sqrt(_dot(v, v))
    t0, t1 = _toward(pa, fa, pb), _toward(pb, fb, pa)
    u = _mul(v, 1 / m) if m > 1e-6 else fa
    a0, a1 = _angle(t0, u), _angle(t1, _mul(u, -1.0))
    turn = a0 + a1
    k = max(0.35 + 0.06 * min(1.0, max(0.0, (turn - 45) / 45)), 1 / (3 * math.cos(math.radians(turn * 0.25)) ** 2))
    skew = 0.1 * (a0 - a1) / turn if turn > 3 else 0.0
    return (pa, _add(pa, _mul(t0, m * (k + skew))), _add(pb, _mul(t1, m * (k - skew))), pb, _up(A), _up(B))


def _reversed(c):
    return (c[3], c[2], c[1], c[0], c[5], c[4])


def _point(c, t):
    u = 1 - t
    return tuple(u * u * u * c[0][i] + 3 * u * u * t * c[1][i] + 3 * u * t * t * c[2][i] + t * t * t * c[3][i] for i in range(3))


def _deriv(c, t):
    t = min(1.0, max(0.0, t))
    u = 1 - t
    return tuple(3 * u * u * (c[1][i] - c[0][i]) + 6 * u * t * (c[2][i] - c[1][i]) + 3 * t * t * (c[3][i] - c[2][i]) for i in range(3))


def _frame(c, t):
    """Quaternion.LookRotation(direction, lerped up) at t: its (right, forward)."""
    f = _unit(_deriv(c, t))
    up = _lerp(c[4], c[5], t)
    return _unit(_cross(up, f)), f


def _split(c, t):
    """BezierCurve.Split: de Casteljau, the new end's up unbanked (HullCalculation.Hull)."""
    p01, p12, p23 = _lerp(c[0], c[1], t), _lerp(c[1], c[2], t), _lerp(c[2], c[3], t)
    p012, p123 = _lerp(p01, p12, t), _lerp(p12, p23, t)
    m = _lerp(p012, p123, t)
    f = _unit(_deriv(c, t))
    mid_up = _cross(f, _unit(_cross(UP, f)))
    return (c[0], p01, p012, m, c[4], mid_up), (m, p123, p23, c[3], mid_up, c[5])


def _length(c, n=64):
    h = 1.0 / n
    s = math.dist((0, 0, 0), _deriv(c, 0)) + math.dist((0, 0, 0), _deriv(c, 1))
    for i in range(1, n):
        s += (4 if i % 2 else 2) * math.dist((0, 0, 0), _deriv(c, i * h))
    return s * h / 3


def _param_for(c, d, n=512):
    """BezierCurve.ParameterForDistance, by a table of chords."""
    pts = [_point(c, i / n) for i in range(n + 1)]
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.dist(a, b))
    d *= cum[-1] / max(_length(c), 1e-9)
    k = min(n, max(1, bisect.bisect_left(cum, d)))
    return ((k - 1) + (d - cum[k - 1]) / max(cum[k] - cum[k - 1], 1e-12)) / n


def _closest_param(c, p, it=10):
    """BezierCurve.ParameterClosestTo: halves toward whichever end is nearer, ten times."""
    if it == 0:
        return 0.0
    l, r = _split(c, 0.5)
    if math.dist(c[0], p) < math.dist(c[3], p):
        return _closest_param(l, p, it - 1) * 0.5
    return 0.5 + _closest_param(r, p, it - 1) * 0.5


def _approximate(c, max_len=40.0):
    """BezierCurve.Approximate as the switch code calls it: halves the curve until each piece is straight or under
    1 m (or 16 halvings deep) and none is over max_len; each point with its (right, forward)."""
    def rec(c, depth):
        d03 = math.dist(c[0], c[3])
        flat = math.dist(c[0], c[1]) + math.dist(c[1], c[2]) + math.dist(c[2], c[3]) < 1.000005 * d03
        if depth <= 0 or (not d03 > max_len and (flat or d03 / 2 < 0.5)):
            return []
        l, r = _split(c, 0.5)
        return rec(l, depth - 1) + [(_point(c, 0.5),) + _frame(c, 0.5)] + rec(r, depth - 1)
    return [(c[0],) + _frame(c, 0.0)] + rec(c, 16) + [(c[3],) + _frame(c, 1.0)]


def _inbox(p, a, b, tol):
    return all(min(a[i], b[i]) - tol <= p[i] <= max(a[i], b[i]) + tol for i in range(3))


def _seg_hit(a0, a1, b0, b1, tol):
    """LineSegment.Intersects: the closest points of the two lines within tol, their midpoint inside both segments'
    boxes grown by tol. (hit, the midpoint, the distance between the lines)."""
    d1, d2, w = _sub(a1, a0), _sub(b1, b0), _sub(a0, b0)
    A, B, C = _dot(d1, d1), _dot(d1, d2), _dot(d2, d2)
    den = A * C - B * B
    if den == 0:
        return False, a0, None
    D, E = _dot(d1, w), _dot(d2, w)
    pa = _add(a0, _mul(d1, (B * E - D * C) / den))
    pb = _add(b0, _mul(d2, (A * E - D * B) / den))
    gap = math.dist(pa, pb)
    if gap > tol:
        return False, pa, gap
    m = _lerp(pa, pb, 0.5)
    return _inbox(m, a0, a1, tol) and _inbox(m, b0, b1, tol), m, gap


def _parallel(pts, off):
    """LineCurve.Parallel: each point moved off m along its right axis, dropping one whose offset crosses the last."""
    out, last = [], None
    for i, (p, r, f) in enumerate(pts):
        q = _add(p, _mul(r, off))
        if last is not None and i != len(pts) - 1:
            if not _dot(_unit(_sub(last[1], last[0])), _unit(_sub(q, p))) > 0.95:
                if _seg_hit(last[0], last[1], p, q, 0.001)[0]:
                    continue
                last = (p, q)
        else:
            last = (p, q)
        out.append((q, r, f))
    return out


def _grid(segs):
    g = {}
    for k, (a, b) in enumerate(segs):
        for i in range(math.floor(min(a[0], b[0]) / CELL), math.floor(max(a[0], b[0]) / CELL) + 1):
            for j in range(math.floor(min(a[2], b[2]) / CELL), math.floor(max(a[2], b[2]) / CELL) + 1):
                g.setdefault((i, j), []).append(k)
    return g


def _near(g, x0, x1, z0, z1):
    out = set()
    for i in range(math.floor(x0 / CELL), math.floor(x1 / CELL) + 1):
        for j in range(math.floor(z0 / CELL), math.floor(z1 / CELL) + 1):
            out.update(g.get((i, j), ()))
    return sorted(out)


def _overlap_xz(a0, a1, b0, b1):
    return (min(a0[0], a1[0]) <= max(b0[0], b1[0]) and min(b0[0], b1[0]) <= max(a0[0], a1[0])
            and min(a0[2], a1[2]) <= max(b0[2], b1[2]) and min(b0[2], b1[2]) <= max(a0[2], a1[2]))


def _intersects(A, B):
    """SwitchGeometry.Intersects: the first piece of rail A, from the node out, within the tolerance of one of rail
    B's in 3D; (the point on A, the rails' distance apart there), or None."""
    sb = [(B[j][0], B[j + 1][0]) for j in range(len(B) - 1)]
    g = _grid(sb)
    for k in range(len(A) - 1):
        a0, a1 = A[k][0], A[k + 1][0]
        if a0 == a1:
            return a0, 0.0
        for j in _near(g, min(a0[0], a1[0]), max(a0[0], a1[0]), min(a0[2], a1[2]), max(a0[2], a1[2])):
            b0, b1 = sb[j]
            if not _overlap_xz(a0, a1, b0, b1):
                continue
            ok, m, gap = _seg_hit(a0, a1, b0, b1, TOLERANCE)
            if ok:
                return _lerp(a0, a1, math.dist(a0, m) / math.dist(a0, a1)), gap
    return None


def _plan_crossing(A, B):
    """SwitchGeometry.FindPlanCrossing: where the rails first cross in plan, (station along A, A's height less B's)."""
    sb = [(B[j][0], B[j + 1][0]) for j in range(len(B) - 1)]
    g = _grid(sb)
    run = 0.0
    for k in range(len(A) - 1):
        a0, a1 = A[k][0], A[k + 1][0]
        v = _sub(a1, a0)
        for j in _near(g, min(a0[0], a1[0]), max(a0[0], a1[0]), min(a0[2], a1[2]), max(a0[2], a1[2])):
            b0, b1 = sb[j]
            if not _overlap_xz(a0, a1, b0, b1):
                continue
            v2 = _sub(b1, b0)
            den = v[0] * v2[2] - v[2] * v2[0]
            if den == 0:
                continue
            v3 = _sub(b0, a0)
            s, t = (v3[0] * v2[2] - v3[2] * v2[0]) / den, (v3[0] * v[2] - v3[2] * v[0]) / den
            if 0 <= s <= 1 and 0 <= t <= 1:
                pa, pb = _add(a0, _mul(v, s)), _add(b0, _mul(v2, t))
                return run + math.dist(a0, pa), pa[1] - pb[1]
        run += math.dist(a0, a1)
    return None


class _Line:
    """A LineCurve's points with their cumulative lengths: LinePointAtDistance, UpTo, and PlanCurve.TryCross."""
    def __init__(self, pts):
        self.pts = pts
        self.cum = [0.0]
        for a, b in zip(pts, pts[1:]):
            self.cum.append(self.cum[-1] + math.dist(a[0], b[0]))
        self.length = self.cum[-1]
        self.g = _grid([(a[0], b[0]) for a, b in zip(pts, pts[1:])])

    def at(self, d):
        """(point, forward) d m along."""
        if d <= 0:
            return self.pts[0][0], self.pts[0][2]
        if d >= self.length:
            return self.pts[-1][0], self.pts[-1][2]
        k = max(1, bisect.bisect_left(self.cum, d))
        t = (d - self.cum[k - 1]) / max(self.cum[k] - self.cum[k - 1], 1e-12)
        a, b = self.pts[k - 1], self.pts[k]
        return _lerp(a[0], b[0], t), _unit(_lerp(a[2], b[2], t))

    def upto(self, d):
        if not d < self.length:
            return self
        k = max(1, bisect.bisect_left(self.cum, d))
        p, f = self.at(d)
        return _Line(self.pts[:k] + [(p, self.pts[k][1], f)])

    def cross(self, a, b, near):
        """PlanCurve.TryCross: where the plan line a-b crosses this line, the crossing nearest `near`: (hit, along)."""
        best, out = float("inf"), None
        v = _sub(b, a)
        for i in _near(self.g, min(a[0], b[0]), max(a[0], b[0]), min(a[2], b[2]), max(a[2], b[2])):
            p0, p1 = self.pts[i][0], self.pts[i + 1][0]
            if (min(p0[0], p1[0]) > max(a[0], b[0]) or max(p0[0], p1[0]) < min(a[0], b[0])
                    or min(p0[2], p1[2]) > max(a[2], b[2]) or max(p0[2], p1[2]) < min(a[2], b[2])):
                continue
            v4 = _sub(p1, p0)
            den = v[0] * v4[2] - v[2] * v4[0]
            if den == 0:
                continue
            v5 = _sub(p0, a)
            s, t = (v5[0] * v4[2] - v5[2] * v4[0]) / den, (v5[0] * v[2] - v5[2] * v[0]) / den
            if 0 <= s <= 1 and 0 <= t <= 1:
                hit = _add(p0, _mul(v4, t))
                q = _sub(hit, near)
                if _dot(q, q) < best:
                    best, out = _dot(q, q), (hit, self.cum[i] + (self.cum[i + 1] - self.cum[i]) * t)
        return out


def _leg_tie_starts(centres, rails, limits, seams, turns, spacing):
    """SwitchGeometry.LayLongTies: the long ties across both legs, from 1.1 m out until the legs part or the walked
    leg's limit; where each leg's own ties start."""
    reach = 4 * TIE_WIDTH
    lines = [_Line(c) for c in centres]
    tracks = [[_Line(r).upto(limits[i]) for r in rails[i]] for i in range(2)]
    total = turns[0] + turns[1]
    wa = turns[1] / total if total > 0.01 else 0.5
    walked = 0 if wa >= 0.5 else 1

    def tie_point(st):
        p0, f0 = lines[0].at(st)
        p1, f1 = lines[1].at(st)
        ref = _unit(_add(_mul(f0, wa), _mul(f1, 1 - wa)))
        return (p1 if walked else p0), ref, _cross(UP, _flat(ref))

    def seam_station(leg):
        if leg == walked:
            return limits[leg]
        target, st = lines[leg].at(limits[leg])[0], limits[leg]
        for _ in range(3):
            p, d, _a = tie_point(st)
            st = max(0.0, st + _dot(_sub(target, p), _flat(d)))
        return st

    first = math.ceil(1.1 / spacing - 0.001) * spacing
    step = spacing
    stations = [seam_station(j) for j in range(2) if seams[j]]
    if stations:
        span = min(stations) - spacing / 2 - first
        n = round(span / spacing)
        if n >= 1:
            step = span / n
    k = 0
    while k < 200:
        st = first + k * step
        if st > limits[walked]:
            break
        p, d, across = tie_point(st)
        a, b = _sub(p, _mul(across, reach)), _add(p, _mul(across, reach))
        lo, hi = [float("inf")] * 2, [float("-inf")] * 2
        for i in range(2):
            for t in tracks[i]:
                hit = t.cross(a, b, p)
                if hit:
                    x = _dot(_sub(hit[0], p), across)
                    lo[i], hi[i] = min(lo[i], x), max(hi[i], x)
        if hi[0] <= lo[0] or hi[1] <= lo[1]:
            break
        if abs(lo[0] + hi[0] - (lo[1] + hi[1])) / 2 >= TIE_WIDTH + 0.3:   # JunctionTies.HaveParted
            break
        k += 1
    p, d, across = tie_point(max(0.0, first + (k - 1) * step))
    starts = []
    for i in range(2):
        start = limits[i]
        hit = lines[i].cross(_sub(p, _mul(across, reach)), _add(p, _mul(across, reach)), p)
        if hit:
            skew = math.radians(_angle(_flat(lines[i].at(hit[1])[1]), _flat(d)))
            setback = (0.215 + TIE_WIDTH / 2 * math.sin(skew) + 0.115 * math.cos(skew)) / math.cos(skew)
            start = min(limits[i], hit[1] + max(setback, spacing))
        starts.append(start)
    return starts


def _lay_out(ca, cb):
    """LayOutLegs' frog test on two legs oriented from the node: ((frog point, gap) or None, rails, centrelines)."""
    A, B = _approximate(ca), _approximate(cb)
    rails = [(_parallel(A, -HALF_GAUGE), _parallel(A, HALF_GAUGE)), (_parallel(B, -HALF_GAUGE), _parallel(B, HALF_GAUGE))]
    hit = _intersects(rails[0][0], rails[1][1])
    if hit is None:
        hit = _intersects(rails[0][1], rails[1][0])
    return hit, rails, (A, B)


def _approach(rails):
    """SwitchGeometry.MeasureRailApproach: (station, height apart) where the facing rails first cross in plan."""
    found = [r for r in (_plan_crossing(rails[0][0], rails[1][1]), _plan_crossing(rails[0][1], rails[1][0])) if r]
    return min(found) if found else None


def _leg(N, seg, start):
    """Points along a leg from the switch node, each with its right vector, about a metre apart."""
    c = _segment_curve(N, seg)
    if seg["a"] != start:
        c = _reversed(c)
    n = max(40, int(math.dist(c[0], c[3])))
    return [(_point(c, i / n), _frame(c, i / n)[0]) for i in range(n + 1)]


def check(graph, near=None):
    """The game's switch pass, one row per switch in the order it lays them: node, builds, status ("builds", "frog"
    where the rails never meet, "proxies" where a leg was lost to an earlier switch), gap (m: the rails' distance
    apart at the frog where it builds, their height apart where they cross in plan where it doesn't, None where they
    don't cross), legs [a, b] and enter as the game picks them, frog (m out on leg a; on the whole legs where a cut
    one fails), cut {leg: (switch, m kept, m long)} for a leg an earlier switch's turnout cut short, and for a switch
    that lost a leg, lost {leg: (switch, "failed" or "taken")} and knocked_by."""
    N, S = graph["nodes"], graph["segments"]
    groups = graph.get("groups")
    on = None if groups is None else {g for g, v in groups.items() if v.get("enabled")}
    sids = sorted(k for k, s in S.items() if s["a"] in N and s["b"] in N and (on is None or not s.get("groupId") or s["groupId"] in on))
    touch = {}
    for sid in sids:
        touch.setdefault(S[sid]["a"], []).append(sid)
        touch.setdefault(S[sid]["b"], []).append(sid)
    full = {sid: _segment_curve(N, S[sid]) for sid in sids}
    lengths = {}

    def seg_length(sid):
        if sid not in lengths:
            lengths[sid] = _length(full[sid])
        return lengths[sid]

    def oriented(sid, nid):
        return full[sid] if S[sid]["a"] == nid else _reversed(full[sid])

    def far(sid, nid):
        return S[sid]["b"] if S[sid]["a"] == nid else S[sid]["a"]

    decoded = {}

    def decode(nid):
        """Graph.DecodeSwitchAt: (enter, a, b), a the higher priority or the straighter leg, or None."""
        if nid in decoded:
            return decoded[nid]
        ss = touch.get(nid, [])
        if len(ss) != 3:
            decoded[nid] = None
            return None
        pos, fwd = tuple(N[nid]["position"]), _forward(N[nid])

        def tangent_point(sid, d=1.0):   # TrackNode.TangentPointAlongSegment
            o = tuple(N[far(sid, nid)]["position"])
            sign = d if math.dist(_add(pos, fwd), o) < math.dist(_sub(pos, fwd), o) else -d
            return _add(pos, _mul(fwd, sign))

        def reach(s1, s2):   # TrackNode.SegmentCanReachSegment
            q = _sub(tangent_point(s1), tangent_point(s2))
            return _dot(q, q) > 0.1

        r01, r12, r02 = reach(ss[0], ss[1]), reach(ss[1], ss[2]), reach(ss[0], ss[2])
        if r01 and r12:
            enter, a, b = ss[1], ss[0], ss[2]
        elif r12 and r02:
            enter, a, b = ss[2], ss[0], ss[1]
        else:
            enter, a, b = ss[0], ss[1], ss[2]
        pa, pb = S[a].get("priority", 0), S[b].get("priority", 0)
        if pa == pb:   # Graph.DivergingAnglesOf: each leg's angle off the node's heading where the legs are apart
            ca, cb = oriented(a, nid), oriented(b, nid)
            n = min(seg_length(a), seg_length(b))
            d = min(5.0, n)
            at = lambda c, sid, d: _point(c, _param_for(c, d))
            while d < n and math.dist(at(ca, a, d), at(cb, b, d)) < 0.1:
                d = min(d + 5.0, n)

            def diverging(c, sid):
                v, v2 = _sub(at(c, sid, d), pos), _sub(tangent_point(sid, d), pos)
                ang = _angle(v, v2)
                return ang if _dot(UP, _cross(v, v2)) >= 0 else -ang
            straighter = abs(diverging(ca, a)) < abs(diverging(cb, b))
        else:
            straighter = pa > pb
        if not straighter:
            a, b = b, a
        decoded[nid] = (enter, a, b)
        return decoded[nid]

    proxy = {sid: (full[sid], S[sid]["a"], S[sid]["b"]) for sid in sids}   # curve, start node or None, end node
    unused = set(sids)
    index = {}
    for sid in sids:
        index.setdefault(S[sid]["a"], set()).add(sid)
        index.setdefault(S[sid]["b"], set()).add(sid)
    lost = {}   # leg -> (switch, why) once it can't be found again
    cut = {}    # leg -> (switch, m kept, m long) for a leg left as the rest of an earlier switch's
    order = {nid: k for k, nid in enumerate(sorted(N))}
    rows = []
    for nid in sorted(N):
        dec = decode(nid)
        if not dec:
            continue
        enter, a, b = dec
        p = N[nid]["position"]
        row = {"node": nid, "legs": [a, b], "enter": enter, "x": p[0], "z": p[2], "builds": False, "status": "builds",
               "gap": None, "frog": None, "cut": {s: cut[s] for s in (a, b) if s in cut}, "knocked_by": []}
        if not (near and math.hypot(p[0] - near[0], p[2] - near[1]) > near[2]):
            rows.append(row)
        missing = [s for s in (a, b) if s not in unused or s not in index.get(nid, ())]
        if missing:
            row["status"] = "proxies"
            row["lost"] = {s: lost[s] for s in missing if s in lost}
            row["knocked_by"] = sorted({v[0] for v in row["lost"].values()})
            continue
        for s in (a, b):
            unused.discard(s)
            for e in proxy[s][1:]:
                if e is not None:
                    index[e].discard(s)
        curves = [proxy[s][0] if proxy[s][1] == nid else _reversed(proxy[s][0]) for s in (a, b)]
        hit, rails, centres = _lay_out(*curves)
        if hit is None:
            ap = _approach(rails)
            row["status"], row["gap"] = "frog", abs(ap[1]) if ap else None
            if row["cut"]:   # where the frog would be on the whole legs
                whole_hit = _lay_out(oriented(a, nid), oriented(b, nid))[0]
                if whole_hit:
                    row["frog"] = _length(_split(oriented(a, nid), _closest_param(oriented(a, nid), whole_hit[0]))[0])
            for s in (a, b):
                unused.add(s)   # back among the unused, but not where the next switch looks for its legs
                lost[s] = (nid, "failed")
            continue
        hit, row["gap"] = hit
        row["builds"] = True
        heels, legs_len, limits, seams, turns, need = [], [], [], [], [], []
        for i, s in enumerate((a, b)):
            c = curves[i]
            t = _closest_param(c, hit)
            heels.append(_length(_split(c, t)[0]) + HEEL)
            legs_len.append(_length(c))
            turns.append(_angle(_flat(_deriv(c, 0.0)), _flat(_deriv(c, t))))
            whole = proxy[s][1] is not None
            f = far(s, nid)
            fd = decode(f) if whole else None
            seam = not whole or bool(N[f].get("isDiamond")) or bool(fd and s in fd[1:])
            seams.append(seam)
            limits.append(min(legs_len[i], max(heels[i], legs_len[i] / 2)) if seam and whole else legs_len[i])
            need.append(bool(whole and fd and s in fd[1:] and order[f] > order[nid]))
        row["frog"] = heels[0] - HEEL
        zones = [None, None]
        if any(need):
            if any(need[i] and heels[i] < limits[i] for i in range(2)):
                flags = 0
                for s in (a, b):   # TrackSegment.Flags.ForJunction: bridge ties only where the supports are steel
                    fl = S[s].get("flags", 0) & (2 | 4 | 16)
                    flags |= fl if fl & 6 == 6 else fl & ~6
                spacing = 0.33 if flags & 2 else 0.55
                starts = _leg_tie_starts(centres, rails, limits, seams, turns, spacing)
            else:
                starts, spacing = limits, 0.55
            for i in range(2):   # JunctionTies.ZoneLength: the turnout's share of the leg
                zones[i] = min(limits[i], max(heels[i], starts[i] + spacing / 2))
        for i, s in enumerate((a, b)):
            if not need[i]:
                lost[s] = (nid, "taken")
                continue
            if legs_len[i] - zones[i] > 0.1:
                rest = _split(curves[i], _param_for(curves[i], zones[i]))[1]
                f = far(s, nid)
                proxy[s] = (rest, None, f)
                unused.add(s)
                index.setdefault(f, set()).add(s)
                cut[s] = (nid, legs_len[i] - zones[i], legs_len[i])
            else:
                lost[s] = (nid, "taken")
    return rows


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        sys.exit(2 if not args else 0)
    if args[0].startswith("-"):
        raise SystemExit(__doc__)
    path = args.pop(0)
    with open(path, encoding="utf-8-sig") as fh:
        d = json.load(fh)
    graph = d.get("graph", d)
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), dict) or not isinstance(graph.get("segments"), dict):
        raise SystemExit("%s has no track graph (nodes and segments): give a section's .written.json or a Map.json" % path)
    near, show_all = None, False
    while args:
        a = args.pop(0)
        if a in ("--near", "--set") and not args:
            raise SystemExit("%s needs a value\n%s" % (a, __doc__))
        if a == "--near":
            try:
                near = [float(v) for v in args.pop(0).split(",")]
            except ValueError:
                near = []
            if len(near) != 3:
                raise SystemExit("--near takes X,Z,R")
        elif a == "--set":
            k, _, v = args.pop(0).partition("=")
            if k not in graph["nodes"]:
                raise SystemExit("--set: no node %r in %s" % (k, path))
            try:
                graph["nodes"][k]["position"][1] = float(v)
            except ValueError:
                raise SystemExit("--set takes NODE=Y")
        elif a == "--all":
            show_all = True
        else:
            raise SystemExit("unknown argument %r\n%s" % (a, __doc__))
    rows = check(graph, near)
    bad = [r for r in rows if r["status"] == "frog"]
    knocked = [r for r in rows if r["status"] == "proxies"]
    close = [r for r in rows if r["builds"] and r["gap"] is not None and r["gap"] > MARGIN]
    for r in sorted(rows, key=lambda r: (r["builds"], r["status"] != "frog", -(r["gap"] or 9))):
        if r["builds"] and not (show_all or r in close):
            continue
        legs = "%s and %s" % tuple(r["legs"])
        if r["status"] == "proxies":
            what = "FAILS, %s: %s" % (legs, "; ".join("%s is gone, %s" % (s, "left unfound by %s's failed switch" % by if why == "failed"
                                                                            else "all taken by %s's turnout" % by)
                                                       for s, (by, why) in sorted(r.get("lost", {}).items())) or "a leg is gone")
        elif not r["builds"]:
            why = []
            for s, (by, kept, long) in sorted(r["cut"].items()):
                why.append("%s is cut to its last %.1f m of %.1f by %s's turnout" % (s, kept, long, by))
            if r["gap"] is None:
                why.append("the legs end before their rails cross" + (", %.1f m out on the whole legs" % r["frog"] if r["frog"] is not None else ""))
            else:
                why.append("the rails are %.1f cm apart in height where they cross" % (r["gap"] * 100))
            what = "FAILS, %s: %s" % (legs, "; ".join(why))
        else:
            what = "builds, %s, frog %.1f m out, rails %.1f cm apart%s" % (legs, r["frog"], r["gap"] * 100, " (close to the 2 cm limit)" if r in close else "")
            if r["cut"]:
                what += "; " + "; ".join("%s is the last %.1f m of %.1f, after %s's turnout" % (s, k, l, by) for s, (by, k, l) in sorted(r["cut"].items()))
        print("%-12s at x %.0f, z %.0f: %s" % (r["node"], r["x"], r["z"], what))
    print("%d switches: %d fail the frog test (%d on a leg cut short by the switch it faces), %d more fail beside them, "
          "%d build within %.1f cm of the limit" % (len(rows), len(bad), sum(1 for r in bad if r["cut"]), len(knocked), len(close),
                                                    (TOLERANCE - MARGIN) * 100))


if __name__ == "__main__":
    main()
