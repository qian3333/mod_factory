"""工作台模型预算覆盖真实请求入口和独立的规划进程。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mod_factory import project, workbench_limits as budget
from mod_factory.provider import ChatProvider, ProviderError
from mod_factory.runner import read_json
from mod_factory.workbench import Workbench


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.provider = ChatProvider("http://localhost:1", "fixture", None, 1, usage_root=self.root)

    def test_actual_request_limit_and_unreported_usage_survive_restart(self):
        budget.set_limits(self.root, {"calls": 1, "tokens": 200, "images": 1})
        with patch.object(ChatProvider, "_send", side_effect=ProviderError("offline")) as send:
            with self.assertRaises(ProviderError):
                self.provider.complete("", {})
            new = ChatProvider("http://localhost:1", "fixture", None, 1, usage_root=self.root)
            with self.assertRaisesRegex(ProviderError, "调用"):
                new.complete("", {})
            self.assertEqual(send.call_count, 1)
        record = budget.usage(self.root)
        self.assertEqual((record["calls"], record["unknown"], record["tokens"]), (1, 1, 0))

    def test_worker_stops_before_network_when_intake_consumed_tokens(self):
        def send(system, context, event):
            event.update(prompt_tokens=30, completion_tokens=10)
            return "ok"
        budget.set_limits(self.root, {"calls": 3, "tokens": 32, "images": 0},
                          {"prompt_tokens": 3.5, "completion_tokens": 7})
        with patch.object(self.provider, "_send", send):
            self.provider.complete("", {})
        folder = self.root / "attempt"
        folder.mkdir()
        job = {"root": str(self.root), "directory": str(folder), "request": "让威利卖一条鱼。",
               "assets": {}, "mod_id": "Demo.Budget", "retries": 2,
               "provider": {"base_url": self.provider.url, "model": "fixture", "api_key": None,
                            "timeout": 1, "usage_root": str(self.root)}}
        result = project.run_worker(job, 10)
        self.assertEqual((result["status"], result["kind"]), ("failed", "budget"))
        record = budget.usage(self.root)
        self.assertEqual((record["calls"], record["tokens"], record["priced_calls"]), (1, 40, 1))
        self.assertEqual(record["prompt_tokens"], 30)

    def test_budget_rejects_invalid_numbers(self):
        for invalid in (True, 0, -1, 10**10, "12"):
            with self.assertRaises(ValueError):
                budget.set_limits(self.root, {**budget.DEFAULTS, "calls": invalid})
        with self.assertRaises(ValueError):
            budget.set_limits(self.root, budget.DEFAULTS, {"prompt_tokens": 1})

    def test_failed_probe_does_not_replace_working_settings_or_forward_key(self):
        app = Workbench(self.root / "projects", self.root / "config.json")
        app.save_settings({"url": "http://localhost:1", "model": "original", "apikey": "test-secret"})
        before = read_json(app.config)
        with patch.dict("os.environ", {"MOD_FACTORY_BASE_URL": "", "MOD_FACTORY_API_KEY": ""}):
            with patch("mod_factory.workbench.probe_model", side_effect=ProviderError("offline")) as call:
                with self.assertRaises(ProviderError):
                    app.probe({"url": "http://localhost:2", "model": "new"})
                self.assertIsNone(call.call_args.args[0].api_key)
        self.assertEqual(read_json(app.config), before)
        self.assertNotIn("test-secret", json.dumps(app.bootstrap()))
