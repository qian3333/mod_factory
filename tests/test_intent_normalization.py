import json
import tempfile
import unittest
from pathlib import Path

from mod_factory.intent import check_intent
from mod_factory.modules import MODULES
from mod_factory.project_worker import Planner, routed_prices
from mod_factory.runner import Run, interpret, read_json
from mod_factory.setting_facts import check_facts
from mod_factory.setting_sources import build_report, routed_facts
from tests.test_gameplay_conditions import goal
from tests.test_setting_sources import target
from tests.test_wiki import Provider


def intent(*goals, settings=(), prices=(), relations=()):
    return {"goals": list(goals), "requirements": [], "preferences": [],
            "settings": list(settings), "prices": list(prices), "relations": list(relations)}


def review(result):
    return {"goals": [dict(g, id=f"g{i}") for i, g in enumerate(result["goals"], 1)]}


class IntentNormalizationTests(unittest.TestCase):
    def test_first_response_preserves_raw_evidence_and_saves_canonical_values(self):
        text = "夏季雨天在海滩钓到四条腿鱼，时段为 9:00 至 16:00。"
        rows = [("season", "summer"), ("weather", "rain"), ("start", "09:00"), ("end", "16：00")]
        raw = intent(goal(text, "fish"), settings=[
            {"goal": "g1", "field": field, "quote": text, "value": value} for field, value in rows
        ])
        provider = Provider(raw)
        with tempfile.TemporaryDirectory() as temp:
            run = Run(Path(temp), provider, 2, Planner)
            result = interpret(run, text, MODULES, {}, run.path)
            self.assertEqual(len(provider.calls), 1)
            call = read_json(run.path / "calls" / "001.json")
            self.assertEqual(json.loads(call["output"]), raw)
            self.assertEqual(read_json(run.path / "intent.json"), result)
        self.assertEqual([s["value"] for s in result["settings"]], ["Summer", "rainy", 900, 1600])
        self.assertTrue(all(s["quote"] == text for s in result["settings"]))
        self.assertEqual(check_intent(result, text, MODULES), [])

    def test_invalid_settings_relations_and_prices_are_reported_together(self):
        text = "夏季雨天，9:00 至 16:00 可钓，基础出货价 40 金。"
        bad = [("start", "16:00"), ("end", "09:00"), ("season", "winter"),
               ("chance", True), ("weather", "sunny"), ("start", "09:75")]
        result = intent(goal(text, "fish"), settings=[
            {"goal": "g1", "field": field, "quote": text, "value": value} for field, value in bad
        ], relations=[{}], prices=[None, {}])
        errors = "\n".join(check_intent(result, text, MODULES))
        for field, _ in bad:
            self.assertIn("g1." + field, errors)
        for marker in ("09:75", "relations[0]", "prices[0]", "prices[1]", "40 金"):
            self.assertIn(marker, errors)

    def test_no_conversion_of_malformed_or_unsupported_claims(self):
        text = "夏季，难度 1，9:00 至 16:00 可钓。"
        valid = {"goal": "g1", "field": "season", "value": "summer", "quote": text}
        for invalid in ({"field": "difficulty", "value": True}, {"field": ["season"]}, {"goal": []},
                        {"subject": {}}, {"quote": "夏天"}, {"field": "start", "value": "09:99"},
                        {"field": "end", "value": "24:00"}, {"value": "Spring"}):
            with self.subTest(invalid=invalid):
                self.assertTrue(check_facts([valid, {**valid, **invalid}], [goal(text, "fish")], True))
                self.assertEqual(valid["value"], "summer")

    def test_resident_default_tile_needs_matching_station_and_no_separate_home(self):
        quote = "她站在公交站地图的第 4 列、第 5 行（坐标 4,5）"
        text = f"在公交站新增一位常驻制图师，显示名为阿澜。{quote}。"
        settings = [{"goal": "g1", "field": key, "value": value, "quote": quote}
                    for key, value in (("home_location", "BusStop"), ("home_tile", "4,5"))]
        result = intent(goal(text), settings=settings)
        self.assertEqual(check_intent(result, text, MODULES), [])
        self.assertEqual(settings[1]["value"], [4, 5])
        for claims in (settings, [{k: v for k, v in s.items() if k != "value"} for s in settings], []):
            facts = routed_facts({"settings": claims}, review(result), enforce=True)
            self.assertEqual({s["field"]: s["value"] for s in facts},
                             {"home_location": "BusStop", "home_tile": [4, 5]})
        for request in (quote, "常驻海滩。" + quote, text + "她住在酒吧。", "不常驻公交站。" + quote):
            self.assertEqual(len(check_facts(settings, [goal(request)], True)), 2)
        visit = "她雨天站在公交站 (4,5)"
        self.assertEqual(len(check_facts([dict(s, quote=visit) for s in settings],
                                         [goal("常驻公交站。" + visit)], True)), 2)

    def test_twins_each_keep_their_own_tile_and_quote(self):
        first, second = "小满住在公交站的 (4,5)。", "小禾住在公交站的 (6,5)。"
        settings = [{"goal": key, "field": "home_tile", "value": tile, "quote": quote}
                    for key, tile, quote in (("g1", "4,5", first), ("g2", "（6，5）", second))]
        result = intent(goal(first), goal(second), settings=settings)
        self.assertEqual(check_intent(result, first + second, MODULES), [])
        facts = routed_facts(result, review(result), enforce=True)
        self.assertEqual([(f["goal"], f["value"]) for f in facts if f["field"] == "home_tile"],
                         [("g1", [4, 5]), ("g2", [6, 5])])
        for invalid in ("(6,5)", "4,5,6", "[4,5)", [4, True], [4.0, 5]):
            self.assertTrue(check_facts([{**settings[0], "value": invalid}], result["goals"], True))

    def test_unlimited_stock_does_not_create_weather_evidence(self):
        text = "夏季雨天可钓。威利鱼店不限量上架。"
        result = intent(goal(text, "fish"))
        facts = routed_facts(result, review(result), enforce=True)
        self.assertEqual([f["value"] for f in facts if f["field"] == "weather"], ["rainy"])
        fish = target("fish", season="Summer", weather="rainy", price=40)
        report, issues = build_report([fish], facts)
        self.assertFalse(issues)
        self.assertFalse(report["tasks"]["one"]["unverified"])
        for evidence in ("不限量", "Both items are sold in the shop", "train station"):
            dummy = intent(goal(evidence, "fish"))
            self.assertNotIn("weather", {f["field"] for f in routed_facts(dummy, review(dummy), enforce=True)})
        for evidence in ("天气不限", "any weather"):
            any_weather = intent(goal(evidence, "fish"))
            self.assertEqual(routed_facts(any_weather, review(any_weather), enforce=True)[0]["value"], "both")

    def test_same_stock_clause_requires_a_matching_shop_relation(self):
        quote = "威利的鱼店每个营业日不限量卖给玩家"
        text = "新增暮光鲈。" + quote
        link = {"consumer": "g2", "producer": "g1", "field": "item_id", "quote": quote}
        shop = {"goal": "g2", "field": "shop", "value": "FishShop", "quote": quote}
        result = intent(goal(text, "item"), goal(quote, "shop"), settings=[shop], relations=[link])
        self.assertEqual(check_intent(result, text, MODULES), [])

        def item_claims(data):
            facts = routed_facts(data, review(data), enforce=True)
            return [f for f in facts if f["field"] == "shop_id"]

        self.assertEqual(item_claims(result), [])
        for intro, expected in (("我想改一下威利的鱼店。", []), ("我还想在皮埃尔的杂货店出售。", ["SeedShop"])):
            followup = intent(goal(intro + "\n" + text, "item"), goal(quote, "shop"),
                              settings=[shop], relations=[link])
            self.assertEqual([f["value"] for f in item_claims(followup)], expected)
        for change in ({"relations": []}, {"relations": [{**link, "producer": "g3"}]},
                       {"settings": [{**shop, "value": "SeedShop"}]},
                       {"settings": [shop, {**shop, "goal": "g1", "field": "shop_id"}]}):
            self.assertEqual(item_claims({**result, **change})[0]["value"], "FishShop")

    def test_quest_context_cannot_satisfy_a_shop_price(self):
        quote = "交齐后可领取 185 金"
        reward = {"entry": "g1", "field": "context", "value": 185, "evidence": quote, "reason": "任务奖励"}
        result = intent(goal(quote, "quest"), prices=[reward])
        self.assertEqual(check_intent(result, quote, MODULES), [])
        self.assertEqual(routed_prices(None, result, review(result), []), [])
        for change in ({"reason": ""}, {"value": 180}, {"evidence": "185"}, {"entry": "g2"},
                       {"field": "shop_price"}):
            self.assertTrue(check_intent({**result, "prices": [{**reward, **change}]}, quote, MODULES))
        overlap = intent(goal(quote, "quest"), goal(quote, "shop"), prices=[reward])
        self.assertIn("遗漏原文金额", "\n".join(check_intent(overlap, quote, MODULES)))
