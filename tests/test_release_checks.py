"""独立检查真实归档中的字段，并模拟编译器与旧检查同时出错。"""
import io
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from mod_factory.content import plan_identity
from mod_factory.modules import MODULES
from mod_factory.project_plan import task_identity
from mod_factory.provider import ChatProvider
from mod_factory.release_checks import verify_archive
from mod_factory.relations import check_relations
from mod_factory.setting_facts import direct_value


class ReleaseChecks(unittest.TestCase):
    def sample(self, key, change=None):
        module = MODULES[key]
        spec = {"name": "样例", "description": "说明。", **module.example}
        mod_id = "Example.Audit"
        pack = plan_identity(module, spec, task_identity(module, mod_id, "one"))
        candidate = module.compile(spec, pack)
        assets = {slot: a["icon"] for slot, a in module.asset_specs(spec, pack).items()}
        base = f"[CP] {mod_id}/"
        entries = {base + "manifest.json": candidate["manifest"], base + "content.json": candidate["content"]}
        entries.update({base + p: obj for p, obj in module.generated(spec, pack).items()})
        entries.update(module.sibling(spec, pack))
        if change:
            change(entries, base)
        stream = io.BytesIO()
        with ZipFile(stream, "w") as archive:
            for name in assets.values():
                archive.writestr(base + name, b"fixture")
            for name, value in entries.items():
                archive.writestr(name, json.dumps(value))
        # 禁止独立检查调用模块编译器。两个错误实现不能互相证明正确。
        with patch.object(type(module), "patches", create=True, side_effect=AssertionError("shared generator")):
            return verify_archive(stream, mod_id, [("one", key, spec, pack, assets)], {})

    def test_all_compiled_modules_have_release_checks(self):
        for key, module in MODULES.items():
            if hasattr(module, "compile"):
                with self.subTest(module=key):
                    self.assertGreater(self.sample(key)["tasks"]["one"], 0)

    def test_readback_rejects_changed_price_location_and_monster(self):
        def replace_price(files, prefix):
            shop = files[prefix + "content.json"]["Changes"][0]
            next(iter(shop["Entries"].values()))["Price"] = 999

        def replace_fish(files, prefix):
            edits = files[prefix + "content.json"]["Changes"]
            location = next(p for p in edits if p["Target"] == "Data/Locations")
            next(iter(location["Entries"].values()))["ItemId"] = "(O)388"

        def replace_monster(files, prefix):
            areas = files["[FTM] Example.Audit/content.json"]["Monster_Spawn_Settings"]["Areas"]
            areas[0]["MonsterTypes"][0]["MonsterName"] = "ghost"

        for module, change in (("shop", replace_price), ("fish", replace_fish), ("enemy", replace_monster)):
            with self.subTest(module=module), self.assertRaisesRegex(ValueError, "ZIP 玩法检查失败"):
                self.sample(module, change)

    def test_unambiguous_rules_and_link_types(self):
        self.assertEqual(direct_value("monster", "刷一只骷髅"), {"value": "Skeleton"})
        for text in ("不要骷髅", "最好是骷髅", "骷髅或者蝙蝠", "骷髅和蝙蝠"):
            self.assertEqual(direct_value("monster", text), {})
        self.assertEqual(direct_value("shop", "威利的鱼店出售"), {"value": "FishShop"})
        self.assertEqual(direct_value("home_tile", "家在公交站 12,9"), {"value": [12, 9]})
        quote = "给小兰写对白。"
        goals = [{"module": key, "quote": quote, "kind": "implement"} for key in ("npc", "dialogue")]
        link = {"producer": "g1", "consumer": "g2", "field": "npc", "quote": quote}
        self.assertFalse(check_relations([link], goals, quote))
        for wrong in ({"producer": "g9"}, {"field": "price"}, {"quote": "伪造引句"}):
            self.assertTrue(check_relations([{**link, **wrong}], goals, quote))

    def test_usage_is_optional_and_request_details_are_redacted(self):
        provider = ChatProvider("https://provider.example/path-secret", "demo", "key-secret", 5)
        response = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 99, "completion_tokens": 7, "extra": "private"}}
        with patch.object(provider.opener, "open", return_value=io.BytesIO(json.dumps(response).encode())):
            self.assertEqual(provider.complete("private", {}), "ok")
        event, = provider.events
        self.assertEqual((event["origin"], event["prompt_tokens"], event["completion_tokens"]),
                         ("https://provider.example", 99, 7))
        self.assertEqual(event["finish_reason"], "stop")
        self.assertGreaterEqual(event["elapsed_ms"], 0)
        self.assertNotIn("secret", json.dumps(event))
        self.assertNotIn("private", json.dumps(event))
