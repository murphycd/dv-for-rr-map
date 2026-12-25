"""Curves moved a little off DV's line so the game's curve cap reaches DV's sign (convert.py's last track step).

Railroader caps a segment's speed by the curvature it reads off it (geom.curve_mph, floored to 5 mph), and convert.py
posts min(DV's sign, that cap). On DV's tight curves the cap is the lower, so trains run slower than DV's signs say.
move_curves takes each segment the cap holds under DV's sign and moves the nodes round it sideways and turns them a
little, so the game's curves read gentler: a wider curve inside DV's, cutting its corner, the track either side
swinging out to meet it. The merge's nodes stay: no node or segment is added, dropped or renamed, so ids don't change.

Rules, for every segment a move changes:
- Its curve as the game lays it stays within OFF m of DV's line in plan (or its own fit, where an eased curve is
  already further off), and within HEIGHT m in height (or its own fit). Node heights and pitches stay DV's.
- Its posted limit never drops, and a capped one never goes past DV's sign (convert.posted_mph, on
  geom.posting_degrees: a fifth within geom.POST_MARGIN under the rounding edge counts as the next degree).
- A segment in a tunnel bore keeps its liner (convert.liner_drift) within TUN_LINER, or what it had.
- No other track (turntable stubs too) comes nearer than min(DV's own distance there, KEEP) less SLACK (DV's taken
  as the least within FOUL m along, track within KEEP_DY in height, as convert.py's easing measures it), nor nearer
  than it already is.
- A switch moves whole: the switch node and the far ends of its two legs (DV's 24 m junction tracks) turn and shift as
  one, so its legs and frog keep their shape. On top of that each leg's far end may shift and turn a little on its
  own (FLEX), reshaping the turnout's legs, but only where the game still builds the switch (switchcheck.py: the
  rails cross, within its 0.02 m) with the same legs and entry, its frog within FROG m of where it was. A switch whose
  leg ends at another switch, a diamond, a turntable or a node that can't move stays, and so does one the game
  doesn't build as the merge lays it.
- Never moved: diamonds and their legs' far nodes, turntable rims and their re-laid stubs, tunnel portals, steel
  spans (where a trestle crosses track), the bridge pieces either side and the lower track's segment under each, and
  EASE_SKIP_TRACKS (Road 8, the README's waypoint SRoad_8.1|a|54).
Bridges, trestles and tunnels move with their segments: the game lays them along the segment, terrain.py shapes the
ground (bed, banks, trestle footings, portal cover) from the graph.

A turnout's two legs are not held apart by the clearance rule: they meet at the switch, and switchcheck judges them.

How: each capped segment's neighbourhood (the nodes up to DEPTH segments out and REACH m along) is a problem, solved
one after another in id order, each from where the ones before left the track, PASSES times over what is still
capped; a problem's targets are every capped segment its units touch. Each is solved as a damped least-squares
fit (Levenberg-Marquardt, numeric Jacobian) of every unit's shift and turn: its residuals each fifth's curvature over
the degree its limit needs (less MARGIN under the game's rounding), every rule as a penalty, and the moves themselves,
lightly. Then the result is checked exactly as the game will read it (positions and rotations rounded as written,
geom.posting_degrees, switchcheck). One that breaks a rule is scaled back toward no move, or solved again without the
units round the segments that broke it. One that raises a limit and breaks nothing is shrunk toward no move as far
as it keeps every limit it reached, and kept; otherwise that neighbourhood stays as the merge laid it.
"""
import collections, math, sys

import numpy as np

import geom, limits, switchcheck

OFF = 1.5            # m: the most a moved curve stands off DV's line, in plan
HEIGHT = 0.10        # m: ... in height (convert.EASE_H)
MARGIN = 0.10        # degrees the fit aims under the game's rounding edge; the result is then posted with
                     # geom.posting_degrees (geom.POST_MARGIN, 0.05), so one closer than that posts a step lower
DEPTH = 4            # segments out from a capped segment's ends whose nodes may move
REACH = 400.0        # m along the track from a capped segment's ends whose nodes may move
KEEP, SLACK, KEEP_DY, FOUL = 4.5, 0.10, 3.0, 2.0   # convert.py's EASE_KEEP, EASE_SLACK, EASE_KEEP_DY, EASE_FOUL
NEAR = 20.0          # m round a problem's track searched for other track
FLEX = True          # a turnout's leg ends may move apart from the switch
FROG = 1.0           # m: the most a flexed turnout's frog may move along its leg
TURN = 3.0           # degrees: the most a node turns (a flexed leg end: the switch's turn and its own together)
TUN_LINER = 0.5      # m: convert.TUN_LINER
ROUND = 4            # decimals a node's position and rotation are written with
LM_ITER = 30
DEBUG = False        # print each Levenberg-Marquardt step
PASSES = 2           # rounds over the segments still capped (a neighbour's move can open room)


def cap_deg(need):
    """The largest whole degree the game may read on a segment for its cap (floored to 5) to reach `need` mph."""
    d = 0
    while d < 180 and max(5, int(math.floor(geom.curve_mph(d + 1) / 5.0)) * 5) >= need:
        d += 1
    return d


def fifths(P):
    """geom.game_degrees' five fifths before rounding."""
    tab = geom.arc_table(P)
    L = tab[1][-1]
    ts = geom.t_at(P, L * np.arange(6) / 5.0, tab)
    pts, d = geom.bez(P, ts), geom.bez_d(P, ts)
    dist = np.hypot(pts[1:, 0] - pts[:-1, 0], pts[1:, 2] - pts[:-1, 2])
    fa, fb = d[:-1][:, [0, 2]], d[1:][:, [0, 2]]
    na, nb = np.hypot(fa[:, 0], fa[:, 1]), np.hypot(fb[:, 0], fb[:, 1])
    cos = np.clip(np.sum(fa * fb, axis=1) / np.maximum(na * nb, 1e-15), -1.0, 1.0)
    ang = np.degrees(np.arccos(cos))
    x = 100.0 * np.sin(np.radians(ang * 0.5)) / np.maximum(dist * geom.FT_PER_M, 1e-9)
    out = np.where(x >= 1, 180.0, 2 * np.degrees(np.arcsin(np.minimum(x, 1.0))))
    return np.where((dist < 1e-4) | (ang < 0.001), 0.0, out)


def right_of(yaw):
    y = math.radians(yaw)
    return np.array([math.cos(y), 0.0, -math.sin(y)])


def _project(q, A, B):
    """Each point q against the line pieces A[k] -> B[k], in plan: (squared distance, piece, t) of the nearest."""
    dx, dz = B[:, 0] - A[:, 0], B[:, 2] - A[:, 2]
    d2 = np.maximum(dx * dx + dz * dz, 1e-12)
    qx, qz = q[:, 0][:, None] - A[:, 0][None], q[:, 2][:, None] - A[:, 2][None]
    t = np.clip((qx * dx[None] + qz * dz[None]) / d2[None], 0.0, 1.0)
    ex, ez = qx - t * dx[None], qz - t * dz[None]
    return ex * ex + ez * ez, t


class Line:
    """A stretch of DV's line (a chain's samples, about a metre apart): each point's plan distance to it, its height
    over it there, and the chain's s there."""

    def __init__(self, c, s0, s1, pad=5.0):
        i0, i1 = c.index(max(0.0, s0 - pad)), c.index(min(c.length, s1 + pad))
        idx = np.unique(np.concatenate([np.arange(i0, i1 + 1, 4), [i1]]))
        self.p, self.s = c.p[idx], c.s[idx]

    def project(self, q):
        if len(self.p) < 2:
            return (np.hypot(q[:, 0] - self.p[0, 0], q[:, 2] - self.p[0, 2]), q[:, 1] - self.p[0, 1],
                    np.full(len(q), self.s[0]))
        A, B = self.p[:-1], self.p[1:]
        D, t = _project(q, A, B)
        j = np.argmin(D, axis=1)
        r = np.arange(len(q))
        tj = t[r, j]
        return (np.sqrt(D[r, j]), q[:, 1] - (A[j, 1] + tj * (B[j, 1] - A[j, 1])),
                self.s[j] + tj * (self.s[j + 1] - self.s[j]))


class Others:
    """Other track as line pieces (A[k] -> B[k], on chain C[k]): each point's plan distance to the nearest on another
    chain than ci within KEEP_DY in height."""

    def __init__(self, curves, near=None, reach=None):
        """curves: [(points along a curve, its chain)]; near, reach: only the pieces within reach m of a point of
        near, in plan."""
        curves = [(q, ci) for q, ci in curves if len(q) > 1]
        if curves:
            self.A = np.concatenate([q[:-1] for q, _ in curves])
            self.B = np.concatenate([q[1:] for q, _ in curves])
            self.C = np.concatenate([np.full(len(q) - 1, ci) for q, ci in curves])
        else:
            self.A = self.B = np.zeros((0, 3)); self.C = np.zeros(0, int)
        if near is not None and len(self.A):
            M = (self.A + self.B) / 2
            D = np.hypot(M[:, 0][:, None] - near[:, 0][None], M[:, 2][:, None] - near[:, 2][None]).min(axis=1)
            m = D < reach
            self.A, self.B, self.C = self.A[m], self.B[m], self.C[m]

    def __add__(self, o):
        out = Others([])
        out.A, out.B, out.C = (np.concatenate([self.A, o.A]), np.concatenate([self.B, o.B]),
                               np.concatenate([self.C, o.C]))
        return out

    def dist(self, q, ci, nearest=False):
        """Each point's distance; nearest: also the unit plan vector from the nearest point to it (zero where none)."""
        m = self.C != ci
        if not m.any():
            d = np.full(len(q), np.inf)
            return (d, np.zeros((len(q), 2))) if nearest else d
        A, B = self.A[m], self.B[m]
        D, t = _project(q, A, B)
        y = A[:, 1][None] + t * (B[:, 1] - A[:, 1])[None]
        D[np.abs(q[:, 1][:, None] - y) >= KEEP_DY] = np.inf
        j = np.argmin(D, axis=1)
        r = np.arange(len(q))
        d = np.sqrt(D[r, j])
        if not nearest:
            return d
        tj = t[r, j]
        px = A[j, 0] + tj * (B[j, 0] - A[j, 0])
        pz = A[j, 2] + tj * (B[j, 2] - A[j, 2])
        v = np.stack([q[:, 0] - px, q[:, 2] - pz], axis=1)
        n = np.where(np.isfinite(d) & (d > 1e-9), 1.0 / np.maximum(d, 1e-9), 0.0)
        return d, v * n[:, None]


class Mover:
    def __init__(self, cv, g, skip_tracks, liner=None, log=print):
        self.cv, self.g, self.log, self.liner = cv, g, log, liner
        self.N, self.S = g["nodes"], g["segments"]
        self.skip_tracks = set(skip_tracks)
        self.at = collections.defaultdict(list)
        for sid in sorted(self.S):
            s = self.S[sid]
            self.at[s["a"]].append(sid); self.at[s["b"]].append(sid)
        self.pose0 = {n: (np.array(v["position"], float), float(v["rotation"][0]), float(v["rotation"][1]))
                      for n, v in self.N.items()}
        self.pose = dict(self.pose0)
        self.span = {sid: cv.seg_span[sid] for sid in self.S if sid in cv.seg_span and "_relaid" not in self.S[sid]}
        # each segment's chain, for the clearance rule; a turntable's re-laid stubs (never moved, not in span) each
        # count as track of their own
        stubs = sorted(sid for sid in self.S if sid not in self.span)
        self.cid = {sid: v[0] for sid, v in self.span.items()}
        self.cid.update({sid: -1 - i for i, sid in enumerate(stubs)})
        cv._ease_maps()
        self._frozen()
        self._switch_units()
        self.samples = {sid: self.curve_points(sid, self.pose) for sid in sorted(self.cid)}
        self.samples0 = dict(self.samples)     # as the merge laid them: what the clearance rule measures against
        self.cells = collections.defaultdict(list)
        for sid, q in self.samples.items():
            for k in sorted({(int(x // 16), int(z // 16)) for x, z in q[:, [0, 2]]}):
                self.cells[k].append(sid)
        self.lines, self.req, self._bands = {}, {}, {}
        self.cur = {sid: s.get("speedLimit", 0) for sid, s in self.S.items()}   # each segment's limit as moved so far
        self.sw0 = {r["node"]: r for r in self.switch_rows(self.pose0, sorted(self.units))}
        for k in sorted(self.units):      # one the game doesn't build as the merge lays it: nothing to hold it to
            if not self.sw0[k]["builds"]:
                self.stuck[k] = "the game doesn't build it as the merge lays it"
                for f in self.units.pop(k):
                    self.owner[f] = None
        # a turnout's two legs aren't each other's neighbours: switchcheck judges them, as a switch
        self.sibling = {}
        for r in self.sw0.values():
            if r.get("legs"):
                a, b = r["legs"]
                self.sibling[a], self.sibling[b] = b, a

    # ---- the graph
    def _frozen(self):
        N, S, cv = self.N, self.S, self.cv
        fz = {}
        for n, v in sorted(N.items()):
            if v.get("isDiamond"):
                fz[n] = "diamond"
                for sid in self.at[n]:
                    o = S[sid]["b"] if S[sid]["a"] == n else S[sid]["a"]
                    fz.setdefault(o, "diamond leg")
        for t in self.g["turntables"].values():
            for n in t["nodeIds"]:
                fz.setdefault(n, "turntable")
        for sid in sorted(S):
            s = S[sid]
            why = None
            if "_relaid" in s or sid not in cv.seg_span:
                why = "turntable stub"
            elif any(p[0] in self.skip_tracks for p in s["_dv"]):
                why = "Road 8"
            elif s.get("flags", 0) & 4:
                why = "steel span"
            if why:
                for e in "ab":
                    fz.setdefault(s[e], why)
        # tunnel portals: convert.py keeps them on DV's line and tangent to it (the portal prefab stands there)
        tunnel = sys.modules[type(cv).__module__].FLAG_TUNNEL
        for sid, (ci, s0, s1) in sorted(cv.seg_span.items()):
            if sid not in S:
                continue
            for x in sorted({v for a, b, f in cv.struct[ci] if f == tunnel for v in (a, b)}):
                if min(abs(s0 - x), abs(s1 - x)) < 1e-3:
                    at = cv.chains[ci].at(float(x))[0]
                    e = min("ab", key=lambda e: float(np.linalg.norm(np.array(N[S[sid][e]]["position"]) - at)))
                    fz.setdefault(S[sid][e], "tunnel portal")
        for x in cv.crossings:     # the bridge pieces beside a steel span, and the lower track under it
            for p in x.get("pieces", []) + x.get("beside", []):
                for e in "ab":
                    fz.setdefault(S[p["id"]][e], "steel span")
            for sid, (ci, s0, s1) in sorted(cv.seg_span.items()):
                if sid in S and ci == x["under"] and s0 - 1e-6 <= x["under_s"] <= s1 + 1e-6:
                    for e in "ab":
                        fz.setdefault(S[sid][e], "under a steel span")
        self.frozen = fz

    def _switch_units(self):
        """The switches that can move whole: units {switch node: [it, its two legs' far ends]}; owner: node -> its
        switch (None: a stuck switch's node, which doesn't move); stuck: switch -> why it can't move."""
        N, S, cv = self.N, self.S, self.cv
        jt = {cv.dv.tracks[o["track"]]["id"] for j in cv.dv.junctions.values() for o in j["out"]}
        sw_nodes = {self.g["dv_node_id"][n] for n in cv.dv.switch_at}
        self.units, self.owner, self.stuck = {}, {}, {}
        claim, cand = collections.Counter(), {}
        for n in sorted(sw_nodes):
            if n not in N or len(self.at[n]) != 3:
                continue
            legs = [sid for sid in self.at[n] if S[sid]["_dv"] and S[sid]["_dv"][0 if S[sid]["a"] == n else -1][0] in jt]
            fars = [S[sid]["b"] if S[sid]["a"] == n else S[sid]["a"] for sid in legs]
            why = None
            if len(legs) != 2:
                why = "its legs aren't two junction tracks"
            elif n in self.frozen:
                why = self.frozen[n]
            else:
                for f in fars:
                    if len(self.at[f]) != 2:
                        why = "a leg ends at another switch"
                    elif f in self.frozen:
                        why = "a leg ends at a fixed node (%s)" % self.frozen[f]
            cand[n] = (fars, why)
            for f in fars:
                claim[f] += 1
        for n, (fars, why) in sorted(cand.items()):
            if why is None and any(claim[f] > 1 for f in fars):
                why = "a leg ends where another switch's leg does"
            if why:
                self.stuck[n] = why
                for f in [n] + fars:
                    self.owner.setdefault(f, None)
            else:
                self.units[n] = [n] + fars
                for f in [n] + fars:
                    self.owner[f] = n

    def unit_of(self, n):
        """The unit node n moves in, (key, [nodes]), or None where it can't move."""
        if n in self.frozen:
            return None
        if n in self.owner:
            k = self.owner[n]
            return None if k is None else (k, self.units[k])
        if len(self.at[n]) in (1, 2):
            return (n, [n])
        return None

    def curve(self, sid, pose):
        s = self.S[sid]
        (pa, pia, ya), (pb, pib, yb) = pose[s["a"]], pose[s["b"]]
        return geom.rr_curve(pa, geom.forward_of(pia, ya), pb, geom.forward_of(pib, yb))

    def curve_points(self, sid, pose, step=0.5):
        P = self.curve(sid, pose)
        n = max(12, int(np.linalg.norm(P[3] - P[0]) / step) + 1)
        return geom.bez(P, np.linspace(0.0, 1.0, n + 1))

    def line(self, sid):
        if sid not in self.lines:
            ci, s0, s1 = self.span[sid]
            self.lines[sid] = Line(self.cv.chains[ci], s0, s1)
        return self.lines[sid]

    # ---- poses
    @staticmethod
    def nvars(units):
        return sum(2 if len(ns) == 1 else (6 if FLEX else 2) for _, ns in units)

    @staticmethod
    def slots(units):
        """Each unit's first variable."""
        out, o = [], 0
        for _, ns in units:
            out.append(o)
            o += 2 if len(ns) == 1 else (6 if FLEX else 2)
        return out

    def apply(self, pose, units, x):
        """Pose after move x: a plain node shifts u m to its right and turns psi degrees; a switch's three nodes
        shift u to the switch's right and turn psi round it, then (FLEX) each leg's far end shifts and turns on its own."""
        out = dict(pose)
        for o, (k, nodes) in zip(self.slots(units), units):
            u, psi = x[o], x[o + 1]
            flex = x[o + 2:o + 6] if (FLEX and len(nodes) > 1) else None
            if u == 0.0 and psi == 0.0 and (flex is None or not flex.any()):
                continue
            pk, _, yk = pose[k]
            r = right_of(yk)
            c, sn = math.cos(math.radians(psi)), math.sin(math.radians(psi))
            for j, n in enumerate(nodes):
                p, pitch, yaw = pose[n]
                rel = p - pk
                q = np.array([pk[0] + rel[0] * c + rel[2] * sn, p[1], pk[2] - rel[0] * sn + rel[2] * c]) + u * r
                yaw2 = yaw + psi
                if flex is not None and j > 0:
                    q = q + flex[2 * (j - 1)] * right_of(yaw2)
                    yaw2 += flex[2 * (j - 1) + 1]
                out[n] = (q, pitch, yaw2 % 360.0)
        return out

    @staticmethod
    def rounded(pose, nodes):
        out = dict(pose)
        for n in nodes:
            p, pitch, yaw = pose[n]
            out[n] = (np.round(p, ROUND), round(pitch, ROUND), round(yaw, ROUND))
        return out

    # ---- switches
    def switch_rows(self, pose, sws):
        """switchcheck on each switch alone (its three segments and their nodes, as posed): {node: row}."""
        out = []
        for n in sws:
            segs = self.at[n]
            nodes = sorted({self.S[e][k] for e in segs for k in "ab"})
            N = {m: dict(position=[float(v) for v in pose[m][0]], rotation=[pose[m][1], pose[m][2], 0.0]) for m in nodes}
            S = {e: dict(a=self.S[e]["a"], b=self.S[e]["b"], flags=self.S[e].get("flags", 0)) for e in segs}
            rows = [r for r in switchcheck.check(dict(nodes=N, segments=S)) if r["node"] == n]
            out.append(rows[0] if rows else dict(node=n, builds=False, status="none"))
        return out

    def switch_bad(self, pose, sws):
        bad = []
        for r in self.switch_rows(pose, sws):
            r0 = self.sw0.get(r["node"])
            if not r["builds"]:
                bad.append("switch %s wouldn't build" % r["node"])
            elif r0 and (r["legs"] != r0["legs"] or r.get("enter") != r0.get("enter")):
                bad.append("switch %s's legs read differently" % r["node"])
            elif r0 and abs(r["frog"] - r0["frog"]) > FROG:
                bad.append("switch %s's frog moves %.2f m" % (r["node"], r["frog"] - r0["frog"]))
        return bad

    # ---- limits
    def need(self, sid):
        """(mph the segment should reach, mph it has, its DV km/h)."""
        kmh = self.S[sid]["_dv_kmh"]
        have = self.cur[sid]
        return (limits.kmh_to_mph5(kmh) if kmh else have), have, kmh

    @staticmethod
    def posted(deg, kmh):
        cap5 = max(5, int(math.floor(geom.curve_mph(deg) / 5.0)) * 5)
        if kmh:
            return min(limits.kmh_to_mph5(kmh), cap5)
        return cap5 if cap5 < 100 else 0

    # ---- neighbours and clearance
    def others(self, segs, bbox):
        x0, z0, x1, z1 = bbox
        seen, out = set(segs), []
        for kx in range(int((x0 - NEAR) // 16), int((x1 + NEAR) // 16) + 1):
            for kz in range(int((z0 - NEAR) // 16), int((z1 + NEAR) // 16) + 1):
                for sid in self.cells.get((kx, kz), ()):
                    if sid not in seen:
                        seen.add(sid)
                        out.append(sid)
        return sorted(out)

    def requirement(self, sid):
        """(s, least clearance) along segment sid: min(DV's distance there, KEEP) less SLACK (DV's the least within
        FOUL m along), or the merge's curve's own distance to other track (as the merge laid both) where that is less."""
        if sid not in self.req:
            ci, s0, s1 = self.span[sid]
            q0 = self.samples0[sid]
            bbox = (q0[:, 0].min(), q0[:, 2].min(), q0[:, 0].max(), q0[:, 2].max())
            near = [o for o in self.others([sid], bbox) if self.cid[o] != ci and o != self.sibling.get(sid)]
            oth = Others([(self.samples0[o], self.cid[o]) for o in near])
            c = self.cv.chains[ci]
            ss = np.arange(s0, s1 + 1e-6, 1.0)
            if ss[-1] < s1 - 1e-6:
                ss = np.append(ss, s1)
            keep = np.minimum(self.cv._clearance(ci, c.at(ss)[0]), KEEP)
            w = int(round(FOUL))
            keep = np.array([keep[max(0, j - w):j + w + 1].min() for j in range(len(keep))]) - SLACK
            q0 = self.curve_points(sid, self.pose0)
            sq = self.line(sid).project(q0)[2]
            o = np.argsort(sq, kind="stable")
            base = np.interp(ss, sq[o], oth.dist(q0, ci)[o])
            self.req[sid] = (ss, np.minimum(keep, base))
        return self.req[sid]

    # ---- problems
    def problems(self):
        """Each capped segment and the units round it: [([segment], [(unit key, nodes)])], in id order. Solved one
        after another, each from where the ones before left the track."""
        S = self.S
        found, self.unmovable = [], {}
        for sid in sorted(self.span):
            want, have, kmh = self.need(sid)
            if not (kmh and have < want):
                continue
            ua, ub = self.unit_of(S[sid]["a"]), self.unit_of(S[sid]["b"])
            if ua is None and ub is None:
                self.unmovable[sid] = "both ends fixed (%s)" % ", ".join(
                    self.frozen.get(n) or self.stuck.get(self.owner.get(n), "a switch") for n in (S[sid]["a"], S[sid]["b"]))
                continue
            if ua and ub and ua[0] == ub[0] and len(ua[1]) > 1 and not FLEX:
                self.unmovable[sid] = "a turnout's own leg (moves whole with its switch)"
                continue
            depth = {S[sid]["a"]: 0, S[sid]["b"]: 0}
            along = {S[sid]["a"]: 0.0, S[sid]["b"]: 0.0}
            frontier = sorted(depth)
            for d in range(1, DEPTH + 1):
                nxt = []
                for n in frontier:
                    for e in self.at[n]:
                        o = S[e]["b"] if S[e]["a"] == n else S[e]["a"]
                        L = along[n] + S[e]["_length"]
                        if o not in depth and L <= REACH:
                            depth[o], along[o] = d, L
                            nxt.append(o)
                frontier = sorted(nxt)
            units = {}
            for n in sorted(depth):
                u = self.unit_of(n) if depth[n] < DEPTH else None
                if u:
                    units[u[0]] = u[1]
            found.append(([sid], units))
        return [(t, sorted(u.items())) for t, u in found]

    # ---- one problem
    def setup(self, targets, units):
        S = self.S
        nodes = sorted({n for _, ns in units for n in ns})
        segs = sorted({e for n in nodes for e in self.at[n]})
        if any(e not in self.span for e in segs):
            return None
        pts = np.concatenate([self.samples[e] for e in segs])
        bbox = (pts[:, 0].min(), pts[:, 2].min(), pts[:, 0].max(), pts[:, 2].max())
        out_ids = self.others(segs, bbox)
        info = {}
        pad = KEEP + 2 * OFF + 1.0
        for e in segs:
            want, have, kmh = self.need(e)
            ci = self.span[e][0]
            q0 = self.samples[e]
            lat0, h0, _ = self.line(e).project(self.curve_points(e, self.pose0))
            lo, hi = q0[:, [0, 2]].min(0) - pad, q0[:, [0, 2]].max(0) + pad
            near = lambda q: bool(((q[:, 0] > lo[0]) & (q[:, 0] < hi[0]) & (q[:, 2] > lo[1]) & (q[:, 2] < hi[1])).any())
            sib = self.sibling.get(e)
            fixed = [o for o in out_ids if self.cid[o] != ci and o != sib and near(self.samples[o])]
            inner = [o for o in segs if self.cid[o] != ci and o != sib and near(self.samples[o])]
            reach = KEEP + 2 * OFF + 1.0
            oth = Others([(self.samples[o], self.cid[o]) for o in fixed], q0[::4], reach)
            oth1 = Others([(self.samples[o][::2], self.cid[o]) for o in fixed], q0[::4], reach)
            ss, req = self.requirement(e)
            level = want if (kmh and have < want) else (have if have else 100)
            ci_, s0_, s1_ = self.span[e]
            bore = None
            if self.liner is not None and self.cv.in_bore(ci_, s0_, s1_):     # the liner as loose as a bore's fit
                bore = max(TUN_LINER, self.liner(self.curve(e, self.pose0)))
            info[e] = dict(want=want, have=have, kmh=kmh, ci=ci, T=cap_deg(level) + 0.5 - MARGIN,
                           capped=bool(kmh and have < want), off=max(OFF, float(lat0.max())), bore=bore,
                           hgt=max(HEIGHT, float(np.abs(h0).max())), req=(ss, req), oth=oth, oth1=oth1, inner=inner,
                           fixed=fixed,
                           m=max(12, int(S[e]["_length"] / 1.0) + 1))
        return dict(targets=targets, units=units, nodes=nodes, segs=segs, info=info,
                    sws=sorted(k for k, ns in units if len(ns) > 1))

    def others_of(self, e, info, qs, coarse=False):
        d = info[e]
        fixed = d["oth1"] if coarse else d["oth"]
        return fixed + Others([(qs[o], self.cid[o]) for o in d["inner"]]) if d["inner"] else fixed

    def leg_gap(self, pose, k, at=None):
        """A switch's two legs (as the game decodes them, from the merge) at its frog: the plan distance from leg a's
        centre, `at` m out (the merge's frog), to leg b's centre line."""
        r0 = self.sw0[k]
        a, b = r0["legs"]
        Pa, Pb = self.curve(a, pose), self.curve(b, pose)
        if self.S[a]["a"] != k:
            Pa = Pa[::-1]
        if self.S[b]["a"] != k:
            Pb = Pb[::-1]
        tab = geom.arc_table(Pa)
        d = r0["frog"] if at is None else at
        pa = geom.bez(Pa, geom.t_at(Pa, np.array([d]), tab))
        qb = geom.bez(Pb, np.linspace(0.0, 1.0, 121))
        D, _ = _project(pa, qb[:-1], qb[1:])
        return float(np.sqrt(D.min()))

    def frog_band(self, k):
        """(the legs' gap at the frog, the most it may change): FROG m along the legs, at their rate of parting."""
        if k not in self._bands:
            r0 = self.sw0[k]
            g0 = self.leg_gap(self.pose0, k)
            rate = (self.leg_gap(self.pose0, k, r0["frog"] + 1.0) - self.leg_gap(self.pose0, k, max(0.5, r0["frog"] - 1.0))) / \
                (r0["frog"] + 1.0 - max(0.5, r0["frog"] - 1.0))
            self._bands[k] = (g0, 0.7 * FROG * max(rate, 1e-3))
        return self._bands[k]

    def lm(self, pb, x, w, reg=0.02):
        units, segs, info = pb["units"], pb["segs"], pb["info"]
        nvar = len(x)
        flexed = [k for k, ns in units if FLEX and len(ns) > 1 and k in self.sw0 and self.sw0[k]["builds"]]
        by_var, regs = [], []
        for o, (k, ns) in zip(self.slots(units), units):
            touched = sorted({e for n in ns for e in self.at[n]})
            if len(ns) == 1 or not FLEX:
                by_var += [touched, touched]
                regs += [reg, reg]
            else:
                fr = [("frog", k)] if k in flexed else []
                by_var += [touched + fr] * 2 + [sorted(self.at[ns[1]]) + fr] * 2 + [sorted(self.at[ns[2]]) + fr] * 2
                regs += [reg, reg] + [10 * reg] * 4
        regs = np.array(regs)
        keys = list(segs) + [("frog", k) for k in flexed]

        def blocks(pose, which, oths, active=None):
            out = {}
            for e in which:
                if isinstance(e, tuple):
                    g0, band = self.frog_band(e[1])
                    out[e] = np.array([w * 3.0 * max(0.0, abs(self.leg_gap(pose, e[1]) - g0) - band) / band])
                    continue
                d = info[e]
                P = self.curve(e, pose)
                f = fifths(P)
                q = geom.bez(P, np.linspace(0.0, 1.0, d["m"] + 1))
                lat, dh, sq = self.line(e).project(q)
                need = np.interp(sq, d["req"][0], d["req"][1])
                if active is None:
                    now = oths[e].dist(q, d["ci"])
                else:       # a Jacobian's small step: the points near their limit, linearised about the last state
                    now = np.full(len(q), np.inf)
                    m, now0, nv, q0 = active[e]
                    if m.any():
                        now[m] = now0[m] + np.sum(nv[m] * (q[m] - q0[m])[:, [0, 2]], axis=1)
                out[e] = np.concatenate([(1.0 if d["capped"] else w) * np.maximum(f - d["T"], 0.0),
                                         w * 10.0 * np.maximum(lat - (d["off"] - 0.03), 0.0),
                                         w * 10.0 * np.maximum(np.abs(dh) - (d["hgt"] - 0.01), 0.0),
                                         w * 10.0 * np.maximum(need + 0.03 - now, 0.0)])
            return out

        def state(x):
            pose = self.apply(self.pose, units, x)
            qs = {e: self.curve_points(e, pose, step=1.0) for e in segs}
            oths = {e: self.others_of(e, info, qs, coarse=True) for e in segs}
            B = blocks(pose, keys, oths)
            r = np.concatenate([B[e] for e in keys] + [regs * x])
            return oths, B, r, float(r @ r), pose

        def near_limit(pose, oths):
            out = {}
            for e in segs:
                d = info[e]
                q = geom.bez(self.curve(e, pose), np.linspace(0.0, 1.0, d["m"] + 1))
                sq = self.line(e).project(q)[2]
                now, nv = oths[e].dist(q, d["ci"], nearest=True)
                out[e] = (now < np.interp(sq, d["req"][0], d["req"][1]) + 0.5, now, nv, q)
            return out
        oths, B, r, cost, pose = state(x)
        at, o = {}, 0
        for e in keys:
            at[e] = (o, o + len(B[e])); o += len(B[e])
        lam, h = 1e-2, 1e-3
        for it in range(LM_ITER):
            if cost < 1e-12:
                break
            J = np.zeros((len(r), nvar))
            act = near_limit(pose, oths)
            for i in range(nvar):
                xi = x.copy(); xi[i] += h
                Bi = blocks(self.apply(self.pose, units, xi), by_var[i], oths, act)
                for e, v in Bi.items():
                    J[at[e][0]:at[e][1], i] = (v - B[e]) / h
                J[o + i, i] = regs[i]
            g, A = J.T @ r, J.T @ J
            improved, dx = False, 0.0
            for _ in range(10):
                step = -np.linalg.solve(A + lam * (np.diag(np.diag(A)) + 1e-6 * np.eye(nvar)), g)
                xn = self.clip(units, x + step)
                st = state(xn)
                if st[3] < cost:
                    dx = float(np.abs(xn - x).max()) if st[3] < cost * 0.999 else 0.0
                    x, (oths, B, r, cost, pose) = xn, st
                    lam = max(lam / 3, 1e-7)
                    improved = True
                    break
                lam *= 4
            if DEBUG:
                print("   lm it %d cost %.6g lam %.3g improved %s dx %.2g" % (it, cost, lam, improved, dx))
            if not improved or dx < 1e-5:
                break
        return x

    def turned(self, n):
        """How far node n has turned from the merge's heading so far, degrees."""
        return (self.pose[n][2] - self.pose0[n][2] + 180.0) % 360.0 - 180.0

    def clip(self, units, x):
        """x within the moves' bounds; no node turned more than TURN from the merge's heading, over every problem."""
        x = x.copy()
        for o, (k, ns) in zip(self.slots(units), units):
            x[o] = min(OFF, max(-OFF, x[o]))
            t = self.turned(k)
            x[o + 1] = min(TURN - t, max(-TURN - t, x[o + 1]))
            if FLEX and len(ns) > 1:
                x[o + 2:o + 6:2] = np.clip(x[o + 2:o + 6:2], -0.5, 0.5)
                for j, f in enumerate(ns[1:3]):
                    t = self.turned(f) + x[o + 1]
                    x[o + 3 + 2 * j] = min(TURN - t, max(-TURN - t, x[o + 3 + 2 * j]))
        return x

    def exact(self, pb, x):
        """The problem's segments as the game reads them after move x (rounded as written): per segment its limit,
        degrees and fit, and the rules it breaks; and the switches' faults."""
        segs, info = pb["segs"], pb["info"]
        pose = self.rounded(self.apply(self.pose, pb["units"], x), pb["nodes"])
        qs = {e: self.curve_points(e, pose) for e in segs}
        res = {}
        for e in segs:
            d = info[e]
            P = self.curve(e, pose)
            deg, fif = geom.game_degrees(P)
            q = qs[e]
            lat, dh, sq = self.line(e).project(q)
            now = self.others_of(e, info, qs).dist(q, d["ci"])
            need = np.interp(sq, d["req"][0], d["req"][1])
            bad = []
            if float(lat.max()) > d["off"] + 1e-6:
                bad.append("off DV's line %.2f m" % float(lat.max()))
            if float(np.abs(dh).max()) > d["hgt"] + 1e-6:
                bad.append("height off %.3f m" % float(np.abs(dh).max()))
            if np.any(now < need - 0.002):     # 2 mm: the written poses' rounding, and sampling
                j = int(np.argmin(now - need))
                bad.append("clearance %.2f m, needs %.2f" % (now[j], need[j]))
            if d["bore"] is not None and self.liner(P) > d["bore"] + 1e-6:
                bad.append("tunnel liner %.2f m off" % self.liner(P))
            p = self.posted(geom.posting_degrees(P), d["kmh"])
            if (p < d["have"]) if d["have"] else (p != 0):
                bad.append("limit %d -> %d" % (d["have"], p))
            res[e] = dict(posted=p, deg=deg, fifths=fif, off=float(lat.max()), h=float(np.abs(dh).max()),
                          clear=float(now.min()), bad=bad, P=P)
        # and the other way: track that stays, against the moved curves (where a segment's end meets a moved one)
        for o in sorted({o for e in segs for o in info[e]["fixed"]}):
            co = self.cid[o]
            near = [e for e in segs if o in info[e]["fixed"] and self.span[e][0] != co and e != self.sibling.get(o)]
            if not near:
                continue
            q = self.samples[o]
            now = Others([(qs[e], self.span[e][0]) for e in near]).dist(q, co)
            if not np.any(now < KEEP):
                continue
            if o in self.span:
                ss, req = self.requirement(o)
                need = np.interp(self.line(o).project(q)[2], ss, req)
            else:       # a turntable stub (no DV line of its own): what it had from these, at most KEEP, less SLACK
                had = Others([(self.samples0[e], self.span[e][0]) for e in near]).dist(self.samples0[o], co)
                need = np.minimum(had, KEEP) - SLACK
            if np.any(now < need - 0.002):     # 2 mm: the written poses' rounding, and sampling
                j = int(np.argmin(now - need))
                e = min(near, key=lambda e: float(Others([(qs[e], self.span[e][0])]).dist(q[j:j + 1], co)[0]))
                res[e]["bad"].append("clearance %.2f m from %s, needs %.2f" % (now[j], o, need[j]))
        return res, self.switch_bad(pose, pb["sws"]) if pb["sws"] and np.any(x) else []

    def gain(self, pb, res):
        return sum(max(0, res[e]["posted"] - pb["info"][e]["have"]) for e in pb["segs"] if pb["info"][e]["kmh"])

    def solve(self, targets, units, rounds=2):
        touched = sorted({e for _, ns in units for n in ns for e in self.at[n]})
        targets = sorted(set(targets) | {e for e in touched if e in self.span and self.need(e)[2]
                                         and self.need(e)[1] < self.need(e)[0]})
        pb = self.setup(targets, units)
        if pb is None:
            return dict(kept=False, why=["touches a turntable stub"])
        x = np.zeros(self.nvars(units))
        best, last = None, None
        for w in (3.0, 30.0):
            x = self.lm(pb, x, w)
            res, swbad = self.exact(pb, x)
            last = (x, res, swbad)
            if not swbad and not any(res[e]["bad"] for e in pb["segs"]):
                if self.gain(pb, res) > 0:
                    best = (x, res)
                break
            for a in (0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2):   # scaled back toward no move
                ra, sa = self.exact(pb, a * x)
                if not sa and not any(ra[e]["bad"] for e in pb["segs"]) and self.gain(pb, ra) > 0:
                    best = (a * x, ra)
                    break
            if best:
                break
        if best is None and rounds > 1 and last is not None:
            # solved again without the units round the segments that broke a rule
            x, res, swbad = last
            badsegs = {e for e in pb["segs"] if res[e]["bad"]}
            badsw = {b.split()[1] for b in swbad}
            keep = [(k, ns) for k, ns in units
                    if not (k in badsw or any(e in badsegs for n in ns for e in self.at[n]))]
            if keep and len(keep) < len(units):
                sub = self.solve(targets, keep, rounds - 1)
                if sub["kept"]:
                    return sub
        if best is None:
            x, res, swbad = last
            why = sorted({b for e in pb["segs"] for b in res[e]["bad"]} | set(swbad))
            if not why:
                why = ["no limit raised (%s)" % (", ".join(self.binding(pb, x, res)) or "nothing at its limit")]
            return dict(kept=False, why=why, best={t: dict(have=pb["info"][t]["have"], want=pb["info"][t]["want"],
                                                           could=res[t]["posted"], degrees=res[t]["deg"], fifths=res[t]["fifths"])
                                                   for t in targets if t in res})
        x, res = best
        got = {e: res[e]["posted"] for e in pb["segs"]}
        for a in (0.5, 0.6, 0.7, 0.8, 0.9):       # shrunk toward no move while every limit reached holds
            ra, sa = self.exact(pb, a * x)
            if not sa and not any(ra[e]["bad"] for e in pb["segs"]) and all(ra[e]["posted"] >= got[e] for e in pb["segs"]):
                x, res = a * x, ra
                break
        return dict(kept=True, x=x, pb=pb, res=res, gain=self.gain(pb, res))

    def binding(self, pb, x, res):
        """What holds a move that raises nothing: the rules within reach of their limits there."""
        out = set()
        info = pb["info"]
        pose = self.rounded(self.apply(self.pose, pb["units"], x), pb["nodes"])
        qs = {e: self.curve_points(e, pose) for e in pb["segs"]}
        for e in pb["segs"]:
            d, r = info[e], res[e]
            if r["off"] > d["off"] - 0.08:
                out.add("off DV's line")
            if r["h"] > d["hgt"] - 0.02:
                out.add("height")
            if not d["capped"] and float(fifths(r["P"]).max()) > d["T"] - 0.15:
                out.add("a neighbour's limit")
            sq = self.line(e).project(qs[e])[2]
            if np.any(self.others_of(e, info, qs).dist(qs[e], d["ci"]) < np.interp(sq, d["req"][0], d["req"][1]) + 0.08):
                out.add("clearance")
        for o, (k, ns) in zip(self.slots(pb["units"]), pb["units"]):
            if abs(x[o]) > OFF - 0.02:
                out.add("a node shifted %.1f m" % OFF)
            if abs(self.turned(k) + x[o + 1]) > TURN - 0.02:
                out.add("a node turned %.0f deg" % TURN)
        return sorted(out)

    def commit(self, sol):
        pb = sol["pb"]
        for e in pb["segs"]:
            self.cur[e] = sol["res"][e]["posted"]
        self.pose = self.rounded(self.apply(self.pose, pb["units"], sol["x"]), pb["nodes"])
        for e in pb["segs"]:
            self.samples[e] = self.curve_points(e, self.pose)

    def write(self):
        """The moved poses into g, and every changed segment's figures as convert.finish computes them."""
        N, S = self.N, self.S
        moved = sorted(n for n in N if not (np.array_equal(self.pose[n][0], self.pose0[n][0])
                                             and self.pose[n][1:] == self.pose0[n][1:]))
        for n in moved:
            p, pitch, yaw = self.pose[n]
            N[n]["position"] = [round(float(v), ROUND) for v in p]
            N[n]["rotation"] = [round(pitch, ROUND), round(yaw, ROUND), 0.0]
        changed = sorted({e for n in moved for e in self.at[n]})
        for e in changed:
            s = S[e]
            P = self.curve(e, self.pose)
            deg, fif = geom.game_degrees(P)
            want, have, kmh = self.need(e)
            lat, dh, _ = self.line(e).project(self.curve_points(e, self.pose))
            p = self.posted(geom.posting_degrees(P), kmh)
            if p:
                s["speedLimit"] = p
            else:
                s.pop("speedLimit", None)
            s.update(_length=round(geom.length(P), 3), _degrees=deg, _fifths=fif, _curve_mph=round(geom.curve_mph(deg), 1),
                     _fit=[round(float(lat.max()), 4), round(float(np.abs(dh).max()), 4)], _moved=True)
            ci, s0, s1 = self.span[e]
            if self.liner is not None and self.cv.in_bore(ci, s0, s1):
                s["_liner"] = round(self.liner(P), 4)
        return moved, changed


def move_curves(cv, g, skip_tracks, liner=None, log=print):
    """Move curves so the game's caps reach DV's signs (the module's note). Changes g in place; returns the report.
    liner: convert.liner_drift, so a segment in a bore keeps its liner within TUN_LINER (or what it had)."""
    mv = Mover(cv, g, skip_tracks, liner, log)
    before = {sid: mv.need(sid) for sid in sorted(mv.S)}
    rows = []
    probs = [(k, t, u) for k in range(PASSES) for t, u in mv.problems()]
    for k, targets, units in probs:
        want, have, kmh = mv.need(targets[0])
        if have >= want:
            continue          # raised already, by a neighbour's move
        sol = mv.solve(targets, units)
        if k and not sol["kept"]:
            continue          # a second try that found nothing more: the first's row says why
        row = dict(targets=targets, units=[k for k, _ in units], kept=sol["kept"], round=k + 1)
        if sol["kept"]:
            mv.commit(sol)
            pb, res = sol["pb"], sol["res"]
            row["gain"] = sol["gain"]
            row["segments"] = {e: dict(mph=[pb["info"][e]["have"], res[e]["posted"]], dv_mph=pb["info"][e]["want"],
                                       degrees=res[e]["deg"], off_dv=round(res[e]["off"], 3))
                               for e in pb["segs"] if res[e]["posted"] != pb["info"][e]["have"]}
        else:
            row.update(why=sol["why"], best=sol.get("best"))
        rows.append(row)
        log("  move: %s: %s" % (", ".join(targets), ("+%d mph" % sol["gain"]) if sol["kept"] else
                                 "kept as is (%s)" % "; ".join(sol["why"])))
    moved, changed = mv.write()
    after = {sid: mv.need(sid) for sid in sorted(mv.S)}
    disp = [float(math.hypot(*(mv.pose[n][0] - mv.pose0[n][0])[[0, 2]])) for n in moved]
    turn = [abs((mv.pose[n][2] - mv.pose0[n][2] + 180.0) % 360.0 - 180.0) for n in moved]
    capped = lambda d: sorted(s for s, (w, h, k) in d.items() if k and h < w)
    return dict(problems=rows, unmovable=dict(sorted(mv.unmovable.items())), moved_nodes=moved, changed_segments=changed,
                displacement=dict(max=round(max(disp), 3) if disp else 0.0, mean=round(float(np.mean(disp)), 3) if disp else 0.0),
                turn=dict(max=round(max(turn), 3) if turn else 0.0, mean=round(float(np.mean(turn)), 3) if turn else 0.0),
                switches_moved=sorted(k for k in mv.units if k in set(moved)),
                switches_fixed=dict(sorted(mv.stuck.items())),
                capped_before=capped(before), capped_after=capped(after))
