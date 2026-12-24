"""Reproduces how Railroader 0.6.3's route search (Track.Search/Searcher.cs, over Core's AStar) behaves, so the build
can predict routes: the route it finds, and the iterations the game's planner spends on it.

A Location is (seg, end, dist): dist metres from node `end` along seg, travelling away from `end`.
A state's key follows Searcher.cs, GCostEqualityComparer, for an unposed waypoint (orientation and body ignored):
(node or None, seg, end, round(dist*10)).
A whole segment costs length * (1 - priority / 5) (Searcher.cs, GetCostToTraverseSegment), a diverging leg 20 more
and a throw 10 (HeuristicCosts.cs, AutoEngineer); partial segments cost their distance.
Switches are taken as lined normal (isThrown false), as a fresh map's are.

Not CC0 (see LICENSE): it and routes.py reproduce Railroader's own route search (Track.Search).
"""
import heapq, itertools, math

DIVERGING, THROW = 20, 10


class State:
    __slots__ = ('node', 'loc', 'clear', 'g', 'key', 'parent', 'fam')
    ORIENT = False

    def __init__(self, node, loc, clear, fam=0):
        self.node, self.loc, self.clear, self.fam = node, loc, clear, fam
        s, e, d = loc
        self.key = (node, s, e, int(round(d * 10))) + ((fam,) if State.ORIENT else ())
        self.parent = None


class Searcher:
    def __init__(self, G, goal, train_length, max_iter=5000, orient=False, goal_fam=0, goal_end=None,
                 diverging=DIVERGING, throw=THROW):
        """diverging, throw: what a diverging leg and a throw cost on top of the segment (AutoEngineer's
        HeuristicCosts unless given; checks.py span_route gives TrackSpan's)."""
        self.G, self.goal, self.L, self.max = G, goal, train_length, max_iter
        self.branch = diverging + throw
        State.ORIENT = orient
        self.orient, self.goal_fam, self.goal_end = orient, goal_fam, goal_end
        self.must = train_length > 0.1
        self.goal_pos = self.position(goal)

    # -- geometry helpers
    def position(self, loc):
        s, e, d = loc
        o = self.G.other(s, e)
        pa, pb = self.G.pos[e], self.G.pos[o]
        t = d / (self.G.length[s] or 1)
        return tuple(pa[i] + (pb[i] - pa[i]) * t for i in range(3))

    def h(self, st):
        p = self.G.pos[st.node] if st.node else self.position(st.loc)
        return math.dist(p, self.goal_pos)

    def next_back(self, node, seg):
        """Segment taken leaving `node` having arrived on `seg` (switch alignment normal); None at end of track."""
        ss = self.G.at[node]
        if node in self.G.sw:
            enter, a, b = self.G.sw[node]
            return a if seg == enter else (enter if seg in (a, b) else None)
        if len(ss) == 2:
            return ss[1] if ss[0] == seg else ss[0]
        return None

    def move_back(self, loc, dist):
        """LocationByMoving(loc, -dist), clamped at end of track; returns location (still facing the same way)."""
        s, e, d = loc
        while dist > d:
            dist -= d
            nxt = self.next_back(e, s)
            if nxt is None:
                return (s, e, 0.0)
            ne = self.G.other(nxt, e)
            s, e, d = nxt, ne, self.G.length[nxt]
        return (s, e, d - dist)

    def flipped(self, loc):
        s, e, d = loc
        return (s, self.G.other(s, e), self.G.length[s] - d)

    # -- search
    def search(self, origin):
        G = self.G
        starts = [State(None, origin, [], 0)]
        tail = self.move_back(origin, self.L) if self.must else origin
        starts.append(State(None, self.flipped(tail), [], 1))
        self.cnt = itertools.count()
        self.open = []
        self.gs = {}
        self.closed = set()
        self.best = {}
        for st in starts:
            st.g = 0.0
            self.gs[st.key] = 0.0
            self.best[st.key] = st
            heapq.heappush(self.open, (self.h(st), next(self.cnt), st))
        it = 0
        while self.open and it < self.max:
            f, _, st = heapq.heappop(self.open)
            if st.key in self.closed or self.best.get(st.key) is not st:
                continue  # stale entry (the game's queue removes these in place)
            if self.is_goal(st):
                self.iterations = it
                return st
            self.closed.add(st.key)
            self.neigh(st)
            it += 1
        self.iterations = it
        return None

    def is_goal(self, st):
        if st.node is not None:
            return False
        gs, ge, gd = self.goal
        s, e, d = st.loc
        if s != gs:
            return False
        if self.orient and ((st.fam & 1) != (self.goal_fam & 1) or (self.goal_end is not None and e != self.goal_end)):
            return False
        if e != ge:
            d = self.G.length[s] - d
        return int(round(d * 10)) == int(round(gd * 10))

    def add(self, parent, st, cost):
        g = parent.g + cost
        old = self.gs.get(st.key, math.inf)
        if st.key in self.best and g >= old:
            return None
        if st.key in self.closed:
            self.closed.discard(st.key)
        st.g = g
        st.parent = parent
        self.gs[st.key] = g
        self.best[st.key] = st
        heapq.heappush(self.open, (g + self.h(st), next(self.cnt), st))
        return st

    def goal_on(self, seg, from_node):
        gs, ge, gd = self.goal
        if seg != gs:
            return None
        return gd if ge == from_node else self.G.length[seg] - gd

    def neigh(self, st):
        G = self.G
        s, e, d = st.loc
        if st.node is not None:
            n = st.node
            last = s if st.parent is not None else None
            if n in G.sw:
                enter, a, b = G.sw[n]
                if self.must:
                    outs = [a, b] if last == enter else [enter]
                else:
                    outs = [enter, a, b]
                for seg in outs:
                    self.from_seg(st, n, seg, True, enter, a, b, last)
            elif len(G.at[n]) == 2:
                seg = G.at[n][1] if G.at[n][0] == last else G.at[n][0]
                self.from_seg(st, n, seg, False, None, None, None, last)
            return
        # mid-segment state
        gd = self.goal_on(s, e)
        if gd is not None and gd > d + 0.05:  # GoalIsInDirectionOfSearch is always true here; same-point skipped
            self.step(st, None, (s, e, gd), gd - d, gd - d, 0.0, [])
        elif gd is not None and abs(gd - d) > 0.05:
            self.step(st, None, (s, e, gd), abs(gd - d), abs(gd - d), 0.0, [])
        ahead = G.other(s, e)
        if self.must and st.parent is None:
            clears = []
            loc, num = st.loc, self.L
            while num > 0:
                ls, le, ld = loc
                num -= ld
                if num < 0:
                    break
                if le in G.sw and G.sw[le][0] == ls:
                    clears.append([le, num])
                nl = self.move_back(loc, ld + 0.001)
                if nl == loc or (nl[0] == ls and nl[2] == 0.0):
                    break
                loc = nl
                num -= 0.001
            dist = G.length[s] - d
            self.step(st, ahead, (s, e, G.length[s]), dist, dist, 0.0, clears)
            return
        dist = G.length[s] - d
        self.step(st, ahead, (s, e, G.length[s]), dist, dist, 0.0, [])

    def from_seg(self, st, n, seg, is_sw, enter, a, b, last):
        G = self.G
        if last is not None and seg == last:
            return
        from_leg = is_sw and last in (a, b)
        to_leg = is_sw and seg in (a, b)
        if self.must and from_leg and to_leg:
            return
        div = is_sw and seg == b
        L = G.length[seg]
        cost = L * (1 + (-G.prio[seg]) / 5)
        branch = self.branch if div else 0.0
        clears = []
        if self.must and from_leg and seg == enter:
            clears.append([n, self.L])
        gd = self.goal_on(seg, n)
        if gd is not None:
            self.step(st, None, (seg, n, gd), gd, gd, 0.0, clears)
            return
        self.step(st, G.other(seg, n), (seg, n, L), L, cost, branch, clears)

    def step(self, parent, node, loc, step_dist, seg_cost, branch, add_clears):
        G = self.G
        lst = [list(c) for c in parent.clear]
        for c in add_clears:
            for i, x in enumerate(lst):
                if not c[1] > x[1]:
                    lst.insert(i, list(c))
                    break
            else:
                lst.append(list(c))
        keep = []
        for c in reversed(lst):
            if c[1] > step_dist:
                c[1] -= step_dist
                keep.append(c)
                continue
            if node is None:
                c[1] = 0.0
                keep.append(c)
                continue
            # the head has cleared switch c[0]: a stop past it, then a reversal back into its legs
            ps, pe, pd = parent.loc
            if parent.node is not None:
                mid = (loc[0], loc[1], min(c[1], G.length[loc[0]]))
            else:
                mid = (ps, pe, min(pd + c[1], G.length[ps]))
            m = self.add(parent, State(None, mid, [], parent.fam), c[1])
            src = m if m is not None else self.best.get((None, mid[0], mid[1], int(round(mid[2] * 10))) + ((parent.fam,) if State.ORIENT else ()))
            sw = c[0]
            enter = G.sw[sw][0]
            far = G.other(enter, sw)
            if src is not None:
                self.add(src, State(sw, (enter, far, G.length[enter]), [], parent.fam ^ 3), 0.0)
        keep.reverse()
        self.add(parent, State(node, loc, keep, parent.fam), seg_cost + branch)
