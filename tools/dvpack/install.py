r"""Install a built DV pack into Railroader's ModDev folder, or remove it. Without --install or --uninstall it only says what it would do.

build.py --install runs it as

    python -I tools/dvpack/install.py --install --name dv --from <out>/dv --moddev <ModDev>

    (no --install)      dry run: says what it would copy, writes nothing
    --install           copy the pack to ModDev/<name>
    --uninstall         remove ModDev/<name>
    --name N            the pack: dv or dv-* (default dv)
    --from DIR          the pack folder to install (without it: output/<name>/ under the repository root)
    --moddev DIR        the ModDev folder (default: Railroader's own, as build.py finds it: Documents\Railroader\ModDev
                        on Windows, the one in the game's Proton prefix on Linux)
    --replace-foreign   replace or remove a ModDev/<name> that these tools didn't make
    --report FILE       also write what happened to FILE, as JSON (build.py reads it)

Railroader loads every folder in ModDev that holds an Info.json, dot-folders too, and a second copy with the same id
replaces the first. So no second copy is ever made in ModDev: the pack is copied into <name>-install-staging, a
folder beside ModDev (on the same drive, so the moves are renames) that holds a .dvrr-install marker, and every
file's hash is checked against the source. Only then is the old ModDev/<name> moved into the staging folder and the
new one moved in; the staging folder, with the old copy, is deleted last. A failed copy or check, or a file that's
in use, leaves ModDev/<name> as it was and exits 1. --uninstall moves ModDev/<name> out the same way before deleting
it, so a half-deleted pack is never left for the game to load. A staging folder that can't be deleted whole keeps
its marker, and the next run clears it.

The staging folder holds a .dvrr-swapping marker from before the first move until after the second. A run cut off
between the two (a crash, a kill) leaves ModDev/<name> missing, the old copy in the staging folder and the marker
with it: the next run moves the old copy back before it does anything else. Without the marker an old copy in the
staging folder is left from an install that finished (or an uninstall), and it's only ever cleared, never put back.
One install at a time: a lock file beside the staging folder, which a run that's gone doesn't keep. It refuses
while Railroader runs, when ModDev is the game's own.

Exit codes: 0 done (a staging folder left behind is said on one line), 1 not done and ModDev/<name> as it was,
2 refused before anything was written, 3 ModDev/<name> couldn't be put back (the line says where the old copy is;
the next run puts it back), 130 stopped with Ctrl+C (once the new pack is in, it says so, and what's left to
clear). Refuses any name but dv or dv-*, a pack whose Info.json isn't dv/<name>, a staging folder that isn't ours,
and (without --replace-foreign) a ModDev/<name> that isn't ours. A new pack folder is seen only at a game start; a
changed script needs `/script reload`. DVRR_DEBUG=1 shows the traceback behind a one-line error; DVRR_QUIET=1
(build.py sets it) leaves the JSON summary out.
"""
import argparse, hashlib, json, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import folders  # noqa: E402  tools/dvpack/folders.py: Python's own modules only
from folders import Leftover, folder_state, pack_id, remove_owned, replace  # noqa: E402

BY_HAND = os.path.join(ROOT, "output")   # where gen.py, run on its own, writes a pack: output/<name>
GAME_EXE = "Railroader.exe"
QUIET = os.environ.get("DVRR_QUIET") == "1"
LOCK_WAIT = 20                           # s to wait for another install into the same ModDev


class Stop(Exception):
    """Ends the run with one line and an exit code."""

    def __init__(self, msg, code):
        super().__init__(msg)
        self.code = code


def refuse(msg):
    raise Stop("refused: " + msg, 2)


why = folders.why


def default_moddev():
    """Railroader's own ModDev folder, found as build.py finds it (folders.rr_moddev): Documents\\Railroader\\ModDev
    on Windows, the one in the game's Proton prefix on Linux."""
    return folders.rr_moddev()


def staging_dir(moddev, name):
    """The staging folder: beside ModDev, outside the game's scan, on the same drive."""
    return os.path.join(os.path.dirname(moddev), name + "-install-staging")


def game_running(wait=3.0):
    """Railroader's process ids if it's running, after giving one that's closing a few seconds to go; [] if not, or
    where the processes can't be listed."""
    end = time.time() + wait
    while True:
        pids = folders.processes_named(GAME_EXE) or []
        if not pids or time.time() >= end:
            return pids
        time.sleep(0.5)


def tree(root):
    out = {}
    for dp, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(dp, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root).replace("\\", "/")] = hashlib.sha256(fh.read()).hexdigest()
    return out


def busy(e, path):
    """What another program has open, if that's why moving or deleting `path` failed: the error is a sharing
    violation, or (moving a folder gives plain "access denied") a file in it turns out to be held. Else None, and
    the message gives the error as it is."""
    if folders.in_use(e):
        return getattr(e, "filename", None) or path
    return folders.held_file(path) if isinstance(e, PermissionError) else None


def close_hint(src=None, moddev=None):
    if src:
        return "close Railroader, then run again, or copy %s into %s yourself" % (src, moddev)
    return "close Railroader, then run again"


def preflight(moddev, name, replace_foreign, uninstall=False):
    """Every folder this run may write or delete, checked before anything is: raises Stop (refused) for one that
    isn't ours. Returns (target, staging)."""
    ident = "dv/" + name
    dst, stage = os.path.join(moddev, name), staging_dir(moddev, name)
    if folder_state(stage, mark=folders.STAGE_MARK) == "foreign":
        refuse("%s is in the way and this didn't make it (%s). Move it out of the way."
               % (stage, folders.not_ours(stage, mark=folders.STAGE_MARK)))
    if folder_state(dst, ident=ident) == "foreign" and not replace_foreign:
        why = folders.not_ours(dst, ident=ident)
        if uninstall:
            refuse("%s isn't a pack this made (%s), so it's left alone. Delete it yourself if you want it gone."
                   % (dst, why))
        if folders.is_link(dst):
            refuse("%s is already there and this didn't make it (%s). Remove the link, or add --replace-foreign "
                   "to put the pack in its place; the folder it points to is left alone." % (dst, why))
        refuse("%s is already there and this didn't make it (%s). Move it, or add --replace-foreign to "
               "overwrite it." % (dst, why))
    return dst, stage


def swap_mark(stage):
    """The staging folder's marker for the two moves: there from before the first until after the second."""
    return os.path.join(stage, folders.SWAP_MARK)


def cut_off(dst, stage):
    """The old copy a run cut off between its two moves left in the staging folder (ModDev/<name> missing, the
    marker for the moves still there), or None. An old copy without the marker is left from an install that
    finished, or an uninstall: it's cleared with the staging folder, never put back."""
    old = os.path.join(stage, "old")
    if (folder_state(stage, mark=folders.STAGE_MARK) == "ours" and os.path.isfile(swap_mark(stage))
            and os.path.lexists(old) and not os.path.lexists(dst)):
        return old
    return None


def recover(dst, stage, same_run=False):
    """Put back the old copy a cut-off run left in the staging folder, before anything there is deleted. Returns a
    note, or None when there was nothing to do. Stop (exit 3) if it can't be moved back; nothing is deleted then.
    same_run: the install this run started was stopped part way (build.py, Ctrl+C), which the note says."""
    old = cut_off(dst, stage)
    if old is None:
        return None
    try:
        folders.put_back(dst, old, swap_mark(stage))
    except OSError as e:
        raise Stop("FAILED: %s is missing and its old copy is in %s, where %s left it; it couldn't be moved back (%s). "
                   "Nothing was deleted. Move that folder to %s yourself, or run again."
                   % (dst, old, "the install that was stopped" if same_run else "an install that was cut off",
                      why(e), dst), 3)
    if same_run:
        return "the install was stopped part way; the old copy is back in %s" % dst
    return "note: an earlier install was cut off part way; the pack it had moved aside is back in %s" % dst


def lock_stage(stage):
    """One install at a time into a ModDev: a lock file beside its staging folder. Another one still running is
    given a little time to finish."""
    end = time.time() + LOCK_WAIT
    while True:
        try:
            return folders.take_lock(os.path.dirname(stage), os.path.basename(stage) + ".lock")
        except folders.Busy as b:
            if time.time() >= end:
                if b.unknown:
                    raise Stop("%s is held by process %s (since %s), or it's a stale lock from a process %s won't "
                               "show; nothing was changed. If no install or build is running, delete it."
                               % (b.path, b.pid, b.since or "?", "Windows" if sys.platform == "win32" else
                                  "the system"), 1)
                raise Stop("another install into this ModDev is still running (%s); nothing was changed. Run again "
                           "when it's done. If there is none, delete %s." % (b.who(), b.path), 1)
            time.sleep(1)
        except OSError as e:
            raise Stop("can't write in %s (%s); nothing was changed" % (os.path.dirname(stage), why(e)), 1)


def new_stage(stage):
    """The staging folder, empty but for its marker (written first, so the folder is ours from the start). Stop if
    an earlier run's can't be cleared: nothing has changed yet."""
    try:
        if os.path.lexists(stage):
            remove_owned(stage)
        os.makedirs(stage)
        with open(os.path.join(stage, folders.STAGE_MARK), "w", encoding="utf-8") as fh:
            fh.write("Made by tools/dvpack/install.py while it installs a pack; deleted when it's done.\n")
    except Leftover as e:
        raise Stop("couldn't clear the staging folder %s left by an earlier run (%s); nothing was changed%s"
                   % (stage, why(e.cause, stage), ": " + close_hint() if e.locked else ""), 1)
    except OSError as e:
        raise Stop("couldn't make the staging folder %s (%s); nothing was changed" % (stage, why(e)), 1)


def move_out(path, stage, label, hint):
    """Move a folder (or a link, as the link) out of ModDev into the staging folder: a rename on one drive."""
    to = os.path.join(stage, label)
    try:
        replace(path, to)
    except OSError as e:
        held = busy(e, path)
        if held:
            raise Stop("%s is open in another program: %s" % (held, hint), 1)
        raise Stop("couldn't move %s out of ModDev (%s)" % (path, why(e)), 1)
    return to


def clear_stage(stage, rep, what):
    """Delete the staging folder last. If it stays, say so on one line; what was done still stands."""
    try:
        remove_owned(stage)
    except Leftover as e:
        rep["leftover"] = e.path
        rep["note"] = "%s; couldn't remove %s (%s). It's outside ModDev, so the game doesn't load it; the next run " \
                      "clears it%s" % (what, e.path, why(e.cause, e.path),
                                       " (or " + close_hint() + ")" if e.locked else "")


def copy_failure(e):
    """A failed copytree in a few words: shutil.Error holds every file that failed, so the first and a count."""
    errs = e.args[0] if isinstance(e, shutil.Error) and e.args and isinstance(e.args[0], list) else None
    if not errs:
        return why(e)
    first = errs[0][2] if isinstance(errs[0], (tuple, list)) and len(errs[0]) > 2 else errs[0]
    return "%s%s" % (first, ", and %d more files failed too" % (len(errs) - 1) if len(errs) > 1 else "")


def install(src, dst, stage, files, rep):
    hint = close_hint(src, os.path.dirname(dst))
    new_stage(stage)
    new, old = os.path.join(stage, "new"), os.path.join(stage, "old")
    try:
        shutil.copytree(src, new)
        got = tree(new)
    except OSError as e:      # shutil.Error too
        clear_stage(stage, rep, "not installed")
        raise Stop("not installed: the copy into %s failed (%s); %s is as it was" % (stage, copy_failure(e), dst), 1)
    rep["verified"] = got == files
    if not rep["verified"]:
        rep["mismatched"] = sorted(k for k in set(files) | set(got) if files.get(k) != got.get(k))[:20]
        clear_stage(stage, rep, "not installed")
        raise Stop("not installed: the copy didn't match the pack (%s); %s is as it was"
                   % (", ".join(rep["mismatched"][:3]), dst), 1)
    stop, mark = None, swap_mark(stage)
    with folders.hold_ctrl_c():   # the moves that belong together: the old one out, the new one in (or the old one back)
        try:
            try:
                folders.mark_swap(mark, dst, old)       # until both moves are done
            except OSError as e:
                raise Stop("couldn't write in the staging folder %s (%s)" % (stage, why(e)), 1)
            if os.path.lexists(dst):
                move_out(dst, stage, "old", hint)      # kept until the new copy is in
                rep["replaced"] = True
            try:
                replace(new, dst)
                rep["action"] = "installed"
            except OSError as e:
                if os.path.lexists(old) and not os.path.lexists(dst):
                    try:
                        replace(old, dst)
                        rep.pop("replaced", None)
                    except OSError:
                        stop = Stop("FAILED: couldn't move the new pack into %s (%s), nor the old one back: the old "
                                    "pack is in %s. Run again and it's put back first, or move it to %s yourself."
                                    % (dst, why(e), old, dst), 3)
                if stop is None:
                    stop = Stop("not installed: couldn't move the new pack into %s (%s); it's as it was%s"
                                % (dst, why(e), ": " + hint if folders.in_use(e) else ""), 1)
        except Stop as s:
            stop = Stop("not installed: %s; %s is as it was" % (s, dst), 1)
        if stop is None or stop.code != 3:      # a pack is in place: the old copy left in staging is only cleared
            folders.unmark_swap(mark)
    if stop is not None:
        if stop.code != 3:
            clear_stage(stage, rep, "not installed")
        raise stop
    clear_stage(stage, rep, "installed")


def uninstall(dst, stage, rep):
    new_stage(stage)
    try:
        with folders.hold_ctrl_c():
            if os.path.lexists(dst):
                move_out(dst, stage, "old", close_hint())
                rep["action"] = "removed"
            else:
                rep["action"] = "nothing to remove"
    except Stop as s:
        clear_stage(stage, rep, "not removed")
        raise Stop("not removed: %s" % s, 1)
    clear_stage(stage, rep, rep["action"])


def write_report(path, rep):
    if path:
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(rep, fh, indent=1)
        except OSError:
            pass


def run(a, rep):
    if a.install and a.uninstall:
        refuse("--install and --uninstall together")
    name = a.name
    if not (name == "dv" or name.startswith("dv-")) or os.path.basename(name) != name:
        refuse("only our dv-* packs may be installed, not %r" % name)
    ident = "dv/" + name
    for p in [a.moddev] + ([a.src] if a.src else []):
        if folders.unhandled_path(p):
            refuse("%s: give the folder by its drive letter (a \\\\?\\Volume{...} or device path isn't handled)" % p)
    src = os.path.realpath(os.path.abspath(a.src)) if a.src else os.path.join(BY_HAND, name)
    moddev = os.path.realpath(os.path.abspath(a.moddev))
    rep.update({"pack": src, "target": os.path.join(moddev, name), "id": ident})
    if not a.uninstall:
        info_p = os.path.join(src, "Info.json")
        if not os.path.isfile(info_p):
            refuse("no pack at %s: build it first" % src)
        if pack_id(src) != ident:
            refuse("%s is %r, not %s" % (info_p, pack_id(src), ident))
    writes = a.install or a.uninstall
    if writes:
        if os.path.dirname(moddev) == moddev:
            refuse("%s is a drive's root: the staging folder goes beside ModDev, so ModDev can't be one" % moddev)
        if not os.path.isdir(moddev):
            refuse("no ModDev folder at %s" % moddev)
        if folders.overlap(moddev, default_moddev()) and game_running():
            refuse("Railroader is running: %s" % (close_hint(src, moddev) if a.install else close_hint()))
    dst, stage = os.path.join(moddev, name), staging_dir(moddev, name)
    if writes:
        if folder_state(stage, mark=folders.STAGE_MARK) == "foreign":
            preflight(moddev, name, a.replace_foreign, a.uninstall)       # refuses, with the reason
        lock_stage(stage)
        back = recover(dst, stage)
        if back:
            rep["recovered"] = back
            print(back, flush=True)
    elif cut_off(dst, stage):
        print("note: an install was cut off part way: %s is missing and its old copy is in %s; --install or "
              "--uninstall puts it back first" % (dst, cut_off(dst, stage)))
    dst, stage = preflight(moddev, name, a.replace_foreign, a.uninstall)
    if not a.uninstall:
        for p in (dst, stage):
            if folders.overlap(src, p):
                refuse("the pack %s overlaps %s" % (src, p))
    rep.update({"staging": stage, "exists": os.path.lexists(dst)})
    if a.uninstall:
        uninstall(dst, stage, rep)
        return 0
    files = tree(src)
    rep.update({"files": len(files), "tables": "Scripts/Tables.json" in files})
    if a.install:
        install(src, dst, stage, files, rep)
    else:
        rep["action"] = "dry run: nothing written (pass --install)"
    return 0


def show(rep):
    if not QUIET:
        print(json.dumps(rep, indent=1))
    if rep.get("note"):
        print(rep["note"])


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--name", default="dv")
    ap.add_argument("--moddev", help="the ModDev folder (default: Railroader's own; on Linux, in its Proton prefix)")
    ap.add_argument("--from", dest="src", help="the pack folder to install (default output/<name>)")
    ap.add_argument("--replace-foreign", action="store_true",
                    help="replace or remove a ModDev/<name> that these tools didn't make")
    ap.add_argument("--report", help="also write what happened to this file, as JSON")
    a = ap.parse_args(argv)
    rep = {}
    folders.stop_once()     # the first Ctrl+C stops it; any after that are ignored while it stops
    try:
        if not a.moddev:        # inside: an unreadable libraryfolders.vdf is one line, not a traceback
            a.moddev = default_moddev()
        code = run(a, rep)
    except Stop as e:
        rep.setdefault("action", "not done")
        rep["exit"] = e.code
        write_report(a.report, rep)
        show(rep)
        folders.drop_locks()
        folders.fail(str(e), e.code)
    except KeyboardInterrupt:
        folders.stopping()
        rep["exit"] = 130
        write_report(a.report, rep)
        folders.drop_locks()
        done = {"installed": "installed in", "removed": "removed"}.get(rep.get("action"))
        if done:            # the moves were done: only the staging folder was still being cleared
            print("%s %s" % (done, rep.get("target")), flush=True)
            left = rep.get("staging")
            folders.fail("stopped while cleaning up%s" % ("; the next run clears %s" % left
                                                          if left and os.path.lexists(left) else ""), 130)
        folders.fail("stopped: the next run clears what this one left", 130)
    except (OSError, Leftover) as e:
        folders.stopping()
        rep["exit"] = 1
        write_report(a.report, rep)
        folders.drop_locks()
        folders.fail("FAILED: %s%s" % (e if isinstance(e, Leftover) else folders.plain(e),
                                       ": " + close_hint() if folders.in_use(getattr(e, "cause", e)) else ""), 1)
    rep["exit"] = code
    write_report(a.report, rep)
    show(rep)
    folders.drop_locks()
    return code


if __name__ == "__main__":
    sys.exit(main())
