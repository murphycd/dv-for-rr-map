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
_CFG = {"capN": 1300, "fillShare": 0.25, "poolRoomShare": 0.7, "carMeters": 14.0, "cutMin": 2, "cutMax": 10,
        "placeFailsPerPool": 6, "busyYardShare": 0.5, "busyYardFill": 3.5, "quietYardFill": 1.5}
_RULES = {"capN": ("int", 0, 100000), "fillShare": ("num>", 0, 1), "poolRoomShare": ("num>", 0, 1),
          "carMeters": ("num", 1, 100), "cutMin": ("int", 1, 100), "cutMax": ("int", 1, 100),
          "placeFailsPerPool": ("int", 1, 1000), "busyYardShare": ("num", 0, 1), "busyYardFill": ("num", 0, 20),
          "quietYardFill": ("num", 0, 20)}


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
BUSY_SHARE, BUSY_FILL, QUIET_FILL = _CFG["busyYardShare"], _CFG["busyYardFill"], _CFG["quietYardFill"]
CAR_M = _CFG["carMeters"]   # Main.rl's length for a car the tables give none; the pools' car counts use it too
CUT_M = 2.5   # m a placed cut takes beyond its cars: placed 1.5 m in from a free stretch, and seen with a metre's
              # margin each side (Main.rl placeOnTracks and lookAt), so the next one starts 2.5 m past its last car
SEEDS = 5
DAYS = 30             # first-fill days the report samples (each day picks its own busy yards)
STEADY_DAYS = 10      # days of morning refills the report runs with nobody delivering anything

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


# ---- the daily mix: each morning about half the yards fill to busyYardFill, the rest to quietYardFill ----

DAY_P = 46337   # a prime under sqrt(2^31): Relay's whole numbers are 32-bit and checked, so x * x never overflows


def day_hash(day, i):
    """Main.rl's dayHash: a number for yard i (its place in Tables.json's "yards", the order both read them in) on
    game day `day`, the same in both. Whole numbers below 2^31 throughout, as Relay's are 32-bit and checked."""
    x = ((day % DAY_P) * 7919 + (i + 1) * 997 + 101) % DAY_P
    for _ in range(3):
        x = (x * x + 12345) % DAY_P
    return x


def busy_yards(yards, day):
    """The yards busy on `day`, as Main.rl's busyYards picks them: the floor(n * busyYardShare + 0.5) with the lowest
    day_hash (ties by place), the yards in Tables.json's order (yards: that list)."""
    ys = list(yards)
    k = int(math.floor(len(ys) * BUSY_SHARE + 0.5))
    order = sorted(range(len(ys)), key=lambda i: day_hash(day, i) * 1000 + i)
    return {ys[i] for i in order[:k]}


def fill_of(yards, day):
    """{yard: its fill share that day}: fillShare x busyYardFill for a busy yard, x quietYardFill for the others."""
    busy = busy_yards(yards, day)
    return {y: FILL_SHARE * (BUSY_FILL if y in busy else QUIET_FILL) for y in yards}


# ---- the first fill, as Main.rl's spawnCuts does it, on lengths only ----

def pool_targets(tab, fill=None):
    """Each origin pool's target in cars as Main.rl's poolTargets sets it, from the map alone: the yard's fill share
    for the day (fill: yard -> share; fillShare when None) of the pool's track metres over the mean coupled length of
    the cars its hauls draw (each haul's cars evenly, then its hauls evenly). {(yard, kind): (role, target)}."""
    meters = collections.Counter()
    for t in tab["tracks"].values():
        meters[(t["yard"], t["role"])] += t["length"]
    out = {}
    for y in sorted(tab["yards"]):
        share = FILL_SHARE if fill is None else fill[y]
        for kind, role in (("loaded", "outbound"), ("empty", "storage")):
            jobs = [j for j in tab[kind] if j["from"] == y and j["cars"]]
            if not jobs:
                continue
            mean = sum(sum(tab["carLengths"].get(c, CAR_M) for c in j["cars"]) / len(j["cars"]) for j in jobs) / len(jobs)
            out[(y, kind)] = (role, int(math.floor(share * meters[(y, role)] / mean + 0.5)))
    return out


def simulate(tab, seed, fill=None, state=None, cap=None):
    """One morning's refill on lengths alone, as Main.rl's spawnCuts runs it: every origin pool topped up toward its
    own target (pool_targets, with the day's fill), round robin, a cut a turn; capN only stops the spawning. A
    destination pool takes cuts billed to it up to poolRoomShare of its metres, and its track with the most room
    left is the cut's destination; the cut stands on the origin track with the fewest metres used that holds it plus
    3 m, or a smaller one does where the whole cut fits nowhere. Each placed cut takes its cars' metres plus CUT_M;
    a pool stops after placeFailsPerPool failed placements. With state (the last morning's), nothing was delivered
    or moved since: every car spawned still stands on its origin track, billed. Returns (per pool, state)."""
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
    targets = pool_targets(tab, fill)
    if state is None:
        state = {"used": collections.Counter(), "billed": collections.Counter(), "dest_billed": collections.Counter(),
                 "have": collections.Counter(), "live": 0}
    used, billed, dest_billed, have = state["used"], state["billed"], state["dest_billed"], state["have"]
    origin = []
    for y in sorted(tab["yards"]):
        for kind, jobs in (("loaded", loaded_from[y]), ("empty", empty_from[y])):
            if jobs:
                role, target = targets.get((y, kind), ("outbound" if kind == "loaded" else "storage", 0))
                short = max(0, target - have[(y, kind)])
                origin.append({"yard": y, "kind": kind, "role": role, "jobs": jobs, "target": target, "short": short,
                               "got": 0, "blocked": False, "bj": set(), "bd": set(), "fails": 0})
    cap_left = (CAP_N if cap is None else cap) - state["live"]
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
            p["got"] += k
            have[(p["yard"], p["kind"])] += k
            cap_left -= k
            state["live"] += k
            progress = True
    return ({"%s-%s" % (p["yard"], p["kind"]): {"target": p["target"], "got": p["got"]} for p in origin}, state)


# ---- found locomotives and parts cars: single locations on DV's loco parking tracks and at its garages, each holding
# one found locomotive or one found boxcar of repair parts ----

SHED_SEGMENT = "SRoad_5@14056_3779.33"   # the 70 m stub DV's Garage_DE6_Slug stands at the end of
SHED_CAR = "rr/ld-f7b"
# DV's garages for its special vehicles (stations.json garages: GarageCarSpawner, by the kit it stands in), each at a
# hidden stub's end; the museum's (its relics' restoration modules and its flatbed) are left out. Each stub is a
# location whose stand-in goes there first when the save's list has it, and, through tools/dvpack/scenery.py, gets a
# shed beside it.
GARAGE_KITS = {"DE6_Slug_Garage_kit": "DE6 Slug", "DM1U_Garage_kit": "DM1U", "GarageSmallBob": "Bob",
               "Caboose_Garage_kit": "Caboose"}
# The Railroader locomotive that stands in for DV's vehicle in each garage, nearest in kind: the F7B, a cabless B unit,
# for the DE6 Slug, a cabless unit too (SHED_CAR); the SW1, the smallest switcher, for the BE2 microshunter Bob; the
# K-28T, a small odd tank engine with no tender, for the DM1U rail utility car (its stub is CS P1, by the museum);
# the A-23 American, the lightest of the old road engines, for the caboose (Railroader has no caboose that drives).
GARAGE_CARS = {"DE6 Slug": SHED_CAR, "Bob": "rr/ld-sw1", "DM1U": "rr/ls-282-k28t", "Caboose": "rr/ls-440-a23"}
GARAGE_NEAR = 25.0    # m from the garage spawner to its stub's end node
FOUND_START = 1.5     # m in from the track's usable start, as a refill cut is placed
# The found locomotives a new save gets (Config.json foundLocos.include, which must say the same; the user's call):
# each diesel once, and each steam letter class's least powerful (starting tractive effort, as the game rates it:
# TractiveEffortRating, publishedTractiveEffort or 0.85 d^2 s P / D over both cylinders; the number in each name is
# it in thousands of lb: A-23 22,624, C-25 25,181, G-16 16,691, P-18 18,000, S-23 23,328, T-17 16,873), and the
# K-28T tank, which isn't counted as a K (the K-35 is the K). B, D, F, K and L have one engine each.
FOUND_INCLUDE = ["rr/ld-f7a", "rr/ld-f7b", "rr/ld-gp9", "rr/ld-sd7", "rr/ld-sw1", "rr/ls-440-a23", "rr/ls-284-b65",
                 "rr/ls-280-c25", "rr/ls-2100-d46", "rr/ls-2102-f71", "rr/ls-262-g16", "rr/ls-282-k35",
                 "rr/ls-2442-l27", "rr/ls-462-p18", "rr/ls-060-s23", "rr/ls-460-t17", "rr/ls-282-k28t"]
# The rules every location keeps for what it may hold (found_rules; a location's "fits" lists what keeps them):
# - not at the Harbor (FOUND_NO_YARD) nor within FOUND_SIGHT m of the new game's spawn: the player starts there, and a
#   locomotive nobody has found yet belongs out on the map;
# - fetchable: a turntable stall only if the car and the smallest locomotive there is (to pull it; or pushed by hand)
#   both fit the bridge, or the stall lines up with a lead across the pit, so an engine runs straight over;
# - more than FOUND_CLEAR m (Main.rl's findMetres, 30, and a margin) from DV's loco service spots (stations.json
#   pitstops: gen.py stands each loco service's facilities by one), from the first locomotive's spot and from the
#   spawn: a player taking on water or fuel, or starting out, would find it at once;
# - no freight track (any industry's), no museum (_M-) track, nor the first locomotive's; FOUND_NOT: the interchange,
#   and the tracks tools/track/move.py lays straight (STRAIGHT); no passenger track (FOUND_NOT_ENDS). gen.py's loco
#   service takes no found track.
FOUND_NO_YARD = "HB"
FOUND_SIGHT = 1000.0  # m from the spawn
FOUND_CLEAR = 40.0    # m
FOUND_NOT = {"Y_HB_F-02-LP": "the interchange; laid straight", "Y_HB_D-07-L": "laid straight"}
FOUND_NOT_ENDS = ("-LP", "-SP")   # DV's passenger loading and storage tracks: Railroader passenger stops
# One location a turntable's stalls at most: the others stay the roundhouse's (gen.py's loco service takes a stall
# near its pitstop for its repair track: SM2 took SM T1-01-P).
FOUND_PER_TURNTABLE = 1
# The ids earlier builds placed under (KEY_FOUND_SPOT + id): one on record marks a save from before the save's own
# found settings were kept (Main.rl leaves its found cars as they are and adds none). Every LD and LS id, the DE6
# Slug's F7B ("shed"), the coach sets and the parts car pairs of the build before this one.
FOUND_OLD_IDS = ["shed", "parts-CMS", "parts-CP", "parts-CS", "parts-CW", "parts-FM"]
GAME_OFFSET = (-8000.0, 0.0, -8000.0)   # tools/dvpack/common.py OFFSET: added to a DV position for the game's
# A colour each, none a shop scheme's: DV-ish factory paints and odd shades, in the order of the sorted locomotive ids
# (the colour the DE6 Slug's F7B had in the builds before: index 28). Lettering goes cream on the dark ones, near black
# on the light ones.
FOUND_COLOURS = ["#C8102E", "#E35205", "#00843D", "#F2A900", "#5B2C83", "#0072CE", "#7A9A01", "#A4343A", "#008C95",
                 "#DA291C", "#6D2077", "#B9975B", "#00A3AD", "#E87722", "#3A5DAE", "#84BD00", "#9B2242", "#FFB81C",
                 "#4C8C2B", "#D50032", "#1D4F91", "#C69214", "#7D3F98", "#00965E", "#E10098", "#5C88DA", "#BE4D00",
                 "#2D6A4F", "#F4633A"]


def _lettering(hexcol):
    r, g, b = (int(hexcol[i:i + 2], 16) for i in (1, 3, 5))
    return "#1A1A1A" if 0.299 * r + 0.587 * g + 0.114 * b > 150 else "#F2E6C9"


def _has(groups, *classes):
    """Whether a selector Element.<classes> matches one of the groups (each a space-separated class list)."""
    return any(set(classes) <= set(g.split()) for g in groups)


def _shade(hexcol, k):
    r, g, b = (int(hexcol[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02X%02X%02X" % tuple(int(round(v * k)) for v in (r, g, b))


def paint_for(defn, colour):
    """The inline style overrides for one car, on the selectors and properties the game's own customize window
    registers for it (the packs' Scripts/*.rl registerStyleProperty), and only where its renderer groups and decals
    carry them: the game warns of an override that matches nothing on the car (CarStyle.ReportStrandedOverrides).
    A diesel's body paint 1 and 2 (its scheme's paint map takes them), a steam locomotive's boiler jacket and cab
    walls (its "body" class can be the cylinders'), a tender's body, and the lettering. None when nothing matches."""
    out = {}
    rg, dc = defn.get("rendererGroups", []), defn.get("decals", [])
    if defn["type"] == "LD" and _has(rg, "body"):
        out["Renderer.body"] = {"color1": colour, "color2": _shade(colour, 0.55)}
    if defn["type"] == "LT" and _has(rg, "body"):
        out["Renderer.body"] = {"color": colour}
    if defn["type"] == "LS":
        if _has(rg, "jacketing"):
            out["Renderer.jacketing"] = {"color": colour}
        if _has(rg, "cab", "cabWalls"):
            out["Renderer.cab.cabWalls"] = {"color": colour}
    if _has(dc, "lettering"):
        out["Decal.lettering"] = {"color": _lettering(colour)}
    elif _has(dc, "railroadName"):
        out["Decal.railroadName"] = {"color": _lettering(colour)}
    return out or None


def plain_for(defn):
    """The inline overrides that blank a car's railroad lettering while nobody has found it: the text of each decal
    that letters the railroad's name or reporting mark (nameDecals: the game's default text is the player's railroad
    name and mark) set to "". Main.rl drops them when a player finds it. None when the car has none."""
    out = {}
    for cls in ("railroadName", "reportingMark"):
        if _has(defn.get("nameDecals", []), cls):
            out["Decal." + cls] = {"text": ""}
    return out or None


def consist_metres(car, locos):
    """The metres a locomotive and the tender placeTrain adds take in a cut: each car's length + 1.0 m (GAP_M), as
    Main.rl's LOCO_M counts them, rounded up to 0.1 m."""
    d = locos[car]
    m = d["length"] + GAP_M
    if d.get("tender") in locos:
        m += locos[d["tender"]]["length"] + GAP_M
    return math.ceil(round(m * 10.0, 6)) / 10.0


def found_locos(G, st, inds, engine, engine_tid, tts, locos, cars, styles, problems, notes):
    """{tracks, spots, models, parts, ...}: the single locations found locomotives and parts cars stand at, and what
    Main.rl needs to place any base-game locomotive at one. Locations: DV's loco spawn tracks (stations.json
    loco_spawners) that are no freight track, no museum track and not the first locomotive's, and the stubs of DV's
    garages; each as Main.rl places on it (track_entry: the run from its stub end, kept clear of a switch's fouling
    point and 3 m off a buffer), with what keeps the rules there (fits: car ids) laid from FOUND_START m in, and one
    stall a turntable (the longest, the last by id on a tie). A location that fits nothing is left out. Each spot
    (a location): {id, track, town, u, metres (the most anything that fits takes there), room, standIn (a garage's
    car), fits, rank (by room, then id: the order a locomotive takes them in), partsRank (towns with a loco service
    first, then by id)}. models: each LD and LS {car, name, metres, paint, tenderPaint, plain, tenderPlain, colour,
    basePrice, rank (longest first, then by id)}."""
    freight = {x for v in inds.values() for x in v["segments"]}
    by_dv = collections.defaultdict(list)
    for sid in sorted(G.S):
        for dv in G.S[sid]["_dv"]:
            by_dv[dv[0]].append(sid)
    tracks = {}

    def add(key, name, yard, segs):
        try:
            e = track_entry(G, {"segments": segs, "length": round(sum(G.length(x) for x in segs), 3)})
        except AssertionError:
            notes.append("found locations: %s skipped, it isn't one run without a switch" % name)
            return
        tracks[key] = {"name": name, "yard": yard, "segment": e["segment"], "farEnd": e["farEnd"],
                       "inset": e["inset"], "length": e["length"], "parts": e["parts"], "ends": e["ends"]}
    for ls in sorted(st["loco_spawners"], key=lambda x: x["track"]):
        tid = ls["track"].replace("[", "").replace("]", "")
        segs = sorted(set(by_dv.get(tid, [])))
        if not segs or tid == engine_tid or tid in tracks or "_M-" in tid or any(x in freight for x in segs):
            continue
        add(tid, "%s %s" % (tid.split("_")[1], tid.split("_", 2)[2]), tid.split("_")[1], segs)
    garages = garage_stubs(G, st, freight, problems)   # {label: segments}: DV's special vehicles' stubs
    if garages.get("DE6 Slug") != [SHED_SEGMENT]:
        problems.append("found locomotives: no shed stub %s at DV's DE6 Slug garage (have %s)"
                        % (SHED_SEGMENT, garages.get("DE6 Slug")))
    sheds = {}     # label -> track key
    for label, segs in sorted(garages.items()):
        same = [k for k, t in sorted(tracks.items()) if segs[0] in {p["segment"] for p in t["parts"]}]
        if same:
            sheds[label] = same[0]            # a loco spawn track too (DM1U: CS P1)
            continue
        key = "shed" if label == "DE6 Slug" else "garage-" + label.lower().replace(" ", "-")
        add(key, "%s garage stub" % label, "shed", segs)
        if key in tracks:
            sheds[label] = key
    ids = sorted(k for k, v in locos.items() if v["type"] in ("LD", "LS"))
    models = {}
    for i, c in enumerate(ids):
        d = locos[c]
        col = FOUND_COLOURS[i % len(FOUND_COLOURS)]
        tender = d.get("tender") if d.get("tender") in locos else None
        models[c] = {"car": c, "name": d["name"], "metres": consist_metres(c, locos), "paint": paint_for(d, col),
                     "tenderPaint": paint_for(locos[tender], col) if tender else None, "plain": plain_for(d),
                     "tenderPlain": plain_for(locos[tender]) if tender else None, "colour": col,
                     "basePrice": d["basePrice"]}
    for r, c in enumerate(sorted(ids, key=lambda c: (-models[c]["metres"], c))):
        models[c]["rank"] = r
    # the museum's boards in class and number order: the steam classes by letter and number, then the diesels
    num = lambda nm: int("".join(ch for ch in nm.split()[0].split("-")[-1] if ch.isdigit()) or 0)
    for r, c in enumerate(sorted(ids, key=lambda c: (locos[c]["type"] != "LS", models[c]["name"][0] if locos[c]["type"] == "LS" else "",
                                                     num(models[c]["name"]) if locos[c]["type"] == "LS" else 0, models[c]["name"]))):
        models[c]["signRank"] = r
        models[c]["sign"] = sign_text(models[c]["name"])
    parts = parts_car(cars, styles, problems)
    rules = found_rules(G, st, engine, engine_tid, tts, locos, freight)
    stand = {key: GARAGE_CARS[label] for label, key in sheds.items() if label in GARAGE_CARS}
    pits = [(p["pos"][0], p["pos"][2]) for p in st.get("pitstops", [])]
    sts = [(x["pos"][0], x["pos"][2], x["yard"]) for x in st.get("stations", [])]
    near_st = lambda q: min(sts, key=lambda a: (math.hypot(q[0] - a[0], q[1] - a[1]), a[2]))[2]
    # a town has a loco service when a pitstop's nearest station is it (as gen.py's services go)
    service = {near_st(q) for q in pits} if sts else set()
    spots, why_not = [], {}
    for key, t in sorted(tracks.items()):
        room = round(t["length"] - FOUND_START, 2)
        fit = [c for c in ids if models[c]["metres"] <= room and not rules(key, t, FOUND_START, models[c]["metres"])]
        if parts and parts["metres"] <= room and not rules(key, t, FOUND_START, parts["metres"]):
            fit.append(parts["car"])
        if not fit:
            why_not[key] = rules(key, t, FOUND_START, rules.small[0]) or ["no room"]
            continue
        town = t["yard"] if t["yard"] != "shed" else near_st(_xz(G, t, FOUND_START))
        metres = max([models[c]["metres"] for c in fit if c in models] + [parts["metres"] if parts and parts["car"] in fit else 0])
        spots.append({"id": key, "track": key, "town": town, "u": FOUND_START, "metres": metres, "room": room,
                      "standIn": stand.get(key), "fits": fit, "service": town in service})
    # one stall a turntable: the longest, the last by id on a tie
    keep = {}
    for s in spots:
        if s["track"] in rules.stall:
            tk = rules.stall[s["track"]][2]
            if tk not in keep or (s["room"], s["id"]) > (keep[tk]["room"], keep[tk]["id"]):
                keep[tk] = s
    for s in [s for s in spots if s["track"] in rules.stall and keep[rules.stall[s["track"]][2]] is not s]:
        spots.remove(s)
        why_not[s["track"]] = ["another stall of turntable %s is the location there" % rules.stall[s["track"]][2]]
    for r, s in enumerate(sorted(spots, key=lambda s: (s["room"], s["id"]))):
        s["rank"] = r
    for r, s in enumerate(sorted(spots, key=lambda s: (not s["service"], s["id"]))):
        s["partsRank"] = r
    for key, s in sorted(stand.items()):
        if not any(x["track"] == key and s in x["fits"] for x in spots):
            problems.append("found locomotives: %s can't stand at the end of %s: %s"
                            % (s, tracks[key]["name"], "; ".join(why_not.get(key, ["it breaks a rule"]))))
    used = {s["track"] for s in spots}
    return {"tracks": {k: v for k, v in tracks.items() if k in used}, "spots": spots, "models": models,
            "parts": parts, "include": list(FOUND_INCLUDE), "oldIds": ids + FOUND_OLD_IDS,
            "oldSpots": {"shed": dict(models[SHED_CAR], colour=FOUND_COLOURS[len(ids) % len(FOUND_COLOURS)],
                                      paint=paint_for(locos[SHED_CAR], FOUND_COLOURS[len(ids) % len(FOUND_COLOURS)]))}
            if SHED_CAR in models else {},
            "rules": rules, "sheds": sheds, "notUsed": {tracks[k]["name"]: v for k, v in sorted(why_not.items())}}


def found_plan(include, spots, models, parts, most, per_town):
    """What Main.rl's foundPlan places for a save's list (the same steps, so the tables can report and check the
    default): {"locos": [{id, car, track}], "parts": [{id, track}], "unknown": [ids], "noRoom": [ids]}. Each location
    holds one thing. First each garage's stand-in on its stub, when the list has it; then each model the list has once
    (the longest first), then each repeat; each on the free location that fits it in the town with the fewest so far,
    the tightest first (rank). Then parts cars on what's left, by partsRank, at most per_town a town and most in all.
    Ids: the car's id, "<car>#2" for a second of it, and so on; "parts-<town>-<n>" for parts cars."""
    want = [c for c in include if c in models]
    out = {"locos": [], "parts": [], "unknown": [c for c in include if c not in models], "noRoom": []}
    free = list(spots)
    town = collections.Counter()
    seen = collections.Counter()

    def take(c, s):
        seen[c] += 1
        out["locos"].append({"id": c if seen[c] == 1 else "%s#%d" % (c, seen[c]), "car": c, "track": s["track"]})
        free.remove(s)
        town[s["town"]] += 1
    for s in list(spots):
        if s["standIn"] in want and s["standIn"] in s["fits"]:
            want.remove(s["standIn"])
            take(s["standIn"], s)
    firsts, again = [], []
    for c in want:
        (again if c in seen or c in firsts else firsts).append(c)
    for group in (firsts, again):
        for c in sorted(group, key=lambda c: models[c]["rank"]):
            fit = [s for s in free if c in s["fits"]]
            if not fit:
                out["noRoom"].append(c)
                continue
            take(c, min(fit, key=lambda s: town[s["town"]] * 1000 + s["rank"]))
    pt = collections.Counter()
    for s in sorted(free, key=lambda s: s["partsRank"]):
        if parts and len(out["parts"]) < most and pt[s["town"]] < per_town and parts["car"] in s["fits"]:
            pt[s["town"]] += 1
            out["parts"].append({"id": "parts-%s-%d" % (s["town"], pt[s["town"]]), "track": s["track"]})
    return out


# The found coaches: three Pullman cars on one of DV's passenger storage tracks (-SP) in each town that has one, all in
# one paint scheme the game offers to both car types (set on each car, so none rolls its own). Three sets have the
# observation car at one end: the Harbor's, Food Factory's and City West's, the towns with more than one such track. The
# Harbor's is the player's from the start (Main.rl places it with the first locomotive, owned); the rest are found as
# the locomotives are. COACH_SETS: town -> the cars, head first: placeTrain lays the head at u + metres and the last
# car at u, at the track's stub end.
COACH = "rr/pb-pullman-heavyweight-early"
COACH_OBS = "rr/pbo-pullman-heavyweight-early"
COACH_SCHEME = "rr/style-pullman-green"
COACH_TOWNS = ("CW", "FF", "GF", "HB", "MF")
COACH_OBS_TOWNS = ("CW", "FF", "HB")
COACH_OWNED = "HB"
COACH_SETS = {y: [COACH, COACH, COACH_OBS if y in COACH_OBS_TOWNS else COACH] for y in COACH_TOWNS}
COACH_TYPES = ("PB", "PBO")   # coaches and observation cars: no baggage, mail or combine


# The found parts cars (the user's call): single boxcars full of repair parts, each on a location of its own that no
# found locomotive took (Main.rl's foundPlan, found_plan), at most PARTS_PER_TOWN a town and PARTS_MOST in all
# (Config.json foundLocos.partsCars and partsPerTown, which must say the same). Three by default (round 9: the free
# parts about half of what restoring every found locomotive takes), the three locations the default list leaves. All in one colour no other car has
# (PARTS_COLOUR, over PARTS_SCHEME), full to the car's capacity.
PARTS_CAR = "rr/xm-boxcar04"          # 41ft Ribbed Boxcar: 105,000 lb, 12.4 m
PARTS_LOAD = "rr/repair-parts"
PARTS_SCHEME = "rr/style-oxide-red"   # offered to X*: the colour goes over it
PARTS_COLOUR = "#D8DEE4"              # pale grey: no shop scheme's, no found locomotive's
PARTS_MOST = 3
PARTS_PER_TOWN = 2


def parts_car(cars, styles, problems):
    """The found parts car, as Main.rl places one: {car, name, metres, scheme, paint, plain, load}; None when
    rr-defs.json hasn't it."""
    d = cars.get(PARTS_CAR)
    if d is None or not any(s["required"] in ("", PARTS_LOAD) for s in d.get("slots", [])):
        problems.append("found parts cars: %s isn't a car that takes %s in rr-defs.json" % (PARTS_CAR, PARTS_LOAD))
        return None
    sch = styles.get(PARTS_SCHEME)
    if sch is None or not type_filter(sch["carTypeFilter"], d["type"]):
        problems.append("found parts cars: %s isn't offered to %s" % (PARTS_SCHEME, PARTS_CAR))
    return {"car": PARTS_CAR, "name": "boxcar of repair parts",
            "metres": math.ceil(round((d["length"] + GAP_M) * 10.0, 6)) / 10.0, "scheme": PARTS_SCHEME,
            "paint": paint_xm(d, PARTS_COLOUR), "plain": plain_for(d), "load": PARTS_LOAD}


def paint_xm(defn, colour):
    """A freight car's body colour and its lettering's, on the selectors it has (rendererGroups body, decals
    lettering): None when it has neither."""
    out = {}
    if _has(defn.get("rendererGroups", []), "body"):
        out["Renderer.body"] = {"color": colour}
    if _has(defn.get("decals", []), "lettering"):
        out["Decal.lettering"] = {"color": _lettering(colour)}
    return out or None


def type_filter(query, car_type):
    """Whether a paint scheme's carTypeFilter offers it to the car type, as the game reads one (CarTypeFilter.Matches:
    comma-separated, "X*" a prefix, else the type itself, case ignored)."""
    for q in str(query or "").split(","):
        if q.endswith("*"):
            if car_type.startswith(q[:-1]):
                return True
        elif q.lower() == car_type.lower():
            return True
    return False


def found_coaches(G, st, inds, engine_tid, cars, styles, problems):
    """{tracks, sets}: the found coaches (COACH_SETS). Each town's set on its passenger storage track (a DV track id
    ending -SP) with the most usable metres (the first by name on a tie), no freight track nor the first
    locomotive's; laid from FOUND_START m in from its stub end, as a found locomotive is. Each set: its cars, the
    metres they take (each car's length + GAP_M), the scheme, and plain (the railroad lettering blanked while nobody
    has found it, as for the locomotives); owned for the Harbor's."""
    freight = {x for v in inds.values() for x in v["segments"]}
    by_dv = collections.defaultdict(set)
    for sid in sorted(G.S):
        for dv in G.S[sid]["_dv"]:
            by_dv[dv[0]].add(sid)
    tracks, sets = {}, []
    for y in COACH_TOWNS:
        best = None
        for tid in sorted(t for t in by_dv if t.startswith("Y_%s_" % y) and t.endswith("-SP")):
            segs = sorted(by_dv[tid])
            if tid == engine_tid or any(x in freight for x in segs):
                continue
            try:
                e = track_entry(G, {"segments": segs, "length": round(sum(G.length(x) for x in segs), 3)})
            except AssertionError:
                continue
            if best is None or e["length"] > best[1]["length"] + 1e-9:
                best = (tid, e)
        ids = COACH_SETS[y]
        bad = [c for c in ids if c not in cars or cars[c]["type"] not in COACH_TYPES]
        if bad:
            problems.append("found coaches: %s isn't a coach or observation car in rr-defs.json" % ", ".join(bad))
            continue
        if best is None:
            problems.append("found coaches: %s has no passenger storage track (-SP) to stand them on" % y)
            continue
        tid, e = best
        m = math.ceil(round(sum(cars[c]["length"] + GAP_M for c in ids) * 10.0, 6)) / 10.0
        if FOUND_START + m > e["length"]:
            problems.append("found coaches: %s's %.1f m don't fit %s (%.1f m)" % (y, m, tid, e["length"]))
            continue
        tracks[tid] = {"name": "%s %s" % (y, tid.split("_", 2)[2]), "yard": y, "segment": e["segment"],
                       "farEnd": e["farEnd"], "inset": e["inset"], "length": e["length"], "parts": e["parts"],
                       "ends": e["ends"]}
        plain = {}
        for c in ids:
            plain.update(plain_for(cars[c]) or {})
        # what Main.rl lays for another count of cars (Config.json foundLocos.coachCars): coaches, the observation
        # car last where the set has one, as many as fit the track (most)
        cm = {c: round(cars[c]["length"] + GAP_M, 3) for c in sorted(set(ids))}
        most = 0
        while FOUND_START + cm[COACH] * most + cm[ids[-1]] <= e["length"] - 0.05:
            most += 1
        sets.append({"id": "coaches-" + y, "cars": ids, "name": "Pullman cars", "track": tid, "u": FOUND_START,
                     "metres": m, "scheme": COACH_SCHEME, "paint": None, "plain": plain or None,
                     "owned": y == COACH_OWNED, "coach": COACH, "last": ids[-1], "carMetres": cm, "most": most})
    sch = styles.get(COACH_SCHEME)
    if sch is None:
        problems.append("found coaches: no paint scheme %s in rr-defs.json" % COACH_SCHEME)
    else:
        for c in sorted({c for ids in COACH_SETS.values() for c in ids}):
            if c in cars and not type_filter(sch["carTypeFilter"], cars[c]["type"]):
                problems.append("found coaches: %s isn't offered to %s (%s)" % (COACH_SCHEME, c, cars[c]["type"]))
    return {"tracks": tracks, "sets": sets}


def garage_stubs(G, st, freight, problems):
    """{label: [segment]}: the stub each of DV's garages (GARAGE_KITS, by stations.json garages' kit) stands at the
    end of: the segment at the end node (one segment) within GARAGE_NEAR m of the spawner."""
    ends = [n for n, ss in G.at.items() if len(ss) == 1]
    out = {}
    for g in st.get("garages", []):
        label = next((GARAGE_KITS[k] for k in g.get("kit", []) if k in GARAGE_KITS), None)
        if label is None:
            continue
        x, z = g["pos"][0], g["pos"][2]
        d, n = min((math.hypot(G.N[n]["position"][0] - x, G.N[n]["position"][2] - z), n) for n in ends)
        if d > GARAGE_NEAR:
            problems.append("found locomotives: DV's %s garage has no stub end within %.0f m (%.0f m)" % (label, GARAGE_NEAR, d))
            continue
        segs = list(G.at[n])     # the end segment: a branch's stub runs on through plain nodes to its switch
        if any(x in freight for x in segs):
            problems.append("found locomotives: DV's %s garage stub is a freight track" % label)
            continue
        out[label] = sorted(segs)
    return out


def _xz(G, track, u):
    p = spot_position(G, track, u)
    return (p[0] - GAME_OFFSET[0], p[2] - GAME_OFFSET[2])


def found_rules(G, st, engine, engine_tid, tts, locos, freight):
    """The rules a found locomotive's spot keeps (the note at FOUND_NO_YARD): a function (track key, track, u,
    metres, points) -> [what it breaks], points being (x, z) along the consist in DV metres (None: worked out here)."""
    hb = next(s["pos"] for s in st["stations"] if s["yard"] == FOUND_NO_YARD)
    spawn = (hb[0], hb[2])       # tools/dvpack/gen.py: spawn1 stands above the Harbor's area, at its station
    pits = [(p["pos"][0], p["pos"][2]) for p in st.get("pitstops", [])]
    first = []
    if engine and engine_tid:
        segs = sorted({sid for sid, s in G.S.items() if any(dv[0] == engine_tid for dv in s["_dv"])})
        e = track_entry(G, {"segments": segs, "length": round(sum(G.length(x) for x in segs), 3)})
        # the first locomotive stands engine["distance"] m in from its buffer, its length on: count the stub's 45 m
        first = [_xz(G, e, float(u)) for u in range(0, 46)]
    small = min((consist_metres(c, locos), c) for c, v in sorted(locos.items()) if v["type"] in ("LD", "LS"))
    stall = {}
    for tk, tt in sorted(tts.items()):
        n = tt["subdivisions"]
        leads = [r["stop"] for r in tt["_rims"].values() if not r["track_id"].startswith("Y_")]
        for r in tt["_rims"].values():
            if r["track_id"].startswith("Y_"):
                straight = n % 2 == 0 and any(lead == (r["stop"] + n // 2) % n for lead in leads)
                stall[r["track_id"]] = (2.0 * tt["radius"], straight, tk)

    def check(key, track, u, m, pts=None, stall_m=None):
        """stall_m: the metres the turntable rule takes with the smallest locomotive (one car of a parts pair, which
        a player takes off the stall a car at a time); m when None."""
        if pts is None:
            pts = [_xz(G, track, u + m * i / 8.0) for i in range(9)]
        bad = []
        segs = [p["segment"] for p in track["parts"]]
        if track["yard"] == FOUND_NO_YARD:
            bad.append("at the Harbor")
        if key == engine_tid or "_M-" in key or key in FOUND_NOT or any(x in freight for x in segs):
            bad.append("on a freight, museum, interchange or straightened track, or the first locomotive's")
        if key.startswith("Y_") and key.endswith(FOUND_NOT_ENDS):
            bad.append("on a passenger track (a passenger stop)")
        sm = m if stall_m is None else stall_m
        if key in stall and not stall[key][1] and sm + small[0] > stall[key][0]:
            bad.append("a turntable stall: it and the smallest locomotive (%s), %.1f m, overhang the %.0f m bridge"
                       % (small[1], sm + small[0], stall[key][0]))
        near = lambda qs: min((math.hypot(p[0] - q[0], p[1] - q[1]) for p in pts for q in qs), default=1e9)
        if near([spawn]) <= FOUND_SIGHT:
            bad.append("%.0f m from the spawn" % near([spawn]))
        if near(pits) <= FOUND_CLEAR:
            bad.append("%.1f m from a loco service spot" % near(pits))
        if near(first) <= FOUND_CLEAR:
            bad.append("%.1f m from the first locomotive" % near(first))
        return bad
    check.stall = stall
    check.small = small
    return check


# The museum's name boards (the user's call): one board a City South museum stall, naming a found locomotive of the
# save's list (Main.rl's museumSigns posts them through the game's sign store, so they follow Config.json
# foundLocos.include), in the order of the list's models by class and number (signRank). The stalls in the order of
# their DV ids, but the repair track's (MUSEUM_NOT). Each stall's board stands between it and the next stall round the
# turntable (the next stop: the next DV id), halfway between their centre lines, MUSEUM_SIGN_R m from the turntable's
# centre (else the nearest radius in MUSEUM_SIGN_RS that clears): outside a pit of MUSEUM_PIT m (the optional museum
# mod's bigger turntable) and in front of its roundhouse's wall (32 m or more out). Its face toward the pit, at rail
# height, at least MUSEUM_SIGN_CLEAR m from every track's centre (tools/dvpack/signs.py OTHER_CLEAR, as the speed
# boards keep from another track). The speed boards' prefab (tsr) in a pale colour; the face shows the name, cut to
# MUSEUM_SIGN_TEXT characters (the game's own limit for a player's sign) at a word, and the tooltip the whole name.
MUSEUM_TT = "TT.10212_1481"
MUSEUM_NOT = {"Y_CS_M-26-P": "the museum's repair track (gen.py's loco service)"}
MUSEUM_SIGN_R = 30.0      # m from the turntable's centre: neighbouring stalls stand 5.2 m apart there
MUSEUM_SIGN_RS = (30.0, 30.25, 30.5, 30.75, 31.0, 29.75, 29.5, 29.25, 29.0, 28.75, 28.5, 28.25, 28.0, 27.75, 27.5)
MUSEUM_PIT = 26.0         # m: the museum mod's turntable radius; a board stands at least 1.5 m outside it
MUSEUM_SIGN_CLEAR = 2.1336 + 0.3   # m: signs.py OTHER_CLEAR, a board's edge CAR_CLEAR off any track's centre
MUSEUM_SIGN_TEXT = 16
MUSEUM_SIGN_COLOR = "#F2F2F2"


def museum_signs(G, tts, by_dv, problems):
    """[{stall, next, px, py, pz, rx, ry, rz, clearM, fromCentreM}]: a pose for each museum stall's name board (game
    coordinates, degrees), in the stalls' order; clearM: its pivot's distance to the nearest track's centre."""
    tt = tts.get(MUSEUM_TT)
    if tt is None:
        problems.append("museum signs: no turntable %s" % MUSEUM_TT)
        return []
    cx, cz = tt["position"][0], tt["position"][2]
    n = tt["subdivisions"]
    stop = {r["track_id"]: r["stop"] for r in tt["_rims"].values()}
    at_stop = {r["stop"]: r["track_id"] for r in tt["_rims"].values()}
    stalls = sorted(t for t in stop if t.startswith("Y_CS_M-") and t not in MUSEUM_NOT and t not in FUEL_SETS)
    near = []          # every segment's polyline near the turntable, (x, z) in DV metres
    for sid in sorted(G.S):
        s = G.S[sid]
        a, b = G.N[s["a"]]["position"], G.N[s["b"]]["position"]
        if min(math.hypot(a[0] - cx, a[2] - cz), math.hypot(b[0] - cx, b[2] - cz)) < 80.0 + G.length(sid):
            pts, _ = G.poly(sid, s["a"])
            near.append(np.array([(float(p[0]), float(p[2])) for p in pts]))

    def gap(q):
        best = 1e9
        for P in near:
            A, B = P[:-1], P[1:]
            ab = B - A
            t = np.clip(((q - A) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
            best = min(best, float(np.min(np.hypot(*(A + ab * t[:, None] - q).T))))
        return best

    def entry(tid):
        segs = sorted(set(by_dv.get(tid, [])))
        return track_entry(G, {"segments": segs, "length": round(sum(G.length(x) for x in segs), 3)})

    def at_r(e, r):
        """(x, z) on the stall's centre line r m from the turntable's centre, and the rail's height there."""
        us = [i * 0.25 for i in range(int(e["length"] / 0.25) + 1)]
        u = min(us, key=lambda u: abs(math.hypot(*(np.array(_xz(G, e, u)) - (cx, cz))) - r))
        return np.array(_xz(G, e, u)), spot_position(G, e, u)[1]
    out = []
    for tid in stalls:
        nxt = at_stop.get((stop[tid] + 1) % n)
        if nxt is None or not nxt.startswith("Y_CS_M-"):
            problems.append("museum signs: %s has no stall after it round the turntable" % tid)
            continue
        try:
            e, f = entry(tid), entry(nxt)
        except AssertionError:
            problems.append("museum signs: %s or %s isn't one run" % (tid, nxt))
            continue
        got = None
        for r in MUSEUM_SIGN_RS:
            (qa, ya), (qb, yb) = at_r(e, r), at_r(f, r)
            p = (qa + qb) / 2.0
            c = gap(p)
            if c >= MUSEUM_SIGN_CLEAR and math.hypot(p[0] - cx, p[1] - cz) >= MUSEUM_PIT + 1.5:
                got = (p, (ya + yb) / 2.0, c)
                break
        if got is None:
            problems.append("museum signs: no spot between %s and %s %.1f to %.1f m out clears every track by %.2f m"
                            % (tid, nxt, min(MUSEUM_SIGN_RS), max(MUSEUM_SIGN_RS), MUSEUM_SIGN_CLEAR))
            continue
        p, y, c = got
        d = (p - (cx, cz)) / math.hypot(p[0] - cx, p[1] - cz)      # out from the pit
        out.append({"stall": tid, "next": nxt, "px": round(float(p[0]) + GAME_OFFSET[0], 3), "py": round(y, 3),
                    "pz": round(float(p[1]) + GAME_OFFSET[2], 3), "rx": 0.0,
                    "ry": round(math.degrees(math.atan2(-d[0], -d[1])) % 360.0, 2), "rz": 0.0,
                    "clearM": round(c, 3), "fromCentreM": round(math.hypot(p[0] - cx, p[1] - cz), 2)})
    for i, a in enumerate(out):
        for b in out[i + 1:]:
            if math.hypot(a["px"] - b["px"], a["pz"] - b["pz"]) < 1.0:
                problems.append("museum signs: the boards by %s and %s are under 1 m apart" % (a["stall"], b["stall"]))
    return out


# The museum's fuel cars (the user's call, round 11): a pair of coal hoppers on one stall and a pair of diesel tank
# cars on another, full, found as the parts cars and coaches are (Config.json foundLocos.fuel). The starter's models
# (Config.json firstLoco.cars). Two stalls with no name board in the default list (M-19..M-25), with a free stall
# between them and five or more from the repair track M-26; museum_signs gives them no board whatever the list. Each
# pair at the stall's inner end: its inner end FUEL_R m from the turntable's centre, so it stands outside the museum
# mod's pit (MUSEUM_PIT) by 1.5 m and more and on its shorter stalls (MUSEUM_STALL from the pit out). These models
# have no renderer group or decal on record (rr-defs.json), so no inline colour: a stock grey scheme each instead.
FUEL_SETS = {"Y_CS_M-19-P": ("fuel-coal", "rr/ht-hopper01", "rr/coal", "rr/style-hopper-dark-gray", "hoppers of coal"),
             "Y_CS_M-21-P": ("fuel-diesel", "rr/tm-tankcar01", "rr/diesel-fuel", "rr/style-tank-silver",
                             "tank cars of diesel")}
FUEL_CARS = 2
FUEL_R = 28.0          # m from the museum turntable's centre to a pair's inner end
MUSEUM_STALL = 38.1    # m: the museum mod's stalls, from its pit's edge out
FUEL_CAR_HALF = 1.6    # m: half the widest car's body (tools/dvpack/signs.py CAR_HALF)
FUEL_BOARD_HALF = 0.3  # m: half a name board's face (signs.py BOARD_HALF)


def found_fuel(G, tts, by_dv, cars, styles, rules, problems):
    """{tracks, sets}: the museum's fuel car pairs (FUEL_SETS), each a found set as the coaches are: {id, cars, name,
    track, u (the outer end, from the stall's outer buffer), metres, scheme, paint, plain, load, owned}."""
    tt = tts.get(MUSEUM_TT)
    if tt is None:
        problems.append("found fuel cars: no museum turntable %s" % MUSEUM_TT)
        return {"tracks": {}, "sets": []}
    cx, cz = tt["position"][0], tt["position"][2]
    tracks, sets = {}, []
    for tid, (sid, car, load, scheme, name) in sorted(FUEL_SETS.items()):
        d = cars.get(car)
        if d is None or not any(sl["required"] in ("", load) for sl in d.get("slots", [])):
            problems.append("found fuel cars: %s isn't a car that takes %s in rr-defs.json" % (car, load))
            continue
        sch = styles.get(scheme)
        if sch is None or not type_filter(sch["carTypeFilter"], d["type"]):
            problems.append("found fuel cars: %s isn't offered to %s" % (scheme, car))
            continue
        segs = sorted(set(by_dv.get(tid, [])))
        try:
            e = track_entry(G, {"segments": segs, "length": round(sum(G.length(x) for x in segs), 3)})
        except AssertionError:
            problems.append("found fuel cars: %s isn't one run" % tid)
            continue
        t = {"name": "%s %s" % (tid.split("_")[1], tid.split("_", 2)[2]), "yard": tid.split("_")[1],
             "segment": e["segment"], "farEnd": e["farEnd"], "inset": e["inset"], "length": e["length"],
             "parts": e["parts"], "ends": e["ends"]}
        cm = math.ceil(round((d["length"] + GAP_M) * 10.0, 6)) / 10.0
        metres = round(cm * FUEL_CARS, 2)
        us = [i * 0.05 for i in range(int(t["length"] / 0.05) + 1)]
        # the stub end is the stall's outer buffer: the pair's inner end at u + metres
        u = round(min(us, key=lambda v: (abs(math.hypot(*(np.array(_xz(G, t, v)) - (cx, cz))) - FUEL_R), v)) - metres, 2)
        if u < 0.0 or u + metres > t["length"] + 1e-6:
            problems.append("found fuel cars: no room for the pair on %s" % t["name"])
            continue
        st = rules.stall.get(tid)
        if st is None or (not st[1] and cm + rules.small[0] > st[0]):
            problems.append("found fuel cars: %s isn't a stall a car of the pair comes off with the smallest locomotive" % t["name"])
            continue
        tracks[tid] = t
        sets.append({"id": sid, "cars": [car] * FUEL_CARS, "name": name, "track": tid, "u": u, "metres": metres,
                     "scheme": scheme, "paint": None, "plain": None, "load": load, "owned": False})
    return {"tracks": tracks, "sets": sets}


def sign_text(name):
    """A board's face: the name, cut at a word to MUSEUM_SIGN_TEXT characters (the first word when even it is
    longer)."""
    words, out = name.split(), ""
    for w in words:
        if len((out + " " + w).strip()) > MUSEUM_SIGN_TEXT:
            break
        out = (out + " " + w).strip()
    return out or words[0][:MUSEUM_SIGN_TEXT]


def spot_position(G, track, u):
    """The game's (x, y, z) of the point u m along the track from its stub end, for the report."""
    at = 0.0
    for p in track["parts"]:
        n = p["to"] - p["from"]
        if u <= at + n or p is track["parts"][-1]:
            sid, e = p["segment"], p["farEnd"]
            pts, c = G.poly(sid, G.S[sid][e])
            d = min(max(p["from"] + (u - at), 0.0), c[-1])
            i = int(np.searchsorted(c, d))
            q = pts[min(i, len(pts) - 1)]
            return [round(float(q[0]) + GAME_OFFSET[0], 1), round(float(q[1]) + GAME_OFFSET[1], 1),
                    round(float(q[2]) + GAME_OFFSET[2], 1)]
        at += n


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

    found = found_locos(G, st, inds, engine, best[3] if best else None, g["graph"].get("turntables", {}),
                        rr.get("locos", {}), rr.get("cars", {}), rr.get("styles", {}), problems, notes) \
        if rr.get("locos") else None
    if found is None:
        problems.append("found locomotives: rr-defs.json lists no locomotives (rerun tools/tables/extract.py)")
    coaches = found_coaches(G, st, inds, best[3] if best else None, rr.get("cars", {}), rr.get("styles", {}), problems)
    if found is not None:
        found["coaches"] = coaches["sets"]
        for k, v in coaches["tracks"].items():
            if k in found["tracks"]:
                problems.append("found coaches: %s is a found locomotive's track too" % v["name"])
            found["tracks"][k] = v
        by_dv_ = collections.defaultdict(list)
        for sid in sorted(G.S):
            for dv in G.S[sid]["_dv"]:
                by_dv_[dv[0]].append(sid)
        found["museumSigns"] = museum_signs(G, g["graph"].get("turntables", {}), by_dv_, problems)
        found["museumSign"] = {"style": "tsr", "color": MUSEUM_SIGN_COLOR, "text": MUSEUM_SIGN_TEXT}
        fuel = found_fuel(G, g["graph"].get("turntables", {}), by_dv_, rr.get("cars", {}), rr.get("styles", {}),
                          found["rules"], problems)
        found["fuel"] = fuel["sets"]
        for k, v in fuel["tracks"].items():
            if k in found["tracks"]:
                problems.append("found fuel cars: %s is another found set's track too" % v["name"])
            found["tracks"][k] = v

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
                 "load and match. pay: the rate a mile and its source. foundLocos: the found cars' tracks (as "
                 "tracks); spots: the single locations, each for one found locomotive or parts car: its track, u (m "
                 "from the stub end where the tail stands), metres (the most anything that fits there takes), room, "
                 "town, standIn (a garage's own locomotive), fits (the car ids that keep the rules there), rank and "
                 "partsRank (the order Main.rl takes them in); models: each base-game locomotive's name, metres and "
                 "the paint overrides for it and its tender; parts: the parts car, its paint and load; include: the "
                 "default list (Config.json foundLocos.include); plan: what that list places, as Main.rl places it; "
                 "oldIds and oldSpots: the spot ids of earlier builds; coaches: the found coaches' sets (cars, head "
                 "first, on their track as a spot, their paint scheme, the most cars that fit; owned: the Harbor's, "
                 "placed with the first locomotive).",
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
        "foundLocos": found,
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
    # origin pools and their targets, as Main.rl's poolTargets sets them: fillShare of each pool's own metres (the
    # base, x1), and on a day the yard's busy or quiet share
    origin, targets = [], {}
    for (y, k), (r, t) in sorted(pool_targets(tab).items()):
        origin.append((y, k, r))
        p = yards_out[y]["pools"][r]
        busy_t = pool_targets(tab, {x: FILL_SHARE * BUSY_FILL for x in yards})[(y, k)][1]
        quiet_t = pool_targets(tab, {x: FILL_SHARE * QUIET_FILL for x in yards})[(y, k)][1]
        targets["%s-%s" % (y, k)] = {"base": t, "busy": busy_t, "quiet": quiet_t, "poolCars": p["cars"],
                                     "fill": round(t / p["cars"], 3) if p["cars"] else None}
    # expected demand on each destination pool on an average day (half busy, half quiet): each origin pool's target
    # spread evenly over its jobs
    demand = collections.Counter()
    for y, k, r in origin:
        jobs = [j for j in (loaded if k == "loaded" else empty) if j["from"] == y]
        t = targets["%s-%s" % (y, k)]
        t = BUSY_SHARE * t["busy"] + (1 - BUSY_SHARE) * t["quiet"]
        for j in jobs:
            demand[(j["to"], "inbound" if k == "loaded" else "storage")] += t / len(jobs)
    over_dest = {"%s/%s" % key: {"demand": round(v, 1), "room": yards_out[key[0]]["pools"][key[1]]["room"]}
                 for key, v in sorted(demand.items()) if v > yards_out[key[0]]["pools"][key[1]]["room"]}

    def total(r):
        return sum(v["got"] for v in r.values())
    # the first fill of a fresh map, on each of DAYS days (each its own busy yards), and on day 0 with SEEDS seeds
    days = []
    for d in range(DAYS):
        fill = fill_of(yards, d)
        r, _ = simulate(tab, d, fill)
        rr_, _ = simulate(tab, d, fill, cap=100000)
        days.append({"day": d, "busy": sorted(busy_yards(yards, d)),
                     "target": sum(t for _, t in pool_targets(tab, fill).values()), "spawned": total(r),
                     "spawnedUncapped": total(rr_)})
    sims = [simulate(tab, s, fill_of(yards, 0))[0] for s in range(SEEDS)]
    sim = {}
    for key in targets:
        got = sorted(r[key]["got"] for r in sims)
        sim[key] = {"target": sims[0][key]["target"], "gotMedian": got[len(got) // 2], "gotRange": [got[0], got[-1]]}
    # mornings in a row with nobody delivering: nothing is removed (the cars stand billed on their origin tracks), so
    # each morning only tops up the yards whose share went up
    state, steady = None, []
    for d in range(STEADY_DAYS):
        r, state = simulate(tab, 1000 + d, fill_of(yards, d), state)
        steady.append({"day": d, "spawned": total(r), "live": state["live"]})
    spawned = sorted(x["spawned"] for x in days)
    short_own = {k: v for k, v in targets.items() if v["busy"] > v["poolCars"]}
    short_sim = {k: v for k, v in sim.items() if v["gotMedian"] < v["target"] - 1}
    check = {
        "settings": {"fillShare": FILL_SHARE, "busyYardShare": BUSY_SHARE, "busyYardFill": BUSY_FILL,
                     "quietYardFill": QUIET_FILL, "poolRoomShare": ROOM, "capN": CAP_N, "cutMin": CUT_MIN,
                     "cutMax": CUT_MAX, "carMeters": CAR_M, "placeFailsPerPool": PLACE_FAILS, "cutMetresBeyondCars": CUT_M},
        "built": built, "ceilingFromSpans": ceil_spans, "ceilingUsable": ceil_built,
        "yardTargetsSum": sum(v["base"] for v in targets.values()), "targets": targets,
        "targetsOverOwnRoom": short_own, "destinationsOverRoom": over_dest,
        "firstFill": {"days": DAYS, "spawnedMedian": spawned[len(spawned) // 2], "spawnedRange": [spawned[0], spawned[-1]],
                      "targetRange": [min(x["target"] for x in days), max(x["target"] for x in days)],
                      "uncappedRange": [min(x["spawnedUncapped"] for x in days), max(x["spawnedUncapped"] for x in days)],
                      "byDay": days, "day0Seeds": SEEDS, "day0Pools": sim, "day0Short": short_sim},
        "noDeliveries": steady,
    }
    if found:
        sp, models, parts = found["spots"], found["models"], found["parts"]
        plan = found_plan(FOUND_INCLUDE, sp, models, parts, PARTS_MOST, PARTS_PER_TOWN)
        found["plan"] = plan
        at = {s["track"]: s for s in sp}
        pos = lambda k: spot_position(G, found["tracks"][k], FOUND_START + at[k]["metres"] / 2.0)
        kind = lambda k: ("garage stub" if found["tracks"][k]["yard"] == "shed" else
                          "turntable stall" if k in found["rules"].stall else "loco spawn track")
        check["foundLocos"] = {
            "locations": len(sp), "tracks": len(found["tracks"]),
            "byTown": dict(sorted(collections.Counter(s["town"] for s in sp).items())),
            "unpainted": sorted(c for c, m in models.items() if not m["paint"]),
            "at": [{"track": found["tracks"][s["track"]]["name"], "town": s["town"], "kind": kind(s["track"]),
                    "game": pos(s["track"]), "room": s["room"], "standIn": s["standIn"],
                    "fits": "all" if len([c for c in s["fits"] if c in models]) == len(models) else
                    [c for c in s["fits"] if c in models],
                    "parts": bool(parts) and parts["car"] in s["fits"]} for s in sp],
            "notUsed": found["notUsed"],
            "default": {"include": FOUND_INCLUDE, "locos": len(plan["locos"]), "parts": len(plan["parts"]),
                        "free": len(sp) - len(plan["locos"]) - len(plan["parts"]),
                        "placed": [{"id": x["id"], "name": models[x["car"]]["name"],
                                    "track": found["tracks"][x["track"]]["name"], "game": pos(x["track"]),
                                    "tradeInAt0": int(math.floor(models[x["car"]]["basePrice"] * 0.25 + 0.5))}
                                   for x in plan["locos"]],
                        "partsAt": [{"id": x["id"], "track": found["tracks"][x["track"]]["name"],
                                     "game": pos(x["track"])} for x in plan["parts"]],
                        "unknown": plan["unknown"], "noRoom": plan["noRoom"]},
            "rules": {"clearM": FOUND_CLEAR, "spawnSightM": FOUND_SIGHT, "notYard": FOUND_NO_YARD,
                      "smallest": {"car": found["rules"].small[1], "metres": found["rules"].small[0]},
                      "stalls": {k: {"bridgeM": v[0], "straightWithLead": v[1]} for k, v in sorted(found["rules"].stall.items())
                                 if k in found["tracks"]}}}
        # every location against the rules, for each thing it says fits: a broken one fails the build
        for s in sp:
            tr = found["tracks"][s["track"]]
            for c in s["fits"]:
                m = models[c]["metres"] if c in models else parts["metres"]
                for why in found["rules"](s["track"], tr, s["u"], m) + (["no room"] if s["u"] + m > tr["length"] + 1e-6 else []):
                    problems.append("found locations: %s on %s breaks a rule: %s" % (c, tr["name"], why))
            if s["metres"] > max(models[c]["metres"] if c in models else parts["metres"] for c in s["fits"]) + 1e-9:
                problems.append("found locations: %s's metres aren't its longest fit's" % tr["name"])
        tts = collections.Counter(found["rules"].stall[s["track"]][2] for s in sp if s["track"] in found["rules"].stall)
        for tk, k in sorted(tts.items()):
            if k > FOUND_PER_TURNTABLE:
                problems.append("found locations: %d on the stalls of turntable %s" % (k, tk))
        # the default list: each diesel once, each steam letter class once (its least powerful, the number in its
        # name), the K-28T besides the K-35; every one of them placed, one thing a location, each garage's stand-in
        # at its garage, parts cars at most PARTS_PER_TOWN a town and PARTS_MOST in all
        lds = sorted(c for c in models if rr["locos"][c]["type"] == "LD")
        steam = collections.defaultdict(list)
        for c in models:
            nm = models[c]["name"]
            if rr["locos"][c]["type"] == "LS" and c != GARAGE_CARS["DM1U"]:
                steam[nm[0]].append((int(nm.split()[0].split("-")[1].rstrip("T")), c))
        want = sorted(lds + [min(v)[1] for v in steam.values()] + [GARAGE_CARS["DM1U"]])
        if sorted(FOUND_INCLUDE) != want:
            problems.append("found locomotives: the default list isn't each diesel, each letter's least powerful and "
                            "the K-28T: %s, want %s" % (sorted(FOUND_INCLUDE), want))
        if plan["unknown"] or plan["noRoom"]:
            problems.append("found locomotives: the default list leaves out %s" % (plan["unknown"] + plan["noRoom"]))
        held = [x["track"] for x in plan["locos"] + plan["parts"]]
        if len(held) != len(set(held)):
            problems.append("found locations: one holds two things: %s" % sorted(k for k in held if held.count(k) > 1))
        for label, key in sorted(found["sheds"].items()):
            got = [x["car"] for x in plan["locos"] if x["track"] == key]
            check["foundLocos"].setdefault("garages", {})[label] = {"track": found["tracks"][key]["name"],
                                                                     "car": got[0] if got else None}
            if got != [GARAGE_CARS[label]]:
                problems.append("found locomotives: DV's %s garage holds %s, not %s" % (label, got, GARAGE_CARS[label]))
        for g in sorted(set(GARAGE_KITS.values()) - set(found["sheds"])):
            problems.append("found locomotives: DV's %s garage has no location" % g)
        pt = collections.Counter(at[x["track"]]["town"] for x in plan["parts"])
        if len(plan["parts"]) > PARTS_MOST or any(n > PARTS_PER_TOWN for n in pt.values()):
            problems.append("found parts cars: %d, %s a town, over %d or %d" % (len(plan["parts"]), dict(pt), PARTS_MOST, PARTS_PER_TOWN))
        if len(plan["parts"]) != PARTS_MOST:
            problems.append("found parts cars: the default places %d, not %d" % (len(plan["parts"]), PARTS_MOST))
        if parts and not parts["paint"]:
            problems.append("found parts cars: no paint for %s" % PARTS_CAR)
        try:
            with open(CONFIG, encoding="utf-8-sig") as fh:
                fc = json.load(fh).get("foundLocos", {})
            for k, v in (("include", FOUND_INCLUDE), ("partsCars", PARTS_MOST), ("partsPerTown", PARTS_PER_TOWN),
                         ("coachSets", len(COACH_TOWNS) - 1), ("coachCars", 3)):
                if fc.get(k, v) != v:
                    notes.append("found cars: Config.json foundLocos.%s is %s, not the shipped %s; the report's plan "
                                 "is the shipped one" % (k, fc.get(k), v))
        except (OSError, ValueError, AttributeError):
            pass
        # the museum's fuel cars: both pairs, full-size, on their stalls, outside the mod's pit and on its stalls,
        # no board on either stall, every board's edge clear of their bodies
        ttm = g["graph"].get("turntables", {}).get(MUSEUM_TT)
        boards = found.get("museumSigns", [])
        fuelc = []
        for x in found.get("fuel", []):
            tr = found["tracks"][x["track"]]
            row = {"id": x["id"], "track": tr["name"], "cars": x["cars"], "load": x["load"], "scheme": x["scheme"],
                   "u": x["u"], "metres": x["metres"], "inner": spot_position(G, tr, x["u"] + x["metres"]),
                   "outer": spot_position(G, tr, x["u"])}
            if ttm is not None:
                cx, cz = ttm["position"][0], ttm["position"][2]
                rs = [math.hypot(*(np.array(_xz(G, tr, x["u"] + x["metres"] * i / 16.0)) - (cx, cz))) for i in range(17)]
                row["fromCentreM"] = [round(min(rs), 2), round(max(rs), 2)]
                if min(rs) < MUSEUM_PIT + 1.5 or max(rs) > MUSEUM_PIT + MUSEUM_STALL:
                    problems.append("found fuel cars: %s stands %.1f to %.1f m from the turntable's centre, not %.1f to %.1f"
                                    % (x["id"], min(rs), max(rs), MUSEUM_PIT + 1.5, MUSEUM_PIT + MUSEUM_STALL))
            line = [np.array(_xz(G, tr, x["u"] + x["metres"] * i / 64.0)) for i in range(65)]
            gaps = []
            for b in boards:
                if b["stall"] == x["track"]:
                    problems.append("found fuel cars: %s has a name board" % tr["name"])
                q = np.array((b["px"] - GAME_OFFSET[0], b["pz"] - GAME_OFFSET[2]))
                dd = min(float(np.hypot(*(q - pt))) for pt in line)
                if dd < 10.0:
                    gaps.append({"board": b["stall"], "pivotM": round(dd, 2), "edgeToBodyM": round(dd - FUEL_CAR_HALF - FUEL_BOARD_HALF, 2)})
                    if dd - FUEL_CAR_HALF - FUEL_BOARD_HALF < 0.3:
                        problems.append("found fuel cars: the board by %s is %.2f m from %s's bodies"
                                        % (b["stall"], dd - FUEL_CAR_HALF - FUEL_BOARD_HALF, x["id"]))
            row["boards"] = gaps
            fuelc.append(row)
        check["foundFuel"] = fuelc
        if sorted(x["track"] for x in found.get("fuel", [])) != sorted(FUEL_SETS):
            problems.append("found fuel cars: placed on %s, not %s" % ([x["track"] for x in found.get("fuel", [])], sorted(FUEL_SETS)))
        # the coaches: five sets of three, the rules above
        cs = found["coaches"]
        check["foundCoaches"] = {
            "sets": len(cs), "cars": sum(len(x["cars"]) for x in cs), "scheme": sorted({x["scheme"] for x in cs}),
            "at": [{"id": x["id"], "track": found["tracks"][x["track"]]["name"], "cars": x["cars"], "owned": x["owned"],
                    "head": spot_position(G, found["tracks"][x["track"]], x["u"] + x["metres"]),
                    "tail": spot_position(G, found["tracks"][x["track"]], x["u"]), "metres": x["metres"]} for x in cs]}
        if len(cs) != len(COACH_TOWNS) or any(len(x["cars"]) != 3 for x in cs):
            problems.append("found coaches: %d sets (%s), not three cars in each of %s"
                            % (len(cs), [len(x["cars"]) for x in cs], ", ".join(COACH_TOWNS)))
        if len({x["scheme"] for x in cs}) > 1:
            problems.append("found coaches: not all in one paint scheme: %s" % sorted({x["scheme"] for x in cs}))
        obs = [x["id"] for x in cs if any(rr["cars"][c]["type"] == "PBO" for c in x["cars"])]
        if len(obs) != len(COACH_OBS_TOWNS) or "coaches-" + COACH_OWNED not in obs:
            problems.append("found coaches: observation cars in %s, not three sets with the Harbor's" % obs)
        for x in cs:
            tr = found["tracks"][x["track"]]
            types = [rr["cars"][c]["type"] for c in x["cars"]]
            if "PBO" in types[1:-1] or types.count("PBO") > 1:
                problems.append("found coaches: %s's observation car isn't an end car" % x["id"])
            if not x["track"].endswith("-SP") or x["track"] == (best[3] if best else None) \
                    or any(p["segment"] in {s for v in inds.values() for s in v["segments"]} for p in tr["parts"]):
                problems.append("found coaches: %s on %s, not a passenger storage track" % (x["id"], tr["name"]))
            if x["u"] < FOUND_START or x["u"] + x["metres"] > tr["length"] + 1e-6:
                problems.append("found coaches: %s doesn't fit %s" % (x["id"], tr["name"]))
            if x["owned"] != (x["id"] == "coaches-" + COACH_OWNED):
                problems.append("found coaches: %s owned %s" % (x["id"], x["owned"]))
        for x in cs:
            if x["most"] < len(x["cars"]) or x["last"] != x["cars"][-1] or any(c != x["coach"] for c in x["cars"][:-1]):
                problems.append("found coaches: %s's cars %s aren't coaches with its last car at the end, or don't "
                                "fit (%d at most)" % (x["id"], x["cars"], x["most"]))
        check["foundCoaches"]["most"] = {x["id"]: x["most"] for x in cs}
        found.pop("rules")
        found.pop("sheds")
        found.pop("notUsed")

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
        f = c["firstFill"]
        print("  %d freight tracks, %d loaded and %d empty hauls; a fresh map gets %d to %d cars"
              % (n["tracks"], n["loadedJobs"], n["emptyJobs"], f["spawnedRange"][0], f["spawnedRange"][1]))
    else:
        print(json.dumps({"counts": report["counts"], "distances": {k: v for k, v in report["distances"].items()},
                          "pay": report["pay"], "settings": c["settings"], "built": c["built"],
                          "ceilingFromSpans": c["ceilingFromSpans"], "ceilingUsable": c["ceilingUsable"],
                          "yardTargetsSum": c["yardTargetsSum"], "targetsOverOwnRoom": c["targetsOverOwnRoom"],
                          "destinationsOverRoom": c["destinationsOverRoom"],
                          "firstFill": {k: v for k, v in c["firstFill"].items() if k not in ("byDay", "day0Pools")},
                          "noDeliveries": c["noDeliveries"],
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
