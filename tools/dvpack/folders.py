r"""Folder rules shared by build.py, gen.py and install.py: only ever delete or replace a folder these tools made.

No packages beyond Python's own, so install.py can use it on its own.

  folder_state(path, ident, mark)   missing, empty, ours (it holds the marker file, or its Info.json says ident), foreign
  not_ours(path, ident, mark)       why a folder isn't ours, in a few words, for a refusal
  remove_owned(path)                delete a folder of ours, its marker and Info.json last; raises Leftover if any stays
  clear_owned(path, keep)           empty a folder of ours but for the named files (its marker, a lock)
  replace(src, dst)                 os.replace, tried again for about 2 s while another program holds a file
  mark_swap(mark), unmark_swap(mark), put_back(dst, aside, mark)   a swap's marker file, there from before its
                                    first move until after its second; a swap cut off between the two (the marker
                                    still there): the old copy moved back where it was
  hold_ctrl_c()                     Ctrl+C held off while two moves that belong together run
  stop_once(), stopping()           the first Ctrl+C stops the run, any after it are ignored while it stops
  in_use(exc), held_file(path)      an error that means "open in another program"; the file in a folder that is
                                    open in another program (Windows), so the folder can't be moved
  within(a, b), overlap(a, b)       a is b or sits in it; either way round; however either is spelled
  unhandled_path(p)                 a \\?\Volume{...} or device path, which nothing here takes
  take_lock(folder), drop_lock(p), drop_locks()   one run at a time in a folder; a lock left by a run that's
                                    gone is cleared
  documents(), processes_named(n)   the user's Documents folder; the running programs with a file name
  steam_libraries(), rr_moddev(game)   the Steam library folders; Railroader's own ModDev (on Linux, in its Proton
                                    prefix)
  kill_tree(proc)                   end a process we started and all it started
  end_children_with_me()            Windows: whatever this process starts ends when it does, however it ends
  dies_with_me()                    Linux: Popen arguments for a child that ends when this process does
  fail(msg), guard(main), why(exc)  one line on stderr instead of a traceback; DVRR_DEBUG=1 shows the traceback
"""
import contextlib, errno, json, os, re, shutil, signal, stat, sys, time

WORK_MARK = ".dvrr-work"       # written into a work folder when build.py makes it
PACK_MARK = ".dvrr-pack"       # in a pack while gen.py builds it; taken out before the pack is swapped in
STAGE_MARK = ".dvrr-install"   # in install.py's staging folder, beside ModDev
SWAP_MARK = ".dvrr-swapping"   # in install.py's staging folder from before its first move until after its second
LOCK = ".dvrr-lock"            # in a folder while a run uses it: that run's process id
INFO = "Info.json"
TRIES, PAUSE = 6, 0.4          # renames and deletes held up by a scanner or a sync client: about 2 s in all
DEBUG = os.environ.get("DVRR_DEBUG", "") not in ("", "0")
SHARING = (32, 33)             # Windows: ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION
NOT_EMPTY = 145                # Windows: ERROR_DIR_NOT_EMPTY


def pack_id(path):
    """The identifier in path/Info.json, or None."""
    try:
        with open(os.path.join(path, INFO), encoding="utf-8-sig") as fh:
            v = json.load(fh).get("identifier")
        return v if isinstance(v, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def is_link(path):
    return os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def folder_state(path, ident=None, mark=None):
    """'missing', 'empty', 'ours' (it holds the marker file `mark`, or its Info.json says identifier `ident`), or
    'foreign': anything else, which nothing here may delete or replace."""
    if not os.path.lexists(path):
        return "missing"
    if is_link(path) or not os.path.isdir(path):
        return "foreign"
    if not os.listdir(path):
        return "empty"
    if mark and os.path.isfile(os.path.join(path, mark)):
        return "ours"
    if ident and pack_id(path) == ident:
        return "ours"
    return "foreign"


def not_ours(path, ident=None, mark=None):
    """Why folder_state calls path foreign, in a few words for a refusal."""
    if is_link(path):
        return "it's a link to another folder"
    if not os.path.isdir(path):
        return "it's a file, not a folder"
    if ident:
        got = pack_id(path)
        if got is not None:
            return "its Info.json says %s, not %s" % (got, ident)
        return "no Info.json in it says %s" % ident
    return "there's no %s file in it" % mark if mark else "these tools didn't make it"


# ---- deleting and renaming, with retries

def in_use(exc):
    """The error means another program has the file open: a sharing or lock violation on Windows, busy elsewhere.
    Not plain "access denied", which is also what a folder you have no rights to gives."""
    w = getattr(exc, "winerror", None)
    if w is not None:
        return w in SHARING
    return getattr(exc, "errno", None) in (errno.EBUSY, errno.ETXTBSY)


def held_file(path, limit=20000):
    """A file or folder at or under path that another program has open so that it can't be moved or deleted, or
    None. Windows only: moving a folder with such a file in it fails with plain "access denied", so this asks for
    each file in turn (opening it for delete, sharing everything) and takes a sharing violation as the answer."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  wintypes.DWORD, wintypes.HANDLE]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        bad = wintypes.HANDLE(-1).value

        def held(p):
            # DELETE access; share read, write and delete; open existing; a folder too, a link as the link
            h = k.CreateFileW(p, 0x00010000, 7, None, 3, 0x02000000 | 0x00200000, None)
            if h is None or h == bad:
                return ctypes.get_last_error() in SHARING
            k.CloseHandle(h)
            return False

        n = 0
        for dp, dns, fns in os.walk(path):
            for name in fns + dns:
                n += 1
                if n > limit:
                    return None
                p = os.path.join(dp, name)
                if held(p):
                    return p
        return path if held(path) else None
    except Exception:   # only ever a hint for a message
        return None


class Leftover(Exception):
    """A folder of ours that couldn't be removed whole. Its marker (or Info.json) is kept, so the next run clears it."""

    def __init__(self, path, cause):
        self.path, self.cause = path, cause
        super().__init__("couldn't remove %s (%s)" % (path, why(cause, path)))

    @property
    def locked(self):
        """Another program has a file in it open."""
        return in_use(self.cause)


def _not_empty(exc):
    return getattr(exc, "errno", None) == errno.ENOTEMPTY or getattr(exc, "winerror", None) == NOT_EMPTY


def _again(fn, *args, not_empty=False):
    """fn(*args), tried again for about 2 s while it fails with PermissionError (a file held open, a scanner), and
    with not_empty also while a folder isn't empty yet (a file just deleted in it that a scanner still has open)."""
    for k in range(TRIES):
        try:
            return fn(*args)
        except OSError as e:
            if k == TRIES - 1 or not (isinstance(e, PermissionError) or (not_empty and _not_empty(e))):
                raise
            time.sleep(PAUSE)


def _writable(path):
    """Let the owner write path, without following a link: a read-only file on Windows; elsewhere a folder's own
    list and search bits and the folder that holds it, which is what decides whether a file in it may go."""
    try:
        mode = os.lstat(path).st_mode
        if stat.S_ISLNK(mode):
            pass
        elif stat.S_ISDIR(mode):
            os.chmod(path, stat.S_IMODE(mode) | stat.S_IRWXU)
        else:
            os.chmod(path, stat.S_IMODE(mode) | stat.S_IWRITE | stat.S_IREAD)
        if sys.platform != "win32":
            up = os.path.dirname(path)
            os.chmod(up, stat.S_IMODE(os.lstat(up).st_mode) | stat.S_IRWXU)
    except OSError:
        pass


def _onexc(func, path, exc):
    """shutil.rmtree's error hook: a read-only file or folder is made writable, a held one waited for, a folder
    that isn't empty yet waited for; anything else stops. rmtree calls it for os.rmdir and os.unlink, and for the
    calls that open and list a folder (os.open, os.scandir, os.lstat), which don't take the path alone: for those
    the folder is made writable and removed from here."""
    if isinstance(exc, FileNotFoundError):
        return
    if _not_empty(exc):
        _again(os.rmdir, path, not_empty=True)
        return
    if not isinstance(exc, PermissionError):
        raise exc
    _writable(path)
    if func in (os.rmdir, os.unlink):
        _again(func, path, not_empty=func is os.rmdir)
        return
    if is_link(path) or not os.path.isdir(path):
        raise exc
    try:
        os.scandir(path).close()            # still closed to us: stop, as before
    except OSError:
        raise exc
    shutil.rmtree(path, onexc=_onexc)


def unlink_link(path):
    """Remove a symlink or junction itself, never what it points to."""
    if os.path.islink(path):
        try:
            os.unlink(path)            # a file or directory symlink on Linux and macOS; either on Windows too
        except (IsADirectoryError, PermissionError):
            if sys.platform != "win32":
                raise
            os.rmdir(path)             # an older Windows Python's way for a directory symlink
    else:
        os.rmdir(path)                 # a junction: removes the link only


def remove_any(path):
    """Delete a file, a link (only the link) or a folder and everything in it, with the retries above."""
    if not os.path.lexists(path):
        return
    if is_link(path):
        _again(unlink_link, path)
    elif os.path.isdir(path):
        shutil.rmtree(path, onexc=_onexc)
    else:
        try:
            _again(os.remove, path)
        except PermissionError:
            _writable(path)
            _again(os.remove, path)


def remove_owned(path, keep=(INFO, WORK_MARK, PACK_MARK, STAGE_MARK)):
    """Delete a folder of ours: everything in it first, then its Info.json, then its marker, then the folder. If any
    of it stays, raise Leftover with the marker (or Info.json) still in place, so the folder still reads as ours.
    A link is removed as a link. The caller has checked folder_state."""
    if not os.path.lexists(path):
        return
    try:
        if is_link(path) or not os.path.isdir(path):
            remove_any(path)
            return
        last = {os.path.normcase(k): k for k in keep}
        names = sorted(os.listdir(path))
        for name in names:
            if os.path.normcase(name) not in last:
                remove_any(os.path.join(path, name))
        order = [n for n in names if os.path.normcase(n) in last]
        order.sort(key=lambda n: [os.path.normcase(k) for k in keep].index(os.path.normcase(n)))
        for name in order:                     # Info.json, then the marker: the proof goes last
            remove_any(os.path.join(path, name))
        _again(os.rmdir, path, not_empty=True)
    except OSError as e:
        raise Leftover(path, e) from e


def clear_owned(path, keep=()):
    """Empty a folder of ours but for the files named in keep (its marker, a lock held in it). Raises Leftover if
    anything else stays. The caller has checked folder_state."""
    kept = {os.path.normcase(k) for k in keep}
    try:
        for name in sorted(os.listdir(path)):
            if os.path.normcase(name) not in kept:
                remove_any(os.path.join(path, name))
    except OSError as e:
        raise Leftover(path, e) from e


def replace(src, dst):
    """os.replace(src, dst), tried again for about 2 s while it fails with PermissionError."""
    _again(os.replace, src, dst)


def pack_swap_mark(dst):
    """gen.py's swap marker for the pack folder dst: a file beside it, .<name>.swapping."""
    return os.path.join(os.path.dirname(dst), "." + os.path.basename(dst) + ".swapping")


def mark_swap(mark, dst, aside):
    """Write a swap's marker file, before its first move: from now until unmark_swap, dst missing with the old copy
    in `aside` means the swap was cut off between its moves. OSError if it can't be written: don't swap then."""
    with open(mark, "w", encoding="utf-8") as fh:
        fh.write("A swap is under way: the old %s is moved to %s, then the new one in. If this file is still here "
                 "and %s is missing, the swap was cut off between the two moves, and the next run moves the old "
                 "copy back.\n" % (dst, aside, dst))


def unmark_swap(mark):
    """Remove a swap's marker file, once its second move is done (or the old copy is back). False if it stays."""
    try:
        _again(os.remove, mark)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def put_back(dst, aside, mark):
    """A swap writes `mark`, moves the old copy from dst to `aside`, moves the new one into dst, and removes `mark`.
    Cut off between the two moves (a crash, a kill, the power), dst is missing, the old copy is in `aside` and
    `mark` is there: move the old copy back. True if it was moved; False if there was nothing to do. Without `mark`,
    an `aside` is left from a swap that finished (or an uninstall) and is only ever cleared, never put back. An
    OSError from the move leaves both where they are, and `mark` with them."""
    if not os.path.isfile(mark):
        return False
    if os.path.lexists(dst) or not os.path.lexists(aside):
        unmark_swap(mark)       # the swap got past its second move, or never made its first
        return False
    replace(aside, dst)
    unmark_swap(mark)
    return True


@contextlib.contextmanager
def hold_ctrl_c():
    """Ctrl+C held off while two moves that belong together run, and raised as soon as they're done (from then on
    the run is stopping, and Ctrl+C is ignored)."""
    hit = []
    try:
        old = None
        if signal.getsignal(signal.SIGINT) is not signal.SIG_IGN:      # not stopping already
            old = signal.signal(signal.SIGINT, lambda *a: hit.append(1))
    except (ValueError, OSError):      # not the main thread
        old = None
    try:
        yield
    finally:
        if old is not None:
            signal.signal(signal.SIGINT, old)
            if hit:
                stopping()
                raise KeyboardInterrupt


def stopping():
    """A stop has begun (Ctrl+C, or an error on its way out): Ctrl+C is ignored from here on, so the cleanup that
    follows runs to its end and the run ends with its one line, not a traceback or Windows' Ctrl+C exit code."""
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except (ValueError, OSError):      # not the main thread
        pass


def _first_ctrl_c(signum, frame):
    stopping()
    raise KeyboardInterrupt


def stop_once():
    """Ctrl+C stops this run once: the first raises KeyboardInterrupt as usual and switches Ctrl+C off at the same
    moment, so holding the keys down or pressing them again can't cut the stop short."""
    try:
        if signal.getsignal(signal.SIGINT) is signal.default_int_handler:
            signal.signal(signal.SIGINT, _first_ctrl_c)
    except (ValueError, OSError):      # not the main thread
        pass


# ---- comparing folders

def strip_prefix(p):
    r"""p without a \\?\ or \\.\ prefix, where a drive letter or a share follows it (\\?\UNC\host\share as
    \\host\share). Any other such path (\\?\Volume{...}\x, a device) comes back as it is: see unhandled_path."""
    q = p.replace("/", "\\")
    if not q.startswith(("\\\\?\\", "\\\\.\\")):
        return p
    rest = q[4:]
    if rest[:4].upper() == "UNC\\":
        return "\\\\" + rest[4:]
    if re.match(r"[A-Za-z]:(\\|$)", rest):
        return rest
    return q


def unhandled_path(p):
    r"""True for a Windows path nothing here takes: \\?\Volume{...}\x, \\?\GLOBALROOT\..., a device such as NUL."""
    if sys.platform != "win32":
        return False
    return strip_prefix(os.path.expanduser(p)).startswith(("\\\\?\\", "\\\\.\\"))


def real(p):
    """p absolute, links resolved, as compared on this system (case folded on Windows)."""
    p = os.path.expanduser(p)
    if sys.platform == "win32":
        p = strip_prefix(p)
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _chain(p):
    """p and each folder above it, as real() spells them."""
    out, p = [], real(p)
    while True:
        out.append(p)
        up = os.path.dirname(p)
        if up == p:
            return out
        p = up


def _same(a, b):
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def within(a, b):
    """a is b or sits in it. Compared as strings, and where both exist as files on disk too (os.path.samefile on
    each folder at or above a), so a UNC path, a \\\\?\\ path or a short 8.3 name of the same folder is caught.
    Where samefile can't tell (a folder not made yet), the strings decide."""
    ra, rb = real(a).rstrip("\\/") + os.sep, real(b).rstrip("\\/") + os.sep
    if ra.startswith(rb):
        return True
    b = os.path.expanduser(b)   # a folder not made yet can't be the other one, so only an existing one is compared
    return os.path.exists(b) and any(_same(z, b) for z in _chain(a) if os.path.exists(z))


def overlap(a, b):
    """a and b are the same folder, or one holds the other."""
    return within(a, b) or within(b, a)


# ---- one run at a time in a folder

class Busy(Exception):
    """Another run that's still alive holds the lock in a folder. `writing`: its lock file is being written this
    instant (it can't be read yet, or another program has it open), so who holds it isn't known. `unknown`: a
    process with the lock's id runs, but the system won't show when it started, so it may be the run that wrote the
    lock or a later process that got the same id (a stale lock)."""

    def __init__(self, path, held, writing=False, unknown=False):
        self.path, self.pid, self.since = path, held.get("pid"), held.get("since")
        self.writing, self.unknown = writing, unknown
        super().__init__("%s is held by process %s" % (path, self.pid if not writing else "(being written)"))

    def who(self):
        """The holder in a few words, for a refusal."""
        if self.writing:
            return "its lock file is being written"
        return "process %s, since %s" % (self.pid, self.since or "?")


def proc_start(pid):
    """When process pid started, as a number that stays the same for as long as it lives; 0 if it's running but that
    can't be read; None if there's no such process. os.kill(pid, 0) isn't the test on Windows: there it ends the
    process."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.OpenProcess.restype = wintypes.HANDLE
            k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            h = k.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return 0 if ctypes.get_last_error() == 5 else None     # access denied: it's there, someone else's
            try:
                code = wintypes.DWORD()
                if k.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != 259:     # not STILL_ACTIVE
                    return None
                t = [wintypes.FILETIME() for _ in range(4)]
                if k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
                    return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
                return 0
            finally:
                k.CloseHandle(h)
        except Exception:
            return 0
    try:
        with open("/proc/%d/stat" % pid, "rb") as fh:
            return int(fh.read().rsplit(b")", 1)[1].split()[19])      # field 22, the start time in clock ticks
    except FileNotFoundError:
        if os.path.isdir("/proc/self"):
            return None
    except (OSError, ValueError, IndexError):
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except OSError:
        pass
    return 0


def _read_lock(path):
    try:
        with open(path, encoding="utf-8") as fh:
            v = json.load(fh)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _look(path):
    """A lock file as it is now: (its identity, its lock as a dict or None if it can't be read as one, its age in
    s). The identity (file id, time written, bytes) survives a rename and isn't shared by a new file. Raises
    FileNotFoundError if it's gone, another OSError if another program has it open so that it can't be read."""
    st = os.stat(path)
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        v = json.loads(raw.decode("utf-8"))
    except ValueError:              # UnicodeDecodeError too
        v = None
    return (st.st_ino, st.st_mtime_ns, raw), (v if isinstance(v, dict) else None), time.time() - st.st_mtime


def _alive(held):
    """The run that wrote this lock: True if it's still going (its process exists and started when the lock says),
    "unknown" if a process with its id runs but won't say when it started, False if it's gone."""
    born = proc_start(held.get("pid"))
    if born is None:
        return False
    if born == 0:
        return "unknown"
    return not held.get("born") or born == held.get("born")


def _clear_stale(path, ident):
    """Clear a lock judged stale: renamed to a name of its own first, and deleted only if what was renamed is still
    the file that was judged. So two runs that both found it stale can't delete the lock one of them has made since.
    False if it couldn't be renamed (another program has it open: a run writing it) or it was another run's."""
    aside = "%s.stale-%d-%s" % (path, os.getpid(), os.urandom(4).hex())
    try:
        os.rename(path, aside)
    except FileNotFoundError:
        return True                 # another run cleared it first
    except OSError:
        return False
    try:
        same = _look(aside)[0] == ident
    except OSError:
        same = False
    if not same:                    # a lock made after this run looked: put it back, unless yet another is there
        try:
            if sys.platform == "win32":
                os.rename(aside, path)          # never replaces a file that's there
            else:
                os.link(aside, path)
        except OSError:
            pass
    try:
        os.remove(aside)
    except OSError:
        pass
    return same


def _cant_create(folder):
    """A new file can't be made in folder at all (rather than only the lock file, which another run has open)."""
    p = os.path.join(folder, ".dvrr-probe-%d-%s" % (os.getpid(), os.urandom(4).hex()))
    try:
        os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except OSError:
        return True
    try:
        os.remove(p)
    except OSError:
        pass
    return False


STALE_UNREADABLE = 10       # s: a lock file that can't be read is taken as being written for this long, then as a
                            # run's that was killed while writing it
_LOCKS = []


def take_lock(folder, name=LOCK, wait=2.0):
    """Mark folder as in use by this run: a lock file made in it with O_EXCL, holding this process's id and start
    time. A lock whose process is gone (or whose id now belongs to a process started later) is cleared and taken.
    Raises Busy while a live run holds it, or while its lock file is being written (empty, partly written or held
    open by the run writing it, for up to `wait` s); OSError if no file can be made in folder. Returns the lock's
    path; drop_locks() removes it, at exit too."""
    path = os.path.join(folder, name)
    me = {"pid": os.getpid(), "born": proc_start(os.getpid()) or 0, "since": time.strftime("%Y-%m-%d %H:%M")}
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    end, again = time.time() + wait, 0
    while True:
        try:
            fd = os.open(path, flags, 0o644)
        except FileExistsError:
            fd = None
        except PermissionError:     # Windows: the lock file is open in a run deleting it, or the folder refuses us
            if _cant_create(folder):
                raise
            fd = None
        if fd is not None:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(me, fh)
            if not _LOCKS:
                import atexit
                atexit.register(_at_exit)
            _LOCKS.append(path)
            return path
        try:
            ident, held, age = _look(path)
        except FileNotFoundError:
            ident, held, age = None, None, None         # gone since: try again
        except OSError:
            ident, held, age = None, None, 0.0          # open in another program: a run writing it
        if held is not None:
            if held.get("pid") == me["pid"] and path in _LOCKS:
                return path
            alive = _alive(held)
            if alive:
                raise Busy(path, held, unknown=alive == "unknown")
            retry = _clear_stale(path, ident)      # a run that's gone
        elif age is None:
            retry = True
        else:                       # empty or partly written: being written now, or by a run killed while writing it
            retry = ident is not None and age >= STALE_UNREADABLE and _clear_stale(path, ident)
        if retry and again < 20:
            again += 1
            continue
        if time.time() >= end:
            raise Busy(path, {}, writing=True)
        time.sleep(0.25)            # being written this instant, or held open: look again


def drop_lock(path):
    """Remove one lock this run took, if it's still its own."""
    if path in _LOCKS:
        _LOCKS.remove(path)
        held = _read_lock(path)
        if held is not None and held.get("pid") == os.getpid():
            try:
                os.remove(path)
            except OSError:
                pass


def drop_locks():
    """Remove the locks this run took (those that are still its own)."""
    for path in list(_LOCKS)[::-1]:
        drop_lock(path)


def _at_exit():
    stopping()          # the run is ending: a Ctrl+C now can't leave a lock behind
    drop_locks()


# ---- this machine

def documents():
    """The user's Documents folder as Windows resolves it (it may be moved, to OneDrive say)."""
    if sys.platform == "win32":
        try:
            import ctypes, uuid
            fid = uuid.UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}")   # FOLDERID_Documents
            guid = (ctypes.c_byte * 16).from_buffer_copy(fid.bytes_le)
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(p)) == 0:
                v = p.value
                ctypes.windll.ole32.CoTaskMemFree(p)
                return v
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


RR_APP = "1683150"      # Railroader's Steam app id


def steam_roots():
    """Steam installs on this machine, most likely first."""
    out = []
    if sys.platform == "win32":
        try:
            import winreg
            for hive, key, val in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                   (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                                   (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        out.append(winreg.QueryValueEx(k, val)[0])
                except OSError:
                    pass
        except ImportError:
            pass
        out += [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"]
    else:
        h = os.path.expanduser("~")
        out += [os.path.join(h, ".steam", "steam"), os.path.join(h, ".local", "share", "Steam"),
                os.path.join(h, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"),
                os.path.join(h, "snap", "steam", "common", ".local", "share", "Steam"),
                os.path.join(h, "Library", "Application Support", "Steam")]
    seen, res = set(), []
    for p in out:
        p = os.path.normpath(p)
        if os.path.isdir(p) and os.path.normcase(os.path.realpath(p)) not in seen:
            seen.add(os.path.normcase(os.path.realpath(p)))
            res.append(p)
    return res


def steam_libraries():
    """Every Steam library folder: each Steam install's own, plus those its steamapps/libraryfolders.vdf lists."""
    libs = []
    for root in steam_roots():
        libs.append(root)
        vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf):
            with open(vdf, encoding="utf-8", errors="replace") as fh:
                for m in re.finditer(r'"path"\s+"([^"]*)"', fh.read()):
                    libs.append(m.group(1).replace("\\\\", "\\"))
    seen, res = set(), []
    for p in libs:      # one library named two ways (a link, another case) is kept once, as first named
        if not os.path.isdir(p):
            continue
        k = os.path.normcase(os.path.realpath(p))
        if k not in seen:
            seen.add(k)
            res.append(os.path.normpath(p))
    return res


def steam_manifest(lib, app):
    """An app's Steam manifest in a library: {installdir, buildid, manifest} or None."""
    p = os.path.join(lib, "steamapps", "appmanifest_%s.acf" % app)
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8", errors="replace") as fh:
        t = fh.read()
    get = lambda k: (re.search(r'"%s"\s+"([^"]*)"' % k, t) or [None, None])[1]
    return {"installdir": get("installdir"), "buildid": get("buildid"), "manifest": p}


def _rr_in(lib):
    """Where Railroader goes in a Steam library: steamapps/common/<its manifest's installdir>."""
    m = steam_manifest(lib, RR_APP) or {}
    return os.path.join(lib, "steamapps", "common", m.get("installdir") or "Railroader")


def _rr_library(game):
    """The Steam library Railroader's folder `game` is in, or None. Read off the path as given (.../steamapps/
    common/<folder>), else the library whose steamapps/common/<installdir> is that folder, links followed: a
    steamapps/common/Railroader that links to another disk has a resolved path with no steamapps in it."""
    up = os.path.dirname(os.path.abspath(game))
    if os.path.normcase(os.path.basename(up)) == "common" and \
            os.path.normcase(os.path.basename(os.path.dirname(up))) == "steamapps":
        return os.path.dirname(os.path.dirname(up))
    for lib in steam_libraries():
        if _same(_rr_in(lib), game):
            return lib
    return None


def _prefix_docs(lib):
    """Documents in Railroader's Proton prefix in a Steam library, made or not."""
    return os.path.join(lib, "steamapps", "compatdata", RR_APP, "pfx", "drive_c", "users", "steamuser", "Documents")


def rr_moddev(game=None):
    """Railroader's own ModDev folder, the one the game reads. game: its folder (the one holding Railroader_Data);
    None looks for it in the Steam libraries. Windows: Documents\\Railroader\\ModDev, wherever Windows has put
    Documents. Elsewhere the game runs in Proton, whose Documents are in its prefix, steamapps/compatdata/1683150 in
    a Steam library. Any library's prefix will do, even for a game outside Steam (a game moved to another library
    can leave its prefix behind): the game's own library first, and a prefix holding Documents/Railroader before
    one without. With no prefix anywhere, where it will be in the game's library; ~/Documents only when there's no
    prefix and the game isn't in a library."""
    if sys.platform == "win32":
        return os.path.join(documents(), "Railroader", "ModDev")
    libs = steam_libraries()
    if game is None:
        game = next((g for g in map(_rr_in, libs) if os.path.isdir(os.path.join(g, "Railroader_Data"))), None)
    own = _rr_library(game) if game else None
    order = ([own] if own else []) + [lib for lib in libs if not (own and _same(lib, own))]
    for made in (lambda lib: os.path.isdir(os.path.join(_prefix_docs(lib), "Railroader")),
                 lambda lib: os.path.isdir(os.path.join(lib, "steamapps", "compatdata", RR_APP))):
        for lib in order:
            if made(lib):
                return os.path.join(_prefix_docs(lib), "Railroader", "ModDev")
    if own:
        return os.path.join(_prefix_docs(own), "Railroader", "ModDev")
    return os.path.join(documents(), "Railroader", "ModDev")


def processes_named(name):
    """Process ids of the running programs whose file name is `name` (Railroader.exe), any case; None where the
    processes can't be listed. Under Wine or Proton the game's own command line carries the name."""
    name = name.lower()
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class Entry(ctypes.Structure):
                _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                            ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                            ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                            ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                            ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
            k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
            k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            snap = k.CreateToolhelp32Snapshot(2, 0)          # TH32CS_SNAPPROCESS
            if snap is None or snap == wintypes.HANDLE(-1).value:
                return None
            out, e = [], Entry()
            e.dwSize = ctypes.sizeof(Entry)
            try:
                ok = k.Process32FirstW(snap, ctypes.byref(e))
                while ok:
                    if e.szExeFile.lower() == name:
                        out.append(int(e.th32ProcessID))
                    ok = k.Process32NextW(snap, ctypes.byref(e))
            finally:
                k.CloseHandle(snap)
            return out
        except Exception:
            return None
    if not os.path.isdir("/proc"):
        return None
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == os.getpid():
            continue
        try:
            with open("/proc/%s/cmdline" % d, "rb") as fh:
                args = fh.read().split(b"\0")
        except OSError:
            continue
        if any(os.path.basename(a.decode("utf-8", "replace").replace("\\", "/")).lower() == name for a in args[:4]):
            out.append(int(d))
    return out


_JOB = []


def end_children_with_me():
    """Windows: put this process in a job object that ends every process in it when this one ends, however it ends
    (killed from Task Manager too). So nothing this process starts, nor what that starts, outlives it: a build's
    step can't still be writing in a folder whose lock, left by a build that's gone, the next build clears. True if
    it's set. Elsewhere, and where the system won't have it, nothing is done."""
    if sys.platform != "win32" or _JOB:
        return bool(_JOB)
    try:
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_uint64 * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        job = k.CreateJobObjectW(None, None)
        if not job:
            return False
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not (k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))    # extended limits
                and k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
            k.CloseHandle(job)
            return False
        _JOB.append(job)        # the only handle to it, open for as long as this process lives
        return True
    except Exception:
        return False


def kill_tree(proc):
    """End a process we started (a subprocess.Popen) and every process it started in turn, now. On Windows the
    Python of a virtual environment is a launcher that starts the real one, so ending the one process we hold
    would leave the real one running."""
    import subprocess
    if proc.poll() is None:
        try:
            if sys.platform == "win32":     # taskkill in a group of its own: a Ctrl+C held down can't end it first
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
                               creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            elif os.getpgid(proc.pid) == proc.pid:
                os.killpg(proc.pid, signal.SIGKILL)      # started in a group of its own: the whole group
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


def dies_with_me():
    """Popen arguments for a child that ends when this process does, however this one ends. Linux: the child asks
    the kernel for SIGKILL once its parent is gone (prctl PR_SET_PDEATHSIG), so closing the terminal, which ends
    build.py with SIGHUP, ends the step it runs too. Elsewhere none: on Windows end_children_with_me does it."""
    if not sys.platform.startswith("linux"):
        return {}
    try:
        import ctypes
        prctl = ctypes.CDLL(None, use_errno=True).prctl
    except (OSError, AttributeError):
        return {}
    parent = os.getpid()

    def child():                    # in the child, before it runs the step
        prctl(1, int(signal.SIGKILL), 0, 0, 0)         # PR_SET_PDEATHSIG
        if os.getppid() != parent:  # the parent was gone before that took effect
            os._exit(1)
    return {"preexec_fn": child}


# ---- one line instead of a traceback

def why(exc, base=None):
    """An error from the disk in a few words: the system's own, without the paths the line around it already gives.
    With base (a folder the line names), a file under it that the error is about is added, as a path from there."""
    said = getattr(exc, "strerror", None)
    if not said:
        return str(exc)
    f = getattr(exc, "filename", None)
    if base and isinstance(f, str):
        try:
            rel = os.path.relpath(f, base)
        except ValueError:          # another drive
            rel = None
        if rel and rel != "." and not rel.startswith(".."):
            return "%s: %s" % (said, rel)
    return said


def plain(exc):
    """An error from the disk as one reads it: the system's words, then the path or paths, not quoted."""
    said = getattr(exc, "strerror", None)
    if not said:
        return str(exc)
    paths = [p for p in (getattr(exc, "filename", None), getattr(exc, "filename2", None)) if isinstance(p, str)]
    return "%s: %s" % (said, " -> ".join(paths)) if paths else said


def fail(msg, code=1):
    """Stop with one line on stderr (and the traceback first, with DVRR_DEBUG=1)."""
    if DEBUG and sys.exc_info()[0] is not None:
        import traceback
        traceback.print_exc()
    print(msg, file=sys.stderr, flush=True)
    raise SystemExit(code)


def guard(main, stopped="stopped"):
    """Run main() and return its result. Ctrl+C ends it with the one line `stopped` and exit code 130, once: Ctrl+C
    is ignored from the first on, so a second one or a held key can't cut the stop short. An error from the disk
    that nothing nearer caught ends it with one line and exit code 1. Neither shows a traceback (DVRR_DEBUG=1 does)."""
    stop_once()
    try:
        return main()
    except KeyboardInterrupt:
        stopping()
        try:
            fail(stopped, 130)
        finally:
            drop_locks()
    except OSError as e:
        stopping()
        fail("FAILED: %s" % plain(e), 1)
