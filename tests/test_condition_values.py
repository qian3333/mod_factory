import json
import unittest
from pathlib import Path

from mod_factory.condition_values import condition_difference
from mod_factory.modules import MODULES
from mod_factory.project_plan import checked_assignments


def npc(**fields):
    return {"name": "阿澜", "description": "测试村民。", **MODULES["npc"].example, **fields}


def route(key, *places, **qualifiers):
    return {"key": key, "stops": [{"location": place, "time": 610 + 10 * i, "x": 22, "y": 5, "facing": 2}
                                  for i, place in enumerate(places)], **qualifiers}


def rain(mode, location=None):
    return {"kind": "npc_rain", "expected": {"mode": mode, "location": location}}


class ConditionValueTests(unittest.TestCase):
    def test_event_requires_both_the_villager_and_the_hearts(self):
        condition = {"kind": "event_hearts", "expected": {"friend": "Willy", "hearts": 2}}
        self.assertIsNone(condition_difference(condition, {"friend": "Willy", "hearts": 2}))
        for spec, observed in (({"friend": "Willy", "hearts": 4}, "4"), ({"friend": "Robin", "hearts": 2}, "Robin"),
                               ({"friend": "Willy"}, "未设置"), ({}, "未设置")):
            with self.subTest(spec=spec):
                error = condition_difference(condition, spec)
                for text in ("Willy", "2", observed):
                    self.assertIn(text, error)

    def test_rain_visit_and_stay_read_every_stop_in_either_schedule_format(self):
        legacy = npc(rain_route=[{"time": 610, "stop": "BusStop 22 5", "facing": 2},
                                 {"time": 700, "stop": "Beach 13 39", "facing": 2}])
        modern = npc(routes=[route("default", "Town"), route("rain", "BusStop", "Beach")])
        for spec in (legacy, modern):
            with self.subTest(spec=spec):
                self.assertIsNone(condition_difference(rain("visit", "Beach"), spec))
                self.assertIsNone(condition_difference(rain("custom"), spec))
                self.assertIn("BusStop", condition_difference(rain("stay", "Beach"), spec))
                self.assertIn("Beach", condition_difference(rain("visit", "Forest"), spec))

    def test_rain_without_an_override_checks_each_applicable_routine(self):
        stationary = npc()
        self.assertIsNone(condition_difference(rain("stay", "home"), stationary))
        self.assertIsNone(condition_difference(rain("visit", "BusStop"), stationary))
        self.assertIsNone(condition_difference(rain("usual"), stationary))
        self.assertIn("缺少 rain", condition_difference(rain("custom"), stationary))
        regular = npc(routes=[route("default", "Beach"), route("Tue", "BusStop")])
        self.assertIn("Tue", condition_difference(rain("visit", "Beach"), regular))
        self.assertIsNone(condition_difference(rain("usual"), regular))

    def test_usual_compares_schedule_times_seasons_and_conditional_weekdays(self):
        plan = npc(routes=[route("default", "BusStop"), route("rain", "BusStop")])
        self.assertIsNone(condition_difference(rain("usual"), plan))
        for extra, offending_key in ((route("summer", "Beach"), "summer"),
                                     (route("spring_Mon", "Forest", min_hearts=3), "spring_Mon_3")):
            with self.subTest(offending_key=offending_key):
                spec = {**plan, "routes": [*plan["routes"], extra]}
                self.assertIn(offending_key, condition_difference(rain("usual"), spec))
                self.assertIsNone(condition_difference(rain("stay", "BusStop"), spec))
        later = route("rain", "BusStop")
        later["stops"][0]["time"] = 700
        difference = condition_difference(rain("usual"), npc(routes=[route("default", "BusStop"), later]))
        self.assertIn("610", difference)
        self.assertIn("700", difference)

    def test_date_schedules_take_precedence_on_dry_and_rainy_days(self):
        for day in (route("spring", "Beach", day=12), route("default", "Beach", day=12, min_hearts=2)):
            with self.subTest(day=day):
                spec = npc(routes=[route("default", "BusStop"), route("rain", "BusStop"), day])
                self.assertIsNone(condition_difference(rain("usual"), spec))
                self.assertIn("Beach", condition_difference(rain("stay", "BusStop"), spec))

    def test_rain_location_uses_the_resolved_project_map_or_home(self):
        base = Path(__file__).resolve().parents[1] / "examples/playtests"
        plan = json.loads((base / "project-twins.plan.json").read_text(encoding="utf8"))
        request = (base / "requests/twins.txt").read_text(encoding="utf8").strip()
        nodes = {node.key: node for node in checked_assignments(plan, request, "Demo.RainCheck")}
        spec = nodes["alan"].spec
        hut = nodes["hut"]
        locations = {hut.spec["name"]: hut.pack["entry_id"]}
        for destination in ("home", hut.spec["name"], hut.pack["entry_id"]):
            self.assertIsNone(condition_difference(rain("stay", destination), spec, locations=locations))
        self.assertIn("唯一", condition_difference(rain("stay", "观测屋"), spec, locations={}))
        self.assertIn("同时", condition_difference(rain("stay", "Beach"), spec, locations={"Beach": "Demo.map"}))

    def test_forbidden_fields_check_presence_and_preserve_prior_values(self):
        preserve = {"kind": "forbid_field", "expected": {"field": "gifts", "mode": "preserve"}}
        absent = {"kind": "forbid_field", "expected": {"field": "gifts", "mode": "absent"}}
        gifts = [{"item_id": "66", "taste": "love", "response": "谢谢你！"}]
        self.assertIsNone(condition_difference(preserve, npc()))
        self.assertIn("[]", condition_difference(preserve, npc(gifts=[])))
        self.assertIsNone(condition_difference(preserve, npc(gifts=gifts), previous=npc(gifts=gifts)))
        self.assertIn("gifts", condition_difference(preserve, npc(gifts=[]), previous=npc(gifts=gifts)))
        self.assertIn("未设置", condition_difference(preserve, npc(), previous=npc(gifts=gifts)))
        self.assertIn("[]", condition_difference(absent, npc(gifts=[]), previous=npc(gifts=[])))
        self.assertIsNone(condition_difference(absent, npc(), previous=npc(gifts=gifts)))
