"""项目分工以及派工前的资源检查。"""
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from graphlib import CycleError, TopologicalSorter

from .content import check_plan, check_text_fields, identity, valid_text
from .modules import get_module, item, recipe, skin


# 补丁写入的游戏资源。具体条目、地图坐标和包内文件由已检查的任务方案展开。
TARGETS = {
    "item": ("Data/Objects", "Data/Shops", "Mods/*"),
    "recipe": (recipe.TARGET,), "skin": (skin.TARGET,),
    "npc": ("Data/Characters", "Characters/*", "Portraits/*"),
    "dialogue": ("Characters/Dialogue/*",), "event": ("Data/Events/*",),
    "festival": ("Data/Events/*",), "mail": ("Data/mail", "Data/TriggerActions"),
    "quest": ("Data/Quests", "Data/mail", "Data/TriggerActions"),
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
    "enemy": (), "dungeon": ("Data/Locations", "Maps/*", "Data/TriggerActions"),
    "skill": ("Data/TriggerActions",), "interface": (), "balance": (), "minigame": ("Data/Events/BusStop",),
}
LEGACY_SCOPE = {
    "item": "登记普通物品、图标，可在已有商店以固定价格上架。每个项目任务负责一种物品。",
    "skin": "替换原版金枪鱼图标。",
    "recipe": "制作菜单配方。材料和普通产物限原版清单，也可引用本项目 item 任务的产物。",
}
COMPANIONS = {"enemy": "FTM", "dungeon": "FTM", "interface": "Runtime", "balance": "Runtime"}
# 产出模块 ->（资源类型、显示名称、游戏 ID 字段）；消费模块 ->（引用字段、产出模块）。
PROJECT_EXPORTS = {"item": ("object", "普通物品", "item_id"), "fish": ("fish", "鱼种", "entry_id")}
PROJECT_REFERENCES = {"recipe": ("output_id", "item"), "shop": ("item_id", "fish")}


def contract(module):
    defined = hasattr(module, "compile")
    export = PROJECT_EXPORTS.get(module.KEY)
    reference = PROJECT_REFERENCES.get(module.KEY)
    assets = {k: {"file": v.filename, "width": v.width, "height": v.height}
              for k, v in getattr(module, "ASSETS", {}).items()}
    if module.ICON:
        assets["icon"] = {"file": module.ICON, "width": 16, "height": 16}
    return {
        "scope": module.scope if defined else LEGACY_SCOPE[module.KEY],
        "fields": module.PLAN_FIELDS, "constraints": module.PLAN_CONTEXT,
        "assets": assets, "write_targets": TARGETS[module.KEY], "companion": COMPANIONS.get(module.KEY),
        "exports": {export[0]: export[1]} if export else {},
        "references": {reference[0]: PROJECT_EXPORTS[reference[1]][0]} if reference else {},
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
        for path in (*self.asset_paths().values(), *self.generated(), *self.companions()):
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
                if "MoveEntries" in patch:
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
            yield ("keg-input", self.spec["input_id"])


def checked_assignments(plan, request, mod_id):
    if not isinstance(plan, dict) or set(plan) != {"tasks", "uncovered"}:
        raise ValueError("方案须包含 tasks 和 uncovered。")
    tasks, uncovered = plan["tasks"], plan["uncovered"]
    if not isinstance(tasks, list) or len(tasks) > 100 or not isinstance(uncovered, list):
        raise ValueError("tasks 须为不超过 100 项的数组，uncovered 须为数组。")
    if not tasks and not uncovered:
        raise ValueError("方案须包含任务或明确列出未支持的目标。")
    owners = {}
    covered = set()

    def claim_goal(quote, owner):
        if not isinstance(quote, str) or not quote.strip() or quote not in request:
            raise ValueError(f"{owner} 的目标须逐字摘自需求。")
        if quote in owners:
            raise ValueError(f"{owners[quote]} 与 {owner} 重复负责 {quote}。")
        owners[quote] = owner
        start = request.index(quote)
        while any(i in covered and request[i].isalnum() for i in range(start, start + len(quote))):
            start = request.find(quote, start + 1)
            if start < 0:
                raise ValueError(f"{owner} 的目标与已有分工重叠。请分配各自负责的原文片段。")
        covered.update(range(start, start + len(quote)))

    for gap in uncovered:
        if not isinstance(gap, dict) or set(gap) != {"goal", "reason"} or not valid_text(gap["reason"], 500):
            raise ValueError("未支持的目标须含 goal 和 reason。")
        claim_goal(gap["goal"], "uncovered")
    indexed = {}
    for task in tasks:
        if not isinstance(task, dict) or set(task) != {"id", "module", "goals", "spec", "assets", "depends_on"}:
            raise ValueError("每个任务须含 id、module、goals、spec、assets、depends_on。")
        key = task["id"]
        if not item.valid_key(key) or key in indexed:
            raise ValueError(f"任务 ID 无效或重复 {key!r}。")
        indexed[key] = task
        if not isinstance(task["goals"], list) or not task["goals"]:
            raise ValueError(f"{key} 缺少目标。")
        for quote in task["goals"]:
            claim_goal(quote, key)
    for i, ch in enumerate(request):
        if ch.isalnum() and i not in covered:
            raise ValueError(f"方案遗漏需求片段 {request[i:i+16]!r}。")

    nodes = {}
    for key, task in indexed.items():
        module = get_module(task["module"])
        spec, bindings, deps = task["spec"], task["assets"], task["depends_on"]
        if not isinstance(spec, dict) or not isinstance(bindings, dict):
            raise ValueError(f"{key} 的 spec 和 assets 须为对象。")
        if not isinstance(deps, list) or any(not isinstance(d, str) or d not in indexed for d in deps):
            raise ValueError(f"{key} 引用了未知前置任务。")
        deps = list(deps)
        reference = PROJECT_REFERENCES.get(module.KEY)
        ref = spec.get(reference[0]) if reference else None
        if isinstance(ref, dict):
            field, source = reference
            _, label, id_field = PROJECT_EXPORTS[source]
            producer = ref.get("from")
            if set(ref) != {"from"} or not isinstance(producer, str) or indexed.get(producer, {}).get("module") != source:
                raise ValueError(f"{key}.{field} 须引用已声明的{label}任务。")
            deps.append(producer)
            output = task_identity(get_module(source), mod_id, producer)[id_field]
            spec = {**spec, field: output}
            errors = check_text_fields(spec, key)
            if module is recipe:
                errors.extend(recipe.check_plan_fields(spec, project_outputs=(output,)))
            else:
                validator = replace(module, fields={**module.fields, field: {"choices": {output: label}}})
                errors.extend(validator.check_plan_fields(spec))
        else:
            errors = check_plan(module, {"status": "ready", module.PLAN_KEY: spec})
        if module is item and "entries" in spec:
            errors.append("请为每个项目物品分配独立任务 ID。")
        if errors:
            raise ValueError(f"{key} 方案无效。{' '.join(errors)}")
        node = Assignment(key, module, spec, task_identity(module, mod_id, key), bindings,
                          tuple(dict.fromkeys(deps)), task["goals"])
        if bindings.keys() != node.asset_paths().keys() or not all(item.valid_key(v) for v in bindings.values()):
            raise ValueError(f"{key} 的素材槽须为 {list(node.asset_paths())}，每个槽须绑定一个素材别名。")
        nodes[key] = node
    try:
        order = tuple(TopologicalSorter({k: n.depends for k, n in nodes.items()}).static_order())
    except CycleError as error:
        raise ValueError(f"任务依赖成环 {error.args[1]}。") from None
    claims = {}
    for key in order:
        for claim in nodes[key].claims():
            for other, owner in claims.items():
                if owner != key and (claim[:len(other)] == other or other[:len(claim)] == claim):
                    raise ValueError(f"写入冲突 {owner} 与 {key} 共用 {'/'.join(claim)}。")
            claims[claim] = key
    return [nodes[key] for key in order]
