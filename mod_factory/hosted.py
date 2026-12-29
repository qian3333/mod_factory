"""单机多账户工作台。HTTP 只提交操作，队列执行器复用本地工作流。"""
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from . import project, workbench_limits as budget, workbench_policy as policy
from .hosted_store import QuotaExceeded, Store, charge, connect
from .modules import MODULES
from .project_plan import needs_dll
from .provider import ChatProvider, ProviderError, endpoint_url
from .runner import RunError, read_json, sha256
from .workbench import Workbench
from .workbench_assets import SAMPLE_FILES


FORMATS = {".png", ".tmx", ".ogg"}


def model_settings():
    url, name, key, keyfile = (os.getenv("MOD_FACTORY_HOSTED_" + k, "").strip()
                               for k in ("BASE_URL", "MODEL", "API_KEY", "API_KEY_FILE"))
    if not any((url, name, key, keyfile)):
        return None
    if not url or not name or (key and keyfile):
        raise ValueError("请同时配置托管模型地址和模型名。密钥只能指定一个来源。")
    if keyfile:
        key = Path(keyfile).read_text(encoding="utf-8-sig").strip()
        if not key:
            raise ValueError("托管模型密钥文件为空。")
    return endpoint_url(url), name, key or None


def check_files(app, payload, *, draft=None, project_root=None):
    files = payload.get("files", [])
    if not isinstance(files, list) or len(files) > 48:
        raise ValueError("一次最多选择 48 份素材。")
    total = 0
    sizes = {}
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("alias"), str) or len(f) != 2:
            raise ValueError("请先上传到自己的素材库。")
        field = next(k for k in f if k != "alias")
        ref = f[field]
        if not isinstance(ref, str):
            raise ValueError("素材引用无效。")
        if field == "library":
            if ref not in sizes:
                entry, data = app.library.get(ref)
                if Path(entry["name"]).suffix.lower() not in FORMATS:
                    raise ValueError("此类型的素材不支持托管使用。")
                sizes[ref] = len(data)
            total += sizes[ref]
        elif field == "sample" and ref in SAMPLE_FILES:
            continue
        elif field == "stored" and draft:
            if ref not in read_json(draft / "draft.json")["files"]:
                raise ValueError("草稿中找不到这份素材。")
        elif field == "existing" and project_root:
            if ref not in read_json(project_root / "project.json")["assets"]:
                raise ValueError("项目中找不到这份素材。")
        else:
            raise ValueError("请使用自己的素材库、示例或当前项目的素材。")
        if total > 64_000_000:
            raise ValueError("本次引用的素材合计超过 64 MB。请分批补交。")
    return total


class PrivateWorkbench(Workbench):
    def __init__(self, service, owner):
        self.service, self.owner = service, owner
        self.namespace = owner + "/"
        self.pending_start = None
        folder = service.store.folder(owner)
        super().__init__(folder, folder / "unused")
        self.workspace = sha256(self.namespace.encode())[:16]

    def settings(self):
        return {"ready": bool(self.service.model)}

    def provider(self, args):
        if not self.service.model:
            raise RunError("管理员尚未配置托管模型。可以先体验离线示例。")
        return ChatProvider(*self.service.model, timeout=args.timeout)

    def open_directory(self, root):
        raise ValueError("托管版不支持打开服务器目录。")

    def resolve(self, key):
        root = super().resolve(key)
        if root.resolve() != root or root.parent != self.projects / "workbench":
            raise FileNotFoundError()
        return root

    def draft_root(self, key):
        root = super().draft_root(key)
        if root.resolve() != root:
            raise FileNotFoundError()
        return root

    def usage(self):
        return self.service.store.usage(self.owner)

    def storage_bytes(self):
        total = 0
        for base, dirs, files in os.walk(self.projects):
            root = Path(base)
            dirs[:] = [d for d in dirs if (root / d).resolve() == root / d]
            for f in files:
                try:
                    total += (root / f).lstat().st_size
                except FileNotFoundError:
                    continue
        return total

    def check_capacity(self, extra=0):
        limit = self.usage()["limits"]["storage_mib"] * 1024 * 1024
        if self.storage_bytes() + extra >= limit:
            raise QuotaExceeded("账户存储空间不足。请联系管理员。")

    def bootstrap(self):
        data = super().bootstrap()
        data.pop("directory")
        data.update(workspace=self.workspace, knowledge="skills-only", quota=self.usage(),
                    capabilities={"directory": False, "local_model": False, "hosted": True,
                                  "formats": sorted(FORMATS)})
        data["quota"]["used"]["storage_bytes"] = self.storage_bytes()
        for module in data["modules"]:
            module["available"] = not needs_dll(MODULES[module["id"]])
        return data

    def start_project(self, root):
        # 需求判断完成时，在同一数据库事务里提交结果并排入规划任务。
        self.pending_start = self.register(root)

    def schedule(self, *args):
        self.work(*args)

    def detail(self, root):
        data = super().detail(root)
        data["can_fast_retry"] = False
        job = self.service.store.job(self.owner, target=data["id"])
        if job and job["status"] in ("queued", "running") and not data["activity"]:
            queued = job["status"] == "queued"
            data.update(activity="正在排队" if queued else "正在处理任务", version=job["id"],
                        allowed_actions=["pause"] if queued else [])
        elif job and job["status"] in ("failed", "interrupted"):
            data["error"] = job["error"]
        if "limits" in data["allowed_actions"]:
            data["allowed_actions"].remove("limits")
        for event in data["diagnostics"]:
            event["origin"], event["model"] = "托管服务", "工作台模型"
        if data["release"]:
            data["release"] = {k: data["release"][k] for k in ("sha256", "archive_audit", "checks")}
        return data

    def upload(self, payload):
        if (set(payload) != {"alias", "data", "name"} or not isinstance(payload["name"], str)
                or Path(payload["name"]).suffix.lower() not in FORMATS
                or not isinstance(payload["data"], str)):
            raise ValueError("托管素材库仅接收 PNG、TMX 和 OGG 文件。")
        with self.mutex:
            self.check_capacity(len(payload["data"]) * 3 // 4)
            with connect(self.service.store.path, write=True) as db:
                charge(db, self.owner, "jobs")
            return self.library.add(payload)

    def enqueue(self, action, payload, target=None):
        store = self.service.store
        operation = payload.get("operation_id")
        if action == "@create":
            self.draft_root(payload.get("draft_id"))
            target = "draft/" + payload["draft_id"]
        elif action == "@demo":
            target = "demo"
        elif action == "pause":
            root = self.resolve(target)
            job = store.job(self.owner, target=target)
            policy.operation(action, payload)
            if job and job["status"] == "queued":
                store.cancel(self.owner, target, payload.get("expected_version"))
            else:
                self.command(root, action, payload)
            return None

        def validate():
            extra = 0
            if action == "@create":
                if payload.keys() - {"operation_id", "request", "draft_id", "revision", "files",
                                     "generate_missing", "review_plan"}:
                    raise ValueError("请只提交本轮对话和素材选项。")
                extra = check_files(self, payload, draft=self.draft_root(payload["draft_id"]))
            elif action == "@demo":
                if set(payload) != {"operation_id"}:
                    raise ValueError("示例不接收自定义参数。")
            else:
                root = self.resolve(target)
                policy.check(action, payload, self.detail(root))
                if action == "assets":
                    extra = check_files(self, payload, project_root=root)
            self.check_capacity(extra)

        with self.mutex:
            return store.submit(self.owner, operation, target, action, payload, validate)

    def execute(self, job):
        body, action = job["payload"], job["action"]
        if action == "@create":
            body.pop("operation_id")
            body.setdefault("generate_missing", False)
            body.setdefault("review_plan", True)
            return self.create(body)
        if action == "@demo":
            root, state = self.demo()
            return self.row(root, state)
        root = self.resolve(job["target"])
        if action == "@start":
            self.act(root, "resume", {})
        else:
            self.command(root, action, body)
        return {"id": job["target"]}


class Service:
    def __init__(self, root, *, model=None):
        self.store = Store(root)
        self.model = model
        self.apps = {}
        self.mutex = threading.Lock()
        self.stop = threading.Event()
        self.wake = threading.Event()

    def workspace(self, owner):
        with self.mutex:
            if owner not in self.apps:
                self.apps[owner] = PrivateWorkbench(self, owner)
            return self.apps[owner]

    def sanitize(self, value):
        if isinstance(value, dict):
            return {k: self.sanitize(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.sanitize(v) for v in value]
        if isinstance(value, str):
            for secret in (str(self.store.root), self.model and self.model[0], self.model and self.model[2]):
                if secret and len(secret) >= 6:
                    value = value.replace(secret, "[已隐藏]")
            if re.search(r"(?:\[Errno |\[WinError |Traceback \(most recent call)", value):
                return "工作区读写失败。请联系管理员。"
        return value

    def run_next(self):
        job = self.store.claim()
        if not job:
            return False
        token = budget.account_scope.set((str(self.store.path), job["owner"]))
        try:
            app = self.workspace(job["owner"])
            app.pending_start = None
            result = app.execute(job)
            self.store.finish(job, result=self.sanitize(result), start=app.pending_start)
        except (ValueError, RunError, ProviderError) as error:
            self.store.finish(job, error=self.sanitize(str(error))[:600])
        except FileNotFoundError:
            self.store.finish(job, error="找不到这个项目或文件。")
        except Exception:
            self.store.finish(job, error="任务中断。请核对进度和用量后重试。")
        finally:
            budget.account_scope.reset(token)
        return True

    def loop(self):
        while not self.stop.is_set():
            try:
                if self.run_next():
                    continue
            except sqlite3.Error:
                # 数据库不可用时停止领取，保留进行中的记录供重启核对。
                self.stop.wait(1)
            self.wake.wait(1)
            self.wake.clear()

    @contextmanager
    def running(self, workers=2):
        if not 1 <= workers <= 8:
            raise ValueError("请选择 1 至 8 个并行工作线程。")
        with project.project_lock(self.store.root, ".server.lock", busy_message="此托管目录正在使用。"):
            self.store.recover()
            threads = [threading.Thread(target=self.loop, name=f"hosted-worker-{n}") for n in range(workers)]
            for thread in threads:
                thread.start()
            try:
                yield self
            finally:
                self.stop.set()
                self.wake.set()
                for thread in threads:
                    thread.join()
