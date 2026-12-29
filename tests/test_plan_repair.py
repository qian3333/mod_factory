import io
import json
import unittest
from zipfile import ZipFile

from mod_factory.content import FORMAT, check_candidate
from mod_factory.modules import item
from mod_factory.guidance import for_task, project_scope_issues
from mod_factory.project_plan import checked_assignments, normalize_project_plan
from mod_factory.release_checks import verify_archive


MOD_ID = "Example.Sunset"


def sale(direct=False):
    goal, listing, exclude = "新增晚霞鱼。", "威利每天不限量出售。", "不需要在水中钓到。"
    evidence = {"request": goal + listing + exclude, "mode": "skills-only", "goals": [
        {"id": "g1", "module": "item", "quote": goal, "decision": "skill_only"},
        {"id": "g2", "module": "shop", "quote": listing, "decision": "skill_only"},
        {"id": "g3", "module": None, "quote": exclude, "decision": "exclude"},
    ]}
    product = {"name": "晚霞鱼", "description": "鱼鳞像晚霞。", "sell_price": 35, "edibility": -300,
               "category": "fish"}
    if direct:
        product.update(shop_id="FishShop", shop_price=120)
    shop = {"shop": "FishShop", "price": 120, "stock": None, "day": None, "item_id": {"from": "sunset"}}
    tasks = [
        {"id": "listing", "module": "shop", "spec": shop, "goals": [listing], "goal_ids": ["g2"],
         "assets": {}, "depends_on": []},
        {"id": "sunset", "module": "item", "spec": product, "goals": [goal, exclude], "goal_ids": ["g1", "g3"],
         "assets": {"icon": "fish_icon"}, "depends_on": []},
    ]
    return {"tasks": tasks, "uncovered": []}, evidence


class GoalOwnershipTests(unittest.TestCase):
    def test_approved_item_text_is_authoritative_but_patch_values_and_ids_still_checked(self):
        plan, evidence = sale()
        normalize_project_plan(plan, evidence)
        node = next(n for n in checked_assignments(plan, evidence["request"], MOD_ID) if n.module is item)
        result = node.compile()
        manifest = result["manifest"]
        changes = result["content"]["Changes"]
        self.assertEqual(check_candidate(item, result, node.spec, node.pack), [])
        self.assertEqual(manifest["Description"], node.spec["description"])
        manifest["UniqueID"] = "Other.Pack"
        objects = next(p["Entries"] for p in changes if p["Target"] == "Data/Objects")
        objects[node.pack["item_id"]]["Price"] += 1
        errors = " ".join(check_candidate(item, result, node.spec, node.pack))
        self.assertIn("UniqueID", errors)
        self.assertIn("Price", errors)

    def test_distinct_task_ids_can_quote_a_sentence_and_its_price_clause(self):
        for reverse in (True, False):
            plan, evidence = sale()
            stock, product = plan["tasks"]
            product["goals"][0] += stock["goals"][0]
            normalize_project_plan(plan, evidence)
            if reverse:
                plan["tasks"].reverse()
            nodes = checked_assignments(plan, evidence["request"], MOD_ID)
            self.assertEqual(len(nodes), 2)
            stock["goal_ids"] = product["goal_ids"]
            with self.assertRaisesRegex(ValueError, "重叠"):
                checked_assignments(plan, evidence["request"], MOD_ID)
            stock.pop("goal_ids")
            with self.assertRaisesRegex(ValueError, "重叠"):
                checked_assignments(plan, evidence["request"], MOD_ID)


def readback(nodes, changes):
    prefix = f"[CP] {MOD_ID}/"
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(prefix + "manifest.json", json.dumps({"UniqueID": MOD_ID}))
        archive.writestr(prefix + "content.json", json.dumps({"Format": FORMAT, "Changes": changes}))
        for node in nodes:
            for name in node.asset_paths().values():
                archive.writestr(prefix + name, b"fixture")
    tasks = [(n.key, n.module.KEY, n.spec, n.pack, n.asset_paths()) for n in nodes]
    return verify_archive(stream, MOD_ID, tasks, {})


class PlanRepair(unittest.TestCase):
    def test_runtime_quest_order_is_not_a_reverse_compile_dependency(self):
        for edge in ({"next_quest": {"from": "visit"}}, {"next_quests": [{"quest": {"from": "visit"}}]}):
            with self.subTest(edge=edge):
                parent = dict(id="net", module="quest", spec=edge, depends_on=[])
                child = dict(id="visit", module="quest", spec={"offer": "chain"}, depends_on=["net", "room"])
                plan = {"tasks": [parent, child]}
                normalize_project_plan(plan, {"goals": []})
                self.assertEqual(child["depends_on"], ["room"])
                self.assertEqual(parent["spec"], edge)
                child.update(depends_on=["net"], spec={"offer": "letter"})
                normalize_project_plan(plan, {"goals": []})
                self.assertEqual(child["depends_on"], ["net"])

    def test_separate_shop_owns_listing_and_preserves_exclusion(self):
        for direct in (False, True):
            with self.subTest(direct=direct):
                plan, evidence = sale(direct)
                normalize_project_plan(plan, evidence)
                nodes = checked_assignments(plan, evidence["request"], MOD_ID)
                product, shop = nodes
                self.assertEqual(shop.depends, ("sunset",))
                self.assertEqual(shop.spec["name"], product.spec["name"])
                self.assertIsNone(product.spec["shop_id"])
                self.assertIsNone(product.spec["shop_price"])
                self.assertEqual(product.goal_ids, ("g1",))
                scope = for_task(evidence, "item", product.goals, product.goal_ids)
                self.assertEqual([g["id"] for g in scope["goals"]], ["g1", "g3"])
                self.assertEqual(project_scope_issues(evidence, nodes, []), [])
                changes = [p for node in nodes for p in node.patches()]
                self.assertCountEqual([p["Target"] for p in changes if p["Action"] == "EditData"],
                                      ["Data/Objects", "Data/Shops"])
                self.assertEqual(readback(nodes, changes)["status"], "passed")
                obj = next(p for p in changes if p["Target"] == "Data/Objects")["Entries"][product.pack["item_id"]]
                self.assertEqual((obj["Price"], obj["Type"], obj["Category"]), (35, "Fish", -4))
                self.assertEqual(shop.spec["price"], 120)
                obj["Type"] = "Basic"
                with self.assertRaisesRegex(ValueError, "鱼类物品类型"):
                    readback(nodes, changes)

    def test_no_repair_on_price_or_restriction_conflict(self):
        for change in ({"price": 139}, {"stock": 2}, {"day": 4}, {"season": "Spring"},
                       {"start": 900, "end": 1200}):
            with self.subTest(change=change):
                plan, evidence = sale(True)
                plan["tasks"][0]["spec"].update(change)
                normalize_project_plan(plan, evidence)
                with self.assertRaisesRegex(ValueError, "写入冲突.*shop_price"):
                    checked_assignments(plan, evidence["request"], MOD_ID)

    def test_zip_rejects_duplicate_inventory_or_unrequested_fishing(self):
        plan, evidence = sale()
        normalize_project_plan(plan, evidence)
        nodes = checked_assignments(plan, evidence["request"], MOD_ID)
        item_id = nodes[0].pack["item_id"]
        changes = [p for node in nodes for p in node.patches()]
        for target, path, key, row, error in (
            ("Data/Shops", ["FishShop", "Items"], "duplicate", {"ItemId": "(O)" + item_id}, "同店同商品库存"),
            ("Data/Fish", [], item_id, "wrong", "不添加钓获规则"),
            ("Data/Locations", ["Beach", "Fish"], "wrong", {"ItemId": "(O)" + item_id}, "不添加钓获地点"),
        ):
            extra = {"Action": "EditData", "Target": target, "TargetField": path, "Entries": {key: row}}
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, error):
                readback(nodes, [*changes, extra])

    def test_preserves_separate_stores_and_explicit_text(self):
        plan, evidence = sale(True)
        plan["tasks"][0]["spec"].update(shop="SeedShop", name="另一个商店")
        normalize_project_plan(plan, evidence)
        product, shop = checked_assignments(plan, evidence["request"], MOD_ID)
        self.assertEqual(product.spec["shop_id"], "FishShop")
        self.assertEqual(shop.spec["name"], "另一个商店")
        self.assertEqual(shop.spec["shop"], "SeedShop")

    def test_never_invents_excluded_text_or_patches_unrelated_item(self):
        plan, evidence = sale()
        shop, product = plan["tasks"]
        product["goals"].pop()
        shop["spec"]["item_id"] = "388"
        normalize_project_plan(plan, evidence)
        self.assertNotIn("shop_id", product["spec"])
        self.assertEqual(product["goal_ids"], ["g1", "g3"])
        with self.assertRaises(ValueError) as caught:
            checked_assignments(plan, evidence["request"], MOD_ID)
        self.assertIn("方案遗漏需求片段", str(caught.exception))
        self.assertIn("缺少必填字段 shop_id", str(caught.exception))

    def test_unmodified_plan_reports_both_invalid_tasks(self):
        plan, evidence = sale()
        plan["tasks"][1]["spec"]["edibility"] = False
        with self.assertRaises(ValueError) as caught:
            checked_assignments(plan, evidence["request"], MOD_ID)
        for message in ("listing 方案无效", "缺少必填字段 description", "sunset 方案无效",
                        "shop_id", "shop_price", "edibility"):
            self.assertIn(message, str(caught.exception))


class OptionalMailAttachment(unittest.TestCase):
    def mail(self, **fields):
        spec = {"name": "春日问候", "description": "来自农场的问候。", "season": "Spring", "day": 2,
                "letter": "春日快乐！", **fields}
        task = {"id": "hello", "module": "mail", "goals": ["寄信"], "spec": spec, "assets": {}, "depends_on": []}
        return checked_assignments({"tasks": [task], "uncovered": []}, "寄信", MOD_ID)[0]

    def test_attachmentless_mail_and_zip_check(self):
        node = self.mail()
        changes = node.patches()
        key = node.pack["entry_id"]
        self.assertEqual(changes[0]["Entries"][key], "春日快乐！[#]春日问候")
        self.assertEqual(changes[1]["Entries"][key]["Actions"], [f"AddMail Current {key} tomorrow"])
        self.assertEqual(readback([node], changes)["status"], "passed")
        changes[0]["Entries"][key] = "春日快乐！%item id (O)388 1 %%[#]春日问候"
        with self.assertRaisesRegex(ValueError, "无附件信件"):
            readback([node], changes)

    def test_attachment_requires_both_fields(self):
        for fields in ({"item_id": "388"}, {"count": 1}, {"item_id": None, "count": None}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.mail(**fields)
        node = self.mail(item_id="388", count=2)
        self.assertEqual(readback([node], node.patches())["status"], "passed")
