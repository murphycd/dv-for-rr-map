"""DV's speed-limit posts as Railroader speed boards, for relay/dv/Signs.rl to post through the "signs" store.

Each DV post (signs.json in the work folder) with a SpeedLimit plate, standing within REACH m of selected track, becomes one
board keyed `dv:P<x>_<z>` (the post's DV position in whole metres; a second post on the same metre gets `.2`).
Posed as the game poses its own lineside signs: 2.3 m to the side
of the track's nearest point, on the side DV's post stands (nearly always its right of the reading direction), at
the rail's height there, turned to face the trains that read it (the reading heading + 180 degrees). A DV post's
forward vector points against its readers (tools/track/limits.py), so the board's yaw is close to the post's own.
In a bore 2.3 m puts the board's edge on the liner wall, so there it stands nearer the track: its edge WALL_CLEAR m
inside the wall, but never nearer the track than CAR_CLEAR (bore_side). A board is in a bore where its nearest track
point, or one as near (TIE: at a portal the open segment's end and the tunnel's start are the same point), is on a
tunnel segment, or where it would stand in a tunnel segment's liner footprint (in_liner: just in front of a
portal). The CAR_CLEAR floor leaves the edge 0.19 m from a straight bore's wall, and less on the outside of a
curve, where the liner's straight pieces cut inside the rail: in the DV version build.py's MADE_FOR names, two
boards there keep their edge 0.05 to 0.09 m into the wall. checks.py's 2 m from board to post (for every board not
moved off a bridge, below) keeps a board in a bore from moving along to a wider spot.
Text: DV's km/h in mph, rounded to 5 (at least 5); a post giving left and right routes' limits reads "L/R".
Positions are game coordinates (common.OFFSET applied), which is what the store takes.

Boards beside a bridge (slide). The game's board is one prefab with a fixed post, and the store takes only its
pose, so a board posed at rail height beside a bridge deck hangs its post over the ground below. A board not in a
bore whose spot is off the bed (terrain.py shapes the ground to rail - ballast depth within CORE_LINE m of
open track; there the post's foot stands 0.68 m over the ground, 0.25 m in yards) and whose post foot stands more than
HANG m over DV's ground there is moved along its track, keeping its side, text and the trains that read it, to the
nearest spot SLIDE_STEP m apart where all of its post's footprint is on its own track's bed, no bridge or tunnel
track is within STRUCT_CLEAR m, no other track within OTHER_CLEAR m, and no other board within BOARD_GAP m. Which way:
a board giving a lower limit than the last board read the same way before it (a slow-down) moves toward the trains
that read it, so it still warns before the change; a higher one (a speed-up) moves on past the bridge, so nobody
speeds up early; the same limit, either way, the nearer; with no board found behind it (SLIDE_BACK_REACH m, through
nodes joining two segments only), toward the trains. It moves only through nodes joining two segments, never past
another board read the same way, never more than SLIDE_MAX m, and only over track whose posted limit (Map.json's) is
at least the board's, or the limit where it stood if that is lower (a board already over its own track's limit may
move, since the limit it shows over the stretch only goes down). Otherwise it stays where it is, and the report says why.
"""
import collections, math

import numpy as np

import common
import dvterrain  # noqa: E402  tools/terrain/dvterrain.py
import limits  # noqa: E402  tools/track/limits.py
import terrain  # noqa: E402  tools/dvpack/terrain.py: the bed's reach

REACH = 4.0       # m from the track's centre: DV's posts stand at 2.0 m
SIDE = 2.3        # m, the game's lineside sign offset
# The game's bore liner is 8 straight pieces through the segment's Bezier at t = k/8, its walls
# LINER_HALF m each side of them (the liner mesh's 2.167 m, scaled 1.2). On a curve those pieces cut inside the rail,
# so the outer wall comes up to 0.5 m nearer it.
LINER_HALF = 2.167 * 1.2
BOARD_HALF = 0.28    # m, half the board across the track (the game's Sign-Speed mesh is 0.56 m wide)
WALL_CLEAR = 0.3     # m from the board's edge to the liner wall
CAR_CLEAR = 2.1336   # m, the nearest the game stands a board to track
TIE = 0.001          # m: track points this much further from a post than its nearest are as near
STYLE, COLOR = "tsr", "#E8BF30"
HANG = 1.0           # m: a board off the bed whose post foot stands more than this over DV's ground is moved
SLIDE_MAX = 150.0    # m along its track, the furthest a board is moved
SLIDE_STEP = 0.5     # m between the spots tried
SLIDE_BACK_REACH = 3000.0   # m back along its track searched for the last board read the same way
FOOT = 0.5           # m: the post's footprint, its centre and this far each way in x and z, must all be on the bed
BED_CORE = terrain.CORE_LINE   # m from open track's centre where the ground is the bed's (yards: 2.0 m, then blended)
BED_Y = 0.3          # m: a bed point this near the board's base in height is its own track's
BED_ALONG = 0.2      # m: a point further than this along the track past its nearest sample is past the track's end
STRUCT_CLEAR = 6.0   # m in plan from a moved board to any bridge or tunnel track's centre
OTHER_CLEAR = CAR_CLEAR + BOARD_HALF   # m from a moved board to any other track's centre: its edge CAR_CLEAR off
BOARD_GAP = 1.0      # m from a moved board to any other board
KMH_PER_MPH = 1.609344


def mph(kmh):
    return max(5, int(round(kmh / KMH_PER_MPH / 5.0)) * 5)


def text_of(pl):
    kind, v = pl
    if kind == "limit":
        return str(mph(v))
    return "%d/%d" % (mph(v[0]), mph(v[1]))


def track_samples(S, N, segs, step=0.25):
    """x, y, z, unit plan tangent (x, z) and the index in segs of the segment, for points about `step` m apart."""
    xs, ys, zs, tx, tz, si = [], [], [], [], [], []
    for i, sid in enumerate(segs):
        p, v, _, _ = common.sample(common.curve(N, S[sid]), step)
        t2 = np.maximum(np.hypot(v[:, 0], v[:, 2]), 1e-9)
        xs.append(p[:, 0]); ys.append(p[:, 1]); zs.append(p[:, 2]); tx.append(v[:, 0] / t2); tz.append(v[:, 2] / t2)
        si.append(np.full(len(p), i))
    return [np.concatenate(a) for a in (xs, ys, zs, tx, tz, si)]


def liner_axis(N, seg):
    """Plan points (x, z) of the liner's 8 straight pieces: the segment's Bezier at t = k/8."""
    return common.geom.bez(common.curve(N, seg), np.arange(9) / 8.0)[:, [0, 2]]


def in_liner(A, q):
    """Whether plan point q (x, z) is in the footprint of the liner whose axis is A: within LINER_HALF of its
    pieces, the ends rounded (as bore_side measures the wall), so up to about 1.2 m in front of a portal for a board
    at SIDE."""
    ab = A[1:] - A[:-1]
    w = q - A[:-1]
    u = np.clip((w * ab).sum(1) / (ab * ab).sum(1), 0.0, 1.0)
    return float(np.hypot(*(w - u[:, None] * ab).T).min()) < LINER_HALF


def bore_side(A, rail, out):
    """m from the rail's centre `rail` (x, z) along `out` (unit, plan) for a board in the bore whose liner axis is A:
    SIDE, less what brings its far edge WALL_CLEAR m inside the wall, but at least CAR_CLEAR."""
    ab = A[1:] - A[:-1]
    c = SIDE
    for _ in range(3):
        q = rail + (c + BOARD_HALF) * out
        w = q - A[:-1]
        u = np.clip((w * ab).sum(1) / (ab * ab).sum(1), 0.0, 1.0)
        short = WALL_CLEAR - (LINER_HALF - float(np.hypot(*(w - u[:, None] * ab).T).min()))
        if short <= 1e-4 or c <= CAR_CLEAR:
            break
        c = max(CAR_CLEAR, c - short)
    return c


class Track:
    """The selected track's samples (track_samples) with a plan grid, the walk along them and the bed and clearance
    tests a moved board must pass."""

    def __init__(self, S, N, segs, cell=8.0):
        self.S, self.N, self.segs = S, N, segs
        self.X, self.Y, self.Z, self.TX, self.TZ, self.SI = track_samples(S, N, segs)
        self.cell = cell
        grid = collections.defaultdict(list)
        for i in range(len(self.X)):
            grid[(int(self.X[i] // cell), int(self.Z[i] // cell))].append(i)
        self.grid = {k: np.array(v) for k, v in grid.items()}
        self.idx = {sid: i for i, sid in enumerate(segs)}
        n = len(segs)
        self.start = np.searchsorted(self.SI, np.arange(n + 1))
        fl = np.array([S[sid].get("flags", 0) for sid in segs])
        self.struct = (fl[self.SI] & (common.FLAG_BRIDGE | common.FLAG_TUNNEL)) != 0
        self.at = collections.defaultdict(list)     # node -> its segments in the whole graph
        for sid, s in S.items():
            self.at[s["a"]].append(sid)
            self.at[s["b"]].append(sid)

    def near(self, x, z, r):
        """Sample indices within the grid cells round (x, z) that can hold points within r m (r <= cell)."""
        cx, cz = int(x // self.cell), int(z // self.cell)
        c = [self.grid[k] for k in ((cx + a, cz + b) for a in (-1, 0, 1) for b in (-1, 0, 1)) if k in self.grid]
        return np.concatenate(c) if c else np.zeros(0, dtype=int)

    def walk(self, j, w):
        """From sample j along the track, w = +1 toward its segment's b end, -1 toward a, on through nodes that join
        exactly two segments, both selected: (sample, metres from j, walking sign there, segment index). A joint's two
        samples are one point and both are yielded, at the same metres, so a board on either is found."""
        i, k, m = int(self.SI[j]), j, 0.0
        while True:
            nxt = k + w
            if self.start[i] <= nxt < self.start[i + 1]:
                m += math.sqrt((self.X[nxt] - self.X[k]) ** 2 + (self.Y[nxt] - self.Y[k]) ** 2 + (self.Z[nxt] - self.Z[k]) ** 2)
                k = nxt
                yield k, m, w, i
                continue
            sid = self.segs[i]
            node = self.S[sid]["b" if w > 0 else "a"]
            others = [o for o in self.at[node] if o != sid]
            if len(others) != 1 or others[0] not in self.idx or self.S[others[0]]["a"] == self.S[others[0]]["b"]:
                return
            o = others[0]
            i = self.idx[o]
            w = 1 if self.S[o]["a"] == node else -1
            k = int(self.start[i]) if w > 0 else int(self.start[i + 1]) - 1
            yield k, m, w, i     # the joint's second sample too, at the same metres: a board standing on it is seen

    def on_bed(self, q, y):
        """Whether plan point q (x, z) is on open track's bed at height y: its nearest sample is on a segment that is
        neither bridge nor tunnel, within BED_CORE m, within BED_Y m of y, and q is not past that track's end."""
        c = self.near(q[0], q[1], BED_CORE)
        if not len(c):
            return False
        d = np.hypot(self.X[c] - q[0], self.Z[c] - q[1])
        k = int(c[int(np.argmin(d))])
        if d.min() > BED_CORE or self.struct[k] or abs(self.Y[k] - y) > BED_Y:
            return False
        along = (q[0] - self.X[k]) * self.TX[k] + (q[1] - self.Z[k]) * self.TZ[k]
        return abs(along) <= BED_ALONG

    def foot_on_bed(self, q, y):
        return all(self.on_bed((q[0] + a, q[1] + b), y) for a, b in ((0, 0), (FOOT, 0), (-FOOT, 0), (0, FOOT), (0, -FOOT)))


def posted(seg):
    """A segment's posted limit in mph as Map.json writes it, or None where it has none."""
    v = seg.get("speedLimit")
    return int(v) if v else None


def value(pl):
    """The mph a board gives the trains that read it: the lower of an L/R board's two (up to its switch)."""
    kind, v = pl
    return mph(v) if kind == "limit" else min(mph(v[0]), mph(v[1]))


def boards(S, N, segs, posts, ground=None):
    """The boards ({key: store dictionary}), a report row each and counts. ground: DV's ground (x, z) -> m,
    dvterrain.Ground() when not given."""
    T = Track(S, N, segs)
    X, Y, Z, TX, TZ, SI = T.X, T.Y, T.Z, T.TX, T.TZ, T.SI
    axes = {}
    placed, stats = [], collections.Counter()
    keys = collections.Counter()
    for post in sorted(posts, key=lambda p: (round(p["pos"][0], 2), round(p["pos"][2], 2), p["yaw"])):
        pl = limits.plates(post)
        if pl is None:
            continue
        x, y, z = post["pos"]
        c = T.near(x, z, REACH)
        if not len(c):
            continue
        d = np.hypot(X[c] - x, Z[c] - z)
        if float(d.min()) > REACH:
            continue
        yaw = math.radians(post["yaw"])
        f = (math.sin(yaw), math.cos(yaw))
        # the nearest track the post reads along (a post between two tracks may stand nearer a crossing one)
        along = np.abs(f[0] * TX[c] + f[1] * TZ[c]) >= 0.5
        if not along.any() or float(d[along].min()) > REACH:
            stats["crosswise"] += 1
            continue
        if not along[int(np.argmin(d))]:
            stats["nearerCrossingTrack"] += 1
        k = np.where(along)[0][int(np.argmin(d[along]))]
        j = int(c[k])
        t = (TX[j], TZ[j])
        dot = f[0] * t[0] + f[1] * t[1]
        s = -1.0 if dot > 0 else 1.0             # read against the post's forward vector
        r = (s * t[0], s * t[1])                  # reading direction
        right = (r[1], -r[0])                     # Unity: rotation * (1, 0, 0) for forward (r0, 0, r1)
        side = 1.0 if (x - X[j]) * right[0] + (z - Z[j]) * right[1] >= 0 else -1.0
        lat = SIDE
        rail, out_ = np.array([X[j], Z[j]]), side * np.array(right)
        tun = lambda sid: bool(S[sid].get("flags", 0) & common.FLAG_TUNNEL)
        near = [segs[int(SI[i])] for i in c[along & (d <= d[k] + TIE)]]
        bore = next((sid for sid in [segs[int(SI[j])]] + near if tun(sid)), None)
        if bore is None:          # the nearest track open, the board inside a tunnel's liner all the same
            for sid in sorted({segs[int(SI[i])] for i in c[d <= REACH]}):
                if tun(sid):
                    if sid not in axes:
                        axes[sid] = liner_axis(N, S[sid])
                    if in_liner(axes[sid], rail + SIDE * out_):
                        bore = sid
                        break
        if bore is not None:
            if bore not in axes:
                axes[bore] = liner_axis(N, S[bore])
            lat = bore_side(axes[bore], rail, out_)
            stats["inBore"] += 1
            stats["boreNearer"] += lat < SIDE
        base = "dv:P%d_%d" % (round(x), round(z))
        keys[base] += 1
        key = base if keys[base] == 1 else "%s.%d" % (base, keys[base])
        placed.append({"key": key, "post": post, "pl": pl, "j": j, "s": s, "side": side, "lat": lat,
                       "bore": bore is not None, "offTrack": round(float(d[k]), 3)})
    slide(T, placed, ground if ground is not None else dvterrain.Ground(), stats)
    out, report = {}, []
    for b in placed:
        post, j, side, lat = b["post"], b["j"], b["side"], b["lat"]
        r = (b["s"] * TX[j], b["s"] * TZ[j])
        right = (r[1], -r[0])
        bx, bz = X[j] + side * lat * right[0], Z[j] + side * lat * right[1]
        ry = math.degrees(math.atan2(-r[0], -r[1])) % 360.0
        key = b["key"]
        g = common.to_game([bx, Y[j], bz])
        out[key] = {"px": g[0], "py": g[1], "pz": g[2], "rx": 0.0, "ry": round(ry, 2), "rz": 0.0,
                    "style": STYLE, "text": text_of(b["pl"]), "color": COLOR}
        gp = common.to_game(post["pos"])
        row = {"key": key, "dvPost": [round(v, 2) for v in post["pos"]], "postGame": gp,
               "offTrack": b["offTrack"], "toPost": round(math.hypot(g[0] - gp[0], g[2] - gp[2]), 3),
               "side": "right" if side > 0 else "left", "plates": post["plates"], "text": out[key]["text"],
               "yawDiff": round(((ry - post["yaw"] + 180.0) % 360.0) - 180.0, 2)}
        if "hang" in b:
            row.update({k: b[k] for k in ("hang", "slid", "slide", "kind", "prev", "mph", "postedHere", "segment", "why") if k in b})
        report.append(row)
        stats["boards"] += 1
        stats["left" if side < 0 else "right"] += 1
    return dict(sorted(out.items())), report, dict(stats)


def spot(T, k, s, side, lat):
    """The board's plan spot (x, z) at sample k, s the reading direction's sign along that sample's tangent."""
    r = (s * T.TX[k], s * T.TZ[k])
    return np.array([T.X[k] + side * lat * r[1], T.Z[k] - side * lat * r[0]])


def slide(T, placed, ground, stats):
    """Moves each hanging board (see the module's notes) along its track, in place in `placed`: j and s become the
    new sample and reading sign; each hanging board gets hang (its post foot over DV's ground, m), slid (m, 0 when
    it stays), and slide (back: toward its readers; ahead), kind, prev, mph, segment, or why it stays."""
    S, segs = T.S, T.segs
    at_sample = collections.defaultdict(list)    # sample -> (board, its reading sign there)
    for b in placed:
        at_sample[b["j"]].append((b, b["s"]))
    spots = {id(b): spot(T, b["j"], b["s"], b["side"], b["lat"]) for b in placed}

    def same_way(k, sgn, me):
        """A board other than me at sample k read the way sign sgn reads along k's tangent."""
        return next((o for o, os_ in at_sample.get(k, ()) if o is not me and os_ == sgn), None)

    for b in placed:
        if b["bore"]:
            continue
        j, s = b["j"], b["s"]
        q0 = spots[id(b)]
        if T.on_bed(q0, T.Y[j]):
            continue
        hang = float(T.Y[j] - ground(q0[0], q0[1]))
        if not hang > HANG:
            continue
        stats["hanging"] += 1
        v = value(b["pl"])
        b.update({"hang": round(hang, 2), "slid": 0.0, "mph": v})
        # the last board read the same way before this one
        prev = None
        back = -1 if s > 0 else 1          # walking sign along j's tangent toward the readers
        for k, m, w, _ in T.walk(j, back):
            if m > SLIDE_BACK_REACH:
                break
            o = same_way(k, s if w == back else -s, b)
            if o is not None:     # an L/R board's higher limit: a slow-down from either is moved back
                prev = mph(o["pl"][1]) if o["pl"][0] == "limit" else max(mph(o["pl"][1][0]), mph(o["pl"][1][1]))
                break
        kind = "unknown" if prev is None else "slowDown" if v < prev else "speedUp" if v > prev else "same"
        b.update({"kind": kind, "prev": prev})
        ways = {"slowDown": ["back"], "speedUp": ["ahead"], "same": ["back", "ahead"], "unknown": ["back"]}[kind]
        # The track it moves over and onto is posted no lower than the board's own limit or, if that is lower, than
        # where it stood (Railroader's one limit for both ways can be under a DV board's): a slow-down moved back
        # and a speed-up moved ahead only lower the limit read over the stretch between, and the same limit leaves
        # it as it was. With no board behind it to tell which it is, no lower than its own.
        p0 = posted(S[segs[int(T.SI[j])]])
        floor = min(v, p0) if p0 is not None and kind != "unknown" else v
        b["postedHere"] = p0
        best, whys = None, []
        for way in ways:
            w0 = back if way == "back" else -back
            got, why, m = None, None, 0.0
            next_at = SLIDE_STEP
            for k, m, w, i in T.walk(j, w0):
                sk = s if w == w0 else -s                 # the reading sign along k's tangent
                if m > SLIDE_MAX:
                    why = "no spot within %d m %s" % (SLIDE_MAX, way)
                    break
                if same_way(k, sk, b) is not None:
                    why = "another board read the same way %.1f m %s" % (m, way)
                    break
                lim = posted(S[segs[i]])
                if lim is None or lim < floor:
                    why = "posted %s mph under %d, %.1f m %s" % (lim, floor, m, way)
                    break
                if m < next_at:
                    continue
                next_at = m + SLIDE_STEP
                if T.struct[k]:
                    continue
                q = spot(T, k, sk, b["side"], SIDE)
                if not T.foot_on_bed(q, T.Y[k]):
                    continue
                c = T.near(q[0], q[1], OTHER_CLEAR)
                if len(c):
                    d = np.hypot(T.X[c] - q[0], T.Z[c] - q[1])
                    if (d[T.struct[c]] < STRUCT_CLEAR).any() or d.min() < SIDE - 0.02:
                        continue
                    seg_c = T.SI[c]
                    if (d[seg_c != i] < OTHER_CLEAR).any():
                        # a sample of another segment that near: only this track's own neighbours may be
                        own = {i} | {int(T.SI[kk]) for kk in c[d < OTHER_CLEAR] if _joined(T, i, int(T.SI[kk]))}
                        if (d[~np.isin(seg_c, list(own))] < OTHER_CLEAR).any():
                            continue
                if any(np.hypot(*(spots[id(o)] - q)) < BOARD_GAP for o in placed if o is not b):
                    continue
                got = (m, k, sk, q)
                break
            else:
                why = "a switch or the track's end %.1f m %s" % (m, way)
            if got is not None and (best is None or got[0] < best[1][0]):
                best = (way, got)
            elif got is None:
                whys.append(why)
        if best is None:
            b["why"] = "; ".join(whys)
            stats["leftHanging"] += 1
            continue
        way, (m, k, sk, q) = best
        at_sample[j] = [e for e in at_sample[j] if e[0] is not b]
        at_sample[k].append((b, sk))
        b.update({"j": k, "s": sk, "lat": SIDE, "slid": round(m, 2), "slide": way, "segment": segs[int(T.SI[k])]})
        spots[id(b)] = q
        stats["moved"] += 1
        stats["maxSlide"] = max(stats.get("maxSlide", 0.0), round(m, 2))


def _joined(T, i, o):
    """Whether segments i and o (indices) share a node joining only the two of them: one track running on."""
    a, b = T.S[T.segs[i]], T.S[T.segs[o]]
    for n in {a["a"], a["b"]} & {b["a"], b["b"]}:
        if len(T.at[n]) == 2:
            return True
    return False
