"""Convert DV's track graph (export/ in the work folder) to Railroader nodes, segments and spans, in out/ there.

  python -I tools/track/convert.py [--tol-lat 0.25] [--tol-h 0.05] [--out DIR]

Writes, under the work folder's out/:
  graph-merged.json   the merge: the fewest segments between fixed nodes that keep within tolerance of DV's curve
  convert-report.json the fit, merge, limit and curvature figures, the crossings, the flag overrides, the diamonds
The graph file is {"graph": {"nodes", "segments", "turntables"}, "industries", "dv": {...}} with Map.json's own
node and segment fields plus extra keys a pack writer drops (those starting "_").

Railroader's segment is fixed by its two nodes (positions and headings, geom.rr_curve), so a fit
is a choice of nodes on DV's curve, each heading along DV's tangent there, and its error the largest distance of the
resulting curve from DV's: sideways (horizontal, square to DV's line) and in height. Inside a bore the fit is
looser (TUN_LAT, TUN_H, TUN_LINER), so it holds fewer nodes, placed where their rock shells stand least out of the
ground (bore_fit).
Fixed nodes: switches; frog clearances (the far end of DV's 24 m junction tracks, 2.5 m past the frog); limit changes
of 5 mph or more; bridge and tunnel ends; dead ends and turntable rims.
Where a bridge passes over another track, its merged segment is cut either side of the crossing after the fit, the
piece between a steel bridge (no bents) over the lower track: cross_gap, Converter.split_at_cuts. Where two tracks
cross at grade, both are cut at the crossing after the fit, and the two new nodes are a diamond: GRADE_PLAN; each is
checked against the game's own diamond build (diamond_build) and dropped, back to plain track, if it would fail.
"""
import argparse, collections, json, math, os, sys, time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dvgraph, geom, limits, move, rockshell, turntables  # noqa: E402

ROOT = dvgraph.ROOT
OUT = os.path.join(dvgraph.WORK, "out")
HMAP = os.path.join(os.environ.get("DV_DATA", r"C:/Program Files (x86)/Steam/steamapps/common/Derail Valley/DerailValley_Data"),
                    "StreamingAssets", "w3", "WorldHeight.hmap")
MAXLEN = 1000.0      # m, the longest merged segment
MINLEN = 2.0         # m, the shortest a fit may cut
MINGAP = 3.0         # m: fixed points nearer than this to a stronger one give way to it
TT_MIN_STUB = 5.0     # shortest re-laid turntable stub: the rim fit asks for it, and the re-lay drops nodes inside it
STRUCT_H = 5.0       # m of rail over (bridge) or under (tunnel) the coarse ground that flags a structure
STRUCT_MIN = 20.0    # m, the shortest structure flagged from the ground
FLAG_BRIDGE, FLAG_STEEL, FLAG_TUNNEL, FLAG_YARD = 2, 4, 8, 16   # FLAG_STEEL: steel bridge supports, no trestle
PRIORITY = {"end": 0, "frog": 1, "structure": 2, "limit": 3}
# A bridge over another track. Railroader's trestle stands a bent every 3.66 m, and at an end that meets
# another bridge piece two more, 0.225 and 0.675 m in; each bent spreads 2 m each side at its cap and 0.079 m more a
# metre down. Stood over a track, they foul it. So where a bridge passes within CROSS_PLAN m (in plan) of another
# track whose rail is at least CROSS_DROP m lower, and not in a tunnel all the way under the gap and a bent's
# foot past it each way (a portal there leaves open track a bent could stand on), the bridge round the crossing
# becomes a steel piece, which the game builds without bents. A pack can't draw a girder there (flag 6 is bare rails
# and ties), so the gap is kept just wide enough to clear the lower track: each side of the crossing
# (CROSS_FOOT + w |cos a|) / sin a m, a the crossing's angle and w a bent's half width spread for the drop
# (cross_gap), which stands the nearest bent's foot CROSS_FOOT m from the lower track's centreline. 3.4 m, not 3.0,
# covers the girts (0.305 m out from a bent, toward the gap at one end) and the crossing standing up to 0.3 m off the
# piece's middle after the fit. In the DV version build.py's MADE_FOR
# names (GF's lead under Road 5, Road 19's main line under Road 13, 84 to 88 degrees): steel pieces of 7.2 and 7.4 m,
# the nearest bent at least 1.5 m from a 3.2 m car's side.
CROSS_PLAN = 1.0
CROSS_DROP = 6.0
CROSS_FOOT = 3.4


def cross_gap(angle, drop):
    """m each side of a crossing at `angle` degrees, `drop` m over the lower rail, that keeps the nearest bent's foot
    (half width 2 m + 0.079 m a metre down) CROSS_FOOT m from the lower track's centreline: g sin a - w |cos a|."""
    a = math.radians(max(angle, 10.0))
    w = 2.0 + 0.079 * max(drop, 0.0)
    return (CROSS_FOOT + w * abs(math.cos(a))) / math.sin(a)


# Structure flags dropped from a merged segment: its id: (the bits, a DV point inside it (track id, metres from the
# track's in end), why). The coarse ground (Ground) flags a few bridges DV doesn't have. Applied in finish(), so
# graph-merged.json and the pack's Map.json agree, to the segment and to every piece a crossing's cut makes of it
# (<id>~1, ~2), and only while the segment still covers the DV point: a re-cut that gave the id to other track is
# warned about and left alone, as is a drop whose bit isn't set. Besides these, a segment on DV's junction tracks
# (J<junction>.T / .D, the 24 m switch legs) is never a wood bridge. The game builds a switch whose legs are wood
# bridges as a ground switch anyway (it keeps a switch's bridge flag only on a steel bridge), leaving a trestle stub
# past the frog; and none of the six the ground flagged (at W-0435,
# W-0476, W-0489) lies on a DV viaduct.
FLAG_DROP = {
    "SRoad_40.0.1": (FLAG_BRIDGE, ("Road_40", 11.5),
                     "W-0020's dead-end spur: no DV viaduct; a slot 8.5 m deep and 10 m wide in DV's ground under the "
                     "rail, flat meadow each side, made it a bridge, and its trestle stood in a pit"),
    "SRoad_5@14056_3779.16.2": (FLAG_BRIDGE, ("Road_5@14056_3779", 1155.3),
                                "on DV's ground (0.7 m of ballast all along), no viaduct: only the coarse ground "
                                "reads it 5 to 6 m up"),
    "SRoad_5_M~W-0435~W-0560.0": (FLAG_BRIDGE, ("Road_5_M~W-0435~W-0560", 7.5),
                                  "the 15 m off switch W-0435: on DV's ground (1.3 m under the rail at the median); "
                                  "DV's viaduct starts in its last 2.8 m"),
    "SRoad_19~S-0293-MB~S-0447-MB.2": (FLAG_TUNNEL, ("Road_19~S-0293-MB~S-0447-MB", 40.7),
                                       "the only tunnel run with one DV portal: its far end is MB's switch into the A "
                                       "yard, an underground hall the pack can't build, so an open cut, no portals"),
}
# m: no tunnel segment that ends at a portal is shorter than this. The game stands a portal prefab at both ends of
# every tunnel segment, its rock shell reaching rockshell.ROCK_Z (31.5 m) into the segment; at the inner end of a
# shorter end piece that rock turns round and stands out past the real portal. A speed-limit point this near a portal
# is dropped (the segment takes the lower limit), and a fit that leaves a short end piece is refitted from both ends
# (in a bore, bore_fit keeps it at TUN_END or longer, longer where that buries the far joint's shells); one left
# shorter still is warned about.
TUN_END = 40.0
# Inside a bore (a tunnel of _structures, not an open cut FLAG_DROP names: open_cuts) every segment is fitted looser:
# TUN_LAT m sideways, TUN_H m in height, and the liner within TUN_LINER m of its curve. The game stands a portal (a
# frame and a rock shell, rockshell.py's ROCK_*: 31.5 m in, 23.5 m each side, up to 15.5 m over the rail) at both ends
# of every tunnel segment, so each node inside a bore is a joint: the liner's rings meet at the node, and it shows two
# frames and two shells, which stand out of a hillside where the bore runs near the surface (terrain.py's portal cover
# then raises a mound over them). The strict fit, meeting DV's small wiggles, cut bores in pieces. The portals stay
# fixed nodes on DV's line and tangent, TUN_END holds, and so do the fixed points inside (limit changes, frogs).
# Between two fixed points bore_fit lays as few nodes as the loose fit can, placed where their shells stand least out
# of DV's ground (exposure); the strict fit stays where that saves no node or leaves more shell showing (construct).
# The liner: the game hands the curve's 4 control points, raised 2 m, to the liner prefab's spline, and its
# repeating spline mesh (quality 4, 3 mesh rings) lays it as 8 straight pieces,
# between the curve's points at Bezier t = k/8, off the curve by about L^2 / (512 R): liner_drift. What a train feels
# of a height error is its slope: a car's grade is the rise between its wheel bounds over their distance,
# and every node keeps DV's tangent, so no joint kinks. At TUN_H a car's grade (12 m) in a bore
# stays within about 0.35 % of DV's (the strict fit's open line: about 0.3 % at the 99th percentile).
TUN_LAT, TUN_H, TUN_LINER = 1.0, 0.1, 0.5
# A joint's exposure: the m^2 of ground (on a BORE_CELL m grid) under which one of its two rock shells stands more
# than BORE_SHOW m over DV's ground (Ground, coarse). bore_fit tries up to BORE_CANDS places for each node.
BORE_SHOW, BORE_CELL, BORE_CANDS = 0.5, 2.0, 24
# Where two tracks cross at grade (in yards and at junctions; 14 in the DV version build.py's MADE_FOR names)
# the pack lays a Railroader diamond: a through node on each track, both isDiamond, under 0.1 m apart (so the game
# pairs them), the tracks 10 degrees or more apart (the game's floor for a diamond). A
# crossing: two centrelines within GRADE_PLAN m in plan, under GRADE_DY m apart in height (the two nodes meet at the
# mean height, so each track's grade bends by up to GRADE_DY / 2 at it; one between GRADE_DY and 1 m is printed and
# reported, no diamond), GRADE_ANGLE degrees or more apart, the two chains sharing no node within GRADE_NEAR m of it
# (where a switch's legs part); a chain crossing itself, more than GRADE_SELF m apart along it.
GRADE_PLAN, GRADE_DY, GRADE_ANGLE, GRADE_NEAR, GRADE_SELF = 0.6, 0.15, 10.0, 30.0, 50.0
GRADE_NEAR_DY = 1.0
# Each diamond is checked on the merged graph with the game's own build (diamond_build, at DIA_TOL less DIA_MARGIN).
# One that wouldn't build, or would build badly, is dropped: no cut, no isDiamond, plain track as before, with a
# warning and its reason in convert-report.json. Badly: a leg under MINLEN, or not DIA_CLEAR m past where the rails
# meet; a leg whose far end is a switch or a steel span's end inside the zone (+ DIA_CLEAR); a leg two diamonds share
# that can't hold one's zone and the other's meeting point (+ DIA_CLEAR) taken either way round (the weaker goes: the
# smaller angle, then the later along DV's chains); a rest within DIA_REST_MARGIN of the game's 0.1 m cutoff. A cut
# on a switch's 24 m junction track is dropped before the fit.
DIA_MARGIN = 0.005
DIA_CLEAR = 0.5
DIA_REST_MARGIN = 0.05
# The limit easing (Converter.ease_limits): a running-track segment whose curve the game reads tighter than DV's
# sign allows (finish posts min(DV, curve cap)) is lengthened, its two ends moved apart along DV's line (each node on
# DV's line and tangent, as the merge lays them), until the game reads it gentle enough to post DV's limit, or as
# near as the rules let it: the curve at most EASE_OFF m off DV's line (EASE_OFF_PLAIN where no structure, switch,
# diamond or turntable stands within EASE_PLAIN m of it), at most EASE_H m off in height; no other track nearer than
# min(DV's own distance there, EASE_KEEP) less EASE_SLACK, DV's taken as the least within EASE_FOUL m along (where
# two tracks part, the point where they clear each other moves along by that much at most; on the plan, tracks
# within EASE_KEEP_DY in height). It
# never crosses a chain end, a frog clearance, a limit change, a structure's end (bridges, steel spans and tunnels
# are left as they are), a curve the 38 degree cap eased, a yard track or EASE_SKIP_TRACKS, and keeps EASE_ZONE m
# from a grade crossing and 100 m from FLAG_DROP's points. Up to 2 x EASE_REACH m in all, split between the two ends, in EASE_STEP m steps. Where the longer
# segment takes in a neighbour's stretch posted higher, it is only taken if a train still gets over the whole of it
# sooner (_ease_faster).
EASE_OFF, EASE_OFF_PLAIN, EASE_PLAIN = 1.0, 1.5, 30.0
EASE_H = 0.10
EASE_KEEP, EASE_SLACK, EASE_KEEP_DY, EASE_FOUL = 4.5, 0.10, 3.0, 2.0
EASE_REACH, EASE_STEP, EASE_ZONE = 200.0, 2.0, 30.0
EASE_SKIP_TRACKS = {"Road_8"}   # the README's waypoint, SRoad_8.1|a|54


class Ground:
    """DV's WorldHeight.hmap: 2048 x 2048 uint16, height = v * 1000 / 65535 m, row 0 at the north edge, 16,384 m
    across. Coarse: only for flagging bridges and tunnels. Its samples are taken 16,384 / 2,047 m apart from the
    corner, up to 4.5 m from where tools/terrain/dvterrain.py places them (8 m apart, centred 3.5 m in). Kept so:
    placing them right moves a few bridge ends and re-cuts about a hundred running-line segments, which changes
    their ids."""

    def __init__(self, path=HMAP):
        self.h = np.fromfile(path, dtype="<u2").reshape(2048, 2048).astype(float) * 1000.0 / 65535.0
        self.step = 16384.0 / 2047.0

    def at(self, x, z):
        n = 2048
        col = np.asarray(x) / self.step
        row = (n - 1) - np.asarray(z) / self.step
        c0 = np.clip(np.floor(col).astype(int), 0, n - 2); r0 = np.clip(np.floor(row).astype(int), 0, n - 2)
        fc, fr = col - c0, row - r0
        H = self.h
        return H[r0, c0] * (1 - fc) * (1 - fr) + H[r0, c0 + 1] * fc * (1 - fr) + H[r0 + 1, c0] * (1 - fc) * fr + H[r0 + 1, c0 + 1] * fc * fr


def runs(mask, s, min_len):
    """(s0, s1) of each run of True at least min_len long."""
    out = []
    i, n = 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j + 1 < n and mask[j + 1]:
                j += 1
            if s[j] - s[i] >= min_len:
                out.append((float(s[i]), float(s[j])))
            i = j + 1
        else:
            i += 1
    return out


def _meet(P, Q):
    """Where polylines P and Q (n x 2, in plan) cross: [(i, u, j, v)], P's piece i at fraction u meeting Q's piece j at
    fraction v (each in [0, 1), so a crossing at a shared vertex counts once)."""
    p, r = P[:-1], np.diff(P, axis=0)
    q, w = Q[:-1], np.diff(Q, axis=0)
    rxw = r[:, None, 0] * w[None, :, 1] - r[:, None, 1] * w[None, :, 0]
    d = q[None, :, :] - p[:, None, :]
    with np.errstate(divide="ignore", invalid="ignore"):
        u = (d[..., 0] * w[None, :, 1] - d[..., 1] * w[None, :, 0]) / rxw
        v = (d[..., 0] * r[:, None, 1] - d[..., 1] * r[:, None, 0]) / rxw
    ok = (np.abs(rxw) > 1e-12) & (u >= 0) & (u < 1) & (v >= 0) & (v < 1)
    return [(int(i), float(u[i, j]), int(j), float(v[i, j])) for i, j in zip(*np.nonzero(ok))]


# ---- the diamond build, matching Railroader 0.6.3's behaviour at load: diamond nodes paired, then each pair's
# geometry as far as the four rail meeting points (each rail a polyline cut from the segment's curve and offset half
# the gauge; two rails meet where the closest points of their pieces are within `tol` in 3D, 0.02 m in the game) and
# each leg's tie zone (the rails' end, meet + 2 m, or the tie start (hourglass ties at 65 degrees or less, else
# straight through) + spacing / 2, whichever is longer, capped at the leg). Diamonds are taken in the
# order of Map.json's nodes at the pair's first node, each from the segment curves left unused: a rest an earlier
# diamond left past its zone (more than 0.1 m) counts as the leg. Used by pair_diamonds' check here and by
# tools/dvpack/checks.py on a pack's Map.json. Switches are not modelled.
DIA_GA = 1.435
DIA_TIE_W = DIA_GA + 1.0
DIA_SPACING = 0.55
DIA_TOL = 0.02       # m, the game's tolerance for two rails meeting
DIA_REST = 0.1       # m: a leg's rest past the zone shorter than this is not given back (the game's cutoff)


def liner_drift(P):
    """The most the game's tunnel liner on curve P (8 straight pieces between the curve's points at Bezier t = k/8)
    strays from the curve in plan, m."""
    R = geom.bez(P, np.linspace(0.0, 1.0, 9))[:, [0, 2]]
    t = np.arange(161) / 160.0
    q = geom.bez(P, t)[:, [0, 2]]
    k = np.minimum(np.arange(161) // 20, 7)
    a, ab = R[k], R[k + 1] - R[k]
    u = np.clip(np.sum((q - a) * ab, axis=1) / np.maximum(np.sum(ab * ab, axis=1), 1e-12), 0.0, 1.0)
    return float(np.linalg.norm(q - a - u[:, None] * ab, axis=1).max())


def limit_mph(prof):
    """A limit profile (km/h a sample, 0 or less: none) in mph rounded to 5, -1 where there is none."""
    return np.array([limits.kmh_to_mph5(v) if v > 0 else -1 for v in prof])


def posted_mph(deg, dv_kmh):
    """The limit a segment is posted at: DV's (km/h, None where no post governs) in mph rounded to 5, capped by the
    game's curve limit for the degrees it reads, floored to 5; with no DV limit the cap alone, none (0) from 100."""
    cap5 = max(5, int(math.floor(geom.curve_mph(deg) / 5.0)) * 5)
    if dv_kmh:
        return min(limits.kmh_to_mph5(dv_kmh), cap5)
    return cap5 if cap5 < 100 else 0


def _up_of(pitch, yaw):
    p, y = math.radians(pitch), math.radians(yaw)
    return np.array([math.sin(y) * math.sin(p), math.cos(p), math.cos(y) * math.sin(p)])


def _norm3(x):
    """np.linalg.norm of a float vector, the same digits (sqrt of x.dot(x)), without its checks"""
    return np.sqrt(x.dot(x))


def _cross3(a, b):
    """np.cross of two 3-vectors, the same digits (a1 b2 - a2 b1, ...), without its axis handling"""
    return np.array([a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]])


class _Bez:
    def __init__(self, P, up0, up3):
        self.P = [np.asarray(p, float) for p in P]
        self.up0, self.up3 = np.asarray(up0, float), np.asarray(up3, float)

    def point(self, t):
        """the point at t, or (n, 3) points at an array of t (the same digits as one by one)"""
        P = self.P
        if np.ndim(t):
            t = np.asarray(t, float)[:, None]
        u = 1 - t
        return u ** 3 * P[0] + 3 * u * u * t * P[1] + 3 * u * t * t * P[2] + t ** 3 * P[3]

    def direction(self, t):
        P = self.P; u = 1 - t
        d = 3 * u * u * (P[1] - P[0]) + 6 * u * t * (P[2] - P[1]) + 3 * t * t * (P[3] - P[2])
        return d / _norm3(d)

    def rot(self, t):
        """(forward, up, right) of LookRotation(direction, lerp(up0, up3, t))"""
        f = self.direction(t)
        up = self.up0 + (self.up3 - self.up0) * min(1.0, max(0.0, t))
        r = _cross3(up, f); r /= _norm3(r)
        return f, _cross3(f, r), r

    def split(self, t, up=True):
        """the two halves at t; up=False: their up vectors left at this curve's ends (only their points wanted)"""
        P = self.P
        p01, p12, p23 = P[0] + (P[1] - P[0]) * t, P[1] + (P[2] - P[1]) * t, P[2] + (P[3] - P[2]) * t
        p012, p123 = p01 + (p12 - p01) * t, p12 + (p23 - p12) * t
        m = p012 + (p123 - p012) * t
        if not up:
            return _Bez([P[0], p01, p012, m], self.up0, self.up3), _Bez([m, p123, p23, P[3]], self.up0, self.up3)
        upm = self.rot(t)[1]
        return _Bez([P[0], p01, p012, m], self.up0, upm), _Bez([m, p123, p23, P[3]], upm, self.up3)

    def reversed(self):
        return _Bez(self.P[::-1], self.up3, self.up0)

    def offset(self, o):
        return _Bez([p + o for p in self.P], self.up0, self.up3)

    def length(self, n=400):
        q = self.point(np.linspace(0, 1, n + 1))
        return float(np.linalg.norm(np.diff(q, axis=0), axis=1).sum())

    def approximate(self, flatness=1.000005, minlen=0.5, depth=16, maxlen=40.0):
        out = [(self.point(0.0), self.rot(0.0)), (self.point(1.0), self.rot(1.0))]

        def rec(c, idx, d):
            P = c.P
            n1, n2, n3, n4 = (_norm3(P[1] - P[0]), _norm3(P[2] - P[1]), _norm3(P[3] - P[2]),
                              _norm3(P[3] - P[0]))
            mag = _norm3(P[0] - P[3])
            if d <= 0 or (not mag > maxlen and (n1 + n2 + n3 < flatness * n4 or mag / 2 < minlen)):
                return 0
            l, r = c.split(0.5)
            k = rec(l, idx, d - 1)
            idx += k
            out.insert(idx, (c.point(0.5), c.rot(0.5))); idx += 1
            return k + 1 + rec(r, idx, d - 1)
        rec(self, 1, depth)
        return out


def _dia_angle(a, b):
    a = a / _norm3(a); b = b / _norm3(b)
    return math.degrees(math.acos(max(-1.0, min(1.0, float(a @ b)))))


def _dia_flat(v):
    v = np.array([v[0], 0.0, v[2]]); return v / _norm3(v)


def _dia_bbox(a, b, p, tol):
    return all(min(a[i], b[i]) - tol <= p[i] <= max(a[i], b[i]) + tol for i in range(3))


def _dia_intersects(A, B, tol):
    """Where two rail polylines meet, as the game tests it: (found, point, the 3D gap where they cross in plan)"""
    best = None
    for k in range(len(A) - 1):
        a0, a1 = A[k], A[k + 1]
        if _norm3(a1 - a0) == 0:
            return True, a0, 0.0
        for m in range(len(B) - 1):
            b0, b1 = B[m], B[m + 1]
            if not (min(a0[0], a1[0]) <= max(b0[0], b1[0]) and min(b0[0], b1[0]) <= max(a0[0], a1[0]) and
                    min(a0[2], a1[2]) <= max(b0[2], b1[2]) and min(b0[2], b1[2]) <= max(a0[2], a1[2])):
                continue
            v1, v2 = a1 - a0, b1 - b0
            a, b, e = v1 @ v1, v1 @ v2, v2 @ v2
            den = a * e - b * b
            if den == 0:
                continue
            r = a0 - b0
            c, f = v1 @ r, v2 @ r
            p, q = a0 + v1 * ((b * f - c * e) / den), b0 + v2 * ((a * f - c * b) / den)
            gap = float(_norm3(p - q))
            best = gap if best is None else min(best, gap)
            mid = (p + q) / 2
            if gap <= tol and _dia_bbox(a0, a1, mid, tol) and _dia_bbox(b0, b1, mid, tol):
                return True, mid, gap
    return False, None, best


def _dia_plan_cross(pts, a, b, near):
    """The crossing of polyline pts with segment a-b nearest `near`, in plan: (point, along) or None.
    Over all of pts' pieces at once, each figure as the game's loop takes it, the first nearest kept."""
    pts = np.asarray(pts, float)
    W = pts[1:] - pts[:-1]
    lengths = np.concatenate([[0.0], np.cumsum([_norm3(w) for w in W])])
    v = b - a
    D = pts[:-1] - a
    den = v[0] * W[:, 2] - v[2] * W[:, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        u = (D[:, 0] * W[:, 2] - D[:, 2] * W[:, 0]) / den
        s = (D[:, 0] * v[2] - D[:, 2] * v[0]) / den
    ok = np.nonzero((den != 0) & (0 <= u) & (u <= 1) & (0 <= s) & (s <= 1))[0]
    if not len(ok):
        return None
    h = pts[ok] + W[ok] * s[ok][:, None]
    k = int(np.argmin(((h - near) ** 2).sum(axis=1)))
    i = ok[k]
    return h[k], lengths[i] + (lengths[i + 1] - lengths[i]) * s[i]


def _dia_hourglass(curves, rails):
    dirs = [_dia_flat(c.direction(0.0)) for c in curves]
    num = 0 if _dia_angle(dirs[0], dirs[1]) <= _dia_angle(dirs[1], dirs[2]) else 1
    if _dia_angle(dirs[num], dirs[num + 1]) > 65:
        return None
    vec = _dia_flat(dirs[num] + dirs[num + 1])
    across = np.cross(np.array([0.0, 1.0, 0.0]), vec)
    reach = 4 * DIA_TIE_W
    tracks = [[rails[k][0], rails[k][1], rails[k + 2][0], rails[k + 2][1]] for k in range(2)]
    cl = [[p for p, _ in c.approximate()] for c in curves]
    starts, nties = [0.0] * 4, 0
    for sgn in (1, -1):
        legs = (num, num + 1) if sgn > 0 else (num + 2, (num + 3) % 4)
        done = False
        for k in range(0 if sgn > 0 else 1, 61):
            d = sgn * k * DIA_SPACING
            origin = vec * d
            a, b = origin - across * reach, origin + across * reach
            lo, hi = [math.inf, math.inf], [-math.inf, -math.inf]
            for i in range(2):
                for rail in tracks[i]:
                    r = _dia_plan_cross(rail, a, b, origin)
                    if r:
                        x = float((r[0] - origin) @ across)
                        lo[i] = min(lo[i], x); hi[i] = max(hi[i], x)
            if hi[0] <= lo[0] or hi[1] <= lo[1]:
                return "span failed at %.2f" % d
            if abs(lo[0] + hi[0] - (lo[1] + hi[1])) / 2 >= DIA_TIE_W + 0.3:
                n8 = abs(d) - DIA_SPACING
                for L in legs:
                    skew = math.radians(_dia_angle(dirs[L], vec * sgn))
                    setback = 0.215 + DIA_TIE_W / 2 * math.sin(skew) + 0.115 * math.cos(skew)
                    v3 = vec * (sgn * max(abs(d), n8 + setback))
                    r = _dia_plan_cross(cl[L], v3 - across * reach, v3 + across * reach, v3)
                    if r is None:
                        return "leg %d tie start not on the leg" % L
                    starts[L] = r[1]
                done = True
                break
            nties += 1
        if not done:
            return "never parted"
    return starts, nties


def _dia_param_closest(c, point, it=10):
    if it == 0:
        return 0.0
    l, r = c.split(0.5, up=False)
    if _norm3(c.P[0] - point) < _norm3(c.P[3] - point):
        return _dia_param_closest(l, point, it - 1) * 0.5
    return 0.5 + _dia_param_closest(r, point, it - 1) * 0.5


def _dia_length_to(c, t):
    return 0.0 if t <= 0 else c.split(t, up=False)[0].length()


def _dia_param_for(c, d):
    if d >= c.length():
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(40):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if _dia_length_to(c, m) < d else (lo, m)
    return (lo + hi) / 2


def diamond_calculate(proxies, PA, PB, prio, tol=DIA_TOL):
    """One diamond's geometry, as the game works it out, on proxies [(segment id, _Bez)], two at node position PA
    then two at PB:
    dict(ok, why, gaps, legs=[dict(sid, L, meet, tie_start, zone, rest)]), rest the _Bez given back or None."""
    center = (PA + PB) / 2
    items = []
    for (sid, c), pn in zip(proxies, [PA, PA, PB, PB]):
        fl = np.linalg.norm(c.P[0] - pn) < np.linalg.norm(c.P[3] - pn)
        dr = c.direction(0.0) if fl else -c.direction(1.0)
        items.append((math.atan2(dr[0], dr[2]), sid, c, fl))
    items.sort(key=lambda z: z[0])
    sids = [z[1] for z in items]
    p_even = max(prio.get(sids[0], 0), prio.get(sids[2], 0))
    p_odd = max(prio.get(sids[1], 0), prio.get(sids[3], 0))
    primary = 1 if p_odd > p_even else 0
    curves, fars, rails = [], [], []
    for _, sid, c, fl in items:
        curves.append((c if fl else c.reversed()).offset(-center))
        fars.append(c.P[3] if fl else c.P[0])
        ap = curves[-1].approximate()
        rails.append(([p - r * DIA_GA / 2 for p, (f, u, r) in ap], [p + r * DIA_GA / 2 for p, (f, u, r) in ap]))
    meets = [_dia_intersects(rails[i][1], rails[(i + 1) % 4][0], tol) for i in range(4)]
    res = dict(sids=sids, gaps=[None if m[2] is None else round(m[2], 4) for m in meets])
    if sum(m[0] for m in meets) != 4:
        res.update(ok=False, why="%d of 4 rail meeting points (3D gaps %s, tolerance %.3f m)" % (
            sum(m[0] for m in meets), ", ".join("%.4f" % g if g is not None else "none" for g in res["gaps"]), tol))
        return res
    meet = [0.0] * 4
    for i in range(4):
        j, pt = (i + 1) % 4, meets[i][1]
        meet[i] = max(meet[i], _dia_length_to(curves[i], _dia_param_closest(curves[i], pt)))
        meet[j] = max(meet[j], _dia_length_to(curves[j], _dia_param_closest(curves[j], pt)))
    hg = _dia_hourglass(curves, rails)
    if isinstance(hg, tuple):
        starts, how = hg[0], "hourglass, %d ties" % hg[1]
    else:
        starts = [0.0] * 4
        for i in range(1 - primary, 4, 2):    # straight-through ties: where each leg's ties start
            f = math.radians(max(_dia_angle(curves[i].direction(0.0), curves[(i + 1) % 4].direction(0.0)), 10.0))
            starts[i] = (DIA_TIE_W / 2 * (1 + abs(math.cos(f))) + 0.1) / math.sin(f) + 0.115
        how = "straight-through ties" + (" (hourglass: %s)" % hg if hg else "")
    legs = []
    for i in range(4):
        L = curves[i].length()
        zone = min(L, max(meet[i] + 2.0, starts[i] + DIA_SPACING / 2))
        rest = None
        if L - zone > DIA_REST:
            r = curves[i].split(_dia_param_for(curves[i], zone))[1].offset(center)
            rest = _Bez([r.P[0], r.P[1], r.P[2], fars[i]], r.up0, r.up3)
        legs.append(dict(sid=sids[i], L=L, meet=meet[i], tie_start=starts[i], zone=zone, rest=rest))
    res.update(ok=True, why=how, legs=legs)
    return res


def diamond_build(N, S, prio=None, tol=DIA_TOL, consume=True):
    """The game's diamond pass over nodes N (in Map.json's order) and segments S (Map.json's fields): [dict(pair,
    taken, ok, why, legs)] in the order built. consume=False: each diamond on its whole legs, as if alone."""
    prio = prio or {}
    P = {n: np.array(v["position"], float) for n, v in N.items()}
    dia = [n for n in N if N[n].get("isDiamond")]
    pair = {}
    for i, a in enumerate(dia):          # pair diamond nodes as the game does, in node order
        if a in pair:
            continue
        for b in dia[i + 1:]:
            if b not in pair and np.linalg.norm(P[a] - P[b]) < 0.1:
                pair[a], pair[b] = b, a; break
    at = collections.defaultdict(list)
    for sid in sorted(S):
        at[S[sid]["a"]].append(sid); at[S[sid]["b"]].append(sid)

    def curve(sid):
        a, b = S[sid]["a"], S[sid]["b"]
        fa, fb = (geom.forward_of(*N[n]["rotation"][:2]) for n in (a, b))
        Q = geom.rr_curve(P[a], fa, P[b], fb)
        return _Bez(Q, _up_of(*N[a]["rotation"][:2]), _up_of(*N[b]["rotation"][:2]))
    rests, gone = {}, set()      # what earlier diamonds left of a segment: its rest, or nothing

    def proxy(s):
        if not consume:
            return curve(s)
        return None if s in gone else (rests[s] if s in rests else curve(s))
    out = []
    for n in dia:
        if n not in pair:
            out.append(dict(pair=(n, None), taken=False, ok=False, why="no other isDiamond node within 0.1 m"))
            continue
        o = pair[n]
        if n > o:                        # taken at the pair's lower (ordinal) id
            continue
        la = [(s, proxy(s)) for s in at[n] if proxy(s) is not None]
        lb = [(s, proxy(s)) for s in at[o] if n not in (S[s]["a"], S[s]["b"]) and proxy(s) is not None]
        if len(la) != 2 or len(lb) != 2:
            out.append(dict(pair=(n, o), taken=False, ok=False, why="%d and %d unused segments, not 2 and 2" % (len(la), len(lb))))
            continue
        r = diamond_calculate(la + lb, P[n], P[o], prio, tol)
        r.update(pair=(n, o), taken=True)
        out.append(r)
        if consume and r["ok"]:
            for lg in r["legs"]:
                if lg["rest"] is not None:
                    rests[lg["sid"]] = lg["rest"]
                else:
                    rests.pop(lg["sid"], None); gone.add(lg["sid"])
    return out


class Converter:
    def __init__(self, tol_lat=0.25, tol_h=0.05, log=print):
        self.tol_lat, self.tol_h, self.log = tol_lat, tol_h, log
        t0 = time.time()
        self.dv = dv = dvgraph.DV()
        self.chain_defs = dv.chains()
        self.chains = [dvgraph.Chain(dv, c) for c in self.chain_defs]
        self.ground = Ground()
        signs = json.load(open(os.path.join(dvgraph.WORK, "signs.json"), encoding="utf-8"))
        self.limit, self.sign_stats = limits.profile(dv, self.chains, self.chain_defs, signs)
        self._said = set()
        self._node_headings()
        self._structures()
        self.bores, self.loose = self._bores(), True    # loose: ok() fits a bore at TUN_* (construct turns it off)
        self._exposure, self._bore_fits = {}, {}         # caches: exposure, bore_fit (construct runs up to 6 times)
        self.tt = turntables.judge(turntables.measure(dv))
        self.eased = []
        self.eased_limits = []   # ease_limits' records
        self._ease_tried = set()
        self.forced = {}   # chain -> its eased intervals, from the last merge
        log("loaded %d tracks, %d chains, %.1f km in %.1f s" % (len(dv.tracks), len(self.chains), sum(c.length for c in self.chains) / 1000, time.time() - t0))

    # ---- headings at DV nodes: the mean of every track's tangent there
    def _node_headings(self):
        dv = self.dv
        self.node_head = {}
        self.node_kink = {}
        for n, ends in enumerate(dv.node_ends):
            vs = []
            for k, e in ends:
                P = dv.tracks[k]["P"][0 if e == 0 else -1]
                a = geom.unit(geom.bez_d(P, 0.0) if e == 0 else -geom.bez_d(P, 1.0))
                vs.append(a)
            ref = vs[0]
            acc = sum((v if v @ ref >= 0 else -v) for v in vs)
            h = geom.unit(acc)
            self.node_head[n] = h
            self.node_kink[n] = max(geom.angle_deg(v if v @ ref >= 0 else -v, h) for v in vs)

    # ---- bridges and tunnels
    def _structures(self):
        dv = self.dv
        portals = [o for o in dv.tunnel_objs if not o.get("hole")]
        self.struct = []   # per chain: list of (s0, s1, flag)
        grid = collections.defaultdict(list)
        for ci, c in enumerate(self.chains):
            for i in range(0, len(c.s), 4):
                grid[(int(c.p[i, 0] // 20), int(c.p[i, 2] // 20))].append((ci, i))
        on = collections.defaultdict(list)   # chain -> [(s, inward dir)]
        for o in portals:
            x, _, z = o["pos"]; best = None
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for ci, i in grid.get((int(x // 20) + dx, int(z // 20) + dz), ()):
                        p = self.chains[ci].p[i]; d = math.hypot(p[0] - x, p[2] - z)
                        if best is None or d < best[0]:
                            best = (d, ci, i)
            if best and best[0] < 3.0:
                d, ci, i = best
                c = self.chains[ci]
                inward = -1 if float(np.dot(o["forward"], c.t[i])) > 0 else 1
                on[ci].append((float(c.s[i]), inward))
        self.portals_placed = sum(len(v) for v in on.values())
        for ci, c in enumerate(self.chains):
            g = self.ground.at(c.p[:, 0], c.p[:, 2])
            over = c.p[:, 1] - g
            tun = np.zeros(len(c.s), bool)
            for s, inward in sorted(on.get(ci, [])):
                i = int(np.searchsorted(c.s, s))
                if inward > 0:
                    j = i
                    while j + 1 < len(c.s) and not any(abs(c.s[j + 1] - s2) < 1 and d2 < 0 for s2, d2 in on[ci]) and (over[j + 1] < -1.0 or c.s[j + 1] - s < 30):
                        j += 1
                    tun[i:j + 1] = True
                else:
                    j = i
                    while j - 1 >= 0 and not any(abs(c.s[j - 1] - s2) < 1 and d2 > 0 for s2, d2 in on[ci]) and (over[j - 1] < -1.0 or s - c.s[j - 1] < 30):
                        j -= 1
                    tun[j:i + 1] = True
            br = (over > STRUCT_H) & ~tun
            items = [(a, b, FLAG_TUNNEL) for a, b in runs(tun, c.s, 5.0)] + [(a, b, FLAG_BRIDGE) for a, b in runs(br, c.s, STRUCT_MIN)]
            self.struct.append(sorted(items))
        self.crossings = self.find_crossings()
        # each bridge with a crossing: (a, x0, bridge), (x0, x1, steel), (x1, b, bridge). The cuts x0, x1 are not
        # fixed points: the fit runs as if they weren't there and split_at_cuts cuts its segments after.
        self.cuts = [dict() for _ in self.chains]   # chain -> {s: +1 a steel piece starts there, -1 one ends}
        for ci in range(len(self.chains)):
            mine = [x for x in self.crossings if x["chain"] == ci]
            if not mine:
                continue
            items = []
            for a, b, f in self.struct[ci]:
                gaps = []
                for x in sorted((x for x in mine if a <= x["s"] <= b and f == FLAG_BRIDGE), key=lambda x: x["s"]):
                    g = cross_gap(x["angle"], x["drop"])
                    x0, x1 = max(a, x["s"] - g), min(b, x["s"] + g)
                    x0 = a if x0 - a < MINLEN else x0
                    x1 = b if b - x1 < MINLEN else x1
                    x["gap"] = [round(x0, 3), round(x1, 3)]
                    if gaps and x0 <= gaps[-1][1] + MINLEN:
                        gaps[-1][1] = max(gaps[-1][1], x1)
                    else:
                        gaps.append([x0, x1])
                if not gaps:
                    items.append((a, b, f)); continue
                lo = a
                for x0, x1 in gaps:
                    if x0 > lo:
                        items.append((lo, x0, FLAG_BRIDGE)); self.cuts[ci][x0] = +1
                    items.append((x0, x1, FLAG_BRIDGE | FLAG_STEEL))
                    if x1 < b:
                        self.cuts[ci][x1] = -1
                    lo = x1
                if lo < b:
                    items.append((lo, b, FLAG_BRIDGE))
            self.struct[ci] = items
        # each grade crossing: a cut on both tracks (0: no bridge piece starts or ends there), paired in assemble
        self.diamonds = self.find_grade_crossings()
        jtracks = {o["track"] for j in dv.junctions.values() for o in j["out"]}
        for x in self.diamonds:
            on = [self.locate(ci, s, 0)[0] for ci, s in ((x["chain"], x["s"]), (x["other"], x["other_s"]))]
            if any(k in jtracks for k in on):
                self.drop_diamond(x, "on a switch's junction track (%s)" % ", ".join(dv.tracks[k]["id"] for k in on if k in jtracks))
                continue
            self.cuts[x["chain"]][x["s"]] = 0
            self.cuts[x["other"]][x["other_s"]] = 0

    def open_cuts(self, ci):
        """Chain ci's FLAG_DROP tunnel points: s of each, in a tunnel run that is an open cut (no portals)."""
        c = self.chains[ci]
        return [(b0 + d) if fwd else (b1 - d) for bits, (tid, d), _ in FLAG_DROP.values() if bits & FLAG_TUNNEL
                for b0, b1, k, fwd in c.bounds if self.dv.tracks[k]["id"] == tid]

    def _bores(self):
        """Per chain the bores, fitted at TUN_*: [(s0, s1)], every FLAG_TUNNEL run but an open cut (open_cuts)."""
        out = []
        for ci in range(len(self.chains)):
            sky = self.open_cuts(ci)
            out.append([(a, b) for a, b, f in self.struct[ci]
                        if f == FLAG_TUNNEL and not any(a - 1e-6 <= x <= b + 1e-6 for x in sky)])
        return out

    def in_bore(self, ci, s0, s1):
        return any(a - 1e-6 <= s0 and s1 <= b + 1e-6 for a, b in self.bores[ci])

    def say(self, text, expected=False):
        """Print a warning or note once (build assembles the merged graph again after a diamond check). expected:
        a condition convert-report.json records, through self.log (nothing in build.py's quiet mode)."""
        if text not in self._said:
            self._said.add(text)
            if expected:
                self.log(text)
            else:
                print(text, flush=True)

    def drop_diamond(self, x, why):
        """No diamond at grade crossing x: its cuts taken back, plain track as before, with a warning."""
        x["dropped"] = why
        for ci, s in ((x["chain"], x["s"]), (x["other"], x["other_s"])):
            if self.cuts[ci].get(s) == 0:
                del self.cuts[ci][s]
        self.log("  warning: no diamond at the grade crossing at DV %s (%.0f deg): %s" % (x["point"], x["angle"], why))

    def find_grade_crossings(self):
        """Every place two tracks cross at grade (GRADE_PLAN's note): [dict(chain, s, other, other_s, dy, angle,
        point)], chain the lower, s and other_s where the two centrelines (DV's samples 0.25 m apart, as polylines)
        meet in plan. Candidates: two runs of samples within GRADE_PLAN m of each other, in 1 m cells."""
        H = 1.0
        cells = collections.defaultdict(list)     # (ix, iz) -> [(chain, first sample, end sample)] in that cell
        for ci, c in enumerate(self.chains):
            k = np.floor(c.p[:, [0, 2]] / H).astype(np.int64)
            ch = np.nonzero(np.any(k[1:] != k[:-1], axis=1))[0] + 1
            for i0, i1 in zip(np.concatenate([[0], ch]), np.concatenate([ch, [len(k)]])):
                cells[(int(k[i0, 0]), int(k[i0, 1]))].append((ci, int(i0), int(i1)))
        shared = lambda ci, cj: set(self.chains[ci].nodes) & set(self.chains[cj].nodes) if ci != cj else set()
        near = lambda ns, q, r: any(math.hypot(self.dv.node_pos[n][0] - q[0], self.dv.node_pos[n][2] - q[1]) < r for n in ns)
        found = {}
        for (x, z), here in cells.items():
            for dx, dz in ((0, 0), (1, -1), (1, 0), (1, 1), (0, 1)):
                there = cells.get((x + dx, z + dz)) if (dx, dz) != (0, 0) else here
                for ci, a0, a1 in here if there else ():
                    for cj, b0, b1 in there:
                        if (cj, b0) <= (ci, a0) and (dx, dz) == (0, 0):
                            continue
                        c, o = self.chains[ci], self.chains[cj]
                        if ci == cj and abs(c.s[a0] - c.s[b0]) < GRADE_SELF - 5.0:
                            continue
                        if near(shared(ci, cj), ((x + 0.5) * H, (z + 0.5) * H), GRADE_NEAR - 2.0):
                            continue
                        ia, ib = slice(max(a0 - 1, 0), a1 + 1), slice(max(b0 - 1, 0), b1 + 1)
                        P, Q = c.p[ia][:, [0, 2]], o.p[ib][:, [0, 2]]
                        if np.hypot(P[:, None, 0] - Q[None, :, 0], P[:, None, 1] - Q[None, :, 1]).min() > GRADE_PLAN:
                            continue
                        for i, u, j, v in _meet(P, Q):
                            gi, gj = ia.start + i, ib.start + j
                            key = (ci, gi, cj, gj) if (ci, gi) <= (cj, gj) else (cj, gj, ci, gi)
                            if key not in found:
                                found[key] = (ci, float(c.s[gi] + u * (c.s[gi + 1] - c.s[gi])), cj, float(o.s[gj] + v * (o.s[gj + 1] - o.s[gj])))
        out, self.grade_near = [], []
        for ci, s, cj, so in found.values():
            if (cj, so) < (ci, s):
                ci, s, cj, so = cj, so, ci, s
            (p, t), (q, tq) = self.chains[ci].at(s), self.chains[cj].at(so)
            cos = abs(t[0] * tq[0] + t[2] * tq[2]) / max(math.hypot(t[0], t[2]) * math.hypot(tq[0], tq[2]), 1e-9)
            angle = math.degrees(math.acos(min(1.0, cos)))
            if (ci == cj and abs(s - so) <= GRADE_SELF) or abs(p[1] - q[1]) >= GRADE_NEAR_DY or angle < GRADE_ANGLE \
                    or near(shared(ci, cj), (p[0], p[2]), GRADE_NEAR):
                continue
            x = dict(chain=ci, s=round(s, 4), other=cj, other_s=round(so, 4), dy=round(float(p[1] - q[1]), 3),
                     angle=round(angle, 1), point=[round(float(v), 3) for v in (p + q) / 2])
            if abs(p[1] - q[1]) >= GRADE_DY:      # neither at grade nor a bridge: no diamond, said
                self.grade_near.append(x)
                print("  note: two tracks cross %.2f m apart in height at DV %s (%.0f deg): no diamond (over %.2f m)" % (
                    abs(x["dy"]), x["point"], angle, GRADE_DY), flush=True)
                continue
            out.append(x)
        self.grade_near.sort(key=lambda x: (x["chain"], x["s"]))
        return sorted(out, key=lambda x: (x["chain"], x["s"]))

    def find_crossings(self):
        """Every place a bridge (from the ground, above) passes within CROSS_PLAN m in plan of another track whose
        rail is at least CROSS_DROP m lower and not in a tunnel all under the gap: [dict(chain, s, under, under_s,
        plan, drop, angle)], s on the bridge's chain where it passes nearest (crossing: where the lower track's
        centreline meets it). The other track may be the same chain further along (a spiral): samples within 50 m
        along it are left out of the distances."""
        box = np.array([[c.p[:, 0].min(), c.p[:, 2].min(), c.p[:, 0].max(), c.p[:, 2].max()] for c in self.chains])
        out = []
        for ci, c in enumerate(self.chains):
            for a, b, f in self.struct[ci]:
                if f != FLAG_BRIDGE:
                    continue
                i0, i1 = int(np.searchsorted(c.s, a)), int(np.searchsorted(c.s, b, side="right"))
                P, s = c.p[i0:i1], c.s[i0:i1]
                lo, hi = P[:, [0, 2]].min(0) - 2 * CROSS_PLAN, P[:, [0, 2]].max(0) + 2 * CROSS_PLAN
                near = np.nonzero((box[:, 0] <= hi[0]) & (box[:, 2] >= lo[0]) & (box[:, 1] <= hi[1]) & (box[:, 3] >= lo[1]))[0]
                for cj in near:
                    o = self.chains[cj]
                    j = np.nonzero((o.p[:, 0] >= lo[0]) & (o.p[:, 0] <= hi[0]) & (o.p[:, 2] >= lo[1]) & (o.p[:, 2] <= hi[1]))[0]
                    if len(j) < 2:
                        continue
                    Q, sq = o.p[j], o.s[j]
                    # the bridge's samples' plan distance to the other's samples (0.25 m apart), in chunks; on its
                    # own chain, samples within 50 m along it don't count (a spiral's upper turn over its lower)

                    def dist(k0, k1):
                        D = np.hypot(P[k0:k1, None, 0] - Q[None, :, 0], P[k0:k1, None, 2] - Q[None, :, 2])
                        if cj == ci:
                            D[np.abs(s[k0:k1, None] - sq[None, :]) < 50.0] = np.inf
                        return D
                    d = np.concatenate([dist(k, k + 512).min(1) for k in range(0, len(P), 512)])
                    close = d <= CROSS_PLAN + 0.25
                    k = 0
                    while k < len(P):          # each run of close samples: one place
                        if not close[k]:
                            k += 1; continue
                        e = k
                        while e + 1 < len(P) and close[e + 1]:
                            e += 1
                        i = k + int(np.argmin(d[k:e + 1]))
                        k = e + 1
                        jj = int(np.argmin(dist(i, i + 1)[0]))
                        so = float(o.s[j[jj]])
                        if cj == ci and abs(so - float(s[i])) < 50.0:
                            continue
                        drop = float(P[i, 1] - Q[jj, 1])
                        if drop < CROSS_DROP:
                            continue
                        # where the other's centreline (its tangent line there) meets the bridge's, by the bridge's
                        # side offset from it changing sign between samples; else the nearest sample
                        q, tq = Q[jj], o.t[j[jj]]
                        n2 = np.array([tq[2], -tq[0]]) / max(math.hypot(tq[0], tq[2]), 1e-9)
                        w = slice(max(0, i - 8), min(len(P), i + 9))
                        side = (P[w, 0] - q[0]) * n2[0] + (P[w, 2] - q[2]) * n2[1]
                        sc, plan = float(s[i]), float(abs(side[i - w.start]))
                        for m in range(len(side) - 1):
                            if side[m] == 0 or side[m] * side[m + 1] < 0:
                                u = side[m] / (side[m] - side[m + 1])
                                sc = float(s[w.start + m] + u * (s[w.start + m + 1] - s[w.start + m])); plan = 0.0
                                break
                        if plan > CROSS_PLAN:
                            continue
                        tb = c.at(sc)[1]
                        cos = abs(tb[0] * tq[0] + tb[2] * tq[2]) / max(math.hypot(tb[0], tb[2]) * math.hypot(tq[0], tq[2]), 1e-9)
                        angle = math.degrees(math.acos(min(1.0, cos)))
                        # the lower track under the whole gap, and a bent's foot past it each way, in a tunnel: no
                        # bent can stand on it, nothing to do
                        g = cross_gap(angle, drop)
                        reach = g / max(math.sin(math.radians(angle)), 0.17) + 2.0 + 0.079 * drop
                        if all(self.flag_at(cj, min(max(so + r, 0.0), o.length)) == FLAG_TUNNEL
                               for r in np.linspace(-reach, reach, 41)):
                            continue
                        out.append(dict(chain=ci, s=round(sc, 3), under=int(cj), under_s=round(so, 3), plan=round(plan, 3),
                                        drop=round(drop, 2), angle=round(angle, 1)))
        return out

    def flag_at(self, ci, s):
        for a, b, f in self.struct[ci]:
            if a - 1e-6 <= s <= b + 1e-6:
                return f
        return 0

    # ---- where along chains things are
    def heading(self, ci, s):
        """The node heading used at chain ci, s: DV's node heading at a chain end, else the chain's tangent."""
        c = self.chains[ci]
        if s <= 1e-9:
            h = self.node_head[c.nodes[0]]
        elif s >= c.length - 1e-9:
            h = self.node_head[c.nodes[1]]
        else:
            return c.at(s)[1]
        t = c.at(s)[1]
        return h if h @ t >= 0 else -h

    def fixed_points(self, ci):
        c = self.chains[ci]
        pts = [(0.0, "end"), (c.length, "end")]
        dv = self.dv
        jtracks = {o["track"] for j in dv.junctions.values() for o in j["out"]}
        for s0, s1, k, fwd in c.bounds:
            if k in jtracks:
                pts.append((s1 if fwd else s0, "frog"))
        for a, b, f in self.struct[ci]:
            pts += [(x, "structure") for x in (a, b) if x not in self.cuts[ci]]
        ch = np.nonzero(np.abs(np.diff(limit_mph(self.limit[ci]))) >= 5)[0]
        for i in ch:
            pts.append((float(c.s[i + 1]), "limit"))
        # strongest first, then drop any within MINGAP of a kept one
        pts.sort(key=lambda z: (PRIORITY[z[1]], z[0]))
        kept = []
        for s, kind in pts:
            if s < -1e-9 or s > c.length + 1e-9:
                continue
            if any(abs(s - s2) < (1e-6 if kind == k2 == "end" else MINGAP) for s2, k2 in kept):
                continue
            kept.append((s, kind))
        tun = [(a, b) for a, b, f in self.struct[ci] if f == FLAG_TUNNEL]
        kept = [(s, kind) for s, kind in kept
                if not (kind == "limit" and any(a < s < b and min(s - a, b - s) < TUN_END for a, b in tun))]
        return sorted(kept)

    # ---- the fit
    def fit_error(self, ci, s0, s1, f0=None, f1=None):
        c = self.chains[ci]
        p0 = c.at(s0)[0]; p1 = c.at(s1)[0]
        f0 = self.heading(ci, s0) if f0 is None else f0
        f1 = self.heading(ci, s1) if f1 is None else f1
        P = geom.rr_curve(p0, f0, p1, f1)
        lat, dq, q, p = self._project(ci, s0, s1, P)
        return float(lat.max()), float(np.abs(dq[:, 1]).max()), P

    def _project(self, ci, s0, s1, P):
        """Curve P (chain ci, s0 to s1) against DV's line: sideways distance, offset, curve points and the DV
        points they sit beside."""
        c = self.chains[ci]
        L = s1 - s0
        n = max(12, int(L / 1.0) + 2)
        q = geom.bez(P, np.linspace(0, 1, n + 1))
        cl = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
        sg = s0 + cl / max(cl[-1], 1e-9) * L
        for _ in range(3):
            p, t = c.at(sg)
            th = t.copy(); th[:, 1] = 0.0; th = geom.unit(th)
            dq = q - p
            sg = np.clip(sg + np.sum(dq * th, axis=1), s0, s1)
        p, t = c.at(sg)
        th = t.copy(); th[:, 1] = 0.0; th = geom.unit(th)
        dq = q - p
        along = np.sum(dq * th, axis=1)
        lat = np.hypot(dq[:, 0] - along * th[:, 0], dq[:, 2] - along * th[:, 2])
        return lat, dq, q, p

    def ok(self, e, ci, s0, s1):
        """fit_error's e for chain ci from s0 to s1 within tolerance: the strict one, or in a bore TUN_* (while
        self.loose)."""
        if self.loose and self.in_bore(ci, s0, s1):
            return e[0] <= TUN_LAT and e[1] <= TUN_H and liner_drift(e[2]) <= TUN_LINER
        return e[0] <= self.tol_lat and e[1] <= self.tol_h

    def fit_to(self, ci, s0, f0, s1, f1):
        """Fit from (s0, heading f0) to (s1, heading f1): (ok, f1, (lateral, height))."""
        e = self.fit_error(ci, s0, s1, f0, f1)
        return self.ok(e, ci, s0, s1), f1, e[:2]

    def greedy(self, ci, a, b):
        """Nodes from fixed a to fixed b, each segment as long as it can be and still fit: [(s, heading)]. Every
        node takes DV's tangent there (turning a node off it shortens the next segment more than it lengthens this
        one)."""
        fa, fb = self.heading(ci, a), self.heading(ci, b)
        nodes = [(a, fa)]; cur, fcur = a, fa; worst = []

        def test(L):
            s = cur + L
            if s >= b - 1e-6:
                return self.fit_to(ci, cur, fcur, b, fb)
            return self.fit_to(ci, cur, fcur, s, self.heading(ci, s))
        while b - cur > 1e-6:
            if b - cur <= MAXLEN:
                r = self.fit_to(ci, cur, fcur, b, fb)
                if r[0]:
                    nodes.append((b, fb)); worst.append(r[2]); break
            room = min(MAXLEN, b - cur)
            L, last_ok, first_bad = min(16.0, room / 2), None, None
            while True:
                r = test(L)
                if r[0]:
                    last_ok = (L, r[1], r[2])
                    if L >= room - 1e-6:
                        break
                    L = min(L * 1.6, room)
                else:
                    first_bad = L; break
            lo = last_ok if last_ok else (0.0, None, None)
            hi = first_bad if first_bad is not None else room
            for _ in range(7):
                if hi - lo[0] < 0.25:
                    break
                mid = (lo[0] + hi) / 2
                r = test(mid)
                if r[0]:
                    lo = (mid, r[1], r[2])
                else:
                    hi = mid
            step, h = lo[0], lo[1]
            if step < MINLEN or h is None:
                step = min(MINLEN, b - cur); h = None
            if b - (cur + step) < MINLEN:
                step = max(MINLEN, (b - cur) / 2) if b - cur > 2 * MINLEN else b - cur
                h = None
            nxt = min(b, cur + step)
            if nxt >= b - 1e-6:
                r = self.fit_to(ci, cur, fcur, b, fb); nxt, h = b, fb
            elif h is None:
                r = self.fit_to(ci, cur, fcur, nxt, self.heading(ci, nxt)); h = r[1]
            else:
                r = (True, h, self.fit_error(ci, cur, nxt, fcur, h)[:2])
            worst.append(r[2])
            nodes.append((nxt, h)); cur, fcur = nxt, h
        return nodes, worst

    def max_step(self, ci, cur, fcur, room, sign):
        """The longest step (<= room, >= MINLEN) from cur toward sign whose segment fits, ending on DV's line and
        tangent, as greedy steps."""
        room = min(MAXLEN, room)

        def test(L):
            s = cur + sign * L
            if sign > 0:
                return self.fit_to(ci, cur, fcur, s, self.heading(ci, s))[0]
            return self.fit_to(ci, s, self.heading(ci, s), cur, fcur)[0]
        L, last_ok, first_bad = min(16.0, room / 2), 0.0, None
        while True:
            if test(L):
                last_ok = L
                if L >= room - 1e-6:
                    break
                L = min(L * 1.6, room)
            else:
                first_bad = L
                break
        hi = first_bad if first_bad is not None else room
        for _ in range(9):
            if hi - last_ok < 0.25:
                break
            mid = (last_ok + hi) / 2
            if test(mid):
                last_ok = mid
            else:
                hi = mid
        return max(last_ok, MINLEN)

    def greedy_both(self, ci, a, b):
        """Nodes from fixed a to fixed b fitted from both ends toward the middle, so what is left over lies deep
        inside, then a middle piece under TUN_END evened out with its longer neighbour when both still fit:
        [(s, heading)]."""
        left, right = [(a, self.heading(ci, a))], [(b, self.heading(ci, b))]
        side = 0
        while True:
            lo, flo = left[-1]
            hi, fhi = right[-1]
            if hi - lo <= MAXLEN and self.fit_to(ci, lo, flo, hi, fhi)[0]:
                break
            if hi - lo < 2 * MINLEN + 1e-6:
                break
            if side == 0:
                s = lo + self.max_step(ci, lo, flo, hi - lo - MINLEN, +1)
                left.append((s, self.heading(ci, s)))
            else:
                s = hi - self.max_step(ci, hi, fhi, hi - lo - MINLEN, -1)
                right.append((s, self.heading(ci, s)))
            side ^= 1
        xs = [s for s, _ in left + right[::-1]]
        for i in range(len(xs) - 1):
            if xs[i + 1] - xs[i] >= TUN_END or len(xs) < 3:
                continue
            best = None
            for j in (i - 1, i + 1):     # the neighbour piece [xs[j], xs[j + 1]]
                if j < 0 or j + 1 >= len(xs):
                    continue
                lo_, hi_ = (xs[j], xs[i + 1]) if j == i - 1 else (xs[i], xs[j + 1])
                mid = (lo_ + hi_) / 2
                if self.fit_to(ci, lo_, self.heading(ci, lo_), mid, self.heading(ci, mid))[0] and \
                        self.fit_to(ci, mid, self.heading(ci, mid), hi_, self.heading(ci, hi_))[0]:
                    if best is None or hi_ - lo_ > best[2] - best[1]:
                        best = (j, lo_, hi_, mid)
            if best:
                j, lo_, hi_, mid = best
                xs[i if j == i - 1 else i + 1] = mid
        return [(s, self.heading(ci, s)) for s in xs]

    # ---- graph
    def build(self):
        """The merged graph: per chain the merge's nodes (merge_chain), assembled until the diamond check settles."""
        per_chain = [self.merge_chain(ci) for ci in range(len(self.chains))]
        # the merge doesn't see 0 cuts: dropping one, or moving a plain node off a diamond's leg, only re-cuts
        self.per_chain, self.node_moves = per_chain, []
        rounds = 2 * len(self.diamonds) + 2
        for k in range(rounds + len(self.diamonds) + 1):
            before = (sum(1 for x in self.diamonds if x.get("dropped")), len(self.node_moves))
            moves = {id(x): len(x.get("moved_nodes", ())) for x in self.diamonds}
            g = self.assemble(per_chain)
            self.judge_diamonds(g)
            if k >= rounds:   # it didn't settle: a diamond still moving nodes off its legs goes too (each round one or more)
                for x in self.diamonds:
                    if not x.get("dropped") and len(x.get("moved_nodes", ())) > moves[id(x)]:
                        print("  warning: no diamond at the grade crossing at DV %s: the diamond check didn't settle in %d "
                              "rounds" % (x["point"], rounds), flush=True)
                        self.drop_diamond(x, "the diamond check didn't settle: after %d rounds it still needed a node "
                                             "moved off a leg" % rounds)
            if (sum(1 for x in self.diamonds if x.get("dropped")), len(self.node_moves)) == before:
                return g
        return self.assemble(per_chain)

    def move_off(self, x, far, L, want):
        """Move plain node `far` (a merge node: two segments, not a fixed point) along its chain away from diamond
        x's cut, so x's leg to it is `want` m instead of L, when the segment it shortens still fits and keeps MINLEN:
        True if moved (build assembles again)."""
        if far not in self.plain_at or want <= L:
            return False
        ci, i = self.plain_at[far]
        cut = [s for c, s in ((x["chain"], x["s"]), (x["other"], x["other_s"])) if c == ci]
        ns = self.per_chain[ci]
        if len(cut) != 1 or not 0 < i < len(ns) - 1:
            return False
        s_far = ns[i][0]
        step = (want - L) * (1 if s_far > cut[0] else -1)
        s_new = s_far + step
        nb = ns[i + 1][0] if step > 0 else ns[i - 1][0]
        fixed = [s for s, _ in self.fixed_points(ci)] + [v for ab in self.forced.get(ci, ()) for v in ab]
        if any(abs(s_far - s) < 1e-6 for s in fixed) or abs(nb - s_new) < MINLEN or (nb - s_new) * step < 0:
            return False
        lo, hi = sorted((s_new, nb))
        if not self.ok(self.fit_error(ci, lo, hi), ci, lo, hi):
            return False
        ns[i] = (s_new, None)
        self.node_moves.append(dict(node=far, chain=ci, s=round(s_far, 3), to=round(s_new, 3)))
        x.setdefault("moved_nodes", []).append(dict(node=far, by=round(abs(step), 3), leg=round(want, 2)))
        self.log("  note: diamond at DV %s: plain node %s moved %.2f m along its track, a leg of %.2f m instead of %.2f" % (
            x["point"], far, abs(step), want, L))
        return True

    def judge_diamonds(self, g):
        """The game's diamond build on the merged graph g (diamond_build, nodes in Map.json's order), each diamond
        against DIA_* (their note); the ones that fail are dropped (drop_diamond), for build to assemble again. Each
        kept diamond gets x["game"]: how the game builds it."""
        N, S = g["nodes"], g["segments"]
        import priority   # the pack's priorities (gen.py): which pair is the through road over 65 degrees
        prio = priority.assign(dict(nodes=N, segments=S, turntables=g["turntables"]), priority.load())[0]
        order = {n: N[n] for n in sorted(N)}
        seq = {r["pair"][0]: r for r in diamond_build(order, S, prio, DIA_TOL - DIA_MARGIN)}
        alone = {r["pair"][0]: r for r in diamond_build(order, S, prio, DIA_TOL - DIA_MARGIN, consume=False)}
        at = collections.defaultdict(list)
        for sid, s in S.items():
            at[s["a"]].append(sid); at[s["b"]].append(sid)
        cut_of = {}
        for x in self.diamonds:
            if x.get("nodes") and not x.get("dropped"):    # a turntable re-lay may drop one and keep its nodes
                cut_of[min(x["nodes"])] = x
        legs_of = {n: set(at[n]) | set(at[N[n]["_diamond"]]) for n in cut_of}
        steel_ends = set(self.steel_nodes)
        why, rank = {}, lambda x: (-x["angle"], x["chain"], x["s"])
        uncapped = lambda lg: max(lg["meet"] + 2.0, lg["tie_start"] + DIA_SPACING / 2)    # a leg's zone, not cut to it
        for n, x in sorted(cut_of.items(), key=lambda z: rank(z[1])):
            r, a = seq.get(n), alone.get(n)
            mates = [m for m in cut_of if m != n and legs_of[m] & legs_of[n]]
            if r is None or not r["ok"]:
                text = "the game would build it as plain track: %s" % (r["why"] if r else "it isn't paired")
                earlier = [m for m in mates if m < n and seq.get(m, {}).get("ok")]
                if earlier:      # it lost a shared leg to an earlier diamond: the weaker of the two goes
                    w = max([x] + [cut_of[m] for m in earlier], key=rank)
                    why.setdefault(id(w), (w, text + "; it shares a leg with %s" % ", ".join(sorted(earlier))))
                else:
                    why.setdefault(id(x), (x, text))
                continue
            x["game"] = dict(how=r["why"], gaps=r["gaps"], legs=[dict(id=lg["sid"], length=round(lg["L"], 2), meet=round(lg["meet"], 2),
                                                                       zone=round(lg["zone"], 2), rest=round(max(0.0, lg["L"] - lg["zone"]), 2))
                                                                  for lg in r["legs"]])
            bad, moved = [], False
            band = {lg["sid"]: lg["L"] - lg["zone"] for lg in r["legs"] if abs(lg["L"] - lg["zone"] - DIA_REST) < DIA_REST_MARGIN}
            for lg in (a["legs"] if a and a.get("ok") else []):
                sid, L = lg["sid"], lg["L"]
                far = S[sid]["b"] if S[sid]["a"] in (n, N[n]["_diamond"]) else S[sid]["a"]
                zone = uncapped(lg)
                issue = None
                if L < MINLEN:
                    issue = "leg %s is %.2f m, under %.0f m" % (sid, L, MINLEN)
                elif L < lg["meet"] + DIA_CLEAR:
                    issue = "leg %s is %.2f m, its rails meeting %.2f m out" % (sid, L, lg["meet"])
                elif (len(at[far]) >= 3 or far in steel_ends) and L < zone + DIA_REST + DIA_REST_MARGIN:
                    issue = "leg %s's zone (%.2f m) reaches the %s at %s, %.2f m out" % (
                        sid, zone, "switch" if len(at[far]) >= 3 else "steel span's end", far, L)
                elif sid in band:
                    issue = "%s's rest past the zone is %.2f m, at the game's %.1f m cutoff" % (sid, band[sid], DIA_REST)
                if issue and len(at[far]) == 2 and far not in steel_ends and not N[far].get("isDiamond") \
                        and self.move_off(x, far, L, zone + 2 * DIA_CLEAR + DIA_REST):
                    moved = True       # a plain node: moved off, so the leg is clear (assembled again)
                elif issue:
                    bad.append(issue)
                for m in mates:
                    b = alone.get(m)
                    lm = [z for z in (b["legs"] if b and b.get("ok") else []) if z["sid"] == sid]
                    if lm and L < max(zone + lm[0]["meet"], uncapped(lm[0]) + lg["meet"]) + DIA_CLEAR:
                        w = max(x, cut_of[m], key=rank)
                        why.setdefault(id(w), (w, "shares the %.2f m leg %s with the diamond at %s, which can't hold one's zone "
                                                  "and the other's meeting point (%.2f + %.2f or %.2f + %.2f m)" % (
                                                      L, sid, m if w is x else n, zone, lm[0]["meet"], uncapped(lm[0]), lg["meet"])))
            if bad and not moved:
                why.setdefault(id(x), (x, "; ".join(bad)))
        for _, (x, text) in sorted(why.items(), key=lambda z: rank(z[1][0])):
            self.drop_diamond(x, text)

    def construct(self, ci, fx, forced):
        """Nodes along chain ci: fixed points fx, each interval fitted greedily, a forced (eased) interval left one
        segment."""
        pts = sorted(set([s for s in fx if not any(a + 1e-6 < s < b - 1e-6 for a, b in forced)] + [x for ab in forced for x in ab]))
        tun = [(t0, t1) for t0, t1, f in self.struct[ci] if f == FLAG_TUNNEL]
        portals = {round(x, 6) for ab in tun for x in ab}
        ns = [(pts[0], None)]
        for a, b in zip(pts, pts[1:]):
            if (a, b) in forced:
                ns.append((b, None)); continue
            if self.in_bore(ci, a, b):
                got = self.bore_fit(ci, a, b, portals) or self.fit_between(ci, a, b, tun, portals)
                self.loose = False
                try:
                    strict = self.fit_between(ci, a, b, tun, portals)
                finally:
                    self.loose = True
                # the strict fit where the loose one leaves more shell showing, or as much and saves no node
                if (self.exposure_of(ci, strict), len(strict)) <= (self.exposure_of(ci, got), len(got)):
                    got = strict
            else:
                got = self.fit_between(ci, a, b, tun, portals)
            ns += [(s, h) for s, h in got[:-1]] + [(got[-1][0], None)]
        return ns

    def exposure(self, ci, s):
        """A joint at chain ci, s: the m^2 of ground under which one of its two rock shells stands more than BORE_SHOW
        m over DV's ground. Each shell posed as terrain.py's portal_ends poses it (rockshell.pose): from the railhead
        at the node, along DV's tangent (flattened) into its segment, the one ahead along the chain and the one
        behind. Each segment's ends are assemble's: it runs against the chain where its DV track does (start_b, the
        same all along one DV track; a segment over two DV tracks is taken as its joint end's track's). A shell at end
        a pitches with the track going into its segment; one at end b keeps the pitch the track has leaving it. Its
        top rockshell.top(z, x) over the rail, z measured in plan (portal_cover solves along the pitched axis)."""
        key = (ci, round(s, 6))
        if key not in self._exposure:
            p, t = self.chains[ci].at(s)
            z = np.arange(BORE_CELL / 2, rockshell.ROCK_Z, BORE_CELL)
            x = np.arange(BORE_CELL / 2, rockshell.ROCK_X, BORE_CELL)
            x = np.concatenate([-x[::-1], x])
            Z, X = [v.ravel() for v in np.meshgrid(z, x)]
            top = rockshell.top(Z, X)
            n = 0
            for d in (1, -1):          # the segment ahead along the chain, and the one behind
                rev = not self.runs_with(ci, s, d)
                end = "a" if (d > 0) != rev else "b"
                nx, nz, sp, cp = rockshell.pose(-t if rev else t, end)
                f, r = np.array([nx, nz]), np.array([nz, -nx])
                q = p[[0, 2]] + np.outer(Z, f) + np.outer(X, r)
                n += int(np.sum(p[1] + Z * (sp / cp) + top - self.ground.at(q[:, 0], q[:, 1]) > BORE_SHOW))
            self._exposure[key] = n * BORE_CELL ** 2
        return self._exposure[key]

    def exposure_of(self, ci, got):
        """The exposure of a fit's joints: got as fit_between returns it, its last node fixed."""
        return sum(self.exposure(ci, s) for s, _ in got[:-1])

    def greedy_back(self, ci, a, b):
        """The inner nodes of a fit from fixed b back to fixed a, each segment as long as it can be and still fit
        (greedy's, the other way): their s, from a; None where it runs into a."""
        xs, cur = [], b
        while not (cur - a <= MAXLEN and self.fit_to(ci, a, self.heading(ci, a), cur, self.heading(ci, cur))[0]):
            if cur - a < 2 * MINLEN + 1e-6:
                return None
            cur -= self.max_step(ci, cur, self.heading(ci, cur), cur - a - MINLEN, -1)
            xs.append(cur)
        return xs[::-1]

    def bore_fit(self, ci, a, b, portals):
        """construct's nodes after fixed a up to fixed b, both in a bore, at TUN_*: [(s, heading)], or None where it
        finds none. As many nodes as greedy lays, each between where greedy and greedy_back put it (as far on as
        either can), up to BORE_CANDS places tried for each; an end piece at a portal TUN_END or longer. Of those,
        the one whose joints have the least exposure, then the nearest greedy's."""
        key = (ci, round(a, 6), round(b, 6))
        if key in self._bore_fits:
            return self._bore_fits[key]
        fwd = [s for s, _ in self.greedy(ci, a, b)[0][1:-1]]
        back = self.greedy_back(ci, a, b)
        got = None
        if back is not None and len(back) == len(fwd):
            lo_end = a + (TUN_END if round(a, 6) in portals else MINLEN)
            hi_end = b - (TUN_END if round(b, 6) in portals else MINLEN)
            fits = lambda x, y: MINLEN <= y - x <= MAXLEN and self.ok(self.fit_error(ci, x, y), ci, x, y)
            # dynamic programming, one layer a node: (exposure so far, distance from greedy's so far, s, back link)
            layer = [(0.0, 0.0, a, None)]
            for g, h in zip(fwd, back):
                lo, hi = max(min(g, h), lo_end), min(max(g, h), hi_end)
                if lo > hi + 1e-6:
                    layer = []
                    break
                cands = np.linspace(lo, hi, BORE_CANDS) if hi - lo > 1e-6 else [lo]
                cands = sorted(set(float(v) for v in cands) | ({g} if lo <= g <= hi else set()))
                order = sorted(layer)
                nxt = []
                for s in cands:
                    for prev in order:
                        if fits(prev[2], s):
                            nxt.append((prev[0] + self.exposure(ci, s), prev[1] + abs(s - g), s, prev))
                            break
                layer = nxt
                if not layer:
                    break
            ends = sorted(n for n in layer if fits(n[2], b))
            if ends:
                xs, n = [], ends[0]
                while n[3] is not None:
                    xs.append(n[2]); n = n[3]
                got = [(s, self.heading(ci, s)) for s in xs[::-1]] + [(b, self.heading(ci, b))]
        self._bore_fits[key] = got
        return got

    def fit_between(self, ci, a, b, tun, portals):
        """construct's nodes after fixed a up to fixed b: greedy, or from both ends (greedy_both) where that leaves a
        tunnel end piece under TUN_END."""
        got = self.greedy(ci, a, b)[0][1:]
        xs = [a] + [s for s, _ in got]
        if len(xs) > 2 and any(t0 - 1e-6 <= a and b <= t1 + 1e-6 for t0, t1 in tun) and (
                (round(b, 6) in portals and xs[-1] - xs[-2] < TUN_END) or (round(a, 6) in portals and xs[1] - xs[0] < TUN_END)):
            got = self.greedy_both(ci, a, b)[1:]
        return got

    def degrees_of(self, ci, s0, h0, s1, h1):
        f0 = h0 if h0 is not None else self.heading(ci, s0)
        f1 = h1 if h1 is not None else self.heading(ci, s1)
        return geom.game_degrees(self.fit_error(ci, s0, s1, f0, f1)[2])[0]

    def dv_kmh(self, ci, s0, s1):
        """DV's limit (km/h) along chain ci from s0 to s1, the lowest; None where no post governs. A limit point
        (fixed_points) sits on the first sample of the new limit, so a segment ending on one leaves out that sample:
        it belongs to the segment after."""
        c = self.chains[ci]
        i0, i1 = c.index(s0), c.index(s1)
        lim = self.limit[ci][i0:i1 + 1]
        if i1 > i0 and abs(np.diff(limit_mph(lim[-2:]))[0]) >= 5:
            lim = lim[:-1]
        lim = lim[lim > 0]
        return int(lim.min()) if len(lim) else None

    # ---- the limit easing (EASE_*)
    def _ease_maps(self):
        """Grids for ease_limits, built once: every chain's line every 1 m (8 m cells) for clearances, and the points
        that stand for a structure (bridge, steel span and tunnel samples, switches, grade crossings, turntables;
        EASE_PLAIN m cells)."""
        if getattr(self, "_ease_grid", None) is not None:
            return
        line = collections.defaultdict(list)
        for ci, c in enumerate(self.chains):
            for i in range(0, len(c.s), 4):
                line[(int(c.p[i, 0] // 8), int(c.p[i, 2] // 8))].append((c.p[i, 0], c.p[i, 1], c.p[i, 2], ci))
        self._ease_grid = {k: np.array(v) for k, v in line.items()}
        pts = []
        for ci, c in enumerate(self.chains):
            for a, b, f in self.struct[ci]:
                for s in np.arange(a, b + 1e-6, 2.0):
                    pts.append(c.at(float(s))[0])
        pts += [np.array(self.dv.node_pos[n]) for n in self.dv.switch_at]
        pts += [self.chains[x["chain"]].at(x["s"])[0] for x in self.diamonds]
        pts += [np.array(t["centre"], float) for t in self.dv.turntables]
        sg = collections.defaultdict(list)
        for p in pts:
            sg[(int(p[0] // EASE_PLAIN), int(p[2] // EASE_PLAIN))].append((p[0], p[2]))
        self._ease_struct = {k: np.array(v) for k, v in sg.items()}

    def _near_structure(self, q):
        """Whether any structure point (_ease_maps) stands within EASE_PLAIN m of a curve point q, on the plan."""
        for x, _, z in q[::2]:
            kx, kz = int(x // EASE_PLAIN), int(z // EASE_PLAIN)
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    a = self._ease_struct.get((kx + dx, kz + dz))
                    if a is not None and np.min(np.hypot(a[:, 0] - x, a[:, 1] - z)) < EASE_PLAIN:
                        return True
        return False

    def _clearance(self, ci, pts):
        """For each point, the plan distance to the nearest line of another chain within EASE_KEEP_DY in height
        (inf past 16 m)."""
        out = np.full(len(pts), np.inf)
        for j, (x, y, z) in enumerate(pts):
            kx, kz = int(x // 8), int(z // 8)
            for dx in (-2, -1, 0, 1, 2):
                for dz in (-2, -1, 0, 1, 2):
                    a = self._ease_grid.get((kx + dx, kz + dz))
                    if a is None:
                        continue
                    m = (a[:, 3] != ci) & (np.abs(a[:, 1] - y) < EASE_KEEP_DY)
                    if m.any():
                        out[j] = min(out[j], float(np.min(np.hypot(a[m, 0] - x, a[m, 2] - z))))
        return out

    def _ease_zones(self, ci, fixed, forced):
        """Chain ci's bounds (points an eased interval may end on, not cross) and closed zones (intervals it may
        not touch inside) for ease_limits."""
        c, dv = self.chains[ci], self.dv
        bounds = {s for s, k in fixed} | {x for ab in forced for x in ab} | {0.0, c.length}
        zones = [(a, b) for a, b, f in self.struct[ci]] + [tuple(ab) for ab in forced]
        for x in self.diamonds:
            for cj, s in ((x["chain"], x["s"]), (x["other"], x["other_s"])):
                if cj == ci:
                    zones.append((s - EASE_ZONE, s + EASE_ZONE))
        for s in self.cuts[ci]:
            zones.append((s - EASE_ZONE, s + EASE_ZONE))
        for bits, (tid, d), _ in FLAG_DROP.values():
            for b0, b1, k, fwd in c.bounds:
                if dv.tracks[k]["id"] == tid:
                    s = (b0 + d) if fwd else (b1 - d)
                    zones.append((s - 100.0, s + 100.0))
        for b0, b1, k, fwd in c.bounds:
            t = dv.tracks[k]
            if t["name"].startswith("[Y]") or t["id"] in EASE_SKIP_TRACKS:
                zones.append((b0, b1))
        return sorted(bounds), zones

    @staticmethod
    def _ease_faster(now_at, A, B, mph):
        """Whether one segment posted at mph from A to B takes a train over it faster than the segments there now
        ((s0, s1, posted or None)), so an easing that lowers a neighbour's stretch pays for it."""
        t_old = 0.0
        for s0, s1, v in now_at:
            d = min(s1, B) - max(s0, A)
            if d > 0:
                if not v:
                    return False      # a stretch with no DV limit: leave it alone
                t_old += d / v
        return (B - A) / mph < t_old - 1e-9

    def ease_limits(self, ci, ns, fixed, forced):
        """New eased intervals for chain ci's merged nodes ns (EASE_*): for each running segment the curve cap holds
        under DV's limit, worst first, the shortest lengthening that reaches DV's limit, else the one that gets
        nearest it within the rules. Returns [(A, B)] and appends a record of each to self.eased_limits."""
        c = self.chains[ci]
        sw0, sw1 = c.nodes[0] in self.dv.switch_at, c.nodes[1] in self.dv.switch_at
        cands, now_at = [], []
        for i in range(len(ns) - 1):
            lo, hi = ns[i][0], ns[i + 1][0]
            if (i == 0 and sw0) or (i == len(ns) - 2 and sw1):
                continue                              # a switch leg: out of scope
            kmh = self.dv_kmh(ci, lo, hi)
            if not kmh:
                now_at.append((lo, hi, None))
                continue
            deg = self.degrees_of(ci, lo, ns[i][1], hi, ns[i + 1][1])
            old = posted_mph(deg, kmh)
            now_at.append((lo, hi, old))
            want = limits.kmh_to_mph5(kmh)
            if old < want:
                cands.append((want - old, lo, hi, old, want, deg))
        if not cands:
            return []
        self._ease_maps()
        bounds, zones = self._ease_zones(ci, fixed, forced)
        new = []
        for gap, lo, hi, old, want, deg0 in sorted(cands, key=lambda z: (-z[0], z[1])):
            if (ci, round(lo, 3), round(hi, 3)) in self._ease_tried:
                continue
            self._ease_tried.add((ci, round(lo, 3), round(hi, 3)))
            inside = [(a, b) for a, b in zones + new if a < hi - 1e-6 and b > lo + 1e-6]
            if inside:
                if not any(a <= lo + 1e-6 and b >= hi - 1e-6 for a, b in new):   # not one this pass eased
                    self.eased_limits.append(dict(track=self.dv.tracks[self.locate(ci, lo, +1)[0]]["id"], chain=ci,
                                                  s0=round(lo, 2), s1=round(hi, 2), dv_mph=want, old_mph=old, new_mph=old,
                                                  old_degrees=deg0, held_by=["zone"], zone=[round(inside[0][0], 1), round(inside[0][1], 1)]))
                continue
            lo_b = max([b for b in bounds if b <= lo + 1e-6] + [b for a, b in zones + new if b <= lo + 1e-6] + [0.0])
            hi_b = min([b for b in bounds if b >= hi - 1e-6] + [a for a, b in zones + new if a >= hi - 1e-6] + [c.length])
            best, seen, far, held = None, set(), 0, collections.Counter()
            span = (lo - lo_b) + (hi_b - hi)
            for E in np.arange(0.0, 2 * EASE_REACH + 1e-6, EASE_STEP):
                lat_min = math.inf
                for frac in (0.5, 0.25, 0.75, 0.0, 1.0):
                    A = max(lo_b, lo - frac * E)
                    B = min(hi_b, hi + E - (lo - A))
                    A = max(lo_b, lo - (E - (B - hi)))
                    A = lo_b if A - lo_b < MINLEN else A
                    B = hi_b if hi_b - B < MINLEN else B
                    if (round(A, 3), round(B, 3)) in seen or B - A > MAXLEN:
                        continue
                    seen.add((round(A, 3), round(B, 3)))
                    P = geom.rr_curve(c.at(A)[0], self.heading(ci, A), c.at(B)[0], self.heading(ci, B))
                    lat, dq, q, p = self._project(ci, A, B, P)
                    lat_max, h = float(lat.max()), float(np.abs(dq[:, 1]).max())
                    lat_min = min(lat_min, lat_max)
                    deg = geom.game_degrees(P)[0]
                    kmh = self.dv_kmh(ci, A, B)
                    got = posted_mph(deg, kmh)
                    if got <= (best["mph"] if best else old):
                        continue
                    if not self._ease_faster(now_at, A, B, got):
                        held["neighbours"] += 1; continue
                    if h > EASE_H:
                        held["height"] += 1; continue
                    if lat_max > EASE_OFF_PLAIN:
                        held["offset"] += 1; continue
                    plain = not self._near_structure(q)
                    if lat_max > (EASE_OFF_PLAIN if plain else EASE_OFF):
                        held["offset"] += 1; continue
                    keep = np.minimum(self._clearance(ci, p), EASE_KEEP)
                    w = max(1, int(round(EASE_FOUL * (len(q) - 1) / max(B - A, 1e-6))))
                    keep = np.array([keep[max(0, j - w):j + w + 1].min() for j in range(len(keep))]) - EASE_SLACK
                    now = self._clearance(ci, q)
                    if np.any(now < keep):
                        held["clearance"] += 1; continue
                    best = dict(A=float(A), B=float(B), mph=got, deg=deg, off=lat_max, h=h, plain=plain,
                                clear=float(now.min()))
                    if got >= want:
                        break
                if best and best["mph"] >= want:
                    break
                far = far + 1 if lat_min > EASE_OFF_PLAIN else 0
                if far >= 3 or E >= span - 1e-6:
                    break
            rec = dict(track=self.dv.tracks[self.locate(ci, lo, +1)[0]]["id"], chain=ci, s0=round(lo, 2), s1=round(hi, 2),
                       dv_mph=want, old_mph=old, old_degrees=deg0, room=[round(lo - lo_b, 1), round(hi_b - hi, 1)])
            if best is not None:
                rec.update(eased=[round(best["A"], 2), round(best["B"], 2)], degrees=best["deg"],
                           off_dv=round(best["off"], 3), off_dv_height=round(best["h"], 3), plain=best["plain"],
                           nearest_track=round(best["clear"], 2) if best["clear"] < 1e8 else None)
                new.append((best["A"], best["B"]))
            rec["new_mph"] = best["mph"] if best else old
            if rec["new_mph"] < want:
                why = [k for k, _ in held.most_common()]
                if E >= span - 1e-6 and far < 3:
                    why.append("bounds")
                rec["held_by"] = why or ["bounds"]
            self.eased_limits.append(rec)
        return new

    def merge_chain(self, ci, limit=38):
        """The merge on one chain, then the curvature cap's easing: a run of segments the game reads over `limit`
        degrees becomes one segment from a node before it to a node after it, both on DV's line and tangent, the
        two moved apart until the game reads it at `limit` or less: a wider curve inside DV's, cutting its corner.
        Chain ends (switches, dead ends) and frog clearances bound it; up to six rounds."""
        c = self.chains[ci]
        fixed = self.fixed_points(ci)
        fx = [s for s, _ in fixed]
        hard = sorted(s for s, k in fixed if k in ("end", "frog"))
        forced = []
        for _ in range(6):
            ns = self.construct(ci, fx, forced)
            bad = [i for i in range(len(ns) - 1) if self.degrees_of(ci, ns[i][0], ns[i][1], ns[i + 1][0], ns[i + 1][1]) > limit]
            if not bad:
                break
            runs_ = []
            for i in bad:
                if runs_ and runs_[-1][1] == i - 1:
                    runs_[-1][1] = i
                else:
                    runs_.append([i, i])
            grew = False
            for i, j in runs_:
                lo, hi = ns[i][0], ns[j + 1][0]
                lo_b = max([h for h in hard if h <= lo + 1e-6], default=0.0)
                hi_b = min([h for h in hard if h >= hi - 1e-6], default=c.length)
                found = None
                for E in np.arange(2.0, 241.0, 2.0):
                    A = max(lo_b, lo - E / 2)
                    B = min(hi_b, hi + E - (lo - A))
                    A = max(lo_b, lo - (E - (B - hi)))
                    if self.degrees_of(ci, A, None, B, None) <= limit:
                        found = (float(A), float(B)); break
                    if A <= lo_b + 1e-6 and B >= hi_b - 1e-6:
                        break
                if found is None:
                    continue
                forced = [f for f in forced if f[1] <= found[0] + 1e-6 or f[0] >= found[1] - 1e-6] + [found]
                grew = True
            if not grew:
                break
        capped = list(forced)       # the 38 degree cap's eased intervals
        for _ in range(3):          # the limit easing; its new intervals' neighbours refitted, then checked again
            more = self.ease_limits(ci, ns, fixed, forced)
            if not more:
                break
            forced = forced + more
            ns = self.construct(ci, fx, forced)
        for A, B in capped:
            lat, h, P = self.fit_error(ci, A, B)
            self.eased.append(dict(track=self.dv.tracks[self.locate(ci, A, +1)[0]]["id"], chain=ci, s0=round(A, 2), s1=round(B, 2), length=round(B - A, 1), off_dv=round(lat, 3),
                                   off_dv_height=round(h, 3), degrees=geom.game_degrees(P)[0]))
        self.forced[ci] = forced
        xs = [s for s, _ in ns]
        open_cut = self.open_cuts(ci)   # no portals there, so a short end piece is no surprise
        for t0, t1, f in self.struct[ci]:
            for e in (t0, t1) if f == FLAG_TUNNEL else ():
                i = int(np.argmin([abs(s - e) for s in xs]))
                j = i + 1 if e == t0 else i - 1
                if abs(xs[i] - e) < 1e-6 and 0 <= j < len(xs) and abs(xs[j] - xs[i]) < TUN_END - 1e-6:
                    lo, hi = sorted((xs[i], xs[j]))
                    text = "  warning: a %.1f m tunnel end piece (under TUN_END, %.0f m) at DV %s, chain %d at %.1f m" % (
                        abs(xs[j] - xs[i]), TUN_END, self.dv.tracks[self.locate(ci, e, 0)[0]]["id"], ci, e)
                    if any(lo - 1e-6 <= x <= hi + 1e-6 for x in open_cut):
                        self.log(text)          # the piece FLAG_DROP makes an open cut: in convert-report.json
                    else:
                        print(text, flush=True)
        return ns

    def runs_with(self, ci, s, inward):
        """Whether the DV track at chain ci, s (looking inward, as locate) runs the chain's way."""
        c = self.chains[ci]
        x = min(max(s + 1e-4 * inward, 0.0), c.length)
        for s0, s1, _, fwd in c.bounds:
            if s0 - 1e-9 <= x <= s1 + 1e-9:
                return fwd
        raise ValueError((ci, s))

    def locate(self, ci, s, inward):
        """(track key, distance from the track's in end, span index) of the DV point at chain ci, s, looking inward
        (+1 toward larger s) so a point on a boundary belongs to the piece it opens."""
        c = self.chains[ci]
        eps = 1e-4 * inward
        x = min(max(s + eps, 0.0), c.length)
        for s0, s1, k, fwd in c.bounds:
            if s0 - 1e-9 <= x <= s1 + 1e-9:
                t = self.dv.tracks[k]
                d = (x - s0) if fwd else (s1 - x)
                d = min(max(d, 0.0), t["length"])
                cum = np.cumsum(t["span_len"])
                span = int(min(len(cum) - 1, np.searchsorted(cum, d, side="right")))
                return k, d, span
        raise ValueError((ci, s))

    def assemble(self, per_chain):
        dv = self.dv
        nodes = {}       # key -> dict
        node_key_dv = {}

        def dv_node_id(n):
            if n in dv.switch_at:
                return "N" + dv.switch_at[n]["id"]
            return "N" + min(dv.tracks[k]["id"] + (".in" if e == 0 else ".out") for k, e in dv.node_ends[n])
        for n in range(len(dv.node_pos)):
            node_key_dv[n] = ("dv", n)
            nodes[("dv", n)] = dict(id=dv_node_id(n), pos=np.array(dv.node_pos[n]), fwd=self.node_head[n],
                                    switch=n in dv.switch_at, dv_node=n, kink=self.node_kink[n])
        segs = []
        interior = collections.defaultdict(list)   # (track id, span) -> [(d, key)]
        plain = {}
        for ci, ns in enumerate(per_chain):
            c = self.chains[ci]
            keys = []
            for i, (s, head) in enumerate(ns):
                if i == 0:
                    keys.append(node_key_dv[c.nodes[0]]); continue
                if i == len(ns) - 1:
                    keys.append(node_key_dv[c.nodes[1]]); continue
                k, d, span = self.locate(ci, s, 0)
                key = ("c", ci, round(s, 4))
                p, t = c.at(s)
                if head is None:
                    head = self.heading(ci, s)
                nodes[key] = dict(pos=p, fwd=head, switch=False, track=k, d=d, span=span)
                interior[(dv.tracks[k]["id"], span)].append((d, key))
                plain[key] = (ci, i)
                keys.append(key)
            for i in range(len(ns) - 1):
                segs.append(dict(chain=ci, s0=ns[i][0], s1=ns[i + 1][0], ka=keys[i], kb=keys[i + 1]))
        for (tid, span), lst in interior.items():
            for j, (d, key) in enumerate(sorted(lst)):
                nodes[key]["id"] = "N%s.%d.%d" % (tid, span, j)
        self.plain_at = {nodes[key]["id"]: v for key, v in plain.items()}   # merge node id -> (chain, index)
        # segment ids from the DV track and span at its canonical start
        for sg in segs:
            a = self.locate(sg["chain"], sg["s0"], +1)
            b = self.locate(sg["chain"], sg["s1"], -1)
            ta, tb = dv.tracks[a[0]]["id"], dv.tracks[b[0]]["id"]
            start_b = (tb, b[1]) < (ta, a[1]) if ta != tb else b[1] < a[1]
            st = b if start_b else a
            sg["reverse"] = start_b
            sg["base"] = "S%s.%d" % (dv.tracks[st[0]]["id"], st[2])
            sg["start_d"] = st[1]
        groups = collections.defaultdict(list)
        for sg in segs:
            groups[sg["base"]].append(sg)
        for base, lst in groups.items():
            if len(lst) == 1:
                lst[0]["id"] = base
            else:
                for j, sg in enumerate(sorted(lst, key=lambda z: z["start_d"]), 1):
                    sg["id"] = "%s.%d" % (base, j)
        self.diamond_of = {}
        for x in self.crossings:    # what an earlier assemble (build's diamond check) wrote on the crossings
            for k in ("segment", "pieces", "beside", "unsplit"):
                x.pop(k, None)
        for x in self.diamonds:
            for k in ("nodes", "moved", "game"):
                x.pop(k, None)
        segs = self.split_at_cuts(segs, nodes)
        self.pair_diamonds(nodes)
        g = self.finish(nodes, segs)
        g["dv_node_id"] = {n: nodes[("dv", n)]["id"] for n in range(len(dv.node_pos))}
        self.relay_turntables(g)
        return g

    def split_at_cuts(self, segs, nodes):
        """The crossings' cuts (_structures) in the merged segments: each segment a cut falls inside is split there,
        a node on DV's line and tangent at each cut. The piece at the segment's canonical start (its a end) keeps its
        id, the next ones are <id>~1, <id>~2, and the new nodes N<id without the S>~1, ~2 in the same order, so no
        other segment or node is renamed. A piece that no longer keeps within tolerance of DV's curve (a part of a
        fit needn't fit) is fitted again on its own, as the merge fits (greedy), its extra nodes named the same way.
        A cut within MINLEN of the segment's end on the steel piece's outer side moves out to that node instead (the
        steel piece a little longer). A segment the curvature cap eased isn't cut (the crossing is then reported
        unsplit). Each piece keeps whole: (the segment's id, s0, s1)."""
        out = []
        self.steel_nodes = []      # the nodes at a steel span's ends
        for sg in segs:
            ci, s0, s1 = sg["chain"], sg["s0"], sg["s1"]
            cuts = self.cuts[ci]
            xs = [x for x in sorted(cuts) if s0 + 1e-6 < x < s1 - 1e-6
                  and not (cuts[x] > 0 and x - s0 < MINLEN) and not (cuts[x] < 0 and s1 - x < MINLEN)]
            if not xs:
                out.append(sg); continue
            if any(abs(A - s0) < 1e-6 and abs(B - s1) < 1e-6 for A, B in self.forced.get(ci, ())):
                for x in self.crossings:
                    if x["chain"] == ci and s0 <= x["s"] <= s1:
                        x["unsplit"] = "eased curve"
                out.append(sg); continue
            c = self.chains[ci]
            ends = {s0: nodes[sg["ka"]]["fwd"], s1: nodes[sg["kb"]]["fwd"]}
            head = lambda s: (ends[s] if ends[s] @ c.at(s)[1] >= 0 else -ends[s]) if s in ends else self.heading(ci, s)
            bounds = [s0] + xs + [s1]
            for lo, hi in zip(bounds[:-1], bounds[1:]):
                if not self.ok(self.fit_error(ci, lo, hi, head(lo), head(hi)), ci, lo, hi):
                    xs += [s for s, _ in self.greedy(ci, lo, hi)[0][1:-1]]
            xs.sort()
            order = xs[::-1] if sg["reverse"] else xs     # from the canonical start
            key_at = {}
            for k, x in enumerate(order, 1):
                tk, d, span = self.locate(ci, x, 0)
                key = ("cut", ci, round(x, 4))
                nodes[key] = dict(id="N%s~%d" % (sg["id"][1:], k), pos=c.at(x)[0], fwd=self.heading(ci, x),
                                  switch=False, track=tk, d=d, span=span)
                if cuts.get(x):
                    self.steel_nodes.append(nodes[key]["id"])
                key_at[x] = key
            bounds, keys = [s0] + xs + [s1], [sg["ka"]] + [key_at[x] for x in xs] + [sg["kb"]]
            pieces = [dict(sg, s0=bounds[i], s1=bounds[i + 1], ka=keys[i], kb=keys[i + 1], whole=(sg["id"], s0, s1))
                      for i in range(len(xs) + 1)]
            if sg["reverse"]:
                pieces = pieces[::-1]
            for k, pc in enumerate(pieces):
                pc["id"] = sg["id"] if k == 0 else "%s~%d" % (sg["id"], k)
            out += pieces
        return out

    def pair_diamonds(self, nodes):
        """Each grade crossing's two cut nodes (split_at_cuts) become a diamond: both moved to their mean position (the
        game pairs isDiamond nodes under 0.1 m apart; DV's two tracks differ by up to 0.11 m in height there), each
        keeping its own track's heading. A crossing either track wasn't cut at (an eased curve) gets no diamond and
        is reported (x["dropped"]); build then assembles again without its cuts. judge_diamonds checks the rest."""
        for x in self.diamonds:
            if x.get("dropped"):
                continue
            ka, kb = ("cut", x["chain"], round(x["s"], 4)), ("cut", x["other"], round(x["other_s"], 4))
            if ka not in nodes or kb not in nodes:
                self.drop_diamond(x, "not cut on %s" % " and ".join(t for t, k in (("its chain", ka), ("the other", kb)) if k not in nodes))
                continue
            A, B = nodes[ka], nodes[kb]
            m = (A["pos"] + B["pos"]) / 2
            x["moved"] = [round(float(np.linalg.norm(A["pos"] - m)), 4), round(float(np.linalg.norm(B["pos"] - m)), 4)]
            A["pos"], B["pos"] = m, m.copy()
            x["nodes"] = [A["id"], B["id"]]
            self.diamond_of[A["id"]], self.diamond_of[B["id"]] = B["id"], A["id"]

    def dv_pieces(self, ci, s0, s1, reverse=False):
        """A segment's _dv, chain ci from s0 to s1: [DV track id, m from the track's in end at the piece's a side,
        the same at its b side, m of the piece's start from the segment's a end (DV metres)], from a to b; reverse:
        the segment's a end is at s1."""
        c, dv = self.chains[ci], self.dv
        pieces = []
        for b0, b1, k, fwd in c.bounds:
            x0, x1 = max(b0, s0), min(b1, s1)
            if x1 - x0 > 1e-6:
                d0 = (x0 - b0) if fwd else (b1 - x0)
                d1 = (x1 - b0) if fwd else (b1 - x1)
                pieces.append([dv.tracks[k]["id"], round(d0, 4), round(d1, 4), round(x0 - s0, 4)])
        if reverse:
            pieces = [[p[0], p[2], p[1], round((s1 - s0) - (p[3] + abs(p[2] - p[1])), 4)] for p in pieces[::-1]]
        return pieces

    def finish(self, nodes, segs):
        dv = self.dv
        out_nodes, out_segs = {}, {}
        ids = collections.Counter(n["id"] for n in nodes.values())
        assert max(ids.values()) == 1, [i for i, v in ids.items() if v > 1][:5]
        sw_nodes = {n["id"] for n in nodes.values() if n["switch"]}
        jtracks = {dv.tracks[o["track"]]["id"] for j in dv.junctions.values() for o in j["out"]}
        dropped, astray, bit_set = set(), {}, set()
        moved = {("cut", x["chain"], round(x["s"], 4)) for x in self.diamonds if x.get("nodes")} | \
                {("cut", x["other"], round(x["other_s"], 4)) for x in self.diamonds if x.get("nodes")}
        fit_lat, fit_h, bore = [], [], []   # bore: (segment id, liner_drift) of each segment fitted at TUN_*, else None
        self.seg_span = {sg["id"]: (sg["chain"], sg["s0"], sg["s1"]) for sg in segs}   # for move.py
        self.seg_reverse = {sg["id"]: sg["reverse"] for sg in segs}     # True: the segment's a end is at its s1
        used = {k for sg in segs for k in (sg["ka"], sg["kb"])}
        for key, n in nodes.items():
            if key not in used:
                continue
            pitch, yaw, roll = geom.rotation_of(n["fwd"])
            out_nodes[n["id"]] = dict(position=[round(float(v), 4) for v in n["pos"]],
                                      rotation=[round(pitch, 4), round(yaw, 4), 0.0])
            if n["id"] in self.diamond_of:   # Map.json's isDiamond; _diamond: the pair's other node
                out_nodes[n["id"]].update(isDiamond=True, _diamond=self.diamond_of[n["id"]])
        for sg in segs:
            ci, s0, s1 = sg["chain"], sg["s0"], sg["s1"]
            c = self.chains[ci]
            na, nb = nodes[sg["ka"]], nodes[sg["kb"]]
            fa = na["fwd"] if na["fwd"] @ c.at(s0)[1] >= 0 else -na["fwd"]
            fb = nb["fwd"] if nb["fwd"] @ c.at(s1)[1] >= 0 else -nb["fwd"]
            lat, h, P = self.fit_error(ci, s0, s1, fa, fb)
            fit_lat.append(lat); fit_h.append(h)
            bore.append((sg["id"], liner_drift(P)) if self.in_bore(ci, s0, s1) else None)
            if sg["ka"] in moved or sg["kb"] in moved:
                # a diamond leg: its node moved to the pair's mean (pair_diamonds), so the curve the game lays, and
                # its length, curvature and the speed from it, are from the nodes. _fit stays DV's fit, which the
                # move (under GRADE_DY / 2, up or down) adds to in height only.
                P = geom.rr_curve(na["pos"], fa, nb["pos"], fb)
            deg, fifths = geom.game_degrees(P)
            L = geom.length(P)
            pieces = self.dv_pieces(ci, s0, s1, sg["reverse"])    # DV coverage
            yard_len = sum(abs(p[2] - p[1]) for p in pieces if dv.by_id[p[0]]["name"].startswith("[Y]"))
            yard = yard_len > (s1 - s0) / 2
            i0, i1 = c.index(s0), c.index(s1)
            dv_kmh = self.dv_kmh(ci, s0, s1)
            cap = geom.curve_mph(deg)
            # posted with the margin (geom.posting_degrees); ease_limits picks its curves without it, so the merge's
            # nodes and ids stay as they were, and move.py raises what the margin takes off where it can
            posted = posted_mph(geom.posting_degrees(P), dv_kmh)
            flag = self.flag_at(ci, (s0 + s1) / 2)
            if all(p[0] in jtracks for p in pieces) and not flag & FLAG_STEEL and flag & FLAG_BRIDGE:
                flag &= ~FLAG_BRIDGE                # a switch leg is never a wood bridge (FLAG_DROP's note)
                over = c.p[i0:i1 + 1, 1] - self.ground.at(c.p[i0:i1 + 1, 0], c.p[i0:i1 + 1, 2])
                self.say("  note: %s, on junction track %s, is no bridge: its rail %.1f to %.1f m over the coarse "
                         "ground" % (sg["id"], ", ".join(sorted({p[0] for p in pieces})), float(over.min()), float(over.max())),
                         expected=True)
            whole = sg.get("whole", (sg["id"], s0, s1))    # the segment before a crossing's cuts
            if whole[0] in FLAG_DROP:
                bits, (tid, d), _ = FLAG_DROP[whole[0]]
                at_s = [(b0 + d) if fwd else (b1 - d) for b0, b1, k, fwd in c.bounds if dv.tracks[k]["id"] == tid]
                if not any(whole[1] - 1e-6 <= x <= whole[2] + 1e-6 for x in at_s):
                    astray[whole[0]] = "it no longer covers %s at %.1f m: not applied" % (tid, d)
                else:
                    dropped.add(whole[0])
                    if flag & bits:
                        flag &= ~bits
                        bit_set.add(whole[0])
            flags = flag | (FLAG_YARD if yard else 0)
            a_id, b_id = na["id"], nb["id"]
            if sg["reverse"]:
                a_id, b_id = b_id, a_id
            klass = "switch leg" if (a_id in sw_nodes or b_id in sw_nodes) else ("yard" if yard else "running")
            seg = dict(a=a_id, b=b_id)
            if posted:
                seg["speedLimit"] = posted
            if flags:
                seg["flags"] = flags
            seg.update(_length=round(L, 3), _dv_length=round(s1 - s0, 3), _degrees=deg, _fifths=fifths,
                       _curve_mph=round(cap, 1), _dv_kmh=dv_kmh, _class=klass,
                       _fit=[round(lat, 4), round(h, 4)], _dv=pieces)
            out_segs[sg["id"]] = seg
            for x in self.crossings:
                if x["chain"] == ci and s0 <= x["s"] <= s1:
                    x["segment"] = sg["id"]
                # pieces: the segments over the gap (the steel span); beside: the bridge pieces that meet it
                if x["chain"] == ci and "gap" in x and s1 > x["gap"][0] - 1e-6 and s0 < x["gap"][1] + 1e-6:
                    inside = s1 > x["gap"][0] + 1e-6 and s0 < x["gap"][1] - 1e-6
                    x.setdefault("pieces" if inside else "beside", []).append(
                        dict(id=sg["id"], length=seg["_length"], flags=flags, fit=seg["_fit"], degrees=deg, speedLimit=posted))
        for wid in sorted(dropped - bit_set - set(astray)):
            astray[wid] = "flag %d isn't set on it: nothing to drop" % FLAG_DROP[wid][0]
        self.flag_drops = dict(applied=sorted(bit_set - set(astray)), not_applied=dict(sorted(astray.items())),
                               missing=sorted(set(FLAG_DROP) - dropped - set(astray)))
        for sid, why in self.flag_drops["not_applied"].items():
            self.say("  warning: convert.py FLAG_DROP's %s: %s" % (sid, why))
        for sid in self.flag_drops["missing"]:   # DV's track changed: the override no longer has its segment
            self.say("  warning: convert.py FLAG_DROP names %s, which the graph no longer has" % sid)
        return dict(nodes=out_nodes, segments=out_segs, fit_lat=fit_lat, fit_h=fit_h, bore=bore,
                    fit_ids=[sg["id"] for sg in segs])

    # ---- turntables: rim ends re-laid to Railroader's 15 m pit, at its stops
    def relay_turntables(self, g):
        """Each rim track's end moves to its stop on a 15 m pit; plain nodes it passes (within 15 m + TT_MIN_STUB of
        the centre, so no stub is shorter than the fit asks) are dropped and the stub's first segment refitted from the new rim node to the first node kept."""
        meas = {m["key"]: m for m in turntables.measure(self.dv)}
        N, S = g["nodes"], g["segments"]
        at = collections.defaultdict(list)
        for sid, sg in S.items():
            at[sg["a"]].append(sid); at[sg["b"]].append(sid)
        g["turntables"] = {}
        self.tt_fit = {}
        for row in self.tt:
            m = meas[row["key"]]
            c = np.array(row["centre"], float)
            n, rot = row["subdivisions"], row["rotation"]
            y = float(np.mean([z["y"] for z in m["rims"]])) if m["rims"] else float(c[1])
            tid = "TT.%d_%d" % (round(c[0]), round(c[2]))
            ids = ["%s.%02d" % (tid, i) for i in range(n)]
            rims = {}
            for z, rr in zip(m["rims"], row["relaid"]):
                rim = g["dv_node_id"][z["node"]]
                ids[rr["stop"]] = rim
                yaw = (rot + rr["stop"] * 360.0 / n) % 360.0
                p = c + turntables.RR_RADIUS * np.array([math.sin(math.radians(yaw)), 0.0, math.cos(math.radians(yaw))])
                p[1] = y
                # walk out from the rim, dropping plain nodes inside the new pit and its margin
                first = at[rim][0]
                chain_segs, node = [first], rim
                while True:
                    sg = S[chain_segs[-1]]
                    nxt = sg["b"] if sg["a"] == node else sg["a"]
                    r = math.hypot(N[nxt]["position"][0] - c[0], N[nxt]["position"][2] - c[2])
                    if r < turntables.RR_RADIUS + TT_MIN_STUB and len(at[nxt]) == 2:
                        node = nxt
                        chain_segs.append([x for x in at[nxt] if x != chain_segs[-1]][0])
                        continue
                    far = nxt
                    break
                pieces = [pc for sid in chain_segs for pc in S[sid]["_dv"]]
                lim = [S[sid].get("speedLimit", 0) for sid in chain_segs if S[sid].get("speedLimit")]
                kmh = [S[sid]["_dv_kmh"] for sid in chain_segs if S[sid]["_dv_kmh"]]
                base = dict(S[first])
                for sid in chain_segs:
                    del S[sid]
                N[rim] = dict(position=[round(float(v), 4) for v in p], rotation=[0.0, round(yaw, 4), 0.0])
                fa = geom.forward_of(0.0, yaw)
                B = N[far]
                fb = geom.forward_of(B["rotation"][0], B["rotation"][1])
                P = geom.rr_curve(N[rim]["position"], fa, B["position"], fb)
                deg, fifths = geom.game_degrees(P)
                # off DV's track: the stub's DV pieces, extended straight past DV's rim end
                q = geom.bez(P, np.linspace(0, 1, 120))
                dvp = np.concatenate([np.concatenate([geom.bez(Q, np.linspace(0, 1, max(100, int(Ls * 20))))
                                                      for Q, Ls in zip(self.dv.by_id[pc[0]]["P"], self.dv.by_id[pc[0]]["span_len"])]) for pc in pieces])
                end = np.array(self.dv.node_pos[z["node"]]); tdir = geom.unit(np.array([end[0] - c[0], 0.0, end[2] - c[2]]))
                line = end[None, :] + np.linspace(-30, 30, 241)[:, None] * tdir[None, :]
                ref = np.concatenate([dvp, line])
                off = float(np.sqrt(((q[:, None, [0, 2]] - ref[None, :, [0, 2]]) ** 2).sum(-1)).min(1).max())
                L = geom.length(P)
                cap5 = max(5, int(math.floor(geom.curve_mph(geom.posting_degrees(P)) / 5.0)) * 5)
                seg = dict(a=rim, b=far)
                posted = min(lim + [cap5]) if lim else (cap5 if cap5 < 100 else 0)
                if posted:
                    seg["speedLimit"] = posted
                if base.get("flags"):
                    seg["flags"] = base["flags"]
                seg.update(_length=round(L, 3), _dv_length=round(sum(abs(pc[2] - pc[1]) for pc in pieces), 3), _degrees=deg, _fifths=fifths,
                           _curve_mph=round(geom.curve_mph(deg), 1), _dv_kmh=min(kmh) if kmh else None, _class=base["_class"],
                           _fit=base["_fit"], _dv=pieces,
                           _relaid=dict(off_dv_max=round(off, 3), radius_change=round(turntables.RR_RADIUS - row["dv_radius"], 3),
                                        angle_error=round(rr["angle_error"], 3), nodes_dropped=len(chain_segs) - 1))
                S[first] = seg
                ok = L >= TT_MIN_STUB and off <= turntables.FIT_LATERAL and deg <= 23
                self.tt_fit[(row["key"], z["track_id"])] = dict(fits=ok, length=round(L, 2), off_dv=round(off, 3), degrees=deg,
                                                                dropped=len(chain_segs) - 1)
                rims[rim] = dict(track_id=z["track_id"], stop=rr["stop"], angle_error=round(rr["angle_error"], 3))
            for i, nid in enumerate(ids):
                if nid not in N:
                    yaw = (rot + i * 360.0 / n) % 360.0
                    p = c + turntables.RR_RADIUS * np.array([math.sin(math.radians(yaw)), 0.0, math.cos(math.radians(yaw))])
                    p[1] = y
                    N[nid] = dict(position=[round(float(v), 4) for v in p], rotation=[0.0, round(yaw, 4), 0.0])
            g["turntables"][tid] = dict(position=[round(float(c[0]), 4), round(y, 4), round(float(c[2]), 4)],
                                        rotation=[0.0, round(rot, 4), 0.0], radius=turntables.RR_RADIUS, subdivisions=n,
                                        nodeIds=ids, defaultStopIndex=rims[next(iter(rims))]["stop"] if rims else 0,
                                        _dv_radius=row["dv_radius"], _rims=rims)
        # nodes no segment or turntable uses any more
        used = {x for sg in S.values() for x in (sg["a"], sg["b"])} | {x for t in g["turntables"].values() for x in t["nodeIds"]}
        for k in [k for k in N if k not in used]:
            del N[k]
        # a diamond whose other node the re-lay dropped or replaced: neither is one
        for k in sorted(N):
            o = N[k].get("_diamond")
            if o is not None and not (o in N and N[o].get("_diamond") == k):
                N[k].pop("isDiamond", None); N[k].pop("_diamond", None)
                for x in self.diamonds:
                    if k in x.get("nodes", ()) and not x.get("dropped"):
                        self.drop_diamond(x, "a turntable's re-lay took its node %s" % [m for m in x["nodes"] if m != k][0])

    def industries(self, g):
        dv = self.dv
        where = collections.defaultdict(list)   # track id -> [(seg id, d0, d1, offset along seg)]
        for sid, s in g["segments"].items():
            for tid, d0, d1, off in s["_dv"]:
                where[tid].append((sid, d0, d1, off))
        out = {}
        kinds = (("storage", "S"), ("inbound", "I"), ("outbound", "O"), ("loading", "L"))
        for y in dv.yards:
            for field, kind in kinds:
                for name in y[field]:
                    t = [t for t in dv.tracks.values() if t["name"] == name]
                    if len(t) != 1:
                        continue
                    t = t[0]
                    code = name.split("_")[-1].strip("[]")
                    iid = "I.%s.%s" % (y["yard"], code)

                    def loc(x):
                        for sid, d0, d1, off in where[t["id"]]:
                            lo, hi = min(d0, d1), max(d0, d1)
                            if lo - 2e-3 <= x <= hi + 2e-3:
                                s = g["segments"][sid]
                                along = min(max(off + abs(x - d0), 0.0), s["_dv_length"])
                                dist = along * s["_length"] / max(s["_dv_length"], 1e-9)
                                return "%s|a|%.3f" % (sid, dist)
                        return None
                    out[iid] = dict(yard=y["yard"], track=name, track_id=t["id"], kind=field, length=round(t["length"], 2),
                                    span=[loc(0.0), loc(t["length"])], segments=sorted({w[0] for w in where[t["id"]]}))
        return out


def stats(xs):
    xs = np.asarray(xs, float)
    if not len(xs):
        return dict(n=0)
    return dict(n=int(len(xs)), median=round(float(np.median(xs)), 4), p99=round(float(np.percentile(xs, 99)), 4), max=round(float(xs.max()), 4))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tol-lat", type=float, default=0.25)   # m; 0.10 is the tighter option
    ap.add_argument("--tol-h", type=float, default=0.05)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--no-move", action="store_true", help="dev: skip move.py (the graph as the merge lays it)")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    quiet = os.environ.get("DVRR_QUIET") == "1"   # build.py, without --verbose: two plain lines
    cv = Converter(a.tol_lat, a.tol_h, log=(lambda s: None) if quiet else print)
    if quiet:
        print("  %d tracks, %.0f km" % (len(cv.dv.tracks), sum(c.length for c in cv.chains) / 1000), flush=True)
    report = dict(tolerance=dict(lateral=a.tol_lat, height=a.tol_h, bore=dict(lateral=TUN_LAT, height=TUN_H, liner=TUN_LINER)),
                  signs=cv.sign_stats, portals_placed=cv.portals_placed,
                  dv=dict(tracks=len(cv.dv.tracks), spans=sum(len(t["spans"]) for t in cv.dv.tracks.values()),
                          junctions=len(cv.dv.junctions), node_degrees=cv.dv.degree_counts,
                          km=round(sum(c.length for c in cv.chains) / 1000, 2),
                          switch_kink_deg=stats([cv.node_kink[n] for n in cv.dv.switch_at])))
    t0 = time.time()
    cv.eased, cv.eased_limits = [], []
    g = cv.build()
    # yard tracks whose DV line wavers, laid straight (move.STRAIGHT); then the curves the game caps under DV's
    # signs, moved a little off DV's line (move.py; --no-move skips only this); the fit figures follow
    straight = move.straighten_yards(cv, g, log=cv.log)
    straight_lines = move.straighten_lines(cv, g, EASE_SKIP_TRACKS, log=cv.log)
    moved = {} if a.no_move else move.move_curves(cv, g, EASE_SKIP_TRACKS, liner_drift, log=cv.log)
    for i, sid in enumerate(g["fit_ids"]):
        if sid in g["segments"] and (g["segments"][sid].get("_moved") or g["segments"][sid].get("_straight")):
            g["fit_lat"][i], g["fit_h"][i] = g["segments"][sid]["_fit"]
            if g["bore"][i] is not None:
                g["bore"][i] = (sid, g["segments"][sid]["_liner"])
    tts = g["turntables"]
    ind = cv.industries(g)
    segs = g["segments"]

    def over(lat, h, bore):     # a segment fitted outside its tolerance: the strict one, or a bore's TUN_*
        if bore is None:
            return lat > a.tol_lat + 1e-9 or h > a.tol_h + 1e-9
        return lat > TUN_LAT + 1e-9 or h > TUN_H + 1e-9 or bore[1] > TUN_LINER + 1e-9
    report["merged"] = dict(nodes=len(g["nodes"]), segments=len(segs), switches=len(cv.dv.switch_at),
                           fit_lateral=stats(g["fit_lat"]), fit_height=stats(g["fit_h"]),
                           over_tolerance=sum(1 for x in zip(g["fit_lat"], g["fit_h"], g["bore"]) if over(*x)),
                           seg_length=stats([s["_length"] for s in segs.values()]),
                           posted=dict(collections.Counter(s.get("speedLimit", 0) for s in segs.values())),
                           curve_capped=sum(1 for s in segs.values() if s["_dv_kmh"] and s.get("speedLimit", 0) < limits.kmh_to_mph5(s["_dv_kmh"])),
                           no_dv_limit=sum(1 for s in segs.values() if not s["_dv_kmh"]),
                           flags=dict(collections.Counter(s.get("flags", 0) for s in segs.values())))
    bores = [(b, x, y) for x, y, b in zip(g["fit_lat"], g["fit_h"], g["bore"]) if b is not None]
    report["merged"]["bores"] = dict(segments=len(bores), fit_lateral=stats([x for _, x, _ in bores]),
                                     fit_height=stats([y for _, _, y in bores]), liner=stats([b[1] for b, _, _ in bores]))
    report["merged"]["eased"] = list(cv.eased)
    report["merged"]["eased_limits"] = list(cv.eased_limits)
    moved["beyond_tolerance"] = [dict(id=sid, off_dv=g["fit_lat"][i], off_dv_height=g["fit_h"][i])
                                 for i, sid in enumerate(g["fit_ids"]) if sid in g["segments"]
                                 and g["segments"][sid].get("_moved") and over(g["fit_lat"][i], g["fit_h"][i], g["bore"][i])]
    report["merged"]["moved"] = moved
    straight = dict(tracks=straight, lines=straight_lines, beyond_tolerance=[
        dict(id=sid, off_dv=g["fit_lat"][i], off_dv_height=g["fit_h"][i]) for i, sid in enumerate(g["fit_ids"])
        if sid in g["segments"] and g["segments"][sid].get("_straight") and not g["segments"][sid].get("_moved")
        and over(g["fit_lat"][i], g["fit_h"][i], g["bore"][i])])
    report["merged"]["straightened"] = straight
    report["merged"]["turntable_fit"] = {"%s %s" % k: v for k, v in sorted(cv.tt_fit.items())}
    curv = collections.defaultdict(lambda: dict(over23=[], over38=[]))
    for sid, s in segs.items():
        if s["_degrees"] > 23:
            curv[s["_class"]]["over23"].append(dict(id=sid, deg=s["_degrees"], m=s["_length"], mph=s.get("speedLimit")))
        if s["_degrees"] > 38:
            curv[s["_class"]]["over38"].append(dict(id=sid, deg=s["_degrees"], m=s["_length"]))
    report["merged"]["curvature"] = {k: dict(over23=len(v["over23"]), over23_m=round(sum(x["m"] for x in v["over23"]), 1),
                                            over38=len(v["over38"]), over38_m=round(sum(x["m"] for x in v["over38"]), 1),
                                            list23=sorted(v["over23"], key=lambda z: -z["deg"]), list38=v["over38"])
                                    for k, v in sorted(curv.items())}
    doc = dict(graph=dict(nodes=dict(sorted(g["nodes"].items())), segments=dict(sorted(segs.items())), turntables=tts),
               industries=ind, dv=dict(source="export", mode="merged", tolerance=[a.tol_lat, a.tol_h]))
    with open(os.path.join(a.out, "graph-merged.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=0, sort_keys=False)
    cv.log("merged: %d nodes, %d segments, fit max %.3f / %.3f m, %.1f s" % (len(g["nodes"]), len(segs), max(g["fit_lat"]), max(g["fit_h"]), time.time() - t0))
    for row in cv.tt:   # the verdict from the re-laid stubs of the merged graph
        fits = [v for (key, tid), v in cv.tt_fit.items() if key == row["key"]]
        row["relaid_fit"] = fits
        ok = row["within_1m"] or (fits and all(f["fits"] for f in fits))
        row["verdict"] = "PASS" if ok else "FAIL"
        row["how"] = "within 1 m" if row["within_1m"] else ("re-laid to 15 m, every rim track fits" if ok else "re-laid, a rim track does not fit")
    report["turntables"] = cv.tt
    report["crossings"] = [dict(x, track=cv.dv.tracks[cv.locate(x["chain"], x["s"], 0)[0]]["id"],
                                under_track=cv.dv.tracks[cv.locate(x["under"], x["under_s"], 0)[0]]["id"]) for x in cv.crossings]
    for x in report["crossings"]:
        cv.log("crossing: %s over %s (%.1f m lower, %.0f deg): %s" % (x.get("segment"), x["under_track"], x["drop"], x["angle"],
                                                                    ", ".join("%s %.1f m f%d" % (p["id"], p["length"], p["flags"]) for p in x.get("pieces", []))))
    report["flag_overrides"] = dict(cv.flag_drops, rules={k: dict(flag=v[0], dv=list(v[1]), why=v[2]) for k, v in FLAG_DROP.items()})
    report["grade_near"] = [dict(x, track=cv.dv.tracks[cv.locate(x["chain"], x["s"], 0)[0]]["id"],
                                 other_track=cv.dv.tracks[cv.locate(x["other"], x["other_s"], 0)[0]]["id"]) for x in cv.grade_near]
    at = collections.defaultdict(list)    # the merged graph's node -> its segments
    for sid, s in g["segments"].items():
        at[s["a"]].append(sid); at[s["b"]].append(sid)
    report["diamonds"] = []
    for x in cv.diamonds:
        row = dict(x, track=cv.dv.tracks[cv.locate(x["chain"], x["s"], 0)[0]]["id"],
                   other_track=cv.dv.tracks[cv.locate(x["other"], x["other_s"], 0)[0]]["id"])
        if "nodes" in x and not x.get("dropped"):
            row["legs"] = {n: [dict(id=sid, length=g["segments"][sid]["_length"], flags=g["segments"][sid].get("flags", 0))
                               for sid in at[n]] for n in x["nodes"]}
        else:
            row.pop("nodes", None)
        report["diamonds"].append(row)
        cv.log("diamond: %s x %s, %.0f deg: %s" % (row["track"], row["other_track"], x["angle"], ("dropped: " + x["dropped"]) if x.get("dropped") else
                                                 "; ".join("%s (legs %s)" % (n, ", ".join("%.1f" % l["length"] for l in v)) for n, v in row["legs"].items())))
    with open(os.path.join(a.out, "convert-report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    if quiet:
        print("  %d track segments" % report["merged"]["segments"])
    return report


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    main()
