"""DV's speed limits along its track, from its speed-limit sign posts (signs.json in the work folder).

Read from the data:
- Every post stands 2.0 m from a track centre (5th-95th percentile 2.00-2.06 m).
- A post's forward vector points against the trains that read it: nearly every post stands on the right of
  the reading direction, and of 124 plates marked UpcomingSpeedDown, 123 are followed in that reading direction by a
  lower limit on the next post (the other reading gives 57 lower, 34 higher). So a SpeedLimit plate is the limit
  from its post on, and Upcoming* marks only warn of the next post's change.
- A plate reads tens of km/h ("6" is 60 km/h). A post with SpeedLimit, ArrowLeft, SpeedLimit, ArrowRight gives the
  limits on the left and right routes of the switch ahead; up to that switch the lower of the two applies here.
A limit holds in its reading direction until the next post read that way, carried across nodes; where routes merge
the lower comes through. Railroader has one limit for both directions, so a point's DV limit is the lower of its two
directions' (None where no post governs either).
"""
import collections, math

import numpy as np

READ_REVERSED = True   # a post is read by trains travelling against its forward vector


def plates(sign):
    """(kind, value) for a post: ('limit', kmh), ('arrows', (left kmh, right kmh)) or None."""
    sp = [(p[0], p[1]) for p in sign["plates"]]
    lim = [int(v) * 10 for k, v in sp if k.startswith("SpeedLimit") and v.strip().isdigit()]
    if not lim:
        return None
    kinds = [k for k, _ in sp]
    if "ArrowLeft" in kinds and "ArrowRight" in kinds and len(lim) >= 2:
        order = [k for k in kinds if k in ("ArrowLeft", "ArrowRight")]
        left, right = (lim[0], lim[1]) if order[0] == "ArrowLeft" else (lim[1], lim[0])
        return ("arrows", (left, right))
    return ("limit", lim[0])


def place_signs(signs, chains, cell=20.0):
    """Each sign onto its nearest chain sample: {chain index: [(s, dir, plate)]}, dir +1 read with increasing s."""
    grid = collections.defaultdict(list)
    for ci, c in enumerate(chains):
        for i in range(0, len(c.s), 4):
            grid[(int(c.p[i, 0] // cell), int(c.p[i, 2] // cell))].append((ci, i))
    out = collections.defaultdict(list)
    stats = collections.Counter()
    for sg in signs:
        pl = plates(sg)
        if pl is None:
            continue
        x, _, z = sg["pos"]
        best = None
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for ci, i in grid.get((int(x // cell) + dx, int(z // cell) + dz), ()):
                    p = chains[ci].p[i]
                    d = math.hypot(p[0] - x, p[2] - z)
                    if best is None or d < best[0]:
                        best = (d, ci, i)
        if best is None or best[0] > 4.0:
            stats["unplaced"] += 1
            continue
        d, ci, i = best
        c = chains[ci]
        # refine to the closest sample nearby
        lo, hi = max(0, i - 8), min(len(c.s), i + 9)
        j = lo + int(np.argmin(np.hypot(c.p[lo:hi, 0] - x, c.p[lo:hi, 2] - z)))
        yaw = math.radians(sg["yaw"])
        f = np.array([math.sin(yaw), 0.0, math.cos(yaw)])
        dot = float(f @ c.t[j])
        if abs(dot) < 0.5:
            stats["crosswise"] += 1
            continue
        direction = (1 if dot > 0 else -1) * (-1 if READ_REVERSED else 1)
        out[ci].append((float(c.s[j]), direction, pl))
        stats["placed"] += 1
    for v in out.values():
        v.sort(key=lambda z: z[0])
    return out, dict(stats)


def profile(dv, chains, chain_defs, signs):
    """For each chain, the DV limit (km/h, or -1 where none governs) at every sample, the lower of both directions."""
    placed, stats = place_signs(signs, chains)
    n = len(chains)
    # chain ends: which chain-ends meet at each DV node, with the switch roles
    at_node = collections.defaultdict(list)   # node -> [(chain, end 0|1)]
    for ci, ch in enumerate(chain_defs):
        at_node[ch["nodes"][0]].append((ci, 0))
        at_node[ch["nodes"][1]].append((ci, 1))

    def end_track(ci, end):
        p = chain_defs[ci]["pieces"]
        return p[0][0] if end == 0 else p[-1][0]
    role = {}   # (chain, end) -> 'stem' | 'T' | 'D' at a switch
    side = {}   # (chain, end) -> 'left' | 'right' for a leg
    for node, j in dv.switch_at.items():
        stem = j["in"]["track"]
        legs = {o["track"]: dv.all_tracks[o["track"]]["name"] for o in j["out"]}
        for ci, end in at_node[node]:
            k = end_track(ci, end)
            role[(ci, end)] = "stem" if k == stem else ("T" if legs.get(k) == "[track through]" else "D")
        # which leg goes left, seen from the stem
        legs_ce = [(ci, end) for ci, end in at_node[node] if role[(ci, end)] != "stem"]
        if len(legs_ce) == 2:
            o = np.array(dv.node_pos[node])
            tr = [dv.tracks[end_track(ci, end)] for ci, end in legs_ce]
            far = [np.array(t["spans"][-1][3]) for t in tr]
            f = np.array(tr[0]["spans"][0][1]) - o
            cr = [(q - o)[0] * f[2] - (q - o)[2] * f[0] for q in far]   # + right of f
            if cr[0] > cr[1]:
                side[legs_ce[0]], side[legs_ce[1]] = "right", "left"
            else:
                side[legs_ce[0]], side[legs_ce[1]] = "left", "right"

    INF = 10 ** 6
    # entering chain ci in direction d (d=+1 enters at end 0): value_in; leaving: value_out and pending arrows
    vin = {(ci, d): INF for ci in range(n) for d in (1, -1)}

    def leave(ci, d):
        """(value carried out, arrows pending or None) for a chain run in direction d."""
        v, arrows = vin[(ci, d)], None
        L = placed.get(ci, [])
        seq = L if d == 1 else L[::-1]
        for s, sd, (kind, val) in seq:
            if sd != d:
                continue
            if kind == "limit":
                v, arrows = val, None
            else:
                arrows = val
                v = min(v, min(val))
        return v, arrows
    for _ in range(200):
        changed = False
        out = {k: leave(*k) for k in vin}
        for ci in range(n):
            for d in (1, -1):
                end = 0 if d == 1 else 1
                node = chain_defs[ci]["nodes"][end]
                best = INF
                me = role.get((ci, end))
                for cj, ej in at_node[node]:
                    if (cj, ej) == (ci, end):
                        continue
                    dj = 1 if ej == 1 else -1   # chain cj run toward its end ej
                    them = role.get((cj, ej))
                    if me is not None and them is not None:
                        if (me == "stem") == (them == "stem"):
                            continue   # leg to leg, or stem to stem: no route through the switch
                    v, arrows = out[(cj, dj)]
                    if arrows is not None and me in ("T", "D"):
                        v = arrows[0] if side.get((ci, end)) == "left" else arrows[1]
                    best = min(best, v)
                if best < vin[(ci, d)]:
                    vin[(ci, d)] = best; changed = True
        if not changed:
            break
    prof = []
    for ci, c in enumerate(chains):
        both = []
        for d in (1, -1):
            arr = np.full(len(c.s), float(vin[(ci, d)]))
            L = [z for z in placed.get(ci, []) if z[1] == d]
            if d == 1:
                cur = vin[(ci, d)]
                for s, sd, (kind, val) in L:
                    i = int(np.searchsorted(c.s, s))
                    cur = val if kind == "limit" else min(cur, min(val))
                    arr[i:] = cur
            else:
                cur = vin[(ci, d)]
                for s, sd, (kind, val) in L[::-1]:
                    i = int(np.searchsorted(c.s, s, side="right"))
                    cur = val if kind == "limit" else min(cur, min(val))
                    arr[:i] = cur
            both.append(arr)
        m = np.minimum(both[0], both[1])
        m[m >= INF] = -1
        prof.append(m)
    return prof, stats


def kmh_to_mph5(kmh):
    """DV's km/h in mph, rounded to 5."""
    return int(5 * round(kmh / 1.609344 / 5))
