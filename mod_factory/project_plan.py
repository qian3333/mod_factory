"""项目分工以及派工前的资源检查。"""
import re
from collections import Counter
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from graphlib import CycleError, TopologicalSorter
from pathlib import PurePosixPath

from .content import check_plan, check_text_fields, identity, plan_identity, valid_text
from .modules import get_module, item, recipe, skin
from .modules.npc import home_location, npc_path
from .modules.story import quest_successors
from .project_story import resolve_references, story_groups


# 补丁写入的游戏资源。具体条目、地图坐标和包内文件由已检查的任务方案展开。
TARGETS = {
    "item": ("Data/Objects", "Data/Shops", "Mods/*"),
    "recipe": (recipe.TARGET,), "skin": (skin.TARGET,),
    "npc": ("Data/Characters", "Data/NPCGiftTastes", "Characters/*", "Portraits/*"),
    "dialogue": ("Characters/Dialogue/*",), "event": ("Data/Events/*", "Data/TriggerActions", "Characters/Dialogue/*"),
    "festival": ("Data/Events/*", "Characters/Dialogue/*"), "mail": ("Data/mail", "Data/TriggerActions"),
    "quest": ("Data/Quests", "Data/mail", "Data/TriggerActions", "Data/Events/*"),
    "collection": ("Data/SpecialOrders", "Strings/SpecialOrderStrings"),
    "time_rule": ("Data/Shops",), "shop": ("Data/Shops",),
    "crop": ("Data/Objects", "Data/Crops", "Data/Shops", "Mods/*"),
    "machine": ("Data/Machines",), "automation": ("Data/Machines",),
    "animal": ("Data/FarmAnimals", "Mods/*"), "pet": ("Data/Pets", "Mods/*"),
    "fish": ("Data/Objects", "Data/Fish", "Data/Locations", "Mods/*"),
    "weapon": ("Data/Weapons", "Data/Shops", "Mods/*"), "cooking": ("Data/CookingRecipes",),
    "map": ("Data/Locations", "Maps/*"), "furniture": ("Data/Furniture", "Data/Shops", "Mods/*"),
    "building": ("Data/Buildings", "Mods/*"), "interaction": ("Strings/StringsFromMaps", "Maps/*"),
    "forage": ("Data/Locations",), "weather": ("Data/LocationContexts",),
    "portrait": ("Portraits/*",), "music": ("Data/AudioChanges", "Data/Locations"),
    "enemy": ("Mods/ModFactory.Encounters/Profiles",), "dungeon": ("Data/Locations", "Maps/*", "Data/TriggerActions", "Mods/ModFactory.Encounters/Profiles"),
    "skill": ("Data/TriggerActions",), "interface": (), "balance": (), "minigame": ("Data/Events/BusStop",),
}
LEGACY_SCOPE = {
    "item": "登记普通物品和图标，可指定类别、食用值、能否送礼及丢弃。每个任务负责一种物品，可在已有商店以固定价格上架。",
    "skin": "替换目标清单中一个原版物品的 16×16 图标。",
    "recipe": "制作菜单配方。材料可选原版物品或原料类别。产物可选原版物品或引用本项目 item 任务。",
}
COMPANIONS = {"enemy": "FTM", "dungeon": "FTM", "interface": "Runtime", "balance": "Runtime"}
# 产出模块 ->（资源类型、显示名称、游戏 ID 字段）；消费模块 ->（引用字段、产出模块）。
PROJECT_EXPORTS = {"item": ("object", "普通物品", "item_id"), "fish": ("fish", "鱼种", "entry_id"),
                   "npc": ("character", "角色", "entry_id"), "map": ("location", "地点", "entry_id"),
                   "dungeon": ("location", "地牢地点", "entry_id"),
                   "event": ("event", "事件", "entry_id"), "festival": ("festival", "日期活动", "entry_id"),
                   "interaction": ("interaction", "调查点", "entry_id"), "quest": ("quest", "任务", "entry_id")}
OBJECT_SOURCES = ("item", "fish")
PROJECT_REFERENCES = {
    "recipe": {"output_id": ("item",)}, "shop": {"item_id": OBJECT_SOURCES}, "time_rule": {"item_id": OBJECT_SOURCES},
    "quest": {"npc": ("npc",), "item_id": OBJECT_SOURCES, "reward_item": OBJECT_SOURCES},
    "mail": {"item_id": OBJECT_SOURCES, "friend": ("npc",)}, "crop": {"output_id": ("item",)},
    "machine": {"input_id": OBJECT_SOURCES, "output_id": OBJECT_SOURCES},
    "automation": {"input_id": OBJECT_SOURCES, "output_id": OBJECT_SOURCES},
    "event": {"guest": ("npc",), "location": ("map",)}, "festival": {"guest": ("npc",), "location": ("map",)},
    "dialogue": {"npc": ("npc",)}, "interaction": {"location": ("map",)}, "enemy": {"location": ("map", "dungeon")},
    "music": {"location": ("map",)}, "forage": {"location": ("map",), "item_id": OBJECT_SOURCES},
    "cooking": {"input_1": OBJECT_SOURCES, "input_2": OBJECT_SOURCES, "output_id": ("item",)},
    "npc": {"home_location": ("map",), "routes.stops.location": ("map",), "gifts.item_id": OBJECT_SOURCES},
}
for scene in ("event", "festival"):
    PROJECT_REFERENCES[scene]["cast.npc"] = ("npc",)
    PROJECT_REFERENCES[scene]["friend"] = ("npc",)
for consumer in ("event", "festival", "mail", "quest", "dialogue", "interaction"):
    PROJECT_REFERENCES[consumer].update(after_choice=("event", "festival"), after_event=("event", "festival"),
                                        after_inspection=("interaction",))
PROJECT_REFERENCES["quest"].update(next_quest=("quest",), destination=("map",), meeting_location=("map",))
PROJECT_REFERENCES["quest"]["next_quests.quest"] = ("quest",)


def needs_dll(module):
    return any(a.filename.lower().endswith(".dll") for a in getattr(module, "ASSETS", {}).values())


def contract(module):
    defined = hasattr(module, "compile")
    export = PROJECT_EXPORTS.get(module.KEY)
    references = PROJECT_REFERENCES.get(module.KEY, {})
    assets = {k: {"file": v.filename, "width": v.width, "height": v.height}
              for k, v in getattr(module, "ASSETS", {}).items()}
    if module.ICON:
        assets["icon"] = {"file": module.ICON, "width": 16, "height": 16}
    return {
        "scope": module.scope if defined else LEGACY_SCOPE[module.KEY],
        "fields": module.PLAN_FIELDS, "constraints": module.PLAN_CONTEXT,
        "assets": assets, "write_targets": TARGETS[module.KEY], "companion": COMPANIONS.get(module.KEY),
        "exports": {export[0]: export[1]} if export else {},
        "references": {field: list(dict.fromkeys(PROJECT_EXPORTS[source][0] for source in sources))
                       for field, sources in references.items()},
        "skills": module.SKILL_CANDIDATES, "dependencies": getattr(module, "dependencies", {}),
        "manual_check": module.MANUAL_CHECK, "mode": "compiled" if defined else "author",
    }


def task_identity(module, mod_id, key):
    pack = identity(module, mod_id, mod_id.split(".")[0], "0.1.0")
    if module is item:
        pack.update(item_id=f"{mod_id}_Item_{key}", texture=f"Mods/{mod_id}/Items/{key}",
                    icon=f"assets/item_{key}.png")
    elif module is recipe:
        pack["recipe_id"] += "." + key
    elif "entry_id" in pack:
        pack["entry_id"] += "_" + key
    return pack


@dataclass
class Assignment:
    key: str
    module: object
    spec: dict
    pack: dict
    bindings: dict
    depends: tuple
    goals: list
    goal_ids: tuple = ()

    def patches(self):
        if self.module is item:
            return list(item.expected_patches(self.spec, self.pack).values())
        if self.module in (recipe, skin):
            return [self.module.expected_patch(self.spec, self.pack)]
        return self.module.patches(self.spec, self.pack)

    def asset_paths(self):
        return {slot or "icon": spec["icon"]
                for slot, spec in self.module.asset_specs(self.spec, self.pack).items()}

    def generated(self):
        return self.module.generated(self.spec, self.pack) if hasattr(self.module, "generated") else {}

    def companions(self):
        return self.module.sibling(self.spec, self.pack) if hasattr(self.module, "sibling") else {}

    def claims(self):
        companions = self.companions()
        if self.module.KEY in ("enemy", "dungeon"):
            # 组包器合并这些任务的 FTM 区域。其他附属包仍独占文件。
            location = self.spec.get("location", self.pack["entry_id"])
            yield ("spawn", location, str(self.spec["spawn_x"]), str(self.spec["spawn_y"]), str(self.spec.get("spawn_time", 600)))
            companions = {}
        for path in (*self.asset_paths().values(), *self.generated(), *companions):
            yield ("file", path.casefold())
        for patch in self.patches():
            target = patch["Target"]
            if not any(fnmatchcase(target, pattern) for pattern in TARGETS[self.module.KEY]):
                raise ValueError(f"{self.key} 越过模块写入范围 {target}。")
            base = ("game", target.casefold(), *patch.get("TargetField", ()))
            if patch["Action"] == "EditData":
                for key, value in patch.get("Entries", {}).items():
                    yield (*base, key)
                    if target == "Data/Shops":
                        yield ("stock", *base[2:], value["ItemId"])
                for key, fields in patch.get("Fields", {}).items():
                    for field in fields:
                        yield (*base, key, field)
                for operation in patch.get("TextOperations", ()):
                    yield (*base, *operation["Target"][1:])
                if "MoveEntries" in patch and self.module.KEY not in ("machine", "automation"):
                    yield (*base, "<order>")
            elif patch["Action"] == "EditMap":
                for warp in patch.get("AddWarps", ()):
                    yield (*base, "warp", *warp.split()[:2])
                for tile in patch.get("MapTiles", ()):
                    pos = tile["Position"]
                    yield (*base, tile["Layer"], str(pos["X"]), str(pos["Y"]))
            else:
                yield base
        if self.module.KEY in ("machine", "automation"):
            yield ("machine-input", self.spec.get("machine_id", "(BC)12"), self.spec["input_id"])


def extends_upstream(producer, consumer, owned, change):
    """允许消费方扩展自己引用的地点或角色，只放行该字段的写入。"""
    if producer.key not in consumer.depends:
        return False
    source_id = producer.pack.get("entry_id")
    if producer.module.KEY == "npc" and consumer.module.KEY in ("event", "festival"):
        if owned == ("game", "characters/dialogue/" + source_id.casefold()) and change[:2] == owned and len(change) == 3:
            return change[-1] not in producer.generated()[npc_path(producer.pack, "dialogue.json")]
    if producer.module.KEY == "map" and consumer.spec.get("location") == source_id:
        if consumer.module.KEY in ("music", "forage") and owned == ("game", "data/locations", source_id):
            return change[:4] in ((*owned, "MusicDefault"), (*owned, "Forage"))
        if consumer.module.KEY == "interaction" and owned == ("game", "maps/" + source_id.casefold()):
            return change[:3] == (*owned, "Buildings")
    if producer.module.KEY == "npc" and consumer.module.KEY == "dialogue" and consumer.spec["npc"] == source_id:
        if owned != ("game", "characters/dialogue/" + source_id.casefold()) or len(change) != 3:
            return False
        return ("answers" in consumer.spec or any(k.startswith("after_") for k in consumer.spec)
                or change[-1] not in producer.generated()[npc_path(producer.pack, "dialogue.json")])
    return False


def check_asset_aliases(nodes):
    """一个别名对应一份文件。规划时合并每个槽的格式和尺寸约束。"""
    claims = {}
    for node in nodes:
        specs = contract(node.module)["assets"]
        for slot, alias in node.bindings.items():
            spec = specs[slot]
            required = {"格式": PurePosixPath(spec["file"]).suffix,
                        "宽度": spec["width"], "高度": spec["height"]}
            values = claims.setdefault(alias, {})
            for field, value in required.items():
                if not value:
                    continue
                old, owner = values.setdefault(field, (value, f"{node.key}.{slot}"))
                if old != value:
                    raise ValueError(f"素材 {alias} 的{field}冲突。{owner} 需要 {old}，"
                                     f"{node.key}.{slot} 需要 {value}。请分配不同的素材别名。")


def checked_assignments(plan, request, mod_id):
    if not isinstance(plan, dict) or not {"tasks", "uncovered"} <= plan.keys() <= {"tasks", "uncovered", "groups"}:
        raise ValueError("方案须包含 tasks 和 uncovered。")
    tasks, uncovered = plan["tasks"], plan["uncovered"]
    if not isinstance(tasks, list) or len(tasks) > 100 or not isinstance(uncovered, list):
        raise ValueError("tasks 须为不超过 100 项的数组，uncovered 须为数组。")
    if not tasks and not uncovered:
        raise ValueError("方案须包含任务或明确列出未支持的目标。")
    owners = {}
    covered = set()
    peers = set()
    goal_ids = {}

    def bind_ids(record, owner):
        if "goal_ids" not in record:
            return
        ids = record["goal_ids"]
        if (not isinstance(ids, list) or not ids
                or not all(isinstance(g, str) and re.fullmatch(r"g[1-9][0-9]*", g) for g in ids)
                or len(ids) != len(set(ids))):
            raise ValueError(f"{owner}.goal_ids 须为非空目标编号数组，使用 g1、g2 等编号，每项只出现一次。")
        goal_ids[owner] = set(ids)

    def claim_goal(quote, owner):
        if not isinstance(quote, str) or not quote.strip() or quote not in request:
            raise ValueError(f"{owner} 的目标须逐字摘自需求。")
        if quote in owners:
            if all(frozenset((previous, owner)) in peers
                   or (goal_ids.get(owner) and goal_ids.get(previous) and goal_ids[owner].isdisjoint(goal_ids[previous]))
                   for previous in owners[quote]):
                owners[quote].append(owner)
                return
            raise ValueError(f"{owners[quote][0]} 与 {owner} 重复负责 {quote}。"
                             "同句有多个独立玩法时，请用 goal_ids 指定各自的目标。")
        owners[quote] = [owner]
        start = request.index(quote)
        while any(i in covered and request[i].isalnum() for i in range(start, start + len(quote))):
            start = request.find(quote, start + 1)
            if start < 0:
                raise ValueError(f"{owner} 的目标与已有分工重叠。请分配各自负责的原文片段。")
        covered.update(range(start, start + len(quote)))

    for i, gap in enumerate(uncovered):
        if (not isinstance(gap, dict) or not {"goal", "reason"} <= gap.keys() <= {"goal", "reason", "goal_ids"}
                or not valid_text(gap["reason"], 500)):
            raise ValueError("未支持的目标须含 goal 和 reason。")
        owner = f"uncovered[{i}]"
        bind_ids(gap, owner)
        claim_goal(gap["goal"], owner)
    indexed = {}
    for task in tasks:
        required = {"id", "module", "goals", "spec", "assets", "depends_on"}
        if not isinstance(task, dict) or not required <= task.keys() <= required | {"goal_ids"}:
            raise ValueError("每个任务须含 id、module、goals、spec、assets、depends_on。")
        key = task["id"]
        if not item.valid_key(key) or key in indexed:
            raise ValueError(f"任务 ID 无效或重复 {key!r}。")
        indexed[key] = task
        bind_ids(task, key)
        if not isinstance(task["spec"], dict):
            raise ValueError(f"{key} 的 spec 须为对象。")
        if not isinstance(task["goals"], list) or not task["goals"]:
            raise ValueError(f"{key} 缺少目标。")

    def project_identity(module, key):
        pack = task_identity(module, mod_id, key)
        # 原版将后续任务 ID 开头的小写 h 当作仅限房主的标记，并去掉首字母。
        if module.KEY == "quest" and indexed[key]["spec"].get("offer") == "chain" and mod_id.startswith("h"):
            pack["entry_id"] = "H" + pack["entry_id"][1:]
        return pack

    peers, relations = story_groups(plan.get("groups", []), indexed, lambda k: project_identity(get_module("npc"), k)["entry_id"])
    for key, task in indexed.items():
        for quote in task["goals"]:
            claim_goal(quote, key)
    for i, ch in enumerate(request):
        if ch.isalnum() and i not in covered:
            raise ValueError(f"方案遗漏需求片段 {request[i:i+16]!r}。")

    nodes = {}
    modules = [get_module(t["module"]) for t in tasks]
    asset_counts = Counter(a.filename for m in modules for a in getattr(m, "ASSETS", {}).values())
    npc_count = sum(m.KEY == "npc" for m in modules)
    chained = set()
    homes = {}
    for key, task in indexed.items():
        module = get_module(task["module"])
        spec, bindings, deps = task["spec"], task["assets"], task["depends_on"]
        if not isinstance(spec, dict) or not isinstance(bindings, dict):
            raise ValueError(f"{key} 的 spec 和 assets 须为对象。")
        if not isinstance(deps, list) or any(not isinstance(d, str) or d not in indexed for d in deps):
            raise ValueError(f"{key} 引用了未知前置任务。")
        deps = list(deps)
        spec, fields, references = resolve_references(key, module, spec, indexed, PROJECT_REFERENCES.get(module.KEY, {}),
                                                      PROJECT_EXPORTS, project_identity)
        deps.extend(references)
        if references:
            errors = check_text_fields(spec, key)
            if module is recipe:
                errors.extend(recipe.check_plan_fields(spec, project_outputs=(spec["output_id"],)))
            else:
                validator = replace(module, fields=fields)
                errors.extend(validator.check_plan_fields(spec))
        else:
            errors = check_plan(module, {"status": "ready", module.PLAN_KEY: spec})
        if module is item and "entries" in spec:
            errors.append("请为每个项目物品分配独立任务 ID。")
        if errors:
            raise ValueError(f"{key} 方案无效。{' '.join(errors)}")
        pack = plan_identity(module, spec, project_identity(module, key))
        if COMPANIONS.get(module.KEY) != "Runtime" and any(asset_counts[a.filename] > 1 for a in getattr(module, "ASSETS", {}).values()):
            pack["asset_dir"] = f"assets/content/{key}"
        if module.KEY == "npc" and npc_count > 1:
            home = (home_location(spec), spec["home_x"], spec["home_y"])
            if home in homes:
                raise ValueError(f"{key} 与 {homes[home]} 共用 NPC 住所站位。请为每人选择独立格子。")
            homes[home] = key
        if key in relations:
            pack["relations"] = relations[key]
        if module.KEY == "quest":
            chained.update(quest_successors(spec))
        node = Assignment(key, module, spec, pack, bindings,
                          tuple(dict.fromkeys(deps)), task["goals"], tuple(task.get("goal_ids", ())))
        if bindings.keys() != node.asset_paths().keys() or not all(item.valid_key(v) for v in bindings.values()):
            raise ValueError(f"{key} 的素材槽须为 {list(node.asset_paths())}，每个槽须绑定一个素材别名。")
        nodes[key] = node
    check_asset_aliases(nodes.values())
    quests = {n.pack["entry_id"]: n for n in nodes.values() if n.module.KEY == "quest"}
    for node in quests.values():
        if node.spec.get("offer") == "chain" and node.pack["entry_id"] not in chained:
            raise ValueError(f"{node.key} 是后续任务，需要另一个任务用 next_quest 引用它。")
        spots = {}
        for successor in quest_successors(node.spec):
            child = quests[successor]
            if child.spec.get("kind") == "lost":
                spot = (child.spec["destination"], child.spec["find_x"], child.spec["find_y"])
                if spot in spots:
                    raise ValueError(f"同时发放的 {child.key} 和 {spots[spot]} 不能将失物放在同一格。")
                spots[spot] = child.key
    try:
        order = tuple(TopologicalSorter({k: n.depends for k, n in nodes.items()}).static_order())
    except CycleError as error:
        raise ValueError(f"任务依赖成环 {error.args[1]}。") from None
    claims = []
    for key in order:
        for claim in nodes[key].claims():
            for other, owner in claims:
                if owner != key and (claim[:len(other)] == other or other[:len(claim)] == claim):
                    if extends_upstream(nodes[owner], nodes[key], other, claim):
                        continue
                    # Choice flags are exclusive within a one-shot event. Both branches may extend the same dialogue key.
                    if nodes[key].module.KEY == nodes[owner].module.KEY == "dialogue":
                        left = indexed[owner]["spec"].get("after_choice", {})
                        right = indexed[key]["spec"].get("after_choice", {})
                        if left and right and left["from"] == right["from"] and left["outcome"] != right["outcome"]:
                            continue
                    raise ValueError(f"写入冲突 {owner} 与 {key} 共用 {'/'.join(claim)}。")
            claims.append((claim, key))
    return [nodes[key] for key in order]
