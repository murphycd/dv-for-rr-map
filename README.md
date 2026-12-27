# Derail Valley map for Railroader (unofficial)

By Crayon. Derail Valley's whole map in Railroader, track and terrain. Fan-made, nothing to do with either studio.

The map itself is vanilla: no DLL, no mod loader. It's a map pack plus two Relay scripts, Railroader's built-in scripting. Python's only for the build. Made for Railroader 0.6.3 and Derail Valley 99-build2702.

## What's in it

- Freight runs yard to yard. No contracts, no industries producing anything.
- About 90 seconds into a new game, the yards fill with around 1,000 cars billed to other yards. Each day about half the yards are busy and get a lot more than the rest. Delivered cars lose their waybill within a minute and get cleared at 06:00, when the refill brings in fresh ones.
- DV's speed signs are all there.
- Ground follows DV's: woods, meadows, fields, bare slopes, gravel in the yards. Trees grow where the ground says woods, the game's own. Each yard has a few of Railroader's own buildings, and about 260 more stand where DV has its warehouses, factories, offices, shops, stations and sheds, each the stock building closest in size. They're Railroader's buildings, so they don't look like DV's. DV's roads, parking lots and platforms aren't there.
- A new Company game starts you at the Harbor with an SW1, full of diesel and at 100%, with a hopper of coal, a tank car of diesel and a boxcar of repair parts coupled on. All four are yours and have no waybill, so take them wherever you want. Three Pullman cars on a Harbor passenger storage track are yours too, one with the handbrake on. You also get $10,000 of starting money. The SW1 sits on its independent brake like a bought loco and the cars have no handbrakes, so it's ready to go. An old save that already got its first loco doesn't get the starter cars or the Harbor's coaches. An old save that already has found locos keeps them all where they are and gets no new found locos, coaches or parts cars.
- The refill leaves your own cars alone: anything you bought, the starter cars, a loco, coaches or parts cars you found. It never deletes, re-tags or brakes them, and never parks a new cut between one of them and the end of the track you'd leave by.
- 17 abandoned locos are parked around the map, none at the Harbor, each on a spot of its own: one of each diesel (F7A, F7B, GP9, SD7, SW1), the weakest engine of each steam class by tractive effort (A-23, B-65, C-25, D-46, F-71, G-16, K-35, L-27, P-18, S-23, T-17) and the K-28T tank. `foundLocos.include` in Config picks them, see below. There are 20 spots: 16 of DV's loco tracks, one turntable stall at the Steel Mill and three hidden stubs where DV keeps its special vehicles. The F7B for DV's DE6 slug, the SW1 for the microshunter and the A-23 for the caboose are at the ends of those stubs, and the K-28T for the DM1U is on CS P1, the loco track by the City South museum. If your list leaves one of those four out, its spot gets another loco or a parts boxcar. All the stubs but the DE6 slug's have a shed beside them; that one's on a slope with no room. Walk up to one, select it, open it in the inspector, couple to it or move it and it's yours. In multiplayer only the host's walking, selecting and inspecting count. They're at 0% condition with no fuel, most in paint you can't buy, and they sit with the handbrake on: let it off before you tow one (Auto Engineer only tells you "1 handbrake applied"). Sell one as is and you get a quarter of its new price.
- The City South museum's turntable stalls have name boards, one for each loco on your list, so each one has its own stall to go home to. A stall's board stands on its right, seen from the turntable, between it and the next stall. M-26, the repair track, has none, and nor do M-19 and M-21, where the fuel cars stand, so there are 22 at most. They follow `foundLocos.include`.
- Sets of three Pullman cars stand on the passenger storage tracks at City West, Food Factory, Goods Factory and Machine Factory, found the same way as the locos. Find one car and the whole set is yours. They're in good shape and all in Pullman Green, like the Harbor's. The Harbor's, Food Factory's and City West's sets have an observation car on one end.
- Fuel in the museum: two coal hoppers (USRA 70T 3-Bay, 165,000 lb of coal each) on stall M-19 and two diesel tank cars (Single Dome, 10,000 gal each) on M-21, at the turntable end. Found like the parts boxcars: walk up, select or couple and the pair is yours. No waybill; the refill never touches them. They're in the stock dark grey and silver schemes. `foundLocos.fuel` turns them off.
- Three boxcars full of repair parts, 105,000 lb each, take the spots no loco took, one a spot, two a town at most: Food Factory A-03-P, Forest South A-01-P and Goods Factory A-05-P. That's 315,000 lb, plus the 80,000 lb in your starter boxcar. They're pale grey, a colour nothing else on the map has. You find each one the same way as the locos. They have no waybill: bill them to a repair track like the starter boxcar. The refill never touches them, found or not, wherever you leave them.
- Passenger service runs between DV's six towns, on DV's own passenger platform tracks (the -LP ones): City South (A-01-LP, A-02-LP), City West (B-03-LP to B-06-LP), Harbor & Town (F-01-LP; F-02-LP is the interchange), Goods Factory & Town (C-02-LP, C-03-LP), Food Factory & Town (B-01-LP, B-02-LP) and Machine Factory & Town (D-01-LP, D-02-LP). The line runs Machine Factory, City West, City South, Harbor, Goods Factory, Food Factory. DV's track carries on from Food Factory back to Machine Factory, but the game won't take a line that loops, so that stretch isn't on it and the timetable won't run it. The -SP tracks next to them are plain track, park your coaches there. The refill never touches a coach and never uses those tracks. Town sizes: City South and the Harbor are the big ones (up to 50 people waiting), City West 40, Machine Factory 30, Food Factory 25, Goods Factory 20. There are no industry contracts on this map, so towns don't grow past that.
- To start a passenger run, couple your three Harbor Pullman cars (or found ones, or coaches from the Equipment window: the Pullman heavyweight coach and observation car, the wood or steel lightweights) to a loco. Open a coach in the inspector, Passenger tab, tick the stations it should serve, and hit the copy button to give the same stops to the coaches coupled to it. Stop with the coaches on a station track and wait: people get on and off a couple at a time while the train stands still, and you get paid the fares as they get off at their stop. Fares are small, a dollar or few a head, more the farther they ride, and a fifth more with the observation car on the tail end. Auto Engineer in Road mode stops at the stations ticked on the coaches by itself (Company window, Settings, Passenger Stops turns that off). Waiting crowds grow through the day and thin out at night.
- Since the stations are on a line, the game's reputation counts passenger service. A freight-only railroad tops out around 70%, which is under what you need for the repair crews' speed bonus (over 80%) and the discount on new equipment (over 90%). Run passengers between the stations now and then to get it back.
- Anything you buy shows up on the Harbor Interchange track. That's the map's only interchange now, the City South museum roundhouse doesn't take deliveries anymore. In an old save, let anything you ordered to the museum arrive before you update, or it may never show up.
- Loco services are where DV has them and sell what DV sells there. A repair track at DV's 13 repair stations, a diesel stand where DV sells diesel (10 places), a coaling tower at DV's coal towers (10) and a water column at its water towers (19), each on a track close to DV's own, like the base game's engine services. So a steam loco finds coal at the Harbor, Coal Mine East and South, the Power Plant, Goods Factory, both Iron Ore Mines, Machine Factory, the Steel Mill and the Sawmill, and nowhere else. Where DV's water and coal towers stand on a roundhouse lead (the Harbor, Iron Ore Mine West, City West, Machine Factory, Oil Well Central), so do the column and tower; coal for that tower still unloads on the station's fuel track. City South's diesel, coal and water stand by the museum roundhouse, where there's no track to put them on, so City South only repairs (in the museum's first stall on the right off the turntable) and has a water column on A-03-L. Auto Engineer only crosses a turntable straight through to the stall opposite the lead. The Harbor's fuel stall and Machine Factory's repair stall are opposite theirs, but the Harbor's repair stall, the Steel Mill's second repair track, the museum's shop stall and the found loco on the Steel Mill's turntable aren't, so turn the table and drive those by hand. Set a handbrake on whatever you leave on a repair or fuel track, because some of them sit on a slight grade and a car with no brakes on rolls off. Every repair track can overhaul. Each repair station's parts store holds 100,000 lb (the game shows 50 T) and starts with 15,000 lb, 7.5 T (partsStart in Config), and each diesel stand and coaling tower starts with a quarter of its store. That's all you get for free besides your starter cars and the three parts boxcars you can find. An old save keeps the parts it has; a store it never had set gets 15,000 lb the first time you load it with this version, unless it holds more. Parts unload on the repair track, diesel and coal on the fuel track, but only from a car billed there: open the car in the inspector, Operations tab, set When Loaded to the station's Repair Track, Diesel Stand or Coaling Tower, and spot it on that track. Your starter cars have no waybill, so do that first. To restock, it's the base game's way, with your own empty cars: set When Empty to Coal, Diesel Fuel or Repair Parts at Harbor Fuel Co. or Harbor Locomotive Works (the Buy rows), and leave the car on the Harbor Interchange track. At the next interchange serve it goes off the map and you pay, about $280 for a hopper of coal, $2,700 for a tank car of diesel or $2,400 for a boxcar of parts, plus $30 handling a car (the menu shows the exact price). It comes back full at the serve a day later, already billed to its When Loaded spot if you set one. The Equipment window only sells cars and locos, not loads.
- A 0% loco has no pull. Tow it onto a repair track: it gets fixed a bit each day for $50 a day in wages (the shop's panel sets the speed), using the station's parts. A found loco from 0% eats 42,000 to 98,000 lb of parts with its tender (your starter boxcar holds 80,000 lb), so a store's 15,000 lb start goes nowhere near one loco, and takes about 2½ to 7 days. Then fuel it. Anything parked on a repair track gets fixed too, and you pay its wages.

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

To update, grab the new repo and run step 4 again. Saves carry over unless the track ids change, and I'll say if they do. 1.1.0 changes some: a car standing on changed track gets pulled off when you load, and the Lost Cars window lets you place it again. Coming from 1.1.0, cars parked on HB's yard tracks D-07-L and F-02-LP may shift or land in the Lost Cars window, since those got straightened. To uninstall, close Railroader and run `.venv\Scripts\python tools\dvpack\install.py --uninstall --name dv` (`.venv/bin/python tools/dvpack/install.py --uninstall --name dv` on Linux; add `--moddev DIR` if you installed with one). Done when it says `"action": "removed"`. After an update Railroader asks at startup, and again when you load an older save, whether to use the installed version: pick the installed one.

In multiplayer everyone needs their own build, made from their own DV.

## Museum add-on (optional)

`museum/` is a separate DLL mod, Derail Valley Museum. It gives the City South museum a 52 m turntable, big enough for a B-65 and a K-28T at once, and a big brick roundhouse built in code. The map plays the same without it. It needs the map and Railroader's Allow DLL Mods (Preferences), and does nothing on any other map.

To build it you need the .NET SDK. Run `bash museum/build.sh` (Git Bash on Windows), then copy `museum/out/dv-museum` next to the map's `dv` folder, wherever you installed it. Set `GAMEDIR` to Railroader's `Railroader_Data/Managed` folder first on Linux, or if Railroader isn't in Steam's default place.

Loading an existing save after turning it on or off, Railroader says the save's mods differ: pick Keep My Current Mods. Turning it on or off in an existing save: cars keep their place, but what counts is where a car's wheels land. Adding it, a car with wheels in the bigger pit (within about 11 m of the old pit edge) gets pushed out along its stall, or goes to Lost Cars if that breaks its coupling or it doesn't fit. Removing it, a car on the bridge with a wheel more than 15 m from the middle goes to Lost Cars or, if it runs off the end, the game drops it. Move cars off the museum's tracks and the bridge first. AE waypoints and player signs on museum track can move up to 11 m.

## Config

Settings are in `Scripts/Config.json` in the installed `ModDev/dv` folder (`Documents\Railroader\ModDev\dv` on Windows). Change it, then reload the world or type `/script reload` in the console. Rebuilding overwrites it, so put changes you want to keep in the repo's `relay/Scripts/Config.json` too. A bad value goes back to its default and warns in the log. A key that's missing uses its default. Whole numbers have to stay under 2147483648 or the game ignores the whole file. The file's `about` lines say the same as this table, short.

| Key | Default | Allowed | What it does |
|---|---|---|---|
| `enabled` | `true` | true, false | false = the script stops at load, only the speed signs stay. No refill: no new cars, and refill cars already out are never cleared or aged out. No first loco, starter cars or Harbor coaches, no starting money. The repair parts stores keep the game's 25,000 lb instead of `partsStart`. No found locos, coaches or parts cars get placed, and ones already out can't be claimed. A new save gets no museum boards; a save that has them keeps them. |
| `capN` | `1300` | 0 to 100000 | Most refill cars on the map at once. |
| `fillShare` | `0.25` | over 0, up to 1 | How much of each yard's outbound and storage track the refill fills, times the day's fill below. |
| `busyYardShare` | `0.5` | 0 to 1 | Share of yards that are busy on a given day, picked from the date. |
| `busyYardFill` | `3.5` | 0 to 20 | Busy yards fill to fillShare x this. |
| `quietYardFill` | `1.5` | 0 to 20 | The rest fill to fillShare x this. |
| `poolRoomShare` | `0.7` | over 0, up to 1 | Share of each destination's track the refill bills cars toward. |
| `carMeters` | `14.0` | 1 to 100 | Metres counted for a car with no known length. |
| `cutMin`, `cutMax` | `2`, `10` | 1 to 100 | Cars per cut. A cutMax under cutMin is taken as cutMin. |
| `batchCars` | `0` | 0 to 100000 | Most cars one refill places, 0 = no limit. |
| `framesPerCut` | `1` | 0 to 600 | Frames waited after each cut placed, 0 = no wait. |
| `removePerFrame` | `50` | 0 to 100000 | Cars removed or re-tagged a frame, 0 = all at once. |
| `scanPerFrame` | `100` | 0 to 100000 | Cars read a frame, 0 = all at once. |
| `tracksPerFrame` | `40` | 0 to 100000 | Tracks read a frame, 0 = all at once. |
| `loadWaitSeconds` | `90` | 0 to 100000000 | Seconds after a load before a refill may run. |
| `pollSeconds` | `2.0` | 0.1 to 3600 | Seconds between the script's checks. |
| `stoppedSeconds` | `30` | 0 to 86400 | Seconds a delivered car has to stand still before it can be removed. |
| `ageOutDays` | `7` | over 0, up to 36500 | Days before a car you moved but didn't deliver gets deleted. Moving it resets the count. Cars still on the track they spawned on never age out. |
| `tagPrefix` | `"dv:"` | any text but "" | Marks the refill's waybills. Don't change it on a save with refill cars or they never get cleaned up. |
| `firstFillOnNewGame` | `true` | true, false | false = a new save waits for the 06:00 refill instead of filling 90 s in. |
| `pay.loadedBase`, `pay.loadedPerMile` | `0`, `9` | 0 to 1000000 | $ a loaded car gets: base + per mile x miles. |
| `pay.emptyBase`, `pay.emptyPerMile` | `0`, `8` | 0 to 1000000 | The same for an empty car. |
| `pay.zero` | `false` | true, false | true = refill cars pay nothing. |
| `handbrakeEveryLoaded` | `3` | 0 to 1000 | A handbrake on every Nth car of a loaded cut, 0 = none. |
| `survivorBrakeEvery` | `3` | 1 to 1000 | When the 06:00 refill takes cars out of a string, a handbrake on every Nth of its own cars left. |
| `loadedBrakeWeight` | `3` | 1 to 1000 | A loaded car counts as this many cars for that. |
| `placeFailsPerPool` | `6` | 1 to 1000 | Failed placements before a yard is skipped for the rest of a refill. |
| `firstLoco.enabled` | `true` | true, false | false = a new Company game starts with nothing. |
| `firstLoco.cars` | SW1 + 3 cars | a list of car ids, engine first | The starter consist: `["rr/ld-sw1", "rr/ht-hopper01", "rr/tm-tankcar01", "rr/xm-boxcar02"]`. All yours, coal, diesel and parts cars full. |
| `firstLoco.coaches` | `true` | true, false | false = no Pullman cars at the Harbor. |
| `foundLocos.enabled` | `true` | true, false | false = no found locos, coaches, parts or fuel cars, and no museum boards. |
| `foundLocos.condition` | `0.0` | 0 to 1 | Found locos' condition. |
| `foundLocos.emptyFuel` | `true` | true, false | false = they keep their fuel. |
| `foundLocos.findMetres` | `30` | 0 to 1000 | How close you walk before one's yours, 0 = walking up doesn't count. |
| `foundLocos.include` | the 17 above | a list of car ids | The found locos, see below. |
| `foundLocos.partsCars` | `3` | 0 to 100 | Parts boxcars, on the spots no loco took. A bigger number only helps if your list leaves more spots free. |
| `foundLocos.partsPerTown` | `2` | 0 to 100 | Most parts boxcars in one town. |
| `foundLocos.coachSets` | `4` | 0 to 4 | Found Pullman sets: City West, Food Factory, Goods Factory, Machine Factory, in that order. 0 = none. |
| `foundLocos.coachCars` | `3` | 1 to 20 | Cars in each set, the Harbor's too. A short track takes fewer: City West holds 4, Goods Factory 5, Food Factory 7, Machine Factory 8, the Harbor 11. |
| `foundLocos.fuel` | `true` | true, false | false = no coal hoppers or diesel tank cars in the museum. |
| `openingBalance` | `10000` | 0 to 1000000000 | Starting money for a new Company game, 0 for none. |
| `partsStart` | `15000` | 0 to 100000 | Pounds of repair parts each loco service's store starts with (15,000 lb is 7.5 T; a store holds 100,000 lb, 50 T). Set once per station per save, and only where the store holds less. |
| `logEachCut` | `false` | true, false | true = a log line for every cut placed. |

There's also a `test` block for debugging, not in the file: `{"refillNow": false, "noRefill": false}`. Leave it out.

`include`, `partsCars`, `partsPerTown`, `coachSets`, `coachCars` and `fuel` are read once per save, the first time it places found cars, and kept with the save. Changing them later does nothing to that save; start a new game to see the change. A save that already has found locos from an older version keeps them and gets nothing new. `firstLoco` is read once too, when a new game places its first loco.

`foundLocos.include` is a list of the car ids below, in quotes, comma between:

```
"include": ["rr/ld-sw1", "rr/ls-284-b65", "rr/ls-282-k28t"]
```

One loco to a spot, 20 spots, so 20 at most. An id the game doesn't have is left out with a warning in the log. A second copy of an id gets placed only if a spot is still free once every other loco has one. Spots left over get parts boxcars, `partsCars` of them at most. `[]` = no found locos, only parts boxcars. The museum has 22 boards: a list of more than 22 different locos leaves the rest without one, and the log says which. MF A-01-P doesn't fit the four longest (B-65, P-48, F-71, P-43), OWN A-01-P not the B-65, P-48 or F-71, and the Steel Mill stall takes nothing over 18.4 m with couplers.

| Id | Loco | | Id | Loco |
|---|---|---|---|---|
| `rr/ld-f7a` | EMD F7A | | `rr/ls-2442-l27` | L-27 Articulated |
| `rr/ld-f7b` | EMD F7B | | `rr/ls-462-p18` | P-18 Pacific |
| `rr/ld-gp9` | EMD GP9 | | `rr/ls-462-p43` | P-43 Pacific |
| `rr/ld-sd7` | EMD SD7 | | `rr/ls-462-p48` | P-48 Pacific |
| `rr/ld-sw1` | EMD SW1 | | `rr/ls-060-s23` | S-23 Switcher |
| `rr/ls-440-a23` | A-23 American | | `rr/ls-080-s51` | S-51 Switcher |
| `rr/ls-442-a26` | A-26 Atlantic | | `rr/ls-460-t17` | T-17 Ten Wheeler |
| `rr/ls-284-b65` | B-65 Berkshire | | `rr/ls-460-t21` | T-21 Ten Wheeler |
| `rr/ls-280-c25` | C-25 Consolidation | | `rr/ls-460-t22` | T-22 Ten Wheeler |
| `rr/ls-480-c40` | C-40 Mastodon | | `rr/ls-262-g16` | G-16 Prairie |
| `rr/ls-280-c46` | C-46 Consolidation | | `rr/ls-260-g24` | G-24 Mogul |
| `rr/ls-280-c55` | C-55 Consolidation | | `rr/ls-260-g25` | G-25 Mogul |
| `rr/ls-2100-d46` | D-46 Decapod | | `rr/ls-282-k28t` | K-28T Logging Tank Mikado |
| `rr/ls-2102-f71` | F-71 Santa Fe | | `rr/ls-282-k35` | K-35 Logging Mikado |

`tools/track/priority.json` sets which track Auto Engineer prefers. Rebuild after changing it.

## Known issues

- Auto Engineer can't route from SW or CW to MB or CME in one go. It says it couldn't find a route, or that the train is too long, even for a lone loco, and just sits there. Send it to Road 8 first (the main line across the top of the Harbor wye, about 3 km north-west of the Harbor), then on.
- Some tight curves are posted up to 20 mph below DV's signs. Railroader puts its own lower limit on curves that sharp. Track's moved up to 1.5 m off DV's line to ease them, but some can't move far enough because of diamonds or the track next door.
- Speed signs beside trestles sit on a blank sign post laid flat under the deck, as a bracket.
- 10 trestle spans in 5 gorges have no trestle under them. The deck's too high off the ground for Railroader to build one. They're about 800 m out of MB, between CMS and FRS, 3 km out of IMW, and 700 m and 3 km out of GF. 4 speed signs there have their posts stop level with the ties instead of hanging under the deck, so they stand 1.5 m higher than the rest: two by MB, one between CMS and FRS, one by GF.
- About 80 speed signs stand on the other side of the track from DV's, where DV has them between two tracks. One sign is moved 38 m along the track so it doesn't stand in another track's way.
- Builds on Linux come out a hair different from Windows ones: track and signs under a millimetre apart, banks up to 23 cm apart in 13 spots, never under the track.
- The Milestones tab says it isn't available. Railroader only has milestones for its own map.
- Loading tracks get no cars. On purpose.
- Grades go over 5% in places. Heavy trains stall.
- When the 06:00 refill pulls delivered cars out of a standing string, it sets handbrakes on its own cars that are left, never on yours. Strings with a loco coupled are left alone.
- 25 of DV's 100 cargos have no real match, since Railroader has no stock cars, autoracks or gas cars. Livestock rides in boxcars, new cars in 50 ft boxcars, industrial gases in tank cars, vehicles and military loads on flatcars.
- No water. The sea and river beds are dry mud, with a gravel shore up to the land.
- Two spots where track crosses over track have no bridge under the rails. Railroader can't draw one from a map pack.
- Some tunnel portals have stretched rock textures up close.
- Steep ground is drawn as bare rock, so the IMW pit and the hill at FF look rough. DV's rocky ground is pale bare earth. The fir woods out on the meadows are a guess at DV's.
- A Sandbox railroad named "Atlantic Railway" with the mark ATL gets no speed signs and no refill. That's the map editor's railroad, and the scripts spot the editor by that name. Rename yours with `/recharter`.
- Don't use the map editor's Fetch Terrain on this map. It fills tiles with real-world elevation or land cover, not DV's.

## License

My stuff is CC0, see LICENSE. The games aren't mine. Derail Valley is Altfuture's and Railroader is Giraffe Lab's. `tools/track/search.py` and `tools/track/routes.py` reproduce Railroader's route search and `tools/track/switchcheck.py` its switch build, so CC0 doesn't cover them.
