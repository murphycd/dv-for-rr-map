"""Derail Valley's track graph from export/ in the work folder: tracks, their stable ids, nodes, chains and dense samples.

A DV track is a chain of cubic Bezier spans from its "in" end to its "out" end; its ends meet other tracks' ends
(explicitly, by RailTrack.inBranch/outBranch or Junction.inBranch/outBranches, which the exporter keeps) at points that
coincide to 1 mm. The turntable bridges ("Turntable Track") turn, so they are left out of the fixed graph.

Stable ids, from DV's names only:
  junction tracks   J<junction id>.T / .D   ("[track through]" / "[track diverging]" of Junction S-0523-CP)
  other tracks      their name, slugged; a name used more than once gets ~<junction ids at its ends>, and where
                    that still repeats, @<x>_<z> of its first point in whole metres.
"""
import collections, json, math, os, re

import numpy as np

import geom

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = os.environ.get("DVRR_WORK") or os.path.join(ROOT, "output", "by-hand")   # build.py sets it; run on its own: output/by-hand
EXPORT = os.path.join(WORK, "export")
STEP = 0.25   # m, dense sample spacing along a chain


def slug(name):
    s = name.replace("[#]", "H").replace("[Y]", "Y")
    s = re.sub(r"[^A-Za-z0-9-]+", "_", s).strip("_")
    return s or "track"


class DV:
    def __init__(self, export=EXPORT):
        self.export = export

        def ld(n):
            with open(os.path.join(export, n), encoding="utf-8") as fh:
                return json.load(fh)
        tracks = ld("tracks.json")
        self.junctions = {j["key"]: j for j in ld("junctions.json")}
        tt = ld("turntables.json")
        self.turntables, self.stubs = tt["turntables"], tt["stubs"]
        self.bridges = {t["bridge_track"] for t in self.turntables}
        self.all_tracks = {t["key"]: t for t in tracks}
        self.tracks = {k: t for k, t in self.all_tracks.items() if k not in self.bridges}
        self.yards = ld("yards.json")
        self.buffers = ld("buffers.json")
        self.tunnel_objs = ld("tunnels.json")
        for t in self.tracks.values():
            t["P"] = [np.array(s, float) for s in t["spans"]]
            t["span_len"] = [geom.length(P) for P in t["P"]]
            t["length"] = sum(t["span_len"])
        self._ids()
        self._nodes()

    # ---- ids
    def _ids(self):
        jt = {}
        for j in self.junctions.values():
            for o in j["out"]:
                nm = self.all_tracks[o["track"]]["name"]
                jt[o["track"]] = "J%s.%s" % (j["id"], "T" if nm == "[track through]" else "D")
        names = collections.Counter(t["name"] for k, t in self.tracks.items() if k not in jt)
        jid = lambda c: self.junctions[c["junction"]]["id"] if c and "junction" in c else None
        first = {}
        for k, t in self.tracks.items():
            if k in jt:
                t["id"] = jt[k]; continue
            base = slug(t["name"])
            if names[t["name"]] == 1:
                t["id"] = base; continue
            near = sorted(x for x in (jid(t["in"]), jid(t["out"])) if x)
            first[k] = base + ("~" + "~".join(near) if near else "")
        dup = collections.Counter(first.values())
        for k, v in first.items():
            if dup[v] > 1:
                p = self.tracks[k]["spans"][0][0]
                v = "%s@%d_%d" % (v, round(p[0]), round(p[2]))
            self.tracks[k]["id"] = v
        ids = collections.Counter(t["id"] for t in self.tracks.values())
        assert max(ids.values()) == 1, [i for i, n in ids.items() if n > 1][:5]
        self.by_id = {t["id"]: t for t in self.tracks.values()}

    # ---- nodes: track ends that meet
    def _nodes(self):
        grid = {}
        self.node_pos = []
        self.node_ends = []   # [(track key, 0 in-end / 1 out-end)]

        def find(p):
            k = tuple(int(math.floor(c / 0.5)) for c in p)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for i in grid.get((k[0] + dx, k[1] + dy, k[2] + dz), ()):
                            if math.dist(self.node_pos[i], p) < 0.01:
                                return i
            self.node_pos.append(tuple(p)); self.node_ends.append([]); grid.setdefault(k, []).append(len(self.node_pos) - 1)
            return len(self.node_pos) - 1
        for k in sorted(self.tracks):
            t = self.tracks[k]
            t["nodes"] = (find(t["spans"][0][0]), find(t["spans"][-1][3]))
            self.node_ends[t["nodes"][0]].append((k, 0))
            self.node_ends[t["nodes"][1]].append((k, 1))
        # junction nodes, checked against DV's own links
        self.switch_at = {}
        for j in self.junctions.values():
            n = self.tracks[j["out"][0]["track"]]["nodes"][0]
            assert all(self.tracks[o["track"]]["nodes"][0] == n for o in j["out"]), j["id"]
            stem = self.tracks[j["in"]["track"]]
            assert stem["nodes"][0 if j["in"]["first"] else 1] == n, j["id"]
            self.switch_at[n] = j
        deg = collections.Counter(len(e) for e in self.node_ends)
        self.degree_counts = dict(deg)
        bad = [i for i, e in enumerate(self.node_ends) if len(e) == 3 and i not in self.switch_at or len(e) > 3]
        assert not bad, bad[:5]

    # ---- chains: runs of tracks between nodes that aren't plain joins
    def chains(self):
        """Each chain: dict(nodes=(n0, n1), pieces=[(track key, forward bool)]), from a non-degree-2 node to the next."""
        used = set(); out = []
        stop = lambda n: len(self.node_ends[n]) != 2

        def walk(n, k, fwd):
            pieces = []; start = n
            while True:
                used.add(k); pieces.append((k, fwd))
                t = self.tracks[k]
                n = t["nodes"][1] if fwd else t["nodes"][0]
                if stop(n) or n == start:
                    break
                nxt = [e for e in self.node_ends[n] if e[0] != k]
                if not nxt or nxt[0][0] in used:
                    break
                k, fwd = nxt[0][0], nxt[0][1] == 0
            return dict(nodes=(start, n), pieces=pieces)
        for n in range(len(self.node_pos)):
            if stop(n):
                for k, end in sorted(self.node_ends[n]):
                    if k not in used:
                        out.append(walk(n, k, end == 0))
        for k in sorted(self.tracks):
            if k not in used:
                t = self.tracks[k]
                out.append(walk(t["nodes"][0], k, True))
        return out

    def track_points(self, k):
        """Dense samples of track k from its in end: s, positions, unit tangents (toward the out end), span index."""
        t = self.tracks[k]
        S, Pp, Tt, I = [], [], [], []
        off = 0.0
        for i, P in enumerate(t["P"]):
            L = t["span_len"][i]
            n = max(4, int(math.ceil(L / STEP)))
            tab = geom.arc_table(P, max(64, n * 4))
            ds = np.linspace(0, L, n + 1)
            ts = geom.t_at(P, ds, tab)
            tg = geom.unit(geom.bez_d(P, ts))
            if i:   # at a Bezier point between spans keep one sample, its tangent the mean of the two spans'
                Tt[-1][-1] = geom.unit(Tt[-1][-1] + tg[0])
                ds, ts, tg = ds[1:], ts[1:], tg[1:]
            S.append(off + ds); Pp.append(geom.bez(P, ts)); Tt.append(tg); I.append(np.full(len(ds), i))
            off += L
        return np.concatenate(S), np.concatenate(Pp), np.concatenate(Tt), np.concatenate(I)


class Chain:
    """A chain's dense samples: s (m from its first node), p (positions), t (unit tangents along the chain), and for
    each sample the track key, the distance along that track from its in end, and its span index."""

    def __init__(self, dv, ch):
        self.nodes, self.pieces = ch["nodes"], ch["pieces"]
        S, Pp, Tt, K, D, I, B = [], [], [], [], [], [], []
        off = 0.0
        self.bounds = []   # (s0, s1, track key, forward)
        for j, (k, fwd) in enumerate(self.pieces):
            s, p, tg, si = dv.track_points(k)
            L = dv.tracks[k]["length"]
            d = s.copy()
            if not fwd:
                s, p, tg, si, d = (L - s)[::-1], p[::-1], -tg[::-1], si[::-1], d[::-1]
            if j:
                # at the join keep one sample, its tangent the mean of the two tracks'
                Tt[-1][-1] = geom.unit(Tt[-1][-1] + tg[0])
                s, p, tg, si, d = s[1:], p[1:], tg[1:], si[1:], d[1:]
                kk = np.full(len(s), k)
            else:
                kk = np.full(len(s), k)
            self.bounds.append((off, off + L, k, fwd))
            S.append(off + s); Pp.append(p); Tt.append(tg); K.append(kk); D.append(d); I.append(si)
            off += L
        self.s = np.concatenate(S); self.p = np.concatenate(Pp); self.t = np.concatenate(Tt)
        self.key = np.concatenate(K); self.d = np.concatenate(D); self.span = np.concatenate(I)
        self.length = off

    def at(self, s):
        """Position and unit tangent at s, interpolated."""
        s = np.clip(s, 0, self.length)
        p = np.stack([np.interp(s, self.s, self.p[:, i]) for i in range(3)], -1)
        t = geom.unit(np.stack([np.interp(s, self.s, self.t[:, i]) for i in range(3)], -1))
        return p, t

    def index(self, s):
        return int(min(len(self.s) - 1, max(0, np.searchsorted(self.s, s - 1e-9))))
