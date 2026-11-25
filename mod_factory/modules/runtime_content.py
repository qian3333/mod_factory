from .defined import Asset, DefinedModule, entry, enum, integer, sentence
from .farm import FARM_MODULES, machine_patches
from .recipe import OBJECTS, UNLOCK_SKILLS
from .story import WIKI, trigger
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
                "ExtraLoot": False, "Loot": [int(plan["loot_id"])], "Color": "119 84 193", "SeesPlayersAtSpawn": True}
    spawn = {"UniqueAreaID": pack["entry_id"], "MapName": location, "MinimumSpawnsPerDay": 1, "MaximumSpawnsPerDay": 1,
             "IncludeCoordinates": [f"{tile}/{tile}"], "IncludeTerrainTypes": [], "ExcludeTerrainTypes": [],
             "DaysUntilSpawnsExpire": 1, "StrictTileChecking": "High",
             "SpawnTiming": {"StartTime": 600, "EndTime": 600, "OnlySpawnIfAPlayerIsPresent": False},
             "MonsterTypes": [{"MonsterName": "green slime", "Settings": settings}]}
    data = {"ForageSpawnEnabled": False, "LargeObjectSpawnEnabled": False, "OreSpawnEnabled": False,
            "MonsterSpawnEnabled": True, "Monster_Spawn_Settings": {"Areas": [spawn]}}
    manifest = companion_manifest(plan, pack, ".FTM")
    manifest["ContentPackFor"] = {"UniqueID": FTM_ID, "MinimumVersion": FTM_VERSION}
    folder = f"[FTM] {pack['mod_id']}"
    return {f"{folder}/manifest.json": manifest, f"{folder}/content.json": data}


def dungeon_patches(plan, pack):
    key = pack["entry_id"]
    condition = f'LOCATION_NAME Target {key}, ITEM_ID Target "Green Slime"'
    reward = trigger(key + "_clear", condition, f"AddMoney {plan['reward']}", trigger_id="Spiderbuttons.BETAS_MonsterKilled")
    return [*map_patches(plan, pack), reward]


def dungeon_assets(plan, assets):
    return map_asset_errors(plan, assets) or map_asset_errors(
        {**plan, "exit_x": plan["spawn_x"], "exit_y": plan["spawn_y"]}, assets
    )


def dungeon_errors(plan):
    if (plan["spawn_x"], plan["spawn_y"]) in {(plan["exit_x"], plan["exit_y"]), (plan["arrive_x"], plan["arrive_y"])}:
        return ["刷怪点须与出入口分开。"]
    return map_errors(plan)


def skill_patches(plan, pack):
    key, skill = pack["entry_id"], plan["skill"]
    xp = trigger(key + "_xp", f"PLAYER_BASE_{skill.upper()}_LEVEL Current 0 9",
                 f"Spiderbuttons.BETAS_AddExperience {plan['experience']} {skill}", trigger_id="DayStarted")
    reward = trigger(key + "_reward", f"PLAYER_BASE_{skill.upper()}_LEVEL Current {plan['level']}",
                     f"AddMoney {plan['reward']}", trigger_id="DayStarted")
    xp["Entries"].update(reward["Entries"])
    return [xp]


def quiz_patches(plan, pack):
    prompt = f"{plan['question']}#{plan['right']}#{plan['wrong']}"
    success = f"money {plan['reward']}"
    failure = 'message "这次答错了。"'
    script = f"none/-1000 -1000/farmer {plan['x']} {plan['y']} 2/pause 100/quickQuestion {prompt}(break){success}(break){failure}/end"
    return [entry("Data/Events/BusStop", pack["entry_id"], script)]


def quiz_errors(plan):
    words = (plan["question"], plan["right"], plan["wrong"])
    if plan["right"] == plan["wrong"] or any("(break)" in word.lower() for word in words):
        return ["答题选项须不同，文本不得包含事件分支标记。"]
    return []


def runtime_bundle(plan, pack):
    folder = f"[SMAPI] {pack['mod_id']}"
    manifest = companion_manifest(plan, pack, ".Runtime")
    dll = "ModFactoryRuntime.dll"
    manifest["EntryDll"] = dll
    if "panel_text" in plan:
        config = {"Mode": "hud", "PanelText": plan["panel_text"], "ToggleKey": plan["toggle_key"]}
    else:
        config = {"Mode": "clock", "ClockPercent": plan["percent"]}
    return {f"{folder}/manifest.json": manifest, f"{folder}/config.json": config,
            f"{folder}/{dll}": RUNTIME_ASSETS["runtime"].filename}


MONSTER_FIELDS = {"health": integer(1, 1000), "damage": integer(1, 50), "experience": integer(0, 200), "loot_id": enum(OBJECTS)}
MONSTER_PLAN = {"health": 45, "damage": 7, "experience": 5, "loot_id": "390"}


RUNTIME_MODULES = (
    DefinedModule("enemy", "敌人", "用 FTM 在原版地图指定格子刷一个固定紫色史莱姆变体。复用原版行动，设置生命、伤害、经验和掉落。",
                  {"location": enum({"Backwoods": "边远森林", "Mountain": "山区"}), "spawn_x": COORD, "spawn_y": COORD, **MONSTER_FIELDS},
                  no_patches, {"location": "Backwoods", "spawn_x": 13, "spawn_y": 9, **MONSTER_PLAN},
                  "在边远森林 13,9 刷出紫岩史莱姆，45 生命、7 伤害、5 经验，掉落石头。", FTM_SOURCE,
                  dependencies={FTM_ID: FTM_VERSION}, sibling=ftm_bundle),
    DefinedModule("dungeon", "地牢", "新增一间可往返的战斗地图。刷一只紫色史莱姆，首次在该地点击败它可得金币。",
                  {**MAP.fields, "spawn_x": MAP_COORD, "spawn_y": MAP_COORD, **MONSTER_FIELDS, "reward": integer(1, 10000)},
                  dungeon_patches, {**MAP.example, "spawn_x": 3, "spawn_y": 2, **MONSTER_PLAN, "reward": 150},
                  "在云影小院添加一只史莱姆，坐标 3,2，首次击败奖励 150 金。原版与小院位置沿用地图示例。",
                  FTM_SOURCE, {"locations": 0, "triggers": 4}, MAP_ASSETS, validate=dungeon_errors, validate_assets=dungeon_assets,
                  dependencies={FTM_ID: FTM_VERSION, BETAS_ID: BETAS_VERSION}, sibling=ftm_bundle),
    DefinedModule("skill", "技能成长", "首次符合条件的早晨给予原版技能经验。达到基础等级后在早晨给予一次金币奖励。",
                  {"skill": enum(UNLOCK_SKILLS), "experience": integer(1, 2000), "level": integer(1, 10), "reward": integer(1, 10000)},
                  skill_patches, {"skill": "Foraging", "experience": 100, "level": 2, "reward": 100},
                  "早晨给 100 采集经验一次。采集到 2 级后给一次 100 金奖励。", BETAS_SOURCE,
                  {"triggers": 0}, dependencies={BETAS_ID: BETAS_VERSION}),
    DefinedModule("automation", "自动化", "为原版小桶添加加工规则，由 Automate 处理相邻箱子的原料和产物。",
                  MACHINE.fields, machine_patches, MACHINE.example, MACHINE.request + " 通过 Automate 连接相邻箱子。",
                  AUTOMATE, {"machines": 0}, dependencies={"Pathoschild.Automate": "2.2.4"}),
    DefinedModule("interface", "游戏界面", "通过键盘或手柄开关一块简短的 HUD 信息。需提供仓库运行时项目的编译产物。",
                  {"panel_text": sentence(80), "toggle_key": enum({"F7": "键盘 F7", "F8": "键盘 F8", "LeftStick": "手柄左摇杆按下"})},
                  no_patches, {"panel_text": "今日目标：收集木材", "toggle_key": "F8"}, "按 F8 显示或隐藏今日目标：收集木材。",
                  SMAPI, ASSETS=RUNTIME_ASSETS, sibling=runtime_bundle),
    DefinedModule("balance", "时钟倍率", "调整单人存档的全局时间推进速度。菜单、剧情和原版暂停时不推进。需提供运行时 DLL。",
                  {"percent": integer(50, 200)}, no_patches, {"percent": 75}, "让单人游戏的时钟以 75% 的倍率推进。",
                  SMAPI, ASSETS=RUNTIME_ASSETS, sibling=runtime_bundle),
    DefinedModule("minigame", "小游戏", "在公交站启动一次双选题活动，答对奖励金币并返回原玩法。",
                  {"x": COORD, "y": COORD, "question": sentence(120), "right": sentence(60), "wrong": sentence(60),
                   "reward": integer(1, 10000)}, quiz_patches,
                  {"x": 4, "y": 5, "question": "给植物根部浇水需要什么工具？", "right": "水壶", "wrong": "斧头", "reward": 25},
                  "在公交站 4,5 答一题。问给植物根部浇水需要什么工具。选水壶得 25 金，选斧头没有奖励。", WIKI + "Event_data",
                  {"event-data": 0}, validate=quiz_errors),
)
