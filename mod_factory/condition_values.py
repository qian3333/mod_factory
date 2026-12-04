"""用已通过模块检查的方案核对玩家指定的玩法条件。"""
from itertools import zip_longest

from .content import same_value
from .modules.npc import SEASON_KEYS, TOWNS, npc_schedule


def _date_before_rain(key):
    # 村民先选指定日期的日程，再选 rain，最后选星期或季节。
    first, _, last = key.partition("_")
    return first.isdecimal() or (first in SEASON_KEYS and last.isdecimal())


def _usual_difference(schedule):
    rain = schedule.get("rain")
    if rain is None:
        return None
    for key, routine in schedule.items():
        if key == "rain" or _date_before_rain(key) or routine == rain:
            continue
        steps = zip_longest(routine.split("/"), rain.split("/"), fillvalue="日程结束")
        for number, (normal_stop, rain_stop) in enumerate(steps, 1):
            if normal_stop != rain_stop:
                return (f"雨天应沿用 {key} 日程。第 {number} 站平时为 {normal_stop!r}，"
                        f"rain 中为 {rain_stop!r}。")
    return None


def _rain_difference(expected, spec, locations):
    schedule = npc_schedule(spec)
    mode = expected["mode"]
    if mode == "usual":
        return _usual_difference(schedule)
    if mode == "custom":
        return None if "rain" in schedule else "方案需要专用雨天日程。生成的日程缺少 rain。"

    requested = expected["location"]
    if requested == "home":
        destination = spec.get("home_location", "BusStop")
    elif requested in TOWNS:
        if requested in locations and locations[requested] != requested:
            return f"地点 {requested!r} 同时是原版地点 ID 和项目地图名。请明确目的地。"
        destination = requested
    elif requested in locations:
        destination = locations[requested]
    elif requested in locations.values():
        destination = requested
    else:
        return f"雨天目的地 {requested!r} 缺少唯一的游戏地点 ID。"

    for key, script in schedule.items():
        if "rain" in schedule and key != "rain" and not _date_before_rain(key):
            continue
        stops = [step.split()[1] for step in script.split("/")]
        if mode == "visit" and destination not in stops:
            return f"雨天应到访 {destination}。适用的 {key} 日程只到访了 {'、'.join(dict.fromkeys(stops))}。"
        if mode == "stay" and any(place != destination for place in stops):
            return f"雨天各站都应位于 {destination}。适用的 {key} 日程包含 {'、'.join(dict.fromkeys(stops))}。"
    return None


def condition_difference(check, spec, previous=None, locations=None) -> str | None:
    """返回首项具体差异。locations 将项目地图的唯一名称映射为游戏地点 ID。"""
    kind, expected = check["kind"], check["expected"]
    if kind == "event_hearts":
        if spec.get("friend") == expected["friend"] and same_value(spec.get("hearts"), expected["hearts"]):
            return None
        return (f"事件需要 {expected['friend']} 达到 {expected['hearts']} 心。"
                f"方案中 friend={spec.get('friend', '未设置')}，hearts={spec.get('hearts', '未设置')}。")
    if kind == "npc_rain":
        return _rain_difference(expected, spec, locations or {})
    if kind == "forbid_field":
        field = expected["field"]
        if expected["mode"] == "preserve" and previous is not None and field in previous:
            if field in spec and same_value(spec[field], previous[field]):
                return None
            actual = repr(spec[field]) if field in spec else "未设置"
            return f"{field} 须保留原值 {previous[field]!r}。方案中的值为 {actual}。"
        if field in spec:
            return f"方案须省略 {field}。当前值为 {spec[field]!r}。"
        return None
    raise ValueError(f"无法比较玩法条件 {kind!r}。")
