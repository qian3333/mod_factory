"""独立检查真实归档中的字段，并模拟编译器与旧检查同时出错。"""
import io
import json
import unittest
from unittest.mock import PropertyMock, patch
from zipfile import ZipFile

from mod_factory.content import plan_identity
from mod_factory.modules import MODULES
from mod_factory.project_plan import Assignment, task_identity
from mod_factory.provider import ChatProvider
from mod_factory.release_checks import verify_archive
from mod_factory.relations import check_relations
from mod_factory.setting_facts import direct_value


def change_row(table, edit, suffix=""):
    def change(files, prefix):
        edits = files[prefix + "content.json"]["Changes"]
        entries = next(p["Entries"] for p in edits if p["Target"] == "Data/" + table)
        key, = [k for k in entries if k.endswith(suffix)]
        entries[key] = edit(entries[key])

    return change


class ReleaseChecks(unittest.TestCase):
    def sample(self, key, change=None, *, fields=None):
        module = MODULES[key]
        spec = {"name": "样例", "description": "说明。", **(module.example if fields is None else fields)}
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
        # patches 是实例字段。用属性拦截读取，防止检查器再次调用编译器。
        with patch.object(type(module), "patches", create=True, new_callable=PropertyMock,
                          side_effect=AssertionError("shared generator")):
            return verify_archive(stream, mod_id, [("one", key, spec, pack, assets)], {})

    def local_sample(self, key, fields, change=None):
        module = MODULES[key]
        mod_id = "Example.Audit"
        spec = {"name": "样例", "description": "说明。", **fields}
        pack = task_identity(module, mod_id, "one")
        node = Assignment("one", module, spec, pack, {}, (), ["样例"])
        candidate = node.compile()
        if change:
            change(candidate["content"]["Changes"])
        stream = io.BytesIO()
        base = f"[CP] {mod_id}/"
        with ZipFile(stream, "w") as archive:
            for name in node.asset_paths().values():
                archive.writestr(base + name, b"fixture")
            for filename, obj in candidate.items():
                archive.writestr(base + filename + ".json", json.dumps(obj))
        builder = "expected_patches" if key == "item" else "expected_patch"
        with patch.object(module, builder, side_effect=AssertionError("shared generator")):
            return verify_archive(stream, mod_id, [("one", key, spec, pack, node.asset_paths())], {})

    def test_item_readback_checks_optional_flags_edibility_and_category(self):
        basic = {"sell_price": 15, "shop_id": None, "shop_price": None, "edibility": -300}
        self.assertEqual(self.local_sample("item", basic)["status"], "passed")
        for category in MODULES["item"].CATEGORIES:
            with self.subTest(category=category):
                self.assertEqual(self.local_sample("item", {**basic, "category": category})["status"], "passed")
        spec = {**basic, "giftable": False, "trashable": True, "category": "fruit"}
        self.assertEqual(self.local_sample("item", spec)["status"], "passed")
        for field, value in (("CanBeGivenAsGift", True), ("CanBeTrashed", 1), ("Edibility", 5),
                             ("Category", -4), ("Type", "Fish")):
            def change(changes):
                objects = next(p["Entries"] for p in changes if p["Target"] == "Data/Objects")
                next(iter(objects.values()))[field] = value

            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "ZIP 玩法检查失败"):
                self.local_sample("item", spec, change)

    def test_recipe_readback_checks_pairs_unlock_and_resolved_output(self):
        spec = {"ingredients": {"-4": 1, "388": 3}, "output_id": "93", "output_count": 2,
                "unlock": {"type": "default"}}
        self.assertEqual(self.local_sample("recipe", spec)["status"], "passed")
        spec.update(output_id="Example.Audit_Item_product", unlock={"type": "skill", "skill": "Mining", "level": 5})
        self.assertEqual(self.local_sample("recipe", spec)["status"], "passed")
        for index, replacement in ((0, "-4 1 388 50"), (0, "-4 1 -4 3"), (0, "-4 1 388 3 390"),
                                   (2, "93 2"), (2, "Example.Audit_Item_product 1"),
                                   (4, "default"), (4, "s Mining 6")):
            def change(changes):
                entries = changes[0]["Entries"]
                key = next(iter(entries))
                parts = entries[key].split("/")
                parts[index] = replacement
                entries[key] = "/".join(parts)

            with self.subTest(index=index, replacement=replacement), self.assertRaisesRegex(ValueError, "配方"):
                self.local_sample("recipe", spec, change)

    def test_skin_readback_checks_original_coordinates_action_and_replacement_mode(self):
        for target in MODULES["skin"].SPRITES:
            with self.subTest(target=target):
                self.assertEqual(self.local_sample("skin", {"target_id": target})["status"], "passed")
        for field, value in (("Action", "Load"), ("PatchMode", "Overlay"),
                             ("ToArea", {"X": 0, "Y": 0, "Width": 16, "Height": 16})):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "贴图"):
                self.local_sample("skin", {"target_id": "tuna"}, lambda patches: patches[0].update({field: value}))

    def test_cooking_checks_ingredient_pairs_servings_and_unlock(self):
        self.assertEqual(self.sample("cooking")["status"], "passed")
        spec = {"input_1": "Example.Audit_fish_rain", "count_1": 2, "input_2": "246", "count_2": 1,
                "output_id": "Example.Audit_Item_cake", "servings": 3, "farming_level": 3}
        self.assertEqual(self.sample("cooking", fields=spec)["status"], "passed")
        source, product = spec["input_1"], spec["output_id"]
        for index, replacement in ((0, f"246 2 {source} 1"), (0, f"246 1 {source}"), (0, "246 1 246 2"),
                                   (1, "1 2"), (2, product), (2, f"{product} 1"), (2, "211 3"),
                                   (3, "default"), (3, "s Farming 4"), (4, "错误名称"), (4, "样例/额外字段")):
            def edit(row):
                parts = row.split("/")
                parts[index] = replacement
                return "/".join(parts)

            with self.subTest(index=index, replacement=replacement), self.assertRaisesRegex(ValueError, "配方"):
                self.sample("cooking", change_row("CookingRecipes", edit), fields=spec)

    def test_quest_checks_delivery_quantity_and_reward_letter(self):
        spec = {**MODULES["quest"].example, "item_id": "Example.Audit_Item_cake", "count": 2,
                "reward_item": "Example.Audit_fish_rain", "reward_count": 3, "reward": 380}
        self.assertEqual(self.sample("quest", fields=spec)["status"], "passed")
        for table, suffix, original, replacement in (
            ("Quests", "", "ItemDelivery", "LostItem"),
            ("Quests", "", "cake 2", "cake"),
            ("Quests", "", "cake 2", "cake 4"),
            ("Quests", "", "cake 2", "cake 2 4"),
            ("Quests", "", "cake 2", "other 2"),
            ("Quests", "", "/380/", "/0/"),
            ("Quests", "", "_reward tomorrow", "_other tomorrow"),
            ("mail", "_reward", "rain 3 %%", "rain %%"),
            ("mail", "_reward", "rain 3 %%", "rain 1 %%"),
            ("mail", "_reward", "rain 3 %%", "rain 3 %%%item id (O)388 1 %%"),
        ):
            def edit(row):
                self.assertIn(original, row)
                return row.replace(original, replacement)

            with self.subTest(table=table, replacement=replacement), self.assertRaisesRegex(ValueError, "ZIP 玩法检查失败"):
                self.sample("quest", change_row(table, edit, suffix), fields=spec)

    def test_quest_other_targets_and_default_reward_count(self):
        base = {"offer": "chain", "objective": "完成委托。", "reward": 90}
        for fields in ({"kind": "visit", "destination": "Beach"},
                       {"kind": "slay", "monster": "Skeleton", "count": 3},
                       {"kind": "lost", "item_id": "388", "npc": "Robin", "destination": "Town",
                        "find_x": 5, "find_y": 7, "thanks": "谢谢。", "reward_item": "390", "reward": 0}):
            with self.subTest(kind=fields["kind"]):
                self.assertEqual(self.sample("quest", fields={**base, **fields})["status"], "passed")

    def test_quest_letter_checks_offer_date_progress_and_quest_reference(self):
        spec = {**MODULES["quest"].example, "after_event": "739330"}
        self.assertEqual(self.sample("quest", fields=spec)["status"], "passed")
        for field, value in (("Trigger", "DayStarted"), ("Actions", []), ("Condition", "SEASON_DAY Spring 2"),
                             ("Condition", "SEASON_DAY Spring 3, PLAYER_HAS_SEEN_EVENT Current 739330")):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "任务信"):
                self.sample("quest", change_row("TriggerActions", lambda row: {**row, field: value}), fields=spec)
        change = change_row("mail", lambda row: row.replace("%item quest ", "%item quest wrong_"))
        with self.assertRaisesRegex(ValueError, "任务信引用"):
            self.sample("quest", change, fields=spec)

    def test_npc_birth_and_explicit_gender_come_from_the_character_row(self):
        spec = {**MODULES["npc"].example, "birth_season": "Summer", "birth_day": 17, "gender": "Female"}
        self.assertEqual(self.sample("npc", fields=spec)["status"], "passed")
        for field, value, issue in (("BirthSeason", "Spring", "生日"), ("BirthDay", 18, "生日"),
                                    ("BirthDay", "17", "生日"), ("Gender", "Male", "性别")):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, issue):
                self.sample("npc", change_row("Characters", lambda actor: {**actor, field: value}), fields=spec)
        missing = change_row("Characters", lambda actor: {k: v for k, v in actor.items() if k != "Gender"})
        with self.assertRaisesRegex(ValueError, "性别"):
            self.sample("npc", missing, fields={**spec, "gender": "Undefined"})
        self.assertEqual(self.sample("npc")["status"], "passed")

    def test_npc_gift_tastes_check_every_partition_even_when_dialogue_is_correct(self):
        gifts = [("66", "love"), ("Example.Audit_fish_rain", "love"), ("388", "like"),
                 ("382", "dislike"), ("390", "hate"), ("771", "neutral")]
        spec = {**MODULES["npc"].example, "gifts": [
            {"item_id": item, "taste": taste, "response": f"收到 {item}。"} for item, taste in gifts]}
        self.assertEqual(self.sample("npc", fields=spec)["status"], "passed")
        reorder = change_row("NPCGiftTastes", lambda s: s.replace(
            "66 Example.Audit_fish_rain", "Example.Audit_fish_rain 66"))
        self.assertEqual(self.sample("npc", reorder, fields=spec)["status"], "passed")
        for edits in ({1: "382 Example.Audit_fish_rain", 5: "66"}, {1: "66"}, {3: "388 388"},
                      {5: "382 390"}, {7: ""}, {9: "771 92"}, {10: "66"}):
            def edit(row):
                fields = row.split("/")
                for index, value in edits.items():
                    fields[index] = value
                return "/".join(fields)

            with self.subTest(edits=edits), self.assertRaisesRegex(ValueError, "礼物偏好"):
                self.sample("npc", change_row("NPCGiftTastes", edit), fields=spec)
        with self.assertRaisesRegex(ValueError, "礼物偏好"):
            self.sample("npc", change_row("NPCGiftTastes", lambda s: s + "/66"), fields=spec)

    def test_npc_gift_row_matches_the_character_and_explicit_empty_list(self):
        def wrong_owner(files, prefix):
            edits = files[prefix + "content.json"]["Changes"]
            entries = next(p["Entries"] for p in edits if p["Target"] == "Data/NPCGiftTastes")
            entries["OtherNpc"] = entries.pop(next(iter(entries)))

        def unrequested(files, prefix):
            edits = files[prefix + "content.json"]["Changes"]
            actor = next(p["Entries"] for p in edits if p["Target"] == "Data/Characters")
            edits.append({"Action": "EditData", "Target": "Data/NPCGiftTastes",
                          "Entries": {next(iter(actor)): "好/66/好//好//好//好//"}})

        spec = {**MODULES["npc"].example, "gifts": []}
        self.assertEqual(self.sample("npc", fields=spec)["status"], "passed")
        with self.assertRaisesRegex(ValueError, "礼物偏好"):
            self.sample("npc", wrong_owner, fields=spec)
        with self.assertRaisesRegex(ValueError, "礼物偏好"):
            self.sample("npc", unrequested)
        with self.assertRaisesRegex(ValueError, "礼物偏好"):
            self.sample("npc", change_row("NPCGiftTastes", lambda s: s.replace("//", "/66/", 1)), fields=spec)

    def test_readback_is_independent_of_compiler_category_and_area_tables(self):
        spec = {"sell_price": 15, "shop_id": None, "shop_price": None, "edibility": -300, "category": "fruit"}
        with patch.dict(MODULES["item"].CATEGORIES, fruit=-4), self.assertRaisesRegex(ValueError, "物品类别"):
            self.local_sample("item", spec)
        targets = MODULES["skin"].TARGETS
        with patch.dict(targets, tuna=targets["wood"]), self.assertRaisesRegex(ValueError, "替换贴图"):
            self.local_sample("skin", {"target_id": "tuna"})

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
