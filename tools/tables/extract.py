"""Read the two games' own definitions that the refill tables need, from the player's installs. Reads only.

    python -I tools/tables/extract.py          write <work>/tables/dv-cargo.json and rr-defs.json

<work> is DVRR_WORK, which build.py sets; run by hand without it, both go to tools/tables/data/. Neither ships:
each build reads them from the player's own installs.

dv-cargo.json   Derail Valley's 106 CargoType_v2 assets (resources.assets): id, enum value, mass per unit (kg; a DV
                car carries one unit), full damage price and the DV car types (TrainCarType_v2 ids) that may load it.
                Parsed with tools/extract/dvassets.py, as tools/extract/stations.py parses the stations: each
                asset's fields read in their stored order (dv_cargo).
rr-defs.json    Railroader 0.6.3's car definitions (StreamingAssets/AssetPacks/*/Definitions.json, kind Car, no
                locomotives or tenders; a passenger car's or boxcar's style classes too) and loads (AssetPacksCore/loads and AssetPacks/loads*/Definitions.json, kind
                Load): type, length, empty weight, load slots; units, density, car type filter. Also the locomotives
                and tenders (locos): type, length, base price, default tender, the style classes of their renderer
                groups and decals, fuel slots; for the found locomotives (tools/tables/build.py). And the paint
                schemes (kind CarStyle): the car types each is offered to and its selectors, for the found coaches.
Nothing is written into either game's folder; neither game is started. DV_DATA and RR_DATA override the paths.
"""
import glob, json, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "extract"))
from dvassets import R, data_dir, load  # noqa: E402  tools/extract/dvassets.py: field reader, DV_DATA, Unity reader
DATA = os.path.join(os.environ["DVRR_WORK"], "tables") if os.environ.get("DVRR_WORK") else os.path.join(HERE, "data")
DV = data_dir()
RR = os.environ.get("RR_DATA", r"C:/Program Files (x86)/Steam/steamapps/common/Railroader/Railroader_Data/StreamingAssets")
# The two asset classes, by MonoScript class name in globalgamemanagers.assets (their path ids there vary by DV build).
CARGO_CLASS, CARTYPE_CLASS = "CargoType_v2", "TrainCarType_v2"


def dv_cargo():
    scripts = {}
    for o in load(os.path.join(DV, "globalgamemanagers.assets")).objects:
        if o.type.name == 'MonoScript':
            n = o.read().m_ClassName
            if n in (CARGO_CLASS, CARTYPE_CLASS):
                scripts[o.path_id] = n
    if sorted(scripts.values()) != sorted([CARGO_CLASS, CARTYPE_CLASS]):
        raise SystemExit("DV's %s and %s scripts not found once each: is this the DV build the tools were made for?"
                         % (CARGO_CLASS, CARTYPE_CLASS))
    CARGO_SCRIPT = next(k for k, v in scripts.items() if v == CARGO_CLASS)
    CARTYPE_SCRIPT = next(k for k, v in scripts.items() if v == CARTYPE_CLASS)
    env = load(os.path.join(DV, "resources.assets"))
    sf = list(env.files.values())[0]
    ext = [os.path.basename(e.path).lower() for e in sf.externals]
    cargo, cartypes = [], {}
    for o in sf.objects.values():
        if o.type.name != 'MonoBehaviour':
            continue
        p = o.parse_monobehaviour_head().m_Script
        fn = 'resources.assets' if p.m_FileID == 0 else ext[p.m_FileID - 1]
        if fn != 'globalgamemanagers.assets' or p.m_PathID not in (CARGO_SCRIPT, CARTYPE_SCRIPT):
            continue
        r = R(o.get_raw_data()); r.pp(); r.bool(); r.pp(); r.s_()   # MonoBehaviour head and m_Name
        if p.m_PathID == CARTYPE_SCRIPT:
            cartypes[o.path_id] = r.s_()
            continue
        d = {"id": r.s_(), "v1": r.i()}
        r.s_(); r.s_(); r.pp(); r.pp()   # localization keys, icons
        d["massKg"] = round(r.f(), 1); d["fullDamagePrice"] = round(r.f(), 1); r.f(); r.f()
        r.arr(r.pp)                      # required job licenses

        def info():
            c = r.pp(); r.arr(r.pp); return c
        d["_cars"] = r.arr(info)
        cargo.append(d)
    for d in cargo:
        d["dvCarTypes"] = [cartypes.get(pid, "?%d" % pid) for _, pid in d.pop("_cars")]
    cargo.sort(key=lambda d: d["v1"])
    return {"about": "Derail Valley's CargoType_v2 assets, read from resources.assets by tools/tables/extract.py. "
                     "v1 is the CargoType enum value (the name stations.json uses comes from the enum); massKg is a "
                     "full DV car's load.", "cargo": cargo}


def rr_defs():
    cars, loads, styles = {}, {}, {}
    rr = glob.escape(RR)   # the folder's own name may hold [ ] * ?
    for f in sorted(glob.glob(rr + "/AssetPacks/*/Definitions.json")):
        with open(f, encoding="utf-8-sig") as fh:
            objs = json.load(fh).get("objects", [])
        for o in objs:
            d = o["definition"]
            if d.get("kind") == "Car" and d.get("carType", "")[:1] != "L":
                cars[o["identifier"]] = {
                    "name": o["metadata"]["name"], "type": d.get("carType"), "length": d.get("length"),
                    "weightEmptyLb": d.get("weightEmpty"),
                    "slots": [{"max": s.get("maximumCapacity"), "units": s.get("loadUnits"),
                               "required": s.get("requiredLoadIdentifier") or ""} for s in d.get("loadSlots", [])]}
                if d.get("carType", "")[:1] in ("P", "X"):
                    cars[o["identifier"]].update(style_classes(d))
            if d.get("kind") == "CarStyle":
                styles[o["identifier"]] = {"name": d.get("name"), "carTypeFilter": d.get("carTypeFilter"),
                                           "reportingMark": d.get("reportingMark"),
                                           "selectors": sorted((d.get("styles") or {}).keys())}
    locos = {}
    for f in sorted(glob.glob(rr + "/AssetPacks/*/Definitions.json")):
        with open(f, encoding="utf-8-sig") as fh:
            objs = json.load(fh).get("objects", [])
        for o in objs:
            d = o["definition"]
            if d.get("kind") in LOCO_KINDS or (d.get("kind") == "Car" and d.get("carType") == "LT"):
                locos[o["identifier"]] = loco_entry(o["metadata"]["name"], d)
    for f in [RR + "/AssetPacksCore/loads/Definitions.json"] + sorted(glob.glob(rr + "/AssetPacks/loads*/Definitions.json")):
        with open(f, encoding="utf-8-sig") as fh:
            objs = json.load(fh).get("objects", [])
        for o in objs:
            d = o["definition"]
            if d.get("kind") == "Load":
                loads[o["identifier"]] = {"name": o["metadata"]["name"], "units": d.get("units"),
                                          "density": d.get("density"), "carTypeFilter": d.get("carTypeFilter")}
    return {"about": "Railroader 0.6.3's car and load definitions, read from StreamingAssets by tools/tables/extract.py "
                     "(cars without locomotives and tenders; length is the body in m, a cut adds 1.0 m a car). locos: "
                     "the locomotives and tenders, for the found locomotives (tools/tables/build.py): type, length, "
                     "base price, the tender placeTrain adds (the lowest priority, or tenderIdentifier) and the style "
                     "classes of each renderer group and decal (space-separated), which a paint override must match, and "
                     "nameDecals: the classes of the decals that letter the railroad's name or reporting mark (a "
                     "decal naming no class takes railroadName or reportingMark, as the game does). A passenger car "
                     "(type P...) or boxcar (X...) has the same style classes, for the found coaches and parts cars. styles: the paint schemes "
                     "(kind CarStyle): name, the car types they are offered to, reporting mark, their selectors.",
            "cars": dict(sorted(cars.items())), "loads": dict(sorted(loads.items())), "locos": dict(sorted(locos.items())),
            "styles": dict(sorted(styles.items()))}


LOCO_KINDS = ("DieselLocomotive", "SteamLocomotive", "ArticulatedSteamLocomotive")


def _classes(text):
    """A style class list as the game splits it (CarStyle.SplitClasses: commas and white space)."""
    return [c for c in str(text or "").replace(",", " ").split() if c]


# A decal's class when it names none (DecalComponent.DefaultStyleClass), for the lettering that names the railroad.
NAME_CONTENT = {"RailroadName": "railroadName", "ReportingMark": "reportingMark"}


def style_classes(d):
    """The style classes of a car's renderer groups and decals, and of the decals that letter its railroad's name or
    reporting mark (nameDecals)."""
    comps = d.get("components") or {}
    renderer, decal, names = set(), set(), set()
    for c in (comps.values() if isinstance(comps, dict) else comps):
        if isinstance(c, dict) and c.get("kind") == "Decal" and c.get("content") in NAME_CONTENT:
            names.add(" ".join(_classes(c.get("styleClass"))) or NAME_CONTENT[c["content"]])
        if isinstance(c, dict) and "styleClass" in c:
            if c.get("kind") == "RendererGroup":
                renderer.add(" ".join(_classes(c["styleClass"])))
            elif c.get("kind") == "Decal":
                decal.add(" ".join(_classes(c["styleClass"])))
    return {"rendererGroups": sorted(renderer), "decals": sorted(decal), "nameDecals": sorted(names)}


def loco_entry(name, d):
    tender = d.get("tenderIdentifier") or None
    drawbar = 1.0
    if isinstance(d.get("tenders"), dict) and d["tenders"]:
        tender, t = min(d["tenders"].items(), key=lambda kv: (kv[1].get("priority", 0), kv[0]))
        drawbar = t.get("drawbarDistance", 1.0)
    return {"name": name, "type": d.get("carType"), "length": d.get("length"), "basePrice": d.get("basePrice"),
            "tender": tender, "drawbar": drawbar, **style_classes(d),
            "fuel": [s.get("requiredLoadIdentifier") for s in d.get("loadSlots", []) if s.get("requiredLoadIdentifier")]}


def main():
    os.makedirs(DATA, exist_ok=True)
    try:
        c = dv_cargo()
    except (AssertionError, KeyError, IndexError, ValueError, struct.error) as e:
        if os.environ.get("DVRR_DEBUG", "") not in ("", "0"):   # DVRR_DEBUG=1: the traceback too
            raise
        raise SystemExit("DV's data layout changed; this build can't read it (%s: %s)" % (type(e).__name__, e))
    with open(os.path.join(DATA, "dv-cargo.json"), "w", encoding="utf-8") as fh:
        json.dump(c, fh, indent=1)
    r = rr_defs()
    with open(os.path.join(DATA, "rr-defs.json"), "w", encoding="utf-8") as fh:
        json.dump(r, fh, indent=1)
    if os.environ.get("DVRR_QUIET") == "1":   # build.py, without --verbose
        print("  %d DV cargo types, %d Railroader cars, %d loads, %d locomotives and tenders"
              % (len(c["cargo"]), len(r["cars"]), len(r["loads"]), len(r["locos"])))
    else:
        print("dv cargo %d, rr cars %d, rr loads %d, rr locos %d" % (len(c["cargo"]), len(r["cars"]), len(r["loads"]),
                                                                     len(r["locos"])))


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    main()
