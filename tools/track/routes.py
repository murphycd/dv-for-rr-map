"""checks.py's span-route graph: a converted graph as the route-search replica (search.py) wants it, for
tools/dvpack/checks.py span_graph and span_route.

  G(path, prio)       graph-merged.json's nodes and segments, with each switch decoded as the game decodes it
  S                   search.py's Searcher, placing a location on the segment's curve
  priorities(path, rules)   {segment id: priority} under a rules file (tools/track/priority.json)

search.py reproduces Track.Search/Searcher.cs. Turntables are not modelled: their bridges are left out, so a rim is a
dead end, as the converted graphs have it.

Not CC0 (see LICENSE): with search.py it reproduces Railroader's route search, its switch decoding and segment curves.
"""
import bisect, collections, json, math, os, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geom  # noqa: E402
from search import Searcher  # noqa: E402


class G:
    """A graph JSON as search.py wants it."""

    def __init__(self, path, prio=None):
        """prio: {segment id: priority} to use instead of the graph's own (absent ids are 0)."""
        with open(path, encoding="utf-8") as fh:
            g = json.load(fh)["graph"]
        N, S = g["nodes"], g["segments"]
        self.pos = {k: tuple(v["position"]) for k, v in N.items()}
        self.ends, self.length, self.prio, self.at = {}, {}, collections.defaultdict(int), collections.defaultdict(list)
        for sid in sorted(S):
            s = S[sid]
            self.ends[sid] = (s["a"], s["b"])
            self.length[sid] = s["_length"]
            self.prio[sid] = s.get("priority", 0) if prio is None else prio.get(sid, 0)
            self.at[s["a"]].append(sid); self.at[s["b"]].append(sid)
        self.N, self.S = N, S
        self.sw = {}
        for n, ss in self.at.items():
            if len(ss) == 3:
                self.sw[n] = decode(N, S, n, ss, self.prio.__getitem__)
        self._poly = {}

    def other(self, s, n):
        a, b = self.ends[s]
        return b if n == a else a

    def poly(self, s):
        if s not in self._poly:
            seg = self.S[s]; A, B = self.N[seg["a"]], self.N[seg["b"]]
            P = geom.rr_curve(A["position"], geom.forward_of(*A["rotation"][:2]), B["position"], geom.forward_of(*B["rotation"][:2]))
            p = geom.bez(P, np.linspace(0, 1, 33))
            c = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
            self._poly[s] = (p, c * (self.length[s] / max(c[-1], 1e-9)))
        return self._poly[s]

    def interp(self, s, d):
        p, c = self.poly(s)
        return tuple(float(np.interp(d, c, p[:, i])) for i in range(3))


# Plain-tuple vector and curve helpers for decode, as the game computes them.
def _add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def _mul(a, k): return (a[0] * k, a[1] * k, a[2] * k)
def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def _cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _angle(a, b):
    """Vector3.Angle, degrees."""
    d = math.sqrt(_dot(a, a) * _dot(b, b))
    return 0.0 if d < 1e-15 else math.degrees(math.acos(max(-1.0, min(1.0, _dot(a, b) / d))))


def _forward(n):
    pitch, yaw = (math.radians(v) for v in n["rotation"][:2])
    return (math.sin(yaw) * math.cos(pitch), -math.sin(pitch), math.cos(yaw) * math.cos(pitch))


def _curve(N, seg):
    """TrackSegment.cs, CreateBezier: the four control points from node a to node b."""
    A, B = N[seg["a"]], N[seg["b"]]
    pa, pb = tuple(A["position"]), tuple(B["position"])
    fa, fb = _forward(A), _forward(B)
    toward = lambda p, f, t: f if math.dist(_add(p, f), t) < math.dist(_sub(p, f), t) else _mul(f, -1.0)
    v = _sub(pb, pa)
    m = math.sqrt(_dot(v, v))
    t0, t1 = toward(pa, fa, pb), toward(pb, fb, pa)
    u = _mul(v, 1 / m) if m > 1e-6 else fa
    a0, a1 = _angle(t0, u), _angle(t1, _mul(u, -1.0))
    turn = a0 + a1
    k = max(0.35 + 0.06 * min(1.0, max(0.0, (turn - 45) / 45)), 1 / (3 * math.cos(math.radians(turn * 0.25)) ** 2))
    skew = 0.1 * (a0 - a1) / turn if turn > 3 else 0.0
    return (pa, _add(pa, _mul(t0, m * (k + skew))), _add(pb, _mul(t1, m * (k - skew))), pb)


def _point(c, t):
    u = 1 - t
    return tuple(u * u * u * c[0][i] + 3 * u * u * t * c[1][i] + 3 * u * t * t * c[2][i] + t * t * t * c[3][i] for i in range(3))


def _deriv(c, t):
    t = min(1.0, max(0.0, t))
    u = 1 - t
    return tuple(3 * u * u * (c[1][i] - c[0][i]) + 6 * u * t * (c[2][i] - c[1][i]) + 3 * t * t * (c[3][i] - c[2][i]) for i in range(3))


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


def decode(N, S, nid, ss, prio=None):
    """GraphView.cs, DecodeSwitchAt: (enter, a, b), a the normal leg. The entry is the segment the other two can't
    reach (TrackNode.cs, SegmentCanReachSegment); a is the leg of higher priority, on a tie the one with the smaller
    angle off the node's heading where the legs have parted (Graph.cs, DivergingAnglesOf)."""
    prio = prio or (lambda sid: S[sid].get("priority", 0))
    pos, fwd = tuple(N[nid]["position"]), _forward(N[nid])
    far = lambda sid: S[sid]["b"] if S[sid]["a"] == nid else S[sid]["a"]

    def tp(sid, d=1.0):   # TrackNode.cs, TangentPointAlongSegment
        o = tuple(N[far(sid)]["position"])
        sign = d if math.dist(_add(pos, fwd), o) < math.dist(_sub(pos, fwd), o) else -d
        return _add(pos, _mul(fwd, sign))

    def reach(s1, s2):
        q = _sub(tp(s1), tp(s2)); return _dot(q, q) > 0.1
    r01, r12, r02 = reach(ss[0], ss[1]), reach(ss[1], ss[2]), reach(ss[0], ss[2])
    if r01 and r12:
        enter, a, b = ss[1], ss[0], ss[2]
    elif r12 and r02:
        enter, a, b = ss[2], ss[0], ss[1]
    else:
        enter, a, b = ss[0], ss[1], ss[2]
    if prio(a) == prio(b):
        def oriented(sid):
            c = _curve(N, S[sid])
            return c if S[sid]["a"] == nid else (c[3], c[2], c[1], c[0])
        ca, cb = oriented(a), oriented(b)
        n = min(_length(ca), _length(cb))
        d = min(5.0, n)
        at = lambda c, d: _point(c, _param_for(c, d))
        while d < n and math.dist(at(ca, d), at(cb, d)) < 0.1:
            d = min(d + 5.0, n)

        def div(c, sid):
            v, v2 = _sub(at(c, d), pos), _sub(tp(sid, d), pos)
            ang = _angle(v, v2)
            return ang if _dot((0.0, 1.0, 0.0), _cross(v, v2)) >= 0 else -ang
        straighter = abs(div(ca, a)) < abs(div(cb, b))
    else:
        straighter = prio(a) > prio(b)
    if not straighter:
        a, b = b, a
    return (enter, a, b)


class S(Searcher):
    def position(self, l):
        s, e, d = l; g = self.G
        return g.interp(s, d if e == g.ends[s][0] else g.length[s] - d)


def priorities(path, rules):
    """{segment id: priority} for a graph file under a rules file (tools/track/priority.py)."""
    import priority
    with open(path, encoding="utf-8") as fh:
        g = json.load(fh)["graph"]
    return priority.assign(g, priority.load(rules))[0]
