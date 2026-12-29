"""项目角色关系和带类型的嵌套引用。"""
import re
from copy import deepcopy
from itertools import combinations

from .modules import get_module, recipe
from .modules.defined import plan_field_errors
from .modules.npc import GIFT_ITEMS
from .scene_conditions import QUOTED
from .modules.progress import choice_flag


GROUP_LABELS = {"twins": "双胞胎手足", "couple": "配偶", "friends": "好友"}
TASTES = {"最爱": "love", "喜欢": "like", "讨厌": "dislike", "憎恶": "hate"}


def npc_request_issues(nodes, groups, request):
    """只核对点名的角色和明确的单项礼物。省略主语的连续分句仅沿用本句角色。"""
    people = {n.key: n.spec for n in nodes if n.module.KEY == "npc"}
    if not people:
        return []
    errors = []
    text = QUOTED.sub("…", request)
    for group in groups:
        if group["kind"] != "twins":
            continue
        pair = [people[k] for k in group["members"]]
        names = [re.escape(p["name"]) for p in pair]
        for label, gender in (("姐妹", "Female"), ("兄弟", "Male")):
            if any(re.search("双胞胎" + label + a + "[和与、]" + b, text) for a, b in (names, names[::-1])):
                for key in group["members"]:
                    if people[key].get("gender") != gender:
                        errors.append(f"{key}.gender 原文指定双胞胎{label}。请填写 gender={gender}。")
    gift_ids = {name: key for key, name in GIFT_ITEMS.items()}
    for clause in re.split(r"[。！？；;\n]", text):
        actor = None
        for phrase in re.split("[，,]", clause):
            match = re.fullmatch(r"([^，,]*?)(最爱|喜欢|讨厌|憎恶)(.+)", phrase.strip())
            if not match:
                actor = None
                continue
            name, verb, gift = match.groups()
            if name:
                actor = next((k for k, p in people.items() if p["name"] == name), None)
            if actor and gift in gift_ids:
                tastes = {g["item_id"]: g["taste"] for g in people[actor].get("gifts", ())}
                if tastes.get(gift_ids[gift]) != TASTES[verb]:
                    errors.append(f"{actor}.gifts 原文指定{people[actor]['name']}{verb}{gift}。请填写 "
                                  f"item_id={gift_ids[gift]}、taste={TASTES[verb]}。")
    return errors


def story_groups(groups, indexed, npc_id):
    if not isinstance(groups, list) or len(groups) > 100:
        raise ValueError("groups 须为最多 100 项的数组。")
    relations = {}
    peers = set()
    partners = {}
    twins = {}
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"kind", "members"}:
            raise ValueError("每个角色组须有 kind 和 members。")
        kind, members = group["kind"], group["members"]
        if not isinstance(kind, str) or kind not in GROUP_LABELS or not isinstance(members, list):
            raise ValueError("角色组须选择 twins、couple 或 friends，并列出 NPC 任务 ID。")
        if not 2 <= len(members) <= 100 or kind != "friends" and len(members) != 2:
            raise ValueError("双胞胎和夫妻各需两人，好友组至少两人。")
        if any(not isinstance(k, str) or indexed.get(k, {}).get("module") != "npc" for k in members):
            raise ValueError("角色组成员须引用本项目的 npc 任务。")
        if len(set(members)) != len(members):
            raise ValueError("角色组中有重复成员。")
        for left, right in combinations(members, 2):
            pair = frozenset((left, right))
            if pair in peers:
                raise ValueError("同一对角色只能声明一次关系。")
            peers.add(pair)
            if kind == "twins":
                if any(indexed[left]["spec"].get(field) != indexed[right]["spec"].get(field)
                       for field in ("birth_season", "birth_day")):
                    raise ValueError("双胞胎须使用相同的生日。")
            if kind in ("couple", "twins"):
                exclusives = partners if kind == "couple" else twins
                if left in exclusives or right in exclusives:
                    raise ValueError("夫妻或双胞胎角色不能重复加入同类关系。")
                exclusives[left], exclusives[right] = right, left
            for a, b in ((left, right), (right, left)):
                relations.setdefault(a, {})[npc_id(b)] = GROUP_LABELS[kind]
    return peers, relations


def reference_cells(row, schema, path):
    """只遍历字段声明指定的数组；格式错误的行交给模块校验。"""
    key, *rest = path
    if not isinstance(row, dict) or key not in row:
        return
    if not rest:
        yield row, key, schema[key]
    elif isinstance(row[key], list):
        for child in row[key]:
            yield from reference_cells(child, schema[key]["rows"], rest)


def resolve_references(key, module, spec, indexed, rules, exports, identity):
    spec = deepcopy(spec)
    fields = deepcopy(getattr(module, "fields", {}))
    if module is recipe:
        fields["output_id"] = {"choices": recipe.OBJECTS.copy()}
    dependencies = []
    for field_path, sources in rules.items():
        cells = list(reference_cells(spec, fields, field_path.split(".")))
        # Validate literal IDs against the vanilla list before adding any project IDs to the shared row schema.
        for row, field, schema in cells:
            if not isinstance(row[field], dict) and plan_field_errors(row[field], schema, field_path):
                raise ValueError(f"{key}.{field_path} 须使用清单内的 ID 或合法项目引用。")
        for row, field, schema in cells:
            ref = row[field]
            if not isinstance(ref, dict):
                continue
            producer = ref.get("from")
            task = indexed.get(producer, {}) if isinstance(producer, str) else {}
            source = task.get("module")
            label = "或".join(exports[s][1] for s in sources)
            choice = field == "after_choice"
            if source not in sources or set(ref) != ({"from", "outcome"} if choice else {"from"}):
                raise ValueError(f"{key}.{field_path} 须引用已声明的{label}任务。")
            output = identity(get_module(source), producer)[exports[source][2]]
            if choice:
                branches = task["spec"].get("branches", []) if isinstance(task["spec"], dict) else []
                if not isinstance(ref["outcome"], str) or not isinstance(branches, list) or not any(
                        isinstance(b, dict) and b.get("outcome") == ref["outcome"] for b in branches):
                    raise ValueError(f"{key}.{field_path} 引用了不存在的选项。")
                output = choice_flag(output, ref["outcome"])
            if field == "after_inspection" and task["spec"].get("mode") != "inspect":
                raise ValueError("after_inspection 须引用 inspect 调查点。")
            if field == "after_event" and "cooldown_days" in task["spec"]:
                raise ValueError("after_event 须引用一次性事件。可重复事件会清除观看记录。")
            if field_path in ("next_quest", "next_quests.quest") and task["spec"].get("offer") != "chain":
                raise ValueError(f"{field_path} 须引用 offer 为 chain 的任务。")
            row[field] = output
            schema["choices"] = [*schema["choices"], output]
            dependencies.append(producer)
    return spec, fields, dependencies
