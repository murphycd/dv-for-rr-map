"""Derail Valley's yards, their jobs rules and its sign posts, read from the player's DV install.

    python -I tools/extract/stations.py

Reads DerailValley_Data read-only (DV_DATA overrides the default Steam path):
  level521                      StationController, StationProceduralJobsRuleset, WarehouseMachineController,
                                StationLocoSpawner, PitStopStation (with PitStopIndicators and LocoResourceModule:
                                what each one sells), GarageCarSpawner: the 22 yards, their tracks by role, each cargo
                                group's routes, loading tracks, engine-spawn tracks
  level520                      TurntableRailTrack and RailTrack names (the [railway] scene)
  level*                        SignGeneratorData: every sign post, its plates and pose
  Managed/DV.ThingTypes.dll     the CargoType and ResourceType enums (cargo names the rules use, what a pitstop sells)
  Managed/DV.SignPlacer.dll     the SignType enum (plate kinds)
Writes, under the work folder (DVRR_WORK): stations.json, signs.json, enums.json. A sign post that doesn't read stops
it, unless build.py was run with --force past a DV version these tools weren't made for (DVRR_DV_FORCED=1): then
it warns with the count and goes on without them.
"""
import collections, json, math, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dvassets import Assets, data_dir, enum, qrot, run, work_dir  # noqa: E402


def world(sf, gid):
    """GameObject gid's world position (2 decimals) and heading of its forward vector (degrees, 1 decimal)."""
    t = tr(sf, gid); pos = (0, 0, 0); fwd = (0, 0, 1)
    while t:
        lp, lr, ls = t.m_LocalPosition, t.m_LocalRotation, t.m_LocalScale
        q = (lr.x, lr.y, lr.z, lr.w)
        v = qrot(q, (pos[0] * ls.x, pos[1] * ls.y, pos[2] * ls.z)); pos = (v[0] + lp.x, v[1] + lp.y, v[2] + lp.z); fwd = qrot(q, fwd)
        f = t.m_Father
        t = sf.objects[f.m_PathID].read() if f.m_PathID else None
    return [round(a, 2) for a in pos], round(math.degrees(math.atan2(fwd[0], fwd[2])) % 360, 1)


def go(sf, gid):
    return sf.objects[gid].read()


def parents(sf, gid):
    """The names of GameObject gid's parents, nearest first, up to the scene root (a garage spawner's tell its kind:
    DE6_Slug_Garage_kit, MuseumLocoRestorationControllers and so on)."""
    out, t = [], tr(sf, gid)
    while t and t.m_Father.m_PathID:
        t = sf.objects[t.m_Father.m_PathID].read()
        out.append(sf.objects[t.m_GameObject.m_PathID].read().m_Name)
    return out


# DV's resource types as the pack's loco services read them: repair (any of the damage modules), diesel (Fuel), water,
# coal. Sand, oil and electric charge have nothing in Railroader.
OFFERS = {"Fuel": "diesel", "Water": "water", "Coal": "coal", "Car_DMG": "repair", "Wheels_DMG": "repair",
          "MechanicalPowertrain_DMG": "repair", "ElectricalPowertrain_DMG": "repair"}


def offers(res):
    return sorted({OFFERS[x] for x in res if x in OFFERS})


def tr(sf, gid):
    for c in go(sf, gid).m_Component:
        p = c.component if hasattr(c, 'component') else c[1]
        o = sf.objects[p.m_PathID]
        if o.type.name in ('Transform', 'RectTransform'):
            return o.read()


def main():
    D = data_dir()
    out = work_dir()
    os.makedirs(out, exist_ok=True)
    cargo_enum = enum("DV.ThingTypes.dll", "DV.ThingTypes", "CargoType", D)
    sign_enum = enum("DV.SignPlacer.dll", "DV.Signs", "SignType", D)
    CARGO = {}
    for k, v in cargo_enum.items():
        CARGO[v] = k                       # a later alias of the same value wins, as DV's own code reads it
    SIGN = {v: k for k, v in sign_enum.items()}
    a = Assets('level521', D)
    sf, by = a.sf, a.by
    stations = {}
    for pid, g, r in by['StationController']:
        name = r.s_(); typ = r.s_(); yid = r.s_(); [r.f() for _ in range(4)]; r.s_()
        st = r.arr(r.s_); ti = r.arr(r.s_); to = r.arr(r.s_); wm = r.arr(r.pp); r.pp(); rs = r.pp()
        stations[g] = dict(yard=yid, name=name, type=typ, pos=world(sf, g)[0], storage=st, transfer_in=ti, transfer_out=to,
                           _wm=wm, _rs=rs, _pid=pid)
    pid2yard = {s['_pid']: s['yard'] for s in stations.values()}
    rsm = {pid: (g, r) for pid, g, r in by['StationProceduralJobsRuleset']}
    wmm = {pid: (g, r) for pid, g, r in by['WarehouseMachineController']}
    for s in stations.values():
        g, r = rsm[s.pop('_rs')[1]]

        def grp():
            c = r.arr(r.i); st = r.arr(r.pp)
            return dict(cargo=[CARGO[x] for x in c], stations=[pid2yard[p[1]] for p in st])
        s['consumes_from'] = r.arr(grp)  # inputCargoGroups: stations = origins
        s['produces_to'] = r.arr(grp)
        s['start_jobs'] = dict(zip(['load', 'haul', 'unload', 'emptyHaul'], [r.bool() for _ in range(4)]))
        s['warehouse'] = []
        for p in s.pop('_wm'):
            g2, r2 = wmm[p[1]]; t = r2.s_(); s['warehouse'].append(dict(track=t, cargo=[CARGO[x] for x in r2.arr(r2.i)]))
        del s['_pid']
    # each pitstop's resource modules: PitStopStation.locoResourceModules -> PitStopIndicators.resourceModules ->
    # LocoResourceModule.resourceType (DV.ThingTypes.ResourceType). DV's water and coal towers are pitstops of their
    # own with one module each; nothing else in the scene sells a resource.
    rtype = {v: k for k, v in enum("DV.ThingTypes.dll", "DV.ThingTypes", "ResourceType", D).items()}
    modules = {pid: rtype.get(r.i(), "?") for pid, _g, r in by.get('LocoResourceModule', [])}
    indicators = {pid: [p[1] for p in r.arr(r.pp)] for pid, _g, r in by.get('PitStopIndicators', [])}
    pit = []
    for _, g, r in by['PitStopStation']:
        r.pp(); ind = r.pp()
        res = sorted({modules[m] for m in indicators.get(ind[1], []) if m in modules})
        up = parents(sf, g)
        pit.append(dict(name=go(sf, g).m_Name, pos=world(sf, g)[0], kind=up[0] if up else "",
                        town=up[1] if len(up) > 1 else "", resources=res, offers=offers(res)))
    garage = [dict(name=go(sf, g).m_Name, pos=world(sf, g)[0], kit=parents(sf, g)) for _, g, _r in by['GarageCarSpawner']]
    locos = []
    for _, g, r in by['StationLocoSpawner']:
        r.f(); r.arr(lambda: r.arr(r.pp)); locos.append(dict(track=r.s_(), pos=world(sf, g)[0]))
    b5 = Assets('level520', D)
    sf5 = b5.sf
    tt = [dict(name=go(sf5, g).m_Name, pos=world(sf5, g)[0]) for _, g, _r in b5.by['TurntableRailTrack']]
    rt = [go(sf5, g).m_Name for _, g, _r in b5.by['RailTrack']]
    missing = [t for s in stations.values() for t in s['storage'] + s['transfer_in'] + s['transfer_out'] +
               [w['track'] for w in s['warehouse']] if t not in rt]
    del a, b5
    signs, bad, first_bad = [], 0, None
    for n in sorted(os.listdir(D)):
        if not n.startswith('level') or '.' in n or not os.path.isfile(os.path.join(D, n)):
            continue
        lv = Assets(n, D)
        sf, by = lv.sf, lv.by
        for _, g, r in by.get('SignGeneratorData', []):
            try:
                def prm():
                    t = r.i(); r.pp(); txt = r.s_(); r.arr(r.pp); return [SIGN[t], txt]
                p = r.arr(prm); pos, yaw = world(sf, g); signs.append(dict(level=n, name=go(sf, g).m_Name, pos=pos, yaw=yaw, plates=p))
            except Exception as e:   # counted and reported below; any at all on DV's own version stops the build
                bad += 1
                first_bad = first_bad or "GameObject %s in %s: %s %s" % (g, n, type(e).__name__, e)
    with open(os.path.join(out, 'stations.json'), 'w') as fh:
        json.dump(dict(stations=sorted(stations.values(), key=lambda s: s['yard']), turntables=tt, pitstops=pit, garages=garage,
                       loco_spawners=locos, track_count=len(rt)), fh, indent=1)
    with open(os.path.join(out, 'signs.json'), 'w') as fh:
        json.dump(signs, fh)
    with open(os.path.join(out, 'enums.json'), 'w') as fh:
        json.dump({"CargoType": cargo_enum, "SignType": sign_enum}, fh, indent=1)
    if os.environ.get("DVRR_QUIET") == "1":   # build.py, without --verbose: one plain line
        print("  %d yards, %d sign posts" % (len(stations), len(signs)))
    else:
        print('yards', len(stations), 'turntables', len(tt), 'loco spawners', len(locos), 'tracks', len(rt),
              'yard tracks missing', len(missing), missing[:5])
        print('sign posts', len(signs), 'unreadable', bad,
              'plates', dict(collections.Counter(p[0] for s in signs for p in s['plates']).most_common(6)))
    if not stations or not signs or missing or not pit or any(not p['resources'] for p in pit):
        raise SystemExit("DV's yards or signs did not read as expected: is this the Derail Valley build the tools were made for?")
    if bad:
        what = "%d of %d sign posts didn't read (the first: %s)" % (bad, bad + len(signs), first_bad)
        if os.environ.get("DVRR_DV_FORCED") == "1":   # build.py --force, past a DV version these tools don't know
            print("WARNING: %s; going on without them, as this DV version isn't the one these tools were made for "
                  "(--force)" % what, flush=True)
        else:
            raise SystemExit("DV's data layout changed: %s. Their boards would be missing from the map." % what)


if __name__ == '__main__':
    run(main)
