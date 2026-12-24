"""Track segment priority: a class for each DV track, from its name and the track around it, and a number for each
class from priority.json, plus per-track overrides there.

    python -I tools/track/priority.py [graph.json] [--rules FILE] [--list CLASS]    the classes, counts and numbers

What Railroader 0.6.3 does with a segment's priority (Map.json; an int, -2..2 in the editor's own range):
  Route search (Auto Engineer, the waypoint picker, span routes): a whole segment costs length * (1 - priority / 5),
      so +1 is 0.8 a metre and -2 is 1.4.
  Switches: of a switch's two legs the higher priority is the normal one (taken when the switch isn't thrown); on a
      tie the straighter leg. Whatever asks for the normal leg follows it: the switch geometry, the map's switch
      marks, a train running through, the route search.
  Diamonds: over 65 degrees, the higher pair is drawn as the through road (its ties straight through); at 65 or
      less the ties are an hourglass and priority plays no part (DV's grade crossings).
Nothing else reads it: not signals, speed limits or the map's track drawing.

Classes, decided per DV track (a segment takes its track's):
  main          not a yard track ([Y]) and on a through road: from DV's long Road tracks, along plain joins and
                switch stems to their through legs ("[track through]"), never into a diverging leg; and the
                links between through roads (junction curves, wye legs, crossovers)
  yard-through  a yard track on that through road (where DV runs the line through a yard track), or an inbound or
                outbound track (DV's arrival and departure tracks)
  yard-ladder   a yard connection track ([--]), or any other non-yard track by a yard, off the through road and not
                a dead end: ladder switches, yard leads, station loops
  siding        any other yard track (storage, loading for the industries, parking, passenger), and a passing
                loop out on the line
  spur          a non-yard track on a dead-end branch off the rest
At a switch the diverging leg's priority is held at or below the through leg's, so the normal leg stays DV's
through leg (which the game already picks on geometry at every DV switch).
"""
import collections, heapq, json, math, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, "priority.json")
CLASSES = ("main", "yard-through", "yard-ladder", "siding", "spur")
SEED_ROAD = re.compile(r"Road_\d")   # DV's own "Road N" tracks, not the "[#] Road N" pieces by stations
SEED_LEN = 500.0                     # m: a Road track at least this long is on a through road
LIMITS = (-2, 2)                     # the editor's range; 5 or more would make a segment free or negative


def _no_constant(c):
    raise ValueError("%s isn't JSON" % c)


def load(path=RULES):
    """The rules file as a dict, read as UTF-8 with or without a BOM. One clear line (SystemExit) if it won't do: it
    must parse, hold "classes" with a whole number from -2 to 2 for each class and no other class, and in
    "overrides" (if there are any) a class name or such a number for each track. build.py reads it before it starts,
    so a slip stops the build at once; whether an override's track exists is only known once DV's track is read
    (assign)."""
    def stop(why):
        raise SystemExit("%s %s: fix it and run again" % (path, why))

    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        raise SystemExit("can't read %s: %s" % (path, e.strerror or e))
    try:
        r = json.loads(raw.decode("utf-8-sig"), parse_constant=_no_constant)
    except UnicodeDecodeError:
        stop("isn't UTF-8 text")
    except json.JSONDecodeError as e:
        stop("isn't valid JSON (line %d, column %d: %s)" % (e.lineno, e.colno, e.msg))
    except ValueError as e:
        stop("isn't valid JSON (%s)" % e)
    names = ", ".join(CLASSES)
    whole = "a whole number from %d to %d" % LIMITS
    fits = lambda v: isinstance(v, int) and not isinstance(v, bool) and LIMITS[0] <= v <= LIMITS[1]
    if not isinstance(r, dict) or not isinstance(r.get("classes"), dict):
        stop('has no "classes": it needs one, with %s for each of %s' % (whole, names))
    classes = {k: v for k, v in r["classes"].items() if not k.startswith("_")}
    for k in CLASSES:
        if k not in classes:
            stop('has no number for the class "%s"' % k)
    for k, v in classes.items():
        if k not in CLASSES:
            stop('has a class "%s"; the classes are %s' % (k, names))
        if not fits(v):
            stop('gives the class "%s" %s; it must be %s' % (k, json.dumps(v), whole))
    over = r.get("overrides", {})
    if not isinstance(over, dict):
        stop('"overrides" must be an object, a DV track id to a class name or a number')
    for k, v in over.items():
        if k.startswith("_"):
            continue
        if isinstance(v, str):
            if v not in CLASSES:
                stop('gives the track "%s" the class "%s"; the classes are %s' % (k, v, names))
        elif not fits(v):
            stop('gives the track "%s" %s; it must be a class name or %s' % (k, json.dumps(v), whole))
    return r


def track_of(seg):
    return seg["_dv"][0][0]


def role(tid):
    """A yard track's role from its DV name: conn for [--], else the last letters (I, O, S, L, P, LP, SP, D, ...)."""
    code = tid.split("_", 2)[2] if tid.count("_") >= 2 else ""
    code = re.split(r"[~@]", code)[0]
    if "--" in code or code.strip("-_") == "":
        return "conn"
    return re.sub(r"\d+$", "", code.split("-")[-1]) or code


def switches(S, at, tid):
    """{node: (stem, through leg, diverging leg)} for each DV switch: the node both legs of junction J<id> start at."""
    out = {}
    for n, ss in at.items():
        if len(ss) != 3:
            continue
        legs = collections.defaultdict(dict)
        for x in ss:
            t = tid[x]
            if t[:1] == "J" and t[-2:] in (".T", ".D"):
                legs[t[:-2]][t[-1]] = x
        pair = [v for v in legs.values() if len(v) == 2]
        if len(pair) == 1:
            t, d = pair[0]["T"], pair[0]["D"]
            out[n] = ([x for x in ss if x not in (t, d)][0], t, d)
    return out


def _road_distance(S, at, through, n0, n1, cap):
    """Metres from node n0 to n1 over through-road segments only (either way), or past cap."""
    best, q = {n0: 0.0}, [(0.0, n0)]
    while q:
        d, n = heapq.heappop(q)
        if n == n1:
            return d
        if d > cap or d > best.get(n, math.inf):
            continue
        for x in at[n]:
            if x in through:
                m = S[x]["b"] if S[x]["a"] == n else S[x]["a"]
                if d + S[x]["_length"] < best.get(m, math.inf):
                    best[m] = d + S[x]["_length"]
                    heapq.heappush(q, (best[m], m))
    return math.inf


def classify(graph):
    """{segment id: class} and {DV track id: class} for a converted graph ({"nodes", "segments"} with _dv)."""
    S = graph["segments"]
    tid = {sid: track_of(s) for sid, s in S.items()}
    at = collections.defaultdict(list)
    for sid in sorted(S):
        at[S[sid]["a"]].append(sid)
        at[S[sid]["b"]].append(sid)
    yard = lambda sid: tid[sid].startswith("Y_")

    sw = switches(S, at, tid)

    def onward(sid, n):
        """Segments a train on sid reaching node n may go on to along the through road."""
        if len(at[n]) == 2:
            return [x for x in at[n] if x != sid]
        if n not in sw:
            return []
        stem, thr, _ = sw[n]
        return [thr] if sid == stem else [stem] if sid == thr else []   # never into or out of a diverging leg

    length = collections.Counter()
    for sid, s in S.items():
        length[tid[sid]] += s["_length"]
    through = set()
    todo = [sid for sid in sorted(S) if SEED_ROAD.match(tid[sid]) and length[tid[sid]] >= SEED_LEN]
    while todo:
        sid = todo.pop()
        if sid in through:
            continue
        through.add(sid)
        for n in (S[sid]["a"], S[sid]["b"]):
            todo += [x for x in onward(sid, n) if x not in through]
    # a yard track stays on the through road only where both its ends join it
    changed = True
    while changed:
        changed = False
        for sid in sorted(through):
            if yard(sid) and any(not [x for x in at[n] if x != sid and x in through]
                                 for n in (S[sid]["a"], S[sid]["b"])):
                through.discard(sid)
                changed = True
    # dead-end branches of non-yard track
    deg = {n: len(v) for n, v in at.items()}
    gone, spur = set(), set()
    todo = sorted(n for n, d in deg.items() if d == 1)
    while todo:
        n = todo.pop()
        live = [x for x in at[n] if x not in gone]
        if len(live) != 1 or yard(live[0]) or live[0] in through:
            continue
        sid = live[0]
        gone.add(sid)
        spur.add(sid)
        for m in (S[sid]["a"], S[sid]["b"]):
            deg[m] -= 1
            if deg[m] == 1:
                todo.append(m)
    # links between two through roads (junction curves, wye legs, crossovers): a run of other non-yard track from a
    # switch on one through road to a switch on another, or on the same one but over half again as far round by it
    # (a passing loop runs beside its road, about as long)
    on_road = lambda n: n in sw and sw[n][0] in through and sw[n][1] in through
    link = set()
    seen = set()
    for n0 in sorted(sw):
        if not on_road(n0) or sw[n0][2] in through or yard(sw[n0][2]) or sw[n0][2] in spur:
            continue
        run, sid, n = [], sw[n0][2], n0
        while sid not in seen and not yard(sid) and sid not in through and sid not in spur:
            run.append(sid)
            n = S[sid]["b"] if S[sid]["a"] == n else S[sid]["a"]
            if len(at[n]) != 2:
                break
            sid = [x for x in at[n] if x != sid][0]
        seen.update(run)
        if not run or len(at[n]) != 3 or not on_road(n) or run[-1] != sw[n][2]:
            continue
        m = sum(S[x]["_length"] for x in run)
        if _road_distance(S, at, through, n0, n, 1.5 * m + 50.0) > 1.5 * m + 50.0:
            link.update(run)
    ends = collections.defaultdict(set)
    for sid in S:
        ends[tid[sid]].update((S[sid]["a"], S[sid]["b"]))

    def by_yard(sid):
        """Off the through road by a yard: the track touches a yard track or a station switch (JS-...), not only
        line switches (JW-...), as a passing loop out on the line does."""
        return any(yard(x) or tid[x].startswith("JS-") for n in ends[tid[sid]] for x in at[n])
    seg = {}
    for sid in S:
        if yard(sid):
            r = role(tid[sid])
            seg[sid] = ("yard-through" if sid in through or r in ("I", "O")
                        else "yard-ladder" if r == "conn" else "siding")
        else:
            seg[sid] = ("main" if sid in through or sid in link else "spur" if sid in spur
                        else "yard-ladder" if by_yard(sid) else "siding")
    trk = {}
    for sid in sorted(S):   # a track's class: its first segment's (they agree but for the odd dead-end piece)
        trk.setdefault(tid[sid], seg[sid])
    for sid in S:
        seg[sid] = trk[tid[sid]]
    return seg, trk


def assign(graph, rules):
    """{segment id: priority} (zeros left out), and a report: counts by class, overrides used, legs held."""
    S = graph["segments"]
    seg, trk = classify(graph)
    num = lambda v: rules["classes"][v] if isinstance(v, str) else v
    over = {k: v for k, v in rules.get("overrides", {}).items() if not k.startswith("_")}
    unknown = sorted(k for k in over if k not in trk)
    if unknown:
        raise SystemExit("priority.json's overrides name tracks that DV doesn't have: %s. Fix it and run again."
                         % ", ".join(unknown[:10]))
    prio = {sid: num(over.get(track_of(S[sid]), seg[sid])) for sid in S}
    # the diverging leg never above the through leg of its own switch
    at = collections.defaultdict(list)
    for sid in sorted(S):
        at[S[sid]["a"]].append(sid)
        at[S[sid]["b"]].append(sid)
    tid = {sid: track_of(s) for sid, s in S.items()}
    segs_of = collections.defaultdict(list)
    for sid in sorted(S):
        segs_of[tid[sid]].append(sid)
    held = []
    for n, (_, t, d) in sorted(switches(S, at, tid).items()):
        if prio[d] > prio[t]:
            held.append(tid[d])
            for x in segs_of[tid[d]]:
                prio[x] = prio[t]
    counts = {k: {"tracks": 0, "segments": 0, "km": 0.0} for k in CLASSES}
    for t, c in trk.items():
        counts[c]["tracks"] += 1
    for sid, c in seg.items():
        counts[c]["segments"] += 1
        counts[c]["km"] += S[sid]["_length"] / 1000.0
    for c in counts.values():
        c["km"] = round(c["km"], 1)
    report = {"classes": counts, "numbers": {k: rules["classes"][k] for k in CLASSES},
              "overrides": sorted(over), "divergingLegsHeld": sorted(set(held)),
              "segmentsByPriority": dict(sorted(collections.Counter(prio.values()).items()))}
    return {sid: p for sid, p in prio.items() if p}, report


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # the work folder: DVRR_WORK (build.py sets it), else output/by-hand
    work = os.environ.get("DVRR_WORK") or os.path.join(os.path.dirname(os.path.dirname(HERE)), "output", "by-hand")
    ap.add_argument("graph", nargs="?", default=os.path.join(work, "out", "graph-merged.json"))
    ap.add_argument("--rules", default=RULES)
    ap.add_argument("--list", choices=CLASSES, help="also list the DV tracks of this class")
    a = ap.parse_args(argv)
    with open(a.graph, encoding="utf-8") as fh:
        g = json.load(fh)["graph"]
    prio, rep = assign(g, load(a.rules))
    print(json.dumps(rep, indent=1))
    if a.list:
        _, trk = classify(g)
        print("\n".join(sorted(t for t, c in trk.items() if c == a.list)))


if __name__ == "__main__":
    main()
