"""The refill script's tables for the Derail Valley map: Tables.json, in the format Main.rl reads, so the script runs
on the DV map unchanged. tools/dvpack/gen.py cuts it into the pack's Scripts/.

    python -I tools/tables/build.py           write <work>/Tables.json and tables-report.json, print the checks
    python -I tools/tables/build.py --check   build twice, compare bytes, print the checks; writes nothing

Inputs, all offline, from the work folder (DVRR_WORK, which build.py sets):
  stations.json                      22 yards, their tracks by role, each cargo group's routes (produces_to)
  out/graph-merged.json              the converted graph: segments, nodes, the 196 industries I.<yard>.<track>
  enums.json                         DV's cargo enum: the names stations.json uses (tools/extract/stations.py)
  tables/dv-cargo.json               DV's CargoType_v2 assets: mass and DV car types per cargo (extract.py)
  tables/rr-defs.json                Railroader 0.6.3's car and load definitions (extract.py)
and relay/Scripts/Config.json, for the first-fill estimate's settings. build.py runs it with DVRR_WORK set; run on
its own without it, it reads output/by-hand/ and the last two from a data/ folder beside it, which doesn't ship,
and writes relay/dv/Tables.json and tools/tables/report.json.

What it builds:
  tracks   one entry per DV freight track, keyed by its RepairTrack component "<industry>.track". "parts" lists the
           span's segments from the stub end, each usable "from".."to" m from its "farEnd"; cars stand across the
           plain nodes between them. "length" is the run's usable metres: the span less an inset at each end: 3 m at
           a buffer or a switch the track leaves by its points, 5 m where it runs on into plain track, and at a
           switch it leaves by a leg, the distance out at which it is CLEAR_M from the other leg (fouling point);
           a diamond inside the span is kept 5 m clear each side, the run the longest piece that leaves.
  loaded   from each yard's outbound tracks: one job per (yard, cargo, destination) of produces_to, to the
           destination's inbound tracks, with the cargo's Railroader load and car group.
  empty    from each yard's storage tracks: one job per (yard, car group, other yard) where the first receives that
           group loaded and the second loads it (never its own yard), to the other's storage tracks.
  miles    yard to yard along track, shortest, no reversing at a switch (a train's own path): from the nearest end of
           any of one yard's freight tracks to the nearest end of the other's. Pairs found only by reversing, or not
           at all, are listed.
  pay      a rate a mile fitted to the base game's freight pay (a terminal fee and line haul,
           Railroader 0.6.3: $60 + $0.12 x gross tons x sqrt(miles) a car) over these jobs; Main.rl takes it from
           Config.json's pay block (see "pay" below).
"""
import collections, hashlib, heapq, json, math, os, random, struct, sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools", "track"))
import geom  # noqa: E402

WORK = os.environ.get("DVRR_WORK")   # build.py: everything under one work folder
DVW = WORK or os.path.join(ROOT, "output", "by-hand")   # without it (a step run on its own): output/by-hand
STATIONS = os.path.join(DVW, "stations.json")
GRAPH = os.path.join(DVW, "out", "graph-merged.json")
CARGO_ENUM = os.path.join(DVW, "enums.json")
CONFIG = os.path.join(ROOT, "relay", "Scripts", "Config.json")
DV_CARGO = os.path.join(WORK, "tables", "dv-cargo.json") if WORK else os.path.join(HERE, "data", "dv-cargo.json")
RR_DEFS = os.path.join(WORK, "tables", "rr-defs.json") if WORK else os.path.join(HERE, "data", "rr-defs.json")
OUT = os.path.join(WORK, "Tables.json") if WORK else os.path.join(ROOT, "relay", "dv", "Tables.json")
REPORT = os.path.join(WORK, "tables-report.json") if WORK else os.path.join(HERE, "report.json")

MILE_M = 1609.344
LB_PER_KG = 2.20462
GAP_M = 1.0           # m between coupled cars, measured in game
MEASURED_M = {"rr/xm-boxcar01": 16.78, "rr/xm-1937-aar-40ft": 13.60, "rr/hm-hopper02": 11.17}   # measured in game too
CLEAR_M = 3.6         # m between track centres at which two cars' bodies (about 3.2 m wide) clear
IN_BUFFER, IN_POINTS, IN_RUNON = 3.0, 3.0, 5.0
IN_DIAMOND = 5.0      # m kept clear each side of a diamond inside a track's span
WALK_M = 150.0        # m walked out from a track end looking for the switch or buffer that bounds it
# Main.rl's own settings for the first-fill estimate, from Config.json. These are Main.rl's defaults and its
# CONFIG_RULES ranges [kind, least, most]: as there, a value of the wrong kind or out of range keeps its default.
_CFG = {"capN": 750, "fillShare": 0.25, "poolRoomShare": 0.7, "carMeters": 14.0, "cutMin": 2, "cutMax": 10,
        "placeFailsPerPool": 6}
_RULES = {"capN": ("int", 0, 100000), "fillShare": ("num>", 0, 1), "poolRoomShare": ("num>", 0, 1),
          "carMeters": ("num", 1, 100), "cutMin": ("int", 1, 100), "cutMax": ("int", 1, 100),
          "placeFailsPerPool": ("int", 1, 1000)}


def _fits(v, rule):
    kind, least, most = rule
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return False
    if not least <= v <= most or (kind == "num>" and not v > least):
        return False
    return kind != "int" or float(v).is_integer()


try:
    with open(CONFIG, encoding="utf-8-sig") as _fh:
        _got = json.load(_fh)
    for _k, _v in (_got.items() if isinstance(_got, dict) else ()):
        if _k in _CFG and _fits(_v, _RULES[_k]):
            _CFG[_k] = int(_v) if _RULES[_k][0] == "int" else float(_v)
except (OSError, ValueError):
    pass   # Main.rl too runs on its defaults when Config.json doesn't load; build.py stops on it first
if _CFG["cutMax"] < _CFG["cutMin"]:
    _CFG["cutMax"] = _CFG["cutMin"]   # as Main.rl does
CAP_N, FILL_SHARE, ROOM = _CFG["capN"], _CFG["fillShare"], _CFG["poolRoomShare"]
CUT_MIN, CUT_MAX, PLACE_FAILS = _CFG["cutMin"], _CFG["cutMax"], _CFG["placeFailsPerPool"]
CAR_M = _CFG["carMeters"]   # Main.rl's length for a car the tables give none; the pools' car counts use it too
CUT_M = 2.5   # m a placed cut takes beyond its cars: placed 1.5 m in from a free stretch, and seen with a metre's
              # margin each side (Main.rl placeOnTracks and lookAt), so the next one starts 2.5 m past its last car
SEEDS = 5

STATE_INDUSTRY = "I.HB"                 # the Harbor's interchange industry; its properties hold the due time
INTERCHANGE = "I.HB.interchange"
MAP_ID = "dv/dv-map"                    # the whole-map pack's map id (tools/dvpack/gen.py; cut_tables sets each pack's own)
WORLD_PROBE = "dv-water-column"         # a map object every DV pack has (tools/dvpack/gen.py, by the interchange);
                                        # Main.rl stops polling once it is gone, as the world unloads

# ---- Railroader car groups: the ten car classes the DV cargo maps to (cars from rr-defs.json) ----
GROUPS = {
    "hopper":   {"name": "open hopper", "cars": ["rr/ht-hopper01", "rr/hm-hopper02"]},
    "ore":      {"name": "ore hopper", "cars": ["rr/hma-hopper-u18"]},
    "covered":  {"name": "covered hopper", "cars": ["rr/hmr-hopper03"]},
    "tank":     {"name": "tank car", "cars": ["rr/tm-tankcar01", "rr/tm-tankcar02", "rr/tm-utccicc104"]},
    "boxcar":   {"name": "40 ft boxcar", "cars": ["rr/xm-boxcar02", "rr/xm-boxcar03", "rr/xm-boxcar04", "rr/xm-1937-aar-40ft"]},
    "boxcar50": {"name": "50 ft boxcar", "cars": ["rr/xm-boxcar01"]},
    "flat":     {"name": "flatcar", "cars": ["rr/fm-flatcar01", "rr/fm-flatcar02"]},
    "bulkhead": {"name": "bulkhead flat", "cars": ["rr/fb-flatcar04"]},
    "logflat":  {"name": "skeleton log flat", "cars": ["rr/fl-skeleton01"]},
    "gondola":  {"name": "gondola", "cars": ["rr/gb-gondola05", "rr/gb-gondola02", "rr/gb-gondola1"]},
}

# ---- DV cargo (stations.json names) -> (group, Railroader load or None, match, note) ----
# match: good = the car class and the load both fit; fair = a stand-in car or a generic load name;
# poor = Railroader 0.6.3 has no car or load like it (its note says so).
G, F, P = "good", "fair", "poor"
GEN = "rr/boxcar-generic"   # "Miscellaneous"
_m = {}


def _put(names, group, load, match, note=""):
    for n in names.split():
        _m[n] = (group, load, match, note)


_put("Coal", "hopper", "rr/coal", G)
_put("IronOre", "ore", "rr/copper-ore", F, "no iron ore load; Copper Ore in the 80T ore hopper")
_put("CrudeOil", "tank", "rr/oil", G)
_put("Diesel", "tank", "rr/diesel-fuel", G)
_put("Gasoline", "tank", "rr/oil", F, "no gasoline load")
_put("Methane", "tank", "rr/chemicals", P, "a gas in DV's gas tank car; no gas car or load")
_put("Alcohol", "tank", "rr/chemicals-1", F)
_put("Ammonia", "tank", "rr/chemicals-3", F)
_put("Milk", "tank", "rr/water", P, "no food tank or milk load; shows as Water")
_put("Acetylene CryoOxygen CryoHydrogen Argon Nitrogen", "tank", "rr/chemicals-2", P,
     "industrial gas, on flats in DV; no gas car or load")
_put("SodiumHydroxide", "covered", "rr/caustic-soda", F, "liquid in DV's chemical tank; Railroader's caustic soda is dry")
_put("AmmoniumNitrate", "covered", "rr/farming-supplies", F)
_put("Wheat Corn SunflowerSeeds", "covered", "rr/grain", G)
_put("Flour", "covered", "rr/grain", F, "no flour load")
_put("Logs", "logflat", "rr/logs", G)
_put("Boards", "flat", "rr/lumber-dimensional", G, "on a plain flat: the lumber model is for FM and G cars only")
_put("Plywood", "flat", "rr/lumber-dimensional", F, "on a plain flat: the lumber model is for FM and G cars only")
_put("Pipes", "gondola", "rr/bridge-parts-steel", F,
     "Steel Bridge Beams: the one steel load Railroader draws in a gondola; on flats in DV")
_put("Sleepers", "gondola", "rr/ties", G)
_put("SteelRails", "gondola", "rr/rails", G)
_put("SteelRolls SteelBillets SteelSlabs SteelBentPlates", "gondola", "rr/bridge-parts-steel", F,
     "Steel Bridge Beams: the one steel load Railroader draws in a gondola")
_put("ScrapMetal ScrapWood ScrapContainers", "gondola", "rr/debris", F, "Debris")
_put("WoodChips", "gondola", "rr/gondola-woodchips", G, "a hopper load in DV")
_put("Furniture", "boxcar", "rr/boxcar-furniture", G)
_put("Ammunition", "boxcar", "rr/explosives", G)
_put("ToolsIskar ToolsBrohm ToolsAAG ToolsNovae ToolsTraeg", "boxcar", "rr/boxcar-parts", F, "containers in DV; Machine Parts")
_put("ElectronicsIskar ElectronicsKrugmann ElectronicsAAG ElectronicsNovae ElectronicsTraeg "
     "ClothingObco ClothingNeoGamma ClothingNovae ClothingTraeg Medicine ChemicalsIskar ChemicalsSperex CannedFood",
     "boxcar", GEN, F, "containers in DV; Miscellaneous")
_put("Bread CatFood Vegetables Cotton Wool MilitarySupplies", "boxcar", GEN, F, "Miscellaneous")
_put("Fish DairyProducts MeatProducts TemperateFruits TropicalFruits Eggs", "boxcar", GEN, F,
     "no refrigerator car; a boxcar of Miscellaneous")
_put("Pigs Cows Poultry Sheep Goats", "boxcar", GEN, P, "no stock car; a boxcar of Miscellaneous")
_put("Biohazard", "boxcar", GEN, P, "no load like it")
_put("EmptySunOmni EmptyIskar EmptyObco EmptyGoorsk EmptyKrugmann EmptyBrohm EmptyAAG EmptySperex EmptyNovae "
     "EmptyTraeg EmptyChemlek EmptyNeoGamma", "boxcar", None, F,
     "empty containers: an empty boxcar billed as a loaded haul")
_put("NewCars ImportedNewCars", "boxcar50", GEN, P, "no autorack; the 50 ft boxcar, the period's automobile car")
_put("Tractors", "flat", "rr/farming-machinery", G)
_put("Excavators", "flat", "rr/mow-machinery", F, "MOW Machinery")
_put("MiningTrucks", "flat", "rr/mining-supplies", F, "Mining Supplies")
_put("CraneParts", "flat", "rr/boxcar-parts", F, "Machine Parts")
_put("CityBuses SemiTrailers Trams ForestryTrailers", "flat", GEN, P, "no vehicle load")
_put("Tanks MilitaryTrucks MilitaryCars AttackHelicopters Missiles", "flat", GEN, P, "no military flat or load")
_put("SpentNuclearFuel", "flat", GEN, P, "no flask car")
CARGO_MAP = _m


# ---- inputs ----

def load_inputs():
    def load(p):
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    # enums.json: tools/extract/stations.py, read from DV.ThingTypes.dll
    return load(STATIONS), load(GRAPH), load(DV_CARGO), load(RR_DEFS), load(CARGO_ENUM)["CargoType"]


def coupled(defid, rr):
    return MEASURED_M.get(defid, round(rr["cars"][defid]["length"] + GAP_M, 2))


# ---- graph ----

def _add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _forward(n):
    """A node's unit heading from its (pitch, yaw) degrees."""
    r = n.get("rotation", [0, 0, 0])
    r = r if isinstance(r, list) else [r.get("x", 0), r.get("y", 0), r.get("z", 0)]
    pitch, yaw = (math.radians(v) for v in r[:2])
    return (math.sin(yaw) * math.cos(pitch), -math.sin(pitch), math.cos(yaw) * math.cos(pitch))


class Graph:
    def __init__(self, g):
        self.N, self.S = g["graph"]["nodes"], g["graph"]["segments"]
        self.at = collections.defaultdict(list)
        for sid in sorted(self.S):
            s = self.S[sid]
            self.at[s["a"]].append(sid)
            self.at[s["b"]].append(sid)
        self.trunk = {}
        for n, ss in self.at.items():
            if len(ss) == 3:
                self.trunk[n] = self._trunk(n, ss)
        self._poly = {}

    def other(self, sid, n):
        s = self.S[sid]
        return s["b"] if s["a"] == n else s["a"]

    def length(self, sid):
        return self.S[sid]["_length"]

    def _trunk(self, n, ss):
        """The switch's entry: the segment alone on its side of the node's heading; with all three on one side, the
        first by id, as the game decodes it."""
        pos, fwd = self.N[n]["position"], _forward(self.N[n])
        side = {}
        for sid in ss:
            o = self.N[self.other(sid, n)]["position"]
            side[sid] = 1 if math.dist(_add(pos, fwd), o) < math.dist(_sub(pos, fwd), o) else -1
        for sid in ss:
            if all(side[x] != side[sid] for x in ss if x != sid):
                return sid
        return ss[0]

    def next_segments(self, n, via):
        """Segments a train arriving at node n on `via` may leave by, without reversing."""
        ss = self.at[n]
        if len(ss) == 2:
            return [x for x in ss if x != via]
        if len(ss) == 3:
            t = self.trunk[n]
            return [x for x in ss if x != t] if via == t else [t]
        return []

    def poly(self, sid, frm):
        """Points every ~1 m along the segment's Railroader curve, starting at node `frm`; and their distances."""
        key = (sid, frm)
        if key not in self._poly:
            s = self.S[sid]
            A, B = self.N[s["a"]], self.N[s["b"]]
            P = geom.rr_curve(A["position"], geom.forward_of(*A["rotation"][:2]),
                              B["position"], geom.forward_of(*B["rotation"][:2]))
            k = max(8, int(self.length(sid)) + 1)
            p = geom.bez(P, np.linspace(0, 1, k + 1))
            if frm != s["a"]:
                p = p[::-1]
            c = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
            c *= self.length(sid) / max(c[-1], 1e-9)
            self._poly[key] = (p, c)
        return self._poly[key]

    def run_on(self, n, sid, metres):
        """Points along the track leaving node n by sid, for about `metres`, on through plain nodes and switches."""
        pts, d, via, node = [], 0.0, sid, n
        while via is not None and d < metres:
            p, c = self.poly(via, node)
            pts.append(p)
            d += c[-1]
            node = self.other(via, node)
            nxt = self.next_segments(node, via)
            via = nxt[0] if nxt else None
        return np.concatenate(pts) if pts else np.zeros((0, 3))

    def fouling(self, n, leg):
        """Metres out from switch node n along `leg` to where it stands CLEAR_M from the switch's other leg."""
        legs = [x for x in self.at[n] if x != self.trunk[n]]
        other = [x for x in legs if x != leg][0]
        q = self.run_on(n, other, 250.0)[:, [0, 2]]
        d0, via, node = 0.0, leg, n
        while via is not None and d0 < 250.0:
            p, c = self.poly(via, node)
            for i in range(len(p)):
                if np.min(np.linalg.norm(q - p[i, [0, 2]], axis=1)) >= CLEAR_M:
                    return d0 + float(c[i]) + 1.0
            d0 += float(c[-1])
            node = self.other(via, node)
            nxt = self.next_segments(node, via)
            via = nxt[0] if nxt else None
        return d0

    def end_inset(self, sid, end, base):
        """The inset a car needs at this end of sid: walking out from it to the first switch or buffer within
        WALK_M, the fouling point (a switch met on a leg) or the points (met on its trunk), less the way walked."""
        n, via, w = self.S[sid][end], sid, 0.0
        while True:
            deg = len(self.at[n])
            if deg == 1:
                return max(base, IN_BUFFER - w), "buffer" if w == 0 else "buffer+%d" % w
            if deg == 3:
                if self.trunk[n] == via:
                    return max(base, IN_POINTS - w), "points" if w == 0 else "points+%d" % w
                f = self.fouling(n, via)
                return max(base, round(f - w, 1)), "fouling" if w == 0 else "fouling+%d" % w
            if deg != 2 or w > WALK_M:
                return base, "open"
            nxt = [x for x in self.at[n] if x != via][0]
            w += self.length(nxt)
            via, n = nxt, self.other(nxt, n)


def track_entry(G, ind):
    """The track as Main.rl places on it: its span's segments in order from the stub end ("parts": segment, farEnd =
    its end nearer the stub, usable from..to metres from that end), cars free to stand across the plain nodes inside
    it (no span here has a switch inside). Each end of the run is kept clear: 3 m at a buffer or at points the track
    leaves by, the fouling point at a switch it leaves by a leg (CLEAR_M from the other leg, a median 39 m out), 5 m
    where it runs on into plain track. A diamond inside it is kept IN_DIAMOND m clear each side, the run the longest
    piece left (ends "diamond", and ends.diamonds: where they lie, metres from the stub)."""
    segs = ind["segments"]
    count = collections.Counter()
    for sid in segs:
        count[G.S[sid]["a"]] += 1
        count[G.S[sid]["b"]] += 1
    ends = sorted(n for n, k in count.items() if k == 1)
    assert len(ends) == 2 and all(k <= 2 for k in count.values()), ind
    assert all(len(G.at[n]) == 2 for n, k in count.items() if k == 2), "a switch inside %s" % ind

    def end_info(n):
        sid = [x for x in segs if n in (G.S[x]["a"], G.S[x]["b"])][0]
        e = "a" if G.S[sid]["a"] == n else "b"
        ins, kind = G.end_inset(sid, e, IN_RUNON)
        return ins, kind

    info = {n: end_info(n) for n in ends}
    k0, k1 = info[ends[0]][1], info[ends[1]][1]
    # Cars go in from the stub: the buffer end when there is one, else the end with the smaller inset.
    if k0.startswith("buffer") and not k1.startswith("buffer"):
        far_n = ends[0]
    elif k1.startswith("buffer") and not k0.startswith("buffer"):
        far_n = ends[1]
    else:
        far_n = ends[0] if info[ends[0]][0] <= info[ends[1]][0] else ends[1]
    near_n = ends[1] if far_n == ends[0] else ends[0]
    # Walk the run from the stub.
    order, n, left = [], far_n, set(segs)
    while left:
        sid = [x for x in sorted(left) if n in (G.S[x]["a"], G.S[x]["b"])][0]
        e = "a" if G.S[sid]["a"] == n else "b"
        order.append((sid, e))
        left.discard(sid)
        n = G.S[sid]["b" if e == "a" else "a"]
    far_in, near_in = info[far_n][0], info[near_n][0]
    # The usable run is [far_in, run length - near_in] along the whole chain; an inset may reach past a short end
    # segment into the next.
    run = sum(G.length(sid) for sid, _ in order)
    keep_lo, keep_hi = far_in, run - near_in
    # A diamond inside the span (convert.py's grade crossings) is a fouling point: the run keeps IN_DIAMOND m clear
    # of it each side, and of the pieces that leaves, cars stand on the longest (the nearer the stub on a tie).
    dia, at = [], 0.0
    for sid, e in order[:-1]:
        at += G.length(sid)
        if G.N[G.S[sid]["b" if e == "a" else "a"]].get("isDiamond"):
            dia.append(at)
    if dia:
        cuts = [keep_lo] + [v for d in dia for v in (d - IN_DIAMOND, d + IN_DIAMOND)] + [keep_hi]
        pieces = [(max(lo, keep_lo), min(hi, keep_hi)) for lo, hi in zip(cuts[0::2], cuts[1::2])]
        pieces = [(lo, hi) for lo, hi in pieces if hi > lo]
        if pieces:
            keep_lo, keep_hi = max(pieces, key=lambda p: (round(p[1] - p[0], 6), -p[0]))
        else:
            keep_hi = keep_lo
    near_kind = info[near_n][1] if keep_hi >= run - near_in - 1e-9 else "diamond"
    far_kind = info[far_n][1] if keep_lo <= far_in + 1e-9 else "diamond"
    parts, total, at = [], 0.0, 0.0
    for sid, e in order:
        L = G.length(sid)
        lo, hi = max(0.0, keep_lo - at), min(L, keep_hi - at)
        at += L
        if hi - lo <= 0.05:
            continue
        parts.append({"segment": sid, "farEnd": e, "from": round(lo, 2), "to": round(hi, 2)})
        total += hi - lo
    if not parts:
        sid, e = order[0]
        parts = [{"segment": sid, "farEnd": e, "from": round(far_in, 2), "to": round(far_in, 2)}]
    grades = []
    for sid, _ in order:
        ya, yb = G.N[G.S[sid]["a"]]["position"][1], G.N[G.S[sid]["b"]]["position"][1]
        grades.append(abs(yb - ya) / max(G.length(sid), 1e-6))
    return {"segment": parts[0]["segment"], "farEnd": parts[0]["farEnd"], "inset": parts[0]["from"],
            "length": round(max(0.0, total), 2), "parts": parts, "grade": round(max(grades), 4),
            "spanLength": ind["length"], "spanUsable": round(max(0.0, total), 2), "spanSegments": len(segs),
            "ends": {"far": far_kind, "near": near_kind, "nearInset": round(run - keep_hi, 2),
                     **({"diamonds": [round(d, 1) for d in dia]} if dia else {})}}


def distances(G, yard_segs, directed=True):
    """metres[x][y]: from leaving any of yard x's track segments to entering any of yard y's."""
    owner = collections.defaultdict(set)
    for y, ss in yard_segs.items():
        for s in ss:
            owner[s].add(y)
    out = {}
    for x in sorted(yard_segs):
        best = {}
        dist = {}
        pq = []
        for s in sorted(yard_segs[x]):
            for end in ("a", "b"):
                st = (G.S[s][end], s)
                dist[st] = 0.0
                pq.append((0.0, st))
        heapq.heapify(pq)
        while pq:
            d, (n, via) = heapq.heappop(pq)
            if d > dist.get((n, via), 1e18) + 1e-9:
                continue
            nxt = G.next_segments(n, via) if directed else [t for t in G.at[n] if t != via]
            for t in nxt:
                for y in owner.get(t, ()):
                    if y != x and d < best.get(y, 1e18):
                        best[y] = d
                m = G.other(t, n)
                nd = d + G.length(t)
                if nd < dist.get((m, t), 1e18) - 1e-9:
                    dist[(m, t)] = nd
                    heapq.heappush(pq, (nd, (m, t)))
        out[x] = best
    return out


# ---- the first fill, as Main.rl's spawnCuts does it, on lengths only ----

def pool_targets(tab):
    """Each origin pool's target in cars as Main.rl's poolTargets sets it, from the map alone: fillShare of the
    pool's track metres over the mean coupled length of the cars its hauls draw (each haul's cars evenly, then its
    hauls evenly). {(yard, kind): (role, target)}."""
    meters = collections.Counter()
    for t in tab["tracks"].values():
        meters[(t["yard"], t["role"])] += t["length"]
    out = {}
    for y in sorted(tab["yards"]):
        for kind, role in (("loaded", "outbound"), ("empty", "storage")):
            jobs = [j for j in tab[kind] if j["from"] == y and j["cars"]]
            if not jobs:
                continue
            mean = sum(sum(tab["carLengths"].get(c, CAR_M) for c in j["cars"]) / len(j["cars"]) for j in jobs) / len(jobs)
            out[(y, kind)] = (role, int(round(FILL_SHARE * meters[(y, role)] / mean)))
    return out


def simulate(tab, seed):
    """The first fill on lengths alone, as Main.rl's spawnCuts runs it on an empty map: every origin pool filled
    toward its own target (pool_targets), round robin, a cut a turn; capN only stops the spawning. A destination
    pool takes cuts billed to it up to poolRoomShare of its metres, and its track with the most room left is the
    cut's destination; the cut stands on the origin track with the fewest metres used that holds it plus 3 m, or a
    smaller one does where the whole cut fits nowhere. Each placed cut takes its cars' metres plus CUT_M; a pool
    stops after placeFailsPerPool failed placements."""
    rnd = random.Random(seed)
    tracks = tab["tracks"]
    pools = collections.defaultdict(list)
    for c in sorted(tracks):
        t = tracks[c]
        pools[(t["yard"], t["role"])].append(c)
    meters = {k: sum(tracks[c]["length"] for c in v) for k, v in pools.items()}
    pool_max = {k: max(tracks[c]["length"] for c in v) for k, v in pools.items()}
    contenders = collections.Counter()
    for kind, key in (("loaded", "loaded"), ("empty", "empty")):
        role = "inbound" if kind == "loaded" else "storage"
        for dest, frm in {(j["to"], j["from"]) for j in tab[key]}:
            contenders[(dest, role)] += 1
    loaded_from, empty_from = collections.defaultdict(list), collections.defaultdict(list)
    for i, j in enumerate(tab["loaded"]):
        loaded_from[j["from"]].append(("L%d" % i, j))
    for i, j in enumerate(tab["empty"]):
        empty_from[j["from"]].append(("E%d" % i, j))
    targets = pool_targets(tab)
    origin = []
    for y in sorted(tab["yards"]):
        for kind, jobs in (("loaded", loaded_from[y]), ("empty", empty_from[y])):
            if jobs:
                role, target = targets.get((y, kind), ("outbound" if kind == "loaded" else "storage", 0))
                origin.append({"yard": y, "kind": kind, "role": role, "jobs": jobs, "target": target, "short": target,
                               "blocked": False, "bj": set(), "bd": set(), "fails": 0})
    used = collections.Counter()      # metres standing on each track
    billed = collections.Counter()    # metres billed to each track
    dest_billed = collections.Counter()
    cap_left = CAP_N
    lengths = tab["carLengths"]
    progress = True
    while progress:
        progress = False
        for p in origin:
            if p["blocked"] or p["short"] < CUT_MIN or cap_left < CUT_MIN:
                continue
            size = min(rnd.randint(CUT_MIN, CUT_MAX), p["short"], cap_left)
            jobs = [j for j in p["jobs"] if j[0] not in p["bj"]]
            role = "inbound" if p["kind"] == "loaded" else "storage"
            # Main.rl pickJob: a destination drawn by its room left, divided among the origin pools that bill to it,
            # then one of its hauls evenly.
            share = collections.Counter(j[1]["to"] for j in jobs)
            w = []
            for j in jobs:
                dk = (j[1]["to"], role)
                left = ROOM * meters.get(dk, 0.0) - dest_billed[dk]
                w.append(left / share[j[1]["to"]] / contenders[dk] if left > 0 else 0.0)
            if not jobs or sum(w) <= 0:
                p["blocked"] = True
                continue
            r = rnd.random() * sum(w)
            pick = None
            for jj, ww in zip(jobs, w):
                r -= ww
                if r < 0 and ww > 0:
                    pick = jj
                    break
            if pick is None:
                pick = [jj for jj, ww in zip(jobs, w) if ww > 0][-1]
            jid, job = pick
            car = job["cars"][rnd.randrange(len(job["cars"]))]
            L = lengths[car]
            size = min(size, int(math.floor((pool_max[(p["yard"], p["role"])] - 3.0) / L)))
            dk = (job["to"], role)
            size = min(size, int(math.floor((ROOM * meters.get(dk, 0.0) - dest_billed[dk]) / L)))
            dest, room = None, 0.0
            for c in pools.get(dk, []):
                if c in p["bd"]:
                    continue
                r = tracks[c]["length"] - used[c] - billed[c]
                if r > room:
                    dest, room = c, r
            if dest is not None:
                size = min(size, int(math.floor(room / L)))
            if size < CUT_MIN or dest is None:
                p["bj"].add(jid)
                progress = True
                continue
            placed = None
            for k in (size, None):
                if k is None:   # a smaller cut that fits the pool's largest free stretch, once
                    k = min(size - 1, max(int(math.floor((tracks[c]["length"] - used[c] - 4.5) / L))
                                          for c in pools[(p["yard"], p["role"])]))
                    if k < CUT_MIN:
                        break
                for c in sorted(pools[(p["yard"], p["role"])], key=lambda c: (used[c], c)):
                    if tracks[c]["length"] - used[c] >= k * L + 3.0:
                        placed = (c, k)
                        break
                if placed:
                    break
            if placed is None:
                p["bd"].add(dest)
                p["fails"] += 1
                if p["fails"] >= PLACE_FAILS:
                    p["blocked"] = True
                progress = True
                continue
            c, k = placed
            used[c] += k * L + CUT_M
            billed[dest] += k * L
            dest_billed[dk] += k * L
            p["short"] -= k
            cap_left -= k
            progress = True
    return {"%s-%s" % (p["yard"], p["kind"]): {"target": p["target"], "got": p["target"] - p["short"]} for p in origin}


# ---- build ----

def build():
    """(the tables, the report), or (None, a report of only its problems) when the inputs can't make tables."""
    st, g, dvc, rr, enum = load_inputs()
    problems, notes = [], []
    # every Railroader car the groups use, with what the tables read of it
    for k, v in GROUPS.items():
        for car in v["cars"]:
            d = rr["cars"].get(car)
            if d is None:
                problems.append("Railroader has no car %s (group %s): is this the Railroader version these tools "
                                "were made for?" % (car, k))
            elif not isinstance(d.get("length"), (int, float)) or not d.get("slots") or \
                    not isinstance(d.get("weightEmptyLb"), (int, float)):
                problems.append("Railroader's car %s lacks its length, weight or load slots" % car)
    if problems:
        return None, {"problems": problems, "notes": notes}
    G = Graph(g)
    stations = {s["yard"]: s for s in st["stations"]}
    inds = g["industries"]

    # cargo
    dv_by_v1 = {c["v1"]: c for c in dvc["cargo"]}
    used = set()
    for s in st["stations"]:
        for grp in s["produces_to"] + s["consumes_from"]:
            used.update(grp["cargo"])
    cargo = {}
    for name in sorted(used):
        if name not in CARGO_MAP:
            problems.append("cargo %s has no mapping" % name)
            continue
        grp, load, match, note = CARGO_MAP[name]
        d = dv_by_v1.get(enum.get(name))
        if d is None:
            problems.append("cargo %s not in dv-cargo.json" % name)
            continue
        if load is not None:
            L = rr["loads"].get(load)
            if L is None:
                problems.append("cargo %s: no Railroader load %s" % (name, load))
            else:
                for car in GROUPS[grp]["cars"]:
                    slots = rr["cars"][car]["slots"]
                    if not any(sl["units"] == L["units"] and sl["required"] in ("", load) for sl in slots):
                        problems.append("cargo %s: %s has no %s slot for %s" % (name, car, L["units"], load))
        cargo[name] = {"group": grp, "load": load, "match": match, "note": note, "dvCarTypes": d["dvCarTypes"],
                       "dvMassKg": d["massKg"]}
    unused_dv = [c["id"] for c in dvc["cargo"] if c["v1"] not in {enum.get(n) for n in used}]
    groups = {k: {"name": v["name"], "carTypes": sorted({rr["cars"][c]["type"] for c in v["cars"]}), "cars": v["cars"]}
              for k, v in GROUPS.items()}
    car_lengths = {c: coupled(c, rr) for v in GROUPS.values() for c in v["cars"]}

    # tracks
    tracks = {}
    yard_segs = collections.defaultdict(set)
    for iid in sorted(inds):
        ind = inds[iid]
        e = track_entry(G, ind)
        tracks[iid + ".track"] = dict({"industry": iid, "name": "%s %s" % (ind["yard"], iid.split(".", 2)[2]),
                                       "yard": ind["yard"], "role": ind["kind"]}, **e)
        yard_segs[ind["yard"]].update(ind["segments"])
        if e["length"] < 2 * CAR_M:
            notes.append("%s: usable %.1f m of %.1f m" % (iid, e["length"], ind["length"]))
    roles = collections.defaultdict(lambda: collections.defaultdict(list))
    for c, t in tracks.items():
        roles[t["yard"]][t["role"]].append(c)

    # distances
    dmet = distances(G, yard_segs, True)
    umet = distances(G, yard_segs, False)
    yards = sorted(stations)
    miles, reversing, unreachable = {}, [], []
    for x in yards:
        miles[x] = {}
        for y in yards:
            if x == y:
                continue
            if y in dmet.get(x, {}):
                miles[x][y] = round(dmet[x][y] / MILE_M, 3)
            elif y in umet.get(x, {}):
                miles[x][y] = round(umet[x][y] / MILE_M, 3)
                reversing.append([x, y])
            else:
                unreachable.append([x, y])

    # jobs
    loaded, seen = [], set()
    receives = collections.defaultdict(set)   # yard -> groups it receives loaded
    loads_at = collections.defaultdict(set)   # yard -> groups it loads
    skipped = collections.Counter()
    for x in yards:
        s = stations[x]
        for grp in s["produces_to"]:
            for c in grp["cargo"]:
                if c not in cargo:
                    continue
                for y in grp["stations"]:
                    key = (x, c, y)
                    if key in seen:
                        continue
                    seen.add(key)
                    why = None
                    if x == y:
                        why = "own yard"
                    elif not roles[x]["outbound"]:
                        why = "no outbound track at %s" % x
                    elif not roles[y]["inbound"]:
                        why = "no inbound track at %s" % y
                    elif y not in miles[x]:
                        why = "no track from %s to %s" % (x, y)
                    if why:
                        skipped[why] += 1
                        continue
                    m = cargo[c]
                    loaded.append({"from": x, "to": y, "cargo": c, "group": m["group"], "load": m["load"],
                                   "cars": GROUPS[m["group"]]["cars"]})
                    receives[y].add(m["group"])
                    loads_at[x].add(m["group"])
    # cross-check against the destinations' own consumes_from
    cons = set()
    for y in yards:
        for grp in stations[y]["consumes_from"]:
            for c in grp["cargo"]:
                for x in grp["stations"]:
                    cons.add((x, c, y))
    one_sided = sorted(k for k in seen if k not in cons) + sorted(k for k in cons if k not in seen)
    empty = []
    for y in yards:
        for grp in sorted(receives[y]):
            for z in yards:
                if z == y or grp not in loads_at[z]:
                    continue
                if not roles[y]["storage"] or not roles[z]["storage"] or z not in miles[y]:
                    skipped["empty: no storage or track %s-%s" % (y, z)] += 1
                    continue
                empty.append({"from": y, "to": z, "group": grp, "cars": GROUPS[grp]["cars"]})

    # pay: a rate a mile matching the base game's pay over these jobs
    tare = {k: sum(rr["cars"][c]["weightEmptyLb"] for c in v["cars"]) / len(v["cars"]) for k, v in GROUPS.items()}
    slot_max = {k: min(rr["cars"][c]["slots"][0]["max"] for c in v["cars"]) for k, v in GROUPS.items()}

    def base_pay(tons, mi):
        return 60.0 + 0.12 * tons * math.sqrt(mi)
    bl = sl = be = se = 0.0
    for j in loaded:
        mi = miles[j["from"]][j["to"]]
        load_lb = cargo[j["cargo"]]["dvMassKg"] * LB_PER_KG if j["load"] else 0.0
        if rr["loads"].get(j["load"] or "", {}).get("units") == "Pounds":
            load_lb = min(load_lb, slot_max[j["group"]])
        tons = (tare[j["group"]] + load_lb) / 2000.0
        bl += base_pay(tons, mi)
        sl += mi
    for j in empty:
        mi = miles[j["from"]][j["to"]]
        be += base_pay(tare[j["group"]] / 2000.0, mi)
        se += mi
    rate_l, rate_e = round(bl / sl), round(be / se)
    mean_l = bl / len(loaded)
    pay = {"loadedPerMile": rate_l, "emptyPerMile": rate_e,
           "config": {"loadedBase": 0, "loadedPerMile": rate_l, "emptyBase": 0, "emptyPerMile": rate_e, "zero": False},
           "source": "fitted so these jobs pay in all what the base game pays for them: $60 terminal fee + $0.12 x "
                     "gross short tons x sqrt(miles) a car (Railroader 0.6.3), gross tons = the group's mean empty weight + DV's mass for the cargo, "
                     "capped at the car's slot; empties at tare",
           "baseGameMeanLoaded": round(mean_l, 1), "meanLoadedMiles": round(sl / len(loaded), 2),
           "note": "Main.rl prices a car as pay.loadedBase + pay.loadedPerMile x miles (Config.json); set the block in "
                   "'config' in the DV pack's Config.json for pay = rate x distance."}

    # engine spot: the Harbor's longest locomotive spawn track (its turntable stalls are 47 m), 20 m in from its buffer
    best = None
    for ls in st["loco_spawners"]:
        if "[HB]" not in ls["track"]:
            continue
        tid = ls["track"].replace("[", "").replace("]", "")
        segs = sorted(sid for sid, s in G.S.items() if any(dv[0] == tid for dv in s["_dv"]))
        total = sum(G.length(x) for x in segs)
        for sid in segs:
            for end in ("a", "b"):
                if len(G.at[G.S[sid][end]]) == 1 and (best is None or total > best[0]):
                    best = (total, sid, end, tid)
    engine = {"segment": best[1], "end": best[2], "distance": 20.0} if best else None
    if best is None or best[0] < 60.0:
        problems.append("engine spot: no Harbor spawn track of 60 m with a buffer (have %s)" % (best,))
    else:
        notes.append("engine spot on %s (%.0f m), 20 m from its buffer; Main.rl's later tries, 30 m on, run off it"
                     % (best[3], best[0]))

    yards_out = {}
    for y in yards:
        s = stations[y]
        pools = {}
        for role in ("inbound", "outbound", "storage", "loading"):
            cs = roles[y][role]
            m = sum(tracks[c]["length"] for c in cs)
            capc = sum(int(math.floor(tracks[c]["length"] / CAR_M)) for c in cs)
            pools[role] = {"tracks": len(cs), "metres": round(m, 1), "spanMetres": round(sum(tracks[c]["spanLength"] for c in cs), 1),
                           "spanUsableMetres": round(sum(tracks[c]["spanUsable"] for c in cs), 1),
                           "cars": capc, "room": int(math.floor(ROOM * capc))}
        yards_out[y] = {"name": s["name"], "pos": s["pos"], "pools": pools,
                        "origins": {"loaded": sorted(roles[y]["outbound"]) if loads_at[y] else [],
                                    "empty": sorted(roles[y]["storage"]) if any(j["from"] == y for j in empty) else []},
                        "destinations": {"loaded": {grp: sorted(roles[y]["inbound"]) for grp in sorted(receives[y])},
                                         "empty": {grp: sorted(roles[y]["storage"]) for grp in sorted(loads_at[y])}},
                        "loads": sorted(loads_at[y]), "receives": sorted(receives[y])}
    empties = {grp: {"carTypes": groups[grp]["carTypes"], "cars": groups[grp]["cars"],
                     "loadedAt": [y for y in yards if grp in loads_at[y]],
                     "returnedFrom": sorted({j["from"] for j in empty if j["group"] == grp})}
               for grp in GROUPS}

    tab = {
        "about": "The refill script's data for the Derail Valley map, read by Main.rl: generated, so don't edit it "
                 "by hand. tracks: each DV freight track's "
                 "RepairTrack component '<industry>.track', its yard, role, and the stretch Main.rl places cars on: "
                 "'parts', its segments from the stub end (each usable 'from'..'to' m from its 'farEnd'), 'length' m "
                 "in all (spanLength: the whole DV track). "
                 "loaded and empty: the two hauls, one per cargo or car group and yard pair. miles: yard to yard along "
                 "track. carLengths: m a car takes in a cut. cargo: DV's 100 cargo types and their Railroader group, "
                 "load and match. pay: the rate a mile and its source.",
        "map": MAP_ID,
        "stateIndustry": STATE_INDUSTRY,
        "interchange": INTERCHANGE,
        "worldProbe": WORLD_PROBE,
        "engineSpot": engine,
        "yards": yards_out,
        "tracks": tracks,
        "loaded": loaded,
        "empty": empty,
        "miles": miles,
        "carLengths": car_lengths,
        "groups": groups,
        "empties": empties,
        "cargo": cargo,
        "pay": pay,
        "reversing": reversing,
        "unreachable": unreachable,
    }

    # ---- the pools as built, and the first fill they give ----
    def pool_sum(role, key):
        return sum(yards_out[y]["pools"][role][key] for y in yards)
    built = {r: {"spanCars": int(round(pool_sum(r, "spanMetres") / CAR_M)), "spanMetres": round(pool_sum(r, "spanMetres"), 1),
                "spanUsableMetres": round(pool_sum(r, "spanUsableMetres"), 1),
                "spanUsableCars": int(round(pool_sum(r, "spanUsableMetres") / CAR_M)),
                "usableMetres": round(pool_sum(r, "metres"), 1), "usableCars": pool_sum(r, "cars")}
            for r in ("inbound", "storage", "outbound", "loading")}
    ceil_spans = int(ROOM * built["inbound"]["spanCars"]) + int(ROOM / 2 * built["storage"]["spanCars"])
    ceil_built = sum(yards_out[y]["pools"]["inbound"]["room"] for y in yards) + \
        int(ROOM / 2 * built["storage"]["usableCars"])
    # origin pools and their targets, as Main.rl's poolTargets sets them: fillShare of each pool's own metres
    origin, targets = [], {}
    for (y, k), (r, t) in sorted(pool_targets(tab).items()):
        origin.append((y, k, r))
        p = yards_out[y]["pools"][r]
        targets["%s-%s" % (y, k)] = {"target": t, "poolCars": p["cars"], "fill": round(t / p["cars"], 3) if p["cars"] else None}
    # expected demand on each destination pool: each origin pool's target spread evenly over its jobs
    demand = collections.Counter()
    for y, k, r in origin:
        jobs = [j for j in (loaded if k == "loaded" else empty) if j["from"] == y]
        t = targets["%s-%s" % (y, k)]["target"]
        for j in jobs:
            demand[(j["to"], "inbound" if k == "loaded" else "storage")] += t / len(jobs)
    over_dest = {"%s/%s" % key: {"demand": round(v, 1), "room": yards_out[key[0]]["pools"][key[1]]["room"]}
                 for key, v in sorted(demand.items()) if v > yards_out[key[0]]["pools"][key[1]]["room"]}
    sims = [simulate(tab, s) for s in range(SEEDS)]
    sim = {}
    for key in targets:
        got = sorted(r[key]["got"] for r in sims)
        sim[key] = {"target": targets[key]["target"], "gotMedian": got[len(got) // 2], "gotRange": [got[0], got[-1]]}
    short_own = {k: v for k, v in targets.items() if v["target"] > v["poolCars"]}
    short_sim = {k: v for k, v in sim.items() if v["gotMedian"] < v["target"] - 1}
    check = {
        "settings": {"fillShare": FILL_SHARE, "poolRoomShare": ROOM, "capN": CAP_N, "cutMin": CUT_MIN, "cutMax": CUT_MAX,
                     "carMeters": CAR_M, "placeFailsPerPool": PLACE_FAILS, "cutMetresBeyondCars": CUT_M},
        "built": built, "ceilingFromSpans": ceil_spans, "ceilingUsable": ceil_built,
        "yardTargetsSum": sum(v["target"] for v in targets.values()), "targets": targets,
        "targetsOverOwnRoom": short_own, "destinationsOverRoom": over_dest,
        "firstFill": {"seeds": SEEDS, "spawnedMedian": sorted(sum(r[k]["got"] for k in r) for r in sims)[SEEDS // 2],
                      "pools": sim, "short": short_sim},
    }
    match = collections.Counter(v["match"] for v in cargo.values())
    report = {
        "problems": problems, "notes": notes,
        "counts": {"yards": len(yards), "tracks": len(tracks), "loadedJobs": len(loaded), "emptyJobs": len(empty),
                   "cargoUsed": len(cargo), "cargoMatch": dict(match), "unusedDvCargo": unused_dv,
                   "skippedJobs": dict(skipped), "routesOneSided": [list(k) for k in one_sided]},
        "distances": {"pairs": len(yards) * (len(yards) - 1), "direct": sum(len(v) for v in miles.values()) - len(reversing),
                      "reversing": reversing, "unreachable": unreachable,
                      "milesRange": [min(v for d in miles.values() for v in d.values()),
                                     max(v for d in miles.values() for v in d.values())],
                      "jobMilesMedian": sorted(miles[j["from"]][j["to"]] for j in loaded)[len(loaded) // 2]},
        "pay": {k: v for k, v in pay.items() if k not in ("config", "source", "note")},
        "check": check,
    }
    return tab, report


def dump(tab):
    return (json.dumps(tab, indent=1) + "\n").encode("utf-8")


def checked_build():
    """build(), with a failed read of the DV-derived inputs (a missing key or item, a failed assertion, a short
    record) as one line rather than a traceback; DVRR_DEBUG=1 shows the traceback. Anything else is a bug here and
    keeps its traceback."""
    try:
        return build()
    except (AssertionError, KeyError, IndexError, struct.error) as e:
        if os.environ.get("DVRR_DEBUG", "") not in ("", "0"):   # DVRR_DEBUG=1: the traceback too
            raise
        import traceback
        tb = traceback.extract_tb(e.__traceback__)[-1]
        raise SystemExit("DV's data layout changed; this build can't read it (%s %s, in tables/build.py %s)"
                         % (type(e).__name__, e, tb.name))


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    tab, report = checked_build()
    if tab is None:
        for p in report["problems"]:
            print("PROBLEM", p)
        print("FAIL")
        return 1
    b = dump(tab)
    if "--check" in args:
        again, _ = checked_build()
        report["stable"] = hashlib.sha256(dump(again)).hexdigest() == hashlib.sha256(b).hexdigest()
    else:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        open(OUT, "wb").write(b)
        open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=1) + "\n")
        report["written"] = [OUT, REPORT]
    c = report["check"]
    quiet = os.environ.get("DVRR_QUIET") == "1"   # build.py, without --verbose: one plain line
    if quiet:
        n = report["counts"]
        print("  %d freight tracks, %d loaded and %d empty hauls; a fresh map gets about %d cars"
              % (n["tracks"], n["loadedJobs"], n["emptyJobs"], c["firstFill"]["spawnedMedian"]))
    else:
        print(json.dumps({"counts": report["counts"], "distances": {k: v for k, v in report["distances"].items()},
                          "pay": report["pay"], "settings": c["settings"], "built": c["built"],
                          "ceilingFromSpans": c["ceilingFromSpans"], "ceilingUsable": c["ceilingUsable"],
                          "yardTargetsSum": c["yardTargetsSum"], "targetsOverOwnRoom": c["targetsOverOwnRoom"],
                          "destinationsOverRoom": c["destinationsOverRoom"],
                          "firstFillSpawnedMedian": c["firstFill"]["spawnedMedian"], "firstFillShort": c["firstFill"]["short"],
                          "stable": report.get("stable"), "written": report.get("written")}, indent=1))
    for p in report["problems"]:
        print("PROBLEM", p)
    if report["problems"] or not quiet:
        print("PASS" if not report["problems"] else "FAIL")
    return 0 if not report["problems"] else 1


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
