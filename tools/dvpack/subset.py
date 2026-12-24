"""Which part of DV's merged graph a pack holds: some yards, the lines between them, and one interchange stub.

A selection is whole segments of the converted graph (out/graph-merged.json), so every cut falls on a node. For a yard list:
  1. Yard closure: each yard's own tracks (segment ids SY_<yard>_...), then every segment reachable from them that is
     not another yard's track and whose far node lies within NEAR m of one of the yard's track nodes (ladders,
     junction legs, engine spurs, turntable rims).
  2. Lines: for each pair of listed yards, the shortest route a train can run (a direction-aware search: through a
     node it leaves on the side opposite the one it came in by, so never leg to leg at a switch).
  3. Turntables whose pit nodes the selection touches, with every pit node.
  4. The interchange stub: from the selection's exit nearest the Harbor (HB) by route, the next segments along that
     route, whole, until they reach STUB m or meet a bridge or tunnel; the stand-in Harbor interchange sits on them.
  5. Clean cuts: a switch node left with its two legs but not its stem (a reversal no train can make) loses the
     leg not on a line, the smaller branch otherwise; only the track island holding the lines and the stub is kept.
With yards == "all" it is every segment, and the interchange is the Harbor's own.
"""
import collections, heapq, math, re

import numpy as np

STUB = 760.0     # m of interchange track beyond the slice's exit: a 600 m train and its locomotive, with room
NEAR = 150.0     # m: a segment joins a yard's closure while its far node is this near one of the yard's track nodes
HARBOR = "HB"


def yard_of(sid):
    m = re.match(r"SY_([A-Z]+)_", sid)
    return m.group(1) if m else None


class Graph:
    def __init__(self, data):
        self.data = data
        g = data["graph"]
        self.N, self.S, self.T = g["nodes"], g["segments"], g["turntables"]
        self.touch = collections.defaultdict(list)
        for sid in sorted(self.S):
            s = self.S[sid]
            self.touch[s["a"]].append(sid)
            self.touch[s["b"]].append(sid)
        self._side = {}

    def pos(self, n):
        return self.N[n]["position"]

    def other(self, sid, n):
        s = self.S[sid]
        return s["b"] if s["a"] == n else s["a"]

    def side(self, sid, n):
        """+1 or -1: which way along node n's heading segment sid leaves it, judged by its far node's position, as
        the game judges it when it works out a switch's legs."""
        k = (sid, n)
        if k not in self._side:
            pitch, yaw = (math.radians(v) for v in self.N[n]["rotation"][:2])
            f = (math.sin(yaw), math.cos(yaw))
            p, q = self.pos(n), self.pos(self.other(sid, n))
            self._side[k] = 1 if f[0] * (q[0] - p[0]) + f[1] * (q[2] - p[2]) >= 0 else -1
        return self._side[k]

    def yard_segments(self, y):
        return sorted(s for s in self.S if yard_of(s) == y)

    def yard_nodes(self, y):
        return {self.S[s][e] for s in self.yard_segments(y) for e in "ab"}

    def route(self, src, dst, allowed=None, first=None):
        """Shortest runnable route from any node of src to any of dst: (length, [segment ids]) or None.
        first: optional {node: [segments]} restricting the first step from those nodes."""
        dst = set(dst)
        pq, best, prev = [], {}, {}
        for n in sorted(src):
            for sid in (first.get(n, []) if first else self.touch[n]):
                if allowed is not None and sid not in allowed:
                    continue
                m = self.other(sid, n)
                st = (m, -self.side(sid, m))     # arrived at m; must leave on this side
                d = self.S[sid]["_length"]
                if d < best.get(st, 1e18):
                    best[st] = d
                    prev[st] = (None, sid)
                    heapq.heappush(pq, (d, st[0], st[1]))
        while pq:
            d, n, sd = heapq.heappop(pq)
            st = (n, sd)
            if d > best.get(st, 1e18):
                continue
            if n in dst:
                path = []
                while st is not None:
                    p, sid = prev[st]
                    path.append(sid)
                    st = p
                return d, path[::-1]
            for sid in self.touch[n]:
                if self.side(sid, n) != sd:
                    continue
                if allowed is not None and sid not in allowed:
                    continue
                m = self.other(sid, n)
                nst = (m, -self.side(sid, m))
                nd = d + self.S[sid]["_length"]
                if nd < best.get(nst, 1e18):
                    best[nst] = nd
                    prev[nst] = (st, sid)
                    heapq.heappush(pq, (nd, nst[0], nst[1]))
        return None


def closure(G, y, near=NEAR):
    own = set(G.yard_segments(y))
    pts = np.array([G.pos(G.S[s][e]) for s in own for e in "ab"])[:, [0, 2]]

    def close(n):
        p = G.pos(n)
        return float(np.min(np.hypot(pts[:, 0] - p[0], pts[:, 1] - p[2]))) <= near

    inc = set(own)
    front = sorted({G.S[s][e] for s in own for e in "ab"})
    seen = set(front)
    while front:
        n = front.pop()
        for sid in G.touch[n]:
            if sid in inc:
                continue
            oy = yard_of(sid)
            if oy and oy != y:
                continue
            m = G.other(sid, n)
            if close(m):
                inc.add(sid)
                if m not in seen:
                    seen.add(m)
                    front.append(m)
    return inc


def nodes_of(G, segs):
    return {G.S[s][e] for s in segs for e in "ab"}


def exits(G, inc):
    """Selection nodes where an unselected segment leaves in a direction a train from the selection can take:
    {node: [unselected segments]}."""
    out = {}
    for n in sorted(nodes_of(G, inc)):
        ins = [s for s in G.touch[n] if s in inc]
        outs = [s for s in G.touch[n] if s not in inc]
        ok = [s for s in outs if any(G.side(s, n) != G.side(i, n) for i in ins)]
        if ok:
            out[n] = ok
    return out


def islands(G, segs):
    """Track islands of a segment set, a turntable's pit nodes counting as joined (its bridge turns between them)."""
    segs = set(segs)
    adj = collections.defaultdict(set)
    for s in segs:
        a, b = G.S[s]["a"], G.S[s]["b"]
        adj[a].add(b)
        adj[b].add(a)
    for t in G.T.values():
        pit = [n for n in t["nodeIds"] if n in adj]
        for n in pit:
            adj[n].update(pit)
    seen, out = set(), []
    for n0 in sorted(adj):
        if n0 in seen:
            continue
        comp, stack = set(), [n0]
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            comp.add(x)
            stack.extend(adj[x] - seen)
        out.append(comp)
    return [(c, {s for s in segs if G.S[s]["a"] in c}) for c in out]


def join_islands(G, inc, line):
    """Each island of the selection apart from the lines' is joined to it by its shortest runnable route."""
    joins = []
    for _ in range(50):
        isl = islands(G, inc)
        ln = nodes_of(G, line)
        main = [c for c in isl if c[0] & ln]
        rest = [c for c in isl if not (c[0] & ln)]
        if not rest:
            break
        mnodes = set().union(*[c[0] for c in main])
        nodes, segs = rest[0]
        r = G.route(nodes, mnodes)
        r2 = G.route(mnodes, nodes)
        best = min([x for x in (r, r2) if x], key=lambda x: x[0], default=None)
        if best is None:
            joins.append({"island": sorted(segs)[:3], "segments": [], "metres": None})
            inc -= segs
            continue
        joins.append({"island": sorted(segs)[:3], "segments": best[1], "metres": round(best[0], 1)})
        inc |= set(best[1])
        line = line | set(best[1])
    return joins


def select(data, yards, stub=STUB, near=NEAR):
    G = Graph(data)
    rep = {"yards": list(yards), "near": near, "stubTarget": stub}
    if yards == "all":
        inc = set(G.S)
        rep["mode"] = "all"
        line, stub_segs = set(), []
        hb = sorted(k for k, v in data["industries"].items() if v["yard"] == HARBOR)
        stub_info = {"mode": "harbor", "industries": hb}
    else:
        inc = set()
        for y in yards:
            c = closure(G, y, near)
            rep.setdefault("closure", {})[y] = len(c)
            inc |= c
        line = set()
        rep["lines"] = []
        for i, a in enumerate(yards):
            for b in yards[i + 1:]:
                r = G.route(G.yard_nodes(a), G.yard_nodes(b))
                if r is None:
                    raise SystemExit("no runnable route from %s to %s" % (a, b))
                line |= set(r[1])
                rep["lines"].append({"from": a, "to": b, "metres": round(r[0], 1), "segments": len(r[1])})
        inc |= line
        # the interchange stub: from the exit nearest the Harbor by route
        ex = exits(G, inc)
        hb = G.yard_nodes(HARBOR)
        best = None
        for n, outs in sorted(ex.items()):
            r = G.route({n}, hb, first={n: outs})
            if r and (best is None or r[0] < best[0]):
                best = (r[0], n, r[1])
        if best is None:
            raise SystemExit("no exit of the selection leads to the Harbor")
        stub_segs, run = [], 0.0
        for sid in best[2]:
            if yard_of(sid) or sid in inc or G.S[sid].get("flags", 0) & 10:   # no yard, loop, bridge or tunnel
                break
            stub_segs.append(sid)
            run += G.S[sid]["_length"]
            if run >= stub:
                break
        inc |= set(stub_segs)
        stub_info = {"mode": "stub", "exit": best[1], "segments": stub_segs, "metres": round(run, 1),
                     "harborRouteMetres": round(best[0], 1)}
        rep["mode"] = "yards"
    if yards != "all":
        joins = join_islands(G, inc, line)
        rep["joins"] = joins
        for j in joins:
            line |= set(j["segments"])
            inc |= set(j["segments"])
    protected = line | set(stub_segs)
    # clean cuts: no node left joining two legs without their stem
    dropped = []
    changed = True
    while changed:
        changed = False
        for n in sorted(nodes_of(G, inc)):
            ins = [s for s in G.touch[n] if s in inc]
            if len(ins) == 2 and G.side(ins[0], n) == G.side(ins[1], n):
                keep = [s for s in ins if s in protected]
                if len(keep) == 1:
                    drop = [s for s in ins if s not in protected][0]
                else:
                    # the smaller branch beyond the node
                    sizes = []
                    for s in ins:
                        seen, stack = {n}, [G.other(s, n)]
                        cnt = 0
                        while stack:
                            x = stack.pop()
                            if x in seen:
                                continue
                            seen.add(x)
                            for t in G.touch[x]:
                                if t in inc and t not in ins:
                                    cnt += 1
                                    stack.append(G.other(t, x))
                        sizes.append((cnt, s))
                    drop = sorted(sizes)[0][1]
                inc.discard(drop)
                dropped.append({"node": n, "segment": drop})
                changed = True
    # keep the island holding the lines (or, for "all", the largest)
    isl = islands(G, inc)
    if protected:
        pn = nodes_of(G, protected)
        main = set().union(*[c[1] for c in isl if c[0] & pn])
    else:
        main = max((c[1] for c in isl), key=len)
    off = sorted(inc - main)
    inc = main
    nodes = nodes_of(G, inc)
    tts = sorted(k for k, t in G.T.items() if set(t["nodeIds"]) & nodes)
    rep.update({"segments": len(inc), "nodes": len(nodes), "km": round(sum(G.S[s]["_length"] for s in inc) / 1000, 3),
                "droppedLegs": dropped, "offIsland": off, "turntables": tts, "interchange": stub_info})
    rep["cuts"] = [{"node": n, "kept": sum(1 for s in G.touch[n] if s in inc), "of": len(G.touch[n])}
                   for n in sorted(nodes) if any(s not in inc for s in G.touch[n])]
    return G, sorted(inc), tts, stub_info, rep
