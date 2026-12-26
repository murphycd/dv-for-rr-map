using System;
using System.Collections.Generic;
using System.Reflection;
using DvMuseum.Core;
using Map.Runtime.MaskComponents;
using Track;
using UnityEngine;

namespace DvMuseum
{
    /// <summary>
    /// The game has one turntable model, built for a 15 m pit (a 30 m bridge); its meshes can't be read or
    /// rebuilt, so this stretches their transforms. The pit, its collider and its ground masks grow by 26/15 in
    /// plan, not in depth. The bridge's deck and collider grow along the bridge only, so the gauge stays right
    /// (the hut and the ties stretch with it); the lever, its pick target, the lamp, the ladder and the sound move
    /// out to the new bridge end.
    /// </summary>
    internal static class TurntableRefit
    {
        static readonly FieldInfo BridgeField = typeof(TurntableController).GetField("bridgeTransform", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);

        public static void Apply(TurntableController controller)
        {
            float k = Layout.Stretch;
            var root = controller.transform;
            var bridge = BridgeField?.GetValue(controller) as Transform ?? root.Find("Bridge");
            if (bridge == null) { Log.Warning("Derail Valley Museum: the turntable model has no bridge; left as it is"); return; }

            var done = new HashSet<Transform>();
            int stretched = 0, moved = 0;

            // the bridge's deck: every renderer of its LOD groups, along the bridge; a lever among them only moves
            foreach (var group in bridge.GetComponentsInChildren<LODGroup>(true))
            {
                foreach (var lod in group.GetLODs())
                    foreach (var r in lod.renderers)
                    {
                        if (r == null || !done.Add(r.transform)) continue;
                        if (r.transform.name.IndexOf("Lever", StringComparison.OrdinalIgnoreCase) >= 0) { Move(r.transform, bridge, 1, k); moved++; }
                        else if (Stretch(r.transform, bridge, 1, k)) stretched++;
                    }
            }
            // the bridge's colliders: the deck one stretches, small ones (the lever's pick target, the hut's box) move
            foreach (var c in bridge.GetComponentsInChildren<Collider>(true))
            {
                if (!done.Add(c.transform)) continue;
                if (c is MeshCollider) { if (Stretch(c.transform, bridge, 1, k)) stretched++; }
                else { Move(c.transform, bridge, 1, k); moved++; }
            }
            // anything else hung on the bridge (the lamp, the ladder, the lever): moves out with the bridge end
            foreach (Transform child in bridge)
                if (!done.Contains(child) && !IsAncestorOfAny(child, done)) { Move(child, bridge, 1, k); done.Add(child); moved++; }
            foreach (Transform t in AllUnder(bridge))
                if (!done.Contains(t) && t.name.IndexOf("Lever", StringComparison.OrdinalIgnoreCase) >= 0 && !IsUnderAny(t, done))
                { Move(t, bridge, 1, k); done.Add(t); moved++; }

            // the pit: its renderers and colliders grow in plan
            foreach (Transform child in root)
            {
                if (child == bridge) continue;
                var masks = child.GetComponents<MapMaskBase>();
                if (masks.Length > 0)
                {
                    foreach (var m in masks)
                    {
                        m.radius *= k;
                        if (m.isActiveAndEnabled) m.Rebuild();
                    }
                    continue;
                }
                bool any = false;
                foreach (var r in child.GetComponentsInChildren<Renderer>(true))
                    if (done.Add(r.transform)) { any = true; if (Stretch(r.transform, root, k, k)) stretched++; }
                foreach (var c in child.GetComponentsInChildren<Collider>(true))
                    if (done.Add(c.transform)) { any = true; if (Stretch(c.transform, root, k, k)) stretched++; }
                if (!any) { Move(child, root, k, k); moved++; }   // the sound, by the bridge's end at rest
            }
            foreach (var g in controller.GetComponentsInChildren<LODGroup>(true)) g.RecalculateBounds();
            Log.Info($"Derail Valley Museum: turntable model stretched to {2 * Layout.MuseumRadius} m ({stretched} parts stretched, {moved} moved)");
        }

        static IEnumerable<Transform> AllUnder(Transform t)
        {
            foreach (Transform c in t)
            {
                yield return c;
                foreach (var d in AllUnder(c)) yield return d;
            }
        }

        static bool IsAncestorOfAny(Transform t, HashSet<Transform> set)
        {
            foreach (var s in set) if (s != t && s.IsChildOf(t)) return true;
            return false;
        }

        static bool IsUnderAny(Transform t, HashSet<Transform> set)
        {
            foreach (var s in set) if (s != t && t.IsChildOf(s)) return true;
            return false;
        }

        /// <summary>Moves t so its place in frame's x and z grows by kx and kz.</summary>
        static void Move(Transform t, Transform frame, float kx, float kz)
        {
            var p = frame.InverseTransformPoint(t.position);
            t.position = frame.TransformPoint(new Vector3(p.x * kx, p.y, p.z * kz));
        }

        /// <summary>
        /// Scales t by kx and kz along frame's x and z (and moves it the same way). Works when t's axes line up with
        /// frame's, as the model's do (its meshes are turned in steps of 90 degrees); otherwise leaves t alone.
        /// </summary>
        static bool Stretch(Transform t, Transform frame, float kx, float kz)
        {
            var s = t.localScale;
            var f = new float[3];
            for (int i = 0; i < 3; i++)
            {
                var axis = i == 0 ? Vector3.right : i == 1 ? Vector3.up : Vector3.forward;
                var d = frame.InverseTransformDirection(t.TransformDirection(axis)).normalized;
                float ax = Mathf.Abs(d.x), ay = Mathf.Abs(d.y), az = Mathf.Abs(d.z);
                if (Mathf.Max(ax, Mathf.Max(ay, az)) < 0.999f)
                {
                    Log.Warning("Derail Valley Museum: " + t.name + " sits at an angle in the turntable model; not stretched");
                    return false;
                }
                f[i] = ax > 0.999f ? kx : az > 0.999f ? kz : 1f;
            }
            Move(t, frame, kx, kz);
            t.localScale = new Vector3(s.x * f[0], s.y * f[1], s.z * f[2]);
            return true;
        }
    }
}
