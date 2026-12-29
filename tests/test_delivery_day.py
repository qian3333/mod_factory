import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mod_factory.modules import MODULES
from mod_factory.modules.story import quest_patches
from mod_factory.project_plan import checked_assignments
from mod_factory.project_worker import plan_project
from mod_factory.relations import identity_issues
from tests.test_wiki import Provider, route


SAMPLES = Path(__file__).resolve().parents[1] / "examples/playtests"


def issues(quote, **spec):
    node = SimpleNamespace(module=MODULES["quest"], key="hunt", spec=spec, goals=[quote])
    return identity_issues([node], {"hunt": [quote]})


class DeliveryDayTests(unittest.TestCase):
    def test_manual_cavern_plan_keeps_its_original_date(self):
        plan = json.loads((SAMPLES / "project-cavern.plan.json").read_text(encoding="utf-8"))
        request = (SAMPLES / "requests/cavern.txt").read_text(encoding="utf-8").strip()
        nodes = checked_assignments(plan, request, "Tests.Cavern")
        self.assertFalse(identity_issues(nodes))
        self.assertFalse(identity_issues(nodes, {}))

    def test_planner_requests_a_correction_then_compiles_the_previous_night(self):
        plan = json.loads((SAMPLES / "project-cavern.plan.json").read_text(encoding="utf-8"))
        task = next(t for t in plan["tasks"] if t["id"] == "hunt")
        text = task["goals"][0]
        intent = {"goals": [route(text, text, module="quest")], "prices": [], "settings": [],
                  "preferences": [], "requirements": []}

        def proposal(day):
            return {"tasks": [{**task, "spec": {**task["spec"], "day": day}}], "uncovered": []}

        provider = Provider(intent, proposal(3), proposal(2))
        job = {"request": text, "assets": {}, "retries": 1, "mod_id": "Tests.Cavern"}
        with tempfile.TemporaryDirectory() as root, patch.dict("os.environ", {"MOD_FACTORY_KNOWLEDGE": "skills-only"}):
            result = plan_project(job, Path(root), provider)
        retry = provider.calls[-1][1]
        self.assertEqual(retry["request"], text)
        self.assertEqual(retry["previous_output"], proposal(3))
        self.assertIn("day=2", retry["issues"][0])
        hunt, = checked_assignments(result, text, job["mod_id"])
        patches = quest_patches(hunt.spec, hunt.pack)
        trigger = patches[-1]["Entries"][hunt.pack["entry_id"]]
        self.assertEqual(trigger["Condition"], "SEASON_DAY Spring 2")
        self.assertEqual(trigger["Trigger"], "DayEnding")
        self.assertEqual(trigger["Actions"], [f'AddMail Current {hunt.pack["entry_id"]} tomorrow'])

    def test_receive_day_and_season(self):
        for quote, season, day in [
            ("春季第3日提供讨伐一只骷髅的任务，任务奖励另给25金。", "Spring", 2),
            ("第 5 天早上收到任务。", "Summer", 4),
            ("玩家第六天早晨接到任务。", "Fall", 5),
            ("冬季第十日收到「补网线」委托。", "Winter", 9),
            ("夏季第1天早上收到任务信。", "Spring", 28),
        ]:
            with self.subTest(quote=quote):
                self.assertFalse(issues(quote, season=season, day=day))
                errors = issues(quote, season=season, day=day % 28 + 1, offer="letter")
                self.assertIn(f"day={day}", errors[0])
        self.assertIn("season=Spring", issues("春季第3天接到任务。", season="Fall", day=2)[0])

    def test_send_day_and_combined_dates(self):
        for quote in [
            "第4日睡觉后寄出任务信。",
            "春季第 4 天睡觉后寄出任务信，玩家第 5 天早上读信接任务。",
            (SAMPLES / "requests/04-quest.txt").read_text(encoding="utf-8"),
        ]:
            with self.subTest(quote=quote):
                self.assertFalse(issues(quote, season="Spring", day=4))
                self.assertIn("day=4", issues(quote, season="Spring", day=3)[0])

    def test_other_offers_and_ambiguous_dates(self):
        self.assertFalse(issues("春季第3日提供任务。", offer="meeting", season="Spring", day=3))
        self.assertFalse(issues("春季第3日提供任务。", offer="chain"))
        for quote in [
            "第3天完成任务。", "春季第3日收到任务奖励。", "剧情后第3天早上收到任务。",
            "春季第3日收到材料后完成任务。", "夏季第2日收到回信才交付任务。",
            "不要在春季第3日提供任务。", "最好在春季第3日提供任务。", "春季第3日或第4日提供任务。",
            "春季第3日提供任务，春季第7日接到任务。", "对白写「春季第3日提供任务」。",
            "第3日睡觉后寄出单独的感谢信。", "次日早上收到任务。", "春季第3日发任务。",
        ]:
            with self.subTest(quote=quote):
                self.assertFalse(issues(quote, season="Spring", day=7))
