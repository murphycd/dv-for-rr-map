"""Engine service at DV's loco services, for gen.py: a repair track with parts, and near it Railroader's own diesel
stand, water column and coaling tower on a track of their own, at each of DV's service stations, the way the base
game's engine services are built (nc-bryson Map.json: Alarka, Andrews, East Whittier): the repair track and the fuel
each have their own spans, so fuelling pays no repair wages and a fuel car unloading never holds the repair track.

DV marks a service station with PitStopStation objects (stations.json "pitstops", one a lane, 47 on the map), each
selling what its resource modules do (stations.json offers: repair, diesel, water, coal; DV's water and coal towers
are pitstops of their own). Pitstops within CLUSTER_M of each other are one station, and it builds what they sell
and nothing more: a repair track only where one repairs, a diesel stand, water column or coaling tower only for what
one sells, each placed nearest the pitstops selling it (within FAR_M); a station that repairs nothing has no repair
track and no parts, one with only water no industry. Where something DV sells finds no place, the report says why. Each gets two runs of track, switch to switch, near its
pitstops (within NEAR_M, else WIDE_M), neither a freight track (any of the refill's industries, loading tracks too),
the interchange, a museum stall, a found locomotive's track, main line (priority 1 and up), a bridge or tunnel, a run
with a diamond, one an earlier station took, nor the only way to other track (a loco under repair or a car
unloading would shut it in: Links.cut_off); runs end where they meet such track (IN_EDGE). A dead end (a buffer or a
turntable at one end) is preferred by NOT_DEAD_END m, as a repair track by THROUGH_M (the game repairs, and charges
for, every car standing on a repair span). A repair track is never the only way a train drives from other track to
the main line without reversing between a switch's legs (Drive.shut_in: a loco stands there for days), where any
run will do; a fuel track that is one is taken only where it holds more facilities. The two runs together mustn't
be the only way to other track (both held at once: a loco under repair, a car unloading fuel), add no track losing
its drivable way out to what the fuel run alone does, and each keeps a drivable way out with the other held.
- the repair track: the best such run (the museum's repair stall first) whose span is REPAIR_MIN m at least (the
  longest engine with its tender); the span is the run less IN_BUFFER m at a buffer, IN_PIT m at a turntable and the
  fouling point (FOUL_M from the other track, plus 1 m) at a switch, at most SPAN_MAX m of it centred on the
  pitstops; a span short of REPAIR_MIN reaches to IN_STALL m of a buffer or a pit to make it (a roundhouse stall).
  The fuel goes on another run than the repair track's: every repair run in the pool is tried with every fuel run
  before one run is split between them. Repair parts unload there, as in the base game;
- the fuel track: another such run (the water column's first), up to TRIES tried for one that takes diesel and
  water. Each facility is placed at whole metres along it on either side, nearest the pitstops, where its footprint
  (the prefab's own, read from the game's assets: FOOT) stays MARGIN m (the coaling tower, with its ladder cage up
  its outer side: TOWER_MARGIN) outside every other track's car envelope, GAP
  m from every switch stand, speed board and other facility, ALONG_GAP m along from another facility on the track,
  PROP_GAP m from scenery.py's props' masks, TT_GAP m off a turntable pit, where the longest engine it serves fits
  between the track's buffers and turntables one way round (END_REACH, END_MARGIN), off bridges and tunnels, on a
  stretch of its own track straight enough (STRAIGHT), and on DV ground that is dry and no steeper than FLAT m across
  it. The
  diesel and coal unloaders' span takes in the facilities and FUEL_PAD m either side, RUN_MIN m at least. A station
  with no such run, or no spot for one facility, goes without, and the report says so. The water column the pack
  already has (Main.rl's world probe, dv-water-column) counts as its station's column;
- beside a turntable lead: DV stands its water and coal towers on the roundhouse's one way in (HB, IMW, CW, MF). A
  lead is no span's (a loco under repair or a car unloading would shut the roundhouse in), but a water column or a
  coaling tower may stand beside it, placed by the same rules, where that is LEAD_GAIN m nearer DV's own than on the
  fuel track (_to_leads): a loco takes water or coal there for minutes, and the tower draws on the station's coal
  unloader on the fuel track's span.

Deterministic: same inputs, same stations, ids, spots, in the same order.

API: plan(...) -> [station]; check(...); Links, Drive; FOOT, ANGLES, fits_ends for the checks.
"""
import collections, math, re

import numpy as np

import common
import signs as signmod

PARTS_LOAD, DIESEL_LOAD, COAL_LOAD = "rr/repair-parts", "rr/diesel-fuel", "rr/coal"
CLUSTER_M = 200.0     # m: pitstops this near each other are one station
NEAR_M = 25.0         # m from a pitstop: where its service track is looked for first
WIDE_M = 60.0         # m: and then, when nothing within NEAR_M will do
FAR_M = 150.0         # m: how far a repair track is looked for when no run within WIDE_M will do
SOFT = 10.0           # m added to a DV loading track's distance, as a fuel track
RUN_MIN = 25.0        # m: the least span a service track may have (a road locomotive and some)
REPAIR_MIN = 32.0     # m: the least repair span: the longest engine and tender, the B-65's 31.7 m with couplers
IN_STALL = 1.0        # m a repair span may come to a buffer or a turntable pit when it needs to for REPAIR_MIN
TRIES = 8             # fuel tracks tried a station, nearest first, for one that takes diesel and water
FUEL_PAD = 10.0       # m of the fuel track either side of its facilities in the fuel unloaders' span
LEAD_GAIN = 5.0       # m nearer its pitstops a water column or coaling tower must stand beside a turntable lead
FUEL_WINDOW = 45.0    # m: the stretch of a repair track's own run its fuel may take, when no other run will
SPLIT_GAP = 5.0       # m between the repair span and the fuel span on one run
# m a locomotive taking a facility's load reaches past its anchor, (toward the engine's front, toward the far end of
# the tender or the diesel's other end): the most of any base game engine. A facility stands where the longest fits
# one way round or the other between its track's buffers and turntable pits, END_MARGIN m to spare (off the
# turntable's bridge, short of the buffer). Each prefab's Loader (CarLoadTargetLoader) stands over the track at the
# anchor (resources.assets: the stand's, column's and tower's Loader at x 0, z 0), and fills a car whose LoadTarget
# is within both radii of it. The targets, from the base game's Definitions.json: a diesel's is near its middle
# (SD7, 17.4 m, at -0.14: 8.84 m to an end, 9.34 with half a coupler gap); a steam engine's coal and water ones are
# on its tender (2-8-4 B65: tender 13.7 m, coal at +3.09 toward the engine, water at -4.85, engine 16.0 m, 1.5 m of
# gaps: 21.3 m from the coal target to the engine's front and 10.4 to the tender's back, 29.2 and 2.5 from the
# water target).
END_REACH = {"diesel-fueling-stand": (9.4, 9.4), "water-column": (29.2, 2.5), "coaling-tower-wooden": (21.3, 10.5)}
END_MARGIN = 3.0


def fits_ends(builtin, d0, d1):
    """Whether the longest engine taking builtin's load fits between ends d0 and d1 m off its anchor (None: no buffer
    or pit that way), one way round or the other."""
    f, r = (x + END_MARGIN for x in END_REACH[builtin])
    d0 = math.inf if d0 is None else d0
    d1 = math.inf if d1 is None else d1
    return (d0 >= f and d1 >= r) or (d0 >= r and d1 >= f)
THROUGH_M = 50.0      # m added to a through run's distance as a repair track (dead ends looked for to WIDE_M + this)
ALONG_GAP = 5.0       # m along the track between two facilities' anchors (not side by side across it)
SPAN_MAX = 100.0      # m: the most
NOT_DEAD_END = 5.0    # m added to a through track's distance from the pitstops
IN_BUFFER, IN_PIT, IN_OPEN = 3.0, 5.0, 10.0
IN_EDGE = 10.0        # m kept from where the run goes on into a freight track, a found locomotive's or the museum's
FOUL_M = 3.6          # m between track centres at a switch's fouling point (tools/tables/build.py CLEAR_M)
MARGIN = 1.0          # m from a facility's footprint to another track's car body (signs.CAR_HALF from its centre)
TOWER_MARGIN = 2.0    # m, the same for the coaling tower: 17.5 m tall, its ladder cage on the mesh's outer face
                      # (z -7.48) stood 1.0 m from a boxcar on the next track at CW, a hand's width seen from a cab
STAND_MARGIN = 1.5    # m, the same for the diesel stand's pad (3.2 by 4.5 m of concrete beside its track)
# Steep: a car with no brakes on rolls away on a slight grade (the game's resistance at a standstill holds it on about
# (1.3 + 29 / short tons) / 20 %, 0.065 to 0.08% for a loaded car or a locomotive), a handbrake holds it on far more.
# The plan doesn't pick spans by grade (the README tells players to set a handbrake); check only fails a repair or
# fuel span steeper than STEEP anywhere on it: the rise over STEEP_BASE m of rail, from each segment's curve as the
# game builds it, 1 m apart, and reports every span's steepest.
STEEP = 0.01          # 1%
STEEP_BASE = 10.0
# The passenger line's legs as the game routes them (gen.py leg_routes): a station takes a run on one last, a repair
# track only where no other run within FAR_M will do, a fuel track AVOID_M m further than its distance.
AVOID_M = 500.0
OWN_CLEAR = 1.0       # m from a facility's footprint to its own track's centre line (the stand's base is 1.34 m out)
GAP = 1.5             # m from a facility to a switch stand, a speed board or another facility
PROP_GAP = 1.0        # m from a facility to a scenery prop's mask (its foundation and blend)
TT_GAP = 3.0          # m from a facility to a turntable's pit
STRAIGHT = {"diesel-fueling-stand": 300.0, "coaling-tower-wooden": 300.0, "water-column": 150.0}   # least radius, m
FLAT = 3.0            # m: the most DV's ground may vary under a facility
SEA, DRY = 110.0, 0.5
GROUND_DOWN, GROUND_UP = 1.5, 0.5   # m: DV's ground under a facility, at most this far under its track's rails or over
HIGH_M = 6.0          # m: track this far above or below a facility's anchor doesn't meet it

# Each builtin's footprint in its own frame (x right, z forward, metres), from the game's assets (the prefab's base,
# pad or body and colliders; the water column's arm where it rests, along the track; the arms and the chute swing
# out over the served track above the cars): x0, x1, z0, z1.
FOOT = {"diesel-fueling-stand": (1.30, 4.50, -2.25, 2.25),
        "water-column": (-2.50, 1.20, -4.20, -1.80),
        "coaling-tower-wooden": (-2.55, 7.00, -7.50, -1.60)}
# The anchor angles that stand it right (first) or left of the track seen along the anchor's facing.
ANGLES = {"diesel-fueling-stand": (0.0, 180.0), "water-column": (270.0, 90.0), "coaling-tower-wooden": (270.0, 90.0)}
# Each station's industry storage and unloading rates, the base game's (Alarka Engine Service).
# Parts: 100,000 lb of room, the 50 T the game shows (short tons, 2,000 lb), starting at Main.rl's partsStart (15,000 lb,
# 7.5 T; the user's call: Main.rl fillParts sets each station's store once a save, from Scripts/Tables.json partsFull,
# its room: the game's own start is a quarter of the store, IndustryUnloader.Initialize, and the map has no
# starting-storage field).
STORAGE = {"parts": 100000.0, "diesel": 16000.0, "coal": 300000.0}
RATE = {"parts": 200000.0, "diesel": 32000.0, "coal": 10000000.0}
LOADS = {"parts": PARTS_LOAD, "diesel": DIESEL_LOAD, "coal": COAL_LOAD}
FACILITY = {"diesel": "diesel-fueling-stand", "water": "water-column", "coal": "coaling-tower-wooden"}
# Each unloader's component key in a station's industry. The parts unloader shares the repair track's name and spans,
# as the base game's do (Alarka's "rip-parts", Andrews' "rip-parts"), so its key must sort after "repair": the game
# keeps an industry's components in key order (IndustryDTO.components, an OrdinalSortedDictionary), and the car
# inspector's Repair Destination menu takes the first component of each name (Industry.UniqueVisibleComponents), so
# a "parts" key put the unloader first and left no repair track to offer.
COMPONENT = {"parts": "repair-parts", "diesel": "diesel", "coal": "coal"}


def rect_of(builtin, pos, yaw):
    """The footprint as (centre x, centre z, half x, half z, yaw radians) in world (scenery.rect_distance's form)."""
    x0, x1, z0, z1 = FOOT[builtin]
    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    return (pos[0] + cx * c + cz * s, pos[2] - cx * s + cz * c, (x1 - x0) / 2, (z1 - z0) / 2, math.radians(yaw))


def rect_distance(px, pz, r):
    """Distance from points to a rotated rectangle (0 inside)."""
    cx, cz, hx, hz, yaw = r
    c, s = math.cos(yaw), math.sin(yaw)
    dx, dz = np.asarray(px, dtype=float) - cx, np.asarray(pz, dtype=float) - cz
    lx, lz = dx * c - dz * s, dx * s + dz * c
    return np.hypot(np.maximum(np.abs(lx) - hx, 0.0), np.maximum(np.abs(lz) - hz, 0.0))


def rect_grid(r, step=0.5):
    cx, cz, hx, hz, yaw = r
    u = np.linspace(-hx, hx, max(2, int(math.ceil(2 * hx / step)) + 1))
    v = np.linspace(-hz, hz, max(2, int(math.ceil(2 * hz / step)) + 1))
    U, V = np.meshgrid(u, v)
    c, s = math.cos(yaw), math.sin(yaw)
    return (cx + U * c + V * s).ravel(), (cz - U * s + V * c).ravel()


def rect_gap(r1, r2):
    """About the least distance between two rectangles (each one's edge points against the other)."""
    a = rect_distance(*rect_grid(r1), r2).min()
    b = rect_distance(*rect_grid(r2), r1).min()
    return float(min(a, b))


class Runs:
    """The pack's track split at switches, buffers and turntable pits, and where a track a station may not take
    (exclude) runs on into one it may: each run a chain of segments."""

    def __init__(self, gs, gn, pits, exclude=()):
        self.gs, self.gn, self.pits, self.exclude = gs, gn, pits, set(exclude)
        self.at = collections.defaultdict(list)
        for sid in sorted(gs):
            s = gs[sid]
            self.at[s["a"]].append(sid)
            self.at[s["b"]].append(sid)
        self.of = {}

    def end_kind(self, n):
        if isinstance(n, tuple):
            return n[0]
        if n in self.pits:
            return "pit"
        k = len(self.at[n])
        return "buffer" if k == 1 else "switch" if k >= 3 else "open" if k != 2 else None

    def run(self, sid):
        """(start node, chain, end node, start kind, end kind) of the run holding sid, chain from start."""
        if sid in self.of:
            return self.of[sid]
        ends = []
        for n0 in (self.gs[sid]["a"], self.gs[sid]["b"]):
            n, prev, path = n0, sid, []
            while self.end_kind(n) is None:
                nxt = [x for x in self.at[n] if x != prev][0]
                if nxt == sid:          # a loop
                    break
                if (nxt in self.exclude) != (sid in self.exclude):
                    n = ("edge", n)
                    break
                path.append(nxt)
                prev = nxt
                s = self.gs[nxt]
                n = s["b"] if s["a"] == n else s["a"]
            ends.append((n, path))
        (na, pa), (nb, pb) = ends
        chain = list(reversed(pa)) + [sid] + pb
        if (self.end_kind(nb), str(nb)) < (self.end_kind(na), str(na)):    # one orientation, whichever sid found it
            chain, na, nb = list(reversed(chain)), nb, na
        ka, kb = self.end_kind(na), self.end_kind(nb)
        na, nb = (na[1] if isinstance(na, tuple) else na), (nb[1] if isinstance(nb, tuple) else nb)
        out = (na, chain, nb, ka, kb)
        for x in chain:
            self.of[x] = out
        return out


def chain_at(S, chain, start, d):
    """(segment, metres from its 'a' end, end entered by, metres from that end) at d m along chain from node start."""
    n, run = start, 0.0
    for sid in chain:
        s = S[sid]
        end = "a" if s["a"] == n else "b"
        L = s["_length"]
        if run + L >= d or sid == chain[-1]:
            x = min(max(d - run, 0.0), L)
            return sid, (x if end == "a" else L - x), end, x
        run += L
        n = s["b"] if end == "a" else s["a"]


def run_samples(T, S, chain, start):
    """The run's track samples in order from start: (sample indices, metres along the chain)."""
    idx, along, n, run = [], [], start, 0.0
    for sid in chain:
        s = S[sid]
        i = T.idx[sid]
        lo, hi = int(T.start[i]), int(T.start[i + 1])
        k = np.arange(lo, hi)
        L = T.curve(sid)[2]
        d = T.D[lo:hi]
        if s["a"] != n:
            k, d = k[::-1], L - d[::-1]
        idx.append(k)
        along.append(run + d * (S[sid]["_length"] / max(L, 1e-9)))
        run += S[sid]["_length"]
        n = s["b"] if s["a"] == n else s["a"]
    return np.concatenate(idx), np.concatenate(along)


def cells(T, x, z, r):
    """Track sample indices in the grid cells that cover the square of half side r round (x, z)."""
    c = T.cell
    out = [T.grid[(i, j)] for i in range(int((x - r) // c), int((x + r) // c) + 1)
           for j in range(int((z - r) // c), int((z + r) // c) + 1) if (i, j) in T.grid]
    return np.sort(np.concatenate(out)) if out else np.zeros(0, dtype=int)


def others_near(T, own, x, z, y, r):
    """Track samples within r m (plan, a square) of (x, z), within HIGH_M of height y, not on the segments in own;
    and those on own."""
    k = cells(T, x, z, r)
    k = k[(np.abs(T.X[k] - x) <= r) & (np.abs(T.Z[k] - z) <= r)]
    mine = np.isin(T.SI[k], own)
    other = k[~mine]
    return other[np.abs(T.Y[other] - y) < HIGH_M], k[mine]


def foul_inset(T, S, chain, start, from_start):
    """Metres in from the run's end (start, or the far end) to where it stands FOUL_M from every other track, + 1."""
    own = np.array([T.idx[s] for s in chain])
    idx, along = run_samples(T, S, chain, start)
    total = sum(S[s]["_length"] for s in chain)
    order = range(len(idx)) if from_start else range(len(idx) - 1, -1, -1)
    near, _ = others_near(T, own, float(np.mean(T.X[idx])), float(np.mean(T.Z[idx])), float(np.mean(T.Y[idx])),
                          total / 2 + 20.0)
    if not len(near):
        return IN_OPEN
    P = np.stack([T.X[near], T.Z[near]], 1)
    for j in order:
        k = idx[j]
        if np.min(np.hypot(P[:, 0] - T.X[k], P[:, 1] - T.Z[k])) >= FOUL_M:
            d = along[j] if from_start else total - along[j]
            return float(d) + 1.0
    return total


def clusters(pits):
    """Pitstops (game x, y, z) in stations: greedy, in (x, z) order; each joins the first station within CLUSTER_M."""
    out = []
    for p in sorted(pits, key=lambda p: (round(p[0], 2), round(p[2], 2))):
        for c in out:
            if any(math.hypot(p[0] - q[0], p[2] - q[2]) <= CLUSTER_M for q in c):
                c.append(p)
                break
        else:
            out.append([p])
    return out


class Links:
    """The pack's track as a graph, a turntable joining all its nodes: which segments are the only way to other
    track."""

    def __init__(self, gs, tt_groups=()):
        self.adj = collections.defaultdict(list)
        for sid in sorted(gs):
            a, b = gs[sid]["a"], gs[sid]["b"]
            self.adj[a].append((b, sid))
            self.adj[b].append((a, sid))
        for g in tt_groups:
            g = sorted(g)
            for n in g[1:]:
                self.adj[g[0]].append((n, None))
                self.adj[n].append((g[0], None))
        self.memo = {}

    def cut_off(self, segs):
        """With segs gone, the nodes that no longer reach the rest: 0 when every node they met that has other track
        still reaches every other such node, else the count in the parts cut off. A part that is only the rest of a
        dead end (no switch, no turntable in it) doesn't count: no other track is shut in."""
        key = tuple(sorted(segs))
        if key in self.memo:
            return self.memo[key]
        drop = set(segs)
        ends = sorted({n for n, links in self.adj.items() for _, sid in links if sid in drop
                       and any(s not in drop for _, s in links)})
        parts = []
        left = set(ends)
        while left:
            n0 = min(left)
            seen, st, other = {n0}, [n0], False
            while st:
                x = st.pop()
                if len(self.adj[x]) >= 3 or any(sid is None for _, sid in self.adj[x]):
                    other = True
                for y, sid in self.adj[x]:
                    if sid not in drop and y not in seen:
                        seen.add(y)
                        st.append(y)
            parts.append((len(seen), other))
            left -= seen
        parts.sort()
        out = sum(n for n, other in parts[:-1] if other)
        self.memo[key] = out
        return out


class Drive:
    """The pack's track as a train drives it: through a switch only from its points to a leg or back (never leg to
    leg), round a turntable between any of its tracks. Which track loses every way to the main line (priority 1 and
    up) with some segments held, that had one: Links.cut_off joins two legs of a switch, so a track whose only way
    out is through a held span and a reversal on the far side of a switch passes it."""

    def __init__(self, gs, gn, tt_groups=()):
        self.gs = gs
        at = collections.defaultdict(list)
        side = {}
        for sid in sorted(gs):
            s = gs[sid]
            P = np.asarray(common.curve(gn, s))
            for e, (p0, p1) in (("a", (P[0], P[1])), ("b", (P[3], P[2]))):
                f = np.asarray(common.geom.forward_of(*gn[s[e]]["rotation"][:2]))
                side[(sid, e)] = 1 if float(np.dot(p1 - p0, f)) >= 0 else -1
                at[s[e]].append((sid, e))
        tt = {}
        for g in tt_groups:
            for n in g:
                tt[n] = sorted(g)
        # a state (sid, e): on sid, heading out through its end e
        self.succ = collections.defaultdict(list)
        for sid in sorted(gs):
            for e in ("a", "b"):
                n = gs[sid][e]
                nxt = [(o, oe) for o, oe in at[n] if o != sid and side[(o, oe)] == -side[(sid, e)]]
                for n2 in tt.get(n, ()):
                    nxt += [(o, oe) for o, oe in at[n2] if o != sid]
                self.succ[(sid, e)] = sorted({(o, "b" if oe == "a" else "a") for o, oe in nxt})
        self.pred = collections.defaultdict(list)
        for st, outs in sorted(self.succ.items()):
            for o in outs:
                self.pred[o].append(st)
        self.main = sorted(sid for sid in gs if gs[sid].get("priority", 0) >= 1)
        self.links = Links(gs, tt_groups)
        self.base = self._out(set())
        self.memo = {}

    def _out(self, drop):
        """Segments, not in drop, from which a train reaches the main line one way or the other."""
        seen = set()
        st = [(sid, e) for sid in self.main if sid not in drop for e in ("a", "b")]
        seen.update(st)
        while st:
            x = st.pop()
            for y in self.pred[x]:
                if y not in seen and y[0] not in drop:
                    seen.add(y)
                    st.append(y)
        return {sid for sid, _ in seen}

    def shut_in(self, segs):
        """With segs held, the segments that had a drivable way to the main line and have none, in parts that hold a
        switch or meet a turntable (the rest of a dead end past a span doesn't count, as in Links.cut_off)."""
        key = tuple(sorted(segs))
        if key in self.memo:
            return self.memo[key]
        drop = set(segs)
        lost = self.base - self._out(drop) - drop
        adj = self.links.adj
        count, left = 0, set(lost)
        while left:
            s0 = min(left)
            part, st, other = {s0}, [s0], False
            while st:
                x = st.pop()
                for n in (self.gs[x]["a"], self.gs[x]["b"]):
                    if len(adj[n]) >= 3 or any(sid is None for _, sid in adj[n]):
                        other = True
                    for _, y in adj[n]:
                        if y is not None and y in left and y not in part:
                            part.add(y)
                            st.append(y)
            if other:
                count += len(part)
            left -= part
        self.memo[key] = count
        return count

    def exits(self, segs, held):
        """Whether a train on segs (one run) still drives to the main line, one way or the other, with held taken."""
        key = ("out",) + tuple(sorted(held))
        if key not in self.memo:
            self.memo[key] = self._out(set(held))
        return any(x in self.memo[key] for x in segs)


def along_of(T, S, chain, start, location):
    """Metres along the chain from start of an anchor location 'sid|end|x' (x in the pack's curve metres from end)."""
    sid, end, x = location.split("|")
    n, run = start, 0.0
    for s in chain:
        L = S[s]["_length"]
        if s == sid:
            d = float(x) * L / max(T.curve(s)[2], 1e-9)
            d = d if end == "a" else L - d
            return run + (d if S[s]["a"] == n else L - d)
        run += L
        n = S[s]["b"] if S[s]["a"] == n else S[s]["a"]
    return None


class Grades:
    """Where track is steep: each segment's stretches steeper than STEEP, and the stretches of a run a span may take
    (level)."""

    def __init__(self, gs, gn, lengths, stops=()):
        self.gs, self.gn, self.len, self.stops = gs, gn, lengths, set(stops)
        self.at = collections.defaultdict(list)
        for sid in sorted(gs):
            self.at[gs[sid]["a"]].append(sid)
            self.at[gs[sid]["b"]].append(sid)
        self._bad = {}

    def bad(self, sid):
        """sid's stretches steeper than STEEP over STEEP_BASE m, in metres from its a end (lengths' scale)."""
        if sid not in self._bad:
            p, _, d, L = common.sample(common.curve(self.gn, self.gs[sid]), 1.0)
            y, d = p[:, 1], d * (self.len[sid] / max(L, 1e-9))
            out = []
            if d[-1] < STEEP_BASE:
                if d[-1] > 0.5 and abs(y[-1] - y[0]) / d[-1] >= STEEP:
                    out.append((0.0, float(d[-1])))
            else:
                g = np.abs(np.interp(d + STEEP_BASE, d, y) - y) / STEEP_BASE
                for i in np.where((d + STEEP_BASE <= d[-1] + 1e-9) & (g >= STEEP))[0]:
                    a, b = float(d[i]), float(d[i]) + STEEP_BASE
                    if out and a <= out[-1][1]:
                        out[-1] = (out[-1][0], max(out[-1][1], b))
                    else:
                        out.append((a, b))
            self._bad[sid] = out
        return self._bad[sid]

    def steepest(self, sid):
        """The steepest grade on sid over STEEP_BASE m (or end to end when shorter)."""
        p, _, d, L = common.sample(common.curve(self.gn, self.gs[sid]), 1.0)
        y, d = p[:, 1], d * (self.len[sid] / max(L, 1e-9))
        if d[-1] < STEEP_BASE:
            return abs(y[-1] - y[0]) / max(d[-1], 1e-9)
        k = d + STEEP_BASE <= d[-1] + 1e-9
        return float(np.max(np.abs(np.interp(d[k] + STEEP_BASE, d, y) - y[k]))) / STEEP_BASE

    def beyond(self, node, chain, reach):
        """The nearest steep point within reach m of node over track off the chain (any way at a switch; not past a
        turntable's pit), or None."""
        best, stack, seen = None, [(node, 0.0)], set()
        while stack:
            n, d = stack.pop()
            if n in self.stops:
                continue
            for sid in self.at[n]:
                if sid in chain or (sid, n) in seen:
                    continue
                seen.add((sid, n))
                L, fwd = self.len[sid], self.gs[sid]["a"] == n
                for a, b in self.bad(sid):
                    x = d + (a if fwd else L - b)
                    if x < reach and (best is None or x < best):
                        best = x
                if d + L < reach:
                    stack.append((self.gs[sid]["b"] if fwd else self.gs[sid]["a"], d + L))
        return best

    def level(self, chain, start, reach=None):
        """[(lo, hi)] m along the chain from node start where a span may lie: none of it, nor reach m either side of
        it (on along any track past the chain's ends), steeper than STEEP."""
        reach = 0.0 if reach is None else reach
        forb, n, run, cs = [], start, 0.0, set(chain)
        for sid in chain:
            L, fwd = self.len[sid], self.gs[sid]["a"] == n
            for a, b in self.bad(sid):
                lo, hi = (run + a, run + b) if fwd else (run + L - b, run + L - a)
                forb.append((lo - reach, hi + reach))
            run += L
            n = self.gs[sid]["b"] if fwd else self.gs[sid]["a"]
        d = self.beyond(start, cs, reach)
        if d is not None:
            forb.append((-math.inf, reach - d))
        d = self.beyond(n, cs, reach)
        if d is not None:
            forb.append((run - (reach - d), math.inf))
        out, x = [], 0.0
        for a, b in sorted(forb):
            if a > x:
                out.append((x, min(a, run)))
            x = max(x, b)
            if x >= run:
                break
        if x < run:
            out.append((x, run))
        return [(a, b) for a, b in out if b > a]


ALL_OFFERS = ("coal", "diesel", "repair", "water")


def offers_of(p):
    """What a pitstop (game x, y, z[, offers]) sells, as stations.json's offers: all of it when not said."""
    return set(p[3]) if len(p) > 3 else set(ALL_OFFERS)


def _candidates(c, S, gs, gn, T, runs, links, drive, taken, exclude, soft, prefer, prefer_fuel, avoid, why,
                leads=None):
    """The runs within FAR_M of pitstops c a station may take, nearest first by key: [candidate]; why counts the
    others' reasons. leads (a list): gets the turntable leads among those, as candidates (lead True): runs with a
    turntable pit at one end that are the only way to it, which no span may take but a water column or a coaling
    tower may stand beside (_to_leads)."""
    near = {}
    for p in c:
        m = (np.abs(T.X - p[0]) <= FAR_M) & (np.abs(T.Z - p[2]) <= FAR_M)
        for k in np.where(m)[0]:
            d = math.hypot(T.X[k] - p[0], T.Z[k] - p[2])
            sid = T.segs[int(T.SI[k])]
            if d <= FAR_M and (sid not in near or d < near[sid]):
                near[sid] = d
    rows = {}
    for sid in sorted(near):
        na, chain, nb, ka, kb = runs.run(sid)
        key = tuple(chain)
        rows[key] = min(rows.get(key, (near[sid],))[0], near[sid]), na, chain, nb, ka, kb
    cands = []
    for key in sorted(rows):
        d, na, chain, nb, ka, kb = rows[key]
        pref = any(s.split(".")[0] in prefer for s in chain)
        if any(s in taken for s in chain):
            why["taken"] += 1
        elif any(s in exclude and s not in soft for s in chain) and not pref:
            why["freight, found loco, interchange or museum"] += 1
        elif any(gs[s].get("priority", 0) >= 1 for s in chain):
            why["main line"] += 1
        elif any(common.structure(gs[s]) for s in chain):
            why["bridge or tunnel"] += 1
        elif any(gn[n].get("isDiamond") for s in chain for n in (gs[s]["a"], gs[s]["b"])):
            why["diamond"] += 1
        elif "open" in (ka, kb):
            why["runs off the pack"] += 1
        elif links.cut_off(chain) and (leads is None or "pit" not in (ka, kb)):
            why["the only way to other track"] += 1
        else:
            lead = bool(links.cut_off(chain))
            total = sum(S[s]["_length"] for s in chain)
            ins = [IN_BUFFER if kind == "buffer" else IN_PIT if kind == "pit"
                   else max(IN_EDGE, foul_inset(T, S, chain, na, fs)) if kind == "edge"
                   else foul_inset(T, S, chain, na, fs) for kind, fs in ((ka, True), (kb, False))]
            lo, hi = ins[0], total - ins[1]
            if hi - lo < RUN_MIN:
                why["under %d m clear of its ends" % RUN_MIN] += 1
                continue
            idx, along = run_samples(T, S, chain, na)
            dp = np.min(np.stack([np.hypot(T.X[idx] - p[0], T.Z[idx] - p[2]) for p in c]), 0)
            dead = "buffer" in (ka, kb) or "pit" in (ka, kb)
            isoft = any(s in soft for s in chain)
            base = d + (0.0 if dead else NOT_DEAD_END) + (0.0 if d <= NEAR_M else WIDE_M) + (SOFT if isoft else 0.0)
            cands.append({"key": key, "base": round(base, 4), "d": d, "start": na, "chain": chain, "end": nb,
                          "ends": [ka, kb], "lo": lo, "hi": hi, "dead": dead, "d0": float(along[int(np.argmin(dp))]),
                          "near": idx[int(np.argmin(dp))], "soft": isoft,
                          "pref": pref, "prefFuel": any(s.split(".")[0] in prefer_fuel for s in chain),
                          "avoid": any(s in avoid for s in chain),
                          "shut": drive.shut_in(chain), "lead": lead})
            if lead:
                why["the only way to other track"] += 1
                leads.append(cands.pop())
    return cands


def plan(S, gs, gn, T, pits, stations, tt_nodes, turntables, exclude, prefer=(), fixed=(), stands=(), boards=(),
         props=(), ground=None, yards=None, named=None, prefer_fuel=(), tt_groups=(), soft=(), avoid=()):
    """The stations, in id order: [{id, yard, name, pits, track, chain, start, end, ends, lo, hi, metres, deadEnd,
    fuel: {track, chain, start, end, ends, lo, hi, metres} or None, facilities: [{kind, builtin, angle, location,
    position, rotation, rect, along, side}], missing: {kind: why}}]; chain..metres are the repair track's.
    S: the graph (DV coordinates, with _length); gs, gn, T: the pack's track in game coordinates; pits: DV pitstops
    in game coordinates, (x, y, z, offers) (offers_of: all of it when there are three); a station with no repair
    track has chain..metres None (track: its fuel track's); stations: {yard: station} (stations.json, DV "pos"); tt_nodes: the turntables' node ids;
    tt_groups: each turntable's node ids; turntables: [(x, z, radius)] game; exclude: segments no station may take;
    prefer: track ids (segment id prefix before the first '.') taken first within WIDE_M for the repair track;
    prefer_fuel: the same for the fuel track; fixed: facilities already placed [{kind, builtin, rect, segment,
    location}]; stands: [(x, y, z)]; boards: [(x, z)]; props: [(centre x, centre z, half x, half z, yaw radians)]
    game; ground: DV ground (x, z) -> height, DV coordinates; yards: the yards a station may belong to (default
    all); named: {track id: (industry id, name)} for a station whose repair track is that one (the museum's), outside
    the yards' numbering; soft: excluded segments a fuel track may take all the same, SOFT m further (DV's loading
    tracks, which the refill never bills to or from: a fuel unloader on one is no second repair track); avoid: segments
    of the passenger line's legs (AVOID_M)."""
    named = named or {}
    avoid = set(avoid)
    exclude = set(exclude)
    soft = set(soft)
    # main line, bridges and tunnels split runs the way excluded track does, and no station takes them
    hard = exclude | {s for s in gs if gs[s].get("priority", 0) >= 1 or common.structure(gs[s])}
    runs = Runs(gs, gn, set(tt_nodes), hard)
    links = Links(gs, tt_groups)
    drive = Drive(gs, gn, tt_groups)
    yards = sorted(yards or stations)
    office = {y: (stations[y]["pos"][0] + common.OFFSET[0], stations[y]["pos"][2] + common.OFFSET[2]) for y in yards}
    placed = [f["rect"] for f in fixed]
    taken = set()
    out = []
    for c in clusters(pits):
        cx, cz = float(np.mean([p[0] for p in c])), float(np.mean([p[2] for p in c]))
        yard = min(yards, key=lambda y: (math.hypot(cx - office[y][0], cz - office[y][1]), y))
        pts = [[round(p[0], 1), round(p[1], 1), round(p[2], 1)] for p in c]
        # what DV sells here (stations.json pitstops' offers): a repair track only where a pitstop repairs, a stand,
        # column or tower only for what one sells; each looked for from its own pitstops
        want = set().union(*(offers_of(p) for p in c))
        kinds = [k for k in ("water", "diesel", "coal") if k in want]
        kpits = {k: [p for p in c if k in offers_of(p)] for k in kinds}
        rpits = [p for p in c if "repair" in offers_of(p)]
        fpits = [p for p in c if offers_of(p) & set(kinds)]
        why = collections.Counter()
        rep_all = _candidates(rpits, S, gs, gn, T, runs, links, drive, taken, exclude, soft, prefer, prefer_fuel,
                              avoid, why) if rpits else []
        leads = []
        cands = _candidates(fpits, S, gs, gn, T, runs, links, drive, taken, exclude, soft, prefer, prefer_fuel,
                            avoid, why, leads) if fpits else []
        # a facility already placed beside a turntable lead here (the Harbor's column, Main.rl's probe) is the
        # station's; the fuel track is looked for the rest
        on_lead = [dict(f, fixed=True, lead=True) for f in fixed
                   if f["kind"] in kinds and any(f.get("segment") in ld["chain"] for ld in leads)]
        kinds_f = [k for k in kinds if k not in {f["kind"] for f in on_lead}]
        # what a lead can take counts as had in choosing the fuel track (_to_leads decides where it stands)
        lead_kinds = {k for k in ("water", "coal") if k in kinds_f and _lead_spot(
            T, S, k, kpits[k], leads, on_lead, placed, stands, boards, props, turntables, ground) is not None}
        need = {"water", "diesel"} & set(kinds_f) - lead_kinds
        # the repair track: the best run but the fuel's own (the water column's)
        # a dead end comes first by THROUGH_M, as the base game's repair tracks mostly are (stalls and stubs, 21 of
        # nc-bryson's 24 repair spans): its shop crew works on every car on the span at 1x until told otherwise
        # (RepairRateState's payRate), so a train that only stops on a through one is repaired and pays the wages
        # a loco stands on the repair track for days: no other track may lose its drivable way out to it
        # a span that holds the longest engine with its tender: a short one reaches to IN_STALL m of a buffer or pit
        rep_c = [_long_enough(r, sum(S[x]["_length"] for x in r["chain"])) for r in rep_all if not r["soft"]]
        rep_c = [r for r in rep_c if r is not None]
        rep_c = [r for r in rep_c if not r["shut"]] or rep_c
        # the run nearest DV's water or coal tower (within NEAR_M), where DV's repair pitstops aren't, is the fuel's
        # where another run takes the repair (SW: its towers stand by the stall T1-01-P, 40 m from its repair lane)
        towers = set()
        for p in c:
            if offers_of(p) & {"water", "coal"} and cands:
                d, key = min((_run_dist(T, S, r, [p]), r["key"]) for r in cands)
                if d <= NEAR_M and not any(_run_dist(T, S, r, rpits) <= NEAR_M for r in cands if r["key"] == key):
                    towers.add(key)
        rep_c = [r for r in rep_c if r["key"] not in towers] or rep_c
        no_repair = None if rpits else "DV has no repair here"
        # off the passenger line's legs where any run will do (GF2 stood on the HB - GF leg's way); a yard's second
        # station that has only such runs goes without its repair track
        if rep_c and all(r["avoid"] for r in rep_c) and any(o.get("yard") == yard and o.get("chain") for o in out):
            no_repair = "its only repair track would be on the passenger line's way, and the yard has a repair track"
            rep_c = []
        rep_c = [r for r in rep_c if not r["avoid"]] or rep_c
        rep_c = ([r for r in rep_c if r["d"] <= WIDE_M or r["dead"] and r["d"] <= WIDE_M + THROUGH_M] or rep_c)
        rep_c = sorted([r for r in rep_c if not r["prefFuel"]] or rep_c,
                       key=lambda r: (r["base"] - (1000.0 if r["pref"] else 0.0) + (0.0 if r["dead"] else THROUGH_M),
                                      r["key"]))
        if rpits and not rep_c and no_repair is None:
            no_repair = "no track within %d m a station may take (%s)" % (
                FAR_M, ", ".join("%s %d" % kv for kv in sorted(why.items())) or "no track")
        # within WIDE_M of the pitstops, else (nothing there a station may take) within FAR_M
        fuel_c = sorted([r for r in cands if r["d"] <= WIDE_M] or cands,
                        key=lambda r: (r["base"] - (1000.0 if r["prefFuel"] else 0.0) + (AVOID_M if r["avoid"] else 0.0),
                                       r["key"]))
        fuel_args = (kinds_f, kpits, fixed, placed, stands, boards, props, turntables, ground, lead_kinds)
        lead_args = (kinds, kpits, leads, on_lead, placed, stands, boards, props, turntables, ground)
        if not rep_c:
            # no repair track: the fuel track alone, for what DV sells here
            fu = _fuel(T, S, c, fuel_c[:TRIES], *fuel_args) if kinds_f else None
            fu = _to_leads(T, S, fu, *lead_args) if fu else None
            if fu is None:
                out.append({"yard": yard, "pits": pts, "offers": sorted(want),
                            "skipped": "%s, and no fuel track for its %s" % (no_repair, ", ".join(kinds))
                            if kinds else no_repair})
                continue
            taken.update(fu["chain"])
            placed.extend(f["rect"] for f in fu["facilities"] if not f.get("fixed"))
            missing = dict(fu["missing"])
            if rpits:
                missing["repair"] = no_repair
            out.append({"yard": yard, "pits": pts, "offers": sorted(want), "track": fu["track"], "chain": None,
                        "start": None, "end": None, "ends": None, "lo": None, "hi": None, "metres": 0.0,
                        "deadEnd": None, "fromPits": round(min(f["d"] for f in fuel_c if f["key"] == tuple(fu["chain"])), 1),
                        "fuel": {k: fu[k] for k in ("track", "chain", "start", "end", "ends", "lo", "hi", "metres")}
                        if fu["span"] else None,
                        "facilities": fu["facilities"], "missing": missing, "preferred": False,
                        "rejected": dict(sorted(why.items())), "candidates": len(cands)})
            continue
        # the repair track: the best run, unless it is the one run that takes the fuel and another would do; each run
        # in the pool is tried before one run is split between repair and fuel (OR: repair and fuel on SH_Road_23 put
        # a loco on each in the way into A-04-S, where SH_Road_25 takes the repair)
        best = None
        for rp in rep_c if not rep_c[0]["pref"] else rep_c[:1]:
            if not kinds_f:
                best = (0, 0, rp, None)
                break
            fu = _fuel(T, S, c, [f for f in fuel_c if f["key"] != rp["key"]
                                 and not links.cut_off(list(rp["chain"]) + list(f["chain"]))
                                 and drive.shut_in(list(rp["chain"]) + list(f["chain"])) <= f["shut"]
                                 and drive.exits(rp["chain"], f["chain"]) and drive.exits(f["chain"], rp["chain"])]
                                [:TRIES], *fuel_args)
            got = ({f["kind"] for f in fu["facilities"]} | lead_kinds) if fu else set()
            row = (0 if need <= got and fu else 1, -len(got), rp, fu)
            if best is None or row[:2] < best[:2]:
                best = row
            if row[0] == 0:
                break
        _, _, rp, fu = best
        if kinds_f and (fu is None or not need <= {f["kind"] for f in fu["facilities"]}) and not rp["dead"]:
            # no other run takes the fuel: a through run's own far stretch does, off the repair span, which keeps
            # its other end (a dead end's fuel would be shut in behind a loco under repair, or shut it in)
            best2 = None
            room = RUN_MIN + SPLIT_GAP
            for k, (flo, fhi) in enumerate([(rp["lo"], rp["hi"]),
                                            (rp["lo"], min(rp["lo"] + FUEL_WINDOW, rp["hi"] - room)),
                                            (max(rp["hi"] - FUEL_WINDOW, rp["lo"] + room), rp["hi"])]):
                if fhi - flo < RUN_MIN:
                    continue
                f2 = _fuel(T, S, c, [dict(rp, lo=flo, hi=fhi, d0=min(max(rp["d0"], flo), fhi), prefFuel=False)],
                           *fuel_args)
                if not f2:
                    continue
                # the repair span: the longer stretch either side of the fuel's
                rlo, rhi = max([(rp["lo"], f2["lo"] - SPLIT_GAP), (f2["hi"] + SPLIT_GAP, rp["hi"])],
                               key=lambda x: (x[1] - x[0], -x[0]))
                if rhi - rlo < REPAIR_MIN:
                    continue
                got = {f["kind"] for f in f2["facilities"]} | lead_kinds
                row = (0 if need <= got else 1, -len(got), k, f2, rlo, rhi)
                if best2 is None or row[:3] < best2[:3]:
                    best2 = row
            have = ({f["kind"] for f in fu["facilities"]} | lead_kinds) if fu else set()
            if best2 is not None and best2[:2] < (0 if need <= have and fu else 1, -len(have)):
                _, _, _, fu, rlo, rhi = best2
                rp = dict(rp, lo=rlo, hi=rhi)
        lo, hi, d0 = rp["lo"], rp["hi"], rp["d0"]
        if hi - lo > SPAN_MAX:
            a = min(max(d0 - SPAN_MAX / 2, lo), hi - SPAN_MAX)
            lo, hi = a, a + SPAN_MAX
        taken.update(rp["chain"])
        fuel, fac, missing = None, list(on_lead), {k: "no fuel track" for k in kinds_f}
        fu = _to_leads(T, S, fu, *lead_args) if fu else None
        if fu:
            taken.update(fu["chain"])
            placed.extend(f["rect"] for f in fu["facilities"] if not f.get("fixed"))
            fac, missing = fu["facilities"], fu["missing"]
            if fu["span"]:
                fuel = {k: fu[k] for k in ("track", "chain", "start", "end", "ends", "lo", "hi", "metres")}
        out.append({"yard": yard, "pits": pts, "offers": sorted(want), "track": T.segs[int(T.SI[rp["near"]])].split(".")[0],
                    "chain": rp["chain"], "start": rp["start"], "end": rp["end"], "ends": rp["ends"],
                    "lo": round(lo, 3), "hi": round(hi, 3), "metres": round(hi - lo, 1), "deadEnd": rp["dead"],
                    "fromPits": round(rp["d"], 1), "fuel": fuel, "facilities": fac, "missing": missing,
                    "preferred": rp["pref"], "rejected": dict(sorted(why.items())), "candidates": len(rep_all)})
    # ids: E.<yard> for a yard's station nearest its office, E.<yard>2, ... for the others
    by = collections.defaultdict(list)
    for st in out:
        own_name = [named[s.split(".")[0]] for s in st.get("chain") or () if s.split(".")[0] in named]
        if own_name:
            st["id"], st["name"] = own_name[0]
        elif "skipped" not in st:
            by[st["yard"]].append(st)
    for y, sts in by.items():
        sts.sort(key=lambda s: (math.hypot(s["pits"][0][0] - office[y][0], s["pits"][0][2] - office[y][1]), s["track"]))
        for k, st in enumerate(sts):
            st["id"] = "E.%s" % y if k == 0 else "E.%s%d" % (y, k + 1)
            name = stations[y]["name"] if y in stations else y
            st["name"] = "%s Loco Service" % name if k == 0 else "%s Loco Service %d" % (name, k + 1)
    return out


def _run_dist(T, S, r, pts):
    """The least plan distance from a candidate run's track to any of pts (x, y, z)."""
    if not pts:
        return math.inf
    idx, _ = run_samples(T, S, r["chain"], r["start"])
    return float(min(np.min(np.hypot(T.X[idx] - p[0], T.Z[idx] - p[2])) for p in pts))


def _long_enough(r, total):
    """The candidate as a repair track: its span widened to REPAIR_MIN toward a buffer or pit end, no nearer than
    IN_STALL m (a switch end's fouling inset stays), or None when it can't be."""
    lo, hi = r["lo"], r["hi"]
    if hi - lo >= REPAIR_MIN:
        return r
    lo_min = IN_STALL if r["ends"][0] in ("buffer", "pit") else lo
    hi_max = total - IN_STALL if r["ends"][1] in ("buffer", "pit") else hi
    if hi_max - lo_min < REPAIR_MIN:
        return None
    need = REPAIR_MIN + 0.01 - (hi - lo)       # the plan's spans are written to the millimetre
    grow_hi = min(hi_max - hi, need / 2.0 + max(0.0, need / 2.0 - (lo - lo_min)))
    hi += grow_hi
    lo -= min(lo - lo_min, need - grow_hi)
    return dict(r, lo=lo, hi=hi) if hi - lo >= REPAIR_MIN else None


def _fuel(T, S, c, cands, kinds, kpits, fixed, placed, stands, boards, props, turntables, ground, lead_kinds=()):
    """The fuel track among cands (in order) for kinds (what DV sells here; kpits: {kind: its pitstops}, each
    facility placed nearest its own): the first that takes all of them, water and diesel at least where DV sells
    those, else the one that takes the most; its facilities, what it lacks and the fuel unloaders' span (lo, hi).
    None when there is no candidate. lead_kinds: kinds a turntable lead can take (_to_leads), which count as had
    in choosing the track."""
    best, need, full = None, {"water", "diesel"} & set(kinds), set(kinds)
    for fc in cands:
        chain, na, lo, hi, d0 = fc["chain"], fc["start"], fc["lo"], fc["hi"], fc["d0"]
        if hi - lo > SPAN_MAX:
            a = min(max(d0 - SPAN_MAX / 2, lo), hi - SPAN_MAX)
            lo, hi = a, a + SPAN_MAX
        own = np.array([T.idx[s] for s in chain])
        ends = (fc["ends"][0], fc["ends"][1], sum(S[x]["_length"] for x in chain))
        fac = [dict(f, fixed=True, along=along_of(T, S, chain, na, f["location"])) for f in fixed
               if f.get("segment") in chain]
        missing, mine = {}, []
        idx, along = run_samples(T, S, chain, na)
        for kind in kinds:
            if kind in {f["kind"] for f in fac}:
                continue
            dk = d0
            if kpits.get(kind):
                dp = np.min(np.stack([np.hypot(T.X[idx] - p[0], T.Z[idx] - p[2]) for p in kpits[kind]]), 0)
                dk = min(max(float(along[int(np.argmin(dp))]), lo), hi)
            spot = _spot(FACILITY[kind], T, S, chain, na, lo, hi, dk, own, placed + mine, stands, boards, props,
                         turntables, ground, [f["along"] for f in fac], ends)
            if isinstance(spot, str) and (lo, hi) != (fc["lo"], fc["hi"]):
                # nothing in the SPAN_MAX m round the pitstops: anywhere on the run within FAR_M of its own
                spot2 = _spot(FACILITY[kind], T, S, chain, na, fc["lo"], fc["hi"], dk, own, placed + mine, stands,
                              boards, props, turntables, ground, [f["along"] for f in fac], ends)
                if not isinstance(spot2, str) and min(math.hypot(spot2["position"][0] - p[0], spot2["position"][2] - p[2])
                                                      for p in kpits.get(kind) or c) <= FAR_M:
                    spot = spot2
            if isinstance(spot, str):
                missing[kind] = spot
                continue
            spot["kind"] = kind
            mine.append(spot["rect"])
            fac.append(spot)
        got = {f["kind"] for f in fac} | set(lead_kinds)
        # a track some other track drives out through only (a reversal past a car unloading fuel or a loco taking
        # it) only when it takes more
        row = (0 if need <= got else 1, 0 if fc.get("prefFuel") else 1, -len(got),
               1 if fc.get("shut") else 0, fc, fac, missing)
        if best is None or row[:4] < best[:4]:
            best = row
        if row[0] == 0 and (full <= got or fc.get("prefFuel")) and not fc.get("shut"):
            break
    if best is None:
        return None
    _, _, _, _, fc, fac, missing = best
    if not fac:
        return None
    lo, hi = _fuel_span(fc["lo"], fc["hi"], [f["along"] for f in fac])
    fac = sorted(fac, key=lambda f: ("water", "diesel", "coal").index(f["kind"]))
    return {"track": fac[0]["segment"].split(".")[0], "chain": fc["chain"], "start": fc["start"], "end": fc["end"],
            "ends": fc["ends"], "lo": round(lo, 3), "hi": round(hi, 3), "metres": round(hi - lo, 1),
            "facilities": fac, "missing": missing, "runLo": fc["lo"], "runHi": fc["hi"], "span": True}


def _fuel_span(run_lo, run_hi, alongs):
    """The fuel unloaders' span (lo, hi) on a run (its ends' insets run_lo, run_hi): the facilities at alongs and
    FUEL_PAD m either side, RUN_MIN m at least."""
    lo = max(run_lo, min(alongs) - FUEL_PAD)
    hi = min(run_hi, max(alongs) + FUEL_PAD)
    while hi - lo < RUN_MIN and (lo > run_lo or hi < run_hi):
        lo, hi = max(run_lo, lo - 1.0), min(run_hi, hi + 1.0)
    return lo, hi


def _from_pits(pos, kp):
    return min(math.hypot(pos[0] - p[0], pos[2] - p[2]) for p in kp)


def _lead_spot(T, S, kind, kp, leads, lead_fac, placed, stands, boards, props, turntables, ground):
    """The best spot for kind's facility beside a turntable lead within NEAR_M of its pitstops kp, nearest them:
    (metres from them, spot, lead), or None. lead_fac: facilities already beside a lead."""
    best = None
    for ld in leads:
        idx, along = run_samples(T, S, ld["chain"], ld["start"])
        dp = np.min(np.stack([np.hypot(T.X[idx] - p[0], T.Z[idx] - p[2]) for p in kp]), 0)
        if float(dp.min()) > NEAR_M:
            continue
        dk = min(max(float(along[int(np.argmin(dp))]), ld["lo"]), ld["hi"])
        own = np.array([T.idx[x] for x in ld["chain"]])
        ends = (ld["ends"][0], ld["ends"][1], sum(S[x]["_length"] for x in ld["chain"]))
        alongs = [along_of(T, S, ld["chain"], ld["start"], f["location"]) for f in lead_fac
                  if f.get("segment") in ld["chain"]]
        spot = _spot(FACILITY[kind], T, S, ld["chain"], ld["start"], ld["lo"], ld["hi"], dk, own, placed, stands,
                     boards, props, turntables, ground, alongs, ends)
        if isinstance(spot, str):
            continue
        if best is None or (_from_pits(spot["position"], kp), ld["key"]) < (best[0], best[2]["key"]):
            best = (_from_pits(spot["position"], kp), spot, ld)
    return best


def _to_leads(T, S, fu, kinds, kpits, leads, on_lead, placed, stands, boards, props, turntables, ground):
    """The fuel track fu (_fuel's) with its water column and coaling tower moved beside a turntable lead (leads,
    _candidates'), where DV has its water and coal towers: each that stands there LEAD_GAIN m nearer its own
    pitstops than on the fuel track (or has no spot there), placed as on any track (_spot). on_lead: the facilities
    already placed beside a lead (the Harbor's column). A lead holds no span: a loco takes water or coal there for
    minutes, as at DV's towers, and nothing is billed to it, so no supply car or repair stands on the roundhouse's
    one way out; the tower draws on the station's coal unloader, on the fuel track's span, which stays where the
    facilities were when none is left on the fuel track. The fuel track keeps a span while it holds a stand or a tower
    or the station has a coal tower; "span" False when it doesn't (fu's chain is then no span's)."""
    fac = [f for f in fu["facilities"]]
    lead_fac = list(on_lead)
    missing = dict(fu["missing"])
    for kind in ("water", "coal"):
        if kind not in kinds or kind in {f["kind"] for f in lead_fac}:
            continue
        cur = next((f for f in fac if f["kind"] == kind), None)
        if cur is not None and cur.get("fixed"):
            continue
        d_now = _from_pits(cur["position"], kpits[kind]) if cur is not None else math.inf
        others = [f["rect"] for f in fac + lead_fac if f is not cur and not f.get("fixed")]
        best = _lead_spot(T, S, kind, kpits[kind], leads, lead_fac, placed + others, stands, boards, props,
                          turntables, ground)
        if best is not None and best[0] < d_now - LEAD_GAIN:
            if cur is not None:
                fac.remove(cur)
            missing.pop(kind, None)
            lead_fac.append(dict(best[1], kind=kind, lead=True))
    out = dict(fu, missing=missing)
    if len(fac) < len(fu["facilities"]):
        if fac:
            lo, hi = _fuel_span(fu["runLo"], fu["runHi"], [f["along"] for f in fac])
            out.update(track=fac[0]["segment"].split(".")[0], lo=round(lo, 3), hi=round(hi, 3),
                       metres=round(hi - lo, 1))
        elif not any(f["kind"] == "coal" for f in lead_fac):
            out["span"] = False
    out["facilities"] = sorted(fac + lead_fac, key=lambda f: ("water", "diesel", "coal").index(f["kind"]))
    return out


def _spot(builtin, T, S, chain, start, lo, hi, d0, own, placed, stands, boards, props, turntables, ground, alongs=(),
          ends=None):
    """The facility's spot on the run: {builtin, angle, location, position, rotation, rect, along, side, clear}, or
    why there is none."""
    x0, x1, z0, z1 = FOOT[builtin]
    margin = {"coaling-tower-wooden": TOWER_MARGIN, "diesel-fueling-stand": STAND_MARGIN}.get(builtin, MARGIN)
    reach = math.hypot(max(abs(x0), abs(x1)), max(abs(z0), abs(z1))) + signmod.CAR_HALF + margin + 1.0
    why = collections.Counter()
    ks = sorted(range(int(math.ceil(lo)), int(math.floor(hi)) + 1), key=lambda k: (abs(k - d0), k))
    for k in ks:
        if any(a is not None and abs(k - a) < ALONG_GAP for a in alongs):
            why["beside another facility"] += 1
            continue
        if ends is not None and not fits_ends(builtin, k if ends[0] in ("buffer", "pit") else None,
                                              ends[2] - k if ends[1] in ("buffer", "pit") else None):
            why["engine wouldn't fit off the buffer or turntable"] += 1
            continue
        sid, xa, _, _ = chain_at(S, chain, start, float(k))
        L = T.curve(sid)[2]
        xa = min(max(xa * L / max(S[sid]["_length"], 1e-9), 0.0), L)
        xa = round(xa, 2)
        p, t = T.pose(sid, xa)
        if T.radius(sid, xa) < STRAIGHT[builtin]:
            why["curve"] += 1
            continue
        P, tab, _ = T.curve(sid)
        fwd = common.geom.bez_d(P, common.geom.t_at(P, xa, tab))
        pitch, yaw, _ = common.geom.rotation_of(fwd)
        for side, angle in zip(("right", "left"), ANGLES[builtin]):
            oyaw = (yaw + angle) % 360.0
            r = rect_of(builtin, p, oyaw)
            k_other, k_own = others_near(T, own, r[0], r[1], float(p[1]), reach)
            if len(k_other):
                d = rect_distance(T.X[k_other], T.Z[k_other], r)
                if float(d.min()) - signmod.CAR_HALF < margin:
                    why["track"] += 1
                    continue
            if len(k_own):
                d = rect_distance(T.X[k_own], T.Z[k_own], r)
                if float(d.min()) < OWN_CLEAR:
                    why["own track"] += 1
                    continue
                if T.struct[k_own][d < 3.0].any():
                    why["bridge"] += 1
                    continue
            if any(float(rect_distance(q[0], q[2], r)) < GAP for q in stands
                   if abs(q[0] - r[0]) < reach + GAP and abs(q[2] - r[1]) < reach + GAP):
                why["switch stand"] += 1
                continue
            if any(float(rect_distance(q[0], q[1], r)) < GAP for q in boards
                   if abs(q[0] - r[0]) < reach + GAP and abs(q[1] - r[1]) < reach + GAP):
                why["board"] += 1
                continue
            if any(rect_gap(r, q) < PROP_GAP for q in props
                   if math.hypot(q[0] - r[0], q[1] - r[1]) < reach + q[2] + q[3] + PROP_GAP):
                why["prop"] += 1
                continue
            if any(rect_gap(r, q) < GAP for q in placed if math.hypot(q[0] - r[0], q[1] - r[1]) < 2 * reach + GAP):
                why["facility"] += 1
                continue
            if any(float(rect_distance(tx, tz, r)) < rad + TT_GAP for tx, tz, rad in turntables
                   if math.hypot(tx - r[0], tz - r[1]) < rad + TT_GAP + reach):
                why["turntable"] += 1
                continue
            g = None
            if ground is not None:
                gx, gz = rect_grid(r, 1.0)
                g = np.asarray(ground(gx - common.OFFSET[0], gz - common.OFFSET[2]), dtype=float)
                below = float(p[1]) - float(np.median(g))
                if g.min() < SEA + DRY or g.max() - g.min() > FLAT or not -GROUND_UP <= below <= GROUND_DOWN:
                    why["ground"] += 1
                    continue
            return {"builtin": builtin, "angle": angle, "side": side, "along": k,
                    "location": "%s|a|%.2f" % (sid, xa), "segment": sid,
                    "position": [round(float(v), 4) for v in p],
                    "rotation": [round(pitch, 4), round(oyaw, 4), 0.0], "rect": tuple(round(v, 4) for v in r),
                    "groundBelow": None if g is None else round(below, 2)}
    return "no clear spot on the track (%s)" % ", ".join("%s %d" % kv for kv in sorted(why.items())) if why else \
        "no clear spot on the track"


def _beside_lead(m, sid, span_chains):
    """Whether segment sid is on a turntable lead (_to_leads): a run with a turntable pit at one end that is the only
    way to it, which no industry's span takes."""
    g = m["graph"]
    tts = [t["nodeIds"] for t in g.get("turntables", {}).values()]
    na, chain, nb, ka, kb = Runs(g["segments"], g["nodes"], {n for t in tts for n in t}).run(sid)
    spans = {x for segs in span_chains.values() for x in segs}
    return "pit" in (ka, kb) and Links(g["segments"], tts).cut_off(chain) > 0 and not spans & set(chain)


def _span_along(segs, lengths, gs, loc):
    """Metres along a span's segments (in order) of a location 'sid|end|d', or None when it isn't on them."""
    sid, end, d = loc.split("|")
    if sid not in segs:
        return None
    run, n = 0.0, None
    if len(segs) > 1:
        a0, b0 = gs[segs[0]]["a"], gs[segs[0]]["b"]
        n = a0 if b0 in (gs[segs[1]]["a"], gs[segs[1]]["b"]) else b0
    else:
        n = gs[segs[0]]["a"]
    for x in segs:
        L = lengths[x]
        if x == sid:
            from_a = float(d) if end == "a" else L - float(d)
            return run + (from_a if gs[x]["a"] == n else L - from_a)
        run += L
        n = gs[x]["b"] if gs[x]["a"] == n else gs[x]["a"]
    return None


def _to_ends(loc, lengths, gs, tt_nodes, at):
    """From a location 'sid|end|d', the metres to each end of its run (switch to switch) and what is there; at:
    {node: [segment]}."""
    sid, end, d = loc.split("|")
    L = lengths[sid]
    from_a = float(d) if end == "a" else L - float(d)
    out = []
    for n, dist in ((gs[sid]["a"], from_a), (gs[sid]["b"], L - from_a)):
        s = sid
        for _ in range(len(gs)):
            if n in tt_nodes:
                out.append((dist, "pit"))
                break
            if len(at[n]) == 1:
                out.append((dist, "buffer"))
                break
            if len(at[n]) >= 3:
                out.append((dist, "switch"))
                break
            o = [q for q in at[n] if q != s][0]
            dist += lengths[o]
            n = gs[o]["b"] if gs[o]["a"] == n else gs[o]["a"]
            s = o
        else:
            out.append((dist, "loop"))
    return out


# DV's passenger tracks (track id ...-LP passenger transfer, ...-SP passenger storage): no loco service span on one.
PAX_TRACK = re.compile(r"^SY_[A-Z]+_[A-Z]+-\d+-(LP|SP)$")


def check(m, rep, span_chains=None, lengths=None, found=()):
    """The written map against the plan: every loco service an industry with a repair track that takes every car,
    overhauls, and repair parts on the same spans; an unloader for each fuel it has a stand or tower for, and none
    without, on spans of their own off the repair track's; every stand and tower drawing on an industry that has that
    unloader and standing on its fuel span or beside a turntable lead no span takes (_to_leads); the interchange
    selling coal, diesel and parts. With span_chains ({"<industry>.<span>": segments}): no loco service span on
    another industry's, and no station's spans, all held at once, the only way to other track (Links.cut_off, the map's own graph and turntables), nor a station's repair
    run (the report's) the only drivable way to the main line for other track (Drive.shut_in: no reversing between a
    switch's legs), alone or with its fuel run, nor either run's with the other held (fuelNeedsReversal lists a fuel
    run that alone is some track's only one); a fuel span may lie on
    a DV loading track's industry (no RepairTrack of its own there), a repair span on no other industry's. With
    lengths ({segment: m}) too: each stand and tower within its fuel span's ends along the track, not just on one of
    its segments, the longest engine fitting at every pack facility (fits_ends) between buffers and turntables
    (nearEnd lists any, the HB column Main.rl places included), and every repair span REPAIR_MIN m at least.
    oneRun lists the stations whose repair and fuel spans share a run (plan's last resort). With lengths too, no
    loco service span steeper than STEEP anywhere on it (steep; grades has each one's steepest). With span_chains, no
    loco service span on a DV passenger track (PAX_TRACK) or on a segment of `found` (the found locomotives' and
    coaches' tracks, Scripts/Tables.json foundLocos)."""
    bad = []
    inds = {iid: ind for a in m["ops"]["areas"].values() for iid, ind in a["industries"].items()}
    svc = {iid: ind for iid, ind in inds.items() if iid.startswith("E.")}
    for iid, ind in sorted(svc.items()):
        c = ind["components"]
        r = c.get("repair", {})
        if "repair" not in c:
            # a fuel-only station (DV repairs nothing there): no parts, a fuel unloader at least
            if COMPONENT["parts"] in c or not any(k in c for k in ("diesel", "coal")):
                bad.append("%s: no repair track, and parts or no fuel unloader" % iid)
        elif r.get("kind") != "RepairTrack" or r.get("carTypeFilter") != "*" or r.get("repairPartsLoadId") != PARTS_LOAD \
                or not r.get("canOverhaul"):
            bad.append("%s: no repair track for every car that overhauls" % iid)
        p = c.get(COMPONENT["parts"], {})
        named = sorted(c)       # ordinal, as the game's OrdinalSortedDictionary keeps them
        if "repair" in c and named.index("repair") > min(named.index(k) for k in c
                                                         if c[k].get("name") == r.get("name")):
            bad.append("%s: a component named as the repair track sorts before it (Repair Destination lists none)"
                       % iid)
        if "repair" in c and (p.get("kind") != "IndustryUnloader" or p.get("loadId") != PARTS_LOAD):
            bad.append("%s: no repair parts unloader" % iid)
        fuel = [k for k in ("diesel", "coal") if k in c]
        for k, v in c.items():
            if not v.get("trackSpans") or not all(x in ind["trackSpans"] for x in v["trackSpans"]):
                bad.append("%s.%s: spans missing" % (iid, k))
            elif k in ("repair", COMPONENT["parts"]) and v["trackSpans"] != r.get("trackSpans"):
                bad.append("%s.%s: spans not the repair track's" % (iid, k))
            elif k in fuel and (v["trackSpans"] != c[fuel[0]]["trackSpans"]
                                or set(v["trackSpans"]) & set(r.get("trackSpans", ()))):
                bad.append("%s.%s: fuel spans shared with the repair track, or not the other fuel's" % (iid, k))
    feeds = collections.defaultdict(set)
    tt_nodes = {n for t in m["graph"].get("turntables", {}).values() for n in t["nodeIds"]}
    by_node = collections.defaultdict(list)
    for x, sg in m["graph"]["segments"].items():
        by_node[sg["a"]].append(x)
        by_node[sg["b"]].append(x)
    near_end = []
    for oid, o in sorted(m["objects"].items()):
        if o.get("kind") != "Builtin" or o.get("builtinId") not in FOOT:
            continue
        kind = {v: k for k, v in FACILITY.items()}[o["builtinId"]]
        if lengths is not None:
            two = _to_ends(o["anchor"]["location"], lengths, m["graph"]["segments"], tt_nodes, by_node)
            dd = [d + 0.5 if what in ("buffer", "pit") else None for d, what in two]
            if not fits_ends(o["builtinId"], *dd):
                why = ", ".join("%.1f m to a %s" % (d, what) for d, what in two)
                near_end.append("%s %s" % (oid, why))
                if oid.startswith("dv-service-"):
                    bad.append("%s: %s, short of the longest engine it serves" % (oid, why))
        src = (o.get("params") or {}).get("sourceIndustryId")
        if kind == "water":
            if o.get("params"):
                bad.append("%s: a water column takes no supply" % oid)
            continue
        if src not in svc or kind not in svc[src]["components"]:
            bad.append("%s: draws on %s, which has no %s unloader" % (oid, src, kind))
        elif span_chains is not None:
            loc = o["anchor"]["location"]
            inside = False
            for k in svc[src]["components"][kind]["trackSpans"]:
                segs = span_chains.get("%s.%s" % (src, k), ())
                if lengths is None:
                    inside = inside or loc.split("|")[0] in segs
                    continue
                pos = _span_along(segs, lengths, m["graph"]["segments"], loc)
                ends = [_span_along(segs, lengths, m["graph"]["segments"], e) for e in svc[src]["trackSpans"][k]]
                if pos is not None and None not in ends and min(ends) - 1.0 <= pos <= max(ends) + 1.0:
                    inside = True
            if not inside and not _beside_lead(m, loc.split("|")[0], span_chains):
                bad.append("%s: not on %s's fuel span, nor beside a turntable lead" % (oid, src))
        feeds[src].add(kind)
    for iid, ind in svc.items():
        for k in ("diesel", "coal"):
            if k in ind["components"] and k not in feeds[iid]:
                bad.append("%s.%s: an unloader with no %s" % (iid, k, FACILITY[k]))
    hb = [ind for iid, ind in inds.items() if any(v.get("kind") == "Interchange" for v in ind["components"].values())
          and iid.startswith("I.")]
    sells = {v.get("loadId") for ind in hb for v in ind["components"].values()
             if v.get("kind") == "InterchangedIndustryLoader"}
    if not {PARTS_LOAD, DIESEL_LOAD, COAL_LOAD} <= sells:
        bad.append("the interchange sells %s, not coal, diesel and parts" % sorted(x for x in sells if x))
    level, spans_grade = [], {}
    if span_chains is not None and lengths is not None:
        g = m["graph"]
        grades = Grades(g["segments"], g["nodes"], lengths,
                        {n for t in g.get("turntables", {}).values() for n in t["nodeIds"]})
        for iid, ind in sorted(svc.items()):
            for k, ends in sorted(ind["trackSpans"].items()):
                segs = span_chains.get("%s.%s" % (iid, k), ())
                pos = [_span_along(segs, lengths, g["segments"], e) for e in ends]
                if not segs or None in pos:
                    continue
                if len(segs) > 1:
                    s0, s1 = g["segments"][segs[0]], g["segments"][segs[1]]
                    start = s0["a"] if s0["b"] in (s1["a"], s1["b"]) else s0["b"]
                else:
                    start = g["segments"][segs[0]]["a"]
                worst = max(grades.steepest(x) for x in segs)
                spans_grade["%s.%s" % (iid, k)] = round(worst * 100, 3)
                if not any(a - 1e-3 <= min(pos) and max(pos) <= b + 1e-3 for a, b in grades.level(segs, start)):
                    level.append("%s.%s %.3f%%" % (iid, k, worst * 100))
                    bad.append("%s.%s: steep: over %.1f%% on it (steepest on its own track %.3f%%)"
                               % (iid, k, STEEP * 100, worst * 100))
        for iid, ind in sorted(svc.items()):
            total = 0.0
            for k in ind["components"].get("repair", {}).get("trackSpans", ()):
                segs = span_chains.get("%s.%s" % (iid, k), ())
                ends = [_span_along(segs, lengths, m["graph"]["segments"], e) for e in ind["trackSpans"].get(k, ())]
                total += abs(ends[1] - ends[0]) if len(ends) == 2 and None not in ends else 0.0
            if "repair" in ind["components"] and total < REPAIR_MIN - 0.05:
                bad.append("%s: repair span %.1f m, under the longest engine and tender (%.0f m)"
                           % (iid, total, REPAIR_MIN))
    # what DV sells at each station's pitstops, and nothing more: a repair track, a stand, column or tower only there
    built = collections.Counter()
    for st in rep.get("list", ()):
        offers = set(st.get("offers") or ALL_OFFERS)
        have = set(st.get("facilities") or ()) | ({"repair"} if st.get("run") else set())
        built.update(have)
        if have - offers:
            bad.append("%s: %s where DV sells only %s" % (st["id"], ", ".join(sorted(have - offers)),
                                                           ", ".join(sorted(offers))))
    one_run = sorted(st["id"] for st in rep.get("list", ()) if st.get("run") and (st.get("fuel") or {}).get("chain")
                     and set(st["run"]) & set(st["fuel"]["chain"]))
    cuts, shared, on_loading, reverse = 0, 0, 0, []
    if span_chains is not None:
        g = m["graph"]
        links = Links(g["segments"], [t["nodeIds"] for t in g.get("turntables", {}).values()])
        drive = Drive(g["segments"], g["nodes"], [t["nodeIds"] for t in g.get("turntables", {}).values()])
        others = collections.defaultdict(list)
        found = set(found)
        for k, segs in sorted(span_chains.items()):
            if not k.startswith("E."):
                for sgm in segs:
                    others[sgm].append(k.rsplit(".", 1)[0])
            elif k.rsplit(".", 1)[0] in svc:
                pax = sorted({x.split(".")[0] for x in segs if PAX_TRACK.match(x.split(".")[0])})
                if pax:
                    bad.append("%s: on a passenger track, %s" % (k, ", ".join(pax)))
                if found & set(segs):
                    bad.append("%s: on a found locomotive's or coaches' track, %s" % (k, ", ".join(sorted(found & set(segs)))))
        for iid in sorted(svc):
            # every span of the station taken at once (a loco under repair and a car unloading fuel)
            segs = sorted({x for k in svc[iid]["trackSpans"] for x in span_chains.get("%s.%s" % (iid, k), ())})
            n = links.cut_off(segs)
            if n:
                cuts += 1
                bad.append("%s: its spans together the only way to %d nodes" % (iid, n))
        for st in rep.get("list", ()):
            # the repair and fuel runs the plan took, as it tested them: the repair run no other track's only
            # drivable way to the main line, alone or with the fuel run, and each keeps a way there with the other
            # held; a fuel run that is some track's only one is listed (a reversal while it's taken)
            runs = [st.get("run") or [], (st.get("fuel") or {}).get("chain") or []]
            if not runs[0]:
                continue
            n = drive.shut_in(runs[0])
            if n:
                cuts += 1
                bad.append("%s: its repair run the only drivable way out for %d segments" % (st["id"], n))
            nf = drive.shut_in(runs[1]) if runs[1] else 0
            if nf:
                reverse.append("%s: %d segments" % (st["id"], nf))
            n = drive.shut_in(runs[0] + runs[1])
            if n > nf:
                cuts += 1
                bad.append("%s: its runs together the only drivable way out for %d segments" % (st["id"], n))
            for k in (0, 1):
                # one run split between repair and fuel (CMS, MB, ...) keeps an end each, as plan cuts it
                if runs[k] and runs[1 - k] and not set(runs[0]) & set(runs[1]) \
                        and not drive.exits(runs[k], runs[1 - k]):
                    cuts += 1
                    bad.append("%s: its %s run has no drivable way out with the other held"
                               % (st["id"], ("repair", "fuel")[k]))
        for k, segs in sorted(span_chains.items()):
            if not k.startswith("E."):
                continue
            on = sorted({i for sgm in segs for i in others.get(sgm, ())})
            loading = all(any(str(v.get("name", "")).endswith(" Loading") for v in inds.get(i, {}).get("components", {}).values())
                          for i in on)
            if on and k.rsplit(".", 1)[1].startswith("f") and loading:
                on_loading += 1
            elif on:
                shared += 1
                bad.append("%s: on %s's span" % (k, ", ".join(on)))
    return {"pass": not bad, "problems": bad[:20], "stations": len(svc), "planned": rep.get("stations"),
            "facilities": rep.get("facilities"), "without": rep.get("without"), "skipped": len(rep.get("skipped", [])),
            "noFuelTrack": rep.get("noFuelTrack"), "cutOff": cuts, "sharedSpans": shared,
            "fuelOnLoadingTrack": on_loading, "nearEnd": near_end, "fuelNeedsReversal": reverse, "oneRun": one_run,
            "steep": level, "gradePct": spans_grade, "built": dict(sorted(built.items()))}
