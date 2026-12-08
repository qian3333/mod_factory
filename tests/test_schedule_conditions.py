import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from mod_factory import gameplay_conditions as gameplay, schedule_conditions as calendar
from mod_factory.content import identity
from mod_factory.modules import MODULES
from mod_factory.modules.npc import npc_schedule
from mod_factory.project_worker import plan_project
from mod_factory.runner import ROOT, Run, RunError, build, read_json
from tests.test_condition_values import npc, route
from tests.test_gameplay_conditions import goal, row, rule, task
from tests.test_wiki import Provider


SPECIAL = "桃子春季周一上午 9:00 出发去公交站。"
NORMAL = "桃子其他平日 10:10 抵达海滩 13,39 面朝左。"
BRIEF = SPECIAL + NORMAL
MONDAY = {"season": "spring", "weekday": "Mon"}
SPECIAL_RULE = rule("npc_schedule", SPECIAL, "桃子", when=MONDAY, mode="visit", location="BusStop", depart=900)
DAILY_RULE = rule("npc_schedule", NORMAL, "桃子", when={}, mode="visit", location="Beach", arrive=1010,
                  tile=[13, 39], facing=3, **{"except": [{"quote": SPECIAL, "when": MONDAY}]})
CHECKS = [SPECIAL_RULE, DAILY_RULE]


def peach():
    return npc(name="桃子", spring_fallback="season_only", routes=[
        {"key": "default", "stops": [{"time": 1010, "timing": "arrive", "location": "Beach", "x": 13, "y": 39, "facing": 3}]},
        {"key": "spring_Mon", "stops": [{"time": 900, "location": "BusStop", "x": 22, "y": 5, "facing": 2}]}])


def issues(checks, request=BRIEF, notes=()):
    return gameplay.check_extraction({"goals": [row("g1", checks, notes)]}, [{"id": "g1", **goal(request)}],
                                     request, gameplay.optional_fields(MODULES))


class ScheduleConditionTests(unittest.TestCase):
    def test_player_does_not_own_coordinates_or_facing_added_to_a_quote(self):
        for extra in ({"tile": [22, 5]}, {"facing": 2}):
            claim = {**SPECIAL_RULE, "expected": {**SPECIAL_RULE["expected"], **extra}}
            self.assertTrue(issues([claim], SPECIAL))
        rain = "桃子雨天留在家里。"
        self.assertTrue(issues([rule("npc_rain", rain, "桃子", mode="stay", location="Saloon")], rain))
        self.assertFalse(issues([rule("npc_rain", rain, "桃子", mode="stay", location="home")], rain))

    def test_selection_uses_supported_game_keys_in_priority_order(self):
        keys = ["default", "spring", "spring_Mon", "Mon", "Mon_6", "summer", "summer_Mon", "summer_Mon_4",
                "summer_Mon_8", "rain", "15", "15_6", "summer_15"]
        def choose(season, day, hearts=0, weather="dry", available=keys):
            return calendar.selected_key(available, calendar.CalendarDay(season, day, hearts, weather))
        self.assertEqual(choose("summer", 1, 7), "summer_Mon_4")
        self.assertEqual(choose("summer", 1, 10), "summer_Mon_8")
        self.assertEqual(choose("summer", 1, 3), "summer_Mon")
        self.assertEqual(choose("fall", 1, 7), "Mon_6")
        self.assertEqual(choose("fall", 1), "Mon")
        self.assertEqual(choose("summer", 2, 10), "summer")
        self.assertEqual(choose("summer", 1, 10, "rain"), "rain")
        self.assertEqual(choose("summer", 15, 10, "rain"), "summer_15")
        self.assertEqual(choose("fall", 15, 10, "rain"), "15_6")
        self.assertEqual(choose("fall", 15, 5, "rain"), "15")
        self.assertEqual(choose("winter", 1, available={"spring_Mon", "spring"}), "spring_Mon")
        self.assertEqual(choose("winter", 1, available={"winter", "spring_Mon", "spring"}), "winter")
        self.assertEqual(choose("winter", 1, available={"spring_Mon_4", "spring"}), "spring")

    def test_exceptions_skip_only_the_players_dates_and_catch_spring_spilling_into_summer(self):
        spec = peach()
        actual, issue = calendar.compare(DAILY_RULE["expected"], spec, {})
        self.assertIsNone(issue)
        self.assertEqual(actual["calendar_cases"], 108 * 11)
        self.assertNotIn("spring_Mon", actual["routes"])
        wrong = {**spec, "spring_fallback": "vanilla"}
        actual, issue = calendar.compare(DAILY_RULE["expected"], wrong, {})
        self.assertEqual((actual["mismatch"]["season"], actual["mismatch"]["weekday"], actual["mismatch"]["key"]),
                         ("summer", "Mon", "spring_Mon"))
        self.assertIn("BusStop", issue)
        added = {**spec, "routes": [*spec["routes"], route("fall", "Forest", day=17)]}
        self.assertEqual(calendar.compare(DAILY_RULE["expected"], added, {})[0]["mismatch"]["key"], "fall_17")

    def test_times_tiles_and_facing_belong_to_the_same_stop_in_both_formats(self):
        expected = DAILY_RULE["expected"]
        current = peach()
        first = current["routes"][0]["stops"][0]
        legacy_point = {"time": 1010, "timing": "arrive", "stop": "Beach 13 39", "facing": 3}
        legacy = npc(home_x=22, home_y=5, daily_route=[legacy_point])
        for spec in (current, legacy):
            self.assertIsNone(calendar.compare(expected, spec, {})[1])
        for changed in ({"timing": "depart"}, {"time": 1000}, {"x": 14}, {"y": 38}, {"facing": 0}):
            with self.subTest(changed=changed):
                stops = [{**first, **changed}, {**first, "location": "Town", "time": 1500}]
                wrong = npc(routes=[{"key": "default", "stops": stops}])
                self.assertIsNotNone(calendar.compare(expected, wrong, {})[1])
        self.assertEqual(npc_schedule(legacy)["spring"], "a1010 Beach 13 39 3")
        self.assertEqual(npc_schedule(npc(home_x=22, home_y=5, daily_route=[{**legacy_point, "timing": "depart"}]))["spring"],
                         "1010 Beach 13 39 3")
        self.assertTrue(MODULES["npc"].check_plan_fields(npc(daily_route=[{**legacy_point, "timing": "guess"}])))

    def test_hearts_weather_and_personal_map_bind_to_effective_routes(self):
        spec = npc(routes=[route("default", "BusStop"), route("spring_Mon", "T.Hut", min_hearts=4),
                           route("rain", "Town"), route("summer", "Beach", day=17)])
        loc = {"观测屋": "T.Hut"}
        open_days = {"when": {**MONDAY, "min_hearts": 4}, "mode": "visit", "location": "观测屋"}
        closed_days = {"when": {**MONDAY, "max_hearts": 3}, "mode": "avoid", "location": "观测屋"}
        for expect in (open_days, closed_days, {"when": {"season": "summer", "day": 17, "weather": "any"},
                                              "mode": "visit", "location": "Beach"}):
            self.assertIsNone(calendar.compare(expect, spec, loc)[1])
        premature = {**spec, "routes": [*spec["routes"], route("spring_Mon", "T.Hut", min_hearts=2)]}
        self.assertEqual(calendar.compare(closed_days, premature, loc)[0]["mismatch"]["hearts"], 2)
        self.assertIn("rain", calendar.compare({**open_days, "when": {**MONDAY, "weather": "rain"}}, spec, loc)[1])
        self.assertIn("唯一", calendar.compare(open_days, spec, {"观测屋": None})[1])
        self.assertIn("同时", calendar.compare({**open_days, "location": "Beach"}, spec, {"Beach": None})[1])

    def test_staying_all_day_includes_the_start_location_and_tile(self):
        spec = npc(home_x=22, home_y=5, routes=[route("default", "Beach")])
        expected = {"when": {}, "mode": "stay", "location": "Beach"}
        actual, error = calendar.compare(expected, spec, {})
        self.assertIn("BusStop", error)
        self.assertEqual(actual["start"], {"location": "BusStop", "tile": [22, 5]})
        shore = {**spec, "home_location": "Beach"}
        self.assertIsNone(calendar.compare({**expected, "tile": [22, 5]}, shore, {})[1])
        self.assertIsNotNone(calendar.compare({**expected, "tile": [22, 5]}, {**shore, "home_y": 6}, {})[1])

    def test_grounded_extraction_preserves_calendar_actor_stop_and_literal_time(self):
        self.assertEqual(issues(CHECKS), [])
        self.assertTrue(issues([SPECIAL_RULE]))
        self.assertTrue(issues([DAILY_RULE]))
        for index, new in [(0, {"when": {"weekday": "Mon"}}), (0, {"when": {**MONDAY, "weekday": "Tue"}}),
                           (0, {"location": "Town"}), (0, {"depart": 1000}), (1, {"arrive": 1010, "tile": [39, 13]}),
                           (1, {"facing": 0}), (1, {"except": [{"quote": SPECIAL, "when": {"season": "spring"}}]}),
                           (1, {"except": [{"quote": "不存在", "when": MONDAY}]})]:
            with self.subTest(new=new):
                amended = [*CHECKS]
                amended[index] = {**amended[index], "expected": {**amended[index]["expected"], **new}}
                self.assertTrue(issues(amended))
        self.assertTrue(issues([{**SPECIAL_RULE, "quote": "桃子"}, DAILY_RULE]))
        self.assertTrue(issues([SPECIAL_RULE], notes=[{"quote": "桃子", "reason": "未指明地点。"}]))
        self.assertEqual(issues([SPECIAL_RULE], notes=[{"quote": NORMAL, "reason": "此角色的地图名称尚待确认。"}]), [])
        self.assertEqual(issues([], "桃子生日是春季十七日。周一的对白是「雨天不要在 9:00 去海滩」。"), [])
        for phrase in ("不下雨时", "非雨天", "晴天"):
            dry = f"桃子{phrase}去海滩。"
            self.assertTrue(issues([], dry))
            self.assertEqual(issues([rule("npc_schedule", dry, "桃子", when={"weather": "dry"}, location="Beach", mode="visit")], dry), [])
        both = "小禾平日去海滩，小麦平日去公交站。"
        claims = [rule("npc_schedule", both, a, when={}, mode="visit", location=p) for a, p in (("小禾", "Beach"), ("小麦", "BusStop"))]
        self.assertEqual(issues(claims, both), [])
        self.assertTrue(issues([{**claims[0], "subject": "小麦"}, {**claims[1], "subject": "小禾"}], both))
        ban = "不要新增春季周一去海滩的村民。"
        skip = rule("forbid_module", ban, "*")
        self.assertEqual(gameplay.check_extraction({"goals": [row("g1", [skip])]},
                         [{"id": "g1", **goal(ban, "npc", "exclude")}], ban, gameplay.optional_fields(MODULES)), [])

    def test_invalid_shapes_never_turn_into_vacuous_calendar_checks(self):
        base = {"when": {}, "location": "Beach", "mode": "visit"}
        for extras in ({"when": {"day": True}}, {"when": {"day": 1, "weekday": "Tue"}}, {"when": {"min_hearts": 5, "max_hearts": 3}},
                       {"when": {"weather": "storm"}}, {"tile": [1, False]}, {"facing": True}, {"depart": 960},
                       {"depart": 905}, {"arrive": 900, "depart": 800}, {"arrive": 800, "mode": "stay"},
                       {"when": MONDAY, "except": [{"when": MONDAY, "quote": SPECIAL}]}):
            with self.subTest(extras=extras):
                self.assertTrue(calendar.valid_rule({**base, **extras}, BRIEF, {"npc"}))

    def test_explicit_minimum_requires_checking_both_sides_of_the_threshold(self):
        q = "桃子春季周一达到四心后才能去海滩。"
        allowed = rule("npc_schedule", q, "桃子", when={**MONDAY, "min_hearts": 4}, location="Beach", mode="visit")
        early = rule("npc_schedule", q, "桃子", when={**MONDAY, "max_hearts": 3}, location="Beach", mode="avoid")
        self.assertTrue(issues([allowed], q))
        self.assertEqual(issues([allowed, early], q), [])
        self.assertTrue(issues([allowed, {**early, "expected": {**early["expected"], "when": {**MONDAY, "max_hearts": 2}}}], q))
        ban = "桃子春季周一全天不去海滩。"
        self.assertEqual(issues([rule("npc_schedule", ban, "桃子", when=MONDAY, mode="avoid", location="Beach")], ban), [])
        several = "桃子春季周一和周三都去海滩。"
        by_day = [rule("npc_schedule", several, "桃子", when={"season": "spring", "weekday": w}, location="Beach", mode="visit")
                  for w in ("Mon", "Wed")]
        self.assertTrue(issues(by_day[:1], several))
        self.assertEqual(issues(by_day, several), [])

    def test_legacy_timed_request_keeps_directions_and_rainy_stay(self):
        q1 = "常规日程从 6:10 在家面朝下开始。"
        q2 = "9:00 出发去海滩 13,39，到了面朝下。"
        q3 = "15:00 出发回公交站 22,5，到了面朝左。"
        q4 = "普通雨天从 6:10 起全天留在公交站 22,5，面朝下。"
        request = "阿澜的路线。" + q1 + q2 + q3 + q4
        records = [rule("npc_schedule", q, "阿澜", when=when, mode="visit", location=place, depart=clock, facing=direction, **extra)
                   for q, when, place, clock, direction, extra in
                   [(q1, {}, "home", 610, 2, {}), (q2, {}, "Beach", 900, 2, {"tile": [13, 39]}),
                    (q3, {}, "BusStop", 1500, 3, {"tile": [22, 5]}), (q4, {"weather": "rain"}, "BusStop", 610, 2, {"tile": [22, 5]})]]
        stay = rule("npc_rain", q4, "阿澜", mode="stay", location="BusStop")
        self.assertEqual(issues([*records, stay], request), [])
        self.assertTrue(issues(records, request))
        wrong = {**records[1], "expected": {**records[1]["expected"], "facing": 3}}
        self.assertTrue(issues([records[0], wrong, *records[2:], stay], request))
        english = "On Mondays peach leaves for the beach at 9 am."
        self.assertEqual(issues([rule("npc_schedule", english, "peach", when={"weekday": "Mon"}, mode="visit",
                                     location="Beach", depart=900)], english), [])
        late = "阿澜冬季周三凌晨一点半出发去海滩。"
        self.assertEqual(issues([rule("npc_schedule", late, "阿澜", when={"season": "winter", "weekday": "Wed"},
                                     mode="visit", location="Beach", depart=2530)], late), [])

    def test_planner_repair_and_single_module_zip_use_the_same_schedule(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"MOD_FACTORY_WIKI_DIR": str(Path(td) / "empty")}):
            directory = Path(td)
            intent = {"goals": [goal(BRIEF)], "prices": [], "preferences": [], "requirements": [], "settings": []}
            checks = {"goals": [row("g1", CHECKS)]}
            good = peach()
            bad = {**good, "spring_fallback": "vanilla"}
            assets = ROOT / "examples/playtests/assets"
            images = {"sprite": (assets / "alan-walk.png").read_bytes(), "portrait": (assets / "alan-portrait.png").read_bytes()}
            provider = Provider(intent, checks, {"status": "ready", "npc": bad}, {"status": "ready", "npc": good})
            module = MODULES["npc"]
            run = Run(directory, provider, 1, module)
            result = build(run, BRIEF, identity(module, "Demo.Calendar", "Demo", "0.1.0"), "uploaded", images)
            self.assertEqual(result["status"], "built", result.get("message"))
            audit = read_json(run.path / "conditions.json")
            self.assertEqual([a["status"] for a in audit["attempts"]], ["failed", "passed"])
            receipt = read_json(run.path / result["setting_sources"]["record"])["tasks"]["npc"]
            fields = receipt["fields"]
            for name in ("location", "time", "timing"):
                self.assertEqual(fields[f"schedule.spring_Mon.stops[0].{name}"]["evidence"][0]["quote"], SPECIAL)
            for name in ("tile", "facing"):
                self.assertEqual(fields[f"schedule.spring_Mon.stops[0].{name}"]["source"], "model")
                self.assertEqual(fields[f"schedule.default.stops[0].{name}"]["evidence"][0]["quote"], NORMAL)
            self.assertEqual(fields["schedule.summer"]["source"], "default")
            self.assertEqual(len(receipt["conditions"]), 2)
            with ZipFile(run.path / result["zip"]) as archive:
                self.assertEqual(json.loads(archive.read("[CP] Demo.Calendar/assets/schedule.json")), npc_schedule(good))
            bad_task = task("peach", "npc", "桃子", [BRIEF])
            bad_task["spec"] = bad
            with self.assertRaisesRegex(RunError, "spring_Mon"):
                plan_project({"request": BRIEF, "mod_id": "Demo.Calendar", "assets": {}, "retries": 0}, directory,
                             Provider(intent, checks, {"tasks": [bad_task], "uncovered": []}))
            self.assertEqual(read_json(directory / "conditions.json")["status"], "failed")
            self.assertFalse((directory / "setting-sources.json").exists())
