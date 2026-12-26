using System;
using System.Collections.Generic;
using System.Globalization;
using Newtonsoft.Json.Linq;

namespace DvMuseum.Core
{
    /// <summary>What the edit changed: which segments end on the moved rim, and at which end.</summary>
    public sealed class Plan
    {
        public double CentreX, CentreY, CentreZ, BaseYaw;
        /// <summary>Segment id to true when its A end is on the rim, false when its B end is.</summary>
        public readonly Dictionary<string, bool> RimSegments = new Dictionary<string, bool>(StringComparer.Ordinal);
        /// <summary>The stop indices that have a track (stalls and the lead); the rest are bare rim.</summary>
        public readonly SortedSet<int> UsedSlots = new SortedSet<int>();
        public int LeadSlot = -1;
        public int SpansMoved;
    }

    /// <summary>
    /// Changes the composed Map.json before the game reads it: the museum turntable goes from radius 15 to 26, every
    /// rim node moves out 11 m along its own radial, and the museum shop's repair span keeps 2 m clear of the
    /// table instead of 5 m. Ids stay the same, and nothing else in the file changes. Checks the file first and changes nothing if
    /// the turntable isn't the one this mod was made for.
    /// </summary>
    public static class GraphEdit
    {
        public static Plan Apply(JObject map, out string why)
        {
            why = null;
            var graph = map?["graph"] as JObject;
            var nodes = graph?["nodes"] as JObject;
            var segments = graph?["segments"] as JObject;
            var tt = (graph?["turntables"] as JObject)?[Layout.TurntableId] as JObject;
            if (nodes == null || segments == null) { why = "the map has no graph"; return null; }
            if (tt == null) { why = "the map has no turntable " + Layout.TurntableId; return null; }

            double radius = Num(tt["radius"], double.NaN);
            if (Math.Abs(radius - Layout.MapRadius) > 0.01) { why = "its radius is " + radius.ToString(CultureInfo.InvariantCulture) + ", not 15"; return null; }
            if ((int)Num(tt["subdivisions"], 0) != Layout.Subdivisions) { why = "it doesn't have 36 stops"; return null; }
            var ids = tt["nodeIds"] as JArray;
            if (ids == null || ids.Count != Layout.Subdivisions) { why = "it doesn't list 36 rim nodes"; return null; }
            var pos = tt["position"] as JArray;
            if (pos == null || pos.Count != 3) { why = "it has no position"; return null; }
            double cx = Num(pos[0], double.NaN), cy = Num(pos[1], double.NaN), cz = Num(pos[2], double.NaN);
            if (!(Math.Abs(cx - Layout.CentreX) < Layout.CentreTolerance && Math.Abs(cy - Layout.CentreY) < Layout.CentreTolerance
                  && Math.Abs(cz - Layout.CentreZ) < Layout.CentreTolerance))
            { why = "it isn't where the map had it"; return null; }
            var rot = tt["rotation"] as JArray;
            double baseYaw = rot != null && rot.Count == 3 ? Num(rot[1], 0) : 0;

            // check everything before changing anything
            var rim = new Dictionary<string, int>(StringComparer.Ordinal);
            for (int i = 0; i < ids.Count; i++)
            {
                string id = (string)ids[i];
                var n = id == null ? null : nodes[id] as JObject;
                var p = n?["position"] as JArray;
                if (p == null || p.Count != 3) { why = "rim node " + id + " is missing"; return null; }
                double r = Math.Sqrt(Sq(Num(p[0], 0) - cx) + Sq(Num(p[2], 0) - cz));
                if (Math.Abs(r - Layout.MapRadius) > 0.05) { why = "rim node " + id + " isn't on the rim"; return null; }
                rim[id] = i;
            }
            var plan = new Plan { CentreX = cx, CentreY = cy, CentreZ = cz, BaseYaw = baseYaw };
            foreach (var kv in segments)
            {
                var s = kv.Value as JObject;
                string a = (string)s?["a"], b = (string)s?["b"];
                bool aRim = a != null && rim.ContainsKey(a), bRim = b != null && rim.ContainsKey(b);
                if (!aRim && !bRim) continue;
                if (aRim && bRim) { why = "segment " + kv.Key + " runs rim to rim"; return null; }
                string far = aRim ? b : a;
                var fp = nodes[far]?["position"] as JArray;
                if (fp == null) { why = "segment " + kv.Key + " has no far node"; return null; }
                double fr = Math.Sqrt(Sq(Num(fp[0], 0) - cx) + Sq(Num(fp[2], 0) - cz));
                if (fr < Layout.MuseumRadius + 5) { why = "segment " + kv.Key + " is too short to lose 11 m"; return null; }
                plan.RimSegments[kv.Key] = aRim;
                plan.UsedSlots.Add(rim[aRim ? a : b]);
            }
            if (plan.RimSegments.Count != Layout.ExpectedRimSegments)
            { why = plan.RimSegments.Count + " tracks meet the table, not 26"; return null; }
            // nothing else may stand where the bigger pit goes
            foreach (var kv in nodes)
            {
                if (rim.ContainsKey(kv.Key)) continue;
                var p = kv.Value?["position"] as JArray;
                if (p == null || p.Count != 3) continue;
                double r = Math.Sqrt(Sq(Num(p[0], 0) - cx) + Sq(Num(p[2], 0) - cz));
                if (r < Layout.MuseumRadius + 2 && Math.Abs(Num(p[1], 0) - cy) < 10) { why = "node " + kv.Key + " stands inside the bigger pit"; return null; }
            }

            // work out every change first, then make them all at once: nothing below can fail, so the file is
            // either all changed (and the mod on) or not at all
            var positions = new List<KeyValuePair<JArray, double[]>>();
            foreach (var kv in rim)
            {
                var p = (JArray)nodes[kv.Key]["position"];
                double x = Num(p[0], 0), z = Num(p[2], 0);
                positions.Add(new KeyValuePair<JArray, double[]>(p, new[] { Round(cx + (x - cx) * Layout.Stretch), Round(cz + (z - cz) * Layout.Stretch) }));
            }
            var spans = SpanEdits(map, plan);
            foreach (int slot in plan.UsedSlots)
            {
                string id = (string)ids[slot];
                if (id != null && !id.StartsWith("NY_", StringComparison.Ordinal)) plan.LeadSlot = slot;
            }

            foreach (var e in positions) { e.Key[0] = e.Value[0]; e.Key[2] = e.Value[1]; }
            tt["radius"] = (double)Layout.MuseumRadius;
            foreach (var e in spans) e.Ends[e.Index] = e.Value;
            plan.SpansMoved = spans.Count;
            return plan;
        }

        /// <summary>
        /// The shop's span runs to "seg|end|d" with d metres clear of the table end; that end is 11 m shorter now,
        /// so the clear stretch goes from 5 m to 2 m and the repair track still takes a long engine and its tender.
        /// Other industries' spans, the museum interchange's on maps that still have one included, stay as they are.
        /// </summary>
        struct SpanEdit { public JArray Ends; public int Index; public string Value; }

        static List<SpanEdit> SpanEdits(JObject map, Plan plan)
        {
            var edits = new List<SpanEdit>();
            var areas = map["ops"]?["areas"] as JObject;
            if (areas == null) return edits;
            foreach (var area in areas)
            {
                var industries = area.Value?["industries"] as JObject;
                if (industries == null) continue;
                foreach (string name in Layout.SpanIndustries)
                {
                    var spans = industries[name]?["trackSpans"] as JObject;
                    if (spans == null) continue;
                    foreach (var span in spans)
                    {
                        if (!(span.Value is JArray ends)) continue;
                        for (int i = 0; i < ends.Count; i++)
                        {
                            if (!(ends[i] is JValue v) || v.Type != JTokenType.String) continue;
                            string[] parts = ((string)v).Split('|');
                            if (parts.Length != 3 || !plan.RimSegments.TryGetValue(parts[0], out bool rimIsA)) continue;
                            bool endIsA = parts[1] == "a";
                            if (endIsA != rimIsA) continue;
                            if (!double.TryParse(parts[2], NumberStyles.Float, CultureInfo.InvariantCulture, out double d)) continue;
                            if (d <= Layout.SpanRimMargin) continue;
                            edits.Add(new SpanEdit { Ends = ends, Index = i, Value = parts[0] + "|" + parts[1] + "|" + Layout.SpanRimMargin.ToString("F3", CultureInfo.InvariantCulture) });
                        }
                    }
                }
            }
            return edits;
        }

        static double Num(JToken t, double fallback)
        {
            if (t == null) return fallback;
            if (t.Type == JTokenType.Float || t.Type == JTokenType.Integer) return (double)t;
            return fallback;
        }

        static double Sq(double v) => v * v;
        static double Round(double v) => Math.Round(v, 4);
    }
}
