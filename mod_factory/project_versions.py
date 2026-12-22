"""仅记录已打包版本。旧版计划与任务结果通过内容摘要引用。"""
import re
import time

from .provider import strict_json
from .runner import json_text, sha256, write_json


def number(state):
    return len(state.get("versions", [])) + 1


def entry(state):
    release = state["release"]
    return {"number": number(state), "sha256": release["sha256"], "checks": release["checks"],
            "created": release.get("created"), "note": state.get("change", {}).get("note", "首次制作"),
            "affected": state.get("change", {}).get("affected", [])}


def listing(state):
    rows = [{k: v for k, v in row.items() if k != "snapshot"} for row in state.get("versions", [])]
    if state.get("release") and state["status"] == "built":
        rows.append({**entry(state), "current": True})
    return rows[::-1]


def path_for(root, digest):
    if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("版本摘要无效。")
    path = root / "versions" / (digest + ".json")
    if path.resolve() != root.resolve() / "versions" / path.name:
        raise ValueError("版本文件必须位于项目目录内。")
    return path


def save_record(root, data):
    digest = sha256(json_text(data).encode())
    path = path_for(root, digest)
    path.parent.mkdir(exist_ok=True)
    if not path.exists() or sha256(path.read_bytes()) != digest:
        write_json(path, data)
    return digest


def archive(root, state, sources=None):
    """写好不可变快照，再由调用方随新项目状态一起提交索引。"""
    if state["status"] != "built" or not state.get("release"):
        return list(state.get("versions", []))
    saved = {k: v for k, v in state.items() if k != "versions"}
    digest = save_record(root, {"state": saved, "sources": sources or {}})
    return [*state.get("versions", []), {**entry(state), "snapshot": digest}]


def load(root, state, selected):
    if type(selected) is not int or not 1 <= selected <= number(state):
        raise ValueError("找不到指定的项目版本。")
    if selected == number(state):
        if state["status"] != "built" or not state.get("release"):
            raise ValueError("这个版本尚未完成。")
        return state, {}
    row = state["versions"][selected - 1]
    path = path_for(root, row["snapshot"])
    raw = path.read_bytes()
    if sha256(raw) != row["snapshot"]:
        raise ValueError("历史版本的记录已改变。")
    snapshot = strict_json(raw)
    saved = snapshot["state"]
    if (saved["mod_id"] != state["mod_id"] or row["number"] != selected or
            saved["release"]["sha256"] != row["sha256"] or saved["status"] != "built"):
        raise ValueError("历史版本与项目不匹配。")
    return saved, snapshot["sources"]


def download(root, state):
    from .project import approval_digest
    release = state.get("release")
    if not release or state["status"] != "built":
        raise FileNotFoundError("这个项目尚未生成发布包。")
    if state.get("requirements") and state["requirements"]["sha256"] != approval_digest(state):
        raise ValueError("需求或分工与发布包不符。请重新检查项目。")
    return read_archive(root, release)


def read_archive(root, release):
    path = (root / release["zip"]).resolve()
    if path.parent != root.resolve() / "releases" or path.suffix != ".zip":
        raise ValueError("发布包路径无效。")
    data = path.read_bytes()
    if sha256(data) != release["sha256"]:
        raise ValueError("发布包摘要不匹配。请重新构建。")
    return data, path.name


def restore(root, state, pref, selected):
    from .game import project_snapshot
    from .project import check_bound_assets
    if selected == number(state):
        raise ValueError("当前已是这个版本。")
    saved, sources = load(root, state, selected)
    # 先核对旧 ZIP 与方案、素材及试玩记录，再切换项目。保留全部后续版本。
    project_snapshot(root, state=saved)
    check_bound_assets(root, saved)
    if saved.get("binding_errors"):
        raise ValueError("历史版本的素材已缺失或改变。请先恢复对应文件。")
    report = saved["release"].get("game_report")
    if report:
        path = (root / report).resolve()
        if not path.is_relative_to(root.resolve() / "game-tests") or path.name != "game-report.json":
            raise ValueError("历史版本的试玩记录路径无效。")
        data = path.read_bytes()
        expected = saved["release"].get("game_report_sha256")
        evidence = strict_json(data)
        if ((expected and sha256(data) != expected) or not isinstance(evidence, dict)
                or evidence.get("zip_sha256") != saved["release"]["sha256"]):
            raise ValueError("试玩记录与历史版本不匹配。")
    elif saved["release"]["checks"].get("game") in ("passed", "failed"):
        raise ValueError("历史版本缺少对应的试玩记录。")
    saved["versions"] = archive(root, state, pref["sources"])
    saved["revision"] = state["revision"] + 1
    saved["change"] = {"note": f"恢复 V{selected}", "restored_from": selected,
                       "affected": affected_tasks(state, saved, differences(state, saved)) if state.get("plan") else []}
    saved["release"]["created"] = time.time()
    write_json(root / "project.json", saved)
    pref.update(sources=sources, art_errors={})
    if state.get("release"):
        pref["previous_release"] = state["release"]
    for key in ("edit", "error", "retry_art", "revision_draft"):
        pref.pop(key, None)


def differences(left, right):
    """按任务 ID 对比字段。素材单独比较，避免将图像数据发送到页面。"""
    changes = []
    first, second = ({t["id"]: t for t in s["plan"]["tasks"]} for s in (left, right))
    for key in sorted(first.keys() | second.keys()):
        a, b = first.get(key, {}), second.get(key, {})
        old, new = a.get("spec", {}), b.get("spec", {})
        for field in sorted(old.keys() | new.keys()):
            if field not in old or field not in new or json_text(old[field]) != json_text(new[field]):
                changes.append({"task": key, "name": (old or new)["name"], "module": (a or b)["module"],
                                "field": field, "before": old.get(field), "after": new.get(field),
                                "added": field not in old, "removed": field not in new})
    for alias in sorted(left["assets"].keys() | right["assets"].keys()):
        a, b = left["assets"].get(alias), right["assets"].get(alias)
        if a != b:
            changes.append({"task": alias, "name": alias, "module": "asset", "field": "asset",
                            "before": a, "after": b})
    return changes


def affected_tasks(left, right, changes):
    affected = {c["task"] for c in changes if c["module"] != "asset"}
    aliases = {c["task"] for c in changes if c["module"] == "asset"}
    for state in (left, right):
        tasks = state["tasks"]
        pending = {k for k, t in tasks.items() if k in affected or aliases.intersection(t["assets"].values())}
        while pending:
            affected.update(pending)
            pending = {k for k, t in tasks.items() if k not in affected and pending.intersection(t["depends_on"])}
    return sorted(affected)


def compare(root, state, before, after):
    left, _ = load(root, state, before)
    right, _ = load(root, state, after)
    changes = differences(left, right)
    return {"before": before, "after": after, "changes": changes,
            "affected": affected_tasks(left, right, changes),
            "same_archive": left["release"]["sha256"] == right["release"]["sha256"],
            "checks": [left["release"]["checks"], right["release"]["checks"]]}
