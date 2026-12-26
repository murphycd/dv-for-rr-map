using System;

namespace DvMuseum.Core
{
    /// <summary>
    /// The one turntable this mod changes, and the numbers everything else is built from. The map ships it at radius
    /// 15 (the game's only turntable model is a 30 m bridge); with this mod it is 26, a 52 m bridge, as in Derail
    /// Valley's City South museum.
    /// </summary>
    public static class Layout
    {
        public const string MapDefinition = "dv/dv-map";
        public const string TurntableId = "TT.10212_1481";
        public const string BridgeSegmentId = TurntableId + "-Bridge";

        public const float MapRadius = 15f;
        public const float MuseumRadius = 26f;
        public const float Delta = MuseumRadius - MapRadius;      // 11 m: how far each rim node moves out
        public const float Stretch = MuseumRadius / MapRadius;     // 1.7333: the model's horizontal stretch

        public const int Subdivisions = 36;
        public const int ExpectedRimSegments = 26;                 // 25 stalls and the lead

        // Where the map puts it; the mod refuses to act if the map has moved it.
        public const double CentreX = 2212.4805, CentreY = 134.898, CentreZ = -6518.6299;
        public const double CentreTolerance = 0.05;

        // Ops: the museum shop's repair track (M-26) keeps this much track clear off the table end. The map keeps
        // 5 m; on the 38.1 m stall, with 3 m off the buffer, that leaves 30.1 m, too short for a B-65 and tender.
        public const double SpanRimMargin = 2.0;
        public static readonly string[] SpanIndustries = { "E.CSM" };

        /// <summary>The slot angle, in degrees clockwise from +z (the game's yaw), of stop index i.</summary>
        public static double SlotYaw(double baseYaw, int i) => baseYaw + i * 360.0 / Subdivisions;

        public static double NormDeg(double a)
        {
            a %= 360.0;
            return a < 0 ? a + 360.0 : a;
        }
    }
}
