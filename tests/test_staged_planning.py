"""用真实规划步骤和离线模型检查任务依赖、局部修正和断点恢复。"""
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

from mod_factory import guidance
from mod_factory.modules import MODULES
from mod_factory.project_plan import checked_assignments
from mod_factory.project_worker import Planner
from mod_factory.provider import ProviderError
from mod_factory.runner import ROOT, Run, RunError, read_json
from mod_factory.staged_planning import plan_stages
from tests.test_gameplay_conditions import goal
from tests.test_wiki import Provider


MOD_ID = "Example.FishShop"


class RecordingProvider(Provider):
    def __init__(self, *replies):
        super().__init__(*replies)
        self.events = []
        self.expected = len(replies)

    def complete(self, system, context):
        self.events.append({})  # Run.ask 为每次实际请求记录阶段和尝试次数。
        if len(self.events) > self.expected:
            raise AssertionError("规划器发出了额外请求。")
        return super().complete(system, context)

    @property
    def stages(self):
        return [event["stage"] for event in self.events]


class StagedPlanningTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "attempts" / "planner"
        self.attempt = 0
        self.expected = read_json(ROOT / "examples/playtests/project-fish-shop.plan.json")
        self.chosen = {key: MODULES[key] for key in ("fish", "shop")}
        goals = []
        for i, task in enumerate(self.expected["tasks"], 1):
            task["goal_ids"] = [f"g{i}"]
            row = goal(task["goals"][0], task["module"])
            row.update(id=f"g{i}", candidates=[], lookups=[])
            goals.append(guidance.reviewed_goal(row, "skill_only", "使用模块已有规则。"))
        request = "".join(g["quote"] for g in goals)
        prices = [{"entry": "g1", "field": "sell_price", "value": 40, "evidence": "基础出货价 40 金"},
                  {"entry": "g2", "field": "shop_price", "value": 100, "evidence": "每条 100 金"}]
        self.evidence = {"mode": "skills-only", "request": request, "goals": goals, "prices": prices}
        relation = {"consumer": "g2", "producer": "g1", "field": "item_id", "quote": goals[1]["quote"]}
        intent = {"requirements": [], "preferences": [], "prices": prices, "settings": [], "relations": [relation]}
        self.context = {"request": request, "assets": ["icon"], "answers": [],
                        "intent": guidance.planning_intent(intent, self.evidence),
                        "gameplay_conditions": {"checks": [], "unverified": []}}
        self.outline = deepcopy(self.expected)
        fish, shop = self.outline["tasks"]
        self.fish, self.shop = {"spec": fish.pop("spec")}, {"spec": shop.pop("spec")}
        fish.update(name=self.fish["spec"]["name"], links=[])
        shop.update(name=self.shop["spec"]["name"], links=[{"field": "item_id", "from": fish["id"]}])
        # 消费方排在前面。只有 links 声明引用，两个 depends_on 都为空。
        self.outline["tasks"].reverse()

    def plan(self, *replies, issues=None, retries=1, revision=1):
        self.attempt += 1
        self.provider = RecordingProvider(*replies)
        run = Run(self.root / str(self.attempt), self.provider, retries, Planner, resume_scope=(revision, "fixture"))
        return plan_stages(run, self.context, self.chosen, self.evidence, MOD_ID, issues or (lambda plan: []))

    def assert_plan(self, result):
        self.assertEqual(result["uncovered"], [])
        self.assertCountEqual(result["tasks"], self.expected["tasks"])
        fish, shop = checked_assignments(result, self.context["request"], MOD_ID)
        self.assertEqual(shop.depends, ("purple_fish",))
        self.assertEqual(shop.spec["item_id"], fish.pack["entry_id"])
        self.assertEqual(guidance.project_scope_issues(self.evidence, [fish, shop], [], self.evidence["prices"]), [])

    def test_links_determine_order_and_cached_tasks_still_require_global_validation(self):
        self.assert_plan(self.plan(self.outline, self.fish, self.shop))
        self.assertEqual(self.provider.stages, ["project-outline", "project-task", "project-task"])
        self.assertEqual([e["task_id"] for e in self.provider.events[1:]], ["purple_fish", "willy_stock"])
        check = Mock(return_value=[])
        cached = self.plan(issues=check)
        self.assert_plan(cached)
        check.assert_called_with(cached)
        self.assertEqual(self.provider.stages, [])
        self.assert_plan(self.plan(self.outline, self.fish, self.shop, revision=2))
        self.assertEqual(self.provider.stages, ["project-outline", "project-task", "project-task"])

    def test_each_task_gets_its_own_evidence_and_price(self):
        self.plan(self.outline, self.fish, self.shop)
        for (_, context), goal_id in zip(self.provider.calls[1:], ("g1", "g2"), strict=True):
            self.assertEqual([g["id"] for g in context["wiki_evidence"]["goals"]], [goal_id])
            self.assertEqual([p["entry"] for p in context["prices"]], [goal_id])
        shop = self.provider.calls[-1][1]
        self.assertEqual(shop["upstream"]["purple_fish"]["name"], self.fish["spec"]["name"])
        self.assertNotIn("description", shop["upstream"]["purple_fish"])

    def test_changed_shop_constraint_keeps_the_fish_checkpoint(self):
        self.assert_plan(self.plan(self.outline, self.fish, self.shop))
        note = {"goal": "g2", "quote": "每个营业日", "reason": "需要在游戏中核对营业日。"}
        self.context["gameplay_conditions"]["unverified"].append(note)
        self.assert_plan(self.plan(self.outline, self.shop))
        self.assertEqual(self.provider.stages, ["project-outline", "project-task"])
        self.assertEqual(self.provider.events[-1]["task_id"], "willy_stock")
        self.assertEqual(self.provider.calls[-1][1]["gameplay_conditions"]["unverified"], [note])

    def test_invalid_outline_never_starts_a_task(self):
        for case in ("missing_goal_ids", "wrong_goal", "missing_link", "unknown_source", "cycle"):
            with self.subTest(case=case):
                outline = deepcopy(self.outline)
                shop, fish = outline["tasks"]
                if case == "missing_goal_ids":
                    shop.pop("goal_ids")
                elif case == "wrong_goal":
                    shop["goal_ids"] = ["g1"]
                elif case == "missing_link":
                    shop["links"] = []
                elif case == "unknown_source":
                    shop["links"][0]["from"] = "missing_fish"
                else:
                    fish["depends_on"] = ["willy_stock"]
                with self.assertRaises(RunError):
                    self.plan(outline, retries=0)
                self.assertEqual(self.provider.stages, ["project-outline"])

    def test_invalid_field_retries_only_the_current_task(self):
        invalid = {"spec": {**self.shop["spec"], "stock": -1}}
        self.assert_plan(self.plan(self.outline, self.fish, invalid, self.shop))
        self.assertEqual(self.provider.stages, ["project-outline", "project-task", "project-task", "project-task"])
        correction = self.provider.calls[-1][1]
        self.assertEqual(correction["previous_output"], invalid)
        self.assertIn("stock", " ".join(correction["issues"]))

    def test_task_cannot_replace_a_required_link_with_a_vanilla_item_or_edit_the_outline(self):
        for change in ({"spec": {**self.shop["spec"], "item_id": "388"}},
                       {"spec": {**self.shop["spec"], "name": "另一种鱼"}}, {**self.shop, "goal_ids": ["g1"]}):
            with self.subTest(change=change):
                with self.assertRaises(RunError):
                    self.plan(self.outline, self.fish, change, retries=0, revision=self.attempt + 1)
                self.assertEqual(self.provider.stages, ["project-outline", "project-task", "project-task"])

    def test_global_repair_changes_only_the_named_task_and_rechecks_the_plan(self):
        prices = []

        def issues(plan):
            tasks = {task["id"]: task for task in plan["tasks"]}
            self.assertEqual(tasks["purple_fish"], self.expected["tasks"][0])
            prices.append(tasks["willy_stock"]["spec"]["price"])
            return [] if prices[-1] == 100 else ["willy_stock.price 须调整。"]

        wrong = {"spec": {**self.shop["spec"], "price": 80}}
        self.assert_plan(self.plan(self.outline, self.fish, wrong, self.shop, issues=issues))
        self.assertEqual(prices, [80, 100])
        self.assertEqual(self.provider.stages, ["project-outline", "project-task", "project-task", "project-repair"])
        repair = self.provider.calls[-1][1]
        self.assertEqual(repair["task"]["id"], "willy_stock")
        self.assertEqual(repair["current_spec"], wrong["spec"])
        self.assertEqual(repair["problems"], ["willy_stock.price 须调整。"])
        self.assert_plan(self.plan(issues=issues))
        self.assertEqual(self.provider.stages, [])

    def test_global_repair_cannot_change_the_graph_or_exceed_the_retry_limit(self):
        def issues(plan):
            shop = next(task for task in plan["tasks"] if task["id"] == "willy_stock")
            return [] if shop["spec"]["price"] == 100 else ["willy_stock.price 须调整。"]

        wrong = {"spec": {**self.shop["spec"], "price": 80}}
        for reply in ({"spec": {**self.shop["spec"], "item_id": "388"}},
                      {**self.shop, "depends_on": ["purple_fish"]}, {"spec": {**self.shop["spec"], "price": 90}}):
            with self.subTest(reply=reply):
                with self.assertRaises(RunError):
                    self.plan(self.outline, self.fish, wrong, reply, revision=self.attempt + 1, issues=issues)
                self.assertEqual(self.provider.stages, ["project-outline", "project-task", "project-task", "project-repair"])

    def test_global_issue_without_a_unique_task_never_prompts_for_a_guess(self):
        for message in ("价格须调整。", "other_willy_stock.price 须调整。", "purple_fish 和 willy_stock 的价格冲突。"):
            with self.subTest(message=message):
                with self.assertRaises(RunError):
                    self.plan(self.outline, self.fish, self.shop, revision=self.attempt + 1, issues=lambda plan: [message])
                self.assertEqual(self.provider.stages, ["project-outline", "project-task", "project-task"])

    def test_bad_repair_response_spends_only_its_remaining_attempts(self):
        def issues(plan):
            stock = next(t for t in plan["tasks"] if t["id"] == "willy_stock")
            return [] if stock["spec"]["price"] == 100 else ["willy_stock.price 须调整。"]

        wrong = {"spec": {**self.shop["spec"], "price": 80}}
        invalid = {"spec": {**self.shop["spec"], "assets": {"bad": "extra"}}}
        repeated = {"spec": {**self.shop["spec"], "assets": {}, "depends_on": []}}
        result = self.plan(self.outline, self.fish, wrong, invalid, repeated, issues=issues, retries=2)
        self.assert_plan(result)
        self.assertEqual(self.provider.stages[-2:], ["project-repair", "project-repair"])
        self.assertEqual(self.provider.events[-1]["attempt"], 2)

    def test_failed_repair_is_not_replayed_on_every_manual_retry(self):
        def issues(plan):
            stock = next(t for t in plan["tasks"] if t["id"] == "willy_stock")
            return [] if stock["spec"]["price"] == 100 else ["willy_stock.price 须调整。"]

        wrong = {"spec": {**self.shop["spec"], "price": 80}}
        for another in (wrong, {"spec": {**wrong["spec"], "price": 90}}):
            revision = self.attempt + 1
            with self.assertRaises(RunError):
                self.plan(self.outline, self.fish, wrong, another, issues=issues, revision=revision)
            self.assert_plan(self.plan(self.shop, issues=issues, revision=revision))
            self.assertEqual(self.provider.stages, ["project-task"])
            self.assertEqual(self.provider.events[0]["task_id"], "willy_stock")

    def test_resume_after_provider_failure_requests_only_the_missing_task(self):
        with self.assertRaises(ProviderError):
            self.plan(self.outline, self.fish, ProviderError("请求中断。", "temporary"))
        self.assertEqual(self.provider.stages, ["project-outline", "project-task", "project-task"])
        self.assert_plan(self.plan(self.shop))
        self.assertEqual(self.provider.stages, ["project-task"])
        self.assertEqual(self.provider.events[0]["task_id"], "willy_stock")
