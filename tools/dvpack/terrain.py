"""Railroader terrain tiles for a selection of DV track: DV's own ground, shaped under the track as laid.

Ground: tools/terrain/dvterrain.py's Ground (DV's 1 m terrain tiles, bilinear; read-only), sampled at each Railroader
tile vertex through the DV -> game transform (common.py).

Shaping, under every selected segment that is not a bridge or tunnel:
- The bed: the segment's own curve as Railroader builds it, sampled every 0.5 m. A ground vertex takes its nearest bed
  point by distance square to the track (a vertex beyond a run's end is not under it, so a portal's hillside or a
  bridge's gap is left alone).
- Target: the rail less DV's ballast depth there, 0.68 m on running lines and 0.25 m in yards:
  at each bed point DV's own rail-to-ground, held to 0.25..0.68 m, where DV's ground there is the bed (-0.2..1.2 m
  under the rail), so DV's transitions carry over; elsewhere (our line off DV's, a fill or cut) the segment's depth,
  the median of rail - ground along it snapped to the nearer of the two, or by class where none is on the bed.
- Weight: 1 to CORE m from the centre (3.0 m on lines, DV's 6.2 m bed; 2.0 m in yards, half a track spacing),
  falling by a cosine to 0 at CORE + BLEND (7 m): ground = DV + w (target - DV).
- Turntables (Railroader's 15 m model): the pit, to 14.6 m, at the rail less PIT m, a ring at the yard bed out to
  16 m (or 1 m past DV's own pit where that's wider: the museum's), blended out over 6 m more. Railroader shapes
  nothing for a turntable; the pit's depth is checked by eye in game.
- Banks (bank_limit): round the track cores a fill bank falls 0.5 m a metre for its first 15 m, a cut face rises
  0.5 m a metre for its first 10 m (the game's Rock texture starts at ~0.48), then both at SLOPE, and from STEEP_FROM
  m out at STEEP till they meet a SLOPE bank from the track (so neither runs on along a SLOPE hillside); within END_ZONE m
  of a tunnel's end, over DV's water, and wherever two tracks' banks disagree, at SLOPE. Within END_ZONE m of a
  bridge's end a cut face rises at SLOPE, but a fill bank falls as anywhere else, so an approach's fill (and a
  junction's beside it) slopes out under the first bents rather than standing as a rock wall either side of the deck.
  A low bridge end (its bed's band within FAN_LOW m of the water plane) falls at FILL_SLOPE all the way down, over DV's water
  too while no water is drawn, so its fill runs out to the water's floor as a grass slope, not a mesa with rock
  walls at DV's shoreline. All slope limits are 8-direction (octagonal) cones, so a bank keeps its slope on the
  diagonals too.
- Trestles (wood bridges): the ground under each bent's rays and each end node is raised to what the trestle needs
  (trestle_targets), unless an end would need a spire; over DV's water only under each bent, as pier footings.
- Water, only while water.py's river strips are written (DVRR_WATER harbor or all, whole map): the floor under them
  is lowered (dv_ground), and their Water ground class painted where the ground is under their surface. While none
  is drawn (the default) the dry beds rise to their shores at SHORE_GRADE (dv_ground), not as a 2:1 step.
- Props (whole map: tools/dvpack/scenery.py's buildings at DV's stations): each foundation is flattened to the prop's
  height and blended out over its mask's falloff; a track's core is never moved.
- Portals (portal_cover): the ground over the rock shell of each portal prefab the game stands at a tunnel
  segment's end, a run's end or a joint inside a tunnel, raised over the shell's top, the bore's mouth left open;
  at a run's end over the shell's front beside the frame too, the cut walls raised to meet the face.
Railroader's own roadbed then shapes 0.217 m under the rail at load.

Tiles: every 500 m tile within MARGIN m of selected track (gaps in a row or column filled), 513 x 513 R16 heights over the tile's floor..ceiling, and
a 256 x 256 biome raster (land_cover): DV's ground layers (tools/terrain/dvterrain.py's Splat) as Railroader's classes
(LAYER_CLASS), the dry beds as DIRT, no trees or bushes near a track, the yards' worn ground GRAVEL, BUILT round each
prop, Water under the strips; format 1, as the game writes them.
"""
import contextlib, math, os, pickle, sys, tempfile, time

import numpy as np

import common
from common import TILE, RES, MASK

import dvterrain  # noqa: E402  tools/terrain/dvterrain.py
import scenery  # noqa: E402  tools/dvpack/scenery.py
from rockshell import ROCK_A, ROCK_B, ROCK_Z, ROCK_X  # noqa: E402  tools/track/rockshell.py
import rockshell  # noqa: E402

STEP = 0.5
CORE_LINE, CORE_YARD = 3.0, 2.0
BLEND = 7.0
EXTEND = 1.5        # m a bed runs on past its segment's ends
ALONG = 0.3          # m: a vertex further than this along the track from its nearest bed point is past a run's end
PIT, PIT_R, RIM_R, TT_BLEND_R = 2.0, 14.6, 16.0, 22.0
MARGIN = 200.0       # m of ground kept round the track
SEA = 110.0          # m: DV's sea and river surface, one water plane over the whole map (level5 'water', y 110);
                     # the ground under it (the harbour's sea floor at 0.1 m, the river beds) is never seen in DV
SLOPE = 2.0          # m a metre: steepest ground we write, outside track cores (DV hides vertical terrain walls
                     # under quays, retaining walls, rock and portal meshes that Railroader doesn't have), but for
                     # STEEP: the outer reach of a cut or fill bank, and a trestle's pier footings over water
HALO = 192           # m of DV ground read round each tile for the slope limit (a cone of SLOPE reaches ~355 m of relief)
EDGE = 96            # vertices shaped round each tile round the track (94 m), so the banks meet DV's ground inside it
SLACK = 1.05         # the cone that raises a steep foot allows this much over SLOPE (DV's 1 m ground, resampled, may
                     # exceed SLOPE a hair; with no slack that leaves 5-12 cm seams in the mountains)
FILL_SLOPE, FILL_RISE = 0.5, 15.0   # a fill bank falls 0.5 m a metre for its first 15 m of height, then SLOPE
CUT_SLOPE, CUT_RISE = 0.5, 10.0     # a cut face rises 0.5 m a metre for its first 10 m (Rock starts at ~0.48), then SLOPE
STEEP, STEEP_FROM = 4.0, 40.0       # ... and from 40 m out STEEP m a metre, until it meets the SLOPE bank from the
                     # track: DV's ground is as steep as SLOPE in places, and a bank at SLOPE alongside it would never
                     # meet it, but run on to the window's edge and break the seams. This one meets by 55 m out (cut)
                     # and 62.5 m (fill), well inside EDGE.
END_ZONE = 40.0      # m: bed points this near a run's end where a tunnel carries on bank at SLOPE; where a bridge
                     # does, their cut faces rise at SLOPE and their fill banks are the gentle ones (computed apart
                     # from the other tracks', so no far track's gentle bank meets theirs under the bridge), unless
                     # they're more than END_LEVEL m over or under the bridge's end
END_LEVEL = 3.0      # m: a bed point in a bridge end's zone more than this over or under the end (a track that
                     # crosses there) banks at SLOPE, as at a tunnel's end
FAN_LOW = 25.0       # m: a bridge end's fill whose band top is this near SEA or nearer falls at FILL_SLOPE all the way to
                     # the floor (2 x 25 m out at most), not capped by DV's water while no water is drawn
FAN_BAND = 2.0       # m of core height whose fill banks near a bridge's end are worked out together (bank_limit)
# Trestles (wood bridges: flags & 6 == 2). Each bent casts two rays 2 m each side of the centre line from
# 1 m over its cap (rail - 0.771) down at most 50 m, and a bent with no hit is a 10 m stub; the whole trestle waits
# until a ray from 10 m over each end's control point (rail - 0.365) hits within 50 m.
TRESTLE_RAY = 2.0    # m each side of the centre line
TRESTLE_DEPTH = 49.5  # m under the rail the ground is raised to under the rays (they reach 49.77)
TRESTLE_END = 40.0   # m under the rail the ground is raised to at each end node (that ray reaches 40.365)
TRESTLE_END_R = 1.0  # m round each end node
BENT_CAP, BENT_CLEAR = 0.771, 0.25   # m: a bent's cap under the rail; the gentle fill near a bridge's end stays this
                     # far under the caps along the ray lines (a bent on it stands, its cap clear of the ground)
TRESTLE_SPIRE = 6.0  # m: a trestle whose end node would need more raise than this is left as it is (a spire)
# The sea and river floor under water.py's river strips, shaped only while those are written (water.py's own
# switch, DVRR_WATER=harbor or all; off, the default, writes none)
SHORE_SLOPE = 0.25   # m a metre: a covered floor falls this fast from the shore
FLOOR_MIN, FLOOR_TOP = 102.0, 109.5   # m: a covered floor's deepest, and highest
INSET = 2.0          # m: covered water this near a strip's edge over open water is the bank, LIP over the surface,
LIP = 0.3            # so the strip's edge is in the ground (no trench past it, no ground level with it); covered land
                     # under LIP over the surface is raised to it
WATER = 10           # ground class painted under the strips where the ground is under their surface
STEP_LIMIT = 5.0     # m between neighbouring vertices: the most the offline check allows
# The sea and river beds while no water is drawn (no strip covers them): flat at SEA, they rise to their shore at
# SHORE_GRADE m a metre, from the land beside them up to SHORE_TOP m over SEA, so a quay or a bank meets the dry bed
# as a gentle shore, not a 2:1 step (the dry Harbor's 3 m ledge, marker 1 of window 6)
SHORE_GRADE = 0.15
SHORE_TOP = 3.5
# Land cover: the tile's biome raster (RBIO), Railroader's classes (BiomePalette): what each draws, as tried in the game
# (Cajon's ground-cover notes): GRASS lush meadow; SHRUB meadow with bushes and the odd small tree; TREES pine and
# beech wood; CROPS fields; DIRT dark brown soil, no plants; GRAVEL bare brown earth with a few tufts; BUILT pale
# mottled tan and grey-brown earth, no plants. Ground steeper than ~0.75 draws the game's Rock whatever the class.
DIRT, GRAVEL, GRASS, SHRUB, TREES, CROPS, BUILT = 22, 23, 30, 40, 50, 70, 80
# DV's 16 ground layers (dvterrain.Splat, names as build read them) and the class each stands for. DV's own plants
# (its Vegetation Studio package 'DV w3', sharedassets) grow by these layers: beech, poplar and fir on the three
# ForestFloor layers; beech, poplar and willow scattered on MS_Grass01d #6 and willow on GrassTall (bushes and trees
# at a wood's edge: SHRUB); meadow grass and flowers on MS_Grass01d #4 and GrassDry; the yard grass on MS_Grass01d #7,
# which every tree excludes (flat: yards, stations, towns); crops and willows on Field; rocks on the two Rock layers;
# reeds on Mud, which is DV's sea and river bed. Earth is the bare brown of DV's steeper slopes.
LAYER_NAMES = ("T_Earth_3d", "T_Rock_1d", "T_Rock_1d", "T_Gravel_1d", "MS_Grass01d", "T_GrassDry_1d", "MS_Grass01d",
               "MS_Grass01d", "T_GrassTall_1d", "T_ForestFloor_5d", "T_ForestFloor_1d", "T_ForestFloor_3d",
               "T_Field_1d", "T_Mud_1d", "T_Liquid_1d", "T_Ash_1d")
LAYER_CLASS = (GRAVEL, BUILT, BUILT, GRAVEL, GRASS, GRASS, SHRUB, GRASS, SHRUB, TREES, TREES, TREES, CROPS, GRASS,
               GRASS, GRASS)
# where build reads other names (a DV update), each layer by its name: first match wins
LAYER_WORDS = (("ForestFloor", TREES), ("GrassTall", SHRUB), ("Grass", GRASS), ("Field", CROPS), ("Rock", BUILT),
               ("Earth", GRAVEL), ("Gravel", GRAVEL))
COVER_NOISE = 0.35   # the classes' scores (layer weights 0..1) each take value noise of this amplitude, on a
COVER_CELL = 9.0     # lattice this many m apart, so a border between two layers frays rather than runs straight
# DV's meadow layer (MS_Grass01d #4) also grows DV's Fir_03_Medium, which has no texture include rule (it excludes
# only Earth, Rock, Gravel, GrassDry, the yard grass, two ForestFloors and Field): woods of fir in patches over the
# meadows. Its density and noise rules aren't read, so the patches are ours: where the meadow layer holds at least
# MEADOW_MIN, two octaves of value noise (WOOD_CELLS m) over WOOD_TREES make TREES, over WOOD_SHRUB SHRUB.
MEADOW_LAYERS = (4,)
MEADOW_MIN = 0.5
WOOD_CELLS = (80.0, 27.0)
WOOD_TREES, WOOD_SHRUB = 0.12, 0.06
# DV's own flat pads (piers, yards, towns: DV's ground within FLAT_RANGE m over FLAT_WINDOW m) grow none of DV's trees
# (its vegetation masks), whatever their layer says: no TREES or SHRUB there
FLAT_RANGE, FLAT_WINDOW = 0.3, 24
BED, SHORE_BED = DIRT, GRAVEL   # DV's sea and river beds (under SEA in DV), dry: the bed, and where it rises to the shore
TREE_CLEAR = 15.0    # m from any track's centre line (not in a tunnel) inside which no TREES (SHRUB from SHRUB_CLEAR)
SHRUB_CLEAR = 9.0    # m: inside this, neither TREES nor SHRUB (GRASS): every sign stands within 4 m of a track
YARD_BAND = 5.0      # m from a yard track's centre line painted GRAVEL: the worn ground of a yard, between its tracks
PAD_EDGE, PAD_CLEAR = 2.0, 10.0   # m round a prop's foundation painted BUILT; inside PAD_CLEAR, no TREES or SHRUB
CLEAR_PAD = 16       # biome cells read round a tile for the clearance distances (31 m)
H = TILE / (RES - 1)  # m between vertices
# Portal covers. Railroader stands one portal prefab at each end of every tunnel segment, at a run's end and at
# each joint inside a tunnel alike, posed as tools/track/rockshell.py's pose: its origin on the railhead at the end
# node, turned LookRotation(tangent, up) so it pitches with the grade; at end b turned again by Euler(0, 180, 0), so it
# faces back into the segment with the pitch the track has leaving it. Its rock shell (rockshell.py's ROCK_*), pale
# against the terrain, reaches 31.5 m in and 23.5 m each side, up to 15.5 m over the rail. The ground is raised over
# it so only its face shows: from COVER_FROM m in at a run's end, from the node at a joint, to the shell's top plus
# COVER_OVER.
COVER_FROM = 3.0     # m in from a run's end where the cover starts (a joint's starts at the node)
COVER_OVER = 0.4     # m the cover stands over the shell's top
COVER_SLOPE, COVER_EASE = 1.0, 6.0   # m a metre: the cover's edges fall this fast to the ground for their first 6 m
                     # out (gentler than SLOPE: grass, not Rock), then at SLOPE, and from STEEP_FROM m out at STEEP
                     # (down a hillside as steep as SLOPE, a cover's edge at SLOPE never meets it)
# The bore stays open: the game holes the ground 1..4 m in and 3.75 m each side of the centre line where it lies
# between the rail - 1 and the rail + 6 (the higher of the rail at the end and 20 m in). Within MOUTH_HALF m of the
# centre line for the first MOUTH_IN m the cover keeps to MOUTH_TOP m over the rail, rising from there at STEEP.
MOUTH_HALF, MOUTH_IN, MOUTH_TOP = 5.2, 4.0, 5.85
APPROACH = 24.0      # m in front of a run's end, and each side of its centre line, where no cover reaches but the
                     # flanks (FLANK). The cover rises from a bed vertex (never raised) no faster than SLOPE; from the
                     # approach, and from a bed vertex under a shell, no faster than STEEP: that face stays under the
                     # shell's own, and the shell's brow and sides over a falling approach are covered
# The flanks: the shell stands out of the face beside the frame (rockshell.py's ROCK_FRONT: up to 0.8 m in front of
# it, and from 3.1 m in at its outer edge), and the cut walls there are the approach's. So at a run's end the cover
# also stands over the shell's front, FRONT_PAD m out from it, at the shell's top at the face plus COVER_OVER, past
# FLANK m from the centre line (the frame is 3.95 m each side); and in front of the face, from FLANK out and for
# FLANK_REACH m, the ground (the bed's blend too, never its core) may be raised as the cover's edges fall, so the
# cut walls meet the face. Inside FLANK the approach is never raised, and the cover rises from it at STEEP.
FLANK, FRONT_PAD, FLANK_REACH = 4.2, 1.5, 12.0


def depths(G, N, segs, ground):
    """DV ballast depth under each segment: {segment id: 0.25 or 0.68}, and how each was chosen."""
    yard_nodes = {s[e] for s in (G[k] for k in segs) if s.get("flags", 0) & common.FLAG_YARD for e in "ab"}
    out, how = {}, {"measured": 0, "class": 0}
    for sid in segs:
        s = G[sid]
        P = common.curve(N, s)
        p = common.geom.bez(P, np.linspace(0.05, 0.95, 11))
        r = p[:, 1] - ground(p[:, 0], p[:, 2])
        r = r[np.abs(r) < 1.5]
        if len(r) >= 4:
            m = float(np.median(r))
            out[sid] = common.DEPTH_YARD if m < (common.DEPTH_YARD + common.DEPTH_LINE) / 2 else common.DEPTH_LINE
            how["measured"] += 1
        else:
            yard = s.get("flags", 0) & common.FLAG_YARD or (s["a"] in yard_nodes and s["b"] in yard_nodes)
            out[sid] = common.DEPTH_YARD if yard else common.DEPTH_LINE
            how["class"] += 1
    return out, how


def bed_points(S, N, segs, depth, ground):
    """Dense bed points (DV coordinates) of every non-structure segment: x, z, target, tangent x, z, core.
    The depth at each point is DV's own rail-to-ground there, held to 0.25..0.68 m, where that ground is the bed
    (-0.2..1.2 m under the rail); elsewhere the segment's depth. Each run carries EXTEND m on past its ends, level,
    so the ground vertices round a bridge abutment or a portal take the bed too."""
    cols = [[] for _ in range(6)]
    for sid in segs:
        s = S[sid]
        if common.structure(s):
            continue
        p, v, _, _ = common.sample(common.curve(N, s), STEP)
        k = np.arange(1, int(EXTEND / STEP) + 1)[:, None] * STEP
        p = np.concatenate([p[0] - k[::-1] * v[0], p, p[-1] + k * v[-1]])
        v = np.concatenate([np.repeat(v[:1], len(k), 0), v, np.repeat(v[-1:], len(k), 0)])
        p[:len(k), 1] = p[len(k), 1]
        p[-len(k):, 1] = p[-len(k) - 1, 1]
        t2 = np.maximum(np.hypot(v[:, 0], v[:, 2]), 1e-9)
        r = p[:, 1] - ground(p[:, 0], p[:, 2])
        dep = np.where((r > -0.2) & (r < 1.2), np.clip(r, common.DEPTH_YARD, common.DEPTH_LINE), depth[sid])
        cols[0].append(p[:, 0]); cols[1].append(p[:, 2]); cols[2].append(p[:, 1] - dep)
        cols[3].append(v[:, 0] / t2); cols[4].append(v[:, 2] / t2)
        cols[5].append(np.full(len(p), CORE_YARD if depth[sid] == common.DEPTH_YARD else CORE_LINE))
    return [np.concatenate(c) for c in cols]


def run_ends(bed, struct, zone=END_ZONE, level=None):
    """A flag per bed point: within `zone` m of a run's end (no bed point 1-2 m on along its tangent, either way)
    where a structure (a bridge, a tunnel: `struct`, DV x, z points 1 m apart along their centre lines) carries the
    track on; a buffer stop's end is no run end here. With `level`, a code instead: 1 where every such end in reach
    is within `level` m of the point's own height (the approach, a junction's legs, a track alongside), 2 where one
    isn't (a track over or under), 0 out of reach."""
    bx, bz, bt, btx, btz, bc = bed[:6]
    key = lambda x, z: np.floor(x).astype(np.int64) * 40000 + np.floor(z).astype(np.int64)
    occ = np.unique(key(bx, bz))

    def has(x, z):
        k = key(x, z)
        i = np.clip(np.searchsorted(occ, k), 0, len(occ) - 1)
        return occ[i] == k
    end = np.zeros(len(bx), bool)
    for sgn in (1.0, -1.0):
        on = np.zeros(len(bx), bool)
        for d in (1.0, 1.5, 2.0):
            on |= has(bx + sgn * d * btx, bz + sgn * d * btz)
        end |= ~on
    sx, sz = struct
    flag = np.zeros(len(bx), bool)
    other = np.zeros(len(bx), bool)
    code = lambda: flag if level is None else np.where(other, 2, np.where(flag, 1, 0)).astype(np.uint8)
    if not len(sx):
        return code()
    o = np.arange(-3, 4)
    cells = (np.floor(sx).astype(np.int64)[:, None, None] + o[None, :, None]) * 40000 \
        + (np.floor(sz).astype(np.int64)[:, None, None] + o[None, None, :])
    socc = np.unique(cells.ravel())
    k = key(bx, bz)
    i = np.clip(np.searchsorted(socc, k), 0, len(socc) - 1)
    end &= socc[i] == k
    if zone <= 0 or not end.any():
        return code()
    ex, ez, et = bx[end], bz[end], bt[end]
    B = 64.0
    bk = np.floor(bx / B).astype(np.int64) * 1000 + np.floor(bz / B).astype(np.int64)
    order = np.argsort(bk, kind="stable")
    sk = bk[order]
    for x, z, y in zip(ex, ez, et):
        cx, cz = int(math.floor(x / B)), int(math.floor(z / B))
        for ix in (cx - 1, cx, cx + 1):
            lo = np.searchsorted(sk, ix * 1000 + cz - 1)
            hi = np.searchsorted(sk, ix * 1000 + cz + 1, side="right")
            idx = order[lo:hi]
            idx = idx[(bx[idx] - x) ** 2 + (bz[idx] - z) ** 2 <= zone * zone]
            flag[idx] = True
            if level is not None:
                other[idx[np.abs(bt[idx] - y) > level]] = True
    return code()


def bent_stations(L, head, tail):
    """Where the game stands a trestle's bents along a trestle of length L, m from its start:
    spacing (L - 2) / n, n = RoundToInt((L - 2) / 3.6576) made even;
    one in the middle and one each spacing out while more than a spacing is left; at an end with no neighbour or a
    bridge one (head, tail: True) two more, 0.675 and 0.225 m in."""
    SP = 3.6576076
    q = (L - 2.0) / SP
    n = int(round(q)) if abs(q % 1.0 - 0.5) < 1e-9 else int(math.floor(q + 0.5))   # Mathf.RoundToInt: to even on .5
    sp = SP if n <= 1 else (L - 2.0) / (n + n % 2)
    st = [L / 2]
    for sign, bent in ((-1, head), (1, tail)):
        rem, pos = L / 2, L / 2
        while rem > sp:
            rem -= sp
            pos += sign * sp
            if rem > sp:
                st.append(pos)
            if bent and rem < sp:
                end = 0.0 if sign < 0 else L
                for k in (0.67499995, 0.225):
                    if rem > k:
                        st.append(end - sign * k)
    return sorted(st)


def trestle_targets(S, N, segs, ground):
    """Where the ground must reach under the wood trestles (flags & 6 == 2, read from the graph): DV x, z, the height
    there, and whether it's over DV's water. TRESTLE_DEPTH under the rail under the two ray lines TRESTLE_RAY m each
    side of the centre line, every 0.5 m (under every bent whatever its spacing) on land; over water only round each
    bent's own two ray points (bent_stations, 0.6 m along the track and 0.25 m across, either way), so the ground
    stands up there as a pier footing under each bent, not as a dam across the river; and TRESTLE_END under the
    rail within TRESTLE_END_R m of each end node. A trestle whose end node would need more than TRESTLE_SPIRE m of
    raise (against DV's ground, at the water where that's under it) is left as it is. Returns (x, z, target, wet,
    ray: under a ray line, not round an end node) and a report."""
    xs, zs, ts, ray = [], [], [], []
    rep = {"segments": 0, "used": 0, "leftSpire": [], "needRaise": 0}
    ring = np.radians(np.arange(0, 360, 30))
    rr = np.arange(0.0, TRESTLE_END_R + 1e-9, 0.25)
    touch = {}
    for sid in segs:
        for e in "ab":
            touch.setdefault(S[sid][e], []).append(sid)
    gnd = lambda x, z: np.asarray(ground(np.asarray(x, float), np.asarray(z, float)), dtype=np.float64)
    for sid in segs:
        s = S[sid]
        if s.get("flags", 0) & 6 != 2:
            continue
        rep["segments"] += 1
        need = []
        for e in "ab":
            x, y, z = N[s[e]]["position"]
            need.append(y - TRESTLE_END - max(float(gnd([x], [z])[0]), SEA))
        if max(need) > TRESTLE_SPIRE:
            rep["leftSpire"].append([sid, round(max(need), 1)])
            continue
        rep["used"] += 1
        P = common.curve(N, s)
        p, v, _, _ = common.sample(P, STEP)
        hz = np.maximum(np.hypot(v[:, 0], v[:, 2]), 1e-9)
        rx, rz = v[:, 2] / hz, -v[:, 0] / hz
        for k in (1.0, -1.0):
            lx, lz = p[:, 0] + k * TRESTLE_RAY * rx, p[:, 2] + k * TRESTLE_RAY * rz
            dry = gnd(lx, lz) >= SEA
            xs.append(lx[dry]); zs.append(lz[dry]); ts.append(p[dry, 1] - TRESTLE_DEPTH); ray.append(np.ones(dry.sum(), bool))
        # over water: each bent's own ray points
        tab = common.geom.arc_table(P)
        L = float(tab[1][-1])
        end = lambda node: all(S[o].get("flags", 0) & common.FLAG_BRIDGE for o in touch[node] if o != sid)
        st = np.array(bent_stations(L, end(s["a"]), end(s["b"])))
        da = np.arange(-0.6, 0.6 + 1e-9, 0.2)
        dl = np.arange(-0.25, 0.25 + 1e-9, 0.125)
        d = np.clip((st[:, None] + da[None, :]).ravel(), 0.0, L)
        q = common.geom.bez(P, common.geom.t_at(P, d, tab))
        f = common.geom.bez_d(P, common.geom.t_at(P, d, tab))
        fz = np.maximum(np.hypot(f[:, 0], f[:, 2]), 1e-9)
        qx, qz = f[:, 2] / fz, -f[:, 0] / fz
        for k in (1.0, -1.0):
            off = (k * TRESTLE_RAY + dl)[None, :]
            bx_ = (q[:, 0][:, None] + off * qx[:, None]).ravel()
            bz_ = (q[:, 2][:, None] + off * qz[:, None]).ravel()
            by_ = np.repeat(q[:, 1], len(dl))
            wet = gnd(bx_, bz_) < SEA
            xs.append(bx_[wet]); zs.append(bz_[wet]); ts.append(by_[wet] - TRESTLE_DEPTH); ray.append(np.ones(wet.sum(), bool))
        for e in "ab":
            x, y, z = N[s[e]]["position"]
            ex = (x + np.cos(ring)[:, None] * rr[None]).ravel()
            ez = (z + np.sin(ring)[:, None] * rr[None]).ravel()
            xs.append(ex); zs.append(ez); ts.append(np.full(len(ex), y - TRESTLE_END)); ray.append(np.zeros(len(ex), bool))
    if not xs:
        return (np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0, bool), np.zeros(0, bool)), rep
    x, z, t = np.concatenate(xs), np.concatenate(zs), np.concatenate(ts)
    g = gnd(x, z)
    rep["needRaise"] = int((t > np.maximum(g, SEA)).sum())
    return (x, z, t, g < SEA, np.concatenate(ray)), rep


def tt_rims(tts, ground):
    """The turntables with each one's rim: RIM_R, or 1 m past DV's own pit where that's wider (the museum's: DV's
    ground stays at its pit floor, 3.3 m under the rail, out to its pit edge at 37.35 m, so its rim is 38.35 m).
    DV's pit edge: the first radius where the median of DV's ground round the circle (every 2 degrees) is less than
    1 m under the rail, from PIT_R - 2 out to 60 m; none by then, RIM_R, with a warning."""
    ang = np.radians(np.arange(0, 360, 2))
    rs = np.arange(PIT_R - 2.0, 60.0, 0.25)
    out = []
    for t in tts:
        cx, cy, cz = t["position"]
        X = (cx + np.cos(ang)[:, None] * rs[None]).ravel()
        Z = (cz + np.sin(ang)[:, None] * rs[None]).ravel()
        med = np.median(np.asarray(ground(X, Z)).reshape(len(ang), len(rs)) - cy, axis=0)
        k = np.where(med > -1.0)[0]
        if not len(k):
            print("  warning: the turntable at (%.1f, %.1f): DV's ground stays over 1 m under the rail out to %.0f m; "
                  "its rim left at %.1f m" % (cx, cz, rs[-1] + 0.25, RIM_R), flush=True)
            out.append(dict(t, rim=RIM_R, dvPitEdge=None))
            continue
        edge = float(rs[k[0]])
        out.append(dict(t, rim=max(RIM_R, edge + 1.0), dvPitEdge=edge))
    return out


def portal_ends(S, N, segs):
    """Where the game stands its portal prefabs: a row for each end of every tunnel segment (flags read from the
    graph), DV coordinates: x, y, z (the railhead at the end node), the prefab's axis into the hill flattened (x, z,
    a unit vector), the sine and cosine of its pitch, and 1 at a run's end (a real portal; 0 at a joint: a node with
    two segments, both tunnels). The pose is rockshell.pose's: at end b the axis is the tangent there turned 180
    degrees about the vertical, back into the segment, pitched as the track leaves it."""
    at = {}
    for sid in segs:
        for e in "ab":
            at.setdefault(S[sid][e], []).append(sid)
    rows = []
    for sid in segs:
        s = S[sid]
        if not s.get("flags", 0) & common.FLAG_TUNNEL:
            continue
        P = common.curve(N, s)
        for e, t in (("a", 0.0), ("b", 1.0)):
            p = np.asarray(common.geom.bez(P, t), dtype=np.float64).ravel()
            nx, nz, sp, cp = rockshell.pose(common.geom.bez_d(P, t), e)
            nb = at[s[e]]
            joint = len(nb) == 2 and all(S[o].get("flags", 0) & common.FLAG_TUNNEL for o in nb)
            rows.append((p[0], p[1], p[2], nx, nz, sp, cp, 0.0 if joint else 1.0))
    return np.array(rows, dtype=np.float64).reshape(-1, 8)


def portal_cover(hc, fixed, dx, dz, portals, core=None):
    """The ground (hc, the window's heights) raised over the portals' rock shells. For each
    portal near the window: the shell's top plus COVER_OVER at every vertex over it (from COVER_FROM m in at a run's
    end, from the node at a joint; at a run's end also over its front, past FLANK across), solved along the
    prefab's pitched axis; past the shell that falls at COVER_SLOPE for COVER_EASE m, then SLOPE, and STEEP from
    STEEP_FROM m out. It rises no faster than SLOPE from a bed vertex (fixed: the bed and its blend; core: the bed
    itself, fixed when not given); no faster than STEEP from a bed vertex under a shell, from the ground in front of
    a run's end inside FLANK (its approach: APPROACH m in front), and from MOUTH_TOP over the rail in the bore's
    mouth (MOUTH_HALF each side, the first MOUTH_IN m in). The ground is only ever raised; a core never, a bed's
    blend or an approach only on a run end's flanks (FLANK out, FLANK_REACH m in front of the face, and under the
    shell). Returns the new heights, or None when no portal reaches the window."""
    if core is None:
        core = fixed
    xa, za = float(dx.min()), float(dz.min())
    xb, zb = float(dx.max()), float(dz.max())
    reach = math.hypot(max(ROCK_Z, APPROACH), max(ROCK_X, APPROACH)) + 2.0   # the farthest a portal's zones go
    near = np.where((portals[:, 0] >= xa - reach) & (portals[:, 0] <= xb + reach)
                    & (portals[:, 2] >= za - reach) & (portals[:, 2] <= zb + reach))[0]
    if not len(near):
        return None
    az, aa = np.array([p[0] for p in ROCK_A], float), np.array([p[1] for p in ROCK_A], float)
    bx_, bb = np.array([p[0] for p in ROCK_B], float), np.array([p[1] for p in ROCK_B], float)
    T = np.full(hc.shape, -np.inf)        # the cover's top
    under = np.zeros(hc.shape, bool)      # under a shell: a bed vertex there is a STEEP source
    flank = np.zeros(hc.shape, bool)      # a run end's flanks: a bed's blend here may be raised
    hard = np.zeros(hc.shape, bool)       # the approaches inside FLANK: never raised, STEEP sources
    cap = np.full(hc.shape, np.inf)       # the mouths' ceilings
    for k in near:
        px, py, pz, nx, nz, sp, cp, real = portals[k]
        rx, rz = dx - px, dz - pz
        al = rx * nx + rz * nz
        la = np.abs(rx * nz - rz * nx)
        box = (al >= -APPROACH) & (al <= ROCK_Z) & (la <= max(ROCK_X, APPROACH))
        if not box.any():
            continue
        under |= box & (al > 0.0) & (al <= ROCK_Z) & (la <= ROCK_X)
        if real:
            front = box & (al <= 0.0) & (la <= APPROACH)
            fl = (la >= FLANK) & (la <= ROCK_X)
            hard |= front & ~(fl & (al >= -FLANK_REACH))
            flank |= box & fl & (al >= -FLANK_REACH)
            mouth = box & (al > 0.0) & (al <= MOUTH_IN) & (la <= MOUTH_HALF)
            cap[mouth] = np.minimum(cap[mouth], py + MOUTH_TOP)
        i = np.where(box & (la <= ROCK_X))
        a, b = al[i], np.interp(la[i], bx_, bb)
        z = a / cp
        for _ in range(3):              # a point of the top at height h, z in, stands h * sin back from z * cos
            top = np.interp(z, az, aa) * b
            z = (a + top * sp) / cp
        top = np.interp(z, az, aa) * b
        on = (z >= (COVER_FROM if real else 0.0)) & (z <= ROCK_Z)
        if real:                        # the front, at the top the face plane has (z under 0: ROCK_A's first)
            on |= (z >= rockshell.front(la[i]) - FRONT_PAD) & (z <= ROCK_Z) & (la[i] >= FLANK)
        y = py + z * sp + top * cp + COVER_OVER
        T[i] = np.where(on, np.maximum(T[i], y), T[i])
    if not np.isfinite(T).any():
        return None
    free = flank & ~core & ~hard          # raised as the cover asks, if a bed's blend
    keep = (fixed & ~free) | core         # never raised
    steep = (under & keep) | hard
    src = np.where(steep, -hc, np.where(np.isfinite(cap), -np.maximum(hc, cap), -np.inf))
    out = cone_dilate8(np.stack([T, T, T, np.where(keep & ~steep, -hc, -np.inf), src]),
                       [COVER_SLOPE * H, SLOPE * H, STEEP * H, SLOPE * H, STEEP * H])
    ease = (SLOPE - COVER_SLOPE) * COVER_EASE
    edge = np.minimum(np.minimum(out[0], out[1] + ease), out[2] + ease + (STEEP - SLOPE) * STEEP_FROM)
    cover = np.minimum(edge, np.minimum(-out[3], -out[4]))
    return np.where(keep | hard, hc, np.maximum(hc, cover))


def tiles_needed(S, N, segs, margin=MARGIN):
    """Tile (x, y) indices in game coordinates within margin of any selected track."""
    need = set()
    for sid in segs:
        p, _, _, _ = common.sample(common.curve(N, S[sid]), 10.0)
        for x, _, z in p:
            gx, gz = x + common.OFFSET[0], z + common.OFFSET[2]
            for tx in range(int(math.floor((gx - margin) / TILE)), int(math.floor((gx + margin) / TILE)) + 1):
                for ty in range(int(math.floor((gz - margin) / TILE)), int(math.floor((gz + margin) / TILE)) + 1):
                    need.add((tx, ty))
    # no holes: a tile with needed tiles both sides of it in its row or its column is needed too
    rows, cols = {}, {}
    for x, y in need:
        rows.setdefault(y, []).append(x)
        cols.setdefault(x, []).append(y)
    for y, xs in rows.items():
        need |= {(x, y) for x in range(min(xs), max(xs) + 1)}
    for x, ys in cols.items():
        need |= {(x, y) for y in range(min(ys), max(ys) + 1)}
    return sorted(need)


def _rows(A, step):
    """max over the cells m of each row of A (..., rows, columns) of A[m] - step * (cells from m): a forward and a
    backward running maximum; step one a layer (..., 1, 1)."""
    j = np.arange(A.shape[-1], dtype=np.float64) * step
    f = np.maximum.accumulate(A + j, axis=-1)
    f -= j
    b = np.maximum.accumulate((A - j)[..., ::-1], axis=-1)[..., ::-1]
    b += j
    return np.maximum(f, b, out=f)


def _sweeps(A, a, d):
    """The vertical and both diagonal lines of cone_dilate8 in two row sweeps (a dilation by each line is a forward
    and a backward one, and dilations commute): down the rows each cell takes the most of itself and its three
    neighbours in the row before, less a straight down and d on the diagonals; then the same back up. A is
    (layers, rows, columns), a and d one a layer (layers, 1): the layers share each row's few numpy calls."""
    F = np.array(A, dtype=np.float64)
    n = F.shape[1]
    t = np.empty((F.shape[0], F.shape[2]))
    for rows in (range(1, n), range(n - 2, -1, -1)):
        k = -1 if rows.step > 0 else 1
        for r in rows:
            p, q = F[:, r + k], F[:, r]
            np.subtract(p, a, out=t)
            np.maximum(q, t, out=q)
            np.subtract(p[:, :-1], d, out=t[:, 1:])
            np.maximum(q[:, 1:], t[:, 1:], out=q[:, 1:])
            np.subtract(p[:, 1:], d, out=t[:, :-1])
            np.maximum(q[:, :-1], t[:, :-1], out=q[:, :-1])
    return F


def cone_dilate8(A, step):
    """max over every cell m of A[m] - step' * (cells from m), in a regular octagon's distance (the axes and both
    diagonals): A raised so it never falls faster than `step` a cell in any direction, and no slower than 0.924
    `step` (an L1 cone falls `step` along the axes but 1.41 `step` on the diagonals: flat pyramids round a yard).
    -inf cells add nothing. A may be a stack of layers (layers, rows, columns) with a step for each."""
    A = np.asarray(A, dtype=np.float64)
    one = A.ndim == 2
    if one:
        A, step = A[None], [step]
    a = np.array([s * math.cos(math.pi / 8) for s in step])[:, None]
    d = np.array([s * math.cos(math.pi / 8) * math.sqrt(2.0) for s in step])[:, None]
    out = _rows(_sweeps(A, a, d), a[:, :, None])
    return out[0] if one else out


def dv_ground(ground, dx, dz, cover=None):
    """DV's ground at DV (dx, dz) as we write it: the sea and river beds at the water (SEA), and no slope steeper
    than SLOPE (cone_dilate8 on DV's 1 m grid, HALO m round the points: low ground at the foot of a wall is raised,
    tops stay). With cover (water.py's strips, water_cover: cover(x0, z0, x1, z1) -> a bool array over DV's 1 m
    cells x0..x1, z0..z1, True where a strip covers), the floor under covered water is DV's own, held between 0.25 m
    a metre down from the shore (to FLOOR_MIN) and FLOOR_TOP; covered water within INSET m of a strip's edge, and
    covered land, stand at least LIP over SEA (the edge in the bank). Water no strip covers is a dry bed: SEA, rising
    to its shore from SHORE_TOP m over SEA at SHORE_GRADE (the land's own height where that's lower).
    Also returns DV's own ground at the points, from the same block (as Ground answers it)."""
    x0, z0 = int(math.floor(dx.min())) - HALO, int(math.floor(dz.min())) - HALO
    x1, z1 = int(math.ceil(dx.max())) + HALO, int(math.ceil(dz.max())) + HALO
    xi = np.clip(np.arange(x0, x1 + 1), 0, ground.T.shape[1] - 1)
    zi = np.clip(np.arange(z0, z1 + 1), 0, ground.T.shape[0] - 1)
    raw = np.asarray(ground.T[np.ix_(zi, xi)], dtype=np.float64) * dvterrain.TILE_SCALE
    A = np.maximum(raw, SEA)
    wet = raw < SEA
    cov = None
    if cover is not None:
        if wet.any():
            cov = np.asarray(cover(x0, z0, x1, z1), dtype=bool)
            if (cov & wet).any():
                edge = cone_dilate8(np.where(cov, -np.inf, 0.0), 1.0) > -INSET    # within INSET m of uncovered
                zone = cov & wet & ~edge
                shore = cone_dilate8(np.where(zone, -np.inf, SEA), SHORE_SLOPE)   # SEA less 0.25 x distance out
                floor = np.clip(raw, np.maximum(shore, FLOOR_MIN), FLOOR_TOP)
                A = np.where(zone, floor, np.where(cov & ~zone, np.maximum(A, SEA + LIP), A))
    dry = wet if cov is None else wet & ~cov
    if dry.any():   # a dry bed rises to its shore: the land beside it (capped at SEA + SHORE_TOP), less SHORE_GRADE a metre
        shore = cone_dilate8(np.where(dry, -np.inf, np.minimum(A, SEA + SHORE_TOP)), SHORE_GRADE)
        A = np.where(dry, np.maximum(A, shore), A)
    A = cone_dilate8(A, SLOPE)
    return dvterrain.bilinear(A, dx - x0, dz - z0), dvterrain.bilinear(raw, dx - x0, dz - z0)


def water_strips():
    """The river strips water.py writes into Map.json on a whole map (its objects(), by DVRR_WATER: none unless
    that's harbor or all), or None: none written."""
    if (os.environ.get("DVRR_WATER") or "off").strip().lower() in ("off", "0", ""):
        return None
    import water  # noqa: E402  tools/dvpack/water.py (gen.py imports it on a whole map too)
    return list(water.objects()) or None


def water_cover(objs):
    """dv_ground's cover from water.py's strips: coverage_mask on DV's 1 m cells (game metres, vertex-centred, rows
    z), with the objects gen.py writes. None without strips."""
    if not objs:
        return None
    import water  # noqa: E402  tools/dvpack/water.py

    def cover(x0, z0, x1, z1):
        nz, nx = z1 - z0 + 1, x1 - x0 + 1
        m = np.asarray(water.coverage_mask((x0 + common.OFFSET[0], z0 + common.OFFSET[2], x1 + common.OFFSET[0],
                                            z1 + common.OFFSET[2]), (nz, nx), objects=objs), dtype=bool)
        if m.shape != (nz, nx):
            raise SystemExit("water.coverage_mask answered %s for a %d x %d grid" % (m.shape, nz, nx))
        return m
    cover.game = lambda bounds, res: np.asarray(water.coverage_mask(bounds, res, objects=objs), dtype=bool)
    return cover


def water_biome(tx, ty, h, cover, b):
    """b (the tile's biome raster, MASK x MASK, row 0 south) with WATER where a strip covers a pixel's centre and the
    ground there is under SEA (the pixel's centre is vertex 2i + 1); the count painted."""
    c = TILE / MASK
    x0, z0 = tx * TILE + c / 2, ty * TILE + c / 2
    paint = cover.game((x0, z0, x0 + TILE - c, z0 + TILE - c), MASK) & (h[1::2, 1::2] < SEA)
    b[paint] = WATER
    return int(paint.sum())


def layer_classes(names):
    """Each of DV's ground layers' class: LAYER_CLASS where build read LAYER_NAMES (or no names), else by name."""
    if not names or tuple(names) == LAYER_NAMES:
        return LAYER_CLASS
    out = []
    for n in names:
        out.append(next((c for w, c in LAYER_WORDS if w in (n or "")), GRASS))
    return tuple(out)


def _hash01(ix, iz, salt):
    """A value in 0..1 for each integer lattice point, the same everywhere for the same point and salt."""
    h = (np.asarray(ix, np.int64) * 73856093 ^ np.asarray(iz, np.int64) * 19349663 ^ salt * 83492791) & 0xFFFFFFFF
    h = (h ^ (h >> 13)) * 1274126177 & 0xFFFFFFFF
    h = (h ^ (h >> 16)) & 0xFFFFFFFF
    return h.astype(np.float64) / 4294967295.0


def value_noise(gx, gz, salt, cell=COVER_CELL):
    """Smooth value noise in -0.5..0.5 at game (gx, gz) on a `cell` m lattice, seam-free (world coordinates)."""
    u, v = np.asarray(gx) / cell, np.asarray(gz) / cell
    iu, iv = np.floor(u), np.floor(v)
    fu, fv = u - iu, v - iv
    fu, fv = fu * fu * (3 - 2 * fu), fv * fv * (3 - 2 * fv)
    iu, iv = iu.astype(np.int64), iv.astype(np.int64)
    a, b = _hash01(iu, iv, salt), _hash01(iu + 1, iv, salt)
    c, d = _hash01(iu, iv + 1, salt), _hash01(iu + 1, iv + 1, salt)
    return (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv - 0.5


def clearance(tx, ty, pts):
    """Distances (m, octagonal) from each biome cell's centre of tile (tx, ty) to the nearest track point, and to the
    nearest yard track point; pts: game x, z of every non-tunnel track 1 m apart, and a yard flag. inf where none
    lies within CLEAR_PAD cells of the tile."""
    c = TILE / MASK
    n = MASK + 2 * CLEAR_PAD
    gx0, gz0 = tx * TILE - CLEAR_PAD * c, ty * TILE - CLEAR_PAD * c
    px, pz, yard = pts
    out = []
    for sel in (None, yard):
        m = (px >= gx0) & (px < gx0 + n * c) & (pz >= gz0) & (pz < gz0 + n * c)
        if sel is not None:
            m &= sel
        A = np.full((n, n), -np.inf)
        if m.any():
            A[((pz[m] - gz0) // c).astype(np.int64), ((px[m] - gx0) // c).astype(np.int64)] = 0.0
            d = -cone_dilate8(A, c)
        else:
            d = np.full((n, n), np.inf)
        out.append(d[CLEAR_PAD:CLEAR_PAD + MASK, CLEAR_PAD:CLEAR_PAD + MASK])
    return out


def dv_flat(ground, tx, ty):
    """For each biome cell of tile (tx, ty): whether DV's own ground lies within FLAT_RANGE m over the FLAT_WINDOW m
    square round its centre (read on DV's 1 m grid every 2 m), its ground under DV's water left out."""
    c = TILE / MASK
    half = FLAT_WINDOW // 2
    dx0, dz0 = common.to_dv(tx * TILE, ty * TILE)
    x0, z0 = int(math.floor(dx0)) - half - 2, int(math.floor(dz0)) - half - 2
    n = TILE + 2 * half + 6
    xi = np.clip(np.arange(x0, x0 + n, 2), 0, ground.T.shape[1] - 1)
    zi = np.clip(np.arange(z0, z0 + n, 2), 0, ground.T.shape[0] - 1)
    A = np.asarray(ground.T[np.ix_(zi, xi)], dtype=np.float64) * dvterrain.TILE_SCALE
    k = half // 2 * 2 + 1                       # window in 2 m samples (13)
    from numpy.lib.stride_tricks import sliding_window_view as win
    wet = A < SEA                               # DV's water: a pier's or a quay's drop to the sea bed doesn't count
    mx = win(np.where(wet, -np.inf, A), k, axis=1).max(-1); mn = win(np.where(wet, np.inf, A), k, axis=1).min(-1)
    mx = win(mx, k, axis=0).max(-1); mn = win(mn, k, axis=0).min(-1)
    rng = np.where(np.isfinite(mx), mx - mn, 0.0)   # [j, i]: the window from sample (j, i), centre (j + k // 2, ...)
    ctr = (np.arange(MASK) + 0.5) * c
    I = np.clip(np.rint((dx0 + ctr - x0) / 2.0).astype(np.int64) - k // 2, 0, rng.shape[1] - 1)
    J = np.clip(np.rint((dz0 + ctr - z0) / 2.0).astype(np.int64) - k // 2, 0, rng.shape[0] - 1)
    return rng[np.ix_(J, I)] < FLAT_RANGE


def land_cover(tx, ty, h, raw, splat, classes, pts, pads, cover, ground=None):
    """The tile's biome raster (MASK x MASK, row 0 south; a pixel's centre is vertex 2i + 1) and its class counts.
    From DV's ground layers at each pixel's centre: each class's score is the sum of its layers' weights plus value
    noise (COVER_NOISE), the highest wins. Then: DV's sea and river beds (DV's ground under SEA, no strip over it) are
    BED, SHORE_BED where they rise to the shore; no TREES within TREE_CLEAR m of a track (SHRUB from SHRUB_CLEAR),
    neither within SHRUB_CLEAR; GRAVEL within YARD_BAND m of a yard track; BUILT within PAD_EDGE m of a prop's
    foundation and no TREES or SHRUB within PAD_CLEAR; WATER under the strips (water_biome). With DV's layers as
    LAYER_NAMES, fir woods in patches over DV's meadow layer (MEADOW_LAYERS); with ground, no TREES or SHRUB on DV's
    own flat pads (dv_flat)."""
    c = TILE / MASK
    gx = tx * TILE + (np.arange(MASK) + 0.5) * c
    gz = ty * TILE + (np.arange(MASK) + 0.5) * c
    GX, GZ = np.meshgrid(gx, gz)
    DX, DZ = common.to_dv(GX, GZ)
    W = splat(DX, DZ)                                       # (MASK, MASK, 16)
    codes = sorted(set(classes))
    score = np.stack([W[..., [k for k, cl in enumerate(classes) if cl == code]].sum(-1) for code in codes])
    score += COVER_NOISE * np.stack([value_noise(GX, GZ, code) for code in codes])
    b = np.asarray(codes, np.uint8)[np.argmax(score, axis=0)]
    if classes == LAYER_CLASS:      # the fir woods over DV's meadows
        meadow = (b == GRASS) & (W[..., list(MEADOW_LAYERS)].sum(-1) >= MEADOW_MIN)
        wood = 0.65 * value_noise(GX, GZ, 501, WOOD_CELLS[0]) + 0.35 * value_noise(GX, GZ, 502, WOOD_CELLS[1])
        b[meadow & (wood > WOOD_SHRUB)] = SHRUB
        b[meadow & (wood > WOOD_TREES)] = TREES
    if ground is not None:
        b[((b == TREES) | (b == SHRUB)) & dv_flat(ground, tx, ty)] = GRASS
    hp, rp = h[1::2, 1::2], raw[1::2, 1::2]
    bed = rp < SEA
    if cover is not None:
        bed &= ~cover.game((gx[0], gz[0], gx[-1], gz[-1]), MASK)
    b[bed] = BED
    b[bed & (hp > SEA + 0.3)] = SHORE_BED
    d_any, d_yard = clearance(tx, ty, pts)
    b[(b == TREES) & (d_any < TREE_CLEAR)] = SHRUB
    b[((b == TREES) | (b == SHRUB)) & (d_any < SHRUB_CLEAR)] = GRASS
    b[d_yard < YARD_BAND] = GRAVEL
    for _, rects, _ in pads or ():
        x0, x1 = DX[0, 0] - PAD_CLEAR - 60, DX[0, -1] + PAD_CLEAR + 60
        z0, z1 = DZ[0, 0] - PAD_CLEAR - 60, DZ[-1, 0] + PAD_CLEAR + 60
        if not any(x0 <= r[0] <= x1 and z0 <= r[1] <= z1 for r in rects):
            continue
        d = np.min([scenery.rect_distance(DX, DZ, r) for r in rects], axis=0)
        b[((b == TREES) | (b == SHRUB)) & (d < PAD_CLEAR)] = GRASS
        b[d < PAD_EDGE] = BUILT
    water = water_biome(tx, ty, h, cover, b) if cover is not None else 0
    v, n = np.unique(b, return_counts=True)
    return b, {int(k): int(m) for k, m in zip(v, n)}, water


def clear_points(S, N, segs):
    """Every selected segment outside a tunnel, 1 m apart: game x, z and whether it's a yard track (land_cover)."""
    X, Z, Y = [], [], []
    for sid in sorted(segs):
        sg = S[sid]
        if sg.get("flags", 0) & common.FLAG_TUNNEL:
            continue
        p = common.sample(common.curve(N, sg), 1.0)[0]
        X.append(p[:, 0] + common.OFFSET[0]); Z.append(p[:, 2] + common.OFFSET[2])
        Y.append(np.full(len(p), bool(sg.get("flags", 0) & common.FLAG_YARD)))
    if not X:
        return np.zeros(0), np.zeros(0), np.zeros(0, bool)
    return np.concatenate(X), np.concatenate(Z), np.concatenate(Y)


def flatten_pads(hc, cm, dx, dz, pads):
    """hc with each prop's foundation (pads: scenery.pads) at its height, blended out by a cosine over its falloff;
    cores (cm) never move. None when no pad reaches the window."""
    x0, x1, z0, z1 = float(dx.min()), float(dx.max()), float(dz.min()), float(dz.max())
    out = None
    for y, rects, fall in pads:
        if not any(x0 - 80 <= r[0] <= x1 + 80 and z0 - 80 <= r[1] <= z1 + 80 for r in rects):
            continue
        d = np.min([scenery.rect_distance(dx, dz, r) for r in rects], axis=0).reshape(hc.shape)
        near = (d < fall) & ~cm
        if not near.any():
            continue
        w = 0.5 * (1 + np.cos(np.pi * np.clip(d / fall, 0, 1)))
        base = hc if out is None else out
        out = np.where(near, base + w * (y - base), base)
    return out


def shape_tile(tx, ty, ground, bed, tts, trestle=None, cover=None, portals=None, pads=None):
    """Heights (RES x RES, row 0 south, column 0 west) of one game tile, in metres; its shaped-vertex count; DV's own
    ground at the same vertices (for the step check); what the slope limit round the track moved; what the
    trestle raise did; and what the portal covers raised (RES x RES, or None with no portal near). pads: the props'
    foundations (scenery.pads), flattened after the trestles, before the portal covers.

    Shaped on the tile plus EDGE vertices round it (so neighbouring tiles agree at their seam): DV's ground through
    dv_ground, the bed and its blend, the turntable pits; then round the track the banks (bank_limit): no cut face or
    fill bank steeper than FILL_SLOPE / CUT_SLOPE for its first FILL_RISE / CUT_RISE m, nor than SLOPE past that,
    which also eases a portal's face and a bridge abutment's end. Then under a trestle (trestle: DV x, z and the
    height the ground must reach there), the ground is raised to a cone of SLOPE from those points. Last, over the
    portals (portals: portal_ends' rows), the rock shells are covered (portal_cover). Cores are never moved, and
    the covers never move a shaped vertex (the bed and its blend, the turntables)."""
    NG = RES + 2 * EDGE
    X0, Z0 = tx * TILE - EDGE * H, ty * TILE - EDGE * H
    xs = X0 + np.arange(NG) * H
    zs = Z0 + np.arange(NG) * H
    gx, gz = np.meshgrid(xs, zs)             # [row j (z), col i (x)]
    dx, dz = common.to_dv(gx, gz)
    base, raw = dv_ground(ground, dx.ravel(), dz.ravel(), cover)
    h = base.copy()
    bx, bz, bt, btx, btz, bc = bed[:6]
    be = bed[6] if len(bed) > 6 else np.zeros(len(bx), np.uint8)
    R = CORE_LINE + BLEND
    dx0, dz0 = common.to_dv(X0, Z0)
    sel = (bx >= dx0 - R) & (bx <= dx0 + NG * H + R) & (bz >= dz0 - R) & (bz <= dz0 + NG * H + R)
    best_d = np.full(NG * NG, np.inf)
    best_t = np.zeros(NG * NG)
    best_c = np.zeros(NG * NG)
    best_e = np.zeros(NG * NG, np.uint8)
    idx = np.where(sel)[0]
    # the vertices a bed point can take lie within ALONG of the line across the track through it: that line, sampled
    # every H / 3 out to R each side, each sample rounded to its vertex, finds every one (a vertex within 0.3 m of
    # the line is within 0.34 m of a sample, under H / 2 on each axis), and a few dozen candidates a point, not
    # the (2 R / H)^2 of the square round it
    ls = np.linspace(-R, R, int(math.ceil(2 * R / (H / 3))) + 1)
    for c0 in range(0, len(idx), 20000):
        ii = idx[c0:c0 + 20000]
        I = np.rint((bx[ii][:, None] - btz[ii][:, None] * ls[None, :] - dx0) / H).astype(np.int64)
        J = np.rint((bz[ii][:, None] + btx[ii][:, None] * ls[None, :] - dz0) / H).astype(np.int64)
        ok = (I >= 0) & (I < NG) & (J >= 0) & (J < NG)
        vx = dx0 + I * H - bx[ii][:, None]
        vz = dz0 + J * H - bz[ii][:, None]
        along = vx * btx[ii][:, None] + vz * btz[ii][:, None]
        lat = np.abs(-vx * btz[ii][:, None] + vz * btx[ii][:, None])
        ok &= (np.abs(along) <= ALONG) & (lat <= R)
        flat = (J * NG + I)[ok]
        d = lat[ok]
        t = np.broadcast_to(bt[ii][:, None], ok.shape)[ok]
        c = np.broadcast_to(bc[ii][:, None], ok.shape)[ok]
        e = np.broadcast_to(be[ii][:, None], ok.shape)[ok]
        if not len(flat):
            continue
        order = np.lexsort((d, flat))
        flat, d, t, c, e = flat[order], d[order], t[order], c[order], e[order]
        u, first = np.unique(flat, return_index=True)
        better = d[first] < best_d[u]
        u, first = u[better], first[better]
        best_d[u], best_t[u], best_c[u], best_e[u] = d[first], t[first], c[first], e[first]
    hit = np.isfinite(best_d)
    w = np.zeros(NG * NG)
    dd, cc = best_d[hit], best_c[hit]
    w[hit] = np.where(dd <= cc, 1.0, 0.5 * (1 + np.cos(np.pi * np.clip((dd - cc) / BLEND, 0, 1))))
    w[hit] = np.where(dd >= cc + BLEND, 0.0, w[hit])
    core = w >= 1.0
    soft = core & (best_e == 0)    # cores that may have gentle banks: not near a bridge's or a tunnel's end
    fan = core & (best_e == 1)     # near a bridge's end: gentle fill banks, SLOPE cut faces
    h = h + w * (best_t - h)
    shaped = w > 0
    # turntables: the pit, a ring at the yard bed out to the rim (past DV's own pit where that's wider), a blend
    for t in tts:
        cx, cy, cz = t["position"]
        rim = t.get("rim", RIM_R)
        blend_r = rim + (TT_BLEND_R - RIM_R)
        if not (dx0 - blend_r <= cx <= dx0 + NG * H + blend_r and dz0 - blend_r <= cz <= dz0 + NG * H + blend_r):
            continue
        r = np.hypot(dx.ravel() - cx, dz.ravel() - cz)
        near = r < blend_r
        if not near.any():
            continue
        tgt = np.where(r < PIT_R, cy - PIT, cy - common.DEPTH_YARD)
        wt = np.where(r <= rim, 1.0, 0.5 * (1 + np.cos(np.pi * np.clip((r - rim) / (blend_r - rim), 0, 1))))
        h = np.where(near, h + wt * (tgt - h), h)
        core |= r <= rim
        soft &= ~(r < PIT_R)       # the pit floor banks at SLOPE: a gentle cut from it would sink the ring's outside
        fan &= ~(r < PIT_R)
        shaped |= near
    moved = {"raised": 0.0, "lowered": 0.0}
    tr = {"cells": 0, "raisedMax": 0.0, "short": 0, "shortMax": 0.0, "wet": 0, "capped": 0}
    hc = h.reshape(NG, NG)
    cm = core.reshape(NG, NG)
    F = Gc = None
    deck = None     # the gentle fill near a bridge's end: BENT_CLEAR under the bents' caps along their ray lines
    if fan.any() and trestle is not None and len(trestle[0]):
        px, pz, pt, pr = trestle[0], trestle[1], trestle[2], trestle[4]
        u, v = (px[pr] - dx0) / H, (pz[pr] - dz0) / H
        i0, j0 = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
        deck = np.full(NG * NG, np.inf)
        for di in (0, 1):
            for dj in (0, 1):
                I, J = i0 + di, j0 + dj
                ok = (I >= 0) & (I < NG) & (J >= 0) & (J < NG)
                np.minimum.at(deck, (J * NG + I)[ok], pt[pr][ok] + TRESTLE_DEPTH - BENT_CAP - BENT_CLEAR)
        deck = deck.reshape(NG, NG)
    if core.any():
        new, F, Gc = bank_limit(hc, cm, soft.reshape(NG, NG), (raw < SEA).reshape(NG, NG), fan.reshape(NG, NG), deck,
                                cover is not None)
        dlt = (new - hc)[EDGE:EDGE + RES, EDGE:EDGE + RES]
        moved = {"raised": float(dlt.max()), "lowered": float(-dlt.min())}
        hc = new
    # trestles: the ground under each bent's two rays, and under each end node, raised to the height they need
    if trestle is not None and len(trestle[0]):
        px, pz, pt, pw = trestle[:4]
        u, v = (px - dx0) / H, (pz - dz0) / H
        i0, j0 = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
        T = np.full((2, NG * NG), -np.inf)      # on land; over water (piers: STEEP, so they stand apart)
        for di in (0, 1):           # the four corners of the cell the point is in: under the point whatever the
            for dj in (0, 1):       # cell's triangulation
                I, J = i0 + di, j0 + dj
                ok = (I >= 0) & (I < NG) & (J >= 0) & (J < NG)
                np.maximum.at(T, (pw[ok].astype(np.int64), (J * NG + I)[ok]), pt[ok])
        if np.isfinite(T).any():
            T = T.reshape(2, NG, NG)
            r2 = cone_dilate8(T, [SLOPE * H, STEEP * H])
            rise = np.maximum(r2[0], r2[1])
            T = np.maximum(T[0], T[1])
            if Gc is not None:     # never over a track's hard cut face (a track under the trestle stays clear)
                capped = rise > np.maximum(Gc, F)
                rise = np.where(capped, np.maximum(Gc, F), rise)
            else:
                capped = np.zeros(rise.shape, bool)
            up = ~cm & (rise > hc)
            new = np.where(up, rise, hc)
            inner = np.zeros((NG, NG), bool)
            inner[EDGE:EDGE + RES, EDGE:EDGE + RES] = True
            want = np.isfinite(T) & inner
            short = (T - new)[want]
            tr = {"cells": int((up & inner).sum()), "raisedMax": float((new - hc)[inner].max()),
                  "short": int((short > 0.005).sum()), "shortMax": float(max(0.0, short.max()) if len(short) else 0.0),
                  "wet": int((up & inner & (raw < SEA).reshape(NG, NG)).sum()), "capped": int((capped & up & inner).sum())}
            hc = new
    # the props' foundations, flattened (flatten_pads)
    if pads:
        new = flatten_pads(hc, cm, dx, dz, pads)
        if new is not None:
            hc = new
    # the portals' rock shells, covered (portal_cover)
    lift = None
    if portals is not None and len(portals):
        new = portal_cover(hc, shaped.reshape(NG, NG), dx, dz, portals, cm)
        if new is not None:
            lift = (new - hc)[EDGE:EDGE + RES, EDGE:EDGE + RES]
            hc = new
    h = hc.ravel()
    crop = lambda a: a.reshape(NG, NG)[EDGE:EDGE + RES, EDGE:EDGE + RES]
    return crop(h), int(crop(shaped).sum()), crop(raw), moved, tr, lift


def bank_limit(hc, cm, sm, wet, fm=None, deck=None, drawn=True):
    """The ground round the track cores (cm; sm: those that may have gentle banks; fm: those near a bridge's end,
    whose fill banks are gentle but cut faces not; deck: no such bank over this, under the trestles; drawn: water.py's
    strips are written), held between banks: (the ground, the hard fill floor F, the hard cut ceiling G).
    - Any foot steeper than SLOPE (x SLACK) is raised (the blend ends sharply where a run ends, a portal or an
      abutment, and a cut's or a fill's cosine can be steep).
    - From a gentle core a fill bank falls FILL_SLOPE for its first FILL_RISE m, then SLOPE; a cut face rises
      CUT_SLOPE for CUT_RISE m, then SLOPE; both STEEP from STEEP_FROM m out, until they meet the SLOPE ones. Where a
      bank and a face disagree the fill wins.
    - From a core near a bridge's end the same fill bank, computed from those cores alone and FAN_BAND m of their
      height at a time: the gentle cone and the SLOPE one taken from cores of different heights would let a far,
      higher track's gentle bank run on under a bridge at the height of a near one's SLOPE bank plus FILL_RISE's
      worth (a bank within one band reaches at most FAN_BAND m over its own). While no water is drawn (not drawn), a
      band whose top is within FAN_LOW m of SEA falls at FILL_SLOPE all the way: its bank meets the water's floor
      2 x FAN_LOW m out at most. With water drawn it keeps the cap below.
    - From every core (end zones too) no bank or face steeper than SLOPE: the hard floor F and ceiling G.
    - Over DV's water a fill bank is the hard one (a gentle bank would dam a river under a bridge), and rises from
      the water's ground (or that hard fill) no faster than SLOPE. A low band's bank isn't held so while no water is
      drawn: there the cap made a rock wall at DV's shoreline round the water's flat floor, a pit under the trestle.
    - Then the hard bounds again, whatever another track's gentle bank asked for. Cores never move.
    The SLOPE cones from every core are computed once and shared; with no end zone in the window the gentle cores'
    SLOPE cones are the same ones."""
    s = SLOPE * H
    up, dn = np.where(cm, hc, -np.inf), np.where(cm, -hc, -np.inf)
    layers, steps = [up, dn, hc], [s, s, s * SLACK]
    gentle = bool(sm.any())
    fan = fm is not None and bool(fm.any())
    hard = gentle and bool((cm & ~sm).any())
    if gentle:
        sup, sdn = np.where(sm, hc, -np.inf), np.where(sm, -hc, -np.inf)
        layers += [sup, sdn, sup, sdn] + ([sup, sdn] if hard else [])
        steps += [FILL_SLOPE * H, CUT_SLOPE * H, STEEP * H, STEEP * H] + ([s, s] if hard else [])
    k = len(layers)
    bands = np.unique(np.floor(hc[fm] / FAN_BAND)) if fan else ()
    for b in bands:
        fup = np.where(fm & (np.floor(hc / FAN_BAND) == b), hc, -np.inf)
        layers += [fup, fup, fup]
        steps += [FILL_SLOPE * H, s, STEEP * H]
    out = cone_dilate8(np.stack(layers), steps)       # one call: the layers share each row's numpy calls
    F, G = out[0], -out[1]
    new = np.where(cm, hc, out[2])
    fr, cr = FILL_RISE * (SLOPE / FILL_SLOPE - 1.0), CUT_RISE * (SLOPE / CUT_SLOPE - 1.0)
    far = (STEEP - SLOPE) * STEEP_FROM    # m the STEEP cone stands over the SLOPE one, met at STEEP_FROM m out
    if gentle:
        Fs, Gs = (out[7], -out[8]) if hard else (F, G)
        fill = np.minimum(np.minimum(out[3], Fs + fr), out[5] + fr + far)
        cut = np.maximum(np.maximum(-out[4], Gs - cr), -out[6] - cr - far)
        fill = np.maximum(fill, F)
        cut = np.minimum(cut, G)
    else:
        fill, cut = F, G
    cap = None
    if (gentle or fan) and wet.any():   # from the water's own ground, or its hard fill where that's higher (a cap
        # from F alone would reach across the whole window, through water far from any track, and break the seams)
        cap = -cone_dilate8(np.where(wet, -np.maximum(F, hc), -np.inf), s)
        fill = np.minimum(fill, cap)
    for b, q in zip(bands, range(k, k + 3 * len(bands), 3)):
        if (b + 1) * FAN_BAND <= SEA + FAN_LOW and not drawn:
            f = out[q]          # a low bridge end: gentle down to the floor, under no cap
        else:
            f = np.minimum(np.minimum(out[q], out[q + 1] + fr), out[q + 2] + fr + far)
            if cap is not None:
                f = np.minimum(f, cap)
        fill = np.maximum(fill, f if deck is None else np.minimum(f, deck))
    new = np.maximum(np.minimum(new, np.maximum(cut, fill)), fill)
    new = np.maximum(np.minimum(new, np.maximum(G, F)), F)
    return np.where(cm, hc, new), F, G


def steps(h):
    """Largest height difference from each vertex to its east and its north neighbour."""
    e = np.zeros_like(h)
    e[:, :-1] = np.abs(np.diff(h, axis=1))
    n = np.zeros_like(h)
    n[:-1, :] = np.abs(np.diff(h, axis=0))
    return np.maximum(e, n)


def encode(h, bio=None):
    """The tile's RIFF bytes (the game's tile layout) and its (min, max); bio: the biome raster, else grass."""
    mn = int(math.floor(float(h.min())))
    mx = int(math.ceil(float(h.max())))
    if mx <= mn:
        mx = mn + 1
    q = np.clip((h - mn) / (mx - mn) * 65535.0 + 0.5, 0, 65535).astype(np.uint16)   # truncated, as the game does
    chunk = lambda cid, body: cid + len(body).to_bytes(4, "little") + body + (b"\0" if len(body) % 2 else b"")
    tex = lambda fmt, w, hh, data: fmt + w.to_bytes(4, "little") + hh.to_bytes(4, "little") + data
    body = b"RRT0" + chunk(b"RHGI", (1).to_bytes(4, "little", signed=True) + mn.to_bytes(4, "little", signed=True)
                           + mx.to_bytes(4, "little", signed=True))
    body += chunk(b"RHGT", tex(b"R16 ", RES, RES, q.astype("<u2").tobytes()))
    bio = bytes([GRASS]) * (MASK * MASK) if bio is None else np.ascontiguousarray(bio, dtype=np.uint8).tobytes()
    body += chunk(b"RBIO", tex(b"R8  ", MASK, MASK, bio))
    return b"RIFF" + len(body).to_bytes(4, "little") + body, mn, mx


def decode(riff):
    """Heights (RES x RES) back from a tile's bytes, as the game reads them."""
    k = riff.index(b"RHGI")
    mn = int.from_bytes(riff[k + 12:k + 16], "little", signed=True)
    mx = int.from_bytes(riff[k + 16:k + 20], "little", signed=True)
    k = riff.index(b"RHGT")
    q = np.frombuffer(riff, dtype="<u2", count=RES * RES, offset=k + 8 + 12).reshape(RES, RES)
    return q.astype(np.float64) / 65535.0 * (mx - mn) + mn


def tile_name(x, y):
    return "tile_%s_%s.riff" % tuple(("-" if v < 0 else "") + "%03d" % abs(v) for v in (x, y))


def all_tiles():
    """Every tile DV's 16,384 m square touches, in game coordinates: 33 x 33 (-16..16)."""
    lo = [int(math.floor((0.0 + common.OFFSET[k]) / TILE)) for k in (0, 2)]
    hi = [int(math.floor((16384.0 + common.OFFSET[k] - 1e-6) / TILE)) for k in (0, 2)]
    return [(x, y) for x in range(lo[0], hi[0] + 1) for y in range(lo[1], hi[1] + 1)]


_W = {}


def _init(path):
    """A worker's start: its data read from the file the main process wrote (the bed is 25 MB, and sent down the
    pipe at start a worker that died there left the main process waiting for ever). A worker doesn't answer Ctrl+C,
    the main process stops it; and it ends when the main process is gone, however that went."""
    import multiprocessing, signal, threading
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except (ValueError, OSError):
        pass
    parent = multiprocessing.parent_process()
    if parent is not None:
        def watch():
            parent.join()
            os._exit(1)
        threading.Thread(target=watch, name="dvrr-parent-watch", daemon=True).start()
    with open(path, "rb") as fh:
        bed, tts, by_tile, probes, trestle, strips, portals, pts, pads = pickle.load(fh)
    splat = dvterrain.Splat()
    _W.update(ground=dvterrain.Ground(), bed=bed, tts=tts, by_tile=by_tile, probes=probes, trestle=trestle,
              cover=water_cover(strips), portals=portals, pts=pts, pads=pads, splat=splat,
              classes=layer_classes(splat.names))


@contextlib.contextmanager
def _deaf_start():
    """While the workers are started, Ctrl+C is switched off in this process, and a new process starts with its
    parent's setting: so no worker ever sees Ctrl+C (no traceback from each, none dies half started), and this
    process, which hears it again from here on, stops them (build). Under build.py (DVRR_STEP) the whole step is
    run that way already, and build.py stops it."""
    if os.environ.get("DVRR_STEP") == "1":
        yield
        return
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        k.SetConsoleCtrlHandler(None, 1)
        try:
            yield
        finally:
            k.SetConsoleCtrlHandler(None, 0)
    else:
        import signal
        try:
            old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        except (ValueError, OSError):
            old = None
        try:
            yield
        finally:
            if old is not None:
                signal.signal(signal.SIGINT, old)


@contextlib.contextmanager
def _stop_on_error(pool):
    """Ctrl+C, a broken pool, a full disk: the pool's worker processes end now, not when the queued tiles are done
    (leaving the pool's own `with` would wait for those)."""
    try:
        yield
    except BaseException:
        try:
            procs = list((getattr(pool, "_processes", None) or {}).values())
            pool.shutdown(wait=False, cancel_futures=True)
            for p in procs:
                try:
                    p.kill()
                except (OSError, ValueError, AttributeError):
                    pass
            for p in procs:         # gone before the caller deletes the file they read at their start
                try:
                    p.join(5)
                except (OSError, ValueError, AttributeError, AssertionError):
                    pass
        except Exception:
            pass
        raise


def tile_job(t):
    """One tile, shaped, encoded and checked (in a worker): its bytes and what the step check and probes need."""
    tx, ty = t
    t0 = time.perf_counter()
    h, n, raw, moved, tr, lift = shape_tile(tx, ty, _W["ground"], _W["bed"], _W["tts"], _W["trestle"], _W["cover"],
                                            _W["portals"], _W["pads"])
    sec = time.perf_counter() - t0
    # what the covers raised, each vertex once (a tile's last row and column are its neighbour's first)
    cov = {"cells": 0, "m3": 0.0, "max": 0.0, "at": None}
    if lift is not None:
        own = lift[:-1, :-1]
        up = own > 0.005
        if up.any():
            jj, ii = np.unravel_index(int(np.argmax(own)), own.shape)
            cov = {"cells": int(up.sum()), "m3": float(own[up].sum()) * H * H, "max": float(own[jj, ii]),
                   "at": [round(tx * TILE + ii * H, 1), round(ty * TILE + jj * H, 1)]}
    bio, classes, water = land_cover(tx, ty, h, raw, _W["splat"], _W["classes"], _W["pts"], _W["pads"], _W["cover"],
                                     _W["ground"])
    riff, mn, mx = encode(h, bio)
    dec = decode(riff)
    got = {k: ground_at({(tx, ty): dec}, *_W["probes"][k]) for k in _W["by_tile"].get((tx, ty), [])}
    # the step check: every vertex against its east and north neighbour (a tile's last row and column are its
    # neighbour's first, so steps across seams are counted inside a tile), and the seams themselves (in build)
    ours, dv = steps(dec), steps(raw)
    over = [{"game": [round(tx * TILE + ii * H, 1), round(ty * TILE + jj * H, 1)], "step": round(float(ours[jj, ii]), 2),
             "dvStep": round(float(dv[jj, ii]), 2)} for jj, ii in zip(*np.where(ours > STEP_LIMIT))]
    dvw = None
    if dv.max() > STEP_LIMIT:
        jj, ii = np.unravel_index(int(np.argmax(dv)), dv.shape)
        dvw = {"tile": [tx, ty], "game": [round(tx * TILE + ii * H, 1), round(ty * TILE + jj * H, 1)],
               "dvStep": round(float(dv[jj, ii]), 1), "oursThere": round(float(ours[jj, ii]), 2)}
    return {"t": t, "riff": riff, "mn": mn, "mx": mx, "n": n, "moved": moved, "tr": tr, "cov": cov, "sec": sec,
            "got": got,
            "water": water, "classes": classes,
            "max": float(ours.max()),
            "dvMax": float(dv.max()), "dvOver": int((dv > STEP_LIMIT).sum()), "over": over, "dvWorst": dvw,
            "edges": (dec[:, 0].copy(), dec[:, -1].copy(), dec[0, :].copy(), dec[-1, :].copy())}


def build(S, N, segs, tts, sink, probes=None, whole=False, log=print, procs=None):
    """Shape and write every tile through sink(rel, bytes); probes: [(game x, game z)] whose ground (as the game
    decodes the written tile) comes back in the same order. Returns the manifest, the depths, a report and the probe
    heights. Tiles are shaped in worker processes and written in order one at a time, so the whole map never sits in
    memory and the bytes don't depend on the workers."""
    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool
    t0 = time.time()
    ground = dvterrain.Ground()
    if ground.source != "tiles":
        raise SystemExit("DV's terrain cache is missing from the work folder: the terrain cache step "
                         "(tools/terrain/dvterrain.py build) makes it")
    depth, how = depths(S, N, segs, ground)
    bed = bed_points(S, N, segs, depth, ground)
    # the end zones, from the structures' centre lines, 1 m apart (flags read from the graph): 2 near a tunnel's end,
    # or a bridge's on another level (SLOPE banks); 1 near a bridge's on the same level (SLOPE cut faces, gentle
    # fill banks); else 0
    def ends(tunnel, level=None):
        sp = [common.sample(common.curve(N, S[sid]), 1.0)[0] for sid in segs if common.structure(S[sid])
              and bool(S[sid].get("flags", 0) & common.FLAG_TUNNEL) == tunnel]
        sp = np.concatenate(sp) if sp else np.zeros((0, 3))
        return run_ends(bed, (sp[:, 0], sp[:, 2]), level=level)
    bed = tuple(bed) + (np.where(ends(True), 2, ends(False, END_LEVEL)).astype(np.uint8),)
    trestle, trep = trestle_targets(S, N, segs, ground)
    portals = portal_ends(S, N, segs)
    try:
        splat = dvterrain.Splat()
    except FileNotFoundError:
        raise SystemExit("DV's ground layers are missing from the work folder: the terrain cache step "
                         "(tools/terrain/dvterrain.py build) makes them")
    props = scenery.plan(S, N, segs, ground=ground) if whole else []   # gen writes them on a whole map only
    pads = scenery.pads(props)
    pts = clear_points(S, N, segs)
    tts = tt_rims(tts, ground)
    strips = water_strips() if whole else None       # gen writes them on a whole map only
    need = all_tiles() if whole else tiles_needed(S, N, segs)
    probes = probes or []
    by_tile = {}
    for k, (gx, gz) in enumerate(probes):
        by_tile.setdefault((int(math.floor(gx / TILE)), int(math.floor(gz / TILE))), []).append(k)
    got = [float("nan")] * len(probes)
    manifest, shaped, lo, hi = [], 0, 1e9, -1e9
    st = {"over": [], "overCount": 0, "max": 0.0, "dvOver": 0, "dvMax": 0.0, "seam": 0.0, "raised": 0.0, "lowered": 0.0,
          "dvOverList": []}
    tst = {"cells": 0, "raisedMax": 0.0, "short": 0, "shortMax": 0.0, "wet": 0, "capped": 0}
    cst = {"cells": 0, "m3": 0.0, "top": []}
    cls = {}
    secs = []
    edges = {}
    procs = min(procs or common.default_jobs(), common.MAX_JOBS)
    # The workers' data goes to a file in the work folder once, and each worker is handed its path: what a worker is
    # sent at start stays a few hundred bytes. A worker that dies (killed, out of memory, at its start) breaks the
    # pool: the next result raises BrokenProcessPool rather than waiting for ever, and the build stops with one line.
    fd, data = tempfile.mkstemp(prefix="dvrr-terrain-", suffix=".pkl", dir=common.WORK if common.WORK else None)
    try:
        with os.fdopen(fd, "wb") as fh:
            pickle.dump((bed, tts, by_tile, probes, trestle, strips, portals, pts, pads), fh, pickle.HIGHEST_PROTOCOL)
        with ProcessPoolExecutor(procs, initializer=_init, initargs=(data,)) as pool, _stop_on_error(pool):
            with _deaf_start():
                results = pool.map(tile_job, need, chunksize=2)     # every worker is started in here
            for n_done, r in enumerate(results):
                tx, ty = r["t"]
                shaped += r["n"]
                sink("Terrain/" + tile_name(tx, ty), r["riff"])
                manifest.append({"x": tx, "y": ty, "min": r["mn"], "max": r["mx"]})
                lo, hi = min(lo, r["mn"]), max(hi, r["mx"])
                for k, v in r["got"].items():
                    got[k] = v
                st["max"] = max(st["max"], r["max"])
                st["water"] = st.get("water", 0) + r["water"]
                for k, v in r["classes"].items():
                    cls[k] = cls.get(k, 0) + v
                st["dvMax"] = max(st["dvMax"], r["dvMax"])
                st["dvOver"] += r["dvOver"]
                st["raised"] = max(st["raised"], r["moved"]["raised"])
                st["lowered"] = max(st["lowered"], r["moved"]["lowered"])
                for k, v in r["tr"].items():
                    tst[k] = max(tst[k], v) if k in ("raisedMax", "shortMax") else tst[k] + v
                if r["cov"]["cells"]:
                    cst["cells"] += r["cov"]["cells"]
                    cst["m3"] += r["cov"]["m3"]
                    cst["top"] = sorted(cst["top"] + [[round(r["cov"]["max"], 2), r["cov"]["at"]]], reverse=True)[:10]
                secs.append(r["sec"])
                st["overCount"] += len(r["over"])
                st["over"] += r["over"][:max(0, 40 - len(st["over"]))]
                if r["dvWorst"] and len(st["dvOverList"]) < 40:
                    st["dvOverList"].append(r["dvWorst"])
                edges[(tx, ty)] = r["edges"]
                for (nx, ny), mine, theirs in (((tx - 1, ty), 0, 1), ((tx + 1, ty), 1, 0), ((tx, ty - 1), 2, 3), ((tx, ty + 1), 3, 2)):
                    if (nx, ny) in edges:
                        d = np.abs(edges[(tx, ty)][mine] - edges[(nx, ny)][theirs])
                        if d.max() > st["seam"]:
                            st["seam"] = float(d.max())
                            k = int(d.argmax())
                            st["seamAt"] = [round(max(tx, nx) * TILE if nx != tx else tx * TILE + k * H, 1),
                                            round(max(ty, ny) * TILE if ny != ty else ty * TILE + k * H, 1)]
                if whole and n_done % 100 == 99:
                    log("  terrain %d/%d tiles, %.0f s" % (n_done + 1, len(need), time.time() - t0))
    except BrokenProcessPool:
        raise SystemExit("a terrain worker process stopped (killed, out of memory, or it failed to start). "
                         "Run again, with a lower --jobs if memory is short.")
    finally:
        for k in range(10):         # a worker that's just been ended may hold it a moment longer
            try:
                os.remove(data)
                break
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(0.2)
    log("terrain: %d tiles, %d vertices shaped; depth by measure %d, by class %d; %.0f s"
        % (len(need), shaped, how["measured"], how["class"], time.time() - t0))
    rep = {"tiles": len(need), "shapedVertices": shaped, "depthChosen": how, "heightRange": [lo, hi],
           "depthLine": sum(1 for v in depth.values() if v == common.DEPTH_LINE),
           "depthYard": sum(1 for v in depth.values() if v == common.DEPTH_YARD), "seconds": round(time.time() - t0, 1),
           "workers": procs, "sea": SEA, "slopeLimit": SLOPE,
           "banks": {"fill": [FILL_SLOPE, FILL_RISE], "cut": [CUT_SLOPE, CUT_RISE], "endZone": END_ZONE,
                     "endZonePoints": {"slope": int((bed[6] == 2).sum()), "gentleFill": int((bed[6] == 1).sum())},
                     "edge": EDGE},
           "tileSeconds": {"mean": round(float(np.mean(secs)), 3) if secs else 0.0,
                           "max": round(float(np.max(secs)), 3) if secs else 0.0},
           "trestles": dict(trep, **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in tst.items()}),
           "portalCovers": {"portals": int(portals[:, 7].sum()), "joints": int(len(portals) - portals[:, 7].sum()),
                            "raisedM2": round(cst["cells"] * H * H), "raisedM3": round(cst["m3"]),
                            "biggestRaises": cst["top"]},
           "turntableRims": [[round(t["position"][0]), round(t["position"][2]), round(t["rim"], 2)] for t in tts
                             if t["rim"] > RIM_R],
           "waterFloor": {"strips": len(strips) if strips else 0, "waterPixels": st.get("water", 0)},
           "landCover": {"layers": splat.names, "classes": {str(k): round(v / max(1, sum(cls.values())), 4)
                                                             for k, v in sorted(cls.items())},
                         "treesHectares": round(cls.get(TREES, 0) * (TILE / MASK) ** 2 / 1e4),
                         "shrubHectares": round(cls.get(SHRUB, 0) * (TILE / MASK) ** 2 / 1e4)},
           "props": scenery.report(props),
           "steps": {"pass": st["overCount"] == 0 and st["seam"] < 0.05, "limit": STEP_LIMIT,
                     "maxStep": round(st["max"], 3), "over": st["overCount"], "overList": st["over"],
                     "seamMismatchMax": round(st["seam"], 4), "seamWorstAt": st.get("seamAt"),
                     "dvOwnMaxStep": round(st["dvMax"], 2), "dvOwnOver": st["dvOver"], "dvOwnOverByTile": st["dvOverList"],
                     "trackSlopeLimitMoved": {"raisedMax": round(st["raised"], 2), "loweredMax": round(st["lowered"], 2)}}}
    return manifest, depth, rep, got


def ground_at(heights, gx, gz):
    """Bilinear ground height at game (x, z) from decoded tiles; NaN off the tiles."""
    tx, ty = int(math.floor(gx / TILE)), int(math.floor(gz / TILE))
    h = heights.get((tx, ty))
    if h is None:
        return float("nan")
    u, v = (gx - tx * TILE) / H, (gz - ty * TILE) / H
    i, j = min(int(u), RES - 2), min(int(v), RES - 2)
    fu, fv = u - i, v - j
    return float((h[j, i] * (1 - fu) + h[j, i + 1] * fu) * (1 - fv) + (h[j + 1, i] * (1 - fu) + h[j + 1, i + 1] * fu) * fv)
