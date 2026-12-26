"""Railroader's own buildings where Derail Valley has buildings, for a whole-map pack: one stock prop for each of DV's
warehouses, factories, offices, shops, stations, sheds and houses, matched by kind and size.

DV's buildings come from tools/extract/buildings.py (buildings.json: each piece's kind, pose and footprint outline,
read from DV's vegetation masks). Each DV kind is in one CLASS (KINDS); each class has a list of Railroader props
(CANDIDATES). A DV building takes the biggest candidate whose foundation fits its footprint (short side to short side,
FIT m of slack), the long sides together, and among those within VARIETY of that area one picked by the building's
place, so a street of DV's same warehouse isn't one prop over and over. Its foundation is centred on DV's footprint;
if that spot fails, it may move up to SHIFT m inside or about it. A building nothing fits, or that finds no spot, is
left out.

Every spot keeps further from track than scenery.py's station buildings, since the loco services, speed boards,
switch stands and found cars are placed after the terrain and don't see these:
- the whole mask (foundation, radius and falloff) MASK_CLEAR m from every track's centre line (a coaling tower, the
  widest loco-service object, reaches 7 m from its track's centre, plus service.PROP_GAP), and the foundation grown by
  GROW m FOUND_CLEAR m from it;
- TT_CLEAR m from a turntable's centre, MUSEUM_CLEAR m from DV's railway museum (the museum add-on builds there),
  SPAN_CLEAR m from a bridge's or tunnel's centre line;
- scenery.PROP_GAP m from every prop placed before it, scenery.py's own first;
- on DV ground that's dry, and on the ground terrain.py writes (terrain.dv_ground, whose slope limit raises the foot
  of a steep face) varying at most scenery.FLAT m under its mask and EDGE_PAST m past it; its height is that
  ground's median under the foundation. (Measured on DV's own ground, a pad at a slope's foot cut a 5.7 m step
  into the raised foot: integ10's terrainSteps.)
Then no prop has more than CAP props (scenery.py's and these) or RCAP of their renderers within CAP_R m: over it,
the smallest of these in the busiest circle goes first. The base map's busiest is 46 props and 184 renderers within
1 km (Sylva). Each building placed here is a single renderer (scenery-structures02).

Only Railroader's props (scenery-structures01, 02), placed by identifier; nothing of DV's is copied. Deterministic:
the same buildings.json, track and ground give the same props in the same order.

API: plan(tracks, tts, ground, placed, known) -> [prop], called by scenery.plan; DATA, the buildings.json path.
"""
import hashlib, json, math, os, re

import numpy as np

import common
import scenery

DATA = os.path.join(common.DVW, "buildings.json")

# Railroader props this module places that scenery.PROPS lacks: (foundation rectangles: centre x, centre z, size x,
# size z; the mask's radius and falloff, m), from scenery-structures01/02's Definitions.json (0.6.3).
PROPS = {
    "rr/mcgee-lumberco": ([(3.0, -0.25, 30.0, 13.0)], 0.5, 2.0),
    "rr/ela-agra": ([(-10.0, 2.0, 45.0, 15.0)], 0.5, 3.0),
    "rr/oil-supply-house": ([(0.25, 1.25, 9.5, 16.0)], 0.5, 3.0),
    "rr/wesolowski-chemical-works": ([(0.0, 2.75, 20.0, 37.0)], 0.5, 2.0),
    "rr/electric-power-house": ([(0.0, 3.0, 30.0, 30.0)], 0.5, 2.0),
    "rr/brick-substation-medium": ([(0.0, 0.0, 8.0, 14.0)], 2.0, 4.0),
    "rr/1st-90ft-brick-storefront-01": ([(0.0, 0.0, 28.0, 13.0)], 0.5, 2.0),
    "rr/1st-90ft-brick-storefront-02": ([(0.0, 0.0, 28.0, 9.0)], 0.5, 2.0),
    "rr/2st-90ft-brick-storefront-01": ([(0.0, 0.0, 28.0, 7.5)], 0.5, 2.0),
    "rr/frontier-store-front-01": ([(0.0, 0.0, 15.5, 6.5)], 0.5, 2.0),
    "rr/frontier-store-front-02": ([(0.0, 0.0, 12.0, 9.0)], 0.5, 2.0),
    "rr/telegraph-office": ([(-0.57, 0.0, 5.36, 9.8)], 0.0, 2.0),
    "rr/depot-ridgeville": ([(0.0, -1.2, 10.0, 20.0)], 1.0, 5.0),
    "rr/switchmen-shanty": ([(-1.0, 0.0, 7.0, 8.0)], 1.0, 5.0),
    "rr/linemen-tool-shed": ([(0.0, 0.0, 4.0, 7.0)], 1.0, 5.0),
    "rr/utility-shed": ([(0.0, 0.0, 3.0, 5.0)], 0.5, 2.0),
    "rr/farm-house-02": ([(0.0, -0.5, 12.0, 11.0)], 0.5, 2.0),
    "rr/1860s-farm-house": ([(0.0, 0.9, 8.0, 7.0)], 0.5, 2.0),
    "rr/rural-house-01": ([(-0.5, 0.0, 7.0, 8.5)], 0.5, 3.0),
    "rr/rural-house-02": ([(0.0, 0.0, 6.0, 7.0)], 0.5, 3.0),
    "rr/house-sunbeam": ([(0.0, 0.0, 12.0, 10.0)], 0.0, 2.0),
}

# DV kind (its name less the copy number) -> class. Kinds not listed (roads, pads, parking, sidewalks, platforms,
# pumpjacks, docks, turntables, the roundhouses, cooling towers, the museum, mud pits) get nothing.
KINDS = [
    (re.compile(r"^(Warehouse_|Storage_|Factory_|Industry_|ServiceDepot_|ServiceEMUDepot|Depot02|Burner_|"
                r"Utility_Medium|Utility_Large|MilitaryStorage|MilitaryDepot)"), "industrial"),
    (re.compile(r"^(FakeOffice_|Offices_|Shop$|FakeShop|Supermarket|CommunityBuilding|GasStation|Church|DomedHall)"),
     "town"),
    (re.compile(r"^RailwayStationSmall_"), "station"),
    (re.compile(r"^(Utility_Tiny|Utility_Small|Guardhouse|MilitaryBarracks)"), "small"),
    (re.compile(r"^(MountainHouse_|Utility_ForestHouse)"), "house"),
]
CANDIDATES = {
    "industrial": ["rr/ela-agra", "rr/electric-power-house", "rr/wesolowski-chemical-works", "rr/mcgee-lumberco",
                   "rr/engine-supply-house", "rr/oil-supply-house", "rr/brick-substation-medium"],
    "town": ["rr/1st-90ft-brick-storefront-01", "rr/1st-90ft-brick-storefront-02", "rr/2st-90ft-brick-storefront-01",
             "rr/frontier-store-front-01", "rr/frontier-store-front-02", "rr/roadmaster-office", "rr/telegraph-office"],
    "station": ["rr/depot-ridgeville"],
    "small": ["rr/roadmaster-office", "rr/switchmen-shanty", "rr/telegraph-office", "rr/linemen-tool-shed",
              "rr/utility-shed"],
    "house": ["rr/farm-house-02", "rr/house-sunbeam", "rr/1860s-farm-house", "rr/rural-house-01", "rr/rural-house-02"],
}
FIT = 2.0             # m a prop's foundation may pass DV's footprint, each way
VARIETY = 0.45        # candidates down to this share of the best fit's area may be picked instead
GROW = 2.0            # m: a prop's building may overhang its foundation by this much (the wood shaving shed's 1.3 m)
FOUND_CLEAR = 10.0    # m from a track's centre line to the foundation grown by radius and GROW
MASK_CLEAR = 8.5      # m from a track's centre line to the whole mask: the coaling tower's 7 m and a gap
TT_CLEAR = 40.0       # m from a turntable's centre to a mask
SPAN_CLEAR = 40.0     # m from a bridge's or tunnel's centre line to a mask: terrain.py raises ground beside bridge
                      # ends and over portals, and a pad there would fight it
MUSEUM_CLEAR = 200.0  # m from DV's railway museum (its kind RailwayMuseum) to a mask
EDGE_PAST = 1.0       # m past the mask's edge the written ground must stay flat too (a vertex is 0.98 m)
SHIFT = 8.0           # m a prop may move from DV's footprint's centre, each way, in SHIFT_STEP steps
SHIFT_STEP = 2.0
CAP, CAP_R = 60, 1000.0   # at most CAP props within CAP_R m of any prop
RCAP = 250                # and at most RCAP renderers in them (the base map's busiest: 184)
# Renderers in each prop's model (scenery-structures01/02's Bundle, 0.6.3, counted in its prefabs; no LOD groups but
# on the tanks). Every scenery-structures02 building is one renderer; 01's are 16 to 49, so none of 01's is placed
# here (scenery.py's freight houses are). A prop not listed counts RENDERERS_ELSE.
RENDERERS = {"rr/freight-house-general": 49, "rr/allen-dual-shed": 20, "rr/paperboard-debarking": 16,
             "rr/paperboard-finishing-house": 22, "rr/power-house-large": 25, "rr/store-5": 16, "rr/bryson-depot": 17}
RENDERERS_ELSE = 1


def _class(kind):
    for rx, c in KINDS:
        if rx.match(kind):
            return c
    return None


def _footprint(b):
    """DV's footprint in its own frame: (centre x, centre z in DV world, short side, long side, long axis heading
    in degrees)."""
    y = math.radians(b["yaw"])
    c, s = math.cos(y), math.sin(y)
    ox, oz = b["pos"][0], b["pos"][2]
    u = [(x - ox) * c - (z - oz) * s for x, z in b["poly"]]     # along DV's local x
    v = [(x - ox) * s + (z - oz) * c for x, z in b["poly"]]     # along its local z
    cu, cv = (max(u) + min(u)) / 2, (max(v) + min(v)) / 2
    wu, wv = max(u) - min(u), max(v) - min(v)
    cx, cz = ox + cu * c + cv * s, oz - cu * s + cv * c
    if wv >= wu:
        return cx, cz, wu, wv, b["yaw"] % 360.0
    return cx, cz, wv, wu, (b["yaw"] + 90.0) % 360.0


def _dims(ident):
    """A prop's foundation (short, long, long along its own z, centre x, centre z)."""
    (cx, cz, sx, sz), = PROPS_ALL[ident][0]
    return min(sx, sz), max(sx, sz), sz >= sx, cx, cz


def _pick(cls, short, long, key, known):
    fits = []
    for ident in CANDIDATES[cls]:
        if known is not None and ident not in known:
            continue
        a, b, _, _, _ = _dims(ident)
        if a <= short + FIT and b <= long + FIT:
            fits.append((a * b, ident))
    if not fits:
        return None
    best = max(f[0] for f in fits)
    pool = sorted(i for ar, i in fits if ar >= VARIETY * best)
    h = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16)
    return pool[h % len(pool)]


def _load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except OSError:
        return []


def span_tracks(S, N, segs):
    """scenery._Tracks over the selection's bridge and tunnel segments, or None when there are none."""
    bt = sorted(s for s in segs if S[s].get("flags", 0) & (common.FLAG_BRIDGE | common.FLAG_TUNNEL))
    return scenery._Tracks(S, N, bt) if bt else None


def written_ground(ground, cx, cz, r):
    """The ground terrain.py writes before the pads (terrain.dv_ground: DV's, with no slope over terrain.SLOPE, the
    foot of a steep face raised; dry beds at the water) round (cx, cz) to r m, 1 m apart, as a function of DV x, z;
    or `ground` itself where it isn't DV's (a test's)."""
    if not isinstance(ground, scenery.dvterrain.Ground):
        return ground
    import terrain  # noqa: E402  tools/dvpack/terrain.py
    x0, z0 = math.floor(cx - r), math.floor(cz - r)
    n = int(math.ceil(2 * r)) + 2
    X, Z = np.meshgrid(x0 + np.arange(n, dtype=float), z0 + np.arange(n, dtype=float))
    A = terrain.dv_ground(ground, X.ravel(), Z.ravel())[0].reshape(n, n)
    return lambda x, z: scenery.dvterrain.bilinear(A, np.asarray(x) - x0, np.asarray(z) - z0)


def plan(tracks, tts, ground, placed, known, path=None, span_tracks=None):
    rows = _load(path or DATA)
    museum = [(b["pos"][0], b["pos"][2]) for b in rows if b["kind"] == "RailwayMuseum"]
    out = []
    for b in rows:
        cls = _class(b["kind"])
        if cls is None:
            continue
        cx, cz, short, long, head = _footprint(b)
        key = "%s@%.0f_%.0f" % (b["kind"], cx, cz)
        ident = _pick(cls, short, long, key, known)
        if ident is None:
            continue
        if any(math.hypot(cx - m[0], cz - m[1]) < MUSEUM_CLEAR for m in museum):
            continue
        a, bl, along_z, fx, fz = _dims(ident)
        _, radius, falloff = PROPS_ALL[ident]
        base = head if along_z else head - 90.0
        slack_u = max(0.0, (short - a) / 2) + SHIFT
        slack_v = max(0.0, (long - bl) / 2) + SHIFT
        hc, hs = math.cos(math.radians(head)), math.sin(math.radians(head))
        cands = []
        for du in np.arange(-slack_u, slack_u + 1e-6, SHIFT_STEP):
            for dv in np.arange(-slack_v, slack_v + 1e-6, SHIFT_STEP):
                for flip in (0.0, 180.0):
                    cands.append((round(math.hypot(du, dv), 3), flip, round(float(du), 3), round(float(dv), 3)))
        cands.sort()
        near = tracks.near(cx, cz, max(slack_u, slack_v) + bl + 60.0)
        wg = written_ground(ground, cx, cz, max(slack_u, slack_v) + bl / 2 + radius + falloff + 4.0)
        got = None
        for _, flip, du, dv in cands:
            # the foundation's centre: DV's centre moved du across and dv along its long axis
            px, pz = cx + du * hc + dv * hs, cz - du * hs + dv * hc
            yaw = round((base + flip) % 360.0, 1)
            yc, ys = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
            x, z = px - (fx * yc + fz * ys), pz - (-fx * ys + fz * yc)      # the prop's origin
            rs = scenery._rects(ident, x, z, yaw, radius + falloff)
            if not all(0 < r[0] - max(r[2], r[3]) and r[0] + max(r[2], r[3]) < scenery.dvterrain.SIZE for r in rs):
                continue
            if len(near):
                tp = tracks.p[near]
                if any(scenery.rect_distance(tp[:, 0], tp[:, 1], r).min() < MASK_CLEAR for r in rs):
                    continue
                if any(scenery.rect_distance(tp[:, 0], tp[:, 1], r).min() < FOUND_CLEAR
                       for r in scenery._rects(ident, x, z, yaw, radius + GROW)):
                    continue
            if any(scenery.rect_distance(t[0], t[1], r) < TT_CLEAR for t in tts for r in rs):
                continue
            if span_tracks is not None:
                sn = span_tracks.near(rs[0][0], rs[0][1], SPAN_CLEAR + bl)
                if len(sn) and any(scenery.rect_distance(span_tracks.p[sn, 0], span_tracks.p[sn, 1], r).min() < SPAN_CLEAR
                                   for r in rs):
                    continue
            if any(scenery.rect_distance(*scenery._grid(q, 1.0), r).min() < scenery.PROP_GAP
                   for p in placed + out for q in p["mask"] for r in rs
                   if math.hypot(q[0] - r[0], q[1] - r[1]) < 150.0):
                continue
            g = np.concatenate([ground(*scenery._grid(r)).ravel() for r in rs])
            if g.min() < scenery.SEA + scenery.DRY:
                continue
            # flat on the ground as written, out to the mask's edge and a vertex past it: the pad's blend then
            # never steps more than about FLAT x pi / 2 / falloff a metre
            w = np.concatenate([wg(*scenery._grid(r, 1.0)).ravel()
                                for r in scenery._rects(ident, x, z, yaw, radius + falloff + EDGE_PAST)])
            if w.max() - w.min() > scenery.FLAT:
                continue
            fb = np.concatenate([wg(*scenery._grid(r)).ravel() for r in scenery._rects(ident, x, z, yaw)])
            got = {"identifier": ident, "x": round(x, 2), "z": round(z, 2), "y": round(float(np.median(fb)), 2),
                   "yaw": yaw, "mask": rs, "moved": round(math.hypot(du, dv), 1)}
            break
        if got is None:
            continue
        got.update({"id": "dv-bldg-%s-%d-%d" % (b["kind"].lower().replace("_", "-"), round(cx), round(cz)),
                    "yard": b["area"], "what": b["kind"], "cls": cls, "dv": [round(cx, 1), round(cz, 1)]})
        out.append(got)
    return _cap(placed, out)


def renderers(ident):
    return RENDERERS.get(ident, RENDERERS_ELSE)


def _cap(placed, out):
    """Drop the smallest of `out` in the busiest circle (CAP_R m round a prop) holding one of them until no circle
    holds more than CAP props or RCAP renderers."""
    out = list(out)
    while out:
        allp = placed + out
        P = np.array([[p["x"], p["z"]] for p in allp])
        W = np.array([renderers(p["identifier"]) for p in allp])
        order = []
        for i, q in enumerate(P):
            inn = np.hypot(P[:, 0] - q[0], P[:, 1] - q[1]) <= CAP_R
            order.append((max(int(inn.sum()) - CAP, int(W[inn].sum()) - RCAP), -i))
        order.sort(reverse=True)
        drop = None
        for c, ni in order:
            if c <= 0:
                break
            q = P[-ni]
            inside = [p for p in out if math.hypot(p["x"] - q[0], p["z"] - q[1]) <= CAP_R]
            if inside:
                drop = min(inside, key=lambda p: (_dims(p["identifier"])[0] * _dims(p["identifier"])[1], p["id"]))
                break
        if drop is None:
            break
        out.remove(drop)
    return out


scenery.PROPS.update(PROPS)   # scenery.pads, _rects and report read every prop's foundation there
PROPS_ALL = scenery.PROPS
