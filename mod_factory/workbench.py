"""本地工作台使用 CLI 项目格式和调度器。"""
import os
import re
import tempfile
import subprocess
import sys
import threading
import uuid
import webbrowser
from contextlib import ExitStack
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from . import intake, project, workbench_limits as budget, workbench_policy as policy
from . import project_revision as revision, project_versions as versions
from .icons import SIGNATURE
from .modules import MODULES, item
from .project_pause import PauseSignal, RequestPaused
from .project_plan import contract
from .paths import knowledge_mode
from .provider import ChatProvider, ProviderError, credentials, endpoint_url, probe_model, saved_keys, strict_json
from .runner import RunError, json_text, read_json, sha256, write_json
from .setting_facts import FIELDS, PRICE_LABELS
from .setting_sources import format_report
from .workbench_art import draw_asset
from .workbench_assets import (EXAMPLES, FORMATS, SAMPLES, AssetLibrary, asset_slots, blob_path,
                               draft_files, missing_slots, staged_files)
from .workbench_policy import Busy, preferences


WEB = Path(__file__).with_name("web")
MAX_BODY = 64_000_000
LEGACY_TITLES = {"item": "物品", "skin": "物品换肤", "recipe": "制作配方"}
PLAN_STAGES = {"intent": "正在拆解需求", "wiki-review": "正在复核资料", "project-prices": "正在核对价格",
               "gameplay-conditions": "正在提取玩法条件", "project-plan": "正在安排制作任务",
               "project-outline": "正在分配角色和物品，梳理任务关系",
               "project-task": "正在规划任务", "project-repair": "正在局部修复方案"}


def planning_progress(root, state, activity):
    attempts = state["planner"].get("attempts")
    if not activity or state["status"] != "planning" or not attempts:
        return activity
    folder = attempts[-1].get("directory", "")
    if not isinstance(folder, str) or not re.fullmatch(r"attempts/planner/[0-9]+", folder):
        return activity
    try:
        progress = read_json(root / folder / "progress.json")
        stage, attempt = progress["stage"], progress["attempt"]
        step = PLAN_STAGES[stage]
        if type(attempt) is not int or attempt < 1:
            return activity
        if stage in ("project-task", "project-repair"):
            index, total = progress.get("index"), progress.get("total")
            if type(index) is int and type(total) is int and 1 <= index <= total <= 100:
                step += f" {index}/{total}"
            if item.valid_key(progress.get("task")):
                step += f" · {progress['task']}"
        return step + (f" · 第 {attempt - 1} 次修正" if attempt > 1 else "")
    except (KeyError, ValueError, OSError, TypeError):
        return activity


def module_title(key):
    return LEGACY_TITLES.get(key) or MODULES[key].title


def play_checks(state):
    """仅提示本次修订及其下游任务需要复查的行为。"""
    if not state.get("release") or state["release"]["checks"].get("game") == "passed":
        return []
    change = state.get("change", {})
    affected = set(change.get("affected", []))
    checks = []
    for task in state["plan"]["tasks"]:
        if task["id"] not in affected:
            continue
        module, spec = task["module"], task["spec"]
        name = spec["name"]
        if module == "shop":
            checks.append(f"购买「{name}」，核对每件扣款 {spec['price']} 金。")
        elif module == "item":
            checks.append(f"核对「{name}」的基础出货价 {spec['sell_price']} 金。")
            if spec.get("shop_id"):
                checks.append(f"购买「{name}」，核对每件扣款 {spec['shop_price']} 金。")
        elif module == "fish":
            checks.append(f"按设定条件钓到「{name}」，核对基础出货价 {spec['price']} 金。")
        else:
            checks.append(f"检查「{name}」的{module_title(module)}效果。")
    return checks


def highlights(module, spec):
    """展示已验证的方案值。玩家原话单独保留，便于比较。"""
    labels = FIELDS.get(module, {}) | PRICE_LABELS
    if module in ("fish", "shop"):
        labels["price"] = PRICE_LABELS["shop_price" if module == "shop" else "sell_price"]
    values = []
    if module == "npc" and spec.get("greeting"):
        values.append(f"初次见面「{spec['greeting']}」")
        if spec.get("daily_line", spec["greeting"]) == spec["greeting"]:
            values.append("默认日常对白与初见台词相同")
        else:
            values.append(f"日常对白「{spec['daily_line']}」")
    for key, label in labels.items():
        value = spec.get(key)
        if value is None or isinstance(value, (list, dict)):
            continue
        choices = getattr(MODULES[module], "fields", {}).get(key, {}).get("choices")
        if key in ("shop", "shop_id"):
            value = item.SHOPS.get(value, value)
        elif key in ("start", "end") and isinstance(value, int):
            value = f"{value // 100:02d}:{value % 100:02d}"
        elif isinstance(choices, dict):
            value = choices.get(value, value)
        values.append(f"{label} {value}")
    return values


def diagnostics(state, pref):
    events = list(pref.get("requests", ()))
    for key, record in [("planner", state["planner"]), *state["tasks"].items()]:
        for attempt in record.get("attempts", ()):
            events.extend({**event, "task": key} for event in attempt.get("requests", ()))
    return sorted(events, key=lambda event: event["started"])


def can_fast_retry(state):
    if (state.get("plan") or (state.get("service_error") or {}).get("kind") != "temporary"
            or budget.account_scope.get()):
        return False
    attempts = state["planner"].get("attempts", [])
    requests = attempts[-1].get("requests", []) if attempts else []
    if not requests:
        return False
    last = requests[-1]
    return (last.get("incomplete") is True and not last.get("thinking_disabled")
            and last.get("origin") == "https://api.deepseek.com"
            and last.get("model") == "deepseek-flash")


def preference(payload, default):
    value = payload.get("generate_missing", default)
    if type(value) is not bool:
        raise ValueError("请选择是否允许模型补图。")
    return value


class Workbench:
    def __init__(self, projects, config, *, generate=draw_asset):
        self.projects = Path(projects).resolve()
        self.config = Path(config).resolve()
        self.generate = generate
        self.projects.mkdir(parents=True, exist_ok=True)
        self.library = AssetLibrary(self.projects)
        self.paths = {}
        self.active = {}
        self.running = {}
        self.mutex = threading.RLock()

    def options(self, operation="resume", **values):
        return SimpleNamespace(operation=operation, task_timeout=600, timeout=120,
                               base_url=os.getenv("MOD_FACTORY_BASE_URL"), model=os.getenv("MOD_FACTORY_MODEL"), **values)

    def provider(self, args):
        from .__main__ import configured_provider
        return configured_provider(args, interactive=False, config_path=self.config)

    def settings(self):
        from .__main__ import read_model_config
        config = read_model_config(self.config)
        url, model = config.get("url", ""), config.get("model", "")
        env = [name for name in ("BASE_URL", "MODEL") if os.getenv("MOD_FACTORY_" + name)]
        active = os.getenv("MOD_FACTORY_BASE_URL") or url
        try:
            source = credentials(active, config)[1] if active else "none"
        except ValueError:
            source = "none"
        if source == "environment":
            env.append("API_KEY")
        return {"url": url, "model": model, "has_key": bool(config.get("apikey")), "overrides": env,
                "key_source": source, "unbound_key": bool(os.getenv("MOD_FACTORY_API_KEY") and "BASE_URL" not in env),
                "active_url": os.getenv("MOD_FACTORY_BASE_URL") or url, "active_model": os.getenv("MOD_FACTORY_MODEL") or model,
                "ready": bool((os.getenv("MOD_FACTORY_BASE_URL") or url).strip() and
                              (os.getenv("MOD_FACTORY_MODEL") or model).strip())}

    def candidate(self, payload):
        from .__main__ import read_model_config
        url, model, key = (payload.get(f, "") for f in ("url", "model", "apikey"))
        if not all(isinstance(v, str) for v in (url, model, key)) or not model.strip() or len(model) > 300:
            raise ValueError("请填写模型地址和模型名称。")
        endpoint = endpoint_url(url)
        old = read_model_config(self.config)
        keys = saved_keys(old)
        previous_key = keys.pop(endpoint, "")
        value = key.strip() or previous_key
        if payload.get("clear_key") is True:
            value = ""
        return {**old, "url": url.strip(), "model": model.strip(), "apikey": value, "api_keys": keys}

    def probe(self, payload):
        if payload:
            config = self.candidate(payload)
            url = os.getenv("MOD_FACTORY_BASE_URL") or config["url"]
            provider = ChatProvider(url, os.getenv("MOD_FACTORY_MODEL") or config["model"],
                                    credentials(url, config)[0], 30)
        else:
            provider = self.provider(self.options())
        probe_model(provider)
        return {"url": provider.url, "model": provider.model}

    def save_settings(self, payload):
        with self.mutex:
            config = self.candidate(payload)
            self.config.parent.mkdir(parents=True, exist_ok=True)
            write_json(self.config, config)
            return self.settings()

    def drafts(self, *, include_inactive=False):
        rows = []
        for path in (self.projects / ".intake").glob("*/draft.json"):
            key = path.parent.name
            if not re.fullmatch(r"[0-9a-f]{32}", key) or path.resolve() != self.projects / ".intake" / key / "draft.json":
                continue
            try:
                state = read_json(path)
                text = state["turns"][0]["text"] if state["turns"] else state.get("pending_text")
                if (not include_inactive and not state.get("pending_text") and not state.get("files")
                        and not any(t["decision"] in ("clarify", "ready") for t in state["turns"])):
                    continue
                if not state.get("id") and text:
                    rows.append({"id": key, "title": text[:60], "updated": path.stat().st_mtime})
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(rows, key=lambda row: row["updated"], reverse=True)

    def open_directory(self, root):
        root = Path(root).resolve()
        if not root.is_dir() or not root.is_relative_to(self.projects):
            raise ValueError("请选择工作区中的项目目录。")
        if os.name == "nt":
            os.startfile(root)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(root)])

    def register(self, root):
        key = sha256((self.namespace + root.relative_to(self.projects).as_posix()).encode())[:24]
        with self.mutex:
            self.paths[key] = root
        return key

    def demo(self, root=None):
        root = root or self.projects / "workbench" / ("cavern-" + uuid.uuid4().hex[:12])
        request = (SAMPLES / "requests/cavern.txt").read_text(encoding="utf-8").strip()
        samples = {"cave_map": "tide-room.tmx", "cave_tiles": "tiles.png"}
        assets = [f"{key}={SAMPLES / 'assets' / name}" for key, name in samples.items()]
        project.create_project(root, request, "Example.Cavern", 0, assets)
        state = read_json(root / "project.json")
        pref = preferences(root)
        pref["generate_missing"] = False
        pref["sources"] = {key: {"kind": "sample", "name": name, "sha256": state["assets"][key]}
                           for key, name in samples.items()}
        write_json(root / "workbench.json", pref)

        def offline_provider(_):
            raise RunError("离线示例只能使用随附方案和素材。")

        state = project.update_project(root, self.options(plan=SAMPLES / "project-cavern.plan.json"), offline_provider)
        return root, state

    def listing(self):
        rows = []
        for base, dirs, files in os.walk(self.projects):
            root = Path(base)
            if "project.json" not in files:
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {
                    "assets", "attempts", "calls", "pack", "releases", "generated-art", "node_modules"
                } and not (root / d).is_symlink() and (root / d).resolve().is_relative_to(self.projects)]
                continue
            dirs.clear()
            try:
                state = read_json(root / "project.json")
                rows.append(self.row(root, state))
            except (ValueError, KeyError, OSError, TypeError):
                continue
        return sorted(rows, key=lambda r: r["updated"], reverse=True)

    def row(self, root, state):
        request = state.get("original_request", state["request"])
        pref = preferences(root)
        status = state["status"]
        if state.get("service_error"):
            status = "service_error"
        tasks = (state.get("plan") or {}).get("tasks", [])
        names = list(dict.fromkeys(t["spec"]["name"] for t in tasks if t.get("spec", {}).get("name")))
        title = "、".join(names[:2]) if names else request.splitlines()[0]
        if len(names) > 2:
            title += "等"
        return {"id": self.register(root), "title": title[:32] + ("…" if len(title) > 32 else ""), "mod_id": state["mod_id"],
                "favorite": pref.get("favorite", False), "archived": pref.get("archived", False),
                "status": state["status"], "display_status": status,
                "updated": (root / "project.json").stat().st_mtime}

    def resolve(self, key):
        if key not in self.paths:
            self.listing()
        root = self.paths.get(key)
        if root is None or not root.is_dir():
            raise FileNotFoundError("找不到项目。")
        return root

    def bootstrap(self):
        examples = [{"id": key, "title": title, "tags": tags, "image": image, "files": files,
                     "request": (SAMPLES / "requests" / (request + ".txt")).read_text(encoding="utf-8-sig").strip()}
                    for key, (request, title, tags, image, files) in EXAMPLES.items()]
        modules = []
        for key, module in MODULES.items():
            info = contract(module)
            monsters = getattr(module, "fields", {}).get("monster", {}).get("choices", {})
            modules.append({"id": key, "title": module_title(key), "scope": info["scope"], "assets": info["assets"],
                            "monsters": list(monsters.values()), "dependencies": info["dependencies"]})
        return {"api_version": 2, "workspace": sha256(str(self.projects).encode())[:16],
                "limits": budget.DEFAULTS, "maximum": budget.MAXIMUM,
                "capabilities": {"directory": True, "local_model": True, "formats": sorted(FORMATS)},
                "projects": self.listing(), "drafts": self.drafts(), "directory": str(self.projects), "knowledge": knowledge_mode(),
                "examples": examples, "modules": modules, "settings": self.settings()}

    def detail(self, root):
        with self.mutex:
            activity = self.active.get(root)
            running = self.running.get(root)
        state, pref = read_json(root / "project.json"), preferences(root)
        slots = asset_slots(state)
        files = []
        for key, digest in state["assets"].items():
            source = pref["sources"].get(key, {})
            if source.get("sha256") != digest:
                source = {}
            path = blob_path(root, digest)
            picture = False
            if path.is_file():
                with path.open("rb") as stream:
                    picture = stream.read(8) == SIGNATURE
            files.append({"alias": key, "kind": source.get("kind", "uploaded"), "name": source.get("name", key),
                          "picture": picture, "slot": slots.get(key, {}).get("slot"), "spec": slots.get(key, {}).get("spec"),
                          "module": slots.get(key, {}).get("module"), "owners": slots.get(key, {}).get("owners", [])})
        specs = {t["id"]: t["spec"] for t in (state.get("plan") or {}).get("tasks", [])}
        tasks = [{"id": key, "title": module_title(t["module"]), "status": t["status"],
                  "name": specs[key]["name"], "spec": specs[key], "highlights": highlights(t["module"], specs[key]),
                  "depends_on": t.get("depends_on", []), "assets": t.get("assets", {}),
                  "message": t.get("message", ""), "goals": t.get("goals", [])} for key, t in state["tasks"].items()]
        sources = project.setting_status(root, state)
        missing = missing_slots(root, state)
        usage = budget.usage(root)
        active = (running or {"can_pause": False}) if activity else None
        actions = policy.actions(state, pref, missing, active)
        activity = planning_progress(root, state, activity)
        return {**self.row(root, state), "request": state.get("original_request", state["request"]),
                "full_request": state["request"], "revision_draft": pref.get("revision_draft"),
                "usage": usage, "previous_release": bool(pref.get("previous_release")),
                "versions": versions.listing(state), "edit": pref.get("edit"),
                "revision_turns": state.get("revision_turns", []), "play_checks": play_checks(state),
                "version": running["version"] if running else policy.version(state, pref, usage),
                "allowed_actions": actions, "compile_only": bool(tasks),
                "settings_status": sources["status"], "gameplay_conditions": state.get("gameplay_conditions"),
                "diagnostics": diagnostics(state, pref),
                "relations": state.get("requirements", {}).get("links", []),
                "can_replan": "replan" in actions,
                "can_fast_retry": can_fast_retry(state),
                "answers": state.get("answers", []), "planner": {k: state["planner"].get(k) for k in ("status", "message")},
                "activity": "已停止新增模型请求。正在等待当前步骤结束。" if running and running["pause"].is_set() else activity,
                "binding_errors": state.get("binding_errors", {}),
                "tasks": tasks, "files": files, "missing": missing,
                "generate_missing": pref["generate_missing"], "error": pref.get("error") or state.get("publish_error"),
                "art_errors": pref.get("art_errors", {}), "service": state.get("service_error"),
                "release": state.get("release"), "uncovered": (state.get("plan") or {}).get("uncovered", []),
                "settings_report": format_report(sources) if state.get("plan") else ""}

    def draft_root(self, key):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("需求草稿编号无效。")
        return self.projects / ".intake" / key

    def draft_view(self, root, state):
        turns = state["turns"]
        status = "ready" if turns and turns[-1]["decision"] == "ready" else "collecting"
        return {"draft_id": root.name, "revision": len(turns), "turns": turns,
                "status": "started" if state.get("id") else status,
                "review_plan": state.get("review_plan", True),
                "pending_text": state.get("pending_text", ""),
                "generate_missing": state["generate_missing"], "files": state["files"],
                **({"error": state["start_error"]} if state.get("start_error") else {}),
                **({"id": state["id"]} if state.get("id") else {})}

    def _start_reviewed(self, draft, state):
        request, original, answers = intake.approved_request(state["turns"])
        parent = self.projects / "workbench"
        parent.mkdir(exist_ok=True)
        root = parent / state["project_name"]
        if not root.exists():
            files = []
            for alias, source in state["files"].items():
                path = blob_path(draft, source["sha256"])
                if sha256(path.read_bytes()) != source["sha256"]:
                    raise ValueError(f"草稿中的 {alias} 素材有变动。请重新上传。")
                files.append(f"{alias}={path}")
            # 在隐藏的草稿目录完成初始化，再一次性发布到项目列表。
            with tempfile.TemporaryDirectory(dir=draft) as directory:
                prepared = Path(directory) / "project"
                project.create_project(prepared, request, None, 2, files, original_request=original, answers=answers)
                if "review_plan" in state:
                    project_state = read_json(prepared / "project.json")
                    project_state["review_plan"] = True if state["review_plan"] else "complex"
                    write_json(prepared / "project.json", project_state)
                write_json(prepared / "usage.json", budget.usage(draft))
                write_json(prepared / "workbench.json", {"generate_missing": state["generate_missing"],
                           "sources": state["files"], "requests": state.get("requests", [])})
                prepared.rename(root)
        if not state.get("id"):
            key = self.register(root)
            if read_json(root / "project.json")["status"] == "pending":
                self.start_project(root)
            state["id"] = key
            state.pop("start_error", None)
            write_json(draft / "draft.json", state)

    namespace = ""

    def start_project(self, root):
        self.act(root, "resume", {})

    def create(self, payload):
        if not set(payload) <= {"request", "draft_id", "revision", "files", "generate_missing", "review_plan", "limits", "prices"}:
            raise ValueError("请只提交本轮需求、草稿编号、版本和素材选项。")
        text = payload.get("request")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 6000:
            raise ValueError("请填写 1 至 6000 字的需求或回答。")
        text = text.strip()
        expected = payload.get("revision", 0)
        if type(expected) is not int or expected < 0:
            raise ValueError("需求草稿版本无效。")
        if "review_plan" in payload and type(payload["review_plan"]) is not bool:
            raise ValueError("请选择是否预览方案。")
        if "limits" in payload:
            budget.limits(payload["limits"])
        submission = {k: v for k, v in payload.items() if k not in ("draft_id", "revision")}
        stamp = sha256(json_text(submission).encode())
        root = self.draft_root(payload.get("draft_id", uuid.uuid4().hex))
        root.mkdir(parents=True, exist_ok=True)
        path = root / "draft.json"
        with project.project_lock(root, busy_message="这一轮需求还在判断中，请稍后重试。"):
            state = read_json(path) if path.exists() else {
                "turns": [], "files": {}, "generate_missing": True,
                "project_name": datetime.now().strftime("%Y%m%d-") + root.name}
            turns = state["turns"]
            if expected != len(turns):
                if expected != len(turns) - 1 or state.get("last_submission") != stamp:
                    raise Busy("草稿已有新的对话。请刷新后继续。")
                if state.get("id") or turns[-1]["decision"] != "ready":
                    return self.draft_view(root, state)
            if state.get("id"):
                return self.draft_view(root, state)
            if turns and turns[-1]["decision"] == "ready" and text != turns[-1]["text"]:
                raise Busy("这份需求已经确认。请重发最后一条消息恢复建项，或新建对话。")
            state["generate_missing"] = preference(payload, state["generate_missing"])
            if "review_plan" in payload:
                state["review_plan"] = payload["review_plan"]
            if "limits" in payload:
                budget.set_limits(root, payload["limits"], payload.get("prices"))
            if "files" in payload:
                state["files"] = draft_files(root, state["files"], payload["files"], self.library.get)
            state["pending_text"] = text
            write_json(path, state)
            if not turns or turns[-1]["decision"] != "ready":
                providers = []

                def intake_provider():
                    providers.append(self.provider(self.options()))
                    providers[-1].usage_root = root
                    return providers[-1]

                try:
                    decision = intake.assess(turns, text, intake_provider)
                except (RunError, ProviderError, ValueError) as error:
                    return {**self.draft_view(root, state), "status": "unavailable",
                            "error": f"这次未能判断需求。{error}"}
                finally:
                    for provider in providers:
                        for index, event in enumerate(provider.events, 1):
                            state.setdefault("requests", []).append({**event, "stage": "intake", "attempt": index})
                    if providers:
                        write_json(path, state)
                turns.append({"text": text, **decision})
                state.pop("pending_text", None)
                state["last_submission"] = stamp
                write_json(path, state)
            if turns[-1]["decision"] == "ready":
                try:
                    self._start_reviewed(root, state)
                except (OSError, ValueError, RunError) as error:
                    state["start_error"] = f"需求已确认，但启动未完成。请重试。{error}"
                    write_json(path, state)
            return self.draft_view(root, state)

    def command(self, root, action, body):
        key, stamp = policy.operation(action, body)
        if action == "pause":
            with self.mutex:
                running = self.running.get(root)
                if not running or body.get("expected_version") != running["version"]:
                    raise Busy("这次运行已结束。请查看当前进度。")
                running["pause"].set()
                running["can_pause"] = False
            return
        if policy.replay(preferences(root), key, stamp):
            return
        self.act(root, action, body, receipt=(key, stamp))

    def act(self, root, action, payload, *, receipt=None):
        if not receipt and action not in {"resume", "assets", "answer", "generate", "preference"}:
            raise FileNotFoundError("找不到操作。")
        with self.mutex:
            if root in self.active:
                raise Busy("工作台正在处理这个项目。")
            self.active[root] = "正在读取项目"
        lease = ExitStack()
        launched = False
        try:
            lease.enter_context(project.project_lock(root, ".workbench.lock"))
            with project.project_lock(root):
                pref = preferences(root)
                state = read_json(root / "project.json")
                missing = missing_slots(root, state)
                if receipt:
                    key, stamp = receipt
                    if policy.replay(pref, key, stamp):
                        return
                    usage = budget.usage(root)
                    policy.check(action, payload, {
                        "version": policy.version(state, pref, usage), "usage": usage,
                        "can_fast_retry": can_fast_retry(state),
                        "allowed_actions": policy.actions(state, pref, missing, None), "missing": missing,
                        "files": [{"alias": alias} for alias in state["assets"]],
                        "tasks": [{"id": k, "status": t["status"]} for k, t in state["tasks"].items()]})
                    receipts = pref.setdefault("receipts", {})
                    receipts[key] = stamp
                    # 版本号包含操作计数。即使清理旧回执，过期请求也不能重新执行。
                    pref["sequence"] = pref.get("sequence", 0) + 1
                    if len(receipts) > 128:
                        pref["receipts"] = {key: stamp}
                pref["generate_missing"] = preference(payload, pref["generate_missing"])
                retry = payload.get("retry", [])
                if not isinstance(retry, list) or not all(isinstance(k, str) for k in retry):
                    raise ValueError("重试任务格式无效。")
                if action == "assets":
                    if not payload.get("files"):
                        raise ValueError("请先选择素材。")
                    with staged_files(payload["files"], root, state, library=self.library.get) as (files, sources):
                        previous = state.get("release")
                        project.attach_assets(root, state, files, sources=pref["sources"])
                        if previous and not state.get("release"):
                            pref["previous_release"] = previous
                        pref["sources"].update(sources)
                        for alias in sources:
                            pref.get("art_errors", {}).pop(alias, None)
                elif action == "answer":
                    if not isinstance(payload.get("text"), str):
                        raise ValueError("请填写回答。")
                    if intake.control_text(payload["text"]):
                        raise ValueError(intake.BOUNDARY)
                    project.answer_question(root, state, payload["text"])
                elif action == "confirm":
                    if state["status"] != "awaiting_confirmation" or state["plan"]["uncovered"]:
                        raise Busy("当前方案不能确认。")
                    project.check_bound_assets(root, state)
                    if state.get("binding_errors"):
                        write_json(root / "project.json", state)
                        raise Busy("素材与方案不符。请先替换标出的文件。")
                    state["confirmed_plan"] = project.approval_digest(state)
                    pref.pop("revision_draft", None)
                    state["status"] = "pending"
                    write_json(root / "project.json", state)
                elif action == "replan":
                    retry = ["@plan"]
                elif action == "service":
                    retry = ["@service"]
                elif action == "retry":
                    retry = [payload["task"]]
                elif action == "resume" and not state["plan"] and state["planner"]["status"] in ("failed", "interrupted", "running"):
                    retry = ["@plan"]
                elif action == "organize":
                    pref.update({k: payload[k] for k in ("archived", "favorite") if k in payload})
                elif action == "limits":
                    budget.set_limits(root, payload["limits"], payload.get("prices"))
                elif action == "discard":
                    pref.pop("edit", None)
                    pref.pop("error", None)
                elif action == "restore":
                    versions.restore(root, state, pref, payload["number"])
                if action in ("preference", "organize", "limits", "discard", "restore") or (
                        action == "assets" and state["status"] == "awaiting_confirmation"):
                    write_json(root / "workbench.json", pref)
                    return
                pref.pop("error", None)
                write_json(root / "workbench.json", pref)
            pause = PauseSignal(root)
            lease.callback(pause.set)
            with self.mutex:
                self.running[root] = {"version": uuid.uuid4().hex, "pause": pause, "can_pause": True}
            options = self.options(retry=retry, pause_requested=pause.is_set, pause_signal=pause, review_plan=action == "replan",
                                   fast_retry=action == "service" and payload.get("fast_retry") is True,
                                   edit_action=action if action in ("revise", "apply") else None,
                                   edit_base=revision.base(state) if action in ("revise", "apply") else None,
                                   edit_text=payload.get("text"),
                                   revised_request=payload.get("request", "").strip() if action == "replan" else None)
            selected = payload.get("aliases", True) if action == "generate" else False
            self.schedule(root, options, selected, pref, lease)
            launched = True
        finally:
            if not launched:
                self.finish(root, lease)

    def schedule(self, *args):
        threading.Thread(target=self.work, args=args, daemon=True).start()

    def finish(self, root, lease):
        with self.mutex:
            try:
                lease.close()
            finally:
                self.active.pop(root, None)
                self.running.pop(root, None)

    def work(self, root, options, draw_once, pref, lease):
        provider = None

        def configured(options):
            nonlocal provider
            if provider is None:
                provider = self.provider(options)
                provider.usage_root = root
                provider.pause_check = options.pause_signal.check
            return provider

        try:
            if options.edit_action:
                preview = options.edit_action == "revise"
                with self.mutex:
                    self.active[root] = "正在核对修订要求" if preview else "正在生成并检查新版"
                with project.project_lock(root):
                    state = read_json(root / "project.json")
                    revision.check_base(state, {"base": options.edit_base})
                    if options.pause_requested():
                        return
                    if preview:
                        revision.propose(state, pref, options.edit_text.strip(), lambda: configured(options))
                    else:
                        revision.apply(root, state, pref, options, configured)
                return
            with self.mutex:
                self.active[root] = "正在检查并制作模组"
            if options.revised_request:
                previous = read_json(root / "project.json")
                if previous["request"] != options.revised_request:
                    pref["revision_draft"] = options.revised_request
                    decision = intake.assess([], options.revised_request, lambda: configured(options))
                    if decision["decision"] != "ready":
                        retained = "原方案已保留。" if previous.get("plan") else "原需求和已上传的素材已保留。"
                        pref["error"] = decision["reply"] + " 请在「修改需求并重新规划」中补全需求。" + retained
                        return
                if options.pause_requested():
                    return
                pref.pop("revision_draft", None)
            state = project.update_project(root, options, configured)
            if state.get("service_error") or state["status"] != "incomplete":
                return
            if "@service" in options.retry:
                draw_once = pref.pop("retry_art", False) or draw_once
            if not (pref["generate_missing"] or draw_once):
                return
            added = False
            for need in missing_slots(root, state):
                alias = need["alias"]
                if options.pause_requested():
                    break
                if isinstance(draw_once, list) and alias not in draw_once:
                    continue
                if not need["can_draw"] or need["candidates"]:
                    continue
                with self.mutex:
                    self.active[root] = "模型正在补画 " + alias
                try:
                    with budget.drawing(root, options.pause_signal.check):
                        data = self.generate(root, state, need, configured(options))
                    with tempfile.TemporaryDirectory() as directory, project.project_lock(root):
                        state = read_json(root / "project.json")
                        still_missing = next((n for n in missing_slots(root, state) if n["alias"] == alias), None)
                        if not still_missing or still_missing["candidates"]:
                            continue
                        path = Path(directory) / (alias + ".png")
                        path.write_bytes(data)
                        project.attach_assets(root, state, [f"{alias}={path}"])
                        pref["sources"][alias] = {"kind": "generated", "name": path.name, "sha256": sha256(data)}
                        pref.get("art_errors", {}).pop(alias, None)
                        added = True
                except (RunError, ProviderError, ValueError, OSError) as error:
                    pref.setdefault("art_errors", {})[alias] = str(error)
                    if isinstance(error, ProviderError):
                        if error.kind in ("configuration", "temporary", "budget"):
                            pref["retry_art"] = draw_once
                            with project.project_lock(root):
                                state = read_json(root / "project.json")
                                state["service_error"] = error.failure()
                                write_json(root / "project.json", state)
                        break
                finally:
                    write_json(root / "workbench.json", pref)
            if added or options.pause_requested():
                with self.mutex:
                    self.active[root] = "正在用补齐的素材构建"
                project.update_project(root, self.options(retry=[], pause_requested=options.pause_requested,
                                                          pause_signal=options.pause_signal), configured)
        except RequestPaused as error:
            # 重新判断或修订时，原方案与成品仍可用。补图可按原项目继续。
            if options.revised_request or options.edit_action:
                pref["error"] = str(error)
            else:
                with project.project_lock(root):
                    state = read_json(root / "project.json")
                    state["status"] = "paused"
                    write_json(root / "project.json", state)
        except Exception as error:
            pref["error"] = str(error)
        finally:
            try:
                if provider:
                    pref.setdefault("requests", []).extend(provider.events)
                write_json(root / "workbench.json", pref)
            finally:
                self.finish(root, lease)

    def download(self, root, *, previous=False, number=None):
        state = read_json(root / "project.json")
        if previous:
            release = preferences(root).get("previous_release")
            if not release:
                raise FileNotFoundError("找不到上次的成品。")
            return versions.read_archive(root, release)
        if number is not None:
            state, _ = versions.load(root, state, number)
        return versions.download(root, state)


class Handler(BaseHTTPRequestHandler):
    server_version = "ModFactory"

    def reply(self, status, data, mime="application/json; charset=utf-8", *, filename=None):
        if not isinstance(data, bytes):
            data = json_text(data).encode()
        self.send_response(status)
        for name, value in getattr(self, "extra_headers", {}).items():
            self.send_header(name, value)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob: data:; "
                         "script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'; object-src 'none'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self, post):
        app = self.server.app
        host = self.headers.get("Host", "")
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            hosts.update(("127.0.0.1", "localhost"))
        if host not in hosts:
            return self.reply(403, {"error": "请通过本机工作台地址访问。"})
        path = urlsplit(self.path).path
        payload = None
        if post:
            if (self.headers.get("Origin", "http://" + host) != "http://" + host or
                    self.headers.get("X-Workbench") != "local" or self.headers.get_content_type() != "application/json"):
                return self.reply(403, {"error": "请从工作台页面提交。"})
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= MAX_BODY:
                return self.reply(413, {"error": "每次提交最多 64 MB，可分批补交素材。"})
            payload = strict_json(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("请提交 JSON 对象。")
        return self.route(app, path, post, payload)

    def route(self, app, path, post, payload):
        if post:
            if path == "/api/settings":
                return self.reply(200, app.save_settings(payload))
            if path == "/api/probe":
                return self.reply(200, app.probe(payload))
            if path == "/api/library":
                return self.reply(201, app.library.add(payload))
            if path == "/api/directory":
                app.open_directory(app.projects)
                return self.reply(200, {"ok": True})
            if path == "/api/demo":
                root, state = app.demo()
                return self.reply(201, app.row(root, state))
            if path == "/api/projects":
                payload.setdefault("review_plan", True)
                payload.setdefault("generate_missing", False)
                result = app.create(payload)
                return self.reply(201 if result.get("id") else 200, result)
        elif path == "/api/bootstrap":
            return self.reply(200, app.bootstrap())
        elif path == "/api/projects":
            return self.reply(200, app.listing())
        elif path == "/api/library":
            return self.reply(200, app.library.entries())
        elif image := re.fullmatch(r"/api/library/([a-f0-9]{64})", path):
            entry, data = app.library.get(image[1])
            if not data.startswith(SIGNATURE):
                raise FileNotFoundError()
            return self.reply(200, data, "image/png")
        elif path == "/api/drafts":
            return self.reply(200, app.drafts(include_inactive=True))
        elif path == "/api/drafts/active":
            return self.reply(200, app.drafts())
        elif draft_match := re.fullmatch(r"/api/intake/([0-9a-f]{32})", path):
            root = app.draft_root(draft_match[1])
            return self.reply(200, app.draft_view(root, read_json(root / "draft.json")))
        if not post and (match := re.fullmatch(r"/api/projects/([0-9a-f]{24})/versions/([1-9][0-9]{0,8})/download", path)):
            data, name = app.download(app.resolve(match[1]), number=int(match[2]))
            return self.reply(200, data, "application/zip", filename=name)
        if not post and (match := re.fullmatch(r"/api/projects/([0-9a-f]{24})/compare/([1-9][0-9]{0,8})/([1-9][0-9]{0,8})", path)):
            root = app.resolve(match[1])
            result = versions.compare(root, read_json(root / "project.json"), int(match[2]), int(match[3]))
            for change in result["changes"]:
                change["label"] = revision.field_label(change["module"], change["field"])
            return self.reply(200, result)
        match = re.fullmatch(r"/api/projects/([0-9a-f]{24})(?:/([a-z]+)(?:/([a-z][a-z0-9_]{0,31}))?)?", path)
        if match:
            key, action, alias = match.groups()
            root = app.resolve(key)
            if not post and not action:
                return self.reply(200, app.detail(root))
            if not post and action in ("download", "previous") and not alias:
                data, name = app.download(root, previous=action == "previous")
                return self.reply(200, data, "application/zip", filename=name)
            if not post and action == "image" and alias:
                digest = read_json(root / "project.json")["assets"].get(alias)
                if digest:
                    data = blob_path(root, digest).read_bytes()
                    if data.startswith(SIGNATURE) and sha256(data) == digest:
                        return self.reply(200, data, "image/png")
            if post and action and not alias:
                if action == "directory":
                    app.open_directory(root)
                    return self.reply(200, {"ok": True})
                app.command(root, action, payload)
                return self.reply(202, {"id": key})
        if not post:
            static = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8"),
                      "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                      "/ui.js": ("ui.js", "text/javascript; charset=utf-8"),
                      "/workspace.js": ("workspace.js", "text/javascript; charset=utf-8"),
                      "/project.js": ("project.js", "text/javascript; charset=utf-8"),
                      "/versions.js": ("versions.js", "text/javascript; charset=utf-8"),
                      "/farm.jpg": ("farm.jpg", "image/jpeg")}
            if path in static:
                name, mime = static[path]
                return self.reply(200, (WEB / name).read_bytes(), mime)
            for _, _, _, image, _ in EXAMPLES.values():
                if path == "/media/" + image:
                    return self.reply(200, (SAMPLES / "assets" / image).read_bytes(), "image/png")
        raise FileNotFoundError("找不到这个页面或文件。")

    def handle_request(self, post):
        try:
            self.dispatch(post)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except (Busy, project.ProjectBusy) as error:
            self.reply(409, {"error": str(error)})
        except FileNotFoundError:
            self.reply(404, {"error": "找不到这个项目或文件。"})
        except (ValueError, KeyError, TypeError, RunError, ProviderError) as error:
            self.reply(400, {"error": str(error)})
        except OSError:
            self.reply(500, {"error": "无法读写本地文件。请检查项目目录。"})

    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    def log_message(self, fmt, *args):
        pass


def serve(projects, config, port, open_browser):
    if not 0 <= port <= 65535:
        raise ValueError("端口须在 0 至 65535 之间。")
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.app = Workbench(projects, config)
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"星露工坊已启动  {url}", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
