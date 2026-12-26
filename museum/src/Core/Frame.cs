using System;
using System.Collections.Generic;

namespace DvMuseum.Core
{
    /// <summary>
    /// Saves keep a car as (segment, metres from one end). On the 26 tracks that meet the museum table, a distance
    /// from the table end means 11 m less with this mod than without it, and on the bridge a distance from either
    /// end means 11 m more. So the mod writes every such location as the map without the mod would have it, and
    /// reads it back the same way: a car keeps its place on the ground when the mod is added to a save or taken out.
    /// Distances from a stall's buffer end don't change.
    /// </summary>
    public sealed class Frame
    {
        readonly Dictionary<string, bool> _rimIsA;
        readonly string _bridge;
        readonly float _delta;

        public Frame(IDictionary<string, bool> rimSegments, string bridgeSegmentId, float delta)
        {
            _rimIsA = new Dictionary<string, bool>(rimSegments, StringComparer.Ordinal);
            _bridge = bridgeSegmentId;
            _delta = delta;
        }

        /// <summary>The distance as the map without the mod has it (for writing).</summary>
        public float ToMap(string segmentId, float distance, bool endIsA)
        {
            if (segmentId == null) return distance;
            if (segmentId == _bridge) return distance - _delta;
            if (_rimIsA.TryGetValue(segmentId, out bool rimIsA) && rimIsA == endIsA) return distance + _delta;
            return distance;
        }

        /// <summary>The distance on this mod's track, from one written as the map without the mod has it (for reading).</summary>
        public float FromMap(string segmentId, float distance, bool endIsA)
        {
            if (segmentId == null) return distance;
            if (segmentId == _bridge) return distance + _delta;
            if (_rimIsA.TryGetValue(segmentId, out bool rimIsA) && rimIsA == endIsA) return distance - _delta;
            return distance;
        }

        /// <summary>
        /// Where a car's middle goes on a segment of length len so its wheels, front metres ahead of the middle
        /// and rear metres behind, are all on it (5 cm in from each end), moved the least from d. False when the
        /// car's wheels don't fit on the segment at all.
        /// </summary>
        public static bool Fit(float d, float len, float front, float rear, out float fitted)
        {
            float lo = rear + 0.05f, hi = len - front - 0.05f;
            fitted = d;
            if (hi < lo) return false;
            fitted = d < lo ? lo : d > hi ? hi : d;
            return true;
        }

        public bool Touches(string segmentId) => segmentId != null && (segmentId == _bridge || _rimIsA.ContainsKey(segmentId));
    }
}
