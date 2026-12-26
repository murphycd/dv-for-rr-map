using System.Collections.Generic;
using DvMuseum.Core;
using Map.Runtime;
using Map.Runtime.MapModifiers;
using Map.Runtime.MaskComponents;
using Track;
using UnityEngine;
using UnityEngine.Rendering;

namespace DvMuseum
{
    /// <summary>
    /// Puts the roundhouse in the world: two meshes (near and far) with four materials each, under a LOD group
    /// that drops the building when it's a speck; and the ground under the hall levelled to the yard bed with no
    /// trees or grass. It hangs under the turntable's own object, so it goes when the game rebuilds or unloads
    /// the turntable. No colliders: nothing walks or picks into it.
    /// </summary>
    internal static class RoundhouseView
    {
        const float YardBed = -0.25f;   // the ground the map's yard track sits in, under the rail

        public static void Create(Transform parent, Vector3 centre, double baseYaw, List<int> stallSlots, TurntableController controller)
        {
            var near = Roundhouse.Build(baseYaw, stallSlots, true, out var floor);
            var far = Roundhouse.Build(baseYaw, stallSlots, false, out _);
            var materials = Looks.Materials(controller);

            var go = new GameObject("Derail Valley Museum roundhouse") { hideFlags = HideFlags.DontSave };
            go.SetActive(false);
            go.transform.SetParent(parent, false);
            go.transform.localPosition = centre;
            go.transform.localRotation = Quaternion.identity;

            var r0 = Part(go.transform, "near", near, materials, true);
            var r1 = Part(go.transform, "far", far, materials, true);
            var lods = go.AddComponent<LODGroup>();
            lods.fadeMode = LODFadeMode.None;
            lods.SetLODs(new[] { new LOD(0.22f, new Renderer[] { r0 }), new LOD(0.012f, new Renderer[] { r1 }) });
            lods.RecalculateBounds();
            go.AddComponent<MeshOwner>().Meshes = new[] { r0.GetComponent<MeshFilter>().sharedMesh, r1.GetComponent<MeshFilter>().sharedMesh };

            var ground = new GameObject("ground") { hideFlags = HideFlags.DontSave };
            ground.transform.SetParent(go.transform, false);
            var mask = ground.AddComponent<StaticMapMask>();
            mask.CoordinateSystem = MapManager.CoordinateSystem.Game;
            foreach (var f in floor)
            {
                var c = new Vector3(centre.x + f.X, centre.y + YardBed, centre.z + f.Z);
                var rect = new RectangleMaskDescriptor(c, new Vector3(f.Width, 0, f.Length), f.Yaw, 0f, 2.5f);
                mask.AddModifier(new HeightmapModifier(2, HeightmapModifierKind.BlendHeight, rect));
                mask.AddModifier(new MaskModifier(MaskName.RightOfWay, 1f, rect));
                mask.AddModifier(new MaskModifier(MaskName.CutTrees, 0f, rect));
            }
            go.SetActive(true);
            Log.Info($"Derail Valley Museum: roundhouse built, {stallSlots.Count} bays, {near.TriangleCount} triangles near and {far.TriangleCount} far");
        }

        static Renderer Part(Transform parent, string name, MeshData data, Material[] materials, bool shadows)
        {
            var mesh = new Mesh { name = "Derail Valley Museum roundhouse " + name };
            if (data.Pos.Count > 65000) mesh.indexFormat = IndexFormat.UInt32;
            var v = new List<Vector3>(data.Pos.Count);
            var n = new List<Vector3>(data.Pos.Count);
            var uv = new List<Vector2>(data.Pos.Count);
            for (int i = 0; i < data.Pos.Count; i++)
            {
                var p = data.Pos[i]; var q = data.Nrm[i];
                v.Add(new Vector3(p.X, p.Y, p.Z));
                n.Add(new Vector3(q.X, q.Y, q.Z));
                uv.Add(new Vector2(data.U[i], data.V[i]));
            }
            mesh.SetVertices(v);
            mesh.SetNormals(n);
            mesh.SetUVs(0, uv);
            mesh.subMeshCount = MeshData.MaterialCount;
            for (int m = 0; m < MeshData.MaterialCount; m++) mesh.SetTriangles(data.Tris[m], m, false);
            mesh.RecalculateBounds();
            mesh.UploadMeshData(true);

            var go = new GameObject(name) { hideFlags = HideFlags.DontSave };
            go.transform.SetParent(parent, false);
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            var r = go.AddComponent<MeshRenderer>();
            r.sharedMaterials = materials;
            r.shadowCastingMode = shadows ? ShadowCastingMode.On : ShadowCastingMode.Off;
            r.receiveShadows = true;
            return r;
        }
    }

    /// <summary>Frees the roundhouse's meshes with it, so a reload doesn't leave them behind.</summary>
    internal sealed class MeshOwner : MonoBehaviour
    {
        public Mesh[] Meshes;

        void OnDestroy()
        {
            if (Meshes == null) return;
            foreach (var m in Meshes) if (m != null) Destroy(m);
        }
    }
}
