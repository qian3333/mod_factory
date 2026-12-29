"""本地 HTTP 和工作台界面共用的操作约束。"""
import re

from . import intake
from .runner import json_text, read_json, sha256
from .workbench_limits import limits


class Busy(ValueError):
    pass


def preferences(root):
    path = root / "workbench.json"
    pref = read_json(path) if path.is_file() else {"generate_missing": False, "sources": {}}
    # 旧预览列出了需要模型编写补丁的任务。升级后只更新费用提示，确认时仍核对全部差异。
    edit = pref.get("edit")
    if edit and "author" in edit:
        edit["author"] = []
    return pref


def version(state, pref, usage):
    return sha256(json_text([state, pref, usage]).encode())


def actions(state, pref, missing, active):
    if active:
        return ["pause"] if active.get("can_pause") else []
    available = ["organize", "limits"]
    if pref.get("archived"):
        return available
    available += ["preference"]
    if state.get("versions"):
        available.append("restore")
    if state.get("release"):
        if pref.get("edit"):
            available.append("discard")
        else:
            available.append("assets")
        if (state["status"] == "built" and state.get("requirements") and
                state["release"].get("archive_audit", {}).get("status") == "passed"):
            available.append("revise")
            if pref.get("edit", {}).get("changes"):
                available.append("apply")
        return [*available, "download"]
    if state.get("service_error"):
        return [*available, "service", *(["assets"] if state.get("plan") and missing else [])]
    if state["plan"] is None:
        if state["planner"]["status"] == "waiting_input":
            return [*available, "answer"]
        if state["planner"]["status"] in ("failed", "interrupted", "paused"):
            return [*available, "resume", "replan"]
        return [*available, "resume"]
    available += ["assets", "replan"]
    if state["status"] == "awaiting_confirmation":
        if not state["plan"]["uncovered"] and state["tasks"] and not state.get("binding_errors"):
            available.append("confirm")
        return available
    if any(m["can_draw"] and not m["candidates"] for m in missing):
        available.append("generate")
    if any(t["status"] in ("failed", "interrupted") for t in state["tasks"].values()):
        available.append("retry")
    if not state["plan"]["uncovered"] and (not missing or state["status"] in ("paused", "running", "pending")):
        available.append("resume")
    return available


def operation(action, payload):
    key = payload.get("operation_id")
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("请提供有效的操作编号。")
    return key, sha256(json_text([action, payload]).encode())


def replay(pref, key, digest):
    stamp = pref.get("receipts", {}).get(key)
    if stamp and stamp != digest:
        raise Busy("这个操作编号已经用于其他内容。请刷新项目。")
    return bool(stamp)


def check(action, body, detail):
    if body.get("expected_version") != detail["version"]:
        raise Busy("项目已有变化。请核对最新进度后再操作。")
    if action not in detail["allowed_actions"] or action == "download":
        raise Busy("当前阶段不能执行此操作。请刷新项目。")
    fields = {"assets": {"files", "replace"}, "replan": {"request"}, "generate": {"aliases"},
              "service": {"fast_retry"},
              "revise": {"text"}, "restore": {"number"},
              "retry": {"task"}, "answer": {"text"}, "preference": {"generate_missing"},
              "limits": {"limits", "prices"}, "organize": {"favorite", "archived"}}
    if body.keys() - {"operation_id", "expected_version"} - fields.get(action, set()):
        raise ValueError("操作包含无效字段。")
    if action == "service" and "fast_retry" in body and (
            body["fast_retry"] is not True or not detail.get("can_fast_retry")):
        raise ValueError("当前步骤不支持关闭思考后重试。请使用普通恢复。")
    if action == "limits":
        limits(body.get("limits"))
    if action == "organize":
        flags = body.keys() & fields[action]
        if not flags or any(type(body[k]) is not bool for k in flags):
            raise ValueError("请选择收藏或归档状态。")
    if action == "preference" and type(body.get("generate_missing")) is not bool:
        raise ValueError("请选择是否自动补图。")
    if action == "generate":
        aliases = body.get("aliases")
        eligible = {m["alias"] for m in detail["missing"] if m["can_draw"] and not m["candidates"]}
        if (not aliases or not isinstance(aliases, list) or not all(isinstance(a, str) and a in eligible for a in aliases)
                or len(set(aliases)) != len(aliases)):
            raise ValueError("请只选择尚未提供且可补画的图片。")
        usage = detail["usage"]
        if len(aliases) + usage["images"] > usage["limits"]["images"]:
            raise ValueError("所选图片超过项目补图上限。请减少数量或调整上限。")
    if action == "restore":
        if type(body.get("number")) is not int or body["number"] < 1:
            raise ValueError("请指定要恢复的历史版本。")
    if action in {"replan", "revise"}:
        text = body.get("request" if action == "replan" else "text")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 6000:
            raise ValueError("请填写 1 至 6000 字的玩法需求。")
        if intake.control_text(text):
            raise ValueError(intake.BOUNDARY)
    if action == "retry" and not any(t["id"] == body.get("task") and t["status"] in ("failed", "interrupted")
                                     for t in detail["tasks"]):
        raise ValueError("请指定一个失败或中断的任务。")
    if action == "assets":
        files = body.get("files")
        if not isinstance(files, list) or not files or not all(isinstance(f, dict) for f in files):
            raise ValueError("请先选择素材。")
        provided = {f["alias"] for f in detail["files"]}
        targets = provided | {m["alias"] for m in detail["missing"]}
        for file in files:
            if file.get("alias") not in targets:
                raise ValueError("请为当前项目选择有效的素材位置。")
            if file["alias"] in provided and body.get("replace") is not True:
                raise ValueError("请先确认是否替换原素材。")
