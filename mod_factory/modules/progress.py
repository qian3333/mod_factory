"""剧情进度在每名玩家的游戏存档中独立保存。"""
from .defined import enum, optional


VANILLA_EVENTS = {"739330": "威利在海滩送鱼竿", "733330": "山姆和文森特的海滩三心事件",
                  "100162": "马龙在矿井入口赠剑"}
GATES = {
    "after_choice": optional(enum(()), "项目引用。使用 from 和 outcome 指定事件及所选分支。"),
    "after_event": optional(enum(VANILLA_EVENTS), "玩家看过指定事件。选原版事件 ID，或用 from 引用本包事件。"),
    "after_inspection": optional(enum(()), "项目引用。玩家已经调查过这个交互点。"),
}


def conditions(plan):
    return [f"{query} Current {plan[field]}" for field, query in (
        ("after_choice", "PLAYER_HAS_MAIL"), ("after_event", "PLAYER_HAS_SEEN_EVENT"),
        ("after_inspection", "PLAYER_HAS_SEEN_EVENT")) if field in plan]


def cp_conditions(plan):
    flags = {}
    if "after_choice" in plan:
        flags["HasFlag |contains=" + plan["after_choice"]] = "true"
    for field in ("after_event", "after_inspection"):
        if field in plan:
            flags["HasSeenEvent |contains=" + plan[field]] = "true"
    return flags


def choice_flag(event, outcome):
    return f"{event}.choice.{outcome}"
