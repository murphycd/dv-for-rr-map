"""Derail Valley's track layout as plain JSON, read from the player's DV install.

    python -I tools/extract/tracks.py

Reads DerailValley_Data/level520 (the [railway] scene: RailTrack, BezierCurve, BezierPoint, Junction, turntables,
buffer stops, tunnel portals) read-only (dvassets.load), and copies stations.json's yards (tools/extract/stations.py, run
first) in beside it. DV_DATA overrides the DerailValley_Data folder; DVRR_WORK sets the work folder.

Writes <work>/export/tracks.json, junctions.json, turntables.json, buffers.json, tunnels.json, yards.json.
Each span is DV's own cubic Bezier, world metres (x east, y up, z north): P0, P0.globalHandle2, P1.globalHandle1, P1;
a span whose handle sits on its point is DV's quadratic or linear case, written here as the
cubic that traces the same curve.
"""
import json, math, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dvassets import Assets, data_dir, qrot, run, work_dir  # noqa: E402

WORK = work_dir()
OUT = os.path.join(WORK, "export")


def load(f):
    a = Assets(f, data_dir())
    return a.sf, a.by


class Scene:
    def __init__(s, sf):
        s.sf = sf; s._tr = {}; s._go = {}

    def go(s, g):
        if g not in s._go:
            s._go[g] = s.sf.objects[g].read()
        return s._go[g]

    def tr(s, g):
        if g not in s._tr:
            out = None
            for c in s.go(g).m_Component:
                p = c.component if hasattr(c, 'component') else c[1]
                o = s.sf.objects[p.m_PathID]
                if o.type.name in ('Transform', 'RectTransform'):
                    out = o.read(); break
            s._tr[g] = out
        return s._tr[g]

    def point(s, g, p=(0.0, 0.0, 0.0)):
        """Transform.TransformPoint of local point p of GameObject g."""
        t = s.tr(g)
        while t:
            lp, lr, ls = t.m_LocalPosition, t.m_LocalRotation, t.m_LocalScale
            v = qrot((lr.x, lr.y, lr.z, lr.w), (p[0] * ls.x, p[1] * ls.y, p[2] * ls.z))
            p = (v[0] + lp.x, v[1] + lp.y, v[2] + lp.z)
            f = t.m_Father
            t = s.sf.objects[f.m_PathID].read() if f.m_PathID else None
        return p

    def forward(s, g):
        t = s.tr(g); f = (0.0, 0.0, 1.0)
        while t:
            lr = t.m_LocalRotation; f = qrot((lr.x, lr.y, lr.z, lr.w), f)
            fa = t.m_Father
            t = s.sf.objects[fa.m_PathID].read() if fa.m_PathID else None
        return f

    def path(s, g):
        t = s.tr(g); names = []
        while t:
            names.append(s.go(t.m_GameObject.m_PathID).m_Name)
            f = t.m_Father; t = s.sf.objects[f.m_PathID].read() if f.m_PathID else None
        return '/'.join(names[::-1])

    def parent(s, g):
        f = s.tr(g).m_Father
        return s.sf.objects[f.m_PathID].read().m_GameObject.m_PathID if f.m_PathID else None


def r3(v, n=4):
    return [round(float(c), n) for c in v]


def cubic(p0, h0, h1, p1):
    """DV's curve point at t from (p1, p1Handle2, p2, p2Handle1), as a cubic: quadratic and linear cases converted."""
    if h0 != p0 and h1 != p1:
        return [p0, h0, h1, p1]
    if h0 != p0 or h1 != p1:
        q = h0 if h0 != p0 else h1
        return [p0, tuple(p0[i] + 2 / 3 * (q[i] - p0[i]) for i in range(3)),
                tuple(p1[i] + 2 / 3 * (q[i] - p1[i]) for i in range(3)), p1]
    return [p0, tuple(p0[i] + (p1[i] - p0[i]) / 3 for i in range(3)), tuple(p0[i] + 2 * (p1[i] - p0[i]) / 3 for i in range(3)), p1]


def main():
    os.makedirs(OUT, exist_ok=True)
    sf, by = load('level520')
    sc = Scene(sf)
    # BezierPoint's serialized fields in order: _curve, handleStyle, _handle1, _handle2
    pts = {}
    for pid, g, r in by['BezierPoint']:
        r.pp(); style = r.i(); h1 = r.v3(); h2 = r.v3()
        pts[pid] = dict(pos=sc.point(g), h1=sc.point(g, h1), h2=sc.point(g, h2), style=style)
    curves = {}
    for pid, g, r in by['BezierCurve']:
        _ = r.i(); r.f(); [r.f() for _ in range(4)]; close = r.bool(); r.bool(); r.i()
        curves[g] = [p[1] for p in r.arr(r.pp)]
        assert not close
    rt_by_pid = {pid: g for pid, g, r in by['RailTrack']}
    tracks = {}
    for pid, g, r in by['RailTrack']:
        # a RailTrack's serialized fields, in the order they're stored
        dont = r.bool(); r.bool(); r.bool(); r.i(); r.f(); rail = r.pp(); base = r.pp(); r.i()
        inJ = r.pp(); outJ = r.pp(); inB = (r.pp(), r.bool()); outB = (r.pp(), r.bool()); r.bool(); r.f()
        ceil = r.arr(lambda: (r.f(), r.f()))
        assert r.left() == 0, ('RailTrack', pid, r.left())
        cp = [pts[i] for i in curves[g]]
        spans = [[r3(p) for p in cubic(a['pos'], a['h2'], b['h1'], b['pos'])] for a, b in zip(cp, cp[1:])]

        def conn(j, b):
            if j[1]:
                return dict(junction=j[1])
            if b[0][1]:
                return dict(track=b[0][1], first=b[1])
            return None
        tracks[pid] = dict(key=pid, name=sc.go(g).m_Name, parent=sc.go(sc.parent(g)).m_Name if sc.parent(g) else None,
                           base_type=list(base), rail_type=list(rail), dont_change=dont,
                           points=[dict(pos=r3(p['pos']), style=p['style']) for p in cp],
                           spans=spans, ceiling=[r3(c) for c in ceil],
                           **{'in': conn(inJ, inB), 'out': conn(outJ, outB)})
    junctions = {}
    for pid, g, r in by['Junction']:
        jidx = r.i(); jid = r.i(); jlong = r.s_(); jpos = r.v3(); excl = r.bool(); valid = r.bool(); linked = r.arr(r.i)
        dsel = r.h(); inb = (r.pp(), r.bool()); outs = r.arr(lambda: (r.pp(), r.bool())); sel = r.byte()
        assert r.left() == 0, ('Junction', pid, r.left())
        junctions[pid] = dict(key=pid, id=jlong, index=jidx, number=jid, pos=r3(sc.point(g)), parent=sc.go(sc.parent(g)).m_Name,
                              exclude_from_map=excl, valid=valid, linked=linked, selected=sel,
                              **{'in': dict(track=inb[0][1], first=inb[1]),
                                 'out': [dict(track=o[0][1], first=o[1]) for o in outs]})
    # turntables: TurntableRailTrack's GameObject holds the bridge RailTrack; TurntableOutgoingTrack marks the stubs
    tts = []
    for pid, g, r in by['TurntableRailTrack']:
        bridge = [t for t in tracks.values() if t['key'] in rt_by_pid and rt_by_pid[t['key']] == g]
        tts.append(dict(key=pid, name=sc.go(g).m_Name, centre=r3(sc.point(g)), forward=r3(sc.forward(g)),
                        bridge_track=bridge[0]['key'] if bridge else None, raw_left=r.left()))
    stubs = []
    for pid, g, r in by['TurntableOutgoingTrack']:
        t = [t for t in tracks.values() if rt_by_pid[t['key']] == g]
        stubs.append(dict(track=t[0]['key'] if t else None, origin=r3(sc.point(g)), raw=r.b[r.p:].hex()))
    buffers = []
    for pid, g, r in by['BufferStop']:
        buffers.append(dict(name=sc.go(g).m_Name, parent=sc.go(sc.parent(g)).m_Name, pos=r3(sc.point(g)), forward=r3(sc.forward(g))))
    tunnels = []
    for pid, g, r in by['TunnelCollisionIgnore']:
        tunnels.append(dict(name=sc.go(g).m_Name, pos=r3(sc.point(g)), forward=r3(sc.forward(g))))
    for pid, g, r in by.get('TerrainHole', []):
        tunnels.append(dict(name=sc.go(g).m_Name, hole=True, pos=r3(sc.point(g)), forward=r3(sc.forward(g))))
    with open(os.path.join(WORK, 'stations.json')) as fh:
        st = json.load(fh)
    yards = [dict(yard=s['yard'], name=s['name'], pos=s['pos'], storage=s['storage'], inbound=s['transfer_in'],
                  outbound=s['transfer_out'], loading=[w['track'] for w in s['warehouse']]) for s in st['stations']]

    def dump(name, obj):
        with open(os.path.join(OUT, name), 'w', encoding='utf-8') as fh:
            json.dump(obj, fh, indent=0, sort_keys=True)
    dump('tracks.json', sorted(tracks.values(), key=lambda t: t['key']))
    dump('junctions.json', sorted(junctions.values(), key=lambda j: j['key']))
    dump('turntables.json', dict(turntables=sorted(tts, key=lambda t: t['key']), stubs=sorted(stubs, key=lambda s: s['track'] or 0)))
    dump('buffers.json', sorted(buffers, key=lambda b: b['pos']))
    dump('tunnels.json', sorted(tunnels, key=lambda b: b['pos']))
    dump('yards.json', yards)
    km = sum(math.dist(*s[::3]) for t in tracks.values() for s in t['spans']) / 1000
    if os.environ.get("DVRR_QUIET") == "1":   # build.py, without --verbose: one plain line
        print("  %d tracks, %d switches, %d turntables" % (len(tracks), len(junctions), len(tts)))
    else:
        print('tracks', len(tracks), 'spans', sum(len(t['spans']) for t in tracks.values()), 'chord km %.1f' % km,
              'junctions', len(junctions), 'turntables', len(tts), 'stubs', len(stubs), 'buffers', len(buffers), 'tunnel objects', len(tunnels))


if __name__ == '__main__':
    run(main)
