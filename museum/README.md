# Derail Valley Museum

Optional DLL add-on for the Derail Valley map. It turns the City South museum turntable into the full-size
one from Derail Valley (52 m bridge, 26 m radius, instead of the 30 m bridge the map ships with) and puts a
big brick roundhouse over it, built in code, Derail Valley style: a ring of brick bays with roof
skylights, and over the table a rotunda: a glass drum on the door wall, a cone roof, a dome and a spike.

The map doesn't need it. Without it you get the plain 30 m table and no building.

## Install

Build it with `museum/build.sh` (see Build below), then copy `museum/out/dv-museum` next to the `dv`
folder, wherever you installed the map: `build.py --install` puts the map in `Documents\Railroader\ModDev`,
and `Documents\Railroader\Mods` works too. Tick Derail Valley Museum in the mod list and turn on Preferences > Allow DLL Mods. Ticking the museum ticks
the map too, and you can't untick the map while the museum is ticked. If the map isn't installed, the museum
shows "Missing required dependency: dv/dv" and stays off.

It only does anything on the Derail Valley map. Load any other map and it writes one line in the log and
sits still.

## What changes

- The museum table gets a 26 m radius. All 26 tracks off it (25 stalls and the lead) get 11 m shorter at
  the table end, so stalls go from 49.1 m to 38.1 m. Track ids don't change. Nothing else in the map moves.
- The museum shop's repair track (M-26) now starts 2 m off the table instead of 5 m, so a big engine and
  tender (about 30 m) still fit on it. If the map still has the old museum interchange, its spans are left
  alone.
- The game's turntable model gets stretched to fit. It's the only turntable model the game has, and its
  meshes can't be edited, so the bridge stretches along its length: the gauge stays right, but the operator
  hut and the tie spacing come out 1.73x longer.
- The pit and the ground under the hall get dug and levelled when the map loads. Trees and grass are cleared
  under the hall.

## Saves

The mod writes positions on the museum's tracks the way the map without the mod has them, and reads them
back the same way, so a car stays where it was on the ground when you add or remove the mod. What decides
whether that works is where a car's wheels end up, not its middle:

- Adding the mod: a car with wheels inside the bigger pit (anything within about 11 m of the old pit edge,
  wheels included) gets pushed out along its stall until every wheel is on the rails, and the log says so.
  If that pulls it away from cars it's coupled to, or it's too long for the stall, it goes to Lost Cars.
- Removing the mod: once it's gone it can't help. A car on the bridge with a wheel more than 15 m from the
  bridge's middle doesn't fit the small bridge: the game goes to Lost Cars or, if it runs off the end, drops
  the car with an error. Cars on the stalls are fine.

So move cars off the museum's tracks and the bridge before you add or remove the mod.

AE waypoints and player signs on museum track can move by up to 11 m.

Multiplayer: everyone needs the mod, because it changes the track.

## Build

The version lives in one place: `"version"` in `museum/Info.json`. The DLL takes it from there, and the
built Info.json requires that version or later of the map (`dv/dv >=<version>`), so the museum and the map
move to a new version together.

`museum/build.sh [parent folder]` builds against your Railroader install and lays out the mod folder,
`dv-museum` in that parent (default `museum/out`): Info.json, DvMuseum.dll, 0Harmony.dll and Harmony's MIT
licence. It only ever replaces those four files, and refuses a `dv-museum` folder that isn't an earlier build.
Set `GAMEDIR` to your `Railroader_Data/Managed` folder on Linux, or anywhere Railroader isn't in Steam's
default Windows place. It needs the .NET SDK. `museum/test` holds offline checks: the track edit against a built Map.json, the save
position round trip, and the building's clearances. Run it with `dotnet run -c Release --project museum/test
-- <Map.json> [folder for OBJ files, or -] [Tables.json]`. With the map's built Tables.json it also checks
the museum name boards against the building.

Every shape and the brick pattern are written as code here. Nothing is copied from Derail Valley or the game.
