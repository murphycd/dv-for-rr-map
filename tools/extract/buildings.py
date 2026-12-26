"""Derail Valley's buildings and ground pads, read from the player's DV install: where each stands, which of DV's
pieces it is and its footprint. Positions, names and outlines only; no model, texture or mesh is read.

    python -I tools/extract/buildings.py

Reads DerailValley_Data read-only (DV_DATA overrides the default Steam path): every level file holding one of DV's
world tiles (a root named Near__x<i>_z<j>_LFS or Far__x<i>_z<j>_LFS). DV keeps its vegetation off each building, road
and pad with a Vegetation Studio mask, a child named [vegmask] whose VegetationMaskArea holds the outline as nodes in
the mask's own frame. Each such mask's parent is one piece of DV's scenery (Warehouse_MediumFlat (2), Flat_40x10,
Road_60x8 ...): its name less the copy number is its kind, its world pose that piece's, and the outline, turned into
world x, z, its footprint. The tile's group above it (Far_City Grid, Far_Cargo Bay ...) is kept as the area.

Writes buildings.json under the work folder (DVRR_WORK): [{kind, area, tile, pos [x, y, z], yaw, poly [[x, z] ...]}],
sorted by kind then position, so the same DV gives the same file.
"""
import json, math, os, re, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dvassets import Assets, data_dir, qrot, run, work_dir  # noqa: E402

TILE_ROOT = re.compile(r"^(Near|Far)__x(\d+)_z(\d+)_LFS$")
COPY = re.compile(r"\s*\(\d+\)$")


def _nodes(r):
    """A VegetationMaskArea's outline: [(x, y, z)] local, from the raw fields after the MonoBehaviour head.
    Its fields, as DV's Vegetation Studio lays them out: twenty 4-byte fields (the include and exclude flags and
    distances), the mask's id string, an int, then the node list: a count, each node an int, a Vector3, a float, a
    float and a bool."""
    for _ in range(20):
        r.i()
    r.s_()
    r.i()
    out = []
    for _ in range(r.i()):
        r.i(); p = r.v3(); r.f(); r.f(); r.bool()
        out.append(p)
    return out


def main():
    D = data_dir()
    out_dir = work_dir()
    os.makedirs(out_dir, exist_ok=True)
    rows = []
    names = sorted((n for n in os.listdir(D) if n.startswith('level') and '.' not in n
                    and os.path.isfile(os.path.join(D, n))), key=lambda n: int(n[5:]))
    for n in names:
        lv = Assets(n, D)
        masks = lv.by.get('VegetationMaskArea', [])
        if not masks:
            continue
        sf = lv.sf
        G, T = {}, {}
        for o in sf.objects.values():
            if o.type.name == 'GameObject':
                G[o.path_id] = o.read()
            elif o.type.name == 'Transform':
                T[o.path_id] = o.read()
        t_of = {t.m_GameObject.m_PathID: pid for pid, t in T.items()}

        def chain(gid):
            """[(name, transform)] from the object up to its root."""
            out, pid = [], t_of.get(gid)
            while pid in T:
                t = T[pid]
                out.append((G[t.m_GameObject.m_PathID].m_Name, t))
                pid = t.m_Father.m_PathID
            return out

        for _, gid, r in masks:
            ch = chain(gid)
            if len(ch) < 3 or not ch[0][0].startswith('[vegmask]'):
                continue
            m = TILE_ROOT.match(ch[-1][0])
            if not m:
                continue
            nodes = _nodes(r)
            if len(nodes) < 3:
                continue

            def to_world(p, ts):
                for _, t in ts:
                    lr, lp, ls = t.m_LocalRotation, t.m_LocalPosition, t.m_LocalScale
                    v = qrot((lr.x, lr.y, lr.z, lr.w), (p[0] * ls.x, p[1] * ls.y, p[2] * ls.z))
                    p = (v[0] + lp.x, v[1] + lp.y, v[2] + lp.z)
                return p

            def fwd(ts):
                f = (0.0, 0.0, 1.0)
                for _, t in ts:
                    lr = t.m_LocalRotation
                    f = qrot((lr.x, lr.y, lr.z, lr.w), f)
                return f

            par = ch[1:]
            pos = to_world((0.0, 0.0, 0.0), par)
            f = fwd(par)
            poly = [to_world(p, ch) for p in nodes]
            rows.append(dict(kind=COPY.sub('', ch[1][0]), area=COPY.sub('', ch[2][0]) if len(ch) > 3 else '',
                             tile=ch[-1][0], pos=[round(a, 2) for a in pos],
                             yaw=round(math.degrees(math.atan2(f[0], f[2])) % 360, 1),
                             poly=[[round(p[0], 2), round(p[2], 2)] for p in poly]))
    rows.sort(key=lambda b: (b['kind'], b['pos'][0], b['pos'][2], b['tile']))
    # a piece kept in both a Near and a Far tile scene, or twice, counts once
    seen, uniq = set(), []
    for b in rows:
        k = (b['kind'], round(b['pos'][0]), round(b['pos'][2]))
        if k not in seen:
            seen.add(k)
            uniq.append(b)
    with open(os.path.join(out_dir, 'buildings.json'), 'w') as fh:
        json.dump(uniq, fh, indent=0)
    if os.environ.get("DVRR_QUIET") == "1":
        print("  %d buildings and pads" % len(uniq))
    else:
        print('buildings and pads', len(uniq), 'kinds', len({b['kind'] for b in uniq}))
    if not uniq:
        raise SystemExit("DV's buildings did not read as expected: is this the Derail Valley build the tools were made for?")


if __name__ == '__main__':
    run(main)
