import errno
import io
import json
import tempfile
import unittest
from http.client import HTTPResponse, IncompleteRead, RemoteDisconnected
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from mod_factory import workbench_limits as budget
from mod_factory.project_pause import PauseSignal, RequestPaused
from mod_factory.project_worker import Planner, ProjectProvider
from mod_factory.provider import ChatProvider, ProviderError, read_response
from mod_factory.runner import Run, RunError, read_json, write_json
from mod_factory.workbench import can_fast_retry, highlights
from mod_factory.workbench_policy import check


def response():
    return io.BytesIO(json.dumps({
        "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3}
    }).encode())


def status(code, delay="0"):
    return HTTPError("http://localhost", code, "error", {"Retry-After": delay}, None)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.provider = ChatProvider("http://localhost/private-path", "test", "private-value", 3, usage_root=self.root)
        self.open = self.provider.opener.open = Mock()
        self.sleep = self.enterContext(patch("mod_factory.provider.time.sleep"))

    def test_transient_failure_counts_both_attempts_and_only_known_tokens(self):
        self.open.side_effect = [status(503, "2"), response()]
        self.assertEqual(self.provider.complete("system", {}), '{"ok":true}')
        self.sleep.assert_called_once_with(2)
        self.assertEqual([e["network_attempt"] for e in self.provider.events], [1, 2])
        self.assertEqual([e["status"] for e in self.provider.events], ["temporary", "received"])
        self.assertNotIn("private", json.dumps(self.provider.events))
        usage = budget.usage(self.root)
        self.assertEqual([usage[k] for k in ("calls", "tokens", "unknown", "priced_calls")], [2, 10, 1, 1])

    def test_probe_and_permanent_failures_do_not_repeat(self):
        probe = ChatProvider("http://localhost", "test", None, 3)
        probe.opener.open = Mock(side_effect=TimeoutError())
        with self.assertRaises(ProviderError):
            probe.complete("probe", {})
        self.assertEqual(probe.opener.open.call_count, 1)
        for error, kind in [(status(401), "configuration"), (status(429, "60"), "temporary")]:
            self.open.reset_mock()
            self.open.side_effect = error
            with self.assertRaises(ProviderError) as ctx:
                self.provider.complete("system", {})
            self.assertEqual(ctx.exception.kind, kind)
            self.assertEqual(self.open.call_count, 1)
        self.assertIn("retry_at", ctx.exception.failure())
        self.sleep.assert_not_called()

    def test_empty_or_truncated_deepseek_reply_waits_for_manual_recovery(self):
        for data in (b"   ", b'{"choices":['):
            p = ChatProvider("https://api.deepseek.com", "deepseek-flash", None, 3, usage_root=self.root)
            p.opener.open = Mock(return_value=io.BytesIO(data))
            with self.assertRaises(ProviderError) as ctx:
                p.complete("system", {})
            self.assertEqual(ctx.exception.kind, "temporary")
            self.assertFalse(ctx.exception.allow_retry)
            self.assertTrue(p.events[0]["incomplete"])
            p.opener.open.assert_called_once()
        self.sleep.assert_not_called()

    def test_thinking_override_only_for_the_official_flash_endpoint(self):
        for host, model, enabled in (("https://api.deepseek.com", "deepseek-flash", True),
                                     ("https://other.invalid", "deepseek-flash", False),
                                     ("https://api.deepseek.com", "another-model", False)):
            p = ChatProvider(host, model, None, 3, disable_thinking=True)
            p.opener.open = Mock(side_effect=[response(), response()])
            for _ in range(2):
                p.complete("system", {})
                sent = json.loads(p.opener.open.call_args.args[0].data)
                self.assertEqual(sent.get("thinking"), {"type": "disabled"} if enabled else None)
                self.assertEqual(p.events[-1].get("thinking_disabled", False), enabled)

    def test_fast_retry_is_opt_in_for_one_logical_call_only(self):
        provider = ProjectProvider("https://api.deepseek.com/v1", "deepseek-flash", None, 3, fast_retry=True)
        provider.opener.open = Mock(side_effect=[status(503), response(), response()])
        provider.complete("intent", {})
        provider.complete("plan", {})
        bodies = [json.loads(c.args[0].data) for c in provider.opener.open.call_args_list]
        self.assertEqual([b.get("thinking") for b in bodies], [{"type": "disabled"}, {"type": "disabled"}, None])
        self.assertEqual([e.get("fast_retry", False) for e in provider.events], [True, True, False])
        for url, model in [("https://example.org", "deepseek-flash"), ("https://api.deepseek.com", "other")]:
            with self.assertRaises(ValueError):
                ProjectProvider(url, model, None, 3, fast_retry=True)

    def test_fast_retry_checks_stage_failure_and_permission(self):
        last = {"origin": "https://api.deepseek.com", "model": "deepseek-flash", "incomplete": True}
        state = {"planner": {"attempts": [{"requests": [last]}]}, "service_error": {"kind": "temporary"}}
        self.assertTrue(can_fast_retry(state))
        self.assertFalse(can_fast_retry({**state, "service_error": {"kind": "budget"}}))
        self.assertFalse(can_fast_retry({**state, "plan": {"tasks": []}}))
        detail = {"version": "abc", "allowed_actions": ["service"], "can_fast_retry": True}
        body = {"expected_version": "abc", "fast_retry": True}
        check("service", body, detail)
        with self.assertRaises(ValueError):
            check("service", body, {**detail, "can_fast_retry": False})
        with self.assertRaises(ValueError):
            check("service", {**body, "fast_retry": 1}, detail)
        last.pop("incomplete")
        self.assertFalse(can_fast_retry(state))
        check("service", {"expected_version": "abc"}, {**detail, "can_fast_retry": False})

    def test_project_network_retry_runs_at_most_once(self):
        provider = ProjectProvider("http://localhost", "test", None, 3)
        provider.opener.open = Mock(side_effect=[URLError(ConnectionRefusedError()), status(502), response()])
        with self.assertRaises(ProviderError):
            provider.complete("system", {})
        self.assertEqual(provider.opener.open.call_count, 2)

    def test_request_limit_also_applies_to_retry(self):
        budget.set_limits(self.root, {**budget.DEFAULTS, "calls": 1})
        self.open.side_effect = [status(500), response()]
        with self.assertRaises(ProviderError) as ctx:
            self.provider.complete("system", {})
        self.assertEqual(ctx.exception.kind, "budget")
        self.assertEqual(self.open.call_count, 1)
        self.assertEqual(budget.usage(self.root)["calls"], 1)

    def test_partial_read_is_not_automatically_replayed(self):
        short = io.BytesIO(b"abc")
        short.length = 30
        timeout = io.BytesIO()
        timeout.read = Mock(side_effect=TimeoutError())
        failures = [short, timeout, IncompleteRead(b"abc"), RemoteDisconnected(), TimeoutError(),
                    URLError(ConnectionResetError())]
        for partial in failures:
            self.open.reset_mock()
            self.open.side_effect = [partial, response()]
            with self.assertRaisesRegex(ProviderError, "费用未知") as ctx:
                self.provider.complete("system", {})
            self.assertFalse(ctx.exception.allow_retry)
            self.assertTrue(self.provider.events[-1]["incomplete"])
            self.assertEqual(self.open.call_count, 1)
        self.assertEqual(budget.usage(self.root)["unknown"], len(failures))

    def test_streamed_whitespace_cannot_keep_the_request_alive_forever(self):
        stream = Mock(spec=HTTPResponse)
        stream.length = None
        stream.read1.return_value = b" "
        with patch("mod_factory.provider.time.monotonic", side_effect=[1, 2, 3]):
            with self.assertRaises(TimeoutError):
                read_response(stream, 3)
        self.assertEqual(stream.read1.call_count, 2)
        stream.read1.side_effect = [b'{"cho', b'ices":[]}', b'']
        self.assertEqual(read_response(stream, float("inf")), b'{"choices":[]}')

    def test_pause_during_backoff_keeps_first_attempt_diagnostics(self):
        signal = PauseSignal(self.root)
        self.provider.pause_check = signal.check
        self.sleep.side_effect = lambda _: signal.set()
        self.open.side_effect = [status(503, "1"), response()]
        run = self.run_at(1)
        with self.assertRaises(RequestPaused):
            run.ask("intent", {}, lambda _: [])
        record = read_json(run.path / "calls" / "001.json")
        self.assertTrue(record["paused"])
        self.assertEqual(len(record["requests"]), 1)
        self.assertEqual(record["requests"][0]["stage"], "intent")
        self.assertEqual(budget.usage(self.root)["calls"], 1)
        self.assertEqual(self.open.call_count, 1)

    def run_at(self, attempt, scope=("r1",)):
        return Run(self.root / "attempts" / "planner" / str(attempt), self.provider, 2, Planner, resume_scope=scope)

    def test_resume_only_reuses_validated_matching_input_in_same_scope(self):
        self.open.side_effect = lambda *a, **kw: response()
        check = Mock(return_value=[])
        for n, text, revision, count in [(1, "A", 1, 1), (2, "A", 1, 1), (3, "B", 1, 2), (4, "B", 2, 3)]:
            run = self.run_at(n, (revision,))
            self.assertEqual(run.ask("intent", {"request": text}, check), {"ok": True})
            self.assertEqual(self.open.call_count, count)
        self.assertEqual(check.call_count, 4)
        for n in (5, 6):
            self.run_at(n).ask("project-plan", {}, check)
        self.assertEqual(self.open.call_count, 5)

    def test_changed_validator_and_corrupt_checkpoint_force_new_calls(self):
        self.open.side_effect = lambda *a, **kw: response()
        run = self.run_at(1)
        run.ask("intent", {}, lambda _: [])
        cache = next(run.path.parent.parent.glob("step-*.json"))
        write_json(cache, {**read_json(cache), "output": {"untrusted": True}})
        self.assertEqual(self.run_at(2).ask("intent", {}, lambda _: []), {"ok": True})
        self.run_at(3).ask("intent", {}, Mock(side_effect=[["no longer valid"], []]))
        self.assertEqual(self.open.call_count, 3)

    def test_repeated_identical_invalid_result_stops_without_caching(self):
        self.open.side_effect = lambda *a, **kw: response()
        run = self.run_at(1)
        with self.assertRaises(RunError):
            run.ask("intent", {}, lambda _: ["missing"])
        self.assertEqual(self.open.call_count, 2)
        self.assertFalse(list(run.path.parent.parent.glob("step-*.json")))
        self.run_at(2).ask("intent", {}, lambda _: [])
        self.assertEqual(self.open.call_count, 3)

    def test_windows_crt_permission_error_is_retried_with_a_bound(self):
        path = Mock()
        denied = PermissionError(errno.EACCES, "access denied")
        with patch("mod_factory.runner.os.name", "nt"):
            path.read_text.side_effect = [denied, '{"valid":true}']
            self.assertEqual(read_json(path), {"valid": True})
            path.read_text.reset_mock()
            path.read_text.side_effect = denied
            with self.assertRaises(PermissionError):
                read_json(path)
            self.assertEqual(path.read_text.call_count, 4)

    def test_npc_preview_discloses_repeated_lines(self):
        spec = {"greeting": "你好！"}
        self.assertIn("默认日常对白与初见台词相同", highlights("npc", spec))
        spec["daily_line"] = "今天想去海边吗？"
        preview = highlights("npc", spec)
        self.assertNotIn("默认日常对白与初见台词相同", preview)
        self.assertIn("日常对白「今天想去海边吗？」", preview)
