"""DV's speed-limit posts as Railroader speed boards, for relay/dv/Signs.rl to post through the "signs" store.

Each DV post (signs.json in the work folder) with a SpeedLimit plate becomes one board keyed `dv:P<x>_<z>` (the post's
DV position in whole metres; a second post on the same metre gets `.2`).

Where (place). A post is found on DV's own track: its nearest DV track point among the tracks it reads along (within
REACH m; a post between two tracks may stand nearer a crossing one), with the metres along that DV track, the way it
is read (a post's forward vector points against its readers, tools/track/limits.py), its side of the reading
direction and its offset. That DV point is carried onto the pack's track through each segment's `_dv` pieces (which
DV track metres it lays, tools/track/convert.py), so the board stands on the same DV track (the same leg, the same side
of a switch's points) at the same metres along it, whatever the converted track's nodes are; a post whose DV track the
selection leaves out gets no board. The board is posed as the game poses lineside signs (PlayerSign.LinesidePose): its
pivot beside the rail on DV's side, at the rail's height, turned to face the trains that read it. Offset: DV's posts
stand 2.0 m from the centre, nearer than the game's own board clearance (2.1336 m, ConstructionMarkerPlacement), so
CAR_CLEAR, but on a curve at least CAR_HALF + BOARD_HALF + SWING / R, so a long car's overhang clears the board's edge.
In a bore that offset can put the board's edge on the liner wall, so there it stands nearer the track: its edge
WALL_CLEAR m inside the wall, but never nearer the track than CAR_CLEAR (bore_side). A board is in a bore where its
track is a tunnel segment, or where it would stand in a tunnel segment's liner footprint (in_liner: just in front of a
portal). On the outside of a curve the liner's straight pieces cut inside the rail; there a board's edge can stay up
to about 0.1 m into the wall.
Out of other tracks' way (nudge). DV stands some posts between tracks nearer than a car clears. A board whose post
(POST_DOWN under to POST_UP over its pivot) stands within CAR_CLEAR m of any track's centre whose cars (CAR_LOW
under the rail to CAR_HIGH over it) reach that height is moved along its own track, the least distance either way,
to the first spot clear of every track, on the same side and read the same way (never past a switch, another board
read that way or NUDGE_MAX m).
Which track (disambiguate). A board standing between its own track and another that runs beside it (beside: the
other track's centre on its side, at most BESIDE_GAP m past the board; an L/R board's own switch legs don't count)
could be read as the other track's. It goes to the other side of its own track at the same spot, back at its DV
point if it was nudged, when nothing runs beside it there, no car envelope reaches it and its post stands (sideSwap:
the one place a board leaves its post's side); else along its own track, the least distance either way, to the first
spot where it stands clear on either side with nothing beside it (never past a switch, another board read that way
or BESIDE_MAX m).
Text: DV's km/h in mph, rounded to 5 (at least 5); a post giving left and right routes' limits reads "L/R".
Positions are game coordinates (common.OFFSET applied), which is what the store takes.

The board (Railroader's tsr prefab, Speed Sign mesh, read from the game's assets): one 3.2 m post, its foot POST_DOWN m
under the pivot and its 0.6 m x 0.55 m face FACE_LO to FACE_HI m over it. The store takes only a pose, a style
(tsr, or milestone: the same mesh), text and colour. So where the ground under a board's spot is more than POST_DOWN
under the rail, its post hangs. The ground: open track's bed (within CORE_LINE m), else pack_ground, the ground as
terrain.py will write it as near as can be told (DV's, the sea plane, the dry beds' shore rise, fill banks off the
bed), taken POST_TOL m lower for a post to reach:
  - up to DROP_MAX m short, the board is set that much under the rail, so the foot reaches the ground and the face
    still stands over the rail;
  - beside a wood trestle (flags & 6 == 2), the board stands TRESTLE_LAT m out, clear of the bents' outer piles
    (TRESTLE_RAY m out, terrain.py), at rail height; if its own post doesn't reach the ground there either, it stands
    on a bracket: one more tsr prefab with no text, in the post's colour, laid flat (rx -90, its face up) square
    across the track under the board's foot (ARM_SINK m under it), its foot end ARM_OVER m past the board's post and
    its top end and face in under the deck, within the ties' reach, ARM_LEN m in. At POST_DOWN m under the rail it
    passes under the trestle's caps and stringers. It keeps clear of the bents' posts and of the girts and braces
    between them (trestle_near, the game's AutoTrestle timbers), of every track's car envelope, of pack_ground (by
    ARM_TOL m) and of open track's bed: where it can't, the board moves along its track (ARM_SHIFT m at most,
    armShift), and only then is the bracket turned in plan (ARM_TURNS). Not beside a steel span, nor beside a bare
    span: a wood trestle segment the game draws no trestle on (bare_spans), where nothing would hide the arm's inner
    end under the ties. There the board stands where its own post reaches the ground out at TRESTLE_LAT, up to
    BARE_SHIFT m along its track; else it slides like any other, and failing that stands beside the bare span with
    no arm (bareSpan), BARE_LIFT m over the rail, its post's foot level with the ties' tops (lift);
  - otherwise the board is moved along its track (slide), keeping its side, text and readers, to the nearest spot
    SLIDE_STEP m apart that is on its own track's bed with no bridge or tunnel track within STRUCT_CLEAR m, no other
    track within OTHER_CLEAR m and no other board within BOARD_GAP m: a slow-down (a lower limit than the last board
    read the same way before it) toward its readers, so it still warns before the change; a speed-up on past the
    structure, so nobody speeds up early; the same limit either way, the nearer; with no board found behind it
    (SLIDE_BACK_REACH m), toward its readers. Never past a switch, another board read the same way, SLIDE_MAX m, or
    track posted lower than the board (or than where it stood, if that is lower);
  - failing all of those it stays at DV's spot, hanging.
Tunnel boards: a board in a bore stands in the dark. When its readers come to it from a portal within REPEAT_MAX m and
it gives a lower limit than the last board they read (DV's own UpcomingSpeedDown works the same way: it warns of a
lower limit ahead), a repeater with the same text stands REPEAT_OUT m outside that portal, facing the same readers,
keyed `<board key>~r`, so the lower limit can be read in daylight. Only on the track's bed; never past a switch or
another board read that way.
"""
import collections, math

import numpy as np

import common
import dvgraph  # noqa: E402  tools/track/dvgraph.py: DV's own track, to find each post on it
import dvterrain  # noqa: E402  tools/terrain/dvterrain.py
import limits  # noqa: E402  tools/track/limits.py
import terrain  # noqa: E402  tools/dvpack/terrain.py: the bed's reach, the trestles' pile lines

REACH = 4.0       # m from a DV track's centre: DV's posts stand at 2.0 m
SIDE = 2.3        # m, the game's lineside sign offset (PlayerSign.LinesidePose)
CAR_CLEAR = 2.1336   # m, the nearest the game stands a board to track (ConstructionMarkerPlacement)
CAR_HALF = 1.6       # m, half the widest car's body
SWING = 50.0         # m^2: a car with trucks 20 m apart overhangs its track's centre by SWING / R m on a curve of radius R
CURVE_SPAN = 3.0     # m each way along the track over which the radius at a board is measured
# The game's bore liner is 8 straight pieces through the segment's Bezier at t = k/8, its walls
# LINER_HALF m each side of them (the liner mesh's 2.167 m, scaled 1.2). On a curve those pieces cut inside the rail,
# so the outer wall comes up to 0.5 m nearer it.
LINER_HALF = 2.167 * 1.2
BOARD_HALF = 0.3     # m, half the board across the track (the Speed Sign face is 0.6 m wide)
WALL_CLEAR = 0.3     # m from the board's edge to the liner wall
POST_DOWN = 1.9      # m from the board's pivot down to its post's foot (the Speed Sign mesh, 3.2 m tall)
POST_UP = 1.3        # m from the pivot up to the top of the face
FACE_LO, FACE_HI = 0.69, 1.24   # m over the pivot: the face
DROP_MAX = 0.6       # m a board may stand under the rail so its post reaches the ground (its face still over the rail)
BURY = 0.1           # m a dropped post's foot goes into the ground; a bracket clears the ground by this much
TRESTLE_LAT = terrain.TRESTLE_RAY + 0.45   # m out from the centre: a board beside a trestle clears its outer piles
POST_COLOR = "#1E1E1E"
TIE = 0.001          # m: track points this much further from a post than its nearest are as near
STYLE, COLOR = "tsr", "#E8BF30"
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
REPEAT_MAX = 150.0   # m from a bore board back to the portal its readers come in by, for a repeater
REPEAT_OUT = 10.0    # m outside the portal the repeater stands
CAR_HIGH = 4.8      # m over the rail: the top of a car's envelope (and CAR_LOW under it, its wheels' flanges)
CAR_LOW = 0.3
NUDGE_MAX = 60.0     # m along its track, the furthest a board is moved to clear another track
CLEAR_TOL = 0.005    # m
# A board between its own track and another one (beside): the other track's centre on the board's side, more than
# OTHER_MIN m out from its own track's and no more than BESIDE_GAP m past the board, within BESIDE_ALONG m along,
# running within BESIDE_TURN degrees of the same way and within BESIDE_DY m in height. An L/R board ignores the
# segments at any switch within LR_LEGS m of it (its own legs).
BESIDE_GAP = 3.5
OTHER_MIN = 0.5
BESIDE_ALONG = 3.0
BESIDE_TURN = 30.0
BESIDE_DY = 3.0
LR_LEGS = 15.0
BESIDE_MAX = 60.0    # m along its track, the furthest such a board is moved
# The bracket under a board beside a trestle: one bare post laid flat across the track under the board's foot (see
# the module's notes). The game's trestle (AutoTrestle): stringers from DECK_DROP to DECK_DROP + STRINGER_H under the
# rail, caps under them CAP_H deep and CAP_HALF m each side; each bent's posts POST_HALF m thick each way along the
# track, within BENT_HALF m of the centre at the arm's depth (the outer ones lean out 4.5 degrees); ties TIE_HALF m
# each side.
DECK_DROP, STRINGER_H, CAP_H, CAP_HALF = 0.365, 16 * 0.0254, 14 * 0.0254, 3.962408 / 2
BENT_POST_HALF = 6 * 0.0254
BENT_SP = 3.6576076  # m: the game's bent spacing before it is evened out over a trestle
GIRT_OFF = 6 * 0.0254 + 3 * 0.0254   # m: girts and braces stand this far off their post's centre line
GIRT_H, GIRT_HALF = 8 * 0.0254, 0.1  # m: a girt's depth, and half its section taken generously
BENT_HALF = 1.85
TIE_HALF = 1.3
ARM_LEN = POST_DOWN + POST_UP   # the bare post's length
ARM_HALF = 0.06      # m: half the post's thickness, taken generously
ARM_SINK = 0.03      # m the arm's axis is under the board's foot (the foot sits in the arm)
ARM_OVER = 0.1       # m the arm runs on past the board's post, outward
ARM_GAP = 0.05       # m between the arm (or its face) and a bent's post, along the track
ARM_TURNS = (0, 10, -10, 20, -20, 30, -30)   # degrees in plan off square to the track, tried in turn
ARM_SHIFT = 2.0      # m along its track a board with a bracket may move, so the bracket misses the bents
ARM_STEP = 0.1       # m between the points tested along the arm
BARE_SHIFT = 5.0     # m along its track a board beside a bare span may move to where its own post reaches the ground
# A board left hanging beside a bare span stands this much over the rail, so its post's foot is level with the ties'
# tops and nothing of it hangs under the deck (play-s8 bug 11): the store has no board without a post (tsr and
# milestone are the same mesh). The game's ties (Track.Lod.TieImpostor): centre Gauge.Standard.RailHeight (0.177) +
# 0.1 m under the rail, 0.18 m thick, so their tops 0.187 m and their undersides 0.367 m under it. The foot was level
# with the undersides (0.35 m), but the post stands 0.83 m out past the ties' ends, so from under the deck it showed
# below them (play-s9 bug 8); at the tops it is 0.18 m clear of them.
TIE_TOP = 0.177 + 0.1 - 0.09
BARE_LIFT = POST_DOWN - TIE_TOP
# The game's AutoTrestle builds a segment's trestle only once a ray from 10 m over each end control point (DECK_DROP
# under the track's end) hits the terrain within 50 m: an end more than BARE_REACH m over the ground gets none, ever.
BARE_REACH = 50.0 - 10.0 + 0.365
POST_TOL = 0.75      # m a post's foot reaches under pack_ground, which can be that much too high beside a bridge's end
ARM_TOL = 0.25       # m a bracket clears pack_ground by, which is at most about 0.2 m too low there
PIECE_FIT = 1.0      # m: a DV point this far past the end of its track's pieces still maps onto the nearest piece
KMH_PER_MPH = 1.609344


def mph(kmh):
    return max(5, int(round(kmh / KMH_PER_MPH / 5.0)) * 5)


def text_of(pl):
    kind, v = pl
    if kind == "limit":
        return str(mph(v))
    return "%d/%d" % (mph(v[0]), mph(v[1]))


def track_samples(S, N, segs, step=0.25):
    """x, y, z, unit plan tangent (x, z), the index in segs of the segment and metres along it, for points about
    `step` m apart."""
    xs, ys, zs, tx, tz, si, ds = [], [], [], [], [], [], []
    for i, sid in enumerate(segs):
        p, v, d, _ = common.sample(common.curve(N, S[sid]), step)
        t2 = np.maximum(np.hypot(v[:, 0], v[:, 2]), 1e-9)
        xs.append(p[:, 0]); ys.append(p[:, 1]); zs.append(p[:, 2]); tx.append(v[:, 0] / t2); tz.append(v[:, 2] / t2)
        si.append(np.full(len(p), i)); ds.append(d)
    return [np.concatenate(a) for a in (xs, ys, zs, tx, tz, si, ds)]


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


def bore_side(A, rail, out, c):
    """m from the rail's centre `rail` (x, z) along `out` (unit, plan) for a board in the bore whose liner axis is A:
    c, less what brings its far edge WALL_CLEAR m inside the wall, but at least CAR_CLEAR."""
    ab = A[1:] - A[:-1]
    for _ in range(3):
        q = rail + (c + BOARD_HALF) * out
        w = q - A[:-1]
        u = np.clip((w * ab).sum(1) / (ab * ab).sum(1), 0.0, 1.0)
        short = WALL_CLEAR - (LINER_HALF - float(np.hypot(*(w - u[:, None] * ab).T).min()))
        if short <= 1e-4 or c <= CAR_CLEAR:
            break
        c = max(CAR_CLEAR, c - short)
    return c


def clear_lat(radius):
    """The board's offset from the track's centre on a curve of `radius` m (inf: straight)."""
    return max(CAR_CLEAR, CAR_HALF + BOARD_HALF + SWING / radius)


class Track:
    """The selected track's samples (track_samples) with a plan grid, each segment's curve, the walk along them and
    the bed and clearance tests a moved board must pass."""

    def __init__(self, S, N, segs, cell=8.0):
        self.S, self.N, self.segs = S, N, segs
        self.X, self.Y, self.Z, self.TX, self.TZ, self.SI, self.D = track_samples(S, N, segs)
        self.cell = cell
        grid = collections.defaultdict(list)
        for i in range(len(self.X)):
            grid[(int(self.X[i] // cell), int(self.Z[i] // cell))].append(i)
        self.grid = {k: np.array(v) for k, v in grid.items()}
        self.idx = {sid: i for i, sid in enumerate(segs)}
        n = len(segs)
        self.start = np.searchsorted(self.SI, np.arange(n + 1))
        self.flags = np.array([S[sid].get("flags", 0) for sid in segs])
        self.struct = (self.flags[self.SI] & (common.FLAG_BRIDGE | common.FLAG_TUNNEL)) != 0
        self.bare = set()      # indices of the wood trestle segments the game draws no trestle on (bare_spans)
        self.at = collections.defaultdict(list)     # node -> its segments in the whole graph
        for sid, s in S.items():
            self.at[s["a"]].append(sid)
            self.at[s["b"]].append(sid)
        self._curves = {}

    def curve(self, sid):
        """(Bezier, arc table, length) of a segment as the game builds it."""
        if sid not in self._curves:
            P = common.curve(self.N, self.S[sid])
            tab = common.geom.arc_table(P)
            self._curves[sid] = (P, tab, float(tab[1][-1]))
        return self._curves[sid]

    def pose(self, sid, x):
        """Point (x, y, z) and unit plan tangent (x, z) toward b, x m along segment sid from its a end."""
        P, tab, L = self.curve(sid)
        t = common.geom.t_at(P, min(max(x, 0.0), L), tab)
        p = common.geom.bez(P, t)
        v = common.geom.bez_d(P, t)
        h = max(math.hypot(v[0], v[2]), 1e-9)
        return p, (v[0] / h, v[2] / h)

    def radius(self, sid, x):
        """The curve's radius in plan at x m along sid, over CURVE_SPAN m each way (inf on the straight)."""
        L = self.curve(sid)[2]
        a, b = max(0.0, x - CURVE_SPAN), min(L, x + CURVE_SPAN)
        if b - a < 0.5:
            return float("inf")
        (_, ta), (_, tb) = self.pose(sid, a), self.pose(sid, b)
        turn = abs(math.atan2(ta[0] * tb[1] - ta[1] * tb[0], ta[0] * tb[0] + ta[1] * tb[1]))
        return (b - a) / turn if turn > 1e-6 else float("inf")

    def sample_at(self, sid, x):
        """The sample of segment sid nearest x m along it."""
        i = self.idx[sid]
        lo, hi = int(self.start[i]), int(self.start[i + 1])
        return lo + int(np.argmin(np.abs(self.D[lo:hi] - x)))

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


def keyed(posts):
    """[(key, post)] for the posts with a speed plate, in a fixed order; the key from the post's DV position."""
    out, keys = [], collections.Counter()
    for post in sorted(posts, key=lambda p: (round(p["pos"][0], 2), round(p["pos"][2], 2), p["yaw"])):
        if limits.plates(post) is None:
            continue
        x, _, z = post["pos"]
        base = "dv:P%d_%d" % (round(x), round(z))
        keys[base] += 1
        out.append((base if keys[base] == 1 else "%s.%d" % (base, keys[base]), post))
    return out


class DVTrack:
    """DV's own track, dense (dvgraph.DV.track_points, 0.25 m), with a plan grid: where a post stands on it."""

    def __init__(self, dv=None, cell=8.0):
        self.dv = dv = dv if dv is not None else dvgraph.DV()
        ks, ss, ps, ts = [], [], [], []
        for k in sorted(dv.tracks):
            s, p, t, _ = dv.track_points(k)
            ks.append(np.full(len(s), k)); ss.append(s); ps.append(p); ts.append(t)
        self.K, self.s, self.p, self.t = np.concatenate(ks), np.concatenate(ss), np.concatenate(ps), np.concatenate(ts)
        self.cell = cell
        cx, cz = np.floor(self.p[:, 0] / cell).astype(np.int64), np.floor(self.p[:, 2] / cell).astype(np.int64)
        code = cx * 100000 + cz
        self.order = np.argsort(code, kind="stable")
        self.code = code[self.order]

    def near(self, x, z):
        cx, cz = int(math.floor(x / self.cell)), int(math.floor(z / self.cell))
        out = []
        for a in (-1, 0, 1):
            c0 = (cx + a) * 100000 + cz - 1
            lo, hi = np.searchsorted(self.code, [c0, c0 + 3])
            out.append(self.order[lo:hi])
        return np.concatenate(out)

    def place(self, post):
        """Where a post stands on DV's track: {track (id), d (m from its in end), rs (+1: read with the track's in->out),
        side (+1 right of the reading direction), lat (m), off (to the centre, m), crossing (a crossing track is
        nearer)}; or None (no track read along within REACH)."""
        x, _, z = post["pos"]
        c = self.near(x, z)
        if not len(c):
            return None
        d = np.hypot(self.p[c, 0] - x, self.p[c, 2] - z)
        th = np.maximum(np.hypot(self.t[c, 0], self.t[c, 2]), 1e-9)
        yaw = math.radians(post["yaw"])
        dot = (math.sin(yaw) * self.t[c, 0] + math.cos(yaw) * self.t[c, 2]) / th
        along = np.abs(dot) >= 0.5
        if not along.any() or float(d[along].min()) > REACH:
            return {"crosswise": True} if float(d.min()) <= REACH else None
        k = int(c[np.where(along)[0][int(np.argmin(d[along]))]])
        tt = self.t[k] / max(math.hypot(self.t[k, 0], self.t[k, 2]), 1e-9)
        a = (x - self.p[k, 0]) * tt[0] + (z - self.p[k, 2]) * tt[2]
        dk = float(dot[c == k][0])
        rs = -1 if dk > 0 else 1                  # read against the post's forward vector
        r = (rs * tt[0], rs * tt[2])
        lat = (x - self.p[k, 0]) * r[1] - (z - self.p[k, 2]) * r[0]      # right of r: (r1, -r0)
        L = self.dv.tracks[self.K[k]]["length"]
        return {"track": self.dv.tracks[self.K[k]]["id"], "d": float(min(max(self.s[k] + a, 0.0), L)), "rs": rs,
                "side": 1.0 if lat >= 0 else -1.0, "lat": round(abs(float(lat)), 3), "off": round(float(d[c == k][0]), 3),
                "crossing": not along[int(np.argmin(d))]}


def dv_pieces(S, segs):
    """DV track id -> [(lo, hi, segment, d at the segment's a end side, +1 if a->b runs with the track, metres of the
    piece's start from a, pack m per DV m)] from the selected segments' _dv pieces."""
    out = collections.defaultdict(list)
    for sid in segs:
        s = S[sid]
        sc = s["_length"] / s["_dv_length"] if s.get("_dv_length") else 1.0
        for tid, d0, d1, off in s.get("_dv", ()):
            out[tid].append((min(d0, d1), max(d0, d1), sid, d0, 1 if d1 >= d0 else -1, off, sc))
    return out


def to_pack(pieces, tid, d):
    """(segment, m from its a end, +1 if a->b runs with the DV track) for DV track tid's point d m from its in end, or
    None: the selection doesn't lay it (or not within PIECE_FIT m)."""
    best = None
    for lo, hi, sid, d0, sg, off, sc in pieces.get(tid, ()):
        gap = max(lo - d, d - hi, 0.0)
        if best is None or gap < best[0]:
            u = min(max(d, lo), hi)
            best = (gap, sid, (off + abs(u - d0)) * sc, sg)
    if best is None or best[0] > PIECE_FIT:
        return None
    return best[1], best[2], best[3]


def clearance(T, q, lo, hi):
    """m by which plan point q (x, z), with a post from height lo to hi, clears every track's car envelope:
    CAR_CLEAR from the track's centre, for track whose cars (CAR_LOW under the rail to CAR_HIGH over it) reach
    lo..hi. Negative: inside one. Its own track counts too (a board stands CAR_CLEAR or more from it)."""
    c = T.near(q[0], q[1], REACH)
    if not len(c):
        return float("inf")
    d = np.hypot(T.X[c] - q[0], T.Z[c] - q[1])
    m = (T.Y[c] - CAR_LOW < hi) & (T.Y[c] + CAR_HIGH > lo) & (d <= REACH)
    return float(d[m].min()) - CAR_CLEAR if m.any() else float("inf")


def post_span(y):
    """Heights (lo, hi) of a standing tsr prefab whose pivot is at y."""
    return y - POST_DOWN, y + POST_UP


def nudge(T, placed, stats):
    """Moves each board that stands inside another track's car envelope (clearance) along its own track, the least
    distance either way to a spot clear of every track, keeping its side and readers, at the offset for the curve
    there (clear_lat; a bore board keeps its own). Never past a switch, another board read the same way or NUDGE_MAX
    m. Each moved board gets nudged (m) and nudgeWay; one with no such spot keeps tooNear (m inside)."""
    at_sample = collections.defaultdict(list)
    for b in placed:
        at_sample[b["j"]].append((b, b["s"]))
    for b in placed:
        q = spot_at(T, b)
        inside = clearance(T, q, *post_span(b["y"]))
        if inside >= -CLEAR_TOL:
            continue
        stats["nearOtherTrack"] += 1
        best = None
        for w0 in (1, -1):
            for k, m, w, i in T.walk(b["j"], w0):
                if m > NUDGE_MAX or (best is not None and m >= best[0]):
                    break
                sk = b["s"] if w == w0 else -b["s"]
                if any(o is not b and os_ == sk for o, os_ in at_sample.get(k, ())):
                    break
                sid = T.segs[int(T.SI[k])]
                lat = b["lat"] if b["bore"] else clear_lat(T.radius(sid, float(T.D[k])))
                if clearance(T, spot(T, k, sk, b["side"], lat), *post_span(float(T.Y[k]))) >= -CLEAR_TOL:
                    best = (m, k, sk, lat, sid, "ahead" if (w0 == 1) == (b["s"] > 0) else "back")
                    break
        if best is None:
            b["tooNear"] = round(-inside, 3)
            stats["leftNear"] += 1
            continue
        m, k, sk, lat, sid, way = best
        at_sample[b["j"]] = [e for e in at_sample[b["j"]] if e[0] is not b]
        at_sample[k].append((b, sk))
        b.update({"j": k, "s": sk, "o": sk, "sid": sid, "x": float(T.D[k]), "y": float(T.Y[k]), "lat": lat,
                  "nudged": round(m, 2), "nudgeWay": way})
        stats["nudged"] += 1
        stats["maxNudge"] = max(stats.get("maxNudge", 0.0), round(m, 2))


def lr_legs(T, q, text):
    """Segment indices an L/R board (text with a "/") ignores as beside it: those at a switch node (three segments)
    within LR_LEGS m of plan point q. Empty for any other board."""
    if "/" not in text:
        return set()
    out = set()
    for k in T.near(q[0], q[1], LR_LEGS):
        sid = T.segs[int(T.SI[k])]
        for e in "ab":
            n = T.S[sid][e]
            if len(T.at[n]) == 3:
                x, _, z = T.N[n]["position"]
                if math.hypot(x - q[0], z - q[1]) <= LR_LEGS:
                    out |= {T.idx[o] for o in T.at[n] if o in T.idx}
    return out


def beside(T, k, s, side, lat, skip=()):
    """(the other track's segment, its offset from this one's centre) for the nearest other track the board at
    sample k (reading sign s along its tangent, side, offset lat) stands between this track and; or None. See
    BESIDE_GAP for what counts."""
    r = np.array([s * T.TX[k], s * T.TZ[k]])
    out = side * np.array([r[1], -r[0]])
    c = T.near(T.X[k], T.Z[k], lat + BESIDE_GAP)
    if not len(c):
        return None
    v = np.stack([T.X[c] - T.X[k], T.Z[c] - T.Z[k]], 1)
    along, off = v @ r, v @ out
    par = np.abs(T.TX[c] * r[0] + T.TZ[c] * r[1]) >= math.cos(math.radians(BESIDE_TURN))
    m = (np.abs(along) <= BESIDE_ALONG) & (off > OTHER_MIN) & (off <= lat + BESIDE_GAP) & par & \
        (np.abs(T.Y[c] - T.Y[k]) <= BESIDE_DY)
    if skip:
        m &= ~np.isin(T.SI[c], list(skip))
    if not m.any():
        return None
    i = int(np.argmin(np.where(m, off, np.inf)))
    return T.segs[int(T.SI[c[i]])], round(float(off[i]), 2)


def bare_spans(S, N, segs, ground):
    """The selected wood trestle segments (flags & 6 == 2) the game draws no trestle on: AutoTrestle waits for its ray
    from each end (BARE_REACH) to hit the terrain. terrain.py raises the ground to TRESTLE_END under the rail round
    each end node of every trestle but one whose end would need over TRESTLE_SPIRE m of raise (its spire test, on
    DV's ground no lower than the sea plane, as here), and that raise serves every segment meeting at the node. So a
    segment is bare where an end node is over BARE_REACH m above that ground and no raised trestle meets there."""
    gnd = lambda x, z: max(float(np.asarray(ground(np.asarray([x], float), np.asarray([z], float)))[0]), terrain.SEA)
    wood = [sid for sid in sorted(segs) if S[sid].get("flags", 0) & 6 == 2]
    over = {}
    for sid in wood:
        for e in "ab":
            n = S[sid][e]
            if n not in over:
                x, y, z = N[n]["position"]
                over[n] = y - gnd(x, z)
    spire = lambda sid: max(over[S[sid][e]] for e in "ab") - terrain.TRESTLE_END > terrain.TRESTLE_SPIRE
    raised = {S[sid][e] for sid in wood if not spire(sid) for e in "ab"}
    return {sid for sid in wood if any(over[S[sid][e]] > BARE_REACH and S[sid][e] not in raised for e in "ab")}


def shore_ground(ground):
    """(x, z) -> DV's ground at DV (x, z) as terrain.dv_ground lays it with no water drawn, short of its slope limit:
    no lower than the sea plane (terrain.SEA), and a dry sea or river bed risen to its shore (the land beside it,
    capped terrain.SHORE_TOP m over SEA, less terrain.SHORE_GRADE a metre in the same octagonal cone). Each 1 m cell
    of the bed reads only the cells within the rise's reach round it, once. A ground with no tile array (.T, a
    test's) gives its own height, no lower than SEA."""
    tiles = getattr(ground, "T", None)
    one = lambda x, z: float(np.asarray(ground(np.asarray([x], float), np.asarray([z], float)), dtype=np.float64)[0])
    if tiles is None:
        return lambda x, z: max(one(x, z), terrain.SEA)
    reach = int(math.ceil(terrain.SHORE_TOP / (terrain.SHORE_GRADE * math.cos(math.pi / 8)))) + 1
    nz, nx = tiles.shape
    memo = {}

    def cell(i, j):
        k = (i, j)
        if k not in memo:
            v = float(tiles[min(max(j, 0), nz - 1), min(max(i, 0), nx - 1)]) * dvterrain.TILE_SCALE
            if v < terrain.SEA:
                xi = np.clip(np.arange(i - reach, i + reach + 1), 0, nx - 1)
                zi = np.clip(np.arange(j - reach, j + reach + 1), 0, nz - 1)
                raw = np.asarray(tiles[np.ix_(zi, xi)], dtype=np.float64) * dvterrain.TILE_SCALE
                land = np.where(raw < terrain.SEA, -np.inf, np.minimum(raw, terrain.SEA + terrain.SHORE_TOP))
                v = max(terrain.SEA, float(terrain.cone_dilate8(land, terrain.SHORE_GRADE)[reach, reach]))
            memo[k] = v
        return memo[k]

    def at(x, z):
        i, j = int(math.floor(x)), int(math.floor(z))
        fu, fv = x - i, z - j
        return ((cell(i, j) * (1 - fu) + cell(i + 1, j) * fu) * (1 - fv)
                + (cell(i, j + 1) * (1 - fu) + cell(i + 1, j + 1) * fu) * fv)
    return at


def pack_ground(T, dvg, x, z):
    """The ground terrain.py writes at DV (x, z), as near as can be told before it is written (to about 0.2 m
    beside a bridge's end): DV's ground as shore_ground gives it (dvg: no lower than the sea plane, the dry beds risen
    to their shores), and no lower than the fill bank falling at terrain.FILL_SLOPE from the bed of the nearest open
    track within 8 m (the bed terrain.CORE_LINE m each side of its centre and terrain.EXTEND m past its end,
    DEPTH_LINE or DEPTH_YARD under its rail). It leaves out the slope limit and the raise under trestles, which only
    lift ground far below."""
    g = max(dvg(x, z), terrain.SEA)
    c = T.near(x, z, 8.0)
    c = c[~T.struct[c]] if len(c) else c
    if len(c):
        k = int(c[int(np.argmin(np.hypot(T.X[c] - x, T.Z[c] - z)))])
        vx, vz = x - T.X[k], z - T.Z[k]
        along, lat = abs(vx * T.TX[k] + vz * T.TZ[k]), abs(vx * T.TZ[k] - vz * T.TX[k])
        past = max(0.0, along - terrain.EXTEND) if along > terrain.ALONG else 0.0
        depth = common.DEPTH_YARD if T.flags[int(T.SI[k])] & common.FLAG_YARD else common.DEPTH_LINE
        g = max(g, float(T.Y[k]) - depth - terrain.FILL_SLOPE * math.hypot(max(0.0, lat - terrain.CORE_LINE), past))
    return g


def stands(T, q, y, gnd):
    """Whether a board's post at plan spot q, pivot y, reaches the ground there: on open track's bed, or DV's ground
    no further under its foot than a drop takes up."""
    return T.foot_on_bed(q, y) or (y - POST_DOWN) - gnd(q[0], q[1]) + BURY <= DROP_MAX


def disambiguate(T, placed, stats, gnd):
    """Moves each board out of the bore that stands between its own track and another (beside), where a driver
    can't tell which track it's for. From its DV point (where a nudged board started): to the other side of its own
    track there when nothing is beside it there, no car envelope reaches it and its post stands; else along its own
    track, the least distance either way (BESIDE_MAX m at most; never past a switch or another board read the same
    way), to the first spot where it stands clear on either side with nothing beside it. Keeps its readers and
    facing; the offset is the curve's (clear_lat). Each such board gets beside (the other track and its offset),
    sideSwap where it stands on the other side from DV's post, besideMoved (m from its DV point) and besideWay where
    it moves, unNudged (m) where that undoes a nudge; one with no such spot stays and gets besideLeft."""
    at_sample = collections.defaultdict(list)
    for b in placed:
        at_sample[b["j"]].append((b, b["s"]))
    spots = {id(b): spot_at(T, b) for b in placed}

    def ok(k, sk, side, lat, skip, me):
        q = spot(T, k, sk, side, lat)
        y = float(T.Y[k])
        if T.struct[k] or clearance(T, q, *post_span(y)) < -CLEAR_TOL or not stands(T, q, y, gnd) or \
                any(np.hypot(*(spots[id(o)] - q)) < BOARD_GAP for o in placed if o is not me):
            return None
        return q if beside(T, k, sk, side, lat, skip) is None else None

    for b in placed:
        if b["bore"]:
            continue
        skip = lr_legs(T, np.array(T.pose(b["sid"], b["x"])[0])[[0, 2]], text_of(b["pl"]))
        got = beside(T, b["j"], b["s"], b["side"], b["lat"], skip)
        if got is None:
            continue
        stats["beside"] += 1
        b["beside"] = list(got)
        h = b["home"]
        best = None
        lat = clear_lat(T.radius(h["sid"], h["x"]))
        q = ok(h["j"], h["s"], -b["side"], lat, skip, b)
        if q is not None:
            best = (0.0, h["j"], h["s"], -b["side"], lat, q, None)
        for w0 in (1, -1):
            next_at = SLIDE_STEP
            for k, m, w, i in T.walk(h["j"], w0):
                if best is not None or m > BESIDE_MAX:
                    break
                sk = h["s"] if w == w0 else -h["s"]
                if any(o is not b and os_ == sk for o, os_ in at_sample.get(k, ())):
                    break
                if m < next_at:
                    continue
                next_at = m + SLIDE_STEP
                lk = clear_lat(T.radius(T.segs[i], float(T.D[k])))
                for side in (b["side"], -b["side"]):
                    q = ok(k, sk, side, lk, skip, b)
                    if q is not None and (best is None or m < best[0]):
                        best = (m, k, sk, side, lk, q, "ahead" if (w0 == 1) == (h["s"] > 0) else "back")
                        break
            if best is not None and best[0] == 0.0:
                break
        # the walk above stops at the first spot found each way; the nearer of the two wins
        if best is None:
            b["besideLeft"] = True
            stats["besideLeft"] += 1
            continue
        m, k, sk, side, lk, q, way = best
        at_sample[b["j"]] = [e for e in at_sample[b["j"]] if e[0] is not b]
        at_sample[k].append((b, sk))
        if b.get("nudged"):
            b["unNudged"] = b.pop("nudged")
            b.pop("nudgeWay", None)
            stats["unNudged"] += 1
        if side != b["side"]:
            b["sideSwap"] = True
            stats["sideSwap"] += 1
        if m == 0.0:
            b.update(h)
        else:
            b.update({"j": k, "s": sk, "o": sk, "sid": T.segs[int(T.SI[k])], "x": float(T.D[k]), "y": float(T.Y[k]),
                      "besideMoved": round(m, 2), "besideWay": way})
            stats["besideMoved"] += 1
            stats["maxBesideMove"] = max(stats.get("maxBesideMove", 0.0), round(m, 2))
        b.update({"side": side, "lat": lk})
        spots[id(b)] = q


def boards(S, N, segs, posts, ground=None, dv=None):
    """The boards ({key: store dictionary}), a report row each and counts. ground: DV's ground (x, z) -> m,
    dvterrain.Ground() when not given; dv: dvgraph.DV() when not given."""
    T = Track(S, N, segs)
    D = DVTrack(dv)
    pieces = dv_pieces(S, segs)
    ground = ground if ground is not None else dvterrain.Ground()
    dvg = shore_ground(ground)
    est = lambda x, z: pack_ground(T, dvg, x, z)
    T.bare = {T.idx[sid] for sid in bare_spans(S, N, segs, ground)}
    gnd = lambda x, z: est(x, z) - POST_TOL        # where a post must reach: the ground taken no higher than it may be
    axes = {}
    placed, stats = [], collections.Counter()
    stats["bareSpans"] = len(T.bare)
    tun = lambda sid: bool(S[sid].get("flags", 0) & common.FLAG_TUNNEL)
    for key, post in keyed(posts):
        pl = limits.plates(post)
        at = D.place(post)
        if at is None or at.get("crosswise"):
            stats["crosswise" if at else "offTrack"] += 1
            continue
        stats["nearerCrossingTrack"] += at["crossing"]
        got = to_pack(pieces, at["track"], at["d"])
        if got is None:
            stats["offSelection"] += 1
            continue
        sid, x, sg = got
        o = at["rs"] * sg                         # reading sign along the segment a->b
        p, t = T.pose(sid, x)
        r = (o * t[0], o * t[1])
        right = (r[1], -r[0])                     # Unity: rotation * (1, 0, 0) for forward (r0, 0, r1)
        out_ = at["side"] * np.array(right)
        rail = np.array([p[0], p[2]])
        lat = clear_lat(T.radius(sid, x))
        bore = sid if tun(sid) else None
        if bore is None:          # the track open, the board inside a tunnel's liner all the same
            c = T.near(p[0], p[2], REACH)
            for sj in sorted({segs[int(T.SI[i])] for i in c if math.hypot(T.X[i] - p[0], T.Z[i] - p[2]) <= REACH}):
                if tun(sj):
                    if sj not in axes:
                        axes[sj] = liner_axis(N, S[sj])
                    if in_liner(axes[sj], rail + lat * out_):
                        bore = sj
                        break
        if bore is not None:
            if bore not in axes:
                axes[bore] = liner_axis(N, S[bore])
            lat0 = lat
            lat = bore_side(axes[bore], rail, out_, lat)
            stats["inBore"] += 1
            stats["boreNearer"] += lat < lat0
        placed.append({"key": key, "post": post, "pl": pl, "dv": at, "sid": sid, "x": x, "o": o, "side": at["side"],
                       "lat": lat, "bore": bore is not None, "j": T.sample_at(sid, x), "s": o, "y": float(p[1]),
                       "drop": 0.0})
        placed[-1]["home"] = {k_: placed[-1][k_] for k_ in ("sid", "x", "o", "j", "s", "y")}
    nudge(T, placed, stats)
    disambiguate(T, placed, stats, gnd)
    # posts that hang: drop, a bracket under the post, or slide
    for b in placed:
        if b["bore"]:
            continue
        q = spot_at(T, b)
        if T.on_bed(q, b["y"]):
            continue
        need = (b["y"] - POST_DOWN) - gnd(q[0], q[1])
        if need <= 0:
            continue
        stats["hanging"] += 1
        b["hang"] = round(need, 2)
        if need + BURY <= DROP_MAX:
            b["drop"] = round(need + BURY, 3)
            stats["dropped"] += 1
            continue
        got = bracket(T, b, gnd, est, [spot_at(T, o) for o in placed if o is not b])
        if got is not None:
            m, k, sk, b["lat"], b["arm"] = got
            b["trestleLat"] = True
            if m:
                b.update({"j": k, "s": sk, "o": sk, "sid": T.segs[int(T.SI[k])], "x": float(T.D[k]),
                          "y": float(T.Y[k]), "armShift": round(m, 2)})
                stats["bracketShifted"] += 1
                stats["maxBracketShift"] = max(stats.get("maxBracketShift", 0.0), round(m, 2))
            stats["brackets" if b["arm"] else "outFromTrestle"] += 1
            if b["arm"] and b["arm"]["turn"]:
                stats["bracketsTurned"] += 1
            continue
        if int(T.SI[b["j"]]) in T.bare:
            b["bareSpan"] = b["sid"]       # left hanging if it can't slide either: checks.py lets it
            stats["besideBareSpan"] += 1
        b["needSlide"] = True
    slide(T, placed, stats)
    repeaters = repeat(T, placed, stats)
    out, report = {}, []
    for b in placed + repeaters:
        post, side, lat = b["post"], b["side"], b["lat"]
        if b.get("slid") or b.get("repeat"):
            k, sk = b["j"], b["s"]
            p = (T.X[k], T.Y[k], T.Z[k])
            r = (sk * T.TX[k], sk * T.TZ[k])
            sid, x = T.segs[int(T.SI[k])], float(T.D[k])
        else:
            sid, x = b["sid"], b["x"]
            p, t = T.pose(sid, x)
            r = (b["o"] * t[0], b["o"] * t[1])
        right = (r[1], -r[0])
        bx, bz = p[0] + side * lat * right[0], p[2] + side * lat * right[1]
        if b.get("bareSpan") and not b.get("slid"):
            b["lift"] = round(BARE_LIFT, 3)
        by = float(p[1]) - b.get("drop", 0.0) + b.get("lift", 0.0)
        ry = math.degrees(math.atan2(-r[0], -r[1])) % 360.0
        key = b["key"]
        g = common.to_game([bx, by, bz])
        out[key] = {"px": g[0], "py": g[1], "pz": g[2], "rx": 0.0, "ry": round(ry, 2), "rz": 0.0,
                    "style": STYLE, "text": text_of(b["pl"]), "color": COLOR}
        arm = b.get("arm")
        if arm:
            ga = common.to_game(arm["pivot"])
            out[key + "~a1"] = {"px": ga[0], "py": ga[1], "pz": ga[2], "rx": -90.0, "ry": round(arm["ry"], 2),
                                "rz": 0.0, "style": STYLE, "text": "", "color": POST_COLOR}
        gp = common.to_game(post["pos"])
        at = b["dv"]
        row = {"key": key, "dvPost": [round(v, 2) for v in post["pos"]], "dvYaw": post["yaw"], "postGame": gp, "text": out[key]["text"],
               "plates": post["plates"], "track": at["track"], "d": round(at["d"], 2), "segment": sid,
               "x": round(x, 2), "side": "right" if side > 0 else "left", "lat": round(lat, 3),
               "dvLat": at["lat"], "offTrack": at["off"], "bore": b["bore"],
               "toPost": round(math.hypot(g[0] - gp[0], g[2] - gp[2]), 3),
               "yawDiff": round(((ry - post["yaw"] + 180.0) % 360.0) - 180.0, 2)}
        for k_ in ("hang", "drop", "slide", "kind", "prev", "mph", "postedHere", "why", "repeat", "of", "portal", "noRepeat", "nudged",
                   "nudgeWay", "tooNear", "trestleLat", "armShift", "bareSpan", "lift", "beside", "sideSwap", "besideMoved", "besideWay", "besideLeft", "unNudged"):
            if b.get(k_):
                row[k_] = b[k_]
        if "needSlide" in b:
            row["slid"] = b.get("slid", 0.0)
        if arm:
            row["bracket"] = {"turn": arm["turn"], "inner": arm["inner"], "armY": arm["pivot"][1]}
        report.append(row)
        stats["repeaters" if b.get("repeat") else "boards"] += 1
        if not b.get("repeat"):
            stats["left" if side < 0 else "right"] += 1
    return dict(sorted(out.items())), report, dict(stats)


def spot_at(T, b, lat=None):
    """The plan spot (x, z) of a placed board at its own DV point (or at offset lat)."""
    p, t = T.pose(b["sid"], b["x"])
    r = (b["o"] * t[0], b["o"] * t[1])
    c = b["lat"] if lat is None else lat
    return np.array([p[0] + b["side"] * c * r[1], p[2] - b["side"] * c * r[0]])


def trestle_near(T, q, ya, reach=8.0):
    """The game's trestle timbers (AutoTrestle) round plan point q that a bracket at height ya can meet, on the wood
    trestle segments with track within reach m of q: (bents [(plan centre (x, z), unit plan tangent (x, z))] at
    terrain.bent_stations, beams [(end (x, y, z), end (x, y, z))]: the girts across each bent and, in each side's
    outer post line, the braces along it and the X braces between girt levels, down to 3.5 m under ya). Girt
    levels: the first under the caps at each bent, then every 0.8 x the bent spacing under the middle bent's cap;
    each is taken to be there (the game leaves out those under the deepest bent's foot)."""
    bents, beams = [], []
    tilt = math.tan(math.radians(4.5))
    for i in sorted({int(i) for i in T.SI[T.near(q[0], q[1], reach)]}):
        if T.flags[i] & 6 != 2 or i in T.bare:
            continue
        sid = T.segs[i]
        L = T.curve(sid)[2]
        end = lambda node: all(T.S[o].get("flags", 0) & common.FLAG_BRIDGE for o in T.at[node] if o != sid and o in T.idx)
        st = sorted(terrain.bent_stations(L, end(T.S[sid]["a"]), end(T.S[sid]["b"])))
        n = int(round((L - 2.0) / BENT_SP))
        sp = BENT_SP if n <= 1 else (L - 2.0) / (n + n % 2)
        mid = T.pose(sid, st[len(st) // 2])[0][1] - DECK_DROP - STRINGER_H
        pose = []
        for s in st:
            p, t = T.pose(sid, s)
            c, tb = np.array([p[0], p[2]]), np.array(t)
            bents.append((c, tb))
            pose.append((c, tb, np.array([tb[1], -tb[0]]), float(p[1])))

        def lev(k, j):          # girt level j's post point height at bent k
            return pose[k][3] - DECK_DROP - STRINGER_H - 1.5 * CAP_H if j == 0 else mid - CAP_H / 2 - j * 0.8 * sp

        def at(k, h, side, face, along=0.0):   # a point on bent k's outer post line, height h
            c, tb, nb, y = pose[k]
            lat = 1.481 + (y - DECK_DROP - STRINGER_H - CAP_H / 2 - h) * tilt + face
            return np.array([c[0] + side * lat * nb[0] + along * tb[0], h, c[1] + side * lat * nb[1] + along * tb[1]])
        J = 0
        while J < 12 and min(lev(k, J + 1) for k in range(len(st))) > ya - 3.5:
            J += 1
        J += 1
        for side in (1.0, -1.0):
            for k in range(len(st)):
                for j in range(1, J + 1):
                    beams.append((at(k, lev(k, j), side, 0.0, -GIRT_OFF), at(k, lev(k, j), -side, 0.0, -GIRT_OFF)))
            for k in range(len(st) - 1):
                if st[k + 1] - st[k] < 2.0:
                    continue
                for j in range(J + 1):
                    beams.append((at(k, lev(k, j), side, GIRT_OFF), at(k + 1, lev(k + 1, j + 1) + 2 * GIRT_H, side, GIRT_OFF)))
                    beams.append((at(k + 1, lev(k + 1, j), side, -GIRT_OFF), at(k, lev(k, j + 1) + 2 * GIRT_H, side, -GIRT_OFF)))
                    if j:
                        beams.append((at(k, lev(k, j) + GIRT_H, side, GIRT_OFF), at(k + 1, lev(k + 1, j) + GIRT_H, side, GIRT_OFF)))
    return bents, beams


def seg_dist(P, a, b):
    """Distances from points P (n, 3) to the segment a-b."""
    ab = b - a
    u = np.clip(((P - a) @ ab) / max(float(ab @ ab), 1e-12), 0.0, 1.0)
    return np.linalg.norm(P - (a + u[:, None] * ab), axis=1)


def arm_points(P, d):
    """Plan points (x, z) of a bracket's bare post, pivot P (x, z), its foot end out along d (unit, plan): along its
    axis every ARM_STEP m (foot end to top), and over its face (lying flat, 0.6 m across)."""
    xl = np.array([-d[1], d[0]])
    axis = [P + (POST_DOWN - u) * d for u in np.arange(0.0, ARM_LEN + 1e-9, ARM_STEP)]
    face = [P - u * d + v * xl for u in (FACE_LO, (FACE_LO + FACE_HI) / 2, FACE_HI) for v in (-0.3, -0.15, 0.0, 0.15, 0.3)]
    return np.array(axis), np.array(face)


def bracket(T, b, gnd, est, others):
    """For a board beside a wood trestle whose post hangs: (m it moves along its track, its sample, reading sign
    there, offset, its bracket or None where its own post reaches the ground out there), or None where it can't have
    one (see the module's notes). Beside a bare span (T.bare) only the spots where its own post reaches the ground,
    up to BARE_SHIFT m along; a bracket only beside a trestle the game draws, up to ARM_SHIFT m along. gnd, est: the
    ground a post must reach, and the ground as written as near as pack_ground tells it; others: the other boards'
    plan spots. The bracket: {pivot (x, y, z), ry (degrees;
    rx -90: its top end points away from ry, its face up), turn (degrees off square), inner (m from the track's
    centre to its top end, + on the board's side)}."""
    if T.flags[int(T.SI[b["j"]])] & 6 != 2:
        return None
    reach = BARE_SHIFT if int(T.SI[b["j"]]) in T.bare else ARM_SHIFT
    cands = [(0.0, b["j"], b["s"])]
    for w0 in (1, -1):
        for k, m, w, _ in T.walk(b["j"], w0):
            if m > reach:
                break
            cands.append((m, k, b["s"] if w == w0 else -b["s"]))
    cands.sort(key=lambda c: c[0])
    why = b.setdefault("armWhy", collections.Counter())
    for turns in ((0,), ARM_TURNS[1:]):   # square to the track, moved up to ARM_SHIFT m, before turned
        for m, k, sk in cands:
            i = int(T.SI[k])
            if T.flags[i] & 6 != 2:
                why["offTrestle"] += 1
                continue
            if i not in T.bare and m > ARM_SHIFT:
                continue
            if m == 0:
                p, t = T.pose(b["sid"], b["x"])
                r = np.array([b["o"] * t[0], b["o"] * t[1]])
                lat = max(b["lat"], TRESTLE_LAT)
                y0 = b["y"]
            else:
                p, r = (T.X[k], T.Y[k], T.Z[k]), np.array([sk * T.TX[k], sk * T.TZ[k]])
                lat = max(clear_lat(T.radius(T.segs[i], float(T.D[k]))), TRESTLE_LAT)
                y0 = float(T.Y[k])
            out = b["side"] * np.array([r[1], -r[0]])
            rail = np.array([p[0], p[2]])
            q = rail + lat * out
            if m and any(np.hypot(*(o - q)) < BOARD_GAP for o in others):
                why["board"] += 1
                continue
            if clearance(T, q, y0 - POST_DOWN, y0 + POST_UP) < -CLEAR_TOL:
                why["boardTrack"] += 1
                continue                    # out there it would stand in another track's way
            g = min(gnd(*(q + c * BOARD_HALF * r)) for c in (-1.0, 0.0, 1.0))
            if (y0 - POST_DOWN) - g <= 0:
                return m, k, sk, lat, None  # out at the trestle's offset its own post reaches the ground
            if i in T.bare:
                why["bareSpan"] += 1
                continue                    # no trestle there to hide the arm's inner end
            ya = y0 - POST_DOWN - ARM_SINK
            bents, beams = trestle_near(T, q, ya)
            for turn in turns:
                a = math.radians(turn)
                d = math.cos(a) * out + math.sin(a) * r
                P = q + (ARM_OVER - POST_DOWN) * d
                inner = float((P - POST_UP * d - rail) @ out)
                if abs(inner) > TIE_HALF - 0.1:
                    why["inner"] += 1
                    continue
                axis, face = arm_points(P, d)
                hit = False
                for c, tb in bents:
                    nb = np.array([tb[1], -tb[0]])
                    for pts, gap in ((axis, BENT_POST_HALF + ARM_HALF + ARM_GAP), (face, BENT_POST_HALF + ARM_GAP)):
                        rel = pts - c
                        if ((np.abs(rel @ tb) < gap) & (np.abs(rel @ nb) <= BENT_HALF)).any():
                            hit = True
                if hit:
                    why["bent"] += 1
                    continue
                pts = np.concatenate([axis, face])
                p3 = np.stack([pts[:, 0], np.full(len(pts), ya), pts[:, 1]], 1)
                if any((seg_dist(p3, e0, e1) < GIRT_HALF + ARM_HALF + ARM_GAP).any() for e0, e1 in beams):
                    why["brace"] += 1
                    continue
                if any(clearance(T, x, ya - ARM_HALF, ya + ARM_HALF) < -CLEAR_TOL for x in pts):
                    why["track"] += 1
                    continue
                if any(est(x[0], x[1]) + ARM_TOL > ya - ARM_HALF - BURY for x in pts):
                    why["ground"] += 1
                    continue
                if any(T.on_bed(x, y0) for x in pts):
                    why["bed"] += 1
                    continue
                return m, k, sk, lat, {"pivot": [float(P[0]), round(ya, 4), float(P[1])],
                                       "ry": math.degrees(math.atan2(d[0], d[1])) % 360.0, "turn": turn, "inner": round(inner, 2)}
    return None


def slide(T, placed, stats):
    """Moves each board marked needSlide (see the module's notes) along its track, in place in `placed`: j and s
    become the new sample and reading sign; each gets slid (m, 0 when it stays), and slide (back: toward its readers;
    ahead), kind, prev, mph, postedHere, or why it stays."""
    S, segs = T.S, T.segs
    at_sample = collections.defaultdict(list)    # sample -> (board, its reading sign there)
    for b in placed:
        at_sample[b["j"]].append((b, b["s"]))
    spots = {id(b): spot_at(T, b) for b in placed}

    def same_way(k, sgn, me):
        """A board other than me at sample k read the way sign sgn reads along k's tangent."""
        return next((o for o, os_ in at_sample.get(k, ()) if o is not me and os_ == sgn), None)

    for b in placed:
        if not b.get("needSlide"):
            continue
        j, s = b["j"], b["s"]
        v = value(b["pl"])
        b.update({"slid": 0.0, "mph": v})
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
                q = spot(T, k, sk, b["side"], b["lat"])
                if not T.foot_on_bed(q, T.Y[k]):
                    continue
                c = T.near(q[0], q[1], OTHER_CLEAR)
                if len(c):
                    d = np.hypot(T.X[c] - q[0], T.Z[c] - q[1])
                    if (d[T.struct[c]] < STRUCT_CLEAR).any() or d.min() < b["lat"] - 0.02:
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
        b.update({"j": k, "s": sk, "slid": round(m, 2), "slide": way})
        spots[id(b)] = q
        stats["moved"] += 1
        stats["maxSlide"] = max(stats.get("maxSlide", 0.0), round(m, 2))


def spot(T, k, s, side, lat):
    """The board's plan spot (x, z) at sample k, s the reading direction's sign along that sample's tangent."""
    r = (s * T.TX[k], s * T.TZ[k])
    return np.array([T.X[k] + side * lat * r[1], T.Z[k] - side * lat * r[0]])


def repeat(T, placed, stats):
    """Repeaters for bore boards (see the module's notes): placed-like entries with repeat True, at a sample in
    daylight before the portal the board's readers come in by."""
    S, segs = T.S, T.segs
    at_sample = collections.defaultdict(list)
    for b in placed:
        at_sample[b["j"]].append((b, b["s"]))
    out = []
    for b in placed:
        if not b["bore"]:
            continue
        j, s = b["j"], b["s"]
        v = value(b["pl"])
        back = -1 if s > 0 else 1
        portal, prev, why = None, None, None
        for k, m, w, i in T.walk(j, back):
            sk = s if w == back else -s
            if m > SLIDE_BACK_REACH:
                break
            o = next((o for o, os_ in at_sample.get(k, ()) if o is not b and os_ == sk), None)
            if o is not None:
                prev = value(o["pl"]) if o["pl"][0] == "limit" else max(mph(o["pl"][1][0]), mph(o["pl"][1][1]))
                if portal is None:
                    why = "another board read the same way in the bore"
                break
            if portal is None and not (T.flags[i] & common.FLAG_TUNNEL):
                portal = (k, m, sk, w)
        why = why or ("no portal within %d m" % SLIDE_BACK_REACH if portal is None else
                      "the portal %.0f m back" % portal[1] if portal[1] > REPEAT_MAX else
                      "no board before it" if prev is None else
                      "not lower than the board before it (%d)" % prev if v >= prev else None)
        if why:
            b["noRepeat"] = why
            continue
        # REPEAT_OUT m on from the portal, still before any other board, switch or end
        k0, m0, sk0, w0 = portal
        spot_k = None
        for k, m, w, i in T.walk(k0, w0):
            sk = sk0 if w == w0 else -sk0
            if at_sample.get(k) and any(os_ == sk for _, os_ in at_sample[k]):
                break
            if T.flags[i] & common.FLAG_TUNNEL:
                continue
            if m >= REPEAT_OUT:
                spot_k = (k, sk)
                break
        if spot_k is None:
            b["noRepeat"] = "a board or the track's end within %d m of the portal" % REPEAT_OUT
            continue
        k, sk = spot_k
        lat = clear_lat(T.radius(segs[int(T.SI[k])], float(T.D[k])))
        if not T.foot_on_bed(spot(T, k, sk, b["side"], lat), T.Y[k]):
            b["noRepeat"] = "off the bed outside the portal"
            continue
        out.append({"key": b["key"] + "~r", "post": b["post"], "pl": b["pl"], "dv": b["dv"], "side": b["side"],
                    "lat": lat, "bore": False, "j": k, "s": sk, "repeat": True, "of": b["key"],
                    "portal": round(portal[1], 1)})
        stats["repeated"] += 1
    return out


def _joined(T, i, o):
    """Whether segments i and o (indices) share a node joining only the two of them: one track running on."""
    a, b = T.S[T.segs[i]], T.S[T.segs[o]]
    for n in {a["a"], a["b"]} & {b["a"], b["b"]}:
        if len(T.at[n]) == 2:
            return True
    return False
