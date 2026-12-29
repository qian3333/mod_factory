import tempfile
import unittest
from pathlib import Path

from mod_factory.intent import check_intent
from mod_factory.modules import MODULES
from mod_factory.project_worker import Planner
from mod_factory.relations import duplicate_goals
from mod_factory.runner import Run, interpret, read_json
from tests.test_gameplay_conditions import goal
from tests.test_wiki import Provider


def intent(*goals):
    return {"goals": list(goals), "requirements": [], "preferences": [], "settings": [], "prices": []}


class DuplicateGoals(unittest.TestCase):
    def test_same_catchable_fish_requires_one_owner_in_either_order(self):
        for name in ("「暮光鲈」", "“暮光鲈”"):
            request = f"添加{name}，让玩家在海滩能钓到。"
            product = dict(goal(request, "item"), meaning=f"登记{name}的图标和出货价。")
            species = dict(goal(request, "fish"), meaning=f"添加海滩能钓到的{name}。")
            for pair in ((product, species), (species, product)):
                with self.subTest(name=name, first=pair[0]["module"]):
                    errors = check_intent(intent(*pair), request, MODULES)
                    self.assertEqual(len(errors), 1)
                    for token in (name, "item", "fish"):
                        self.assertIn(token, errors[0])
            self.assertEqual(check_intent(intent(species), request, MODULES), [])

    def test_two_distinct_fish_can_be_purchased_or_caught(self):
        catch = "新增可在海滩钓到的「暮光鲈」。"
        for first, quote in (("item", "新增仅出售的鱼类物品「晚霞鱼」。"), ("fish", "新增能在湖里钓到的「晚霞鱼」。")):
            with self.subTest(first=first):
                result = intent(goal(quote, first), goal(catch, "fish"))
                self.assertEqual(check_intent(result, quote + catch, MODULES), [])

    def test_reusing_another_fish_icon_does_not_merge_two_fish(self):
        sale = "只出售「晚霞鱼」。"
        catch = "新增可钓的「暮光鲈」，图标沿用「晚霞鱼」。"
        result = intent(goal(sale, "item"), goal(catch, "fish"))
        self.assertEqual(check_intent(result, sale + catch, MODULES), [])

    def test_same_fish_with_separate_shop_is_valid(self):
        request = "让「晚霞鱼」既能钓到又能在威利的店里购买。"
        result = intent(goal(request, "fish"), goal(request, "shop"))
        result["relations"] = [{"consumer": "g2", "producer": "g1", "field": "item_id", "quote": request}]
        self.assertEqual(check_intent(result, request, MODULES), [])

    def test_exclusions_and_names_invented_only_in_meaning_do_not_count(self):
        for kind in ("exclude", "unsupported", "clarify"):
            request = "新增鱼类物品「晚霞鱼」，不需要钓到。"
            result = intent(goal(request, "item"), goal(request, "fish", kind))
            self.assertEqual(check_intent(result, request, MODULES), [])
        request = "一种商店鱼，一种可钓鱼。"
        goals = [dict(goal(request, m), meaning="「新鱼」") for m in ("item", "fish")]
        self.assertEqual(duplicate_goals(goals, request), [])

    def test_same_quest_letter_is_rejected_then_repaired_before_planning(self):
        timing = "春季第 4 天睡觉后寄出任务信，让玩家第 5 天早上读信接任务。"
        request = "给罗宾做一项石头交付委托。" + timing
        duplicate = intent(goal(timing, "mail"), goal(request, "quest"))
        corrected = intent(goal(request, "quest"))
        provider = Provider(duplicate, corrected)
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(Path(tmp), provider, 1, Planner)
            result = interpret(run, request, MODULES, {}, run.path)
            self.assertEqual(len(provider.calls), 2)
            first = read_json(run.path / "calls" / "001.json")
            self.assertEqual(len(first["issues"]), 1)
            self.assertIn("quest", first["issues"][0])
            self.assertEqual(result, corrected)
            self.assertEqual(read_json(run.path / "intent.json"), corrected)

    def test_task_letter_markers_are_checked_separately(self):
        for quote in ("春季寄出任务信。", "让玩家读信接任务。"):
            with self.subTest(quote=quote):
                request = "给罗宾做一项交付委托。" + quote
                result = intent(goal(request, "quest"), goal(quote, "mail"))
                errors = check_intent(result, request, MODULES)
                self.assertEqual(len(errors), 1)
                self.assertIn("quest", errors[0])

    def test_independent_letter_on_same_day_is_valid(self):
        task = "做一项罗宾的交付委托，春季第 4 天寄出任务信。"
        note = "当天另寄一封独立的节日问候信。"
        for quote in (task, task + note):
            with self.subTest(quote=quote):
                result = intent(goal(quote, "quest"), goal(note, "mail"))
                self.assertEqual(check_intent(result, task + note, MODULES), [])

    def test_independent_letter_can_refer_to_a_quest_letter(self):
        note = "另寄一封与任务信同日送达的独立问候信。"
        request = "给罗宾新增交付委托。" + note
        result = intent(goal(request, "quest"), goal(note, "mail"))
        self.assertEqual(check_intent(result, request, MODULES), [])

    def test_malformed_goals_report_schema_errors_before_duplicate_check(self):
        request = "添加「暮光鲈」。"
        result = intent(dict(goal(request, "item"), meaning=None), goal(request, "fish"))
        errors = check_intent(result, request, MODULES)
        self.assertEqual(len(errors), 1)
        self.assertIn("meaning", errors[0])
