# Derail Valley map for Railroader (unofficial)

By Crayon. Derail Valley's whole map in Railroader, track and terrain. Fan-made, nothing to do with either studio.

Vanilla. No DLL, no mod loader. It's a map pack plus two Relay scripts, Railroader's built-in scripting. Python's only for the build. Made for Railroader 0.6.3 and Derail Valley 99-build2702.

## What's in it

- Freight runs yard to yard. No contracts, no industries producing anything.
- About 90 seconds into a new game, the yards fill with around 620 cars billed to other yards. Every morning at 06:00 the refill clears delivered cars and brings in fresh ones.
- DV's speed signs are all there.
- A new Company game gives you a first locomotive, a GP9 at the Harbor, and $10,000 of starting money.
- Anything you buy shows up at the City South Museum roundhouse unless you pick the Harbor in the Equipment window.

## Building it

You need both games installed. The map belongs to Altfuture, so I'm not uploading it. Don't upload what you build either. build.py makes it from your own DV install and never writes to either game.

1. Clone the repo, or Download ZIP and unzip it. Windows' Extract All adds an extra folder, so use the one with build.py in it.
2. Get Python 3.15. The big button on python.org gives you Python's install manager: install it, then run `py install 3.15` in a terminal. The standalone 3.15 installer linked under the button works too, keep "py launcher" ticked. 3.12 to 3.14 work too. Linux: see below.
3. If you've never started Railroader, start it once so it makes its folders, then close it. It has to be closed for the install.
4. Open a terminal in the folder with build.py (in Explorer, right-click empty space in that folder, Open in Terminal; on Windows 10, click the address bar, type `powershell`, press Enter) and run these one at a time:
   ```
   py -3.15 -m venv --clear .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   .venv\Scripts\python build.py --install
   ```
   On 3.12 to 3.14, put your version in the first line, like `py -3.13`. If pip says `Ignoring` for every line, the venv has the wrong Python. Run the build.py line anyway and it tells you how to fix it.
5. Start Railroader, new Company game, pick "Derail Valley". Then raise the speed limit: Company window, Settings, Features, Railroad Speed Limit. It's 45 mph by default and DV's main line is faster.

On Linux, open a terminal and `cd` into the folder with build.py. `python3 --version` has to say 3.12 to 3.15. On Debian or Ubuntu, run `sudo apt install python3-venv` first. Then step 4 is:
```
python3 -m venv --clear .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python build.py --install
```
If your python3 is another version, install uv (`curl -LsSf https://astral.sh/uv/install.sh | sh`, then open a new terminal) and swap the first line for `uv venv --clear --seed --python 3.15 .venv`.

build.py finds both games through Steam. Done when the last line says `installed in`. Takes 5 to 20 minutes, longer on a busy PC or with the games on a network drive, and needs about 3 GB free. The installed map's about 650 MB. You can delete `output/` after.

Without `--install` it only builds `output/dv` and tells you where to copy it.

Flags you might need:

```
--dv PATH      DV's install folder, the one with DerailValley.exe, if Steam can't find it
--rr PATH      Railroader's folder, same
--moddev DIR   Railroader's ModDev folder, if it picks the wrong one. On Linux it finds the Proton one itself:
               steamapps/compatdata/1683150/pfx/drive_c/users/steamuser/Documents/Railroader/ModDev
--jobs N       terrain workers, picked from your CPUs and free RAM. Go lower if it runs out of memory
--force        build on a DV version other than 99-build2702
```

`--help` has the rest. Ctrl+C is fine, the next run cleans up.

To update, grab the new repo and run step 4 again. Saves carry over unless the track ids change, and I'll say if they do. 1.1.0 changes some: a car standing on changed track gets pulled off when you load, and the Lost Cars window lets you place it again. To uninstall, close Railroader and run `.venv\Scripts\python tools\dvpack\install.py --uninstall --name dv` (`.venv/bin/python tools/dvpack/install.py --uninstall --name dv` on Linux; add `--moddev DIR` if you installed with one). Done when it says `"action": "removed"`.

In multiplayer everyone needs their own build, made from their own DV.

## Config

Settings are in `Scripts/Config.json` in the installed `ModDev/dv` folder (`Documents\Railroader\ModDev\dv` on Windows). Change it, then reload the world or type `/script reload` in the console. Rebuilding overwrites it, so put changes you want to keep in the repo's `relay/Scripts/Config.json` too. Bad values go back to default and warn in the log.

```
enabled              true          false = no refill, first locomotive or starting money (speed signs stay)
fillShare            0.25          how much of each yard's outbound and storage track to fill
capN                 750           most refill cars on the map at once
cutMin, cutMax       2, 10         cars per cut
ageOutDays           7             days before a car you moved but didn't deliver gets deleted
                                   Moving it resets the count. Cars still on the track they spawned on never age out.
pay.loadedPerMile    9             $ a car a mile, loaded
pay.emptyPerMile     8             $ a car a mile, empty
firstLoco.enabled    true          false = no first locomotive
firstLoco.cars       ["rr/ld-gp9"] the first locomotive
openingBalance       10000         starting money for a new Company game, 0 for none
```

Leave the other keys alone.

`tools/track/priority.json` sets which track Auto Engineer prefers. Rebuild after changing it.

## Known issues

- Auto Engineer can't route from SW or CW to MB or CME in one go. It says it couldn't find a route, or that the train is too long, even for a lone loco, and just sits there. Send it to Road 8 first (the main line across the top of the Harbor wye, about 3 km north-west of the Harbor), then on.
- Some tight curves are posted up to 20 mph below DV's signs. Railroader puts its own lower limit on curves that sharp. Track's moved up to 1.5 m off DV's line to ease them, but some can't move far enough because of diamonds or the track next door.
- Speed signs over bridges stand on a stack of blank sign posts down to the ground. The map view shows a black square at each of those spots.
- A few signs are moved up to 40 m along the track so they don't stand in another track's way.
- Builds on Linux come out a hair different from Windows ones: banks up to 34 cm apart in 11 spots, never under the track.
- The Milestones tab says it isn't available. Railroader only has milestones for its own map.
- Loading tracks get no cars. On purpose.
- Grades go over 5% in places. Heavy trains stall.
- When the 06:00 refill pulls delivered cars out of a standing string, it sets handbrakes on what's left, your cars too. Strings with a loco coupled are left alone.
- 25 of DV's 100 cargos have no real match, since Railroader has no stock cars, autoracks or gas cars. Livestock rides in boxcars, new cars in 50 ft boxcars, industrial gases in tank cars, vehicles and military loads on flatcars.
- No water. The sea and rivers are flat grass at water level.
- Two spots where track crosses over track have no bridge under the rails. Railroader can't draw one from a map pack.
- Some tunnel portals have stretched rock textures up close.
- Steep ground is drawn as bare rock, so the IMW pit and the hill at FF look rough.
- A Sandbox railroad named "Atlantic Railway" with the mark ATL gets no speed signs and no refill. That's the map editor's railroad, and the scripts spot the editor by that name. Rename yours with `/recharter`.
- Don't use the map editor's Fetch Terrain on this map. It fills tiles with real-world elevation or land cover, not DV's.

## License

My stuff is CC0, see LICENSE. The games aren't mine. Derail Valley is Altfuture's and Railroader is Giraffe Lab's. `tools/track/search.py` and `tools/track/routes.py` reproduce Railroader's route search and `tools/track/switchcheck.py` its switch build, so CC0 doesn't cover them.
