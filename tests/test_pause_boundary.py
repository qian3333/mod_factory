"""用本机模拟服务挂起请求，核对项目进程和工作台的暂停边界。"""
import json
import os
import tempfile
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from mod_factory import project
from mod_factory.hosted import Service
from mod_factory.modules import MODULES
from mod_factory.project_pause import PauseSignal, RequestPaused
from mod_factory.runner import read_json, write_json
from mod_factory.workbench import Busy, SAMPLES, Workbench


REQUEST = "给潘妮添加周一四心对白。"
INTENT = {"goals": [{"quote": REQUEST, "meaning": REQUEST, "kind": "implement", "module": "dialogue",
                     "skills": [{"id": MODULES["dialogue"].SKILL_CANDIDATES[0], "reason": "对白。"}], "query": ""}],
          "requirements": [], "preferences": [], "prices": [], "settings": []}
PLAN = {"tasks": [{"id": "talk", "module": "dialogue", "goals": [REQUEST],
                   "spec": {"name": "问候", "description": REQUEST, **MODULES["dialogue"].example},
                   "assets": {}, "depends_on": []}], "uncovered": []}


class ResponseGate(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        context = json.loads(request["messages"][1]["content"])
        self.server.requests.append(context)
        self.server.started.set()
        if not self.server.release.wait(15):
            self.send_error(408)
            return
        if self.server.status != 200:
            self.send_response(self.server.status)
            self.send_header("Retry-After", "0")
            self.end_headers()
            return
        reply = self.server.answer(context)
        data = {"choices": [{"message": {"content": json.dumps(reply)}}], "usage": {"total_tokens": 15}}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, *_):
        pass


def operation(detail, **kwargs):
    return {"expected_version": detail["version"], "operation_id": uuid.uuid4().hex, **kwargs}


class PauseBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.server = server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), ResponseGate))
        server.requests = []
        server.started, server.release = threading.Event(), threading.Event()
        server.status = 200
        server.answer = lambda ctx: INTENT if "setting_fields" in ctx else PLAN
        t = threading.Thread(target=server.serve_forever, args=(.03,))
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.release.set)
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.enterContext(patch.dict(os.environ, MOD_FACTORY_BASE_URL=self.url, MOD_FACTORY_API_KEY="",
                                     MOD_FACTORY_MODEL="fixture", MOD_FACTORY_KNOWLEDGE="skills-only"))
        self.app = Workbench(self.base / "runs", self.base / "unused")
        self.root = self.app.projects / "workbench" / "example"
        project.create_project(self.root, REQUEST, "Demo.Pause", 2, [])

    def wait(self):
        end = time.monotonic() + 15
        while time.monotonic() < end:
            with self.app.mutex:
                if self.root not in self.app.active:
                    return self.app.detail(self.root)
            time.sleep(.02)
        self.fail("项目未能在 15 秒内结束。")

    def pause_inflight(self, action="resume", **data):
        self.app.command(self.root, action, operation(self.app.detail(self.root), **data))
        try:
            self.assertTrue(self.server.started.wait(10))
            detail = self.app.detail(self.root)
            self.app.command(self.root, "pause", operation(detail))
            self.assertEqual(self.app.detail(self.root)["allowed_actions"], [])
        finally:
            self.server.release.set()
        result = self.wait()
        self.assertEqual(result["usage"]["calls"], 1)
        self.assertEqual(len(self.server.requests), 1)
        self.assertFalse(list(self.root.glob(".model-run-*")))
        self.assertFalse(result["service"])
        return result

    def test_pause_between_stages_then_resume(self):
        paused = self.pause_inflight()
        self.assertEqual(paused["status"], "paused")
        self.assertEqual(paused["usage"]["tokens"], 15)
        self.assertEqual(paused["planner"]["status"], "paused")
        self.assertIn("resume", paused["allowed_actions"])
        self.app.command(self.root, "resume", operation(paused))
        result = self.wait()
        self.assertEqual(result["status"], "built", result["planner"])
        self.assertEqual(sum("setting_fields" in ctx for ctx in self.server.requests), 1)
        self.assertEqual(result["usage"]["calls"], len(self.server.requests))

    def test_pause_before_worker_starts_costs_nothing(self):
        with patch.object(self.app, "schedule") as deferred:
            self.app.command(self.root, "resume", operation(self.app.detail(self.root)))
        self.app.command(self.root, "pause", operation(self.app.detail(self.root)))
        self.server.release.set()
        self.app.work(*deferred.call_args.args)
        paused = self.app.detail(self.root)
        self.assertEqual(paused["status"], "paused")
        self.assertEqual(paused["usage"]["calls"], 0)
        self.assertFalse(self.server.requests)
        self.assertFalse(paused["diagnostics"])

    def test_pause_blocks_intent_correction(self):
        self.server.answer = lambda ctx: {}
        result = self.pause_inflight()
        self.assertEqual(result["status"], "paused")
        self.assertEqual(result["diagnostics"][0]["status"], "validation_failed")

    def item_project(self, *, with_icon):
        self.server.answer = lambda ctx: {}
        state = read_json(self.root / "project.json")
        state["review_plan"] = with_icon
        spec = {"name": "木雕", "description": "小木雕。", "shop_price": None, "shop_id": None,
                "sell_price": 25, "edibility": -300}
        state["request"] = "新增一个小木雕。"
        if with_icon:
            project.import_assets(self.root, state, [f"icon={SAMPLES / 'assets/four-legged-fish.png'}"])
        write_json(self.root / "project.json", state)
        plan = self.root / "plan.json"
        write_json(plan, {"tasks": [{"id": "wood", "module": "item", "goals": [state["request"]],
                                    "spec": spec, "assets": {"icon": "icon"}, "depends_on": []}], "uncovered": []})
        project.update_project(self.root, self.app.options(plan=plan), self.app.provider)

    def test_confirm_item_with_uploaded_icon_needs_no_model_calls(self):
        self.item_project(with_icon=True)
        detail = self.app.detail(self.root)
        self.assertTrue(detail["compile_only"])
        self.app.command(self.root, "confirm", operation(detail))
        result = self.wait()
        self.assertEqual(result["status"], "built")
        self.assertEqual(result["usage"]["calls"], 0)
        self.assertFalse(result["diagnostics"])
        self.assertFalse(self.server.requests)

    def test_pause_blocks_art_correction_and_preserves_missing_slot(self):
        self.item_project(with_icon=False)
        result = self.pause_inflight("generate", aliases=["icon"])
        self.assertEqual(result["status"], "paused")
        self.assertEqual(result["usage"]["images"], 1)
        self.assertEqual(result["missing"][0]["alias"], "icon")
        self.assertFalse(result["art_errors"])
        self.assertIn("generate", result["allowed_actions"])
        self.assertIn("assets", result["allowed_actions"])

    def hosted_art(self, **quota):
        self.service = Service(self.base / "art-service", model=(self.url, "fixture", None))
        owner, _ = self.service.store.account("art", quota=quota)
        self.app = self.service.workspace(owner)
        self.root = self.app.projects / "workbench" / "wood"
        project.create_project(self.root, REQUEST, "Demo.Wood", 2, [])
        self.item_project(with_icon=False)
        self.server.release.set()

    def generate_icon(self):
        detail = self.app.detail(self.root)
        self.app.enqueue("generate", operation(detail, aliases=["icon"]), detail["id"])
        self.assertTrue(self.service.run_next())
        return self.app.detail(self.root)

    def assert_art_usage(self, result, calls, images):
        self.assertEqual(len(self.server.requests), calls)
        for usage in (result["usage"], self.app.usage()["used"]):
            self.assertEqual((usage["calls"], usage["images"]), (calls, images))

    def test_pause_during_art_preparation_keeps_image_quota_until_first_request(self):
        self.hosted_art(images=1)
        draw = self.app.generate

        def pause_before_request(root, state, need, provider):
            active = self.app.detail(root)
            self.app.enqueue("pause", operation(active), active["id"])
            return draw(root, state, need, provider)

        with patch.object(self.app, "generate", pause_before_request):
            paused = self.generate_icon()
        self.assertEqual(paused["status"], "paused")
        self.assert_art_usage(paused, 0, 0)
        # 第一次有效请求和后续两次格式修正只占一个补图名额。
        result = self.generate_icon()
        self.assertIn("icon", result["art_errors"])
        self.assertIsNone(result["service"])
        self.assert_art_usage(result, 3, 1)

    def test_art_network_retry_uses_one_image_quota(self):
        self.hosted_art(images=1)
        self.server.status = 503
        result = self.generate_icon()
        self.assertEqual(result["service"]["kind"], "temporary")
        self.assert_art_usage(result, 2, 1)

    def test_hosted_image_limit_rolls_back_call_reservation(self):
        self.hosted_art(images=0)
        result = self.generate_icon()
        self.assertEqual(result["service"]["kind"], "budget")
        self.assert_art_usage(result, 0, 0)
        self.assertEqual(self.app.usage()["used"]["jobs"], 1)

    def test_hosted_call_limit_leaves_image_quota_untouched(self):
        self.hosted_art(calls=0)
        result = self.generate_icon()
        self.assertEqual(result["service"]["kind"], "budget")
        self.assert_art_usage(result, 0, 0)

    def test_pause_blocks_replan_intake_retry_and_preserves_previous(self):
        self.server.answer = lambda ctx: {}
        plan = self.root / "plan.json"
        write_json(plan, PLAN)
        state = read_json(self.root / "project.json")
        state["review_plan"] = True
        write_json(self.root / "project.json", state)
        project.update_project(self.root, self.app.options(plan=plan), self.app.provider)
        new_text = "改成给阿比盖尔添加周一对白。"
        result = self.pause_inflight("replan", request=new_text)
        self.assertEqual(result["status"], "awaiting_confirmation")
        self.assertEqual(result["revision_draft"], new_text)
        self.assertEqual(result["full_request"], REQUEST)
        self.assertIn("暂停", result["error"])

    def test_pause_in_hosted_worker_blocks_503_retry_and_second_charge(self):
        self.server.status = 503
        service = Service(self.base / "service", model=(self.url, "fixture", None))
        owner, _ = service.store.account("test")
        app = service.workspace(owner)
        root = app.projects / "workbench" / "queue"
        project.create_project(root, REQUEST, "Demo.Queue", 2, [])
        detail = app.detail(root)
        app.enqueue("resume", operation(detail), detail["id"])
        thread = threading.Thread(target=service.run_next)
        thread.start()
        try:
            self.assertTrue(self.server.started.wait(10))
            active = app.detail(root)
            with self.assertRaises(Busy):
                app.enqueue("pause", operation(detail), detail["id"])
            app.enqueue("pause", operation(active), detail["id"])
        finally:
            self.server.release.set()
            thread.join(15)
        self.assertFalse(thread.is_alive())
        paused = app.detail(root)
        self.assertEqual(paused["status"], "paused", paused["error"])
        self.assertEqual((len(self.server.requests), paused["usage"]["calls"], app.usage()["used"]["calls"]), (1, 1, 1))
        self.assertIsNone(paused["service"])

    def test_stale_token_cannot_reactivate_or_cancel_a_new_run(self):
        first = PauseSignal(self.root)
        worker = PauseSignal(self.root, first.token)
        worker.check()
        first.set()
        second = PauseSignal(self.root)
        first.set()
        with self.assertRaises(RequestPaused):
            worker.check()
        second.check()
        second.set()
