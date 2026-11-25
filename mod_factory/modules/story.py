from .defined import Asset, DefinedModule, entry, enum, integer, load, sentence
from .recipe import OBJECTS


WIKI = "https://stardewvalleywiki.com/Modding:"
SEASONS = {"Spring": "春", "Summer": "夏", "Fall": "秋", "Winter": "冬"}
VILLAGERS = {"Abigail": "阿比盖尔", "Clint": "克林特", "Gus": "格斯", "Leah": "莉亚", "Lewis": "刘易斯",
             "Marnie": "玛妮", "Penny": "潘妮", "Pierre": "皮埃尔", "Robin": "罗宾", "Willy": "威利"}
NPC_ASSETS = {"sprite": Asset("assets/npc.png", 64, 128), "portrait": Asset("assets/portrait.png", 64, 64)}
DATES = {"season": enum(SEASONS), "day": integer(1, 28)}
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def npc_patches(plan, pack):
    name = pack["entry_id"]
    return [
        entry("Data/Characters", name, {
            "DisplayName": plan["name"], "BirthSeason": plan["birth_season"], "BirthDay": plan["birth_day"],
            "HomeRegion": "Town", "CanBeRomanced": False,
            "Home": [{"Id": "Default", "Location": "BusStop", "Tile": {"X": plan["home_x"], "Y": plan["home_y"]}, "Direction": "down"}],
        }),
        load(f"Characters/{name}", NPC_ASSETS["sprite"].filename),
        load(f"Portraits/{name}", NPC_ASSETS["portrait"].filename),
        load(f"Characters/Dialogue/{name}", "assets/dialogue.json"),
        load(f"Characters/schedules/{name}", "assets/schedule.json"),
    ]


def npc_files(plan, pack):
    home = f"BusStop {plan['home_x']} {plan['home_y']} 2"
    return {"assets/dialogue.json": {"Introduction": plan["greeting"], "fallBack": plan["greeting"],
                                    **dict.fromkeys(WEEKDAYS, plan["greeting"])},
            "assets/schedule.json": {"default": f"610 {home}"}}


def dialogue_patches(plan, pack):
    key = f"{plan['weekday']}{plan['hearts']}"
    return [entry(f"Characters/Dialogue/{plan['npc']}", key, plan["line"])]


def scene_patches(plan, pack):
    key = pack["entry_id"]
    commands = ["none", "-1000 -1000", f"farmer {plan['x']} {plan['y']} 2", f'message "{plan["line"]}"']
    if "reward" in plan:
        key += f"/GameStateQuery SEASON_DAY {plan['season']} {plan['day']}/Time {plan['start']} {plan['end']}"
        commands.append(f"action AddMoney {plan['reward']}")
    commands.append("end")
    return [entry(f"Data/Events/{plan['location']}", key, "/".join(commands))]


def time_errors(plan):
    if any(plan[field] % 100 >= 60 for field in ("start", "end")) or plan["start"] > plan["end"]:
        return ["请使用起始时间不晚于结束时间的有效 24 小时制时间。"]
    return []


def trigger(key, condition, *actions, trigger_id="DayEnding"):
    return entry("Data/TriggerActions", key, {"Id": key, "Trigger": trigger_id, "Condition": condition, "Actions": list(actions)})


def mail_patches(plan, pack):
    key = pack["entry_id"]
    message = f"{plan['letter']}%item id (O){plan['item_id']} {plan['count']} %%[#]{plan['name']}"
    return [entry("Data/mail", key, message),
            trigger(key, f"SEASON_DAY {plan['season']} {plan['day']}", f"AddMail Current {key} tomorrow")]


def quest_patches(plan, pack):
    key = pack["entry_id"]
    delivery = f"{plan['npc']} (O){plan['item_id']} {plan['count']}"
    row = "/".join(("ItemDelivery", plan["name"], plan["description"], plan["objective"], delivery, "-1",
                    str(plan["reward"]), "-1", "true", plan["thanks"]))
    mail = f"{plan['description']}%item quest {key} %%[#]{plan['name']}"
    return [entry("Data/Quests", key, row), entry("Data/mail", key, mail),
            trigger(key, f"SEASON_DAY {plan['season']} {plan['day']}", f"AddMail Current {key} tomorrow")]


def collection_patches(plan, pack):
    key = pack["entry_id"]
    labels = {key + "_name": plan["name"], key + "_description": plan["description"], key + "_objective": plan["objective"]}
    order = {
        "Name": f"[{key}_name]", "Text": f"[{key}_description]", "Requester": "Robin", "Duration": "Week",
        "Repeatable": "False", "RequiredTags": "", "OrderType": "", "SpecialRule": "",
        "Objectives": [{"Type": "Donate", "Text": f"[{key}_objective]", "RequiredCount": str(plan["count"]),
                        "Data": {"DropBox": "RobinWood", "DropBoxGameLocation": "ScienceHouse",
                                 "DropBoxIndicatorLocation": "10.5 18", "AcceptedContextTags": plan["item_tag"]}}],
        "Rewards": [{"Type": "Money", "Data": {"Amount": str(plan["reward"])}}],
    }
    return [entry("Data/SpecialOrders", key, order),
            {"Action": "EditData", "Target": "Strings/SpecialOrderStrings", "Entries": labels}]


SCENE_FIELDS = {"location": enum({"BusStop": "公交站", "Town": "鹈鹕镇"}), "x": integer(1, 70), "y": integer(1, 70),
                "line": sentence(240)}
SCENE_EXAMPLE = {"location": "BusStop", "x": 4, "y": 5, "line": "一个宁静的早晨。"}
DELIVERY = {"item_id": enum(OBJECTS), "count": integer(1, 999)}
MONEY = integer(1, 100000)


STORY_MODULES = (
    DefinedModule("npc", "NPC", "在公交站新增一名可对话的常驻 NPC。提供精灵表和一张立绘。",
                  {"birth_season": enum(SEASONS), "birth_day": integer(1, 28), "home_x": integer(1, 35),
                   "home_y": integer(1, 20), "greeting": sentence(160)}, npc_patches,
                  {"birth_season": "Summer", "birth_day": 7, "home_x": 4, "home_y": 5, "greeting": "今天的风很舒服。"},
                  "在公交站新增一名叫栖林的角色。出生在夏季第七日，站在 4,5。初次见面说今天的风很舒服。",
                  WIKI + "NPC_data", {"characters": 0}, NPC_ASSETS, generated=npc_files),
    DefinedModule("dialogue", "对白", "为现有 NPC 添加在指定星期及好感等级可选的对白。",
                  {"npc": enum(VILLAGERS), "weekday": enum(WEEKDAYS), "hearts": enum(("2", "4", "6", "8", "10")),
                   "line": sentence(260)}, dialogue_patches,
                  {"npc": "Penny", "weekday": "Mon", "hearts": "4", "line": "我给图书馆带了一本新书。"},
                  "给潘妮添加周一四心对白，我给图书馆带了一本新书。", WIKI + "Dialogue", {"dialogue-data": 0}),
    DefinedModule("event", "剧情事件", "进入指定原版地图时触发一次单幕文字演出。",
                  SCENE_FIELDS, scene_patches, SCENE_EXAMPLE, "在公交站 4,5 触发一幕事件，提示一个宁静的早晨。",
                  WIKI + "Event_data", {"event-data": 0}),
    DefinedModule("festival", "日期活动", "指定季节、日期和时段，在原版地图演出一幕并发放一次金币奖励。",
                  {**SCENE_FIELDS, **DATES, "start": integer(600, 2600), "end": integer(600, 2600), "reward": MONEY},
                  scene_patches, {**SCENE_EXAMPLE, "season": "Summer", "day": 5, "start": 900, "end": 1400, "reward": 50},
                  "夏季第 5 天 9 至 14 点在公交站举办小活动，提示一个宁静的早晨并发放 50 金币。",
                  WIKI + "Event_data", {"event-data": 0}, validate=time_errors),
    DefinedModule("mail", "信件", "在指定日期睡觉后投递一次含原版物品附件的信。",
                  {**DATES, **DELIVERY, "letter": sentence(320)}, mail_patches,
                  {"season": "Spring", "day": 2, "item_id": "388", "count": 5, "letter": "给你留了一些木材。"},
                  "春季第 2 天睡觉后寄出一封信，写给你留了一些木材，附 5 个木材。", WIKI + "Mail_data",
                  {"mail-data": 0, "triggers": 1}),
    DefinedModule("quest", "交付任务", "用信件一次性发放任务。向现有 NPC 交付原版物品，领取金币。",
                  {**DATES, **DELIVERY, "npc": enum(VILLAGERS), "objective": sentence(120), "thanks": sentence(180), "reward": MONEY},
                  quest_patches, {"season": "Spring", "day": 2, "item_id": "388", "count": 5, "npc": "Robin",
                                   "objective": "给罗宾送去 5 个木材。", "thanks": "谢谢你帮我补充材料。", "reward": 120},
                  "春 2 睡觉后寄信发任务，给罗宾交 5 木材后拿 120 金。", WIKI + "Quest_data",
                  {"quests": 0, "mail-data": 1, "triggers": 2}),
    DefinedModule("collection", "收集订单", "在原版特别订单面板提供一次性捐赠订单，使用罗宾已有的捐赠点。",
                  {"item_tag": enum({"item_wood": "木材", "item_hardwood": "硬木"}), "count": integer(1, 999),
                   "objective": sentence(140), "reward": MONEY}, collection_patches,
                  {"item_tag": "item_hardwood", "count": 10, "objective": "往罗宾的收集箱交 10 个硬木。", "reward": 300},
                  "做一条罗宾的收集订单，向她的收集箱提交 10 个硬木，奖励 300 金币。", WIKI + "Special_orders",
                  {"orders": 0, "order-text": 1}),
)
