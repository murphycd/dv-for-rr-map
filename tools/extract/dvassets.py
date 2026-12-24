"""Reading Derail Valley's own files, read-only: its Unity scenes and assets (UnityPy) and its enums (dnfile).

Shared by tools/extract/tracks.py and stations.py; tools/tables/extract.py and tools/terrain/dvterrain.py take R or
data_dir from it. Nothing here is DV data: the files are read from the player's own install each build.

  data_dir()        DerailValley_Data: DV_DATA, else the default Steam path
  work_dir()        where extracted files go: DVRR_WORK (build.py sets it)
  run(main)         an extractor's entry: DV data that doesn't read as expected stops it with one clear line
  Assets(D)         MonoBehaviours of a scene or asset file grouped by script class name, each with its raw field
                    reader positioned after the MonoBehaviour head and m_Name; the class names come from the
                    MonoScript objects of globalgamemanagers.assets (and of the file itself), as Unity resolves m_Script
  enum(dll, ns, name)   {member: value} of a C# enum in DV's Managed/<dll>, in declaration order

A MonoBehaviour's own fields are read raw, in the order DV's classes declare them (UnityPy has no type trees for
them): ints, floats, PPtrs (fileID, pathID), aligned bools, bytes and strings, arrays as a count then the items.
"""
import os, struct, sys, traceback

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


def unitypy():
    try:
        import UnityPy
    except ImportError:
        raise SystemExit("UnityPy isn't installed for this Python (%s): install requirements.txt into it" % sys.executable)
    return UnityPy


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
            env = unitypy().load(os.path.join(D, fname))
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
        env = unitypy().load(os.path.join(D, f))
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
