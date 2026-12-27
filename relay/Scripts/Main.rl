// The daily freight refill for the Derail Valley map in Railroader 0.6.3.
//
// Once a day, at the interchange service hour (06:00 by default), on the host, it
//   1. looks at every car once and fixes the removal list before it removes anything: a car is removable when it is
//      a delivered refill car (marked "dv.delivered" by clearDelivered and still without a waybill, or with a
//      completed waybill of ours, tagged "dv:<game day>", that clearDelivered hasn't cleared yet: a save from before
//      it), it isn't owned, it has stood 30 s, no locomotive is coupled to it and it is no locomotive or tender
//      itself; aged out when the same holds but the waybill is open, the car is off its origin
//      track and it has stood in one place off it for more than 7 days. That age counts from the first pass that
//      found the car where it stands: that pass rewrites the tag to "dv:<that day>@<x>,<z>" (its spot, whole metres),
//      a later pass that finds it elsewhere rewrites it again, and a pass that finds it back on its origin drops the
//      spot. So a car the player moved within the last 7 days is never aged out, and a car is never aged by the day it
//      was spawned;
//   2. removes them, then sets the handbrake on every survivorBrakeEvery-th car of each piece left of a cut that lost
//      cars (a loaded car counting as loadedBrakeWeight cars), at least one a piece, also when a removal throws,
//      unless the piece has a locomotive or was moving before the removal;
//   3. spawns cuts of 2 to 10 cars, one a frame, waybilled across the map: loaded from an outbound track to an inbound
//      track of a yard that takes the cargo, empty from a storage track to a storage track of another yard that loads
//      that car type. Each origin pool (a yard's outbound tracks for its loaded hauls, its storage tracks for its
//      empty hauls) is filled toward its own target, set by the map and the game day alone: fillShare of the pool's
//      track metres, times busyYardFill in a yard busy that day and quietYardFill in the others (busyYardShare of
//      the yards are busy, picked from the day, so every load of a day picks the same; busyYards), in cars of the
//      mean coupled length its hauls draw (carMeters for a car the tables give no length). N is only a ceiling:
//      spawning never takes live refill cars (tagged, or delivered and not yet removed), wherever they stand, past
//      N; it changes no target.
//      A destination track's room is its length less the metres taken by the cars standing there and by the cars
//      billed there still on the way (each car's own length); the reservation is soft. A cut is never placed on a
//      track where a car is moving or coupled to a locomotive (a cut placed earlier in the same pass may read some
//      speed as it settles, which doesn't count; a locomotive coupled to it does), and leaves a car length clear
//      before the next car standing toward the track's open end. A cut that can't be billed is removed again.
// Between passes, every CLEAR_EVERY s, clearDelivered gives each refill car whose waybill the game has completed
// (and paid: the game pays first) the mark "dv.delivered" and then no waybill, so a delivered car shows as done; the
// next pass removes it.
// Found locomotives and cars (Tables.json foundLocos): once a save, the locomotives of foundLocos.include, one to a
// location (DV's engine parking tracks and its garages' stubs), then a boxcar of repair parts on each location left
// (partsCars, partsPerTown) and found Pullman sets (coachSets, coachCars), as foundPlan lays them out from the
// settings the save keeps (foundSettings); placed only on a track no other car stands on, painted, no railroad name
// lettered, at foundLocos.condition, out of fuel, nobody's (so off the equipment list) until a player finds one: walks
// up to it, selects it, couples to it or moves it (lookForFinds). Then it is theirs, lettered with their name. Each
// spot's cars are recorded beside the due time before anything else is done to them, so a reload never places one
// twice. The museum's stalls get a name board for each model of the list (museumSigns).
// The refill's only state is the next due time, kept in the Harbor industry's properties, which are saved with the
// game, so a load or a time jump past 06:00 runs one refill, never several. The refill doesn't run within
// loadWaitSeconds (90 s) of a load, since a load resets every car's stopped clock; the speed boards, the first
// locomotive and the opening balance don't wait for it. In a new Company game (mode Company, no locomotive on the map)
// it also places a first locomotive (an SW1 with a full hopper of coal, tank car of diesel and boxcar of repair parts
// coupled on), once, a few seconds after the load, all marked owned, no waybill; and a Company game at $0 gets
// openingBalance dollars, once, paid as a delivery to the interchange (openingBalance). Each records that it did
// beside the due time.
// A pass runs over many frames: the census reads tracksPerFrame tracks and scanPerFrame cars a frame, the removal
// reads scanPerFrame coupled sets a frame, tags are rewritten and cars removed removePerFrame a frame, and each cut
// placed waits framesPerCut frames; a placement that failed waits one (none with framesPerCut 0), and a cut held
// back for destination room, no price or a failed bill waits none. After every frame it waits (nextFrame) the pass
// looks at the world again, and if the world is gone it stops there with one info line, touching nothing more; the
// due time was written before the pass, so it is not run again.
// Which map: a pack's Main.rl runs on every map and in the editors, and Relay binds no map id, so the map is told by
// its industries (Signs.rl mapVerdict): it must have the tables' state industry and every track's industry and no
// other of their family, which tells packs cut from the same DV map apart. Signs.rl reconcileSigns decides, first
// thing on each load, on the host: in the editor it reads no file and nothing is logged; anywhere else it reads
// Scripts/Tables.json, once. On a map with none of our industries nothing more is read and nothing is logged; on a
// map with only some of them, or with no ops at all, there is one info line. When all of ours are there plus other
// ids of the family (another mod's industries, say) there is a warning naming them. Only on our own map are the
// speed boards posted and Scripts/Config.json read.
// What can't be silent: when a game call throws inside a script's try, the VM itself logs the warning "Script caught
// an error raised by native code: ...", and a warning opens the player's Log window. json.load throws for a file
// that is missing or doesn't parse, and nothing can ask first (Relay's json module has only load). So a pack whose
// Tables.json doesn't load costs one such warning a load on every map, with an info line from Signs.rl: a broken
// pack. On our own map a Config.json or a Signs.json that doesn't load costs one each, with a line naming the file.
// Every other try around a game call is for what a normal run doesn't meet; where a throw would be an everyday
// answer the script asks first (stretchClear before placeTrain, and trackBehind too for the first locomotive and the
// opening balance's car).
//
// Settings: Scripts/Config.json (N, fill share and the day's mix, cut sizes, batch, pace, waits, opening balance,
// found locomotives), read on our own map
// only. A value of the wrong type, not finite or out of range falls back to its default with a warning; a file that
// is missing or doesn't parse gives every default and one warning, and top-level keys no setting has (misspellings,
// say) are named in one info line.
// Data: Scripts/Tables.json, written by tools/tables/build.py and cut to the pack by tools/dvpack/gen.py (the map
// marker, tracks, hauls, distances, car lengths).
//
// Game calls this relies on (Railroader 0.6.3):
//   world: isHost, frameTime, gameTime, isWaiting, getMapObject (null for an unknown id), getPropertyObject (throws
//     for an unregistered id), removeCars (host; takes each car's deletion dependencies too), carAtLocation, getCars,
//     getBalance, say (a console line to every player), track.getSegment(id) (null for an unknown id) and its .length,
//     getPlayerPosition (the host's character, game coordinates), getSelectedCar, getInspectorCar (null for none)
//   world.placeTrain: outside Sandbox only the host may place, for itself. It throws "Identifier ... not found" for a
//     car id the game doesn't know, and adds a steam locomotive's tender unless the next id is one it takes. It throws
//     "Can't place a cut ..." when its walk back over the cut's estimated length finds a car in the way, no track,
//     track not available, the end of the track ("Not enough track.") or a switch lined against the walk ("Switch
//     lined against."). Spawning asks about the cars first (stretchClear) and lays a cut only inside a track's span,
//     which starts clear of the track's ends and has no switch inside (tools/tables/build.py, parts), so it meets
//     neither of the last two; the first locomotive asks about the track behind its spot too (trackBehind). It lays
//     the cars back from the location, sets 1 to 3 handbrakes from the cut's head, and a car without a mark takes
//     the railroad's
//   ops: getNextInterchangeServeTime (today's or tomorrow's serve hour, 6 by default, in gameTime's seconds),
//     getCarsAtIndustry, getAllIndustryIds, getAllInterchangeIds, getIndustryComponent(id) (throws for an unknown id)
//     and its .name and .trackSpans, span.getLocationNormalized(0..1)
//   car: stopped(s) (sim seconds since its speed last fell to 0, false while never set), getCoupledCars (its whole
//     coupled set, itself included), isLocomotive, carType ("LD", "LS", "LT"...), length, locationFront,
//     locationRear, speedMph (host set), properties, waybill (read and write; null clears it), loadInfo,
//     setLoadPercent(load, fraction 0..1), hasLoad(load) (any quantity)
//   car.properties: "owned" (host-only), "ops.waybill" (the waybill as the car keeps it, "created" in game seconds),
//     "handbrake" = true (the key the game's own handbrake control writes; read as a float, applied over 0.001),
//     "_condition" (host-only, 0..1), "style" ({id: paint scheme, styles: {selector: {property: value}}}, as the
//     game's customize window writes it)
//   Waybill(created, origin, destination, pay, completed, tag, graceDays) and its fields; tag is null when empty
//   Location(segment, end, distance), location + metres (never throws: it stops at the track's end, and takes a
//     switch from its points the way it is lined and from a leg whatever the lining; a negative number moves back),
//     .flipped(), .position, .segmentId, .end, .distance
//   "_game": mode (0 Sandbox, 1 Company), balance (whole dollars)
//   an industry's property object: registered under its id, host-only writes, saved

from railroader import world, Waybill, Location
import math
import log
import json
// The map check and the speed boards (Signs.rl, shipped beside this file).
import "./Signs" as dvSigns

let PREFIX = "[dv-refill]"
let CONFIG_FILE = "Scripts/Config.json"
// Keys on the state industry's properties.
let KEY_DUE = "dv.refill.due"
let KEY_LOCO = "dv.firstLoco"
let DAY_SECONDS = 86400.0
// On a refill car once clearDelivered has cleared its completed waybill: the game day it did. The 06:00 pass removes
// the cars that have it and still have no waybill.
let KEY_DELIVERED = "dv.delivered"
// Found locomotives: on the state industry, KEY_FOUND_SPOT + a spot's id holds the ids of the cars placed there (once
// a save); on each of those cars KEY_FOUND holds the spot's id, and KEY_FOUND_DAY the game day a player found it.
let KEY_FOUND_SPOT = "dv.foundLoco."
let KEY_FOUND = "dv.foundLoco"
let KEY_FOUND_DAY = "dv.found"
// The found coaches are spots too (tab foundLocos.coaches, ids "coaches-..."), with the same keys. The Harbor's set is
// the player's from the start: KEY_HB_COACHES holds its cars' ids, placed with the first locomotive.
let KEY_HB_COACHES = "dv.harborCoaches"
// Each loco service's repair parts store, set to partsStart once a save: KEY_PARTS + the station's industry id, on
// the state industry, says it was (the game's start is a quarter of the store; Tables.json partsFull has each
// store's room, its maxStorage). The key's name is from when the stores started full; old saves have it.
let KEY_PARTS = "dv.partsFull."
let PARTS_LOAD = "rr/repair-parts"
// A save's own found settings (foundSettings), and the index of the museum's name boards (museumSigns).
let KEY_FOUND_CFG = "dv.foundCfg."
let KEY_MUSEUM_SIGNS = "dv.museumSigns.keys"

// Defaults for every Config.json key, so an old or partial file still works.
let DEFAULTS = {
    "enabled": true,
    // A ceiling on live refill cars (tagged, or delivered and not yet removed), for frame time: spawning never takes
    // them past it. It sets no target. DV's map fills to about 1,000 with the defaults (destination room ends it),
    // 1,060 at most on mornings nobody delivers; 1,300 leaves room for the cars players keep.
    "capN": 1300,
    // The share of each origin pool's track metres the refill fills, in cars of its hauls' mean coupled length,
    // times the yard's fill for the day: each morning busyYardShare of the yards (picked from the game day, so a
    // reload picks the same) take busyYardFill, the rest quietYardFill. On DV's map the day's targets add up to
    // 1,440 to 1,820; poolRoomShare of each destination pool's metres lets about 960 to 1,050 spawn on a fresh map.
    "fillShare": 0.25,
    "busyYardShare": 0.5,
    "busyYardFill": 3.5,
    "quietYardFill": 1.5,
    "poolRoomShare": 0.7,
    "carMeters": 14.0,
    "cutMin": 2,
    "cutMax": 10,
    "batchCars": 0,
    // The pace of a pass, each 0 for "all in one frame": frames waited after a cut placed (one after a placement
    // that failed), cars removed or re-tagged a frame, cars (and the removal's coupled sets) and tracks read a frame.
    "framesPerCut": 1,
    "removePerFrame": 50,
    "scanPerFrame": 100,
    "tracksPerFrame": 40,
    "loadWaitSeconds": 90,
    "pollSeconds": 2.0,
    "stoppedSeconds": 30,
    "ageOutDays": 7,
    // What marks a waybill as the refill's. Not to be changed once a save has refill cars: cars tagged under the old
    // prefix are no longer ours, so they are never removed and don't count toward capN.
    "tagPrefix": "dv:",
    "firstFillOnNewGame": true,
    // The rate fitted to the base game's pay over DV's hauls (Tables.json "pay" says how).
    "pay": {"loadedBase": 0, "loadedPerMile": 9, "emptyBase": 0, "emptyPerMile": 8, "zero": false},
    "handbrakeEveryLoaded": 3,
    "survivorBrakeEvery": 3,
    "loadedBrakeWeight": 3,
    "placeFailsPerPool": 6,
    // A new Company game's starter consist, once: an SW1, full of diesel, and a hopper of coal, a tank car of diesel
    // and a boxcar of repair parts, all the player's, no waybill (STARTER_LOADS fills each car by its type). coaches:
    // the Harbor's Pullman cars too (harborCoaches), foundLocos.coachCars of them.
    "firstLoco": {"enabled": true, "cars": ["rr/ld-sw1", "rr/ht-hopper01", "rr/tm-tankcar01", "rr/xm-boxcar02"],
                  "coaches": true},
    // Locomotives and cars parked around the map once a save (Tables.json foundLocos), nobody's until a player finds
    // one: within findMetres of it (0: not by walking up), selecting it, coupling to it or moving it. condition 0..1
    // (0 is 0%), emptyFuel empties its fuel, coal and water. include: the locomotives (car ids; a repeat is placed
    // when a location is left for it), one a location; partsCars boxcars of repair parts on the locations left, at
    // most partsPerTown a town; coachSets of the four found Pullman sets, coachCars cars each; fuel: the museum's coal hoppers and diesel tank cars. Kept with the save
    // the first time found cars are placed (foundSettings). The default list: each diesel once, each steam letter
    // class's least powerful, and the K-28T tank (tools/tables/build.py FOUND_INCLUDE, which says the same).
    "foundLocos": {"enabled": true, "condition": 0.0, "emptyFuel": true, "findMetres": 30.0,
                   "include": ["rr/ld-f7a", "rr/ld-f7b", "rr/ld-gp9", "rr/ld-sd7", "rr/ld-sw1", "rr/ls-440-a23",
                               "rr/ls-284-b65", "rr/ls-280-c25", "rr/ls-2100-d46", "rr/ls-2102-f71", "rr/ls-262-g16",
                               "rr/ls-282-k35", "rr/ls-2442-l27", "rr/ls-462-p18", "rr/ls-060-s23", "rr/ls-460-t17",
                               "rr/ls-282-k28t"],
                   "partsCars": 3, "partsPerTown": 2, "coachSets": 4, "coachCars": 3, "fuel": true},
    // Dollars a new Company game opens with, paid once a save as a delivery to the interchange; 0 for none.
    "openingBalance": 10000,
    // Pounds of repair parts each loco service's store starts with (its room is 100,000 lb, the 50 T the game shows).
    "partsStart": 15000,
    "logEachCut": false,
    // Not in Config.json; add a "test" block there to set them. refillNow: one refill as soon as the load wait is
    // over, whatever the hour; noRefill: no refill at all. One more key is read when the block has it: verboseStats,
    // true for each pool's count on the pass's stats line.
    "test": {"refillNow": false, "noRefill": false}
}

// cfg and tab are set on our own map only: on any other map, and in the editor, nothing of the pack is kept.
var cfg = null
var tab = null
var setup = null
var watcher = null
var probeId = null
var passCount = 0
var ownPlaced = {}
// "<car>|<load>" pairs the game refused to load since the world loaded (billCut): their later cuts go out empty.
var noSlot = {}
// What nextFrame throws when it finds the world gone; pollOnce takes it as "stop here, say nothing more".
let WORLD_GONE = "dv-refill: the world is gone"
var clearedSincePass = 0   // waybills clearDelivered cleared since the last pass, for its stats
var foundCache = []        // the found locomotives nobody has found yet (Car objects), for lookForFinds
var foundOff = {}          // the game calls lookForFinds asks that threw once this load: not asked again
var foundPlacedAt = {}     // found locomotive id -> the frame time it was placed this load
var foundPlanCache = null  // what this save places (foundPlan), worked out once a load
var sliceStart = 0.0   // when the pass in hand last got the frame
var worstSlice = 0.0   // its longest stretch of work within one frame, in seconds

func onWorldLoad(ctx) {
    if !world.isHost {
        return null
    }
    // Signs.rl tells the editor and the map before any file of ours is read, reads Tables.json once, and on our own
    // map posts the speed boards and hands the tables on.
    var seen = null
    try {
        seen = dvSigns.reconcileSigns()
    } catch error {
        log.error("\(PREFIX) idle: the map check failed: \(error)")
        return null
    }
    var verdict = seen["verdict"]
    if seen["editor"] || verdict == null {
        // The editor: nothing read, nothing said. Or Tables.json didn't load: Signs.rl said so.
        return null
    }
    if !verdict["ours"] {
        if verdict["malformed"] {
            // The pack's own fault, on every map: one warning a load.
            log.warning("\(PREFIX) idle: \(verdict["why"]); rebuild the pack")
        } else if verdict["noOps"] {
            log.info("\(PREFIX) idle: \(verdict["why"])")
        } else if verdict["found"] == verdict["wanted"] && verdict["extra"] > 0 {
            // All our industries and more of the family: likely another mod's additions, so say which.
            log.warning("\(PREFIX) idle: \(verdict["why"]), e.g. \(verdict["extraIds"].join(", "))")
        } else if verdict["found"] > 0 {
            // Another pack's cut of the same DV map, or an older cut of this one: an info line only, since a
            // warning opens the player's Log window.
            log.info("\(PREFIX) idle: \(verdict["why"])")
        }
        // Another map altogether: say nothing.
        return null
    }
    // Our own map: only here is Config.json read and what is wrong with it said.
    var files = readFiles()
    for w in files["warnings"] {
        log.warning("\(PREFIX) \(w)")
    }
    for line in files["infos"] {
        log.info("\(PREFIX) \(line)")
    }
    if !files["cfg"]["enabled"] {
        log.info("\(PREFIX) off: \"enabled\" is false in Config.json. No refill, first locomotive or starting money. Speed signs stay.")
        return null
    }
    cfg = files["cfg"]
    tab = seen["tab"]
    noSlot = {}
    foundCache = []
    foundOff = {}
    foundPlacedAt = {}
    foundPlanCache = null
    clearedSincePass = 0
    try {
        setup = buildSetup()
    } catch error {
        log.error("\(PREFIX) idle: the tables don't match this map's track: \(error)")
        setup = null
        return null
    }
    probeId = null
    if tab.has("worldProbe") && world.getMapObject(tab["worldProbe"]) != null {
        probeId = tab["worldProbe"]
    }
    var trackCount = setup["trackIds"].count
    var n = cfg["capN"]
    log.info("\(PREFIX) watching \(trackCount) tracks in \(setup["yardIds"].count) yards; today \(setup["busy"].keys().count) busy; fill target \(setup["fillTarget"]) cars, capN \(n), cuts \(cfg["cutMin"])-\(cfg["cutMax"]), batch \(cfg["batchCars"]), \(cfg["framesPerCut"]) frame(s) a cut")
    var note = capNote(setup["fillTarget"], n)
    if note != null {
        log.info("\(PREFIX) \(note)")
    }
    if !cfg["foundLocos"]["enabled"] {
        // no found cars: the museum's name boards go too
        try {
            museumSigns(world.getPropertyObject(tab["stateIndustry"]), false)
        } catch error {
            log.error("\(PREFIX) museum signs: \(error)")
        }
    }
    testHook("loaded", setup)
    watcher = Coroutine(() => {
        run()
    })
}

func onWorldUnload(ctx) {
    if watcher != null && watcher.isRunning {
        watcher.stop()
    }
    watcher = null
    setup = null
    probeId = null
    foundCache = []
    foundOff = {}
    foundPlacedAt = {}
    foundPlanCache = null
    // Nothing of the pack is kept past the world it was read for.
    cfg = null
    tab = null
    noSlot = {}
}

// The load's note when the pools' targets add up to more than capN; else null. The targets only bound the fill:
// it also stops when the hauls' destination tracks have no room left, which on DV's map comes first (960 to 1,050
// cars against targets of 1,438 to 1,819), and the note says so.
func capNote(fillTarget, n) {
    if fillTarget <= n {
        return null
    }
    return "today's fill target \(fillTarget) cars is over capN \(n): the fill stops when destination tracks run out of room, at \(n) cars at most"
}

// ---- files and map ----

// {cfg, warnings, infos}: the settings, read on our own map only (onWorldLoad). Warnings and infos are whole lines
// for the log. A Config.json that is missing or doesn't parse gives the defaults and one warning here, besides the
// VM's own (see the header). The game's JSON reader throws "Value was either too large or too small for an Int32"
// for a whole number past 2147483647, which says little, so the warning adds the
// cause.
func readFiles() {
    var loaded = null
    var warnings = []
    var infos = []
    try {
        loaded = json.load(CONFIG_FILE)
    } catch error {
        var why = "\(error)"
        if why.contains("file not found") {
            // The game's message: "json.load(): file not found: <path>".
            warnings.add("Config.json is missing, using the defaults")
        } else {
            if why.contains("Int32") {
                why = "\(why) (a whole number in the file is too big: the most the game reads is 2147483647)"
            }
            warnings.add("Config.json didn't parse, using the defaults: \(why)")
        }
        loaded = {}
    }
    var checked = []
    var merged = mergeConfig(loaded, checked)
    for w in checked {
        warnings.add("Config.json: \(w)")
    }
    var unknown = unknownKeys(loaded)
    if !unknown.isEmpty {
        infos.add("Config.json: ignoring unknown keys (typo?): \(unknown.join(", "))")
    }
    return {"cfg": merged, "warnings": warnings, "infos": infos}
}

// The file's top-level keys that no setting has ("about" is the file's own note), in the file's order.
func unknownKeys(loaded) {
    var out = []
    if !(loaded is Dictionary) {
        return out
    }
    for k in loaded.keys() {
        if k != "about" && !DEFAULTS.has(k) {
            out.add("\(k)")
        }
    }
    return out
}

// The defaults with the file's values over them, checked; a warning for each value that was thrown out.
func mergeConfig(loaded, warnings) {
    if !(loaded is Dictionary) {
        warnings.add("isn't a JSON object; using the defaults")
        loaded = {}
    }
    var merged = {}
    for k in DEFAULTS.keys() {
        merged[k] = DEFAULTS[k]
    }
    for k in loaded.keys() {
        merged[k] = loaded[k]
    }
    for k in ["pay", "firstLoco", "foundLocos", "test"] {
        var d = {}
        for j in DEFAULTS[k].keys() {
            d[j] = DEFAULTS[k][j]
        }
        if loaded.has(k) && loaded[k] is Dictionary {
            for j in loaded[k].keys() {
                d[j] = loaded[k][j]
            }
        } else if loaded.has(k) {
            warnings.add("\(k) is \(shown(loaded[k])), not an object; using the defaults")
        }
        merged[k] = d
    }
    checkConfig(merged, warnings)
    return merged
}

// How each setting must look, [kind, least, most]; anything else takes its default. "int" is a whole number and
// "num" any number, from least to most; "num>" is a number above least, up to most; "bool" is true or false. The
// limits are wide: they keep out a negative, a NaN, an infinity (the game's JSON reader passes those on) and a
// number no pass could run with, not a choice a player might make. loadWaitSeconds goes far past a day, so it can
// hold the refill off for a whole session.
let CONFIG_RULES = {
    "capN": ["int", 0, 100000], "fillShare": ["num>", 0, 1], "poolRoomShare": ["num>", 0, 1],
    "busyYardShare": ["num", 0, 1], "busyYardFill": ["num", 0, 20], "quietYardFill": ["num", 0, 20],
    "carMeters": ["num", 1, 100], "cutMin": ["int", 1, 100], "cutMax": ["int", 1, 100],
    "batchCars": ["int", 0, 100000], "framesPerCut": ["int", 0, 600], "removePerFrame": ["int", 0, 100000],
    "scanPerFrame": ["int", 0, 100000], "tracksPerFrame": ["int", 0, 100000], "loadWaitSeconds": ["num", 0, 100000000],
    "pollSeconds": ["num", 0.1, 3600], "stoppedSeconds": ["num", 0, 86400], "ageOutDays": ["num>", 0, 36500],
    "handbrakeEveryLoaded": ["int", 0, 1000], "survivorBrakeEvery": ["int", 1, 1000],
    "loadedBrakeWeight": ["num", 1, 1000], "placeFailsPerPool": ["int", 1, 1000], "enabled": ["bool"],
    "firstFillOnNewGame": ["bool"], "logEachCut": ["bool"], "openingBalance": ["int", 0, 1000000000],
    "partsStart": ["int", 0, 100000]
}
let PAY_RULES = {"loadedBase": ["num", 0, 1000000], "loadedPerMile": ["num", 0, 1000000],
                 "emptyBase": ["num", 0, 1000000], "emptyPerMile": ["num", 0, 1000000], "zero": ["bool"]}
let FOUND_RULES = {"enabled": ["bool"], "condition": ["num", 0, 1], "emptyFuel": ["bool"], "findMetres": ["num", 0, 1000],
                   "include": ["ids"], "partsCars": ["int", 0, 100], "partsPerTown": ["int", 0, 100],
                   "coachSets": ["int", 0, 4], "coachCars": ["int", 1, 20], "fuel": ["bool"]}
let FIRST_RULES = {"coaches": ["bool"]}

// The value made to fit the rule (a whole Float becomes an Integer), or null when it can't be. A NaN fails every
// comparison and an infinity is past every limit, so neither fits.
func fitRule(v, rule) {
    var kind = rule[0]
    if kind == "bool" {
        if v is Bool {
            return v
        }
        return null
    }
    if kind == "ids" {
        if !(v is Array) || !v.filter((x) => !(x is String)).isEmpty {
            return null
        }
        return v
    }
    if !(v is Integer) && !(v is Float) {
        return null
    }
    if !(v >= rule[1] && v <= rule[2]) {
        return null
    }
    if kind == "num>" && !(v > rule[1]) {
        return null
    }
    if kind == "int" && v is Float {
        if math.floor(v) != v {
            return null
        }
        v = math.floor(v) as Integer
    }
    return v
}

func checkRules(d, defaults, rules, where, warnings) {
    for k in rules.keys() {
        var v = fitRule(d[k], rules[k])
        if v == null {
            warnings.add("\(where)\(k) is \(shown(d[k])), not \(ruleText(rules[k])); using \(defaults[k])")
            v = defaults[k]
        }
        d[k] = v
    }
}

func shown(v) {
    if v is String {
        return "\"\(v)\""
    }
    return "\(v)"
}

func ruleText(rule) {
    var kind = rule[0]
    if kind == "bool" {
        return "true or false"
    }
    if kind == "ids" {
        return "a list of car ids in quotes"
    }
    if kind == "int" {
        return "a whole number from \(rule[1]) to \(rule[2])"
    }
    if kind == "num>" {
        return "a number above \(rule[1]), up to \(rule[2])"
    }
    return "a number from \(rule[1]) to \(rule[2])"
}

// Puts every setting in shape, with one warning for each that took its default.
func checkConfig(m, warnings) {
    checkRules(m, DEFAULTS, CONFIG_RULES, "", warnings)
    checkRules(m["pay"], DEFAULTS["pay"], PAY_RULES, "pay.", warnings)
    checkRules(m["foundLocos"], DEFAULTS["foundLocos"], FOUND_RULES, "foundLocos.", warnings)
    checkRules(m["firstLoco"], DEFAULTS["firstLoco"], FIRST_RULES, "firstLoco.", warnings)
    if m["cutMax"] < m["cutMin"] {
        warnings.add("cutMax \(m["cutMax"]) is below cutMin \(m["cutMin"]); using \(m["cutMin"]) for both")
        m["cutMax"] = m["cutMin"]
    }
    // An empty prefix would take every tagged waybill, other mods' too, for ours. (Changing it on a save that has
    // refill cars orphans them; see DEFAULTS.)
    if !(m["tagPrefix"] is String) || m["tagPrefix"].count == 0 {
        warnings.add("tagPrefix is \(shown(m["tagPrefix"])), not a non-empty text; using \(shown(DEFAULTS["tagPrefix"]))")
        m["tagPrefix"] = DEFAULTS["tagPrefix"]
    }
    var fl = m["firstLoco"]
    if !(fl["enabled"] is Bool) {
        warnings.add("firstLoco.enabled is \(shown(fl["enabled"])), not true or false; using \(DEFAULTS["firstLoco"]["enabled"])")
        fl["enabled"] = DEFAULTS["firstLoco"]["enabled"]
    }
    if !(fl["cars"] is Array) || fl["cars"].isEmpty || !fl["cars"].filter((x) => !(x is String)).isEmpty {
        warnings.add("firstLoco.cars is \(fl["cars"]), not a list of car ids; using \(DEFAULTS["firstLoco"]["cars"])")
        fl["cars"] = DEFAULTS["firstLoco"]["cars"]
    }
}

// The game's own reading of a property as a bool: Int non-zero, Float over
// 0.001, non-empty String, true. Relay's truthiness differs (any number is true), so it is spelled out. The game
// throws for a list or map; here those count as true, which keeps the car.
func kvBool(v) {
    if v == null {
        return false
    }
    if v is Bool {
        return v
    }
    if v is Integer {
        return v != 0
    }
    if v is Float {
        return math.abs(v) > 0.001
    }
    if v is String {
        return v.count > 0
    }
    return true
}

// Pools, jobs and each track's inward location from its stub end, once per load.
func buildSetup() {
    var s = {
        "trackIds": [],
        "yardIds": [],
        "pools": {},        // yard -> role -> [track ids]
        "poolMeters": {},   // "yard/role" -> metres of span
        "loadedFrom": {},   // yard -> [jobs]
        "emptyFrom": {},
        "parts": {},        // track id -> its stretch, stub end first: [{segment, farEnd, from, to, u0, segLen, inward}]
        "poolMaxLen": {}    // "yard/role" -> the longest track's usable metres, which bounds a cut there
    }
    for y in tab["yards"].keys() {
        s["yardIds"].add(y)
        s["pools"][y] = {"inbound": [], "outbound": [], "storage": [], "loading": []}
        s["loadedFrom"][y] = []
        s["emptyFrom"][y] = []
    }
    for cid in tab["tracks"].keys() {
        var t = tab["tracks"][cid]
        s["trackIds"].add(cid)
        s["pools"][t["yard"]][t["role"]].add(cid)
        var key = "\(t["yard"])/\(t["role"])"
        s["poolMeters"][key] = (s["poolMeters"][key] ?? 0.0) + t["length"]
        s["parts"][cid] = partsOf(t)
        s["poolMaxLen"][key] = math.max(s["poolMaxLen"][key] ?? 0.0, t["length"])
    }
    // How many origin yards bill to each destination pool: pickJob shares a destination's room among them.
    s["contenders"] = {}
    var seenPair = {}
    for kind in ["loaded", "empty"] {
        var role = kind == "loaded" ? "inbound" : "storage"
        for job in tab[kind] {
            var pair = "\(kind)|\(job["from"])|\(job["to"])"
            if !seenPair.has(pair) {
                seenPair[pair] = true
                var key = "\(job["to"])/\(role)"
                s["contenders"][key] = (s["contenders"][key] ?? 0) + 1
            }
        }
    }
    var jn = 0
    for job in tab["loaded"] {
        job["id"] = "loaded-\(jn)"
        jn += 1
        s["loadedFrom"][job["from"]].add(job)
    }
    for job in tab["empty"] {
        job["id"] = "empty-\(jn)"
        jn += 1
        s["emptyFrom"][job["from"]].add(job)
    }
    poolTargets(s, dayOf(world.gameTime))
    return s
}

// Each origin pool's target in cars for the game day, from the map and the day alone: the yard's fill share for
// the day (fillShare x busyYardFill on a busy day, x quietYardFill on a quiet one; busyYards) of the pool's track
// metres over the mean coupled length of the cars its hauls draw (each haul's cars evenly, then its hauls evenly;
// carMeters for a car the tables give no length). Sets s.poolTarget ("yard/role" -> cars), s.fillTarget, their sum,
// s.busy (yard -> true) and s.targetDay. N plays no part. tools/tables/build.py pool_targets does the same.
func poolTargets(s, day) {
    s["poolTarget"] = {}
    s["busy"] = busyYards(s["yardIds"], day)
    s["targetDay"] = day
    var total = 0
    for y in s["yardIds"] {
        var share = cfg["fillShare"] * cfg["quietYardFill"]
        if s["busy"].has(y) {
            share = cfg["fillShare"] * cfg["busyYardFill"]
        }
        for kind in ["loaded", "empty"] {
            var jobs = kind == "loaded" ? s["loadedFrom"][y] : s["emptyFrom"][y]
            var role = kind == "loaded" ? "outbound" : "storage"
            var lenSum = 0.0
            var counted = 0
            for job in jobs {
                if job["cars"].isEmpty {
                    continue
                }
                var m = 0.0
                for d in job["cars"] {
                    m += tab["carLengths"][d] ?? cfg["carMeters"]
                }
                lenSum += m / job["cars"].count
                counted += 1
            }
            if counted == 0 {
                continue
            }
            var key = "\(y)/\(role)"
            var target = math.round(share * (s["poolMeters"][key] ?? 0.0) / (lenSum / counted)) as Integer
            s["poolTarget"][key] = target
            total += target
        }
    }
    s["fillTarget"] = total
}

// A number for the yard at place i of the tables' yards on the game day, the same on every load: three rounds of
// x * x + 12345 modulo a prime under the square root of 2^31, so no product passes Relay's 32-bit whole numbers
// (they throw on overflow). tools/tables/build.py day_hash is the same.
let DAY_P = 46337
func dayHash(day, i) {
    var x = ((day % DAY_P) * 7919 + (i + 1) * 997 + 101) % DAY_P
    for r in 0..<3 {
        x = (x * x + 12345) % DAY_P
    }
    return x
}

// The yards busy on the game day (yard -> true): the round(n x busyYardShare) with the lowest dayHash, ties by place.
func busyYards(yardIds, day) {
    var k = math.floor(yardIds.count * cfg["busyYardShare"] + 0.5) as Integer
    var places = []
    for i in 0..<yardIds.count {
        places.add(i)
    }
    var order = places.sortedBy((i) => dayHash(day, i) * 1000 + i)
    var out = {}
    var n = math.min(k, order.count) as Integer
    for j in 0..<n {
        out[yardIds[order[j]]] = true
    }
    return out
}

// A track is a run of segments from its stub end inward (Tables.json "parts": segment, farEnd = the segment's end
// nearer the stub, usable from..to metres from that end). The run has no switch inside it: plain nodes join its
// segments, so cars may stand across them, and the tables keep each end clear of the next switch (at the fouling
// point on a leg, 3 m from points or a buffer). Position along the track, u, runs from 0 at the stub end to
// "length". A table without "parts" is one segment: farEnd, from inset, "length" long.
func partsOf(t) {
    var raw = t["parts"]
    if raw == null {
        raw = [{"segment": t["segment"], "farEnd": t["farEnd"], "from": t["inset"], "to": t["inset"] + t["length"]}]
    }
    var out = []
    var u0 = 0.0
    for r in raw {
        var segLen = world.track.getSegment(r["segment"]).length
        out.add({"segment": r["segment"], "farEnd": r["farEnd"], "from": r["from"], "to": r["to"], "u0": u0,
                 "segLen": segLen, "inward": inwardAt(r["segment"], r["farEnd"], r["from"])})
        u0 += r["to"] - r["from"]
    }
    return out
}

// The location `d` m from the segment's `farEnd`, facing away from that end, so that location + x moves inward.
func inwardAt(segment, farEnd, d) {
    var here = Location(segment, farEnd, d)
    var other = "a"
    if farEnd == "a" {
        other = "b"
    }
    var there = Location(segment, other, 0.0)
    var stepped = here + 1.0
    if stepped.position.distance(there.position) < here.position.distance(there.position) {
        return here
    }
    return here.flipped()
}

// The location at u metres along the track, facing inward (the way placeTrain lays a cut back from).
func locationAt(cid, u) {
    return locationOn(setup["parts"][cid], u)
}

// The same on a run of parts (partsOf).
func locationOn(parts, u) {
    var pick = parts[parts.count - 1]
    for p in parts {
        if u <= p["u0"] + (p["to"] - p["from"]) {
            pick = p
            break
        }
    }
    return pick["inward"] + (u - pick["u0"])
}

// A car end's u on the track, or null when the end is on none of its segments.
func uOf(loc, cid) {
    if loc == null {
        return null
    }
    for p in setup["parts"][cid] {
        if loc.segmentId == p["segment"] {
            var d = loc.distance
            if loc.end != p["farEnd"] {
                d = p["segLen"] - loc.distance
            }
            return p["u0"] + d - p["from"]
        }
    }
    return null
}

// ---- the loop ----

func run() {
    var loadFrame = world.frameTime
    // The map check found the state industry on this map, so its property object is there; the catch is for the
    // unexpected.
    var props = null
    try {
        props = world.getPropertyObject(tab["stateIndustry"])
    } catch error {
        log.error("\(PREFIX) idle: no property object for \(tab["stateIndustry"]): \(error)")
        return null
    }
    var due = props[KEY_DUE]
    var now = world.gameTime
    if due != null && !(due is Integer) && !(due is Float) {
        // Not a time: nothing this script writes. Reset to the next service hour, so no refill runs at once.
        due = world.ops.getNextInterchangeServeTime()
        props[KEY_DUE] = due
        log.warning("\(PREFIX) the saved \(KEY_DUE) was not a number; reset, the next refill is due \(clock(due))")
    } else if due == null {
        if cfg["firstFillOnNewGame"] {
            due = now
        } else {
            due = world.ops.getNextInterchangeServeTime()
        }
        props[KEY_DUE] = due
        log.info("\(PREFIX) no refill on record in this save; the first is due \(clock(due))")
    } else {
        log.info("\(PREFIX) next refill due \(clock(due)); now \(clock(now))")
    }
    var st = {"loadFrame": loadFrame, "props": props, "due": due, "locoTries": 0, "locoDone": false,
              "moneyDone": false, "moneySince": null, "moneyLook": null,
              "refillNowDone": false, "stop": false}
    while !st["stop"] {
        var until = realtimeSinceStartup() + cfg["pollSeconds"]
        while realtimeSinceStartup() < until {
            yield null
        }
        // Whatever throws in one poll (a call during an unload, a bad location) is logged and the loop goes on.
        try {
            pollOnce(st)
        } catch error {
            log.error("\(PREFIX) poll failed, going on: \(error)")
        }
    }
}

let LOCO_TRIES = 3

// Whether the world's probe object is still there (true when the tables name none). getMapObject answers null for an
// id it doesn't have, and with no map loaded: it never throws, so this is asked on every poll. On a quit the map's
// scenes go several frames before the scripts are unloaded, and the coroutine still runs in those frames.
func probeHere() {
    return probeId == null || world.getMapObject(probeId) != null
}

// The same, and the state industry still among the map's industries: asked after every frame a pass waits. The ops
// call throws once the ops controller is gone (one VM warning, on an unload that takes it before the probe), which
// is taken as gone; without it the pass's next ops call would throw the same and log an error besides.
func worldHere() {
    if !probeHere() {
        return false
    }
    var ids = null
    try {
        ids = world.ops.getAllIndustryIds()
    } catch error {
        return false
    }
    return ids.contains(tab["stateIndustry"])
}

// One frame's wait inside a pass. Then the world is looked at again, and if it is gone the pass ends here: the throw
// passes every catch-free level up to pollOnce, which stops the loop. Also keeps the pass's longest stretch of work
// in one frame, for its stats (worstMs).
func nextFrame() {
    worstSlice = math.max(worstSlice, realtimeSinceStartup() - sliceStart)
    yield null
    sliceStart = realtimeSinceStartup()
    if !worldHere() {
        throw WORLD_GONE
    }
}

func pollOnce(st) {
    if !probeHere() {
        log.info("\(PREFIX) stopped as the world unloads")
        st["stop"] = true
        return null
    }
    if world.isWaiting {
        return null
    }
    var props = st["props"]
    var sinceLoad = world.frameTime - st["loadFrame"]
    if !st["locoDone"] && sinceLoad >= 5.0 {
        st["locoTries"] = st["locoTries"] + 1
        var last = st["locoTries"] >= LOCO_TRIES
        var done = false
        try {
            done = firstLocomotive(props, last)
        } catch error {
            // Not placeTrain, which has its own try: something outside it (an engine spot whose segment isn't on this
            // map, say), which a later try wouldn't mend.
            log.error("\(PREFIX) first locomotive: \(error); not trying again until the next load")
            done = true
        }
        if done || last {
            st["locoDone"] = true
        }
    }
    if !(st["partsDone"] ?? false) && sinceLoad >= 5.0 {
        st["partsDone"] = true
        try {
            fillParts(props)
        } catch error {
            log.error("\(PREFIX) repair parts: \(error); not trying again until the next load")
        }
    }
    if !st["moneyDone"] && sinceLoad >= 5.0 {
        var moneyDone = true
        try {
            moneyDone = openingBalance(st, props)
        } catch error {
            log.error("\(PREFIX) Starting money: \(error); not trying again until the next load")
        }
        if moneyDone {
            st["moneyDone"] = true
        }
    }
    // The found locomotives: placed one a poll once the first locomotive is settled, then watched for a player.
    if cfg["foundLocos"]["enabled"] && !(st["foundDone"] ?? false) && (st["locoDone"] ?? false) && sinceLoad >= 8.0 {
        var foundDone = true
        try {
            foundDone = foundStep(st, props)
        } catch error {
            log.error("\(PREFIX) found locomotives: \(error); not placing more until the next load")
        }
        if foundDone {
            st["foundDone"] = true
        }
    }
    if !foundCache.isEmpty {
        try {
            lookForFinds(props)
        } catch error {
            log.error("\(PREFIX) found locomotives: looking for players failed: \(error)")
        }
    }
    testHook("poll", {"sinceLoad": sinceLoad})
    if sinceLoad < cfg["loadWaitSeconds"] {
        clearIfDue(st)
        return null
    }
    var reason = null
    if kvBool(cfg["test"]["refillNow"]) && !st["refillNowDone"] {
        st["refillNowDone"] = true
        reason = "now"
    } else if world.gameTime >= st["due"] {
        reason = "due"
    }
    if reason == null || kvBool(cfg["test"]["noRefill"]) {
        clearIfDue(st)
        return null
    }
    var dueWas = st["due"]
    // The next due time is written before the pass, so a pass interrupted by a save or an unload never repeats.
    if reason == "due" {
        st["due"] = world.ops.getNextInterchangeServeTime()
        props[KEY_DUE] = st["due"]
    }
    passCount += 1
    var failed = null
    try {
        refill(reason, dueWas, sinceLoad)
    } catch error {
        failed = error
    }
    if failed == WORLD_GONE {
        // nextFrame found the world gone mid-pass. Nothing more is touched or said; the pass doesn't run again, as
        // its next due time is already written.
        log.info("\(PREFIX) stopped as the world unloads; refill \(passCount) was cut short")
        st["stop"] = true
        return null
    }
    if failed != null {
        log.error("\(PREFIX) refill \(passCount) failed: \(failed)")
    }
    log.info("\(PREFIX) next refill due \(clock(st["due"]))")
}

// Delivered refill cars lose their completed waybill within CLEAR_EVERY s (clearDelivered), in a poll that runs no
// pass: a pass's census takes completed waybills itself, and its frames stay paced as they were.
func clearIfDue(st) {
    if world.frameTime < (st["clearAt"] ?? 0.0) {
        return null
    }
    st["clearAt"] = world.frameTime + CLEAR_EVERY
    var failed = null
    try {
        clearDelivered()
    } catch error {
        failed = error
    }
    if failed == WORLD_GONE {
        log.info("\(PREFIX) stopped as the world unloads")
        st["stop"] = true
    } else if failed != null {
        log.error("\(PREFIX) clearing delivered waybills failed, going on: \(failed)")
    }
}

// The zero-based game day of a time in world.gameTime's seconds: the day tags carry, and the "day" of a pass's stats.
func dayOf(t) {
    return math.floor(t / DAY_SECONDS) as Integer
}

// A time for the log as the game's clock shows it: "Day 1" is the first day (day index + 1).
func clock(t) {
    var day = dayOf(t)
    var s = t - day * DAY_SECONDS
    var h = math.floor(s / 3600.0) as Integer
    var m = math.floor((s - h * 3600.0) / 60.0) as Integer
    var hh = "\(h)".padStart(2, "0")
    var mm = "\(m)".padStart(2, "0")
    return "Day \(day + 1) \(hh):\(mm)"
}

// ---- one refill ----

func refill(reason, dueWas, sinceLoad) {
    var stats = {"pass": passCount, "reason": reason, "day": dayOf(world.gameTime)}
    // Today's targets: which yards are busy follows from the game day alone, so every load of the day agrees.
    poolTargets(setup, stats["day"])
    stats["busyYards"] = setup["busy"].keys().count
    stats["waybillsCleared"] = clearedSincePass
    clearedSincePass = 0
    testHook("beforePass", stats)
    var t0 = realtimeSinceStartup()
    sliceStart = t0
    worstSlice = 0.0
    var census = takeCensus(stats)
    testHook("afterCensus", census)
    remarkSpots(census, stats)
    var t1 = realtimeSinceStartup()
    stats["scanMs"] = math.round((t1 - t0) * 1000.0) as Integer
    removeListed(census, stats)
    var t2 = realtimeSinceStartup()
    stats["removeMs"] = math.round((t2 - t1) * 1000.0) as Integer
    spawnCuts(census, stats)
    ownPlaced = {}
    var t3 = realtimeSinceStartup()
    stats["spawnMs"] = math.round((t3 - t2) * 1000.0) as Integer
    stats["totalMs"] = math.round((t3 - t0) * 1000.0) as Integer
    // The Ms above are wall time, frames waited included; worstMs is the most work the pass did within one frame.
    stats["worstMs"] = math.round(math.max(worstSlice, t3 - sliceStart) * 1000.0) as Integer
    stats["sinceLoad"] = math.round(sinceLoad) as Integer
    stats["due"] = clock(dueWas)
    stats["at"] = clock(world.gameTime)
    // The counts a bug report needs, as key=value on one line for tools to parse. The pools' own counts, most of
    // the line's length on the whole map, are printed with test.verboseStats only (see DEFAULTS).
    var verbose = kvBool(cfg["test"]["verboseStats"])
    var parts = []
    for k in stats.keys() {
        if k == "pools" && !verbose {
            continue
        }
        var v = "\(stats[k])"
        parts.add("\(k)=\(v.replace(" ", "_"))")
    }
    log.info("\(PREFIX) stats \(parts.join(" "))")
    log.info("\(PREFIX) refill \(passCount) (\(reason)) \(clock(world.gameTime)), due \(clock(dueWas)): removed \(stats["removed"]) (\(stats["removedCompleted"]) delivered, \(stats["removedAged"]) aged out), handbrakes \(stats["handbrakes"]), spawned \(stats["spawned"]) in \(stats["cuts"]) cuts; live \(stats["live"]) of capN \(cfg["capN"])")
    testHook("afterPass", stats)
    return stats
}

// A car's coupled length, as the tables count one in a cut (body length + 1.0 m of coupler gap); car.length is the
// body.
let GAP_M = 1.0
// A car off its origin counts as standing in the same place while its front stays within this many metres, in x and
// in z, of the spot its tag records (whole metres, so rounding takes up to 0.5 m of it).
let SPOT_METRES = 3.0

func carMetres(c) {
    return c.length + GAP_M
}

// A tag's parts: "dv:<day>" as spawned or when last found on its origin, "dv:<day>@<x>,<z>" once a pass has found
// the car off its origin, at that spot, on that day. {day, x, z}: each null when absent or not a number (an older
// tag, or someone else's text).
func parseTag(tag, prefix) {
    var out = {"day": null, "x": null, "z": null}
    var rest = tag.substring(prefix.count)
    var at = rest.indexOf("@")
    var dayText = rest
    if at >= 0 {
        dayText = rest.substring(0, at)
        var xz = rest.substring(at + 1).split(",")
        if xz.count == 2 {
            var x = xz[0] as Integer
            var z = xz[1] as Integer
            if x != null && z != null {
                out["x"] = x
                out["z"] = z
            }
        }
    }
    out["day"] = dayText as Integer
    return out
}

func spotTag(prefix, day, spot) {
    return "\(prefix)\(day)@\(spot[0]),\(spot[1])"
}

// Where the car's front stands, [x, z] in whole metres (game coordinates, its location's position), or null when
// it is off the rails.
func carSpot(c) {
    var loc = c.locationFront
    if loc == null {
        return null
    }
    var p = loc.position
    return [math.round(p.x) as Integer, math.round(p.z) as Integer]
}

// The decision pass: every car once, every track once, before anything is removed (a removal resets its
// neighbours' stopped clocks). Returns what the removal and the spawning need. It reads tracksPerFrame tracks and
// scanPerFrame cars a frame, so the game goes on meanwhile: a car's track, or its waybill, may be a few frames old
// by the end. Nothing is decided for good here: each car is looked at again in the frame it is re-tagged or removed
// (remarkSpots, removeListed), and placement reads each track afresh (lookAt).
func takeCensus(stats) {
    var prefix = cfg["tagPrefix"]
    var today = dayOf(world.gameTime)
    var stoppedFor = cfg["stoppedSeconds"]
    var ageDays = cfg["ageOutDays"]
    var perFrame = cfg["tracksPerFrame"]
    // Each track's cars, the metres they take, and which track each car stands on.
    var carTrack = {}
    var standing = {}
    var n = 0
    for cid in setup["trackIds"] {
        var cars = world.ops.getCarsAtIndustry(tab["tracks"][cid]["industry"])
        var m = 0.0
        for c in cars {
            carTrack[c.id] = cid
            m += carMetres(c)
        }
        standing[cid] = m
        n += 1
        if perFrame > 0 && n % perFrame == 0 {
            nextFrame()
        }
    }
    var remove = []
    var removeIds = {}
    var delivered = {}    // removal-listed car -> true when it is one of ours delivered and cleared (no waybill)
    var lenOf = {}        // removal-listed car -> its metres, read while it is still there
    var remark = []       // {car, tag, newTag}: open cars off their origin at a new spot, or back on it with a spot
    var hasLoco = {}
    var billed = {}       // destination track -> metres of open tagged cars billed there and not standing there
    var openOnTrack = {}  // origin-capable track -> open tagged cars standing on it
    var tagged = 0
    var marked = 0
    var open = 0
    var completed = 0
    var aged = 0
    var removable = 0
    var kept = {"owned": 0, "moving": 0, "loco": 0, "engine": 0}
    var scanPerFrame = cfg["scanPerFrame"]
    var i = 0
    for c in world.getCars(null) {
        i += 1
        if scanPerFrame > 0 && i % scanPerFrame == 0 {
            nextFrame()
        }
        var wb = c.waybill
        if wb == null {
            // Delivered and cleared by clearDelivered (marked): ours until it goes. A car whose waybill is back
            // (someone billed it again) isn't, and is left alone.
            if c.properties[KEY_DELIVERED] == null {
                continue
            }
            if isEngine(c) {
                // No refill car is one; the mark would be someone else's doing. Never removed, never counted.
                kept["engine"] = kept["engine"] + 1
                continue
            }
            marked += 1
            var why = keepReason(c, stoppedFor, hasLoco)
            if why != null {
                kept[why] = kept[why] + 1
                continue
            }
            remove.add(c)
            removeIds[c.id] = true
            delivered[c.id] = true
            lenOf[c.id] = carMetres(c)
            removable += 1
            continue
        }
        var tag = wb.tag
        if tag == null || !tag.startsWith(prefix) {
            continue
        }
        tagged += 1
        var here = carTrack[c.id]
        if wb.completed {
            completed += 1
        } else {
            open += 1
            if here != null && here != wb.destination {
                openOnTrack[here] = (openOnTrack[here] ?? 0) + 1
            }
            if here != wb.destination {
                billed[wb.destination] = (billed[wb.destination] ?? 0.0) + carMetres(c)
            }
        }
        var candidate = wb.completed
        var isAged = false
        // A car a player owns is never re-tagged (nor removed: keepReason).
        var mine = kvBool(c.properties["owned"])
        if !wb.completed && here != wb.origin && !mine {
            // Off its origin: aged by the days it has stood at the spot its tag records, never by its spawn day. A
            // car at a new spot (or with no spot yet) gets today's spot in its tag and starts its days again.
            var mark = parseTag(tag, prefix)
            var spot = carSpot(c)
            if spot != null {
                var same = mark["x"] != null && math.abs(spot[0] - mark["x"]) <= SPOT_METRES && math.abs(spot[1] - mark["z"]) <= SPOT_METRES
                if !same {
                    remark.add({"car": c, "tag": tag, "newTag": spotTag(prefix, today, spot), "completed": wb.completed})
                } else if mark["day"] != null && today - mark["day"] > ageDays {
                    candidate = true
                    isAged = true
                }
            }
        } else if !wb.completed && tag.contains("@") && !mine {
            // Back on its origin: the spot is dropped, so a later move starts a fresh count.
            remark.add({"car": c, "tag": tag, "newTag": "\(prefix)\(today)"})
        }
        if !candidate {
            continue
        }
        // A completed waybill clearDelivered hasn't cleared yet (a save from before it, 1.0.0 or 1.1.0, or a car
        // delivered since its last look) goes the same way, once.
        var why = keepReason(c, stoppedFor, hasLoco)
        if why != null {
            kept[why] = kept[why] + 1
            continue
        }
        remove.add(c)
        removeIds[c.id] = true
        lenOf[c.id] = carMetres(c)
        if isAged {
            aged += 1
        } else {
            removable += 1
        }
    }
    stats["cars"] = i
    stats["tagged"] = tagged
    stats["delivered"] = marked
    stats["open"] = open
    stats["completed"] = completed
    stats["keptOwned"] = kept["owned"]
    stats["keptMoving"] = kept["moving"]
    stats["keptLoco"] = kept["loco"]
    stats["keptEngine"] = kept["engine"]
    return {
        "remove": remove, "removeIds": removeIds, "delivered": delivered, "removedCompleted": removable,
        "removedAged": aged,
        "lenOf": lenOf, "remark": remark,
        "carTrack": carTrack, "standing": standing, "billed": billed, "openOnTrack": openOnTrack,
        "tagged": tagged + marked, "today": today
    }
}

// Why the census keeps a car it would remove, or null: owned, moving (not stopped stoppedFor s), coupled to a
// locomotive, or a locomotive, a tender or a found locomotive itself (which no refill car is; the test is a guard).
func keepReason(c, stoppedFor, hasLoco) {
    if isEngine(c) {
        return "engine"
    }
    if kvBool(c.properties["owned"]) {
        return "owned"
    }
    if !c.stopped(stoppedFor) {
        return "moving"
    }
    if coupledToLocomotive(c, hasLoco) {
        return "loco"
    }
    return null
}

// Whether the car is a locomotive, a tender (car type "L..."), one of the found locomotives' cars, or a passenger
// car (car type "P...": coach, combine), none of which is ever the refill's: the census keeps it, clearDelivered
// leaves its waybill, no cut goes past it and no handbrake goes on it (notOurs).
func isEngine(c) {
    if c.isLocomotive || c.properties[KEY_FOUND] != null {
        return true
    }
    var t = c.carType
    return t is String && (t.startsWith("L") || t.startsWith("P"))
}

// Rewrites the tag of each car the census listed: today's spot for one off its origin at a new spot, no spot for one
// back on its origin. All else stays: origin, destination, pay, grace days, and the created time the car keeps
// (ops.waybill), and whether it is completed. None of these cars is on
// the removal list (their days start today). The census can be stale by the time a car's turn comes, since this
// yields between batches and the game goes on meanwhile, so each waybill is read again in the same frame as its
// write: one whose completed flag has changed since the census, or whose tag is no longer the one the census saw (so
// maybe no longer ours), is left alone. Writing a completed waybill back as open could pay it again on its next
// arrival.
func remarkSpots(census, stats) {
    var done = 0
    var cleared = 0
    var skipped = 0
    var failed = 0
    var perFrame = cfg["removePerFrame"]
    var k = 0
    for r in census["remark"] {
        try {
            var c = r["car"]
            var wb = c.waybill
            if wb == null || wb.completed != (r["completed"] == true) || wb.tag != r["tag"] ||
               kvBool(c.properties["owned"]) {
                skipped += 1
            } else {
                var created = world.gameTime
                var raw = c.properties["ops.waybill"]
                if raw is Dictionary {
                    var f = raw["created"] as Float
                    if f != null {
                        created = f
                    }
                }
                c.waybill = Waybill(created, wb.origin, wb.destination, wb.paymentOnArrival, wb.completed, r["newTag"], wb.graceDays)
                if r["newTag"].contains("@") {
                    done += 1
                } else {
                    cleared += 1
                }
            }
        } catch error {
            failed += 1
            if failed == 1 {
                log.error("\(PREFIX) couldn't mark a car's spot in its tag: \(error)")
            }
        }
        k += 1
        if perFrame > 0 && k % perFrame == 0 {
            nextFrame()
        }
    }
    stats["spotsMarked"] = done
    stats["spotsCleared"] = cleared
    stats["spotsSkipped"] = skipped
    stats["spotsFailed"] = failed
}

// Whether any car coupled to c is a locomotive; remembered for the whole coupled set. A car with no integration set
// enumerates nothing; with nothing to look at, it counts as coupled, so the car is
// kept.
func coupledToLocomotive(c, memo) {
    if memo.has(c.id) {
        return memo[c.id]
    }
    var cars = c.getCoupledCars()
    if cars.isEmpty {
        memo[c.id] = true
        return true
    }
    var found = false
    for x in cars {
        if x.isLocomotive {
            found = true
        }
    }
    for x in cars {
        memo[x.id] = found
    }
    return found
}

// Removes the fixed list, removePerFrame cars a frame, each looked at again first, then brakes the pieces left.
func removeListed(census, stats) {
    var remove = census["remove"]
    var removeIds = census["removeIds"]
    var delivered = census["delivered"] ?? {}
    // The cars that stay in a coupled set that loses cars, found before anything goes, and which cars of those sets
    // are moving now, before anything goes (a train at work; brakeSurvivors leaves its piece alone). A car whose set
    // can't be read is kept (off the list) and the others go on. scanPerFrame sets read a frame.
    var survivors = []
    var seen = {}
    var movingBefore = {}
    var unread = {}
    var unreadCount = 0
    var scanPerFrame = cfg["scanPerFrame"]
    var reads = 0
    for c in remove {
        if seen.has(c.id) {
            continue
        }
        reads += 1
        if scanPerFrame > 0 && reads % scanPerFrame == 0 {
            nextFrame()
        }
        try {
            var coupled = c.getCoupledCars()
            var moving = []
            for x in coupled {
                if math.abs(x.speedMph) > 0.05 {
                    moving.add(x.id)
                }
            }
            for x in coupled {
                seen[x.id] = true
                if !removeIds.has(x.id) {
                    survivors.add(x)
                }
            }
            for id in moving {
                movingBefore[id] = true
            }
        } catch error {
            unread[c.id] = true
            unreadCount += 1
            if unreadCount == 1 {
                log.error("\(PREFIX) couldn't read a listed car's coupled cars; it is kept: \(error)")
            }
        }
    }
    if unreadCount > 0 {
        remove = remove.filter((c) => !unread.has(c.id))
    }
    var perFrame = cfg["removePerFrame"]
    if perFrame < 1 {
        perFrame = remove.count
    }
    // Batches after the first go frames later, so each car is looked at again just before its removal: still not
    // owned, not moving, and no locomotive coupled (computed afresh). stopped() is not asked again, since the
    // removals before reset the neighbours' stopped clocks (the reason for the single decision pass).
    // A batch whose removal throws counts as kept, its cars join the survivors, and the rest go on, so the handbrakes
    // below are always set.
    var k = 0
    var removed = 0
    var dropped = unreadCount
    var failedBatches = 0
    var gone = []
    while k < remove.count {
        var batch = []
        var memo = {}
        for c in remove.slice(k, k + perFrame) {
            var ok = false
            try {
                ok = !kvBool(c.properties["owned"]) && math.abs(c.speedMph) < 0.05 && !coupledToLocomotive(c, memo) &&
                     !isEngine(c) && !(delivered.has(c.id) && c.waybill != null)
            } catch error {
                ok = false
            }
            if ok {
                batch.add(c)
            } else {
                // Kept after all: it stays, and its piece gets handbrakes like the others.
                dropped += 1
                survivors.add(c)
            }
        }
        if !batch.isEmpty {
            var removedOk = true
            try {
                world.removeCars(batch)
            } catch error {
                removedOk = false
                failedBatches += 1
                log.error("\(PREFIX) removing \(batch.count) cars failed; their pieces get handbrakes: \(error)")
            }
            if removedOk {
                removed += batch.count
                for c in batch {
                    gone.add(c)
                }
            } else {
                for c in batch {
                    survivors.add(c)
                }
            }
        }
        k += perFrame
        if k < remove.count {
            nextFrame()
        }
    }
    // The handbrakes go on in the frame of the last removal, with no frame between: world.removeCars has split the
    // coupled sets by the time it returns (the host applies its own removal at once, makes a set of each run of cars
    // left and opens the couplers between), so each piece left already reads as its own.
    var brakes = brakeSurvivors(survivors, movingBefore)
    if !remove.isEmpty {
        nextFrame()
    }
    census["removed"] = gone
    stats["removed"] = removed
    stats["removeDropped"] = dropped
    stats["removeFailedBatches"] = failedBatches
    stats["removedCompleted"] = census["removedCompleted"]
    stats["removedAged"] = census["removedAged"]
    stats["handbrakes"] = brakes["braked"]
    stats["piecesNotBraked"] = brakes["leftAlone"]
    return remove.count
}

// Handbrakes on each piece left of a cut that lost cars: every survivorBrakeEvery-th car of the piece, counting a
// loaded car as loadedBrakeWeight cars, as the game weighs a placed cut by weight and pull on the grade
// (1 to 3 brakes from the cars' weight and gravity force); never fewer than one. A loaded car is one whose load
// slots hold anything (car.loadInfo quantity). A piece that has a locomotive now, or had a car moving before the
// removal began (movingBefore), is someone's train: it is left alone. Speed after the removal isn't asked, since a
// piece cut loose on a grade starts to roll, and that is what the brakes are for. A piece that throws (a car gone
// after a failed removal) is skipped and the others go on. Returns {braked, leftAlone}.
func brakeSurvivors(survivors, movingBefore) {
    var every = math.max(1, cfg["survivorBrakeEvery"] ?? 3)
    var loadedWeight = math.max(1, cfg["loadedBrakeWeight"] ?? 3)
    var braked = 0
    var leftAlone = 0
    var skipped = 0
    var done = {}
    for s in survivors {
        if done.has(s.id) {
            continue
        }
        done[s.id] = true
        try {
            var n = brakePiece(s, done, every, loadedWeight, movingBefore)
            if n < 0 {
                leftAlone += 1
            } else {
                braked += n
            }
        } catch error {
            skipped += 1
        }
    }
    if skipped > 0 {
        log.info("\(PREFIX) handbrakes: \(skipped) piece(s) couldn't be read and were skipped")
    }
    return {"braked": braked, "leftAlone": leftAlone}
}

// The brakes set on the piece, or -1 when it has a locomotive or was moving and is left alone. Only our cars get
// brakes: a car that isn't ours (notOurs: a player's, say, that a removed car stood coupled to) is never touched, and
// doesn't count toward the every-th; a piece with none of ours left is left alone.
func brakePiece(s, done, every, loadedWeight, movingBefore) {
    var braked = 0
    var all = s.getCoupledCars()
    var working = false
    var prefix = cfg["tagPrefix"]
    var piece = []
    for x in all {
        done[x.id] = true
        if x.isLocomotive || movingBefore.has(x.id) {
            working = true
        } else if !notOurs(x, prefix) {
            piece.add(x)
        }
    }
    if working || piece.isEmpty {
        return -1
    }
    var count = 0.0
    var any = false
    var first = null
    for x in piece {
        if first == null {
            first = x
        }
        var w = 1.0
        if isLoaded(x) {
            w = loadedWeight
        }
        count += w
        if count >= every {
            x.properties["handbrake"] = true
            braked += 1
            any = true
            count -= every
        }
    }
    if !any && first != null {
        first.properties["handbrake"] = true
        braked += 1
    }
    return braked
}

func isLoaded(c) {
    var infos = c.loadInfo
    for li in infos {
        if li != null && li.quantity > 0.001 {
            return true
        }
    }
    return false
}

// ---- spawning ----

func spawnCuts(census, stats) {
    var n = cfg["capN"]
    // N counts every car on the map with our tag, wherever it stands: open or completed, and every car the removal
    // kept (owned, moving, coupled to a locomotive, or kept at the last look); only cars actually removed leave it.
    // So cars a player keeps working hold their share of N until they are delivered and set down.
    var live = census["tagged"] - census["removed"].count
    var capLeft = n - live
    var batchLeft = cfg["batchCars"]
    if batchLeft <= 0 {
        batchLeft = 1000000
    }
    // Room in metres: each track's span less what its cars take (standing) and what is billed there (billed).
    var standing = census["standing"]
    var billed = census["billed"]
    for c in census["removed"] {
        // Removed cars no longer stand anywhere.
        var t = census["carTrack"][c.id]
        if t != null {
            standing[t] = (standing[t] ?? 0.0) - (census["lenOf"][c.id] ?? cfg["carMeters"])
        }
    }
    // Origin pools: a yard's outbound tracks for its loaded hauls, its storage tracks for its empty hauls. Each fills
    // toward its own target (poolTargets); N only stops the spawning, through capLeft.
    var pools = []
    for y in setup["yardIds"] {
        if !setup["loadedFrom"][y].isEmpty {
            pools.add({"yard": y, "kind": "loaded", "role": "outbound"})
        }
        if !setup["emptyFrom"][y].isEmpty {
            pools.add({"yard": y, "kind": "empty", "role": "storage"})
        }
    }
    for p in pools {
        var target = setup["poolTarget"]["\(p["yard"])/\(p["role"])"] ?? 0
        var have = 0
        for cid in setup["pools"][p["yard"]][p["role"]] {
            have += census["openOnTrack"][cid] ?? 0
        }
        p["target"] = target
        p["have"] = have
        p["short"] = target - have
        if p["short"] < 0 {
            p["short"] = 0
        }
        p["blocked"] = false
        p["blockedJobs"] = {}
        p["blockedDest"] = {}
    }
    // Destination pools' fill: open cars billed to each stay under poolRoomShare of its span, in metres.
    var destBilled = {}
    var destCapacity = {}
    for y in setup["yardIds"] {
        for role in ["inbound", "storage"] {
            var key = "\(y)/\(role)"
            destCapacity[key] = setup["poolMeters"][key] ?? 0.0
            var b = 0.0
            for cid in setup["pools"][y][role] {
                b += billed[cid] ?? 0.0
            }
            destBilled[key] = b
        }
    }
    var busy = {}   // tracks a car is moving on or a locomotive is coupled to: nothing goes there this pass
    ownPlaced = {}  // cars this pass placed; their settling speed doesn't make a track busy (lookAt)
    var spawned = 0
    var cuts = 0
    var blockedRoom = 0
    var blockedPlace = 0
    var billFailed = 0
    var unpriced = 0
    var progress = true
    var cutMin = cfg["cutMin"]
    var cutMax = cfg["cutMax"]
    var tag = "\(cfg["tagPrefix"])\(census["today"])"
    // Round robin over the pools, one cut each a turn, so the cap is shared. A failed haul blocks only itself (no
    // destination room, or its cut couldn't be priced or billed) or its chosen destination track (no placement, after a
    // smaller cut was tried); a pool stops when all its hauls are blocked or after placeFailsPerPool failed
    // placements.
    while progress {
        progress = false
        for p in pools {
            if p["blocked"] || p["short"] < cutMin || capLeft < cutMin || batchLeft < cutMin {
                continue
            }
            var size = math.randomInt(cutMin, cutMax + 1)
            size = math.min(size, p["short"]) as Integer
            size = math.min(size, capLeft) as Integer
            size = math.min(size, batchLeft) as Integer
            var job = pickJob(p, destCapacity, destBilled)
            if job == null {
                // Every haul from this pool is blocked, or has no room left at its destination, for the pass.
                p["blocked"] = true
                continue
            }
            // The cut's car, and no more cars than the pool's longest track holds with the 3 m placement margin
            // (the free stretch must take the cut plus 3 m), so a cut size is one that can stand somewhere in the pool.
            var def = job["cars"][math.randomInt(0, job["cars"].count)]
            var carLen = tab["carLengths"][def] ?? cfg["carMeters"]
            // Clear of the next car standing toward the open end: at least a car length.
            var margin = math.max(cfg["carMeters"], carLen)
            var longest = setup["poolMaxLen"]["\(p["yard"])/\(p["role"])"] ?? 0.0
            size = math.min(size, math.floor((longest - 3.0) / carLen) as Integer) as Integer
            var destRole = "inbound"
            if p["kind"] == "empty" {
                destRole = "storage"
            }
            var destKey = "\(job["to"])/\(destRole)"
            var poolRoom = math.floor((cfg["poolRoomShare"] * destCapacity[destKey] - destBilled[destKey]) / carLen) as Integer
            size = math.min(size, poolRoom) as Integer
            // The destination track with the most room; a smaller cut when none takes the whole one.
            var dest = pickDestination(job["to"], destRole, standing, billed, p["blockedDest"])
            if dest != null {
                size = math.min(size, math.floor(dest["room"] / carLen) as Integer) as Integer
            }
            if size < cutMin || dest == null {
                p["blockedJobs"][job["id"]] = true
                blockedRoom += 1
                progress = true   // a block changes what the next sweep tries; blocks are finite, so this ends
                continue
            }
            var defs = cutOf(def, size)
            // The pay before the placement, so a haul that can't be priced is set aside with nothing on the track.
            var pay = 0
            var priceError = null
            try {
                pay = payFor(p["kind"], p["yard"], job["to"])
            } catch error {
                priceError = "\(error)"
            }
            if priceError != null {
                p["blockedJobs"][job["id"]] = true
                unpriced += 1
                if unpriced == 1 {
                    log.error("\(PREFIX) couldn't price a \(p["kind"]) haul from \(p["yard"]) to \(job["to"]): \(priceError); such hauls are skipped this pass")
                }
                progress = true
                continue
            }
            var placed = placeOnPool(p, defs, standing, busy, margin)
            if placed == null {
                // A smaller cut that fits the pool's largest free stretch, once.
                var fit = largestFit(p, defs[0], standing, busy, margin)
                if fit >= cutMin && fit < size {
                    defs = defs.slice(0, fit)
                    placed = placeOnPool(p, defs, standing, busy, margin)
                }
            }
            if placed == null {
                // Only this haul's chosen destination is set aside; the pool's other hauls and tracks go on.
                p["blockedDest"][dest["track"]] = true
                p["fails"] = (p["fails"] ?? 0) + 1
                if p["fails"] >= (cfg["placeFailsPerPool"] ?? 6) {
                    p["blocked"] = true
                }
                blockedPlace += 1
                progress = true
                // A failed attempt has read every car on the pool's tracks, twice or more: it takes its frame like a
                // placed cut, so a row of them never lands in one frame.
                if cfg["framesPerCut"] > 0 {
                    nextFrame()
                }
                continue
            }
            dest = dest["track"]
            // A car the game once refused this load (billCut) goes out empty for the rest of the session.
            var loadId = null
            var slotKey = null
            if p["kind"] == "loaded" {
                slotKey = "\(def)|\(job["load"])"
                if !noSlot.has(slotKey) {
                    loadId = job["load"]
                }
            }
            // The cut stands now; if billing it throws, it goes again, so no unbilled (untagged) cut is left behind.
            var billError = null
            var unloaded = 0
            try {
                unloaded = billCut(placed["cars"], placed["track"], dest, pay, tag, loadId)
            } catch error {
                billError = "\(error)"
            }
            if unloaded > 0 {
                noSlot[slotKey] = true
            }
            if billError != null {
                billFailed += 1
                p["blockedJobs"][job["id"]] = true
                var gone = "removed"
                try {
                    world.removeCars(placed["cars"])
                } catch error {
                    gone = "NOT removed (\(error)); it stands unbilled"
                }
                log.error("\(PREFIX) couldn't bill \(placed["cars"].count) cars at \(tab["tracks"][placed["track"]]["name"]) for \(tab["tracks"][dest]["name"]): \(billError); the cut was \(gone)")
                progress = true
                continue
            }
            var got = placed["cars"].count
            var gotM = cutMetres(defs)
            spawned += got
            cuts += 1
            p["short"] = p["short"] - got
            capLeft -= got
            batchLeft -= got
            billed[dest] = (billed[dest] ?? 0.0) + gotM
            destBilled[destKey] = destBilled[destKey] + gotM
            standing[placed["track"]] = (standing[placed["track"]] ?? 0.0) + gotM
            progress = true
            if cfg["logEachCut"] {
                log.info("\(PREFIX) cut \(cuts): \(got) \(p["kind"]) at \(tab["tracks"][placed["track"]]["name"]) for \(tab["tracks"][dest]["name"]), $\(pay) a car")
            }
            var f = cfg["framesPerCut"]
            while f > 0 {
                nextFrame()
                f -= 1
            }
        }
    }
    stats["spawned"] = spawned
    stats["cuts"] = cuts
    stats["blockedRoom"] = blockedRoom
    stats["blockedPlace"] = blockedPlace
    stats["billFailed"] = billFailed + unpriced
    stats["busyTracks"] = busy.keys().count
    stats["live"] = n - capLeft
    stats["fillTarget"] = setup["fillTarget"]
    var shorts = []
    for p in pools {
        shorts.add("\(p["yard"])-\(p["kind"]):\(p["have"])/\(p["target"])")
    }
    stats["pools"] = shorts.join(",")
}

// A haul of the pool not blocked for this pass, drawn with weight by the room left at its destination pool
// (poolRoomShare of the pool's span less the metres billed there), divided by the origin yards that bill to that
// destination and shared among the pool's hauls to it: a destination is drawn in proportion to its room per
// contender, then one of its hauls evenly, so a full destination draws nothing, and a yard with other destinations
// leaves a contested one to yards that have no other. Room stays soft: billed cars are counted, not held.
func pickJob(p, destCapacity, destBilled) {
    var jobs = setup["loadedFrom"][p["yard"]]
    var role = "inbound"
    if p["kind"] == "empty" {
        jobs = setup["emptyFrom"][p["yard"]]
        role = "storage"
    }
    var open = jobs.filter((j) => !p["blockedJobs"].has(j["id"]))
    var share = {}
    for j in open {
        share[j["to"]] = (share[j["to"]] ?? 0) + 1
    }
    var weights = []
    var total = 0.0
    for j in open {
        var key = "\(j["to"])/\(role)"
        var left = cfg["poolRoomShare"] * (destCapacity[key] ?? 0.0) - (destBilled[key] ?? 0.0)
        var w = 0.0
        if left > 0 {
            w = left / share[j["to"]] / (setup["contenders"][key] ?? 1)
        }
        weights.add(w)
        total += w
    }
    if total <= 0 {
        return null
    }
    var r = math.random() * total
    for i in 0..<open.count {
        r -= weights[i]
        if r < 0 && weights[i] > 0 {
            return open[i]
        }
    }
    for i in 0..<open.count {
        if weights[open.count - 1 - i] > 0 {
            return open[open.count - 1 - i]
        }
    }
    return null
}

// The destination track of that yard and role with the most room, in metres, or null; room is the track's span
// less the metres its standing cars take and the metres billed there on the way (soft: nothing is held back).
func pickDestination(yard, role, standing, billed, blocked) {
    var best = null
    var bestRoom = 0.0
    for cid in setup["pools"][yard][role] {
        if blocked.has(cid) {
            continue
        }
        var room = tab["tracks"][cid]["length"] - (standing[cid] ?? 0.0) - (billed[cid] ?? 0.0)
        if room > bestRoom {
            best = cid
            bestRoom = room
        }
    }
    if best == null {
        return null
    }
    return {"track": best, "room": bestRoom}
}

func cutOf(def, size) {
    var defs = []
    for i in 0..<size {
        defs.add(def)
    }
    return defs
}

func cutMetres(defs) {
    var m = 0.0
    for d in defs {
        m += tab["carLengths"][d] ?? cfg["carMeters"]
    }
    return m
}

// Places the cut on the emptiest track of the pool that has a free stretch for it at the stub end, checked against
// the cars standing there (lookAt) and then against every car the game's way (stretchClear), so world.placeTrain
// isn't called where it would meet a car and throw.
func placeOnPool(p, defs, standing, busy, margin) {
    var tracks = setup["pools"][p["yard"]][p["role"]].sortedBy((cid) => standing[cid] ?? 0.0)
    return placeOnTracks(tracks, defs, standing, busy, margin)
}

// The first of the tracks, in order, that takes the cut: not busy (a car on it moving or coupled to a locomotive;
// then it is marked busy for the pass), with room for the cut's metres, and a free stretch of the cut plus 3 m that
// ends at least `margin` m short of the next car toward the open end. Returns {track, cars} or null. The cars placed
// go into ownPlaced, so lookAt doesn't take their settling for a train at work.
func placeOnTracks(tracks, defs, standing, busy, margin) {
    var need = cutMetres(defs)
    var memo = {}
    for cid in tracks {
        if busy.has(cid) || (standing[cid] ?? 0.0) + need > tab["tracks"][cid]["length"] {
            continue
        }
        var look = lookAt(cid, memo)
        if look["busy"] {
            busy[cid] = true
            continue
        }
        var at = firstFit(look, need + 3.0, margin)
        if at == null {
            continue
        }
        var loc = locationAt(cid, at + 1.5 + need)
        if !stretchClear(loc, need) {
            // A car lookAt doesn't list reaches into the stretch (one standing on a neighbour and fouling this track,
            // say): the next track is tried.
            continue
        }
        // What can still throw here is neither a car in the way (stretchClear) nor "Not enough track." or "Switch
        // lined against.": the cut lies inside the track's span, which starts clear of the track's ends and has no
        // switch inside (tools/tables/build.py, parts), so the game's walk back over it meets no end and no switch.
        // Left are track that isn't available and a car id the game doesn't know: not for a normal run, and the VM
        // logs its warning besides this line.
        var cars = null
        try {
            cars = world.placeTrain(loc, defs)
        } catch error {
            log.info("\(PREFIX) couldn't place \(defs.count) cars on \(tab["tracks"][cid]["name"]): \(error)")
            cars = null
        }
        if cars != null && !cars.isEmpty {
            for c in cars {
                ownPlaced[c.id] = true
            }
            return {"track": cid, "cars": cars}
        }
    }
    return null
}

// Whether the stretch a cut of `metres` takes, laid back from loc, is clear of cars, asked so that it finds every
// car the game's own test before a placement would. The game asks at a point every 1.5 m back from the location and
// at one more at the end of its estimated length, each for a car within 0.75 m (world.carAtLocation is the same
// test, which takes a car as a rectangle 2 m wide). `metres` counts a metre a car for the couplers, so it is no
// shorter than the game's estimate, and each of the game's points lies within 0.75 m of one asked here; asking for a
// car within 1.5 m of each therefore covers all of them, also for a car off to the side on a converging track. The
// cars on the track itself stand 2.5 m or more from the cut's ends (placeOnTracks, lookAt), so they don't count.
// loc + a negative number moves back and stops at the end of track; neither call throws.
let CLEAR_RADIUS = 1.5
func stretchClear(loc, metres) {
    var d = 0.0
    while d < metres {
        if world.carAtLocation(loc + (0.0 - d), CLEAR_RADIUS) != null {
            return false
        }
        d += 1.5
    }
    return world.carAtLocation(loc + (0.0 - metres), CLEAR_RADIUS) == null
}

// The most cars of this definition that one track of the pool not busy takes: as many as fit its largest free
// stretch, and no more than its metres left (the same standing + need > length test as placeOnTracks).
func largestFit(p, def, standing, busy, margin) {
    var carLen = tab["carLengths"][def] ?? cfg["carMeters"]
    var best = 0
    var memo = {}
    for cid in setup["pools"][p["yard"]][p["role"]] {
        if busy.has(cid) {
            continue
        }
        var look = lookAt(cid, memo)
        if look["busy"] {
            busy[cid] = true
            continue
        }
        var byGap = math.floor((largestGap(look, margin) - 4.5) / carLen) as Integer
        var byRoom = math.floor((tab["tracks"][cid]["length"] - (standing[cid] ?? 0.0)) / carLen) as Integer
        var n = math.min(byGap, byRoom) as Integer
        if n > best {
            best = n
        }
    }
    return best
}

// What stands on the track: the stretches its cars take, [u from, u to] with a metre's margin, sorted from the stub
// end, and whether it is busy: a car on it moving (over 0.05 mph) or coupled to a locomotive, a train at work there
// (coupledToLocomotive, which counts a car it can't enumerate as coupled). For a car this pass placed (ownPlaced) the
// speed isn't asked, since a fresh cut can read a little speed while it settles, but a locomotive coupled to it still
// makes the track busy. With memo null, busy is not asked. A car end that is off the track's segments is taken to
// lie just past the end of the track that the car's other end is nearer. A car that isn't ours (notOurs: a player's,
// or anyone's without our tag) takes the track from it to the open end as well, so no cut goes between it and the
// way out: a new cut only ever stands behind it, toward the stub end. Returns {span, taken, busy}.
func lookAt(cid, memo) {
    var t = tab["tracks"][cid]
    var span = t["length"]
    var taken = []
    var prefix = cfg["tagPrefix"]
    for c in world.ops.getCarsAtIndustry(t["industry"]) {
        if memo != null && isWorking(c, memo) {
            return {"span": span, "taken": [], "busy": true}
        }
        var a = uOf(c.locationFront, cid)
        var b = uOf(c.locationRear, cid)
        if a == null && b == null {
            continue
        }
        if a == null {
            a = b < span / 2.0 ? -1.0 : span + 1.0
        }
        if b == null {
            b = a < span / 2.0 ? -1.0 : span + 1.0
        }
        var hi = math.max(a, b) + 1.0
        if notOurs(c, prefix) {
            hi = math.max(hi, span + 1.0)
        }
        taken.add([math.min(a, b) - 1.0, hi])
    }
    return {"span": span, "taken": taken.sortedBy((x) => x[0]), "busy": false}
}

// Whether the refill must leave the car be: a car a player owns (bought, the starter cars, a found locomotive they
// claimed), a locomotive, tender or passenger car (isEngine), or any car with neither our tag on its waybill nor
// our delivered mark. A car this pass placed is ours.
func notOurs(c, prefix) {
    if ownPlaced.has(c.id) {
        return false
    }
    if kvBool(c.properties["owned"]) || isEngine(c) {
        return true
    }
    if c.properties[KEY_DELIVERED] != null {
        return false
    }
    var wb = c.waybill
    return wb == null || wb.tag == null || !wb.tag.startsWith(prefix) || wb.tag == MONEY_TAG
}

// Whether the car marks a train at work: moving (not asked of a car this pass placed) or coupled to a locomotive.
// The empty answer from getCoupledCars (a car in no integration set) isn't expected of a car this pass placed; the
// test for it is a guard only. coupledToLocomotive takes such a car for coupled, which would close the track for
// the pass over one odd car of ours, so here it counts as not coupled.
func isWorking(c, memo) {
    if !ownPlaced.has(c.id) {
        return math.abs(c.speedMph) > 0.05 || coupledToLocomotive(c, memo)
    }
    if !memo.has(c.id) && c.getCoupledCars().isEmpty {
        return false
    }
    return coupledToLocomotive(c, memo)
}

// The free stretches on the track, [from, to, bounded] in u: bounded when a car stands at its open-end side (not
// the track's own end).
func gapsOf(look) {
    var span = look["span"]
    var gaps = []
    var start = 0.0
    for sp in look["taken"] {
        if sp[0] > start {
            gaps.add([start, sp[0], true])
        }
        if sp[1] > start {
            start = sp[1]
        }
    }
    if span > start {
        gaps.add([start, span, false])
    }
    return gaps
}

// A gap's usable metres: its length, less `margin` when a car stands at its open-end side.
func gapRoom(g, margin) {
    if g[2] {
        return g[1] - g[0] - margin
    }
    return g[1] - g[0]
}

// The u of the first free stretch of `need` metres from the stub end, with `margin` clear before a car toward the
// open end, or null.
func firstFit(look, need, margin) {
    for g in gapsOf(look) {
        if gapRoom(g, margin) >= need {
            return g[0]
        }
    }
    return null
}

// The longest usable free stretch on the track, in metres.
func largestGap(look, margin) {
    var best = 0.0
    for g in gapsOf(look) {
        var r = gapRoom(g, margin)
        if r > best {
            best = r
        }
    }
    return best
}

// The pay a car for the haul. Signs.rl tablesProblem has checked "miles" (yard -> yard -> a number), and checkConfig
// the rates; a pair the tables don't list counts as a mile.
func payFor(kind, fromYard, toYard) {
    var pay = cfg["pay"]
    if pay["zero"] {
        return 0
    }
    var miles = tab["miles"][fromYard]?[toYard] ?? 1.0
    if kind == "loaded" {
        return math.round(pay["loadedBase"] + pay["loadedPerMile"] * miles) as Integer
    }
    return math.round(pay["emptyBase"] + pay["emptyPerMile"] * miles) as Integer
}

// Waybills the cut, loads it if loaded, and sets extra handbrakes on a loaded cut, whose placement counted the cars
// empty (the game weighs them as placed). Returns how many of its cars took no load. setLoadPercent throws for a car
// with no slot for the load and a script can't ask first which loads a slot takes. tools/tables/build.py
// checks every haul's cars against its cargo, so a throw means tables and game that don't match (another mod's car,
// say). The cut is one car type, so the first car that refuses ends the loading of the cut: one VM warning and one
// line, and spawnCuts sends later cuts of that car and load out empty (noSlot).
func billCut(cars, origin, dest, pay, tag, loadId) {
    var every = cfg["handbrakeEveryLoaded"]
    var i = 0
    var loading = loadId != null
    var unloaded = 0
    for c in cars {
        if loadId != null {
            if loading {
                try {
                    c.setLoadPercent(loadId, 1.0)
                } catch error {
                    loading = false
                    log.info("\(PREFIX) \(c.name) takes no \(loadId) (\(error)); its cut goes out empty")
                }
            }
            if !loading {
                unloaded += 1
            }
            if every > 0 && i % every == 0 {
                c.properties["handbrake"] = true
            }
        }
        c.waybill = Waybill(world.gameTime, origin, dest, pay, false, tag, 0)
        i += 1
    }
    return unloaded
}

// ---- the first locomotive, once, in a new Company game ----

// The metres the base game's locomotives and tenders take in a cut, from the 0.6.3 definitions
// (Railroader_Data/StreamingAssets/AssetPacks/*/Definitions.json), each rounded up to 0.1 m; the tables list freight
// cars only. [the car's length + 1.0 m of coupler gap, as the tables count a car; for a steam locomotive, the tender
// placeTrain adds behind it when the next id isn't a tender: the first tender it accepts, its length plus the
// drawbar between them]
let LOCO_M = {
    "rr/ld-f7a": [15.4, 0.0], "rr/ld-f7b": [15.2, 0.0], "rr/ld-gp9": [17.2, 0.0], "rr/ld-sd7": [18.4, 0.0],
    "rr/ld-sw1": [13.2, 0.0], "rr/ls-060-s23": [9.2, 8.7], "rr/ls-080-s51": [11.3, 9.6],
    "rr/ls-2100-d46": [12.6, 9.4], "rr/ls-2102-f71": [16.2, 10.0], "rr/ls-2442-l27": [12.0, 8.0],
    "rr/ls-260-g24": [9.7, 8.1], "rr/ls-260-g25": [10.6, 8.4], "rr/ls-262-g16": [9.2, 7.3],
    "rr/ls-280-c25": [10.1, 7.8], "rr/ls-280-c46": [11.5, 9.5], "rr/ls-280-c55": [11.7, 10.0],
    "rr/ls-282-k28t": [11.6, 0.0], "rr/ls-282-k35": [11.0, 8.6], "rr/ls-284-b65": [17.0, 14.7],
    "rr/ls-440-a23": [9.4, 8.4], "rr/ls-442-a26": [11.3, 9.7], "rr/ls-460-t17": [9.7, 7.9],
    "rr/ls-460-t21": [10.2, 8.3], "rr/ls-460-t22": [10.4, 8.2], "rr/ls-462-p18": [9.9, 8.3],
    "rr/ls-462-p43": [15.0, 10.5], "rr/ls-462-p48": [14.0, 13.4], "rr/ls-480-c40": [11.7, 10.4],
    "rr/lt-060-s23": [8.7, 0.0], "rr/lt-080-s51": [9.6, 0.0], "rr/lt-2100-d46": [9.4, 0.0],
    "rr/lt-2102-f71": [10.0, 0.0], "rr/lt-2442-l27": [8.0, 0.0], "rr/lt-260-g24": [8.1, 0.0],
    "rr/lt-260-g25": [8.4, 0.0], "rr/lt-262-g16": [7.3, 0.0], "rr/lt-280-c25": [7.8, 0.0],
    "rr/lt-280-c46": [9.5, 0.0], "rr/lt-280-c55": [10.0, 0.0], "rr/lt-282-k35": [8.6, 0.0],
    "rr/lt-284-b65": [14.7, 0.0], "rr/lt-440-a23": [8.4, 0.0], "rr/lt-442-a26": [9.7, 0.0],
    "rr/lt-460-t17": [7.9, 0.0], "rr/lt-460-t21": [8.3, 0.0], "rr/lt-460-t22": [8.2, 0.0],
    "rr/lt-462-p18": [8.3, 0.0], "rr/lt-462-p43": [10.5, 0.0], "rr/lt-462-p43b": [13.4, 0.0],
    "rr/lt-462-p48a": [13.3, 0.0], "rr/lt-462-p48b": [13.3, 0.0], "rr/lt-480-c40": [10.4, 0.0],
    "rr/lt-480-c40b": [11.5, 0.0]
}
// A car's metres where neither LOCO_M nor the tables know it (another mod's locomotive, say): the base game's longest
// locomotive with its tender, the B65's 30.7 m, and a metre, rounded up. Only a guess: where the game's own test
// finds it short, placeTrain throws at that spot and the next is tried.
let LOCO_METRES = 32.0
// The spots tried, 30 m apart: the first with the consist's tail 3 m in from the buffer the tables' engine spot is
// measured from (the spot itself when it is further in), and only spots whose head stays on the spot's own track
// (its segments' id before the first "."), so the consist never reaches the switch at its other end.
let LOCO_SPOTS = 4
// The load each car of the first consist is filled with, by its car type, to the game's capacity; a car type not
// listed stays as placeTrain leaves it.
let STARTER_LOADS = {"LD": "rr/diesel-fuel", "HT": "rr/coal", "HM": "rr/coal", "TM": "rr/diesel-fuel",
                     "XM": "rr/repair-parts"}

// The metres the cars of firstLoco.cars take as placeTrain lays them, no less than the game's own estimate for the
// base game's cars (the cars' lengths and the gaps between them, at most 2 m between a locomotive and its tender). A
// steam locomotive followed by an "rr/lt-" id is taken to accept that tender. If it doesn't, placeTrain adds the
// locomotive's own tender and lays the "rr/lt-" one behind it as a car, two tenders, and this counts only the second.
// The checks then cover less than the game lays, and the game's own test covers all of it: where the added tender's
// metres reach a car or the end of the track, placeTrain throws at that spot and the next is tried; anywhere else
// the locomotive is placed with both tenders.
func consistMetres(ids) {
    var m = 0.0
    for i in 0..<ids.count {
        var known = LOCO_M[ids[i]]
        if known == null {
            m += tab["carLengths"][ids[i]] ?? LOCO_METRES
            continue
        }
        m += known[0]
        if i + 1 >= ids.count || !ids[i + 1].startsWith("rr/lt-") {
            m += known[1]
        }
    }
    return m
}

// Whether there are `metres` of track behind loc for the cars laid back from it, with no switch lined against them.
// The game's own test walks back over the cut's estimated length and throws "Not enough track." at the end of the
// track, or "Switch lined against." at a switch it runs through from a leg while the switch is lined for the other,
// which a script sees only as placeTrain's throw
// with the VM's warning. loc + x never throws: it stops at the end of the track, takes a switch from a leg whatever
// its lining, and from its points the leg it is lined for. So the stretch is walked back and then forward again: the
// walk comes back to loc only when the track ran on for all of it and each switch it took from a leg is lined for
// that leg. A spot so near a segment's end that the walk comes back on the next segment reads as short: it is
// skipped, never placed on in error.
func trackBehind(loc, metres) {
    var again = (loc + (0.0 - metres)) + metres
    return again.segmentId == loc.segmentId && again.position.distance(loc.position) < 0.01
}

// What kept the cars off each spot, for the one line a try logs when no spot took them.
func spotsWhy(blocked, short, refused, threw, reach) {
    var parts = []
    if blocked > 0 {
        parts.add("\(blocked) with a car in the way")
    }
    if short > 0 {
        var need = math.floor(reach) as Integer
        if need < reach {
            need += 1
        }
        parts.add("\(short) without the \(need) m of track behind it that the cars need")
    }
    if refused > 0 {
        parts.add("\(refused) refused by the game (\(threw))")
    }
    return "of the \(LOCO_SPOTS) spots: \(parts.join(", "))"
}

// True once done or not wanted, or when trying again can't help; false to try again later. At each spot the track
// behind it (trackBehind) and the cars near and behind it (stretchClear, the game's car test) are asked first, so
// placeTrain is called only where the game's own test passes, and a normal load doesn't throw. A throw all the same
// (track not available, an estimate short for another mod's car) costs the VM's warning and moves on to the next
// spot; an id the game doesn't know ends the try at once, as every spot would throw the same. A try that places
// nothing logs one line: an info line, and another try later, when only cars kept it off; else a warning, and no
// more tries until the next load.
// Sets each loco service's repair parts store (an industry's "storage" property: load id -> quantity, the
// unloaders sharing it) to cfg partsStart pounds (no more than the store's room, tab partsFull), once a station a
// save, and only where it holds less, or holds just the quarter of its room the game puts in a new store
// (IndustryUnloader.Initialize: a new game's stores start at partsStart, not the game's 25,000 lb). A store with
// more is left as it is, and so is a station an earlier version already filled (its KEY_PARTS is there). Parts used
// later aren't topped up again.
func fillParts(props) {
    var want = tab["partsFull"]
    if !(want is Dictionary) {
        return null
    }
    var start = cfg["partsStart"] * 1.0
    var filled = []
    var kept = 0
    for id in want.keys() {
        if props["\(KEY_PARTS)\(id)"] != null {
            continue
        }
        var ind = null
        try {
            ind = world.getPropertyObject(id)
        } catch error {
            log.warning("\(PREFIX) repair parts: no property object for \(id): \(error)")
            continue
        }
        var store = ind["storage"]
        var next = {}
        if store is Dictionary {
            for k in store.keys() {
                next[k] = store[k]
            }
        }
        var have = next[PARTS_LOAD]
        var room = want[id] * 1.0
        var to = start < room ? start : room
        var num = have is Integer || have is Float
        var fresh = num && have >= room * 0.25 - 0.5 && have <= room * 0.25 + 0.5
        if !num || have < to || fresh {
            next[PARTS_LOAD] = to
            ind["storage"] = next
            filled.add(id)
        } else {
            kept += 1
        }
        props["\(KEY_PARTS)\(id)"] = dayOf(world.gameTime)
    }
    if !filled.isEmpty || kept > 0 {
        log.info("\(PREFIX) repair parts: \(filled.count) loco services' stores set to \(start) lb (\(filled.join(", "))), \(kept) holding more left as they were")
    }
}

func firstLocomotive(props, lastTry) {
    var fl = cfg["firstLoco"]
    if !fl["enabled"] || props[KEY_LOCO] != null {
        return true
    }
    if gameMode() != 1 {
        return true
    }
    // A new Company game on this map has no rolling stock; a save with a locomotive already has one.
    for c in world.getCars(null) {
        if c.isLocomotive && c.properties[KEY_FOUND] == null {
            props[KEY_LOCO] = "skipped: a locomotive is already here"
            return true
        }
    }
    var spot = tab["engineSpot"]
    var reach = consistMetres(fl["cars"])
    var base = Location(spot["segment"], spot["end"], math.max(spot["distance"], reach + 3.0))
    var own = spot["segment"].split(".")[0]
    var cars = null
    var at = 0
    var blocked = 0
    var short = 0
    var refused = 0
    var threw = null
    for step in 0..<LOCO_SPOTS {
        var loc = base + (step * 30.0)
        if loc.segmentId.split(".")[0] != own {
            short += 1
            continue
        }
        if !trackBehind(loc, reach) {
            short += 1
            continue
        }
        // No car near the spot, nor in the stretch the cars are laid back over.
        if world.carAtLocation(loc, 15.0) != null || !stretchClear(loc, reach) {
            blocked += 1
            continue
        }
        var failure = null
        try {
            cars = world.placeTrain(loc, fl["cars"])
        } catch error {
            failure = "\(error)"
        }
        if failure == null && cars != null && !cars.isEmpty {
            at = step
            break
        }
        cars = null
        refused += 1
        threw = failure ?? "no cars placed"
        if threw.contains("not found") {
            // An id in firstLoco.cars the game doesn't know.
            log.warning("\(PREFIX) couldn't place the first locomotive (\(threw)); check firstLoco.cars in Config.json; not trying again until the next load")
            return true
        }
    }
    if cars == null {
        var why = spotsWhy(blocked, short, refused, threw, reach)
        if blocked > 0 && refused == 0 {
            if lastTry {
                log.info("\(PREFIX) no room for the first locomotive after \(LOCO_TRIES) tries (\(why)); giving up until the next load")
            } else {
                log.info("\(PREFIX) no room for the first locomotive yet (\(why)); trying again")
            }
            return false
        }
        log.warning("\(PREFIX) couldn't place the first locomotive (\(why)); not trying again until the next load")
        return true
    }
    var ids = []
    var refusedBy = []
    for c in cars {
        c.properties["owned"] = true
        ids.add(c.id)
    }
    // Recorded before the rest is done to them, so a reload never places it twice.
    props[KEY_LOCO] = ids.join(",")
    for c in cars {
        var load = STARTER_LOADS[c.carType]
        if load != null {
            try {
                c.setLoadPercent(load, 1.0)
            } catch error {
                refusedBy.add("\(load) on \(c.name) (\(error))")
            }
        }
        try {
            c.properties["_condition"] = 1.0
        } catch error {
            refusedBy.add("the condition of \(c.name) (\(error))")
        }
    }
    if !refusedBy.isEmpty {
        log.warning("\(PREFIX) the first consist: the game refused \(refusedBy.join(", "))")
    }
    var note = ""
    if at > 0 {
        note = ", at spot \(at + 1) of \(LOCO_SPOTS)"
    }
    if refused > 0 {
        note = "\(note) (the game refused \(refused) before it: \(threw))"
    }
    log.info("\(PREFIX) placed the first locomotive: \(cars[0].name) and \(cars.count - 1) car(s) (\(ids.join(","))), owned, loaded\(note)")
    harborCoaches(props)
    return true
}

// The Harbor's coaches (the tables' coach set marked owned), the player's from the start: placed once, in the call
// that places the first locomotive, so a save that had one gets none; none when firstLoco.coaches is false. As many
// cars as foundLocos.coachCars (at most what the track holds). Placed as a found set is (the track clear from end to
// end, the stretch behind the spot), owned, in the set's paint scheme, one handbrake. A try that can't place them
// records why and isn't made again.
func harborCoaches(props) {
    var fl = tab["foundLocos"]
    if !cfg["firstLoco"]["coaches"] || props[KEY_HB_COACHES] != null || !(fl is Dictionary) || !(fl["coaches"] is Array) {
        return null
    }
    var hb = null
    for s in fl["coaches"] {
        if s["owned"] ?? false {
            hb = coachSet(s, cfg["foundLocos"]["coachCars"])
        }
    }
    if hb == null {
        return null
    }
    var t = fl["tracks"][hb["track"]]
    var why = null
    var cars = null
    if !(t is Dictionary) {
        why = "no track \(hb["track"])"
    } else {
        var raw = t["parts"] ?? [{"segment": t["segment"]}]
        for r in raw {
            if why == null && world.track.getSegment(r["segment"]) == null {
                why = "track \(t["name"]) isn't on this map"
            }
        }
        if why == null {
            var parts = partsOf(t)
            var loc = locationOn(parts, hb["u"] + hb["metres"])
            if !trackBehind(loc, hb["metres"]) || !foundTrackClear(parts, t["length"]) || !stretchClear(loc, hb["metres"]) {
                why = "a car on \(t["name"])"
            } else {
                try {
                    cars = world.placeTrain(loc, hb["cars"])
                } catch error {
                    why = "\(error)"
                }
                if why == null && (cars == null || cars.isEmpty) {
                    why = "no cars placed"
                }
            }
        }
    }
    if why != null {
        props[KEY_HB_COACHES] = "skipped: \(why)"
        log.warning("\(PREFIX) couldn't place the Harbor's coaches: \(why); not trying again")
        return null
    }
    var ids = []
    for c in cars {
        c.properties["owned"] = true
        ids.add(c.id)
    }
    props[KEY_HB_COACHES] = ids.join(",")
    var refused = []
    for c in cars {
        try {
            c.properties["style"] = {"id": hb["scheme"]}
        } catch error {
            refused.add("the paint of \(c.name) (\(error))")
        }
    }
    coachBrakes(cars, refused)
    if !refused.isEmpty {
        log.warning("\(PREFIX) the Harbor's coaches: the game refused \(refused.join(", "))")
    }
    log.info("\(PREFIX) placed the Harbor's coaches on \(t["name"]): \(ids.join(",")), owned")
    return null
}

// A coach set's handbrakes: on its last car (the one at the track's stub end), off on the rest. placeTrain sets
// them on the first one to three cars it lays (TrainController.ApplyHandbrakesAsNeeded, by weight).
func coachBrakes(cars, refused) {
    for i in 0..<cars.count {
        try {
            cars[i].properties["handbrake"] = (i == cars.count - 1)
        } catch error {
            refused.add("the handbrake of \(cars[i].name) (\(error))")
        }
    }
}

// A found coach's style: the set's paint scheme, with the railroad lettering blanked (plain) while nobody has found
// it; inline overrides already on the car are kept.
func coachStyle(old, spot) {
    var styles = {}
    if old is Dictionary && old["styles"] is Dictionary {
        for k in old["styles"].keys() {
            styles[k] = old["styles"][k]
        }
    }
    for src in [spot["paint"], spot["plain"]] {
        if src is Dictionary {
            for k in src.keys() {
                var d = {}
                if styles[k] is Dictionary {
                    for p in styles[k].keys() {
                        d[p] = styles[k][p]
                    }
                }
                for p in src[k].keys() {
                    d[p] = src[k][p]
                }
                styles[k] = d
            }
        }
    }
    return {"id": spot["scheme"], "styles": styles}
}

// ---- delivered cars: the waybill cleared, the car removed at the next pass ----

let CLEAR_EVERY = 60.0   // s (frame time) between looks for delivered refill cars

// Every refill car whose waybill the game has completed gets KEY_DELIVERED (today) and then no waybill, so the
// player sees a delivered car as done. The game pays a waybill before it marks it completed
// (IndustryComponent.OnCompleteWaybill: PayWaybill, then Completed and SetWaybill), and looks for arrivals only among
// cars with an open waybill, so clearing one never pays twice nor stops a payment. The mark goes on first: when the
// clearing throws, the car keeps its completed waybill and the census takes it by that. Each car is read and
// written in one frame; scanPerFrame cars a frame. The 06:00 pass removes the marked cars that still have no waybill,
// with every rule a removal has (not owned, stopped, no locomotive coupled, no locomotive or tender).
func clearDelivered() {
    var prefix = cfg["tagPrefix"]
    var today = dayOf(world.gameTime)
    var perFrame = cfg["scanPerFrame"]
    var fresh = []
    var failed = 0
    var i = 0
    sliceStart = realtimeSinceStartup()
    for c in world.getCars(null) {
        i += 1
        if perFrame > 0 && i % perFrame == 0 {
            nextFrame()
        }
        try {
            var wb = c.waybill
            if wb != null {
                // Never the opening balance's car, which a short tagPrefix ("dv") would match: openingBalance
                // watches its completed waybill for the payment.
                if wb.completed && wb.tag != null && wb.tag.startsWith(prefix) && wb.tag != MONEY_TAG && !isEngine(c) &&
                   !kvBool(c.properties["owned"]) {
                    c.properties[KEY_DELIVERED] = today
                    c.waybill = null
                    clearedSincePass += 1
                }
            } else if c.properties[KEY_FOUND] != null && c.properties[KEY_FOUND_DAY] == null && foundLead(c) {
                fresh.add(c)
            }
        } catch error {
            // A car removed while the look waited a frame, or a game that refused the write.
            failed += 1
            if failed == 1 {
                log.info("\(PREFIX) couldn't clear a delivered car's waybill: \(error)")
            }
        }
    }
    // The same look keeps the list of found locomotives nobody has found yet up to date (one removed, say).
    foundCache = fresh
}

// ---- found locomotives and cars: parked around the map, one to a location, nobody's until a player finds one ----

// The fuel, coal and water loads a locomotive or tender may hold: emptied when foundLocos.emptyFuel is set.
let FUEL_LOADS = ["rr/diesel-fuel", "rr/coal", "rr/water"]
let SETTLE_SECONDS = 30.0   // s after its placement a found locomotive's speed doesn't count as a player moving it

// ---- what a save places: its own settings, and the plan they give ----

// The save's found settings, kept on the state industry (KEY_FOUND_CFG + include, partsCars, partsPerTown, coachSets,
// coachCars) the first time found cars are placed, so a later Config.json change neither adds nor takes away any
// found car on that save. include: the car ids joined by ","; "old" on a save that has found cars from before these
// were kept (one of the tables' oldIds, or a found coach set, on record): its found cars stay as they are and no
// found car is added. KEY_FOUND_CFG + "set" (true) marks them decided, so an empty list ("", which the game's store
// may not keep) never has a later load decide again; a save from before the flag counts as decided while its
// include is on record. {old, include, partsCars, partsPerTown, coachSets, coachCars}.
func foundSettings(props) {
    var k = KEY_FOUND_CFG
    var fl = tab["foundLocos"]
    if props["\(k)set"] == null && props["\(k)include"] == null {
        var old = false
        for id in fl["oldIds"] ?? [] {
            if props["\(KEY_FOUND_SPOT)\(id)"] != null {
                old = true
            }
        }
        for s in fl["coaches"] ?? [] {
            if !(s["owned"] ?? false) && props["\(KEY_FOUND_SPOT)\(s["id"])"] != null {
                old = true
            }
        }
        var fc = cfg["foundLocos"]
        if old {
            props["\(k)include"] = "old"
            log.info("\(PREFIX) found cars: this save has found cars from an earlier version; they stay as they are and no more are added")
        } else {
            props["\(k)include"] = fc["include"].join(",")
            props["\(k)partsCars"] = fc["partsCars"]
            props["\(k)partsPerTown"] = fc["partsPerTown"]
            props["\(k)coachSets"] = fc["coachSets"]
            props["\(k)coachCars"] = fc["coachCars"]
            props["\(k)fuel"] = fc["fuel"]
        }
        props["\(k)set"] = true
    }
    var inc = props["\(k)include"] ?? ""
    var out = {"old": inc == "old", "include": [], "partsCars": 0, "partsPerTown": 0, "coachSets": 0, "coachCars": 0,
               "fuel": false}
    if inc != "old" {
        // the museum's fuel cars: only on a save that decided its settings with this key (an earlier save gets none)
        out["fuel"] = kvBool(props["\(k)fuel"])
        if inc is String && inc.count > 0 {
            out["include"] = inc.split(",")
        }
        for n in ["partsCars", "partsPerTown", "coachSets", "coachCars"] {
            var v = props["\(k)\(n)"]
            if v is Integer || v is Float {
                out[n] = v
            }
        }
    }
    return out
}

func inList(a, x) {
    for y in a {
        if y == x {
            return true
        }
    }
    return false
}

// The coach set with n cars (at most its track's "most"): coaches, its last car (an observation car where the set
// has one) at the stub end, as the tables lay it.
func coachSet(s, n) {
    var k = math.max(1, math.min(n, s["most"] ?? s["cars"].count)) as Integer
    var out = {}
    for key in s.keys() {
        out[key] = s[key]
    }
    var cars = []
    var m = 0.0
    var cm = s["carMetres"] ?? {}
    for i in 0..<k {
        var c = s["coach"] ?? s["cars"][0]
        if i == k - 1 {
            c = s["last"] ?? s["cars"][s["cars"].count - 1]
        }
        cars.add(c)
        m += cm[c] ?? 0.0
    }
    out["cars"] = cars
    if m > 0.0 {
        out["metres"] = m
    }
    return out
}

func planTake(p, c, s, models) {
    var seen = (p["seen"][c] ?? 0) + 1
    p["seen"][c] = seen
    var id = c
    if seen > 1 {
        id = "\(c)#\(seen)"
    }
    var m = models[c]
    p["out"].add({"id": id, "car": c, "name": m["name"], "track": s["track"], "u": s["u"], "metres": m["metres"],
                  "paint": m["paint"], "tenderPaint": m["tenderPaint"], "plain": m["plain"],
                  "tenderPlain": m["tenderPlain"]})
    p["taken"][s["track"]] = true
    p["town"][s["town"]] = (p["town"][s["town"]] ?? 0) + 1
}

// The found cars this save places (cached for the load), as tools/tables/build.py found_plan lays them out for the
// tables' report: each location (tables foundLocos.spots) holds one thing. First each garage's stand-in on its stub
// when the list has it; then each model the list has, once each, the longest first; then each repeat; each on the
// free location that fits it (its "fits") in the town with the fewest so far, the tightest location first (rank).
// Then a parts car on each location left, by partsRank, at most partsPerTown a town and partsCars in all. Then the
// found coach sets, coachSets of them (in the tables' order) with coachCars cars each, then the museum's fuel pairs when fuel is set. A car id the tables don't
// know is logged and left out; a locomotive no free location fits too. Ids: the car's id, "<car>#2" for a second
// of it; "parts-<town>-<n>"; the coach sets' own.
func foundPlan(props) {
    if foundPlanCache != null {
        return foundPlanCache
    }
    var fl = tab["foundLocos"]
    if !(fl is Dictionary) || !(fl["spots"] is Array) || !(fl["models"] is Dictionary) || !(fl["tracks"] is Dictionary) {
        foundPlanCache = []
        return foundPlanCache
    }
    var fs = foundSettings(props)
    var models = fl["models"]
    var spots = fl["spots"]
    var p = {"taken": {}, "town": {}, "seen": {}, "out": []}
    var left = {}
    var order = []
    var unknown = []
    for c in fs["include"] {
        if !models.has(c) {
            unknown.add(c)
        } else {
            if !left.has(c) {
                left[c] = 0
                order.add(c)
            }
            left[c] = left[c] + 1
        }
    }
    for s in spots {
        var c = s["standIn"]
        if c != null && (left[c] ?? 0) > 0 && inList(s["fits"], c) {
            planTake(p, c, s, models)
            left[c] = left[c] - 1
        }
    }
    var firsts = []
    var again = []
    for c in order {
        var n = left[c]
        if n > 0 && !p["seen"].has(c) {
            firsts.add(c)
            n -= 1
        }
        for i in 0..<n {
            again.add(c)
        }
    }
    var noRoom = []
    for group in [firsts, again] {
        for c in group.sortedBy((x) => models[x]["rank"]) {
            var best = null
            var bestKey = 0
            for s in spots {
                if !p["taken"].has(s["track"]) && inList(s["fits"], c) {
                    var key = (p["town"][s["town"]] ?? 0) * 1000 + s["rank"]
                    if best == null || key < bestKey {
                        best = s
                        bestKey = key
                    }
                }
            }
            if best == null {
                noRoom.add(c)
            } else {
                planTake(p, c, best, models)
            }
        }
    }
    var pc = fl["parts"]
    var pt = {}
    var parts = 0
    if pc is Dictionary {
        for s in spots.sortedBy((x) => x["partsRank"]) {
            var t = pt[s["town"]] ?? 0
            if parts < fs["partsCars"] && t < fs["partsPerTown"] && !p["taken"].has(s["track"]) && inList(s["fits"], pc["car"]) {
                pt[s["town"]] = t + 1
                parts += 1
                p["taken"][s["track"]] = true
                p["out"].add({"id": "parts-\(s["town"])-\(t + 1)", "cars": [pc["car"]], "name": pc["name"],
                              "track": s["track"], "u": s["u"], "metres": pc["metres"], "scheme": pc["scheme"],
                              "paint": pc["paint"], "plain": pc["plain"], "load": pc["load"], "owned": false})
            }
        }
    }
    var sets = 0
    for s in fl["coaches"] ?? [] {
        if !(s["owned"] ?? false) && sets < fs["coachSets"] {
            sets += 1
            p["out"].add(coachSet(s, fs["coachCars"]))
        }
    }
    // the museum's fuel cars (foundLocos.fuel): a pair of coal hoppers and a pair of diesel tank cars, each on its
    // own museum stall, which no name board takes
    var fuelSets = 0
    if fs["fuel"] {
        for s in fl["fuel"] ?? [] {
            fuelSets += 1
            p["out"].add(s)
        }
    }
    if !fs["old"] {
        log.info("\(PREFIX) found cars this save: \(p["out"].count - parts - sets - fuelSets) locomotive(s), \(parts) parts car(s), \(sets) coach set(s), \(fuelSets) fuel car pair(s), on \(spots.count) locations")
    }
    if !unknown.isEmpty {
        log.warning("\(PREFIX) found locomotives: no base-game locomotive \(unknown.join(", ")) (foundLocos.include); left out")
    }
    if !noRoom.isEmpty {
        log.info("\(PREFIX) found locomotives: no free location fits \(noRoom.join(", ")); left out")
    }
    foundPlanCache = p["out"]
    return foundPlanCache
}

// Every found spot by id, for a car already placed: the plan's, each model's under its own id (an earlier version's
// found locomotive), the tables' oldSpots (the DE6 Slug's F7B, "shed") and every coach set.
func foundById(props) {
    var out = {}
    var fl = tab["foundLocos"]
    if !(fl is Dictionary) {
        return out
    }
    for c in (fl["models"] ?? {}).keys() {
        var m = fl["models"][c]
        out[c] = {"id": c, "car": c, "name": m["name"], "paint": m["paint"], "tenderPaint": m["tenderPaint"],
                  "plain": m["plain"], "tenderPlain": m["tenderPlain"]}
    }
    var olds = fl["oldSpots"] ?? {}
    for id in olds.keys() {
        var m = olds[id]
        out[id] = {"id": id, "car": m["car"], "name": m["name"], "paint": m["paint"], "tenderPaint": m["tenderPaint"],
                   "plain": m["plain"], "tenderPlain": m["tenderPlain"]}
    }
    for s in fl["coaches"] ?? [] {
        out[s["id"]] = s
    }
    for s in fl["fuel"] ?? [] {
        out[s["id"]] = s
    }
    for s in foundPlan(props) {
        out[s["id"]] = s
    }
    return out
}

// The museum's name boards (tables foundLocos.museumSigns, a pose beside each stall): one for each model of the
// save's list, in class and number order (signRank), posted through Signs.rl's reconcileWith under their own index
// (KEY_MUSEUM_SIGNS), so a board for a model the list no longer has goes. A save from an earlier version gets one for
// each model it has on record. More models than stalls: the rest get none, and the log says which.
func museumSigns(props, on) {
    var fl = tab["foundLocos"]
    if !(fl is Dictionary) || !(fl["museumSigns"] is Array) || !(fl["models"] is Dictionary) {
        return null
    }
    var models = fl["models"]
    var cars = []
    if on {
        var fs = foundSettings(props)
        if fs["old"] {
            for c in models.keys() {
                if props["\(KEY_FOUND_SPOT)\(c)"] != null || (c == "rr/ld-f7b" && props["\(KEY_FOUND_SPOT)shed"] != null) {
                    cars.add(c)
                }
            }
        } else {
            for c in fs["include"] {
                if models.has(c) && !inList(cars, c) {
                    cars.add(c)
                }
            }
        }
    }
    cars = cars.sortedBy((x) => models[x]["signRank"])
    var poses = fl["museumSigns"]
    var look = fl["museumSign"] ?? {}
    var boards = {}
    var none = []
    for i in 0..<cars.count {
        var m = models[cars[i]]
        if i >= poses.count {
            none.add(m["name"])
        } else {
            var q = poses[i]
            boards["dv:museum-\(q["stall"])"] = {"px": q["px"], "py": q["py"], "pz": q["pz"], "rx": q["rx"], "ry": q["ry"],
                                                "rz": q["rz"], "style": look["style"] ?? "tsr", "text": m["sign"],
                                                "color": look["color"] ?? "#F2F2F2", "tooltipTitle": m["name"],
                                                "tooltipText": "This stall is the museum's place for the found \(m["name"])."}
        }
    }
    if !none.isEmpty {
        log.info("\(PREFIX) museum signs: \(poses.count) stalls, no sign for \(none.join(", "))")
    }
    dvSigns.reconcileWith({"boards": boards, "pack": "\(tab["map"])/museum", "storeId": "signs",
                           "stateIndustry": tab["stateIndustry"], "indexKey": KEY_MUSEUM_SIGNS})
    return null
}

// Whether the car is one the found-car watch follows: a locomotive, or a car of a found set (coaches, parts cars), but
// no tender: it is found with its locomotive.
func foundLead(c) {
    var t = c.carType
    return c.isLocomotive || !(t is String && t.startsWith("L"))
}

// One spot a call, each spot not yet on record (KEY_FOUND_SPOT + its id) once a load; true once all are tried.
// A spot is recorded only when its locomotive is placed (or the game doesn't know the car), so a spot that was
// busy, or whose track this pack hasn't got, is tried again at the next load, and none is ever placed twice.
func foundStep(st, props) {
    if st["foundQueue"] == null {
        repaintFound(props)
        try {
            museumSigns(props, true)
        } catch error {
            log.error("\(PREFIX) museum signs: \(error)")
        }
        var q = []
        for s in foundPlan(props) {
            if props["\(KEY_FOUND_SPOT)\(s["id"])"] == null {
                q.add(s)
            }
        }
        st["foundQueue"] = q
        st["foundNext"] = 0
        st["foundTally"] = {"placed": 0, "busy": 0, "missing": 0, "failed": 0, "sets": 0}
    }
    var q = st["foundQueue"]
    var i = st["foundNext"]
    if i >= q.count {
        var t = st["foundTally"]
        if t["placed"] + t["busy"] + t["failed"] > 0 {
            log.info("\(PREFIX) found locomotives and cars: placed \(t["placed"] - t["sets"]) locomotive(s) and \(t["sets"]) set(s) of coaches or parts cars, \(t["busy"]) waiting for a clear track (tried again next load), \(t["failed"]) refused by the game, \(foundPlan(props).count - q.count) on record from before")
        }
        return true
    }
    st["foundNext"] = i + 1
    var r = placeFound(q[i], props)
    st["foundTally"][r] = st["foundTally"][r] + 1
    if r == "placed" && q[i]["cars"] != null {
        st["foundTally"]["sets"] = st["foundTally"]["sets"] + 1
    }
    return false
}

// "placed", "busy" (a car other than a found locomotive on the track, or in the game's way), "missing" (the track
// isn't on this map) or "failed" (placeTrain threw; a car the game doesn't know is recorded and never tried again).
// The track must be clear of every car but found locomotives from end to end, not just where the locomotive goes.
// What it places: the car, and for a steam locomotive the tender placeTrain adds. The record goes on first, then
// KEY_FOUND, the locomotive's handbrake with its independent brake released, condition, empty fuel and the paint (its
// railroad lettering blank), each on its own, so one the game refuses leaves the rest. Brakes: placeTrain parks a lone
// locomotive on its independent brake (TrainController.ApplyHandbrakesAsNeeded) and the tender on nothing; towed dead,
// an independent brake keeps that cylinder charged, and the Auto Engineer waits at "Charging brake line" while any
// car's cylinder is (AutoEngineer.StartMovement), so it goes off and the locomotive's handbrake holds it instead. The
// Auto Engineer won't start with a handbrake on ("1 handbrake applied") and doesn't release one: the player does, as
// for any parked car. The tender gets none, as placeTrain's own.
// No car is marked owned: the game lists only owned cars in the equipment window, and lookForFinds makes them the
// player's once found.
func placeFound(spot, props) {
    var t = tab["foundLocos"]["tracks"][spot["track"]]
    if !(t is Dictionary) {
        return "missing"
    }
    var raw = t["parts"]
    if raw == null {
        raw = [{"segment": t["segment"]}]
    }
    for r in raw {
        if world.track.getSegment(r["segment"]) == null {
            return "missing"
        }
    }
    var parts = partsOf(t)
    var metres = spot["metres"]
    var loc = locationOn(parts, spot["u"] + metres)
    if !trackBehind(loc, metres) {
        return "busy"
    }
    if !foundTrackClear(parts, t["length"]) || !stretchClear(loc, metres) {
        return "busy"
    }
    var cars = null
    var failure = null
    try {
        cars = world.placeTrain(loc, spot["cars"] ?? [spot["car"]])
    } catch error {
        failure = "\(error)"
    }
    if failure != null || cars == null || cars.isEmpty {
        failure = failure ?? "no cars placed"
        log.info("\(PREFIX) couldn't place the found \(spot["name"]) on \(t["name"]): \(failure)")
        if failure.contains("not found") {
            props["\(KEY_FOUND_SPOT)\(spot["id"])"] = "skipped: \(failure)"
        }
        return "failed"
    }
    // What placeTrain returns, and the rest of their coupled set: the tender it adds behind a steam locomotive
    // is in that set whether or not the list has it.
    var all = []
    var seen = {}
    for c in cars {
        if !seen.has(c.id) {
            seen[c.id] = true
            all.add(c)
        }
    }
    for c in cars[0].getCoupledCars() {
        if !seen.has(c.id) {
            seen[c.id] = true
            all.add(c)
        }
    }
    var ids = []
    for c in all {
        ids.add(c.id)
    }
    props["\(KEY_FOUND_SPOT)\(spot["id"])"] = ids.join(",")
    var refused = []
    for c in all {
        dressFound(c, spot, refused)
        if foundLead(c) {
            foundCache.add(c)
            foundPlacedAt[c.id] = world.frameTime
        }
    }
    if spot["cars"] != null {
        coachBrakes(cars, refused)
    }
    if !refused.isEmpty {
        log.info("\(PREFIX) found \(spot["name"]): the game refused \(refused.join("; "))")
    }
    return "placed"
}

// Whether the track has no car on it but found locomotives nobody has found yet, from end to end:
// world.carAtLocation every 1.5 m. One a player has found is theirs, and counts like any other car.
func foundTrackClear(parts, length) {
    var u = 0.0
    while u <= length {
        var c = world.carAtLocation(locationOn(parts, u), CLEAR_RADIUS)
        if c != null && (c.properties[KEY_FOUND] == null || c.properties[KEY_FOUND_DAY] != null) {
            return false
        }
        u += 1.5
    }
    return true
}

func dressFound(c, spot, refused) {
    var fc = cfg["foundLocos"]
    c.properties[KEY_FOUND] = spot["id"]
    if c.isLocomotive {
        try {
            c.properties["handbrake"] = true
        } catch error {
            refused.add("the handbrake (\(error))")
        }
        try {
            c.independentBrake = 0.0
        } catch error {
            refused.add("releasing the independent brake (\(error))")
        }
    }
    // A car of a found set (coaches, parts cars) stays as the game places it, ready to run: no condition written;
    // a parts car filled with its load (the set's load) to the car's capacity.
    if spot["cars"] != null {
        try {
            c.properties["style"] = coachStyle(c.properties["style"], spot)
        } catch error {
            refused.add("the paint (\(error))")
        }
        if spot["load"] != null {
            try {
                c.setLoadPercent(spot["load"], 1.0)
            } catch error {
                refused.add("\(spot["load"]) (\(error))")
            }
        }
        return null
    }
    try {
        c.properties["_condition"] = (fc["condition"] as Float) ?? 0.0
    } catch error {
        refused.add("the condition (\(error))")
    }
    if fc["emptyFuel"] {
        for id in FUEL_LOADS {
            try {
                if c.hasLoad(id) {
                    c.setLoadPercent(id, 0.0)
                }
            } catch error {
                refused.add("emptying \(id) (\(error))")
            }
        }
    }
    var paint = foundPaint(c, spot)
    if !paint.isEmpty {
        try {
            c.properties["style"] = paintedStyle(c.properties["style"], paint, c.carType, spot["car"])
        } catch error {
            refused.add("the paint (\(error))")
        }
    }
}

// The car's inline paint from its spot: the paint (tenderPaint for the tender) with the railroad lettering blanked
// (plain, tenderPlain: {"Decal.railroadName": {"text": ""}} and the like, from the tables, only on cars that have
// those decals). The game letters a decal naming the railroad with the player's railroad name and mark, which read as
// if the car were theirs already; claimFound drops the blank text. {} when the spot has neither.
func foundPaint(c, spot) {
    var paint = spot["paint"]
    var plain = spot["plain"]
    if !c.isLocomotive {
        paint = spot["tenderPaint"]
        plain = spot["tenderPlain"]
    }
    var out = {}
    if paint is Dictionary {
        for k in paint.keys() {
            out[k] = paint[k]
        }
    }
    if plain is Dictionary {
        for k in plain.keys() {
            var d = {}
            if out[k] is Dictionary {
                for p in out[k].keys() {
                    d[p] = out[k][p]
                }
            }
            for p in plain[k].keys() {
                d[p] = plain[k][p]
            }
            out[k] = d
        }
    }
    return out
}

// The spot's blank lettering for this car (plain or tenderPlain; a coach set's plain for each of its cars), or null.
func foundPlain(c, spot) {
    if c.isLocomotive || spot["cars"] != null {
        return spot["plain"]
    }
    return spot["tenderPlain"]
}

// The paint scheme each kind of found car gets, whatever placeTrain rolled: the base game's plain ALW schemes
// (car-styles). A diesel's own liveries carry a paint map ("image") that paints the body by zones, each zone its
// scheme's color, color1, color2 or color3, so the paint's color1 and color2 show only where the map has those
// zones (most of an F7, a sixth of a GP9 at best). ALW Diesel has no map: there every diesel's paint script (the F7s'
// rr/PaintMapRendererGroup, the GP9's and SD7's Instance.rl, the SW1's Main.rl) paints the body plain in
// Renderer.body's color, which its Customize panel calls Body; color1 and color2 do nothing (the DE6 shed's F7B
// came out ALW's near-black, window 7). ALW Steam is the only scheme a steam locomotive or tender has.
let FOUND_SCHEMES = {"LD": "rr/style-alw-diesel", "LS": "rr/style-alw-steam", "LT": "rr/style-alw-steam"}

// The trim a found diesel wears in the paint's color2 (its body color darkened), so it isn't one flat ALW colour:
// each diesel's own selectors its paint script or renderer groups colour apart from the body (the base game's
// rr/ld-* styles give them a near-black). Renderer.underframe is the frame, and the GP9's, SD7's and SW1's scripts
// paint their underbody from it; an F7's side skirts cover most of its frame. A car not listed gets the underframe.
let FOUND_TRIM = {"rr/ld-f7a": ["Renderer.underframe", "Renderer.sideSkirts"],
                  "rr/ld-f7b": ["Renderer.underframe", "Renderer.sideSkirts"]}

// The car's style property with the spot's paint over it: the plain scheme of its kind (FOUND_SCHEMES by car type;
// another kind keeps its own), and the inline overrides ("styles") the car had, the paint's over them. A diesel's
// Renderer.body color is the paint's color1 where the paint gives none, and its trim (FOUND_TRIM by carId) the
// paint's color2.
func paintedStyle(old, paint, carType, carId) {
    var out = {}
    var styles = {}
    if old is Dictionary {
        if old["id"] is String {
            out["id"] = old["id"]
        }
        if old["styles"] is Dictionary {
            for k in old["styles"].keys() {
                styles[k] = old["styles"][k]
            }
        }
    }
    for k in paint.keys() {
        styles[k] = paint[k]
    }
    var kind = ""
    if carType is String && carType.count >= 2 {
        kind = carType.substring(0, 2)
    }
    if FOUND_SCHEMES.has(kind) {
        out["id"] = FOUND_SCHEMES[kind]
    }
    var body = styles["Renderer.body"]
    if kind == "LD" && body is Dictionary && body["color"] == null && body["color1"] != null {
        var b = {}
        for k in body.keys() {
            b[k] = body[k]
        }
        b["color"] = body["color1"]
        styles["Renderer.body"] = b
    }
    if kind == "LD" && body is Dictionary && body["color2"] != null {
        var trim = ["Renderer.underframe"]
        if carId is String && FOUND_TRIM.has(carId) {
            trim = FOUND_TRIM[carId]
        }
        for sel in trim {
            styles[sel] = {"color": body["color2"]}
        }
    }
    out["styles"] = styles
    return out
}

// Whether a found car's style is short of what paintedStyle gives it: another scheme than FOUND_SCHEMES (placeFound
// kept the one placeTrain rolled before this release, and the DE6 shed's F7B came out near-black in ALW Diesel with
// only color1), a diesel with no Renderer.body color or no underframe trim, or lettering plain (the spot's blank
// lettering, or null) blanks that isn't blank (a save made before the lettering was blanked).
func stalePaint(style, kind, plain) {
    if !FOUND_SCHEMES.has(kind) {
        return false
    }
    if !(style is Dictionary) || style["id"] != FOUND_SCHEMES[kind] {
        return true
    }
    var styles = style["styles"]
    if plain is Dictionary {
        if !(styles is Dictionary) {
            return true
        }
        for k in plain.keys() {
            if !(styles[k] is Dictionary) || styles[k]["text"] != "" {
                return true
            }
        }
    }
    if kind != "LD" {
        return false
    }
    if !(styles is Dictionary) {
        return true
    }
    var body = styles["Renderer.body"]
    return !(body is Dictionary) || body["color"] == null || styles["Renderer.underframe"] == null
}

// Once a load, before placing: a found car nobody has found yet whose paint is stale (stalePaint) gets its spot's
// paint again, the way dressFound gives it. So a save made before this paint fix shows its found locomotives in their
// colours too, and their lettering blank. A found locomotive nobody has found yet with its independent brake on (a
// save from before it was released at placement) gets it released: towed dead, it holds the Auto Engineer at
// "Charging brake line".
// One look over the cars; a car the game refuses is counted and left. Says how many when there were any.
func repaintFound(props) {
    var spots = foundById(props)
    var n = 0
    var released = 0
    var refused = 0
    for c in world.getCars(null) {
        try {
            var spot = spots[c.properties[KEY_FOUND] ?? ""]
            if spot != null && c.properties[KEY_FOUND_DAY] == null {
                var kind = ""
                if c.carType is String && c.carType.count >= 2 {
                    kind = c.carType.substring(0, 2)
                }
                var style = c.properties["style"]
                var paint = foundPaint(c, spot)
                if !paint.isEmpty && stalePaint(style, kind, foundPlain(c, spot)) {
                    c.properties["style"] = paintedStyle(style, paint, c.carType, spot["car"])
                    n += 1
                }
                if c.isLocomotive && c.independentBrake > 0.001 {
                    c.independentBrake = 0.0
                    released += 1
                }
            }
        } catch error {
            refused += 1
        }
    }
    if n + released + refused > 0 {
        log.info("\(PREFIX) found locomotives: repainted \(n) car(s) still waiting to be found, released \(released) independent brake(s), \(refused) refused by the game")
    }
}

// Each poll: a found locomotive or coach set nobody has found yet becomes the player's when the host's player stands
// within findMetres of it (world.getPlayerPosition, the character's feet in game coordinates), has it or a car of
// its set selected or in the car inspector, has coupled any car to it that isn't itself waiting to be found (one of
// theirs, a found locomotive they restored, any other car), or has moved it (over 0.5 mph). A call that throws is
// not asked again this load (each throw costs a VM warning). Clients' players aren't seen: in multiplayer only the
// host's walking finds one by nearness.
// Whether the car is a found car nobody has found yet: a coupled one of these doesn't find another.
func waitingToBeFound(x) {
    return x.properties[KEY_FOUND] != null && x.properties[KEY_FOUND_DAY] == null && !kvBool(x.properties["owned"])
}

func lookForFinds(props) {
    var near = cfg["foundLocos"]["findMetres"]
    var pos = null
    if near > 0 && !foundOff.has("position") {
        try {
            pos = world.getPlayerPosition()
        } catch error {
            foundOff["position"] = true
        }
    }
    var picked = {}
    if !foundOff.has("selected") {
        try {
            var s = world.getSelectedCar()
            if s != null {
                picked[s.id] = true
            }
        } catch error {
            foundOff["selected"] = true
        }
    }
    if !foundOff.has("inspector") {
        try {
            var s = world.getInspectorCar()
            if s != null {
                picked[s.id] = true
            }
        } catch error {
            foundOff["inspector"] = true
        }
    }
    var left = []
    var claims = []
    for c in foundCache {
        var why = null
        var drop = false
        try {
            if c.properties[KEY_FOUND_DAY] != null {
                drop = true
            } else {
                for x in c.getCoupledCars() {
                    if picked.has(x.id) {
                        why = "selected"
                    } else if why == null && !waitingToBeFound(x) {
                        why = "coupled"
                    }
                }
                // A locomotive placed in the last SETTLE_SECONDS may still read some speed as it settles.
                var settled = world.frameTime - (foundPlacedAt[c.id] ?? -1000.0) > SETTLE_SECONDS
                if why == null && settled && math.abs(c.speedMph) > 0.5 {
                    why = "moved"
                }
                if why == null && pos != null {
                    var loc = c.locationFront
                    if loc != null && loc.position.distance(pos) <= near {
                        why = "near"
                    }
                }
            }
        } catch error {
            // Gone (removed by a player, say): dropped until the next refresh.
            drop = true
        }
        if drop {
            why = null
        } else if why == null {
            left.add(c)
        } else {
            claims.add([c, why])
        }
    }
    foundCache = left
    for cw in claims {
        claimFound(cw[0], cw[1], props)
    }
}

// The blanks tools/tables/build.py's plain_for may set (each name decal's text ""), for a claim whose spot is gone.
let FOUND_NAME_BLANKS = {"Decal.railroadName": {"text": ""}, "Decal.reportingMark": {"text": ""}}

// The style with the blank lettering dropped (each selector of plain whose text is still ""; a selector left with
// nothing goes), so the game letters the car with the player's railroad again. null when there is nothing to drop.
func namedStyle(style, plain) {
    if !(plain is Dictionary) || !(style is Dictionary) || !(style["styles"] is Dictionary) {
        return null
    }
    var styles = {}
    var dropped = 0
    for k in style["styles"].keys() {
        var v = style["styles"][k]
        if plain.has(k) && v is Dictionary && v["text"] == "" {
            var d = {}
            for p in v.keys() {
                if p != "text" {
                    d[p] = v[p]
                }
            }
            dropped += 1
            if !d.isEmpty {
                styles[k] = d
            }
        } else {
            styles[k] = v
        }
    }
    if dropped == 0 {
        return null
    }
    var out = {}
    for k in style.keys() {
        out[k] = style[k]
    }
    out["styles"] = styles
    return out
}

// Makes the found locomotive and its tender the player's: "owned" (so the equipment window lists them, and fuel
// and repairs take them) and KEY_FOUND_DAY. The cars placed with it are found by the ids its spot recorded, so a
// tender someone uncoupled goes with it.
func claimFound(c, why, props) {
    if c.properties[KEY_FOUND_DAY] != null {
        // a coach of a set claimed in this same look
        return null
    }
    var spot = c.properties[KEY_FOUND]
    var ids = {}
    ids[c.id] = true
    var rec = props["\(KEY_FOUND_SPOT)\(spot)"]
    if rec is String {
        for id in rec.split(",") {
            ids[id] = true
        }
    }
    var today = dayOf(world.gameTime)
    var spotRow = null
    if spot is String {
        spotRow = foundById(props)[spot]
    }
    // a set of cars (coaches, parts cars): its spot has cars (an old save's set whose spot is gone: by its id)
    var parts = spot is String && spot.startsWith("parts-")
    var fuel = spot is String && spot.startsWith("fuel-")
    var coach = (spotRow != null && spotRow["cars"] != null) || parts || fuel || (spot is String && spot.startsWith("coaches-"))
    var what = coach ? (parts ? "parts car" : (fuel ? "fuel car" : "coach")) : "locomotive"
    for x in world.getCars(null) {
        if ids.has(x.id) && x.properties[KEY_FOUND_DAY] == null {
            x.properties["owned"] = true
            x.properties[KEY_FOUND_DAY] = today
            // a spot gone from the tables (a later build moved it): drop the blanks of every name decal anyway
            var plain = FOUND_NAME_BLANKS
            if spotRow != null {
                plain = foundPlain(x, spotRow)
            }
            try {
                var named = namedStyle(x.properties["style"], plain)
                if named != null {
                    x.properties["style"] = named
                }
            } catch error {
                log.info("\(PREFIX) found \(what) \(x.name): couldn't letter it with the railroad's name: \(error)")
            }
        }
    }
    var how = {"near": "walked up to it", "selected": "selected it", "coupled": "coupled to it", "moved": "moved it"}
    if coach {
        var whats = what == "coach" ? "coaches" : what + "s"
        log.info("\(PREFIX) found \(whats): \(spot) (\(c.name)), the player \(how[why]); they're theirs now")
        // the cars its spot recorded: a coach set's count was the save's coachCars; a parts car is one (a pair in
        // a save from an earlier version)
        var n = ids.keys().count
        var name = parts ? "boxcars of repair parts" : (fuel ? "fuel cars" : "passenger cars")
        if spotRow != null && spotRow["name"] != null {
            name = spotRow["name"]
        }
        var said = "Found \(n) \(name). They're yours now, in the equipment list."
        if n == 1 {
            if parts {
                name = "boxcar of repair parts"
            }
            said = "Found a \(name). It's yours now, in the equipment list."
        }
        if !foundOff.has("say") {
            try {
                world.say(said)
            } catch error {
                foundOff["say"] = true
            }
        }
        return null
    }
    log.info("\(PREFIX) found locomotive: \(c.name) (\(spot)), the player \(how[why]); it's theirs now")
    var state = ""
    if cfg["foundLocos"]["emptyFuel"] {
        state = " No fuel."
    }
    if cfg["foundLocos"]["condition"] < 1.0 {
        state = "\(state) Needs repair."
    }
    if !foundOff.has("say") {
        try {
            world.say("Found a \(c.name). It's yours now, in the equipment list.\(state)")
        } catch error {
            foundOff["say"] = true
        }
    }
}

// ---- the opening balance, once, in a new Company game ----

// A new Company game on this map opens at $0: the game's start money comes with its own scene's setup, which a map
// pack hasn't got (the setup pays its start money as a Bank "Opening Balance" ledger line; on this map the game
// finds no setup, and Player.log says "Failed to find setup: ewh-steam"), and nothing a script can call moves money
// with a ledger line and the money display. So the opening balance comes the game's own way: one boxcar on the state
// industry's interchange track, waybilled to that interchange for the amount. The interchange pays any car waybilled
// to it on its track within 3 s: the stamp, the money display, a Freight line in the
// ledger, and the game's payment note. Then the car is removed. If the car is still there unpaid after MONEY_WAIT s
// (the industry not served, say), it is removed and, once the removal has worked, the money written straight in: the
// display shows it at the next payment or purchase, and the next load adds a "Balance Correction" line. If that
// removal throws, nothing is written and the car stays billed, for the game to pay or the next load to look at. The
// car is never removed while it moves or a locomotive is coupled to it (a player's train took it): it is looked at
// again MONEY_LOOK s later, and an unpaid one has nothing written until it is gone. A paid car that can't go yet, or
// whose removal throws, keeps its id (KEY_MONEY_CAR) beside the record and goes once it may, this load or a later
// one. If the car is gone before the payment was seen (a player removed it, or the interchange's daily serve took
// it), whether the game paid can't be told, as the balance moves with loans and purchases too: nothing is written,
// so it never pays twice, and that is recorded. So is an amount billed that isn't a number (a hand-edited save):
// nothing is written or billed again, and the car goes once it may. Once a save (KEY_MONEY on the state industry,
// beside the due time); a Sandbox game, a save with money at the first look, and openingBalance 0 get nothing.
// The amount is the one billed (KEY_MONEY_BILLED), not the setting, which a reload in between may have changed.
// The car is placed the way the first locomotive is (trackBehind, stretchClear), so a normal load doesn't throw.
// KEY_MONEY, the record: "paid <amount>", "paid <amount> (written)", "unknown <amount>: its car went before the
// payment was seen", "unknown: the amount billed was <value>", or "skipped: <why>".
let KEY_MONEY = "dv.openingBalance"
let KEY_MONEY_CAR = "dv.openingBalance.car"       // the billed car's id, until the car is gone
let KEY_MONEY_BILLED = "dv.openingBalance.billed" // the amount billed on it, until the payment
// Not under the default tagPrefix "dv:", so the refill never counts, bills or removes it; a tagPrefix it starts with
// ("dv", say) would take it for a refill car.
let MONEY_TAG = "dv-opening-balance"
let MONEY_CAR = "rr/xm-boxcar02"
let MONEY_WAIT = 30.0
let MONEY_TRIES = 3
let MONEY_LOOK = 10.0   // s between looks at a money car that was moving or coupled to a locomotive

// The game's mode from "_game" (0 Sandbox, 1 Company), registered on every map; the
// catch is for the unexpected.
func gameMode() {
    var mode = 0
    try {
        mode = world.getPropertyObject("_game")["mode"] ?? 0
    } catch error {
        mode = 0
    }
    return mode
}

func carWithId(id) {
    for c in world.getCars(null) {
        if c.id == id {
            return c
        }
    }
    return null
}

// {loc, name}: the middle of the tables' interchange's first span, clear of its ends and switches whichever way the
// car is laid back from it, and the interchange's name; or null when this map has no such interchange.
// getIndustryComponent throws for an id it doesn't know, so the id is looked up first.
func moneySpot() {
    var id = tab["interchange"]
    if !(id is String) || !world.ops.getAllInterchangeIds().contains(id) {
        return null
    }
    var comp = world.ops.getIndustryComponent(id)
    var spans = comp.trackSpans
    if spans.isEmpty {
        return null
    }
    return {"loc": spans[0].getLocationNormalized(0.5), "name": comp.name}
}

// Whole dollars with thousands separators, for the players: 10000 as "10,000". For n >= 0. The groups are cut from
// the Integer's digits, since Relay's floats are 32-bit: 999999999 / 1000.0 is 1000000. substring is (start, length).
func dollars(n) {
    var digits = "\(math.round(n) as Integer)"
    var i = digits.count % 3
    if i == 0 {
        i = 3
    }
    var text = digits.substring(0, i)
    while i < digits.count {
        text = "\(text),\(digits.substring(i, 3))"
        i += 3
    }
    return text
}

// True when done or not wanted, for this load; false to look again at the next poll.
func openingBalance(st, props) {
    if gameMode() != 1 {
        return true
    }
    if st["moneyLook"] != null && world.frameTime < st["moneyLook"] {
        return false   // the car was moving or coupled to a locomotive a moment ago
    }
    if props[KEY_MONEY] != null {
        // Recorded; a car still kept (it was moving, coupled to a locomotive, or its removal threw) goes now.
        if props[KEY_MONEY_CAR] == null {
            return true
        }
        return dropMoneyCar(st, props)
    }
    var carId = props[KEY_MONEY_CAR]
    if carId == null {
        var amount = cfg["openingBalance"]
        if amount <= 0 {
            return true
        }
        var before = world.getBalance()
        if before != 0.0 {
            // An older save, or one the game did pay: left as it is, for good, and nothing said.
            props[KEY_MONEY] = "skipped: the balance was \(before) at the first look"
            return true
        }
        return billOpening(st, props, amount)
    }
    var billed = props[KEY_MONEY_BILLED]
    if (!(billed is Integer) && !(billed is Float)) || billed < 0 || billed > 1000000000 {
        // Not a number billOpening wrote: what was billed can't be told, so nothing is written or billed again.
        props[KEY_MONEY] = "unknown: the amount billed was \(shown(billed))"
        props[KEY_MONEY_BILLED] = null
        log.warning("\(PREFIX) Starting money: couldn't read the amount billed in this save (\(shown(billed))). Not billing again.")
        return dropMoneyCar(st, props)
    }
    billed = math.round(billed) as Integer
    if st["moneySince"] == null {
        st["moneySince"] = world.frameTime   // loaded with the car waiting: its wait starts again
    }
    var car = carWithId(carId)
    if car == null {
        // Gone before it was seen paid: whether the game paid can't be told, so nothing is written, and the record
        // keeps it from being billed or written again.
        props[KEY_MONEY] = "unknown \(billed): its car went before the payment was seen"
        props[KEY_MONEY_CAR] = null
        props[KEY_MONEY_BILLED] = null
        log.info("\(PREFIX) Starting money: couldn't tell if the $\(dollars(billed)) was paid (the car went first). Not billing again.")
        return true
    }
    var wb = car.waybill
    if wb != null && wb.completed {
        // Paid: recorded now; the car goes when it may.
        props[KEY_MONEY] = "paid \(billed)"
        props[KEY_MONEY_BILLED] = null
        world.say("Starting money: $\(dollars(billed)). It shows up as an interchange delivery.")
        log.info("\(PREFIX) Starting money: \(props[KEY_MONEY])")
        return dropMoneyCar(st, props)
    }
    if world.frameTime - st["moneySince"] < MONEY_WAIT {
        return false
    }
    // Not paid: the car goes, then the money is written; nothing is written while it can't go.
    var free = moneyCarFree(st, car)
    if free == null {
        return true
    }
    if !free {
        return false
    }
    var removeError = null
    try {
        world.removeCars([car])
    } catch error {
        removeError = "\(error)"
    }
    if removeError != null {
        // Still billed on the interchange track: nothing is written and its keys stay, so the game pays it there (the
        // normal way) or the next load looks at it again. Either way it is paid once.
        log.warning("\(PREFIX) Starting money: the game didn't pay the waybill and \(car.name) couldn't be removed (\(removeError)); nothing written, the car stays billed, looking again at the next load")
        return true
    }
    world.getPropertyObject("_game")["balance"] = (math.round(world.getBalance()) as Integer) + billed
    props[KEY_MONEY] = "paid \(billed) (written)"
    props[KEY_MONEY_CAR] = null
    props[KEY_MONEY_BILLED] = null
    world.say("Starting money: $\(dollars(billed)), added to your balance. It shows after your next payment.")
    log.warning("\(PREFIX) Starting money: the game didn't pay the waybill; $\(dollars(billed)) written to the balance, shown at the next payment")
    log.info("\(PREFIX) Starting money: \(props[KEY_MONEY])")
    return true
}

// Whether the money car may be removed now: standing still and no locomotive coupled to it, the checks every removal
// makes. When it may not, it is looked at again MONEY_LOOK s later. Null when its coupled cars can't be read: one
// warning, and it is left until the next load.
func moneyCarFree(st, car) {
    var free = false
    var readError = null
    try {
        free = math.abs(car.speedMph) < 0.05 && !coupledToLocomotive(car, {})
    } catch error {
        readError = "\(error)"
    }
    if readError != null {
        log.warning("\(PREFIX) Starting money: couldn't read \(car.name)'s coupled cars (\(readError)); leaving it, looking again at the next load")
        return null
    }
    if !free {
        st["moneyLook"] = world.frameTime + MONEY_LOOK
    }
    return free
}

// The money car once the record is written (paid, or unknown): removed when it may be (moneyCarFree), then its id
// cleared. True when it is gone or this load gives up on it (its removal threw: the next load tries again); false to
// look again later.
func dropMoneyCar(st, props) {
    var car = carWithId(props[KEY_MONEY_CAR])
    if car == null {
        props[KEY_MONEY_CAR] = null
        return true
    }
    var free = moneyCarFree(st, car)
    if free == null {
        return true
    }
    if !free {
        return false
    }
    var removeError = null
    try {
        world.removeCars([car])
    } catch error {
        removeError = "\(error)"
    }
    if removeError != null {
        log.warning("\(PREFIX) Starting money: couldn't remove \(car.name) (\(removeError)); trying again at the next load")
        return true
    }
    props[KEY_MONEY_CAR] = null
    return true
}

// Places and bills the car; false while it waits for the payment or for its spot to clear, true when this load
// gives up. Each failure is one line; only a throw the checks can't foresee costs the VM's warning too.
func billOpening(st, props, amount) {
    var spot = moneySpot()
    if spot == null {
        log.warning("\(PREFIX) no starting money: this map has no interchange \(tab["interchange"]); rebuild the pack")
        return true
    }
    var loc = spot["loc"]
    var reach = consistMetres([MONEY_CAR])
    // What keeps the car off the spot this poll; the warning names the last poll's.
    var why = null
    if !trackBehind(loc, reach) {
        var need = math.floor(reach) as Integer
        if need < reach {
            need += 1
        }
        why = "the track behind the middle of \(spot["name"]) is shorter than the \(need) m its car needs, or runs through a switch lined against it"
    } else if world.carAtLocation(loc, 15.0) != null || !stretchClear(loc, reach) {
        why = "a car is in the way at the middle of \(spot["name"])"
    }
    if why != null {
        st["moneyTries"] = (st["moneyTries"] ?? 0) + 1
        if st["moneyTries"] >= MONEY_TRIES {
            log.warning("\(PREFIX) no starting money this load: \(why); trying again at the next load")
            return true
        }
        return false
    }
    var cars = null
    var failure = null
    try {
        cars = world.placeTrain(loc, [MONEY_CAR])
    } catch error {
        failure = "\(error)"
    }
    if failure != null || cars == null || cars.isEmpty {
        log.warning("\(PREFIX) no starting money this load: couldn't place its car at \(spot["name"]) (\(failure ?? "no cars placed")); trying again at the next load")
        return true
    }
    // Billed at once; if the bill throws, the car goes again, so no unbilled car is left behind.
    var billError = null
    try {
        cars[0].waybill = Waybill(world.gameTime, null, tab["interchange"], amount, false, MONEY_TAG, 0)
    } catch error {
        billError = "\(error)"
    }
    if billError != null {
        var gone = "removed"
        try {
            world.removeCars(cars)
        } catch error {
            gone = "NOT removed (\(error))"
        }
        log.warning("\(PREFIX) no starting money this load: couldn't bill \(cars[0].name) (\(billError)); the car was \(gone)")
        return true
    }
    props[KEY_MONEY_CAR] = cars[0].id
    props[KEY_MONEY_BILLED] = amount
    st["moneySince"] = world.frameTime
    log.info("\(PREFIX) Starting money: $\(dollars(amount)) billed on \(cars[0].name) at \(spot["name"])")
    return false
}

// Does nothing. Here for testing.
func testHook(event, data) {
    return null
}
