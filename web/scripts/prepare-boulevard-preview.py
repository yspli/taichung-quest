"""Pair the verified Boulevard cartridge with browser maps and an Old Station test save."""

import argparse
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image, ImageColor
from capture_sites import captures_from_registry, validate_named_bindings


WEB = Path(__file__).resolve().parents[1]
DATA = WEB / "src/data"
ART = WEB / "src/assets/boulevard"
EXTENDED_GYM_HALLS = {
    "green-museumbrary": "MAP_TAICHUNG_GREEN_MUSEUMBRARY_GYM",
    "baseball-stadium": "MAP_TAICHUNG_INTERCONTINENTAL_BALLPARK_GYM",
}

GEOMETRY_FIELDS = ("schemaVersion", "coordinateSystem", "world", "mapsByNativeKey", "markersById", "seams")
EXTRA_SIGHTS = {
    "tiger-city": ("Tiger City", "老虎城", "xitun", "Shopping centre", "購物中心"),
    "rainbow-village": ("Rainbow Village", "彩虹眷村", "nantun", "Painted village", "彩繪眷村"),
    "jingming-street": ("Jingming 1st Street", "精明一街", "west", "Shopping street", "購物商圈"),
    "city-hall": ("City Hall", "臺中市政府", "xitun", "Civic plaza", "市政廣場"),
}
INSTALLED_SIGHTS = {
    "yuanbao-temple": ("Yuanbao Temple", "元保宮", "north", "Temple", "廟宇"),
    "national-trade-center": ("National Trade Center", "NTC國家商貿中心", "xitun", "Office tower", "商辦大樓"),
    "ding-sheng-bhw": ("Ding Sheng BHW", "鼎盛BHW", "xitun", "Office tower", "商辦大樓"),
    "the-lin": ("The Lin", "林酒店", "xitun", "Hotel", "飯店"),
    "green-museumbrary": ("Green Museumbrary", "臺中綠美圖", "shuinan", "Museum and library", "美術館與圖書館"),
    "baseball-stadium": ("Intercontinental Ballpark", "洲際棒球場", "beitun", "Baseball stadium", "棒球場"),
    "folklore-park": ("Folk Museum at Folklore Park", "臺灣民俗文物館", "beitun", "Folk museum", "民俗館"),
}
NEIGHBORHOODS = {
    "fengjia": ("Fengjia", "逢甲", 72, 41),
    "centralpark": ("Shuinan", "水湳", 115, 19),
    "beitun": ("Beitun", "北屯", 218, 38),
    "north": ("North District", "北區", 342, 40),
    "xitun": ("Xitun", "西屯", 93, 114),
    "dadun": ("Dadun", "大墩", 170, 85),
    "west": ("West District", "西區", 236, 139),
    "oldcity": ("Old City", "舊城", 325, 134),
    "nantun": ("Nantun", "南屯", 90, 203),
}


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def native_registry(root):
    groups = read(root / "data/maps/map_groups.json")
    layouts = {layout["id"]: layout for layout in read(root / "data/layouts/layouts.json")["layouts"] if layout}
    group = groups["group_order"].index("gMapGroup_Taichung")
    registry = {}
    for number, name in enumerate(groups["gMapGroup_Taichung"]):
        source = read(root / "data/maps" / name / "map.json")
        layout = layouts[source["layout"]]
        registry[source["id"]] = dict(
            nativeKey=f"{group}:{number}", group=group, number=number, packedMapId=group << 8 | number,
            mapId=source["id"], nativeMapName=name, layoutId=source["layout"],
            width=layout["width"], height=layout["height"], registration="registered-source",
        )
    return registry


def projected_tile(point, widening):
    x, y = point
    if not widening:
        return [x, y]
    old_median = widening["oldMedian"]
    if y == old_median:
        y = widening["median"]
    elif y > old_median:
        y += widening["addedRows"]
    return [x, y]


def projected_rect(rect, widening):
    return projected_tile(rect[:2], widening) + projected_tile(rect[2:], widening)


def street_bands(plan, fill, origin, forecourt=None, widening=None):
    bands = []
    forecourt_applied = False

    def add(name, zh, rect, axis, street_id=None):
        x0, y0, x1, y1 = projected_rect(rect, widening)
        bounds = [x0 - origin[0], y0 - origin[1], x1 - origin[0], y1 - origin[1]]
        band = {"name": {"en": name, "zh": zh}, "bounds": bounds, "axis": axis}
        if street_id is not None:
            band["id"] = street_id
        bands.append(band)

    for street in plan["streets"]:
        if street["kind"] not in ("boulevard", "street", "lane"):
            continue
        en = "Taiwan Boulevard" if street["name"] == "Taiwan Blvd" else street["name"]
        for start, end, rect in zip(street["points"], street["points"][1:], street["rects"]):
            axis = "h" if start[1] == end[1] else "v"
            if street["id"] == "shizheng" and forecourt:
                left, top, right, bottom = rect
                cut_left, cut_top, cut_right, cut_bottom = forecourt
                require(not forecourt_applied and axis == "h" and
                        top == cut_top and bottom == cut_bottom and left < cut_left < cut_right < right,
                        "The compiled forecourt must cut the full width of a single Shizheng Road band.")
                add(en, street["zh"], (left, top, cut_left, bottom), axis, street["id"])
                add(en, street["zh"], (cut_right, top, right, bottom), axis, street["id"])
                forecourt_applied = True
            else:
                add(en, street["zh"], rect, axis, street["id"])
    for lane in fill["newLanes"]:
        if lane["zh"] and lane["direction"] in ("h", "v"):
            add(lane["name"], lane["zh"], lane["rect"], lane["direction"])
    require(not forecourt or forecourt_applied, "Missing Shizheng Road band for the compiled forecourt.")
    return bands


def apply_compiled_ground(world, areas):
    for area in areas:
        left, top, right, bottom = area["worldRect"]
        rows = area["rows"]
        require(len(rows) == bottom - top and all(len(row) == right - left for row in rows),
                f"Unexpected terrain dimensions at {area['worldRect']}.")
        for y, row in enumerate(rows, top):
            for x, ground in enumerate(row, left):
                world.put((x, y, x + 1, y + 1), ground)


def terrain_images(fill, plan, candidate, geometry, report):
    os.environ["FILL_RAW"] = "1"
    sys.path.insert(0, str(fill / "src"))
    import engine
    import events

    widening = report.get("cityHallBoulevard")
    width, height = geometry["world"]["width"], geometry["world"]["height"]
    origin = plan["world"]["box"][:2]
    tower_block = report.get("xitunTowerBlock", {})
    forecourt = tower_block.get("forecourt")
    if widening:
        ground = widening["radarGround"]
        rows = ground["rows"]
        require(ground["worldRect"] == [*origin, origin[0] + width, origin[1] + height]
                and len(rows) == height and all(len(row) == width for row in rows),
                "The widened terrain must cover the exact compiled world.")
        terrain_at = lambda x, y: rows[y - origin[1]][x - origin[0]]
    else:
        world = events.build()
        for site in report.get("northXitun", {}).get("sites", []):
            world.put(site["block"], site["ground"])
            for ground_rect in site.get("groundRects", []):
                world.put(ground_rect["rect"], ground_rect["ground"])
        if forecourt:
            areas = tower_block.get("radarGround", [])
            require(len(areas) == 3 and {tuple(area["worldRect"]) for area in areas} ==
                    {tuple(tower_block[key]) for key in ("oldLot", "towerLot", "forecourt")},
                    "The Xitun radar ground must cover both swapped blocks and the forecourt.")
            apply_compiled_ground(world, areas)
        elif paving := tower_block.get("paving"):
            world.put(paving, "p")
        apply_compiled_ground(world, report.get("xitunFrontageCleanup", {}).get("radarGround", []))
        apply_compiled_ground(world, report.get("yuanbaoTemple", {}).get("ground", []))
        for x, y in report.get("alleyPaving", {}).get("mergedSurfaceJoins", []):
            world.put((x, y, x + 1, y + 1), "z")
        apply_compiled_ground(world, report.get("fengjiaSouthEntrance", {}).get("radarGround", []))
        terrain_at = world.at
    ink = {
        "outside": "#334945", "arterial": "#445b54", "street": "#636f63", "alley": "#879783",
        "path": "#e7e6d0", "land": "#c7d1b9", "park": "#b1c6a1", "block": "#a4b595", "water": "#81abb9",
    }
    image = Image.new("RGB", (width + 4, height + 4), ink["outside"])
    highway_rects = [projected_rect(edge["rect"], widening) for edge in plan["edges"] if edge["kind"] == "highway"]
    highway = {(x, y) for left, top, right, bottom in highway_rects
               for x in range(left, right) for y in range(top, bottom)}
    named_streets = {(x + origin[0], y + origin[1]) for band in geometry["world"]["streetBands"]
                     for x in range(band["bounds"][0], band["bounds"][2])
                     for y in range(band["bounds"][1], band["bounds"][3])}
    # The report applies the cartridge's collision and boundary corrections.
    walkable_by_tile = {}
    for entry in report["maps"]:
        left, top, _, _ = entry["worldRect"]
        for dy, row in enumerate(entry["localWalkable"]):
            for dx, walkable in enumerate(row):
                walkable_by_tile[left + dx, top + dy] = walkable == "1"
    colors = {key: ImageColor.getrgb(value) for key, value in ink.items()}
    pavilion_tiles = {tuple(projected_tile((x, y), widening))
                      for left, top, right, bottom in report.get("pavilionDeck", {}).values()
                      for x in range(left, right) for y in range(top, bottom)}
    # Huimin's paths and the forecourt use path ink; other paving stays land.
    huimin_path_tiles = {tuple(projected_tile((x, y), widening))
                         for site in report.get("northXitun", {}).get("sites", [])
                         if site["id"] == "huimin-park"
                         for ground_rect in site.get("groundRects", []) if ground_rect["ground"] == "p"
                         for x in range(ground_rect["rect"][0], ground_rect["rect"][2])
                         for y in range(ground_rect["rect"][1], ground_rect["rect"][3])}
    if forecourt:
        forecourt = projected_rect(forecourt, widening)
    for row in range(height):
        for col in range(width):
            tile = col + origin[0], row + origin[1]
            ground = terrain_at(*tile)
            walkable = walkable_by_tile.get(tile)
            on_forecourt = (forecourt and forecourt[0] <= tile[0] < forecourt[2]
                            and forecourt[1] <= tile[1] < forecourt[3])
            if walkable and (tile in pavilion_tiles or ground in "aW=qkK"
                             or ground == "p" and (tile in huimin_path_tiles or on_forecourt)):
                kind = "path"
            elif ground == "~":
                kind = "water"
            elif walkable is None or ground in "HRX" or tile in highway:
                kind = "outside"
            elif walkable and ground in engine.ROAD:
                kind = "arterial" if tile in named_streets else "street"
            elif walkable and ground == "z":
                kind = "alley"
            elif ground in "PGoWwghvf":
                kind = "park"
            else:
                kind = "land" if walkable else "block"
            image.putpixel((col + 2, row + 2), colors[kind])
    ART.mkdir(parents=True, exist_ok=True)
    image.save(ART / "radar.png", optimize=True)
    overview = Image.open(candidate / "city-overview.png")
    require(overview.width * height == overview.height * width, "The city image has the wrong geometry.")
    overview.save(ART / "city.webp", lossless=True, method=6, quality=100)


def expansion_leaders(native):
    leaders = read(DATA / "expansion-gym-leaders.json")["gyms"]
    trainers = (native / "src/data/trainers.h").read_text()
    parties = (native / "src/data/trainer_parties.h").read_text()
    for place, leader in leaders.items():
        trainer = re.search(rf"\[{leader['trainer']}\] = \{{(.*?)\n    \}},", trainers, re.S)
        party = re.search(rf"{leader['party']}\[\] = \{{(.*?)\n\}};", parties, re.S)
        artist = leader["art"]
        portrait = WEB / "src/assets/leaders/portraits" / f"{artist}.webp"
        native_art = native / "graphics/taichung/characters" / artist
        require(trainer and leader["party"] in trainer[1] and party
                and re.findall(r"\.species = SPECIES_([A-Z_]+)", party[1]) == leader["species"],
                f"The website's {place} team differs from the native party.")
        require(f"TRAINER_PIC_TAICHUNG_{artist.upper()}" in trainer[1]
                and portrait.is_file() and digest(portrait) == leader["portraitSha256"]
                and digest(native_art / "battle.png") == leader["nativePortraitSha256"]
                and digest(native_art / "battle.pal") == leader["nativePortraitPaletteSha256"],
                f"The reviewed {place} portrait does not match its native trainer.")
        for species, expected in leader["iconSha256"].items():
            name = species.lower()
            icon = WEB / "src/assets/pokemon/icon" / f"{name}.png"
            require(digest(icon) == expected == digest(native / "graphics/pokemon" / name / "icon.png"),
                    f"The {species} website icon does not match native source.")
    return leaders


def export_expansion_badges(path, presentation, metadata, places):
    output_file = DATA / "badge-display.json"
    output = read(output_file)
    prior = output["badges"][:10]
    native_badges = presentation["badges"]
    require(len(prior) == 10, "The original ten browser badges are required.")
    for record, native in zip(prior, native_badges[:10]):
        require(record["landmarkId"] == native["landmarkId"] and record["svgSha256"] == native["sha256"]["svg"],
                "The first ten badge assets and slots must match the original browser designs.")
    appended = []
    for native in native_badges[10:]:
        place = places[native["landmarkId"]]
        art = WEB / "src/assets/badges/masters-v1" / f"{place['id']}.svg"
        require(digest(art) == native["sha256"]["svg"], f"The web badge art differs for {place['id']}.")
        appended.append(dict(gymIndex=native["gymIndex"], completionBit=native["completionBit"],
                             landmarkId=place["id"], badgeId=native["badgeId"],
                             name=dict(en=place["badgeNameEn"], zh=place["badgeNameZh"]),
                             landmark=dict(en=place["shortNameEn"], zh=place["shortNameZh"]),
                             svgSha256=digest(art)))
    output.update(assetSetId=presentation["assetSetId"], sourceCommit=metadata["sourceCommit"],
                  sourceManifestSha256=digest(path), badges=prior + appended)
    write(output_file, output)


def landmark_facades(native, fill, report, extras):
    approved = native / "tools/taichung/boulevard_city/landmark-art"
    kit = fill / "kit/sprites"
    catalog = read(DATA / "landmarks.json") + read(DATA / "sights.json") + extras
    facades = {}
    for place in catalog:
        landmark = place["id"]
        filename = f"{landmark}.png"
        fengjia_arch = landmark == "fengjia-night-market" and report.get("fengjiaSouthEntrance")
        sprite = "fengjia-aligned-market" if fengjia_arch and fengjia_arch.get("visualLayers") else landmark
        source = approved / f"{sprite}.png"
        if not source.is_file():
            source = kit / f"{sprite}.png"
        require(source.is_file() and digest(source) == report["spriteSha256"].get(sprite),
                f"{landmark} art does not match the compiled Boulevard report.")
        if landmark == "shen-ji-new-village":
            # Its landing card is a separately approved view of the courtyard.
            require((WEB / "src/assets/landmarks/isolated" / filename).is_file(),
                    "The approved Shen Ji landing card is missing.")
            continue
        if landmark in {"calligraphy-greenway", "yuanbao-temple"} or fengjia_arch:
            source = WEB / "src/assets/landmarks/reviewed" / f"{landmark}-4x.png"
        with Image.open(source) as sprite:
            image = sprite.convert("RGBA")
        bounds = image.getchannel("A").getbbox()
        require(bounds, f"{landmark} facade has no visible pixels.")
        facade = image.crop(bounds)
        if fengjia_arch:
            facade = facade.resize((facade.width // 2, facade.height // 2), Image.Resampling.LANCZOS)
        facades[filename] = facade
    directory = WEB / "src/assets/landmarks/isolated"
    directory.mkdir(parents=True, exist_ok=True)
    for filename, image in facades.items():
        image.save(directory / filename, optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native", type=Path)
    parser.add_argument("fill", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("rom_dir", type=Path)
    parser.add_argument("nm", type=Path)
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args()
    candidate = args.candidate or args.fill / "out/native-city-codex"
    report = read(candidate / "build-report.json")
    metadata = read(args.rom_dir / "build.json")
    badge_manifest = args.native / "data/taichung/story-confucius/badge-display-manifest-v1.json"
    presentation = read(badge_manifest) if "badgeBridge" in metadata and badge_manifest.is_file() else None
    badges = presentation["badges"] if presentation else []
    gym_ids = [badge["landmarkId"] for badge in badges]
    extended_gyms = {}
    leaders = {}
    if len(badges) == 12:
        require(gym_ids[10:] == list(EXTENDED_GYM_HALLS), "The two appended gym slots are out of order.")
        extended_gyms = {badge["landmarkId"]: badge for badge in badges[10:]}
        leaders = expansion_leaders(args.native)
    raw_path = args.fill / "out/fill-raw.json"
    require(digest(raw_path) == report["sourceSha256"]["fill"]
            and digest(args.fill / "out/mapbook.json") == report["sourceSha256"]["mapBook"],
            "The raw design differs from the compiled Boulevard report.")
    raw = read(raw_path)
    plan = read(args.plan)
    widening = report.get("cityHallBoulevard")
    x0, y0, x1, y1 = widening["radarGround"]["worldRect"] if widening else plan["world"]["box"]
    width, height = x1 - x0, y1 - y0

    def normalize(point):
        return [point[0] - x0, point[1] - y0]

    def map_at(point):
        x, y = point
        matches = [entry for entry in exteriors.values()
                   if entry["worldRect"][0] <= x < entry["worldRect"][2]
                   and entry["worldRect"][1] <= y < entry["worldRect"][3]]
        require(len(matches) == 1, f"No unique exterior at {point}.")
        return matches[0]

    registry = native_registry(args.native)
    exteriors = {}
    for item in report["maps"]:
        entry = registry[item["nativeId"]]
        left, top, right, bottom = item["worldRect"]
        require((entry["number"], entry["width"], entry["height"]) == (item["number"], right - left, bottom - top),
                f"The current registration differs for {entry['mapId']}.")
        origin = normalize([left, top])
        en, zh, _, _ = NEIGHBORHOODS[item["district"]]
        exteriors[entry["mapId"]] = {**entry, "kind": "exterior", "projection": "local-plus-world-origin",
                                     "districtName": {"en": en, "zh": zh},
                                     "worldOrigin": origin, "worldRect": origin + normalize([right, bottom])}
        if split := item.get("districtBefore"):
            split_en, split_zh, _, _ = NEIGHBORHOODS[split["district"]]
            exteriors[entry["mapId"]]["districtBefore"] = {
                "y": split["y"] - y0, "name": {"en": split_en, "zh": split_zh},
            }

    places = {place["id"]: place for place in read(DATA / "landmarks.json") + read(DATA / "sights.json")}
    plan_districts = {district["id"]: district for district in plan["districts"]}
    installed = {entry["id"]: entry for entry in report.get("installedLandmarks", [])}
    captures = captures_from_registry(read(args.native / "data/taichung/encounters/sites.json"))
    yuanbao = report.get("yuanbaoTemple")
    require(bool(yuanbao) == ("yuanbao-temple" in captures),
            "The Yuanbao Temple placement and encounter registry must be paired.")
    if yuanbao:
        require(yuanbao["id"] == "yuanbao-temple", "The compiled Yuanbao Temple landmark ID differs.")
        installed["yuanbao-temple"] = yuanbao
    named_bindings_path = args.native / "data/taichung/named-xitun-bindings/anchors.json"
    named_bindings = read(named_bindings_path) if named_bindings_path.is_file() else None
    if named_bindings:
        validate_named_bindings(named_bindings, captures)
        for site in named_bindings["sites"]:
            game = site["game"]
            installed[site["id"]] = {"id": site["id"], "worldRect": game["authoredWorldRect"],
                                     "signTile": game["authoredWorldInteraction"]}
            if widening:
                for key in ("authoredWorldInteraction", "existingGuideInteraction"):
                    if key in game:
                        game[key] = projected_tile(game[key], widening)
                parent = map_at(normalize(game["authoredWorldInteraction"]))
                ox, oy = parent["worldOrigin"]
                ix, iy = normalize(game["authoredWorldInteraction"])
                game["nativeKey"] = parent["nativeKey"]
                game["localInteraction"] = [ix - ox, iy - oy]
    sight_specs = EXTRA_SIGHTS | {place: INSTALLED_SIGHTS[place] for place in installed if place in INSTALLED_SIGHTS}
    require(set(installed) <= places.keys() | sight_specs.keys(),
            "An installed landmark has no website catalog entry.")
    sight_copy = read(DATA / "boulevard-sight-copy.json")
    short_names = {"baseball-stadium": ("Ballpark", "洲際棒球場"), "folklore-park": ("Folk Museum", "民俗公園")}
    extras = []
    for place, (en, zh, district_id, category, category_zh) in sight_specs.items():
        district = plan_districts[district_id]
        short_en, short_zh = short_names.get(place, (en, zh))
        row = {"id": place, "nameEn": en, "nameZh": zh, "shortNameEn": short_en, "shortNameZh": short_zh,
               "minimapNameEn": short_en, "minimapNameZh": short_zh, "districtId": district_id,
               "districtEn": district["name"], "districtZh": district["zh"],
               "category": category, "categoryZh": category_zh,
               "kind": "sight", "gymStatus": "not-a-gym", "playable": place in installed or place in captures,
               **sight_copy[place]}
        if place in extended_gyms:
            name = extended_gyms[place]["name"]
            require(all(isinstance(name.get(locale), str) and name[locale] for locale in ("en", "zh-TW")),
                    f"The gym badge name for {place} must be bilingual.")
            leader = leaders[place]["leader"]
            row.update(kind="gym", gymStatus="playable", badgeNameEn=name["en"], badgeNameZh=name["zh-TW"],
                       gymPresentation=True, gymLeaderEn=leader["en"], gymLeaderZh=leader["zh"],
                       landmarkHallRef=EXTENDED_GYM_HALLS[place])
        extras.append(row)
        places[place] = row
    places["guest-house"] = {"nameEn": "Guest house", "nameZh": "旅宿", "kind": "visit"}
    events = {}
    for event in raw["events"]["list"]:
        place = event.get("place")
        if place in places and event["tile"] and (
            place not in events or event["type"] == "door" and events[place]["type"] != "door"
        ):
            events[place] = {**event, "tile": projected_tile(event["tile"], widening)}
    for place, entry in installed.items():
        events[place] = {"type": "sign", "tile": projected_tile(entry["signTile"], widening)}
    # Current registered doors own hall locations. The original design's events
    # predate the Confucius room and must not keep its old outdoor-only anchor.
    native_exteriors = {parent["nativeKey"]: read(args.native / "data/maps" / parent["nativeMapName"] / "map.json")
                        for parent in exteriors.values()}
    for place, special in places.items():
        hall = special.get("landmarkHallRef")
        if not hall:
            continue
        require(hall in registry, f"The website hall for {place} is not registered.")
        doors = []
        for parent in exteriors.values():
            ox, oy = parent["worldOrigin"]
            for warp in native_exteriors[parent["nativeKey"]]["warp_events"]:
                if warp["dest_map"] == hall:
                    doors.append({"type": "door", "destMap": hall,
                                  "tile": [x0 + ox + warp["x"], y0 + oy + warp["y"]]})
        require(doors, f"No active exterior door enters the registered hall for {place}.")
        # Adjacent paired entrance mats have one deterministic western anchor.
        doors.sort(key=lambda door: (door["tile"][1], door["tile"][0]))
        require(len({map_at(normalize(door["tile"]))["nativeKey"] for door in doors}) == 1,
                f"Multiple exteriors enter the hall for {place}.")
        events[place] = doors[0]

    # A capture can be read from either a sign or a local guide. Derive these
    # anchors from current native objects, including relocated Lapras/Alakazam,
    # the starters and Xitun sites, instead of design-era marker coordinates.
    capture_bindings = {site["currentBinding"]: place for place, site in captures.items()}
    located = set()
    capture_anchors = {}
    for parent in exteriors.values():
        native = native_exteriors[parent["nativeKey"]]
        ox, oy = parent["worldOrigin"]
        for event in [*native["bg_events"], *native["object_events"]]:
            if event.get("script") not in capture_bindings:
                continue
            place = capture_bindings[event["script"]]
            require(place in places, f"The native encounter {place} has no website catalog entry.")
            # The Lin keeps its original guide beside the new visible post.
            # Only the explicitly registered companion is secondary; all other
            # duplicate encounter bindings still fail below.
            binding = next((site["game"] for site in (named_bindings or {}).get("sites", [])
                            if site["id"] == place), {})
            world = [x0 + ox + event["x"], y0 + oy + event["y"]]
            if event in native["object_events"] and world == binding.get("existingGuideInteraction"):
                require(binding.get("kind") == "sign" and any(
                    sign.get("script") == event["script"] and
                    [x0 + ox + sign["x"], y0 + oy + sign["y"]] == binding["authoredWorldInteraction"]
                    for sign in native["bg_events"]),
                    f"The preserved guide for {place} has no registered visible sign.")
                continue
            require(place not in located, f"Multiple active exterior capture interactions for {place}.")
            if binding:
                require(world == binding["authoredWorldInteraction"] and
                        parent["nativeKey"] == binding["nativeKey"] and
                        [event["x"], event["y"]] == binding["localInteraction"],
                        f"The compiled interaction disagrees with the named anchor for {place}.")
            located.add(place)
            tile = world
            capture_anchors[place] = {"script": event["script"], "world": normalize(tile),
                                      "nativeKey": parent["nativeKey"], "local": [event["x"], event["y"]]}
            # Preserve a visitor hall's actual door projection when its outdoor
            # encounter stands nearby. Both anchors remain in the export.
            if events.get(place, {}).get("type") != "door":
                events[place] = {"type": "sign", "tile": tile}
    required_exterior_captures = (captures.keys() & sight_specs.keys()) | {
        place for place, site in captures.items() if site["stableSiteId"] in (3, 21, 22, 23, 24, 25, 26)
    }
    require(required_exterior_captures <= located,
            "Moved/new Boulevard captures lack their current exterior sign or guide.")

    if yuanbao:
        interaction = capture_anchors["yuanbao-temple"]
        approach = normalize(projected_tile(yuanbao["readFrom"], widening))
        sign = normalize(projected_tile(yuanbao["signTile"], widening))
        require(interaction["script"] == yuanbao["script"] and interaction["world"] == sign
                and map_at(approach)["nativeKey"] == interaction["nativeKey"] == yuanbao["nativeKey"]
                and approach == [sign[0], sign[1] + 1],
                "The compiled Yuanbao Temple encounter does not match its sign and south approach.")

    markers = {}
    interiors = {}
    for place, special in places.items():
        require(place in events, f"Missing Boulevard map anchor for {place}.")
        event = events[place]
        point = normalize(event["tile"])
        parent = map_at(point)
        ox, oy = parent["worldOrigin"]
        marker = {"id": place, "name": {"en": special["nameEn"], "zh": special["nameZh"]},
                  "kind": "home" if place == "guest-house" else "landmark" if special.get("gymStatus") == "not-a-gym" else "landmark-gym",
                  "world": point, "localEntrance": [point[0] - ox, point[1] - oy],
                  "exteriorMapId": parent["mapId"], "exteriorNativeKey": parent["nativeKey"]}
        markers[place] = marker
        if place in extended_gyms:
            anchor = capture_anchors.get(place)
            require(event["type"] == "door" and anchor and point != anchor["world"],
                    f"{place} must have a gym door and a separate outdoor encounter.")
            room = registry[event["destMap"]]
            hall = read(args.native / "data/maps" / room["nativeMapName"] / "map.json")
            require(hall["object_events"]
                    and hall["object_events"][0]["graphics_id"] == f"OBJ_EVENT_GFX_TAICHUNG_{leaders[place]['art'].upper()}",
                    f"{place} must use the final overworld leader.")
            marker["gymMapId"] = event["destMap"]
        if place in captures:
            marker["captureBit"] = captures[place]["stableSiteId"]
            if place in capture_anchors:
                marker["captureInteraction"] = capture_anchors[place]
        if event["type"] == "door":
            room = registry[event["destMap"]]
            interiors[room["nativeKey"]] = {**room, "kind": "interior", "projection": "parent-entrance",
                                              "parentNativeKey": parent["nativeKey"], "parentMarkerId": place,
                                              "parentEntranceWorld": point, "indoorLabel": {"en": "Indoors", "zh": "室內"}}

    seams = []
    for item in report["maps"]:
        source = exteriors[item["nativeId"]]
        for edge in item["connections"]:
            target = exteriors[edge["map"]]
            horizontal = edge["direction"] in ("left", "right")
            transverse = int(horizontal)
            require(target["worldOrigin"][transverse] - source["worldOrigin"][transverse] == edge["offset"],
                    f"Incorrect compiled seam at {item['nativeId']}.")
            seams.append({"fromNativeKey": source["nativeKey"], "toNativeKey": target["nativeKey"],
                          "direction": edge["direction"], "nativeOffset": edge["offset"]})

    geometry = {
        "schemaVersion": 1, "contractId": "taichung-boulevard-preview",
        "coordinateSystem": {"units": "metatiles", "metatilePixels": 16, "northUp": False},
        "world": {"width": width, "height": height, "homeWorld": markers["guest-house"]["world"],
                  "streetBands": street_bands(plan, raw, (x0, y0), report.get("xitunTowerBlock", {}).get("forecourt"), widening),
                  "neighborhoods": [{"name": {"en": en, "zh": zh}, "tile": normalize(projected_tile([x, y], widening))}
                                    for en, zh, x, y in NEIGHBORHOODS.values()]},
        "mapsByNativeKey": {entry["nativeKey"]: entry for entry in exteriors.values()} | interiors,
        "markersById": markers, "seams": seams, "extraSights": extras,
        "sourceSha256": {"compiledMapReport": digest(candidate / "build-report.json"), **report["sourceSha256"],
                         **({"namedXitunBindings": digest(named_bindings_path)} if named_bindings else {})},
    }
    fingerprint = sha256(json.dumps({key: geometry[key] for key in GEOMETRY_FIELDS},
                                     sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    geometry["geometryFingerprintSha256"] = fingerprint
    write(DATA / "boulevard-preview.json", geometry)
    terrain_images(args.fill, plan, candidate, geometry, report)
    landmark_facades(args.native, args.fill, report, extras)
    source_rom = args.rom_dir / "taichung-firered.gba"
    require(digest(source_rom) == metadata["sha256"] == digest(args.native / "pokefirered.gba"),
            "The frozen cartridge differs from its native build.")
    elf = args.native / "pokefirered.elf"
    metadata["elfSha256"] = digest(elf)
    metadata["sourceTree"] = subprocess.check_output(
        ["git", "-C", args.native, "rev-parse", f"{metadata['sourceCommit']}^{{tree}}"], text=True).strip()
    symbols = subprocess.check_output([args.nm, "--defined-only", "--print-size", elf], text=True)
    [symbol] = [line.split() for line in symbols.splitlines() if line.endswith(" gTaichungEncounterBridge")]
    address, size = [int(value, 16) for value in symbol[:2]]
    require(size in (64, 72) and address % 4 == 0 and 0x02000000 <= address <= 0x02040000 - size,
            "The native encounter bridge has an unexpected layout.")
    metadata["encounterBridge"] = {"version": {64: 1, 72: 2}[size], "size": size, "address": address,
                                    "magicA": 0x4E454354, "magicB": 0x31525443}
    if presentation:
        count = len(badges)
        require(presentation["schemaVersion"] == 1 and presentation["assetSetId"] and count in (10, 12)
                and [badge["gymIndex"] for badge in badges] == list(range(count))
                and [badge["completionBit"] for badge in badges] == list(range(count))
                and len(set(gym_ids)) == count
                and set(gym_ids) == {key for key, marker in markers.items() if marker["kind"] == "landmark-gym"},
                "The badge manifest must match the compiled gym slots.")
        metadata["badgePresentation"] = {"schemaVersion": 1, "assetSetId": presentation["assetSetId"],
                                         "gymIds": gym_ids}
        if extended_gyms:
            export_expansion_badges(badge_manifest, presentation, metadata, places)
    metadata["minimap"] = {"schemaVersion": 1, "geometryFingerprintSha256": fingerprint}
    dest = WEB / "public/roms"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source_rom, dest / source_rom.name)
    write(dest / "build.json", metadata)
    print(f"Paired {len(exteriors)} Boulevard maps and {len(markers)} landmarks to the verified cartridge.")


if __name__ == "__main__":
    main()
