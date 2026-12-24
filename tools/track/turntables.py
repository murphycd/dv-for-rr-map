"""DV's eleven turntables, measured and judged against Railroader's 15 m model.

Railroader 0.6.3: a turntable holds `subdivisions` nodes, node i at radius from its centre at yaw rotation + i * 360 /
subdivisions; subdivisions is even, 6 to floor(2 pi r / 1.6), 58 at 15 m; the only model is built for 15 m and any
other radius logs that the bridge will not line up with the pit rim.

DV: the pit's rim is where the "Turntable Track" bridge ends and where every track at the turntable begins.
The test: each within 1 m of 15 m, or its stubs re-laid to a 15 m pit and still fit.
Re-laying here: every rim track keeps its far part; its rim end moves out (or in) along its own line to 15 m from the
centre and round to the nearest stop the chosen subdivisions give, the rotation chosen to put the stops nearest DV's
stalls. It still fits where the re-laid end stays on the track's own line within FIT_LATERAL, the track is longer
than the radius change, and no two tracks share a stop.
"""
import math

import numpy as np

RR_RADIUS = 15.0
MIN_SPACING = 1.6   # m of rim per stop, the game's floor for subdivisions
FIT_LATERAL = 1.0   # m: how far a re-laid rim end may leave DV's line and still count as fitting


def max_subdivisions(r=RR_RADIUS):
    n = int(math.floor(2 * math.pi * r / MIN_SPACING))
    return n - (n % 2)


def best_stops(angles, r=RR_RADIUS):
    """The even subdivisions and rotation (degrees) that put stops nearest the given rim angles:
    (subdivisions, rotation, per-track (stop index, angular error deg))."""
    best = None
    for n in range(6, max_subdivisions(r) + 1, 2):
        step = 360.0 / n
        for a0 in angles:
            rot = a0 % step
            # refine: centre the errors
            idx = [round(((a - rot) % 360.0) / step) % n for a in angles]
            err = [((a - rot - i * step + 180.0) % 360.0) - 180.0 for a, i in zip(angles, idx)]
            rot2 = rot + (max(err) + min(err)) / 2.0
            idx = [round(((a - rot2) % 360.0) / step) % n for a in angles]
            err = [((a - rot2 - i * step + 180.0) % 360.0) - 180.0 for a, i in zip(angles, idx)]
            if len(set(idx)) < len(idx):
                continue
            worst = max(abs(e) for e in err)
            key = (round(worst, 6), -n)   # smallest worst error, then the most stops
            if best is None or key < best[0]:
                best = (key, n, rot2 % 360.0, list(zip(idx, err)))
    return best[1], best[2], best[3]


def measure(dv):
    """Each turntable: centre, DV radius (bridge half length, and its rim ends'), rim tracks with their angles."""
    out = []
    for tt in dv.turntables:
        c = np.array(tt["centre"], float)
        b = dv.all_tracks[tt["bridge_track"]]
        bp = [np.array(b["spans"][0][0]), np.array(b["spans"][-1][3])]
        blen = sum(math.dist(*(np.array(s)[[0, 3]])) for s in b["spans"])
        r_bridge = float(np.mean([math.hypot(*(p - c)[[0, 2]]) for p in bp]))
        rims = []
        for n, ends in enumerate(dv.node_ends):
            if len(ends) != 1:
                continue
            p = np.array(dv.node_pos[n])
            r = math.hypot(*(p - c)[[0, 2]])
            if abs(r - r_bridge) < 0.5 and abs(p[1] - bp[0][1]) < 1.0:
                k, end = ends[0]
                t = dv.tracks[k]
                P = np.array(t["spans"][0] if end == 0 else t["spans"][-1])
                away = (P[1] - P[0]) if end == 0 else (P[2] - P[3])
                radial = (p - c) / max(r, 1e-9)
                ang = math.degrees(math.atan2(p[0] - c[0], p[2] - c[2])) % 360.0
                cosang = float(np.dot([away[0], away[2]], [radial[0], radial[2]]) / (math.hypot(away[0], away[2]) or 1))
                rims.append(dict(node=n, track=k, track_id=t["id"], end=end, r=r, angle=ang, radial_cos=cosang,
                                 length=t["length"], y=float(p[1])))
        out.append(dict(key=tt["key"], centre=c.tolist(), r_bridge=r_bridge, bridge_length=blen, rims=sorted(rims, key=lambda z: z["angle"])))
    return out


def judge(meas):
    rows = []
    for m in meas:
        within = abs(m["r_bridge"] - RR_RADIUS) <= 1.0
        rims = m["rims"]
        dr = RR_RADIUS - m["r_bridge"]
        if rims:
            n, rot, stops = best_stops([z["angle"] for z in rims])
        else:
            n, rot, stops = max_subdivisions(), 0.0, []
        relaid = []
        for z, (idx, err) in zip(rims, stops):
            lateral = RR_RADIUS * math.sin(math.radians(abs(err)))   # the re-laid end off DV's line, sideways
            ok = lateral <= FIT_LATERAL and z["length"] > abs(dr) + 5.0 and z["radial_cos"] > 0.999
            relaid.append(dict(track_id=z["track_id"], stop=idx, angle_error=err, lateral=lateral, cut=dr, fits=ok))
        fits = all(r["fits"] for r in relaid)
        rows.append(dict(key=m["key"], centre=m["centre"], dv_radius=round(m["r_bridge"], 3), within_1m=within,
                         subdivisions=n, rotation=rot, rim_tracks=len(rims), relaid=relaid,
                         worst_angle_error=max([abs(r["angle_error"]) for r in relaid], default=0.0),
                         worst_lateral=max([r["lateral"] for r in relaid], default=0.0),
                         verdict="PASS" if within or fits else "FAIL",
                         how="within 1 m" if within else ("re-laid to 15 m, fits" if fits else "re-laid, does not fit")))
    return rows
