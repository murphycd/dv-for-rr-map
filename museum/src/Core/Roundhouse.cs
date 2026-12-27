using System;
using System.Collections.Generic;

namespace DvMuseum.Core
{
    /// <summary>A rectangle of hall floor for the ground under it: centre, yaw, width across, length along.</summary>
    public struct FloorRect
    {
        public float X, Z, Yaw, Width, Length;
    }

    /// <summary>
    /// The museum roundhouse, written as code: a ring hall of brick bays, one bay per stall, its doors on a
    /// polygon 33 m out facing the table, the roof falling away from the table to a back wall behind the buffers;
    /// and over the table a rotunda: a glazed drum standing on the door wall (on columns where there is no hall),
    /// a cone roof, a glazed lantern, a dome and a spike. Nothing stands between the pit and the door wall, so the
    /// stalls' name boards there are seen from the table. All of it in the turntable's frame: origin at the
    /// table's centre at rail height, y up, yaw clockwise from +z.
    /// </summary>
    public sealed class Roundhouse
    {
        // plan
        public const float Half = 5f;          // degrees: half a stall's slot
        public const float FrontR = 33.0f;     // the door wall's face toward the table, at a bay's middle
        public const float FrontT = 0.7f;
        public const float BackR = 66.0f;      // the back wall's inner face; the buffers stand at 64.1
        public const float BackT = 0.6f;
        public const float DrumR = FrontR + FrontT / 2;   // the drum stands on the door wall, at a bay's middle
        // where there is no hall the drum stands on columns, on the slot boundaries (polygon corners)
        public static readonly float ColumnR = DrumR / (float)Math.Cos(Half * Math.PI / 180);
        public const float ColumnW = 0.5f;
        public const float DoorW = 4.4f;
        public const float DoorH = 6.0f;
        // heights above the rail
        public const float Base = -1.0f;       // walls start this far down, into the ground
        public const float FrontH = 16.0f;
        public const float BackH = 10.5f;
        public const float SignBandLow = 6.5f, SignBandHigh = 7.55f;   // left bare over each door for a name board
        public const float WindowLow = 7.8f, WindowHigh = 13.4f;
        public const float DrumTop = 24.0f;
        public const float LanternR = 8.0f;
        public const float LanternLow = 31.0f, LanternHigh = 34.5f;
        public const float DomeTop = 39.5f;
        public const float SpikeTop = 46.0f;

        static readonly float Tan = (float)Math.Tan(Half * Math.PI / 180);

        readonly MeshData _m;
        readonly bool _detail;

        public readonly List<FloorRect> Floor = new List<FloorRect>();

        Roundhouse(MeshData m, bool detail) { _m = m; _detail = detail; }

        /// <summary>
        /// Builds it for a table whose stop 0 points at baseYaw, with a bay over each stall in stallSlots (stop
        /// indices). detail false is the far model: no window bars, sills, plinths, pilasters or hall columns.
        /// </summary>
        public static MeshData Build(double baseYaw, IEnumerable<int> stallSlots, bool detail, out List<FloorRect> floor)
        {
            var m = new MeshData();
            var r = new Roundhouse(m, detail);
            var slots = new SortedSet<int>(stallSlots);
            foreach (var run in Runs(slots))
            {
                for (int k = 0; k < run.Count; k++)
                {
                    int slot = run[k];
                    float yaw = (float)Layout.SlotYaw(baseYaw, slot);
                    r.Bay(yaw, k == 0, k == run.Count - 1);
                }
                r.EndWall((float)Layout.SlotYaw(baseYaw, run[0]) - Half, -1);
                r.EndWall((float)Layout.SlotYaw(baseYaw, run[run.Count - 1]) + Half, +1);
            }
            for (int j = 0; j < Layout.Subdivisions; j++)
                r.RotundaSector((float)Layout.SlotYaw(baseYaw, j), slots.Contains(j), slots.Contains((j + 1) % Layout.Subdivisions));
            r.Spike();
            floor = r.Floor;
            return m;
        }

        /// <summary>Runs of neighbouring stops, each in order round the table, a run that wraps past 35 kept whole.</summary>
        public static List<List<int>> Runs(SortedSet<int> slots)
        {
            var runs = new List<List<int>>();
            int n = Layout.Subdivisions;
            if (slots.Count == 0) return runs;
            if (slots.Count == n) { runs.Add(new List<int>(slots)); return runs; }
            int start = -1;
            for (int i = 0; i < n; i++) if (slots.Contains(i) && !slots.Contains((i + n - 1) % n)) { start = i; break; }
            var seen = new HashSet<int>();
            for (int i = 0; i < n; i++)
            {
                int s = (start + i) % n;
                if (!slots.Contains(s) || seen.Contains(s)) continue;
                var run = new List<int>();
                for (int t = s; slots.Contains(t) && !seen.Contains(t); t = (t + 1) % n) { run.Add(t); seen.Add(t); }
                runs.Add(run);
            }
            return runs;
        }

        // ---- plan helpers: a point at depth s along a slot's centre line, u across it (+u toward higher yaw)
        static V3 P(float yaw, float s, float u, float y)
        {
            double a = yaw * Math.PI / 180;
            float sn = (float)Math.Sin(a), cs = (float)Math.Cos(a);
            return new V3(s * sn + u * cs, y, s * cs - u * sn);
        }

        static float Edge(float s) => s * Tan;

        static float RoofY(float s) => FrontH + (BackH - FrontH) * (s - FrontR) / (BackR + BackT - FrontR);

        /// <summary>
        /// A solid in one slot's frame between depths s0 and s1: across from uL to uR at each depth, from yb to yt
        /// at each depth.
        /// </summary>
        void Slab(float yaw, float s0, float s1, float uL0, float uR0, float uL1, float uR1,
                  float yb0, float yb1, float yt0, float yt1, int mat, string tag)
        {
            _m.Hexa(new[]
            {
                P(yaw, s0, uL0, yb0), P(yaw, s0, uR0, yb0), P(yaw, s1, uR1, yb1), P(yaw, s1, uL1, yb1),
                P(yaw, s0, uL0, yt0), P(yaw, s0, uR0, yt0), P(yaw, s1, uR1, yt1), P(yaw, s1, uL1, yt1),
            }, mat, tag, bottom: yb0 > Base || yb1 > Base);   // a wall in the ground needs no underside; a roof does
        }

        void Box(float yaw, float s0, float s1, float u0, float u1, float y0, float y1, int mat, string tag)
            => Slab(yaw, s0, s1, u0, u1, u0, u1, y0, y0, y1, y1, mat, tag);

        /// <summary>The slot-wide piece between s0 and s1, its sides on the slot's boundaries.</summary>
        void Full(float yaw, float s0, float s1, float yb0, float yb1, float yt0, float yt1, int mat, string tag,
                  float extraL = 0, float extraR = 0)
            => Slab(yaw, s0, s1, -Edge(s0) - extraL, Edge(s0) + extraR, -Edge(s1) - extraL, Edge(s1) + extraR,
                    yb0, yb1, yt0, yt1, mat, tag);

        // ---- the hall
        void Bay(float yaw, bool firstInRun, bool lastInRun)
        {
            const int B = MeshData.Brick, T = MeshData.Trim, R = MeshData.Roof, G = MeshData.Glass;
            float f0 = FrontR, f1 = FrontR + FrontT;
            float d = DoorW / 2;
            float yt0 = RoofY(f0), yt1 = RoofY(f1);

            // door wall: two piers and the wall over the door, the upper window set in it
            Slab(yaw, f0, f1, -Edge(f0), -d, -Edge(f1), -d, Base, Base, yt0, yt1, B, "front pier");
            Slab(yaw, f0, f1, d, Edge(f0), d, Edge(f1), Base, Base, yt0, yt1, B, "front pier");
            Slab(yaw, f0, f1, -d, d, -d, d, DoorH, DoorH, yt0, yt1, B, "over door");
            Box(yaw, f0 - 0.12f, f1 + 0.12f, -d - 0.3f, d + 0.3f, DoorH, DoorH + 0.45f, T, "lintel");
            Box(yaw, f0 - 0.05f, f1 + 0.05f, -1.8f, 1.8f, WindowLow, WindowHigh, G, "front window");
            if (_detail)
            {
                Box(yaw, f0 - 0.12f, f1 + 0.12f, -2.0f, 2.0f, WindowLow - 0.2f, WindowLow, T, "front sill");
                Box(yaw, f0 - 0.1f, f1 + 0.1f, -0.07f, 0.07f, WindowLow, WindowHigh, T, "front bar");
                Box(yaw, f0 - 0.1f, f1 + 0.1f, -1.8f, 1.8f, 10.55f, 10.7f, T, "front bar");
                // the plinths stand 0.08 m proud of the pier, 0.05 m on the door side (the car envelope allows no more; flush, the
                // concrete and the brick fought for the same face)
                Slab(yaw, f0 - 0.08f, f1 + 0.08f, -Edge(f0 - 0.08f), -d + 0.05f, -Edge(f1 + 0.08f), -d + 0.05f, Base, Base, 0.8f, 0.8f, T, "plinth");
                Slab(yaw, f0 - 0.08f, f1 + 0.08f, d - 0.05f, Edge(f0 - 0.08f), d - 0.05f, Edge(f1 + 0.08f), Base, Base, 0.8f, 0.8f, T, "plinth");
            }

            // back wall behind the buffers, two tall windows in it
            float b0 = BackR, b1 = BackR + BackT;
            Full(yaw, b0, b1, Base, Base, RoofY(b0), RoofY(b1), B, "back wall");
            float half = Edge(b0);
            foreach (float c in new[] { -half / 2, half / 2 })
            {
                Box(yaw, b0 - 0.05f, b1 + 0.05f, c - 1.1f, c + 1.1f, 1.8f, 7.4f, G, "back window");
                if (_detail)
                {
                    Box(yaw, b0 - 0.1f, b1 + 0.15f, c - 1.3f, c + 1.3f, 1.55f, 1.8f, T, "back sill");
                    Box(yaw, b0 - 0.1f, b1 + 0.15f, c - 1.3f, c + 1.3f, 7.4f, 7.75f, T, "back lintel");
                    Box(yaw, b0 - 0.08f, b1 + 0.08f, c - 0.06f, c + 0.06f, 1.8f, 7.4f, T, "back bar");
                }
            }
            if (_detail)
            {
                Full(yaw, b1, b1 + 0.1f, Base, Base, 0.9f, 0.9f, T, "plinth");
                Slab(yaw, b1, b1 + 0.3f, Edge(b1) - 0.35f, Edge(b1) + 0.35f, Edge(b1 + 0.3f) - 0.35f, Edge(b1 + 0.3f) + 0.35f,
                     Base, Base, BackH - 0.8f, BackH - 0.8f, B, "pilaster");
                Full(yaw, b1, b1 + 0.25f, BackH - 1.3f, BackH - 1.3f, BackH - 0.8f, BackH - 0.8f, T, "cornice");
            }

            // roof: falls from the door wall to past the back wall; the run's two outer bays reach over the end walls
            float r0 = FrontR, r1 = BackR + BackT + 0.7f;
            float eL = firstInRun ? 0.9f : 0f, eR = lastInRun ? 0.9f : 0f;
            Full(yaw, r0, r1, RoofY(r0), RoofY(r1), RoofY(r0) + 0.35f, RoofY(r1) + 0.35f, R, "hall roof", eL, eR);
            // a glazed monitor down the middle of the bay
            float m0 = FrontR + 4f, m1 = BackR - 4f;
            float top0 = RoofY(m0) + 0.35f, top1 = RoofY(m1) + 0.35f;
            Slab(yaw, m0, m1, -1.3f, 1.3f, -1.3f, 1.3f, top0 - 0.1f, top1 - 0.1f, top0 + 1.0f, top1 + 1.0f, G, "monitor");
            Slab(yaw, m0 - 0.3f, m1 + 0.3f, -1.7f, 1.7f, -1.7f, 1.7f, top0 + 1.0f, top1 + 1.0f, top0 + 1.2f, top1 + 1.2f, R, "monitor cap");

            // a column on the bay's high-yaw boundary under the roof, between this stall and the next
            if (_detail && !lastInRun)
            {
                float s = 49.5f, w = 0.22f;
                Slab(yaw, s - w, s + w, Edge(s - w) - w, Edge(s - w) + w, Edge(s + w) - w, Edge(s + w) + w,
                     Base, Base, RoofY(s - w), RoofY(s + w), T, "hall column");
            }

            Floor.Add(Rect(yaw, FrontR - 1f, BackR + BackT + 1f, 2 * Edge(BackR + BackT + 1f)));
        }

        static FloorRect Rect(float yaw, float s0, float s1, float width)
        {
            var c = P(yaw, (s0 + s1) / 2, 0, 0);
            return new FloorRect { X = c.X, Z = c.Z, Yaw = yaw, Width = width, Length = s1 - s0 };
        }

        /// <summary>A radial wall along a run's end boundary (yaw b), on the side away from the hall (side -1 or +1).</summary>
        void EndWall(float b, int side)
        {
            const int B = MeshData.Brick, T = MeshData.Trim, G = MeshData.Glass;
            float cos = (float)Math.Cos(Half * Math.PI / 180);
            // along the boundary, depth from the centre is the radius; the bays' depth is radius * cos(Half)
            float a0 = FrontR / cos, a1 = (BackR + BackT) / cos;
            float u0 = side < 0 ? -0.6f : 0f, u1 = side < 0 ? 0f : 0.6f;
            Slab(b, a0, a1, u0, u1, u0, u1, Base, Base, RoofY(a0 * cos), RoofY(a1 * cos), B, "end wall");
            float o0 = side < 0 ? -0.65f : -0.05f, o1 = side < 0 ? 0.05f : 0.65f;
            for (int i = 0; i < 4; i++)
            {
                float c = a0 + (a1 - a0) * (i + 0.5f) / 4f;
                Box(b, c - 1.2f, c + 1.2f, o0, o1, 1.8f, 7.4f, G, "end window");
                if (_detail)
                {
                    float p0 = side < 0 ? -0.75f : -0.1f, p1 = side < 0 ? 0.1f : 0.75f;
                    Box(b, c - 1.4f, c + 1.4f, p0, p1, 1.55f, 1.8f, T, "end sill");
                }
            }
        }

        // ---- the rotunda, one slot-wide sector at a time
        void RotundaSector(float yaw, bool hallBehind, bool hallNext)
        {
            const int B = MeshData.Brick, T = MeshData.Trim, R = MeshData.Roof, G = MeshData.Glass;
            float ring = DrumR;            // the drum's depth at a sector's middle: on top of the door wall

            // where there is no hall: a column on the high-yaw boundary when no hall stands either side of it, and a
            // beam over the sector carrying the drum
            if (!hallBehind)
            {
                if (!hallNext)
                {
                    float bYaw = yaw + Half, w = ColumnW / 2, c = ColumnR;
                    Box(bYaw, c - w, c + w, -w, w, Base, FrontH - 0.8f, T, "column");
                    if (_detail) Box(bYaw, c - w - 0.06f, c + w + 0.06f, -w - 0.06f, w + 0.06f, Base, 0.6f, T, "column base");
                }
                Full(yaw, ring - 0.35f, ring + 0.35f, FrontH - 0.8f, FrontH - 0.8f, FrontH, FrontH, T, "ring beam");
            }

            // the drum: a brick band, a window between brick piers, a stone band at the top
            float d0 = ring - 0.2f, d1 = ring + 0.2f;
            float lo = FrontH, glassLo = lo + 1.4f, glassHi = DrumTop - 1.0f;
            Full(yaw, d0, d1, lo, lo, glassLo, glassLo, B, "drum");
            float pane = 1.9f;
            Slab(yaw, d0, d1, -Edge(d0), -pane, -Edge(d1), -pane, glassLo, glassLo, glassHi, glassHi, B, "drum pier");
            Slab(yaw, d0, d1, pane, Edge(d0), pane, Edge(d1), glassLo, glassLo, glassHi, glassHi, B, "drum pier");
            Box(yaw, d0 + 0.12f, d1 - 0.12f, -pane, pane, glassLo, glassHi, G, "drum window");
            if (_detail) Box(yaw, d0 - 0.03f, d1 + 0.03f, -0.06f, 0.06f, glassLo, glassHi, T, "drum bar");
            Full(yaw, d0 - 0.15f, d1 + 0.15f, glassHi, glassHi, DrumTop + 0.3f, DrumTop + 0.3f, T, "drum band");

            // the cone roof up to the lantern
            float cos = (float)Math.Cos(Half * Math.PI / 180);
            float c0 = d1 + 0.5f, c1 = LanternR * cos;
            Full(yaw, c1, c0, LanternLow, DrumTop, LanternLow + 0.35f, DrumTop + 0.35f, R, "cone");

            // the lantern: posts and glass, a stone cap
            float l0 = c1 - 0.15f, l1 = c1 + 0.15f;
            float lp = Edge(l0) - 0.3f;
            Full(yaw, l0, l1, LanternLow, LanternLow, LanternLow + 0.4f, LanternLow + 0.4f, T, "lantern sill");
            Slab(yaw, l0, l1, -Edge(l0), -lp, -Edge(l1), -lp, LanternLow + 0.4f, LanternLow + 0.4f, LanternHigh, LanternHigh, T, "lantern post");
            Box(yaw, l0 + 0.05f, l1 - 0.05f, -lp, lp, LanternLow + 0.4f, LanternHigh, G, "lantern glass");
            Full(yaw, l0 - 0.3f, l1 + 0.3f, LanternHigh, LanternHigh, LanternHigh + 0.4f, LanternHigh + 0.4f, T, "lantern cap");

            // the dome: a quarter ellipse in five rings, closing at the top
            float baseY = LanternHigh + 0.4f, rise = DomeTop - baseY, rr = c1 + 0.1f;
            int rings = _detail ? 5 : 3;
            for (int k = 0; k < rings; k++)
            {
                double p0 = Math.PI / 2 * k / rings, p1 = Math.PI / 2 * (k + 1) / rings;
                float s0 = rr * (float)Math.Cos(p0), s1 = rr * (float)Math.Cos(p1);
                float y0 = baseY + rise * (float)Math.Sin(p0), y1 = baseY + rise * (float)Math.Sin(p1);
                if (s1 < 0.01f) s1 = 0;
                Full(yaw, s1, s0, y1 - 0.25f, y0 - 0.25f, y1, y0, R, "dome");
            }
        }

        void Spike()
        {
            float w0 = 0.3f, w1 = 0.06f, y0 = DomeTop - 0.3f;
            _m.Hexa(new[]
            {
                new V3(-w0, y0, -w0), new V3(w0, y0, -w0), new V3(w0, y0, w0), new V3(-w0, y0, w0),
                new V3(-w1, SpikeTop, -w1), new V3(w1, SpikeTop, -w1), new V3(w1, SpikeTop, w1), new V3(-w1, SpikeTop, w1),
            }, MeshData.Trim, "spike");
        }
    }
}
