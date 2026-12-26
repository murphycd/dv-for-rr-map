// DV's speed boards on a DV pack map: posts and reconciles them through the game's own sign store on each load.
//
// Data: Scripts/Signs.json, written by tools/dvpack/gen.py: "boards" maps each key (dv:P<DV x>_<DV z> of the post)
// to the exact dictionary the store holds (px, py, pz in game coordinates, rx, ry, rz in degrees, style "tsr",
// text in mph, color); "pack" ("dv/<name>") is the pack's marker; "storeId" is "signs"; "stateIndustry" and
// "indexKey" name where the keys last posted are kept, so a board dropped from the data is removed.
// Two more kinds of key, posted the same way (tools/dvpack/signs.py makes them):
//   <board key>~a1: a bracket under a board beside a trestle: the same tsr prefab with no text, dark, laid flat
//     across the track under the board's foot, its far end in under the deck. (Pack 1.1.0 and older wrote ~p1, ~p2,
//     ...: bare posts carrying the post down to the ground. The index below removes those once.)
//   <board key>~r: a copy of a tunnel board outside the portal its trains come in by, so a lower limit is read in
//     daylight.
// A key is only ever a name here: nothing below reads its form.
// Which map: Scripts/Tables.json, the refill's tables in the same pack (mapVerdict below). Without it, or on any other
// map, it does nothing.
//
// Use: Main.rl imports it and calls reconcileSigns first on each world load, on the host. reconcileSigns tells the
// editor and the map, reads Scripts/Tables.json once, posts the boards on the pack's own map and hands back what it
// found ({editor, tab, verdict}), so Main.rl reads no file of its own before the map is known to be the pack's.
// tools/dvpack/gen.py ships this file beside Main.rl and refuses a Main.rl without the call.
//
// Game behaviour this relies on (Railroader 0.6.3):
//   world.getPropertyObject("signs"): the sign store, on every map; only the host writes it
//   a board is built for each key not starting "player:" when the key is added, never when its value changes, so a
//     changed board is written null first
//   the store is saved with the game, so a load finds last session's boards: each is compared and left alone when
//     unchanged
//   an industry's property object is registered under its id and saved
//   world.ops.getAllIndustryIds throws "Ops controller not found" on a map without one
// The index of posted keys is kept with the marker of the pack that wrote it (indexKey + ".pack"). A key the index
// lists is nulled only when the index carries this pack's own marker. An index under another pack's marker, or with
// none, is taken over without nulling anything: its boards stay, and the log line counts them.
//
// What a load reads and says, in this order:
//   in the editor (signsInEditor): no file is read and nothing is logged;
//   Scripts/Tables.json, on every other load. Relay's json module has only load, which throws for a missing or
//     broken file, and a script can't catch a native error unseen: the VM logs the warning "Script caught an error
//     raised by native code: ..." for each one caught, and a warning opens the player's Log window. So a pack
//     whose Tables.json doesn't load costs that one warning and one info line on every world load, whatever the
//     map, since without the tables the map can't be told. That is a broken pack: a complete one never throws here;
//   on another map: nothing more is read and this file logs nothing (Main.rl says why for a near miss);
//   Scripts/Signs.json, on the pack's own map only: if it doesn't load, the same VM warning and one info line.
// The other catches below are around calls that throw only when something is badly wrong (no "_game" object, no
// ops controller, no sign store); each such throw also costs the VM's warning.

from railroader import world
import math
import log
import json

let SIGNS_PREFIX = "[dv-signs]"
let SIGNS_FILE = "Scripts/Signs.json"
let SIGNS_TABLES_FILE = "Scripts/Tables.json"
let POSE_TOLERANCE = 0.01

// Main.rl also runs in the map and definition editors, and again after a pack reload there. Relay exposes no editor
// flag: neither world nor the "_game" keys carry a scene mode. Every editor session is a new Sandbox game named
// "Atlantic Railway", mark "ATL", so that identity is taken as the editor, before any file is read: no setting can
// turn the check off. A player's own Sandbox railroad named exactly so gets no boards and no refill; the console's
// /recharter gives it another name or mark. "_game" is registered on every map while a world is loaded, so the
// catch is for the unexpected; then this answers "not the editor", and the map check still has to pass.
func signsInEditor() {
    var g = null
    try {
        g = world.getPropertyObject("_game")
    } catch error {
        return false
    }
    var mode = g["mode"] ?? 0
    return mode == 0 && g["railroadName"] == "Atlantic Railway" && g["railroadMark"] == "ATL"
}

// ---- which map ----

// What is wrong with a Tables.json for telling its map and running the refill, or null: it must be a dictionary with
// the pack's map id in "map" (the marker), a "stateIndustry", "tracks" whose every entry names its "industry",
// "yards", "carLengths" (each a number of metres above 0: the refill divides by them), "miles" (yard -> yard -> a
// number, 0 or more: the pay), an "engineSpot" {segment, end, distance}, and "loaded" and "empty" lists of hauls
// {from, to, cars} between its yards.
func tablesProblem(tab) {
    if !(tab is Dictionary) {
        return "it is not a JSON object"
    }
    if !(tab["map"] is String) || tab["map"].count == 0 {
        return "it has no \"map\" marker"
    }
    if !(tab["stateIndustry"] is String) || tab["stateIndustry"].count == 0 {
        return "it has no \"stateIndustry\""
    }
    if !(tab["tracks"] is Dictionary) {
        return "it has no \"tracks\""
    }
    for cid in tab["tracks"].keys() {
        var t = tab["tracks"][cid]
        if !(t is Dictionary) || !(t["industry"] is String) {
            return "track \(cid) names no industry"
        }
    }
    if !(tab["yards"] is Dictionary) {
        return "it has no \"yards\""
    }
    if !(tab["carLengths"] is Dictionary) {
        return "it has no \"carLengths\""
    }
    for d in tab["carLengths"].keys() {
        var m = tab["carLengths"][d]
        if !(m is Integer || m is Float) || !(m > 0 && m < 1000) {
            return "the car length of \(d) is not a number of metres above 0 and under 1000"
        }
    }
    if !(tab["miles"] is Dictionary) {
        return "it has no \"miles\""
    }
    for a in tab["miles"].keys() {
        var row = tab["miles"][a]
        if !(row is Dictionary) {
            return "the miles from \(a) are not an object"
        }
        for b in row.keys() {
            var mi = row[b]
            if !(mi is Integer || mi is Float) || !(mi >= 0 && mi < 100000) {
                return "the miles from \(a) to \(b) are not a number of miles, 0 or more and under 100000"
            }
        }
    }
    var es = tab["engineSpot"]
    if !(es is Dictionary) || !(es["segment"] is String) || !(es["end"] is String) || !(es["distance"] is Integer || es["distance"] is Float) {
        return "it has no \"engineSpot\" with segment, end and distance"
    }
    for kind in ["loaded", "empty"] {
        if !(tab[kind] is Array) {
            return "it has no \"\(kind)\" list"
        }
        for j in tab[kind] {
            if !(j is Dictionary) || !(j["from"] is String) || !(j["to"] is String) || !tab["yards"].has(j["from"]) || !tab["yards"].has(j["to"]) || !(j["cars"] is Array) || j["cars"].isEmpty {
                return "a \"\(kind)\" haul lacks a known from, to or cars"
            }
        }
    }
    return null
}

// The ids of the industry family: the state industry's id up to its first "." ("I." for the DV packs), or every id
// when it has none.
func familyPrefix(id) {
    var i = id.indexOf(".")
    if i < 0 {
        return ""
    }
    return id.substring(0, i + 1)
}

// Whether the loaded map is the one this pack's tables were cut for. Relay exposes no map id, so the map is told by
// its industries: it is ours when it has the tables' state industry and every track's industry, and no other
// industry of the same family. Packs cut from
// one DV map share ids: a pack of a few yards has all its industries on the whole map, which has more of the family,
// and the whole map's are not all on the smaller one's; so each tells the other's map from its own, and a foreign
// map with an "I.HB" is not ours either. The tables' "map" (the pack's map id, written by tools/dvpack/gen.py) is
// required as the pack's marker and is named in the log. Never throws. Returns {ours, malformed, noOps, why, map,
// wanted, found, extra, extraIds}: extraIds holds the first 10 extra ids of the family.
export func mapVerdict(tab) {
    var v = {"ours": false, "malformed": false, "noOps": false, "why": "", "map": null,
             "wanted": 0, "found": 0, "extra": 0, "extraIds": []}
    var problem = null
    try {
        problem = tablesProblem(tab)
    } catch error {
        problem = "\(error)"
    }
    if problem != null {
        v["malformed"] = true
        v["why"] = "Scripts/Tables.json can't tell this pack's map: \(problem)"
        return v
    }
    v["map"] = tab["map"]
    var wanted = {}
    var n = 0
    wanted[tab["stateIndustry"]] = true
    n += 1
    for cid in tab["tracks"].keys() {
        var ind = tab["tracks"][cid]["industry"]
        if !wanted.has(ind) {
            wanted[ind] = true
            n += 1
        }
    }
    v["wanted"] = n
    // Throws only on a map without an ops controller, which no playable map is known to lack; nothing here can ask
    // first (every ops call goes through the same getter).
    var ids = null
    try {
        ids = world.ops.getAllIndustryIds()
    } catch error {
        v["noOps"] = true
        v["why"] = "this map's industries can't be read (\(error))"
        return v
    }
    var prefix = familyPrefix(tab["stateIndustry"])
    var found = 0
    var extra = 0
    for id in ids {
        if wanted.has(id) {
            found += 1
        } else if id.startsWith(prefix) {
            extra += 1
            if v["extraIds"].count < 10 {
                v["extraIds"].add(id)
            }
        }
    }
    v["found"] = found
    v["extra"] = extra
    v["ours"] = found == n && extra == 0
    if !v["ours"] {
        v["why"] = "not this pack's map (\(tab["map"])): \(found) of its \(n) industries here, \(extra) other \(prefix)* industries"
    }
    return v
}

// ---- boards ----

func sameBoard(cur, want) {
    if cur == null {
        return false
    }
    for k in ["style", "text", "color"] {
        if cur[k] != want[k] {
            return false
        }
    }
    for k in ["px", "py", "pz", "rx", "ry", "rz"] {
        var a = cur[k]
        if a == null {
            return false
        }
        if math.abs(a - want[k]) > POSE_TOLERANCE {
            return false
        }
    }
    return true
}

// One world load: tells the editor and the map, and on the pack's own map posts the boards. Returns what it found,
// for Main.rl: {editor, tab, verdict}. editor: the editor's identity, nothing read. verdict: mapVerdict's answer,
// or null when Scripts/Tables.json didn't load (said here, once). tab: the tables, on the pack's own map only; on
// any other map they are dropped here, so nothing of the pack stays in memory there. Never throws.
export func reconcileSigns() {
    var seen = {"editor": false, "tab": null, "verdict": null}
    if !world.isHost {
        return seen
    }
    if signsInEditor() {
        seen["editor"] = true
        return seen
    }
    var tab = null
    try {
        tab = json.load(SIGNS_TABLES_FILE)
    } catch error {
        // The one throw a broken pack costs on every map (see the header); the VM has logged its warning.
        log.info("\(SIGNS_PREFIX) idle: Scripts/Tables.json didn't load (\(error)), so this pack can't tell its map; rebuild it")
        return seen
    }
    var v = mapVerdict(tab)
    seen["verdict"] = v
    if !v["ours"] {
        // Main.rl says why, once; an unknown map stays silent.
        return seen
    }
    seen["tab"] = tab
    try {
        postBoards()
    } catch error {
        log.error("\(SIGNS_PREFIX) the boards failed: \(error)")
    }
    return seen
}

// Reads and checks Scripts/Signs.json and reconciles the boards. Only called on the pack's own map.
func postBoards() {
    var data = null
    try {
        data = json.load(SIGNS_FILE)
    } catch error {
        log.info("\(SIGNS_PREFIX) no boards: Scripts/Signs.json didn't load (\(error))")
        return null
    }
    var bad = null
    if !(data is Dictionary) {
        bad = "it is not a JSON object"
    } else if !(data["pack"] is String) || data["pack"].count == 0 {
        bad = "it has no \"pack\" marker"
    } else if !(data["boards"] is Dictionary) || !(data["storeId"] is String) || !(data["stateIndustry"] is String) || !(data["indexKey"] is String) {
        bad = "it lacks boards, storeId, stateIndustry or indexKey"
    }
    if bad != null {
        log.warning("\(SIGNS_PREFIX) idle: Scripts/Signs.json is malformed: \(bad); rebuild the pack")
        return null
    }
    reconcileWith(data)
}

// Posts data's boards and removes those the last index of this pack listed and the data no longer has. data is a
// checked Signs.json or any dictionary of its shape (exported for callers with boards of their own); the map is
// taken to be ours.
export func reconcileWith(data) {
    // Both objects are registered on the pack's own map (the sign store on every map, the industry's on a map that
    // has the industry, which mapVerdict has checked), so neither catch is taken in a normal run.
    var store = null
    try {
        store = world.getPropertyObject(data["storeId"])
    } catch error {
        log.warning("\(SIGNS_PREFIX) no sign store \(data["storeId"]): \(error)")
        return null
    }
    var props = null
    try {
        props = world.getPropertyObject(data["stateIndustry"])
    } catch error {
        props = null
    }
    var t0 = realtimeSinceStartup()
    var boards = data["boards"]
    var mark = data["pack"]
    var indexKey = data["indexKey"]
    var markKey = "\(indexKey).pack"
    var removed = 0
    var posted = 0
    var kept = 0
    var adopted = null
    var leftAlone = 0
    if props != null {
        var last = props[indexKey]
        var by = props[markKey]
        if last != null && last is String && last.count > 0 {
            if by == mark {
                for k in last.split(",") {
                    if !boards.has(k) && store[k] != null {
                        store[k] = null
                        removed += 1
                    }
                }
            } else {
                // Another pack's index, or one with no marker: its boards are left alone, and the index becomes
                // this pack's below.
                adopted = by ?? "an unknown pack"
                for k in last.split(",") {
                    if !boards.has(k) && store[k] != null {
                        leftAlone += 1
                    }
                }
            }
        }
    }
    var keys = []
    for k in boards.keys() {
        keys.add(k)
        var want = boards[k]
        var cur = store[k]
        if sameBoard(cur, want) {
            kept += 1
        } else {
            if cur != null {
                store[k] = null
            }
            store[k] = want
            posted += 1
        }
    }
    if props != null {
        props[indexKey] = keys.join(",")
        props[markKey] = mark
    }
    var ms = math.round((realtimeSinceStartup() - t0) * 1000.0) as Integer
    var note = ""
    if adopted != null {
        note = "; took over the index of \(adopted), left \(leftAlone) of its boards"
    }
    if props == null {
        note = "\(note); no index saved"
    }
    log.info("\(SIGNS_PREFIX) boards \(keys.count): posted \(posted), kept \(kept), removed \(removed), \(ms) ms (\(mark))\(note)")
}
