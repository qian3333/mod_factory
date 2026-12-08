import copy
import io
import json
import os
import struct
import tempfile
import threading
import unittest
import zlib
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from mod_factory.__main__ import main
from mod_factory.content import check_plan
from mod_factory.icons import chunk, placeholder, render_icon, SIGNATURE, validate_icon
from mod_factory.modules import MODULES
from mod_factory.modules.defined import DefinedModule
from mod_factory.runner import read_json, write_json


ITEM = {
    "name": "月露糖", "description": "一颗轻巧的蓝色糖果，入口有薄荷香。",
    "shop_id": "SeedShop", "shop_price": 180, "sell_price": 90, "edibility": 6,
}
MOD_ID = "Demo.MoonCandy"
ITEM_ID = "Demo.MoonCandy_Item"
SKIN = {"name": "星蓝金枪鱼", "description": "蓝金配色。", "target_id": "tuna"}
RECIPE_MOD_ID = "Demo.ResinTorch"
RECIPE_ID = f"{RECIPE_MOD_ID}.CraftingRecipe"
RECIPE = {
    "name": "松脂火把", "description": "新增一条制作火把的配方。",
    "ingredients": {"388": 5, "92": 2}, "output_id": "93", "output_count": 2,
    "unlock": {"type": "default"},
}
RECIPE_ROW = "92 2 388 5/Home/93 2/false/default/松脂火把"
TORCH_CONDITIONS = {"goals": [{"goal": "g1", "checks": [], "unverified": [
    {"quote": "不改动原版火把配方", "reason": "原版配方的内容须与游戏数据对照。"},
]}]}
BATCH_ID = "Demo.MoonShop"
BATCH = {
    "name": "月光小铺", "description": "三件原创物品。",
    "entries": {
        "moon_candy": ITEM,
        "golden_fruit": {**ITEM, "name": "金萤果", "shop_id": "Saloon", "shop_price": 240, "sell_price": 120},
        "silver_leaf": {**ITEM, "name": "银叶", "shop_id": None, "shop_price": None, "sell_price": 20, "edibility": -300},
    },
}


def plan(item):
    return {"status": "ready", "item": item}


def intent(*prices, goal="新增月露糖。", skills=(), settings=()):
    def reply(context):
        module = context["module"]
        matches = skills or [(MODULES[module].CORE_SKILLS[0], goal)]
        return {"goals": [{"quote": context["request"], "meaning": goal, "kind": "implement", "module": module,
                           "skills": [{"id": name, "reason": reason} for name, reason in matches], "query": ""}],
                "requirements": [], "preferences": [], "prices": list(prices), "settings": list(settings)}
    return reply


def price(field, value, evidence, entry=None):
    return {"entry": entry, "field": field, "value": value, "evidence": evidence}


def model_output(shop_price=180, version="0.1.0", icon="assets/item.png", item=ITEM, mod_id=MOD_ID):
    item_id = f"{mod_id}_Item"
    texture = f"Mods/{mod_id}/Icon"
    return {
        "manifest": {
            "Name": item["name"], "Description": item["description"], "Author": mod_id.split(".")[0],
            "Version": version, "UniqueID": mod_id, "MinimumApiVersion": "4.4.0",
            "ContentPackFor": {"UniqueID": "Pathoschild.ContentPatcher", "MinimumVersion": "2.9.0"},
        },
        "content": {"Format": "2.9.0", "Changes": [
            {"Action": "Load", "Target": texture, "FromFile": icon},
            {"Action": "EditData", "Target": "Data/Objects", "Entries": {
                item_id: {"Name": item_id, "DisplayName": item["name"], "Description": item["description"],
                          "Price": item["sell_price"], "Edibility": item["edibility"], "Texture": texture,
                          "SpriteIndex": 0, "Type": "Basic", "Category": 0},
            }},
            {"Action": "EditData", "Target": "Data/Shops", "TargetField": [item["shop_id"], "Items"], "Entries": {
                item_id: {"Id": item_id, "ItemId": "(O)" + item_id, "Price": shop_price},
            }},
        ]},
    }


def skin_output(x=160):
    manifest = model_output()["manifest"]
    manifest.update(Name=SKIN["name"], Description=SKIN["description"], UniqueID="Demo.TunaSkin")
    return {"manifest": manifest, "content": {"Format": "2.9.0", "Changes": [{
        "Action": "EditImage", "Target": "Maps/springobjects", "FromFile": "assets/skin.png",
        "ToArea": {"X": x, "Y": 80, "Width": 16, "Height": 16}, "PatchMode": "Replace",
    }]}}


def recipe_output(row, version="0.1.0"):
    manifest = model_output(version=version)["manifest"]
    manifest.update(Name=RECIPE["name"], Description=RECIPE["description"], UniqueID=RECIPE_MOD_ID)
    return {"manifest": manifest, "content": {"Format": "2.9.0", "Changes": [{
        "Action": "EditData", "Target": "Data/CraftingRecipes", "Entries": {RECIPE_ID: row},
    }]}}


def batch_output(batch, version="0.1.0"):
    fixture = model_output(version=version)
    fixture["manifest"].update(Name=batch["name"], Description=batch["description"], UniqueID=BATCH_ID)
    patches, objects, shops = [], {}, {}
    for key, obj in batch["entries"].items():
        item_id, target = f"{BATCH_ID}_Item_{key}", f"Mods/{BATCH_ID}/Items/{key}"
        patches.append({"Action": "Load", "Target": target, "FromFile": f"assets/item_{key}.png"})
        objects[item_id] = {
            "Name": item_id, "Texture": target, "SpriteIndex": 0, "Type": "Basic", "Category": 0,
            "DisplayName": obj["name"], "Description": obj["description"], "Price": obj["sell_price"], "Edibility": obj["edibility"],
        }
        if obj["shop_id"] is not None:
            shops.setdefault(obj["shop_id"], {})[item_id] = {"Id": item_id, "ItemId": f"(O){item_id}", "Price": obj["shop_price"]}
    patches.append({"Action": "EditData", "Target": "Data/Objects", "Entries": objects})
    for shop, stock in shops.items():
        patches.append({"Action": "EditData", "Target": "Data/Shops", "TargetField": [shop, "Items"], "Entries": stock})
    fixture["content"]["Changes"] = patches
    return fixture


def sheet_png(tile_pixel):
    width, height = 384, 100
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    background = b"\xff\x00\x00\xff"
    tile_row = tile_pixel + b"\xff\xff\xff\x00" * 15
    previous = bytes(4 * width)
    rows = []
    for index in range(height):
        row = (background * 160 + tile_row + background * (width - 176)) if 80 <= index < 96 else background * width
        rows.append(b"\x02" + bytes((current - above) & 255 for current, above in zip(row, previous)))
        previous = row
    return SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def profile_asset(spec):
    if spec.filename.endswith(".png"):
        width, height = spec.width or 16, spec.height or 16
        header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
        row = b"\0" + b"\x77\x54\xc1\xff" * width
        return SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b"")
    if spec.filename.endswith(".tmx"):
        floor = ",".join(["1"] * 64)
        return (f'<map orientation="orthogonal" width="8" height="8" tilewidth="16" tileheight="16">'
                '<tileset firstgid="1" name="test" tilewidth="16" tileheight="16" tilecount="1" columns="1">'
                '<image source="tiles.png" width="16" height="16"/></tileset>'
                f'<layer name="Back" width="8" height="8"><data encoding="csv">{floor}</data></layer></map>').encode()
    if spec.filename.endswith(".ogg"):
        return b"OggS\0\x01vorbis"  # 只验证素材识别与打包，不播放音频。
    data = bytearray(1024)  # 模拟托管 PE 头，不代表已编译的 SMAPI DLL。
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 64)
    data[64:68] = b"PE\0\0"
    struct.pack_into("<H", data, 86, 0x2000)
    struct.pack_into("<H", data, 88, 0x10B)
    struct.pack_into("<I", data, 296, 1)
    return bytes(data)


class ModelServer(ThreadingHTTPServer):
    def __init__(self, replies):
        super().__init__(("127.0.0.1", 0), Handler)
        self.model = ModelReplies(replies)


class ModelReplies:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []

    def response(self, path, authorization, payload):
        self.calls.append((path, authorization, json.loads(payload)))
        reply = next(self.replies)
        if callable(reply):
            reply = reply(json.loads(self.calls[-1][2]["messages"][1]["content"]))
        content = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}).encode()

    def open(self, request, timeout):
        return io.BytesIO(self.response(request.selector, request.get_header("Authorization"), request.data))


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        request = self.rfile.read(int(self.headers["Content-Length"]))
        try:
            body = self.server.model.response(self.path, self.headers.get("Authorization"), request)
        except StopIteration:
            self.send_error(500, "Unexpected model request")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class HarnessTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        environment = patch.dict(os.environ, {"MOD_FACTORY_WORKSPACE": str(self.root),
                                              "MOD_FACTORY_API_KEY": "fixture-key-do-not-log", "NO_PROXY": "127.0.0.1",
                                              "MOD_FACTORY_WIKI_DIR": str(self.root / "empty-wiki")})
        environment.start()
        self.addCleanup(environment.stop)

    def start_provider(self, *replies):
        if os.environ.get("MOD_FACTORY_TEST_LOOPBACK") != "1":
            model = ModelReplies(replies)
            opener = patch("mod_factory.provider.build_opener", return_value=model)
            opener.start()
            self.addCleanup(opener.stop)
            self.api = ["--base-url", "http://127.0.0.1:1/v1", "--model", "fixture-chat"]
            return model
        server = ModelServer(replies)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.api = ["--base-url", f"http://127.0.0.1:{server.server_port}/v1", "--model", "fixture-chat"]
        return server.model

    def invoke(self, command, *args, expected=0):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), patch("sys.stderr", errors):
            status = main([command, *map(str, args)])
        self.assertEqual(status, expected, output.getvalue() + errors.getvalue())
        return output.getvalue()

    def create(self, *extra, expected=0):
        self.invoke("create", *self.api, "--output", self.root / "create", "--mod-id", MOD_ID,
                    "--request", "做一个月露糖，180 金卖给玩家。", *extra, expected=expected)
        return next((self.root / "create").glob("run-*"))

    def game_fixture(self):
        game = self.root / "game"
        patcher = game / "Patcher"
        patcher.mkdir(parents=True)
        (game / "StardewModdingAPI.exe").touch()
        (patcher / "ContentPatcher.dll").touch()
        (patcher / "manifest.json").write_text(json.dumps({"UniqueID": "Pathoschild.ContentPatcher", "Version": "2.9.1"}))
        return game, patcher

    def test_config_file_probe_and_four_legged_fish(self):
        fish_id = "Demo.FourLeggedFish"
        fish = {**ITEM, "name": "四条腿鱼", "description": "一条有四条腿的紫色鱼。",
                "shop_id": "FishShop", "shop_price": 100, "sell_price": 50}
        request_intent = intent(
            price("shop_price", 100, "玩家在商店购买它需要 100 金"), goal="在威利的鱼店上架四条腿鱼。",
            settings=[{"goal": "g1", "field": "shop_id", "value": "FishShop", "quote": "上架到威利的鱼店"}],
            skills=(("stardew-objects", "登记四条腿鱼。"), ("stardew-shops", "在威利的鱼店上架。")),
        )
        model = self.start_provider({"ok": True}, {"ok": True}, request_intent, plan(fish),
                                    model_output(100, item=fish, mod_id=fish_id))
        config = self.root / "config.json"
        write_json(config, {"url": self.api[1], "apikey": "local-config-fixture-key", "model": "config-model"})
        with patch.dict(os.environ), patch("mod_factory.__main__.MODEL_CONFIG", config):
            for name in ("MOD_FACTORY_BASE_URL", "MOD_FACTORY_MODEL", "MOD_FACTORY_API_KEY"):
                os.environ.pop(name, None)
            self.invoke("probe")
            self.invoke("probe", "--model", "explicit-model")
            self.invoke("create", "--mod-id", fish_id, "--request-file", "examples/four-legged-fish.txt",
                        "--icon", "examples/four-legged-fish.png", "--require", "shop_price=100", "--output", self.root / "fish")
        self.assertEqual([call[2]["model"] for call in model.calls], [
            "config-model", "explicit-model", "config-model", "config-model", "config-model",
        ])
        self.assertEqual({call[:2] for call in model.calls}, {("/v1/chat/completions", "Bearer local-config-fixture-key")})
        run = next((self.root / "fish").glob("run-*"))
        report = read_json(run / "report.json")
        self.assertEqual(report["item"], fish)
        fields = read_json(run / report["setting_sources"]["record"])["tasks"]["item"]["fields"]
        self.assertEqual((fields["shop_id"]["source"], fields["sell_price"]["source"]), ("request", "model"))
        self.assertEqual((fields["shop_price"]["source"], fields["shop_price"]["command"]), ("command", "--require shop_price=100"))
        self.assertEqual(fields["shop_price"]["evidence"][0]["quote"], "玩家在商店购买它需要 100 金")
        evidence = read_json(run / report["wiki"]["record"])
        first_input = json.loads(model.calls[2][2]["messages"][1]["content"])
        self.assertNotIn("wiki_evidence", first_input)
        plan_input = json.loads(model.calls[3][2]["messages"][1]["content"])
        author_input = json.loads(model.calls[4][2]["messages"][1]["content"])
        self.assertEqual(plan_input["wiki_evidence"], {k: v for k, v in evidence.items() if k != "gameplay_conditions"})
        self.assertEqual(plan_input["gameplay_conditions"], {"checks": [], "unverified": []})
        self.assertEqual(author_input["wiki_evidence"], evidence)
        self.assertEqual(evidence["gameplay_conditions"]["status"], "not_applicable")
        self.assertEqual(evidence["goals"][0]["decision"], "skill_only")
        self.assertEqual(read_json(run / "intent.json"), request_intent(first_input))
        self.assertEqual(report["price_requirements"], [{"entry": None, "field": "shop_price", "value": 100, "source": "explicit"}])
        for index in (2, 3):
            self.assertIn("星露谷物语 1.6 世界概述", model.calls[index][2]["messages"][0]["content"])
        self.assertNotIn("星露谷物语 1.6 世界概述", model.calls[4][2]["messages"][0]["content"])
        lookup = json.loads(model.calls[2][2]["messages"][1]["content"])["skill_catalog"]
        self.assertEqual(set(lookup), {"stardew-objects", "stardew-shops"})
        self.assertIn("Data/Shops", lookup["stardew-shops"])
        self.assertIn("# 商店上架", model.calls[2][2]["messages"][0]["content"])
        self.assertIn("# 商店上架", model.calls[3][2]["messages"][0]["content"])
        self.assertEqual(json.loads(model.calls[3][2]["messages"][1]["content"])["intent"]["prices"],
                         request_intent(first_input)["prices"])
        self.assertEqual(report["skills"], {
            "matched": request_intent(first_input)["goals"][0]["skills"], "plan": ["stardew-objects", "stardew-shops"],
            "author": ["content-patcher", "stardew-objects", "stardew-shops"],
        })
        self.assertNotIn("local-config-fixture-key", (run / "calls" / "001.json").read_text(encoding="utf-8"))
        with ZipFile(run / report["zip"]) as archive:
            self.assertEqual(archive.read(f"[CP] {fish_id}/assets/item.png"), Path("examples/four-legged-fish.png").read_bytes())

    def test_create_repair_revision_and_package(self):
        changed_item = {**ITEM, "shop_price": 220}
        server = self.start_provider(
            {"ok": True}, intent(), plan(ITEM), model_output(icon="assets/typo.png"), model_output(),
            intent(price("shop_price", 220, "购买价改成 220"), goal="修改商品购买价。"),
            plan({**changed_item, "sell_price": 85}), plan(changed_item), model_output(220, "0.1.1"),
        )
        self.invoke("probe", *self.api)
        source_icon = self.root / "upload.png"
        source_icon.write_bytes(placeholder())
        original = self.create("--icon", source_icon)
        first = read_json(original / "report.json")
        self.assertEqual(first.pop("module"), "item")
        write_json(original / "report.json", first)  # 模拟尚未记录模块的旧运行。
        self.assertEqual(first["model_calls"], 4)
        self.assertEqual(first["checks"], {"static": "passed", "game_data": "pending", "purchase": "pending"})
        self.assertNotIn("stardew-shops", first["skills"]["plan"])
        self.assertIn("stardew-shops", first["skills"]["author"])
        self.invoke("revise", *self.api, "--output", self.root / "revise", "--from-run", original,
                    "--allow", "shop_price", "--request", "只把购买价改成 220。")
        revised_folder = next((self.root / "revise").glob("run-*"))
        revised = read_json(revised_folder / "report.json")
        self.assertEqual(revised["module"], "item")
        self.assertEqual(revised["item"], changed_item)
        fields = read_json(revised_folder / revised["setting_sources"]["record"])["tasks"]["item"]["fields"]
        self.assertEqual([fields[k]["source"] for k in ("shop_price", "sell_price", "shop_id")], ["request", "previous", "previous"])
        self.assertEqual(first["pack_sha256"]["assets/item.png"], revised["pack_sha256"]["assets/item.png"])
        self.assertEqual(read_json(original / "report.json"), first)
        diff = (revised_folder / "changes.diff").read_text(encoding="utf-8")
        self.assertIn('+          "Price": 220', diff)
        self.assertIn('"Version": "0.1.1"', diff)
        with ZipFile(revised_folder / revised["zip"]) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(set(archive.namelist()), {
                f"[CP] {MOD_ID}/{name}" for name in ("content.json", "manifest.json", "assets/item.png")
            })
            validate_icon(archive.read(f"[CP] {MOD_ID}/assets/item.png"))
        self.assertEqual({call[:2] for call in server.calls}, {("/v1/chat/completions", "Bearer fixture-key-do-not-log")})
        self.assertIn("TargetField", server.calls[3][2]["messages"][0]["content"])
        recorded = (original / "calls" / "003.json").read_text(encoding="utf-8")
        self.assertIn("FromFile", recorded)
        self.assertNotIn("fixture-key-do-not-log", recorded)
        self.assertIn("超出修改范围", (revised_folder / "calls" / "002.json").read_text(encoding="utf-8"))

    def test_ai_icon_and_game_evidence(self):
        self.start_provider(intent(), plan(ITEM), {"palette": {"X": "#234567"}, "rows": ["." * 16] * 15 + ["X" * 16]}, model_output())
        run = self.create("--ai-icon")
        report = read_json(run / "report.json")
        self.assertEqual(report["icon_source"], "ai")
        game, patcher = self.game_fixture()
        self.invoke("launch", "--run", run, "--game-dir", game, "--content-patcher-dir", patcher, "--prepare-only")
        session = next((run / "game-tests").glob("test-*"))
        self.assertTrue((session / "Mods" / f"[CP] {MOD_ID}" / "assets" / "item.png").is_file())
        self.assertFalse((game / "Mods").exists())
        patches = model_output()["content"]["Changes"]
        objects = self.root / "Objects.json"
        shops = self.root / "Shops.json"
        objects.write_text(json.dumps(patches[1]["Entries"]), encoding="utf-8")
        entry = copy.deepcopy(patches[2]["Entries"][ITEM_ID])
        shops.write_text(json.dumps({"SeedShop": {"Items": [entry]}}))
        self.invoke("record-game", "--run", run, "--objects", objects, "--shops", shops, "--purchase", "passed")
        entry["Price"] = 1
        shops.write_text(json.dumps({"SeedShop": {"Items": [entry]}}))
        self.invoke("record-game", "--run", run, "--objects", objects, "--shops", shops, expected=1)
        reports = [read_json(path) for path in (run / "game-tests").glob("evidence-*/game-report.json")]
        self.assertEqual({result["game_data"] for result in reports}, {"passed", "failed"})
        self.assertEqual(read_json(run / "report.json")["checks"]["game_data"], "pending")
        (run / report["zip"]).write_bytes(b"truncated")
        self.invoke("launch", "--run", run, "--game-dir", game, "--content-patcher-dir", patcher, "--prepare-only", expected=1)
        self.invoke("record-game", "--run", run, "--objects", objects, "--shops", shops, expected=1)
        self.assertEqual(len(list((run / "game-tests").glob("test-*"))), 1)
        self.assertEqual(len(list((run / "game-tests").glob("evidence-*"))), 2)

    def test_interrupted_zip_write_never_publishes_a_partial_archive(self):
        self.start_provider(intent(), plan(ITEM), model_output())
        with patch("mod_factory.runner.ZipFile.write", side_effect=OSError("写入中断")):
            run = self.create(expected=1)
        report = read_json(run / "report.json")
        self.assertEqual((report["status"], report["message"]), ("failed", "写入中断"))
        self.assertFalse(list(run.glob("*.zip")))

    def test_retries_exhausted_never_package(self):
        self.start_provider(intent(), plan(ITEM), model_output(icon="../outside.png"), model_output(icon="../outside.png"))
        run = self.create("--retries", "1", expected=1)
        report = read_json(run / "report.json")
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["model_calls"], 4)
        self.assertFalse(list(run.glob("*.zip")))
        self.assertFalse((run / "pack").exists())

    def test_unsupported_request_stops_before_authoring(self):
        self.start_provider(intent(goal="新增一家自定义商店。"),
                            {"status": "unsupported", "reason": "物品模块尚未支持自定义商店。"})
        self.invoke("create", *self.api, "--mod-id", MOD_ID, "--request", "新增一家自定义商店。",
                    "--output", self.root / "create", expected=1)
        run = next((self.root / "create").glob("run-*"))
        report = read_json(run / "report.json")
        self.assertEqual(report["status"], "unsupported")
        self.assertEqual(report["model_calls"], 2)

    def test_user_price_guards_block_internally_consistent_wrong_pack(self):
        quote = "买糖时从钱包扣掉一百八十枚金币"
        model = self.start_provider(
            intent(price("shop_price", 180, "商店售价 180 金"), skills=(("stardew-skins", "替换贴图。"),)),
            intent(price("shop_price", 180, quote)),
            plan({**ITEM, "shop_price": 250}), plan({**ITEM, "shop_price": 250}),
        )
        self.invoke("create", *self.api, "--mod-id", MOD_ID, "--request", f"让玩家{quote}。",
                    "--retries", "1", "--output", self.root / "create", expected=1)
        run = next((self.root / "create").glob("run-*"))
        report = read_json(run / "report.json")
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["price_requirements"], [{"entry": None, "field": "shop_price", "value": 180, "source": "request"}])
        first_issues = "\n".join(read_json(run / "calls" / "001.json")["issues"])
        self.assertIn("原文", first_issues)
        self.assertIn("goals[0].skills[0].id", first_issues)
        self.assertIn("180", read_json(run / "calls" / "003.json")["issues"][0])
        self.assertEqual(len(model.calls), 4)
        self.assertFalse(list(run.glob("*.zip")))

    def test_register_only_item_does_not_load_shop_skill(self):
        ingredient = {**ITEM, "shop_id": None, "shop_price": None}
        candidate = model_output(item=ingredient)
        candidate["content"]["Changes"].pop()
        self.start_provider(intent(goal="只登记月露糖。", skills=(("stardew-objects", "登记物品。"),)),
                            plan(ingredient), candidate)
        self.invoke("create", *self.api, "--mod-id", MOD_ID, "--request", "只登记月露糖，不上架。",
                    "--output", self.root / "create")
        run = next((self.root / "create").glob("run-*"))
        self.assertEqual(read_json(run / "calls" / "002.json")["skills"], ["stardew-objects"])
        self.assertEqual(read_json(run / "calls" / "003.json")["skills"], ["content-patcher", "stardew-objects"])

    def test_batch_build_scoped_revision_and_export(self):
        bad_plan = copy.deepcopy(BATCH)
        bad_plan["entries"]["golden_fruit"]["shop_price"] = 250
        bad_pack = batch_output(BATCH)
        bad_pack["content"]["Changes"][-1]["Entries"][f"{BATCH_ID}_Item_silver_leaf"] = {
            "Id": f"{BATCH_ID}_Item_silver_leaf", "ItemId": f"(O){BATCH_ID}_Item_silver_leaf", "Price": 20,
        }
        revised = copy.deepcopy(BATCH)
        revised["entries"]["moon_candy"]["shop_price"] = 220
        bad_revision = copy.deepcopy(revised)
        bad_revision["entries"]["golden_fruit"]["sell_price"] = 80
        golden = {"palette": {"X": "#FF9900"}, "rows": ["X" * 16] * 16}
        silver = {"palette": {"X": "#ACACAC"}, "rows": ["X" * 16] * 16}
        model = self.start_provider(
            intent(price("shop_price", 180, "购买价 180 金", "moon_candy"),
                   price("sell_price", 20, "卖出价 20 金", "silver_leaf"), goal="新增三件物品。"),
            plan(bad_plan), plan(BATCH), bad_pack, batch_output(BATCH),
            intent(price("shop_price", 220, "购买价改成 220 金"), goal="修改月露糖的购买价。"),
            plan(bad_revision), plan(revised), batch_output(revised, "0.1.1"),
        )
        icons = {"moon_candy": placeholder(), "golden_fruit": render_icon(golden), "silver_leaf": render_icon(silver)}
        icon_args = []
        for key, data in icons.items():
            icon_file = self.root / f"{key}.png"
            icon_file.write_bytes(data)
            icon_args.extend(["--item-icon", f"{key}={icon_file}"])
        self.invoke("create", *self.api, "--mod-id", BATCH_ID, "--request-file", "examples/moon-shop-pack.txt",
                    "--output", self.root / "first", *icon_args,
                    "--require", "golden_fruit.shop_price=240")
        first = next((self.root / "first").glob("run-*"))
        report = read_json(first / "report.json")
        self.assertEqual(report["asset_sources"], {f"assets/item_{key}.png": "uploaded" for key in icons})
        self.assertEqual(len(model.calls), 5)
        self.assertEqual({(fact["entry"], fact["source"]) for fact in report["price_requirements"]}, {
            ("moon_candy", "request"), ("golden_fruit", "explicit"), ("silver_leaf", "request"),
        })
        self.assertIn("golden_fruit.shop_price", read_json(first / "calls" / "002.json")["issues"][0])
        self.assertIn("Entries", read_json(first / "calls" / "004.json")["issues"][0])
        self.invoke("revise", *self.api, "--from-run", first, "--entry", "moon_candy", "--allow", "shop_price",
                    "--request", "购买价改成 220 金。", "--output", self.root / "revised")
        second = next((self.root / "revised").glob("run-*"))
        second_report = read_json(second / "report.json")
        self.assertEqual(second_report["item"], revised)
        origins = read_json(first / report["setting_sources"]["record"])["tasks"]
        self.assertEqual(origins["golden_fruit"]["fields"]["shop_price"]["command"], "--require golden_fruit.shop_price=240")
        self.assertEqual(origins["silver_leaf"]["fields"]["sell_price"]["source"], "request")
        self.assertNotIn("evidence", origins["moon_candy"]["fields"]["sell_price"])
        self.assertIn("golden_fruit.sell_price", read_json(second / "calls" / "002.json")["issues"][0])
        for filename in report["asset_sources"]:
            self.assertEqual(report["pack_sha256"][filename], second_report["pack_sha256"][filename])
        with ZipFile(second / second_report["zip"]) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(len(archive.namelist()), 5)
            for key, data in icons.items():
                self.assertEqual(archive.read(f"[CP] {BATCH_ID}/assets/item_{key}.png"), data)
        game, patcher = self.game_fixture()
        self.invoke("launch", "--run", second, "--game-dir", game, "--content-patcher-dir", patcher, "--prepare-only")
        session = next((second / "game-tests").glob("test-*"))
        staged_assets = session / "Mods" / f"[CP] {BATCH_ID}" / "assets"
        self.assertEqual({asset.name for asset in staged_assets.iterdir()}, {
            "item_moon_candy.png", "item_golden_fruit.png", "item_silver_leaf.png",
        })

        exported_objects, exported_shops = self.root / "Objects.json", self.root / "Shops.json"
        changes = batch_output(revised, "0.1.1")["content"]["Changes"]
        objects = next(patch["Entries"] for patch in changes if patch["Target"] == "Data/Objects")
        shops = {patch["TargetField"][0]: {"Items": list(patch["Entries"].values())} for patch in changes if patch["Target"] == "Data/Shops"}
        write_json(exported_objects, objects)
        write_json(exported_shops, shops)
        self.invoke("record-game", "--run", second, "--objects", exported_objects, "--shops", exported_shops)
        hidden_id = f"{BATCH_ID}_Item_silver_leaf"
        shops["Saloon"]["Items"].append({"Id": hidden_id, "ItemId": f"(O){hidden_id}", "Price": 20})
        write_json(exported_shops, shops)
        self.invoke("record-game", "--run", second, "--objects", exported_objects, "--shops", exported_shops, expected=1)

    def test_skin_has_its_own_scope_and_pixel_evidence(self):
        extra_patch = skin_output()
        extra_patch["content"]["Changes"].append(model_output()["content"]["Changes"][1])
        model = self.start_provider(intent(goal="替换原版金枪鱼的贴图。"), {"status": "ready", "skin": SKIN},
                                    skin_output(x=159), extra_patch, skin_output())
        icon = self.root / "tuna.png"
        icon.write_bytes(render_icon({"palette": {"B": "#123456"}, "rows": ["B" + "." * 15] * 16}))
        self.invoke("create", *self.api, "--module", "skin", "--output", self.root / "skin", "--mod-id", "Demo.TunaSkin",
                    "--icon", icon, "--request", "只替换金枪鱼的物品贴图。")
        run = next((self.root / "skin").glob("run-*"))
        report = read_json(run / "report.json")
        self.assertEqual(report["module"], "skin")
        self.assertEqual(report["model_calls"], 5)
        self.assertEqual(report["checks"], {"static": "passed", "game_data": "pending", "appearance": "pending"})
        self.assertIn("ToArea", read_json(run / "calls" / "003.json")["issues"][0])
        self.assertIn("一个 EditImage", read_json(run / "calls" / "004.json")["issues"][0])
        self.assertIn("stardew-skins", read_json(run / "calls" / "005.json")["skills"])
        self.assertNotIn("stardew-objects", read_json(run / "calls" / "005.json")["skills"])
        with ZipFile(run / report["zip"]) as archive:
            self.assertEqual(archive.read("[CP] Demo.TunaSkin/assets/skin.png"), icon.read_bytes())
        self.invoke("revise", *self.api, "--from-run", run, "--allow", "shop_price", "--request", "改售价。", expected=1)
        self.assertEqual(len(model.calls), 5)
        game, patcher = self.game_fixture()
        with patch("mod_factory.game.subprocess.run") as launch:
            launch.return_value.returncode = 0
            output = self.invoke("launch", "--run", run, "--game-dir", game, "--content-patcher-dir", patcher)
        self.assertIn("patch export Maps/springobjects", output)
        self.assertNotIn("patch export Data/Objects", output)
        test_mods = Path(launch.call_args.kwargs["env"]["SMAPI_MODS_PATH"])
        self.assertTrue((test_mods / "[CP] Demo.TunaSkin" / "assets" / "skin.png").is_file())
        sheet = self.root / "sheet.png"
        sheet.write_bytes(sheet_png(b"\x12\x34\x56\xff"))
        self.invoke("record-game", "--run", run, "--texture", sheet, "--purchase", "passed", expected=1)
        self.invoke("record-game", "--run", run, "--texture", sheet, "--appearance", "passed")
        sheet.write_bytes(sheet_png(b"\x12\x34\x57\xff"))
        self.invoke("record-game", "--run", run, "--texture", sheet, expected=1)
        reports = [read_json(path) for path in (run / "game-tests").glob("evidence-*/game-report.json")]
        self.assertEqual({(result["game_data"], result["appearance"]) for result in reports}, {("passed", "passed"), ("failed", "pending")})

    def test_recipe_validates_plan_patch_and_game_exports(self):
        recipe_intent = intent(goal="添加制作松脂火把的配方。",
                               skills=(("stardew-crafting-recipes", "生成制作菜单配方。"),))
        invalid = {**RECIPE, "ingredients": {"NonexistentObject": 5}}
        bad_row = RECIPE_ROW.replace("93 2", "93 1")
        model = self.start_provider(recipe_intent, TORCH_CONDITIONS, {"status": "ready", "recipe": invalid},
                                    {"status": "ready", "recipe": RECIPE}, recipe_output(bad_row), recipe_output(RECIPE_ROW))
        args = [*self.api, "--module", "recipe", "--mod-id", RECIPE_MOD_ID,
                "--request-file", "examples/resin-torch-recipe.txt", "--output", self.root / "recipe"]
        self.invoke("create", *args, "--ai-icon", expected=1)
        self.assertEqual(model.calls, [])
        self.invoke("create", *args)
        run = next((self.root / "recipe").glob("run-*"))
        report = read_json(run / "report.json")
        self.assertEqual(report["recipe"], RECIPE)
        self.assertEqual(report["checks"], {"static": "passed", "game_data": "pending", "craft": "pending"})
        self.assertEqual(report["icon_source"], "none")
        self.assertEqual(report["asset_sources"], {})
        self.assertIn("NonexistentObject", read_json(run / "calls" / "003.json")["issues"][0])
        self.assertIn("93 2", read_json(run / "calls" / "005.json")["issues"][0])
        self.assertEqual(report["skills"]["author"], ["content-patcher", "stardew-crafting-recipes"])
        with ZipFile(run / report["zip"]) as archive:
            root = f"[CP] {RECIPE_MOD_ID}/"
            self.assertEqual(set(archive.namelist()), {root + "manifest.json", root + "content.json"})
            self.assertEqual(json.loads(archive.read(root + "content.json")), recipe_output(RECIPE_ROW)["content"])

        game, patcher = self.game_fixture()
        with patch("mod_factory.game.subprocess.run") as launch:
            launch.return_value.returncode = 0
            output = self.invoke("launch", "--run", run, "--game-dir", game, "--content-patcher-dir", patcher)
        self.assertIn("patch export Data/CraftingRecipes", output)
        mods = Path(launch.call_args.kwargs["env"]["SMAPI_MODS_PATH"])
        self.assertTrue((mods / f"[CP] {RECIPE_MOD_ID}" / "content.json").is_file())
        self.assertFalse((mods / f"[CP] {RECIPE_MOD_ID}" / "assets").exists())

        export = self.root / "crafting-recipes.json"
        write_json(export, {RECIPE_ID: RECIPE_ROW, "Torch": "388 1 92 2/Field/93/false/default/"})
        self.invoke("record-game", "--run", run, "--recipes", export, "--craft", "passed")
        write_json(export, {RECIPE_ID: bad_row})
        self.invoke("record-game", "--run", run, "--recipes", export, expected=1)
        records = [read_json(path) for path in (run / "game-tests").glob("evidence-*/game-report.json")]
        self.assertEqual({(record["game_data"], record["craft"]) for record in records}, {("passed", "passed"), ("failed", "pending")})

    def test_recipe_revision_keeps_id_and_validates_skill_unlock(self):
        recipe_intent = intent(goal="添加制作松脂火把的配方。")
        unlocked = {**RECIPE, "unlock": {"type": "skill", "skill": "Foraging", "level": 2}}
        bad_level = {**unlocked, "unlock": {**unlocked["unlock"], "level": 0}}
        self.start_provider(recipe_intent, TORCH_CONDITIONS, {"status": "ready", "recipe": RECIPE}, recipe_output(RECIPE_ROW),
                            intent(goal="改为采集 2 级解锁。"), {"status": "ready", "recipe": bad_level},
                            {"status": "ready", "recipe": unlocked},
                            recipe_output(RECIPE_ROW.replace("default", "s Foraging 2"), version="0.1.1"))
        self.invoke("create", *self.api, "--module", "recipe", "--mod-id", RECIPE_MOD_ID,
                    "--request-file", "examples/resin-torch-recipe.txt", "--output", self.root / "recipe")
        run = next((self.root / "recipe").glob("run-*"))
        self.invoke("revise", *self.api, "--from-run", run, "--allow", "unlock", "--request", "只修改为采集 2 级解锁。",
                    "--output", self.root / "revision")
        revision = next((self.root / "revision").glob("run-*"))
        self.assertIn("unlock.level", read_json(revision / "calls" / "002.json")["issues"][0])
        report = read_json(revision / "report.json")
        self.assertEqual(report["recipe"], unlocked)
        self.assertEqual(report["identity"]["recipe_id"], RECIPE_ID)
        self.assertEqual(report["identity"]["version"], "0.1.1")
        self.assertEqual(report["icon_source"], "none")
        self.assertEqual(read_json(run / "report.json")["recipe"], RECIPE)

    def test_defined_module_profiles_build_verified_archives(self):
        profiles = [module for module in MODULES.values() if isinstance(module, DefinedModule)]
        self.assertEqual(len(profiles), 31)
        condition_modules = {"npc", "event", "festival"}
        replies = []
        for module in profiles:
            plan = {"name": "离线模块样例", "description": "验证生成路径。", **module.example}
            reply = intent(goal=module.request, skills=((module.guide_skill, "使用当前内容领域的生成说明。"),))
            replies.append(reply)
            if module.KEY in condition_modules:
                checks = [] if module.KEY == "npc" else [{
                    "kind": "event_location", "module": module.KEY, "subject": None, "quote": "在公交站",
                    "expected": {"location": "BusStop"}}]
                replies.append({"goals": [{"goal": "g1", "checks": checks, "unverified": []}]})
            replies.append({"status": "ready", module.KEY: plan})
        provider = self.start_provider(*replies)
        game, patcher = self.game_fixture()
        for module in profiles:
            with self.subTest(module=module.KEY):
                directory = self.root / module.KEY
                directory.mkdir()
                args = []
                for key, spec in module.ASSETS.items():
                    source = directory / Path(spec.filename).name
                    source.write_bytes(profile_asset(spec))
                    args.extend(["--asset", f"{key}={source}"])
                mod_id = "Demo." + module.KEY
                self.invoke("create", *self.api, "--module", module.KEY, "--mod-id", mod_id,
                            "--request", module.request, "--output", directory, *args)
                run = next(directory.glob("run-*"))
                report = read_json(run / "report.json")
                self.assertEqual(report["status"], "built")
                self.assertEqual(report["model_calls"], 3 if module.KEY in condition_modules else 2)
                self.assertEqual(report["author_mode"], "compiled")
                self.assertEqual(report["skills"]["plan"], ["stardew-data-modules", module.guide_skill])
                self.assertEqual(report["checks"], {"game_data": "pending", "play": "pending", "static": "passed"})
                prefix = f"[CP] {mod_id}/"
                with ZipFile(run / report["zip"]) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(set(archive.namelist()), {prefix + name for name in report["pack_sha256"]}
                                     | report.get("companion_sha256", {}).keys())
                    content = json.loads(archive.read(prefix + "content.json"))
                    self.assertTrue(content["Changes"] or report["companion_sha256"])
                launch_args = ["--run", run, "--game-dir", game, "--content-patcher-dir", patcher, "--prepare-only"]
                if module.dependencies:
                    self.invoke("launch", *launch_args, expected=1)
                dependencies = []
                for key, version in module.dependencies.items():
                    source = directory / key
                    source.mkdir()
                    write_json(source / "manifest.json", {"UniqueID": key, "Version": version})
                    dependencies.extend(["--dependency-dir", source])
                self.invoke("launch", *launch_args, *dependencies)
                session = next((run / "game-tests").glob("test-*"))
                for name in report.get("companion_sha256", {}):
                    self.assertTrue((session / "Mods" / name).is_file())
                self.record_profile_exports(module, run, content["Changes"])
        self.assertEqual(len(provider.calls), 2 * len(profiles) + len(condition_modules))

    def record_profile_exports(self, module, run, changes):
        args = []
        for flag, index in module.exports.items():
            change = changes[index]
            fields = change.get("TargetField", ())
            exported = change.get("Entries", change.get("Fields", {}))
            if fields:
                exported = list(exported.values())
            for key in reversed(fields):
                exported = {key: exported}
            path = run / f"fixture-{flag}.json"
            write_json(path, exported)
            args.extend([f"--{flag}", path])
        self.invoke("record-game", "--run", run, "--play", "passed", *args)
        evidence_path = next((run / "game-tests").glob("evidence-*/game-report.json"))
        self.assertEqual(read_json(evidence_path)["game_data"], "passed" if args else "pending")

    def test_npc_social_archive_and_game_export_checks(self):
        suite = Path(__file__).resolve().parents[1] / "examples/playtests"
        request = suite / "requests/npc-social.txt"
        plan = read_json(suite / "project-npc-social.plan.json")["tasks"][0]["spec"]
        self.start_provider(intent(goal="新增制图师阿澜。", skills=(("stardew-story", "核对初见和日常送礼。"),)),
                            {"goals": [{"goal": "g1", "checks": [], "unverified": []}]},
                            {"status": "ready", "npc": plan})
        self.invoke("create", *self.api, "--module", "npc", "--request-file", request, "--mod-id", "Demo.Alan",
                    "--output", self.root, "--asset", f"sprite={suite / 'assets/alan-walk.png'}",
                    "--asset", f"portrait={suite / 'assets/alan-portrait.png'}")
        run, = self.root.glob("run-*")
        report = read_json(run / "report.json")
        key = report["identity"]["entry_id"]
        with ZipFile(run / report["zip"]) as archive:
            prefix = "[CP] Demo.Alan/"
            patches = {p["Target"]: p for p in json.loads(archive.read(prefix + "content.json"))["Changes"]}
            characters = patches["Data/Characters"]["Entries"]
            self.assertEqual(characters[key]["Gender"], "Female")
            tastes = patches["Data/NPCGiftTastes"]["Entries"]
            self.assertEqual(tastes[key].split("/")[1:10:2], ["66", "", "", "390", ""])
            dialogue = json.loads(archive.read(prefix + patches[f"Characters/Dialogue/{key}"]["FromFile"]))
            self.assertEqual(dialogue["Introduction"], "等雾散了，我带你认潮线。")
            self.assertEqual(dialogue["Mon"], "今天的潮线往东移了。")
            self.assertEqual(dialogue["AcceptGift_(O)66"], "它的颜色和退潮前的海一样。")
            self.assertEqual(dialogue["AcceptGift_(O)390"], "这块石头会压坏我的图纸。")
            self.assertEqual(json.loads(archive.read(prefix + "assets/schedule.json"))["spring"], "610 BusStop 22 5 2")
        flags = []
        for flag, values in (("characters", characters), ("dialogue-data", dialogue), ("gift-tastes", tastes)):
            path = self.root / f"{flag}.json"
            write_json(path, values)
            flags.extend(["--" + flag, path])
        self.invoke("record-game", "--run", run, *flags[:-2], expected=1)
        self.invoke("record-game", "--run", run, *flags)
        write_json(self.root / "gift-tastes.json", {"OtherNpc": tastes[key]})
        self.assertIn("failed", self.invoke("record-game", "--run", run, *flags, expected=1))
        write_json(self.root / "gift-tastes.json", tastes)
        del dialogue["AcceptGift_(O)390"]
        write_json(self.root / "dialogue-data.json", dialogue)
        self.assertIn("failed", self.invoke("record-game", "--run", run, *flags, expected=1))

    def test_npc_optional_fields_and_gift_conflicts(self):
        npc = MODULES["npc"]
        legacy = {"name": "阿澜", "description": "制图师。", **npc.example}
        empty = {"status": "ready", "npc": {**legacy, "gifts": []}}
        self.assertEqual(check_plan(npc, empty, legacy, ["gifts"]), [])
        self.assertTrue(check_plan(npc, empty, legacy, ["name"]))
        self.assertTrue(check_plan(npc, {"status": "ready", "npc": legacy}, empty["npc"], ["name"]))
        gift = {"item_id": "66", "taste": "love", "response": "谢谢你。"}
        for gifts, field in (([gift, {**gift, "taste": "hate"}], "66"), ([{**gift, "taste": "other"}], "taste"),
                             ([{**gift, "response": "one/two"}], "response"), ([{**gift, "item_id": "(O)66"}], "item_id"),
                             ({"66": "love"}, "gifts")):
            with self.subTest(gifts=gifts):
                errors = check_plan(npc, {"status": "ready", "npc": {**legacy, "gifts": gifts}})
                self.assertIn(field, " ".join(errors))

    def test_npc_route_archive_and_schedule_evidence(self):
        suite = Path(__file__).resolve().parents[1] / "examples/playtests"
        plan = read_json(suite / "project-npc-route.plan.json")["tasks"][0]["spec"]
        request = "给阿澜安排去海滩再回家的路线，雨天留在公交站。"
        route_only = {k: v for k, v in plan.items() if k not in ("gender", "gifts", "daily_line")}
        rain = {"kind": "npc_rain", "module": "npc", "subject": "阿澜", "quote": "雨天留在公交站",
                "expected": {"mode": "stay", "location": "BusStop"}}
        self.start_provider(intent(goal=request, skills=(("stardew-story", "核对日程。"),)),
                            {"goals": [{"goal": "g1", "checks": [rain], "unverified": []}]},
                            {"status": "ready", "npc": route_only})
        self.invoke("create", *self.api, "--module", "npc", "--request", request, "--mod-id", "Demo.Route",
                    "--output", self.root, "--asset", f"sprite={suite / 'assets/alan-walk.png'}",
                    "--asset", f"portrait={suite / 'assets/alan-portrait.png'}")
        run, = self.root.glob("run-*")
        report = read_json(run / "report.json")
        key = report["identity"]["entry_id"]
        with ZipFile(run / report["zip"]) as archive:
            prefix = "[CP] Demo.Route/"
            patches = {p["Target"]: p for p in json.loads(archive.read(prefix + "content.json"))["Changes"]}
            characters = patches["Data/Characters"]["Entries"]
            self.assertEqual(characters[key]["Home"][0]["Tile"], {"X": 22, "Y": 5})
            self.assertEqual(characters[key]["CanVisitIsland"], "FALSE")
            schedule = json.loads(archive.read(prefix + patches[f"Characters/schedules/{key}"]["FromFile"]))
        daily = "610 BusStop 22 5 2/900 Beach 13 39 2/1500 BusStop 22 5 3"
        self.assertEqual(schedule, {"spring": daily, "default": daily, "rain": "610 BusStop 22 5 2"})
        character_file, schedule_file = self.root / "characters.json", self.root / "schedule.json"
        write_json(character_file, characters)
        args = ["--run", run, "--characters", character_file]
        self.invoke("record-game", *args, expected=1)
        write_json(schedule_file, schedule)
        self.invoke("record-game", *args, "--schedule-data", schedule_file)
        for edited in ({k: v for k, v in schedule.items() if k != "rain"},
                       {**schedule, "rain": daily}, {**schedule, "rain2": daily}):
            write_json(schedule_file, edited)
            self.assertIn("failed", self.invoke("record-game", *args, "--schedule-data", schedule_file, expected=1))

    def test_npc_route_limits_and_weather_fallbacks(self):
        npc = MODULES["npc"]
        plan = {"name": "阿澜", "description": "制图师。", **npc.example, "home_x": 22, "home_y": 5}
        stop = {"time": 900, "stop": "Beach 13 39", "facing": 2}
        for field in ("daily_route", "rain_route"):
            for points in ([], [stop, stop], [stop, {**stop, "time": 810}], [{**stop, "time": 960}],
                           [{**stop, "time": 905}], [{**stop, "time": 2600}], [{**stop, "facing": 4}],
                           [{**stop, "stop": "Beach 999 999"}], [{**stop, "stop": "MissingMap 13 39"}]):
                with self.subTest(field=field, points=points):
                    self.assertTrue(npc.check_plan_fields({**plan, field: points}))
        self.assertTrue(npc.check_plan_fields({**plan, "home_x": 4, "daily_route": [stop]}))
        legacy = {**plan, "home_x": 4}
        self.assertEqual(npc.check_plan_fields(legacy), [])
        self.assertEqual(npc.generated(legacy, {})["assets/schedule.json"], {"default": "610 BusStop 4 5 2"})
        for field in ("daily_route", "rain_route"):
            spec = {**plan, field: [stop]}
            with self.subTest(field=field):
                self.assertEqual(check_plan(npc, {"status": "ready", "npc": spec}, plan, [field]), [])
                self.assertTrue(check_plan(npc, {"status": "ready", "npc": spec}, plan, ["name"]))
                schedule = npc.generated(spec, {})["assets/schedule.json"]
                if field == "daily_route":
                    self.assertEqual(schedule, {"spring": "900 Beach 13 39 2", "default": "900 Beach 13 39 2"})
                else:
                    self.assertEqual(schedule, {"spring": "610 BusStop 22 5 2", "default": "610 BusStop 22 5 2",
                                                "rain": "900 Beach 13 39 2"})

    def test_independent_image_description_does_not_generate_assets(self):
        description = {"subject": "四腿鱼", "silhouette": "圆形鱼身和四条腿", "viewpoint": "侧视",
                       "style": "像素图", "palette": ["#7754C1"], "width": 16, "height": 16, "transparent": True}
        model = self.start_provider({**description, "palette": ["purple"]}, description)
        self.invoke("describe-image", *self.api, "--request", "写一个紫色鱼的图片描述。", "--output", self.root / "descriptions")
        run = next((self.root / "descriptions").glob("run-*"))
        self.assertEqual(read_json(run / "image-description.json"), description)
        self.assertEqual(len(model.calls), 2)
        self.assertFalse((run / "pack").exists())
