using System;
using System.Reflection;
using System.Runtime.CompilerServices;
using Game;
using Game.Messages;
using HarmonyLib;
using Model;
using Newtonsoft.Json.Linq;
using Track;
using UnityEngine;

namespace DvMuseum
{
    /// <summary>
    /// Every Harmony type is named only in here, so a missing 0Harmony.dll fails inside Entry's try.
    /// The hooks:
    ///  - MapLoader.LoadMapData, before: each map load starts with the museum off.
    ///  - MapLoader.MutateMapJson, after: the game hands it the composed Map.json, after the maps' own data
    ///    scripts and before it reads the graph; the museum decides and edits here.
    ///  - TrackObjectBuilder.CreateTurntableObject: builds the turntable's model; the game warns when a radius
    ///    isn't 15 m, so the radius reads 15 for the call, and afterwards the model is stretched and the
    ///    roundhouse built beside it.
    ///  - Graph.CreateSnapshotTrackLocation / Graph.MakeLocation: every saved or sent track location goes
    ///    through these two; on the museum's tracks they convert to and from the map's own frame.
    ///    A location that converts to a place off the end of its segment is pulled back onto it.
    ///  - TrainController.WheelBoundsFrontFromSnapshotLocation: where a loaded car's wheels go; on the museum's
    ///    tracks a car whose wheels would hang off the track is moved along until they don't, or sent to Lost
    ///    Cars if it can't fit, instead of the game dropping it.
    ///  - SignController.TryGetLocation: player signs read their saved location without MakeLocation.
    /// </summary>
    internal static class Patches
    {
        static Harmony _harmony;

        [MethodImpl(MethodImplOptions.NoInlining)]
        public static void Apply(string id)
        {
            if (_harmony != null) return;
            var h = new Harmony(id);
            const BindingFlags any = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly;
            try
            {
                Patch(h, typeof(MapLoader).GetMethod("LoadMapData", any), prefix: nameof(LoadMapDataPrefix));
                Patch(h, typeof(MapLoader).GetMethod("MutateMapJson", any, null, new[] { typeof(JObject) }, null), postfix: nameof(MutatePostfix));
                Patch(h, typeof(TrackObjectBuilder).GetMethod("CreateTurntableObject", any, null, new[] { typeof(Turntable) }, null),
                      prefix: nameof(TurntablePrefix), postfix: nameof(TurntablePostfix), finalizer: nameof(TurntableFinalizer));
                Patch(h, typeof(Graph).GetMethod("CreateSnapshotTrackLocation", any, null, new[] { typeof(Location) }, null), postfix: nameof(SnapshotPostfix));
                Patch(h, typeof(Graph).GetMethod("MakeLocation", any, null, new[] { typeof(Snapshot.TrackLocation) }, null), prefix: nameof(MakeLocationPrefix));
                Patch(h, typeof(TrainController).GetMethod("WheelBoundsFrontFromSnapshotLocation", any, null, new[] { typeof(int), typeof(Car), typeof(Location) }, null), prefix: nameof(CarPrefix));
            }
            catch
            {
                h.UnpatchAll(id);
                throw;
            }
            // player signs on museum track: nice to have, the rest works without it
            var signs = AccessTools.TypeByName("Game.Mow.SignController");
            var tryGet = signs?.GetMethod("TryGetLocation", any, null, new[] { typeof(Snapshot.TrackLocation), typeof(Location).MakeByRefType() }, null);
            if (tryGet != null)
            {
                try { Patch(h, tryGet, prefix: nameof(SignPrefix)); }
                catch (Exception e) { Log.Warning("Derail Valley Museum: player signs on the museum's tracks won't keep their place: " + e.Message); }
            }
            else Log.Warning("Derail Valley Museum: player signs on the museum's tracks won't keep their place (no SignController.TryGetLocation)");
            _harmony = h;
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        public static void Remove(string id)
        {
            if (_harmony == null) return;
            _harmony.UnpatchAll(id);
            _harmony = null;
        }

        static void Patch(Harmony h, MethodInfo target, string prefix = null, string postfix = null, string finalizer = null)
        {
            if (target == null) throw new MissingMethodException("a method this mod patches isn't in this version of the game");
            h.Patch(target,
                    prefix: prefix == null ? null : new HarmonyMethod(typeof(Patches), prefix),
                    postfix: postfix == null ? null : new HarmonyMethod(typeof(Patches), postfix),
                    finalizer: finalizer == null ? null : new HarmonyMethod(typeof(Patches), finalizer));
        }

        // ---- map load

        static void LoadMapDataPrefix()
        {
            try { Museum.BeforeLoad(); }
            catch (Exception e) { Log.Error("Derail Valley Museum: " + e); }
        }

        static void MutatePostfix(JObject mapJson)
        {
            try { Museum.Decide(mapJson); }
            catch (Exception e) { Museum.Reset(); Log.Error("Derail Valley Museum: " + e); }
        }

        // ---- the turntable's model

        static void TurntablePrefix(Turntable turntable, out float __state)
        {
            __state = float.NaN;
            if (!Museum.IsOurs(turntable)) return;
            __state = turntable.radius;
            turntable.radius = Core.Layout.MapRadius;
        }

        static void TurntablePostfix(Turntable turntable, GameObject __result, float __state)
        {
            if (float.IsNaN(__state)) return;
            turntable.radius = __state;
            try { Museum.Build(__result, turntable); }
            catch (Exception e) { Log.Error("Derail Valley Museum: " + e); }
        }

        static Exception TurntableFinalizer(Turntable turntable, float __state, Exception __exception)
        {
            if (!float.IsNaN(__state) && turntable != null) turntable.radius = __state;
            return __exception;
        }

        // ---- locations

        static void SnapshotPostfix(ref Snapshot.TrackLocation __result)
        {
            if (Museum.Active) Museum.ToMap(ref __result);
        }

        static void MakeLocationPrefix(Graph __instance, ref Snapshot.TrackLocation location)
        {
            if (Museum.Active) Museum.FromMap(ref location, __instance);
        }

        static void SignPrefix(ref Snapshot.TrackLocation snapshot)
        {
            if (Museum.Active) Museum.FromMap(ref snapshot, Graph.Shared);
        }

        // a saved car's wheels: on the museum's tracks, moved along until they're all on the rails
        static bool CarPrefix(int version, Car car, Location location, ref Location __result)
        {
            if (!Museum.Active) return true;
            try
            {
                if (!Museum.PlaceCar(version, car, location, out var wheels)) return true;
                __result = wheels;
                return false;
            }
            catch (InvalidLocationException) { throw; }   // the game sends the car to Lost Cars
            catch (Exception e)
            {
                Log.Error("Derail Valley Museum: placing a saved car: " + e);
                return true;
            }
        }
    }
}
