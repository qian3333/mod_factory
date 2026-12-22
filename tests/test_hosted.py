import base64
import json
import os
import tempfile
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from mod_factory import project
from mod_factory.hosted import Service, model_settings
from mod_factory.hosted_admin import copy_snapshot
from mod_factory.hosted_http import HostedServer, origin_url
from mod_factory.workbench import SAMPLES


def op(**fields):
    return {"operation_id": uuid.uuid4().hex, **fields}


def upload():
    image = (SAMPLES / "assets/four-legged-fish.png").read_bytes()
    return {"name": "fish.png", "alias": "icon", "data": base64.b64encode(image).decode()}


class HostedTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.env = self.enterContext(patch.dict(os.environ, {"MOD_FACTORY_KNOWLEDGE": "skills-only"}))
        self.service = Service(self.temp / "hosted-data", model=("http://localhost:1/v1", "hosted-test", "test-secret"))
        self.store = self.service.store
        self.a, self.a_code = self.store.account("alice")
        self.b, self.b_code = self.store.account("bob")
        self.app = self.service.workspace(self.a)
        self.server = self.enterContext(HostedServer(self.service))
        thread = threading.Thread(target=self.server.serve_forever, args=(.03,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.alice = self.login(self.a_code)
        self.bob = self.login(self.b_code)

    def request(self, user, path, data=None, *, status=200, headers=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        values = {"X-Workbench": "hosted", "Origin": self.server.origin, "Content-Type": "application/json"}
        if user:
            values["Cookie"], values["X-Workspace"] = user
        try:
            conn.request("GET" if data is None else "POST", path,
                         json.dumps(data).encode() if data is not None else None, values | (headers or {}))
            reply = conn.getresponse()
            raw = reply.read()
            self.assertEqual(reply.status, status, (path, raw[:400]))
            if path == "/api/login" and status == 200:
                cookie = reply.getheader("Set-Cookie")
                self.assertIn("HttpOnly", cookie)
                self.assertIn("SameSite=Strict", cookie)
                return cookie.split(";")[0]
            if "application/json" in reply.getheader("Content-Type"):
                for value in (str(self.temp), "hosted-test", "test-secret", self.a_code, self.b_code):
                    self.assertNotIn(value, raw.decode())
                return json.loads(raw)
            return raw
        finally:
            conn.close()

    def login(self, code):
        cookie = self.request(None, "/api/login", {"code": code})
        current = self.store.identity(cookie.split("=")[1])
        return cookie, self.service.workspace(current["id"]).workspace

    def done(self, user, key):
        self.assertTrue(self.service.run_next())
        result = self.request(user, "/api/jobs/" + key)
        self.assertEqual(result["status"], "succeeded", result)
        return result["result"]

    def demo(self):
        key = self.request(self.alice, "/api/demo", op(), status=202)["wait_for_job"]
        result = self.done(self.alice, key)
        return "/api/projects/" + result["id"]

    def test_login_origin_rotation_and_local_endpoints(self):
        self.assertIn(b'id="login"', self.request(None, "/"))
        self.request(None, "/api/bootstrap", status=401)
        self.request(None, "/api/login", {"code": "wrong"}, status=401)
        self.request(None, "/api/login", {"code": self.a_code}, headers={"Origin": "https://other.invalid"}, status=403)
        self.request(self.alice, "/api/bootstrap", headers={"Host": "other.invalid"}, status=403)
        self.request(self.bob, "/api/demo", op(), headers={"X-Workspace": self.alice[1]}, status=403)
        for name in ("settings", "probe", "directory"):
            self.request(self.alice, "/api/" + name, {}, status=403)
        data = self.request(self.alice, "/api/bootstrap")
        self.assertNotIn("directory", data)
        self.assertEqual(data["settings"], {"ready": True})
        self.assertTrue(data["capabilities"]["hosted"])
        self.assertNotIn(".dll", data["capabilities"]["formats"])
        self.assertEqual({m["id"] for m in data["modules"] if not m["available"]}, {"balance", "interface"})
        self.assertNotEqual(data["workspace"], self.bob[1])
        self.request(self.bob, "/api/logout", {})
        self.request(self.bob, "/api/projects", status=401)
        _, replacement = self.store.account("alice", rotate=True)
        self.request(self.alice, "/api/projects", status=401)
        self.assertIsNone(self.store.login(self.a_code))
        renewed = self.login(replacement)
        self.store.account("alice", disable=True)
        self.request(renewed, "/api/bootstrap", status=401)
        self.assertNotIn(self.a_code.encode(), self.store.path.read_bytes())
        for invalid in ("http://example.org", "https://example.org/path", "https://user@example.org"):
            with self.assertRaises(ValueError):
                origin_url(invalid, 80)

    def test_material_draft_job_and_download_ownership(self):
        body = upload()
        item = self.request(self.alice, "/api/library", body, status=201)
        self.request(self.alice, "/api/library", {**body, "name": "runtime.DLL"}, status=400)
        self.assertEqual(self.request(self.bob, "/api/library"), [])
        self.request(self.bob, "/api/library/" + item["id"], status=404)
        draft = uuid.uuid4().hex
        create = op(draft_id=draft, request="你好", files=[{"alias": "icon", "library": item["id"]}])
        self.request(self.bob, "/api/projects", create, status=404)
        self.request(self.bob, "/api/projects", {**create, "files": [body]}, status=400)
        key = self.request(self.alice, "/api/projects", create, status=202)["wait_for_job"]
        self.request(self.bob, "/api/jobs/" + key, status=404)
        self.assertEqual(self.done(self.alice, key)["status"], "collecting")
        self.request(self.bob, "/api/intake/" + draft, status=404)
        self.assertEqual(self.request(self.bob, "/api/drafts"), [])
        url = self.demo()
        detail = self.request(self.alice, url)
        self.assertNotIn("limits", detail["allowed_actions"])
        self.assertNotIn("zip", detail["release"])
        self.assertEqual(self.request(self.alice, url + "/download")[:2], b"PK")
        self.assertEqual(self.request(self.bob, "/api/projects"), [])
        for suffix in ("", "/download", "/previous", "/versions/1/download", "/compare/1/1", "/image/cave_tiles"):
            self.request(self.bob, url + suffix, status=404)
        self.request(self.bob, url + "/organize", op(expected_version=detail["version"], favorite=True), status=404)
        self.request(self.alice, url + "/directory", {}, status=403)
        self.request(self.alice, url + "/limits", {}, status=403)
        self.request(self.alice, url + "/assets", op(expected_version=detail["version"], replace=True,
                     files=[{**body, "alias": "cave_tiles", "name": "payload.dll"}]), status=400)

    def test_queue_replay_parallel_submission_and_recovery(self):
        url = self.demo()
        p = self.request(self.alice, url)
        payload = op(expected_version=p["version"], favorite=True)

        def send(_):
            return self.request(self.alice, url + "/organize", payload, status=202)["job"]

        with ThreadPoolExecutor(4) as pool:
            jobs = list(pool.map(send, range(4)))
        self.assertEqual(len(set(jobs)), 1)
        self.assertIn("排队", self.request(self.alice, url)["activity"])
        self.request(self.alice, url + "/organize", {**payload, "favorite": False}, status=409)
        restarted = Service(self.store.root)
        restarted.store.recover()
        self.assertTrue(restarted.run_next())
        self.assertFalse(restarted.run_next())
        new = self.request(self.alice, url)
        self.assertTrue(new["favorite"])
        self.assertEqual(send(None), jobs[0])
        another = self.request(self.alice, url + "/organize", op(expected_version=new["version"],
                               favorite=False), status=202)["job"]
        self.assertEqual(self.store.claim()["id"], another)
        restarted.store.recover()
        self.assertFalse(restarted.run_next())
        self.assertEqual(self.request(self.alice, "/api/jobs/" + another)["status"], "interrupted")
        self.assertTrue(self.request(self.alice, url)["favorite"])
        k = self.request(self.alice, url + "/organize", op(expected_version=new["version"],
                         favorite=False), status=202)["job"]
        self.request(self.alice, url + "/pause", op(expected_version=k), status=202)
        self.assertEqual(self.request(self.alice, "/api/jobs/" + k)["status"], "cancelled")
        self.assertFalse(self.service.run_next())

    def test_account_quota_reaches_model_subprocess(self):
        calls = []

        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append(json.loads(data["messages"][1]["content"]))
                content = {"decision": "ready", "target": {"turn": 1, "quote": "四条腿鱼"},
                           "change": {"turn": 1, "quote": "每条 100 金"}} if len(calls) == 1 else {}
                result = json.dumps({"choices": [{"message": {"content": json.dumps(content)}}],
                                     "usage": {"total_tokens": 10}}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(result)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Model) as mock:
            thread = threading.Thread(target=mock.serve_forever)
            thread.start()
            try:
                self.service.model = (f"http://127.0.0.1:{mock.server_port}/v1", "hosted-test", "test-secret")
                _, new = self.store.account("alice", rotate=True, quota={"calls": 2})
                actor = self.login(new)
                key = self.request(actor, "/api/projects", op(draft_id=uuid.uuid4().hex,
                                   request="四条腿鱼每条 100 金"), status=202)["wait_for_job"]
                result = self.done(actor, key)
                url = "/api/projects/" + result["id"]
                self.assertIn("排队", self.request(actor, url)["activity"])
                self.assertTrue(self.service.run_next())
                p = self.request(actor, url)
                self.assertEqual(p["service"]["kind"], "budget", p["planner"])
                self.assertEqual(len(calls), 2)
                self.assertEqual(set(calls[1]["unavailable_modules"]), {"balance", "interface"})
                self.assertNotIn("interface", calls[1]["modules"])
                self.assertEqual(len(calls[1]["modules"]), 32)
                used = self.request(actor, "/api/usage")["used"]
                self.assertEqual((used["calls"], used["tokens"]), (2, 20))
                self.assertEqual(self.store.usage(self.b)["used"]["calls"], 0)
                self.assertNotIn("test-secret", str(p))
                self.assertEqual(self.request(actor, "/api/projects", op(draft_id=uuid.uuid4().hex,
                                 request="再做一个鱼店物品"), status=202).keys(), {"wait_for_job"})
                self.assertTrue(self.service.run_next())
                self.assertEqual(len(calls), 2)
            finally:
                mock.shutdown()
                thread.join()

    def test_zero_upload_and_operation_quotas(self):
        _, key = self.store.account("alice", rotate=True, quota={"storage_mib": 0})
        self.request(self.login(key), "/api/library", upload(), status=429)
        _, key = self.store.account("bob", rotate=True, quota={"jobs": 0})
        actor = self.login(key)
        self.request(actor, "/api/demo", op(), status=429)
        self.request(actor, "/api/library", upload(), status=429)
        self.assertEqual(self.request(actor, "/api/library"), [])
        self.store.account("bob", adjust=True, quota={"jobs": 1})
        self.request(actor, "/api/library", upload(), status=201)
        self.request(actor, "/api/demo", op(), status=429)
        listed = self.store.accounts()
        self.assertEqual([r["name"] for r in listed], ["alice", "bob"])
        self.assertEqual(listed[1]["limits"]["jobs"], 1)
        self.assertNotIn("access_hash", str(listed))

    def test_only_one_consumer_service_and_same_draft_ids_are_private(self):
        duplicate = Service(self.store.root)
        with self.service.running(1):
            with self.assertRaises(project.ProjectBusy), duplicate.running(1):
                self.fail("重复启动托管服务")
        draft = uuid.uuid4().hex
        for user, message in ((self.alice, "你好"), (self.bob, "早上好")):
            key = self.request(user, "/api/projects", op(draft_id=draft, request=message), status=202)["wait_for_job"]
            self.assertEqual(self.done(user, key)["turns"][0]["text"], message)
        self.assertEqual(self.request(self.alice, "/api/intake/" + draft)["turns"][0]["text"], "你好")
        self.assertEqual(self.request(self.bob, "/api/intake/" + draft)["turns"][0]["text"], "早上好")

    def test_backup_restore_uses_new_credentials_and_checks_integrity(self):
        url = self.demo()
        data = self.request(self.alice, url + "/download")
        backup, restored = self.temp / "backup", self.temp / "restored"
        copy_snapshot(self.store.root, backup)
        copy_snapshot(backup, restored, restore=True)
        other = Service(restored)
        self.assertIsNone(other.store.login(self.a_code))
        self.assertIsNone(other.store.identity(self.alice[0].split("=")[1]))
        self.assertEqual(other.store.account("alice", rotate=True)[0], self.a)
        app = other.workspace(self.a)
        self.assertEqual(app.download(app.resolve(url.split("/")[-1]))[0], data)
        with self.assertRaises(ValueError):
            copy_snapshot(backup, restored, restore=True)
        next(backup.rglob("*.zip")).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "缺失"):
            copy_snapshot(backup, self.temp / "another", restore=True)

    def test_service_does_not_reuse_local_settings(self):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("MOD_FACTORY_HOSTED_")}
        with patch.dict(os.environ, clean, clear=True):
            os.environ.update(MOD_FACTORY_API_KEY="private", MOD_FACTORY_BASE_URL="http://localhost:1/v1")
            self.assertIsNone(model_settings())
            secret = self.temp / "provider-secret"
            secret.write_text("abc-123", encoding="utf-8")
            os.environ.update(MOD_FACTORY_HOSTED_MODEL="test", MOD_FACTORY_HOSTED_BASE_URL="https://test.invalid/v1",
                              MOD_FACTORY_HOSTED_API_KEY_FILE=str(secret))
            self.assertEqual(model_settings(), ("https://test.invalid/v1/chat/completions", "test", "abc-123"))
            os.environ["MOD_FACTORY_HOSTED_API_KEY"] = "other"
            with self.assertRaises(ValueError):
                model_settings()
