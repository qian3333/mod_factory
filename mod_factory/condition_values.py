"""用已通过模块检查的方案核对玩家指定的玩法条件。"""
from itertools import zip_longest

from . import schedule_conditions
from .content import same_value
from .modules.npc import npc_schedule


def _usual_difference(schedule):
    if "rain" not in schedule:
        return None
    for case in schedule_conditions.days({"weather": "rain"}):
        key = schedule_conditions.selected_key(schedule, case._replace(weather="dry"))
        rainy_key = schedule_conditions.selected_key(schedule, case)
        routine, rain = schedule[key], schedule[rainy_key]
        if routine == rain:
            continue
        steps = zip_longest(routine.split("/"), rain.split("/"), fillvalue="日程结束")
        for number, (normal_stop, rain_stop) in enumerate(steps, 1):
            if normal_stop != rain_stop:
                return (f"雨天应沿用 {key} 日程。第 {number} 站平时为 {normal_stop!r}，"
                        f"rain 中为 {rain_stop!r}。")
    return None


def _rain_difference(expected, spec, locations):
    mode = expected["mode"]
    if mode == "usual":
        return _usual_difference(npc_schedule(spec))
    if mode == "custom":
        return None if "rain" in npc_schedule(spec) else "方案需要专用雨天日程。生成的日程缺少 rain。"

    _, error = schedule_conditions.compare({**expected, "when": {"weather": "rain"}}, spec, locations)
    return error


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
    if kind == "npc_schedule":
        return schedule_conditions.compare(expected, spec, locations or {})[1]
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
