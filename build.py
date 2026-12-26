r"""Build the `dv` map pack for Railroader from your own Derail Valley and Railroader installs.

    .venv\Scripts\python build.py              find both games through Steam, build into output\dv
    .venv\Scripts\python build.py --install    ... then copy the pack into Railroader's ModDev\dv (see --moddev)
    (.venv is the virtual environment that holds the packages in requirements.txt; on Linux its Python is
    .venv/bin/python. With the environment activated, `python build.py` is the same thing.)

    --dv PATH       Derail Valley's folder (the one holding DerailValley_Data), if Steam can't find it
    --rr PATH       Railroader's folder (the one holding Railroader_Data), likewise
    --out OUT       where the pack goes: OUT/dv (default ./output)
    --work DIR      folder for the extracted data (default OUT/work); deleted after a good build
    --keep-work     keep that folder (about 0.6 GB)
    --moddev DIR    the ModDev folder --install copies into (default: the one Railroader reads:
                    Documents\Railroader\ModDev on Windows, the one in its Proton prefix on Linux)
    --jobs N        terrain worker processes, at most 32 (default: half the CPUs, at most 8, and one a GB of the
                    free memory left after about 1 GB for the build itself)
    --check         builds the pack twice and compares the two (slower)
    --force         build even if Derail Valley's version isn't the one this was made for, or can't be read (a
                    different Railroader version only gets a warning)
    --replace-foreign   with --install: overwrite a ModDev/dv that this didn't make
    --skip-space-check  build even if a drive looks too full
    --verbose       each step's full output: its command line, its time, its figures as JSON

Both games are only read, never written. The pack is generated from them on your machine. No game files or game data
ship with these tools. Needs Python 3.12, 3.13, 3.14 or 3.15 (tested on each) and the packages in requirements.txt
(numpy, dnfile, pefile: wheels or pure Python, no compiler), in a virtual environment (the message when they're
missing says how). A normal build prints a line or two a step and ends with "built ..." (and "installed in ...");
the figures are in OUT/build-report.json. Ctrl+C stops it with one line and exit code 130 (any Ctrl+C after the
first is ignored while it stops; once the pack is installed, it says so), and the next run clears what's left.

Folders: a folder is only ever deleted or replaced if these tools made it (a work folder or a staging folder holds
a marker file, .dvrr-work, .dvrr-pack or .dvrr-install; a pack's Info.json says dv/dv) or it's empty, and the
marker (or Info.json) is deleted last, so a folder that can't be deleted whole is still known next time. All of
them are checked before the build starts: the work folder, OUT/dv and beside it .dv.building, .dv.old and
dv.failed, and with --install ModDev/dv and dv-install-staging beside ModDev. None may be a game folder or sit in
or around one, and neither OUT nor the work folder may sit in ModDev, where the game loads every folder. There must
be room: about 2 GB for the pack and the work folder, and 0.7 GB more where ModDev is with --install. One build at
a time in a folder: OUT and the work folder each hold a .dvrr-lock while a build runs, and a lock left by a build
that's gone is cleared (its steps end with it, however it ended: a job object on Windows, the parent-death signal
on Linux). --install is refused while Railroader runs. Each swap of a whole pack (the old one out, the new one in)
writes a marker file before its first move and removes it after its second; a swap cut off between the two is put
right by the next run before anything else, and an old copy left without the marker is only ever cleared. A
one-line error hides its traceback; DVRR_DEBUG=1 shows it.

The pipeline, one step after another (each a script under tools/, run with this Python):
  1. extract   tools/extract/stations.py, tracks.py, buildings.py: DV's yards, jobs rules, sign posts, track, switches,
               turntables, where its buildings stand
  2. graph     tools/track/convert.py: DV's Beziers refitted to Railroader segments (within 0.25 m sideways and
               0.05 m in height, in bores 1 m and 0.1 m), speed limits
  3. terrain   tools/terrain/dvterrain.py build: DV's 1,024 terrain tiles cached as one height array
  4. tables    tools/tables/extract.py, build.py: both games' car and cargo definitions, the refill tables
  5. pack      tools/dvpack/gen.py: Map.json, 1,089 terrain tiles, industries, signs, scripts; offline checks
  6. install   tools/dvpack/install.py, with --install only
"""
import sys

PY_MIN, PY_MAX, PY_TESTED = (3, 12), (3, 15), "3.15"


def python_ok(v=None):
    """None when this Python will do, else what to stop with: why, then how to get one that does and make .venv
    again with it, line by line."""
    v = tuple((v or sys.version_info)[:2])
    if PY_MIN <= v <= PY_MAX:
        return None
    this = "%d.%d" % v
    if v > PY_MAX:
        why = "Python %s is too new for this: it needs 3.12 to 3.15, the versions it was tested on." % this
    else:
        why = "Python %s is too old for this: it needs 3.12 to 3.15." % this
    if sys.platform == "win32":
        get = ("Get Python %s: Python's install manager from python.org (the big button), then `py install %s`; or "
               'the "Windows installer (64-bit)" from python.org/downloads/windows.' % (PY_TESTED, PY_TESTED))
        return remake_venv(why + " " + get + " Then remake .venv with it and build", ["py", "-" + PY_TESTED])
    uv = ["uv", "venv", "--clear", "--seed", "--python", PY_TESTED, ".venv"]
    py3 = shutil.which("python3") or ""
    if _same(py3, sys.executable) or _same(py3, getattr(sys, "_base_executable", None) or sys.executable):
        # python3 is this Python, so it can't make .venv
        return remake_venv(why + " Make .venv with Python %s through uv and build" % PY_TESTED, first=uv)
    return remake_venv(why + " Make .venv with Python 3.12 to 3.15: your distro's python3 (`python3 -m venv --clear "
                       ".venv`) if `python3 --version` says one of those, otherwise `%s`. Then" % quote(uv))


import argparse, glob, hashlib, json, os, re, shutil, subprocess, time  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(ROOT, "tools")
CONFIG = os.path.join(ROOT, "relay", "Scripts", "Config.json")
DV_APP, RR_APP = "588030", "1683150"
# The game versions these tools were made and checked against. Another Railroader version only warns. Another DV
# version stops unless --force: the extractors stop anyway when DV's data no longer reads, and the checks must pass.
MADE_FOR = {"dv": {"version": "99-build2702", "steamBuild": "20251481"},
            "rr": {"version": "0.6.3", "steamBuild": "26740326"}}
PACK = "dv"
# Room a build needs, in GB: the pack as it's built (0.65, the old one still there) with some to spare, the work
# folder (0.6), and the copy an install makes beside ModDev before it swaps it in.
ROOM_PACK, ROOM_WORK, ROOM_INSTALL = 1.3, 0.7, 0.7
PATH_OPTS = ("--dv", "--rr", "--out", "--work", "--moddev")
GIVEN = []          # the arguments this run was given, for the lines that say what to run next
VERBOSE = [False]


def say(*a):
    print(*a, flush=True)


def refuse(msg):
    raise SystemExit("refused: " + msg)


# ---------------------------------------------------------------------------------------------------- what to type

def quote(args):
    """Arguments as one types them: quoted where they hold a space."""
    if sys.platform == "win32":
        return subprocess.list2cmdline(args)
    import shlex
    return shlex.join(args)


def _same(a, b):
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def in_repo():
    """The player is in the repository's folder, where the lines that say what to type are typed."""
    return _same(os.getcwd(), ROOT)


def from_repo():
    return "" if in_repo() else " (typed in the folder %s)" % ROOT


def venv_python(venv=".venv"):
    """A virtual environment's Python as typed from the repository's folder: .venv\\Scripts\\python, .venv/bin/python."""
    return os.path.join(venv, "Scripts", "python") if sys.platform == "win32" else os.path.join(venv, "bin", "python")


def _on_path(exe):
    for name in ("python", "python3"):
        if _same(shutil.which(name) or "", exe):
            return name
    return None


def this_python():
    """This Python as typed from the repository's folder: .venv\\Scripts\\python when it's a virtual environment in
    it, its name when the system finds it by that, else its full path."""
    exe = sys.executable or "python"
    short = exe[:-4] if exe.lower().endswith(".exe") else exe
    try:
        rel = os.path.relpath(short, ROOT)
    except ValueError:      # another drive
        rel = ".."
    if not rel.startswith(".."):
        return rel
    if sys.prefix == sys.base_prefix:
        return _on_path(exe) or short
    return short


def base_python():
    """The Python a virtual environment is made with, as typed."""
    exe = getattr(sys, "_base_executable", None) or sys.executable or "python"
    return _on_path(exe) or (exe[:-4] if exe.lower().endswith(".exe") else exe)


def again(*more, python=None):
    """The line that runs build.py as this run was started, plus `more`: typed from the repository's folder, with
    this Python (or `python`), the arguments as they were given. Somewhere else, the folders given are made whole."""
    args = list(GIVEN)
    if not in_repo():
        whole = lambda p: os.path.abspath(os.path.expanduser(p))
        out, i = [], 0
        while i < len(args):
            opt, eq, val = args[i].partition("=")
            if args[i] in PATH_OPTS and i + 1 < len(args):
                out += [args[i], whole(args[i + 1])]
                i += 2
                continue
            out.append(opt + "=" + whole(val) if eq and opt in PATH_OPTS else args[i])
            i += 1
        args = out
    args += [m for m in more if m not in args]
    return quote([python or this_python(), "build.py"] + args)


def remake_venv(head, make=None, first=None):
    """`head`, then the lines that make .venv afresh with the Python typed as `make` (or the line `first`; neither:
    `head` says how), install the packages into it and run build.py with it as this run was started: typed one at
    a time in the repository's folder."""
    vpy = venv_python()
    first = first or (make + ["-m", "venv", "--clear", ".venv"] if make else None)
    lines = ([quote(first)] if first else []) + [quote([vpy, "-m", "pip", "install", "-r", "requirements.txt"]),
                                                 again(python=vpy)]
    tail = ""
    if sys.platform == "win32" and any(ln.startswith('"') for ln in lines):
        tail = "\n(In PowerShell, put & and a space in front of a line that starts with a quote.)"
    return "%s, one line at a time%s:\n    %s%s" % (head, "; in the folder %s" % ROOT if not in_repo() else "",
                                                  "\n    ".join(lines), tail)


if __name__ == "__main__" and python_ok():
    GIVEN[:] = sys.argv[1:]
    sys.exit(python_ok())       # before the tools below, which an older Python may not read

sys.path.insert(0, os.path.join(TOOLS, "dvpack"))
import folders  # noqa: E402  tools/dvpack/folders.py: the folder rules, Python's own modules only
import install as installer  # noqa: E402  tools/dvpack/install.py: its staging folder's name and checks


# ---------------------------------------------------------------------------------------------------- finding

steam_roots, steam_libraries, acf = folders.steam_roots, folders.steam_libraries, folders.steam_manifest


def data_folder(path, name):
    """<name>_Data under path, or path itself if it is one."""
    if path is None:
        return None
    path = os.path.normpath(os.path.expanduser(path))
    for cand in (path, os.path.join(path, name + "_Data"), os.path.dirname(path)):
        if os.path.basename(cand) == name + "_Data" and os.path.isdir(cand):
            return cand
        if os.path.isdir(os.path.join(cand, name + "_Data")):
            return os.path.join(cand, name + "_Data")
    return None


def find_game(given, app, folder, name):
    """(the game's <name>_Data folder, Steam build id or None). given: --dv / --rr, else the Steam libraries."""
    if given:
        d = data_folder(given, name)
        if d is None:
            opt, who = ("--dv", "DV's") if name == "DerailValley" else ("--rr", "Railroader's")
            if not os.path.exists(os.path.normpath(os.path.expanduser(given))):
                raise SystemExit("%s doesn't exist. %s wants %s install folder, the one with %s.exe."
                                 % (given, opt, who, name))
            raise SystemExit("No %s_Data in %s. %s wants the folder with %s.exe." % (name, given, opt, name))
        for lib in steam_libraries():
            m = acf(lib, app)
            if m and _same(os.path.join(lib, "steamapps", "common", m["installdir"] or folder), os.path.dirname(d)):
                return d, m["buildid"]
        return d, None
    for lib in steam_libraries():
        m = acf(lib, app)
        d = data_folder(os.path.join(lib, "steamapps", "common", (m or {}).get("installdir") or folder), name)
        if d:
            return d, (m or {}).get("buildid")
    raise SystemExit("%s not found in any Steam library (%s). Pass its folder with %s PATH."
                     % (folder, ", ".join(steam_libraries()) or "no Steam found", "--dv" if app == DV_APP else "--rr"))


def need(d, rels, what):
    miss = [r for r in rels if not glob.glob(os.path.join(glob.escape(d), r))]
    if miss:
        raise SystemExit("%s at %s lacks %s: is this a full install?" % (what, d, ", ".join(miss)))


def unity_version(data):
    """PlayerSettings.bundleVersion from globalgamemanagers (the game's own version string), or None."""
    sys.path.insert(0, os.path.join(TOOLS, "extract"))
    try:
        import dvassets   # tools/extract/dvassets.py: its Unity file reader, Python's own modules only
        for o in dvassets.load(os.path.join(data, "globalgamemanagers")).objects:
            if o.type.name == "PlayerSettings":
                return bundle_version(o.get_raw_data())
    except Exception:
        return None
    finally:
        sys.path.remove(os.path.join(TOOLS, "extract"))
    return None


def bundle_version(raw):
    """bundleVersion out of PlayerSettings' raw bytes (the games hold no type trees): the last of the strings Unity
    writes back to back after macAppStoreCategory ("public.app-category...") and the fixed-size fields behind it.
    Unity 2019.4 (DV) writes bundleVersion alone there; 2022 and later (Railroader's Unity 6) write
    visionOSBundleVersion and tvOSBundleVersion before it. None if there's no such string."""
    def string_at(p):   # (the string, where the next field starts) if a length-prefixed string starts at p
        n = int.from_bytes(raw[p:p + 4], "little") if p + 4 <= len(raw) else 0
        text = raw[p + 4:p + 4 + n]
        if 1 <= n <= 64 and len(text) == n and all(32 <= c < 127 for c in text):
            return text.decode(), (p + 4 + n + 3) // 4 * 4
        return None
    k = raw.find(b"public.app-category.")
    if k < 4 or k % 4 or not string_at(k - 4):
        return None
    p = string_at(k - 4)[1]
    while p < len(raw) and not string_at(p):
        p += 4
    run = []
    while string_at(p):
        text, p = string_at(p)
        run.append(text)
    return run[-1] if run else None


documents = folders.documents


def default_moddev(rr_data):
    """Railroader's own ModDev folder, from its Railroader_Data folder: Documents\\Railroader\\ModDev on Windows,
    the one in the game's Proton prefix on Linux (folders.rr_moddev)."""
    return folders.rr_moddev(os.path.dirname(rr_data))


# ---------------------------------------------------------------------------------------------------- running

def step(key, label, args, env, times, total, failed=None, codes=None):
    """Run one step with this Python: `label` is what the player reads, `key` its name in build-report.json. A
    non-zero exit stops the build with `failed` (or codes[exit]). The step runs in its own process group, so Ctrl+C
    reaches only build.py, which ends the step and all it started; its output is unbuffered, so it stays in order
    with build.py's own when both go to a file."""
    say("[%d/%d] %s" % (len(times) + 1, total, label))
    if VERBOSE[0]:
        say("      " + " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) and a.startswith(ROOT) else a for a in args))
    t0 = time.time()
    # -I: only this Python's own packages, whatever the environment says. -X utf8: a step's output and files stay
    # UTF-8 whatever the console's code page, so a folder name outside it (Cyrillic, say) still prints.
    own = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"process_group": 0}
    own.update(folders.dies_with_me())      # Linux: the step ends if build.py does (the terminal closed, say)
    proc = subprocess.Popen([sys.executable, "-I", "-u", "-X", "utf8"] + args, cwd=ROOT, env=env,
                            stdin=subprocess.DEVNULL, **own)
    try:
        while True:
            try:
                code = proc.wait(timeout=0.2)      # in short waits: one long wait doesn't hear Ctrl+C on Windows
                break
            except subprocess.TimeoutExpired:
                pass
    except BaseException:
        folders.stopping()      # Ctrl+C is ignored from here on: nothing can cut the stop short
        folders.kill_tree(proc)     # the step and every process it started: the terrain workers, --check's twin
        raise
    times[key] = round(time.time() - t0, 1)
    if code != 0:
        why = (codes or {}).get(code) or failed or "nothing was installed"
        raise SystemExit("stopped: step %d failed (the lines above say why); %s" % (len(times), why))
    if VERBOSE[0]:
        say("      %.0f s" % times[key])


def tree_files(root):
    """{path under root, with /: (sha256, bytes)} for every file."""
    out = {}
    for dp, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(dp, f)
            with open(p, "rb") as fh:
                b = fh.read()
            out[os.path.relpath(p, root).replace("\\", "/")] = (hashlib.sha256(b).digest(), len(b))
    return out


def digest_of(files):
    """sha256 over every file's path and sha256, in path order: gen.py's report digest."""
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode() + b"\0" + files[rel][0])
    return h.hexdigest()


def as_written(pack, report):
    """The pack on disk is the one the pack step wrote: its files counted and hashed again, against the count and
    digest in the step's own report. Returns (that report, tree_files(pack)); stops if they differ."""
    gen = {}
    try:
        with open(report, encoding="utf-8") as fh:
            gen = json.load(fh)
    except (OSError, ValueError):
        pass
    files = tree_files(pack)
    if gen.get("files") != len(files) or gen.get("digest") != digest_of(files):
        raise SystemExit("stopped: %s isn't what the pack step wrote (%d files there, %s written%s): something else "
                         "changed it during the build, another build or a sync program. Nothing was installed. Run "
                         "again." % (pack, len(files), gen.get("files", "an unknown number"),
                                     "" if gen.get("files") != len(files) else ", and their contents differ"))
    return gen, files


def _no_constant(c):
    raise ValueError("%s isn't JSON" % c)


def read_config(path=CONFIG):
    """relay/Scripts/Config.json as a dict, read as UTF-8 with or without a BOM; one clear line if it won't do."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        raise SystemExit("can't read %s: %s" % (path, e.strerror or e))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SystemExit("%s isn't UTF-8 text: save it as UTF-8 and run again" % path)
    try:
        cfg = json.loads(text, parse_constant=_no_constant)
    except json.JSONDecodeError as e:
        raise SystemExit("%s isn't valid JSON (line %d, column %d: %s): fix it and run again"
                         % (path, e.lineno, e.colno, e.msg))
    except ValueError as e:
        raise SystemExit("%s isn't valid JSON (%s): fix it and run again" % (path, e))
    if not isinstance(cfg, dict):
        raise SystemExit("%s must hold one JSON object, { ... }, not a %s" % (path, type(cfg).__name__))
    return cfg, text


def read_priority():
    """tools/track/priority.json, checked now rather than four steps in: one clear line if it won't do."""
    sys.path.insert(0, os.path.join(TOOLS, "track"))
    try:
        import priority   # tools/track/priority.py: Python's own modules only
    finally:
        sys.path.remove(os.path.join(TOOLS, "track"))
    return priority.load()


def strip_test_block(path):
    """Drop Config.json's "test" block from the built pack: it's only for testing, and Main.rl's defaults cover it.
    The rest of the file stays as written (its line endings too), saved as UTF-8 without a BOM. Laid out so that
    the block can't be cut out cleanly, the file is written out fresh."""
    cfg, text = read_config(path)
    if "test" in cfg:
        want = {k: v for k, v in cfg.items() if k != "test"}
        block = r'"test"\s*:\s*\{[^{}]*\}'
        for pat, sub in ((r',(\r?\n)[ \t]*' + block + r'(\r?\n)\}', r"\2}"),                 # the last key
                         (r'(\r?\n)[ \t]*' + block + r'[ \t]*,[ \t]*(?=\r?\n)', ""),        # a key on its own line
                         (r',\s*' + block, ""), (block + r'\s*,', "")):                       # anywhere else
            cut = re.sub(pat, sub, text, count=1)
            try:
                if cut != text and json.loads(cut) == want:
                    text = cut
                    break
            except ValueError:
                pass
        else:
            text = json.dumps(want, indent=2) + "\n"
    with open(path, "wb") as fh:
        fh.write(text.encode("utf-8"))


IMPORT_CHECK = """import json
miss = []
for m in ("numpy", "dnfile"):
    try:
        __import__(m)
    except Exception as e:
        root = e
        while root.__cause__ or root.__context__:
            root = root.__cause__ or root.__context__
        text = " ".join(str(root).split())[:160]
        gone = isinstance(e, ModuleNotFoundError) and e.name == m   # not there at all, rather than broken
        miss.append([m, "%s: %s" % (type(root).__name__, text), not gone])
print(json.dumps(miss))
"""


def missing_packages(isolated, exe=None):
    """[[package, why, broken]] a Python (this one) can't import, run as the steps run (-I) or not; None if the
    check didn't run. broken: it's there but doesn't import (its deepest error is `why`), as when .venv was made
    again over one from another Python version without --clear and pip found it already installed."""
    flags = ["-I", "-X", "utf8"] if isolated else ["-X", "utf8"]
    try:
        r = subprocess.run([exe or sys.executable] + flags + ["-c", IMPORT_CHECK], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", cwd=ROOT, timeout=300, stdin=subprocess.DEVNULL)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def python_version_of(exe):
    """(major, minor) of the Python at exe, or None if it doesn't run."""
    try:
        r = subprocess.run([exe, "-I", "-c", "import sys; print('%d %d' % sys.version_info[:2])"], capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL)
        major, minor = r.stdout.split()
        return int(major), int(minor)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def need_packages():
    """Stop, saying what to type, when a package from requirements.txt doesn't import the way every step runs (this
    Python's own packages only). The lines are typed from the repository's folder, name its .venv by its relative
    path, and end with build.py and the arguments this run was given. A .venv whose Python won't do (too new, too old,
    or one that no longer runs), or whose packages are there but broken, is made again with this Python (--clear)
    rather than installed into."""
    missing = missing_packages(True)
    if missing == []:
        return
    names = ", ".join(m[0] for m in missing) if missing else "numpy, dnfile (the check didn't run)"
    vpy = venv_python()
    vexe = os.path.join(ROOT, vpy + (".exe" if sys.platform == "win32" else ""))
    seen = missing_packages(False)
    why = ""
    if missing and seen is not None and {m[0] for m in seen} < {m[0] for m in missing}:
        why = ("They're installed for your user account or through PYTHONPATH, which the build's steps leave out; "
               "a `pip install --user` doesn't count. ")
    elif missing:
        why = "".join("%s is there but doesn't import (%s). " % (m[0], m[1]) if m[2] else "" for m in missing)
    broken = bool(missing) and any(m[2] for m in missing)
    pip = ["-m", "pip", "install", "-r", "requirements.txt"]
    elsewhere = sys.prefix != sys.base_prefix and not _same(sys.executable, vexe)   # in some other virtual env
    other = os.path.lexists(vexe) and not _same(sys.executable, vexe)     # a .venv that isn't this Python (or a
    #                                                                       link to one that's gone: Linux)
    venv_v = python_version_of(vexe) if other and not elsewhere else None
    if elsewhere:
        how = "Install them into this virtual environment, then run build.py again"
        lines = [quote([this_python()] + pip + (["--force-reinstall"] if broken else [])), again()]
    elif broken and _same(sys.executable, vexe):
        raise SystemExit(remake_venv("this Python (%s) lacks %s, which build.py needs. %sMost likely .venv was made "
                                     "again over one from another Python version, which keeps the old packages. "
                                     "Remake it clean and build" % (sys.executable, names, why), [base_python()]))
    elif other and (venv_v is None or not PY_MIN <= venv_v <= PY_MAX):
        if venv_v is None:
            said = "doesn't run (the Python it was made with may be gone)"
        elif venv_v > PY_MAX:
            said = "was made with Python %d.%d, which is too new for this" % venv_v
        else:
            said = "was made with Python %d.%d, which is too old for this" % venv_v
        raise SystemExit(remake_venv("this Python (%s) lacks %s, which build.py needs, and the virtual environment in "
                                     ".venv %s. Remake .venv with this Python and build"
                                     % (sys.executable, names, said), [base_python()]))
    elif other and (vmiss := missing_packages(True, vexe)) == []:
        how = "The virtual environment in .venv has them: run build.py with its Python"
        lines = [again(python=vpy)]
    elif other and vmiss and any(m[2] for m in vmiss):
        bad = [m[0] for m in vmiss if m[2]]
        raise SystemExit(remake_venv("this Python (%s) lacks %s, which build.py needs, and in the virtual environment "
                                     "in .venv %s %s there but doesn't import (most likely left from another Python "
                                     "version). Remake .venv clean with this Python and build"
                                     % (sys.executable, names, " and ".join(bad), "is" if len(bad) == 1 else "are"),
                                     [base_python()]))
    elif os.path.isfile(vexe):
        how = "Install them into the virtual environment in .venv and run build.py with its Python"
        lines = [quote([vpy] + pip), again(python=vpy)]
    else:
        how = "Make a virtual environment for them and run build.py with its Python"
        lines = [quote([base_python(), "-m", "venv", ".venv"]), quote([vpy] + pip), again(python=vpy)]
    tail = ""
    if sys.platform == "win32" and any(ln.startswith('"') for ln in lines):
        tail = "\n(In PowerShell, put & and a space in front of a line that starts with a quote.)"
    raise SystemExit("this Python (%s) lacks %s, which build.py needs. %s%s%s:\n    %s%s"
                     % (sys.executable, names, why, how,
                        "" if in_repo() else "; in the folder %s" % ROOT, "\n    ".join(lines), tail))


# ---------------------------------------------------------------------------------------------------- folders

def full(p):
    """p as an absolute path with links resolved, as every folder is compared and passed on. A path Windows only
    reaches by a volume's id or as a device (\\\\?\\Volume{...}, NUL) is refused: the folder rules compare paths
    by drive letter or share."""
    how = "give the folder by its drive letter (a \\\\?\\Volume{...} or device path isn't handled)"
    p = os.path.expanduser(p)
    if folders.unhandled_path(p):
        refuse("%s: %s" % (p, how))
    if sys.platform == "win32":
        p = folders.strip_prefix(p)
    q = os.path.realpath(os.path.abspath(p))
    if folders.unhandled_path(q):
        refuse("%s is %s: %s" % (p, q, how))
    return q


def refuse_overlaps(common, out, pack, work, moddevs, games, install, stage=None):
    """No output, work or ModDev folder in or around a game folder; output and work never in a ModDev folder (the
    one given and the game's own: Railroader loads every folder in there, a failed pack too), install or not; with
    --install also not around it nor the install's staging folder; and the work folder clear of the pack's own.
    moddevs: the ModDev folder to install into, then any other to keep out of (or the one folder alone)."""
    moddevs = [moddevs] if isinstance(moddevs, str) else list(moddevs)
    moddev = moddevs[0]
    for p, what in ((out, "output folder (--out)"), (work, "work folder (--work)")):
        for g, label in games:
            if folders.overlap(p, g):
                refuse("the %s %s overlaps %s's folder %s" % (what, p, label, g))
        for q in moddevs:
            if folders.within(p, q):
                refuse("the %s %s is or sits in the ModDev folder %s, where Railroader loads every folder as a mod. "
                       "Pick another." % (what, p, q))
        if install:
            for q, qwhat in ((moddev, "the ModDev folder"), (stage, "the install's staging folder")):
                if q and folders.overlap(p, q):
                    refuse("the %s %s overlaps %s %s" % (what, p, qwhat, q))
    for q in (pack,) + tuple(common.pack_staging(pack)):
        if folders.overlap(work, q):
            refuse("the work folder %s overlaps the pack's folder %s" % (work, q))
    if install:
        for g, label in games:
            for q, qwhat in ((moddev, "ModDev folder"), (stage, "install's staging folder")):
                if q and folders.overlap(q, g):
                    refuse("the %s %s overlaps %s's folder %s" % (qwhat, q, label, g))


def preflight_pack(common, pack):
    """OUT/dv and gen.py's folders beside it: each missing, empty or ours."""
    ident = "dv/" + PACK
    if common.folder_state(pack, ident=ident) == "foreign":
        refuse("%s is already there and this didn't make it (%s). Move it, or pick another --out."
               % (pack, folders.not_ours(pack, ident=ident)))
    for p in common.pack_staging(pack):
        if common.folder_state(p, ident=ident, mark=common.PACK_MARK) == "foreign":
            refuse("%s is in the way and this didn't make it (%s). Move it, or pick another --out."
                   % (p, folders.not_ours(p, ident=ident)))


def cant_write(folder):
    """Why a file can't be made in folder (and removed again), or None when it can: tried, not guessed."""
    p = os.path.join(folder, ".dvrr-probe-%d" % os.getpid())
    try:
        os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        os.remove(p)
        return None
    except OSError as e:
        try:
            os.remove(p)
        except OSError:
            pass
        return e.strerror or str(e)


def check_moddev(moddev, replace_foreign):
    """Before the build and again before installing: --install will be able to write ModDev/dv (a file is made and
    removed in ModDev, or where ModDev will be made, and beside it where the staging folder goes), won't replace a
    folder this didn't make (unless --replace-foreign), and its staging folder is free. A pack an install that was
    cut off left in the staging folder is moved back first. Returns notes to print."""
    up = os.path.dirname(moddev)
    if up == moddev:
        refuse("--moddev %s is a drive's root; the install works in a folder beside ModDev, so it can't be one" % moddev)
    if os.path.lexists(moddev) and not os.path.isdir(moddev):
        refuse("%s is a file, not a folder: pass Railroader's ModDev folder with --moddev DIR" % moddev)
    if not os.path.isdir(moddev) and not os.path.isdir(up):
        refuse("there's no %s: start Railroader once so it makes its folder, or pass --moddev DIR" % up)
    for d in ([moddev] if os.path.isdir(moddev) else []) + [up]:
        why = cant_write(d)
        if why:
            refuse("can't write in %s (%s), and --install has to. Build without --install and copy the pack in "
                   "yourself, or pass another --moddev DIR." % (d, why))
    dst, stage = os.path.join(moddev, PACK), installer.staging_dir(moddev, PACK)
    notes = []
    try:
        if folders.folder_state(stage, mark=folders.STAGE_MARK) != "foreign" and installer.cut_off(dst, stage):
            held = installer.lock_stage(stage)
            try:
                back = installer.recover(dst, stage)
            finally:
                folders.drop_lock(held)
            if back:
                notes.append(back)
        installer.preflight(moddev, PACK, replace_foreign)
    except installer.Stop as e:
        raise SystemExit(str(e))
    return notes


def game_open(moddev, own_moddev):
    """Railroader is running and --install would write into the ModDev folder it reads (another folder given with
    --moddev is nobody's business)."""
    return folders.overlap(moddev, own_moddev) and bool(installer.game_running(0))


def tree_bytes(path):
    n = 0
    for dp, _, fs in os.walk(path):
        for f in fs:
            try:
                n += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
    return n


def check_space(wants):
    """wants: (folder, GB it will take, what for, folders of ours there that go first). Refuse when a drive hasn't
    the room for all that lands on it."""
    drives = {}
    for folder, gb, what, ours in wants:
        base = folder
        while not os.path.isdir(base) and os.path.dirname(base) != base:
            base = os.path.dirname(base)
        try:
            key, free = os.stat(base).st_dev, shutil.disk_usage(base).free
        except OSError:
            continue        # a folder that can't be made says so itself, next
        d = drives.setdefault(key, {"free": free, "need": 0.0, "what": [], "at": base})
        d["need"] += gb
        d["what"].append("%s %.1f GB" % (what, gb))
        d["free"] += sum(tree_bytes(p) for p in ours)
    for d in drives.values():
        if d["free"] < d["need"] * 1e9:
            drive = os.path.splitdrive(d["at"])[0].rstrip(":")
            refuse("not enough room on %s: needs about %.1f GB (%s), %.1f GB free. Free some up or pick another "
                   "folder; --skip-space-check builds anyway."
                   % ("drive " + drive if drive else "the disk under " + d["at"], d["need"], ", ".join(d["what"]),
                      d["free"] / 1e9))


def lock(folder, what):
    """One build at a time in a folder: refuse while another that's still running holds it."""
    try:
        return folders.take_lock(folder)
    except folders.Busy as b:
        if b.unknown:
            refuse("the %s %s is busy, or holds a stale lock from a process %s won't show (process %s, since %s). If "
                   "no build is running, delete %s." % (what, folder, "Windows" if sys.platform == "win32" else
                                                        "the system", b.pid, b.since or "?", b.path))
        refuse("another build is using the %s %s (%s). Wait for it, or pick another folder. If none is running, "
               "delete %s." % (what, folder, b.who(), b.path))
    except OSError as e:
        raise SystemExit("can't write in the %s %s (%s): pick another" % (what, folder, e.strerror or e))


def make_out(out):
    try:
        os.makedirs(out, exist_ok=True)
    except OSError as e:
        raise SystemExit("can't make the output folder %s (%s): pick another with --out" % (out, e.strerror or e))
    lock(out, "output folder")


WORK_FOREIGN = ("the work folder %s already holds files this didn't put there (no %s in it). Empty it, or pick "
                "another with --work.")


def make_work(common, work):
    """The work folder, empty but for its marker and this build's lock: an old one is emptied only if these tools
    made it. The marker goes in first (an empty folder becomes ours), then the lock, and only then is it cleared."""
    st = common.folder_state(work, mark=common.WORK_MARK)
    if st == "foreign":
        refuse(WORK_FOREIGN % (work, common.WORK_MARK))
    try:
        os.makedirs(work, exist_ok=True)
        if st != "ours":
            with open(os.path.join(work, common.WORK_MARK), "w", encoding="utf-8") as fh:
                fh.write("Made by build.py for its extracted data; build.py deletes this folder after a good build.\n")
    except OSError as e:
        raise SystemExit("can't make the work folder %s (%s): pick another with --work" % (work, e.strerror or e))
    lock(work, "work folder")
    try:
        common.clear_owned(work, keep=(common.WORK_MARK, common.LOCK))
    except common.Leftover as e:
        raise SystemExit("couldn't clear the work folder %s left by an earlier build (%s)%s. It keeps its %s, so the "
                         "next build clears it." % (
                             work, folders.why(e.cause, work), "; a program has a file in it open, maybe an earlier "
                             "build's step that's still running" if e.locked else "", common.WORK_MARK))


def remove_work(common, work):
    """After a good build: the work folder, its marker last. One line, not a failure, if part of it stays."""
    if common.folder_state(work, mark=common.WORK_MARK) != "ours":
        return None
    try:
        common.remove_owned(work)
    except common.Leftover as e:
        return ("note: couldn't remove the work folder %s (%s); it keeps its %s, so the next build clears it"
                % (work, folders.why(e.cause, work), common.WORK_MARK))
    return None


def pack_back(common, pack, same_run=False):
    """A pack swap cut off between its two moves (its marker still beside the pack) left OUT/dv missing and the old
    pack beside it: move it back now, not four steps in. Returns a note or None. same_run: the pack step this run
    started was stopped (Ctrl+C), which the note says."""
    old = common.pack_staging(pack)[1]
    if common.folder_state(old, ident="dv/" + PACK) != "ours":
        return None
    try:
        if not folders.put_back(pack, old, folders.pack_swap_mark(pack)):
            return None
    except OSError as e:
        raise SystemExit("%s is missing and the pack %s moved aside is in %s; it couldn't be moved back (%s). Nothing "
                         "was deleted: move it back yourself, or run again."
                         % (pack, "the stopped build" if same_run else "an earlier build", old, folders.why(e)))
    if same_run:
        return "the build was stopped part way; the old pack is back in %s" % pack
    return "note: an earlier build was cut off part way; the pack it had moved aside is back in %s" % pack


def same_tree(path, files):
    """path holds exactly `files` (tree_files' form): every path and size compared first, the bytes only if those
    agree. So Ctrl+C during the install can tell whether the built pack is what's in ModDev now."""
    sizes = {}
    try:
        for dp, _, fs in os.walk(path):
            for f in fs:
                p = os.path.join(dp, f)
                sizes[os.path.relpath(p, path).replace("\\", "/")] = os.path.getsize(p)
        return sizes == {k: v[1] for k, v in files.items()} and tree_files(path) == files
    except OSError:
        return False


def stopped_done(done, left):
    """Ctrl+C once the build's work was done (the pack built, or installed): say so, and what's left for the next run
    to clear. done: "built <pack>" or "installed in <ModDev/dv>"."""
    folders.stopping()
    say(done)
    left = [p for p in left if p and os.path.lexists(p)]
    folders.fail("stopped while cleaning up%s" % ("; the next run clears %s" % " and ".join(left) if left else ""), 130)


# ---------------------------------------------------------------------------------------------------- main

def parser():
    ap = argparse.ArgumentParser(
        prog=venv_python() + " build.py", allow_abbrev=False,
        description="Builds the Derail Valley map for Railroader from your own copies of both games.",
        epilog="Both games are only read. A folder is only deleted or replaced if this made it. Ctrl+C stops the "
               "build, and the next run cleans up after it.")
    ap.add_argument("--install", action="store_true", help="copy the built pack into Railroader's ModDev folder")
    ap.add_argument("--dv", metavar="PATH", help="Derail Valley's folder, if Steam can't find it")
    ap.add_argument("--rr", metavar="PATH", help="Railroader's folder, if Steam can't find it")
    ap.add_argument("--out", metavar="OUT", default=os.path.join(ROOT, "output"),
                    help="where the pack goes, as OUT%sdv (default: output)" % os.sep)
    ap.add_argument("--work", metavar="DIR", help="where the extracted data goes (default: OUT%swork)" % os.sep)
    ap.add_argument("--keep-work", action="store_true", help="keep the extracted data (about 0.6 GB)")
    ap.add_argument("--moddev", metavar="DIR",
                    help="the ModDev folder --install copies into (default: the one Railroader reads: "
                         "Documents\\Railroader\\ModDev on Windows, the one in its Proton prefix on Linux)")
    ap.add_argument("--jobs", metavar="N", type=int,
                    help="terrain worker processes, 1 to 32 (default: picked from CPUs and free RAM)")
    ap.add_argument("--check", action="store_true", help="build the pack twice and compare the two (slower)")
    ap.add_argument("--force", action="store_true", help="build for a Derail Valley version this wasn't made for")
    ap.add_argument("--replace-foreign", action="store_true",
                    help="with --install: overwrite a ModDev%sdv this didn't make" % os.sep)
    ap.add_argument("--skip-space-check", action="store_true", help="build even if a drive looks too full")
    ap.add_argument("--verbose", action="store_true", help="show each step's command and all its figures")
    return ap


def main(argv=None):
    # Redirected to a file, all of it UTF-8, as the steps write (-X utf8); on a console, whatever it can't show escaped
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream.isatty():
                stream.reconfigure(errors="backslashreplace")
            else:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, ValueError, OSError):
            pass
    GIVEN[:] = list(sys.argv[1:] if argv is None else argv)
    if python_ok():
        raise SystemExit(python_ok())
    a = parser().parse_args(argv)
    VERBOSE[0] = a.verbose
    if a.replace_foreign and not a.install:
        raise SystemExit("--replace-foreign only applies with --install")
    if a.jobs is not None and a.jobs < 1:
        raise SystemExit("--jobs must be 1 or more")
    read_config()                   # relay/Scripts/Config.json and tools/track/priority.json: one clear line now,
    read_priority()                 # not a failed step later
    need_packages()
    import common   # tools/dvpack/common.py: folder rules, worker count
    for k in ("dv", "rr", "out", "work", "moddev"):
        if getattr(a, k):
            setattr(a, k, full(getattr(a, k)))
    t_all = time.time()
    dv, dv_build = find_game(a.dv, DV_APP, "Derail Valley", "DerailValley")
    rr, rr_build = find_game(a.rr, RR_APP, "Railroader", "Railroader")
    own_moddev = full(default_moddev(rr))   # from the path as found: steamapps/common/Railroader may be a link
    dv, rr = full(dv), full(rr)
    need(dv, ["level520", "level521", "globalgamemanagers.assets", "resources.assets", "Managed/DV.ThingTypes.dll",
              "Managed/DV.SignPlacer.dll", "StreamingAssets/w3/WorldHeight.hmap", "StreamingAssets/w3/terraindata_1023"],
         "Derail Valley")
    rr_sa = os.path.join(rr, "StreamingAssets")
    need(rr_sa, ["AssetPacks/*/Definitions.json", "AssetPacksCore/loads/Definitions.json"], "Railroader")
    # ---- every folder settled and checked before the build starts
    out = a.out
    pack = os.path.join(out, PACK)
    work = a.work or os.path.join(out, "work")
    moddev = a.moddev or own_moddev
    stage = installer.staging_dir(moddev, PACK)
    games = ((os.path.dirname(dv), "Derail Valley"), (os.path.dirname(rr), "Railroader"))
    refuse_overlaps(common, out, pack, work, [moddev] + ([own_moddev] if own_moddev != moddev else []), games,
                    a.install, stage)
    preflight_pack(common, pack)
    if common.folder_state(work, mark=common.WORK_MARK) == "foreign":
        refuse(WORK_FOREIGN % (work, common.WORK_MARK))
    if a.install:
        if game_open(moddev, own_moddev):
            refuse("Railroader is running, and --install replaces a folder it has open. Close it and run again, or "
                   "build without --install and copy %s into %s yourself once it's closed." % (pack, moddev))
        for n in check_moddev(moddev, a.replace_foreign):
            say(n)
    if not a.skip_space_check:
        ident = "dv/" + PACK
        mine = lambda p, **kw: [p] if common.folder_state(p, **kw) == "ours" else []
        building, old, _ = common.pack_staging(pack)
        wants = [(out, ROOM_PACK, "the pack", mine(building, ident=ident, mark=common.PACK_MARK)
                  + (mine(old, ident=ident, mark=common.PACK_MARK) if os.path.lexists(pack) else [])),
                 (work, ROOM_WORK, "the work folder", mine(work, mark=common.WORK_MARK))]
        if a.install:
            wants.append((moddev, ROOM_INSTALL, "the copy in ModDev", mine(stage, mark=folders.STAGE_MARK)))
        check_space(wants)
    # ---- versions
    found = {"dv": {"data": dv, "version": unity_version(dv), "steamBuild": dv_build},
             "rr": {"data": rr, "version": unity_version(rr), "steamBuild": rr_build}}
    say("Derail Valley: %s (version %s, Steam build %s)" % (dv, found["dv"]["version"] or "unreadable", dv_build or "unknown"))
    say("Railroader:    %s (version %s, Steam build %s)" % (rr, found["rr"]["version"] or "unreadable", rr_build or "unknown"))
    dv_off = None
    for g, label in (("dv", "Derail Valley"), ("rr", "Railroader")):
        f, m = found[g], MADE_FOR[g]
        then = ". Building anyway." if g == "rr" or a.force else ""
        if not f["version"]:
            say("WARNING: %s's version can't be read from its globalgamemanagers; this was made for %s%s"
                % (label, m["version"], then))
            dv_off = dv_off or (g == "dv" and "can't be read")
        elif f["version"] != m["version"]:
            say("WARNING: %s is version %s; this was made for %s%s" % (label, f["version"], m["version"], then))
            dv_off = dv_off or (g == "dv" and "differs")
        elif f["steamBuild"] and f["steamBuild"] != m["steamBuild"]:
            say("note: %s's Steam build is %s (made for %s), same version %s"
                % (label, f["steamBuild"], m["steamBuild"], f["version"]))
    if dv_off and not a.force:
        raise SystemExit("stopped: Derail Valley's version %s. To try anyway, add --force%s:\n    %s\nThe extractors "
                         "stop if DV's data no longer reads, and the pack's own checks must pass."
                         % (dv_off, from_repo(), again("--force")))
    jobs = common.check_jobs(a.jobs) or common.default_jobs()
    if a.jobs:
        why = ""
    else:   # what default_jobs went by: half the CPUs (at most 8), one a GB of the free RAM past about 1 GB
        ram = common.free_ram_gb()
        why = " (%d CPUs%s; --jobs N to change)" % (os.cpu_count() or 2, "" if ram is None else ", %.1f GB RAM free" % ram)
    say("Python %s, %d terrain worker%s%s" % (sys.version.split()[0], jobs, "" if jobs == 1 else "s", why))
    folders.end_children_with_me()      # a step never outlives this process, so never the locks it takes next
    make_out(out)
    make_work(common, work)
    back = pack_back(common, pack)
    if back:
        say(back)
    env = dict(os.environ, DV_DATA=dv, RR_DATA=rr_sa, DVRR_WORK=work, DVRR_STEP="1")
    # DVRR_WATER turns on water.py's river strips, which are off for players, so it isn't taken from the shell
    for k in ("PYTHONPATH", "DVRR_DV_FORCED", "DVRR_QUIET", "DVRR_WATER"):
        env.pop(k, None)
    if not a.verbose:
        env["DVRR_QUIET"] = "1"       # a line or two a step; the figures are in build-report.json
    if dv_off:
        env["DVRR_DV_FORCED"] = "1"   # --force past DV's version: the extractors warn where they'd stop
    times, total = {}, 9 if a.install else 8
    T = lambda *p: os.path.join(TOOLS, *p)
    say("")
    step("extract yards and signs", "Reading Derail Valley's yards and signs", [T("extract", "stations.py")], env,
         times, total)
    step("extract track", "Reading Derail Valley's track", [T("extract", "tracks.py")], env, times, total)
    step("extract buildings", "Reading where Derail Valley's buildings stand", [T("extract", "buildings.py")], env,
         times, total)
    step("graph", "Refitting the track for Railroader", [T("track", "convert.py")], env, times, total)
    step("terrain cache", "Reading Derail Valley's terrain", [T("terrain", "dvterrain.py"), "build"], env, times, total)
    step("tables: game definitions", "Reading both games' cars and loads", [T("tables", "extract.py")], env, times,
         total)
    step("tables", "Building the freight tables", [T("tables", "build.py")], env, times, total)
    try:
        step("pack", "Building the map pack (terrain, track, signs, scripts) and checking it%s"
             % (", twice to compare (--check)" if a.check else ""),
             [T("dvpack", "gen.py"), "--yards", "all", "--name", PACK, "--tables", os.path.join(work, "Tables.json"),
              "--out", pack, "--jobs", str(jobs)] + (["--check"] if a.check else []), env, times, total,
             failed="nothing was installed, and %s is as it was" % pack)
    except KeyboardInterrupt:
        try:            # stopped between the pack's two moves: the old pack goes back now, not next time
            back = pack_back(common, pack, same_run=True)
            if back:
                say(back)
        except SystemExit as e:
            say(str(e))
        raise
    gen, files = as_written(pack, os.path.join(work, "reports", PACK + "-report.json"))
    cfg_rel = "Scripts/Config.json"
    strip_test_block(os.path.join(pack, "Scripts", "Config.json"))
    with open(os.path.join(pack, "Scripts", "Config.json"), "rb") as fh:
        b = fh.read()
    files[cfg_rel] = (hashlib.sha256(b).digest(), len(b))
    digest, n, size = digest_of(files), len(files), sum(v[1] for v in files.values())
    report = {"pack": pack, "files": n, "bytes": size, "sha256OfTree": digest, "games": found, "madeFor": MADE_FOR,
              "seconds": times, "totalSeconds": round(time.time() - t_all, 1), "jobs": jobs,
              "python": sys.version.split()[0]}
    if "checks" in gen:
        report["genReport"] = gen["checks"]
    notes, kept_work = [], []
    replaced = False
    if a.install:
        dst = os.path.join(moddev, PACK)
        kept = "the built pack is in %s" % pack
        by_hand = "copy %s into %s yourself" % (pack, moddev)
        if game_open(moddev, own_moddev):
            raise SystemExit("built %s, but not installed: Railroader is running. Close Railroader, then run again, "
                             "or %s." % (pack, by_hand))
        try:
            for n_ in check_moddev(moddev, a.replace_foreign):   # again: it may have changed during the build
                say(n_)
        except SystemExit as e:
            raise SystemExit("built %s, but not installed. %s" % (pack, e))
        try:
            os.makedirs(moddev, exist_ok=True)
        except OSError as e:
            raise SystemExit("built %s, but not installed: can't make %s (%s). Make it, then run again, or %s."
                             % (pack, moddev, e.strerror or e, by_hand))
        ires = os.path.join(work, "reports", "install.json")
        try:
            step("install", "Installing into %s" % moddev,
                 [T("dvpack", "install.py"), "--install", "--name", PACK, "--from", pack, "--moddev", moddev,
                  "--report", ires] + (["--replace-foreign"] if a.replace_foreign else []), env, times, total,
                 failed=kept,
                 codes={1: "%s was left as it was; %s" % (dst, kept),
                        2: "nothing in ModDev was changed; %s" % kept,
                        3: "%s couldn't be put back: the line above says where the old copy is, and the next run "
                           "puts it back first; %s" % (dst, kept)})
        except KeyboardInterrupt:
            try:        # stopped between the install's two moves: the old pack goes back now, not next time
                back = installer.recover(dst, stage, same_run=True)
            except (installer.Stop, OSError) as e:
                say(str(e))
                raise KeyboardInterrupt
            if back:
                say(back)
            elif os.path.lexists(dst) and not os.path.lexists(os.path.join(stage, "new")) and same_tree(dst, files):
                stopped_done("installed in %s" % dst, [stage, None if a.keep_work else work])
            raise
    try:
        if a.install:
            try:
                with open(ires, encoding="utf-8") as fh:
                    ir = json.load(fh)
                report["install"] = ir
                replaced = bool(ir.get("replaced"))
                if ir.get("note"):
                    notes.append("note: " + ir["note"])
            except (OSError, ValueError):
                pass
        report["totalSeconds"] = round(time.time() - t_all, 1)
        try:
            with open(os.path.join(out, "build-report.json"), "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=1)
        except OSError as e:
            notes.append("note: couldn't write %s (%s)" % (os.path.join(out, "build-report.json"), e.strerror or e))
        if a.keep_work:
            kept_work.append("kept the work folder: %s" % work)
        else:
            w = remove_work(common, work)
            if w:
                notes.append(w)
        say("")
        for n_ in notes + kept_work:
            say(n_)
        say("built %s: %d files, %.0f MB, in %.0f s" % (pack, n, size / 1e6, time.time() - t_all))
        if a.install:
            say("installed in %s%s. Start Railroader and pick the map 'Derail Valley' in a new game."
                % (os.path.join(moddev, PACK), " (replaced the old copy)" if replaced else ""))
        else:
            say("to install it: copy the folder %s into %s, or build again with --install" % (pack, moddev))
        if a.check and ((gen.get("checks") or {}).get("twice") or {}).get("pass"):     # a failed one stopped step 7
            say("check: built it twice, both copies identical")
    except KeyboardInterrupt:       # all that's left is clearing up: say what's done
        stopped_done("installed in %s" % os.path.join(moddev, PACK) if a.install else "built %s" % pack,
                     [stage if a.install else None, None if a.keep_work else work])
    return 0


if __name__ == "__main__":
    sys.exit(folders.guard(main, "stopped: nothing more was written, and the next run clears what this one left"))
