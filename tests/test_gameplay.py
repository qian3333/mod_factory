import json
import unittest
from pathlib import Path

from mod_factory.content import check_plan, identity, plan_identity
from mod_factory.modules import MODULES
from mod_factory.project_plan import checked_assignments


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "playtests"


def compile_profile(key, **options):
    module = MODULES[key]
    spec = {"name": "样例", "description": "模块玩法。", **module.example, **options}
    problems = check_plan(module, {"status": "ready", key: spec})
    if problems:
        raise ValueError(problems)
    pack = plan_identity(module, spec, identity(module, "Demo.Gameplay", "Demo", "1.0.0"))
    return spec, pack, module.patches(spec, pack)


class GameplayTests(unittest.TestCase):
    def test_route_dates_hearts_and_native_event_conditions(self):
        from mod_factory.modules.npc import npc_schedule

        def row(key, x, **options):
            return {"key": key, "stops": [{"location": "BusStop", "time": 610, "x": x, "y": 5, "facing": 2}], **options}
        routes = [row("default", 21), row("default", 22, day=17, min_hearts=5), row("Tue", 23, min_hearts=2),
                  row("spring", 24), row("fall", 25)]
        plan, _, _ = compile_profile("npc", routes=routes, spring_fallback="season_only")
        schedule = npc_schedule(plan)
        for key, x in (("17_5", 22), ("Tue_2", 23), ("spring", 24), ("summer", 21), ("fall", 25), ("winter", 21)):
            self.assertEqual(schedule[key], f"610 BusStop {x} 5 2")
        del plan["spring_fallback"]
        self.assertNotIn("summer", npc_schedule(plan))
        _, _, patches = compile_profile("dialogue", after_event="739330")
        self.assertEqual(patches[0]["When"]["HasSeenEvent |contains=739330"], "true")

    def test_shoreline_invalid_plans(self):
        import copy

        brief = (EXAMPLES / "requests/shoreline.txt").read_text(encoding="utf-8")
        original = json.loads((EXAMPLES / "project-shoreline.plan.json").read_text(encoding="utf-8"))
        def validate(edit):
            plan = copy.deepcopy(original)
            spec = {t["id"]: t["spec"] for t in plan["tasks"]}
            edit(spec)
            with self.assertRaises(ValueError):
                checked_assignments(plan, brief, "Demo.Shore")
        changes = {
            "unlisted event": lambda s: s["lesson"].update(after_event="99999999"),
            "unlisted villager": lambda s: s["alan"]["contacts"][0].update(npc="Stranger"),
            "duplicate contact": lambda s: s["alan"]["contacts"].append(s["alan"]["contacts"][0]),
            "unavailable speaker": lambda s: s["lesson"]["branches"][0]["reactions"][0].update(actor="farmer"),
            "missing duration": lambda s: s["lesson"]["branches"][1].pop("topic_days"),
            "no outcome": lambda s: s["lesson"]["branches"][0].pop("outcome"),
            "missing coordinate": lambda s: s["weight"].pop("find_y"),
            "repeated child": lambda s: s["weight"]["next_quests"].append({"quest": {"from": "net"}}),
            "two chain formats": lambda s: s["weight"].update(next_quest={"from": "net"}),
            "second offer": lambda s: s["net"].update(offer="letter"),
            "day on weekday": lambda s: s["alan"]["routes"][2].update(day=17),
            "heart-specific seasonal date": lambda s: s["alan"]["routes"][1].update(min_hearts=2),
        }
        for label, edit in changes.items():
            with self.subTest(label=label):
                validate(edit)

    def test_followup_ids_remain_playable_for_lowercase_h_mod_author(self):
        plan = json.loads((EXAMPLES / "project-shoreline.plan.json").read_text(encoding="utf-8"))
        brief = (EXAMPLES / "requests/shoreline.txt").read_text(encoding="utf-8")
        nodes = {n.key: n for n in checked_assignments(plan, brief, "harbor.Tide")}
        row = nodes["weight"].patches()[0]["Entries"]["harbor.Tide_quest_weight"]
        child_ids = row.split("/")[5].split()
        self.assertEqual(child_ids, [nodes[key].pack["entry_id"] for key in ("net", "level")])
        self.assertTrue(all(not key.startswith("h") for key in child_ids))

    def test_tide_story_links_and_branches(self):
        plan = json.loads((EXAMPLES / "project-tide-story.plan.json").read_text(encoding="utf-8"))
        request = (EXAMPLES / "requests" / "tide-story.txt").read_text(encoding="utf-8")
        nodes = {n.key: n for n in checked_assignments(plan, request, "Demo.Tide")}
        npc = nodes["alan"].pack["entry_id"]
        fish = nodes["tidefish"].pack["entry_id"]
        self.assertIn("$y '", nodes["alan"].generated()["assets/dialogue.json"]["Mon4"])
        quest, mail, offer = nodes["delivery"].patches()
        self.assertIn(f"{npc} (O)390 3", next(iter(quest["Entries"].values())))
        self.assertIn(f"addQuest {nodes['delivery'].pack['entry_id']}", next(iter(offer["Entries"].values())))
        self.assertIn(f"(O){fish} 1", mail["Entries"][nodes["delivery"].pack["entry_id"] + "_reward"])
        event, cooldown = nodes["rain"].patches()
        key, script = next(iter(event["Entries"].items()))
        self.assertIn("SYNCED_RANDOM day Demo.Tide_event_rain 0.2", key)
        self.assertIn("PLAYER_STAT Current Demo.Tide_event_rain_cooldown 0 0", key)
        self.assertIn(f"move {npc} 0 1 2", script)
        self.assertIn(f"faceDirection {npc} 1\\speak {npc}", script)
        self.assertIn("eventSeen Demo.Tide_event_rain false", script)
        timer = next(iter(cooldown["Entries"].values()))
        self.assertEqual(timer["Actions"], ["IncrementStat Demo.Tide_event_rain_cooldown -1"])
        self.assertIs(timer["MarkActionApplied"], False)

    def test_invalid_steps_and_random_endpoints(self):
        with self.assertRaisesRegex(ValueError, "guest"):
            compile_profile("event", steps=[{"kind": "say", "text": "来了。"}])
        with self.assertRaisesRegex(ValueError, "字段"):
            compile_profile("event", steps=[{"kind": "pause", "seconds": 5}])
        for chance, probability in ((0, "0"), (100, "1")):
            _, _, changes = compile_profile("event", chance=chance)
            self.assertTrue(next(iter(changes[0]["Entries"])).endswith(" " + probability))
        for key in ("event", "minigame"):
            self.assertTrue(next(iter(compile_profile(key)[2][0]["Entries"])).endswith("/"))

    def test_rush_dependency_spawn_point_and_dungeon(self):
        for key in ("enemy", "dungeon"):
            module = MODULES[key]
            spec, pack, changes = compile_profile(key, behavior="rush", sight=8, windup_ms=500, spawn_time=1830)
            self.assertIn("ModFactory.Encounters", [d["UniqueID"] for d in pack["dependencies"]])
            bundle = module.sibling(spec, pack)
            ftm = bundle["[FTM] Demo.Gameplay/content.json"]["Monster_Spawn_Settings"]["Areas"][0]
            self.assertEqual(ftm["MonsterTypes"][0]["MonsterName"], "ModFactoryEncounters.RushSlime")
            self.assertEqual(ftm["SpawnTiming"]["StartTime"], 1830)
            profile = changes[-1]["Entries"][f"{ftm['MapName']}:{spec['spawn_x']}:{spec['spawn_y']}"]
            self.assertEqual((profile["Sight"], profile["WindupMs"]), (8, 500))
        with self.assertRaisesRegex(ValueError, "rush"):
            compile_profile("enemy", rush_ms=300)
        self.assertNotIn("ModFactory.Encounters", str(compile_profile("enemy")[1]))

    def test_calendar_shop_and_outputs(self):
        _, _, changes = compile_profile("shop", season="Fall", start=900, end=1600, stock=None)
        stock = next(iter(changes[0]["Entries"].values()))
        self.assertEqual(stock["Condition"], "DAY_OF_MONTH 5, TIME 900 1600, SEASON Fall")
        self.assertNotIn("AvailableStock", stock)
        for module in ("machine", "automation"):
            _, _, changes = compile_profile(module, machine_id="(BC)15", output_quality="2")
            patch = changes[0]
            self.assertEqual(patch["TargetField"], ["(BC)15", "OutputRules"])
            self.assertEqual(next(iter(patch["Entries"].values()))["OutputItem"][0]["Quality"], 2)
        with self.assertRaisesRegex(ValueError, "最大收成"):
            compile_profile("crop", min_harvest=4, max_harvest=3)
        with self.assertRaisesRegex(ValueError, "不同"):
            compile_profile("minigame", rounds=[{"question": "潮水？", "right": "小", "wrong": "小",
                                                "right_position": "second", "reward": 2}])

    def test_map_consumers_can_extend_a_typed_location(self):
        def task(key, options, assets):
            return {"id": key, "module": key, "goals": [key], "assets": assets, "depends_on": [],
                    "spec": {"name": key, "description": key, **MODULES[key].example, **options}}
        parent = {"from": "map"}
        tasks = [task("map", {"planting": "allow"}, {"map": "room", "tiles": "tiles"}),
                 task("music", {"location": parent, "playback": "once"}, {"track": "music"}),
                 task("forage", {"location": parent, "min_level": 2}, {}),
                 task("interaction", {"location": parent, "shop": "SeedShop", "start": 900, "end": 1200}, {})]
        del tasks[-1]["spec"]["message"]
        nodes = checked_assignments({"tasks": tasks, "uncovered": []}, "map music forage interaction", "Demo.Scene")
        self.assertEqual(len(nodes), 4)
        self.assertTrue(all(n.spec["location"] == nodes[0].pack["entry_id"] for n in nodes[1:]))

    def test_world_farm_and_character_options_reach_game_fields(self):
        def row(key, **options):
            return next(iter(compile_profile(key, **options)[2][0]["Entries"].values()))

        self.assertEqual(row("animal", deluxe_id="444")["DeluxeProduceItemIds"][0]["ItemId"], "444")
        cat = row("pet", availability="adoption", adoption_price=900)
        self.assertEqual((cat["CanBeChosenAtStart"], cat["CanBeAdoptedFromMarnie"], cat["AdoptionPrice"]), (False, True, 900))
        weapon = row("weapon", weapon_type="dagger", defense=3)
        self.assertEqual((weapon["Type"], weapon["Defense"]), (1, 3))
        self.assertIn("/211 3/s Farming 2/", row("cooking", servings=3, farming_level=2))
        self.assertIn("/0/", row("furniture", placement="indoors"))
        building = row("building", materials=[{"item_id": "390", "count": 40}])
        self.assertEqual(building["BuildMaterials"][-1]["Amount"], 40)
        self.assertIn("SYNCED_RANDOM day", row("weather", chance=30)["Condition"])
        self.assertEqual(compile_profile("portrait", season="Fall")[2][0]["When"], {"Season": "Fall"})
        self.assertEqual(row("collection", duration="TwoWeeks", repeatable="True")["Duration"], "TwoWeeks")
        _, _, mail = compile_profile("mail", friend="Willy", hearts=4)
        self.assertIn("PLAYER_FRIENDSHIP_POINTS Current Willy 1000", next(iter(mail[1]["Entries"].values()))["Condition"])
        _, _, dialogue = compile_profile("dialogue", answers=[{"label": "去", "reply": "走吧。"}, {"label": "留下", "reply": "明天见。"}])
        self.assertNotIn("Entries", dialogue[0])
        self.assertEqual(dialogue[0]["TextOperations"][0]["Target"], ["Entries", "Mon"])
        _, _, skill = compile_profile("skill", frequency="daily")
        xp, reward = skill[0]["Entries"].values()
        self.assertIs(xp["MarkActionApplied"], False)
        self.assertNotIn("MarkActionApplied", reward)
        for key, options, field, expected in (("interface", {"display": "on_load"}, "ShowOnLoad", True),
                                               ("balance", {"location": "Farm"}, "ClockLocation", "Farm")):
            spec, pack, _ = compile_profile(key, **options)
            self.assertEqual(MODULES[key].sibling(spec, pack)["[SMAPI] Demo.Gameplay/config.json"][field], expected)
