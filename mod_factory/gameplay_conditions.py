"""把原文中的玩法条件绑定到已通过结构检查的任务方案。"""
import re
from collections import Counter
from dataclasses import dataclass

from . import scene_conditions, schedule_conditions, schedule_evidence
from .condition_values import condition_difference
from .content import valid_text
from .intent import quote_positions
from .modules import item
from .modules.npc import TOWNS, npc_schedule
from .modules.scenes import VILLAGERS
from .setting_facts import PLACES, mentions
from .project_story import GROUP_LABELS


SCENES = ("event", "festival")
RAIN = re.compile(r"下雨|落雨|雨天|逢雨|遇雨|雨季|rain(?:y|ing)?\b", re.I)
PROHIBITION = re.compile(r"(?<!要)不要|别(?:给|加|改|动|新|让)|不(?:许|得|允许|新增|增加|添加|改动?|修改)|禁止|"
                         r"保持[^，。；\n]{0,16}(?:不变|原样)|do not|don't|must not", re.I)
GIFT_WORDS = re.compile(r"送礼|礼物喜好|礼物偏好|收礼回应|gift", re.I)
NUMERALS = dict(zip(("零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三", "十四"), range(15)))
NUMERALS.update(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split(), range(15)))
NUMERALS["两"] = 2
HEARTS = re.compile(r"(?<![a-z0-9])([0-9]{1,2}|" + "|".join(sorted(NUMERALS, key=len, reverse=True)) +
                    r")[\s-]*(?:颗?心|个心|hearts?\b)", re.I)


def relevant_goals(record):
    return [g for g in record["goals"] if g["kind"] == "exclude"
            or (g["kind"] == "implement" and (g["module"] in (*SCENES, "npc") or PROHIBITION.search(g["quote"])))]


def optional_fields(modules):
    fields = {k: [name for name, rule in getattr(m, "fields", {}).items() if rule.get("optional")]
              for k, m in modules.items()}
    if "item" in fields:
        fields["item"] = list(item.PLAN_CONTEXT["optional_fields"])
    return fields


def is_quote(quote, text):
    return isinstance(quote, str) and any(c.isalnum() for c in quote) and quote in text


def heart_value(match):
    word = match[1].lower()
    return int(word) if word.isascii() and word.isdigit() else NUMERALS[word]


def check_rule(rule, goal, request, fields, registered_modules):
    if not isinstance(rule, dict) or set(rule) != {"kind", "quote", "module", "subject", "expected"}:
        return ["每条条件须含 kind、quote、module、subject 和 expected。"]
    kind, quote, module, subject, expected = (rule[k] for k in ("kind", "quote", "module", "subject", "expected"))
    if not is_quote(quote, goal["quote"]):
        return [f"条件的 quote 须逐字摘自该目标的原文。引句 {str(quote)[:100]!r} 不在本目标中。"
                "请核对条件归属。本阶段只检查当前目标，其他目标的原话仍保留在需求中。"]
    available = registered_modules if kind == "forbid_module" else fields
    if not isinstance(module, str) or module not in available or goal["module"] not in (None, module):
        return ["条件的 module 须与本目标和注册模块对应。"]
    if subject not in (None, "*") and (not valid_text(subject, 80) or subject not in request):
        return ["subject 须为原文中的名称、null 或表示全模块范围的 *。"]
    if not isinstance(kind, str):
        return ["kind 须为条件名称。"]
    if not isinstance(expected, dict):
        return ["expected 须为对象。"]
    if kind in ("npc_rain", "npc_schedule") and expected.get("location") is not None and not isinstance(expected["location"], str):
        return ["location 须为地点名称或 null。"]
    if (kind in ("npc_rain", "npc_schedule") and expected.get("location") in TOWNS
            and re.search(r"在家|回家|家里|家中|\bhome\b", quote, re.I)
            and not mentions(expected["location"], PLACES, quote)):
        return ["原话只指定了家。将目的地填为 home，或引用明确指定地图的原话。"]
    if kind == "event_hearts" and module in SCENES and goal["kind"] == "implement":
        if (set(expected) != {"friend", "hearts"} or not valid_text(expected["friend"], 80)
                or (expected["friend"] not in VILLAGERS and ("npc" not in fields or expected["friend"] not in request))
                or type(expected["hearts"]) is not int or not 0 <= expected["hearts"] <= 14):
            return ["event_hearts 须使用村民 ID 或原文中的项目角色名，并填写 0 至 14 的整数 hearts。"]
        amounts = {heart_value(m) for m in HEARTS.finditer(quote)}
        if expected["hearts"] not in amounts:
            return [f"原文 {quote!r} 中的心数与 {expected['hearts']} 不符。"]
        friends = {k for k, label in VILLAGERS.items() if (label != k and label in quote)
                   or re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", quote, re.I)}
        if len(friends) == 1 and expected["friend"] not in friends:
            return [f"原文 {quote!r} 提到的村民与 {expected['friend']} 不符。"]
    elif kind in scene_conditions.KINDS and module in SCENES and goal["kind"] in ("implement", "exclude"):
        if goal["kind"] == "exclude" and not (kind == "event_repeat" and expected.get("mode") == "once"
                or kind == "event_cast" and expected.get("mode") == "excludes"
                or kind == "event_speech" and expected.get("mode") == "silent"):
            return ["排除项须核对禁止的动作。无法表达的限制请保留为 unverified。"]
        return scene_conditions.valid_rule(kind, expected, quote, request, fields)
    elif kind == "npc_schedule" and module == "npc":
        if (expected.get("mode") == "stay" and re.search("住在|住所|家在", quote)
                and not re.search(r"整[日天]|全天|留在|待在|不出门|不离开|一直|都在", quote)):
            return ["住所和默认站位不代表全天停留。请移除这条 stay 检查。住所由设定来源核对。"]
        if goal["kind"] == "exclude" and expected.get("mode") != "avoid":
            return ["排除某次行程时填 mode=avoid。无法表达的限制请保留原文和原因。"]
        return schedule_conditions.valid_rule(expected, request, fields) or schedule_evidence.rule_issues(expected, quote)
    elif kind == "npc_rain" and module == "npc":
        if not {"mode", "location"} <= expected.keys() <= {"mode", "location", "unchanged_group"}:
            return ["npc_rain 须含 mode 和 location。可用 unchanged_group 表示其他组员按平日行动。"]
        mode, place = expected["mode"], expected["location"]
        if "unchanged_group" in expected and (len(fields) < 2 or not isinstance(expected["unchanged_group"], str)
                or expected["unchanged_group"] not in GROUP_LABELS or subject in (None, "*") or mode == "usual"):
            return ["项目的 unchanged_group 须指定关系组类型，并写明唯一改动日程的人物名。"]
        if mode in ("visit", "stay"):
            if not valid_text(place, 80) or (place not in (*TOWNS, "home") and place not in request):
                return ["目的地须为已登记的地图、home 或原文中提到的自建地点名。"]
        elif mode not in ("custom", "usual") or place is not None:
            return ["不指定地点时请使用 custom 或 usual，并将 location 设为 null。"]
    elif kind == "forbid_field":
        if (set(expected) != {"field", "mode"} or not isinstance(expected["field"], str)
                or expected["field"] not in fields[module] or expected["mode"] not in ("preserve", "absent")):
            return ["forbid_field 须指定该模块的可选字段。mode 使用 preserve 或 absent。"]
    elif kind == "forbid_module":
        if expected or goal["kind"] != "exclude":
            return ["forbid_module 只用于明确排除的模块，expected 为空对象。"]
    else:
        return ["条件种类与目标模块或目标意图不符。"]
    return []


def check_extraction(result, goals, request, fields, registered_modules=None):
    if not isinstance(result, dict) or set(result) != {"goals"} or not isinstance(result["goals"], list):
        return ["返回仅含 goals 数组的对象。"]
    pending = {g["id"]: g for g in goals}
    issues = []
    for row in result["goals"]:
        if (not isinstance(row, dict) or set(row) != {"goal", "checks", "unverified"} or not isinstance(row["goal"], str)
                or row["goal"] not in pending or not isinstance(row["checks"], list) or not isinstance(row["unverified"], list)):
            return ["每个本批目标须出现一次，并包含 goal、checks 和 unverified。"]
        goal = pending.pop(row["goal"])
        for rule in row["checks"]:
            issues.extend(f"{goal['id']} {err}" for err in check_rule(rule, goal, request, fields, registered_modules or fields))
        for note in row["unverified"]:
            if (not isinstance(note, dict) or set(note) != {"quote", "reason"} or not is_quote(note["quote"], goal["quote"])
                    or not valid_text(note["reason"], 500)):
                return [f"{goal['id']} 的 unverified 须给出该目标的原文和具体原因。"]
        if not issues:
            issues.extend(coverage_issues(goal, row["checks"], row["unverified"]))
    if pending:
        issues.append(f"遗漏目标 {', '.join(pending)}。")
    return issues


def covers_marker(rule, kind, marker, clause):
    field = rule["expected"].get("field")
    if rule["kind"] == "forbid_module":
        return True
    if kind == "event_hearts":
        return field in ("friend", "hearts") or (rule["kind"] == kind and rule["expected"]["hearts"] == heart_value(marker))
    if kind == "npc_rain":
        return (field in ("rain_route", "routes") or rule["kind"] == kind or
                rule["kind"] == "npc_schedule" and rule["expected"]["when"].get("weather") in ("rain", "any"))
    if rule["module"] == "npc" and GIFT_WORDS.search(clause):
        return field == "gifts"
    if rule["kind"] == "npc_schedule":
        return rule["expected"]["mode"] == "avoid"
    if rule["kind"] == "event_repeat":
        return rule["expected"]["mode"] == "once" and bool(re.search(r"重[复播]|再次", clause))
    if rule["kind"] == "event_cast":
        return rule["expected"]["mode"] == "excludes"
    if rule["kind"] == "event_speech":
        return rule["expected"].get("mode") == "silent"
    if rule["kind"] == "npc_rain" and rule["expected"]["mode"] == "usual":
        return bool(RAIN.search(clause) or "日程" in clause)
    return rule["kind"] == "forbid_field"


def coverage_issues(goal, rules, notes):
    """检查明显线索是否有去向。规则的实际含义和人物归属由模型解释。"""
    quote = goal["quote"]
    if goal["kind"] == "exclude" and not (rules or notes):
        return [f"{goal['id']} 的排除项需要可检查的限制，或写明无法检查的原因。"]
    markers = []
    quoted_spans = []
    if goal["module"] in SCENES:
        quoted_spans = [m.span() for m in scene_conditions.QUOTED.finditer(quote)]
        excluded = [r for r in rules if r["kind"] == "forbid_module"]
        issues = scene_conditions.coverage_issues(quote, rules, [*notes, *excluded])
        if issues:
            return [f"{goal['id']} {issue}" for issue in issues]
        markers.extend((m, "event_hearts") for m in HEARTS.finditer(quote))
    if goal["module"] == "npc":
        quoted_spans = schedule_evidence.dialogue_spans(quote)
        schedule_rules = [r for r in rules if r["kind"] == "npc_schedule"]
        excluded = [r for r in rules if goal["kind"] == "exclude" and (r["kind"] == "forbid_module" or
                    r["kind"] == "forbid_field" and r["expected"]["field"] in ("routes", "daily_route", "rain_route"))]
        issues = schedule_evidence.coverage_issues(quote, schedule_rules, [*notes, *excluded], rules)
        if issues:
            return [f"{goal['id']} {issue}" for issue in issues]
        dry = [m.span() for m in schedule_evidence.DRY.finditer(quote)]
        markers.extend((m, "npc_rain") for m in RAIN.finditer(quote)
                       if not any(a <= m.start() and m.end() <= b for a, b in dry))
    markers.extend((m, "forbid") for m in PROHIBITION.finditer(quote))
    for marker, kind in markers:
        if any(a <= marker.start() < b for a, b in quoted_spans):
            continue
        quotes = [n["quote"] for n in notes]
        clause = re.split(r"[，。；！？,.!?;]", quote[marker.start():], maxsplit=1)[0]
        quotes.extend(rule["quote"] for rule in rules if covers_marker(rule, kind, marker, clause))
        if marker.start() not in quote_positions(quote, quotes):
            return [f"{goal['id']} 的原文 {marker[0]!r} 尚无对应条件。请核对原话或写明无法检查的原因。"]
    return []


@dataclass
class Target:
    key: str
    module: str
    spec: dict
    goals: set
    previous: dict | None = None
    game_id: str | None = None


def compare_target(check, target, ids, locations):
    kind, spec = check["kind"], target.spec
    if kind in scene_conditions.KINDS:
        return scene_conditions.compare(check, spec, ids)
    if kind == "npc_schedule":
        return schedule_conditions.compare(check["expected"], spec, locations)
    if kind == "forbid_module":
        return {"created": True}, "要求排除此模块，方案却创建了该任务。"
    if kind == "event_hearts":
        actual = {k: spec.get(k) for k in ("friend", "hearts")}
        friend, error = scene_conditions.resolve(check["expected"]["friend"], "npc", ids)
        if error:
            return actual, error
        check = {**check, "expected": {**check["expected"], "friend": friend}}
    elif kind == "npc_rain":
        actual = npc_schedule(spec)
    else:
        field = check["expected"]["field"]
        actual = {"present": field in spec, **({field: spec[field]} if field in spec else {})}
    return actual, condition_difference(check, spec, target.previous, locations)


def group_checks(checks, targets, groups):
    """把模型从原文提取的组内限制绑定到规划器声明的关系组。"""
    by_key = {t.key: t for t in targets if t.module == "npc"}
    usual = {c["subject"] for c in checks if c["kind"] == "npc_rain" and c["expected"]["mode"] == "usual"}
    for check in checks:
        yield check
        group_kind = check["expected"].get("unchanged_group")
        if group_kind is None:
            continue
        group_members = [[by_key[k] for k in g["members"]] for g in groups if g["kind"] == group_kind]
        related = [group for group in group_members if any(t.spec["name"] == check["subject"] for t in group)]
        if len(related) != 1:
            yield {**check, "binding_error": f"{check['subject']} 需要唯一的 {group_kind} 关系组，方案匹配到 {len(related)} 组。"}
            continue
        for target in related[0]:
            name = target.spec["name"]
            if name != check["subject"] and name not in usual:
                yield {**check, "subject": name, "binding": "exclusive_group",
                       "expected": {"mode": "usual", "location": None}}
                usual.add(name)


def evaluate(checks, targets, goals, uncovered, groups=(), selected=None):
    decisions = []
    by_goal = {g["id"]: g for g in goals}
    names = Counter((t.module, t.spec["name"]) for t in targets)
    ids = {(t.module, t.spec["name"]): t.game_id if names[t.module, t.spec["name"]] == 1 else None
           for t in targets if t.game_id}
    locations = {name: game_id for (module, name), game_id in ids.items() if module == "map"}
    for check in group_checks(checks, targets, groups):
        goal = by_goal[check["goal"]]
        subject, kind = check["subject"], check["kind"]
        candidates = [t for t in targets if t.module == check["module"]]
        positive = goal["kind"] == "implement"
        owned = [t for t in candidates if goal["id"] in t.goals]
        if positive and not owned and goal["id"] in uncovered:
            decisions.append({**check, "task": None, "status": "uncovered"})
            continue
        if "binding_error" in check:
            decisions.append({**check, "task": None, "status": "failed",
                              "issue": f"{goal['id']} 原文 {check['quote']!r}。{check['binding_error']}"})
            continue
        if subject == "*":
            matches = candidates
        elif subject is not None:
            # “只有姐姐改日程”也约束妹妹，即使该句的实现任务归姐姐。
            preserve = kind.startswith("forbid_") or (kind == "npc_rain" and check["expected"]["mode"] == "usual")
            matches = [t for t in (owned if positive and not preserve else candidates) if t.spec["name"] == subject]
        else:
            matches = owned if positive else candidates
            if selected is not None:
                matches = [t for t in matches if t.key == selected]
        label = f"{goal['id']} 原文 {check['quote']!r}"
        if not matches:
            named_creation = subject not in (None, "*") and any(
                g["kind"] == "implement" and g["module"] == check["module"] and subject in g["quote"]
                for g in goals if g["id"] not in uncovered)
            vanilla = subject in VILLAGERS or subject in VILLAGERS.values()
            exclusion = kind.startswith("forbid_") or kind in scene_conditions.KINDS or kind == "npc_schedule"
            if not positive and exclusion and (kind == "forbid_module" or not named_creation or vanilla):
                decisions.append({**check, "task": None, "status": "no_target"})
            else:
                decisions.append({**check, "task": None, "status": "failed",
                                  "issue": f"{label} 缺少负责该条件的 {check['module']} 任务，作用对象为 {subject!r}。"})
            continue
        if subject != "*" and len(matches) > 1:
            decisions.append({**check, "task": None, "status": "failed",
                              "issue": f"{label} 匹配了多个任务。请按原文区分任务的目标编号和名称。"})
            continue
        for target in matches:
            actual, delta = compare_target(check, target, ids, locations)
            row = {**check, "task": target.key, "status": "failed" if delta else "passed", "actual": actual}
            if delta:
                row["issue"] = f"{target.key}（{target.spec['name']}）{label}。{delta}"
            decisions.append(row)
    return decisions
