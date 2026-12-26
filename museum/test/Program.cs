using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using DvMuseum.Core;
using Newtonsoft.Json.Linq;

static class Program
{
    static int _fails;

    static void Check(bool ok, string what)
    {
        Console.WriteLine((ok ? "ok    " : "FAIL  ") + what);
        if (!ok) _fails++;
    }

    static int Main(string[] args)
    {
        if (args.Length < 1) { Console.WriteLine("usage: MuseumTests <Map.json> [export folder] [Tables.json with museumSigns]"); return 2; }
        string text = File.ReadAllText(args[0]);
        var original = JObject.Parse(text);
        var map = JObject.Parse(text);

        var plan = GraphTests(original, map);
        if (plan == null) return 1;
        FrameTests(plan);
        GeometryTests(plan, map, args.Length > 1 && args[1] != "-" ? args[1] : null, args.Length > 2 ? args[2] : null);

        Console.WriteLine(_fails == 0 ? "all checks passed" : _fails + " checks failed");
        return _fails == 0 ? 0 : 1;
    }

    // ---------------------------------------------------------------- the Map.json edit
    static Plan GraphTests(JObject original, JObject map)
    {
        var plan = GraphEdit.Apply(map, out string why);
        Check(plan != null, "the edit takes the built map" + (why != null ? " (" + why + ")" : ""));
        if (plan == null) return null;

        var g0 = (JObject)original["graph"];
        var g1 = (JObject)map["graph"];
        var tt0 = (JObject)g0["turntables"][Layout.TurntableId];
        var tt1 = (JObject)g1["turntables"][Layout.TurntableId];
        Check((double)tt1["radius"] == 26.0, "radius is 26");
        var rimIds = new HashSet<string>(((JArray)tt1["nodeIds"]).Select(t => (string)t));
        Check(JToken.DeepEquals(tt0["nodeIds"], tt1["nodeIds"]), "the rim's node ids are the same");
        double cx = plan.CentreX, cz = plan.CentreZ;

        double worstR = 0, worstAngle = 0;
        bool yRotSame = true;
        foreach (string id in rimIds)
        {
            var p0 = (JArray)g0["nodes"][id]["position"];
            var p1 = (JArray)g1["nodes"][id]["position"];
            double r1 = Math.Sqrt(Sq((double)p1[0] - cx) + Sq((double)p1[2] - cz));
            worstR = Math.Max(worstR, Math.Abs(r1 - 26));
            double a0 = Math.Atan2((double)p0[0] - cx, (double)p0[2] - cz), a1 = Math.Atan2((double)p1[0] - cx, (double)p1[2] - cz);
            worstAngle = Math.Max(worstAngle, Math.Abs(a1 - a0) * 180 / Math.PI);
            yRotSame &= (double)p0[1] == (double)p1[1] && JToken.DeepEquals(g0["nodes"][id]["rotation"], g1["nodes"][id]["rotation"]);
        }
        Check(worstR < 0.001, $"every rim node is 26 m out (worst {worstR:F4} m off)");
        Check(worstAngle < 0.001, $"every rim node keeps its angle (worst {worstAngle:F5} deg)");
        Check(yRotSame, "rim nodes keep their height and rotation");

        // nothing else in the graph changed
        int otherNodes = 0, changedOther = 0;
        foreach (var kv in (JObject)g0["nodes"])
        {
            if (rimIds.Contains(kv.Key)) continue;
            otherNodes++;
            if (!JToken.DeepEquals(kv.Value, g1["nodes"][kv.Key])) changedOther++;
        }
        Check(changedOther == 0 && ((JObject)g1["nodes"]).Count == ((JObject)g0["nodes"]).Count, $"the other {otherNodes} nodes are untouched");
        Check(JToken.DeepEquals(g0["segments"], g1["segments"]), "segments are untouched (ends, priorities, flags)");
        var t0 = (JObject)tt0.DeepClone(); t0.Remove("radius");
        var t1 = (JObject)tt1.DeepClone(); t1.Remove("radius");
        Check(JToken.DeepEquals(t0, t1), "the turntable changes only its radius");
        foreach (var kv in (JObject)g0["turntables"])
            if (kv.Key != Layout.TurntableId && !JToken.DeepEquals(kv.Value, g1["turntables"][kv.Key]))
                Check(false, "turntable " + kv.Key + " is untouched");
        Check(JToken.DeepEquals(original["objects"], map["objects"]) && JToken.DeepEquals(original["spawns"], map["spawns"]),
              "map objects and spawns are untouched");

        // the 26 tracks: lengths
        Check(plan.RimSegments.Count == 26, "26 tracks meet the table");
        int stalls = 0;
        double minStall = 1e9, maxStall = 0, lead = 0;
        foreach (var kv in plan.RimSegments)
        {
            var s = g1["segments"][kv.Key];
            var pa = (JArray)g1["nodes"][(string)s["a"]]["position"];
            var pb = (JArray)g1["nodes"][(string)s["b"]]["position"];
            double len = Math.Sqrt(Sq((double)pa[0] - (double)pb[0]) + Sq((double)pa[1] - (double)pb[1]) + Sq((double)pa[2] - (double)pb[2]));
            if (kv.Key.StartsWith("SY_CS_M-")) { stalls++; minStall = Math.Min(minStall, len); maxStall = Math.Max(maxStall, len); }
            else lead = len;
            Check(kv.Value, kv.Key + "'s A end is its table end");
        }
        Check(stalls == 25, "25 of them are museum stalls");
        Check(Math.Abs(minStall - 38.1) < 0.05 && Math.Abs(maxStall - 38.1) < 0.05, $"stalls are 38.1 m (from {minStall:F2} to {maxStall:F2})");
        Check(Math.Abs(lead - 14.12) < 0.05, $"the lead is 14.12 m ({lead:F2})");
        Check(plan.LeadSlot == 14, "the lead is stop 14");
        Check(plan.UsedSlots.Count == 26, "26 stops have track");

        // ops: only the museum's spans, only their table ends
        int diffs = 0;
        Diff(original["ops"], map["ops"], "ops", ref diffs, out var paths);
        bool interchange = map["ops"]?["areas"]?["A.CS"]?["industries"]?["M.CSM"] != null;
        Console.WriteLine("      this map " + (interchange ? "still has" : "has no") + " museum interchange (M.CSM)");
        Check(plan.SpansMoved == 1 && diffs == 1, $"one span end moved ({plan.SpansMoved} by the edit, {diffs} in the file)");
        Check(paths.All(p => p.Item2.EndsWith("|a|2.000") && p.Item1.EndsWith("|a|5.000")), "from 5 m to 2 m off the table end");
        Check(paths.All(p => p.Item3.Contains("/E.CSM/")), "in the museum shop's repair span only");

        // the shop's repair span still takes a B-65 and its tender: the game measures a cut as the cars' lengths
        // plus the gaps between them (16.0 m engine, 13.7 m tender, and at most about 1 m of drawbar)
        var shop = map["ops"]["areas"]["A.CS"]["industries"]["E.CSM"]["trackSpans"]["t"];
        float spanLen = SpanLength(map, (string)shop[0], (string)shop[1]);
        const float b65 = 16.0f + 13.7f + 1.0f;
        Check(spanLen >= b65, $"M-26's repair span is {spanLen:F2} m, a B-65 and tender need about {b65:F1} m");

        // the edit refuses its own output
        var again = GraphEdit.Apply((JObject)map.DeepClone(), out string why2);
        Check(again == null && why2 != null && why2.Contains("radius"), "the edit refuses a map that has it already: " + why2);
        var moved = (JObject)original.DeepClone();
        ((JArray)moved["graph"]["turntables"][Layout.TurntableId]["position"])[0] = 2213.0;
        Check(GraphEdit.Apply(moved, out _) == null, "the edit refuses a table that has moved");
        return plan;
    }

    /// <summary>A span on one straight segment, from two "seg|end|metres" strings.</summary>
    static float SpanLength(JObject map, string from, string to)
    {
        var pf = from.Split('|'); var pt = to.Split('|');
        var s = map["graph"]["segments"][pf[0]];
        var pa = Pos(map["graph"]["nodes"][(string)s["a"]]); var pb = Pos(map["graph"]["nodes"][(string)s["b"]]);
        float len = (pb - pa).Length;
        float d0 = float.Parse(pf[2], CultureInfo.InvariantCulture), d1 = float.Parse(pt[2], CultureInfo.InvariantCulture);
        float fromA0 = pf[1] == "a" ? d0 : len - d0, fromA1 = pt[1] == "a" ? d1 : len - d1;
        return Math.Abs(fromA1 - fromA0);
    }

    static void Diff(JToken a, JToken b, string path, ref int n, out List<Tuple<string, string, string>> found)
    {
        found = new List<Tuple<string, string, string>>();
        DiffInto(a, b, path, ref n, found);
    }

    static void DiffInto(JToken a, JToken b, string path, ref int n, List<Tuple<string, string, string>> found)
    {
        if (a is JObject oa && b is JObject ob)
        {
            foreach (var kv in oa) DiffInto(kv.Value, ob[kv.Key], path + "/" + kv.Key, ref n, found);
            foreach (var kv in ob) if (oa[kv.Key] == null) { n++; found.Add(Tuple.Create("", kv.Value.ToString(), path)); }
            return;
        }
        if (a is JArray aa && b is JArray ab && aa.Count == ab.Count)
        {
            for (int i = 0; i < aa.Count; i++) DiffInto(aa[i], ab[i], path + "/" + i, ref n, found);
            return;
        }
        if (!JToken.DeepEquals(a, b)) { n++; found.Add(Tuple.Create(a?.ToString() ?? "", b?.ToString() ?? "", path)); }
    }

    // ---------------------------------------------------------------- the save frame
    static void FrameTests(Plan plan)
    {
        var f = new Frame(plan.RimSegments, Layout.BridgeSegmentId, Layout.Delta);
        const string stall = "SY_CS_M-10-P.0";
        Check(f.ToMap(stall, 10f, true) == 21f, "a stall car 10 m off the 26 m rim is 21 m off the 15 m rim");
        Check(f.ToMap(stall, 10f, false) == 10f, "a stall car's distance from its buffer end doesn't change");
        Check(f.ToMap(Layout.BridgeSegmentId, 26f, true) == 15f && f.ToMap(Layout.BridgeSegmentId, 26f, false) == 15f,
              "the bridge's middle is 26 m from either end with the mod and 15 m without");
        Check(f.ToMap("SH_Road_30.2", 3f, true) == 3f, "other track doesn't change");
        Check(f.ToMap(null, 3f, true) == 3f, "a location with no segment passes through");

        // round trip, every valid place on the bigger table's tracks
        bool rt = true, valid15 = true;
        for (float d = 0; d <= 38.1f; d += 0.05f)
            foreach (bool a in new[] { true, false })
            {
                float m = f.ToMap(stall, d, a);
                rt &= Math.Abs(f.FromMap(stall, m, a) - d) < 1e-4f;
                valid15 &= m >= -1e-4f && m <= 49.1f + 1e-4f;
            }
        for (float d = 0; d <= 52f; d += 0.05f)
            foreach (bool a in new[] { true, false })
                rt &= Math.Abs(f.FromMap(Layout.BridgeSegmentId, f.ToMap(Layout.BridgeSegmentId, d, a), a) - d) < 1e-4f;
        Check(rt, "write then read gives back the same place, on stalls and on the bridge");
        Check(valid15, "every stall place with the mod is a valid place without it");

        // the other way: a save from the map without the mod, read with it
        int bad = 0, total = 0;
        for (float d = 0; d <= 49.1f; d += 0.1f) { total++; if (f.FromMap(stall, d, true) < 0) bad++; }
        Check(bad > 0, $"car centres within 11 m of the old rim land in the new pit ({bad} of {total} sample places): the mod pulls them back onto the stall");

        // fitting a car's wheels onto a segment: a 16 m engine (wheel bounds 7.7 m ahead and behind its middle)
        // whose middle came out 3 m into the pit on a 38.1 m stall
        Check(Frame.Fit(-3f, 38.1f, 7.7f, 7.7f, out float fit) && Math.Abs(fit - 7.75f) < 1e-4f, $"a car in the pit moves out until its wheels are on: middle at {fit:F2} m");
        Check(Frame.Fit(20f, 38.1f, 7.7f, 7.7f, out fit) && fit == 20f, "a car already on stays where it is");
        Check(Frame.Fit(37f, 38.1f, 7.7f, 7.7f, out fit) && Math.Abs(fit - 30.35f) < 1e-4f, "a car past the buffer moves back");
        Check(!Frame.Fit(10f, 30f, 15.5f, 15.5f, out _), "a car longer than its segment doesn't fit (Lost Cars)");
        // removing the mod: a car on the bridge more than 15 m out is past the small bridge's end
        float onSmall = f.ToMap(Layout.BridgeSegmentId, 26f + 17f, true);
        Check(onSmall > 30f, $"a car 17 m from the big bridge's middle is at {onSmall:F1} m on the 30 m bridge: past its end without the mod");
    }

    // ---------------------------------------------------------------- the roundhouse
    static void GeometryTests(Plan plan, JObject map, string exportDir, string tablesPath)
    {
        var stallSlots = plan.UsedSlots.Where(s => s != plan.LeadSlot).ToList();
        var lod0 = Roundhouse.Build(plan.BaseYaw, stallSlots, true, out var floor);
        var lod1 = Roundhouse.Build(plan.BaseYaw, stallSlots, false, out _);
        Console.WriteLine($"      LOD0: {lod0.Pos.Count} vertices, {lod0.TriangleCount} triangles, {lod0.Solids.Count} solids; " +
                          $"LOD1: {lod1.Pos.Count} vertices, {lod1.TriangleCount} triangles; floor rects {floor.Count}");
        Check(lod0.TriangleCount < 40000 && lod1.TriangleCount < lod0.TriangleCount, "triangle budget");
        Check(Roundhouse.Runs(new SortedSet<int>(stallSlots)).Count == 1, "the stalls make one run of bays");

        var solids = lod0.Solids;
        var planes = solids.Select(Planes).ToList();
        var grid = new Grid(solids, 4f);
        float cx = (float)plan.CentreX, cy = (float)plan.CentreY, cz = (float)plan.CentreZ;

        // 1) the car envelope along every track near the museum: 2.1336 m either side of the centreline (the
        // game's nearest lineside board), from the rail to 5.9 m up, must be clear of every solid
        var nodes = (JObject)map["graph"]["nodes"];
        var segs = (JObject)map["graph"]["segments"];
        double worst = double.MaxValue; string worstWhat = "";
        int tracks = 0, samples = 0;
        var heights = new[] { 0.15f, 1f, 2f, 3f, 4f, 4.9f, 5.9f };
        foreach (var kv in segs)
        {
            var pa = Pos(nodes[(string)kv.Value["a"]]); var pb = Pos(nodes[(string)kv.Value["b"]]);
            var ra = Rot(nodes[(string)kv.Value["a"]]); var rb = Rot(nodes[(string)kv.Value["b"]]);
            if (Plan2(pa, cx, cz) > 100 && Plan2(pb, cx, cz) > 100) continue;
            tracks++;
            var curve = Curve(pa, ra, pb, rb);
            float len = (pb - pa).Length;
            int n = Math.Max(2, (int)(len / 0.25f));
            for (int i = 0; i <= n; i++)
            {
                float t = i / (float)n;
                var p = Bez(curve, t);
                var tan = (Bez(curve, Math.Min(1, t + 0.01f)) - Bez(curve, Math.Max(0, t - 0.01f)));
                var side = new V3(tan.Z, 0, -tan.X).Normalized;
                var local = new V3(p.X - cx, p.Y - cy, p.Z - cz);
                samples++;
                for (float o = -2.1336f; o <= 2.1337f; o += 0.1f)
                    foreach (float h in heights)
                    {
                        var q = local + side * o + new V3(0, h, 0);
                        int hit = grid.Inside(q, planes);
                        if (hit >= 0)
                        {
                            double depth = 2.1336 - Math.Abs(o);
                            if (depth < worst) { worst = depth; worstWhat = $"{kv.Key} at {t:F2}, {o:F2} m across, {h} m up, in {solids[hit].Tag}"; }
                        }
                    }
            }
        }
        Check(worst == double.MaxValue, $"car envelope clear on {tracks} tracks near the museum ({samples} places)" + (worst == double.MaxValue ? "" : ": " + worstWhat));

        // the nearest solid to any stall's centreline below 5.9 m, as a number
        double nearest = double.MaxValue; string nearestWhat = "";
        foreach (var kv in plan.RimSegments)
        {
            var s = segs[kv.Key];
            var pa = Pos(nodes[(string)s["a"]]); var pb = Pos(nodes[(string)s["b"]]);
            var la = new V3(pa.X - cx, 0, pa.Z - cz); var lb = new V3(pb.X - cx, 0, pb.Z - cz);
            foreach (var sol in solids)
            {
                if (sol.MinY > 5.9f || sol.MaxY < 0.1f) continue;
                foreach (var c in sol.C)
                {
                    double along = V3.Dot(c - la, (lb - la).Normalized);
                    if (along < 0 || along > (lb - la).Length) continue;
                    double d = DistToSegment2(c, la, lb);
                    if (d < nearest) { nearest = d; nearestWhat = kv.Key + ", " + sol.Tag; }
                }
            }
        }
        Console.WriteLine($"      nearest solid corner to a museum track's centreline, under 5.9 m: {nearest:F3} m ({nearestWhat})");
        Check(nearest >= 2.1336, "no corner nearer than 2.1336 m");

        // 2) the bridge's sweep: nothing at all inside 26.2 m of the centre from the pit floor to 9 m up
        int sweepHits = 0; string sweepWhat = "";
        for (float r = 0; r <= 26.2f; r += 0.4f)
            for (float a = 0; a < 360; a += 0.5f)
                for (float h = -3f; h <= 9f; h += 0.5f)
                {
                    var q = new V3(r * (float)Math.Sin(a * Math.PI / 180), h, r * (float)Math.Cos(a * Math.PI / 180));
                    int hit = grid.Inside(q, planes);
                    if (hit >= 0) { sweepHits++; sweepWhat = solids[hit].Tag; }
                }
        Check(sweepHits == 0, "the bridge sweeps clear: nothing within 26.2 m of the centre below 9 m" + (sweepHits > 0 ? " (" + sweepWhat + ")" : ""));
        float innermost = solids.Where(s => s.MinY < 9).Min(s => s.C.Min(c => (float)Math.Sqrt(c.X * c.X + c.Z * c.Z)));
        Console.WriteLine($"      innermost solid below 9 m: {innermost:F2} m from the centre");

        // 3) the door wall and the sign room
        float frontInner = solids.Where(s => s.Tag == "front pier").Min(s => s.C.Min(c => (float)Math.Sqrt(c.X * c.X + c.Z * c.Z)));
        Check(frontInner >= 32f, $"the door wall stands {frontInner:F2} m out at its nearest (at least 32)");
        int signHits = 0;
        foreach (int slot in stallSlots)
        {
            float b = (float)Layout.SlotYaw(plan.BaseYaw, slot) + Roundhouse.Half;   // a boundary between stalls
            for (float r = 27.0f; r <= 32.8f; r += 0.1f)
                for (float u = -0.5f; u <= 0.5f; u += 0.1f)
                    for (float h = 0f; h <= 4f; h += 0.25f)
                    {
                        double a = b * Math.PI / 180;
                        var q = new V3(r * (float)Math.Sin(a) + u * (float)Math.Cos(a), h, r * (float)Math.Cos(a) - u * (float)Math.Sin(a));
                        if (grid.Inside(q, planes) >= 0) signHits++;
                    }
        }
        Check(signHits == 0, "sign room between the pit and the door wall, 1 m wide on each stall boundary, 27 to 32.8 m out, 4 m tall");
        if (tablesPath != null) SignTests(plan, tablesPath, solids, planes, grid);
        float maxTop = solids.Max(s => s.MaxY);
        float outer = solids.Max(s => s.C.Max(c => (float)Math.Sqrt(c.X * c.X + c.Z * c.Z)));
        Console.WriteLine($"      top {maxTop:F1} m above the rail, outermost {outer:F1} m from the centre");

        if (exportDir != null)
        {
            Directory.CreateDirectory(exportDir);
            WriteObj(lod0, Path.Combine(exportDir, "roundhouse-lod0.obj"));
            WriteObj(lod1, Path.Combine(exportDir, "roundhouse-lod1.obj"));
            WriteTracks(map, plan, Path.Combine(exportDir, "tracks.obj"));
            Console.WriteLine("      wrote OBJ files to " + exportDir);
        }
    }

    /// <summary>
    /// The museum name boards the map posts (Tables.json museumSigns): each board, taken as 0.6 m wide, 0.15 m
    /// deep and 2.5 m tall at its pose, must be clear of the building, and the view from its face straight back to
    /// the pit's edge must be open, so the board can be read from the table.
    /// </summary>
    static void SignTests(Plan plan, string tablesPath, List<Solid> solids, List<List<(V3 n, V3 p)>> planes, Grid grid)
    {
        JToken signs = null;
        foreach (var t in JObject.Parse(File.ReadAllText(tablesPath)).Descendants())
            if (t is JProperty jp && jp.Name == "museumSigns") { signs = jp.Value; break; }
        if (!(signs is JArray list) || list.Count == 0) { Check(false, "museum signs found in " + tablesPath); return; }
        float cx = (float)plan.CentreX, cy = (float)plan.CentreY, cz = (float)plan.CentreZ;
        int clash = 0, blocked = 0; double rMin = 1e9, rMax = 0, nearestSolid = 1e9;
        string clashWhat = "", blockWhat = "";
        foreach (var s in list)
        {
            var c = new V3((float)(double)s["px"] - cx, (float)(double)s["py"] - cy, (float)(double)s["pz"] - cz);
            float r = (float)Math.Sqrt(c.X * c.X + c.Z * c.Z);
            rMin = Math.Min(rMin, r); rMax = Math.Max(rMax, r);
            var toCentre = new V3(-c.X, 0, -c.Z).Normalized;
            var across = new V3(toCentre.Z, 0, -toCentre.X);
            for (float u = -0.3f; u <= 0.301f; u += 0.1f)
                for (float h = 0f; h <= 2.5f; h += 0.25f)
                {
                    for (float d = -0.075f; d <= 0.076f; d += 0.075f)
                    {
                        int hit = grid.Inside(c + across * u + toCentre * d + new V3(0, h, 0), planes);
                        if (hit >= 0) { clash++; clashWhat = (string)s["stall"] + " in " + solids[hit].Tag; }
                    }
                    if (h < 0.5f) continue;
                    for (float d = 0.1f; d <= r - Layout.MuseumRadius; d += 0.1f)
                    {
                        int hit = grid.Inside(c + across * u + toCentre * d + new V3(0, h, 0), planes);
                        if (hit >= 0) { blocked++; blockWhat = (string)s["stall"] + " behind " + solids[hit].Tag; break; }
                    }
                }
            foreach (var sol in solids)
                if (sol.MinY < 2.5f)
                    foreach (var p in sol.C)
                        nearestSolid = Math.Min(nearestSolid, Math.Sqrt((p.X - c.X) * (p.X - c.X) + (p.Z - c.Z) * (p.Z - c.Z)));
        }
        Console.WriteLine($"      {list.Count} museum boards, {rMin:F2} to {rMax:F2} m from the centre; nearest building corner below 2.5 m: {nearestSolid:F2} m");
        Check(clash == 0, "no board stands in the building" + (clash > 0 ? " (" + clashWhat + ")" : ""));
        Check(blocked == 0, "every board can be seen from the pit's edge" + (blocked > 0 ? " (" + blockWhat + ")" : ""));
    }

    // ---- geometry helpers
    static double Sq(double v) => v * v;
    static V3 Pos(JToken n) { var p = (JArray)n["position"]; return new V3((double)p[0], (double)p[1], (double)p[2]); }
    static float Rot(JToken n) => (float)(double)((JArray)n["rotation"])[1];
    static double Plan2(V3 p, float cx, float cz) => Math.Sqrt(Sq(p.X - cx) + Sq(p.Z - cz));

    static V3[] Curve(V3 a, float yawA, V3 b, float yawB)
    {
        var da = new V3((float)Math.Sin(yawA * Math.PI / 180), 0, (float)Math.Cos(yawA * Math.PI / 180));
        var db = new V3((float)Math.Sin(yawB * Math.PI / 180), 0, (float)Math.Cos(yawB * Math.PI / 180));
        var chord = b - a;
        float k = chord.Length / 3;
        if (V3.Dot(da, chord) < 0) da = da * -1;
        if (V3.Dot(db, chord) > 0) db = db * -1;
        return new[] { a, a + da * k, b + db * k, b };
    }

    static V3 Bez(V3[] c, float t)
    {
        float u = 1 - t;
        return c[0] * (u * u * u) + c[1] * (3 * u * u * t) + c[2] * (3 * u * t * t) + c[3] * (t * t * t);
    }

    static double DistToSegment2(V3 p, V3 a, V3 b)
    {
        var ab = new V3(b.X - a.X, 0, b.Z - a.Z); var ap = new V3(p.X - a.X, 0, p.Z - a.Z);
        float t = Math.Max(0, Math.Min(1, V3.Dot(ap, ab) / V3.Dot(ab, ab)));
        var q = new V3(a.X + ab.X * t - p.X, 0, a.Z + ab.Z * t - p.Z);
        return q.Length;
    }

    /// <summary>A solid's face planes (normal, point), outward.</summary>
    static List<(V3 n, V3 p)> Planes(Solid s)
    {
        var c = s.C;
        var centre = new V3(0, 0, 0);
        foreach (var p in c) centre = centre + p;
        centre = centre * (1f / 8);
        int[][] faces = { new[] { 0, 1, 2, 3 }, new[] { 4, 5, 6, 7 }, new[] { 0, 1, 5, 4 }, new[] { 1, 2, 6, 5 }, new[] { 2, 3, 7, 6 }, new[] { 3, 0, 4, 7 } };
        var list = new List<(V3, V3)>();
        foreach (var f in faces)
        {
            var n = new V3(0, 0, 0);
            for (int i = 0; i < 4; i++)
            {
                var u = c[f[i]]; var v = c[f[(i + 1) % 4]];
                n = n + new V3((u.Y - v.Y) * (u.Z + v.Z), (u.Z - v.Z) * (u.X + v.X), (u.X - v.X) * (u.Y + v.Y));
            }
            if (n.Length < 1e-6f) continue;
            n = n.Normalized;
            var fc = (c[f[0]] + c[f[1]] + c[f[2]] + c[f[3]]) * 0.25f;
            if (V3.Dot(n, fc - centre) < 0) n = n * -1;
            list.Add((n, fc));
        }
        return list;
    }

    sealed class Grid
    {
        readonly float _cell;
        readonly Dictionary<(int, int), List<int>> _cells = new Dictionary<(int, int), List<int>>();
        readonly List<Solid> _solids;
        readonly float[] _minY, _maxY;

        public Grid(List<Solid> solids, float cell)
        {
            _cell = cell; _solids = solids;
            _minY = new float[solids.Count]; _maxY = new float[solids.Count];
            for (int i = 0; i < solids.Count; i++)
            {
                var s = solids[i];
                _minY[i] = s.MinY; _maxY[i] = s.MaxY;
                int x0 = (int)Math.Floor(s.C.Min(c => c.X) / cell), x1 = (int)Math.Floor(s.C.Max(c => c.X) / cell);
                int z0 = (int)Math.Floor(s.C.Min(c => c.Z) / cell), z1 = (int)Math.Floor(s.C.Max(c => c.Z) / cell);
                for (int x = x0; x <= x1; x++)
                    for (int z = z0; z <= z1; z++)
                    {
                        if (!_cells.TryGetValue((x, z), out var l)) _cells[(x, z)] = l = new List<int>();
                        l.Add(i);
                    }
            }
        }

        /// <summary>The first solid the point is strictly inside (1 cm in), or -1.</summary>
        public int Inside(V3 q, List<List<(V3 n, V3 p)>> planes)
        {
            if (!_cells.TryGetValue(((int)Math.Floor(q.X / _cell), (int)Math.Floor(q.Z / _cell)), out var l)) return -1;
            foreach (int i in l)
            {
                if (q.Y < _minY[i] || q.Y > _maxY[i]) continue;
                bool inside = true;
                foreach (var (n, p) in planes[i])
                    if (V3.Dot(n, q - p) > -0.01f) { inside = false; break; }
                if (inside) return i;
            }
            return -1;
        }
    }

    static void WriteObj(MeshData m, string path)
    {
        var sb = new StringBuilder();
        string[] names = { "brick", "trim", "roof", "glass" };
        // the game's frame is left-handed; an OBJ is right-handed, so z flips and each triangle turns over
        foreach (var p in m.Pos) sb.AppendLine(string.Format(CultureInfo.InvariantCulture, "v {0:F3} {1:F3} {2:F3}", p.X, p.Y, -p.Z));
        for (int mat = 0; mat < MeshData.MaterialCount; mat++)
        {
            sb.AppendLine("usemtl " + names[mat]);
            var t = m.Tris[mat];
            for (int i = 0; i < t.Count; i += 3) sb.AppendLine($"f {t[i] + 1} {t[i + 2] + 1} {t[i + 1] + 1}");
        }
        File.WriteAllText(path, sb.ToString());
    }

    static void WriteTracks(JObject map, Plan plan, string path)
    {
        var nodes = (JObject)map["graph"]["nodes"];
        var sb = new StringBuilder();
        int v = 0;
        float cx = (float)plan.CentreX, cy = (float)plan.CentreY, cz = (float)plan.CentreZ;
        sb.AppendLine("usemtl rail");
        foreach (var kv in (JObject)map["graph"]["segments"])
        {
            var pa = Pos(nodes[(string)kv.Value["a"]]); var pb = Pos(nodes[(string)kv.Value["b"]]);
            if (Plan2(pa, cx, cz) > 110 && Plan2(pb, cx, cz) > 110) continue;
            var curve = Curve(pa, Rot(nodes[(string)kv.Value["a"]]), pb, Rot(nodes[(string)kv.Value["b"]]));
            int n = 16;
            for (int i = 0; i < n; i++)
            {
                var p = Bez(curve, i / (float)n) - new V3(cx, cy, cz);
                var q = Bez(curve, (i + 1) / (float)n) - new V3(cx, cy, cz);
                var side = new V3(q.Z - p.Z, 0, -(q.X - p.X)).Normalized * 0.75f;
                foreach (var w in new[] { p - side, p + side, q + side, q - side })
                    sb.AppendLine(string.Format(CultureInfo.InvariantCulture, "v {0:F3} {1:F3} {2:F3}", w.X, w.Y + 0.05f, -w.Z));
                sb.AppendLine($"f {v + 1} {v + 2} {v + 3} {v + 4}");
                v += 4;
            }
        }
        File.WriteAllText(path, sb.ToString());
    }
}
