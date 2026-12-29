from ..provider import strict_json
from .defined import Asset, DefinedModule, contains_value, entry, enum, integer, load, optional, sentence
from .recipe import OBJECTS
from .scenes import VILLAGERS
from .topics import ANSWERS, topic, topic_errors


WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
NPC_ASSETS = {"sprite": Asset("assets/npc.png", 64, 128), "portrait": Asset("assets/portrait.png", 64, 64)}
# Data/NPCGiftTastes 的五对字段按此顺序读取。
GIFT_REPLIES = {"love": "这件礼物太好了！", "like": "我很喜欢，谢谢。", "dislike": "我不太喜欢这个。",
                "hate": "我实在不喜欢这个。", "neutral": "谢谢你的礼物。"}
GIFT_ITEMS = {**OBJECTS, "66": "紫水晶"}
SOCIAL_FIELDS = {
    "contacts": optional({"min_rows": 1, "max_rows": len(VILLAGERS), "rows": {
        "npc": enum(VILLAGERS), "calls_them": sentence(30), "called_by_them": sentence(30)}},
        "原版亲友。分别填写新角色如何称呼对方、对方如何称呼新角色。"),
    "topics": {"optional": True, "max_rows": 24, "rows": {"weekday": enum(WEEKDAYS),
              "hearts": integer(0, 10), "prompt": sentence(140), "answers": ANSWERS}},
    "gender": {**enum(("Female", "Male", "Undefined")), "optional": True},
    "daily_line": {**sentence(160), "optional": True},
    "gifts": {"optional": True, "max_rows": len(GIFT_ITEMS),
              "rows": {"item_id": enum(GIFT_ITEMS), "taste": enum(tuple(GIFT_REPLIES)), "response": sentence(160)}},
}
# 地点与格子来自 Wiki 的原版 Abigail 日程样例。
ROUTE_STOPS = {
    "BusStop 22 5": "公交站驻点", "Town 47 87": "镇南", "Town 73 54": "镇东",
    "Beach 13 39": "海滩西侧", "Beach 30 34": "海滩东侧",
}
TIMING = optional(enum(("depart", "arrive")), "每站填目的地。time 默认表示向该站出发的时刻。指定到达时用 arrive。不要另加出发地站点。")
ROUTE_POINT = {"time": integer(610, 2550), "timing": TIMING, "stop": enum(ROUTE_STOPS),
               "facing": {**integer(0, 3), "description": "0 上、1 右、2 下、3 左。"}}
ROUTE_FIELDS = {
    "daily_route": {"optional": True, "rows": ROUTE_POINT, "max_rows": 119, "description": "常规日程。"},
    "rain_route": {"optional": True, "rows": ROUTE_POINT, "max_rows": 119, "description": "普通雨天替换整条常规路线。"},
}
TOWNS = ("BusStop", "Town", "Beach", "Mountain", "Forest", "SeedShop", "Saloon", "ScienceHouse")
DEFAULT_HOME = "BusStop"


def home_location(plan):
    return plan.get("home_location", DEFAULT_HOME)


SEASON_KEYS = ("spring", "summer", "fall", "winter")
ROUTE_KEYS = ("default", "rain", *SEASON_KEYS, *WEEKDAYS, *(f"{s}_{d}" for s in SEASON_KEYS for d in WEEKDAYS))
STOP = {"location": enum(TOWNS), "x": integer(0, 200), "y": integer(0, 200), "time": integer(600, 2550),
        "facing": integer(0, 3), "timing": TIMING}
CALENDAR = {"home_location": optional(enum(TOWNS)), "routes": optional({"min_rows": 1, "max_rows": 128,
            "rows": {"key": enum(ROUTE_KEYS), "day": optional(integer(1, 28)), "min_hearts": optional(integer(1, 10)),
                     "stops": {"min_rows": 1, "max_rows": 119, "rows": STOP}}}),
            "spring_fallback": optional(enum(("season_only", "vanilla")), "仅春季使用春季路线时选 season_only。")}


def route_key(route):
    base = route["key"]
    if "day" in route:
        if base not in ("default", *SEASON_KEYS):
            raise ValueError("指定日期时，日程 key 须为 default 或一个季节。")
        base = str(route["day"]) if base == "default" else f"{base}_{route['day']}"
    if "min_hearts" in route:
        if not (base.isdecimal() or base.split("_")[-1] in WEEKDAYS):
            raise ValueError("好感日程须选择星期，或使用 default 加每月日期。")
        base += f"_{route['min_hearts']}"
    return base


def npc_path(pack, name):
    return pack.get("asset_dir", "assets") + "/" + name


def gift_errors(plan):
    assigned = {}
    for gift in plan.get("gifts", ()):
        item_id = gift["item_id"]
        if item_id in assigned:
            return [f"礼物 {item_id} 的喜好重复：{assigned[item_id]} 与 {gift['taste']}。每种礼物只填写一次。"]
        assigned[item_id] = gift["taste"]
    return []


def npc_errors(plan):
    errors = gift_errors(plan)
    if "spring_fallback" in plan and "routes" not in plan:
        errors.append("spring_fallback 需要 routes 日程。")
    contacts = [row["npc"] for row in plan.get("contacts", ())]
    if len(set(contacts)) != len(contacts):
        errors.append("每位原版村民只能登记一次亲友称呼。")
    keys = set()
    for question in plan.get("topics", ()):
        key = (question["weekday"], question["hearts"])
        if key in keys or question["hearts"] % 2:
            errors.append("话题限偶数心级，同一星期和心级只能配置一个问题。")
        keys.add(key)
        errors.extend(topic_errors(question["prompt"], question["answers"]))
    if "routes" in plan:
        if ROUTE_FIELDS.keys() & plan.keys():
            errors.append("routes 已包含完整日程，不能同时填写旧版路线。")
        keys = set()
        for route in plan["routes"]:
            try:
                key = route_key(route)
            except ValueError as error:
                errors.append(str(error))
                continue
            if key in keys:
                errors.append("同一日程键只能出现一次。")
            keys.add(key)
            previous = 0
            for stop in route["stops"]:
                time = stop["time"]
                if time <= previous or time % 100 >= 60 or time % 10:
                    errors.append("每条路线的站点时刻须递增且为有效十分钟刻度。")
                previous = time
        return errors
    if not ROUTE_FIELDS.keys() & plan.keys():
        return errors
    home = f"{home_location(plan)} {plan['home_x']} {plan['home_y']}"
    if home not in ROUTE_STOPS:
        errors.append(f"路线起点 {home} 未收录。当前公交站驻点为 BusStop 22 5。")
    for field in ROUTE_FIELDS:
        if field not in plan:
            continue
        points = plan[field]
        if not points:
            errors.append(f"{field} 至少需要一个停靠点。")
        previous = 0
        for index, point in enumerate(points):
            time = point["time"]
            if time % 100 >= 60 or time % 10:
                errors.append(f"{field}[{index}].time 须为有效的十分钟刻度。")
            if time <= previous:
                errors.append(f"{field}[{index}].time 须晚于上一站。")
            previous = time
    return errors


def gift_tastes(gifts):
    fields = []
    for taste, response in GIFT_REPLIES.items():
        fields.extend((response, " ".join(g["item_id"] for g in gifts if g["taste"] == taste)))
    return "/".join(fields) + "/"


def npc_patches(plan, pack):
    name = pack["entry_id"]
    character = {
        "DisplayName": plan["name"], "BirthSeason": plan["birth_season"], "BirthDay": plan["birth_day"],
        "HomeRegion": "Town", "CanBeRomanced": False,
        "Home": [{"Id": "Default", "Location": home_location(plan), "Tile": {"X": plan["home_x"], "Y": plan["home_y"]}, "Direction": "down"}],
    }
    if "gender" in plan:
        character["Gender"] = plan["gender"]
    relations = {**pack.get("relations", {}), **{r["npc"]: r["calls_them"] for r in plan.get("contacts", ())}}
    if relations:
        character["FriendsAndFamily"] = relations
    if "routes" in plan or ROUTE_FIELDS.keys() & plan.keys():
        character["CanVisitIsland"] = "FALSE"
    patches = [
        entry("Data/Characters", name, character),
        load(f"Characters/{name}", npc_path(pack, "npc.png")),
        load(f"Portraits/{name}", npc_path(pack, "portrait.png")),
        load(f"Characters/Dialogue/{name}", npc_path(pack, "dialogue.json")),
        load(f"Characters/schedules/{name}", npc_path(pack, "schedule.json")),
    ]
    if "gifts" in plan:
        patches.append(entry("Data/NPCGiftTastes", name, gift_tastes(plan["gifts"])))
    for contact in plan.get("contacts", ()):
        patches.append(entry("Data/Characters", name, contact["called_by_them"], contact["npc"], "FriendsAndFamily"))
    return patches


def schedule_script(stops):
    commands = []
    for stop in stops:
        clock = ("a" if stop.get("timing") == "arrive" else "") + str(stop["time"])
        tile = stop["stop"] if "stop" in stop else f"{stop['location']} {stop['x']} {stop['y']}"
        commands.append(f"{clock} {tile} {stop['facing']}")
    return "/".join(commands)


def schedule_entries(plan):
    """每个游戏日程键对应方案中的路线及编译后的脚本。None 表示住所默认日程。"""
    home = (None, f"610 {home_location(plan)} {plan['home_x']} {plan['home_y']} 2")
    if "routes" in plan:
        routes = {}
        for row in plan["routes"]:
            key = route_key(row)
            routes[key] = (key, schedule_script(row["stops"]))
        season_only = plan.get("spring_fallback") == "season_only"
        routes.setdefault("default", home if season_only else routes.get("spring", home))
        routes.setdefault("spring", routes["default"])
        # 游戏在其他季节也会回退到 spring 或 spring_Mon。补上季节常规路线以保留规划的日期范围。
        if season_only:
            for season in SEASON_KEYS[1:]:
                routes.setdefault(season, routes["default"])
        return routes
    if ROUTE_FIELDS.keys() & plan.keys():
        daily = ("daily_route", schedule_script(plan["daily_route"])) if "daily_route" in plan else home
        schedule = {"spring": daily, "default": daily}
        if "rain_route" in plan:
            schedule["rain"] = ("rain_route", schedule_script(plan["rain_route"]))
        return schedule

    # 旧项目恢复时会按方案重新计算文件哈希。保留原有固定日程。
    schedule = {"default": home}
    if "home_location" in plan or SOCIAL_FIELDS.keys() & plan.keys():
        schedule["spring"] = home
    return schedule


def npc_schedule(plan):
    return {key: script for key, (_, script) in schedule_entries(plan).items()}


def npc_files(plan, pack):
    daily = plan.get("daily_line", plan["greeting"])
    dialogue = {"Introduction": plan["greeting"], "fallBack": daily, **dict.fromkeys(WEEKDAYS, daily)}
    for gift in plan.get("gifts", ()):
        dialogue[f"AcceptGift_(O){gift['item_id']}"] = gift["response"]
    for question in plan.get("topics", ()):
        key = question["weekday"] + (str(question["hearts"]) if question["hearts"] else "")
        dialogue[key] = daily + "#$b#" + topic(question["prompt"], question["answers"])
    return {npc_path(pack, "dialogue.json"): dialogue, npc_path(pack, "schedule.json"): npc_schedule(plan)}


class NpcModule(DefinedModule):
    @property
    def EXPORTS(self):
        return {**super().EXPORTS, "dialogue-data": (None, "dialogue-data.json"),
                "gift-tastes": (None, "gift-tastes.json"), "schedule-data": (None, "schedule-data.json")}

    def export_targets(self, plan, pack):
        targets = super().export_targets(plan, pack)
        if SOCIAL_FIELDS.keys() & plan.keys():
            targets["dialogue-data"] = (f"Characters/Dialogue/{pack['entry_id']}", "dialogue-data.json")
        if "gifts" in plan:
            targets["gift-tastes"] = ("Data/NPCGiftTastes", "gift-tastes.json")
        if "routes" in plan or ROUTE_FIELDS.keys() & plan.keys():
            targets["schedule-data"] = (f"Characters/schedules/{pack['entry_id']}", "schedule-data.json")
        return targets

    def check_exports(self, exports, plan, pack, assets):
        errors = super().check_exports(exports, plan, pack, assets)
        if "contacts" in plan:
            characters = strict_json(exports["characters"].decode("utf-8-sig"))
            for contact in plan["contacts"]:
                expected = {"FriendsAndFamily": {pack["entry_id"]: contact["called_by_them"]}}
                if not contains_value(characters, {contact["npc"]: expected}):
                    errors.append(f"Data/Characters 中 {contact['npc']} 的亲友称呼与方案不符。")
        if SOCIAL_FIELDS.keys() & plan.keys():
            dialogue = strict_json(exports["dialogue-data"].decode("utf-8-sig"))
            if not contains_value(dialogue, npc_files(plan, pack)[npc_path(pack, "dialogue.json")]):
                errors.append(f"Characters/Dialogue/{pack['entry_id']} 的台词与方案不符。")
        if "gifts" in plan:
            tastes = strict_json(exports["gift-tastes"].decode("utf-8-sig"))
            if not contains_value(tastes, {pack["entry_id"]: gift_tastes(plan["gifts"])}):
                errors.append(f"Data/NPCGiftTastes 缺少 {pack['entry_id']} 的预期喜好。")
        if "routes" in plan or ROUTE_FIELDS.keys() & plan.keys():
            schedule = strict_json(exports["schedule-data"].decode("utf-8-sig"))
            if schedule != npc_schedule(plan):
                errors.append(f"Characters/schedules/{pack['entry_id']} 的导出日程与生成方案不一致。")
        return errors
