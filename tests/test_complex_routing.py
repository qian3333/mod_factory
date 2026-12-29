"""检查共用引句、事件提问、后续任务和矿洞刷怪点的归属。"""
import unittest
from types import SimpleNamespace

from mod_factory.gameplay_conditions import Target, check_extraction, optional_fields
from mod_factory.intent import check_intent
from mod_factory.modules import MODULES
from mod_factory.project_story import npc_request_issues
from mod_factory.project_plan import normalize_project_plan
from mod_factory.setting_sources import build_report, routed_facts
from tests.test_gameplay_conditions import goal, row


HOME = "她们住在公交站，阿澜站在（22，5），阿潮站在（21，5）。"
QUESTION = "威利问玩家要不要一起补网。"
FIRST = "次日早晨收到「补网线」委托，给威利送2份纤维，奖励40金。"
NEXT = "完成后立即接到「查看水位」，到达山区奖励30金。"
CAVE = "新建一间名叫「潮石洞」的矿洞。入口在小镇 (29,67)，洞内出口 (3,6)。"
SKELETON = "在洞内 (8,3) 生成一只骷髅，生命值45，伤害7。"
REWARD = "只在这个矿洞首次击败骷髅时奖励100金。"
BAT = "在同一矿洞的 (5,4) 再生成一只蝙蝠，生命值25，伤害3，击败蝙蝠不触发这份奖励。"


def intent(*goals, settings=(), links=()):
    return {"goals": list(goals), "requirements": [], "preferences": [], "prices": [],
            "settings": list(settings), "relations": list(links)}


class ComplexRoutingTests(unittest.TestCase):
    def test_sisters_and_named_gifts_do_not_leak_to_the_other_npc(self):
        text = "新增双胞胎姐妹阿澜和阿潮。阿澜最爱紫水晶，讨厌煤炭。阿潮最爱煤炭，讨厌紫水晶。"
        group = [{"kind": "twins", "members": ["alan", "chao"]}]
        people = [SimpleNamespace(key=k, module=MODULES["npc"],
                  spec={"name": name, "gender": "Female", "gifts": [
                      {"item_id": one, "taste": "love"}, {"item_id": two, "taste": "dislike"}]})
                  for k, name, one, two in (("alan", "阿澜", "66", "382"), ("chao", "阿潮", "382", "66"))]
        self.assertEqual(npc_request_issues(people, group, text), [])
        people[0].spec.pop("gender")
        people[1].spec["gifts"][1]["taste"] = "hate"
        messages = npc_request_issues(people, group, text)
        self.assertEqual(len(messages), 2)
        self.assertIn("阿潮讨厌紫水晶", messages[1])
        self.assertFalse(npc_request_issues(people, group, "对话为「阿澜最爱煤炭」。"))

    def test_model_spring_route_does_not_override_other_seasons(self):
        spec = {"routes": [{"key": "default"}, {"key": "spring_Mon"}]}
        proposal = {"tasks": [dict(id="alan", module="npc", spec=spec)]}
        normalize_project_plan(proposal, {"goals": []})
        self.assertEqual(spec["spring_fallback"], "season_only")
        spec["spring_fallback"] = "vanilla"
        normalize_project_plan(proposal, {"goals": []})
        self.assertEqual(spec["spring_fallback"], "vanilla")

    def test_game_name_prefix_keeps_all_player_constraints(self):
        text = "给星露谷新增双胞胎姐妹。"
        proposal = intent(goal("新增双胞胎姐妹。"))
        self.assertFalse(check_intent(proposal, text, MODULES))
        self.assertEqual(proposal["goals"][0]["quote"], text)
        self.assertTrue(check_intent(intent(goal("新增双胞胎姐妹。")), "不要新增双胞胎姐妹。", MODULES))

    def test_two_goals_with_the_same_home_sentence_keep_distinct_tiles(self):
        text = "给星露谷新增双胞胎姐妹阿澜和阿潮，生日都是夏季17日。" + HOME + "阿澜平日去海滩（13，39）。"
        facts = [{"goal": key, "field": "home_tile", "quote": HOME, "value": tile}
                 for key, tile in (("g1", [22, 5]), ("g2", [21, 5]))]
        result = intent(goal(text), goal(text), settings=facts)
        self.assertEqual(check_intent(result, text, MODULES), [])
        review = {"goals": [dict(g, id=f"g{i}") for i, g in enumerate(result["goals"], 1)]}
        routed = routed_facts(result, review, enforce=True)
        self.assertEqual([(f["goal"], f["value"]) for f in routed if f["field"] == "home_tile"],
                         [("g1", [22, 5]), ("g2", [21, 5])])
        twins = [Target(name, "npc", dict(name=name, home_x=x, home_y=5, home_location="BusStop",
                                          birth_day=17, birth_season="Summer"), {key})
                 for name, x, key in (("阿澜", 22, "g1"), ("阿潮", 21, "g2"))]
        report, errors = build_report(twins, routed)
        self.assertEqual(errors, [])
        for task in report["tasks"].values():
            self.assertEqual(task["fields"]["home_tile"]["source"], "request")
        twins[0].spec["home_x"], twins[1].spec["home_x"] = 21, 22
        errors = " ".join(build_report(twins, routed)[1])
        for twin in twins:
            self.assertIn(twin.key + ".home_tile", errors)

    def test_named_home_tiles_must_belong_to_the_correct_sibling(self):
        fact = {"goal": "g1", "field": "home_tile", "quote": HOME, "subject": "阿澜", "value": [22, 5]}
        for evidence in (HOME, "阿澜站在（22，5）"):
            result = intent(goal(HOME), settings=[dict(fact, quote=evidence)])
            self.assertEqual(check_intent(result, HOME, MODULES), [])
        for mutation in ({"subject": "阿潮"}, {"value": [21, 5]}, {"quote": "阿潮站在（21，5）"},
                         {"value": [22, 6]}, {"quote": "她们住在公交站"}):
            with self.subTest(mutation=mutation):
                result = intent(goal(HOME), settings=[{**fact, **mutation}])
                self.assertIn("home_tile", " ".join(check_intent(result, HOME, MODULES)))

    def test_shared_home_does_not_absorb_visits_or_another_persons_position(self):
        for text in ("她们住在公交站。阿潮站在（21，5）。", "她们住在公交站，阿潮雨天站在（21，5）。",
                     "她们住在公交站，阿潮周一站在（21，5）。", "她们住在公交站，阿潮9点站在（21，5）。",
                     "她们不住在公交站，阿潮站在（21，5）。", "阿澜住在公交站，阿潮站在（21，5）。"):
            with self.subTest(text=text):
                fact = {"goal": "g1", "field": "home_tile", "quote": text, "subject": "阿潮", "value": [21, 5]}
                self.assertIn("home_tile", " ".join(check_intent(intent(goal(text), settings=[fact]), text, MODULES)))

    def test_birthday_with_shared_subject_and_no_model_day(self):
        text = "她们生日都是夏季17日。"
        fact = {"goal": "g1", "subject": "*", "field": "season", "value": "summer", "quote": text}
        result = intent(goal(text), settings=[fact])
        self.assertEqual(check_intent(result, text, MODULES), [])
        self.assertEqual(fact["field"], "birth_season")
        self.assertEqual(fact["value"], "Summer")
        routed = routed_facts(result, {"goals": [dict(result["goals"][0], id="g1")]}, enforce=True)
        self.assertIn(("birth_day", 17), [(f["field"], f.get("value")) for f in routed])
        wrong = {"goal": "g1", "field": "birth_day", "value": 18, "quote": text}
        self.assertTrue(check_intent(intent(goal(text), settings=[wrong]), text, MODULES))

    def test_quest_after_choice_can_reference_immediately_preceding_choice_only(self):
        start = "选「一起补网」，威利好感加25点。"
        leg = {"consumer": "g2", "field": "after_choice", "producer": "g1", "quote": "选「一起补网」"}
        good = intent(goal(start, "event"), goal(FIRST, "quest"), links=[leg])
        self.assertFalse(check_intent(good, start + FIRST, MODULES))
        other = "选「明天再说」，好感不变。"
        wrong = intent(goal(start + other, "event"), goal(FIRST, "quest"), links=[leg])
        self.assertTrue(check_intent(wrong, start + other + FIRST, MODULES))

    def test_invitation_does_not_hide_a_real_prohibition(self):
        fields = optional_fields(MODULES)
        extraction = {"goals": [row("g1")]}
        for text, forbidden in ((QUESTION, False), ("威利问玩家要不要改天再来。", False),
                                ("不要新增好感奖励。", True), (QUESTION + "不要新增好感奖励。", True)):
            with self.subTest(text=text):
                errors = check_extraction(extraction, [dict(goal(text, "event"), id="g1")], text, fields)
                if forbidden:
                    self.assertIn("不要", " ".join(errors))
                else:
                    self.assertEqual(errors, [])

    def test_successor_can_quote_the_adjacent_completion_clause(self):
        for field in ("next_quest", "next_quests.quest"):
            for start in ("完成后", "完成任务后", "完成此任务后", "完成该任务后"):
                with self.subTest(field=field, start=start):
                    child = NEXT.replace("完成后", start)
                    link = {"consumer": "g1", "producer": "g2", "field": field, "quote": child.split("，")[0]}
                    data = intent(goal(FIRST, "quest"), goal(child, "quest"), links=[link])
                    self.assertEqual(check_intent(data, FIRST + child, MODULES), [])

    def test_adjacent_choice_and_sequential_quest_order(self):
        event = "威利问玩家要不要一起补网。选「一起补网」，威利好感加25点。"
        links = [{"consumer": "g2", "producer": "g1", "field": "after_choice",
                  "quote": "选「一起补网」，威利好感加25点。次日早晨收到「补网线」委托"},
                 {"consumer": "g3", "producer": "g2", "field": "next_quest", "quote": NEXT.split("，")[0]}]
        data = intent(goal(event, "event"), goal(FIRST, "quest"), goal(NEXT, "quest"), links=links)
        self.assertFalse(check_intent(data, event + FIRST + NEXT, MODULES))
        self.assertEqual((links[1]["consumer"], links[1]["producer"]), ("g2", "g3"))

    def test_reward_context_does_not_count_as_a_product_price(self):
        text = "首次击败骷髅奖励100金。"
        data = intent(goal(text, "dungeon"))
        data["prices"] = [{"entry": "g1", "field": "context", "evidence": text, "value": 100}]
        self.assertFalse(check_intent(data, text, MODULES))
        data["prices"][0]["value"] = 300
        self.assertTrue(check_intent(data, text, MODULES))

    def test_successor_exception_requires_adjacency_direction_and_completion(self):
        goals = [goal(FIRST, "quest"), goal(NEXT, "quest")]
        link = {"consumer": "g1", "producer": "g2", "field": "next_quest", "quote": NEXT.split("，")[0]}
        gap = "先完成另一项委托。"
        for text, entries, change in (
            (FIRST + gap + NEXT, [*goals, goal(gap, "quest")], {}),
            (NEXT + FIRST, goals, {}),
            (FIRST + NEXT, goals, {"quote": "到达山区奖励30金"}),
            (FIRST + NEXT, goals, {"quote": "完成后立即接到「另一项任务」"}),
            (FIRST + NEXT, goals, {"producer": "g1"}),
            (FIRST + NEXT, [goals[0], goal(NEXT, "mail")], {}),
            (FIRST + NEXT, [goal(FIRST, "quest"), goal(NEXT, "event")], {"field": "after_event"}),
        ):
            with self.subTest(text=text, change=change, module=entries[1]["module"]):
                data = intent(*entries, links=[{**link, **change}])
                self.assertIn("relations[0]", " ".join(check_intent(data, text, MODULES)))

    def test_dungeon_owns_the_primary_spawn_and_reward_but_not_the_extra_bat(self):
        room = goal(CAVE + SKELETON + REWARD, "dungeon")
        bat = goal(BAT, "enemy")
        request = room["quote"] + BAT
        self.assertEqual(check_intent(intent(room, bat), request, MODULES), [])
        duplicate = goal(SKELETON, "enemy")
        for data in (intent(room, duplicate, bat), intent(duplicate, bat, room)):
            errors = check_intent(data, request, MODULES)
            self.assertEqual(len(errors), 1)
            self.assertIn("dungeon", errors[0])
            self.assertIn("enemy", errors[0])
        quest = "春季第3日提供讨伐一只骷髅的任务，任务奖励另给25金。"
        self.assertEqual(check_intent(intent(room, bat, goal(quest, "quest")), request + quest, MODULES), [])

    def test_kill_without_reward_does_not_claim_the_primary_spawn(self):
        bat = BAT.replace("再生成", "生成")
        request = CAVE + SKELETON + REWARD + bat
        room = goal(request, "dungeon")
        self.assertEqual(check_intent(intent(room, goal(bat, "enemy")), request, MODULES), [])
        errors = check_intent(intent(room, goal(SKELETON, "enemy")), request, MODULES)
        self.assertEqual(len(errors), 1)
        self.assertIn("Skeleton", errors[0])

    def test_multiple_spawns_of_the_same_species_can_have_different_owners(self):
        for spawn, extra in (
            (SKELETON, "在洞内 (5,4) 生成一只骷髅。"),
            (SKELETON, "在洞内 (5,4) 再生成一只骷髅。"),
            ("在洞内 (8,3) 和 ", "(5,4) 各生成一只骷髅。"),
            ("", "在洞内 (8,3) 和 (5,4) 各刷出一只骷髅。"),
            ("", "在洞内生成两只骷髅。"),
            ("", "在洞内生成2只骷髅。"),
            ("", "在洞内生成 2 只骷髅。"),
        ):
            with self.subTest(spawn=spawn, extra=extra):
                request = CAVE + spawn + extra + REWARD
                data = intent(goal(request, "dungeon"), goal(extra, "enemy"))
                self.assertEqual(check_intent(data, request, MODULES), [])
