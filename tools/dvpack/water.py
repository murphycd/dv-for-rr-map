"""DV's water, the ground under its 110 m water plane, as Railroader `river` builtins in Map.json.

Railroader gives a map pack no water plane: its only water is the `river` builtin. The game draws a RamSpline mesh
through the points at their own height, w wide (one RamSpline, with its own GameObject and mesh, for each pair of
neighbouring points), and adds a Min height modifier along the same curve at the points' height + yOffset, and a
Water (code 10) ground-class stamp. Here every strip stands at y = SEA (110 m), and:

- Water: DV ground under 110 m, on 4 m cells (wet when half their 1 m samples are), in pieces of MIN_AREA and more.
- Open water, where a disc of RB m radius fits (a basin): parallel straight 2-point strips WIDTH m wide, edge to edge,
  along the basin's main axis: of its principal axis and 36 headings, the one whose strips cover least. The rows
  cover the basin and the water within GROW m of it (its corners), run MARGIN m over the shore at their ends and
  outer sides, and bridge land of up to 2 x MARGIN (piers, islets).
- The water the rows leave, piece by piece: centre-line strips (thinned at 8 m) of width 2 x the distance to the
  shore + 2 x MARGIN, interior points on the bisector heading of their two chords, ends on the chord's. A compact
  piece (straight strips within ROWS_FACTOR of its area + margin) gets straight strips instead, as wide as the piece
  or rows of WIDTH.
- The centre lines go in widest first, each meeting the strips placed before it (rows, pieces' strips, wider lines)
  end to end, not over them: a line loses the ends those cover along its middle; a line they cover all along keeps
  the part where they leave over FOOT_TRIM of the water round a point free, and goes when they cover FOOT of the
  water within its shore distance. An end runs on along its heading to the shore + MARGIN, at most w / 2 + MARGIN,
  or to MEET m into a placed strip, its heading then turned (by up to TURN) square to that strip's edge, so the two
  butt. A closed loop's ends join.
- The mesh as the game draws it (_drawn_rows): each segment's Bezier cut into control points (_approximate:
  flatness 1.0001, AMIN, depth 16, longest chord 50 m); RamSpline puts a row square to the chord between each one's
  neighbours, draws the side edges as Catmull-Rom splines through the rows' ends, 5 rows a gap, and starts each
  segment from the one before's end row.
- No twisted or folded mesh: a point goes while a chord is under max(SHORT, w / 4) or more than TWIST off a heading
  at its ends (a 2-point strip that short goes straight); then while a Bezier radius is under w / 2, or a drawn side
  edge runs backward more than FOLD_BACK m: an end heading turns back toward its chord, a point goes where the
  curve stays near the line, else the segment narrows.
- A run of points wider than WIDTH (with the margin allowed to shrink to half first) is split into k parallel strips
  of w / k (each checked as above); runs under 300 m take a neighbour's larger k.
- No strip reaches past DV's square (DV 0..16,384, game -8000..8384, inside the pack's tiles, -8000..8500): an end
  past it comes back along its chord (a channel's end row then square to the edge), a row that would still reach
  out narrows from that side.
- Then a centre-line or piece strip whose water is under REDUNDANT of its own (or REDUNDANT_M2) not covered by any
  other strip goes, smallest first (not one another strip's end meets).
- Last, the water no strip covers, in pieces of FILL_M2 and more, gets straight strips like a small piece's, run
  FILL_MARGIN m past it, split in halves while that saves FILL_SPLIT of their area.
- yOffset +1000: the Min modifier's level stands 1 km over any ground, so the game carves nothing. The game
  raises the curve by yOffset for a Min height modifier, packs the level as (y - tile floor) / (ceiling - floor)
  with no clamp, and caps the tree-cut mask with the same Min kind at 1 - value, so it is min(ground, level).
  harbor_test's strips in game confirm it. The terrain writer shapes the floor itself, from coverage_mask.
- capFalloffStart/End 1 m: butt-end caps. With the default round cap the Water stamp's capsule would reach about
  w / 2 past each end, onto land.
- Deterministic: the same ground and the same numpy give byte-identical objects (no randomness, no hash-ordered
  iteration; float results may differ across numpy builds).

API, stable (the terrain writer and gen.py use it):

    strips(dv_ground, width=112.0, margin=12.0, y_offset=1000.0) -> list of dict
        Every water strip, as Map.json objects: {"kind": "Builtin", "builtinId": "river", "params": {"points": {...},
        "yOffset": ..., "capFalloffStart": 1.0, "capFalloffEnd": 1.0}, "position": [x, 110.0, z],
        "rotation": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]}, in game coordinates (DV - 8000 on X and Z).
        dv_ground: a tools/terrain/dvterrain.Ground (its 1 m tiles), a path to tiles_i16.npy, or an array M[z, x] on
        DV's 1 m grid (int16 tile steps as in tiles_i16.npy, or float metres).
    harbor_test(dv_ground, ...) -> list of dict
        The objects near the Harbor for the in-game check: 3 neighbouring 112 m open-water strips (the triple
        nearest HB with each 300 m or longer), one 250 m wide 3-point curved strip split into 3 parallel strips of
        83.33 m (the nearest open water it fits, clear of the three), the nearest unsplit channel strip of 3 or more
        points and 300 m or longer, and a junction: the channel strip 100 m or longer nearest HB whose end meets an
        open row (a river mouth) and that row, those not already in (7 objects on DV's ground: the channel strip
        meets a row of the three). strips() and harbor_test() each analyse the ground (about a minute).
    objects(mode=None, dv_ground=None) -> list of dict
        By mode, else the DVRR_WATER environment variable, case aside: "off", "0" or "" (the default) [], "harbor"
        harbor_test, "all" strips; any other value raises ValueError. Computed once per process (about a minute),
        from <work>/terrain/tiles_i16.npy (dvterrain.TILES) when dv_ground is None; both lists come
        from one analysis.
    coverage_mask(tile_bounds, resolution, objects=None, inset=0.0) -> numpy bool array
        Where the strips' drawn surface covers. tile_bounds = (x0, z0, x1, z1): game metres of the first and last
        sample on each axis (inclusive, vertex-centred); resolution: n, or (nz, nx), samples on each axis.
        Element [j, i] (row j = z, row 0 south; column i = x, column 0 west) is the sample at
        (x0 + i * (x1 - x0) / (nx - 1), z0 + j * (z1 - z0) / (nz - 1)): True when it lies on a strip's mesh, the
        mesh as the game draws it (_drawn_rows; a sample on its outline counts). objects: the Map.json objects to
        test (pass the list gen.py writes); None means objects() (DVRR_WATER). inset > 0 shrinks each strip by that
        much on both sides and at its two ends (a floor that should stand under water only).
        A 500 m tile at 513 samples: coverage_mask((tx * 500, tz * 500, tx * 500 + 500, tz * 500 + 500), 513, objs).

CLI (writes only OUT):

    python -I tools/dvpack/water.py OUT [--tiles TILES] [--mode all|harbor|both]

    OUT/water-all.json and/or OUT/water-harbor.json ({"objects": [...], "summary": {...}}).
    TILES defaults to <work>/terrain/tiles_i16.npy (dvterrain.TILES, which follows DVRR_WORK); none there raises.
"""
import argparse, json, math, os, sys, time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

SEA = 110.0              # m: DV's water plane (terrain.SEA), the strips' surface
WIDTH = 112.0            # m: the widest strip (the base map's widest river point is 112 m)
MARGIN = 12.0            # m a strip runs past the shore
Y_OFFSET = 1000.0        # m: the Min modifier's level over the surface (carves nothing)
CAP = 1.0                # m: butt-end cap falloff (the game holds it to [0.01, the mask's falloff])
RB = 125.0               # m: open water is where a disc this wide (radius) fits
CELL = 4                 # m: the analysis grid (blocks of 4 x 4 of DV's 1 m samples, wet when half are)
SKC = 2                  # skeleton cells are SKC x SKC analysis cells (8 m)
MIN_AREA = 2000.0        # m2: smaller pieces of water are left as they are
EPS_POS = 6.0            # m: a channel's Bezier stays this close to the centre line
EPS_W = 12.0             # m: and its linear widths this close to 2 x shore distance + 2 x MARGIN
EPS_POS_MAX = 8.0        # m: the tolerances grow with a line's median width w (3 %, 6 % of w) to these
EPS_W_MAX = 16.0
MAX_SEG = 300.0          # m: longest channel segment
MIN_W = 16.0             # m: narrowest strip a line's widths, _split and the Bezier-fold narrowing give (the strips
                         # _plan lays too); a drawn fold, or the map edge (_edge_clip), may narrow one further
GROW = 56.0              # m: rows also cover the water this near their basin (its corners: 52 m in a right angle)
ROWS_FACTOR = 1.1        # a piece the rows leave gets straight strips (one, or rows of WIDTH) when they cover under
                         # this times its area + MARGIN x its shore, else centre lines
FOOT = 0.98              # a centre line goes when the strips placed before it cover this share of its water,
FOOT_TRIM = 0.25         # and loses the ends where they leave no more than this share of the water round a point
FILL_M2 = 800.0          # m2: the water the strips leave, in pieces this big and more, gets straight strips,
FILL_MARGIN = 2.0        # running this far past its cells (half a cell: onto the next cell's centre, no seam)
FILL_SPLIT = 0.67        # a piece splits in two (each half again, FILL_DEPTH times) while that saves a third of
FILL_DEPTH = 3           # the strips' area
REDUNDANT = 0.10         # a channel or piece strip goes when under this share of its water is its alone,
REDUNDANT_M2 = 50.0      # or under this many m2
MEET = 0.75              # m a channel's end runs into a strip it meets (its end square to that strip's edge)
TURN = 40.0              # degrees a meeting end's heading may turn from its line to stand square to the edge
TWIST = 45.0             # degrees a heading may stand off its chord (more, and the game's mesh folds)
SHORT = 6.0              # m: the shortest chord (and w / 4) of a strip with 3 points or more
AMIN = 3.0               # m: the shortest piece the game cuts a strip's curve into (_approximate)
APPROX_FLAT = 1.0001     # and its other arguments there: flatness,
APPROX_DEPTH = 16        # depth,
APPROX_MAX = 50.0        # and longest chord (m)
RAM_STEPS = 5            # RamSpline draws 5 rows a control-point gap (triangle density 0.2)
FOLD_BACK = 0.1          # m: a drawn side edge may run backward this far at most
TANGENT = 0.41           # the game's handle length for a strip's curve, x the chord
MAP = 16384              # m: DV's map edge
TILE_SCALE = 1000.0 / 32766.0   # m a tiles_i16 step (dvterrain.TILE_SCALE)
OFFSET = (-8000.0, -8000.0)     # DV (x, z) -> game (common.OFFSET)
HB = (13060.1, 3521.3)   # DV (x, z) of the Harbor (stations.json, HB)
MODES = ("harbor", "all")
OFF = ("", "0", "off")   # DVRR_WATER values that write no strips (as terrain.water_strips reads it)
N8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


# ---------------------------------------------------------------------------------------------------- the ground

def _tiles_path():
    here = os.path.join(ROOT, "tools", "terrain")
    sys.path.insert(0, here)
    try:
        import dvterrain  # noqa: E402  tools/terrain/dvterrain.py
    finally:
        sys.path.remove(here)     # by value: dvterrain puts tools/extract in front of it
    if os.path.exists(dvterrain.TILES):
        return dvterrain.TILES
    raise FileNotFoundError("water: no DV ground cache at %s (DVRR_WORK=%s; tools/terrain/dvterrain.py build writes "
                            "it), and no dv_ground given" % (dvterrain.TILES, os.environ.get("DVRR_WORK")))


def _source(dv_ground):
    """(array M[z, x] on DV's 1 m grid, metres a unit)."""
    if dv_ground is None:
        dv_ground = _tiles_path()
    if isinstance(dv_ground, (str, os.PathLike)):
        A = np.load(dv_ground, mmap_mode="r")
    elif isinstance(dv_ground, np.ndarray):      # its .T is the transpose, not a Ground's tiles
        A = dv_ground
    elif hasattr(dv_ground, "T"):                 # a dvterrain.Ground: its 1 m tiles
        if dv_ground.T is None:
            raise ValueError("water: the dvterrain.Ground has no tiles (T is None): load them, or pass tiles_i16.npy")
        A = dv_ground.T
    else:
        A = np.asarray(dv_ground)
    if A.ndim != 2 or A.shape[0] < MAP or A.shape[1] < MAP:
        raise ValueError("water: DV ground must be a grid of at least %d x %d samples at 1 m, got %s"
                         % (MAP, MAP, A.shape))
    return A, (TILE_SCALE if A.dtype == np.int16 else 1.0)


def _grids(dv_ground, cell=CELL):
    """wet[i, j]: analysis cell (i, j) (DV samples z cell*i.., x cell*j..) has half or more of its samples under SEA."""
    A, scale = _source(dv_ground)
    n = MAP // cell
    frac = np.zeros((n, n), np.uint8)
    R = 512
    for r0 in range(0, MAP, R):
        w = np.asarray(A[r0:r0 + R, :MAP]) < SEA / scale
        frac[r0 // cell:(r0 + R) // cell] = w.reshape(R // cell, cell, n, cell).sum(axis=(1, 3))
    return frac.astype(np.int32) * 2 >= cell * cell


# ---------------------------------------------------------------------------------------------------- raster tools

def label(mask):
    """4-connected components: (labels int32, 0 outside, numbered in row-major order of first cell; cells a label)."""
    mask = np.asarray(mask, bool)
    H, W = mask.shape
    p = np.zeros((H, W + 2), np.int8)
    p[:, 1:-1] = mask
    d = np.diff(p, axis=1)
    sr, sc = np.nonzero(d == 1)
    er, ec = np.nonzero(d == -1)
    R = len(sr)
    lab = np.zeros((H, W), np.int32)
    if R == 0:
        return lab, np.zeros(1, np.int64)
    K = W + 2
    skey = sr.astype(np.int64) * K + sc
    ekey = er.astype(np.int64) * K + ec
    lo = np.searchsorted(ekey, (sr.astype(np.int64) - 1) * K + sc, side="right")
    hi = np.searchsorted(skey, (sr.astype(np.int64) - 1) * K + ec, side="left")
    cnt = np.maximum(hi - lo, 0)
    b = np.repeat(np.arange(R), cnt)
    a = np.repeat(lo, cnt) + (np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt))
    parent = list(range(R))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for u, v in zip(a.tolist(), b.tolist()):
        ru, rv = find(u), find(v)
        if ru != rv:
            if ru < rv:
                parent[rv] = ru
            else:
                parent[ru] = rv
    roots = np.array([find(i) for i in range(R)], np.int64)
    _, inv = np.unique(roots, return_inverse=True)
    lr = inv.astype(np.int32) + 1
    ln = ec - sc
    tot = int(ln.sum())
    rows = np.repeat(sr, ln)
    cols = np.repeat(sc, ln) + (np.arange(tot) - np.repeat(np.cumsum(ln) - ln, ln))
    lab[rows, cols] = np.repeat(lr, ln)
    sizes = np.bincount(lr, weights=ln, minlength=int(lr.max()) + 1).astype(np.int64)
    return lab, sizes


def dist(src, kmax):
    """Distance in cells, centre to centre, from every cell to the nearest True cell of src: exact up to kmax, kmax + 1
    beyond (a column pass, then the lower envelope over +-kmax columns)."""
    src = np.asarray(src, bool)
    H, W = src.shape
    big = float(kmax + 1)
    idx = np.arange(H, dtype=np.int32)[:, None]
    last = np.maximum.accumulate(np.where(src, idx, -(1 << 20)), axis=0)
    nxt = np.flip(np.minimum.accumulate(np.flip(np.where(src, idx, 1 << 20), 0), axis=0), 0)
    g = np.minimum(np.minimum(idx - last, nxt - idx), kmax + 1).astype(np.float32)
    g2 = g * g
    best = g2.copy()
    for s in range(1, min(kmax, W - 1) + 1):
        s2 = float(s * s)
        np.minimum(best[:, s:], g2[:, :-s] + s2, out=best[:, s:])
        np.minimum(best[:, :-s], g2[:, s:] + s2, out=best[:, :-s])
    return np.minimum(np.sqrt(best), big)


def thin(mask):
    """Zhang-Suen thinning (vectorised)."""
    I = np.pad(np.asarray(mask, np.uint8), 1)
    while True:
        changed = False
        for it in (0, 1):
            P2, P3, P4 = I[:-2, 1:-1], I[:-2, 2:], I[1:-1, 2:]
            P5, P6, P7 = I[2:, 2:], I[2:, 1:-1], I[2:, :-2]
            P8, P9 = I[1:-1, :-2], I[:-2, :-2]
            nb = [P2, P3, P4, P5, P6, P7, P8, P9]
            B = sum(x.astype(np.int16) for x in nb)
            A = sum(((nb[k] == 0) & (nb[(k + 1) % 8] == 1)).astype(np.int16) for k in range(8))
            if it == 0:
                m = (P2 * P4 * P6 == 0) & (P4 * P6 * P8 == 0)
            else:
                m = (P2 * P4 * P8 == 0) & (P2 * P6 * P8 == 0)
            rm = (I[1:-1, 1:-1] == 1) & (B >= 2) & (B <= 6) & (A == 1) & m
            if rm.any():
                I[1:-1, 1:-1][rm] = 0
                changed = True
        if not changed:
            return I[1:-1, 1:-1].astype(bool)


def graph(sk):
    """A skeleton's lines: [end a, end b, pixels], an end being a node cluster id or None (a line that just stops),
    and each cluster's line-end count. Pixels (row, col) in walk order; walks start from sorted pixels."""
    pts = list(zip(*[v.tolist() for v in np.nonzero(sk)]))
    S = set(pts)
    nbrs = {p: [q for q in ((p[0] + a, p[1] + b) for a, b in N8) if q in S] for p in pts}
    node = {p for p in pts if len(nbrs[p]) != 2}
    cl = {}
    k = 0
    for p in pts:
        if p in node and p not in cl:
            cl[p] = k
            st = [p]
            while st:
                q = st.pop()
                for r in nbrs[q]:
                    if r in node and r not in cl:
                        cl[r] = k
                        st.append(r)
            k += 1
    used = set()

    def walk(s, q):
        path = [s, q]
        used.add((s, q))
        used.add((q, s))
        prev, cur = s, q
        while cur not in node and cur != s:
            nx = [r for r in nbrs[cur] if r != prev and (cur, r) not in used]
            if not nx:
                break
            r = nx[0]
            used.add((cur, r))
            used.add((r, cur))
            path.append(r)
            prev, cur = cur, r
        return path

    edges = []
    for s in pts:
        if s not in node:
            continue
        for q in nbrs[s]:
            if (s, q) in used or (q in node and cl[q] == cl[s]):
                continue
            path = walk(s, q)
            edges.append([cl[s], cl.get(path[-1]), path])
    for s in pts:                       # closed loops with no node
        if s in node or any((s, q) in used for q in nbrs[s]):
            continue
        node.add(s)
        cl[s] = k
        k += 1
        path = walk(s, nbrs[s][0])
        edges.append([cl[s], cl.get(path[-1]), path])
    return edges, k


# ---------------------------------------------------------------------------------------------------- geometry

def _unit(v):
    n = math.hypot(v[0], v[1])
    return (v[0] / n, v[1] / n) if n > 1e-12 else (0.0, 1.0)


def headings(P):
    """Unit headings (x, z) at each point of a polyline: the chord at the ends, the bisector inside."""
    n = len(P)
    H = []
    for i in range(n):
        if i == 0:
            H.append(_unit(P[1] - P[0]))
        elif i == n - 1:
            H.append(_unit(P[-1] - P[-2]))
        else:
            a, b = _unit(P[i] - P[i - 1]), _unit(P[i + 1] - P[i])
            s = (a[0] + b[0], a[1] + b[1])
            H.append(_unit(s) if math.hypot(*s) > 1e-6 else b)
    return np.array(H)


def bezier(p0, h0, p1, h1, n):
    """n + 1 points and unit tangents of the game's strip cubic between two points with unit headings."""
    L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    c0 = np.asarray(p0, float)
    c3 = np.asarray(p1, float)
    c1 = c0 + TANGENT * L * np.asarray(h0, float)
    c2 = c3 - TANGENT * L * np.asarray(h1, float)
    t = np.linspace(0.0, 1.0, n + 1)[:, None]
    u = 1 - t
    B = u ** 3 * c0 + 3 * u * u * t * c1 + 3 * u * t * t * c2 + t ** 3 * c3
    D = 3 * u * u * (c1 - c0) + 6 * u * t * (c2 - c1) + 3 * t * t * (c3 - c2)
    nd = np.hypot(D[:, 0], D[:, 1])[:, None]
    D = np.where(nd > 1e-9, D / np.maximum(nd, 1e-12), np.array([h0]))
    return B, D


def _seg_dist(Q, A):
    """Distance from each point of Q to the polyline A."""
    a, b = A[:-1], A[1:]
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-12)
    t = np.clip(((Q[:, None, :] - a[None]) * ab[None]).sum(2) / L2[None], 0, 1)
    c = a[None] + t[..., None] * ab[None]
    return np.sqrt(((Q[:, None, :] - c) ** 2).sum(2)).min(1)


def fit_line(P, Wd, eps_p=EPS_POS, eps_w=EPS_W, max_seg=MAX_SEG):
    """Indices into a dense centre line P (m) with widths Wd: RDP on position and width, then segments split until
    the Bezier through the kept points with bisector headings stays within eps_p of the line and no segment is over
    max_seg."""
    n = len(P)
    keep = {0, n - 1}
    st = [(0, n - 1)]
    while st:
        i, j = st.pop()
        if j <= i + 1:
            continue
        a, b = P[i], P[j]
        ab = b - a
        L2 = float((ab ** 2).sum())
        Q = P[i + 1:j]
        if L2 < 1e-9:
            pd = np.hypot(*(Q - a).T)
            t = np.full(len(Q), 0.5)
        else:
            pd = np.abs(ab[0] * (Q[:, 1] - a[1]) - ab[1] * (Q[:, 0] - a[0])) / math.sqrt(L2)
            t = np.clip(((Q - a) @ ab) / L2, 0, 1)
        wd = np.abs(Wd[i + 1:j] - (Wd[i] + (Wd[j] - Wd[i]) * t))
        m = np.maximum(pd / eps_p, wd / eps_w)
        k = int(np.argmax(m))
        if m[k] > 1.0:
            keep.add(i + 1 + k)
            st += [(i, i + 1 + k), (i + 1 + k, j)]
    idx = sorted(keep)
    out = [idx[0]]
    for i, j in zip(idx[:-1], idx[1:]):
        L = float(np.hypot(*(P[j] - P[i])))
        m = int(math.ceil(L / max_seg))
        for q in range(1, m):
            out.append(i + int(round((j - i) * q / m)))
        out.append(j)
    idx = sorted(set(out))
    for _ in range(12):
        H = headings(P[idx])
        add = []
        for s, (i, j) in enumerate(zip(idx[:-1], idx[1:])):
            if j <= i + 1:
                continue
            L = float(np.hypot(*(P[j] - P[i])))
            B, _ = bezier(P[i], H[s], P[j], H[s + 1], max(8, int(math.ceil(L / 4.0))))
            d = _seg_dist(P[i + 1:j], B)
            k = int(np.argmax(d))
            if d[k] > eps_p:
                add.append(i + 1 + k)
        if not add:
            break
        idx = sorted(set(idx) | set(add))
    return idx


def _clip(p0, p1, lo=0.0, hi=float(MAP)):
    """The part of segment p0-p1 inside the map square, or None (Liang-Barsky)."""
    t0, t1 = 0.0, 1.0
    d = (p1[0] - p0[0], p1[1] - p0[1])
    for k in (0, 1):
        for p, q in ((-d[k], p0[k] - lo), (d[k], hi - p0[k])):
            if abs(p) < 1e-12:
                if q < 0:
                    return None
            else:
                r = q / p
                if p < 0:
                    t0 = max(t0, r)
                else:
                    t1 = min(t1, r)
    if t1 - t0 < 1e-9:
        return None
    return ((p0[0] + t0 * d[0], p0[1] + t0 * d[1]), (p0[0] + t1 * d[0], p0[1] + t1 * d[1]))


# ---------------------------------------------------------------------------------------------------- Map.json

def _keys(n):
    """n point keys in ordinal order: fixed-length base-25 over b..z (the game's key letters, none ending in 'a')."""
    L = 1
    while 25 ** L < n:
        L += 1
    out = []
    for i in range(n):
        s = ""
        v = i
        for _ in range(L):
            s = "bcdefghijklmnopqrstuvwxyz"[v % 25] + s
            v //= 25
        out.append(s)
    return out


def _r(v, nd=2):
    return round(float(v), nd) + 0.0


def river(P, W, H, y_offset=Y_OFFSET):
    """One `river` Map.json object through DV points P (x, z) with widths W and unit headings H (x, z)."""
    g = np.asarray(P, float) + np.array(OFFSET)
    x0, z0 = _r(g[0, 0]), _r(g[0, 1])
    pts = {}
    for k, (x, z), w, h in zip(_keys(len(g)), g, W, H):
        yaw = math.degrees(math.atan2(h[0], h[1])) % 360.0
        pts[k] = {"position": [_r(x - x0), 0.0, _r(z - z0)], "rotation": [0.0, _r(yaw) % 360.0, 0.0],
                  "width": _r(w)}
    return {"kind": "Builtin", "builtinId": "river",
            "params": {"points": pts, "yOffset": float(y_offset), "capFalloffStart": CAP, "capFalloffEnd": CAP},
            "position": [x0, SEA, z0], "rotation": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]}


def _split(P, W, H, width, margin=MARGIN, min_run=300.0):
    """A line as sets of parallel strips: k = ceil(w / width) side by side, where a point's margin may shrink to half
    before it splits; runs shorter than min_run m take a neighbour's larger k; no strip under MIN_W wide.
    [(points, widths, headings, k)]"""
    W = np.asarray(W, float)
    k_pt = np.maximum(1, np.ceil((W - margin) / width - 1e-9)).astype(int)
    k_seg = np.maximum(k_pt[:-1], k_pt[1:])
    seg_m = np.hypot(*np.diff(np.asarray(P, float), axis=0).T)
    while True:
        runs = []
        s = 0
        for i in range(1, len(k_seg) + 1):
            if i == len(k_seg) or k_seg[i] != k_seg[s]:
                runs.append([s, i, int(k_seg[s])])
                s = i
        if len(runs) == 1:
            break
        lens = [float(seg_m[a:b].sum()) for a, b, _ in runs]
        short = [q for q in range(len(runs)) if lens[q] < min_run]
        if not short:
            break
        q = min(short, key=lambda q: (lens[q], q))
        nb = [t for t in (q - 1, q + 1) if 0 <= t < len(runs)]
        top = max(runs[t][2] for t in nb)
        if top >= runs[q][2]:                     # into its wider neighbour
            k_seg[runs[q][0]:runs[q][1]] = top
        else:                                     # a short wide stretch takes its shorter neighbour
            t = min(nb, key=lambda t: (lens[t], t))
            k_seg[runs[t][0]:runs[t][1]] = runs[q][2]
    out = []
    for a, b, k in runs:
        Pr, Hr = np.asarray(P[a:b + 1], float), np.asarray(H[a:b + 1], float)
        Wr = np.maximum(np.minimum(W[a:b + 1], k * width), MIN_W * k)
        right = np.stack([Hr[:, 1], -Hr[:, 0]], 1)
        for j in range(k):
            off = (-0.5 + (j + 0.5) / k) * Wr
            out.append((Pr + right * off[:, None], Wr / k, Hr, k))
    return out


def _rows(X, Z, width, margin, angle):
    """Rows of strips along heading `angle` (radians from north) over cells (X, Z) (centred): their intervals
    [(row, u0, u1)], the strip area, and the frame (ux, uz, vx, vz, v0)."""
    C = float(CELL)
    ux, uz = math.sin(angle), math.cos(angle)
    vx, vz = -uz, ux
    u = X * ux + Z * uz
    v = X * vx + Z * vz
    span = float(v.max() - v.min()) + C + 2 * margin
    rows = int(math.ceil(span / width - 1e-9))
    v0 = float(v.max() + v.min()) / 2 - rows * width / 2
    f = (v - v0) / width
    r = np.clip(np.floor(f).astype(np.int64), 0, rows - 1)
    fr = f - r
    lo = fr * width < C / 2
    hi = (1 - fr) * width < C / 2
    rr = np.concatenate([r, r[lo] - 1, r[hi] + 1])
    uu = np.concatenate([u, u[lo], u[hi]])
    ok = (rr >= 0) & (rr < rows)
    rr, uu = rr[ok], uu[ok]
    o = np.lexsort((uu, rr))
    rr, uu = rr[o], uu[o]
    brk = np.nonzero((np.diff(rr) != 0) | (np.diff(uu) > 2 * margin + C))[0]
    st = np.concatenate([[0], brk + 1])
    en = np.concatenate([brk, [len(rr) - 1]])
    iv = [(int(rr[a]), float(uu[a]) - C / 2 - margin, float(uu[b]) + C / 2 + margin) for a, b in zip(st, en)]
    area = sum((b - a) * width for _, a, b in iv)
    return iv, area, (ux, uz, vx, vz, v0)


def _plan(X, Z, width, margin, rows_only=False):
    """The least-area straight strips over cells centred at (X, Z) (DV m), along their principal axis or one of 36
    headings 5 degrees apart (the first of equals): one strip as wide as the cells (MIN_W at least) when that fits
    width (not rows_only), else rows of width (_rows). (area, [(v centre, u0, u1, w, row)],
    (mx, mz, ux, uz, vx, vz), angle, principal axis), u and v about the cells' mean (mx, mz)."""
    C = float(CELL)
    mx, mz = float(X.mean()), float(Z.mean())
    X, Z = X - mx, Z - mz
    pca = 0.0
    if len(X) > 1:
        evec = np.linalg.eigh(np.cov(np.vstack([X, Z])) + np.eye(2) * 1e-9)[1]
        pca = math.atan2(float(evec[0, 1]), float(evec[1, 1])) % math.pi
    best = None
    for ang in [pca] + [math.radians(5 * q) for q in range(36)]:
        ux, uz = math.sin(ang), math.cos(ang)
        vx, vz = -uz, ux
        u, v = X * ux + Z * uz, X * vx + Z * vz
        wv = float(v.max() - v.min()) + C + 2 * margin
        if wv <= width and not rows_only:
            wv = max(MIN_W, wv)
            parts = [((float(v.max()) + float(v.min())) / 2, float(u.min()) - C / 2 - margin,
                      float(u.max()) + C / 2 + margin, wv, 0)]
            area = (parts[0][2] - parts[0][1]) * wv
        else:
            iv, area, (_, _, _, _, v0) = _rows(X, Z, width, margin, ang)
            parts = [(v0 + (r + 0.5) * width, a_, e_, width, r) for r, a_, e_ in iv]
        if best is None or area < best[0] - 1e-6:
            best = (area, parts, (mx, mz, ux, uz, vx, vz), ang)
    return best + (pca,)


def _fill_plan(X, Z, width, margin, depth=None):
    """_plan over cells (X, Z), or over each half of them (split at the median across or along its strips, the
    better), recursively, when that saves a fifth of the area or more. [plan]"""
    depth = FILL_DEPTH if depth is None else depth
    pl = _plan(X, Z, width, margin)
    if depth <= 0 or len(X) < 8:
        return [pl]
    mx, mz, ux, uz = pl[2][:4]
    best = [pl]
    for ax, az in ((ux, uz), (-uz, ux)):
        t = (X - mx) * ax + (Z - mz) * az
        k = t <= np.median(t)
        if k.all() or not k.any():
            continue
        sub = _fill_plan(X[k], Z[k], width, margin, depth - 1) + _fill_plan(X[~k], Z[~k], width, margin, depth - 1)
        if sum(p[0] for p in sub) < min(FILL_SPLIT * pl[0], sum(p[0] for p in best) - 1e-6):
            best = sub
    return best


def _dev(h, c):
    """Degrees between unit heading h and chord c."""
    n = math.hypot(c[0], c[1])
    if n < 1e-9:
        return 180.0
    return math.degrees(math.acos(max(-1.0, min(1.0, (h[0] * c[0] + h[1] * c[1]) / n))))


def _tidy(Q, W, Hend, H=None):
    """A strip's points (DV x, z), widths and headings with no segment twisted: drops interior points (the worst
    first) until no chord is shorter than max(SHORT, w / 4) or more than TWIST degrees off a heading at either of
    its ends; a 2-point strip's headings turn to within TWIST of its chord. H None: interior headings are the
    bisectors (headings()), recomputed as points go, the ends' are Hend's (None: the chord). Else H, kept.
    (Q, W, H), or (None, None, None) when under 1 m is left."""
    Q, W = np.array(Q, float), np.array(W, float)
    Hk = None if H is None else np.array(H, float)
    while True:
        if Hk is None:
            Hc = headings(Q)
            for e, p in ((0, 0), (1, len(Q) - 1)):
                if Hend[e] is not None:
                    Hc[p] = Hend[e]
        else:
            Hc = Hk
        if len(Q) == 2:
            c = Q[1] - Q[0]
            if math.hypot(*c) < 1.0:
                return None, None, None
            if math.hypot(*c) < max(SHORT, max(W[0], W[1]) / 4):     # too short to turn: straight
                return Q, W, np.array([_unit(c), _unit(c)])
            Hc = Hc.copy()
            for p in (0, 1):
                d = _dev(Hc[p], c)
                if d > TWIST:
                    ch, h = np.array(_unit(c)), Hc[p]
                    sg = 1.0 if ch[0] * h[1] - ch[1] * h[0] > 0 else -1.0
                    a = sg * math.radians(TWIST)
                    Hc[p] = (ch[0] * math.cos(a) - ch[1] * math.sin(a), ch[0] * math.sin(a) + ch[1] * math.cos(a))
            return Q, W, Hc
        worst = None
        for s in range(len(Q) - 1):
            c = Q[s + 1] - Q[s]
            L = math.hypot(*c)
            d = max(_dev(Hc[s], c), _dev(Hc[s + 1], c))
            short = L < max(SHORT, max(W[s], W[s + 1]) / 4)
            if short or d > TWIST:
                score = (1 if short else 0, d if not short else -L)
                if worst is None or score > worst[0]:
                    worst = (score, s)
        if worst is None:
            return Q, W, Hc
        s = worst[1]
        if Hk is not None and worst[0][0] == 0:   # twisted, H kept: the worse end's heading becomes its own
            c = Q[s + 1] - Q[s]                   # bisector (the chord at an end) if that's another
            p = s if _dev(Hk[s], c) >= _dev(Hk[s + 1], c) else s + 1
            hb = headings(Q)[p]
            if _dev(hb, Hk[p]) > 1e-3 and _dev(hb, c) <= TWIST:
                Hk[p] = hb
                continue
        inner = [p for p in (s, s + 1) if 0 < p < len(Q) - 1]

        def turn(p):
            return _dev(_unit(Q[p] - Q[p - 1]), Q[p + 1] - Q[p])
        p = max(inner, key=lambda p: (turn(p), -p))
        Q, W = np.delete(Q, p, 0), np.delete(W, p)
        if Hk is not None:
            Hk = np.delete(Hk, p, 0)


def _fold(Q, W, H, nt=65):
    """Per segment, the least of the Bezier's radius / (w / 2) (the game's strip curve, chord x TANGENT handles):
    under 1 the inner edge folds. A chord under 2 x AMIN is drawn straight (inf)."""
    out = np.full(len(Q) - 1, np.inf)
    t = np.linspace(0.0, 1.0, nt)[:, None]
    u = 1 - t
    for s in range(len(Q) - 1):
        L = math.hypot(*(Q[s + 1] - Q[s]))
        if L < 2 * AMIN:
            continue
        c0, c3 = np.asarray(Q[s], float), np.asarray(Q[s + 1], float)
        c1, c2 = c0 + TANGENT * L * np.asarray(H[s]), c3 - TANGENT * L * np.asarray(H[s + 1])
        d1 = 3 * u * u * (c1 - c0) + 6 * u * t * (c2 - c1) + 3 * t * t * (c3 - c2)
        d2 = 6 * u * (c2 - 2 * c1 + c0) + 6 * t * (c3 - 2 * c2 + c1)
        cr = np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0])
        sp = np.hypot(d1[:, 0], d1[:, 1])
        R = np.where(cr > 1e-9, sp ** 3 / np.maximum(cr, 1e-12), np.inf)
        w = W[s] + (W[s + 1] - W[s]) * t[:, 0]
        out[s] = float((R / np.maximum(w / 2, 1e-9)).min())
    return out


def _badness(Q, W, H):
    """Per segment, how badly it folds (0: not at all): its Bezier radius under w / 2, or its drawn side edges
    running backward more than FOLD_BACK m."""
    r = _fold(Q, W, H)
    b = _drawn_back(Q, W, H)
    return np.maximum(0.0, 1.0 - r) * 10 + np.where(b > FOLD_BACK, np.minimum(b, 50.0), 0.0)


def _cap_fold(Q, W, H, narrow=True):
    """(Q, W, H) with no folding segment: first by the Bezier's radius (under w / 2), then by the drawn mesh
    (_badness). A strip's end heading turns back toward its chord, by halves; then an interior point of a folding
    segment goes, while that helps; then (narrow) the folding segments' widths narrow (to no less than MIN_W, and
    below it only while the drawn mesh would still fold)."""
    Q, W, H = np.array(Q, float), np.array(W, float), np.array(H, float)
    Q0, ids = Q.copy(), list(range(len(Q)))
    for drawn in (False, True):
        bads = (lambda Q, W, H: _badness(Q, W, H)) if drawn else (lambda Q, W, H: 1.0 - _fold(Q, W, H))
        for p, nb in ((0, 1), (len(Q) - 1, len(Q) - 2)):
            ch = np.array(_unit(Q[p] - Q[nb] if p else Q[nb] - Q[p]))
            s = min(p, nb)
            for _ in range(5 if not drawn else 6):
                if (bads(Q, W, H) if drawn else bads(Q[s:s + 2], W[s:s + 2], H[s:s + 2]))[s if drawn else 0] <= 0:
                    break
                H[p] = _unit(H[p] + ch)
        while len(Q) > 2:
            r = bads(Q, W, H)
            bad = np.nonzero(r > 0)[0]
            if not len(bad):
                break
            best = None
            for p in (sorted({p for s in bad for p in (s, s + 1)}) if drawn else [p for s in bad for p in (s, s + 1)]):
                if not 0 < p < len(Q) - 1:
                    continue
                Q2, W2, H2 = np.delete(Q, p, 0), np.delete(W, p), np.delete(H, p, 0)
                if drawn:
                    gain = float(r.sum() - bads(Q2, W2, H2).sum())
                else:           # the Bezier: the radius ratio of the segment that replaces the two
                    gain = float(r[max(0, p - 1):p + 1].max() - bads(Q2[p - 1:p + 1], W2[p - 1:p + 1],
                                                                       H2[p - 1:p + 1])[0]) - 0.05
                if not (gain > (1e-3 if drawn else 0.0) and (best is None or gain > best[0])):
                    continue
                L = math.hypot(*(Q2[p] - Q2[p - 1]))      # the points it passed stay near the new curve
                B, _ = bezier(Q2[p - 1], H2[p - 1], Q2[p], H2[p], max(8, int(math.ceil(L / 4.0))))
                if _seg_dist(Q0[ids[p - 1] + 1:ids[p + 1]], B).max() <= max(EPS_POS_MAX, 0.1 * float(W[p])):
                    best = (gain, p)
            if best is None:
                break
            p = best[1]
            Q, W, H = np.delete(Q, p, 0), np.delete(W, p), np.delete(H, p, 0)
            del ids[p]
        if not narrow:
            continue
        for it in range(60 if drawn else 8):
            r = bads(Q, W, H)
            bad = np.nonzero(r > 0)[0]
            if not len(bad):
                break
            for s in bad:
                f = 0.95 if drawn else (1.0 - float(r[s])) * 0.98
                for p in (s, s + 1):
                    W[p] = max(min(W[p], MIN_W) if it < 30 else 1.0, W[p] * f)
    return Q, W, H


def _edge_clip(P, W, H, lo=0.0, hi=float(MAP), square=False):
    """A strip's points, widths and headings moved in so its mesh stays inside DV's square (the pack's tiles start
    at DV 0 and run past 16,384): an end past the edge comes back along its chord (a segment wholly past it goes),
    and with square its heading turns square to that edge (as far as TWIST off the chord), its row along the edge;
    a point whose row still reaches out narrows from that side, or, when its row runs along the edge, steps back
    along its heading; a segment whose curve bulges out narrows. (P, W, H), or None when under 1 m of strip, or a
    width under 1 m, is left."""
    P, W, H = np.array(P, float), np.array(W, float), np.array(H, float)
    for e in (0, 1):
        while len(P) >= 2:
            p, nb = (0, 1) if e == 0 else (len(P) - 1, len(P) - 2)
            out = (P[p] < lo) | (P[p] > hi)
            if not out.any():
                break
            c = _clip(P[nb], P[p], lo, hi)
            if c is None:
                P, W, H = np.delete(P, p, 0), np.delete(W, p), np.delete(H, p, 0)
                continue
            if square:
                k = int(np.argmax(np.maximum(lo - P[p], P[p] - hi)))
                want = np.zeros(2)
                want[k] = 1.0 if P[p][k] > hi else -1.0
                ch = np.array(_unit(P[p] - P[nb]))
                if _dev(want, ch) > TWIST:
                    a = math.radians(TWIST) * (1.0 if ch[0] * want[1] - ch[1] * want[0] > 0 else -1.0)
                    want = np.array([ch[0] * math.cos(a) - ch[1] * math.sin(a), ch[0] * math.sin(a) + ch[1] * math.cos(a)])
                H[p] = want if p else -want
            P[p] = c[1]
            break
    if len(P) < 2:
        return None
    for _ in range(6):
        moved = False
        R = np.stack([H[:, 1], -H[:, 0]], 1)
        for p in range(len(P)):
            end = p in (0, len(P) - 1)
            for sg in (-1.0, 1.0):
                for k in (0, 1):
                    c = P[p] + sg * R[p] * W[p] / 2
                    e = max(lo - c[k], c[k] - hi)
                    if e <= 1e-6:
                        continue
                    moved = True
                    out = 1.0 if c[k] > hi else -1.0
                    if abs(R[p][k]) > 0.3 and not (end and abs(H[p][k]) > 0.3):
                        dw = min(W[p], e / abs(R[p][k]) + 0.01)
                        P[p] = P[p] - sg * R[p] * dw / 2
                        W[p] -= dw
                    else:
                        P[p] = P[p] - H[p] * (out * (e + 0.01) / H[p][k])
        if not moved:
            break
    if (W < 1.0).any() or np.hypot(*np.diff(P, axis=0).T).sum() < 1.0:
        return None
    # a curved segment can bulge past its points' rows: narrow it by what its own drawn mesh reaches out
    if (P.min(0) - W.max() < lo).any() or (P.max(0) + W.max() > hi).any():
        for _ in range(8):
            moved = False
            for s, (Lp, Rp) in enumerate(_drawn_rows(P, W, H)):
                e = max(float(lo - min(Lp.min(), Rp.min())), float(max(Lp.max(), Rp.max()) - hi))
                if e > 1e-3:
                    W[s:s + 2] -= 2 * e + 0.02
                    moved = True
            if not moved:
                break
        if (W < 1.0).any():
            return None
    return P, W, H


def _footprint(P, R, own, wet):
    """Per point of a dense line P (DV m): the wet analysis cells within R of it, and those no strip owns; and the
    share of the wet cells within R of any point that strips own."""
    C, n = float(CELL), own.shape[0]
    rc = np.ceil(R / C).astype(int) + 1
    ci, cj = (P[:, 1] // C).astype(int), (P[:, 0] // C).astype(int)
    i0, i1 = max(0, int((ci - rc).min())), min(n, int((ci + rc).max()) + 1)
    j0, j1 = max(0, int((cj - rc).min())), min(n, int((cj + rc).max()) + 1)
    if i1 <= i0 or j1 <= j0:
        return np.zeros(len(P)), np.zeros(len(P)), 1.0
    U = np.zeros((i1 - i0, j1 - j0), bool)
    W, F = wet[i0:i1, j0:j1], own[i0:i1, j0:j1] < 0
    tot, fr = np.zeros(len(P)), np.zeros(len(P))
    for k in range(len(P)):
        a0, a1 = max(i0, ci[k] - rc[k]), min(i1, ci[k] + rc[k] + 1)
        b0, b1 = max(j0, cj[k] - rc[k]), min(j1, cj[k] + rc[k] + 1)
        if a1 <= a0 or b1 <= b0:
            continue
        zc = C * np.arange(a0, a1) + (C - 1) / 2 - P[k, 1]
        xc = C * np.arange(b0, b1) + (C - 1) / 2 - P[k, 0]
        m = (zc[:, None] ** 2 + xc[None, :] ** 2 <= R[k] ** 2) & W[a0 - i0:a1 - i0, b0 - j0:b1 - j0]
        tot[k] = m.sum()
        fr[k] = (m & F[a0 - i0:a1 - i0, b0 - j0:b1 - j0]).sum()
        U[a0 - i0:a1 - i0, b0 - j0:b1 - j0] |= m
    u = int(U.sum())
    return tot, fr, (1.0 - float((U & F).sum()) / u) if u else 1.0


def _cells(o, n, wet=None):
    """Flat indices of the analysis cells whose centres a strip's mesh covers (and wet, if given)."""
    C = float(CELL)
    T = triangles(o)
    if not len(T):
        return np.zeros(0, np.int64)
    mn, mx = T.min(axis=(0, 1)) - np.array(OFFSET), T.max(axis=(0, 1)) - np.array(OFFSET)
    j0, i0 = max(0, int(math.floor((mn[0] - (C - 1) / 2) / C))), max(0, int(math.floor((mn[1] - (C - 1) / 2) / C)))
    j1, i1 = min(n - 1, int(math.ceil((mx[0] - (C - 1) / 2) / C))), min(n - 1, int(math.ceil((mx[1] - (C - 1) / 2) / C)))
    if j1 < j0 or i1 < i0:
        return np.zeros(0, np.int64)
    cen = lambda i: C * i + (C - 1) / 2.0
    m = coverage_mask((cen(j0) + OFFSET[0], cen(i0) + OFFSET[1], cen(j1) + OFFSET[0], cen(i1) + OFFSET[1]),
                      (i1 - i0 + 1, j1 - j0 + 1), [o])
    if wet is not None:
        m &= wet[i0:i1 + 1, j0:j1 + 1]
    ii, jj = np.nonzero(m)
    return (ii + i0).astype(np.int64) * n + (jj + j0)


def _stamp(own, o, q):
    """own: the first strip over each analysis cell; strip q takes the cells it covers that none has."""
    f = _cells(o, own.shape[0])
    v = own.ravel()
    f = f[v[f] < 0]
    v[f] = q


def _inside(G, T):
    """Which of the points G (game x, z) lie on triangles T."""
    a, b, c = T[None, :, 0], T[None, :, 1], T[None, :, 2]
    g = G[:, None, :]
    area = (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0])
    sg = np.where(area >= 0, 1.0, -1.0)
    e = [((q[..., 0] - p[..., 0]) * (g[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (g[..., 0] - p[..., 0])) * sg
         for p, q in ((a, b), (b, c), (c, a))]
    return ((e[0] >= 0) & (e[1] >= 0) & (e[2] >= 0) & (np.abs(area) > 1e-9)).any(1)


def _outline(T):
    """A strip mesh's outline as segments (S x 2 x 2): both sides and both end rows."""
    Lp = np.concatenate([T[:1, 0], T[0::2, 1]])
    Rp = np.concatenate([T[1:2, 2], T[0::2, 2]])
    seg = [np.stack([Lp[:-1], Lp[1:]], 1), np.stack([Rp[:-1], Rp[1:]], 1),
           np.array([[Lp[0], Rp[0]], [Lp[-1], Rp[-1]]])]
    return np.concatenate(seg)


def _meet(p, h, s_hit, own, objs, n):
    """Where the ray from DV point p along unit h first enters a placed strip near s_hit m: (s, the unit normal of
    that strip's edge there, pointing in, the strip's index), or None."""
    C = float(CELL)
    i, j = int((p[1] + h[1] * s_hit) // C), int((p[0] + h[0] * s_hit) // C)
    near = own[max(0, i - 2):i + 3, max(0, j - 2):j + 3]
    cand = sorted({int(v) for v in near.ravel() if v >= 0})
    if not cand:
        return None
    S = np.arange(-6.0, s_hit + C + 1e-9, 0.25)
    G = p[None] + h[None] * S[:, None] + np.array(OFFSET)
    ins = np.zeros(len(S), bool)
    who = np.full(len(S), -1)
    for q in cand:
        m = _inside(G, triangles(objs[q])) & ~ins
        who[m] = q
        ins |= m
    if not ins.any():
        return None
    k = int(np.argmax(ins))
    if k == 0:
        return None
    q = int(who[k])
    g = (G[k] + G[max(0, k - 1)]) / 2
    seg = _outline(triangles(objs[q]))
    a, b = seg[:, 0], seg[:, 1]
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-12)
    t = np.clip(((g - a) * ab).sum(1) / L2, 0, 1)
    d = np.hypot(*(a + t[:, None] * ab - g).T)
    d[L2 < 1e-6] = np.inf
    e = ab[int(np.argmin(d))]
    nrm = np.array(_unit((e[1], -e[0])))
    if float(nrm @ h) < 0:
        nrm = -nrm
    return float((S[k] + S[max(0, k - 1)]) / 2), nrm, q


# ---------------------------------------------------------------------------------------------------- the strips

def _build(dv_ground, width=WIDTH, margin=MARGIN, y_offset=Y_OFFSET, wet=None, log=None):
    """(objects, info, grids): info has one dict an object (kind open | patch | channel, k, m: length, meets: the
    strips its ends meet), grids {"wet": the analysis cells' water}."""
    t0 = time.time()
    say = log or (lambda *a: None)
    C = float(CELL)
    if wet is None:
        wet = _grids(dv_ground)
    lab, sizes = label(wet)
    keep = sizes * C * C >= MIN_AREA
    keep[0] = False
    wet = keep[lab]
    n = wet.shape[0]
    cen = lambda i: C * np.asarray(i, float) + (C - 1) / 2.0     # DV m of a cell centre
    kd = int(math.ceil(RB / C)) + 2
    dl = dist(~wet, kd) * C                        # m from a wet cell's centre to the nearest land cell's
    core = wet & (dl >= RB)
    basin = wet & (dist(core, kd) * C <= RB)
    chan = wet & ~basin
    say("water: %.2f km2 (pieces of %d m2 and more), open %.2f, channels %.2f; %.0f s"
        % (wet.sum() * C * C / 1e6, MIN_AREA, basin.sum() * C * C / 1e6, chan.sum() * C * C / 1e6, time.time() - t0))
    objs, info = [], []
    # ---- open water: rows along each basin's main axis, over the basin and the water within GROW m of it
    blab, bsz = label(basin)
    grown = blab.copy()
    for _ in range(int(GROW // C)):
        g = grown.copy()
        for sl_to, sl_from in (((slice(1, None), slice(None)), (slice(None, -1), slice(None))),
                               ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
                               ((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                               ((slice(None), slice(None, -1)), (slice(None), slice(1, None)))):
            np.maximum(g[sl_to], grown[sl_from], out=g[sl_to])
        grown = np.where(wet & (grown == 0), g, grown)
    order = np.argsort(grown.ravel(), kind="stable")
    bounds = np.searchsorted(grown.ravel()[order], np.arange(len(bsz) + 1))
    for b in range(1, len(bsz)):
        cells = order[bounds[b]:bounds[b + 1]]
        zz, xx = np.divmod(cells, n)
        _, parts, (mx, mz, ux, uz, vx, vz), ang, pca = _plan(cen(xx), cen(zz), width, margin, rows_only=True)
        for vc, a, e, _, r in parts:
            p0 = (mx + a * ux + vc * vx, mz + a * uz + vc * vz)
            p1 = (mx + e * ux + vc * vx, mz + e * uz + vc * vz)
            c = _clip(p0, p1)
            if c is None:
                continue
            h = _unit(np.subtract(c[1], c[0]))
            r_ = _edge_clip(c, [width, width], [h, h])
            if r_ is None:
                continue
            P = r_[0]
            objs.append(river(*r_, y_offset))
            info.append({"kind": "open", "basin": b, "row": r, "k": 1, "m": float(np.hypot(*(P[1] - P[0]))),
                         "axis": round(math.degrees(ang) % 180, 1), "pca": round(math.degrees(pca) % 180, 1)})
    # the channels are the water the rows leave
    lattice = (cen(0) + OFFSET[0], cen(0) + OFFSET[1], cen(n - 1) + OFFSET[0], cen(n - 1) + OFFSET[1])
    chan = wet & ~coverage_mask(lattice, n, objs)
    n_open = len(objs)
    say("water: %d basins, %d open strips, %.1f km; %.0f s" % (len(bsz) - 1, n_open,
                                                            sum(i["m"] for i in info) / 1000, time.time() - t0))
    # ---- each piece the rows leave: a centre line (thinned at 8 m), or, when it is small and compact or thins to
    # nothing (Zhang-Suen erases a blob's last 2 x 2), straight strips as wide as the piece (rows of WIDTH if wider)
    cl4, cs4 = label(chan)
    o4 = np.argsort(cl4.ravel(), kind="stable")
    b4 = np.searchsorted(cl4.ravel()[o4], np.arange(len(cs4) + 1))
    m8 = n // SKC
    dl8 = dl[:m8 * SKC, :m8 * SKC].reshape(m8, SKC, m8, SKC).max(axis=(1, 3))
    sk = np.zeros((m8, m8), bool)             # the pieces' skeletons, on the 8 m grid
    npatch = 0

    def patch(pl, kind="patch"):
        nonlocal npatch
        _, parts, (mx, mz, ux, uz, vx, vz) = pl[:3]
        for vc, a_, e_, w_, _ in parts:
            cc = _clip((mx + a_ * ux + vc * vx, mz + a_ * uz + vc * vz), (mx + e_ * ux + vc * vx, mz + e_ * uz + vc * vz))
            if cc is None:
                continue
            h = _unit(np.subtract(cc[1], cc[0]))
            r_ = _edge_clip(cc, [w_, w_], [h, h])
            if r_ is None:
                continue
            P = r_[0]
            objs.append(river(*r_, y_offset))
            info.append({"kind": kind, "k": 1, "m": float(np.hypot(*(P[1] - P[0])))})
            npatch += 1

    for c in range(1, len(cs4)):
        cells = o4[b4[c]:b4[c + 1]]
        zz, xx = np.divmod(cells, n)
        area = len(cells) * C * C
        zb0, zb1, xb0, xb1 = int(zz.min()), int(zz.max()) + 1, int(xx.min()), int(xx.max()) + 1
        mk = np.pad(cl4[zb0:zb1, xb0:xb1] == c, 1)
        perim = C * float((mk[1:-1, 1:-1] & ~mk[:-2, 1:-1]).sum() + (mk[1:-1, 1:-1] & ~mk[2:, 1:-1]).sum()
                          + (mk[1:-1, 1:-1] & ~mk[1:-1, :-2]).sum() + (mk[1:-1, 1:-1] & ~mk[1:-1, 2:]).sum())
        pl = _plan(cen(xx), cen(zz), width, margin)
        if pl[0] <= ROWS_FACTOR * (area + margin * perim):    # straight strips cover it about as tightly
            patch(pl)
            continue
        z0, z1 = zb0 // SKC, (zb1 - 1) // SKC + 1
        x0, x1 = xb0 // SKC, (xb1 - 1) // SKC + 1
        m4 = cl4[z0 * SKC:z1 * SKC, x0 * SKC:x1 * SKC] == c
        sub = m4.reshape(z1 - z0, SKC, x1 - x0, SKC).any(axis=(1, 3))
        t = thin(sub) if sub.sum() > 1 else sub
        if t.sum() < 3:
            patch(pl)
            continue
        sk[z0:z1, x0:x1] |= t
    edges, ncl = graph(sk)
    C8 = C * SKC
    cen8 = lambda i: C8 * np.asarray(i, float) + (C8 - 1) / 2.0
    shore = lambda p: max(C / 2, float(dl8[p]) - C / 2)          # m from a skeleton pixel to the shore

    def deg():
        d = [0] * ncl
        for e in edges:
            for c in e[:2]:
                if c is not None:
                    d[c] += 1
        return d

    def plen(path):
        q = np.array(path, float)
        return float(np.hypot(*np.diff(q, axis=0).T).sum()) * C8 if len(q) > 1 else 0.0

    changed = True
    while changed:
        changed = False
        d = deg()
        for e in list(edges):     # spurs: a branch whose water the junction's strip covers (tip + its shore within)
            a, b, path = e
            fa, fb = a is None or d[a] == 1, b is None or d[b] == 1
            if fa == fb:
                continue
            jn, tip = (path[-1], path[0]) if fa else (path[0], path[-1])
            if plen(path) + shore(tip) < shore(jn) + margin:
                edges.remove(e)
                changed = True
                d = deg()
        d = deg()
        for c in range(ncl):                      # join the two lines at a cluster that only they meet
            if d[c] != 2:
                continue
            ends = [(i, s) for i, e in enumerate(edges) for s in (0, 1) if e[s] == c]
            if len(ends) != 2 or ends[0][0] == ends[1][0]:
                continue
            (i, si), (j, sj) = ends
            ei, ej = edges[i], edges[j]
            pi = ei[2] if si == 1 else ei[2][::-1]
            pj = ej[2] if sj == 0 else ej[2][::-1]
            na = ei[0] if si == 1 else ei[1]
            nb = ej[1] if sj == 0 else ej[0]
            edges[i] = [na, nb, pi + pj[1:] if pi[-1] == pj[0] else pi + pj]
            edges.pop(j)
            changed = True
            d = deg()
    # every line: smooth the 8 m line over half its width and hold each width to the widest within a quarter width,
    # keeping the ends; the fit tolerances grow with the width
    lines = []
    for a, b, path in edges:
        if len(path) < 2:
            continue
        pix = np.array(path)
        P = np.stack([cen8(pix[:, 1]), cen8(pix[:, 0])], 1)
        Wd = np.array([2 * shore(tuple(p)) + 2 * margin for p in pix])
        Wd = np.maximum(Wd, MIN_W)
        wm = float(np.median(Wd))
        hw = max(2, int(round(wm / 2 / C8 / 2)))
        if len(P) > 2 * hw + 1:
            ker = np.ones(2 * hw + 1) / (2 * hw + 1)
            Ps = P.copy()
            for k in (0, 1):
                Ps[hw:-hw, k] = np.convolve(P[:, k], ker, mode="valid")
            for q in range(1, hw):                # taper the window to the ends
                Ps[q] = P[:2 * q + 1].mean(0)
                Ps[-1 - q] = P[-2 * q - 1:].mean(0)
            P = Ps
        qw = max(1, int(round(wm / 4 / C8)))
        Wp = np.pad(Wd, qw, mode="edge")
        Wd = np.max(np.stack([Wp[q:q + len(Wd)] for q in range(2 * qw + 1)]), axis=0)
        lines.append((wm, float(np.hypot(*np.diff(P, axis=0).T).sum()), len(lines), P, Wd))
    # widest first (then longest): a line meets the strips placed before it (the rows, the small pieces' strips, the
    # wider lines) end to end: its dense line loses the points those cover, and each end runs on to the shore +
    # margin, or to MEET m into a placed strip, the end square to that strip's edge where it may turn so far
    lines.sort(key=lambda t: (-t[0], -t[1], t[2]))
    own = np.full((n, n), -1, np.int32)          # the first placed strip over each analysis cell's centre
    for q, o in enumerate(objs):
        _stamp(own, o, q)
    nch = nskip = nmeet = nfoot = 0
    meets = {}
    for wm, _, _, P, Wd in lines:
        # it loses the ends the placed strips cover along the middle; a line they cover all along keeps the part
        # where they leave over FOOT_TRIM of its footprint free (the water within its shore distance of a point), and
        # goes when they cover FOOT of the whole footprint, or no point has that much free
        ci = np.clip((P[:, 1] // C).astype(int), 0, n - 1)
        cj = np.clip((P[:, 0] // C).astype(int), 0, n - 1)
        free = own[ci, cj] < 0
        if free.sum() < 2 or len(free) - int(np.argmax(free[::-1])) - int(np.argmax(free)) < 2:
            tot, fr, share = _footprint(P, np.maximum(Wd / 2 - margin, C / 2), own, wet)
            free = fr > FOOT_TRIM * np.maximum(tot, 1)
            if share >= FOOT or not free.any():
                nskip += 1
                continue
            nfoot += 1
        a_, b_ = int(np.argmax(free)), len(free) - int(np.argmax(free[::-1]))
        a_, b_ = min(a_, max(0, b_ - 2)), max(b_, min(len(free), a_ + 2))      # 2 points at least
        P, Wd = P[a_:b_], Wd[a_:b_]
        eps_p = max(EPS_POS, min(EPS_POS_MAX, 0.03 * wm))
        eps_w = max(EPS_W, min(EPS_W_MAX, 0.06 * wm))
        idx = fit_line(P, Wd, eps_p, eps_w, MAX_SEG if wm <= width else 1.5 * MAX_SEG)
        Q, Wq = P[idx].copy(), Wd[idx].copy()
        if len(Q) < 2 or np.hypot(*(Q[-1] - Q[0])) < 1e-6 and len(Q) == 2:
            continue
        Hend = [None, None]
        met = [None, None]
        loop = len(Q) > 3 and math.hypot(*(Q[0] - Q[-1])) < 2 * C8      # a closed loop: its ends join, unextended
        if loop:
            Q[0] = Q[-1] = (Q[0] + Q[-1]) / 2
            Hend = [np.array(_unit(Q[1] - Q[-2]))] * 2
        for e, (end, nxt) in enumerate(() if loop else ((0, 1), (len(Q) - 1, len(Q) - 2))):
            h = np.array(_unit(Q[end] - Q[nxt]))
            cap = Wq[end] / 2 + margin
            L, hn = cap, None
            for s_ in np.arange(1.0, cap + 1.0, 1.0):
                x, z = Q[end][0] + h[0] * s_, Q[end][1] + h[1] * s_
                i, j = int(z // C), int(x // C)
                if not (0 <= i < n and 0 <= j < n) or not wet[i, j]:
                    L = min(s_ + margin, cap)
                    break
                if own[i, j] >= 0:
                    hit = _meet(Q[end], h, s_, own, objs, n)
                    if hit is not None:
                        L, hn, met[e] = hit[0] + MEET, hit[1], hit[2]
                    else:
                        L = s_
                    break
            Q[end] = Q[end] + h * L
            if hn is not None:
                ang = math.atan2(h[0] * hn[1] - h[1] * hn[0], float(h @ hn))
                ang = max(-math.radians(TURN), min(math.radians(TURN), ang))
                c, s = math.cos(ang), math.sin(ang)
                hr = np.array([h[0] * c - h[1] * s, h[0] * s + h[1] * c])
                Hend[e] = -hr if end == 0 else hr
                nmeet += 1
        Q, Wq, H = _tidy(Q, Wq, Hend)
        if Q is None:
            continue
        Q, Wq, H = _cap_fold(Q, Wq, H, narrow=False)    # the strips split from it narrow if they must
        placed = []
        for Ps, Ws, Hs, k in _split(Q, Wq, H, width, margin):
            Ps, Ws, Hs = _tidy(Ps, Ws, [Hs[0], Hs[-1]], Hs)
            if Ps is None:
                continue
            Ps, Ws, Hs = _cap_fold(Ps, Ws, Hs)
            r_ = _edge_clip(Ps, Ws, Hs, square=True)
            if r_ is None:
                continue
            Ps, Ws, Hs = _tidy(r_[0], r_[1], [r_[2][0], r_[2][-1]], r_[2])
            for _ in range(4):                     # a fold the edge left, until both hold
                r_ = None if Ps is None else _edge_clip(*_cap_fold(Ps, Ws, Hs))
                if r_ is None or not (_badness(*r_) > 0).any():
                    break
                Ps, Ws, Hs = r_
            if r_ is None:
                continue
            Ps, Ws, Hs = r_
            objs.append(river(Ps, Ws, Hs, y_offset))
            info.append({"kind": "channel", "line": nch, "k": k, "m": float(np.hypot(*np.diff(Ps, axis=0).T).sum())})
            placed.append(len(objs) - 1)
        for q in placed:
            _stamp(own, objs[q], q)
            meets[q] = [m for m in met if m is not None]
        nch += 1
    say("water: %d small pieces, %d channel lines (%d of them covered along the middle only, %d covered already), "
        "%d ends meet a strip, %d channel strips, %.1f km; %.0f s" % (npatch, nch, nfoot, nskip, nmeet,
                                                                   len(objs) - n_open - npatch,
                             sum(i["m"] for i in info[n_open:]) / 1000, time.time() - t0))
    # ---- drop channel and patch strips whose water the others cover (shortest first), but not one another meets
    owners = {m for v in meets.values() for m in v}
    drop = set()
    if REDUNDANT > 0:
        cells = []
        cnt = np.zeros((n, n), np.int16)
        for o in objs:
            f = _cells(o, n, wet)
            cells.append(f)
            np.add.at(cnt.ravel(), f, 1)
        cand = [q for q in range(n_open, len(objs)) if q not in owners]
        cand.sort(key=lambda q: (len(cells[q]), q))
        for q in cand:
            f = cells[q]
            uniq = int((cnt.ravel()[f] == 1).sum())
            if uniq * C * C < REDUNDANT_M2 or uniq < REDUNDANT * len(f):
                np.subtract.at(cnt.ravel(), f, 1)
                drop.add(q)
        say("water: %d strips dropped as covered by others; %.0f s" % (len(drop), time.time() - t0))
    for q, f in enumerate(info):
        f["meets"] = [objs[m] for m in meets.get(q, [])]
    for q in drop:
        _forget(objs[q])
    objs[:] = [o for q, o in enumerate(objs) if q not in drop]
    info[:] = [f for q, f in enumerate(info) if q not in drop]
    # ---- the water left: each piece of FILL_M2 and more gets straight strips (_fill_plan), FILL_MARGIN m past it
    gl, gs = label(wet & ~coverage_mask(lattice, n, objs))
    go = np.argsort(gl.ravel(), kind="stable")
    gb = np.searchsorted(gl.ravel()[go], np.arange(len(gs) + 1))
    nfill = len(objs)
    for c in range(1, len(gs)):
        if gs[c] * C * C >= FILL_M2:
            zz, xx = np.divmod(go[gb[c]:gb[c + 1]], n)
            for pl in _fill_plan(cen(xx), cen(zz), width, FILL_MARGIN):
                patch(pl, "fill")
    say("water: %d strips over the water left; %.0f s" % (len(objs) - nfill, time.time() - t0))
    return objs, info, {"wet": wet}


def strips(dv_ground, width=WIDTH, margin=MARGIN, y_offset=Y_OFFSET):
    """Every water strip as Map.json `river` objects (see the module docstring)."""
    return _build(dv_ground, width, margin, y_offset)[0]


def _harbor(objs, info, grids, width=WIDTH, margin=MARGIN, y_offset=Y_OFFSET):
    C = float(CELL)
    hb = np.array(HB) + np.array(OFFSET)
    geo = [_points(o) for o in objs]
    # 3 neighbouring rows of one basin, each one strip, the middle one nearest the Harbor
    rows = {}
    for i, f in enumerate(info):
        if f["kind"] == "open":
            rows.setdefault((f["basin"], f["row"]), []).append(i)
    best = None
    for (b, r), ii in sorted(rows.items()):
        trip = [rows.get((b, r + q)) for q in (-1, 0, 1)]
        if any(t is None or len(t) != 1 for t in trip):
            continue
        P = geo[ii[0]][0]
        d = float(_seg_dist(hb[None], P)[0])
        if min(info[t[0]]["m"] for t in trip) < 300:
            continue
        if best is None or d < best[0]:
            best = (d, [t[0] for t in trip])
    out = [objs[i] for i in best[1]] if best else []
    oinf = [info[i] for i in best[1]] if best else []
    # one 250 m strip, split: a gentle 3-point curve over the nearest water where a 250 m strip fits, clear of the rows
    wet = grids["wet"]
    dl = dist(~wet, int(math.ceil(160 / C)) + 2) * C
    ok = wet & (dl >= 125 + margin + 8)
    zz, xx = np.nonzero(ok)
    X, Z = C * xx + (C - 1) / 2 + OFFSET[0], C * zz + (C - 1) / 2 + OFFSET[1]
    rowsP = [geo[i][0] for i in (best[1] if best else [])]
    clear = np.ones(len(X), bool)
    for P in rowsP:
        clear &= _seg_dist(np.stack([X, Z], 1), P) > width / 2 + 125 + 30
    pick = None
    for k in np.argsort((X - hb[0]) ** 2 + (Z - hb[1]) ** 2, kind="stable"):
        if not clear[k]:
            continue
        c = np.array([X[k], Z[k]])
        # the first of 12 headings, 15 degrees apart, along which 150 m each way stays in such water
        for ang in range(0, 180, 15):
            h = np.array([math.sin(math.radians(ang)), math.cos(math.radians(ang))])
            nrm = np.array([h[1], -h[0]])
            Pc = np.array([c - 150 * h, c + 12 * nrm, c + 150 * h])
            samp = Pc[0] + (Pc[2] - Pc[0]) * np.linspace(0, 1, 31)[:, None] - np.array(OFFSET)
            i, j = (samp[:, 1] // C).astype(int), (samp[:, 0] // C).astype(int)
            if ((i >= 0) & (i < wet.shape[0]) & (j >= 0) & (j < wet.shape[1])).all() and ok[i, j].all():
                pick = Pc
                break
        if pick is not None:
            break
    if pick is not None:
        P = pick - np.array(OFFSET)
        H = headings(P)
        for Ps, Ws, Hs, k in _split(P, np.full(3, 250.0), H, width, margin):
            out.append(river(Ps, Ws, Hs, y_offset))
            oinf.append({"kind": "channel", "k": k, "m": float(np.hypot(*np.diff(Ps, axis=0).T).sum())})
    # the nearest channel strip with 3 points or more, not split
    bestc = None
    for i, f in enumerate(info):
        if f["kind"] != "channel" or f["k"] != 1 or len(geo[i][0]) < 3 or f["m"] < 300:
            continue
        d = float(_seg_dist(hb[None], geo[i][0])[0])
        if bestc is None or d < bestc[0]:
            bestc = (d, i)
    if bestc:
        out.append(objs[bestc[1]])
        oinf.append(info[bestc[1]])
    # a junction: the channel strip 100 m or longer nearest the Harbor whose end meets an open row (a river mouth),
    # with that row
    kind = {id(o): f["kind"] for o, f in zip(objs, info)}
    bestj = None
    for i, f in enumerate(info):
        if f["kind"] != "channel" or f["m"] < 100:
            continue
        rows_met = [o for o in f.get("meets", []) if kind.get(id(o)) == "open"]
        if not rows_met:
            continue
        d = float(_seg_dist(hb[None], geo[i][0])[0])
        if bestj is None or d < bestj[0]:
            bestj = (d, i, rows_met[0])
    if bestj:
        for o in (bestj[2], objs[bestj[1]]):
            if not any(o is q for q in out):
                out.append(o)
                oinf.append(info[next(q for q, p in enumerate(objs) if p is o)])
    return out, oinf


def harbor_test(dv_ground, width=WIDTH, margin=MARGIN, y_offset=Y_OFFSET):
    """The Harbor's test strips (see the module docstring)."""
    objs, info, grids = _build(dv_ground, width, margin, y_offset)
    return _harbor(objs, info, grids, width, margin, y_offset)[0]


_OBJECTS = {}


def objects(mode=None, dv_ground=None):
    """The strips for mode, else DVRR_WATER (case aside): off, 0 or empty (the default) [], harbor, all; once a
    process. Any other value raises."""
    mode = (os.environ.get("DVRR_WATER", "") if mode is None else mode).strip().lower()
    if mode in OFF:
        return []
    if mode not in MODES:
        raise ValueError("DVRR_WATER must be one of off/0/(empty)/harbor/all, not %r" % mode)
    if mode not in _OBJECTS:
        objs, info, grids = _build(dv_ground)
        _OBJECTS["all"] = objs
        _OBJECTS["harbor"] = _harbor(objs, info, grids)[0]
    return _OBJECTS[mode]


# ---------------------------------------------------------------------------------------------------- coverage

def _points(o):
    """(points (x, z) game m, widths, unit headings) of a river object, in key order."""
    pos = o["position"]
    items = sorted(o["params"]["points"].items())
    P = np.array([[pos[0] + p["position"][0], pos[2] + p["position"][2]] for _, p in items], float)
    W = np.array([float(p.get("width", o["params"].get("width", 8.0))) for _, p in items])
    H = np.array([[math.sin(math.radians(p["rotation"][1])), math.cos(math.radians(p["rotation"][1]))]
                  for _, p in items])
    return P, W, H


_TRI = {}


def _forget(o):
    """Drop an object's cached mesh."""
    for key in ((id(o), 0.0), (id(o), "rows", 0.0)):
        _TRI.pop(key, None)


def _approximate(c0, c1, c2, c3):
    """The points the game cuts a strip's cubic into, ends
    included: a piece splits at its middle while its chord is over APPROX_MAX m, or while its control polygon is
    APPROX_FLAT times its chord or more and its chord is 2 x AMIN or more, to APPROX_DEPTH levels."""
    out = [c0]

    def rec(a, b, c, d, depth):
        ad = math.hypot(d[0] - a[0], d[1] - a[1])
        if depth <= 0 or (ad <= APPROX_MAX and (ad / 2 < AMIN or math.hypot(b[0] - a[0], b[1] - a[1])
                                                + math.hypot(c[0] - b[0], c[1] - b[1])
                                                + math.hypot(d[0] - c[0], d[1] - c[1]) < APPROX_FLAT * ad)):
            return
        ab, bc, cd = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), ((b[0] + c[0]) / 2, (b[1] + c[1]) / 2), \
            ((c[0] + d[0]) / 2, (c[1] + d[1]) / 2)
        abc, bcd = ((ab[0] + bc[0]) / 2, (ab[1] + bc[1]) / 2), ((bc[0] + cd[0]) / 2, (bc[1] + cd[1]) / 2)
        m = ((abc[0] + bcd[0]) / 2, (abc[1] + bcd[1]) / 2)
        rec(a, ab, abc, m, depth - 1)
        out.append(m)
        rec(m, bcd, cd, d, depth - 1)
    rec(c0, c1, c2, c3, APPROX_DEPTH)
    out.append(c3)
    return out


def _catmull(C):
    """RamSpline's side spline: Catmull-Rom through C (ends repeated), RAM_STEPS samples a gap, C[0] first."""
    m = len(C)
    i = np.arange(m - 1)
    p0, p1, p2, p3 = C[np.maximum(i - 1, 0)], C[i], C[i + 1], C[np.minimum(i + 2, m - 1)]
    t = (np.arange(1, RAM_STEPS + 1) / RAM_STEPS)[None, :, None]
    q = 0.5 * (2 * p1[:, None] + (p2 - p0)[:, None] * t + (2 * p0 - 5 * p1 + 4 * p2 - p3)[:, None] * t * t
               + (-p0 + 3 * p1 - 3 * p2 + p3)[:, None] * t ** 3)
    return np.concatenate([C[:1], q.reshape(-1, 2)])


def _drawn_rows(P, W, H):
    """The rows the game draws for a strip through points P (x, z) with widths W and unit headings H: per segment
    (one RamSpline), the strip's Bezier cut into control points by
    _approximate, each as wide as its width lerped by chord length, its row square to the chord between its two
    neighbours (Catmull-Rom's tangent; an end's own chord), the side edges Catmull-Rom splines through the rows'
    ends; a segment's first row is the one before's last.
    [(left, right)] a segment: the rows' left and right ends (n x 2), in P's frame."""
    P, W, H = (np.asarray(v, float) for v in (P, W, H))
    out, prev = [], None
    for s in range(len(P) - 1):
        a, b = P[s], P[s + 1]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        c = _approximate((a[0], a[1]), (a[0] + TANGENT * L * H[s][0], a[1] + TANGENT * L * H[s][1]),
                         (b[0] - TANGENT * L * H[s + 1][0], b[1] - TANGENT * L * H[s + 1][1]), (b[0], b[1]))
        C = np.array(c, float)
        step = np.hypot(*np.diff(C, axis=0).T)
        C = C[np.concatenate([[True], step > 0])]        # RamSpline drops a repeated point
        acc = np.concatenate([[0.0], np.cumsum(step[step > 0])])
        w = W[s] + (W[s + 1] - W[s]) * (acc / acc[-1] if acc[-1] > 0 else np.zeros(len(acc)))
        m = len(C)
        if m < 2:
            out.append((C.copy(), C.copy()))
            continue
        k = np.arange(m)
        D = C[np.minimum(k + 1, m - 1)] - C[np.maximum(k - 1, 0)]
        D /= np.maximum(np.hypot(D[:, 0], D[:, 1]), 1e-12)[:, None]
        if prev is not None:
            D[0] = prev[2]
        R = np.stack([D[:, 1], -D[:, 0]], 1) * (w / 2)[:, None]
        left, right = _catmull(C - R), _catmull(C + R)
        if prev is not None:
            left[0], right[0] = prev[0][-1], prev[1][-1]
        out.append((left, right))
        prev = (left, right, D[-1])
    return out


def _drawn_back(P, W, H):
    """Per segment, how far (m) a side edge of its drawn mesh runs backward at worst (over one step or several in a
    row), along the way its row centres go: over FOLD_BACK, the mesh folds."""
    out = []
    for left, right in _drawn_rows(P, W, H):
        if len(left) < 2:
            out.append(0.0)
            continue
        f = np.diff((left + right) / 2, axis=0)
        n = np.hypot(f[:, 0], f[:, 1])
        f = np.where(n[:, None] > 1e-9, f / np.maximum(n, 1e-9)[:, None], 0.0)
        b = 0.0
        for E in (left, right):           # the deepest run back: the drawdown of the distance gone
            S = np.concatenate([[0.0], np.cumsum((np.diff(E, axis=0) * f).sum(1))])
            b = max(b, float((np.maximum.accumulate(S) - S).max()))
        out.append(b)
    return np.array(out, float)


def _strip_rows(o, inset=0.0):
    """A river object's drawn rows (game x, z) end to end: (left, right), n x 2 each; inset shrinks them by that much
    on both sides and at the two ends (negative: grows them sideways). Cached while the object lives."""
    key = (id(o), "rows", inset)
    hit = _TRI.get(key)
    if hit is not None and hit[0] is o:
        return hit[1]
    segs = _drawn_rows(*_points(o))
    Lp = np.concatenate([segs[0][0]] + [s[0][1:] for s in segs[1:]]) if segs else np.zeros((0, 2))
    Rp = np.concatenate([segs[0][1]] + [s[1][1:] for s in segs[1:]]) if segs else np.zeros((0, 2))
    if inset != 0 and len(Lp) > 1:
        M, V = (Lp + Rp) / 2, (Rp - Lp) / 2
        h = np.hypot(V[:, 0], V[:, 1])
        V = V * (np.maximum(h - inset, 0.0) / np.maximum(h, 1e-9))[:, None]
        Lp, Rp = M - V, M + V
        if inset > 0:                              # the two ends come in along the centre line
            a = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(M, axis=0).T))])
            if a[-1] <= 2 * inset:
                Lp = Rp = np.zeros((0, 2))
            else:
                cut = np.concatenate([[inset], a[(a > inset) & (a < a[-1] - inset)], [a[-1] - inset]])
                Lp = np.stack([np.interp(cut, a, Lp[:, k]) for k in (0, 1)], 1)
                Rp = np.stack([np.interp(cut, a, Rp[:, k]) for k in (0, 1)], 1)
    _TRI[key] = (o, (Lp, Rp))
    return Lp, Rp


def triangles(o, inset=0.0):
    """The mesh of a river object as triangles (array T x 3 x 2, game x, z), as the game draws it (_drawn_rows):
    two a quad between neighbouring rows, (left k, left k + 1, right k + 1) and (left k, right k + 1, right k).
    Shrunk by inset on both sides and at the two ends (negative: grown sideways). Cached while the object lives
    (the strips _build drops leave the cache)."""
    key = (id(o), inset)
    hit = _TRI.get(key)
    if hit is not None and hit[0] is o:
        return hit[1]
    Lp, Rp = _strip_rows(o, inset)
    if len(Lp) < 2:
        T = np.zeros((0, 3, 2))
    else:
        T = np.stack([np.stack([Lp[:-1], Lp[1:], Rp[1:]], 1), np.stack([Lp[:-1], Rp[1:], Rp[:-1]], 1)], 1)
        T = T.reshape(-1, 3, 2)
    _TRI[key] = (o, T)
    return T


_INDEX = {}


def _edge_index(objs, inset):
    """The outline edges of all the objects' drawn meshes (left side on, the end row, right side back, the start
    row: every unfolded strip winds the same way), as (a, b) (E x 2 each, game x, z), kept for the last few lists."""
    key = (tuple(id(o) for o in objs), float(inset))
    hit = _INDEX.get(key)
    if hit is not None and len(hit[0]) == len(objs) and all(a is b for a, b in zip(hit[0], objs)):
        return hit[1]
    A, B = [], []
    for o in objs:
        if o.get("builtinId") != "river":
            continue
        Lp, Rp = _strip_rows(o, inset)
        if len(Lp) < 2:
            continue
        # grown by 0.1 mm all round: a sample on the outline counts as covered
        V = Rp - Lp
        V = V * (1e-4 / np.maximum(np.hypot(V[:, 0], V[:, 1]), 1e-9))[:, None]
        Lp, Rp = Lp - V, Rp + V
        for k, k2 in ((0, 1), (-1, -2)):
            f = (Lp[k] + Rp[k] - Lp[k2] - Rp[k2]) / 2
            f = f * (1e-4 / max(math.hypot(f[0], f[1]), 1e-9))
            Lp[k], Rp[k] = Lp[k] + f, Rp[k] + f
        ring = np.concatenate([Lp, Rp[::-1]])
        A.append(ring)
        B.append(np.roll(ring, -1, axis=0))
    a = np.concatenate(A) if A else np.zeros((0, 2))
    b = np.concatenate(B) if B else np.zeros((0, 2))
    val = (a, b, np.minimum(a, b), np.maximum(a, b))
    if len(_INDEX) > 4:
        _INDEX.clear()
    _INDEX[key] = (list(objs), val)
    return val


def coverage_mask(tile_bounds, resolution, objects=None, inset=0.0):
    """Where the strips' drawn surface covers the samples of a grid (see the module docstring)."""
    if objects is None:
        objects = globals()["objects"]()
    x0, z0, x1, z1 = (float(v) for v in tile_bounds)
    nz, nx = (resolution, resolution) if np.isscalar(resolution) else (int(resolution[0]), int(resolution[1]))
    dx = (x1 - x0) / (nx - 1) if nx > 1 else 1.0
    dz = (z1 - z0) / (nz - 1) if nz > 1 else 1.0
    a, b, mn, mx = _edge_index(objects, inset)
    lo_x, hi_x, lo_z, hi_z = min(x0, x1), max(x0, x1), min(z0, z1), max(z0, z1)
    sel = (mn[:, 0] <= hi_x) & (mn[:, 1] <= hi_z) & (mx[:, 1] >= lo_z)     # an edge left of the grid still counts
    a, b = a[sel], b[sel]
    # winding numbers, nonzero = covered: each edge adds its z direction to the samples of each row it crosses that
    # lie at or right of the crossing (rows by the half-open rule), then a running sum along x
    ua, va = (a[:, 0] - x0) / dx, (a[:, 1] - z0) / dz
    ub, vb = (b[:, 0] - x0) / dx, (b[:, 1] - z0) / dz
    lo = np.clip(np.ceil(np.minimum(va, vb)), 0, nz).astype(np.int64)
    hi = np.clip(np.ceil(np.maximum(va, vb)), 0, nz).astype(np.int64)        # rows lo .. hi - 1
    cnt = np.maximum(hi - lo, 0)
    M = np.zeros((nz, nx), bool)
    if not cnt.sum():
        return M
    e = np.repeat(np.arange(len(cnt)), cnt)
    j = lo[e] + (np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt))
    u = ua[e] + (j - va[e]) * (ub[e] - ua[e]) / (vb[e] - va[e])
    i = np.clip(np.ceil(u - 1e-9), 0, nx).astype(np.int64)
    d = np.where(vb[e] > va[e], 1, -1).astype(np.int32)
    R = 1024
    for r0 in range(0, nz, R):
        k = (j >= r0) & (j < r0 + R)
        if not k.any():
            continue
        D = np.zeros((min(R, nz - r0), nx + 1), np.int32)
        np.add.at(D, (j[k] - r0, i[k]), d[k])
        M[r0:r0 + R] = np.cumsum(D[:, :nx], axis=1) != 0
    return M


# ---------------------------------------------------------------------------------------------------- the CLI

def segments(objs):
    """RamSplines the objects make: one a pair of neighbouring points."""
    return sum(max(0, len(o["params"]["points"]) - 1) for o in objs)


def _summary(objs, info=None):
    s = {"objects": len(objs), "points": sum(len(o["params"]["points"]) for o in objs), "ramSplines": segments(objs),
         "mapJsonBytes": len(json.dumps({"dv-water-%04d" % i: o for i, o in enumerate(objs)}, separators=(",", ":")))}
    if info is not None:
        by = {}
        for o, f in zip(objs, info):
            k = f["kind"] + ("-split" if f["k"] > 1 else "")
            d = by.setdefault(k, {"objects": 0, "ramSplines": 0, "km": 0.0})
            d["objects"] += 1
            d["ramSplines"] += len(o["params"]["points"]) - 1
            d["km"] = round(d["km"] + f["m"] / 1000, 2)
        s["byKind"] = by
        ws = sorted(max(p["width"] for p in o["params"]["points"].values()) for o, f in zip(objs, info)
                    if f["kind"] == "channel")
        if ws:
            s["channelMaxWidth"] = {"median": ws[len(ws) // 2], "p90": ws[int(len(ws) * 0.9)], "max": ws[-1]}
    return s


def run(out, tiles=None, mode="both", log=print):
    """The CLI's work: writes OUT/water-<set>.json; returns {set: (objects, info)} and the analysis grids."""
    os.makedirs(out, exist_ok=True)
    tiles = tiles or _tiles_path()
    objs, info, grids = _build(tiles, log=log)
    sets = {}
    if mode in ("all", "both"):
        sets["all"] = (objs, info)
    if mode in ("harbor", "both"):
        sets["harbor"] = _harbor(objs, info, grids)
    for name, (ob, inf) in sets.items():
        with open(os.path.join(out, "water-%s.json" % name), "w", encoding="utf-8") as fh:
            json.dump({"objects": ob, "summary": _summary(ob, inf)}, fh, separators=(",", ":"))
        log("%s %s" % (name, json.dumps(_summary(ob, inf))))
    return sets, grids


def main(argv=None):
    ap = argparse.ArgumentParser(description="DV's water as Railroader river builtins, as JSON.")
    ap.add_argument("out")
    ap.add_argument("--tiles", default=None)
    ap.add_argument("--mode", default="both", choices=["all", "harbor", "both"])
    a = ap.parse_args(argv)
    t0 = time.time()
    run(a.out, a.tiles, a.mode, log=lambda m: print(m, flush=True))
    print("done: %.0f s" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
