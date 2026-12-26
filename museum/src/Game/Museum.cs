using System;
using System.Linq;
using DvMuseum.Core;
using Game;
using Game.Messages;
using Model;
using RollingStock;
using Newtonsoft.Json.Linq;
using Track;
using UnityEngine;

namespace DvMuseum
{
    /// <summary>
    /// Whether this map load is the museum's, and what each patch does about it. Every load starts off; the
    /// Map.json edit turns it on only for the Derail Valley map, when the file has the turntable this mod was made
    /// for. Off, every patch passes the game's own behaviour through untouched.
    /// </summary>
    internal static class Museum
    {
        public static bool Active { get; private set; }
        public static Plan Plan { get; private set; }
        static Frame _frame;

        public static void Reset()
        {
            Active = false;
            Plan = null;
            _frame = null;
        }

        /// <summary>Before each map data load. The map editor's own map gets no edit, so it starts off too.</summary>
        public static void BeforeLoad()
        {
            Reset();
            if (ActiveMapDefinition.IsEditTarget && ActiveMapDefinition.Identifier == Layout.MapDefinition)
                Log.Info("Derail Valley Museum: off while the map editor edits Derail Valley, so the editor shows the map as it ships");
        }

        /// <summary>After the game's own map scripts have changed the composed Map.json, before the game reads it.</summary>
        public static void Decide(JObject map)
        {
            Reset();
            string id = ActiveMapDefinition.Identifier;
            if (id != Layout.MapDefinition)
            {
                Log.Info("Derail Valley Museum: the loaded map is " + (id ?? "the game's own") + ", not Derail Valley (" + Layout.MapDefinition + "), so the museum mod does nothing");
                return;
            }
            Plan plan;
            string why;
            try { plan = GraphEdit.Apply(map, out why); }
            catch (Exception e) { plan = null; why = e.GetType().Name + ": " + e.Message; }
            if (plan == null)
            {
                Log.Warning("Derail Valley Museum: the museum turntable isn't as this mod expects (" + why + "), so the museum mod does nothing");
                return;
            }
            Plan = plan;
            _frame = new Frame(plan.RimSegments, Layout.BridgeSegmentId, Layout.Delta);
            Active = true;
            Log.Info($"Derail Valley Museum: museum turntable set to radius {Layout.MuseumRadius} m, {plan.RimSegments.Count} tracks shortened, {plan.SpansMoved} museum span ends moved");
        }

        // ---- the save frame: locations on the museum's tracks are written and read as the map without the mod has them

        public static void ToMap(ref Snapshot.TrackLocation loc)
        {
            var f = _frame;
            if (f == null || !f.Touches(loc.segmentId)) return;
            loc.distance = f.ToMap(loc.segmentId, loc.distance, loc.endIsA);
        }

        /// <summary>
        /// Reads a location written in the map's frame. A place that doesn't exist on this mod's track (a car's
        /// middle inside the new pit, say) is pulled to the nearest end of its segment, so it's still a place on
        /// the track; for a car, PlaceCar then moves it far enough along to get all its wheels on.
        /// </summary>
        public static void FromMap(ref Snapshot.TrackLocation loc, Graph graph)
        {
            var f = _frame;
            if (f == null || !f.Touches(loc.segmentId)) return;
            float d = f.FromMap(loc.segmentId, loc.distance, loc.endIsA);
            var seg = graph?.GetSegment(loc.segmentId);
            if (seg != null)
            {
                float len = seg.GetLength();
                if (d < 0f) d = 0f;
                else if (d > len) d = len;
            }
            loc.distance = d;
        }

        /// <summary>
        /// Where a saved car's front wheels go, for a car on the museum's tracks: as the game does it when all the
        /// wheels land on track; else the car moves along its segment, the least it can, until they do. A car
        /// that can't fit on its segment at all goes to Lost Cars (the game's InvalidLocationException) rather
        /// than missing. False: not a museum car, the game does it.
        /// </summary>
        public static bool PlaceCar(int version, Car car, Location location, out Location wheelsFront)
        {
            wheelsFront = location;
            var f = _frame;
            var seg = location.segment;
            if (f == null || version < 1 || car == null || seg == null || !f.Touches(seg.id)) return false;
            var view = Graph.Shared?.Current;
            if (view == null) return false;

            float front = car.carLength / 2f - car.wheelInsetF;   // centre to front wheel bounds
            float rear = car.carLength / 2f - car.wheelInsetR;    // centre to rear wheel bounds
            try
            {
                var wf = view.LocationByMoving(location, front, false, Graph.EndOfTrackHandling.Throw);
                car.PositionWheelBoundsFront(wf, view, MovementInfo.Zero, false);
                wheelsFront = wf;
                return true;
            }
            catch (EndOfTrack) { }

            float len = seg.GetLength();
            if (!Frame.Fit(location.distance, len, front, rear, out float d))
                throw new InvalidLocationException($"Derail Valley Museum: car {car.DisplayName} is too long for {seg.id} ({len:F1} m)");
            var moved = new Location(seg, d + front, location.end);
            try { car.PositionWheelBoundsFront(moved, view, MovementInfo.Zero, false); }
            catch (EndOfTrack)
            {
                throw new InvalidLocationException($"Derail Valley Museum: car {car.DisplayName} doesn't fit on {seg.id}");
            }
            Log.Warning($"Derail Valley Museum: car {car.DisplayName} moved {Mathf.Abs(d - location.distance):F1} m along {seg.id} so all its wheels are on the track");
            wheelsFront = moved;
            return true;
        }

        // ---- the turntable's model

        public static bool IsOurs(Turntable t) => Active && t != null && t.id == Layout.TurntableId;

        public static void Build(GameObject container, Turntable turntable)
        {
            if (container == null) return;
            var controller = container.GetComponentInChildren<TurntableController>(true);
            if (controller != null) TurntableRefit.Apply(controller);
            else Log.Warning("Derail Valley Museum: the turntable has no model to stretch");
            try
            {
                var slots = Plan.UsedSlots.Where(s => s != Plan.LeadSlot).ToList();
                RoundhouseView.Create(container.transform, turntable.Position, Plan.BaseYaw, slots, controller);
            }
            catch (Exception e)
            {
                Log.Error("Derail Valley Museum: the roundhouse couldn't be built: " + e);
            }
        }
    }
}
