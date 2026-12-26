"""Derail Valley's ground height at a DV world (x, z), from the game's own terrain files, read offline.

Usage: python -I tools/terrain/dvterrain.py build              cache the 1,024 terrain tiles and their ground layers
                                                                (once, ~2 min)
       python -I tools/terrain/dvterrain.py at X Z [X Z ...]   ground height at DV world points

Reads the DV install only (DV_DATA overrides the default Steam path); writes only under <work>/terrain/, where <work> is
DVRR_WORK (build.py sets it): tiles_i16.npy, splat_u8.npy and splat_layers.json.

Sources, best first (all under DerailValley_Data/StreamingAssets/w3/):
- terraindata_<i>: 1,024 asset bundles, each one Unity TerrainData '<iiii>_ter', 513 x 513 int16 heights, m_Scale
  (1, 1000, 1), so 512 m a tile at 1 m a sample, height = h * 1000 / 32766 m (Unity's kMaxHeight).
  Tile i is grid cell (i % 32, i // 32) (i = y * 32 + x),
  placed at (gx * 512, 0, gy * 512) (the TerrainGrid object and its parent
  '[origin shift content]' sit at the origin in level5 and level522). Heights row r = world z, column c = world x.
- WorldHeight.hmap: 2048 x 2048 uint16 LE, height = s * 1000 / 65535 m, row 0 at the north (high z) edge, 8 m a
  sample, offset against the tiles as below. It feeds the distant-terrain mesh only, and is the fallback.

Ground layers (build caches them too, for terrain.py's land cover): each terraindata bundle also holds 'SplatAlpha 0'
to '3', 64 x 64 ARGB32 (8 m a texel, its centre at 8 j + 4 in the tile), the weights of the tile's 16 ground layers
(layer 4 k + c in texture k, channels R G B A). The layers are MicroSplat TerrainLayer assets in one of
DerailValley_Data/sharedassets*.assets, named microsplat_layer_<texture>_<layer index> (T_Earth_3d_0, T_Rock_1d_1,
T_ForestFloor_1d_10, ...); build reads those names and writes them beside the weights. Cached as one (2048, 2048, 16)
uint8 array W[z / 8, x / 8, layer] (splat_u8.npy) and splat_layers.json. Data only: no texture is read.
"""
import json
import os
import struct
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "extract"))
from dvassets import data_dir, load  # noqa: E402  tools/extract/dvassets.py: DV_DATA or Steam's path, Unity reader
DV = data_dir()
W3 = DV + "/StreamingAssets/w3/"
WORK = os.environ.get("DVRR_WORK") or os.path.join(ROOT, "output", "by-hand")   # without it (a step run on its own): output/by-hand
QUIET = os.environ.get("DVRR_QUIET") == "1"   # build.py, without --verbose: progress only
OUT = os.path.join(WORK, "terrain")
TILES = os.path.join(OUT, "tiles_i16.npy")
SPLAT = os.path.join(OUT, "splat_u8.npy")          # (2048, 2048, 16) uint8 layer weights, row z / 8, column x / 8
SPLAT_LAYERS = os.path.join(OUT, "splat_layers.json")

PER_AXIS = 32
TILE_M = 512
RES = 513
SIZE = PER_AXIS * TILE_M          # 16,384 m
TILE_SCALE = 1000.0 / 32766.0      # m per tile step
HMAP_N = 2048
HMAP_STEP = SIZE / HMAP_N          # 8 m
HMAP_SCALE = 1000.0 / 65535.0      # m per hmap step
# Where hmap sample (row R, column C) stands, measured against the tiles:
#   x = C * 8 + HMAP_X0,  z = (2047 - R) * 8 + HMAP_Z0
# Each hmap sample is the mean of the tiles' 8 x 8 one-metre samples x 8C..8C+7, z 8k..8k+7 (k = 2047 - R): RMS
# 1.5 cm over all 4.2 M cells, 57 cells over 2 m (local edits made after the hmap was baked). So its centre is +3.5.
HMAP_X0 = 3.5
HMAP_Z0 = 3.5
SPLAT_RES = 64                     # alphamap texels a tile edge
SPLAT_N = PER_AXIS * SPLAT_RES     # 2048
SPLAT_STEP = TILE_M / SPLAT_RES    # 8 m
SPLAT_LAYERS_N = 16
TERRAIN_LAYER = 1953259897         # Unity's class id of TerrainLayer


# ---------------------------------------------------------------------------------------------------- reading

def _tile_heights(i, env=None):
    """Tile i's 513 x 513 int16 heights (row = z, column = x), read from its bundle's raw TerrainData."""
    env = env or load(W3 + f"terraindata_{i}")
    for o in env.objects:
        if o.type.name != "TerrainData":
            continue
        raw = o.get_raw_data()
        key = struct.pack("<i", RES * RES)
        k = raw.find(key)
        if k < 0 or raw.count(key) != 1:
            raise ValueError(f"tile {i}: heights array not found once")
        h = np.frombuffer(raw, dtype="<i2", count=RES * RES, offset=k + 4).reshape(RES, RES)
        # m_Scale (1, 1000, 1) follows the heights within a few hundred bytes; refuse a tile at another scale
        if raw.find(struct.pack("<3f", 1.0, 1000.0, 1.0), k + 4 + RES * RES * 2) < 0:
            raise ValueError(f"tile {i}: m_Scale is not (1, 1000, 1)")
        return h
    raise ValueError(f"tile {i}: no TerrainData")


def _tile_splat(i, env):
    """Tile i's (64, 64, 16) uint8 layer weights (row = z, column = x) from its four SplatAlpha textures."""
    out = np.zeros((SPLAT_RES, SPLAT_RES, SPLAT_LAYERS_N), np.uint8)
    seen = set()
    for o in env.objects:
        if o.type.class_id != 28:       # Texture2D
            continue
        raw = o.get_raw_data()
        n = struct.unpack_from("<i", raw, 0)[0]
        name = raw[4:4 + n].decode("utf-8", "replace")
        if not name.startswith("SplatAlpha "):
            continue
        k = int(name.split()[-1])
        p = (4 + n + 3) & ~3
        w, h, size, fmt = struct.unpack_from("<4i", raw, p + 8)    # after m_ForcedFallbackFormat, m_DownscaleFallback
        if (w, h, fmt) != (SPLAT_RES, SPLAT_RES, 5) or not 0 <= k < SPLAT_LAYERS_N // 4:
            raise ValueError(f"tile {i}: {name} is {w} x {h} format {fmt}, not 64 x 64 ARGB32")
        q = len(raw) - 12 - size - 4     # image data (size, bytes), then an empty m_StreamData (offset, size, path)
        if raw[q:q + 4] != struct.pack("<i", size):
            raise ValueError(f"tile {i}: {name}'s image data not where expected")
        img = np.frombuffer(raw, np.uint8, SPLAT_RES * SPLAT_RES * 4, q + 4).reshape(SPLAT_RES, SPLAT_RES, 4)
        out[:, :, 4 * k:4 * k + 4] = img[:, :, [1, 2, 3, 0]]     # bytes A R G B; layers R G B A
        seen.add(k)
    if seen != set(range(SPLAT_LAYERS_N // 4)):
        raise ValueError(f"tile {i}: SplatAlpha textures {sorted(seen)}, not 0..3")
    return out


def layer_names():
    """The 16 ground layers' names by index, from the TerrainLayer assets in DerailValley_Data/sharedassets*.assets
    (microsplat_layer_<name>_<index>): ['T_Earth_3d', 'T_Rock_1d', ...], or None where they can't be found."""
    import glob, re
    files = sorted(glob.glob(os.path.join(DV, "sharedassets*.assets")),
                   key=lambda f: int(re.sub(r"\D", "", os.path.basename(f)) or 0))
    for f in files:
        try:
            env = load(f)
        except (OSError, ValueError, AssertionError, KeyError, IndexError, struct.error):
            continue
        names = {}
        for sf in env.files.values():
            for o in sf.objects.values():
                if o.type.class_id != TERRAIN_LAYER:
                    continue
                raw = o.get_raw_data()
                n = struct.unpack_from("<i", raw, 0)[0]
                m = re.fullmatch(r"microsplat_layer_(.+)_(\d+)", raw[4:4 + n].decode("utf-8", "replace"))
                if m and int(m.group(2)) < SPLAT_LAYERS_N:
                    names[int(m.group(2))] = m.group(1)
        if names:
            return [names.get(k) for k in range(SPLAT_LAYERS_N)] if len(names) == SPLAT_LAYERS_N else None
    return None


def build():
    """Cache every tile into one (16385, 16385) int16 array M[z, x] at whole metres; reports seam mismatches."""
    os.makedirs(OUT, exist_ok=True)
    tmp = TILES + ".part"
    M = np.lib.format.open_memmap(tmp, mode="w+", dtype=np.int16, shape=(SIZE + 1, SIZE + 1))
    W = np.zeros((SPLAT_N, SPLAT_N, SPLAT_LAYERS_N), np.uint8)
    seam = []
    for i in range(PER_AXIS * PER_AXIS):
        gx, gy = i % PER_AXIS, i // PER_AXIS
        env = load(W3 + f"terraindata_{i}")
        h = _tile_heights(i, env)
        W[gy * SPLAT_RES:(gy + 1) * SPLAT_RES, gx * SPLAT_RES:(gx + 1) * SPLAT_RES] = _tile_splat(i, env)
        del env
        z0, x0 = gy * TILE_M, gx * TILE_M
        if gx:
            seam.append(np.abs(M[z0:z0 + RES, x0].astype(np.int32) - h[:, 0]).max())
        if gy:
            seam.append(np.abs(M[z0, x0:x0 + RES].astype(np.int32) - h[0, :]).max())
        M[z0:z0 + RES, x0:x0 + RES] = h
        if i % 64 == 63 and (not QUIET or i % 256 == 255):
            print(f"  {i + 1} of {PER_AXIS * PER_AXIS} tiles" if QUIET else f"  {i + 1} tiles", flush=True)
    # Every tile's sample at each 4,096 m block corner (9 points) is bad in all four tiles that share it (60-80% of
    # its neighbours' height): replace it with the mean of its four axial neighbours.
    for cz in range(4096, SIZE, 4096):
        for cx in range(4096, SIZE, 4096):
            nb = [int(M[cz - 1, cx]), int(M[cz + 1, cx]), int(M[cz, cx - 1]), int(M[cz, cx + 1])]
            if not QUIET:
                print(f"  corner ({cx}, {cz}): {int(M[cz, cx])} -> {round(sum(nb) / 4)}")
            M[cz, cx] = round(sum(nb) / 4)
    M.flush()
    del M
    os.replace(tmp, TILES)
    names = layer_names()
    if names is None and not QUIET:
        print("  ground layer names not found in DV's sharedassets: land cover takes them in the order read on 2026-12-25")
    np.save(SPLAT + ".part.npy", W)
    os.replace(SPLAT + ".part.npy", SPLAT)
    with open(SPLAT_LAYERS + ".part", "w", encoding="utf-8") as fh:
        json.dump({"layers": names}, fh, indent=1)
    os.replace(SPLAT_LAYERS + ".part", SPLAT_LAYERS)
    seam = np.array(seam)
    if not QUIET:
        print(f"cached {TILES}; seams: max step mismatch {seam.max()}, edges mismatched {int((seam > 0).sum())}/{len(seam)}")


def load_hmap():
    return np.fromfile(W3 + "WorldHeight.hmap", dtype="<u2").reshape(HMAP_N, HMAP_N)


def bilinear(A, u, v):
    """A[v, u] at fractional (u, v), clamped to the array; vectorised."""
    u = np.clip(np.asarray(u, dtype=np.float64), 0, A.shape[1] - 1.000001)
    v = np.clip(np.asarray(v, dtype=np.float64), 0, A.shape[0] - 1.000001)
    iu, iv = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    fu, fv = u - iu, v - iv
    a = A[iv, iu].astype(np.float64)
    b = A[iv, iu + 1].astype(np.float64)
    c = A[iv + 1, iu].astype(np.float64)
    d = A[iv + 1, iu + 1].astype(np.float64)
    return (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv


class Ground:
    """ground(x, z) -> metres, from the tiles where cached and inside the world, else the heightmap.

    Bilinear on the 1 m grid; Unity's collider triangulates each cell, which differs by millimetres to a few
    centimetres on slopes. Points outside 0..16,384 clamp to the edge.
    """

    def __init__(self, tiles=True):
        self.T = np.load(TILES, mmap_mode="r") if tiles and os.path.exists(TILES) else None
        self.H = load_hmap()
        self.source = "tiles" if self.T is not None else "hmap"

    def tiles(self, x, z):
        return bilinear(self.T, x, z) * TILE_SCALE

    def hmap(self, x, z, x0=None, z0=None):
        x0 = HMAP_X0 if x0 is None else x0
        z0 = HMAP_Z0 if z0 is None else z0
        u = (np.asarray(x, dtype=np.float64) - x0) / HMAP_STEP
        v = (HMAP_N - 1) - (np.asarray(z, dtype=np.float64) - z0) / HMAP_STEP
        return bilinear(self.H, u, v) * HMAP_SCALE

    def __call__(self, x, z):
        return self.tiles(x, z) if self.T is not None else self.hmap(x, z)


class Splat:
    """DV's ground-layer weights at DV world (x, z): (..., 16) floats 0..1, bilinear between the 8 m texel centres
    (8 j + 4), clamped at the world's edge; .names the layers' names (None where build didn't find them)."""

    def __init__(self):
        if not os.path.exists(SPLAT):
            raise FileNotFoundError(SPLAT)
        self.W = np.load(SPLAT, mmap_mode="r")
        try:
            with open(SPLAT_LAYERS, encoding="utf-8") as fh:
                self.names = json.load(fh).get("layers")
        except (OSError, ValueError):
            self.names = None

    def window(self, x0, z0, x1, z1):
        """The texels covering DV x0..x1, z0..z1 (one texel round), as floats, and the grid's (u0, v0)."""
        u0 = max(0, int(np.floor((x0 - 4.0) / SPLAT_STEP)) - 1)
        v0 = max(0, int(np.floor((z0 - 4.0) / SPLAT_STEP)) - 1)
        u1 = min(SPLAT_N - 1, int(np.ceil((x1 - 4.0) / SPLAT_STEP)) + 1)
        v1 = min(SPLAT_N - 1, int(np.ceil((z1 - 4.0) / SPLAT_STEP)) + 1)
        return np.asarray(self.W[v0:v1 + 1, u0:u1 + 1], dtype=np.float32) / 255.0, u0, v0

    def __call__(self, x, z):
        x = np.asarray(x, dtype=np.float64)
        z = np.asarray(z, dtype=np.float64)
        A, u0, v0 = self.window(float(x.min()), float(z.min()), float(x.max()), float(z.max()))
        u = np.clip((x - 4.0) / SPLAT_STEP - u0, 0, A.shape[1] - 1.000001)
        v = np.clip((z - 4.0) / SPLAT_STEP - v0, 0, A.shape[0] - 1.000001)
        iu, iv = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
        fu, fv = (u - iu)[..., None], (v - iv)[..., None]
        iu1, iv1 = np.minimum(iu + 1, A.shape[1] - 1), np.minimum(iv + 1, A.shape[0] - 1)
        return ((A[iv, iu] * (1 - fu) + A[iv, iu1] * fu) * (1 - fv) + (A[iv1, iu] * (1 - fu) + A[iv1, iu1] * fu) * fv)


# ---------------------------------------------------------------------------------------------------- commands

def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "build":
        try:
            build()
        except (AssertionError, KeyError, IndexError, ValueError, struct.error) as e:
            if os.environ.get("DVRR_DEBUG", "") not in ("", "0"):   # DVRR_DEBUG=1: the traceback too
                raise
            raise SystemExit("DV's data layout changed; this build can't read it (%s: %s)" % (type(e).__name__, e))
    elif cmd == "at":
        g = Ground()
        v = [float(a) for a in argv[1:]]
        for xx, zz in zip(v[::2], v[1::2]):
            print(f"{xx} {zz} {g.source} {float(g(xx, zz)):.3f} hmap {float(g.hmap(xx, zz)):.3f}")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
