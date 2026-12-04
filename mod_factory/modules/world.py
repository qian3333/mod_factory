from xml.etree import ElementTree

from .defined import Asset, DefinedModule, entry, enum, integer, load, optional, sentence
from .farm import ICON, PRICE, stock, texture
from .story import DATES, SEASONS, VILLAGERS, WIKI, time_errors
from .item import SHOPS
from .progress import GATES, cp_conditions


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
    location = {"DisplayName": plan["name"], "DefaultArrivalTile": arrival, "CreateOnLoad": {"MapPath": asset}}
    if "planting" in plan:
        location["CanPlantHere"] = plan["planting"] == "allow"
    return [entry("Data/Locations", key, location),
            load(asset, MAP_ASSETS["map"].path(pack)),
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


def _tile_ids(tilemap, name, size):
    layer = tilemap.find(f"layer[@name='{name}']")
    if layer is None and name == "Buildings":
        return [0] * size
    data = layer.find("data") if layer is not None else None
    if data is None or data.get("encoding") != "csv" or data.get("compression") or not data.text:
        raise ValueError(f"TMX {name} 层须使用 CSV 图块数据。")
    try:
        gids = [int(value) for value in data.text.strip().rstrip(",").split(",")]
    except ValueError:
        raise ValueError(f"TMX {name} 层含无效图块编号。") from None
    if any(gid < 0 or gid > 0xFFFFFFFF for gid in gids):
        raise ValueError(f"TMX {name} 层含无效图块编号。")
    if len(gids) != size:
        raise ValueError(f"TMX {name} 层应有 {size} 个图块，实际有 {len(gids)} 个。")
    return gids


def _map_grid(data):
    tilemap = ElementTree.fromstring(data)
    try:
        width, height = int(tilemap.get("width", "0")), int(tilemap.get("height", "0"))
    except ValueError:
        raise ValueError("TMX 地图的宽高须为整数。") from None
    if not 1 <= width <= 64 or not 1 <= height <= 64:
        raise ValueError("小地图须为 1 至 64 格宽、1 至 64 格高。")
    if (tilemap.get("tilewidth"), tilemap.get("tileheight")) != ("16", "16"):
        raise ValueError("TMX 地图格子须为 16×16。")
    images = tilemap.findall(".//image")
    if not images or any(image.get("source") != "tiles.png" for image in images):
        raise ValueError("TMX 须使用所提供的 tiles.png。")
    floor = _tile_ids(tilemap, "Back", width * height)
    buildings = _tile_ids(tilemap, "Buildings", width * height)
    rows = []
    for y in range(height):
        standable, interactive = [], []
        for x in range(width):
            index = y * width + x
            if buildings[index]:
                ranges = interactive
            elif floor[index]:
                ranges = standable
            else:
                continue
            if ranges and ranges[-1][1] + 1 == x:
                ranges[-1][1] = x
            else:
                ranges.append([x, x])
        if rows and standable == rows[-1]["standable_x"] and interactive == rows[-1]["interactive_x"]:
            rows[-1]["y"][1] = y
        else:
            rows.append({"y": [y, y], "standable_x": standable, "interactive_x": interactive})
    return {"width": width, "height": height, "rows": rows,
            "coordinate_system": "左上角为 (0, 0)，x 向右，y 向下。y、standable_x、interactive_x 均为含两端的范围。"}


def map_planning_context(data: bytes) -> dict | None:
    """返回模型可用的格子范围。缺失或无效的 TMX 留给素材步骤处理。"""
    if not isinstance(data, bytes) or not data:
        return None
    try:
        MAP_ASSETS["map"].validate(data)
        return _map_grid(data)
    except (ValueError, ElementTree.ParseError, LookupError):
        return None


def map_point_errors(plan, grid, *, stands=(), interactions=()):
    """用已解析的地图同时检查到达点、出口和关联任务的坐标。"""
    rows = {y: row for row in grid["rows"] for y in range(row["y"][0], row["y"][1] + 1)}
    points = [("到达点", plan["arrive_x"], plan["arrive_y"]), ("出口", plan["exit_x"], plan["exit_y"])]
    points.extend(("站位", x, y) for x, y in stands)
    points.extend(("交互点", x, y) for x, y in interactions)
    errors = []
    for label, x, y in dict.fromkeys(points):
        if not 0 <= x < grid["width"] or not 0 <= y < grid["height"]:
            message = "到达点、出口、站位及交互点须位于小地图内。"
        else:
            if label == "交互点":
                ranges = rows[y]["interactive_x"]
                message = "交互点需要已有的 Buildings 图块。"
            else:
                ranges = rows[y]["standable_x"]
                message = "到达点、出口和站位须落在有地板且无 Buildings 图块的格子。"
            if any(first <= x <= last for first, last in ranges):
                continue
        errors.append(f"{label} ({x}, {y}) 无效。{message}")
    return errors


def map_asset_errors(plan, assets, *, stands=(), interactions=()):
    try:
        grid = _map_grid(assets["assets/map.tmx"])
    except (ValueError, ElementTree.ParseError, LookupError) as error:
        return [str(error)]
    return map_point_errors(plan, grid, stands=stands, interactions=interactions)


def furniture_patches(plan, pack):
    key, icon = pack["entry_id"], texture(pack)
    asset = icon.replace("/", "\\")
    placement = {"both": 2, "indoors": 0, "outdoors": 1}[plan.get("placement", "both")]
    row = f"{key}/decor/1 1/1 1/1/{plan['price']}/{placement}/{plan['name']}/0/{asset}/true"
    return [entry("Data/Furniture", key, row), stock(key, f"(F){key}", plan["price"], plan.get("shop", "SeedShop")), load(icon, ICON["icon"].path(pack))]


def building_patches(plan, pack):
    key, art = pack["entry_id"], texture(pack, "Exterior")
    building = {"Name": plan["name"], "Description": plan["description"], "Texture": art, "Builder": "Robin",
                "BuildCost": plan["price"], "BuildDays": plan["build_days"], "Size": {"X": 3, "Y": 2},
                "HumanDoor": {"X": 1, "Y": 1}, "IndoorMap": "Shed", "IndoorMapType": "StardewValley.Locations.DecoratableLocation",
                "BuildMaterials": [{"Id": "Wood", "ItemId": "(O)388", "Amount": plan["wood"]}]}
    for row in plan.get("materials", ()):
        building["BuildMaterials"].append({"Id": row["item_id"], "ItemId": "(O)" + row["item_id"], "Amount": row["count"]})
    return [entry("Data/Buildings", key, building), load(art, BUILDING_ASSETS["exterior"].path(pack))]


def interaction_patches(plan, pack):
    key = pack["entry_id"]
    tile = {"Layer": "Buildings", "Position": {"X": plan["x"], "Y": plan["y"]}, "SetProperties": {"Action": f"Message {key}"}}
    edit = {"Action": "EditMap", "Target": f"Maps/{plan['location']}", "MapTiles": [tile]}
    if when := cp_conditions(plan):
        edit["When"] = when
        edit["Update"] = "OnLocationChange, OnTimeChange, OnDayStart"
    if plan.get("mode") == "inspect":
        tile["SetProperties"]["Action"] = f"MessageOnce {key} {plan['message']}"
        return [edit]
    if "shop" in plan:
        tile["SetProperties"]["Action"] = f"OpenShop {plan['shop']} none {plan.get('start', 600)} {plan.get('end', 2600)}"
        return [edit]
    return [entry("Strings/StringsFromMaps", key, plan["message"]), edit]


def interaction_errors(plan):
    if plan.get("mode") == "inspect" and "message" not in plan:
        return ["调查点须填写 message。"]
    if ("message" in plan) == ("shop" in plan):
        return ["同一个交互点须选择留言或商店入口。"]
    if "start" in plan or "end" in plan:
        if not {"start", "end", "shop"} <= plan.keys():
            return ["营业时段须同时指定商店、开始和结束时间。"]
        return time_errors(plan)
    return []


class InteractionModule(DefinedModule):
    def export_indices(self, plan):
        return {} if "shop" in plan or plan.get("mode") == "inspect" else self.exports


def forage_patches(plan, pack):
    key = pack["entry_id"]
    data = {"Id": key, "ItemId": f"(O){plan['item_id']}", "Season": plan["season"], "Chance": plan["chance"] / 100}
    if "min_level" in plan:
        data["Condition"] = f"PLAYER_BASE_FORAGING_LEVEL Current {plan['min_level']}"
    return [entry("Data/Locations", key, data, plan["location"], "Forage")]


def weather_patches(plan, pack):
    key = pack["entry_id"]
    rule = {"Id": key, "Weather": plan["weather"], "Condition": f"SEASON_DAY {plan['season']} {plan['day']}"}
    if "chance" in plan:
        rule["Condition"] += f", SYNCED_RANDOM day {key} {plan['chance'] / 100:g}"
    patch = entry("Data/LocationContexts", key, rule, "Default", "WeatherConditions")
    patch["MoveEntries"] = [{"ID": key, "ToPosition": "Top"}]
    return [patch]


def portrait_patches(plan, pack):
    patch = load(f"Portraits/{plan['npc']}", PORTRAIT_ASSETS["portrait"].path(pack))
    if "season" in plan:
        patch["When"] = {"Season": plan["season"]}
    return [patch]


def music_patches(plan, pack):
    key = pack["entry_id"]
    path = MUSIC_ASSETS["track"].path(pack)
    cue = {"Id": key, "Category": "Music", "FilePaths": [f"{{{{AbsoluteFilePath: {path}}}}}"], "StreamedVorbis": True, "Looped": True}
    cue["Looped"] = plan.get("playback", "loop") == "loop"
    return [entry("Data/AudioChanges", key, cue),
            {"Action": "EditData", "Target": "Data/Locations", "Fields": {plan["location"]: {"MusicDefault": key}}}]


COORD = integer(0, 200)
MAP_COORD = integer(0, 63)
WORLD_MODULES = (
    DefinedModule("map", "地图", "用用户提供的 TMX 和图块，新增一个能往返的地点。",
                  {"gate": enum(LOCATIONS), "gate_x": COORD, "gate_y": COORD, "return_x": COORD, "return_y": COORD,
                   "arrive_x": MAP_COORD, "arrive_y": MAP_COORD, "exit_x": MAP_COORD, "exit_y": MAP_COORD,
                   "planting": optional(enum(("allow", "deny")))}, map_patches,
                  {"gate": "Town", "gate_x": 29, "gate_y": 67, "return_x": 29, "return_y": 68,
                   "arrive_x": 2, "arrive_y": 2, "exit_x": 2, "exit_y": 3},
                  "新增云影小院，镇上 29,67 进入小院 2,2，走到小院 2,3 返回镇上 29,68。", WIKI + "Location_data",
                  {"locations": 0}, MAP_ASSETS, validate=map_errors, validate_assets=map_asset_errors),
    DefinedModule("furniture", "家具", "新增一格装饰，可选择购买商店和室内外摆放限制。",
                  {"price": PRICE, "placement": optional(enum(("indoors", "outdoors", "both"))),
                   "shop": optional(enum(SHOPS))}, furniture_patches, {"price": 250}, "新增一格云景摆件，皮埃尔店售 250 金。",
                  WIKI + "Furniture", {"furniture-data": 0, "shops": 1}, ICON),
    DefinedModule("building", "建筑", "为罗宾添加一栋可建造的 3×2 小屋，有门和原版棚屋室内。",
                  {"price": PRICE, "wood": integer(1, 999), "build_days": integer(0, 7),
                   "materials": optional({"rows": {"item_id": enum(("390", "709", "334", "335", "336")), "count": integer(1, 999)},
                                          "max_rows": 5})}, building_patches,
                  {"price": 1500, "wood": 100, "build_days": 1}, "添加云影小屋，罗宾收 1500 金和 100 木材，工期 1 天。",
                  WIKI + "Buildings", {"buildings": 0}, BUILDING_ASSETS, validate=lambda p: ["同种建材只能列一次。"]
                  if len({r["item_id"] for r in p.get("materials", [])}) != len(p.get("materials", [])) else []),
    InteractionModule("interaction", "交互点", "在已有 Buildings 图块上设置留言、一次性调查或限时商店。可按剧情进度开放。",
                  {**GATES, "location": enum(LOCATIONS), "x": COORD, "y": COORD, "message": optional(sentence(200)),
                   "mode": optional(enum(("inspect",)), "首次调查记录持久标记，可解锁事件、对白或委托。"),
                   "shop": optional(enum(SHOPS), "点击后打开商店，替代留言。"), "start": optional(integer(600, 2600)),
                   "end": optional(integer(600, 2600))}, interaction_patches,
                  {"location": "Town", "x": 30, "y": 64, "message": "小镇正在筹备下一场集市。"},
                  "点击镇上 30,64 的现有建筑层图块时，显示小镇正在筹备下一场集市。", WIKI + "Maps", {"map-text": 0},
                  validate=interaction_errors),
    DefinedModule("forage", "采集分布", "为一张原版地图添加季节性采集物，使用原版刷新规则。",
                  {"location": enum(LOCATIONS), "season": enum(SEASONS), "chance": integer(1, 100),
                   "item_id": enum({"16": "野山葵", "18": "黄水仙", "20": "韭葱", "22": "蒲公英"}),
                   "min_level": optional(integer(0, 10))}, forage_patches,
                  {"location": "BusStop", "season": "Fall", "chance": 60, "item_id": "22"},
                  "在公交站秋季的采集池增加蒲公英，选中后 60% 概率生成。", WIKI + "Location_data", {"locations": 0}),
    DefinedModule("weather", "天气", "为山谷默认区域添加一条指定日期的原版天气优先规则。",
                  {**DATES, "weather": enum({"Sun": "晴天", "Rain": "雨天", "Wind": "大风", "Storm": "雷雨", "Snow": "下雪"}),
                   "chance": optional(integer(0, 100))}, weather_patches,
                  {"season": "Spring", "day": 9, "weather": "Rain"}, "指定山谷春季第 9 天优先使用雨天。",
                  WIKI + "Location_contexts", {"weather-data": 0}),
    DefinedModule("portrait", "立绘换肤", "用用户提供的完整六格 PNG 替换现有 NPC 立绘，可限定季节。",
                  {"npc": enum(VILLAGERS), "season": optional(enum(SEASONS))}, portrait_patches, {"npc": "Leah"}, "用提供的图片替换莉亚的立绘。",
                  WIKI + "NPC_data", ASSETS=PORTRAIT_ASSETS),
    DefinedModule("music", "音乐", "在指定地点添加背景音乐，可选循环或单次播放。",
                  {"location": enum(LOCATIONS), "playback": optional(enum(("loop", "once")))},
                  music_patches, {"location": "BusStop"}, "为公交站添加所提供的循环背景音乐。", WIKI + "Audio",
                  {"locations": 1}, MUSIC_ASSETS),
)
