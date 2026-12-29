import unittest

from mod_factory.gameplay_conditions import Target
from mod_factory.intent import check_intent
from mod_factory.modules import MODULES
from mod_factory.modules.farm import fish_patches
from mod_factory.project import setting_status
from mod_factory.setting_facts import check_facts
from mod_factory.setting_sources import build_report, format_report, routed_facts, single_prices
from tests.test_gameplay_conditions import goal


def target(module, key="one", goals=("g1",), **spec):
    return Target(key, module, {"name": key, **spec}, set(goals))


class SettingSourceTests(unittest.TestCase):
    def test_exact_npc_greeting_keeps_punctuation_and_ignores_dialogue_locations(self):
        line = "不要回家，我家在森林。"
        phrase = f"初次见面时逐字说「{line}」"
        entry = {"id": "g1", **goal(f"常驻公交站。{phrase}", "npc")}
        quoted = {"goal": "g1", "field": "greeting", "quote": phrase, "value": line}
        self.assertFalse(check_facts([quoted], [entry], True))
        self.assertTrue(check_facts([{**quoted, "value": line[:-1]}], [entry], True))
        for settings in ([], [quoted]):
            facts = routed_facts({"settings": settings}, {"goals": [entry]}, enforce=True)
            person = target("npc", home_location="BusStop", home_x=4, home_y=5, greeting=line)
            report, errors = build_report([person], facts)
            self.assertFalse(errors)
            self.assertEqual(report["tasks"]["one"]["fields"]["greeting"]["source"], "request")
            person.spec["greeting"] = line[:-1]
            self.assertIn("greeting", build_report([person], facts)[1][0])

    def test_unrelated_or_negated_quotes_do_not_set_a_greeting(self):
        for text in ("不要初见时说「再见。」", "比如初次见面时说「再见。」", "雨天说「我家在森林。」"):
            entry = {"id": "g1", **goal(text, "npc")}
            self.assertFalse(routed_facts({"settings": []}, {"goals": [entry]}, enforce=True))

    def test_monster_quote_matches_the_selected_species(self):
        for module, quote, species in (("enemy", "矿洞里刷蝙蝠。", "Bat"),
                                       ("dungeon", "首次击败骷髅才给奖励。", "Skeleton"),
                                       ("quest", "讨伐三只绿史莱姆。", "Green_Slime")):
            with self.subTest(module=module):
                entry = {"id": "g1", **goal(quote, module)}
                fact = {"goal": "g1", "field": "monster", "quote": quote, "value": species}
                self.assertFalse(check_facts([fact], [entry], True))
                self.assertTrue(check_facts([{**fact, "value": "Ghost"}], [entry], True))
                review = {"goals": [entry]}
                claims = routed_facts({"settings": [fact]}, review)
                correct = target(module, monster=species)
                report, issues = build_report([correct], claims)
                self.assertFalse(issues)
                self.assertEqual(report["tasks"]["one"]["fields"]["monster"]["source"], "request")
                self.assertTrue(build_report([target(module, monster="Ghost")], claims)[1])
                missing = routed_facts({"settings": []}, review)
                self.assertEqual(build_report([correct], missing)[0]["status"], "partial")
        combat = "Add a combat encounter."
        self.assertTrue(check_facts([{"goal": "g1", "field": "monster", "quote": combat, "value": "Bat"}],
                                    [goal(combat, "enemy")], True))

    def test_explicit_home_equal_to_default_and_omitted_home_have_different_origins(self):
        base = {"home_x": 14, "home_y": 18}
        omitted = target("npc", **base)
        filled = target("npc", **base, home_location="BusStop")
        quoted = {"goal": "g1", "module": "npc", "field": "home_location", "value": "BusStop", "quote": "家在公交站"}
        for npc, facts, mode, expected in ((omitted, [], "model", "default"), (filled, [], "model", "model"),
                                          (omitted, [quoted], "model", "request"), (filled, [], "supplied", "supplied")):
            report, errors = build_report([npc], facts, mode=mode)
            self.assertEqual(errors, [])
            home = report["tasks"]["one"]["fields"]["home_location"]
            self.assertEqual((home["value"], home["source"]), ("BusStop", expected))
            self.assertEqual("rule" in home, npc is omitted)
            self.assertEqual("evidence" in home, bool(facts))

    def test_only_the_named_twin_owns_the_home_quote(self):
        quote = "青禾住在酒吧，白禾住在海滩。"
        facts = [{"goal": "g1", "subject": name, "field": "home_location", "value": place, "quote": part}
                 for name, place, part in (("青禾", "Saloon", "青禾住在酒吧"), ("白禾", "Beach", "白禾住在海滩"))]
        goals = [goal(quote)]
        self.assertEqual(check_facts(facts, goals, True), [])
        wrong = {**facts[0], "quote": "白禾住在海滩"}
        self.assertTrue(check_facts([wrong], goals, True))
        self.assertTrue(check_facts([{**facts[0], "quote": "不存在的原话"}], goals, True))
        for text in ("雨天留在家", "住在海滩，晚上去酒吧", "不住在酒吧"):
            self.assertTrue(check_facts([{"goal": "g1", "field": "home_location", "value": "Saloon", "quote": text}],
                                        [goal(text)], True))
        checked = routed_facts({"settings": facts}, {"goals": [{"id": "g1", **goals[0]}]})
        people = [target("npc", key=code, name=name, home_location=place, home_x=1, home_y=y)
                  for y, (code, name, place) in enumerate((("blue", "青禾", "Saloon"), ("white", "白禾", "Beach")))]
        report, errors = build_report(people, checked)
        self.assertEqual(errors, [])
        homes = [t["fields"]["home_location"]["evidence"][0]["quote"] for t in report["tasks"].values()]
        self.assertEqual(homes, [f["quote"] for f in facts])

    def test_trade_direction_and_price_evidence(self):
        text = "这枚徽章放入出货箱获得 65 金。"
        receipt = {"entry": "g1", "field": "sell_price", "value": 65, "evidence": text}
        intent = {"goals": [goal(text, "item")], "prices": [receipt], "requirements": [], "preferences": [], "settings": []}
        self.assertFalse(check_intent(intent, text, MODULES))
        for wrong in ({**receipt, "field": "shop_price"}, {**receipt, "value": 130}):
            self.assertTrue(check_intent({**intent, "prices": [receipt, wrong]}, text, MODULES))
        facts = routed_facts(intent, {"goals": [{"id": "g1", **intent["goals"][0]}]}, [receipt])
        item = target("item", sell_price=65, shop_price=65, shop_id="SeedShop")
        report, errors = build_report([item], facts)
        self.assertFalse(errors)
        fields = report["tasks"]["one"]["fields"]
        self.assertEqual([fields[k]["source"] for k in ("sell_price", "shop_price", "shop_id")], ["request", "model", "model"])
        self.assertIn("皮埃尔的杂货店", format_report(report))
        self.assertNotIn("planning_rule", fields["shop_id"])
        single, _ = build_report([item], facts, item_prompt=True)
        records = single["tasks"]["one"]["fields"]
        self.assertIn("SeedShop", records["shop_id"]["planning_rule"])
        self.assertNotIn("planning_rule", records["shop_price"])

    def test_command_price_can_override_a_different_model_extracted_amount(self):
        t = target("item", sell_price=65, shop_price=120, shop_id="FishShop")
        quoted = {"entry": None, "field": "shop_price", "value": 100, "evidence": "购买价100金"}
        command = {"entry": None, "field": "shop_price", "value": 120, "source": "explicit"}
        facts = single_prices([quoted], [command], [t], None)
        report, errors = build_report([t], facts)
        self.assertFalse(errors)
        field = report["tasks"]["one"]["fields"]["shop_price"]
        self.assertEqual((field["value"], field["source"]), (120, "command"))
        self.assertNotIn("evidence", field)

    def test_collective_home_and_ambiguous_owner(self):
        text = "青禾和白禾都住在酒吧。"
        claim = {"goal": "g1", "field": "home_location", "quote": text, "value": "Saloon"}
        people = [target("npc", key=k, name=name, home_location="Saloon", home_x=1, home_y=y)
                  for y, (k, name) in enumerate((("blue", "青禾"), ("white", "白禾")))]
        entry = {"id": "g1", **goal(text)}
        for subject, expected in (("*", "request"), (None, "unverified")):
            facts = [{**claim, "subject": subject}]
            self.assertFalse(check_facts(facts, [entry], True))
            report, errors = build_report(people, routed_facts({"settings": facts}, {"goals": [entry]}))
            self.assertFalse(errors)
            self.assertEqual([t["fields"]["home_location"]["source"] for t in report["tasks"].values()], [expected, expected])

    def test_unclear_or_omitted_shop_binding_keeps_the_quote_for_review(self):
        quote = "把徽章放在威利的鱼店。"
        review = {"goals": [{"id": "g1", **goal(quote, "item")}]}
        item = target("item", sell_price=65, shop_price=130, shop_id="SeedShop")
        for settings in ([], [{"goal": "g1", "field": "shop_id", "quote": quote}]):
            facts = routed_facts({"settings": settings}, review)
            report, errors = build_report([item], facts)
            self.assertEqual(errors, [])
            source = report["tasks"]["one"]
            self.assertEqual((report["status"], source["fields"]["shop_id"]["source"]), ("partial", "unverified"))
            self.assertIn("威利", source["unverified"][0]["quote"])
        explicit = {"field": "shop_id", "goal": "g1", "value": "FishShop", "quote": quote}
        facts = routed_facts({"settings": [explicit]}, review)
        self.assertIn("SeedShop", build_report([item], facts)[1][0])

    def test_fish_defaults_match_compiled_data_and_a_written_default_is_a_choice(self):
        spec = {**MODULES["fish"].example, "description": "试验鱼。"}
        spec.pop("movement", None)
        for extra, source in (({}, "default"), ({"movement": "mixed"}, "model")):
            fish = target("fish", **spec, **extra)
            report, issues = build_report([fish])
            self.assertFalse(issues)
            fields = report["tasks"]["one"]["fields"]
            patches = fish_patches(fish.spec, {"mod_id": "Local.Demo", "entry_id": "fish"})
            parts = patches[1]["Entries"]["fish"].split("/")
            for field, index in (("movement", 2), ("min_size", 3), ("max_size", 4), ("min_level", 12)):
                self.assertEqual(str(fields[field]["value"]), parts[index])
            self.assertEqual(fields["movement"]["source"], source)

    def test_old_and_pending_projects_have_no_invented_sources(self):
        self.assertEqual(setting_status(None, {"plan": None})["status"], "awaiting_plan")
        self.assertEqual(setting_status(None, {"plan": {"tasks": []}})["status"], "not_recorded")

    def test_schedule_revision_preserves_each_unchanged_stop_field(self):
        old = {"name": "青禾", "home_x": 2, "home_y": 3, "daily_route": [{"time": 900, "stop": "Beach 13 39", "facing": 2}]}
        new = {**old, "daily_route": [{**old["daily_route"][0], "facing": 1, "timing": "depart"}]}
        t = Target("qinghe", "npc", new, {"g1"}, previous=old)
        report, errors = build_report([t])
        self.assertFalse(errors)
        fields = report["tasks"]["qinghe"]["fields"]
        prefix = "schedule.daily_route.stops[0]."
        self.assertEqual([fields[prefix + k]["source"] for k in ("time", "location", "tile")], ["previous"] * 3)
        self.assertEqual([fields[prefix + k]["source"] for k in ("facing", "timing")], ["model"] * 2)
