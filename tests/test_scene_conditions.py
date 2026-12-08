import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from mod_factory import gameplay_conditions as conditions
from mod_factory.content import identity
from mod_factory.modules import MODULES
from mod_factory.project_worker import plan_project
from mod_factory.runner import Run, RunError, build, read_json
from tests.test_gameplay_conditions import goal, row, task
from tests.test_wiki import Provider


MEETING = "潘妮和威利在山区碰面。"
ONCE = "剧情只触发一次。"
OPENING = "潘妮先说「在海滩见。」"
REPLY = "威利也要开口。"
BRIEF = MEETING + ONCE + OPENING + "，" + REPLY


def rule(kind, quote, **expected):
    return {"kind": kind, "module": "event", "subject": None, "quote": quote, "expected": expected}


VENUE = rule("event_location", MEETING, location="Mountain")
VISITS = rule("event_repeat", ONCE, mode="once")
CAST = rule("event_cast", MEETING, actors=["Penny", "Willy"], mode="includes")
FIRST = rule("event_speech", OPENING, actor="Penny", position="first", text="在海滩见。")
OTHER = rule("event_speech", REPLY, actor="Willy")
CHECKS = [VENUE, VISITS, CAST, FIRST, OTHER]


def meeting():
    return task("meeting", "event", "山间约会", [BRIEF], location="Mountain", x=3, y=6,
                line="在海滩见。", guest="Penny", guest_x=4, guest_y=6,
                cast=[{"alias": "host", "npc": "Willy", "x": 5, "y": 6, "facing": 1}],
                steps=[{"kind": "pause", "ms": 200}, {"kind": "say", "text": "在海滩见。"},
                       {"kind": "say", "actor": "host", "text": "我会准时到。"}])


def outcomes(checks, spec, *, others=(), module="event"):
    goals = [{"id": "g1", **goal(BRIEF, module)}]
    bound = [{**r, "goal": "g1", "module": module} for r in checks]
    targets = [conditions.Target("meeting", module, spec, {"g1"}), *others]
    return conditions.evaluate(bound, targets, goals, set())


def issues(checks, brief=BRIEF, notes=()):
    return conditions.check_extraction({"goals": [row("g1", checks, notes)]}, [{"id": "g1", **goal(brief, "event")}],
                                       brief, conditions.optional_fields(MODULES))


class SceneConditionTests(unittest.TestCase):
    def test_source_checks_reject_omissions_swapped_roles_and_shortened_lines(self):
        self.assertEqual(issues(CHECKS), [])
        for n in range(len(CHECKS)):
            with self.subTest(missing=CHECKS[n]["kind"]):
                self.assertTrue(issues(CHECKS[:n] + CHECKS[n + 1:]))
        mutations = [(0, {"location": "Beach"}), (1, {"mode": "repeatable"}),
                     (2, {"mode": "includes", "actors": ["Penny"]}),
                     (3, {"actor": "Willy", "position": "first", "text": "在海滩见。"}),
                     (3, {"actor": "Penny", "position": "first", "text": "在海滩见"}),
                     (4, {"actor": "Penny"})]
        for index, expected in mutations:
            with self.subTest(expected=expected):
                altered = [*CHECKS]
                altered[index] = {**altered[index], "expected": expected}
                self.assertTrue(issues(altered))
        separately = [*CHECKS[:3], rule("event_speech", OPENING, actor="Penny", position="first"),
                      rule("event_speech", OPENING, actor="Penny", text="在海滩见。"), OTHER]
        self.assertTrue(issues(separately))
        # 对白里的地点、禁止项或好感点不产生另外的玩法约束。
        quote = "威利说「不要在海滩等，我有两心了。」"
        self.assertEqual(issues([rule("event_speech", quote, actor="Willy", text="不要在海滩等，我有两心了。")], quote), [])
        background = "威利平时在海边钓鱼。这场事件发生在山区。旁白写「不要在镇上见面」。"
        self.assertEqual(issues([rule("event_location", "这场事件发生在山区", location="Mountain")], background), [])
        for background in ("旁白先说「收工了。」", "散场后，威利说「收工了。」"):
            self.assertEqual(issues([], background), [])
            self.assertTrue(issues([rule("event_speech", background, actor="Willy", text="收工了。")], background))

    def test_requirements_with_an_ambiguous_speaker_remain_unverified(self):
        quote = "她先开口。"
        self.assertTrue(issues([], quote))
        self.assertEqual(issues([], quote, [{"quote": quote, "reason": "原文没有指明她是哪位角色。"}]), [])
        multiple = "三人各自发言。"
        speeches = [rule("event_speech", multiple, actor=a) for a in ("Penny", "Willy", "Robin")]
        self.assertTrue(issues(speeches[:1] * 3, multiple))
        self.assertEqual(issues(speeches, multiple), [])

    def test_plan_mutations_are_detected_against_the_correct_task(self):
        spec = meeting()["spec"]
        self.assertEqual([r["status"] for r in outcomes(CHECKS, spec)], ["passed"] * 5)
        bad_plans = [(0, {**spec, "location": "Town"}), (1, {**spec, "cooldown_days": 3}),
                     (2, {**spec, "cast": [{**spec["cast"][0], "npc": "Robin"}]}),
                     (3, {**spec, "steps": list(reversed(spec["steps"]))}),
                     (3, {**spec, "steps": [spec["steps"][1] | {"text": "在海滩见！"}, spec["steps"][2]]}),
                     (4, {**spec, "steps": [spec["steps"][1], {"kind": "message", "text": "威利：我会准时到。"}]})]
        for index, altered in bad_plans:
            with self.subTest(index=index, altered=altered):
                actual = outcomes([CHECKS[index]], altered)[0]
                self.assertEqual((actual["status"], actual["task"]), ("failed", "meeting"))
                self.assertIn(CHECKS[index]["quote"], actual["issue"])
                self.assertIn("actual", actual)
        extra = {**spec, "cast": [*spec["cast"], {"alias": "third", "npc": "Robin", "x": 8, "y": 5, "facing": 1}]}
        self.assertEqual(outcomes([CAST], extra)[0]["status"], "passed")
        exact = {**CAST, "expected": {**CAST["expected"], "mode": "exact"}}
        self.assertEqual(outcomes([exact], spec)[0]["status"], "passed")
        self.assertIn("Robin", outcomes([exact], extra)[0]["issue"])
        self.assertEqual(outcomes([rule("event_repeat", ONCE, mode="repeatable")], {**spec, "cooldown_days": 1})[0]["status"], "passed")

    def test_exclusions_are_separate_from_presence_and_dialogue(self):
        quote = "威利不要开口。"
        silent = rule("event_speech", quote, actor="Willy", mode="silent")
        self.assertEqual(issues([silent], quote), [])
        directed = "不要让威利开口。"
        self.assertEqual(issues([{**silent, "quote": directed}], directed), [])
        spec = meeting()["spec"]
        self.assertEqual(outcomes([CAST, silent], spec)[1]["status"], "failed")
        quiet = {**spec, "steps": spec["steps"][:2]}
        self.assertEqual([r["status"] for r in outcomes([CAST, silent], quiet)], ["passed", "passed"])
        excludes = rule("event_cast", "禁止罗宾出场。", actors=["Robin"], mode="excludes")
        self.assertEqual(issues([excludes], excludes["quote"]), [])
        self.assertEqual(outcomes([excludes], spec)[0]["status"], "passed")
        self.assertTrue(issues([rule("event_cast", "只有潘妮和威利出场。", actors=["Penny", "Willy"], mode="includes")],
                               "只有潘妮和威利出场。"))
        only = "只有潘妮和威利出场。"
        self.assertTrue(issues([rule("event_cast", only, actors=["Penny", "Willy", "Robin"], mode="exact")], only))
        self.assertEqual(issues([rule("event_cast", only, actors=["Willy", "Penny"], mode="exact")], only), [])
        present = "潘妮和威利碰面。"
        self.assertTrue(issues([rule("event_cast", present, actors=["Penny", "Willy"], mode="excludes")], present))

    def test_direct_choice_name_and_spoken_line_stay_together(self):
        yes = "选择『帮忙』后，潘妮先说『明天见。』。"
        no = "选择『改天』，威利发言。"
        selected = rule("event_speech", yes, actor="Penny", position="first", text="明天见。", branch="帮忙")
        declined = rule("event_speech", no, actor="Willy", branch="改天")
        self.assertEqual(issues([selected, declined], yes + no), [])
        for wrong in ("改天", None):
            expected = {**selected["expected"], "branch": wrong}
            if wrong is None:
                del expected["branch"]
            self.assertTrue(issues([{**selected, "expected": expected}, declined], yes + no))

    def test_branch_dialogue_cannot_be_satisfied_by_another_choice_or_next_day_response(self):
        spec = meeting()["spec"]
        branch = rule("event_speech", "选择帮忙时威利发言", actor="Willy", text="我会准时到。", branch="帮忙", position="first")
        yes = {"label": "帮忙", "outcome": "yes", "steps": [spec["steps"][2]]}
        no = {"label": "改天", "outcome": "no", "steps": [{"kind": "message", "text": "我会准时到。"}],
              "topic_days": 1, "reactions": [{"actor": "host", "line": "我会准时到。"}]}
        split = {**spec, "steps": [spec["steps"][1]], "question": "怎么决定？", "branches": [yes, no]}
        self.assertEqual(outcomes([branch], split)[0]["status"], "passed")
        self.assertIn("改天", outcomes([OTHER], split)[0]["issue"])
        self.assertIn("改天", outcomes([{**branch, "expected": {**branch["expected"], "branch": "改天"}}], split)[0]["issue"])
        self.assertEqual(outcomes([FIRST], split)[0]["status"], "passed")
        self.assertIn("缺少", outcomes([{**branch, "expected": {**branch["expected"], "branch": "另一个"}}], split)[0]["issue"])
        no_opening = {**split, "steps": [], "branches": [yes, {**no, "steps": [spec["steps"][1]]}]}
        self.assertIn("帮忙", outcomes([FIRST], no_opening)[0]["issue"])

    def test_project_names_resolve_to_the_compiled_map_and_actor_ids(self):
        npc = conditions.Target("cedar", "npc", {"name": "阿岚"}, {"g2"}, game_id="Demo.Scene_npc_cedar")
        place = conditions.Target("hut", "map", {"name": "望月屋"}, {"g3"}, game_id="Demo.Scene_map_hut")
        spec = meeting()["spec"]
        spec.update(location=place.game_id, guest=npc.game_id)
        checks = [rule("event_location", "望月屋", location="望月屋"),
                  rule("event_cast", "阿岚和威利", actors=["阿岚", "Willy"], mode="exact"),
                  rule("event_speech", "阿岚先开口", actor="阿岚", position="first")]
        self.assertEqual([r["status"] for r in outcomes(checks, spec, others=[npc, place])], ["passed"] * 3)
        self.assertIn("唯一", outcomes(checks, spec, others=[npc, place, npc])[1]["issue"])
        self.assertIn("唯一", outcomes(checks, spec, others=[npc])[0]["issue"])
        different = conditions.Target("another", "event", {**spec, "location": "Town"}, {"g9"})
        self.assertEqual(outcomes([VENUE], spec, others=[different])[0]["task"], "meeting")

    def test_single_module_repairs_before_packaging_and_preserves_actual_commands(self):
        with tempfile.TemporaryDirectory() as base, patch.dict(os.environ, {"MOD_FACTORY_WIKI_DIR": str(Path(base) / "empty")}):
            for module_key in ("event", "festival"):
                with self.subTest(module=module_key):
                    module = MODULES[module_key]
                    spec = {**module.example, **meeting()["spec"]}
                    request = {"goals": [goal(BRIEF, module_key)], "prices": [], "preferences": [], "requirements": []}
                    extracted = {"goals": [row("g1", [{**r, "module": module_key} for r in CHECKS])]}
                    bad = {**spec, "location": "Town", "steps": spec["steps"][1:][::-1]}
                    provider = Provider(request, extracted, {"status": "ready", module_key: bad}, {"status": "ready", module_key: spec})
                    run = Run(Path(base), provider, 1, module)
                    result = build(run, BRIEF, identity(module, "Demo.Dialogue", "Demo", "0.1.0"), "none", {})
                    self.assertEqual(result["status"], "built", result.get("message"))
                    attempts = read_json(run.path / "conditions.json")["attempts"]
                    self.assertEqual([a["status"] for a in attempts], ["failed", "passed"])
                    self.assertEqual({r["kind"] for r in attempts[0]["results"] if r["status"] == "failed"}, {"event_location", "event_speech"})
                    with ZipFile(run.path / result["zip"]) as archive:
                        changes = json.loads(archive.read("[CP] Demo.Dialogue/content.json"))["Changes"]
                    patch_event, = [c for c in changes if c["Target"].startswith("Data/Events/")]
                    self.assertEqual(patch_event["Target"], "Data/Events/Mountain")
                    script, = patch_event["Entries"].values()
                    self.assertLess(script.index('speak Penny "在海滩见。"'), script.index("speak Willy"))
                    self.assertNotIn("eventSeen", script)

    def test_exhausted_project_repair_never_accepts_the_wrong_scene(self):
        with tempfile.TemporaryDirectory() as base, patch.dict(os.environ, {"MOD_FACTORY_WIKI_DIR": str(Path(base) / "empty")}):
            directory = Path(base)
            candidate = {"tasks": [meeting()], "uncovered": []}
            candidate["tasks"][0]["spec"]["steps"][1]["kind"] = "message"
            request = {"goals": [goal(BRIEF, "event")], "prices": [], "preferences": [], "requirements": []}
            provider = Provider(request, {"goals": [row("g1", CHECKS)]}, candidate)
            with self.assertRaisesRegex(RunError, "meeting"):
                plan_project({"request": BRIEF, "mod_id": "Demo.Scene", "assets": {}, "retries": 0}, directory, provider)
            report = read_json(directory / "conditions.json")
            failed, = [r for r in report["attempts"][0]["results"] if r["status"] == "failed"]
            self.assertEqual((report["status"], failed["kind"], failed["expected"]["text"]), ("failed", "event_speech", "在海滩见。"))
            self.assertFalse(list(directory.rglob("*.zip")))
