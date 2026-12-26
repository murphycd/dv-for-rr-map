using System;
using DvMuseum.Core;
using Track;
using UnityEngine;

namespace DvMuseum
{
    /// <summary>
    /// The roundhouse's four materials: brick (a brick pattern drawn here in code), stone trim, grey roof sheet and
    /// dark glass. They use the game's lit shader with fog when it can be found, else URP's lit shader, else a copy
    /// of a plain material off the turntable model, so the building fogs and lights like the rest of the map.
    /// Made once a session.
    /// </summary>
    internal static class Looks
    {
        static readonly string[] Shaders = { "Railroader/URP Lit Fog", "Universal Render Pipeline/Lit" };
        static Material[] _cache;
        static Texture2D _brick;

        /// <summary>Frees the materials and the brick texture; the mod's unload.</summary>
        public static void Destroy()
        {
            if (_cache != null)
                foreach (var m in _cache) if (m != null) UnityEngine.Object.Destroy(m);
            if (_brick != null) UnityEngine.Object.Destroy(_brick);
            _cache = null;
            _brick = null;
        }

        public static Material[] Materials(TurntableController controller)
        {
            if (_cache != null && Array.TrueForAll(_cache, m => m != null)) return _cache;
            var template = Template(controller, out string from);
            var brick = Make(template, "brick", Color.white, 0.12f, 0f);
            if (_brick != null) UnityEngine.Object.Destroy(_brick);
            var tex = _brick = BrickTexture();
            if (!SetTexture(brick, tex, new Vector2(1f / 0.9f, 1f / 0.6f))) brick.color = new Color(0.52f, 0.25f, 0.18f);
            _cache = new Material[MeshData.MaterialCount];
            _cache[MeshData.Brick] = brick;
            _cache[MeshData.Trim] = Make(template, "trim", new Color(0.74f, 0.71f, 0.64f), 0.18f, 0f);
            _cache[MeshData.Roof] = Make(template, "roof", new Color(0.29f, 0.31f, 0.33f), 0.35f, 0.25f);
            _cache[MeshData.Glass] = Make(template, "glass", new Color(0.10f, 0.15f, 0.18f), 0.92f, 0.3f);
            if (template != null) UnityEngine.Object.Destroy(template);
            Log.Info("Derail Valley Museum: roundhouse materials from " + from);
            return _cache;
        }

        static Material Template(TurntableController controller, out string from)
        {
            foreach (var name in Shaders)
            {
                var s = Shader.Find(name);
                if (s == null) continue;
                var m = new Material(s) { hideFlags = HideFlags.DontSave };
                if (m.HasProperty("_BaseColor") || m.HasProperty("_Color")) { from = name; return m; }
                UnityEngine.Object.Destroy(m);
            }
            // the turntable model's plain material, if it has one; else whatever its first renderer uses
            Material found = null;
            if (controller != null)
                foreach (var r in controller.GetComponentsInChildren<Renderer>(true))
                {
                    var m = r.sharedMaterial;
                    if (m == null) continue;
                    if (found == null) found = m;
                    if (m.shader != null && m.shader.name == "Universal Render Pipeline/Lit" && m.GetTexture("_BaseMap") == null) { found = m; break; }
                }
            from = found != null ? "a copy of " + found.name : "Unity's default";
            var copy = found != null ? new Material(found) : new Material(Shader.Find("Standard"));
            copy.hideFlags = HideFlags.DontSave;
            foreach (var t in new[] { "_BaseMap", "_MainTex", "_BumpMap", "_OcclusionMap", "_MetallicGlossMap", "_SpecGlossMap", "_EmissionMap", "_DetailAlbedoMap", "_DetailNormalMap" })
                if (copy.HasProperty(t)) copy.SetTexture(t, null);
            foreach (var k in new[] { "_NORMALMAP", "_OCCLUSIONMAP", "_METALLICSPECGLOSSMAP", "_SPECGLOSSMAP", "_METALLICGLOSSMAP", "_EMISSION", "_DETAIL_MULX2", "_SPECULAR_SETUP" })
                copy.DisableKeyword(k);
            if (copy.HasProperty("_WorkflowMode")) copy.SetFloat("_WorkflowMode", 1f);
            return copy;
        }

        static Material Make(Material template, string name, Color c, float smooth, float metal)
        {
            var m = new Material(template) { name = "Derail Valley Museum " + name, hideFlags = HideFlags.DontSave };
            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", c);
            if (m.HasProperty("_Color")) m.SetColor("_Color", c);
            if (m.HasProperty("_Smoothness")) m.SetFloat("_Smoothness", smooth);
            if (m.HasProperty("_Glossiness")) m.SetFloat("_Glossiness", smooth);
            if (m.HasProperty("_Metallic")) m.SetFloat("_Metallic", metal);
            return m;
        }

        static bool SetTexture(Material m, Texture2D t, Vector2 scale)
        {
            foreach (var p in new[] { "_BaseMap", "_MainTex" })
                if (m.HasProperty(p))
                {
                    m.SetTexture(p, t);
                    m.SetTextureScale(p, scale);
                    return true;
                }
            return false;
        }

        /// <summary>One tile is 0.9 m by 0.6 m: eight courses of four bricks, every other course half a brick over.</summary>
        static Texture2D BrickTexture()
        {
            const int W = 256, H = 256, courses = 8, perCourse = 4, mortar = 3;
            var px = new Color32[W * H];
            var mortarColour = new Color(0.60f, 0.58f, 0.54f);
            var rnd = new System.Random(1930);
            var shade = new float[courses, perCourse + 1];
            for (int i = 0; i < courses; i++)
                for (int j = 0; j <= perCourse; j++) shade[i, j] = (float)(rnd.NextDouble() * 2 - 1);
            int ch = H / courses, bw = W / perCourse;
            for (int y = 0; y < H; y++)
            {
                int course = y / ch, inY = y % ch;
                int offset = course % 2 == 0 ? 0 : bw / 2;
                for (int x = 0; x < W; x++)
                {
                    int xx = (x + offset) % W;
                    int brick = (x + offset) / bw, inX = xx % bw;
                    Color c;
                    if (inY < mortar || inX < mortar) c = mortarColour;
                    else
                    {
                        float s = shade[course, brick % (perCourse + 1)];
                        float grain = (float)(rnd.NextDouble() - 0.5) * 0.05f;
                        c = new Color(0.55f + 0.07f * s + grain, 0.26f + 0.03f * s + grain, 0.18f + 0.02f * s + grain);
                    }
                    px[y * W + x] = c;
                }
            }
            var t = new Texture2D(W, H, TextureFormat.RGBA32, true)
            {
                name = "Derail Valley Museum brick",
                hideFlags = HideFlags.DontSave,
                wrapMode = TextureWrapMode.Repeat,
                filterMode = FilterMode.Trilinear,
                anisoLevel = 4,
            };
            t.SetPixels32(px);
            t.Apply(true, true);
            return t;
        }
    }
}
