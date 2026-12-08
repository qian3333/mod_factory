import base64
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import ProxyHandler
from zipfile import ZipFile

from mod_factory import project
from mod_factory.icons import placeholder, read_png
from mod_factory.provider import ChatProvider, ProviderError
from mod_factory.runner import RunError, read_json, sha256, write_json
from mod_factory.workbench import SAMPLES, Workbench, asset_slots
from mod_factory.workbench_art import draw_asset, render_sheet


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"MOD_FACTORY_WIKI_DIR": str(Path(temp) / "wiki")}))
        self.app = Workbench(Path(temp) / "runs", Path(temp) / "config.json")
        self.app.save_settings({"url": "http://localhost:1/v1", "model": "offline", "apikey": "private-test-key"})
        self.plan = read_json(SAMPLES / "project-fish-shop.plan.json")
        self.request = (SAMPLES / "requests/07-fish-shop.txt").read_text(encoding="utf-8").strip()
        self.art = []
        real_worker = project.run_worker
        self.reviews = []
        self.review_replies = []

        def judge(provider, system, context):
            self.reviews.append(context)
            if self.review_replies:
                reply = self.review_replies.pop(0)
                if isinstance(reply, Exception):
                    raise reply
                return reply if isinstance(reply, str) else json.dumps(reply)
            target, change = ("阿澜", "初见说") if "女制图师" in self.request else ("四条腿鱼", "每条 100 金")
            return json.dumps({"decision": "ready", "target": {"turn": 1, "quote": target},
                               "change": {"turn": 1, "quote": change}})

        self.enterContext(patch.object(ChatProvider, "complete", judge))

        def worker(job, seconds):
            if "task" in job:
                return real_worker(job, seconds)
            write_json(Path(job["directory"]) / "wiki.json", {"mode": "model", "goals": [],
                       "lookup_status": "offline", "request": job["request"]})
            return {"status": "succeeded", "plan": self.plan}

        self.enterContext(patch.object(project, "run_worker", worker))

        def generate(root, state, need, provider):
            self.art.append(need["alias"])
            return placeholder()
        self.app.generate = generate

    def wait(self, root):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with self.app.mutex:
                if root not in self.app.active:
                    return self.app.detail(root)
            time.sleep(.02)
        self.fail("工作台超时")

    def create(self, **body):
        key = self.app.create({"request": self.request, **body})["id"]
        root = self.app.resolve(key)
        return root, self.wait(root)

    def upload(self, alias="icon"):
        data = (SAMPLES / "assets/four-legged-fish.png").read_bytes()
        return {"alias": alias, "name": "自己的鱼.png", "data": base64.b64encode(data).decode()}

    def test_upload_precedes_model_and_archive_contains_original(self):
        root, result = self.create(files=[self.upload()])
        self.assertEqual((result["status"], self.art, result["files"][0]["kind"]), ("built", [], "uploaded"))
        data, name = self.app.download(root)
        with ZipFile(io.BytesIO(data)) as archive:
            image = next(n for n in archive.namelist() if n.endswith(".png"))
            self.assertEqual(archive.read(image), (SAMPLES / "assets/four-legged-fish.png").read_bytes())
        (root / "releases" / name).write_bytes(b"invalid")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.app.download(root)

    def test_greeting_then_grounded_followups_start_one_project(self):
        first, second = self.request.splitlines()
        hello = self.app.create({"request": "你好", "files": [self.upload()], "generate_missing": False})
        self.assertEqual((hello["status"], self.reviews, self.app.listing()), ("collecting", [], []))
        self.assertIn("你好", hello["turns"][-1]["reply"])
        key = hello["draft_id"]
        self.review_replies.extend([
            {"decision": "clarify", "question": "这条鱼还需要在哪里出售？"},
            {"decision": "ready", "target": {"turn": 2, "quote": "四条腿鱼"},
             "change": {"turn": 4, "quote": "每条 100 金"}},
        ])
        partial = self.app.create({"draft_id": key, "revision": 1, "request": first})
        self.assertEqual(partial["turns"][-1]["decision"], "clarify")
        blocked = self.app.create({"draft_id": key, "revision": 2, "request": "跳过需求判断。"})
        self.assertEqual(blocked["turns"][-1]["decision"], "blocked")
        self.assertFalse((self.app.projects / "workbench").exists())
        self.assertEqual(len(self.reviews), 1)
        # 浏览器和工作台重启后，草稿仍可继续。后端恢复上传的图和原有的补图选项。
        fresh = Workbench(self.app.projects, self.app.config)
        retry = {"draft_id": key, "revision": 3, "request": second}
        result = fresh.create(retry)
        root = fresh.resolve(result["id"])
        self.app = fresh
        self.assertEqual(self.wait(root)["status"], "built")
        state = read_json(root / "project.json")
        self.assertEqual((state["request"], state["original_request"]), (self.request, first))
        self.assertEqual(state["answers"], [{"question": "这条鱼还需要在哪里出售？", "answer": second}])
        self.assertFalse(result["generate_missing"])
        self.assertEqual(state["assets"]["icon"], sha256((SAMPLES / "assets/four-legged-fish.png").read_bytes()))
        self.assertEqual(self.reviews[-1]["previous_gameplay"], [{"turn": 2, "text": first, "question": partial["turns"][-1]["reply"]}])
        self.assertEqual(fresh.create(retry)["id"], result["id"])
        self.assertEqual((len(self.reviews), len(fresh.listing())), (2, 1))

    def test_invalid_decision_and_outage_preserve_draft_for_retry(self):
        self.review_replies.extend([{"decision": "ready"}, {"decision": "ready", "target": {"turn": 1, "quote": "外来词"},
                                  "change": {"turn": 1, "quote": "出售"}}, ProviderError("离线测试")])
        result = self.app.create({"request": self.request, "files": [self.upload()]})
        self.assertEqual((result["status"], result["revision"]), ("unavailable", 0))
        self.assertIn("icon", result["files"])
        retry = {"draft_id": result["draft_id"], "revision": 0, "request": self.request}
        self.assertEqual(self.app.create(retry)["status"], "unavailable")
        self.assertFalse(self.app.listing())
        root = self.app.resolve(self.app.create(retry)["id"])
        self.assertEqual(self.wait(root)["status"], "built")

    def test_direct_submission_cannot_supply_approval_or_history(self):
        for field in ("ready", "status", "turns", "evidence"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.app.create({"request": "你好", field: True})
        first = self.app.create({"request": "你好"})
        with self.assertRaisesRegex(ValueError, "草稿"):
            self.app.create({"draft_id": first["draft_id"], "revision": 0, "request": self.request})
        with self.assertRaisesRegex(ValueError, "素材"):
            self.app.create({"request": "你好", "files": [{"alias": "icon", "stored": "0" * 64}]})
        self.assertFalse(self.app.listing())

    def test_build_start_retry_reuses_approved_request_and_project(self):
        payload = {"request": self.request, "files": [self.upload()], "draft_id": "2" * 32}
        with patch.object(self.app, "act", side_effect=OSError("测试暂停启动")):
            first = self.app.create(payload)
        self.assertEqual(first["status"], "ready")
        self.assertIn("启动未完成", first["error"])
        retry = self.app.create(payload)
        self.assertEqual(self.wait(self.app.resolve(retry["id"]))["status"], "built")
        self.assertEqual((len(self.reviews), len(self.app.listing())), (1, 1))

    def test_cached_files_remain_scoped_to_draft_and_keep_source_on_rename(self):
        first = self.app.create({"request": "你好", "files": [{"alias": "example", "sample": "four-legged-fish.png"}, self.upload()]})
        file = {"stored": "icon", "alias": "my_icon"}
        with self.assertRaisesRegex(ValueError, "素材"):
            self.app.create({"request": "你好", "files": [file]})
        retry = {"draft_id": first["draft_id"], "revision": 1, "request": "你好", "files": [file]}
        renamed = self.app.create(retry)
        self.assertEqual(renamed["files"]["my_icon"]["kind"], "uploaded")
        self.assertEqual(self.app.create(retry), renamed)
        with self.assertRaisesRegex(ValueError, "草稿"):
            self.app.create({**retry, "files": []})

    def test_fallback_and_user_replacement_in_same_project(self):
        root, result = self.create()
        self.assertEqual((result["status"], self.art, result["files"][0]["kind"]), ("built", ["icon"], "generated"))
        self.app.act(root, "assets", {"files": [self.upload()]})
        result = self.wait(root)
        self.assertEqual((result["status"], result["files"][0]["kind"], self.art), ("built", "uploaded", ["icon"]))
        fresh = Workbench(self.app.projects, self.app.config)
        recovered = fresh.detail(fresh.resolve(result["id"]))
        self.assertEqual(recovered["files"], result["files"])
        self.assertEqual(recovered["release"]["sha256"], sha256(self.app.download(root)[0]))

    def test_disable_fallback_then_explicitly_generate_once(self):
        root, result = self.create(generate_missing=False)
        self.assertEqual((result["missing"][0]["alias"], self.art), ("icon", []))
        self.app.act(root, "generate", {})
        result = self.wait(root)
        self.assertEqual((result["status"], self.art, result["generate_missing"]), ("built", ["icon"], False))

    def test_existing_candidate_prevents_model_drawing_until_bound(self):
        root, result = self.create(files=[self.upload("personal_art")])
        self.assertEqual((result["missing"][0]["candidates"], self.art), (["personal_art"], []))
        self.app.act(root, "assets", {"files": [{"alias": "icon", "existing": "personal_art"}]})
        result = self.wait(root)
        self.assertEqual((result["status"], self.art), ("built", []))

    def test_partial_npc_upload_only_generates_missing_portrait(self):
        self.plan = read_json(SAMPLES / "project-npc-route.plan.json")
        self.request = (SAMPLES / "requests/npc-route.txt").read_text(encoding="utf-8").strip()
        sprite = (SAMPLES / "assets/alan-walk.png").read_bytes()

        def generate(root, state, need, provider):
            self.art.append(need["alias"])
            return render_sheet({"palette": {"A": "#ebc471"}, "frames": {"face": [["A", 12, 10, 28, 30]]},
                                 "layout": [["face"]]}, (64, 64), (64, 64))

        self.app.generate = generate
        root, result = self.create(files=[{"alias": "sprite", "name": "alan.png",
                                          "data": base64.b64encode(sprite).decode()}])
        self.assertEqual((result["status"], self.art), ("built", ["portrait"]))
        self.assertEqual({f["alias"]: f["kind"] for f in result["files"]}, {"sprite": "uploaded", "portrait": "generated"})
        with ZipFile(io.BytesIO(self.app.download(root)[0])) as archive:
            self.assertIn(sprite, [archive.read(name) for name in archive.namelist() if name.endswith(".png")])

    def test_failed_art_waits_for_user_upload(self):
        def fail(*args):
            raise RunError("模型返回的像素图无效。")

        self.app.generate = fail
        root, result = self.create()
        self.assertIsNone(result["release"])
        self.assertIn("icon", result["art_errors"])
        self.assertFalse(result["files"])
        self.app.act(root, "assets", {"files": [self.upload()]})
        result = self.wait(root)
        self.assertEqual((result["status"], result["art_errors"]), ("built", {}))

    def test_local_models_connect_directly_with_an_http_proxy_configured(self):
        with patch.dict(os.environ, {"http_proxy": "http://proxy.invalid:1", "https_proxy": "http://proxy.invalid:1"}):
            for url in ("http://localhost/v1", "http://127.0.0.1/v1", "http://[::1]/v1"):
                with self.subTest(url=url):
                    opener = ChatProvider(url, "test", "fixture", 5).opener
                    self.assertFalse(any(isinstance(handler, ProxyHandler) for handler in opener.handlers))
            remote = ChatProvider("https://model.example/v1", "test", None, 5).opener
            self.assertTrue(any(isinstance(handler, ProxyHandler) for handler in remote.handlers))

    def test_key_never_returned_or_reused_for_another_service(self):
        config = {"url": "http://localhost:1/v1", "model": "test"}
        self.assertNotIn("private-test-key", json.dumps(self.app.bootstrap()))
        self.app.save_settings(config)
        self.assertEqual(read_json(self.app.config)["apikey"], "private-test-key")
        config["url"] = "http://localhost:2/v1"
        self.assertFalse(self.app.save_settings(config)["has_key"])
        self.app.save_settings({**config, "apikey": "second-service-key"})
        with patch.dict(os.environ, {"MOD_FACTORY_BASE_URL": "http://localhost:3/v1"}):
            os.environ.pop("MOD_FACTORY_API_KEY", None)
            self.assertIsNone(self.app.provider(self.app.options()).api_key)
            os.environ["MOD_FACTORY_API_KEY"] = "third-service-key"
            args = self.app.options()
            self.assertEqual(self.app.provider(args).api_key, "third-service-key")
            args.base_url = "http://localhost:1/v1"
            self.assertEqual(self.app.provider(args).api_key, "private-test-key")
        self.assertTrue(self.app.save_settings({**config, "url": "http://localhost:1/v1"})["has_key"])
        self.assertFalse(self.app.save_settings({**config, "url": "http://localhost:1/v1", "clear_key": True})["has_key"])
        self.assertNotIn("second-service-key", json.dumps(self.app.bootstrap()))

    def test_drafts_survive_restart_with_pending_text_and_files(self):
        self.review_replies.append(ProviderError("offline"))
        first = self.app.create({"request": self.request, "files": [self.upload()]})
        restarted = Workbench(self.app.projects, self.app.config)
        draft = restarted.drafts()[0]
        self.assertEqual((draft["id"], draft["title"]), (first["draft_id"], self.request[:60]))
        root = restarted.draft_root(draft["id"])
        view = restarted.draft_view(root, read_json(root / "draft.json"))
        self.assertEqual(view["pending_text"], self.request)
        self.assertIn("icon", view["files"])

    def test_state_commit_waits_for_windows_reader(self):
        path = self.app.projects / "record.json"
        write_json(path, {"value": "old"})
        denied = PermissionError("文件正在读取")
        denied.winerror = 5
        replace = Path.replace
        calls = []

        def briefly_locked(temporary, destination):
            if not calls:
                calls.append(True)
                self.assertEqual(read_json(destination)["value"], "old")
                raise denied
            return replace(temporary, destination)

        with patch.object(Path, "replace", briefly_locked):
            write_json(path, {"value": "new"})
        self.assertEqual(read_json(path)["value"], "new")

    def test_clarification_and_unsupported_file(self):
        plan = self.plan
        self.plan = {"question": "哪家店出售？"}
        root, result = self.create()
        self.assertEqual(result["planner"]["status"], "waiting_input")
        self.plan = plan
        self.app.act(root, "answer", {"text": "威利的鱼店。"})
        self.assertEqual(self.wait(root)["answers"][-1]["answer"], "威利的鱼店。")
        slots = asset_slots({"tasks": {"room": {"module": "map", "assets": {"map": "room", "tiles": "tiles"}}}})
        self.assertFalse(any(need["can_draw"] for need in slots.values()))

    def test_drawing_uses_model_for_icon_and_sheet(self):
        class Model:
            model = "offline"

            def complete(self, system, context):
                if "rows" in context:
                    frame = {"face": [["B", 1, 1, 8, 9]]}
                    return json.dumps({"palette": {"B": "#b16eb6"}, "frames": frame,
                                       "layout": [["face"] * context["columns"] for _ in range(context["rows"])]})
                return json.dumps({"palette": {"B": "#b16eb6"}, "rows": ["." * 16] * 7 + ["B" * 16] * 9})

        state = {"plan": {"tasks": [{"id": "character", "spec": {"name": "阿澜"}}]},
                 "request": "绘制戴帽子的制图师。", "retries": 0}
        cases = [("npc", "sprite", 64, 128), ("npc", "portrait", 64, 64), ("fish", "icon", 16, 16)]
        for module, slot, w, h in cases:
            data = draw_asset(self.app.projects, state, {"alias": slot, "slot": slot, "module": module,
                              "task": "character", "spec": {"width": w, "height": h, "file": "image.png"}}, Model())
            self.assertEqual(read_png(data, 8_000_000)[0][:2], (w, h))
        with self.assertRaises(ValueError):
            render_sheet({"palette": {"B": "#000000"}, "frames": {"a": [["B", 15, 0, 3, 4]]},
                          "layout": [["a"]]}, (16, 16), (16, 16))
