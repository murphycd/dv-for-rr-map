"""Reading Derail Valley's own files, read-only: its Unity scenes and assets (load, below) and its enums (dnfile).

Shared by tools/extract/tracks.py and stations.py; tools/tables/extract.py and tools/terrain/dvterrain.py take R,
load or data_dir from it, and build.py takes load for the games' versions. Nothing here is DV data: the files are
read from the player's own install each build.

  data_dir()        DerailValley_Data: DV_DATA, else the default Steam path
  work_dir()        where extracted files go: DVRR_WORK (build.py sets it)
  run(main)         an extractor's entry: DV data that doesn't read as expected stops it with one clear line
  Assets(D)         MonoBehaviours of a scene or asset file grouped by script class name, each with its raw field
                    reader positioned after the MonoBehaviour head and m_Name; the class names come from the
                    MonoScript objects of globalgamemanagers.assets (and of the file itself), as Unity resolves m_Script
  enum(dll, ns, name)   {member: value} of a C# enum in DV's Managed/<dll>, in declaration order
  load(path)        a Unity serialized file (format 17 to 22) or UnityFS bundle, read the way UnityPy's load() reads
                    it, as far as these tools use it: .files, .objects, each object's .path_id, .type.name,
                    get_raw_data(), parse_monobehaviour_head() and read() for GameObject, Transform, RectTransform and
                    MonoScript (Unity 2019.4's layouts, DV's). Python's own modules only, so any Python 3.12 or later
                    reads DV the same way; checked against UnityPy 1.25.4 on all 524 of DV's level files, its
                    globalgamemanagers(.assets), resources.assets and 1,024 terrain bundles (same objects, bytes
                    and fields).

A MonoBehaviour's own fields are read raw, in the order DV's classes declare them (the files hold no type trees):
ints, floats, PPtrs (fileID, pathID), aligned bools, bytes and strings, arrays as a count then the items.
"""
import os, re, struct, sys, traceback

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_DV = r"C:/Program Files (x86)/Steam/steamapps/common/Derail Valley/DerailValley_Data"


def data_dir():
    return os.environ.get("DV_DATA", DEFAULT_DV)


def work_dir():
    return os.environ.get("DVRR_WORK") or os.path.join(ROOT, "output", "by-hand")   # without it (a step run on its own): output/by-hand


def run(main):
    """Run an extractor's main(). A failed read of DV's own data (a field where none was expected, a missing class
    or enum value) stops it with one line, not a traceback: it means this DV build lays its data out differently.
    DVRR_DEBUG=1 shows the traceback instead."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    try:
        return main()
    except (AssertionError, KeyError, IndexError, ValueError, struct.error) as e:
        if os.environ.get("DVRR_DEBUG", "") not in ("", "0"):   # DVRR_DEBUG=1: the traceback too
            raise
        tb = traceback.extract_tb(e.__traceback__)[-1]
        raise SystemExit("DV's data layout changed; this build can't read it (%s %s, in %s %s)"
                         % (type(e).__name__, e, os.path.basename(tb.filename), tb.name))


class R:
    """Little-endian reader over a MonoBehaviour's raw bytes, with Unity's 4-byte alignment after small fields."""

    def __init__(s, b): s.b = b; s.p = 0
    def i(s): v = struct.unpack_from('<i', s.b, s.p)[0]; s.p += 4; return v
    def h(s): v = struct.unpack_from('<h', s.b, s.p)[0]; s.p += 2; s.al(); return v
    def f(s): v = struct.unpack_from('<f', s.b, s.p)[0]; s.p += 4; return v
    def q(s): v = struct.unpack_from('<q', s.b, s.p)[0]; s.p += 8; return v
    def pp(s): return (s.i(), s.q())
    def al(s): s.p = (s.p + 3) & ~3
    def s_(s):
        n = s.i(); assert 0 <= n < 100000, (n, s.p); v = s.b[s.p:s.p + n].decode('utf8', 'replace'); s.p += n; s.al(); return v
    def bool(s): v = s.b[s.p]; s.p += 1; s.al(); return bool(v)
    def byte(s): v = s.b[s.p]; s.p += 1; s.al(); return v
    def v3(s): return (s.f(), s.f(), s.f())
    def arr(s, fn):
        n = s.i(); assert 0 <= n < 100000, (n, s.p); return [fn() for _ in range(n)]
    def left(s): return len(s.b) - s.p


def qrot(q, v):
    """Vector v rotated by quaternion q = (x, y, z, w)."""
    x, y, z, w = q; vx, vy, vz = v
    tx = 2 * (y * vz - z * vy); ty = 2 * (z * vx - x * vz); tz = 2 * (x * vy - y * vx)
    return (vx + w * tx + y * tz - z * ty, vy + w * ty + z * tx - x * tz, vz + w * tz + x * ty - y * tx)


_SCRIPTS = {}


def _index(D, fname, sf=None):
    """MonoScript class names of one file: {(file name lower, path id): class name}, read once."""
    key = (D, fname.lower())
    if key not in _SCRIPTS:
        out = {}
        if sf is None:
            if not os.path.isfile(os.path.join(D, fname)):   # Unity's built-in resources hold none of DV's scripts
                _SCRIPTS[key] = out
                return out
            env = load(os.path.join(D, fname))
            sf = list(env.files.values())[0]
        for o in sf.objects.values():
            if o.type.name == 'MonoScript':
                out[(fname.lower(), o.path_id)] = o.read().m_ClassName
        _SCRIPTS[key] = out
    return _SCRIPTS[key]


class Assets:
    """One DV file's MonoBehaviours: .by[class] = [(path id, GameObject path id, R after the head)], .sf the file."""

    def __init__(self, f, D=None):
        D = D or data_dir()
        env = load(os.path.join(D, f))
        self.sf = sf = list(env.files.values())[0]
        own = _index(D, f, sf)
        ext = [os.path.basename(e.path).lower() for e in sf.externals]
        by = {}
        for o in sf.objects.values():
            if o.type.name != 'MonoBehaviour':
                continue
            h = o.parse_monobehaviour_head(); p = h.m_Script
            if p.m_FileID == 0:
                name = own.get((f.lower(), p.m_PathID))
            else:
                fn = ext[p.m_FileID - 1]
                name = _index(D, fn).get((fn, p.m_PathID))
            r = R(o.get_raw_data()); r.pp(); r.bool(); r.pp(); r.s_()
            by.setdefault(name, []).append((o.path_id, h.m_GameObject.m_PathID, r))
        self.by = by


def enum(dll, ns, name, D=None):
    """{member: value} of enum ns.name in Managed/dll, in declaration order (ECMA-335 TypeDef, Field, Constant)."""
    try:
        import dnfile
    except ImportError:
        raise SystemExit("dnfile isn't installed for this Python (%s): install requirements.txt into it" % sys.executable)
    D = D or data_dir()
    pe = dnfile.dnPE(os.path.join(D, "Managed", dll))
    md = pe.net.mdtables
    sizes = {0x02: '<?', 0x04: '<b', 0x05: '<B', 0x06: '<h', 0x07: '<H', 0x08: '<i', 0x09: '<I', 0x0a: '<q', 0x0b: '<Q'}
    consts = {}
    for c in md.Constant:
        p = c.Parent
        if p.table is not None and p.table.name == 'Field' and c.Type in sizes:
            v = c.Value
            consts[p.row_index] = struct.unpack_from(sizes[c.Type], bytes(v.value if hasattr(v, 'value') else v))[0]
    for t in md.TypeDef:
        if str(t.TypeNamespace) == ns and str(t.TypeName) == name:
            out = {}
            for f in t.FieldList:
                fname = str(f.row.Name)
                if fname != 'value__' and f.row_index in consts:
                    out[fname] = consts[f.row_index]
            if not out:
                break
            return out
    raise SystemExit("enum %s.%s not found in %s: is this the Derail Valley build the tools were made for?" % (ns, name, dll))


# ---------------------------------------------------------------------------------------------------- Unity files

def lz4_block(src, size):
    """An LZ4 block (no frame header) decompressed to exactly `size` bytes; ValueError if it doesn't fit."""
    dst = bytearray()
    i, n = 0, len(src)
    try:
        while True:
            tok = src[i]; i += 1
            lit = tok >> 4
            if lit == 15:
                while True:
                    b = src[i]; i += 1; lit += b
                    if b != 255:
                        break
            dst += src[i:i + lit]; i += lit
            if len(dst) > size:
                break
            if i >= n:
                break
            off = src[i] | src[i + 1] << 8; i += 2
            ml = tok & 15
            if ml == 15:
                while True:
                    b = src[i]; i += 1; ml += b
                    if b != 255:
                        break
            ml += 4
            start = len(dst) - off
            if off == 0:
                raise ValueError("LZ4 match at offset 0")
            if start < 0:
                raise ValueError("LZ4 match before the start")
            if ml <= off:
                dst += dst[start:start + ml]
            else:   # overlapping: the last `off` bytes repeat
                dst += (dst[start:] * (ml // off + 1))[:ml]
            if len(dst) > size:
                break
    except IndexError:
        raise ValueError("LZ4 block cut short")
    if len(dst) != size:
        raise ValueError("LZ4 block is %d bytes, not %d" % (len(dst), size))
    return bytes(dst)


def _unpack(data, size, kind):
    """A bundle's block, by its compression kind (flags & 0x3f): 0 none, 1 LZMA, 2 and 3 LZ4."""
    if kind == 0:
        if len(data) != size:
            raise ValueError("stored block is %d bytes, not %d" % (len(data), size))
        return data
    if kind in (2, 3):
        return lz4_block(data, size)
    if kind == 1:
        import lzma
        props, dict_size = data[0], struct.unpack_from('<I', data, 1)[0]
        lc, lp, pb = props % 9, props // 9 % 5, props // 45
        f = [{"id": lzma.FILTER_LZMA1, "dict_size": dict_size, "lc": lc, "lp": lp, "pb": pb}]
        out = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=f).decompress(data[5:], size)
        if len(out) != size:
            raise ValueError("LZMA block is %d bytes, not %d" % (len(out), size))
        return out
    raise ValueError("bundle compression %d isn't handled" % kind)


class _In:
    """A reader over bytes: big- or little-endian fixed fields, C strings, alignment."""

    def __init__(s, b, p=0, end='<'): s.b = b; s.p = p; s.e = end
    def get(s, fmt):
        v = struct.unpack_from(s.e + fmt, s.b, s.p); s.p += struct.calcsize(s.e + fmt); return v if len(v) > 1 else v[0]
    def raw(s, n):
        if n < 0 or s.p + n > len(s.b):
            raise ValueError("file cut short")
        v = s.b[s.p:s.p + n]; s.p += n; return v
    def count(s):
        n = s.get('i')
        if n < 0:
            raise ValueError("negative count %d" % n)
        return n
    def cstr(s):
        k = s.b.index(b'\0', s.p); v = s.b[s.p:k].decode('utf8', 'replace'); s.p = k + 1; return v
    def al(s, n=4): s.p = (s.p + n - 1) // n * n


def _bundle(b):
    """{node path: bytes} of a UnityFS asset bundle."""
    r = _In(b, 0, '>')
    if r.cstr() != 'UnityFS':
        raise ValueError("not a UnityFS bundle")
    version = r.get('I'); r.cstr(); engine = r.cstr()
    v = tuple(int(x) for x in re.findall(r'\d+', engine)[:3])
    r.get('q'); csize, usize, flags = r.get('III')
    if version >= 7 or (2019, 4, 15) <= v < (2020,):   # as UnityPy aligns (some 2019.4 bundles say 6)
        r.al(16)
    if flags & 0x80:   # blocks info at the end
        if csize > len(b):
            raise ValueError("file cut short")
        info = b[len(b) - csize:]
    else:
        info = r.raw(csize)
    info = _In(_unpack(info, usize, flags & 0x3f), 0, '>')
    if flags & 0x200:   # before these Unity versions the flag means encrypted (Unity China), after it padding
        if v < (2020, 3, 34) or (2021,) <= v < (2021, 3, 2) or (2022,) <= v < (2022, 1, 1):
            raise ValueError("encrypted bundle")
        r.al(16)
    info.raw(16)
    blocks = [info.get('IIH') for _ in range(info.count())]
    nodes = [info.get('qqI') + (info.cstr(),) for _ in range(info.count())]
    data = bytearray()
    for us, cs, bf in blocks:
        data += _unpack(r.raw(cs), us, bf & 0x3f)
    for off, size, _f, path in nodes:
        if off < 0 or size < 0 or off + size > len(data):
            raise ValueError("file cut short (%s)" % path)
    return {path: bytes(data[off:off + size]) for off, size, _f, path in nodes}


CLASS = {1: 'GameObject', 4: 'Transform', 114: 'MonoBehaviour', 115: 'MonoScript', 129: 'PlayerSettings',
         156: 'TerrainData', 224: 'RectTransform'}


class _Type:
    def __init__(s, cid): s.class_id = cid; s.name = CLASS.get(cid, 'ClassID%d' % cid)


class PPtr:
    def __init__(s, f, p): s.m_FileID = f; s.m_PathID = p


class _Ns:
    def __init__(s, **kw): s.__dict__.update(kw)


class Obj:
    """One object of a serialized file: .path_id, .type.name, its bytes (get_raw_data), and read() for the classes
    the extractors use (GameObject, Transform, RectTransform, MonoScript)."""

    def __init__(s, sf, pid, start, size, cid):
        s.sf = sf; s.path_id = pid; s.start = start; s.size = size; s.type = _Type(cid)

    def get_raw_data(s):
        return s.sf.b[s.start:s.start + s.size]

    def _r(s):
        return _In(s.sf.b, s.start, s.sf.e)

    def parse_monobehaviour_head(s):
        r = s._r()
        go = PPtr(*r.get('iq')); en = r.get('B'); r.al(); sc = PPtr(*r.get('iq'))
        return _Ns(m_GameObject=go, m_Enabled=en, m_Script=sc, m_Name=_str(r))

    def read(s):
        r = s._r(); n = s.type.name
        if n == 'GameObject':
            comp = [_Ns(component=PPtr(*r.get('iq'))) for _ in range(r.count())]
            layer = r.get('I'); name = _str(r)
            return _Ns(m_Component=comp, m_Layer=layer, m_Name=name)
        if n in ('Transform', 'RectTransform'):
            go = PPtr(*r.get('iq'))
            q = r.get('4f'); p = r.get('3f'); sc = r.get('3f')
            kids = [PPtr(*r.get('iq')) for _ in range(r.count())]
            return _Ns(m_GameObject=go, m_LocalRotation=_Ns(x=q[0], y=q[1], z=q[2], w=q[3]),
                       m_LocalPosition=_Ns(x=p[0], y=p[1], z=p[2]), m_LocalScale=_Ns(x=sc[0], y=sc[1], z=sc[2]),
                       m_Children=kids, m_Father=PPtr(*r.get('iq')))
        if n == 'MonoScript':
            name = _str(r); order = r.get('i'); r.raw(16)
            return _Ns(m_Name=name, m_ExecutionOrder=order, m_ClassName=_str(r), m_Namespace=_str(r),
                       m_AssemblyName=_str(r))
        raise ValueError("no reader for %s" % n)


def _str(r):
    n = r.get('i')
    if not 0 <= n < 1 << 20:
        raise ValueError("string length %d" % n)
    v = r.raw(n).decode('utf8', 'replace'); r.al(); return v


class SerializedFile:
    """A Unity serialized file (format 17 to 22): .objects {path id: Obj} in file order, .externals (.path each),
    .unity_version."""

    def __init__(s, b, name=''):
        s.b = b; s.name = name
        r = _In(b, 0, '>')
        _msize, _fsize, version, data_off = r.get('IIII')
        if not 17 <= version <= 22:
            raise ValueError("serialized file format %d isn't handled" % version)
        big = r.get('B'); r.raw(3)
        if version >= 22:
            _msize, _fsize, data_off, _u = r.get('Iqqq')
        r.e = s.e = '>' if big else '<'
        s.unity_version = r.cstr(); r.get('i'); tree = r.get('B')
        types = []
        for _ in range(r.count()):
            cid = r.get('i'); r.get('B'); r.get('h')
            r.raw(32 if cid == 114 else 16)
            if tree:
                nodes, strings = r.get('ii'); r.raw(nodes * (32 if version >= 19 else 24) + strings)
                if version >= 21:
                    r.raw(4 * r.count())
            types.append(cid)
        s.objects = {}
        for _ in range(r.count()):
            r.al(); pid = r.get('q')
            start = r.get('q' if version >= 22 else 'I') + data_off
            size, t = r.get('Ii')
            if start < 0 or start + size > len(b):
                raise ValueError("file cut short")
            if not 0 <= t < len(types):
                raise ValueError("object type %d of %d" % (t, len(types)))
            s.objects[pid] = Obj(s, pid, start, size, types[t])
        for _ in range(r.count()):
            r.get('i'); r.al(); r.get('q')
        s.externals = []
        for _ in range(r.count()):
            r.cstr(); r.raw(16); r.get('i')
            s.externals.append(_Ns(path=r.cstr()))


class Env:
    """A file as UnityPy's load() gives it, as far as the extractors use it: .files {name: SerializedFile},
    .objects every object of them."""

    def __init__(s, path):
        with open(path, 'rb') as fh:
            b = fh.read()
        if b[:8] == b'UnityFS\0':
            parts = {k: v for k, v in _bundle(b).items() if not k.endswith(('.resS', '.resource'))}
        else:
            parts = {os.path.basename(path): b}
        s.files = {k: SerializedFile(v, k) for k, v in parts.items()}
        s.objects = [o for f in s.files.values() for o in f.objects.values()]


def load(path):
    return Env(path)
