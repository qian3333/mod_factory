from xml.etree import ElementTree

from .defined import Asset, DefinedModule, entry, enum, integer, load, sentence
from .farm import ICON, PRICE, stock, texture
from .story import DATES, SEASONS, VILLAGERS, WIKI


MAP_ASSETS = {"map": Asset("assets/map.tmx"), "tiles": Asset("assets/tiles.png")}
BUILDING_ASSETS = {"exterior": Asset("assets/building.png", 48, 64)}
PORTRAIT_ASSETS = {"portrait": Asset("assets/portrait.png", 128, 192)}
MUSIC_ASSETS = {"track": Asset("assets/music.ogg")}
LOCATIONS = {"BusStop": "公交站", "Town": "鹈鹕镇", "Mountain": "山区", "Backwoods": "边远森林"}


def map_patches(plan, pack):
    key = pack["entry_id"]
    asset = "Maps/" + key
    exterior = plan["gate"]
    arrival = {"X": plan["arrive_x"], "Y": plan["arrive_y"]}
    return [entry("Data/Locations", key, {"DisplayName": plan["name"], "DefaultArrivalTile": arrival,
                                         "CreateOnLoad": {"MapPath": asset}}),
            load(asset, MAP_ASSETS["map"].filename),
            {"Action": "EditMap", "Target": f"Maps/{exterior}",
             "AddWarps": [f"{plan['gate_x']} {plan['gate_y']} {key} {arrival['X']} {arrival['Y']}"]},
            {"Action": "EditMap", "Target": asset,
             "AddWarps": [f"{plan['exit_x']} {plan['exit_y']} {exterior} {plan['return_x']} {plan['return_y']}"]}]


def map_errors(plan):
    if (plan["arrive_x"], plan["arrive_y"]) == (plan["exit_x"], plan["exit_y"]):
        return ["地图到达点与出口须使用不同的格子。"]
    if (plan["gate_x"], plan["gate_y"]) == (plan["return_x"], plan["return_y"]):
        return ["原版地图入口与返回点须使用不同的格子。"]
    return []


def map_asset_errors(plan, assets):
    tilemap = ElementTree.fromstring(assets["assets/map.tmx"])
    try:
        width, height = int(tilemap.get("width", "0")), int(tilemap.get("height", "0"))
    except ValueError:
        return ["TMX 地图的宽高须为整数。"]
    if not 1 <= width <= 64 or not 1 <= height <= 64:
        return ["小地图须为 1 至 64 格宽、1 至 64 格高。"]
    if (tilemap.get("tilewidth"), tilemap.get("tileheight")) != ("16", "16"):
        return ["TMX 地图格子须为 16×16。"]
    images = tilemap.findall(".//image")
    if not images or any(image.get("source") != "tiles.png" for image in images):
        return ["TMX 须使用所提供的 tiles.png。"]
    points = [(plan[f"{key}_x"], plan[f"{key}_y"]) for key in ("arrive", "exit")]
    if any(x >= width or y >= height for x, y in points):
        return ["到达点和出口须位于小地图内。"]
    for name in ("Back", "Buildings"):
        layer = tilemap.find(f"layer[@name='{name}']/data")
        if layer is None and name == "Buildings":
            continue
        if layer is None or layer.get("encoding") != "csv" or not layer.text:
            return [f"TMX {name} 层须使用 CSV 图块数据。"]
        try:
            gids = [int(value) for value in layer.text.strip().rstrip(",").split(",")]
        except ValueError:
            return [f"TMX {name} 层含无效图块编号。"]
        if len(gids) != width * height or any(bool(gids[y * width + x]) != (name == "Back") for x, y in points):
            return ["到达点和出口须落在有地板且无 Buildings 图块的格子。"]
    return []


def furniture_patches(plan, pack):
    key, icon = pack["entry_id"], texture(pack)
    asset = icon.replace("/", "\\")
    row = f"{key}/decor/1 1/1 1/1/{plan['price']}/2/{plan['name']}/0/{asset}/true"
    return [entry("Data/Furniture", key, row), stock(key, f"(F){key}", plan["price"]), load(icon, ICON["icon"].filename)]


def building_patches(plan, pack):
    key, art = pack["entry_id"], texture(pack, "Exterior")
    building = {"Name": plan["name"], "Description": plan["description"], "Texture": art, "Builder": "Robin",
                "BuildCost": plan["price"], "BuildDays": plan["build_days"], "Size": {"X": 3, "Y": 2},
                "HumanDoor": {"X": 1, "Y": 1}, "IndoorMap": "Shed", "IndoorMapType": "StardewValley.Locations.DecoratableLocation",
                "BuildMaterials": [{"Id": "Wood", "ItemId": "(O)388", "Amount": plan["wood"]}]}
    return [entry("Data/Buildings", key, building), load(art, BUILDING_ASSETS["exterior"].filename)]


def interaction_patches(plan, pack):
    key = pack["entry_id"]
    tile = {"Layer": "Buildings", "Position": {"X": plan["x"], "Y": plan["y"]}, "SetProperties": {"Action": f"Message {key}"}}
    return [entry("Strings/StringsFromMaps", key, plan["message"]),
            {"Action": "EditMap", "Target": f"Maps/{plan['location']}", "MapTiles": [tile]}]


def forage_patches(plan, pack):
    key = pack["entry_id"]
    data = {"Id": key, "ItemId": f"(O){plan['item_id']}", "Season": plan["season"], "Chance": plan["chance"] / 100}
    return [entry("Data/Locations", key, data, plan["location"], "Forage")]


def weather_patches(plan, pack):
    key = pack["entry_id"]
    rule = {"Id": key, "Weather": plan["weather"], "Condition": f"SEASON_DAY {plan['season']} {plan['day']}"}
    patch = entry("Data/LocationContexts", key, rule, "Default", "WeatherConditions")
    patch["MoveEntries"] = [{"ID": key, "ToPosition": "Top"}]
    return [patch]


def portrait_patches(plan, pack):
    return [load(f"Portraits/{plan['npc']}", PORTRAIT_ASSETS["portrait"].filename)]


def music_patches(plan, pack):
    key = pack["entry_id"]
    path = MUSIC_ASSETS["track"].filename
    cue = {"Id": key, "Category": "Music", "FilePaths": [f"{{{{AbsoluteFilePath: {path}}}}}"], "StreamedVorbis": True, "Looped": True}
    return [entry("Data/AudioChanges", key, cue),
            {"Action": "EditData", "Target": "Data/Locations", "Fields": {plan["location"]: {"MusicDefault": key}}}]


COORD = integer(0, 200)
MAP_COORD = integer(0, 63)
WORLD_MODULES = (
    DefinedModule("map", "地图", "用用户提供的 TMX 和图块，新增一个能往返的地点。",
                  {"gate": enum(LOCATIONS), "gate_x": COORD, "gate_y": COORD, "return_x": COORD, "return_y": COORD,
                   "arrive_x": MAP_COORD, "arrive_y": MAP_COORD, "exit_x": MAP_COORD, "exit_y": MAP_COORD}, map_patches,
                  {"gate": "Town", "gate_x": 29, "gate_y": 67, "return_x": 29, "return_y": 68,
                   "arrive_x": 2, "arrive_y": 2, "exit_x": 2, "exit_y": 3},
                  "新增云影小院，镇上 29,67 进入小院 2,2，走到小院 2,3 返回镇上 29,68。", WIKI + "Location_data",
                  {"locations": 0}, MAP_ASSETS, validate=map_errors, validate_assets=map_asset_errors),
    DefinedModule("furniture", "家具", "新增一个可在室内外摆放的一格装饰，皮埃尔商店出售。",
                  {"price": PRICE}, furniture_patches, {"price": 250}, "新增一格云景摆件，皮埃尔店售 250 金。",
                  WIKI + "Furniture", {"furniture-data": 0, "shops": 1}, ICON),
    DefinedModule("building", "建筑", "为罗宾添加一栋可建造的 3×2 小屋，有门和原版棚屋室内。",
                  {"price": PRICE, "wood": integer(1, 999), "build_days": integer(0, 7)}, building_patches,
                  {"price": 1500, "wood": 100, "build_days": 1}, "添加云影小屋，罗宾收 1500 金和 100 木材，工期 1 天。",
                  WIKI + "Buildings", {"buildings": 0}, BUILDING_ASSETS),
    DefinedModule("interaction", "交互点", "让指定原版地图的现有 Buildings 图块显示一条点击提示。",
                  {"location": enum(LOCATIONS), "x": COORD, "y": COORD, "message": sentence(200)}, interaction_patches,
                  {"location": "Town", "x": 30, "y": 64, "message": "小镇正在筹备下一场集市。"},
                  "点击镇上 30,64 的现有建筑层图块时，显示小镇正在筹备下一场集市。", WIKI + "Maps", {"map-text": 0}),
    DefinedModule("forage", "采集分布", "为一张原版地图添加季节性采集物，使用原版刷新规则。",
                  {"location": enum(LOCATIONS), "season": enum(SEASONS), "chance": integer(1, 100),
                   "item_id": enum({"16": "野山葵", "18": "黄水仙", "20": "韭葱", "22": "蒲公英"})}, forage_patches,
                  {"location": "BusStop", "season": "Fall", "chance": 60, "item_id": "22"},
                  "在公交站秋季的采集池增加蒲公英，选中后 60% 概率生成。", WIKI + "Location_data", {"locations": 0}),
    DefinedModule("weather", "天气", "为山谷默认区域添加一条指定日期的原版天气优先规则。",
                  {**DATES, "weather": enum({"Sun": "晴天", "Rain": "雨天", "Wind": "大风"})}, weather_patches,
                  {"season": "Spring", "day": 9, "weather": "Rain"}, "指定山谷春季第 9 天优先使用雨天。",
                  WIKI + "Location_contexts", {"weather-data": 0}),
    DefinedModule("portrait", "立绘换肤", "用用户提供的完整六格 PNG 替换现有 NPC 立绘。",
                  {"npc": enum(VILLAGERS)}, portrait_patches, {"npc": "Leah"}, "用提供的图片替换莉亚的立绘。",
                  WIKI + "NPC_data", ASSETS=PORTRAIT_ASSETS),
    DefinedModule("music", "音乐", "在指定原版位置添加用户提供的循环背景音乐。",
                  {"location": enum({"BusStop": LOCATIONS["BusStop"], "Backwoods": LOCATIONS["Backwoods"]})},
                  music_patches, {"location": "BusStop"}, "为公交站添加所提供的循环背景音乐。", WIKI + "Audio",
                  {"locations": 1}, MUSIC_ASSETS),
)
