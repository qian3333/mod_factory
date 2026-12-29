"""项目分工以及派工前的资源检查。"""
import re
from collections import Counter
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from graphlib import CycleError, TopologicalSorter
from pathlib import PurePosixPath

from .content import FORMAT, check_plan, check_text_fields, expected_manifest, identity, plan_identity, valid_text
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
    "item": "每个任务登记一种物品和图标。可指定类别、食用值、能否送礼及丢弃，也可固定价上架。选择鱼类只设置物品类别。要让玩家钓到这种鱼，请使用钓鱼模块。",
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
        "manual_check": module.MANUAL_CHECK, "mode": "compiled",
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

    def compile(self):
        """按已校验的分工生成内容。旧版单模块命令仍使用各自的制作流程。"""
        if hasattr(self.module, "compile"):
            return self.module.compile(self.spec, self.pack)
        return {"manifest": expected_manifest(self.spec, self.pack),
                "content": {"Format": FORMAT, "Changes": self.patches()}}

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
            elif self.module is skin and patch["Action"] == "EditImage":
                # 换肤目标均为原版图集上对齐的 16×16 格子。
                area = patch["ToArea"]
                yield (*base, str(area["X"]), str(area["Y"]))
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


def normalize_project_plan(plan, evidence):
    """只整理模型草稿。手写方案、已确认快照和修订仍按原样校验。"""
    tasks = plan.get("tasks") if isinstance(plan, dict) else None
    if not isinstance(tasks, list) or len(tasks) > 100:
        return
    indexed = {}
    for task in tasks:
        if (not isinstance(task, dict) or not item.valid_key(task.get("id")) or task["id"] in indexed
                or not isinstance(task.get("spec"), dict)):
            return
        indexed[task["id"]] = task
    # 模型有时把游戏中的接取顺序写成编译依赖。只消除已有明确后续引用的反向冗余边。
    for parent in tasks:
        if parent.get("module") != "quest":
            continue
        spec = parent["spec"]
        refs = [spec.get("next_quest")]
        if isinstance(spec.get("next_quests"), list):
            refs.extend(row.get("quest") for row in spec["next_quests"] if isinstance(row, dict))
        for ref in refs:
            if not isinstance(ref, dict) or set(ref) != {"from"} or not item.valid_key(ref["from"]):
                continue
            child = indexed.get(ref["from"])
            if (child and child is not parent and child.get("module") == "quest"
                    and child["spec"].get("offer") == "chain" and isinstance(child.get("depends_on"), list)
                    and child["depends_on"].count(parent["id"]) == 1):
                child["depends_on"].remove(parent["id"])
    # 顶层显式登记的同组角色可以共同认领集体要求，仍须由每个成员声明该目标编号。
    if isinstance(plan.get("groups"), list):
        for group in plan["groups"]:
            if not isinstance(group, dict) or not isinstance(group.get("members"), list):
                continue
            members = [indexed[k] for k in group["members"] if item.valid_key(k) and k in indexed]
            for g in evidence["goals"]:
                if (g.get("module") != "npc" or g.get("decision") not in ("skill_only", "accept")
                        or not re.match(r"(?:她们|他们|两人|两位|每人|双胞胎)", g["quote"])):
                    continue
                owners = [m for m in members if isinstance(m.get("goal_ids"), list)
                          and g["id"] in m["goal_ids"] and isinstance(m.get("goals"), list)]
                if any(g["quote"] in m["goals"] for m in owners):
                    for m in owners:
                        if m["goals"] and not any(isinstance(q, str) and (q in g["quote"] or g["quote"] in q)
                                                  for q in m["goals"]):
                            m["goals"].append(g["quote"])
    excluded = {g["id"]: g["quote"] for g in evidence["goals"] if g["decision"] == "exclude"}
    for task in tasks:
        ids, quotes = task.get("goal_ids"), task.get("goals")
        spec = task["spec"]
        # 新草稿的春季专属路线不能替换其他季节已有的默认日程。保留显式选择的原版回退。
        if task.get("module") == "npc" and isinstance(spec.get("routes"), list):
            keys = {row["key"] for row in spec["routes"] if isinstance(row, dict) and isinstance(row.get("key"), str)}
            if "default" in keys and any(k.startswith("spring_") or k == "spring" for k in keys):
                spec.setdefault("spring_fallback", "season_only")
        # 排除项的原文留在任务约束中。goal_ids 只能指向实现目标。
        if (isinstance(ids, list) and all(isinstance(g, str) for g in ids)
                and len(set(ids)) == len(ids) and isinstance(quotes, list)):
            kept = [g for g in ids if g not in excluded or excluded[g] not in quotes]
            if kept:
                task["goal_ids"] = kept
            # 同一任务可能逐项摘录整句和句内的触发条件。只合并位置唯一的原话，保留全部目标编号。
            request = evidence.get("request", "")
            if len(quotes) > 1 and all(isinstance(q, str) and q.strip() and q in request for q in quotes):
                task["goals"] = [q for i, q in enumerate(quotes)
                                 if request.find(q) != request.rfind(q) or
                                 (q not in quotes[:i] and not any(q != other and q in other for other in quotes))]

        if task.get("module") != "shop":
            continue
        stock = task["spec"]
        ref = stock.get("item_id")
        if not isinstance(ref, dict) or set(ref) != {"from"} or not item.valid_key(ref["from"]):
            continue
        source = indexed.get(ref["from"])
        if not source or source.get("module") not in OBJECT_SOURCES:
            continue
        product = source["spec"]
        # 上架任务的显示文本可沿用商品信息。价格、来源和库存必须由规划器给出。
        for field in ("name", "description"):
            if field in product:
                stock.setdefault(field, product[field])
        if source["module"] != "item":
            continue
        # 两处都是同店、同价、每日不限量时，以显式引用该物品的上架任务为准。
        # 价格或条件有冲突时不做猜测，交给写入冲突检查。
        missing = product.get("shop_id") is None and product.get("shop_price") is None
        duplicate = (isinstance(product.get("shop_id"), str) and product["shop_id"] == stock.get("shop")
                     and type(product.get("shop_price")) is int and type(stock.get("price")) is int
                     and product["shop_price"] == stock["price"] and {"stock", "day"} <= stock.keys()
                     and stock["stock"] is None and stock["day"] is None
                     and not {"season", "start", "end"} & stock.keys())
        if missing or duplicate:
            product.update(shop_id=None, shop_price=None)


def prefer_uploaded_icon(tasks, aliases, request):
    """只在上传别名、素材槽和玩家指定的用途都唯一时纠正新造的别名。"""
    if (list(aliases) != ["icon"] or re.search(r"不使用|不用|不要|别用|重新画|另画|do not|don't", request, re.I)
            or not re.search(r"随附|上传|提供的|附带|attached|uploaded", request, re.I)):
        return
    bindings = [t["assets"] for t in tasks if t.get("assets")]
    if (not bindings or any(not isinstance(b, dict) or set(b) != {"icon"} or not item.valid_key(b["icon"])
                            for b in bindings)):
        return
    names = {b["icon"] for b in bindings}
    if (len(names) == 1 and next(iter(names)) not in request
            and (len(bindings) == 1 or re.search(r"共用|同一|沿用|复用|share|same", request, re.I))):
        for binding in bindings:
            binding["icon"] = "icon"


def checked_layout(plan, request, mod_id):
    """校验分工、角色组和原文覆盖。任务字段可以在下一阶段填写。"""
    if not isinstance(plan, dict) or not {"tasks", "uncovered"} <= plan.keys() <= {"tasks", "uncovered", "groups"}:
        raise ValueError("方案须包含 tasks 和 uncovered。")
    tasks, uncovered = plan["tasks"], plan["uncovered"]
    if not isinstance(tasks, list) or len(tasks) > 100 or not isinstance(uncovered, list):
        raise ValueError("tasks 须为不超过 100 项的数组，uncovered 须为数组。")
    if not tasks and not uncovered:
        raise ValueError("方案须包含任务或明确列出未支持的目标。")
    owners = {}
    covered = set()
    spans = {}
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

    def separate_goals(left, right):
        return bool(goal_ids.get(left) and goal_ids.get(right) and goal_ids[left].isdisjoint(goal_ids[right]))

    def claim_goal(quote, owner):
        if not isinstance(quote, str) or not quote.strip() or quote not in request:
            raise ValueError(f"{owner} 的目标须逐字摘自需求。")
        if quote in owners:
            if all(frozenset((previous, owner)) in peers
                   or separate_goals(owner, previous)
                   for previous in owners[quote]):
                owners[quote].append(owner)
                return
            raise ValueError(f"{owners[quote][0]} 与 {owner} 重复负责 {quote}。"
                             "同句有多个独立玩法时，请用 goal_ids 指定各自的目标。")
        start = request.index(quote)
        shared = None
        while any(i in covered and request[i].isalnum() for i in range(start, start + len(quote))):
            # 同一句中，物品可引用整句，商店只引用价格所在的子句。
            # 同组成员可以共同引用一段原话。其他任务须明确标注各自的独立目标。
            end = start + len(quote)
            if shared is None and goal_ids.get(owner) and all(
                    (a <= start and end <= b or start <= a and b <= end)
                    and all(separate_goals(owner, other) or frozenset((owner, other)) in peers
                            for other in owners[text])
                    for text, (a, b) in spans.items()
                    if a < end and start < b and any(c.isalnum() for c in request[max(a, start):min(b, end)])):
                shared = start
            start = request.find(quote, start + 1)
            if start < 0:
                if shared is not None:
                    start = shared
                    break
                raise ValueError(f"{owner} 的目标与已有分工重叠。请核对引句 {quote[:90]!r} 的任务归属及 goal_ids。")
        owners[quote] = [owner]
        spans[quote] = (start, start + len(quote))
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

    peers, relations = story_groups(plan.get("groups", []), indexed, lambda k: task_identity(get_module("npc"), mod_id, k)["entry_id"])
    for key, task in indexed.items():
        for quote in task["goals"]:
            claim_goal(quote, key)
    problems = []
    for i, ch in enumerate(request):
        if ch.isalnum() and i not in covered:
            problems.append(f"方案遗漏需求片段 {request[i:i+16]!r}。")
            break
    return indexed, relations, problems


def checked_spec(key, module, spec, indexed, mod_id):
    """按同一套规则校验单项草稿和最终方案。保留草稿中的符号引用。"""
    def project_identity(source, name):
        pack = task_identity(source, mod_id, name)
        # 原版将后续任务 ID 开头的小写 h 当作仅限房主的标记，并去掉首字母。
        if source.KEY == "quest" and indexed[name]["spec"].get("offer") == "chain" and mod_id.startswith("h"):
            pack["entry_id"] = "H" + pack["entry_id"][1:]
        return pack

    spec, fields, references = resolve_references(key, module, spec, indexed, PROJECT_REFERENCES.get(module.KEY, {}),
                                                  PROJECT_EXPORTS, project_identity)
    if references:
        errors = check_text_fields(spec, key)
        if module is recipe:
            errors.extend(recipe.check_plan_fields(spec, project_outputs=(spec["output_id"],)))
        else:
            errors.extend(replace(module, fields=fields).check_plan_fields(spec))
    else:
        errors = check_plan(module, {"status": "ready", module.PLAN_KEY: spec})
    if module is item and "entries" in spec:
        errors.append("请为每个项目物品分配独立任务 ID。")
    if errors:
        raise ValueError(f"{key} 方案无效。{' '.join(errors)}")
    return spec, references, plan_identity(module, spec, project_identity(module, key))


def checked_assignments(plan, request, mod_id):
    indexed, relations, problems = checked_layout(plan, request, mod_id)
    tasks = plan["tasks"]

    nodes = {}
    modules = [get_module(t["module"]) for t in tasks]
    asset_counts = Counter(a.filename for m in modules for a in getattr(m, "ASSETS", {}).values())
    npc_count = sum(m.KEY == "npc" for m in modules)
    multiple_skins = sum(m is skin for m in modules) > 1
    chained = set()
    homes = {}
    for key, task in indexed.items():
        module = get_module(task["module"])
        spec, bindings, deps = task["spec"], task["assets"], task["depends_on"]
        if not isinstance(bindings, dict):
            problems.append(f"{key} 的 assets 须为对象。")
            continue
        if not isinstance(deps, list) or any(not isinstance(d, str) or d not in indexed for d in deps):
            problems.append(f"{key} 引用了未知前置任务。")
            deps = []
        deps = list(deps)
        try:
            spec, references, pack = checked_spec(key, module, spec, indexed, mod_id)
        except ValueError as error:
            problems.append(str(error))
            continue
        deps.extend(references)
        if module is skin and multiple_skins:
            pack["icon"] = f"assets/skin_{key}.png"
        if COMPANIONS.get(module.KEY) != "Runtime" and any(asset_counts[a.filename] > 1 for a in getattr(module, "ASSETS", {}).values()):
            pack["asset_dir"] = f"assets/content/{key}"
        if module.KEY == "npc" and npc_count > 1:
            home = (home_location(spec), spec["home_x"], spec["home_y"])
            if home in homes:
                problems.append(f"{key} 与 {homes[home]} 共用 NPC 住所站位。请为每人选择独立格子。")
            homes[home] = key
        if key in relations:
            pack["relations"] = relations[key]
        if module.KEY == "quest":
            chained.update(quest_successors(spec))
        node = Assignment(key, module, spec, pack, bindings,
                          tuple(dict.fromkeys(deps)), task["goals"], tuple(task.get("goal_ids", ())))
        if bindings.keys() != node.asset_paths().keys() or not all(item.valid_key(v) for v in bindings.values()):
            problems.append(f"{key} 的素材槽须为 {list(node.asset_paths())}，每个槽须绑定一个素材别名。")
        nodes[key] = node
    if problems:
        raise ValueError(" ".join(problems))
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
                    message = f"写入冲突 {owner} 与 {key} 共用 {'/'.join(claim)}。"
                    if claim[0] == "stock" and {nodes[owner].module.KEY, nodes[key].module.KEY} == {"item", "shop"}:
                        message += "请核对购买价和上架条件。由 shop 负责上架时，item 的 shop_id 和 shop_price 均须为 null。"
                    raise ValueError(message)
            claims.append((claim, key))
    return [nodes[key] for key in order]
