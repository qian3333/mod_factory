from .defined import DefinedModule, entry, enum, integer, optional, sentence
from .monsters import MONSTERS
from .npc import CALENDAR, NPC_ASSETS, ROUTE_FIELDS, SOCIAL_FIELDS, TOWNS, WEEKDAYS, NpcModule, npc_errors, npc_files, npc_patches
from .progress import GATES, conditions, cp_conditions
from .recipe import OBJECTS
from .scenes import RANDOM_FIELDS, SCENE_FIELDS, VILLAGERS, scene_errors, scene_patches
from .topics import ANSWERS, topic, topic_errors


WIKI = "https://stardewvalleywiki.com/Modding:"
SEASONS = {"Spring": "春", "Summer": "夏", "Fall": "秋", "Winter": "冬"}
DATES = {"season": enum(SEASONS), "day": integer(1, 28)}
MAIL_DATES = {**DATES, "day": {**DATES["day"], "description": "睡觉寄信的日期。玩家在次日早晨收信。"}}


def dialogue_patches(plan, pack):
    when = cp_conditions(plan)
    if "answers" in plan or when or plan["hearts"] == "0":
        operation = {"Operation": "Append", "Target": ["Entries", plan["weekday"]],
                     "Delimiter": "#$b#", "Value": topic(plan["line"], plan["answers"]) if "answers" in plan else plan["line"]}
        return [{"Action": "EditData", "Target": f"Characters/Dialogue/{plan['npc']}",
                 **({"Update": "OnLocationChange, OnTimeChange, OnDayStart"} if when else {}),
                 "When": {**when, f"Hearts:{plan['npc']}": "{{Range: " + plan["hearts"] + ", 14}}"},
                 "TextOperations": [operation]}]
    return [entry(f"Characters/Dialogue/{plan['npc']}", plan["weekday"] + plan["hearts"], plan["line"])]


def time_errors(plan):
    if any(plan[field] % 100 >= 60 for field in ("start", "end")) or plan["start"] > plan["end"]:
        return ["请使用起始时间不晚于结束时间的有效 24 小时制时间。"]
    return []


def trigger(key, condition, *actions, trigger_id="DayEnding"):
    return entry("Data/TriggerActions", key, {"Id": key, "Trigger": trigger_id, "Condition": condition, "Actions": list(actions)})


def offer_conditions(plan):
    result = conditions(plan)
    if "season" in plan:
        result.insert(0, f"SEASON_DAY {plan['season']} {plan['day']}")
    return result


def calendar_errors(plan):
    if ("season" in plan) != ("day" in plan):
        return ["日期须同时填写 season 和 day。"]
    if "season" not in plan and not GATES.keys() & plan.keys() and plan.get("offer") != "chain":
        return ["请选择日期或一个剧情进度条件。"]
    return []


def mail_errors(plan):
    errors = calendar_errors(plan)
    if ("friend" in plan) != ("hearts" in plan):
        errors.append("好友和心级须同时指定。")
    if ("item_id" in plan) != ("count" in plan):
        errors.append("有附件时须同时填写 item_id 和 count。无附件时省略这两个字段。")
    return errors


def mail_patches(plan, pack):
    key = pack["entry_id"]
    attachment = f"%item id (O){plan['item_id']} {plan['count']} %%" if "item_id" in plan else ""
    message = f"{plan['letter']}{attachment}[#]{plan['name']}"
    query = offer_conditions(plan)
    if "friend" in plan:
        query.append(f"PLAYER_FRIENDSHIP_POINTS Current {plan['friend']} {250 * plan['hearts']}")
    return [entry("Data/mail", key, message), trigger(key, ", ".join(query), f"AddMail Current {key} tomorrow")]


def quest_patches(plan, pack):
    key = pack["entry_id"]
    kind = plan.get("kind", "delivery")
    if kind == "visit":
        quest_type, target = "Location", plan["destination"]
    elif kind == "lost":
        quest_type = "LostItem"
        target = f"{plan['npc']} (O){plan['item_id']} {plan['destination']} {plan['find_x']} {plan['find_y']}"
    elif kind == "slay":
        quest_type, target = "Monster", f"{plan['monster']} {plan['count']}"
        if "npc" in plan:
            target += " " + plan["npc"]
    else:
        quest_type, target = "ItemDelivery", f"{plan['npc']} (O){plan['item_id']} {plan['count']}"
    thanks = plan.get("thanks", "")
    if "reward_item" in plan:
        thanks += f"#$action AddMail Current {key}_reward tomorrow"
    row = "/".join((quest_type, plan["name"], plan["description"], plan["objective"], target, " ".join(quest_successors(plan)) or "-1",
                    str(plan["reward"]), "-1" if plan["reward"] else "", "true", thanks))
    mail = f"{plan['description']}%item quest {key} %%[#]{plan['name']}"
    letters = entry("Data/mail", key, mail)
    if "reward_item" in plan:
        letters["Entries"][key + "_reward"] = f"{plan['thanks']}%item id (O){plan['reward_item']} {plan.get('reward_count', 1)} %%[#]{plan['name']}"
    if plan.get("offer") == "chain":
        return [entry("Data/Quests", key, row)] + ([entry("Data/mail", key + "_reward", letters["Entries"][key + "_reward"])] if "reward_item" in plan else [])
    query = offer_conditions(plan)
    if plan.get("offer") == "meeting":
        event = key + "_offer/" + "/".join(f"GameStateQuery {q}" for q in query)
        x, y = plan.get("meeting_x", 22), plan.get("meeting_y", 5)
        script = (f"none/{x} {y}/farmer {x} {y+1} 0 {plan['npc']} {x} {y} 2/"
                  f'speak {plan["npc"]} "{plan["description"]}"/addQuest {key}/end')
        return [entry("Data/Quests", key, row), letters, entry("Data/Events/" + plan.get("meeting_location", "BusStop"), event, script)]
    return [entry("Data/Quests", key, row), letters, trigger(key, ", ".join(query), f"AddMail Current {key} tomorrow")]


def quest_successors(plan):
    if "next_quest" in plan:
        return [plan["next_quest"]]
    return [row["quest"] for row in plan.get("next_quests", ())]


def quest_errors(plan):
    errors = calendar_errors(plan)
    kind = plan.get("kind", "delivery")
    need = {"delivery": {"npc", "item_id", "count", "thanks"}, "visit": {"destination"}, "slay": {"monster", "count"},
            "lost": {"npc", "item_id", "destination", "find_x", "find_y", "thanks"}}[kind]
    if plan.get("offer") == "meeting":
        need = need | {"npc"}
    if kind == "slay" and "npc" in plan:
        need = need | {"thanks"}
    if not need <= plan.keys():
        errors.append("该任务缺少 " + "、".join(sorted(need - plan.keys())))
    if (kind not in ("delivery", "lost") and "item_id" in plan or kind != "slay" and "monster" in plan
            or kind not in ("visit", "lost") and "destination" in plan or kind in ("visit", "lost") and "count" in plan
            or kind != "lost" and {"find_x", "find_y"} & plan.keys()):
        errors.append("目标字段与任务类型不一致。")
    successors = quest_successors(plan)
    if len(successors) != len(set(successors)) or "next_quest" in plan and "next_quests" in plan:
        errors.append("请使用一种后续委托写法，每项后续委托只填一次。")
    if "reward_item" in plan and (kind == "visit" or "npc" not in plan):
        errors.append("物品奖励需要通过交付、归还失物或讨伐汇报对白发放。")
    meeting = {"meeting_location", "meeting_x", "meeting_y"} & plan.keys()
    if meeting and (len(meeting) != 3 or plan.get("offer") != "meeting"):
        errors.append("自选会面地点须在 meeting 模式中提供地点和两个坐标。")
    if plan.get("offer") == "chain" and ({"season", "day"} | GATES.keys()) & plan.keys():
        errors.append("后续任务由前一任务发放，不能再指定日期或触发条件。")
    if "reward_item" not in plan:
        if "reward_count" in plan:
            errors.append("reward_count 需要 reward_item。")
        if plan["reward"] == 0:
            errors.append("任务须提供金币或物品奖励。")
    return errors


def collection_patches(plan, pack):
    key = pack["entry_id"]
    labels = {key + "_name": plan["name"], key + "_description": plan["description"], key + "_objective": plan["objective"]}
    order = {
        "Name": f"[{key}_name]", "Text": f"[{key}_description]", "Requester": "Robin", "Duration": "Week",
        "Repeatable": plan.get("repeatable", "False"), "RequiredTags": "", "OrderType": "", "SpecialRule": "",
        "Objectives": [{"Type": "Donate", "Text": f"[{key}_objective]", "RequiredCount": str(plan["count"]),
                        "Data": {"DropBox": "RobinWood", "DropBoxGameLocation": "ScienceHouse",
                                 "DropBoxIndicatorLocation": "10.5 18", "AcceptedContextTags": plan["item_tag"]}}],
        "Rewards": [{"Type": "Money", "Data": {"Amount": str(plan["reward"])}}],
    }
    order["Duration"] = plan.get("duration", "Week")
    return [entry("Data/SpecialOrders", key, order),
            {"Action": "EditData", "Target": "Strings/SpecialOrderStrings", "Entries": labels}]


SCENE_EXAMPLE = {"location": "BusStop", "x": 4, "y": 5, "line": "一个宁静的早晨。"}
DELIVERY = {"item_id": enum(OBJECTS), "count": integer(1, 999)}
MONEY = integer(1, 100000)


class QuestModule(DefinedModule):
    @property
    def EXPORTS(self):
        return {**super().EXPORTS, "event-data": (None, "event-data.json")}

    def export_indices(self, plan):
        if plan.get("offer") == "chain":
            return {"quests": 0, **({"mail-data": 1} if "reward_item" in plan else {})}
        if plan.get("offer") == "meeting":
            return {"quests": 0, "mail-data": 1, "event-data": 2}
        return self.exports


STORY_MODULES = (
    NpcModule("npc", "NPC", "新增一名村民。项目可同时创建多名村民并登记亲友关系。可指定初见和日常对白、性别、礼物偏好与收礼回应。"
              "可与原版村民互相登记称呼、添加好感话题、设置住所。routes 支持日期、星期、季节、好感和雨天。旧版 daily_route、rain_route 使用固定站点。",
                  {"birth_season": enum(SEASONS), "birth_day": integer(1, 28), "home_x": integer(0, 200),
                   "home_y": integer(0, 200), "greeting": sentence(160), **SOCIAL_FIELDS, **ROUTE_FIELDS, **CALENDAR}, npc_patches,
                  {"birth_season": "Summer", "birth_day": 7, "home_x": 22, "home_y": 5, "greeting": "今天的风很舒服。"},
                  "在公交站新增一名叫栖林的角色。出生在夏季第七日，站在 22,5。初次见面说今天的风很舒服。",
                  WIKI + "NPC_data", {"characters": 0}, NPC_ASSETS, validate=npc_errors, generated=npc_files),
    DefinedModule("dialogue", "对白", "为现有 NPC 添加在指定星期及好感等级可选的对白，或在星期对白后追加可重复的选项。",
                  {**GATES, "npc": enum(VILLAGERS), "weekday": enum(WEEKDAYS), "hearts": enum(("0", "2", "4", "6", "8", "10")),
                   "line": sentence(260), "answers": optional(ANSWERS, "在现有星期对白后追加提问。")}, dialogue_patches,
                  {"npc": "Penny", "weekday": "Mon", "hearts": "4", "line": "我给图书馆带了一本新书。"},
                  "给潘妮添加周一四心对白，我给图书馆带了一本新书。", WIKI + "Dialogue", {"dialogue-data": 0},
                  validate=lambda p: topic_errors(p["line"], p["answers"]) if "answers" in p else []),
    DefinedModule("event", "剧情事件", "地图事件支持演员、移动、对白和分支。可衔接原版事件，以选项调整好感或开启限时谈话。支持概率、时段、天气和冷却。",
                  {**SCENE_FIELDS, **RANDOM_FIELDS}, scene_patches, SCENE_EXAMPLE, "在公交站 4,5 触发一幕事件，提示一个宁静的早晨。",
                  WIKI + "Event_data", {"event-data": 0}, validate=scene_errors),
    DefinedModule("festival", "日期活动", "指定季节、日期和时段，在地图中演出，可编排移动、对白、分支并发放一次金币奖励。",
                  {**SCENE_FIELDS, **DATES, "start": integer(600, 2600), "end": integer(600, 2600), "reward": MONEY},
                  scene_patches, {**SCENE_EXAMPLE, "season": "Summer", "day": 5, "start": 900, "end": 1400, "reward": 50},
                  "夏季第 5 天 9 至 14 点在公交站举办小活动，提示一个宁静的早晨并发放 50 金币。",
                  WIKI + "Event_data", {"event-data": 0}, validate=scene_errors),
    DefinedModule("mail", "信件", "在指定日期或满足剧情进度后的次晨送达信件。可附带物品，也可设置好感门槛。",
                  {**GATES, **{k: optional(v) for k, v in {**MAIL_DATES, **DELIVERY}.items()},
                   "letter": sentence(320), "friend": optional(enum(VILLAGERS)),
                   "hearts": optional(integer(0, 10))}, mail_patches,
                  {"season": "Spring", "day": 2, "item_id": "388", "count": 5, "letter": "给你留了一些木材。"},
                  "春季第 2 天睡觉后寄出一封信，写给你留了一些木材，附 5 个木材。", WIKI + "Mail_data",
                  {"mail-data": 0, "triggers": 1}, validate=mail_errors),
    QuestModule("quest", "任务", "支持交付、到访、失物归还、讨伐。含发放委托的信件、金币和交付次日的物品谢礼。支持多项后续任务。",
                  {**GATES, **{k: optional(v) for k, v in {**MAIL_DATES, **DELIVERY}.items()},
                   "npc": optional(enum(VILLAGERS)), "objective": sentence(120), "thanks": optional(sentence(180)),
                   "kind": optional(enum(("delivery", "visit", "slay", "lost"))), "destination": optional(enum(TOWNS)),
                   "find_x": optional(integer(0, 200)), "find_y": optional(integer(0, 200)),
                   "monster": optional(enum(MONSTERS)),
                   "next_quest": optional(enum(())), "meeting_location": optional(enum(TOWNS)),
                   "next_quests": optional({"min_rows": 1, "max_rows": 16, "rows": {"quest": enum(())}}),
                   "meeting_x": optional(integer(0, 200)), "meeting_y": optional(integer(0, 199)),
                   "reward": integer(0, 100000),
                   "offer": optional(enum(("letter", "meeting", "chain")), "letter 入睡后寄信，meeting 在地图会面，chain 仅由前一任务发放。"),
                   "reward_item": optional(enum(OBJECTS)), "reward_count": optional(integer(1, 999))},
                  quest_patches, {"season": "Spring", "day": 2, "item_id": "388", "count": 5, "npc": "Robin",
                                   "objective": "给罗宾送去 5 个木材。", "thanks": "谢谢你帮我补充材料。", "reward": 120},
                  "春 2 睡觉后寄信发任务，给罗宾交 5 木材后拿 120 金。", WIKI + "Quest_data",
                  {"quests": 0, "mail-data": 1, "triggers": 2}, validate=quest_errors),
    DefinedModule("collection", "收集订单", "在原版特别订单面板提供捐赠订单，可指定持续时间和能否重复。使用罗宾已有的捐赠点。",
                  {"item_tag": enum({"item_wood": "木材", "item_hardwood": "硬木"}), "count": integer(1, 999),
                   "objective": sentence(140), "reward": MONEY, "duration": optional(enum(("Week", "TwoWeeks", "Month"))),
                   "repeatable": optional(enum(("True", "False")))}, collection_patches,
                  {"item_tag": "item_hardwood", "count": 10, "objective": "往罗宾的收集箱交 10 个硬木。", "reward": 300},
                  "做一条罗宾的收集订单，向她的收集箱提交 10 个硬木，奖励 300 金币。", WIKI + "Special_orders",
                  {"orders": 0, "order-text": 1}),
)
