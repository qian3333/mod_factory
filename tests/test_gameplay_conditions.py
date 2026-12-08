import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mod_factory import gameplay_conditions as conditions
from mod_factory.content import identity
from mod_factory.guidance import for_task
from mod_factory.modules import MODULES
from mod_factory.project_worker import plan_project
from mod_factory.runner import ROOT, Run, RunError, build, read_json, sha256
from tests.test_wiki import Provider


def goal(quote, module="npc", kind="implement"):
    return {"quote": quote, "meaning": quote, "kind": kind, "module": module, "query": "",
            "skills": [{"id": MODULES[module].CORE_SKILLS[0], "reason": "处理该目标。"}] if kind == "implement" else []}


def rule(kind, quote, subject, **expected):
    return {"kind": kind, "module": "event" if kind == "event_hearts" else "npc", "quote": quote,
            "subject": subject, "expected": expected}


def row(key, checks=(), notes=()):
    return {"goal": key, "checks": list(checks), "unverified": list(notes)}


WET = "姐姐小禾雨天去海滩。"
USUAL = "妹妹小麦雨天照平日行动。"
GIFTS = "两人都不要新增送礼。"
SCENE = "与威利达到两心后触发会面。"
OLDER = rule("npc_rain", WET, "小禾", mode="visit", location="Beach")
YOUNGER = rule("npc_rain", USUAL, "小麦", mode="usual", location=None)
LIMIT = rule("event_hearts", SCENE, None, friend="Willy", hearts=2)
NO_GIFTS = [rule("forbid_field", GIFTS, name, field="gifts", mode="preserve") for name in ("小禾", "小麦")]
INTENT = {"goals": [goal(WET), goal(USUAL), goal(GIFTS, kind="exclude"), goal(SCENE, "event")],
          "requirements": [], "preferences": [], "prices": [], "settings": []}
REPLY = {"goals": [row("g1", [OLDER]), row("g2", [YOUNGER]), row("g3", NO_GIFTS), row("g4", [LIMIT])]}


def task(key, module, name, quotes, **spec):
    return {"id": key, "module": module, "goals": quotes, "depends_on": [],
            "spec": {"name": name, "description": "独立测试内容。", **MODULES[module].example, **spec},
            "assets": {k: key + "_" + k for k in MODULES[module].ASSETS}}


def twins_plan():
    beach = [{"key": "default", "stops": [{"time": 610, "location": "BusStop", "x": 20, "y": 5, "facing": 2}]},
             {"key": "rain", "stops": [{"time": 700, "location": "Beach", "x": 13, "y": 39, "facing": 2}]}]
    return {"tasks": [task("older", "npc", "小禾", [WET, GIFTS], home_x=20, routes=beach),
                      task("younger", "npc", "小麦", [USUAL], home_x=22),
                      task("meeting", "event", "会面", [SCENE], friend="Willy", hearts=2)], "uncovered": []}


class GameplayConditionTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"MOD_FACTORY_WIKI_DIR": str(self.directory / "no-index")}))
        self.job = {"request": WET + USUAL + GIFTS + SCENE, "mod_id": "Demo.Twins", "assets": {}, "retries": 1}

    def test_goals_values_and_types_cannot_hide_behind_an_unrelated_rule(self):
        fields = conditions.optional_fields(MODULES)
        quote = "小禾雨天留在家，不要新增送礼。"
        goals = [{"id": "g1", **goal(quote)}]
        rain = rule("npc_rain", quote, "小禾", mode="stay", location="home")
        gifts = rule("forbid_field", quote, "小禾", field="gifts", mode="absent")
        for checks in ([rain], [gifts], [dict(gifts, subject="第三人")], [dict(rain, quote="雨天下雪")]):
            with self.subTest(checks=checks):
                self.assertTrue(conditions.check_extraction({"goals": [row("g1", checks)]}, goals, quote, fields))
        self.assertEqual(conditions.check_extraction({"goals": [row("g1", [rain, gifts])]}, goals, quote, fields), [])
        event_goal = [{"id": "g1", **goal(SCENE, "event")}]
        for expected in ({"friend": "Willy", "hearts": 4}, {"friend": "Robin", "hearts": 2},
                         {"friend": "Willy", "hearts": True}):
            self.assertTrue(conditions.check_extraction({"goals": [row("g1", [dict(LIMIT, expected=expected)])]},
                                                        event_goal, SCENE, fields))
        self.assertTrue(conditions.check_extraction({"goals": []}, event_goal, SCENE, fields))

    def test_project_rejects_three_structurally_valid_mutations_before_dispatch(self):
        right = twins_plan()
        wrong = copy.deepcopy(right)
        older, younger, meeting = [t["spec"] for t in wrong["tasks"]]
        older["gifts"] = []
        younger["routes"] = older["routes"]
        meeting["hearts"] = 4
        provider = Provider(INTENT, REPLY, wrong, right)
        self.assertEqual(plan_project(self.job, self.directory, provider), right)
        self.assertEqual(len(provider.calls), 4)
        self.assertNotIn("gameplay_conditions", provider.calls[1][1])
        self.assertNotIn("tasks", provider.calls[1][1])
        self.assertEqual(provider.calls[2][1]["gameplay_conditions"]["checks"][-1]["expected"]["hearts"], 2)
        self.assertEqual(len(provider.calls[3][1]["issues"]), 3)
        audit = read_json(self.directory / "conditions.json")
        bad, good = audit["attempts"]
        self.assertEqual((bad["status"], good["status"], audit["status"]), ("failed", "passed", "passed"))
        failed = {r["task"]: r for r in bad["results"] if r["status"] == "failed"}
        self.assertEqual(set(failed), {"meeting", "older", "younger"})
        self.assertEqual(failed["meeting"]["actual"], {"friend": "Willy", "hearts": 4})
        self.assertEqual(failed["meeting"]["quote"], SCENE)
        self.assertIn("Beach", failed["younger"]["actual"]["rain"])
        self.assertTrue(failed["older"]["actual"]["present"])
        saved = read_json(self.directory / "wiki.json")
        younger_evidence = for_task(saved, "npc", [USUAL], task_key="younger")
        self.assertEqual({r["task"] for r in younger_evidence["gameplay_conditions"]["results"]}, {"younger"})
        self.assertTrue(any(r["goal"] == "g3" for r in younger_evidence["gameplay_conditions"]["results"]))

    def test_invalid_extraction_stops_before_any_plan(self):
        wrong = copy.deepcopy(REPLY)
        wrong["goals"][-1]["checks"][0]["expected"]["hearts"] = 4
        provider = Provider(INTENT, wrong, wrong)
        with self.assertRaisesRegex(RunError, "gameplay-conditions"):
            plan_project(self.job, self.directory, provider)
        self.assertEqual(len(provider.calls), 3)
        audit = read_json(self.directory / "conditions.json")
        self.assertEqual((audit["status"], audit["attempts"]), ("extraction_failed", []))

    def test_single_event_repairs_hearts_and_retains_unverified_delivery(self):
        request = SCENE + "威利的语气随玩家上一句的情绪变化。"
        note = {"quote": "威利的语气随玩家上一句的情绪变化。", "reason": "现有演出步骤无法核对实时变化的语气。"}
        event = task("meeting", "event", "会面", [request], friend="Willy", hearts=2)["spec"]
        provider = Provider({**INTENT, "goals": [goal(request, "event")]}, {"goals": [row("g1", [LIMIT], [note])]},
                            {"status": "ready", "event": {**event, "hearts": 4}}, {"status": "ready", "event": event})
        module = MODULES["event"]
        run = Run(self.directory, provider, 1, module)
        result = build(run, request, identity(module, "Demo.Meeting", "Demo", "0.1.0"), "placeholder", {})
        self.assertEqual(result["status"], "built", result.get("message"))
        self.assertEqual(result["gameplay_conditions"]["status"], "partial")
        self.assertEqual(result["gameplay_conditions"]["unverified"][0]["quote"], note["quote"])
        self.assertTrue((run.path / result["zip"]).is_file())
        self.assertEqual([a["status"] for a in read_json(run.path / "conditions.json")["attempts"]], ["failed", "partial"])

    def test_uncovered_exclusions_and_unrelated_characters(self):
        defs = [dict(id="g1", **goal(GIFTS, kind="exclude")), dict(id="g2", **goal(SCENE, "event"))]
        npc = lambda key, name: conditions.Target(key, "npc", {"name": name, "gifts": []}, set())
        checks = [dict(r, goal="g1") for r in NO_GIFTS] + [dict(LIMIT, goal="g2")]
        result = conditions.evaluate(checks, [npc("older", "小禾"), npc("third", "其他人")], defs, {"g2"})
        self.assertEqual([(r["task"], r["status"]) for r in result],
                         [("older", "failed"), (None, "no_target"), (None, "uncovered")])
        ban = {"goal": "g1", "kind": "forbid_module", "module": "mail", "subject": "*", "quote": "不要新建信件", "expected": {}}
        target = conditions.Target("letter", "mail", {"name": "来信"}, set())
        self.assertEqual(conditions.evaluate([ban], [], defs, set())[0]["status"], "no_target")
        self.assertEqual(conditions.evaluate([ban], [target], defs, set())[0]["status"], "failed")

    def test_single_entrypoint_can_verify_an_excluded_foreign_module(self):
        quote = "这次不要新增委托。"
        goals = [{"id": "g1", **goal(quote, None, "exclude")}]
        forbid = {"kind": "forbid_module", "module": "quest", "subject": "*", "quote": quote, "expected": {}}
        fields = conditions.optional_fields({"item": MODULES["item"]})
        extracted = {"goals": [row("g1", [forbid])]}
        self.assertEqual(conditions.check_extraction(extracted, goals, quote, fields, MODULES), [])
        result = conditions.evaluate([dict(forbid, goal="g1")], [], goals, set())
        self.assertEqual(result[0]["status"], "no_target")
        extracted["goals"][0]["checks"][0] = dict(forbid, module="unknown")
        self.assertTrue(conditions.check_extraction(extracted, goals, quote, fields, MODULES))

    def test_unqualified_revision_exclusion_applies_to_selected_entry(self):
        quote = "保留原来的丢弃设置。"
        defs = [{"id": "g1", **goal(quote, "item", "exclude")}]
        check = {"kind": "forbid_field", "module": "item", "goal": "g1", "quote": quote, "subject": None,
                 "expected": {"field": "trashable", "mode": "preserve"}}
        targets = [conditions.Target(k, "item", {"name": k, "trashable": False}, set(), {"trashable": v})
                   for k, v in (("a", False), ("b", True))]
        for selected, status in (("a", "passed"), ("b", "failed")):
            result = conditions.evaluate([check], targets, defs, set(), selected=selected)
            self.assertEqual([(r["task"], r["status"]) for r in result], [(selected, status)])

    def test_exclusive_rain_change_protects_only_the_named_group(self):
        quote = "只有姐姐雨天改去海滩。"
        check = {**OLDER, "expected": {**OLDER["expected"], "unchanged_group": "twins"}, "quote": quote, "goal": "g1"}
        defs = [{"id": "g1", **goal(quote)}]
        older, younger = [t["spec"] for t in twins_plan()["tasks"][:2]]
        targets = [conditions.Target("older", "npc", older, {"g1"}),
                   conditions.Target("younger", "npc", {**younger, "routes": older["routes"]}, set()),
                   conditions.Target("friend", "npc", {**older, "name": "好友"}, set())]
        groups = [{"kind": "twins", "members": ["older", "younger"]}, {"kind": "friends", "members": ["older", "friend"]}]
        result = conditions.evaluate([check], targets, defs, set(), groups)
        self.assertEqual([(r["task"], r["status"]) for r in result], [("older", "passed"), ("younger", "failed")])
        self.assertIn("twins", conditions.evaluate([check], targets, defs, set())[1]["issue"])

    def test_resolves_project_character_name_to_event_friend_id(self):
        quote = "和小禾达到两心后看电影。"
        check = rule("event_hearts", quote, None, friend="小禾", hearts=2) | {"goal": "g1"}
        defs = [{"id": "g1", **goal(quote, "event")}]
        npc = conditions.Target("older", "npc", {"name": "小禾"}, set(), game_id="Demo.Twins_Character_older")
        event = conditions.Target("meeting", "event", {"name": "电影", "friend": npc.game_id, "hearts": 2}, {"g1"})
        self.assertEqual(conditions.evaluate([check], [npc, event], defs, set())[0]["status"], "passed")
        self.assertEqual(conditions.evaluate([check], [event], defs, set())[0]["status"], "failed")

    def test_uploaded_map_rejects_bad_arrival_and_consumer_tiles_during_planning(self):
        first, second = "从镇上走进一间小屋。", "点击屋里的墙面查看记录。"
        source = (ROOT / "examples/playtests/assets/tide-room.tmx").read_bytes()
        store = self.directory / "assets"
        store.mkdir()
        (store / sha256(source)).write_bytes(source)
        job = {**self.job, "request": first + second, "root": str(self.directory), "assets": {"room_map": sha256(source)}}
        intent = {**INTENT, "goals": [goal(first, "map"), goal(second, "interaction")]}
        room = task("room", "map", "小屋", [first], arrive_x=3, arrive_y=5, exit_x=3, exit_y=6)
        notice = task("notice", "interaction", "墙面记录", [second], location={"from": "room"}, x=2, y=2)
        correct = {"tasks": [room, notice], "uncovered": []}
        wrong = copy.deepcopy(correct)
        wrong["tasks"][0]["spec"].update(arrive_x=2, arrive_y=2)
        wrong["tasks"][1]["spec"].update(x=3, y=4)
        provider = Provider(intent, wrong, correct)
        self.assertEqual(plan_project(job, self.directory, provider), correct)
        self.assertEqual(provider.calls[1][1]["map_tiles"]["room_map"]["width"], 12)
        self.assertIn("room", " ".join(provider.calls[2][1]["issues"]))
        self.assertIn("notice", " ".join(provider.calls[2][1]["issues"]))
