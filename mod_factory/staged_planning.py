"""将项目分工与单项字段分开规划。只有完整方案通过原有检查后才交给调度器。"""
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
import re

from . import guidance
from .content import valid_text
from .modules import item
from .project_plan import (Assignment, PROJECT_REFERENCES, check_asset_aliases, checked_layout, checked_spec,
                           contract, normalize_project_plan, prefer_uploaded_icon)
from .relations import referenced_tasks
from .runner import RunError, write_json
from .scene_conditions import opening_issues


def needs_stages(active):
    """简单的单项和双模块需求保留一次规划。多人和较长的任务链先拆分。"""
    return (len(active) >= 3 or sum(g["module"] == "npc" for g in active) > 1
            or any(g["module"] == "npc" and any(word in g["quote"] for word in ("双胞胎", "夫妻", "好友组"))
                   for g in active))


def question(result):
    return isinstance(result, dict) and set(result) == {"question"}


def layout(outline):
    return {**outline, "tasks": [{**{k: v for k, v in t.items() if k not in ("name", "links")},
                                  "spec": {"name": t["name"]}} for t in outline["tasks"]]}


def bind_group_settings(indexed, groups, evidence, settings):
    """同一句已核对的集体设定可以绑定给同组的多个角色。个人目标不能跨人复制。"""
    quotes = {g["id"]: g["quote"] for g in evidence["goals"]
              if g["module"] == "npc" and g["decision"] in ("accept", "skill_only")}
    for fact in settings:
        goal, subject = fact["goal"], fact.get("subject")
        if not subject or goal not in quotes:
            continue
        related = [group["members"] for group in groups
                   if any(goal in indexed[k]["goal_ids"] for k in group["members"])]
        if len(related) != 1:
            continue
        members = [indexed[k] for k in related[0]]
        quote = quotes[goal]
        named = {t["spec"]["name"] for t in members if t["spec"]["name"] in quote}
        if subject != "*" and (subject not in named or len(named) < 2):
            continue
        if not any(quote in t["goals"] and goal in t["goal_ids"] for t in members):
            continue
        for member in members:
            if goal not in member["goal_ids"] and subject in ("*", member["spec"]["name"]):
                member["goal_ids"].append(goal)
                if not any(q in quote or quote in q for q in member["goals"]):
                    member["goals"].append(quote)


def outline_order(outline, chosen, evidence, mod_id, intent):
    tasks = outline.get("tasks") if isinstance(outline, dict) else None
    if not isinstance(tasks, list) or len(tasks) > 100:
        raise ValueError("tasks 须为不超过 100 项的数组。")
    for t in tasks:
        if (not isinstance(t, dict) or not valid_text(t.get("name"), 80) or "spec" in t
                or not isinstance(t.get("links"), list) or not t.get("goal_ids")):
            raise ValueError("每项分工须含 name、goal_ids 和 links。请在下一阶段填写 spec。")
        if not isinstance(t.get("module"), str) or t["module"] not in chosen:
            raise ValueError("请使用本次目录中的模块。")
    plan = layout(deepcopy(outline))
    normalize_project_plan(plan, evidence)
    indexed, _, problems = checked_layout(plan, evidence["request"], mod_id)
    if problems:
        raise ValueError(" ".join(problems))
    if plan.get("groups") and intent.get("settings"):
        bind_group_settings(indexed, plan["groups"], evidence, intent["settings"])
        checked_layout(plan, evidence["request"], mod_id)
    nodes, graph, owners = [], {}, {}
    for t in tasks:
        key, module = t["id"], chosen[t["module"]]
        bindings, deps = t["assets"], t["depends_on"]
        slots = contract(module)["assets"]
        if (not isinstance(bindings, dict) or bindings.keys() != slots.keys()
                or not all(item.valid_key(v) for v in bindings.values())):
            raise ValueError(f"{key} 的素材槽须为 {list(slots)}。请为每个槽绑定一个合法别名。")
        if not isinstance(deps, list) or any(not item.valid_key(d) or d not in indexed for d in deps):
            raise ValueError(f"{key} 的 depends_on 须列出已分配的任务 ID。")
        graph[key] = list(deps)
        fields = PROJECT_REFERENCES.get(module.KEY, {})
        seen = set()
        for link in t["links"]:
            if (not isinstance(link, dict) or set(link) != {"field", "from"}
                    or not all(isinstance(v, str) for v in link.values())):
                raise ValueError(f"{key}.links 每项须含 field 和 from 两个字符串。")
            field, source = link["field"], link["from"]
            if source not in indexed or indexed[source]["module"] not in fields.get(field, ()):
                if field == "after_choice":
                    raise ValueError(f"{key}.{field} 不能引用 {source}。请将 after_choice 放在后续任务的 links 中，"
                                     "from 指向有选项的事件。事件不反向引用后续任务。")
                raise ValueError(f"{key}.{field} 不能引用 {source}。请核对来源类型。")
            if "." not in field and field in seen:
                raise ValueError(f"{key}.{field} 只能指定一个来源。")
            seen.add(field)
            graph[key].append(source)
        row = indexed[key]
        nodes.append(Assignment(key, module, row["spec"], {}, bindings, tuple(deps), row["goals"], tuple(row["goal_ids"])))
        for goal in row["goal_ids"]:
            owners.setdefault(goal, []).append(t)
    check_asset_aliases(nodes)
    errors = guidance.project_scope_issues(evidence, nodes, outline["uncovered"])
    if errors:
        raise ValueError(" ".join(errors))
    for relation in intent.get("relations", ()):
        left, right = (owners.get(relation[k], []) for k in ("consumer", "producer"))
        if not left or not right:
            continue
        if len(left) != 1 or len(right) != 1:
            raise ValueError(f"{relation['quote']!r} 对应多个对象。请拆分目标或向玩家确认。")
        field, source = relation["field"], right[0]["id"]
        if {"field": field, "from": source} not in left[0]["links"]:
            raise ValueError(f"{left[0]['id']}.links 须通过 {field} 引用 {source}。")
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as error:
        raise ValueError(f"分工依赖成环 {error.args[1]}。后续委托不要反向依赖上一任务。") from None
    for t in tasks:
        row = indexed[t["id"]]
        t.update(goals=row["goals"], goal_ids=row["goal_ids"])
    return order


def task_context(context, outline, task, indexed, module, scope):
    ids = {g["id"] for g in scope["goals"]}
    related = {l["from"] for l in task["links"]} | set(task["depends_on"])
    for group in outline.get("groups", ()):
        if task["id"] in group["members"]:
            related.update(group["members"])
    # 只传递关联任务中会影响本项规划的字段。避免其他任务的文案和无关配置进入请求。
    shared = ("name", "birth_season", "birth_day", "home_location", "home_x", "home_y",
              "daily_line", "greeting", "offer", "mode", "location", "monster", "cooldown_days",
              "friend", "hearts", "after_event")
    upstream = {}
    for key in sorted(related - {task["id"]}):
        spec = indexed[key]["spec"]
        row = {k: spec[k] for k in shared if k in spec}
        if "branches" in spec:
            row["branches"] = [{k: b[k] for k in ("label", "outcome") if k in b} for b in spec["branches"]]
        upstream[key] = row
    intent = context["intent"]
    return {
        "request": context["request"], "answers": context.get("answers", []),
        "task": {k: task[k] for k in ("id", "module", "name", "goals", "links")},
        "module": contract(module), "upstream": upstream,
        "tasks": [{k: t[k] for k in ("id", "module", "name", "links")} for t in outline["tasks"]],
        "groups": outline.get("groups", []),
        "settings": [f for f in intent.get("settings", ()) if f["goal"] in ids],
        "prices": [p for p in intent.get("prices", ()) if p["entry"] in ids],
        "requirements": intent.get("requirements", []), "preferences": intent.get("preferences", []),
        "gameplay_conditions": {k: [r for r in rows if r["goal"] in ids]
                                for k, rows in context["gameplay_conditions"].items()},
        **({"map_tiles": context["map_tiles"]} if "map_tiles" in context and
           ({"map", "dungeon"} & {indexed[k]["module"] for k in related | {task["id"]}}) else {}),
    }


def spec_issues(result, task, module, indexed, mod_id):
    if question(result):
        return [] if valid_text(result["question"], 500) else ["请写明需要补充的问题。"]
    if not isinstance(result, dict) or set(result) != {"spec"} or not isinstance(result["spec"], dict):
        return ["只返回当前任务的 spec 对象。请保留原分工。"]
    spec, key = result["spec"], task["id"]
    if module.PLAN_KEY in spec and isinstance(spec[module.PLAN_KEY], dict) and "name" not in spec:
        return [f"请将 {module.PLAN_KEY} 中的字段直接放入 spec，包括 name 和 description。"
                "不要嵌套模块名称或附加素材路径。程序会根据分工生成文件路径和 ID。"]
    # 仅去掉与已锁定分工完全一致的冗余元数据。不同值或未知字段仍由模块拒绝。
    for field in ("id", "module", "assets", "depends_on", "goal_ids", "goals", "links"):
        if field not in module.PLAN_FIELDS and field in spec and spec[field] == task[field]:
            del spec[field]
    if spec.get("name") != task["name"]:
        return [f"{key} 的 name 须为 {task['name']!r}。"]
    try:
        checked_spec(key, module, spec, {**indexed, key: {**indexed[key], "spec": spec}}, mod_id)
        if module.KEY in ("event", "festival"):
            errors = opening_issues(spec, task["goals"])
            if errors:
                return errors
        for field in PROJECT_REFERENCES.get(module.KEY, ()):
            actual = sorted(referenced_tasks(result, field))
            expected = sorted(l["from"] for l in task["links"] if l["field"] == field)
            if actual != expected:
                return [f"{key}.{field} 的项目来源须为 {expected}，当前为 {actual}。请按 links 填写引用。"]
        if module.KEY == "mail" and "after_choice" in spec:
            parent = indexed[spec["after_choice"]["from"]]["spec"]
            text = "".join(task["goals"])
            extras = []
            if ("after_event" in spec and spec["after_event"] == parent.get("after_event")
                    and not re.search(r"看过|已看|前置|事件|剧情|seen|event", text, re.I)):
                extras.append("after_event")
            if ("hearts" in spec and spec["hearts"] == parent.get("hearts") and spec["friend"] == parent.get("friend")
                    and not re.search(r"心|好感.{0,6}(?:达到|至少|超过|要求|不低于)|hearts?", text, re.I)):
                extras.extend(("friend", "hearts"))
            if extras:
                return [f"该信已用 after_choice 绑定分支。请移除从事件重复继承的条件 {', '.join(extras)}。"]
    except (ValueError, KeyError, TypeError) as error:
        return [str(error)]
    return []


def repair_owner(message, indexed):
    # 只接受校验器在开头标明的任务。不要把提示中的被引用对象或玩家原话当成修复目标。
    match = re.match(r"^([a-z][a-z0-9_]{0,31})(?=[.（：]| (?:的 |的任务信日期|使用地图 ))", message)
    if match and match[1] in indexed:
        return match[1]


def plan_stages(run, context, chosen, evidence, mod_id, issues):
    modules = {k: {field: v for field, v in contract(m).items()
                   if field in ("scope", "assets", "exports", "references")} for k, m in chosen.items()}
    order = []

    def check_outline(result):
        if question(result):
            return issues(result)
        # 兼容仍返回旧版完整方案的服务。完整方案必须通过全部发布前规划检查。
        if (isinstance(result, dict) and isinstance(result.get("tasks"), list) and result["tasks"]
                and all(isinstance(t, dict) and "spec" in t for t in result["tasks"])):
            return issues(result)
        try:
            order[:] = outline_order(result, chosen, evidence, mod_id, context["intent"])
            prefer_uploaded_icon(result["tasks"], context["assets"], context["request"])
        except (ValueError, TypeError, KeyError) as error:
            return [str(error)]
        return []

    outline = run.ask("project-outline", {**context, "modules": modules}, check_outline, evidence=evidence)
    if question(outline) or any("spec" in t for t in outline["tasks"]):
        return outline
    write_json(run.path / "outline.json", outline)
    frozen = {t["id"]: t for t in outline["tasks"]}
    plan = layout(deepcopy(outline))
    indexed = {t["id"]: t for t in plan["tasks"]}

    remaining = dict.fromkeys(order, run.retries)

    def fill(key, problems=None):
        task = frozen[key]
        module = chosen[task["module"]]
        scope = guidance.for_task(evidence, module.KEY, indexed[key]["goals"], indexed[key]["goal_ids"])
        skills = dict.fromkeys([*module.CORE_SKILLS, *(s["id"] for s in guidance.skill_matches(scope["goals"]))])
        inputs = task_context(context, outline, task, indexed, module, scope)
        if problems:
            inputs.update(current_spec=indexed[key]["spec"], problems=problems)
        start = run.call_number
        result = run.ask("project-repair" if problems else "project-task", inputs,
                         lambda r: spec_issues(r, task, module, indexed, mod_id), skills, evidence=scope,
                         progress={"task": key, "index": order.index(key) + 1, "total": len(order)},
                         retries=remaining[key] - 1 if problems else run.retries)
        if problems:
            remaining[key] -= max(1, run.call_number - start)
        if question(result):
            return result
        indexed[key]["spec"] = result["spec"]

    for key in order:
        answer = fill(key)
        if answer:
            return answer
    while True:
        candidate = deepcopy(plan)
        errors = issues(candidate)
        if not errors:
            return candidate
        targets = [repair_owner(e, indexed) for e in errors]
        if None in targets or any(not remaining[k] for k in targets):
            run.invalidate_plan(None if None in targets else targets)
            raise RunError("项目联合检查失败。" + " ".join(errors))
        key = next(k for k in order if k in targets)
        before = indexed[key]["spec"]
        answer = fill(key, [e for k, e in zip(targets, errors) if k == key])
        if answer:
            return answer
        if before == indexed[key]["spec"]:
            run.invalidate_plan({key})
            raise RunError(f"任务 {key} 未修正。" + " ".join(errors))
