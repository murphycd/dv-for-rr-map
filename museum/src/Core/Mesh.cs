using System;
using System.Collections.Generic;

namespace DvMuseum.Core
{
    public struct V3
    {
        public float X, Y, Z;
        public V3(float x, float y, float z) { X = x; Y = y; Z = z; }
        public V3(double x, double y, double z) { X = (float)x; Y = (float)y; Z = (float)z; }
        public static V3 operator +(V3 a, V3 b) => new V3(a.X + b.X, a.Y + b.Y, a.Z + b.Z);
        public static V3 operator -(V3 a, V3 b) => new V3(a.X - b.X, a.Y - b.Y, a.Z - b.Z);
        public static V3 operator *(V3 a, float k) => new V3(a.X * k, a.Y * k, a.Z * k);
        public static float Dot(V3 a, V3 b) => a.X * b.X + a.Y * b.Y + a.Z * b.Z;
        public static V3 Cross(V3 a, V3 b) => new V3(a.Y * b.Z - a.Z * b.Y, a.Z * b.X - a.X * b.Z, a.X * b.Y - a.Y * b.X);
        public float Length => (float)Math.Sqrt(X * X + Y * Y + Z * Z);
        public V3 Normalized { get { float l = Length; return l > 1e-12f ? this * (1f / l) : new V3(0, 0, 0); } }
        public override string ToString() => $"({X:F2}, {Y:F2}, {Z:F2})";
    }

    /// <summary>A solid's eight corners, bottom four then top four in the same order, for the clearance checks.</summary>
    public sealed class Solid
    {
        public V3[] C;
        public int Mat;
        public string Tag;
        public float MinY { get { float m = float.MaxValue; foreach (var p in C) m = Math.Min(m, p.Y); return m; } }
        public float MaxY { get { float m = float.MinValue; foreach (var p in C) m = Math.Max(m, p.Y); return m; } }
    }

    /// <summary>
    /// Flat-shaded mesh data with one triangle list per material, in the game's frame: y up, a triangle faces the
    /// side its corners run clockwise from, which is the side Cross(b - a, c - a) points to.
    /// </summary>
    public sealed class MeshData
    {
        public const int Brick = 0, Trim = 1, Roof = 2, Glass = 3, MaterialCount = 4;

        public readonly List<V3> Pos = new List<V3>();
        public readonly List<V3> Nrm = new List<V3>();
        public readonly List<float> U = new List<float>();
        public readonly List<float> V = new List<float>();
        public readonly List<int>[] Tris = new List<int>[MaterialCount];
        public readonly List<Solid> Solids = new List<Solid>();

        public MeshData() { for (int i = 0; i < MaterialCount; i++) Tris[i] = new List<int>(); }

        public int TriangleCount { get { int n = 0; foreach (var t in Tris) n += t.Count / 3; return n; } }

        /// <summary>
        /// A convex solid from eight corners (bottom 0-3, top 4-7, top i above bottom i). Each face turns away from
        /// the solid's centre; faces with no area (a wedge, a point) are left out, and so is the bottom when asked.
        /// </summary>
        public void Hexa(V3[] c, int mat, string tag, bool bottom = false)
        {
            Solids.Add(new Solid { C = (V3[])c.Clone(), Mat = mat, Tag = tag });
            var centre = new V3(0, 0, 0);
            foreach (var p in c) centre = centre + p;
            centre = centre * (1f / 8f);
            if (bottom) Face(c[0], c[1], c[2], c[3], centre, mat);
            Face(c[4], c[5], c[6], c[7], centre, mat);
            Face(c[0], c[1], c[5], c[4], centre, mat);
            Face(c[1], c[2], c[6], c[5], centre, mat);
            Face(c[2], c[3], c[7], c[6], centre, mat);
            Face(c[3], c[0], c[4], c[7], centre, mat);
        }

        void Face(V3 a, V3 b, V3 c, V3 d, V3 solidCentre, int mat)
        {
            // Newell's normal copes with a quad that is a triangle (two corners the same)
            var n = Newell(a, b, c, d);
            float area = n.Length;
            if (area < 1e-5f) return;
            n = n * (1f / area);
            var fc = (a + b + c + d) * 0.25f;
            if (V3.Dot(n, fc - solidCentre) < 0)
            {
                var t = b; b = d; d = t;
                n = n * -1f;
            }
            Quad(a, b, c, d, n, mat);
        }

        static V3 Newell(V3 a, V3 b, V3 c, V3 d)
        {
            V3[] p = { a, b, c, d };
            var n = new V3(0, 0, 0);
            for (int i = 0; i < 4; i++)
            {
                var u = p[i];
                var v = p[(i + 1) % 4];
                n = n + new V3((u.Y - v.Y) * (u.Z + v.Z), (u.Z - v.Z) * (u.X + v.X), (u.X - v.X) * (u.Y + v.Y));
            }
            // Newell's sum is the right-handed normal; Cross(b - a, c - a) agrees with it for a flat convex quad
            return n;
        }

        void Quad(V3 a, V3 b, V3 c, V3 d, V3 n, int mat)
        {
            // planar mapping in metres: plan for roofs and floors, wall-along by height for walls
            V3 h;
            bool flat = Math.Abs(n.Y) > 0.7f;
            if (flat) h = new V3(1, 0, 0);
            else h = V3.Cross(new V3(0, 1, 0), n).Normalized;
            int i0 = Pos.Count;
            foreach (var p in new[] { a, b, c, d })
            {
                Pos.Add(p);
                Nrm.Add(n);
                if (flat) { U.Add(p.X); V.Add(p.Z); }
                else { U.Add(V3.Dot(p, h)); V.Add(p.Y); }
            }
            // a, b, c, d run so their Newell normal is n, and for each fan triangle Cross(b - a, c - a) points
            // the same way, so both face along n (a triangle with two corners the same just has no area)
            var tri = Tris[mat];
            tri.Add(i0); tri.Add(i0 + 1); tri.Add(i0 + 2);
            tri.Add(i0); tri.Add(i0 + 2); tri.Add(i0 + 3);
        }
    }
}
