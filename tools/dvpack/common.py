"""Shared definitions for the DV pack generator: paths, the DV -> game transform, curves and sampling.

The transform (identical for the slice and the whole map; never change it once a save exists):
    game X = DV x - 8000,   game Y = DV y,   game Z = DV z - 8000
A pure translation. Both games are Unity worlds with X east, Y up, Z north, so headings, yaws and turntable rotations
carry over unchanged. DV's 16,384 m square becomes X, Z -8000 .. 8384: 33 x 33 Railroader tiles of 500 m, tiles -16
to 16 on each axis, with no coordinate past 8.4 km from the origin.
"""
import math, os, sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
# Ahead of site-packages, so an installed package that happens to share a name (priority, limits, routes...) can't
# stand in for ours. Searched in the order tools/dvpack, track, terrain, pack.
for p in [os.path.join(ROOT, "tools", sub) for sub in ("pack", "terrain", "track")] + [HERE]:
    if p in sys.path:
        sys.path.remove(p)
    sys.path.insert(0, p)
import geom  # noqa: E402  tools/track/geom.py

WORK = os.environ.get("DVRR_WORK")   # build.py: the DV-derived inputs and outputs under one work folder
DVW = WORK or os.path.join(ROOT, "output", "by-hand")   # without DVRR_WORK (a step run on its own): output/by-hand
GRAPH = os.path.join(DVW, "out", "graph-merged.json")
STATIONS = os.path.join(DVW, "stations.json")
SIGNS = os.path.join(DVW, "signs.json")
PACKS = os.path.join(ROOT, "output")   # a pack written without --out: output/<name>
RELAY_DV = os.path.join(ROOT, "relay", "dv")
RELAY_SCRIPTS = os.path.join(ROOT, "relay", "Scripts")
# The last build's boards. In a work folder not "Signs.json": Windows ignores case, and that is the input signs.json.
SIGNS_OUT = os.path.join(WORK, "pack-signs.json") if WORK else os.path.join(RELAY_DV, "Signs.json")
REPORTS = os.path.join(WORK, "reports") if WORK else os.path.join(HERE, "out")

OFFSET = (-8000.0, 0.0, -8000.0)   # added to a DV position to give the game position
TILE = 500                         # m, Railroader's tile edge (Terrain.json tileDimension)
RES = 513                          # samples per tile edge (heightmapResolution)
MASK = 256                         # biome raster edge
FLAG_BRIDGE, FLAG_TUNNEL, FLAG_YARD = 2, 8, 16
DEPTH_LINE, DEPTH_YARD = 0.68, 0.25   # m of DV ballast under the rail


# ---- folders: only ever delete or replace one these tools made (tools/dvpack/folders.py)

from folders import (LOCK, WORK_MARK, PACK_MARK, STAGE_MARK, Busy, Leftover, clear_owned,  # noqa: E402,F401
                     folder_state, not_ours, overlap, pack_id, put_back, real, remove_owned, replace,
                     take_lock, within)

MAX_JOBS = 32


def pack_staging(dst):
    """gen.py's folders beside the pack folder dst: (building, the old pack while it's swapped, a failed pack)."""
    parent, base = os.path.dirname(dst), os.path.basename(dst)
    return os.path.join(parent, "." + base + ".building"), os.path.join(parent, "." + base + ".old"), dst + ".failed"


# ---- workers

def free_ram_gb():
    """Physical memory free now, in GB, or None where it can't be read (no extra packages)."""
    try:
        if sys.platform == "win32":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MEMORYSTATUSEX()
            m.dwLength = ctypes.sizeof(m)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return m.ullAvailPhys / 2 ** 30
            return None
        with open("/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024 / 2 ** 30
    except (OSError, ValueError, AttributeError):
        pass
    return None


def default_jobs():
    """Terrain worker processes: half the CPUs, at most 8, and at most one a GB of the free memory left after about
    1 GB for the main process and the --check twin; at least 1."""
    n = min(8, (os.cpu_count() or 2) // 2)
    ram = free_ram_gb()
    if ram is not None:
        n = min(n, int((ram - 1.0) // 1))
    return max(1, n)


def check_jobs(n):
    """--jobs as given: 1 or more, capped at MAX_JOBS."""
    if n is None:
        return None
    if n < 1:
        raise SystemExit("--jobs must be 1 or more")
    if n > MAX_JOBS:
        print("note: --jobs %d capped at %d" % (n, MAX_JOBS), flush=True)
        return MAX_JOBS
    return n


def to_game(p):
    return [round(float(p[0]) + OFFSET[0], 4), round(float(p[1]) + OFFSET[1], 4), round(float(p[2]) + OFFSET[2], 4)]


def to_dv(x, z):
    return x - OFFSET[0], z - OFFSET[2]


def structure(seg):
    return bool(seg.get("flags", 0) & (FLAG_BRIDGE | FLAG_TUNNEL))


def curve(N, seg):
    """The segment's Bezier as the game builds it (geom.rr_curve), in DV coordinates."""
    A, B = N[seg["a"]], N[seg["b"]]
    return geom.rr_curve(A["position"], geom.forward_of(*A["rotation"][:2]),
                         B["position"], geom.forward_of(*B["rotation"][:2]))


def sample(P, step):
    """Points, unit tangents and arc distances along a curve, about `step` m apart, both ends included."""
    tab = geom.arc_table(P)
    L = float(tab[1][-1])
    n = max(1, int(math.ceil(L / step)))
    d = np.linspace(0.0, L, n + 1)
    t = geom.t_at(P, d, tab)
    p = geom.bez(P, t)
    v = geom.bez_d(P, t)
    v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    return p, v, d, L
