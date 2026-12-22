"""已发布项目的对话修订。模型只能提议已知任务的字段，应用时再次检查。"""
from copy import deepcopy

from . import intake, project, project_versions as versions
from .content import same_value
from .gameplay_conditions import Target
from .intent import PROJECT_PRICE_FIELDS
from .modules import MODULES
from .project_plan import checked_assignments
from .provider import model_json, strict_json
from .relations import identity_issues, resolved_links
from .runner import ROOT, RunError, json_text, sha256, write_json
from .setting_facts import FIELDS, PRICE_LABELS, has_number, opposite_price_role, price_conflict
from .setting_sources import build_report


def base(state):
    return {"number": versions.number(state), "plan": project.approval_digest(state),
            "zip": state["release"]["sha256"]}


def check_base(state, edit):
    if (state["status"] != "built" or not state.get("release") or
            state["release"].get("archive_audit", {}).get("status") != "passed" or
            state.get("requirements", {}).get("sha256") != project.approval_digest(state)):
        raise ValueError("请先通过项目发布检查，再修改成品。")
    if edit and edit["base"] != base(state):
        raise ValueError("当前成品已经改变。请放弃原修订并重新描述。")


def price_role(module, field):
    return next((role for role, name in PROJECT_PRICE_FIELDS.get(module, {}).items() if name == field), None)


def field_label(module, field):
    return (PRICE_LABELS.get(price_role(module, field)) or FIELDS.get(module, {}).get(field) or
            {"name": "名称", "description": "说明", "asset": "素材", "routes": "日程路线",
             "daily_route": "平日路线", "rain_route": "雨天路线"}.get(field, field))


def proposal(state, edit, changes):
    check_base(state, edit)
    if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
        raise ValueError("请提供 1 至 100 个需要修改的字段。")
    plan = deepcopy(state["plan"])
    tasks = {t["id"]: t for t in plan["tasks"]}
    seen = set()
    messages = [turn["text"] for turn in edit["turns"]]
    answer = edit.get("answer")
    if answer is not None and (not isinstance(answer, str) or answer not in messages[-1] or
                               not any(c.isalnum() for c in answer)):
        raise ValueError("请逐字引用本轮补充的回答。")
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"task", "field", "value", "quote"}:
            raise ValueError("每项修改须包含任务、字段、新值和玩家引句。")
        key, field, value, quote = (change[k] for k in ("task", "field", "value", "quote"))
        if not isinstance(key, str) or key not in tasks or not isinstance(field, str):
            raise ValueError("只能修改已有任务的玩法字段。")
        task = tasks[key]
        if field not in MODULES[task["module"]].PLAN_FIELDS or (key, field) in seen:
            raise ValueError(f"{key}.{field} 未声明或重复。")
        if (not isinstance(quote, str) or not any(c.isalnum() for c in quote)
                or not any(quote in text for text in messages)):
            raise ValueError("请为每个字段提供本次对话中的玩家原话。")
        role = price_role(task["module"], field)
        if role and value is not None:
            source = next(text for text in reversed(messages) if quote in text)
            # 先给金额、再回答价格方向时，两个回合共同限定同一笔价格。
            wrong_answer = (answer and len(changes) == 1 and quote not in messages[-1] and
                            opposite_price_role(role, answer))
            if (type(value) is not int or not has_number(value, quote)
                    or wrong_answer or price_conflict(role, value, quote) or price_conflict(role, value, source)):
                raise ValueError("新价格或买卖方向与玩家原话不符。请明确说明买价或出货价和金额。")
        if field in task["spec"] and same_value(task["spec"][field], value):
            raise ValueError(f"{key}.{field} 与当前值相同。")
        seen.add((key, field))
        task["spec"][field] = value

    if not answer and not any(c["quote"] in messages[-1] for c in changes):
        raise ValueError("修订缺少本轮回答的依据。请明确要修改的内容。")
    nodes = checked_assignments(plan, state["request"], state["mod_id"])
    errors = identity_issues(nodes)
    if errors:
        raise ValueError(" ".join(errors))
    links = resolved_links(plan["tasks"], nodes)
    if links != state["requirements"].get("links", []):
        raise ValueError("修订不能改变任务间的对象引用。请新建项目调整分工。")
    affected = set()
    direct = {k for k, _ in seen}
    for node in nodes:
        if node.key in direct or affected.intersection(node.depends):
            affected.add(node.key)
    preview = versions.differences(state, {"plan": plan, "assets": state["assets"]})
    for change in preview:
        change["label"] = field_label(change["module"], change["field"])
    summary = {"changes": changes, "diff": preview,
               "affected": [n.key for n in nodes if n.key in affected],
               "reuse": [n.key for n in nodes if n.key not in affected],
               "author": [n.key for n in nodes if n.key in affected and not hasattr(n.module, "compile")]}
    return plan, nodes, summary


def propose(state, pref, text, provider):
    pending = pref.get("edit")
    check_base(state, pending)
    turns = list((pending or {}).get("turns", []))
    turns.append({"text": text})
    edit = {"base": base(state), "turns": turns}
    pref["edit"] = edit
    tasks = state["plan"]["tasks"]
    modules = {t["module"]: MODULES[t["module"]] for t in tasks}
    context = {"current_tasks": tasks, "history": state.get("revision_turns", [])[-8:],
               "turns": turns, "pending": (pending or {}).get("changes", []),
               "constraints": {k: m.PLAN_CONTEXT for k, m in modules.items()},
               "editable_fields": {k: list(m.PLAN_FIELDS) for k, m in modules.items()}}
    prompt = (ROOT / "prompts/project-revision.md").read_text(encoding="utf-8")
    if len(json_text(context)) > 200_000:
        raise ValueError("修订上下文过长。请缩短需求，或放弃本轮修订后重试。")
    if text.casefold().strip(" ！!?？。") in intake.GREETINGS:
        turns[-1]["reply"] = "你想调整这个成品中的哪个对象和哪项设置？"
        return
    model = provider()
    start = len(model.events)
    try:
        result = model_json(model.complete(prompt, context))
        if isinstance(result, dict) and set(result) == {"question"}:
            decision = intake.check_decision({"decision": "clarify", **result}, {})
            turns[-1]["reply"] = decision["reply"]
            return
        if not isinstance(result, dict) or set(result) not in ({"changes"}, {"changes", "answer"}):
            raise ValueError("模型没有给出可核对的字段修改。请补充具体要求。")
        if "answer" in result:
            edit["answer"] = result["answer"]
        _, _, summary = proposal(state, edit, result["changes"])
        edit.update(summary)
        turns[-1]["reply"] = f"准备修改 {len(summary['diff'])} 个字段。请核对下方差异。"
    except (ValueError, KeyError, TypeError):
        if model.events[start:]:
            model.events[-1]["status"] = "validation_failed"
        raise
    finally:
        for event in model.events[start:]:
            event.update(stage="revision", attempt=len(turns))


def record_sources(root, previous, candidate, nodes, edit):
    old = {n.key: n for n in checked_assignments(previous["plan"], previous["request"], previous["mod_id"])}
    targets = [Target(n.key, n.module.KEY, n.spec, set(n.goal_ids), previous=old[n.key].spec,
                      game_id=n.pack.get("entry_id")) for n in nodes]
    report, _ = build_report(targets)
    original = project.setting_status(root, previous).get("tasks", {})
    quotes = {(c["task"], c["field"]): c["quote"] for c in edit["changes"]}
    for key, task in report["tasks"].items():
        prev = original.get(key, {})
        if prev and not any(task_id == key for task_id, _ in quotes):
            report["tasks"][key] = prev
            continue
        if prev:
            task["unverified"] = prev.get("unverified", [])
        for field, row in task["fields"].items():
            prior = prev.get("fields", {}).get(field)
            if prior and same_value(prior["value"], row["value"]):
                task["fields"][field] = prior
            elif (key, field) in quotes:
                row.update(source="revision", source_label="玩家确认修订", evidence=[{"quote": quotes[key, field]}])
            elif row["source"] == "model":
                row.update(source="revision", source_label="修订后的方案")
    if any(t["unverified"] for t in report["tasks"].values()):
        report["status"] = "partial"
    digest = versions.save_record(root, report)
    candidate["setting_sources"] = {"record": f"versions/{digest}.json", "sha256": digest}
    if any(not price_role(c["module"], c["field"]) for c in edit["diff"]):
        conditions = previous.get("gameplay_conditions") or {}
        candidate["gameplay_conditions"] = {"status": "partial", "unverified": [
            *conditions.get("unverified", []),
            {"quote": edit["turns"][-1]["text"], "reason": "修订后的玩法条件仍需核对。"}]}


def build(root, candidate, edit, options, factory):
    """仅接续同一份预览。调度器会逐个校验已完成任务的片段。"""
    checkpoint = root / "revision-work.json"
    if edit.get("checkpoint"):
        raw = checkpoint.read_bytes()
        if sha256(raw) != edit["checkpoint"]:
            raise ValueError("修订进度文件已改变。请重新生成预览。")
        saved = strict_json(raw)
        if any(saved[k] != candidate[k] for k in ("revision", "requirements", "assets", "change")):
            raise ValueError("修订进度与本次预览不符。请重新生成预览。")
        for key in edit["affected"]:
            prior = saved["tasks"][key]
            if prior["status"] == "succeeded":
                candidate["tasks"][key] = prior
            else:
                candidate["tasks"][key]["attempts"] = prior["attempts"]
    write_json(checkpoint, candidate)
    try:
        project.execute(root, candidate, options, factory, checkpoint=checkpoint)
    finally:
        edit["checkpoint"] = sha256(checkpoint.read_bytes())


def apply(root, state, pref, options, factory):
    """调用者持有项目锁。只有完整通过校验的新版本可以替换 project.json。"""
    edit = pref["edit"]
    plan, nodes, summary = proposal(state, edit, edit["changes"])
    if any(edit[k] != v for k, v in summary.items()):
        raise ValueError("修订预览已改变。请重新生成预览。")
    versions.download(root, state)
    candidate = deepcopy(state)
    candidate.update(plan=plan, revision=state["revision"]+1, status="pending", release=None)
    candidate["confirmed_plan"] = candidate["requirements"]["sha256"] = project.approval_digest(candidate)
    for node in nodes:
        if node.key in summary["affected"]:
            task = candidate["tasks"][node.key]
            task.update(status="pending", message="", writes=[list(claim) for claim in node.claims()])
    candidate["change"] = {"note": edit["turns"][-1]["text"][:140], "affected": summary["affected"],
                           "turns": edit["turns"], "changes": edit["changes"]}
    candidate["revision_turns"] = [*state.get("revision_turns", []), *edit["turns"]][-8:]
    record_sources(root, state, candidate, nodes, edit)
    build(root, candidate, edit, options, factory)
    if options.pause_requested() or candidate["status"] == "paused":
        raise RunError("本次修订已暂停。当前版本仍可下载。请确认后重新尝试。")
    if candidate["status"] != "built" or not candidate.get("release"):
        error = candidate.get("publish_error") or (candidate.get("service_error") or {}).get("message")
        error = error or next((t["message"] for t in candidate["tasks"].values()
                               if t["status"] != "succeeded" and t.get("message")), "任务未完成。")
        raise RunError(f"修订未发布。{error} 当前版本仍可下载。")
    candidate["versions"] = versions.archive(root, state, pref["sources"])
    write_json(root / "project.json", candidate)
    pref["previous_release"] = state["release"]
    pref.pop("edit", None)
