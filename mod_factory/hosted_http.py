"""托管 HTTP 入口。服务仅绑定回环，由部署方的 HTTPS 代理转发。"""
import re
import sqlite3
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

from .hosted_store import QuotaExceeded, SESSION_SECONDS
from .provider import strict_json
from .runner import RunError
from .workbench import Busy, Handler, WEB, project


def origin_url(origin, port):
    if not origin:
        return f"http://127.0.0.1:{port}"
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None
            or parsed.path or parsed.query or parsed.fragment or origin != "https://" + parsed.netloc
            or not re.fullmatch(r"[a-zA-Z0-9.-]+(:[0-9]{1,5})?", parsed.netloc)):
        raise ValueError("托管来源须为无路径的 HTTPS 地址，例如 https://mods.example.org。")
    if parsed.port == 0:
        raise ValueError("托管来源端口无效。")
    return origin


class HostedServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, service, port=0, origin=None):
        self.service = service
        self.slots = threading.BoundedSemaphore(32)
        self.login_lock = threading.Lock()
        self.failures = []
        if not 0 <= port <= 65535:
            raise ValueError("端口须在 0 至 65535 之间。")
        if origin:
            origin_url(origin, port)
        super().__init__(("127.0.0.1", port), HostedHandler)
        self.origin = origin_url(origin, self.server_port)
        self.cookie = "__Host-mf_session" if origin else f"mf_session_{self.server_port}"

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        request.settimeout(30)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class HostedHandler(Handler):
    def reply(self, status, data, mime="application/json; charset=utf-8", *, filename=None):
        if isinstance(data, (dict, list)):
            data = self.server.service.sanitize(data)
        return super().reply(status, data, mime, filename=filename)

    def session(self):
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        cookie = jar.get(self.server.cookie)
        return cookie.value if cookie else None

    def set_session(self, value):
        lifetime = SESSION_SECONDS if value else 0
        cookie = f"{self.server.cookie}={value}; Path=/; Max-Age={lifetime}; HttpOnly; SameSite=Strict"
        if self.server.origin.startswith("https:"):
            cookie += "; Secure"
        self.extra_headers["Set-Cookie"] = cookie

    def body(self, limit):
        if (self.headers.get_all("Origin") != [self.server.origin] or
                self.headers.get_all("X-Workbench") != ["hosted"] or
                self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding") or
                len(self.headers.get_all("Content-Length", [])) != 1):
            self.reply(403, {"error": "请通过托管工作台提交。"})
            return None
        length = int(self.headers["Content-Length"])
        if not 1 <= length <= limit:
            self.reply(413, {"error": "本次提交过大。请分批上传素材。"})
            return None
        payload = strict_json(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("请提交 JSON 对象。")
        return payload

    def login(self):
        payload = self.body(1024)
        if payload is None:
            return
        with self.server.login_lock:
            now = time.monotonic()
            self.server.failures = [t for t in self.server.failures if t > now - 60]
            if len(self.server.failures) >= 60:
                return self.reply(429, {"error": "登录尝试过多。请稍后再试。"})
            token = self.server.service.store.login(payload.get("code"))
            if not token:
                self.server.failures.append(now)
                return self.reply(401, {"error": "访问码无效或已停用。"})
        self.set_session(token)
        return self.reply(200, {"ok": True})

    def dispatch(self, post):
        self.extra_headers = {"Cross-Origin-Resource-Policy": "same-origin", "X-Frame-Options": "DENY"}
        if self.headers.get_all("Host") != [urlsplit(self.server.origin).netloc]:
            return self.reply(403, {"error": "工作台来源无效。"})
        path = urlsplit(self.path).path
        if not post and path in ("/login.js", "/style.css", "/farm.jpg", "/media/four-legged-fish.png"):
            if path == "/login.js":
                return self.reply(200, (WEB / "login.js").read_bytes(), "text/javascript; charset=utf-8")
            return self.route(None, path, False, None)
        if post and path == "/api/login":
            return self.login()
        service = self.server.service
        session = self.session()
        identity = service.store.identity(session)
        if not identity:
            if not post and path == "/":
                return self.reply(200, (WEB / "login.html").read_bytes(), "text/html; charset=utf-8")
            return self.reply(401, {"error": "请先登录工作台。"})
        owner = identity["id"]
        app = service.workspace(owner)
        workspace = self.headers.get("X-Workspace")
        if (post or workspace is not None) and workspace != app.workspace:
            return self.reply(403, {"error": "账户已切换。请刷新页面。", "reload": True})
        if not post:
            if path == "/api/bootstrap":
                return self.reply(200, {**app.bootstrap(), "account": identity["name"]})
            if path == "/api/usage":
                data = app.usage()
                data["used"]["storage_bytes"] = app.storage_bytes()
                return self.reply(200, data)
            if match := re.fullmatch(r"/api/jobs/([a-f0-9]{32})", path):
                return self.reply(200, service.store.job(owner, key=match[1]))
            return self.route(app, path, False, None)

        body = self.body(32_004_096 if path == "/api/library" else 256_000)
        if body is None:
            return
        if path == "/api/logout":
            service.store.logout(session)
            self.set_session("")
            return self.reply(200, {"ok": True})
        if path == "/api/library":
            return self.reply(201, app.upload(body))
        if path in ("/api/projects", "/api/demo"):
            key = app.enqueue("@create" if path == "/api/projects" else "@demo", body)
            service.wake.set()
            return self.reply(202, {"wait_for_job": key})
        if match := re.fullmatch(r"/api/projects/([0-9a-f]{24})/([a-z]+)", path):
            if match[2] not in {"directory", "limits"}:
                project = app.resolve(match[1])
                key = app.enqueue(match[2], body, app.register(project))
                service.wake.set()
                return self.reply(202, {"id": match[1], "job": key})
        return self.reply(403, {"error": "托管工作台不支持此操作。"})

    def handle_request(self, post):
        try:
            self.dispatch(post)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            pass
        except QuotaExceeded as exc:
            self.reply(429, {"error": str(exc)})
        except FileNotFoundError:
            self.reply(404, {"error": "找不到这个项目或文件。"})
        except (ValueError, RunError) as exc:
            status = 409 if isinstance(exc, (Busy, project.ProjectBusy)) else 400
            self.reply(status, {"error": str(exc)[:600]})
        except (OSError, sqlite3.Error):
            self.reply(503, {"error": "工作区暂时不可用。请稍后核对进度。"})
        except Exception:
            self.reply(400, {"error": "操作未完成。请检查输入并刷新项目。"})
