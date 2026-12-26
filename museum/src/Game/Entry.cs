using System;
using System.IO;
using System.Reflection;
using Railroader.Modding;

namespace DvMuseum
{
    /// <summary>
    /// The mod's start. Railroader loads this DLL only when the mod is ticked, DLL mods are allowed, and the map mod
    /// dv/dv it requires is there and ticked; the patches go on here and come off on unload. They do nothing
    /// until a map load finds the Derail Valley map (Museum.Decide).
    /// </summary>
    public sealed class Entry : IModEntryPoint
    {
        // Info.json's version, which the build stamps into the DLL
        internal static readonly string Version = typeof(Entry).Assembly.GetName().Version.ToString(3);
        const string HarmonyId = "dv.museum";

        static bool _resolverAdded;
        static string _directory;

        public void OnModLoad(IModContext context)
        {
            Log.Use(context.Log);
            _directory = context.ModDirectory;
            AddResolver();
            try
            {
                Patches.Apply(HarmonyId);
                Log.Info("Derail Valley Museum " + Version + " loaded; it builds the museum only on the Derail Valley map");
            }
            catch (Exception e)
            {
                Log.Error("Derail Valley Museum " + Version + " couldn't patch the game, so it does nothing: " + e.GetType().Name + ": " + e.Message);
                try { Patches.Remove(HarmonyId); } catch (Exception) { }
            }
        }

        public void OnModUnload()
        {
            try { Patches.Remove(HarmonyId); }
            catch (Exception e) { Log.Error("Derail Valley Museum: unpatching failed: " + e.Message); }
            Museum.Reset();
            try { Looks.Destroy(); }
            catch (Exception e) { Log.Error("Derail Valley Museum: freeing materials failed: " + e.Message); }
            Log.Use(null);
        }

        // 0Harmony.dll sits beside this DLL; the game doesn't ship one. Only this assembly's requests are answered.
        static void AddResolver()
        {
            if (_resolverAdded) return;
            _resolverAdded = true;
            var own = typeof(Entry).Assembly;
            AppDomain.CurrentDomain.AssemblyResolve += (sender, args) =>
            {
                if (new AssemblyName(args.Name).Name != "0Harmony" || args.RequestingAssembly != own) return null;
                string dir = Path.GetDirectoryName(own.Location);
                if (string.IsNullOrEmpty(dir)) dir = _directory;
                if (string.IsNullOrEmpty(dir)) return null;
                string path = Path.Combine(dir, "0Harmony.dll");
                return File.Exists(path) ? Assembly.LoadFrom(path) : null;
            };
        }
    }

    internal static class Log
    {
        static IModLogger _log;
        public static void Use(IModLogger log) => _log = log;
        public static void Info(string m) { if (_log != null) _log.Info(m); else UnityEngine.Debug.Log(m); }
        public static void Warning(string m) { if (_log != null) _log.Warning(m); else UnityEngine.Debug.LogWarning(m); }
        public static void Error(string m) { if (_log != null) _log.Error(m); else UnityEngine.Debug.LogError(m); }
    }
}
