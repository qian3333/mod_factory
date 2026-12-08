"""本地工作台使用 CLI 项目格式和调度器。"""
import base64
import os
import re
import tempfile
import subprocess
import sys
import threading
import uuid
import webbrowser
from contextlib import contextmanager, ExitStack
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from . import intake, project
from .icons import SIGNATURE
from .modules import MODULES, item
from .modules.defined import Asset
from .project_plan import contract
from .paths import knowledge_mode
from .provider import ProviderError, endpoint_url, probe_model, saved_keys, strict_json
from .runner import ROOT, RunError, json_text, read_json, sha256, write_json
from .setting_sources import format_report
from .workbench_art import can_draw, draw_asset


WEB = Path(__file__).with_name("web")
SAMPLES = ROOT / "examples" / "playtests"
EXAMPLES = {
    "fish": ("07-fish-shop", "一条四条腿的鱼", "钓鱼 · 商店", "four-legged-fish.png", {"icon": "four-legged-fish.png"}),
    "npc": ("03-npc", "遇见制图师阿澜", "村民 · 对话", "alan-portrait.png", {"sprite": "alan-walk.png", "portrait": "alan-portrait.png"}),
    "map": ("05-map", "探索潮痕石室", "地图 · 传送", "room-preview.png", {"map": "tide-room.tmx", "tiles": "tiles.png"}),
}
SAMPLE_FILES = {name for _, _, _, _, files in EXAMPLES.values() for name in files.values()}
MAX_BODY = 64_000_000
FORMATS = {".png", ".tmx", ".ogg", ".dll"}
LEGACY_TITLES = {"item": "物品", "skin": "物品换肤", "recipe": "制作配方"}


def module_title(key):
    return LEGACY_TITLES.get(key) or MODULES[key].title


def asset_slots(state):
    slots = {}
    names = {t["id"]: t["spec"]["name"] for t in (state.get("plan") or {}).get("tasks", [])}
    for key, task in state["tasks"].items():
        module = task["module"]
        for slot, alias in task.get("assets", {}).items():
            spec = contract(MODULES[module])["assets"][slot]
            if alias not in slots:
                slots[alias] = {"alias": alias, "task": key, "module": module, "slot": slot, "spec": spec,
                                "can_draw": can_draw(spec), "used_by": [], "owners": []}
            slots[alias]["used_by"].append(key)
            slots[alias]["owners"].append(names.get(key, key))
            first = slots[alias]["spec"]
            if (first["width"], first["height"], Path(first["file"]).suffix) != (
                    spec["width"], spec["height"], Path(spec["file"]).suffix):
                slots[alias]["can_draw"] = False
    return slots


def blob_path(root, digest):
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("素材摘要无效。")
    return root / "assets" / digest


def missing_slots(root, state):
    slots = asset_slots(state)
    missing = [slot for alias, slot in slots.items() if alias not in state["assets"]]
    unused = state["assets"].keys() - slots.keys()
    for need in missing:
        spec = need["spec"]
        need["candidates"] = []
        for alias in sorted(unused):
            try:
                data = blob_path(root, state["assets"][alias]).read_bytes()
                Asset(spec["file"], spec["width"], spec["height"]).validate(data)
            except (OSError, ValueError):
                continue
            need["candidates"].append(alias)
    return missing


def preferences(root):
    path = root / "workbench.json"
    return read_json(path) if path.is_file() else {"generate_missing": False, "sources": {}}


def preference(payload, default):
    value = payload.get("generate_missing", default)
    if type(value) is not bool:
        raise ValueError("请选择是否允许模型补图。")
    return value


@contextmanager
def staged_files(files, root=None, state=None):
    if not isinstance(files, list) or len(files) > 48:
        raise ValueError("一次最多上传 48 个素材。")
    slots = asset_slots(state) if state else {}
    previous = preferences(root)["sources"] if state else {}
    with tempfile.TemporaryDirectory() as directory:
        paths, sources = [], {}
        for file in files:
            if not isinstance(file, dict) or not item.valid_key(file.get("alias")):
                raise ValueError("素材别名须以小写字母开头，只能包含小写字母、数字或下划线，最多 32 个字符。")
            alias = file["alias"]
            if alias in sources:
                raise ValueError(f"素材别名重复。请修改 {alias}。")
            spec = slots.get(alias, {}).get("spec")
            if "existing" in file and state:
                existing = file["existing"]
                if not item.valid_key(existing) or existing not in state["assets"] or not spec:
                    raise ValueError("请选择已有素材和目标素材槽。")
                data = blob_path(root, state["assets"][existing]).read_bytes()
                record = previous.get(existing, {})
                if record.get("sha256") != state["assets"][existing]:
                    record = {}
                name = record.get("name", Path(spec["file"]).name)
                source = record.get("kind", "uploaded")
            elif "sample" in file and file["sample"] in SAMPLE_FILES:
                name, source = file["sample"], "sample"
                data = (SAMPLES / "assets" / name).read_bytes()
            else:
                name, source = file.get("name"), "uploaded"
                encoded = file.get("data")
                if not isinstance(encoded, str) or len(encoded) > 32_000_000:
                    raise ValueError("单个素材最多 24 MB。")
                try:
                    data = base64.b64decode(encoded, validate=True)
                except ValueError:
                    raise ValueError("上传内容无效。请重新选择文件。") from None
            if not isinstance(name, str) or len(name) > 255 or Path(name).suffix.lower() not in FORMATS:
                raise ValueError("请选择 PNG、TMX、OGG 或 DLL 文件。")
            source_spec = spec or {"file": "asset" + Path(name).suffix.lower(), "width": 0, "height": 0}
            Asset(source_spec["file"], source_spec["width"], source_spec["height"]).validate(data)
            path = Path(directory) / alias
            path.write_bytes(data)
            paths.append(f"{alias}={path}")
            sources[alias] = {"kind": source, "name": Path(name).name, "sha256": sha256(data)}
        yield paths, sources


def draft_files(root, previous, files):
    if not isinstance(files, list) or len(files) > 48:
        raise ValueError("一次最多上传 48 个素材。")
    saved, new, aliases = {}, [], set()
    for file in files:
        alias = file.get("alias") if isinstance(file, dict) else None
        if not item.valid_key(alias) or alias in aliases:
            raise ValueError("请为每份素材填写唯一的英文小写别名。")
        aliases.add(alias)
        if "stored" not in file:
            new.append(file)
            continue
        reference = file["stored"]
        if set(file) != {"alias", "stored"} or not item.valid_key(reference) or reference not in previous:
            raise ValueError("草稿中找不到这份素材。请重新上传。")
        saved[alias] = previous[reference]
    if new:
        with staged_files(new) as (paths, sources):
            project.import_assets(root, {"assets": {}}, paths)
            saved.update(sources)
    return saved


class Busy(ValueError):
    pass


class Workbench:
    def __init__(self, projects, config, *, generate=draw_asset):
        self.projects = Path(projects).resolve()
        self.config = Path(config).resolve()
        self.generate = generate
        self.projects.mkdir(parents=True, exist_ok=True)
        self.paths = {}
        self.active = {}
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
        env = [name for name in ("BASE_URL", "MODEL", "API_KEY") if os.getenv("MOD_FACTORY_" + name)]
        return {"url": url, "model": model, "has_key": bool(config.get("apikey")), "overrides": env,
                "active_url": os.getenv("MOD_FACTORY_BASE_URL") or url, "active_model": os.getenv("MOD_FACTORY_MODEL") or model,
                "ready": bool((os.getenv("MOD_FACTORY_BASE_URL") or url).strip() and
                              (os.getenv("MOD_FACTORY_MODEL") or model).strip())}

    def save_settings(self, payload):
        from .__main__ import read_model_config
        url, model, key = (payload.get(f, "") for f in ("url", "model", "apikey"))
        if not all(isinstance(v, str) for v in (url, model, key)) or not model.strip() or len(model) > 300:
            raise ValueError("请填写模型地址和模型名称。")
        endpoint = endpoint_url(url)
        with self.mutex:
            old = read_model_config(self.config)
            keys = saved_keys(old)
            previous_key = keys.pop(endpoint, "")
            value = key.strip() or previous_key
            if payload.get("clear_key") is True:
                value = ""
            self.config.parent.mkdir(parents=True, exist_ok=True)
            write_json(self.config, {**old, "url": url.strip(), "model": model.strip(), "apikey": value, "api_keys": keys})
            return self.settings()

    def drafts(self):
        rows = []
        for path in (self.projects / ".intake").glob("*/draft.json"):
            key = path.parent.name
            if not re.fullmatch(r"[0-9a-f]{32}", key) or path.resolve() != self.projects / ".intake" / key / "draft.json":
                continue
            try:
                state = read_json(path)
                text = state["turns"][0]["text"] if state["turns"] else state.get("pending_text")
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
        key = sha256(root.relative_to(self.projects).as_posix().encode())[:24]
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
        return {"id": self.register(root), "title": request.splitlines()[0][:48], "mod_id": state["mod_id"],
                "status": state["status"], "updated": (root / "project.json").stat().st_mtime}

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
        return {"projects": self.listing(), "drafts": self.drafts(), "directory": str(self.projects), "knowledge": knowledge_mode(),
                "examples": examples, "modules": modules, "settings": self.settings()}

    def detail(self, root):
        with self.mutex:
            activity = self.active.get(root)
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
                          "picture": picture, "slot": slots.get(key, {}).get("slot"),
                          "module": slots.get(key, {}).get("module"), "owners": slots.get(key, {}).get("owners", [])})
        tasks = [{"id": key, "title": module_title(t["module"]), "status": t["status"],
                  "message": t.get("message", ""), "goals": t.get("goals", [])} for key, t in state["tasks"].items()]
        return {**self.row(root, state), "request": state.get("original_request", state["request"]),
                "answers": state.get("answers", []), "planner": {k: state["planner"].get(k) for k in ("status", "message")},
                "activity": activity, "tasks": tasks, "files": files, "missing": missing_slots(root, state),
                "generate_missing": pref["generate_missing"], "error": pref.get("error") or state.get("publish_error"),
                "art_errors": pref.get("art_errors", {}), "service": state.get("service_error"),
                "release": state.get("release"), "uncovered": (state.get("plan") or {}).get("uncovered", []),
                "settings_report": format_report(project.setting_status(root, state)) if state.get("plan") else ""}

    def draft_root(self, key):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("需求草稿编号无效。")
        return self.projects / ".intake" / key

    def draft_view(self, root, state):
        turns = state["turns"]
        status = "ready" if turns and turns[-1]["decision"] == "ready" else "collecting"
        return {"draft_id": root.name, "revision": len(turns), "turns": turns,
                "status": "started" if state.get("id") else status,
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
                write_json(prepared / "workbench.json", {"generate_missing": state["generate_missing"], "sources": state["files"]})
                prepared.rename(root)
        if not state.get("id"):
            key = self.register(root)
            if read_json(root / "project.json")["status"] == "pending":
                self.act(root, "resume", {})
            state["id"] = key
            state.pop("start_error", None)
            write_json(draft / "draft.json", state)

    def create(self, payload):
        if not set(payload) <= {"request", "draft_id", "revision", "files", "generate_missing"}:
            raise ValueError("请只提交本轮需求、草稿编号、版本和素材选项。")
        text = payload.get("request")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 6000:
            raise ValueError("请填写 1 至 6000 字的需求或回答。")
        text = text.strip()
        expected = payload.get("revision", 0)
        if type(expected) is not int or expected < 0:
            raise ValueError("需求草稿版本无效。")
        submission = {k: payload[k] for k in ("request", "files", "generate_missing") if k in payload}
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
            if "files" in payload:
                state["files"] = draft_files(root, state["files"], payload["files"])
            state["pending_text"] = text
            write_json(path, state)
            if not turns or turns[-1]["decision"] != "ready":
                try:
                    decision = intake.assess(turns, text, lambda: self.provider(self.options()))
                except (RunError, ProviderError, ValueError) as error:
                    return {**self.draft_view(root, state), "status": "unavailable",
                            "error": f"这次未能判断需求。{error}"}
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

    def act(self, root, action, payload):
        if action not in {"resume", "assets", "answer", "generate", "preference"}:
            raise FileNotFoundError("找不到操作。")
        with self.mutex:
            if root in self.active:
                raise Busy("工作台正在处理这个项目。")
            self.active[root] = "正在读取项目"
        lease = ExitStack()
        try:
            lease.enter_context(project.project_lock(root, ".workbench.lock"))
            pref = preferences(root)
            pref["generate_missing"] = preference(payload, pref["generate_missing"])
            retry = payload.get("retry", [])
            if not isinstance(retry, list) or not all(isinstance(k, str) for k in retry):
                raise ValueError("重试任务格式无效。")
            if action == "assets":
                if not payload.get("files"):
                    raise ValueError("请先选择素材。")
                with project.project_lock(root):
                    state = read_json(root / "project.json")
                    with staged_files(payload["files"], root, state) as (files, sources):
                        project.attach_assets(root, state, files)
                        pref["sources"].update(sources)
                        for alias in sources:
                            pref.get("art_errors", {}).pop(alias, None)
            elif action == "answer":
                if not isinstance(payload.get("text"), str):
                    raise ValueError("请填写回答。")
                if intake.control_text(payload["text"]):
                    raise ValueError(intake.BOUNDARY)
                project.update_project(root, self.options("answer", text=payload["text"]), self.provider)
            if action != "preference":
                pref.pop("error", None)
            write_json(root / "workbench.json", pref)
            if action == "preference":
                lease.close()
                with self.mutex:
                    self.active.pop(root, None)
                return
            threading.Thread(target=self.work, args=(root, retry, action == "generate", pref, lease), daemon=True).start()
        except Exception:
            lease.close()
            with self.mutex:
                self.active.pop(root, None)
            raise

    def work(self, root, retry, draw_once, pref, lease):
        try:
            options = self.options(retry=retry)
            with self.mutex:
                self.active[root] = "正在运行模组管线"
            state = project.update_project(root, options, self.provider)
            if not (pref["generate_missing"] or draw_once):
                return
            added = False
            for need in missing_slots(root, state):
                alias = need["alias"]
                if not need["can_draw"] or need["candidates"]:
                    continue
                with self.mutex:
                    self.active[root] = "模型正在补画 " + alias
                try:
                    data = self.generate(root, state, need, self.provider(options))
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
                        break
                finally:
                    write_json(root / "workbench.json", pref)
            if added:
                with self.mutex:
                    self.active[root] = "正在用补齐的素材构建"
                project.update_project(root, self.options(retry=[]), self.provider)
        except Exception as error:
            pref["error"] = str(error)
        finally:
            try:
                write_json(root / "workbench.json", pref)
            finally:
                lease.close()
                with self.mutex:
                    self.active.pop(root, None)

    def download(self, root):
        state = read_json(root / "project.json")
        release = state.get("release")
        if not release or state["status"] != "built":
            raise FileNotFoundError("这个项目尚未生成发布包。")
        path = (root / release["zip"]).resolve()
        if path.parent != (root / "releases").resolve() or path.suffix != ".zip":
            raise ValueError("发布包路径无效。")
        data = path.read_bytes()
        if sha256(data) != release["sha256"]:
            raise ValueError("发布包摘要不匹配。请重新构建。")
        return data, path.name


class Handler(BaseHTTPRequestHandler):
    server_version = "ModFactory"

    def reply(self, status, data, mime="application/json; charset=utf-8", *, filename=None):
        if not isinstance(data, bytes):
            data = json_text(data).encode()
        self.send_response(status)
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
            if path == "/api/settings":
                return self.reply(200, app.save_settings(payload))
            if path == "/api/probe":
                provider = app.provider(app.options())
                probe_model(provider)
                return self.reply(200, {"url": provider.url, "model": provider.model})
            if path == "/api/directory":
                app.open_directory(app.projects)
                return self.reply(200, {"ok": True})
            if path == "/api/demo":
                root, state = app.demo()
                return self.reply(201, app.row(root, state))
            if path == "/api/projects":
                result = app.create(payload)
                return self.reply(201 if result.get("id") else 200, result)
        elif path == "/api/bootstrap":
            return self.reply(200, app.bootstrap())
        elif path == "/api/projects":
            return self.reply(200, app.listing())
        elif path == "/api/drafts":
            return self.reply(200, app.drafts())
        elif draft_match := re.fullmatch(r"/api/intake/([0-9a-f]{32})", path):
            root = app.draft_root(draft_match[1])
            return self.reply(200, app.draft_view(root, read_json(root / "draft.json")))
        match = re.fullmatch(r"/api/projects/([0-9a-f]{24})(?:/([a-z]+)(?:/([a-z][a-z0-9_]{0,31}))?)?", path)
        if match:
            key, action, alias = match.groups()
            root = app.resolve(key)
            if not post and not action:
                return self.reply(200, app.detail(root))
            if not post and action == "download" and not alias:
                data, name = app.download(root)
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
                app.act(root, action, payload)
                return self.reply(202, {"id": key})
        if not post:
            static = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8"),
                      "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/farm.jpg": ("farm.jpg", "image/jpeg")}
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
