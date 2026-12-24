"""Offline checks of a generated DV pack, each {"pass": bool, ...}.

graph       every segment's nodes exist; no node joins more than three segments; no node joins two legs without
            their stem (a reversal); one track island (a turntable's pit nodes joined) holds every industry and the
            interchange; posted limits are 5..100 mph in steps of 5
railGround  rail every 25 m along every segment outside flagged bridges and tunnels (and turntable pits, within
            15.6 m of a centre), against the written tiles as the game decodes them: within 1 m
yardGrade   each DV freight track: its grade end to end and its steepest 20 m; the steepest is reported, not judged
signs       every board within 2 m of its DV post, in game coordinates; a board signs.py moved along its track off
            a bridge, within 2 m plus the metres it moved (at most signs.SLIDE_MAX)
terrainSteps  (terrain.build) every written vertex against its east and north neighbour, across the whole map and
            its tile seams: no step over 5 m; seams agree; DV's own steps at the same vertices reported beside
files       every JSON file strict JSON (tiles are streamed to disk, encoded as terrain.encode writes them)
spans       every span's route as the game finds it (span costs, 200 iterations) is its own track, and the end
            flip the game does at load (orient_inward) changes neither end on that route (no load warning). Needs
            the route search (tools/track/search.py, routes.py); skipped without it
trackGeometry  the pack graph is graph-merged.json translated; curvature <= 38 deg; turntables 15 m with valid stops
diamonds    Map.json's isDiamond nodes built as the game builds them at load, in Map.json's order
            (tools/track/convert.py, diamond_build: crossing pairs found, then the four rail meeting points within
            0.02 m and each leg's tie zone, a later diamond on what an earlier one left): every isDiamond node
            paired and every pair builds
"""
import collections, json, math, os

import numpy as np

import common

# The route search (tools/track/search.py, routes.py) is included; without it the span check is skipped.
_TRACK = os.path.join(common.ROOT, "tools", "track")
_MISSING = [f for f in ("search.py", "routes.py") if not os.path.isfile(os.path.join(_TRACK, f))]
HAVE_ROUTES = not _MISSING


def skip_note():
    """One line saying the span check is skipped and why, or None when it runs."""
    if not _MISSING:
        return None
    return "info: no %s in tools/track, so the span check is skipped and each track is written as one span" \
        % ", ".join(_MISSING)


RAIL_GROUND = 1.0
SIGN_REACH = 2.0
GRADE_WINDOW = 20.0
TT_RIM = 15.6      # m: a turntable's pit and rim count as a structure


def id_lists(ctx):
    m = ctx["m"]
    inds, comps = [], []
    for a in m["ops"]["areas"].values():
        for iid, ind in a["industries"].items():
            inds.append(iid)
            comps += [iid + "." + c for c in ind["components"]]
    return {"nodes": sorted(m["graph"]["nodes"]), "segments": sorted(m["graph"]["segments"]),
            "turntables": sorted(m["graph"]["turntables"]), "areas": sorted(m["ops"]["areas"]),
            "industries": sorted(inds), "components": sorted(comps),
            "signs": sorted(b["key"] for b in ctx["boards"])}


def graph_check(m):
    g = m["graph"]
    N, S, T = g["nodes"], g["segments"], g["turntables"]
    bad = []
    touch = collections.defaultdict(list)
    for sid, s in S.items():
        for e in "ab":
            if s[e] not in N:
                bad.append("segment %s: no node %s" % (sid, s[e]))
            touch[s[e]].append(sid)
    over = [n for n, v in touch.items() if len(v) > 3]

    def side(sid, n):
        pitch, yaw = (math.radians(v) for v in N[n]["rotation"][:2])
        s = S[sid]
        q = N[s["b"] if s["a"] == n else s["a"]]["position"]
        p = N[n]["position"]
        return 1 if math.sin(yaw) * (q[0] - p[0]) + math.cos(yaw) * (q[2] - p[2]) >= 0 else -1

    reversal = [n for n, v in touch.items() if len(v) == 2 and side(v[0], n) == side(v[1], n)]
    for t in T.values():
        for n in t["nodeIds"]:
            if n not in N:
                bad.append("turntable node %s missing" % n)
    # islands
    adj = collections.defaultdict(set)
    for s in S.values():
        adj[s["a"]].add(s["b"])
        adj[s["b"]].add(s["a"])
    for t in T.values():
        for n in t["nodeIds"]:
            adj[n].update(t["nodeIds"])
    comp, cid = {}, 0
    for n0 in sorted(adj):
        if n0 in comp:
            continue
        stack = [n0]
        while stack:
            x = stack.pop()
            if x in comp:
                continue
            comp[x] = cid
            stack.extend(adj[x])
        cid += 1
    span_islands = set()
    for a in m["ops"]["areas"].values():
        for iid, ind in a["industries"].items():
            for locs in ind["trackSpans"].values():
                for loc in locs:
                    sid = loc.split("|")[0]
                    if sid not in S:
                        bad.append("%s: span on missing segment %s" % (iid, sid))
                    else:
                        span_islands.add(comp[S[sid]["a"]])
    lim = [sid for sid, s in S.items() if "speedLimit" in s and (s["speedLimit"] % 5 or not 5 <= s["speedLimit"] <= 100)]
    unposted = sum(1 for s in S.values() if "speedLimit" not in s)
    ok = not bad and not over and not reversal and len(span_islands) == 1 and not lim
    return {"pass": ok, "problems": bad[:20], "over3": over, "reversals": reversal, "islands": cid,
            "industryIslands": len(span_islands), "badLimits": lim, "unposted": unposted,
            "nodes": len(N), "segments": len(S), "turntables": len(T)}


def rail_probes(ctx, step=25.0):
    """(segment, metres, game point of the rail) every 25 m along every segment outside flagged bridges and
    tunnels and outside turntable pits; terrain.build answers the ground at each from the tile it writes."""
    S, N = ctx["S"], ctx["N"]
    tts = [ctx["G"].T[k]["position"] for k in ctx["turntables"]]
    rows = []
    ctx["probeSkips"] = {"structureSegments": 0, "pitPoints": 0}
    for sid in ctx["inc"]:
        s = S[sid]
        if common.structure(s):
            ctx["probeSkips"]["structureSegments"] += 1
            continue
        P = common.curve(N, s)
        tab = common.geom.arc_table(P)
        L = float(tab[1][-1])
        ds = list(np.arange(0.0, L, step)) + [L]
        p = common.geom.bez(P, common.geom.t_at(P, np.array(ds), tab))
        for d, q in zip(ds, p):
            if any(math.hypot(q[0] - c[0], q[2] - c[2]) < TT_RIM for c in tts):
                ctx["probeSkips"]["pitPoints"] += 1
                continue
            rows.append((sid, round(float(d), 1), common.to_game(q)))
    return rows


def rail_ground(ctx):
    rows = ctx["probeRows"]
    r = np.array([x[3] for x in rows])
    bad = [x for x in rows if not abs(x[3]) <= RAIL_GROUND]
    worst = sorted(rows, key=lambda x: -abs(x[3]) if x[3] == x[3] else -1e9)[:5]
    return {"pass": not bad, "points": len(rows), "segmentsSkippedAsStructures": ctx["probeSkips"]["structureSegments"],
            "turntablePitPointsSkipped": ctx["probeSkips"]["pitPoints"],
            "railMinusGround": {"median": round(float(np.nanmedian(r)), 3), "min": round(float(np.nanmin(r)), 3),
                                "max": round(float(np.nanmax(r)), 3)},
            "over1m": len(bad), "overList": [{"segment": w[0], "at": w[1], "railMinusGround": round(float(w[3]), 3)}
                                              for w in bad[:30]],
            "worst": [{"segment": w[0], "at": w[1], "railMinusGround": round(float(w[3]), 3),
                       "game": [round(v, 1) for v in w[2]]} for w in worst]}


# ---- track spans: the route the game finds between a span's ends, and the end flip it does at load

SPAN_DIVERGING, SPAN_ITER = 100, 200     # the game's span search: a diverging leg's cost; its iteration cap
_RG = None


def span_graph():
    """The route search's graph (tools/track/routes.py) of graph-merged.json: the pack's graph, translated,
    with the segment priorities the pack is written with (tools/track/priority.json)."""
    global _RG
    if _RG is None:
        import routes, priority
        _RG = routes.G(common.GRAPH, routes.priorities(common.GRAPH, priority.RULES))
    return _RG


def span_route(lo, hi):
    """Segments of the route the game finds for a span from lower to upper ('seg|end|m' strings): the route search
    (tools/track/search.py) with span costs (diverging 100, nothing for a throw), train length 0 and at most 200
    iterations, as Railroader 0.6.3 searches a span. None: no route."""
    import routes
    g = span_graph()
    loc = lambda x: (x[0], g.ends[x[0]][0 if x[1] == "a" else 1], float(x[2]))
    s = routes.S(g, loc(hi.split("|")), 0, max_iter=SPAN_ITER, diverging=SPAN_DIVERGING, throw=0)
    r = s.search(loc(lo.split("|")))
    if r is None:
        return None
    out, st = [], r
    while st is not None:
        if not out or out[-1] != st.loc[0]:
            out.append(st.loc[0])
        st = st.parent
    return out[::-1]


def orient_inward(S, route, lo, hi):
    """The end flip Railroader 0.6.3 does to a span at load, on (seg, end, m) lists over the route's segments:
    each end turned to point into the span. One segment: both measured from a, then the one further along flipped
    to measure from b. More: an end measured from the node its segment shares with the next one in is flipped. S:
    segments with a, b and _length."""
    flip = lambda x: [x[0], "b" if x[1] == "a" else "a", S[x[0]]["_length"] - x[2]]
    l2, u2 = list(lo), list(hi)
    if len(route) == 1:
        if l2[1] != "a":
            l2 = flip(l2)
        if u2[1] != "a":
            u2 = flip(u2)
        if u2[2] > l2[2]:
            u2 = flip(u2)
        else:
            l2 = flip(l2)
    else:
        nb, pb = S[route[1]], S[route[-2]]
        end_node = lambda x: S[x[0]][x[1]]
        if end_node(l2) in (nb["a"], nb["b"]):
            l2 = flip(l2)
        if end_node(u2) in (pb["a"], pb["b"]):
            u2 = flip(u2)
    return l2, u2


def span_check(ctx):
    """Every written span: the route the game finds between its ends (span_route) is the track it stands for, and
    the end flip at load (orient_inward) leaves both ends as written (no "endpoint pointing out of the span")."""
    if not HAVE_ROUTES:
        return {"skipped": "no tools/track/search.py, routes.py"}
    m = ctx["m"]
    S = ctx["S"]
    flips, wrong, none_, n = [], [], [], 0
    for a in m["ops"]["areas"].values():
        for iid, ind in a["industries"].items():
            for k, locs in sorted(ind["trackSpans"].items()):
                n += 1
                name = "%s.%s" % (iid, k)
                route = span_route(*locs)
                if route is None:
                    none_.append(name)
                    continue
                if route != ctx["spanChains"][name]:
                    wrong.append({"span": name, "route": route[:12], "track": ctx["spanChains"][name][:12]})
                lo, hi = [[x.split("|")[0], x.split("|")[1], float(x.split("|")[2])] for x in locs]
                l2, u2 = orient_inward(S, route, lo, hi)
                same = lambda x, y: x[0] == y[0] and x[1] == y[1] and abs(x[2] - y[2]) < 0.001
                if not (same(l2, lo) and same(u2, hi)):
                    flips.append(name)
    return {"pass": not flips and not wrong and not none_, "spans": n, "industriesSplit": ctx.get("spanSplits", []),
            "routeNotTheTrack": wrong[:10], "noRoute": none_, "wouldFlip": flips[:30], "flipCount": len(flips)}


def track_geometry(ctx):
    """Track checks on the final graph: the pack's graph is graph-merged.json translated, exactly (so the fit and
    route figures measured on that graph hold for the pack), and the checks that depend on the graph alone run again
    on the pack: every segment's curvature at most 38 degrees as the game samples it (geom.game_degrees), every
    turntable 15 m with valid stops and its pit nodes on the rim."""
    m, src = ctx["m"]["graph"], ctx["S"]
    srcN = ctx["N"]
    off = []
    for nid, n in m["nodes"].items():
        if common.to_game(srcN[nid]["position"]) != n["position"]:
            off.append(nid)
    segdiff = [sid for sid, s in m["segments"].items()
               if (s["a"], s["b"], s.get("speedLimit"), s.get("flags")) != (src[sid]["a"], src[sid]["b"],
                                                                             src[sid].get("speedLimit"), src[sid].get("flags"))]
    over38, over23 = [], 0
    for sid, s in m["segments"].items():
        A, B = m["nodes"][s["a"]], m["nodes"][s["b"]]
        P = common.geom.rr_curve(A["position"], common.geom.forward_of(*A["rotation"][:2]),
                                 B["position"], common.geom.forward_of(*B["rotation"][:2]))
        deg, _ = common.geom.game_degrees(P)
        if deg > 38:
            over38.append((sid, deg))
        over23 += deg > 23
    tt_bad = []
    for k, t in m["turntables"].items():
        n = t["subdivisions"]
        if t["radius"] != 15.0 or n % 2 or not 6 <= n <= 58 or len(t["nodeIds"]) != n:
            tt_bad.append(k)
            continue
        c = t["position"]
        for i, nid in enumerate(t["nodeIds"]):
            p = m["nodes"][nid]["position"]
            if abs(math.hypot(p[0] - c[0], p[2] - c[2]) - 15.0) > 0.05:
                tt_bad.append("%s stop %d" % (k, i))
                break
    whole = ctx.get("whole")
    full = (len(m["segments"]) == len(src)) if whole else None
    ok = not off and not segdiff and not over38 and not tt_bad and (not whole or full)
    return {"pass": ok, "nodesOffMerged": off[:10], "segmentsDifferingFromMerged": segdiff[:10],
            "wholeGraph": full, "over38": over38, "over23": over23, "turntablesBad": tt_bad,
            "turntables": len(m["turntables"])}


def yard_grade(ctx):
    S, N = ctx["S"], ctx["N"]
    out = []
    for iid, ind in sorted(ctx["industries"].items()):
        pts = []
        for sid in ind["segments"]:
            p, _, _, _ = common.sample(common.curve(N, S[sid]), 1.0)
            if pts and np.linalg.norm(np.array(pts[-1][-1]) - p[0]) > 0.5:
                p = p[::-1]
            pts.append(p)
        P = np.concatenate(pts)
        h = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(P[:, 0]), np.diff(P[:, 2])))])
        L = float(h[-1])
        end = abs(P[-1, 1] - P[0, 1]) / L * 100 if L > 0 else 0.0
        steep = 0.0
        j = 0
        for i in range(len(h)):
            while j < len(h) and h[j] - h[i] < GRADE_WINDOW:
                j += 1
            if j >= len(h):
                break
            steep = max(steep, abs(P[j, 1] - P[i, 1]) / (h[j] - h[i]) * 100)
        out.append({"industry": iid, "kind": ind["kind"], "metres": round(L, 1), "gradePct": round(end, 2),
                    "steepest20mPct": round(steep, 2)})
    out.sort(key=lambda x: (-x["gradePct"], -x["steepest20mPct"], x["industry"]))
    # any track a car may stand on, for scale: each segment's steepest 20 m (or its whole length when shorter)
    seg = []
    for sid in ctx["inc"]:
        p, _, _, _ = common.sample(common.curve(N, S[sid]), 1.0)
        h = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(p[:, 0]), np.diff(p[:, 2])))])
        w = min(GRADE_WINDOW, float(h[-1]))
        if w < 5:
            continue
        k = max(1, int(round(w)))
        g = np.abs(p[k:, 1] - p[:-k, 1]) / np.maximum(h[k:] - h[:-k], 1e-6) * 100
        seg.append((round(float(g.max()), 2), sid, "yard" if S[sid].get("flags", 0) & common.FLAG_YARD else S[sid]["_class"]))
    seg.sort(reverse=True)
    by = {}
    for g, sid, cls in seg:
        by.setdefault(cls, {"segment": sid, "steepest20mPct": g})
    return {"pass": True, "steepest": out[0] if out else None, "freightTracksAllLevel": all(x["gradePct"] == 0 and x["steepest20mPct"] == 0 for x in out),
            "steepestByClass": by, "tracks": out}


def sign_check(ctx):
    import signs   # noqa: E402  tools/dvpack/signs.py: SLIDE_MAX
    b = ctx["boards"]
    moved = [x for x in b if x.get("slid")]
    reach = lambda x: SIGN_REACH + x["slid"] if 0 < x.get("slid", 0) <= signs.SLIDE_MAX else SIGN_REACH
    far = [x for x in b if x["toPost"] > reach(x)]
    d = [x["toPost"] for x in b if not x.get("slid")]
    return {"pass": not far, "boards": len(b), "maxToPost": round(max(d), 3) if d else None,
            "medianToPost": round(float(np.median(d)), 3) if d else None, "over2m": [x["key"] for x in far],
            "movedOffBridges": len(moved), "maxSlid": round(max(x["slid"] for x in moved), 2) if moved else None,
            "leftHanging": sorted(x["key"] for x in b if x.get("why")),
            "leftSide": sum(1 for x in b if x["side"] == "left"),
            "maxYawDiff": round(max(abs(x["yawDiff"]) for x in b), 2) if b else None}


def files_check(files):
    """Every JSON file parses as strict JSON (no numpy reprs, NaN or Infinity) and every tile is a whole RIFF."""
    bad = []
    for rel, data in sorted(files.items()):
        if rel.endswith(".json"):
            try:
                json.loads(data.decode("utf-8-sig"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
            except ValueError as e:
                bad.append("%s: %s" % (rel, e))
        elif rel.endswith(".riff"):
            if data[:4] != b"RIFF" or int.from_bytes(data[4:8], "little") != len(data) - 8:
                bad.append(rel + ": bad RIFF size")
    return {"pass": not bad, "files": len(files), "problems": bad[:10]}


def diamond_check(m):
    import convert   # noqa: E402  tools/track/convert.py: diamond_build builds them as the game does
    N, S = m["graph"]["nodes"], m["graph"]["segments"]
    if not any(v.get("isDiamond") for v in N.values()):
        return {"pass": True, "diamonds": 0}
    rows = convert.diamond_build(N, S, {sid: s.get("priority", 0) for sid, s in S.items()})
    fail = ["%s / %s: %s" % (r["pair"][0], r["pair"][1], r["why"]) for r in rows if not r["ok"]]
    built = [r for r in rows if r["ok"]]
    return {"pass": not fail, "diamonds": len(built), "failing": fail,
            "largestGap": round(max(g for r in built for g in r["gaps"] if g is not None), 4) if built else None,
            "shortestRest": round(min(max(0.0, lg["L"] - lg["zone"]) for r in built for lg in r["legs"]), 2) if built else None}


def run(ctx, files):
    return {"files": files_check(files), "graph": graph_check(ctx["m"]),
            "diamonds": diamond_check(ctx["m"]),
            "trackGeometry": track_geometry(ctx), "spans": span_check(ctx), "railGround": rail_ground(ctx),
            "terrainSteps": ctx["terrainSteps"],
            "yardGrade": yard_grade(ctx), "signs": sign_check(ctx)}
