"""Write a Railroader 0.6.3 map pack from DV's layout, for any set of yards or the whole map. build.py runs it as

    python -I tools/dvpack/gen.py --yards all --name dv --tables <work>/Tables.json --out <out>/dv

    --yards A,B,C     these yards and the line between them (default MF,IMW: a small slice); all: the whole map
    --name N          the pack's folder name and id dv/N (dv or dv-*; default dv-slice)
    --tables FILE     cut a refill Tables.json (tools/tables/build.py's) to the pack's yards into Scripts/
    --out DIR         the pack folder to write (without it: output/<name>/ under the repository root)
    --check           also generate again in a fresh process with a fixed, other hash seed, after the first
                      generation's workers are done, and compare every file's bytes and every id
    --jobs N          terrain worker processes, at most 32 (default: half the CPUs, at most 8, one a GB of free
                      memory after about 1 GB for this process and the --check twin)
    --dry-run         build and check, write nothing but the report

The pack is built beside DIR (.<name>.building) and swapped in whole only when every check passes; one that fails
is kept beside it as <name>.failed and DIR is left as it was, and a later good build removes it. DIR is only
replaced if it's empty or holds a pack whose Info.json says dv/<name>. A folder of ours that is removed loses its
marker (or Info.json) last, so one that can't be removed whole is still known as ours and cleared next time. The
swap writes a marker file beside DIR (.<name>.swapping), moves the old pack aside (.<name>.old), moves the new one
in and removes the marker; a run cut off between the two moves leaves DIR missing and the marker there, and the next
run moves the old pack back before it does anything else. A .<name>.old without the marker is left from a swap that
finished, and it's only ever cleared.

It prints a JSON summary and PASS or FAIL; with DVRR_QUIET=1 (build.py sets it, unless --verbose) only progress and
one line of result. Ctrl+C stops it with one line and exit code 130.

Reads out/graph-merged.json (the converted 0.25 m graph, with its stable ids), signs.json and stations.json from the
work folder (DVRR_WORK, which build.py sets), tools/track/priority.json (segment priorities by class and per DV
track, see tools/track/priority.py), DV's ground through tools/terrain/dvterrain.py (read-only), relay/Scripts/Main.rl
and Config.json (copied unchanged), relay/dv/Signs.rl. Writes the pack, and in the work folder the boards
(pack-signs.json) and reports/<name>-report.json. Never writes ModDev or the DV folder: install with
tools/dvpack/install.py.

Transform DV -> game: X - 8000, Y, Z - 8000 (common.py), the same for every build.

Track spans (industries and the interchanges) are written as the game keeps them, since it re-orients every span at
load (checks.orient_inward): each end measured from the end of its segment that lies outside the span. On one segment
that is the lower end from 'a' and the upper from 'b' (when upper lies further from 'a'); on several, the end of the
first and last segment not shared with its neighbour in the span. Anything else loads with "had an endpoint pointing
out of the span".
"""
import argparse, collections, hashlib, heapq, json, math, os, re, subprocess, sys, time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402
import subset  # noqa: E402
import terrain  # noqa: E402
import signs as signmod  # noqa: E402
import checks  # noqa: E402
import folders  # noqa: E402
import mapjson  # noqa: E402  tools/pack/mapjson.py
import priority  # noqa: E402  tools/track/priority.py

DEFAULT_YARDS = ["MF", "IMW"]
VERSION = "1.2.1"
CREDITS = "Layout from Derail Valley by Altfuture."   # the map's and terrain's credits, the terrain's attribution
PARTS_LOAD = "rr/repair-parts"
ORIGIN = {"latitude": 46.0, "longitude": 8.0}   # never fetched: Fetch Terrain must not be used on this pack
INTERCHANGE = "I.HB"          # the Harbor's interchange, the id the refill tables expect; a stand-in in a slice
STATE_INDUSTRY = INTERCHANGE
SIGN_INDEX_KEY = "dv.signs.keys"
STUB_IN, STUB_END = 40.0, 15.0   # m: the slice's interchange span starts this far past the exit, ends this short of the end
HARBOR_INSET = 5.0               # m: the Harbor's interchange span stands this far in from its track's ends
# The museum: its roundhouse stalls are no interchange (round 8, the user's call: bought equipment comes to the
# Harbor only, the map's one interchange), and no loco service or passenger stop takes them.
MUSEUM_NAME = "City South Museum"
MUSEUM_TRACKS = ["SY_CS_M-%02d-P" % k for k in range(2, 26)]   # DV's museum roundhouse stalls but the last (the
                                                                # table's other 10 stops have no track, in DV too)
MUSEUM_INSET = HARBOR_INSET
# The museum's repair stall: M-26, the first stall on the right coming off the lead (NH_Road_30, stop 14) onto the
# table; stops 13 and 12 have no track, M-26 is stop 11. It is the museum's shop (service.py), not a delivery stall.
MUSEUM_REPAIR = "SY_CS_M-26-P"
MUSEUM_SHOP = ("E.CSM", "City South Museum Shop")
# Every loco service's repair track may overhaul (reset a car's repair cap), as 5 of the 6 engine services on the base
# game's map do (nc-bryson: all but McClain's), so a worn loco needn't go far to be put right.
# What the Harbor interchange sells, as the base game's interchanges do (InterchangedIndustryLoader): a player's
# empty car sent there to "Buy" comes back loaded a day later, charged at the game's price.
SUPPLIERS = [("coal", "rr/coal", "Fuel", "Harbor Fuel Co."), ("diesel", "rr/diesel-fuel", "Fuel", "Harbor Fuel Co."),
             ("parts", PARTS_LOAD, "RepairSupplies", "Harbor Locomotive Works")]
# The water-column builtin (Railroader's "Water Column Builtin" prefab, read from the game's assets): its origin
# stands over the track it serves (the spout's loader), the column COLUMN_OUT m behind it on a concrete pad about
# 2.3 m square. Anchored with angle 90 it stands left of the track seen along the anchor's facing, 270 right.
COLUMN_OUT = 3.0      # m from the served track's centre to the column
COLUMN_CLEAR = 2.9    # m from the column to every track's centre: the pad (corners 1.62 m out) off every track's ties
COLUMN_NEAR = 8.0     # m from a DV pitstop: track there is searched for a spot
WATER_ALONG = 20.0    # m in from the interchange track's outer end: where the column goes without pitstops
# Passenger service: DV's passenger tracks are named -LP (loading passengers) and -SP (storage passengers), at six
# towns (CS, CW, FF, GF, HB, MF); no DV freight job uses them (research/dv/export yards.json lists none). Each town's
# -LP tracks that nothing else takes become one passenger stop (ops.stations, the base game's StationDTO), its spans
# PAX_INSET m in from each track's ends; -SP tracks stay plain track, where coaches can be parked. The line follows
# DV's main line round the map (every pair's track distance, none of them through a third town's way): MF - CW - CS
# - HB - GF - FF, one line, the main. FF - MF would close DV's ring, but the game takes no ring: a second line must
# be a branch that starts or ends at one main station and shares no other (OpsDataChecks.CheckLines, branch-join),
# so a train runs FF back to MF the long way round, or with no passengers between. With PAX_LINES_ON False the stops
# are written with no line at all (the game then gives them no destinations: on-no-line). Populations (the most waiting at once, and each
# town's share of riders) are in the base game's range: nc-bryson gives its biggest towns (Sylva, Bryson, Andrews)
# 50, Dillsboro 40, Whittier 30, the rest 5 to 25. Here the two cities by role, City South and the Harbor, get 50,
# City West 40, and the factory towns by their platform track: MF 30, FF 25, GF 20. With no contracts on this map
# AdditionalPopulation (OpsController.RebuildPopulations) stays 0, so these alone set each town's size.
PAX_TRACK = re.compile(r"^SY_([A-Z]+)_[A-Z]+-\d+-(LP|SP)$")     # service.PAX_TRACK, with the yard
PAX_INSET = 10.0
PAX_MIN = 40.0        # m: a shorter run is no stop
PAX_POP = {"CS": 50, "HB": 50, "CW": 40, "MF": 30, "FF": 25, "GF": 20}
PAX_LINES = [("main", "Main Line", ["MF", "CW", "CS", "HB", "GF", "FF"])]
PAX_LINES_ON = True   # False: the stops with no lines (and so no riders)
PAX_ROUTE_ITER = 5000  # the game's route search cap for a line's legs (OpsDataChecks.CheckTrackConnectivity)
PAX_MPS = 15.0        # m/s for the timetable's traverse times between stops (about 34 mph, start to stop)
KIND_NAMES = {"storage": "Storage", "outbound": "Outbound", "inbound": "Inbound", "loading": "Loading"}
TAGS = ["ff8800ff", "66cc33ff", "cc44ccff", "33ccccff", "ffcc00ff", "9966ffff"]
OUT = common.REPORTS
QUIET = os.environ.get("DVRR_QUIET") == "1"   # build.py, without --verbose: progress and one line of result


def load_json(p):
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------------------------- spans

def order_chain(S, segs, first):
    """segs as a path starting at segment `first` (each sharing a node with the next)."""
    left, chain = set(segs) - {first}, [first]
    while left:
        cur = S[chain[-1]]
        nxt = [t for t in sorted(left) if {S[t]["a"], S[t]["b"]} & {cur["a"], cur["b"]}]
        if not nxt:
            raise ValueError("segments %s are not one path from %s" % (sorted(segs), first))
        chain.append(nxt[0])
        left.discard(nxt[0])
    return chain


def from_a(S, sid, end, d):
    return d if end == "a" else S[sid]["_length"] - d


def fmt(sid, end, d):
    return "%s|%s|%.3f" % (sid, end, max(0.0, d))


def oriented(S, chain, lo, hi):
    """The span's two location strings as the game's end flip at load leaves them (checks.orient_inward).
    lo, hi: (segment, end, metres from that end)."""
    (ls, le, ld), (us, ue, ud) = lo, hi
    if len(chain) == 1:
        L = S[ls]["_length"]
        la, ua = from_a(S, ls, le, ld), from_a(S, us, ue, ud)
        if ua > la:
            return [fmt(ls, "a", la), fmt(us, "b", L - ua)]
        return [fmt(ls, "b", L - la), fmt(us, "a", ua)]
    out = []
    for sid, end, d, nb in ((ls, le, ld, chain[1]), (us, ue, ud, chain[-2])):
        s = S[sid]
        shared = {s["a"], s["b"]} & {S[nb]["a"], S[nb]["b"]}
        want = "b" if s["a"] in shared else "a"          # measured from the end outside the span
        da = from_a(S, sid, end, d)
        out.append(fmt(sid, want, da if want == "a" else s["_length"] - da))
    return out


def node_loc(S, sid, node):
    return (sid, "a" if S[sid]["a"] == node else "b", 0.0)


def span_pieces(S, chain, lo, hi):
    """The track (chain, from lo to hi) as one or more spans whose route, as the game finds it between their ends
    (checks.span_route), is the track itself: a span whose ends are joined by a cheaper way round (a loop through the
    main line, say) covers that way instead, and its ends load "pointing out of the span". Greedy, longest first;
    pieces meet at a node. Returns [(chain piece, [lower, upper] oriented)]. Without the route search
    (checks.HAVE_ROUTES) there's nothing to test against, so the track stays one span."""
    if not checks.HAVE_ROUTES:
        return [(chain, oriented(S, chain, lo, hi))]
    out, i = [], 0
    while i < len(chain):
        a = lo if i == 0 else node_loc(S, chain[i], ({S[chain[i]]["a"], S[chain[i]]["b"]} & {S[chain[i - 1]]["a"], S[chain[i - 1]]["b"]}).pop())
        best = None
        for j in range(len(chain) - 1, i - 1, -1):
            b = hi if j == len(chain) - 1 else node_loc(S, chain[j], ({S[chain[j]]["a"], S[chain[j]]["b"]} & {S[chain[j + 1]]["a"], S[chain[j + 1]]["b"]}).pop())
            piece = chain[i:j + 1]
            locs = oriented(S, piece, a, b)
            if checks.span_route(*locs) == piece:
                best = (j, piece, locs)
                break
        if best is None:
            raise SystemExit("no span over %s finds its own track" % chain[i])
        out.append(best[1:])
        i = best[0] + 1
    return out


def parse(loc):
    sid, end, d = loc.split("|")
    return sid, end, float(d)


def walk(S, chain, start_node, dist):
    """(segment, end, metres) at dist m along chain from start_node, measured from the end the walk entered by."""
    n, run = start_node, 0.0
    for sid in chain:
        s = S[sid]
        end = "a" if s["a"] == n else "b"
        if run + s["_length"] >= dist:
            return sid, end, dist - run
        run += s["_length"]
        n = s["b"] if end == "a" else s["a"]
    raise ValueError("chain shorter than %.1f m" % dist)


def midpoint(S, N, segs):
    s = S[segs[len(segs) // 2]]
    return common.to_game(common.geom.bez(common.curve(N, s), 0.5))


def column_spot(T, segs, targets):
    """The water column's anchor on one of segs (a signs.Track's segments), at whole metres along from the 'a' end and
    on either side, whose column stands COLUMN_CLEAR m or more from every track's centre at its height, nearest any
    of targets (x, z); None when no spot is clear. Its pose is the anchored one, as the game places it: the track's
    point (offset 0) and the track's facing turned by the angle."""
    best = None
    for sid in sorted(segs):
        L = T.curve(sid)[2]
        for k in range(int(L) + 1):
            p, t = T.pose(sid, float(k))
            for angle, sgn in ((90.0, 1.0), (270.0, -1.0)):
                c = (float(p[0]) - sgn * COLUMN_OUT * t[1], float(p[2]) + sgn * COLUMN_OUT * t[0])
                score = round(min(math.hypot(c[0] - x, c[1] - z) for x, z in targets), 6)
                if best is not None and score >= best[0]:
                    continue
                near = T.near(c[0], c[1], COLUMN_CLEAR)
                d = np.hypot(T.X[near] - c[0], T.Z[near] - c[1])
                d = d[np.abs(T.Y[near] - float(p[1])) < signmod.CAR_HIGH]
                clear = float(d.min()) if len(d) else float("inf")
                if clear >= COLUMN_CLEAR:
                    best = (score, sid, k, angle, p, clear)
    if best is None:
        return None
    score, sid, k, angle, p, clear = best
    P, tab, _ = T.curve(sid)
    fwd = common.geom.bez_d(P, common.geom.t_at(P, float(k), tab))
    pitch, yaw, _ = common.geom.rotation_of(fwd)
    return {"location": "%s|a|%d" % (sid, k), "angle": angle, "position": [round(float(v), 4) for v in p],
            "rotation": [round(pitch, 4), round((yaw + angle) % 360.0, 4), 0.0],
            "fromTarget": score, "clear": round(min(clear, 99.0), 2)}


def harbor_track(S, data, inc):
    """The Harbor's interchange track in a whole-map build: HB's longest yard track that is not a freight track, an
    engine track (-P) or an unnamed connection (--), with all its segments in the pack."""
    freight = {s for v in data["industries"].values() for s in v["segments"]}
    tracks = collections.defaultdict(list)
    for sid in inc:
        y = subset.yard_of(sid)
        if y == subset.HARBOR:
            tracks[sid.split(".")[0]].append(sid)
    best = None
    for tid, segs in sorted(tracks.items()):
        name = tid[len("SY_HB_"):]
        if name.startswith("--") or name.endswith("-P") or any(s in freight for s in segs):
            continue
        L = sum(S[s]["_length"] for s in segs)
        if best is None or L > best[0]:
            best = (L, tid, sorted(segs))
    if best is None:
        raise SystemExit("no Harbor track for the interchange")
    return best


def museum_spans(S, inc, pits):
    """The museum's stalls, one per track of MUSEUM_TRACKS, or [] when the pack lacks any of them. Each stall is a
    dead end off the roundhouse turntable; its stretch runs from MUSEUM_INSET m off the buffer to MUSEUM_INSET m off
    the pit, the lower end at the buffer (from when they were delivery spans).
    Returns [(track, chain, lower, upper as (segment, end, metres), metres)]."""
    deg = collections.Counter(S[s][e] for s in inc for e in "ab")
    by = collections.defaultdict(list)
    for sid in inc:
        by[sid.split(".")[0]].append(sid)
    out = []
    for tid in MUSEUM_TRACKS:
        if not by.get(tid):
            return []
        segs = sorted(by[tid])
        ends = collections.Counter(S[s][e] for s in segs for e in "ab")
        outer = sorted(n for n, k in ends.items() if k == 1)
        buffers = [n for n in outer if deg[n] == 1 and n not in pits]
        if len(outer) != 2 or len(buffers) != 1 or not any(n in pits for n in outer):
            raise SystemExit("%s: not a stall from a turntable to a buffer" % tid)
        first = [s for s in segs if buffers[0] in (S[s]["a"], S[s]["b"])][0]
        chain = order_chain(S, segs, first)
        L = sum(S[s]["_length"] for s in chain)
        lo, hi = walk(S, chain, buffers[0], MUSEUM_INSET), walk(S, chain, buffers[0], L - MUSEUM_INSET)
        out.append((tid, chain, lo, hi, round(L - 2 * MUSEUM_INSET, 1)))
    return out


# ---------------------------------------------------------------------------------------------- build

class Sink:
    """Takes each pack file once: writes it under root (unless None) and keeps its sha256 for the digest."""

    def __init__(self, root):
        self.root, self.sha, self.bytes = root, {}, 0

    def __call__(self, rel, data):
        assert rel not in self.sha, rel
        self.sha[rel] = hashlib.sha256(data).hexdigest()
        self.bytes += len(data)
        if self.root:
            p = os.path.join(self.root, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fh:
                fh.write(data)

    def digest(self):
        h = hashlib.sha256()
        for rel in sorted(self.sha):
            h.update(rel.encode() + b"\0" + bytes.fromhex(self.sha[rel]))
        return h.hexdigest()


def build(yards, name, sink, tables_from=None, log=print, jobs=None):
    t0 = time.time()
    whole = yards == "all"
    if not os.path.isfile(common.GRAPH):
        raise SystemExit("no converted track at %s: build.py's earlier steps write it (build.py --keep-work keeps "
                         "its work folder; DVRR_WORK names one)" % common.GRAPH)
    data = load_json(common.GRAPH)
    stations = {s["yard"]: s for s in load_json(common.STATIONS)["stations"]}
    if not whole:
        known = sorted({v["yard"] for v in data["industries"].values()})
        unknown = [y for y in yards if y not in known]
        if unknown or not yards:
            raise SystemExit("--yards: no yard %s; the yards are %s, or all" % (", ".join(unknown) or "given", ", ".join(known)))
    G, inc, tts, stub, sel = subset.select(data, yards)
    S, N = G.S, G.N
    inc_set = set(inc)
    nodes = sorted({S[s][e] for s in inc for e in "ab"} | {n for t in tts for n in G.T[t]["nodeIds"]})
    # ---- graph
    prio, prio_rep = priority.assign(data["graph"], priority.load())
    gn = {n: {"position": common.to_game(N[n]["position"]), "rotation": [round(v, 4) for v in N[n]["rotation"]]}
          for n in nodes}
    at_all = collections.defaultdict(set)    # node -> its segments in the whole graph
    for sid, s in S.items():
        at_all[s["a"]].add(sid); at_all[s["b"]].add(sid)
    whole_node = lambda n: n in gn and len(at_all[n]) == 2 and at_all[n] <= inc_set
    for n in nodes:   # a diamond (convert.py, pair_diamonds) only with both nodes and all four legs in the selection
        if N[n].get("isDiamond") and whole_node(n) and whole_node(N[n].get("_diamond")):
            gn[n]["isDiamond"] = True
    gs = {}
    for sid in inc:
        s = S[sid]
        o = {"a": s["a"], "b": s["b"], "groupId": ""}
        if prio.get(sid):
            o["priority"] = prio[sid]
        if s.get("speedLimit"):
            o["speedLimit"] = int(s["speedLimit"])
        if s.get("flags"):
            o["flags"] = int(s["flags"])
        gs[sid] = o
    T = signmod.Track(gs, gn, sorted(gs))     # the pack's track in game coordinates, for the column and the stands
    gt = {}
    for k in tts:
        t = G.T[k]
        gt[k] = {"position": common.to_game(t["position"]), "rotation": [round(v, 4) for v in t["rotation"]],
                 "radius": t["radius"], "subdivisions": t["subdivisions"], "nodeIds": list(t["nodeIds"]),
                 "defaultStopIndex": t["defaultStopIndex"], "bridgeGroupId": ""}
    # ---- industries: one per DV freight track whose segments are all in the selection
    sel_yards = sorted({v["yard"] for v in data["industries"].values()}) if whole else list(yards)
    areas, industries, skipped, chains, span_chains, splits = {}, {}, [], {}, {}, []
    for i, y in enumerate(sel_yards):
        st = stations.get(y)
        areas["A." + y] = {"name": st["name"] if st else y, "radius": 0.0, "tagColor": TAGS[i % len(TAGS)],
                           "position": common.to_game(st["pos"]) if st else [0.0, 0.0, 0.0], "industries": {}}
    for iid in sorted(data["industries"]):
        ind = data["industries"][iid]
        if ind["yard"] not in sel_yards:
            continue
        if not set(ind["segments"]) <= inc_set:
            skipped.append(iid)
            continue
        lo, hi = parse(ind["span"][0]), parse(ind["span"][1])
        chain = order_chain(S, ind["segments"], lo[0])
        if chain[-1] != hi[0]:
            raise SystemExit("%s: span ends %s, %s are not its chain's ends %s" % (iid, lo[0], hi[0], chain))
        pieces = span_pieces(S, chain, lo, hi)
        span = pieces[0][1]
        spans_of = {("t" if k == 0 else "t%d" % (k + 1)): p[1] for k, p in enumerate(pieces)}
        for k, p in enumerate(pieces):
            span_chains["%s.%s" % (iid, "t" if k == 0 else "t%d" % (k + 1))] = p[0]
        if len(pieces) > 1:
            splits.append({"industry": iid, "spans": len(pieces), "why": "a cheaper way round joins its ends"})
        chains[iid] = chain
        short = ind["track"].split("]_[")[-1].rstrip("]")
        areas["A." + ind["yard"]]["industries"][iid] = {
            "name": "%s %s" % (ind["yard"], short), "position": midpoint(S, N, chain), "usesContract": False,
            "trackSpans": spans_of,
            "components": {"track": {"kind": "RepairTrack", "name": "%s %s %s" % (ind["yard"], short, KIND_NAMES[ind["kind"]]),
                                     "repairPartsLoadId": PARTS_LOAD, "canOverhaul": False, "carTypeFilter": "",
                                     "trackSpans": sorted(spans_of, key=lambda x: (len(x), x))}}}
        industries[iid] = {"yard": ind["yard"], "track": ind["track"], "kind": ind["kind"], "length": ind["length"],
                           "span": span, "spans": spans_of, "segments": chain}
    for a in areas.values():
        ps = [v["position"] for v in a["industries"].values()] or [a["position"]]
        a["radius"] = round(max(math.hypot(p[0] - a["position"][0], p[2] - a["position"][2]) for p in ps) + 150.0, 1)
    # ---- the interchange: the Harbor's own track in a whole-map build; a stand-in at the slice's exit toward it
    if stub["mode"] == "stub":
        isegs = list(stub["segments"])
        L = sum(S[s]["_length"] for s in isegs)
        lo, hi = walk(S, isegs, stub["exit"], STUB_IN), walk(S, isegs, stub["exit"], L - STUB_END)
        iname, start = "Harbor (stand-in)", stub["exit"]
        inter = {"mode": "stand-in stub", "exit": stub["exit"], "harborRouteMetres": stub.get("harborRouteMetres")}
    else:
        L, tid, segs = harbor_track(S, data, inc)
        first = segs[0]
        isegs = order_chain(S, segs, first)
        # start at the chain's outer end
        s0 = S[isegs[0]]
        start = s0["a"] if len(isegs) == 1 or s0["a"] not in {S[isegs[1]]["a"], S[isegs[1]]["b"]} else s0["b"]
        lo, hi = walk(S, isegs, start, HARBOR_INSET), walk(S, isegs, start, L - HARBOR_INSET)
        iname = "Harbor Interchange"
        inter = {"mode": "harbor track", "track": tid}
    ipieces = span_pieces(S, isegs, lo, hi)
    ispans = {("t" if k == 0 else "t%d" % (k + 1)): p[1] for k, p in enumerate(ipieces)}
    for k, p in enumerate(ipieces):
        span_chains["%s.%s" % (INTERCHANGE, "t" if k == 0 else "t%d" % (k + 1))] = p[0]
    chains[INTERCHANGE] = isegs
    ipos = midpoint(S, N, isegs)
    stub_len = round(L - (STUB_IN + STUB_END if stub["mode"] == "stub" else 2 * HARBOR_INSET), 1)
    hb = areas.setdefault("A.HB", {"name": iname, "radius": 600.0, "tagColor": "3399ffff", "position": ipos,
                                   "industries": {}})
    ikeys = sorted(ispans, key=lambda x: (len(x), x))
    icomps = {"interchange": {"kind": "Interchange", "name": iname, "carTypeFilter": "*", "trackSpans": ikeys}}
    for cid, load, ledger, sname in SUPPLIERS:
        icomps["buy-" + cid] = {"kind": "InterchangedIndustryLoader", "loadId": load, "ledgerCategory": ledger,
                                "name": sname, "trackSpans": ikeys}
    hb["industries"][INTERCHANGE] = {"name": iname, "position": ipos, "usesContract": False, "trackSpans": ispans,
                                     "components": dict(sorted(icomps.items()))}
    inter.update({"id": INTERCHANGE, "spans": list(ispans.values()), "metres": stub_len, "segments": isegs})
    # ---- the museum's stalls: no interchange (the user's call, round 8: only the Harbor takes deliveries), but no
    # loco service or passenger stop takes them either, as when bought equipment was delivered there
    museum = None
    stalls = museum_spans(S, inc, {n for t in tts for n in G.T[t]["nodeIds"]})
    if stalls:
        msegs = [s for _, chain, _, _, _ in stalls for s in chain]
        museum = {"name": MUSEUM_NAME, "interchange": False, "stalls": [tid for tid, *_ in stalls],
                  "metres": round(sum(r[4] for r in stalls), 1), "segments": msegs}
    # ---- passenger stops on DV's -LP tracks (passenger_stops)
    taken = {s for v in data["industries"].values() for s in v["segments"]} | set(isegs) | (set(museum["segments"]) if museum else set())
    found_segs = set(segments_named(load_json(tables_from).get("foundLocos", {}))) if tables_from else set()
    stations_ops, lines_ops, pax_rep, pax_chains = passenger_stops(S, N, inc, sel_yards, taken, areas, found_segs)
    # the line's legs as the game routes them: the loco services keep off them where they can (service.plan avoid)
    pax_legs = leg_routes(stations_ops, lines_ops)
    pax_rep["legRoutes"] = [{"line": lid, "from": a, "to": b, "segments": None if segs is None else len(segs)}
                            for lid, a, b, segs in pax_legs]
    pax_avoid = sorted({x for *_, segs in pax_legs for x in segs or ()})
    # ---- a water column: Main.rl's world probe (tools/tables/build.py WORLD_PROBE). At the Harbor's water tower
    # (DV's pitstops there that sell water: by the turntable lead) in a whole-map build, else by the interchange's
    # outer end; on a side clear of all track.
    nearest = lambda q: min(stations, key=lambda y: (math.hypot(q[0] - stations[y]["pos"][0], q[2] - stations[y]["pos"][2]), y))
    pits = [(p["pos"][0] + common.OFFSET[0], p["pos"][2] + common.OFFSET[2])
            for p in load_json(common.STATIONS).get("pitstops", [])
            if nearest(p["pos"]) == subset.HARBOR and "water" in p.get("offers", ("water",))]
    col = None
    if whole and pits:
        near = sorted({T.segs[int(T.SI[k])] for x, z in pits for k in T.near(x, z, COLUMN_NEAR)
                       if math.hypot(T.X[k] - x, T.Z[k] - z) <= COLUMN_NEAR})
        col = column_spot(T, near, pits)
        if col:
            col["at"] = "the Harbor's loco service"
    if col is None:
        p0, _ = T.pose(isegs[0], WATER_ALONG if S[isegs[0]]["a"] == start else T.curve(isegs[0])[2] - WATER_ALONG)
        col = column_spot(T, isegs, [(p0[0], p0[2])])
        if col is None:
            raise SystemExit("no spot for the water column by the interchange clear of every track")
        col["at"] = "by the interchange"
    objects = {"dv-water-column": {
        "kind": "Builtin", "builtinId": "water-column",
        "anchor": {"location": col["location"], "offset": [0.0, 0.0, 0.0], "angle": col["angle"], "snapToTerrain": False},
        "position": col["position"], "rotation": col["rotation"], "scale": [1.0, 1.0, 1.0]}}
    # ---- DV's water: river builtins (tools/dvpack/water.py); DVRR_WATER = off (default) | harbor | all
    if whole:
        import water  # noqa: E402  tools/dvpack/water.py
        water_objs = water.objects()          # ValueError on another DVRR_WATER value
        for i, o in enumerate(water_objs):
            objects["dv-river-%04d" % i] = o
        if water_objs:
            log("water: %d river strips (DVRR_WATER=%s)" % (len(water_objs), os.environ.get("DVRR_WATER")))
    a0 = areas["A.HB" if whole else "A." + sel_yards[0]]["position"]
    spawn = {"spawn1": {"position": [a0[0], a0[1] + 30.0, a0[2]], "rotation": [20.0, 0.0, 0.0]}}
    m = {"graph": {"groups": {}, "nodes": dict(sorted(gn.items())), "segments": dict(sorted(gs.items())),
                   "turntables": dict(sorted(gt.items()))},
         "ops": {"areas": dict(sorted(areas.items()))}, "objects": objects, "spawns": spawn}
    if stations_ops:
        m["ops"]["stations"] = stations_ops
    if lines_ops:
        m["ops"]["lines"] = lines_ops
    ctx = {"m": m, "S": S, "N": N, "inc": inc, "industries": industries, "turntables": tts, "G": G, "chains": chains,
           "spanChains": span_chains, "spanSplits": splits, "whole": whole, "paxChains": pax_chains, "paxLegs": pax_legs}
    # ---- signs
    posts = load_json(common.SIGNS)
    bds, brep, bstats = signmod.boards(S, N, inc, posts)
    ctx["boards"] = brep
    # ---- switch stands: the game stands one left of a switch's normal leg seen from the points; where another track
    # passes through that spot (most are ladders, a switch just past another's frog) or a board stands on it, and the
    # right is clear, the node says flipSwitchStand (checks.stand_spots, stand_flips). gn's node dicts are m's, so
    # this lands in Map.json, written in the editor's order: before isDiamond.
    stand_rows = checks.stand_spots(gn, gs, T=T, boards=[(b["px"], b["pz"]) for b in bds.values()])
    stand_flips = checks.stand_flips(stand_rows)
    for n in stand_flips:
        dia = gn[n].pop("isDiamond", None)
        gn[n]["flipSwitchStand"] = True
        if dia is not None:
            gn[n]["isDiamond"] = dia
    stand_rep = {"switches": len(stand_rows), "flipped": len(stand_flips),
                 "fouledByDefault": sum(1 for r in stand_rows.values()
                                        if r["clearDefault"] is not None and r["clearDefault"] < 0),
                 "boardOnDefault": sum(1 for r in stand_rows.values()
                                       if r["boardDefault"] is not None and r["boardDefault"] < checks.STAND_BOARD),
                 "worstDefault": sorted(([n, r["clearDefault"], r["nearDefault"]] for n, r in stand_rows.items()
                                         if r["clearDefault"] is not None), key=lambda x: (x[1], x[0]))[:10]}
    # ---- engine service at DV's loco services: repair track, parts, diesel, water, coal (service.py)
    svc, svc_rep = service_stations(S, N, G, gs, gn, gt, T, data, stations, sel_yards, whole, inc, tables_from,
                                    [s for s in isegs] + (museum["segments"] if museum else []),
                                    [r["flipped" if gn[n].get("flipSwitchStand") else "default"]
                                     for n, r in sorted(stand_rows.items())],
                                    [(b["px"], b["pz"]) for b in bds.values()], col, objects, log, pax_avoid)
    for st in svc:
        add_station(st, S, N, areas, objects, span_chains, chains)
    bstats["postsWithSpeedPlates"] = sum(1 for p in posts if signmod.limits.plates(p) is not None)
    bstats["posts"] = len(posts)
    bstats["speedPlates"] = sum(1 for p in posts for k, v in p["plates"] if k.startswith("SpeedLimit") and v.strip().isdigit())
    signs_json = {"about": "Boards for relay/dv/Signs.rl, written by tools/dvpack/gen.py; don't edit by hand. Each "
                           "board is the exact dictionary written into the store; keys dv:P<DV x>_<DV z> of the post.",
                  "pack": "dv/" + name, "storeId": "signs", "mapIndustry": INTERCHANGE, "stateIndustry": STATE_INDUSTRY,
                  "indexKey": SIGN_INDEX_KEY, "transform": {"add": list(common.OFFSET)}, "boards": bds}
    # ---- terrain, streamed; the rail-to-ground probes answered from each tile as written
    probes = checks.rail_probes(ctx)
    bprobes = checks.board_probes(bds)
    manifest, depth, trep, got = terrain.build(S, N, inc, [G.T[k] for k in tts], sink,
                                               probes=[(p[2][0], p[2][2]) for p in probes]
                                               + [(x, z) for _, x, z in bprobes], whole=whole, log=log,
                                               procs=jobs)
    if whole:   # Railroader's buildings at DV's stations (tools/dvpack/scenery.py); terrain.build flattened their pads
        import scenery  # noqa: E402
        objects.update(scenery.objects(scenery.plan(S, N, inc)))
    ctx["boardGround"] = {k: g for (k, _, _), g in zip(bprobes, got[len(probes):])}
    got = got[:len(probes)]
    ctx["probeRows"] = [(p[0], p[1], p[2], p[2][1] - g) for p, g in zip(probes, got)]
    ctx["terrainSteps"] = trep["steps"]
    # ---- pack files
    pack_id, map_id, terrain_id = "dv/" + name, "dv/%s-map" % name, "dv/%s-terrain" % name
    about = ("Derail Valley's map" if whole else "A slice of Derail Valley's map (yards %s)" % ", ".join(sel_yards)) \
        + ", built from your own copy of the game. Freight moves yard to yard" \
        + ("; bought equipment arrives at the Harbor." if whole else ".")
    info = {"identifier": pack_id, "name": "Derail Valley" + (": " + " + ".join(yards) if not whole else ""),
            "author": "Crayon", "version": VERSION, "description": about,
            "dependencies": {"required": ["rr/game >=0.6.3"]}}
    defs = {"objects": [
        {"identifier": map_id, "metadata": {"name": "Derail Valley" if whole else "DV %s" % name,
                                            "description": "Derail Valley's layout.", "tags": [], "credits": CREDITS},
         "definition": {"kind": "Map", "mapData": "./Map.json", "terrainTileSets": [terrain_id], "components": {}}},
        {"identifier": terrain_id, "metadata": {"name": "Derail Valley terrain" if whole else "DV %s terrain" % name, "description": "Derail Valley's ground.",
                                                "tags": [], "credits": CREDITS},
         "definition": {"kind": "TerrainTileSet", "path": "Terrain", "attribution": CREDITS}}]}
    small = {"Info.json": json.dumps(info, indent=2).encode("utf-8"),
             "Definitions.json": json.dumps(defs, indent=2).encode("utf-8"),
             "Data/Map.json": mapjson.dumps(m).encode("utf-8"),
             "Terrain/Terrain.json": json.dumps({"origin": ORIGIN, "tileDimension": common.TILE,
                                                 "heightmapResolution": common.RES, "tiles": manifest},
                                                separators=(",", ":")).encode("utf-8")}
    signs_bytes = (json.dumps(signs_json, indent=1) + "\n").encode("utf-8")
    small["Scripts/Signs.json"] = signs_bytes
    spot = engine_spot(G, inc, data, isegs)
    parts_full = {st["id"]: service_mod().STORAGE["parts"] for st in svc if st["chain"]}
    scripts, srep = script_files(industries, sel_yards, map_id, tables_from, spot, inc_set, parts_full)
    srep["engineSpotOwn"] = spot
    small.update(scripts)
    for rel in sorted(small):
        sink(rel, small[rel])
    report = {"name": name, "pack": pack_id, "yards": sel_yards,
              "transform": {"add": list(common.OFFSET), "rule": "game = DV + add; headings unchanged"},
              "selection": sel, "priority": prio_rep, "industries": sorted(industries), "industriesSkipped": skipped,
              "interchange": inter, "museum": museum, "switchStands": stand_rep, "waterColumn": col,
              "service": svc_rep, "passenger": pax_rep,
              "terrain": trep, "signs": bstats, "scripts": srep, "packBytes": sink.bytes, "files": len(sink.sha),
              "seconds": round(time.time() - t0, 1)}
    return small, signs_bytes, report, ctx


def service_mod():
    import service  # noqa: E402  tools/dvpack/service.py
    return service


def script_files(industries, yards, map_id, tables_from, spot, inc_set, parts_full=None):
    """Scripts/: the refill (relay/Scripts/Main.rl as it is, which carries the signs hook, and Config.json) and the
    signs script; Tables.json only when --tables names one, cut to this pack's yards, with partsFull: each loco
    service with a repair track, its industry and its repair parts store's room in lb (Main.rl sets the store to
    partsStart once a save)."""
    out, rep = {}, {}
    main = open(os.path.join(common.RELAY_SCRIPTS, "Main.rl"), encoding="utf-8").read().replace("\r\n", "\n")
    if 'import "./Signs" as dvSigns' in main and "dvSigns.reconcileSigns()" in main:
        rep["mainHook"] = "shared relay/Scripts/Main.rl, unchanged (it calls Signs)"
    else:
        raise SystemExit("relay/Scripts/Main.rl lacks the signs hook (import \"./Signs\" as dvSigns; dvSigns.reconcileSigns())")
    out["Scripts/Main.rl"] = main.encode("utf-8")
    out["Scripts/Config.json"] = open(os.path.join(common.RELAY_SCRIPTS, "Config.json"), "rb").read()
    out["Scripts/Signs.rl"] = open(os.path.join(common.RELAY_DV, "Signs.rl"), "rb").read()
    if tables_from:
        tab, how = cut_tables(load_json(tables_from), industries, yards, map_id, spot, inc_set)
        if parts_full:
            tab["partsFull"] = dict(sorted(parts_full.items()))
        out["Scripts/Tables.json"] = (json.dumps(tab, indent=1) + "\n").encode("utf-8")
        rep["tables"] = how
    else:
        rep["tables"] = ("hook: no Scripts/Tables.json, so the scripts can't tell this pack's map: no refill, no speed "
                         "boards, and one Relay warning on each world load. Pass --tables FILE; ids here: "
                         "tracks I.<yard>.<track>.track, state %s, interchange %s.interchange, map %s"
                         % (STATE_INDUSTRY, INTERCHANGE, map_id))
    return out, rep


def segments_named(v):
    """Every segment id a tables entry names (its 'segment' and each part's), whatever the format."""
    out = []
    if isinstance(v, dict):
        for k, x in v.items():
            if k == "segment" and isinstance(x, str):
                out.append(x)
            elif isinstance(x, (dict, list)):
                out += segments_named(x)
    elif isinstance(v, list):
        for x in v:
            out += segments_named(x)
    return out


def cut_tables(tab, industries, yards, map_id, spot, inc_set):
    """A refill Tables.json cut to this pack: tracks whose industry is here (and all of whose segments are), hauls
    between its yards, its yards' distances; the state industry and interchange set to this pack's; the engine spot
    kept only if its segment is in the pack, else this pack's own (engine_spot)."""
    t = dict(tab)
    how = {"source": "tables"}
    ys = set(yards)
    if isinstance(t.get("tracks"), dict):
        before = len(t["tracks"])
        keep = {}
        for k, v in t["tracks"].items():
            if isinstance(v, dict) and v.get("industry") in industries:
                if all(s in inc_set for s in segments_named(v)):
                    keep[k] = v
                else:
                    how.setdefault("tracksDroppedForSegments", []).append(k)
        t["tracks"] = keep
        how["tracks"] = "%d of %d" % (len(keep), before)
    for key in ("loaded", "empty"):
        if isinstance(t.get(key), list):
            before = len(t[key])
            t[key] = [j for j in t[key] if not isinstance(j, dict) or (j.get("from") in ys and j.get("to") in ys)]
            how[key] = "%d of %d" % (len(t[key]), before)
    if isinstance(t.get("yards"), dict):
        t["yards"] = {k: v for k, v in t["yards"].items() if k in ys}
    if isinstance(t.get("miles"), dict):
        t["miles"] = {k: {j: x for j, x in v.items() if j in ys} if isinstance(v, dict) else v
                      for k, v in t["miles"].items() if k in ys}
    es = t.get("engineSpot")
    if not (isinstance(es, dict) and es.get("segment") in inc_set):
        if spot is None:
            raise SystemExit("no engine spot in this pack")
        how["engineSpot"] = "replaced %s (not in this pack) with %s" % (es.get("segment") if isinstance(es, dict) else es,
                                                                        spot["segment"])
        t["engineSpot"] = {"segment": spot["segment"], "end": spot["end"], "distance": spot["distance"]}
    else:
        how["engineSpot"] = "kept %s" % es["segment"]
    t.pop("service", None)
    t["map"] = map_id
    t["stateIndustry"] = STATE_INDUSTRY
    t["interchange"] = INTERCHANGE + ".interchange"
    return t, how


def engine_spot(G, inc, data, avoid):
    """Where a first locomotive goes in this pack: 20 m in from the buffer of a dead-end track of 60 m or more, not a
    freight track, the interchange or a turntable stall; DV's own engine-spawn tracks first (stations.json)."""
    S = G.S
    inc = set(inc)
    deg = collections.Counter()
    for sid in inc:
        for e in "ab":
            deg[S[sid][e]] += 1
    pit = {n for t in G.T.values() for n in t["nodeIds"]}
    freight = {s for v in data["industries"].values() for s in v["segments"]}
    spawn_ids = {"SY_" + "_".join(x.strip("[]") for x in l["track"].split("]_[")).replace("Y_", "", 1)
                 for l in load_json(common.STATIONS)["loco_spawners"]}
    best = None
    for sid in sorted(inc):
        s = S[sid]
        if sid in freight or sid in avoid or s["_length"] < 60 or s["a"] in pit or s["b"] in pit:
            continue
        for e in "ab":
            if deg[s[e]] == 1:
                key = (0 if sid.split(".")[0] in spawn_ids else 1, -s["_length"], sid)
                if best is None or key < best[0]:
                    best = (key, {"segment": sid, "end": e, "distance": 20.0, "metres": s["_length"],
                                  "dvSpawnTrack": key[0] == 0})
    return best[1] if best else None


# ---------------------------------------------------------------------------------------------- engine service

SERVICE_NAMES = {"repair": "Repair Track", "parts": "Repair Track", "diesel": "Diesel Stand", "coal": "Coaling Tower"}


def service_stations(S, N, G, gs, gn, gt, T, data, stations, sel_yards, whole, inc, tables_from, no_take, stands,
                     boards, col, objects, log, avoid=()):
    """The loco services (service.plan) for this pack: [station], report. Stations take no passenger track (DV's -LP
    stops and -SP coach storage, PAX_TRACK), no freight track (any of
    the refill's industries, DV's loading tracks too: a second repair track on one would muddle the game's repair
    estimate, which takes the first it finds; a fuel track may be a loading track, soft), no found locomotive's
    track, nor the interchange's or a museum delivery stall; the museum's repair stall comes first for a repair
    track. The water column already placed (Main.rl's world probe) is its station's column, so its track comes
    first for a fuel track. avoid: the passenger line's legs as the game routes them, which a station takes last."""
    import service  # noqa: E402  tools/dvpack/service.py
    import dvterrain  # noqa: E402  tools/terrain/dvterrain.py
    every = {y: st for y, st in stations.items()}
    near_yard = lambda x, z: min(every, key=lambda y: (math.hypot(x - every[y]["pos"][0], z - every[y]["pos"][2]), y))
    # each with what DV sells there (stations.json offers: repair, diesel, water, coal), all of it when not said
    pits = [(p["pos"][0] + common.OFFSET[0], p["pos"][1], p["pos"][2] + common.OFFSET[2],
             tuple(p["offers"]) if "offers" in p else service.ALL_OFFERS)
            for p in load_json(common.STATIONS).get("pitstops", []) if near_yard(p["pos"][0], p["pos"][2]) in sel_yards]
    exclude, soft = set(no_take), set()
    exclude.update(s for s in gs if PAX_TRACK.match(s.split(".")[0]))     # passenger stops and coach storage
    for v in data["industries"].values():
        exclude.update(v["segments"])
        if v["kind"] == "loading":
            soft.update(v["segments"])
    if tables_from:
        exclude.update(segments_named(load_json(tables_from).get("foundLocos", {})))
    # a loading track a found locomotive stands on, or one the interchange or the museum takes, is no fuel track
    soft -= set(no_take) | (set(segments_named(load_json(tables_from).get("foundLocos", {}))) if tables_from else set())
    props = []
    if whole:
        import scenery  # noqa: E402
        for pr in scenery.plan(S, N, inc):
            props += [(r[0] + common.OFFSET[0], r[1] + common.OFFSET[2]) + tuple(r[2:]) for r in pr["mask"]]
    # No facility within checks.FOUND_CLEAR of a found locomotive (checks.found_check): each eighth of every found
    # consist as a square prop mask that much and a metre wider each way.
    if tables_from:
        h = checks.FOUND_CLEAR + 1.0
        props += [(x, z, h, h, 0.0) for x, z in found_points(gs, gn, load_json(tables_from).get("foundLocos") or {})]
    fixed = [{"kind": "water", "builtin": "water-column", "segment": col["location"].split("|")[0],
              "location": col["location"], "angle": col["angle"], "position": col["position"],
              "rotation": col["rotation"], "id": "dv-water-column",
              "rect": service.rect_of("water-column", col["position"], col["rotation"][1])}]
    tts = [(t["position"][0], t["position"][2], t["radius"]) for t in gt.values()]
    tt_nodes = {n for t in gt.values() for n in t["nodeIds"]}
    out = service.plan(S, gs, gn, T, pits, {y: stations[y] for y in sel_yards if y in stations}, tt_nodes, tts,
                       exclude & set(gs), prefer={MUSEUM_REPAIR}, fixed=fixed,
                       stands=stands, boards=boards, props=props, ground=dvterrain.Ground(),
                       yards=[y for y in sel_yards if y in stations], named={MUSEUM_REPAIR: MUSEUM_SHOP},
                       prefer_fuel={fixed[0]["segment"].split(".")[0]}, tt_groups=[t["nodeIds"] for t in gt.values()],
                       soft=soft & set(gs), avoid=set(avoid) & set(gs))
    done = sorted((st for st in out if "skipped" not in st), key=lambda st: st["id"])
    skipped = [{"yard": st["yard"], "pits": st["pits"], "why": st["skipped"]} for st in out if "skipped" in st]
    count = collections.Counter(f["kind"] for st in done for f in st["facilities"])
    rep = {"stations": len(done), "pitstops": len(pits), "skipped": skipped,
           "facilities": dict(sorted(count.items())),
           "without": {k: [st["id"] for st in done if k in st["missing"]] for k in ("repair", "water", "diesel", "coal")},
           "noFuelTrack": [st["id"] for st in done if not st["fuel"]],
           "repairTracks": sum(1 for st in done if st["chain"]),
           "dvOffers": dict(sorted(collections.Counter(k for st in out for k in st.get("offers", ())).items())),
           "list": [{"id": st["id"], "name": st["name"], "offers": st.get("offers"), "track": st["track"],
                     "metres": st["metres"],
                     "ends": st["ends"], "fromPits": st["fromPits"], "pits": st["pits"],
                     "run": st["chain"],
                     "fuel": None if not st["fuel"] else {k: st["fuel"][k]
                                                          for k in ("track", "metres", "ends", "chain")},
                     "facilities": {f["kind"]: {"at": [round(v, 1) for v in f["position"]], "side": f.get("side"),
                                                "groundBelow": f.get("groundBelow"), "lead": bool(f.get("lead")),
                                                "object": f.get("id") or service_object_id(st["id"], f["kind"])}
                                    for f in st["facilities"]},
                     "missing": st["missing"]} for st in done]}
    if not QUIET:
        log("service: %d loco services, %s" % (len(done), rep["facilities"]))
    return done, rep


def passenger_stops(S, N, inc, sel_yards, taken, areas, found=()):
    """DV's -LP tracks as the base game's passenger stops: per town, an industry P.<yard> ("<area> Station", no
    components: the stop is the station's, StationDTO.passengerStop) in the town's area, and a station keyed by the
    yard in lower case, its code the yard's, its spans one per -LP track (more where span_pieces splits one), PAX_INSET
    m in from the track's ends. A track any of `taken` (freight, the interchange, the museum) or `found` (a found
    locomotive's track, tools/tables/build.py) shares a segment with is left out. Lines: PAX_LINES (none when
    PAX_LINES_ON is False), with the stops this pack has, entry keys water._keys, traverse times from the track
    distance between consecutive stops. Returns (stations, lines, report, {stop id: {span key: chain}})."""
    by = collections.defaultdict(lambda: collections.defaultdict(list))
    for sid in inc:
        mt = PAX_TRACK.match(sid.split(".")[0])
        if mt and mt.group(2) == "LP" and mt.group(1) in sel_yards:
            by[mt.group(1)][sid.split(".")[0]].append(sid)
    stations, rep, pax_chains, nodes = {}, {"stops": {}, "left": []}, {}, {}
    for y in sorted(by):
        key, spans, rows, best = y.lower(), {}, [], None
        for tid in sorted(by[y]):
            segs = sorted(by[y][tid])
            if any(s in taken for s in segs):
                rep["left"].append({"track": tid, "why": "taken: %s" % ("the interchange" if y == "HB" else "another industry")})
                continue
            if any(s in found for s in segs):
                rep["left"].append({"track": tid, "why": "a found locomotive stands on it"})
                continue
            ends = collections.Counter(S[s][e] for s in segs for e in "ab")
            outer = sorted(n for n, k in ends.items() if k == 1)
            if len(outer) != 2:
                rep["left"].append({"track": tid, "why": "not one run"})
                continue
            first = [s for s in segs if outer[0] in (S[s]["a"], S[s]["b"])][0]
            chain = order_chain(S, segs, first)
            L = sum(S[s]["_length"] for s in chain)
            if L - 2 * PAX_INSET < PAX_MIN:
                rep["left"].append({"track": tid, "why": "%.0f m" % L})
                continue
            lo, hi = walk(S, chain, outer[0], PAX_INSET), walk(S, chain, outer[0], L - PAX_INSET)
            short = tid[len("SY_%s_" % y):]
            for k, p in enumerate(span_pieces(S, chain, lo, hi)):
                sk = short if k == 0 else "%s-%d" % (short, k + 1)
                spans[sk] = p[1]
                pax_chains.setdefault(key, {})[sk] = p[0]
            rows.append({"track": tid, "metres": round(L - 2 * PAX_INSET, 1)})
            nodes.setdefault(key, set()).update(S[s][e] for s in chain for e in "ab")
            if best is None or L > best[0]:
                best = (L, chain)
        if not spans:
            continue
        area = areas["A." + y]
        iid = "P." + y
        area["industries"][iid] = {"name": "%s Station" % area["name"], "position": midpoint(S, N, best[1]),
                                   "usesContract": False, "trackSpans": {}, "components": {}}
        stations[key] = {"code": y, "name": area["name"],
                         "passengerStop": {"industry": iid, "trackSpans": dict(sorted(spans.items())),
                                           "basePopulation": PAX_POP.get(y, 20)}}
        rep["stops"][key] = {"industry": iid, "name": area["name"], "tracks": rows,
                             "metres": round(sum(r["metres"] for r in rows), 1)}
    import water  # noqa: E402  tools/dvpack/water.py: _keys, the game's ordinal keys
    lines = {}
    rep["lines"] = {}
    for idx, (lid, lname, ys) in enumerate(PAX_LINES if PAX_LINES_ON else ()):
        keys = [y.lower() for y in ys if y.lower() in stations]
        if len(keys) < 2:
            continue
        entries, legs = {}, []
        ek = water._keys(len(keys))
        for i, k in enumerate(keys):
            e = {"station": k}
            if i + 1 < len(keys):
                d = track_distance(S, inc, nodes[k], nodes[keys[i + 1]])
                if d is None:
                    raise SystemExit("passenger line %s: no track from %s to %s" % (lid, k, keys[i + 1]))
                e["traverseTimeToNext"] = int(round(d / PAX_MPS))
                legs.append([k, keys[i + 1], round(d / 1000.0, 1)])
            entries[ek[i]] = e
        lines[lid] = {"name": lname, "stations": entries}
        if idx:
            lines[lid] = {"name": lname, "order": 100 * idx, "stations": entries}
        rep["lines"][lid] = {"name": lname, "legsKm": legs}
    return stations, lines, rep, pax_chains


def track_distance(S, inc, src, dst):
    """The shortest track distance in m from any node of src to any of dst over the pack's segments (no turning
    rule: an estimate, for the timetable), or None."""
    adj = collections.defaultdict(list)
    for sid in inc:
        s = S[sid]
        adj[s["a"]].append((s["b"], s["_length"]))
        adj[s["b"]].append((s["a"], s["_length"]))
    dist = {n: 0.0 for n in src}
    pq = [(0.0, n) for n in sorted(src)]
    heapq.heapify(pq)
    while pq:
        d, n = heapq.heappop(pq)
        if n in dst:
            return d
        if d > dist.get(n, float("inf")):
            continue
        for m2, L in adj[n]:
            if d + L < dist.get(m2, float("inf")):
                dist[m2] = d + L
                heapq.heappush(pq, (d + L, m2))
    return None


def fractional_key(k):
    """Whether k is a line entry key the game takes (FractionalIndex.IsValid, as OpsDataChecks words it):
    lowercase letters, not ending in 'a'."""
    return isinstance(k, str) and re.fullmatch(r"[a-z]+", k) is not None and not k.endswith("a")


def line_issues(stations, lines):
    """OpsDataChecks.CheckLines and CheckMap's on-no-line, Railroader 0.6.3: [(rule, line or station, message)].
    Lines in order (order, then id); each needs two entries, keys fractional_key, stations that exist, none twice. The
    first is the main: the next may not tie its order; every other line is a branch that starts or ends at a main
    station (StationLines.TryFindJunction: one end on the main, the other not), has no main station between its ends,
    joins at a passenger stop and shares that junction with no other branch. A stop on no line has no neighbours
    (lines replace the legacy neighbours): on-no-line."""
    out = []
    order = sorted(((k, v) for k, v in (lines or {}).items() if v is not None),
                   key=lambda kv: (kv[1].get("order", 0), [ord(c) for c in kv[0]]))
    entries = lambda ln: [e for _, e in sorted((ln.get("stations") or {}).items(), key=lambda kv: [ord(c) for c in kv[0]])
                          if e is not None]
    is_stop = lambda k: k in stations and (stations[k] or {}).get("passengerStop") is not None
    for lid, ln in order:
        es = entries(ln)
        if len(es) < 2:
            out.append(("too-short", lid, "line %s needs at least two stations" % lid))
        for k in (ln.get("stations") or {}):
            if not fractional_key(k):
                out.append(("entry-key", lid, "line %s has entry key %r: lowercase letters, not ending in 'a'" % (lid, k)))
        seen = set()
        for e in es:
            st = e.get("station")
            if st is None or st not in stations:
                out.append(("missing-station", lid, "line %s lists station %s, which does not exist" % (lid, st)))
            elif st in seen:
                out.append(("repeated-station", lid, "line %s lists station %s more than once" % (lid, st)))
            else:
                seen.add(st)
    if order:
        main_id, main = order[0]
        if len(order) > 1 and order[1][1].get("order", 0) == main.get("order", 0):
            out.append(("tied-main", order[1][0], "lines %s and %s both have the lowest order" % (main_id, order[1][0])))
        on_main = {e.get("station") for e in entries(main) if e.get("station") is not None}
        junctions = {}
        for lid, ln in order[1:]:
            es = [e for e in entries(ln) if e.get("station") in stations]
            if not es:
                continue
            first = es[0]["station"] in on_main
            last = len(es) > 1 and es[-1]["station"] in on_main
            inner = any(e["station"] in on_main for e in es[1:-1])
            if first == last or inner:
                out.append(("branch-join", lid, "branch %s must start or end at a station on the main (%s), and share "
                                                "no other station with it" % (lid, main_id)))
                continue
            j = es[0]["station"] if first else es[-1]["station"]
            if not is_stop(j):
                out.append(("junction-not-stop", lid, "branch %s joins the main at %s, which must be a passenger stop"
                            % (lid, j)))
            if j in junctions:
                out.append(("shared-junction", lid, "branches %s and %s both join the main at %s" % (junctions[j], lid, j)))
            else:
                junctions[j] = lid
    on_lines = {e.get("station") for _, ln in order for e in entries(ln)}
    for k in sorted(stations):
        if is_stop(k) and k not in on_lines and not (stations[k]["passengerStop"].get("neighbors") and not order):
            out.append(("on-no-line", k, "station %s is on no line, so passengers can't travel to or from it" % k))
    return out


def leg_routes(stations, lines, max_iter=PAX_ROUTE_ITER):
    """Each line's legs, stop to stop, as the game's connectivity check searches them (CheckTrackConnectivity: from a
    stop's first span's lower end, its spans in key order, to the next stop's; HeuristicCosts.Zero, so diverging and
    throws cost nothing): [(line, from, to, [segments] or None)]. Without the route search, the track's shortest
    path (no turning rule) stands in."""
    out = []
    if not checks.HAVE_ROUTES:
        return out
    import routes  # noqa: E402  tools/track/routes.py
    g = checks.span_graph()
    first = lambda k: sorted(stations[k]["passengerStop"]["trackSpans"].items())[0][1][0].split("|")
    loc = lambda x: (x[0], g.ends[x[0]][0 if x[1] == "a" else 1], float(x[2]))
    for lid, ln in sorted((lines or {}).items()):
        ks = [e["station"] for _, e in sorted(ln["stations"].items()) if e["station"] in stations]
        for a, b in zip(ks, ks[1:]):
            srch = routes.S(g, loc(first(b)), 0, max_iter=max_iter, diverging=0, throw=0)
            r = srch.search(loc(first(a)))
            segs = None
            if r is not None:
                segs = []
                while r is not None:
                    if not segs or segs[-1] != r.loc[0]:
                        segs.append(r.loc[0])
                    r = r.parent
                segs = segs[::-1]
            out.append((lid, a, b, segs))
    return out


def passenger_check(ctx, small):
    """Each passenger stop: its industry exists with no spans or components of its own, the codes are unique, each
    line's stations exist, and no stop span shares a segment with any industry's span (freight, interchange, museum,
    loco services), a refill track or a found locomotive's spot (Scripts/Tables.json); and each span's route, as the
    game finds it between its ends, is its own track (checks.span_route)."""
    m = ctx["m"]
    stations = m["ops"].get("stations", {})
    inds = {iid: ind for a in m["ops"]["areas"].values() for iid, ind in a["industries"].items()}
    used = collections.defaultdict(set)
    for k, chain in ctx["spanChains"].items():
        for s in chain:
            used[s].add(k.rsplit(".", 1)[0])
    tab = small.get("Scripts/Tables.json")
    tsegs = collections.defaultdict(set)
    if tab:
        t = json.loads(tab.decode("utf-8"))
        for cid, v in (t.get("tracks") or {}).items():
            for s in segments_named(v):
                tsegs[s].add("refill " + cid)
        for s in segments_named(t.get("foundLocos", {})):
            tsegs[s].add("found locomotive")
    bad, codes = [], collections.Counter(st["code"] for st in stations.values())
    for c, n in codes.items():
        if n > 1:
            bad.append("code %s used %d times" % (c, n))
    for key, st in stations.items():
        ps = st.get("passengerStop")
        if not ps:
            continue
        ind = inds.get(ps["industry"])
        if ind is None:
            bad.append("%s: no industry %s" % (key, ps["industry"]))
        elif ind["trackSpans"] or ind["components"]:
            bad.append("%s: industry %s has spans or components" % (key, ps["industry"]))
        for sk, chain in ctx["paxChains"].get(key, {}).items():
            if checks.HAVE_ROUTES and checks.span_route(*ps["trackSpans"][sk]) != chain:
                bad.append("%s %s: the game's route between its ends isn't the track" % (key, sk))
            for s in chain:
                for who in sorted(used.get(s, ())) + sorted(tsegs.get(s, ())):
                    bad.append("%s %s: %s on %s" % (key, sk, who, s))
    issues = line_issues(stations, m["ops"].get("lines"))
    for rule, who, msg in issues:
        if rule != "on-no-line" or PAX_LINES_ON:
            bad.append(msg)
    unconnected = []
    for lid, a, b, segs in ctx.get("paxLegs") or ():
        if segs is None:
            unconnected.append("%s %s-%s" % (lid, a, b))
            bad.append("line %s: no route from %s to %s within %d iterations (CheckTrackConnectivity)"
                       % (lid, a, b, PAX_ROUTE_ITER))
    return {"pass": not bad, "lineIssues": [list(x) for x in issues], "legs": len(ctx.get("paxLegs") or ()), "stops": len(stations), "spans": sum(len(st["passengerStop"]["trackSpans"]) for st in stations.values()),
            "problems": bad[:20]}


def found_points(gs, gn, fl):
    """(x, z) in game coordinates at every eighth of each found locomotive's consist (tables foundLocos), on its
    segments' chords, as checks.found_check measures them."""
    out = []
    for sp in fl.get("spots", []):
        tr = fl["tracks"][sp["track"]]
        for i in range(9):
            u, acc = sp["u"] + sp["metres"] * i / 8.0, 0.0
            for p in tr["parts"]:
                n = p["to"] - p["from"]
                if u <= acc + n or p is tr["parts"][-1]:
                    seg = gs[p["segment"]]
                    a = gn[seg[p["farEnd"]]]["position"]
                    b = gn[seg["b" if p["farEnd"] == "a" else "a"]]["position"]
                    f = (p["from"] + u - acc) / max(math.dist(a, b), 1e-6)
                    out.append((a[0] + (b[0] - a[0]) * f, a[2] + (b[2] - a[2]) * f))
                    break
                acc += n
    return out


def service_object_id(sid, kind):
    return "dv-service-%s-%s" % (sid.split(".", 1)[1].lower(), kind)


def station_spans(S, st_id, run, letter, spans, span_chains):
    """The run's span (run: chain, start, lo, hi) as the industry's spans <letter>, <letter>2, ...: their keys and
    the segments they take."""
    chain, start = run["chain"], run["start"]
    lo, hi = walk(S, chain, start, run["lo"]), walk(S, chain, start, run["hi"])
    i0 = chain.index(lo[0]) if lo[0] in chain else 0
    i1 = chain.index(hi[0]) if hi[0] in chain else len(chain) - 1
    pieces = span_pieces(S, chain[i0:i1 + 1], lo, hi)
    keys = []
    for k, p in enumerate(pieces):
        key = letter if k == 0 else "%s%d" % (letter, k + 1)
        spans[key] = p[1]
        span_chains["%s.%s" % (st_id, key)] = p[0]
        keys.append(key)
    return sorted(keys, key=lambda x: (len(x), x)), chain[i0:i1 + 1]


def add_station(st, S, N, areas, objects, span_chains, chains):
    """One loco service into the map: its industry and its facilities' Builtins. As the base game's engine services:
    the repair track and the repair parts unloader on the repair span (t), the diesel and coal unloaders, for each
    fuel it has a stand or tower for, on the fuel track's span (f), which also holds the stand, tower and column. A
    station with no repair track (DV repairs nothing there) has no parts; one with only a water column has no
    industry at all (the column takes no supply)."""
    spans = {}
    import service  # noqa: E402
    have = {f["kind"] for f in st["facilities"]}
    keys, rchain = station_spans(S, st["id"], st, "t", spans, span_chains) if st["chain"] else ([], [])
    fkeys, fchain = station_spans(S, st["id"], st["fuel"], "f", spans, span_chains) \
        if st["fuel"] and (st["chain"] or have & {"diesel", "coal"}) else ([], [])
    comps = {}
    if st["chain"]:
        comps["repair"] = {"kind": "RepairTrack", "repairPartsLoadId": PARTS_LOAD, "canOverhaul": True,
                           "name": "%s %s" % (st["name"], SERVICE_NAMES["repair"]), "trackSpans": keys,
                           "carTypeFilter": "*"}
    for kind in ("parts", "diesel", "coal"):
        if (kind == "parts" and not st["chain"]) or (kind != "parts" and kind not in have):
            continue
        comps[service.COMPONENT[kind]] = {
            "kind": "IndustryUnloader", "loadId": service.LOADS[kind], "carUnloadRate": service.RATE[kind],
            "storageConsumptionRate": 0.0, "maxStorage": service.STORAGE[kind], "orderAwayEmpties": False,
            "orderLoads": False, "name": "%s %s" % (st["name"], SERVICE_NAMES[kind]),
            "trackSpans": keys if kind == "parts" else fkeys}
    if comps:
        chains[st["id"]] = rchain + fchain
        pos = midpoint(S, N, rchain or fchain)
        area = areas["A." + st["yard"]]
        area["industries"][st["id"]] = {"name": st["name"], "position": pos, "usesContract": False,
                                        "trackSpans": spans, "components": dict(sorted(comps.items()))}
        area["radius"] = max(area["radius"], round(math.hypot(pos[0] - area["position"][0],
                                                              pos[2] - area["position"][2]) + 150.0, 1))
    for f in st["facilities"]:
        if f.get("fixed"):
            continue
        o = {"kind": "Builtin", "builtinId": f["builtin"],
             "anchor": {"location": f["location"], "offset": [0.0, 0.0, 0.0], "angle": f["angle"], "snapToTerrain": False}}
        if f["kind"] in ("diesel", "coal"):
            o["params"] = {"supply": "industry", "sourceIndustryId": st["id"]}
        o.update({"position": f["position"], "rotation": f["rotation"], "scale": [1.0, 1.0, 1.0]})
        objects[service_object_id(st["id"], f["kind"])] = o
    st["spans"] = spans


# ---------------------------------------------------------------------------------------------- main

TWIN_SEED = 12345   # the --check twin's hash seed; this process runs with Python's own random one
HASH_PROBE = "dv hash probe"


def refuse(msg):
    raise SystemExit("refused: " + msg)


def remove_or_stop(p):
    """Delete a folder of ours (folders.remove_owned) or stop with one line; nothing else has changed yet."""
    try:
        common.remove_owned(p)
    except common.Leftover as e:
        raise SystemExit("couldn't remove %s, left by an earlier run (%s)%s. It's kept as ours: run again once "
                         "it's free." % (p, folders.why(e.cause, p), "; a program holds a file in it" if e.locked else ""))


def put_back(dst, old, ident):
    """A run cut off between the two moves of swap_in left dst missing, the old pack in `old` and the swap's marker
    beside them: move the old pack back, before anything is cleared. Returns a note, or None when there was nothing
    to do (an `old` without the marker is left from a swap that finished: the caller clears it); stops with one
    line if it can't be moved (both stay where they are)."""
    if common.folder_state(old, ident=ident) != "ours":
        return None
    try:
        if not folders.put_back(dst, old, folders.pack_swap_mark(dst)):
            return None
    except OSError as e:
        raise SystemExit("%s is missing and the pack an earlier run moved aside is in %s; it couldn't be moved back "
                         "(%s). Nothing was deleted: move it back yourself, or run again." % (dst, old, folders.why(e)))
    return "note: an earlier build was cut off part way; the pack it had moved aside is back in %s" % dst


def swap_in(building, dst, old, ident):
    """The new pack (building, its marker taken out) in place of dst; the old one moved to `old` first, and moved
    back if the new one won't go in. Stops with one line on failure, saying where each copy is."""
    kept = "%s is as it was, and the new pack is in %s (the next build clears it and builds again)" % (dst, building)
    try:
        st = common.folder_state(old, ident=ident, mark=common.PACK_MARK)
        if st == "foreign":
            raise SystemExit("built, but %s is in the way and this didn't make it (%s); %s"
                             % (old, folders.not_ours(old, ident=ident), kept))
        if st != "missing":
            common.remove_owned(old)
        os.remove(os.path.join(building, common.PACK_MARK))     # Info.json says dv/<name>: still ours without it
    except common.Leftover as e:
        raise SystemExit("built, but couldn't make way for the swap (%s: %s); %s"
                         % (e.path, folders.why(e.cause, e.path), kept))
    except OSError as e:
        raise SystemExit("built, but couldn't make way for the swap (%s); %s" % (folders.plain(e), kept))
    here = "is open in another program: close that and run again"
    mark = folders.pack_swap_mark(dst)
    with folders.hold_ctrl_c():     # the two moves that belong together
        try:
            folders.mark_swap(mark, dst, old)      # until both moves are done
        except OSError as e:
            raise SystemExit("built, but couldn't write beside %s (%s); %s" % (dst, folders.why(e), kept))
        try:
            if os.path.isdir(dst) and not folders.is_link(dst) and not os.listdir(dst):
                os.rmdir(dst)
            elif os.path.lexists(dst):
                common.replace(dst, old)       # the old pack stays until the new one is in
        except OSError as e:
            folders.unmark_swap(mark)
            held = folders.held_file(dst) if isinstance(e, PermissionError) else None
            raise SystemExit("built, but couldn't move the old pack %s aside (%s)%s; %s"
                             % (dst, folders.why(e), ": %s %s" % (held, here) if held else "", kept))
        try:
            common.replace(building, dst)
        except OSError as e:
            back = ""
            if os.path.lexists(old) and not os.path.lexists(dst):
                try:
                    common.replace(old, dst)
                    back = "; the old pack is back in place"
                except OSError:
                    back = "; the old pack is in %s, and the next build moves it back first" % old
            if os.path.lexists(dst):
                folders.unmark_swap(mark)
            raise SystemExit("built, but couldn't move the new pack into %s (%s)%s; the new pack is in %s"
                             % (dst, folders.why(e), back, building))
        folders.unmark_swap(mark)       # the new pack is in: an old one left beside it is only cleared


def twice_line(t):
    """--check's verdict in plain words."""
    if t["pass"]:
        return "check: built it twice, both copies identical"
    what = [w for w, same in (("files differ", t["filesIdentical"]), ("ids differ", t["idsIdentical"])) if not same]
    return ("check: built it twice and the two copies aren't the same (%s): that's a fault in these tools, not in "
            "your setup" % ", ".join(what))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--yards", default=",".join(DEFAULT_YARDS))
    ap.add_argument("--name", default="dv-slice")
    ap.add_argument("--check", action="store_true", help="also regenerate in a fresh process and compare bytes and ids")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tables", help="a refill Tables.json to cut to these yards into Scripts/")
    ap.add_argument("--out", help="the pack folder to write (default output/<name>)")
    ap.add_argument("--jobs", type=int, help="terrain worker processes")
    ap.add_argument("--digest-only", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    yards = "all" if a.yards == "all" else [y.strip() for y in a.yards.split(",") if y.strip()]
    if not (a.name == "dv" or a.name.startswith("dv-")) or os.path.basename(a.name) != a.name:
        raise SystemExit("refused: pack names are dv or dv-*")
    jobs = common.check_jobs(a.jobs) or common.default_jobs()
    if a.digest_only:
        sink = Sink(None)
        _, _, _, ctx = build(yards, a.name, sink, a.tables, log=lambda *x: None, jobs=jobs)
        ids = checks.id_lists(ctx)
        print(json.dumps({"digest": sink.digest(), "ids": hashlib.sha256(json.dumps(ids, sort_keys=True).encode()).hexdigest(),
                          "files": len(sink.sha), "probe": hash(HASH_PROBE), "hashSeed": os.environ.get("PYTHONHASHSEED")}))
        return 0
    ident = "dv/" + a.name
    if a.tables and not os.path.isfile(a.tables):
        raise SystemExit("--tables: no file at %s" % a.tables)
    if a.out and folders.unhandled_path(a.out):
        refuse("--out %s: give the folder by its drive letter (a \\\\?\\Volume{...} or device path isn't handled)" % a.out)
    dst = os.path.realpath(os.path.abspath(a.out)) if a.out else os.path.join(common.PACKS, a.name)
    building, old, failed = common.pack_staging(dst)
    if a.dry_run:
        building = None
    if building:
        # Only ever delete or replace a folder these tools made (or an empty one).
        if common.folder_state(dst, ident=ident) == "foreign":
            refuse("%s is already there and this didn't make it (%s). Move it, or pick another --out."
                   % (dst, folders.not_ours(dst, ident=ident)))
        for p in (building, old, failed):
            if common.folder_state(p, ident=ident, mark=common.PACK_MARK) == "foreign":
                refuse("%s is in the way and this didn't make it (%s). Move it."
                       % (p, folders.not_ours(p, ident=ident)))
        back = put_back(dst, old, ident)      # before anything is cleared
        if back:
            print(back, flush=True)
        for p in (building, old):    # left by a run that stopped part way
            if common.folder_state(p, ident=ident, mark=common.PACK_MARK) == "ours":
                remove_or_stop(p)
        try:
            os.makedirs(building, exist_ok=True)
            with open(os.path.join(building, common.PACK_MARK), "w", encoding="utf-8") as fh:
                fh.write("A pack tools/dvpack/gen.py is building; taken out when it's swapped in.\n")
        except OSError as e:
            raise SystemExit("can't write beside %s (%s): pick another --out" % (dst, e))
    note = checks.skip_note()
    if note:
        print(note)
    sink = Sink(building)
    log = (lambda s: print(s, flush=True) if s.startswith("  ") else None) if QUIET else print
    small, signs_bytes, report, ctx = build(yards, a.name, sink, a.tables, log=log, jobs=jobs)
    try:
        return finish(a, yards, jobs, ident, dst, building, old, failed, sink, small, signs_bytes, report, ctx)
    finally:
        if _TWIN and _TWIN[0].poll() is None:      # Ctrl+C, an error: the second generation doesn't run on
            folders.kill_tree(_TWIN[0])


_TWIN = []


def finish(a, yards, jobs, ident, dst, building, old, failed, sink, small, signs_bytes, report, ctx):
    """The checks, the --check twin, the swap and the report, after the pack's files are written."""
    twin = None
    if a.check:
        # Started now, when this generation's terrain workers are done, so only one pool runs at a time. Its hash
        # seed is fixed (-I would ignore PYTHONHASHSEED; -P -s keep the rest of -I, the environment is cleaned of
        # other PYTHON* settings), and this process's own is random, so the two hash differently.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
        env["PYTHONHASHSEED"] = str(TWIN_SEED)
        twin = subprocess.Popen([sys.executable, "-P", "-s", "-X", "utf8", os.path.abspath(__file__), "--yards", a.yards,
                                 "--name", a.name, "--jobs", str(jobs), "--digest-only"]
                                + (["--tables", a.tables] if a.tables else []),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                errors="replace", env=env, stdin=subprocess.DEVNULL, **folders.dies_with_me())
        _TWIN.append(twin)
    if QUIET:
        print("  checking the pack%s" % (", and building it a second time to compare" if a.check else ""), flush=True)
    t1 = time.time()
    res = checks.run(ctx, small)
    import service  # noqa: E402
    tab = small.get("Scripts/Tables.json")
    fl = (json.loads(tab.decode("utf-8")).get("foundLocos") or {}) if tab else {}
    res["service"] = service.check(ctx["m"], report["service"], ctx["spanChains"],
                                  {sid: s["_length"] for sid, s in ctx["S"].items()}, segments_named(fl.get("tracks", {})))
    res["passenger"] = passenger_check(ctx, small)
    res["seconds"] = round(time.time() - t1, 1)
    report["checks"] = res
    report["digest"] = sink.digest()
    if twin is not None:
        while True:
            try:
                out, err = twin.communicate(timeout=0.5)     # in short waits: one long wait doesn't hear Ctrl+C on Windows
                break
            except subprocess.TimeoutExpired:
                pass
        try:
            other = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            said = [ln for ln in (out + "\n" + err).splitlines() if ln.strip()]
            raise SystemExit("the second generation (--check) failed: " + ("\n" + out[-2000:] + err[-2000:] if folders.DEBUG
                                                                             else (said[-1] if said else "no output")))
        ids_here = hashlib.sha256(json.dumps(checks.id_lists(ctx), sort_keys=True).encode()).hexdigest()
        res["twice"] = {"pass": other["digest"] == report["digest"] and other["ids"] == ids_here,
                        "filesIdentical": other["digest"] == report["digest"], "idsIdentical": other["ids"] == ids_here,
                        "files": [len(sink.sha), other["files"]], "secondHashSeed": other.get("hashSeed"),
                        "hashesDiffered": other.get("probe") != hash(HASH_PROBE)}
    ok = all(v.get("pass", True) for v in res.values() if isinstance(v, dict))
    report["pass"] = ok
    report["totalSeconds"] = round(time.time() - t1 + report["seconds"], 1)
    os.makedirs(OUT, exist_ok=True)
    notes = []
    if building and ok:
        swap_in(building, dst, old, ident)
        for p in (old, failed):           # the old pack, and a failed one from an earlier run
            if common.folder_state(p, ident=ident, mark=common.PACK_MARK) in ("ours", "empty"):
                try:
                    common.remove_owned(p)
                except common.Leftover as e:
                    notes.append("note: built, but couldn't remove %s (%s); the next build clears it"
                                 % (p, folders.why(e.cause, p)))
        os.makedirs(os.path.dirname(common.SIGNS_OUT), exist_ok=True)
        with open(common.SIGNS_OUT, "wb") as fh:
            fh.write(signs_bytes)
        report["written"] = dst
    elif building:
        if common.folder_state(failed, ident=ident, mark=common.PACK_MARK) in ("ours", "empty"):
            remove_or_stop(failed)
        try:
            common.replace(building, failed)
            report["failedPack"] = failed
        except OSError as e:
            failed = "%s (it couldn't be moved to %s: %s)" % (building, failed, folders.why(e))
            report["failedPack"] = building
    report["notes"] = notes
    with open(os.path.join(OUT, a.name + "-report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    summary = {k: report[k] for k in ("name", "terrain", "signs", "scripts", "packBytes", "files", "seconds", "totalSeconds")}
    summary["yards"] = len(report["yards"])
    summary["industries"] = len(report["industries"])
    summary["interchange"] = {k: report["interchange"][k] for k in ("id", "mode", "spans", "metres")}
    if report["museum"]:
        summary["museum"] = {k: report["museum"][k] for k in ("name", "interchange", "metres")}
    summary["selection"] = {k: report["selection"][k] for k in ("segments", "nodes", "km", "turntables")}
    summary["checks"] = {k: ({kk: vv for kk, vv in v.items() if not isinstance(vv, (list, dict)) or kk in ("worst",)}
                             if isinstance(v, dict) else v) for k, v in res.items()}
    if not QUIET:
        print(json.dumps(summary, indent=1))
    for n in notes:
        print(n)
    if "twice" in res and not (QUIET and res["twice"]["pass"]):    # build.py says a good one itself, at the end
        print(twice_line(res["twice"]))
    bad = sorted(k for k, v in res.items() if isinstance(v, dict) and v.get("pass") is False)
    where = os.path.join(OUT, a.name + "-report.json")
    if building and not ok:
        print("FAIL: %s failed (the figures are in %s); %s is left as it was, and the failed pack is in %s"
              % (", ".join(bad) or "a check", where, dst, failed))
    elif not ok:
        print("FAIL: %s failed (the figures are in %s)" % (", ".join(bad) or "a check", where))
    elif QUIET:
        print("  %d files, every check passed" % report["files"])
    else:
        print("PASS")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(folders.guard(main, "stopped: the next run clears what this one left"))
