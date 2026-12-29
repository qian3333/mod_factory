from .defined import Asset, DefinedModule, entry, enum, integer, optional, sentence
from .farm import FARM_MODULES, machine_patches
from .monsters import MONSTERS, monster_name
from .recipe import OBJECTS, UNLOCK_SKILLS
from .story import WIKI, trigger
from .scenes import question_command
from .world import COORD, MAP_ASSETS, MAP_COORD, WORLD_MODULES, map_asset_errors, map_errors, map_patches


FTM_ID = "Esca.FarmTypeManager"
FTM_VERSION = "1.23.0"
FTM_SOURCE = "https://github.com/Esca-MMC/FarmTypeManager#content-packs"
BETAS_ID = "Spiderbuttons.BETAS"
BETAS_VERSION = "3.3.4"
BETAS_SOURCE = "https://stardew.button.gay/docs/betas/tractions"
AUTOMATE = "https://github.com/Pathoschild/StardewMods/blob/stable/Automate/docs/README.md"
SMAPI = "https://github.com/Pathoschild/SMAPI"
MACHINE = next(module for module in FARM_MODULES if module.KEY == "machine")
MAP = next(module for module in WORLD_MODULES if module.KEY == "map")
RUNTIME_ASSETS = {"runtime": Asset("assets/ModFactoryRuntime.dll")}
ENCOUNTERS = "ModFactory.Encounters"
PROFILES = "Mods/" + ENCOUNTERS + "/Profiles"
RUSH_DEPENDENCY = (("behavior", "rush", ENCOUNTERS, "1.0.0"),)


def no_patches(plan, pack):
    return []


def companion_manifest(plan, pack, suffix):
    return {"Name": plan["name"], "Description": plan["description"], "Author": pack["author"],
            "Version": pack["version"], "UniqueID": pack["mod_id"] + suffix, "MinimumApiVersion": "4.4.0",
            "Dependencies": [{"UniqueID": pack["mod_id"], "IsRequired": True}]}


def ftm_bundle(plan, pack):
    location = plan.get("location", pack["entry_id"])
    tile = f"{plan['spawn_x']},{plan['spawn_y']}"
    settings = {"HP": plan["health"], "CurrentHP": plan["health"], "Damage": plan["damage"], "EXP": plan["experience"],
                "ExtraLoot": False, "Loot": [int(plan["loot_id"])], "SeesPlayersAtSpawn": True}
    if "slime_color" in plan:
        settings["Color"] = SLIME_COLORS[plan["slime_color"]]
    elif "monster" not in plan:
        settings["Color"] = "119 84 193"  # 旧方案使用紫色史莱姆外观。
    if "sight" in plan:
        settings.update(SightRange=plan["sight"], SeesPlayersAtSpawn=False)
    monster = "ModFactoryEncounters.RushSlime" if plan.get("behavior") == "rush" else monster_name(plan).lower()
    hour = plan.get("spawn_time", 600)
    spawn = {"UniqueAreaID": pack["entry_id"], "MapName": location, "MinimumSpawnsPerDay": 1, "MaximumSpawnsPerDay": 1,
             "IncludeCoordinates": [f"{tile}/{tile}"], "IncludeTerrainTypes": [], "ExcludeTerrainTypes": [],
             "DaysUntilSpawnsExpire": 1, "StrictTileChecking": "High",
             "SpawnTiming": {"StartTime": hour, "EndTime": hour, "OnlySpawnIfAPlayerIsPresent": False},
             "MonsterTypes": [{"MonsterName": monster, "Settings": settings}]}
    data = {"ForageSpawnEnabled": False, "LargeObjectSpawnEnabled": False, "OreSpawnEnabled": False,
            "MonsterSpawnEnabled": True, "Monster_Spawn_Settings": {"Areas": [spawn]}}
    manifest = companion_manifest(plan, pack, ".FTM")
    manifest["ContentPackFor"] = {"UniqueID": FTM_ID, "MinimumVersion": FTM_VERSION}
    if plan.get("behavior") == "rush":
        manifest["Dependencies"].append({"UniqueID": ENCOUNTERS, "MinimumVersion": "1.0.0", "IsRequired": True})
    folder = f"[FTM] {pack['mod_id']}"
    return {f"{folder}/manifest.json": manifest, f"{folder}/content.json": data}


def merge_ftm_bundle(merged, bundle, mod_id):
    """每个任务先独立验证。合包时合并区域及冲刺运行时依赖。"""
    if not merged:
        merged.update(bundle)
        return
    folder = f"[FTM] {mod_id}/"
    content, manifest = folder + "content.json", folder + "manifest.json"
    merged[content]["Monster_Spawn_Settings"]["Areas"].extend(bundle[content]["Monster_Spawn_Settings"]["Areas"])
    required = merged[manifest]["Dependencies"]
    for dependency in bundle[manifest]["Dependencies"]:
        if dependency not in required:
            required.append(dependency)


def enemy_patches(plan, pack):
    if plan.get("behavior") != "rush":
        return []
    location = plan.get("location", pack["entry_id"])
    position = f"{location}:{plan['spawn_x']}:{plan['spawn_y']}"
    return [entry(PROFILES, position, {"Sight": plan.get("sight", 6), "WindupMs": plan.get("windup_ms", 700),
                  "RushMs": plan.get("rush_ms", 450), "CooldownMs": plan.get("cooldown_ms", 1200)})]


def enemy_errors(plan):
    if plan.get("monster", "Green_Slime") != "Green_Slime" and (plan.get("behavior") == "rush" or "slime_color" in plan):
        return ["rush 和 slime_color 仅适用于 Green_Slime。其他怪物使用自己的原版行动和外观。"]
    if plan.get("behavior") != "rush" and {"windup_ms", "rush_ms", "cooldown_ms"} & plan.keys():
        return ["蓄力、冲刺和冷却时间需要 rush 行为。"]
    hour = plan.get("spawn_time", 600)
    return ["刷怪时刻须为有效的十分钟刻度。"] if hour % 100 >= 60 or hour % 10 else []


def dungeon_patches(plan, pack):
    key = pack["entry_id"]
    condition = f'LOCATION_NAME Target {key}, ITEM_ID Target "{monster_name(plan)}"'
    reward = trigger(key + "_clear", condition, f"AddMoney {plan['reward']}", trigger_id="Spiderbuttons.BETAS_MonsterKilled")
    if "monster" in plan:
        reward["Entries"][key + "_clear"]["MarkActionApplied"] = True
    return [*map_patches(plan, pack), reward, *enemy_patches(plan, pack)]


def dungeon_assets(plan, assets):
    return map_asset_errors(plan, assets) or map_asset_errors(
        {**plan, "exit_x": plan["spawn_x"], "exit_y": plan["spawn_y"]}, assets
    )


def dungeon_errors(plan):
    if (plan["spawn_x"], plan["spawn_y"]) in {(plan["exit_x"], plan["exit_y"]), (plan["arrive_x"], plan["arrive_y"])}:
        return ["刷怪点须与出入口分开。"]
    return map_errors(plan) + enemy_errors(plan)


def skill_patches(plan, pack):
    key, skill = pack["entry_id"], plan["skill"]
    xp = trigger(key + "_xp", f"PLAYER_BASE_{skill.upper()}_LEVEL Current 0 9",
                 f"Spiderbuttons.BETAS_AddExperience {plan['experience']} {skill}", trigger_id="DayStarted")
    if plan.get("frequency") == "daily":
        xp["Entries"][key + "_xp"]["MarkActionApplied"] = False
    reward = trigger(key + "_reward", f"PLAYER_BASE_{skill.upper()}_LEVEL Current {plan['level']}",
                     f"AddMoney {plan['reward']}", trigger_id="DayStarted")
    xp["Entries"].update(reward["Entries"])
    return [xp]


def quiz_patches(plan, pack):
    if "rounds" in plan or "right_position" in plan:
        commands = ["none", "-1000 -1000", f"farmer {plan['x']} {plan['y']} 2", "pause 100"]
        for row in [plan, *plan.get("rounds", [])]:
            options = [(row["right"], [f'money {row["reward"]}']), (row["wrong"], ['message "这次答错了。"'])]
            if row.get("right_position", "first") == "second":
                options.reverse()
            commands.append(question_command(row["question"], options))
        return [entry("Data/Events/BusStop", pack["entry_id"] + "/", "/".join([*commands, "end"]))]
    prompt = f"{plan['question']}#{plan['right']}#{plan['wrong']}"
    success = f"money {plan['reward']}"
    failure = 'message "这次答错了。"'
    script = f"none/-1000 -1000/farmer {plan['x']} {plan['y']} 2/pause 100/quickQuestion {prompt}(break){success}(break){failure}/end"
    return [entry("Data/Events/BusStop", pack["entry_id"] + "/", script)]


def quiz_errors(plan):
    for row in [plan, *plan.get("rounds", [])]:
        words = (row["question"], row["right"], row["wrong"])
        if row["right"] == row["wrong"] or any("(break)" in word.lower() for word in words):
            return ["答题选项须不同，文本不得包含事件分支标记。"]
    return []


def runtime_bundle(plan, pack):
    folder = f"[SMAPI] {pack['mod_id']}"
    manifest = companion_manifest(plan, pack, ".Runtime")
    dll = "ModFactoryRuntime.dll"
    manifest["EntryDll"] = dll
    if "panel_text" in plan:
        config = {"Mode": "hud", "PanelText": plan["panel_text"], "ToggleKey": plan["toggle_key"]}
        if "display" in plan:
            config["ShowOnLoad"] = plan["display"] == "on_load"
    else:
        config = {"Mode": "clock", "ClockPercent": plan["percent"]}
        if "location" in plan:
            config["ClockLocation"] = plan["location"]
    return {f"{folder}/manifest.json": manifest, f"{folder}/config.json": config,
            f"{folder}/{dll}": RUNTIME_ASSETS["runtime"].filename}


SLIME_COLORS = {"purple": "119 84 193", "green": "80 190 80", "blue": "70 135 230", "red": "210 70 70"}
MONSTER_FIELDS = {"monster": optional(enum(MONSTERS), "填写用户指定的怪物。旧方案省略时沿用紫色史莱姆。"),
    "slime_color": optional(enum(SLIME_COLORS)), "health": integer(1, 1000), "damage": integer(1, 50), "experience": integer(0, 200), "loot_id": enum(OBJECTS),
    "spawn_time": optional(integer(600, 2550)), "behavior": optional(enum(("vanilla", "rush")), "rush 需要 ModFactory.Encounters 1.0.0。"),
    "sight": optional(integer(1, 16)), "windup_ms": optional(integer(100, 5000)), "rush_ms": optional(integer(100, 2000)),
    "cooldown_ms": optional(integer(100, 10000))}
MONSTER_PLAN = {"health": 45, "damage": 7, "experience": 5, "loot_id": "390"}
QUIZ = {"question": sentence(120), "right": sentence(60), "wrong": sentence(60), "reward": integer(1, 10000)}
POSITION = enum(("first", "second"))


RUNTIME_MODULES = (
    DefinedModule("enemy", "敌人", "在指定格子和时刻生成原版怪物，包括蝙蝠、骷髅和岩石蟹。可设生命、掉落和经验。仅绿史莱姆另支持蓄力冲刺。",
                  {"location": enum({"Backwoods": "边远森林", "Mountain": "山区"}), "spawn_x": COORD, "spawn_y": COORD, **MONSTER_FIELDS},
                  enemy_patches, {"location": "Backwoods", "spawn_x": 13, "spawn_y": 9, **MONSTER_PLAN},
                  "在边远森林 13,9 刷出紫岩史莱姆，45 生命、7 伤害、5 经验，掉落石头。", FTM_SOURCE,
                  dependencies={FTM_ID: FTM_VERSION}, sibling=ftm_bundle, validate=enemy_errors, conditional_dependencies=RUSH_DEPENDENCY),
    DefinedModule("dungeon", "地牢", "新增可往返的战斗地图，内含一个刷怪点、怪物属性和首次击败奖励。仅额外刷怪点使用 enemy。",
                  {**MAP.fields, "spawn_x": MAP_COORD, "spawn_y": MAP_COORD, **MONSTER_FIELDS, "reward": integer(1, 10000)},
                  dungeon_patches, {**MAP.example, "spawn_x": 3, "spawn_y": 2, **MONSTER_PLAN, "reward": 150},
                  "在云影小院添加一只史莱姆，坐标 3,2，首次击败奖励 150 金。原版与小院位置沿用地图示例。",
                  FTM_SOURCE, {"locations": 0, "triggers": 4}, MAP_ASSETS, validate=dungeon_errors, validate_assets=dungeon_assets,
                  dependencies={FTM_ID: FTM_VERSION, BETAS_ID: BETAS_VERSION}, sibling=ftm_bundle, conditional_dependencies=RUSH_DEPENDENCY),
    DefinedModule("skill", "技能成长", "在符合条件的早晨给予一次或每日经验。达到基础等级后在早晨给予一次金币奖励。",
                  {"skill": enum(UNLOCK_SKILLS), "experience": integer(1, 2000), "level": integer(1, 10),
                   "frequency": optional(enum(("once", "daily"))), "reward": integer(1, 10000)},
                  skill_patches, {"skill": "Foraging", "experience": 100, "level": 2, "reward": 100},
                  "早晨给 100 采集经验一次。采集到 2 级后给一次 100 金奖励。", BETAS_SOURCE,
                  {"triggers": 0}, dependencies={BETAS_ID: BETAS_VERSION}),
    DefinedModule("automation", "自动化", "为小桶、罐头瓶或熔炉添加加工规则，由 Automate 处理相邻箱子的原料和产物。",
                  MACHINE.fields, machine_patches, MACHINE.example, MACHINE.request + " 通过 Automate 连接相邻箱子。",
                  AUTOMATE, {"machines": 0}, dependencies={"Pathoschild.Automate": "2.2.4"}),
    DefinedModule("interface", "游戏界面", "通过键盘或手柄开关一块简短的 HUD 信息。需提供仓库运行时项目的编译产物。",
                  {"panel_text": sentence(80), "toggle_key": enum({"F7": "键盘 F7", "F8": "键盘 F8", "LeftStick": "手柄左摇杆按下"}),
                   "display": optional(enum(("toggle", "on_load")))},
                  no_patches, {"panel_text": "今日目标：收集木材", "toggle_key": "F8"}, "按 F8 显示或隐藏今日目标：收集木材。",
                  SMAPI, ASSETS=RUNTIME_ASSETS, sibling=runtime_bundle),
    DefinedModule("balance", "时钟倍率", "调整单人存档的全局时间推进速度。菜单、剧情和原版暂停时不推进。需提供运行时 DLL。",
                  {"percent": integer(50, 200), "location": optional(enum(("Farm", "Town", "Mine", "BusStop", "Mountain")))},
                  no_patches, {"percent": 75}, "让单人游戏的时钟以 75% 的倍率推进。",
                  SMAPI, ASSETS=RUNTIME_ASSETS, sibling=runtime_bundle),
    DefinedModule("minigame", "小游戏", "在公交站启动一轮或多轮双选问答。逐题指定正确选项的位置和金币奖励，结束后返回游戏。",
                  {"x": COORD, "y": COORD, **QUIZ, "right_position": optional(POSITION),
                   "rounds": optional({"rows": {**QUIZ, "right_position": POSITION}, "min_rows": 1, "max_rows": 12})}, quiz_patches,
                  {"x": 4, "y": 5, "question": "给植物根部浇水需要什么工具？", "right": "水壶", "wrong": "斧头", "reward": 25},
                  "在公交站 4,5 答一题。问给植物根部浇水需要什么工具。选水壶得 25 金，选斧头没有奖励。", WIKI + "Event_data",
                  {"event-data": 0}, validate=quiz_errors),
)
