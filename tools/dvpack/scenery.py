"""Railroader's own buildings at DV's stations, for a whole-map pack: Map.json Prop objects, and the pads terrain.py
flattens and paints under them.

DV's scenes hold no building placements we read, so each yard gets a few of Railroader's stock props where DV has
its station: a roadmaster's office at DV's station office (stations.json 'pos'), a freight house beside the middle
of each of DV's warehouse tracks (stations.json 'warehouse'), and an engine supply house at the yard's loco service
(the pitstop nearest the office, within PITSTOP_NEAR m, one shed a loco service), and a shed at each of DV's garages
for its special vehicles (GARAGE_KITS, GARAGE_PROPS). Each stands parallel to its nearest track, on DV's own flat
ground, moved from its spot (sideways first, then along) to the nearest one where:
- its foundation (the prop's mask: size and radius, from the game's Definitions.json) stays FOUND_CLEAR m from every
  track's centre line, and the ground the game blends round it (+ falloff) TRACK_CLEAR m, outside every core; both
  TT_CLEAR m from a turntable's centre;
- that ground is not under DV's water and varies at most FLAT m (DV's ground; the yard pads are flat);
- it keeps PROP_GAP m from the props placed before it.
A spot that finds no such place within REACH m is left out. Its height is DV's ground under its foundation (the
median); terrain.py flattens the foundation to it, blends it out over the mask's falloff, and never moves a track's
core.

The props are Railroader's (scenery-structures01, 02); nothing of DV's is copied. With RR_DATA (or Railroader's
default Steam folder) readable, a prop the game's Definitions.json doesn't list is left out; without it, all stand.
Deterministic: the same graph and DV data give the same props, in the same order.

API: plan(S, N, segs) -> [prop]; objects(plan) -> {id: Prop DTO}; pads(plan) -> rows terrain.py reads.
"""
import hashlib, json, math, os

import numpy as np

import common
import dvterrain  # noqa: E402  tools/terrain/dvterrain.py

SEA = 110.0
# identifier -> (foundation rectangles in the prop's own frame: centre x, centre z, size x, size z; the mask's
# radius and falloff, m), from scenery-structures01/02's Definitions.json (0.6.3), grown to the building where it
# overhangs its foundation. Each is long along its own z.
PROPS = {
    "rr/roadmaster-office": ([(-0.53, 0.0, 7.0, 14.0)], 0.0, 2.0),
    "rr/freight-house-general": ([(0.0, 6.35, 8.0, 45.0)], 1.0, 4.0),
    "rr/engine-supply-house": ([(0.0, 0.0, 6.0, 26.0)], 0.5, 3.0),
    # its foundation is 6 x 8 m, centred; the building (scenery-structures02's Bundle, mesh Wood-Shaving-Shed, turned
    # -90 deg about x) is 7.68 x 8.23 m, its centre 0.5 m off to -x: the rectangle is the two together
    "rr/wood-shaving-shed": ([(-0.5, 0.0, 7.7, 8.25)], 0.5, 3.0),
}
FOUND_CLEAR = 5.0     # m from a track's centre line to a prop's foundation (its size + radius): a car's half width
                      # (1.6 m) and a man's width more
TRACK_CLEAR = 3.0     # m from a track's centre line to the prop's whole mask (+ falloff): outside every track's core
TT_CLEAR = 22.0       # m from a turntable's centre to a prop's mask
PROP_GAP = 3.0        # m between two props' masks
FLAT = 1.5            # m: the most DV's ground may vary under a prop's mask
DRY = 0.5             # m: a prop's mask stands this far over DV's water at least
REACH = 45.0          # m a prop may move from its spot
# DV's garages for its special vehicles (stations.json garages, by their kit; tools/tables/build.py GARAGE_KITS, which
# puts a found locomotive at each stub's end): each gets a shed beside its stub, the first of GARAGE_PROPS that finds a
# place: an engine supply house, else the small wood shaving shed. One that finds none (the DE6 Slug's stub runs on a
# hillside ledge: no ground within REACH m of it varies under FLAT m) is left out, as any prop is.
GARAGE_KITS = {"DE6_Slug_Garage_kit": "DE6 Slug", "DM1U_Garage_kit": "DM1U", "GarageSmallBob": "Bob",
               "Caboose_Garage_kit": "Caboose"}
GARAGE_PROPS = ["rr/engine-supply-house", "rr/wood-shaving-shed"]
PITSTOP_NEAR = 600.0  # m from the station office to its yard's loco service
PITSTOP_SAME = 200.0  # m: pitstops this near one that already has a shed are the same loco service
RR_DEFAULT = r"C:/Program Files (x86)/Steam/steamapps/common/Railroader/Railroader_Data/StreamingAssets"

_MEMO = {}   # plan()'s props for the default inputs, by _memo_key: gen.py and terrain.build ask for the same plan


def _known():
    """Prop identifiers the game's scenery packs define, or None where its Definitions.json can't be read."""
    base = os.path.join(os.environ.get("RR_DATA") or RR_DEFAULT, "AssetPacks")
    out = set()
    for name in ("scenery-structures00", "scenery-structures01", "scenery-structures02"):
        try:
            with open(os.path.join(base, name, "Definitions.json"), encoding="utf-8-sig") as fh:
                out |= {o.get("identifier") for o in json.load(fh).get("objects", [])}
        except (OSError, ValueError, AttributeError):
            return None
    return out


def _rects(ident, x, z, yaw, grow=0.0):
    """The prop's foundation rectangles in DV world: (centre x, centre z, half x, half z, yaw radians), grown."""
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    return [(x + cx * c + cz * s, z - cx * s + cz * c, sx / 2 + grow, sz / 2 + grow, math.radians(yaw))
            for cx, cz, sx, sz in PROPS[ident][0]]


def rect_distance(px, pz, r):
    """Distance from points to a rotated rectangle (0 inside)."""
    cx, cz, hx, hz, yaw = r
    c, s = math.cos(yaw), math.sin(yaw)
    dx, dz = np.asarray(px) - cx, np.asarray(pz) - cz
    lx, lz = dx * c - dz * s, dx * s + dz * c          # into the rectangle's own frame
    ox, oz = np.maximum(np.abs(lx) - hx, 0.0), np.maximum(np.abs(lz) - hz, 0.0)
    return np.hypot(ox, oz)


def _grid(r, step=2.0):
    """Points over a rotated rectangle, about `step` apart, edges included."""
    cx, cz, hx, hz, yaw = r
    u = np.linspace(-hx, hx, max(2, int(math.ceil(2 * hx / step)) + 1))
    v = np.linspace(-hz, hz, max(2, int(math.ceil(2 * hz / step)) + 1))
    U, V = np.meshgrid(u, v)
    c, s = math.cos(yaw), math.sin(yaw)
    return cx + U * c + V * s, cz - U * s + V * c


class _Tracks:
    """Every selected segment's centre line, 1 m apart, DV x, z and unit tangents, with each point's segment."""

    def __init__(self, S, N, segs):
        P, T, ids = [], [], []
        for sid in segs:
            p, v, _, _ = common.sample(common.curve(N, S[sid]), 1.0)
            P.append(p[:, [0, 2]]); T.append(v[:, [0, 2]]); ids += [sid] * len(p)
        self.p = np.concatenate(P)
        self.t = np.concatenate(T)
        self.t /= np.maximum(np.linalg.norm(self.t, axis=1, keepdims=True), 1e-9)
        self.ids = np.array(ids)

    def near(self, x, z, r):
        m = (np.abs(self.p[:, 0] - x) <= r) & (np.abs(self.p[:, 1] - z) <= r)
        return np.where(m)[0]


def _place(ident, anchor, side_of, tracks, tts, ground, placed, prefer=0):
    """The first clear spot for `ident` near anchor (DV x, z), parallel to its nearest track, or None. side_of:
    the track points that set its heading (default: all near). prefer: +1 / -1 tries that side of the track first."""
    ax, az = anchor
    idx = side_of if side_of is not None else tracks.near(ax, az, 120.0)
    if not len(idx):
        return None
    d = np.hypot(tracks.p[idx, 0] - ax, tracks.p[idx, 1] - az)
    k = idx[int(np.argmin(d))]
    tx, tz = tracks.t[k]
    if tx < 0 or (tx == 0 and tz < 0):         # one heading either way along the track
        tx, tz = -tx, -tz
    nx, nz = tz, -tx                            # the track's right
    side = 1.0 if (ax - tracks.p[k, 0]) * nx + (az - tracks.p[k, 1]) * nz >= 0 else -1.0
    if prefer:
        side = float(prefer)
    grow = PROPS[ident][1] + PROPS[ident][2]
    cands = []
    for a in np.arange(-REACH, REACH + 0.1, 3.0):
        for n in np.arange(0.0, REACH + 0.1, 1.0):
            for sgn in ((side, -side) if n else (1.0,)):
                cands.append((n + 0.5 * abs(a), 0 if sgn == side else 1, abs(a), a, sgn * n))
    cands.sort()
    near = tracks.near(ax, az, REACH + 80.0)
    for _, _, _, a, n in cands:
        x, z = ax + a * tx + n * nx, az + a * tz + n * nz
        # heading: the prop's z along the track; the track on the prop's -x side
        yaw = math.degrees(math.atan2(tx, tz))
        if (tracks.p[k, 0] - x) * nx + (tracks.p[k, 1] - z) * nz < 0:
            yaw += 180.0
        yaw = round(yaw % 360.0, 1)
        rs = _rects(ident, x, z, yaw, grow)
        if not all(0 < r[0] - max(r[2], r[3]) and r[0] + max(r[2], r[3]) < dvterrain.SIZE for r in rs):
            continue
        if any(rect_distance(tracks.p[near, 0], tracks.p[near, 1], r).min() < TRACK_CLEAR for r in rs):
            continue
        if any(rect_distance(tracks.p[near, 0], tracks.p[near, 1], r).min() < FOUND_CLEAR
               for r in _rects(ident, x, z, yaw, PROPS[ident][1])):
            continue
        if any(rect_distance(t[0], t[1], r) < TT_CLEAR for t in tts for r in rs):
            continue
        if any(rect_distance(*_grid(q, 1.0), r).min() < PROP_GAP for p in placed for q in p["mask"] for r in rs):
            continue
        g = np.concatenate([ground(*_grid(r)).ravel() for r in rs])
        if g.min() < SEA + DRY or g.max() - g.min() > FLAT:
            continue
        base = np.concatenate([ground(*_grid(r)).ravel() for r in _rects(ident, x, z, yaw)])
        y = round(float(np.median(base)), 2)
        return {"identifier": ident, "x": round(x, 2), "z": round(z, 2), "y": y, "yaw": yaw, "mask": rs,
                "moved": round(math.hypot(x - ax, z - az), 1)}
    return None


def _memo_key(S, N, segs):
    """What a plan on the default inputs depends on, as a value: the sorted selection, each segment's ends with their
    nodes' positions and rotations (all the props read of the track), and where the stations and the game's prop list
    come from."""
    h = hashlib.sha256()
    for sid in sorted(segs):
        s = S[sid]
        h.update(json.dumps([sid, s["a"], s["b"], N[s["a"]]["position"], N[s["a"]]["rotation"], N[s["b"]]["position"],
                             N[s["b"]]["rotation"]], default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)).encode())
    return (h.hexdigest(), len(segs), common.STATIONS, os.environ.get("RR_DATA") or RR_DEFAULT, dvprops.DATA,
            os.path.getsize(dvprops.DATA) if os.path.isfile(dvprops.DATA) else None)


def plan(S, N, segs, stations=None, ground=None):
    """The props for the selection: [{id, identifier, yard, what, x, z (DV), y, yaw, mask, moved}], in yard order.
    Kept for the default inputs (stations from common.STATIONS, DV's own ground): the same selection of the same track
    gives the same list without placing again. Given stations, or a ground other than dvterrain.Ground, it places anew."""
    key = _memo_key(S, N, segs) if stations is None and (ground is None or isinstance(ground, dvterrain.Ground)) else None
    if key is not None and key in _MEMO:
        return _MEMO[key]
    if stations is None:
        with open(common.STATIONS, encoding="utf-8") as fh:
            st = json.load(fh)
    else:
        st = stations
    ground = ground or dvterrain.Ground()
    segs = sorted(segs)
    tracks = _Tracks(S, N, segs)
    tts = [(float(t["pos"][0]), float(t["pos"][2])) for t in st.get("turntables", [])]
    known = _known()
    seg_set = set(segs)
    out, placed, used_pits = [], [], []
    for s in sorted(st["stations"], key=lambda s: s["yard"]):
        y = s["yard"]
        yard_idx = np.where(np.char.startswith(tracks.ids.astype(str), "SY_%s_" % y))[0]
        if not len(yard_idx):
            continue
        jobs = [("office", "rr/roadmaster-office", (s["pos"][0], s["pos"][2]), None, 0)]
        for w in s.get("warehouse", []):
            name = w["track"].replace("[", "").replace("]", "")          # [Y]_[HB]_[C-03-L] -> Y_HB_C-03-L
            pre = "S" + name + "."
            idx = np.where(np.char.startswith(tracks.ids.astype(str), pre))[0]
            if not len(idx) or not any(sid.startswith(pre) for sid in seg_set):
                continue
            mid = idx[len(idx) // 2]
            jobs.append(("freight-%s" % name.split("_")[-1], "rr/freight-house-general",
                         (float(tracks.p[mid, 0]), float(tracks.p[mid, 1])), idx, 0))
        pits = sorted((math.hypot(p["pos"][0] - s["pos"][0], p["pos"][2] - s["pos"][2]), p["pos"][0], p["pos"][2])
                      for p in st.get("pitstops", []))
        pits = [q for q in pits if q[0] <= PITSTOP_NEAR
                and all(math.hypot(q[1] - u[0], q[2] - u[1]) > PITSTOP_SAME for u in used_pits)]
        if pits:
            used_pits.append(pits[0][1:])
            jobs.append(("loco-service", "rr/engine-supply-house", (pits[0][1], pits[0][2]), None, 0))
        for what, ident, anchor, side_of, prefer in jobs:
            if known is not None and ident not in known:
                continue
            p = _place(ident, anchor, side_of, tracks, tts, ground, placed, prefer)
            if p is None:
                continue
            p.update({"id": "dv-prop-%s-%s" % (y.lower(), what), "yard": y, "what": what})
            placed.append(p)
            out.append(p)
    # a shed at each of DV's garages for its special vehicles, beside the hidden stub it stands over (GARAGE_KITS)
    for g in sorted(st.get("garages", []), key=lambda g: (g["pos"][0], g["pos"][2])):
        label = next((GARAGE_KITS[k] for k in g.get("kit", []) if k in GARAGE_KITS), None)
        if label is None:
            continue
        p = None
        for ident in GARAGE_PROPS:
            if p is None and (known is None or ident in known):
                p = _place(ident, (g["pos"][0], g["pos"][2]), None, tracks, tts, ground, placed, 0)
        if p is None:
            continue
        p.update({"id": "dv-prop-garage-%s" % label.lower().replace(" ", "-"), "yard": "garage", "what": label})
        placed.append(p)
        out.append(p)
    # Railroader's buildings where DV has buildings, after these and clear of them (tools/dvpack/dvprops.py)
    out += dvprops.plan(tracks, tts, ground, placed, known, span_tracks=dvprops.span_tracks(S, N, segs))
    if key is not None:
        _MEMO[key] = out
    return out


def objects(props):
    """Map.json objects: {id: Prop DTO}, in plan order."""
    out = {}
    for p in props:
        gx, gy, gz = common.to_game((p["x"], p["y"], p["z"]))
        out[p["id"]] = {"kind": "Prop", "identifier": p["identifier"], "position": [round(gx, 3), gy, round(gz, 3)],
                        "rotation": [0.0, p["yaw"], 0.0], "scale": [1.0, 1.0, 1.0]}
    return out


def pads(props):
    """What terrain.py needs: [(height, [(centre x, centre z, half x, half z, yaw radians): foundation + radius],
    falloff)], DV coordinates."""
    out = []
    for p in props:
        _, radius, falloff = PROPS[p["identifier"]]
        out.append((p["y"], [r[:2] + (r[2] - falloff, r[3] - falloff, r[4]) for r in p["mask"]], falloff))
    return out


import dvprops  # noqa: E402  tools/dvpack/dvprops.py: DV's buildings; it adds its props to PROPS


def report(props):
    return {"props": len(props), "byKind": {k: sum(1 for p in props if p["identifier"] == k) for k in PROPS},
            "movedMax": max((p["moved"] for p in props), default=0.0),
            "list": [[p["id"], p["identifier"], round(p["x"] + common.OFFSET[0], 1), p["y"],
                      round(p["z"] + common.OFFSET[2], 1), p["yaw"], p["moved"]] for p in props]}
