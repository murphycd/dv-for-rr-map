"""Offline checks of a generated DV pack, each {"pass": bool, ...}.

graph       every segment's nodes exist; no node joins more than three segments; no node joins two legs without
            their stem (a reversal); one track island (a turntable's pit nodes joined) holds every industry and the
            interchange; posted limits are 5..100 mph in steps of 5
railGround  rail every 25 m along every segment outside flagged bridges and tunnels (and turntable pits, within
            15.6 m of a centre), against the written tiles as the game decodes them: within 1 m
yardGrade   each DV freight track: its grade end to end and its steepest 20 m; the steepest is reported, not judged
signs       the boards as written (Scripts/Signs.json) against DV's speed posts, each post's place on DV's track
            found here from signs.json and DV's own track (not signs.py's): every post beside selected track has
            its board, beside the same DV track; at the post's point on it within 0.05 m; on the post's side; signs.CAR_CLEAR
            (signs.TRESTLE_LAT on a bridge column) to 3 m from the centre; facing its readers square within
            0.5 deg, upright; at most signs.DROP_MAX below the rail. Outside tunnels its post, or the bare posts
            under it, reaches the ground (the terrain when gen.py hands its probes, else DV's ground and the bed),
            and its face is above it (the terrain's height known at each). A board signs.py moved (slid off a
            bridge, nudged out of a track's way) is measured where it stands, no further from DV's point than
            it moved. Repeaters: the same text, facing the same way, near the board. Nothing written (board,
            bare post, repeater) within signs.CAR_CLEAR m of a track whose cars reach its height.
            Turnouts: every DV switch's posts within 60 m are on its own leg or stem as in DV; at each switch's
            L/R post no leg's first segment is posted above the post's value for it, the stem at the points
            not above the approach, and not cut to the slower leg where DV's stem post is near (turnout_check)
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
SIGN_REACH = 2.0     # m: a board moved along its track stands within this plus the metres it moved of its DV post
SIGN_ALONG = 0.05    # m: a board's pivot from its DV post's point on the track, along it
SIGN_YAW = 0.5       # degrees: a board's turn off facing its readers square
SIGN_LAT_MAX = 3.0   # m: the furthest a board stands from its track's centre
TURNOUT_REACH = 60.0  # m from a DV switch's points: the posts that are the switch's own
LR_REACH = 10.0      # m: a switch's own L/R post stands this near its points (DV's at 3 m)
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


def _dv_truth(posts):
    """Each speed post's place on DV's own track, found here apart from signs.py: {post position (DV x, z to 2
    decimals) + yaw: (DV track id, m from its in end, +1 read in->out, +1 right of the reading direction)}; the
    nearest DV track sample (dvgraph's 0.25 m) among those the post reads along, within signs.REACH m."""
    import dvgraph, limits, signs   # noqa: E402  tools/track/dvgraph.py
    dv = dvgraph.DV()
    K, Sx, P, Tg = [], [], [], []
    for k in sorted(dv.tracks):
        s, p, t, _ = dv.track_points(k)
        K += [k] * len(s); Sx.append(s); P.append(p); Tg.append(t)
    K, Sx, P, Tg = np.array(K), np.concatenate(Sx), np.concatenate(P), np.concatenate(Tg)
    order = np.argsort(P[:, 0], kind="stable")
    xs = P[order, 0]
    out = {}
    for post in posts:
        if limits.plates(post) is None:
            continue
        x, _, z = post["pos"]
        lo, hi = np.searchsorted(xs, [x - signs.REACH, x + signs.REACH])
        c = order[lo:hi]
        c = c[np.abs(P[c, 2] - z) <= signs.REACH]
        if not len(c):
            continue
        d = np.hypot(P[c, 0] - x, P[c, 2] - z)
        f = (math.sin(math.radians(post["yaw"])), math.cos(math.radians(post["yaw"])))
        h = np.maximum(np.hypot(Tg[c, 0], Tg[c, 2]), 1e-9)
        dot = (f[0] * Tg[c, 0] + f[1] * Tg[c, 2]) / h
        ok = (np.abs(dot) >= 0.5) & (d <= signs.REACH)
        if not ok.any():
            continue
        i = int(np.where(ok)[0][int(np.argmin(d[ok]))])
        k = int(c[i])
        t = Tg[k] / h[i]
        rs = -1 if dot[i] > 0 else 1
        along = (x - P[k, 0]) * t[0] + (z - P[k, 2]) * t[2]
        lat = (x - P[k, 0]) * (rs * t[2]) - (z - P[k, 2]) * (rs * t[0])
        out[(round(x, 2), round(z, 2), post["yaw"])] = (dv.tracks[K[k]]["id"], float(Sx[k] + along), rs,
                                                         1 if lat >= 0 else -1)
    return out, dv


def _on_pack(S, segs, tid, d):
    """(segment, m from its a end, +1 if a->b runs with DV track tid) for the DV point d m along tid, through the
    segments' _dv pieces; None where the selection doesn't lay it."""
    best = None
    for sid in segs:
        s = S[sid]
        for t, d0, d1, off in s.get("_dv", ()):
            if t != tid:
                continue
            lo, hi = min(d0, d1), max(d0, d1)
            gap = max(lo - d, d - hi, 0.0)
            if best is None or gap < best[0]:
                u = min(max(d, lo), hi)
                best = (gap, sid, (off + abs(u - d0)) * s["_length"] / s["_dv_length"], 1 if d1 >= d0 else -1)
    return None if best is None or best[0] > 1.0 else best[1:]


def board_probes(boards):
    """[(key, game x, game z)] of each board not on a bare post or a repeater: where sign_check wants the terrain's
    height (gen.py hands terrain.build these with the rail probes and puts {key: height} in ctx["boardGround"])."""
    return [(k, b["px"], b["pz"]) for k, b in sorted(boards.items()) if "~" not in k]


def sign_check(ctx, files):
    """The boards as written (Scripts/Signs.json) against DV's posts (see the module's notes)."""
    import signs   # noqa: E402  tools/dvpack/signs.py: its constants
    S, N, segs = ctx["S"], ctx["N"], ctx["inc"]
    rows = ctx["boards"]
    data = json.loads(files["Scripts/Signs.json"].decode("utf-8"))["boards"]
    posts = ctx.get("posts")
    if posts is None:
        with open(common.SIGNS, encoding="utf-8") as fh:
            posts = ctx["posts"] = json.load(fh)
    truth, dv = _dv_truth(posts)
    by_track = collections.defaultdict(list)
    for sid in segs:
        for t, *_ in S[sid].get("_dv", ()):
            by_track[t].append(sid)
    OFF = common.OFFSET
    bad = collections.defaultdict(list)
    err = {"along": [], "lat": [], "yaw": [], "drop": []}
    near_bed = lambda sid: not (S[sid].get("flags", 0) & (common.FLAG_BRIDGE | common.FLAG_TUNNEL))
    ends = collections.defaultdict(list)
    for sid in segs:
        ends[S[sid]["a"]].append(sid); ends[S[sid]["b"]].append(sid)

    def bed_end(sid, x, L):
        """Within terrain.EXTEND m of an end where open track runs on: the bed reaches there."""
        import terrain   # noqa: E402
        for e, m in (("a", x), ("b", L - x)):
            if m <= terrain.EXTEND and any(near_bed(o) for o in ends[S[sid][e]] if o != sid):
                return True
        return False
    gnd = ctx.get("boardGround")
    dvg = None
    placed = {}
    for r in rows:
        key = r["key"]
        b = data.get(key)
        if b is None:
            bad["missingFromFile"].append(key)
            continue
        if r.get("repeat"):
            of = data.get(r["of"])
            if of is None or of["text"] != b["text"] or math.hypot(of["px"] - b["px"], of["pz"] - b["pz"]) > \
                    signs.REPEAT_MAX + signs.REPEAT_OUT + 5.0 or abs(((of["ry"] - b["ry"] + 180) % 360) - 180) > 90:
                bad["repeater"].append(key)
            continue
        pk = (round(r["dvPost"][0], 2), round(r["dvPost"][2], 2), r["dvYaw"])
        tr = truth.get(pk)
        if tr is None:
            bad["noDvTrack"].append(key)
            continue
        placed[pk] = key
        tid, d, rs, side = tr
        if r["track"] != tid:
            bad["otherTrack"].append(key)
            continue
        got = _on_pack(S, by_track[tid], tid, d)
        if got is None:
            bad["offPack"].append(key)
            continue
        sid, x, sg = got

        def at(sid, x):
            P = common.curve(N, S[sid])
            tab = common.geom.arc_table(P)
            t_ = common.geom.t_at(P, min(max(x, 0.0), float(tab[1][-1])), tab)
            v = common.geom.bez_d(P, t_)
            h = math.hypot(v[0], v[2])
            return common.geom.bez(P, t_), (v[0] / h, v[1] / h, v[2] / h), float(tab[1][-1])
        p, v, L = at(sid, x)
        rd = (rs * sg * v[0], rs * sg * v[2])          # the reading direction at DV's point
        # a board moved along its track (off a bridge: slid; out of another track's way: nudged) is measured
        # where it stands, read the same way, no further from DV's point than it was moved
        moved = r.get("slid") or r.get("nudged") or 0.0
        if moved:
            if r["segment"] not in S or moved > max(signs.SLIDE_MAX, signs.NUDGE_MAX):
                bad["movedTooFar"].append(key)
                continue
            p0 = p
            sid, x = r["segment"], r["x"]
            p, v, L = at(sid, x)
            sgn = 1 if v[0] * rd[0] + v[2] * rd[1] > 0 else -1
            rd = (sgn * v[0], sgn * v[2])
            if math.hypot(p[0] - p0[0], p[2] - p0[2]) > moved + SIGN_REACH:
                bad["movedTooFar"].append(key)
        q = (b["px"] - OFF[0] - p[0], b["pz"] - OFF[2] - p[2])
        along = q[0] * rd[0] + q[1] * rd[1]
        lat = q[0] * rd[1] - q[1] * rd[0]                   # + right of the reading direction
        want = math.degrees(math.atan2(-rd[0], -rd[1])) % 360.0
        yaw = abs(((b["ry"] - want + 180.0) % 360.0) - 180.0)
        drop = float(p[1]) - b["py"]
        err["along"].append(abs(along)); err["lat"].append(abs(lat)); err["yaw"].append(yaw); err["drop"].append(drop)
        if abs(along) > SIGN_ALONG:
            bad["along"].append(key)
        if (1 if lat >= 0 else -1) != side:
            bad["side"].append(key)
        lo = signs.TRESTLE_LAT if r.get("column") else signs.CAR_CLEAR
        if not lo - 0.005 <= abs(lat) <= SIGN_LAT_MAX:
            bad["offset"].append(key)
        if yaw > SIGN_YAW or abs(b["rx"]) > 1e-6 or abs(b["rz"]) > 1e-6:
            bad["facing"].append(key)
        if not -0.001 <= drop <= signs.DROP_MAX + 0.001:
            bad["height"].append(key)
        # standing: the post's foot (or its column's) in the ground and the face over it
        if r["bore"]:
            continue
        if gnd is not None:
            g = gnd.get(key)
            if g is None or not math.isfinite(g):
                bad["groundUnknown"].append(key)
                continue
        else:
            if dvg is None:
                import dvterrain   # noqa: E402
                dvg = dvterrain.Ground()
            g = float(dvg(np.array([b["px"] - OFF[0]]), np.array([b["pz"] - OFF[2]]))[0])
            if near_bed(sid) or bed_end(sid, x, L):
                g = max(g, float(p[1]) - (common.DEPTH_YARD if S[sid].get("flags", 0) & common.FLAG_YARD else common.DEPTH_LINE))
        foot = b["py"] - signs.POST_DOWN
        posts = sorted((data[k] for k in data if k.startswith(key + "~p")), key=lambda c: -c["py"])
        if posts:
            top = foot
            for c in posts:
                if (c["px"], c["pz"]) != (b["px"], b["pz"]) or abs(c["rz"] - 180.0) > 1e-6 or c["text"] or \
                        c["py"] + signs.POST_DOWN < top - 1e-3:
                    bad["column"].append(key)
                    break
                top = c["py"] - signs.POST_UP
            foot = top
            if posts[-1]["py"] - signs.FACE_LO > g + 1e-3:
                bad["columnFaceShows"].append(key)
        if foot > g + 0.05:
            bad["hangs"].append(key)
        if b["py"] + signs.FACE_LO < g:
            bad["buried"].append(key)
    # nothing written stands in a car's way: every board, bare post and repeater CAR_CLEAR or more from every
    # track's centre whose cars (signs.CAR_LOW under the rail to signs.CAR_HIGH over it) reach its height
    T = signs.Track(S, N, segs)
    near = []
    for key, b in sorted(data.items()):
        x_, z_ = b["px"] - OFF[0], b["pz"] - OFF[2]
        lo, hi = (b["py"] - signs.POST_UP, b["py"] + signs.POST_DOWN) if abs(b["rz"] - 180.0) < 1e-6 else \
            (b["py"] - signs.POST_DOWN, b["py"] + signs.POST_UP)
        c = T.near(x_, z_, signs.REACH)
        if not len(c):
            continue
        dd = np.hypot(T.X[c] - x_, T.Z[c] - z_)
        m = (T.Y[c] - signs.CAR_LOW < hi) & (T.Y[c] + signs.CAR_HIGH > lo)
        if m.any() and float(dd[m].min()) < signs.CAR_CLEAR - 0.005:
            near.append(float(dd[m].min()))
            bad["inCarEnvelope"].append("%s %.2f m from %s" % (key, float(dd[m].min()), T.segs[int(T.SI[c[m][int(np.argmin(dd[m]))]])]))
    # every DV post near selected track has a board
    for k, (tid, d, rs, side) in truth.items():
        if k not in placed and by_track.get(tid) and _on_pack(S, by_track[tid], tid, d) is not None:
            bad["noBoard"].append("P%d_%d" % (round(k[0]), round(k[1])))
    turn = turnout_check(ctx, dv, truth, placed, bad, data, T)
    fails = {k: sorted(v)[:20] for k, v in bad.items() if v}
    stat = lambda a, f: round(float(f(a)), 3) if a else None
    return {"pass": not fails, "boards": sum(1 for r in rows if not r.get("repeat")),
            "repeaters": sum(1 for r in rows if r.get("repeat")),
            "barePosts": sum(1 for k in data if "~p" in k), "columns": sum(1 for r in rows if r.get("column")),
            "failing": fails, "failCounts": {k: len(v) for k, v in bad.items() if v},
            "alongMax": stat(err["along"], max), "latMedian": stat(err["lat"], np.median),
            "latMax": stat(err["lat"], max), "yawMax": stat(err["yaw"], max), "dropMax": stat(err["drop"], max),
            "groundFrom": "terrain" if gnd is not None else "DV ground, the bed on open track",
            "slid": sorted(r["key"] for r in rows if r.get("slid")),
            "nudged": {r["key"]: r["nudged"] for r in rows if r.get("nudged")},
            "leftHanging": sorted(r["key"] for r in rows if r.get("why")),
            "leftSide": sum(1 for r in rows if r["side"] == "left" and not r.get("repeat")),
            "turnouts": turn}


def turnout_check(ctx, dv, truth, placed, bad, data, T):
    """Every DV switch with posts within TURNOUT_REACH m of its points: each of those posts has its board on the
    same DV track (the same leg, the same side of the points; sign_check checks where on it). And at every L/R post
    (DV stands it 3 m before the points):
      - each leg's first segment is posted no higher than the post gives that leg;
      - the stem's segment at the points is posted no higher than the approach: the board its trains read last
        before the L/R board, found walking back along the written track from where the board stands (an L/R
        board there, or none within signs.SLIDE_BACK_REACH m or before a switch: not known, counted);
      - where DV's stem post (read by trains off the legs) stands within limits.STEM_POST m of the points and the
        two legs' values differ, that segment is posted no lower than the lowest of the approach, the faster leg
        and the segment's curve cap (limits.py's stem-post rule: the slower leg's value isn't put on the stem).
    Counts where a leg is posted lower (its other direction, or the game's curve limit)."""
    import limits, signs   # noqa: E402
    S = ctx["S"]
    at_sample = collections.defaultdict(list)       # sample -> [(value or None, reading sign along its tangent)]
    for r in ctx["boards"]:
        b = data.get(r["key"])
        if b is None or r["segment"] not in T.idx:
            continue
        k = T.sample_at(r["segment"], r["x"])
        ry = math.radians(b["ry"])
        rd = (-math.sin(ry), -math.cos(ry))     # the board faces against its readers
        sk = 1 if rd[0] * T.TX[k] + rd[1] * T.TZ[k] > 0 else -1
        at_sample[k].append((int(b["text"]) if b["text"].isdigit() else None, sk, r["key"]))

    def approach(key):
        """The value of the last board read the same way before board key, or None."""
        r = rows[key]
        j = T.sample_at(r["segment"], r["x"])
        s = next(sk for _, sk, kk in at_sample[j] if kk == key)
        back = -s
        for k, m, w, _ in T.walk(j, back):
            if m > signs.SLIDE_BACK_REACH:
                return None
            sk = s if w == back else -s
            for v, os_, kk in at_sample.get(k, ()):
                if kk != key and os_ == sk:
                    return v
        return None

    def off_leg(node, sid):
        """The value of the last board a train coming off leg sid toward node read, walking out along the leg; or
        None (an L/R board, a switch or nothing within signs.SLIDE_BACK_REACH m first)."""
        i = T.idx[sid]
        w = 1 if S[sid]["a"] == node else -1
        j = int(T.start[i]) if w > 0 else int(T.start[i + 1]) - 1
        for k, m, wk, _ in T.walk(j, w):
            if m > signs.SLIDE_BACK_REACH:
                return None
            for v, os_, kk in at_sample.get(k, ()):
                if os_ == -wk:          # read toward node
                    return v
        return None
    at = collections.defaultdict(list)
    for sid in ctx["inc"]:
        at[S[sid]["a"]].append(sid); at[S[sid]["b"]].append(sid)
    rows = {r["key"]: r for r in ctx["boards"]}
    posts = {(round(p["pos"][0], 2), round(p["pos"][2], 2), p["yaw"]): p for p in ctx["posts"]}
    out = collections.Counter()
    lower = []
    for node, j in sorted(dv.switch_at.items(), key=lambda kv: kv[1]["id"]):
        o = dv.node_pos[node]
        mine = [k for k in truth if math.hypot(k[0] - o[0], k[1] - o[2]) <= TURNOUT_REACH]
        if not mine:
            continue
        nid = "N" + j["id"]
        if nid not in ctx["N"] or len(at.get(nid, ())) != 3:
            continue
        out["switches"] += 1
        for k in mine:
            out["posts"] += 1
            if k not in placed:
                bad["turnoutNoBoard"].append("%s P%d_%d" % (j["id"], round(k[0]), round(k[1])))
            elif rows[placed[k]]["track"] != truth[k][0]:
                bad["turnoutOtherTrack"].append("%s %s" % (j["id"], placed[k]))
        legs = {}
        for sid in at[nid]:
            first = S[sid]["_dv"][0][0] if S[sid]["a"] == nid else S[sid]["_dv"][-1][0]
            legs["T" if first == "J%s.T" % j["id"] else "D" if first == "J%s.D" % j["id"] else "stem"] = sid
        stem = dv.tracks[j["in"]["track"]]["id"]
        for k in mine:
            pl = limits.plates(posts[k])
            # this switch's own L/R post: on its stem, LR_REACH m or less from the points
            if pl[0] != "arrows" or set(legs) != {"T", "D", "stem"} or truth[k][0] != stem or \
                    math.hypot(k[0] - o[0], k[1] - o[2]) > LR_REACH:
                continue
            out["lrPosts"] += 1
            left_d = j["parent"].startswith("junc-left")
            for leg in ("T", "D"):
                v = signs_mph(pl[1][0] if (leg == "D") == left_d else pl[1][1])
                lim = S[legs[leg]].get("speedLimit") or 0
                if lim > v:
                    bad["legOverLR"].append("%s %s %d>%d" % (j["id"], leg, lim, v))
                elif lim < v:
                    lower.append("%s %s %d<%d" % (j["id"], leg, lim, v))
            seg = S[legs["stem"]]
            p = seg.get("speedLimit") or 0
            a = approach(placed[k]) if k in placed else None
            if a is None:
                out["approachUnknown"] += 1
                continue
            out["approachKnown"] += 1
            if p > a:
                bad["stemOverApproach"].append("%s %s %d>%d" % (j["id"], legs["stem"], p, a))
            # DV's stem post: on the stem's DV track, read the other way from the L/R post, near the points
            sp = [q for q in mine if truth[q][0] == stem and truth[q][2] != truth[k][2]
                  and math.hypot(q[0] - o[0], q[1] - o[2]) <= limits.STEM_POST]
            vt, vd = off_leg(nid, legs["T"]), off_leg(nid, legs["D"])
            if sp and None not in (vt, vd) and vt != vd:
                out["stemPostRule"] += 1
                want = 5 * math.floor(min(a, max(vt, vd), seg.get("_curve_mph") or 1e9) / 5.0 + 1e-9)
                if p < want:
                    bad["stemPostRule"].append("%s %s %d<%d" % (j["id"], legs["stem"], p, want))
    out["legsUnderLR"] = len(lower)
    return dict(out, legsUnderLRFirst=lower[:10])


def signs_mph(kmh):
    import signs   # noqa: E402
    return signs.mph(kmh)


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
            "yardGrade": yard_grade(ctx), "signs": sign_check(ctx, files)}
