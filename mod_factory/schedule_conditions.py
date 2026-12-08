"""按星露谷 1.6 的普通村民日程顺序，检查编译后的路线。"""
from functools import lru_cache
from typing import NamedTuple

from .content import valid_text
from .modules.npc import SEASON_KEYS, TOWNS, WEEKDAYS, home_location, npc_schedule


class CalendarDay(NamedTuple):
    season: str
    day: int
    hearts: int
    weather: str

    @property
    def weekday(self):
        return WEEKDAYS[(self.day - 1) % 7]

    def matches(self, selector):
        return (self.season == selector.get("season", self.season) and self.day == selector.get("day", self.day)
                and self.weekday == selector.get("weekday", self.weekday)
                and selector.get("min_hearts", 0) <= self.hearts <= selector.get("max_hearts", 10)
                and selector.get("weather", "any") in ("any", self.weather))


def days(when, exceptions=()):
    weather = when.get("weather", "dry")
    seasons = (when["season"],) if "season" in when else SEASON_KEYS
    dates = (when["day"],) if "day" in when else range(1, 29)
    for season in seasons:
        for day in dates:
            if "weekday" in when and WEEKDAYS[(day - 1) % 7] != when["weekday"]:
                continue
            for hearts in range(when.get("min_hearts", 0), when.get("max_hearts", 10) + 1):
                for sky in (("dry", "rain") if weather == "any" else (weather,)):
                    case = CalendarDay(season, day, hearts, sky)
                    if not any(case.matches(e) for e in exceptions):
                        yield case


@lru_cache(maxsize=2464)
def schedule_keys(case):
    # 只列当前 NPC 编译器能生成的普通日程键。优先级见 Wiki 的 Normal schedules。
    exact_date = str(case.day)
    season_weekday = f"{case.season}_{case.weekday}"
    levels = range(case.hearts, 0, -1)
    return (f"{case.season}_{exact_date}", *(f"{exact_date}_{h}" for h in levels), exact_date,
            *(("rain",) if case.weather == "rain" else ()), *(f"{season_weekday}_{h}" for h in levels), season_weekday,
            *(f"{case.weekday}_{h}" for h in levels), case.weekday, case.season, f"spring_{case.weekday}", "spring", "default")


def selected_key(schedule, case):
    return next(key for key in schedule_keys(case) if key in schedule)


def destination(name, spec, locations):
    if name == "home":
        return home_location(spec), None
    if name in TOWNS:
        if name in locations and locations[name] != name:
            return None, f"地点 {name!r} 同时是原版地点 ID 和项目地图名。请明确目的地。"
        return name, None
    if locations.get(name):
        return locations[name], None
    if name in locations.values():
        return name, None
    return None, f"目的地 {name!r} 缺少唯一的游戏地点 ID。"


def integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def valid_selector(selector):
    if not isinstance(selector, dict) or selector.keys() - {"season", "weekday", "day", "min_hearts", "max_hearts", "weather"}:
        return False
    if ("season" in selector and selector["season"] not in SEASON_KEYS or
            "weekday" in selector and selector["weekday"] not in WEEKDAYS or
            "day" in selector and not integer(selector["day"], 1, 28)):
        return False
    low, high = selector.get("min_hearts", 0), selector.get("max_hearts", 10)
    return (integer(low, 0, 10) and integer(high, low, 10) and selector.get("weather", "dry") in ("dry", "rain", "any")
            and ("weekday" not in selector or "day" not in selector or WEEKDAYS[(selector["day"] - 1) % 7] == selector["weekday"]))


def valid_rule(expected, request, modules):
    if not {"when", "mode", "location"} <= expected.keys() <= {"when", "mode", "location", "except", "depart", "arrive", "tile", "facing"}:
        return ["npc_schedule 须含 when、mode、location。可附 except、depart 或 arrive、tile、facing。"]
    if not valid_selector(expected["when"]):
        return ["when 须使用有效且能同时成立的季节、星期、日期、好感范围和天气。"]
    name = expected["location"]
    if not valid_text(name, 80) or (name not in (*TOWNS, "home") and ("map" not in modules or name not in request)):
        return ["location 须为原版地图 ID、home 或原文中的项目地图名称。"]
    if expected["mode"] not in ("visit", "stay", "avoid"):
        return ["mode 须为 visit、stay 或 avoid。"]
    clocks = {"depart", "arrive"} & expected.keys()
    if len(clocks) > 1 or clocks and expected["mode"] == "stay":
        return ["整天停留请单列 stay。单站只能指定一种时刻，出发填 depart，到达填 arrive。"]
    for key in clocks:
        time = expected[key]
        if not integer(time, 600, 2550) or time % 100 >= 60 or time % 10:
            return [f"{key} 须为 600 至 2550 之间的有效十分钟时刻。"]
    if "tile" in expected:
        tile = expected["tile"]
        if not isinstance(tile, list) or len(tile) != 2 or not all(integer(v, 0, 200) for v in tile):
            return ["tile 须为原文指定的两个整数坐标，各在 0 至 200 之间。"]
    if "facing" in expected and not integer(expected["facing"], 0, 3):
        return ["facing 使用 0 上、1 右、2 下、3 左。"]
    exceptions = expected.get("except", [])
    if not isinstance(exceptions, list):
        return ["except 须为数组。每项填写例外的原文 quote 和适用范围 when。"]
    for item in exceptions:
        if (not isinstance(item, dict) or set(item) != {"quote", "when"} or not isinstance(item["quote"], str)
                or not item["quote"].strip() or item["quote"] not in request or not item["when"] or not valid_selector(item["when"])):
            return ["每条例外须有连续的原文引句和有效的日期范围。"]
    if exceptions and not next(days(expected["when"], [e["when"] for e in exceptions]), None):
        return ["except 排除了所有适用日期。请重新检查原文。"]
    return []


def stop_matches(step, expected, place):
    clock, location, x, y, facing = step.split()
    if location != place:
        return False
    if "depart" in expected and clock != str(expected["depart"]):
        return False
    if "arrive" in expected and clock != f"a{expected['arrive']}":
        return False
    return (("tile" not in expected or expected["tile"] == [int(x), int(y)])
            and ("facing" not in expected or str(expected["facing"]) == facing))


def compare(expected, spec, locations):
    schedule = npc_schedule(spec)
    place, error = destination(expected["location"], spec, locations)
    actual = {"routes": {}, "calendar_cases": 0}
    if error:
        return actual, error
    examples = {}
    for case in days(expected["when"], [e["when"] for e in expected.get("except", ())]):
        key = selected_key(schedule, case)
        examples.setdefault(key, case)
        actual["calendar_cases"] += 1
    actual["routes"] = {k: schedule[k] for k in examples}
    for key, case in examples.items():
        stops = [stop_matches(s, expected, place) for s in schedule[key].split("/")]
        mode = expected["mode"]
        if mode == "stay":
            home = home_location(spec)
            home_tile = [spec["home_x"], spec["home_y"]]
            actual["start"] = {"location": home, "tile": home_tile}
            satisfied = home == place and expected.get("tile", home_tile) == home_tile and all(stops)
        elif mode == "avoid":
            satisfied = not any(stops)
        else:
            satisfied = any(stops)
        if not satisfied:
            actual["mismatch"] = {**case._asdict(), "weekday": case.weekday, "key": key}
            requirement = {"visit": "至少有一站符合", "stay": "起点及所有站都符合", "avoid": "没有一站符合"}[mode]
            stop = {k: v for k, v in expected.items() if k in ("depart", "arrive", "tile", "facing")}
            origin = f" 当天起点为 {home} {home_tile}。" if mode == "stay" else ""
            return actual, (f"{case.season} 第 {case.day} 日（{case.weekday}，{case.hearts} 心，{case.weather}）"
                            f"选用 {key}。需要{requirement}地点 {place} 和站点条件 {stop}。实际路线为 {schedule[key]}。{origin}")
    return actual, None
