import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from mod_factory import __main__ as cli
from mod_factory.content import FORMAT, expected_manifest
from mod_factory.modules import MODULES, item, recipe
from mod_factory.project import project_lock
from mod_factory.project_plan import checked_assignments, contract, task_identity
from mod_factory.runner import ROOT, read_json, sha256, write_json


MOD = "Demo.Carving"
FIXTURE = ROOT / "examples/playtests/project-item-recipe.json"


def task(key, module, spec, goal, **assets):
    return {"id": key, "module": module, "goals": [goal], "spec": spec, "assets": assets, "depends_on": []}


def wood_plan():
    brief = read_json(FIXTURE)["input"]["request"]
    item_goal, rest = brief.split("玩家默认学会")
    recipe_goal = "玩家默认学会" + rest
    line = "给潘妮添加周一四心对白。"
    tasks = [
        task("wood", "item", {"name": "四条腿鱼木雕", "description": "紫色的木雕。", "shop_id": "FishShop",
             "shop_price": 100, "sell_price": 40, "edibility": -300}, item_goal, icon="icon"),
        task("craft", "recipe", {"name": "雕刻四条腿鱼", "description": "制作两个木雕。", "output_id": {"from": "wood"},
             "output_count": 2, "ingredients": {"388": 4, "92": 3}, "unlock": {"type": "default"}}, recipe_goal),
        task("talk", "dialogue", {"name": "周一对白", "description": "潘妮的问候。", **MODULES["dialogue"].example}, line),
    ]
    return brief + line, {"tasks": tasks, "uncovered": []}


def author_reply(key, plan):
    producer = next(t for t in plan["tasks"] if t["id"] == key)
    module = MODULES[producer["module"]]
    pack = task_identity(module, MOD, key)
    spec = producer["spec"]
    if module is item:
        changes = list(item.expected_patches(spec, pack).values())
    else:
        spec = {**spec, "output_id": task_identity(item, MOD, "wood")["item_id"]}
        changes = [recipe.expected_patch(spec, pack)]
    return {"manifest": expected_manifest(spec, pack), "content": {"Format": FORMAT, "Changes": changes}}


def response_body(reply):
    if isinstance(reply, dict) and "delay" in reply:
        time.sleep(reply["delay"])
        reply = {}
    return json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()


def offline_worker():
    from mod_factory import project_worker
    script = Path(os.environ["PROJECT_TEST_SCRIPT"])

    def open_request(request, timeout):
        fixture = read_json(script)
        fixture["calls"].append(json.loads(request.data))
        reply = fixture["replies"].pop(0) if fixture["replies"] else 418
        write_json(script, fixture)
        if isinstance(reply, int):
            raise HTTPError(request.full_url, reply, "fixture", {}, None)
        return io.BytesIO(response_body(reply))

    with patch("mod_factory.provider.build_opener", return_value=SimpleNamespace(open=open_request)):
        project_worker.main()


class Replies(BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        reply = self.server.replies.pop(0) if self.server.replies else 418
        if isinstance(reply, int):
            self.send_error(reply)
            return
        body = response_body(reply)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def log_message(self, *_):
        pass


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "project"
        self.request, self.plan = wood_plan()
        self.icon = FIXTURE.parent / read_json(FIXTURE)["input"]["files"][0]
        self.script = None
        if os.environ.get("MOD_FACTORY_TEST_LOOPBACK") == "1":
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Replies)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.addCleanup(self.server.server_close)
            self.addCleanup(self.server.shutdown)
        else:
            self.server = SimpleNamespace(server_port=1)
            self.script = self.root.parent / "transport.json"
            self.enterContext(patch.dict(os.environ, {"PROJECT_TEST_SCRIPT": str(self.script)}))
            real_run = subprocess.run

            def start_worker(cmd, **options):
                self.assertEqual(cmd[1:], ["-m", "mod_factory.project_worker"])
                code = "import sys; sys.path.insert(0, sys.argv[1]); from test_projects import offline_worker; offline_worker()"
                return real_run([sys.executable, "-c", code, str(ROOT / "tests")], **options)

            self.enterContext(patch("mod_factory.project.subprocess.run", side_effect=start_worker))
        self.server.replies, self.server.calls = [], []
        self.api = ["--base-url", f"http://127.0.0.1:{self.server.server_port}/v1", "--model", "fixture"]
        self.enterContext(patch.dict(os.environ, {"MOD_FACTORY_API_KEY": "project-fixture-secret", "NO_PROXY": "127.0.0.1"}))
        self.enterContext(patch.object(cli, "MODEL_CONFIG", self.root.parent / "unused-config.json"))

    def invoke(self, operation, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        if self.script:
            write_json(self.script, {"replies": self.server.replies, "calls": self.server.calls})
        with redirect_stdout(out), redirect_stderr(err):
            result = cli.main(["project", operation, "--project", str(self.root), *map(str, args)])
        if self.script:
            fixture = read_json(self.script)
            self.server.replies, self.server.calls = fixture["replies"], fixture["calls"]
        self.assertEqual(result, expected, err.getvalue() or out.getvalue())
        return read_json(self.root / "project.json")

    def new(self, *args, expected=0, with_icon=True, from_file=False):
        options = ["--asset", f"icon={self.icon}"] if with_icon else []
        if from_file:
            source = self.root.parent / "plan.json"
            write_json(source, self.plan)
            options += ["--plan", source]
        return self.invoke("new", *self.api, "--request", self.request, "--mod-id", MOD, "--retries", 0,
                           *options, *args, expected=expected)

    def test_upstream_and_consumer_failures_resume_and_publish_once(self):
        self.server.replies.extend([self.plan, {}])
        state = self.new(expected=1)
        self.assertEqual(state["tasks"]["wood"]["status"], "failed")
        self.assertEqual(state["tasks"]["craft"]["status"], "blocked")
        self.assertEqual(state["tasks"]["craft"]["attempts"], [])
        self.assertEqual(state["tasks"]["talk"]["status"], "succeeded")
        self.assertFalse((self.root / "releases").exists())
        prompt = self.server.calls[0]["messages"]
        self.assertIn("星露谷", prompt[0]["content"])
        self.assertEqual(set(json.loads(prompt[1]["content"])["modules"]), set(MODULES))
        self.invoke("resume", *self.api, expected=1)
        self.assertEqual(len(self.server.calls), 2)
        self.server.replies.extend([author_reply("wood", self.plan), {}])
        state = self.invoke("resume", *self.api, "--retry", "wood", expected=1)
        original = state["tasks"]["wood"]["digest"]
        self.assertEqual(state["tasks"]["craft"]["status"], "failed")
        self.server.replies.append(author_reply("craft", self.plan))
        state = self.invoke("resume", *self.api, "--retry", "craft")
        self.assertEqual(state["tasks"]["wood"]["digest"], original)
        self.assertEqual([len(state["tasks"][key]["attempts"]) for key in ("wood", "craft", "talk")], [2, 2, 1])
        self.assertEqual(state["release"]["checks"]["game"], "pending")
        archive_path = self.root / state["release"]["zip"]
        with ZipFile(archive_path) as z:
            prefix = "[CP] Demo.Carving/"
            changes = json.loads(z.read(prefix + "content.json"))["Changes"]
            shop = next(p for p in changes if p["Target"] == "Data/Shops")
            object_id, = shop["Entries"]
            self.assertEqual(shop["Entries"][object_id]["Price"], 100)
            craft = next(p for p in changes if p["Target"] == "Data/CraftingRecipes")
            self.assertIn("92 3 388 4/Home/" + object_id + " 2/", next(iter(craft["Entries"].values())))
            self.assertEqual(z.read(prefix + "assets/item_wood.png"), self.icon.read_bytes())
        self.assertEqual(self.invoke("resume")["release"], state["release"])
        self.assertEqual(sha256(archive_path.read_bytes()), state["release"]["sha256"])
        self.assertEqual(len(list(archive_path.parent.glob("*.zip"))), 1)
        for file in self.root.rglob("*.json"):
            self.assertNotIn(b"project-fixture-secret", file.read_bytes())

    def test_missing_icon_and_service_failure_do_not_stop_local_task(self):
        st = self.new(expected=1, with_icon=False, from_file=True)
        self.assertEqual(st["tasks"]["wood"]["status"], "waiting_input")
        self.assertEqual(st["tasks"]["talk"]["status"], "succeeded")
        self.assertFalse(self.server.calls)
        self.invoke("asset", "--asset", f"icon={self.icon}")
        self.server.replies.append(401)
        st = self.invoke("resume", *self.api, expected=1)
        self.assertEqual(st["service_error"]["kind"], "configuration")
        self.invoke("resume", *self.api, expected=1)
        self.assertEqual(len(self.server.calls), 1)
        self.server.replies.extend([author_reply("wood", self.plan), author_reply("craft", self.plan)])
        self.assertEqual(self.invoke("resume", *self.api, "--retry", "@service")["status"], "built")

    def load_fish_case(self):
        self.request = (FIXTURE.parent / "requests/07-fish-shop.txt").read_text(encoding="utf-8").strip()
        self.plan = read_json(FIXTURE.parent / "project-fish-shop.plan.json")

    def test_fish_and_shop_share_game_object_after_missing_icon_is_supplied(self):
        self.load_fish_case()
        self.plan["tasks"].reverse()
        self.server.replies.append(self.plan)
        st = self.new(expected=1, with_icon=False)
        self.assertEqual(st["tasks"]["purple_fish"]["status"], "waiting_input")
        shop = st["tasks"]["willy_stock"]
        self.assertEqual(shop["depends_on"], ["purple_fish"])
        self.assertEqual((shop["status"], shop["attempts"]), ("blocked", []))
        self.invoke("asset", "--asset", f"icon={self.icon}")
        st = self.invoke("resume", *self.api)
        self.assertEqual(len(self.server.calls), 1)
        self.assertEqual(st["release"]["checks"], {"static": "passed", "game": "pending"})
        with ZipFile(self.root / st["release"]["zip"]) as archive:
            prefix = f"[CP] {MOD}/"
            changes = json.loads(archive.read(prefix + "content.json"))["Changes"]
            self.assertEqual(len(changes), 5)
            by_target = {p["Target"]: p for p in changes}
            (fish_id, fish), = by_target["Data/Objects"]["Entries"].items()
            self.assertEqual((fish["DisplayName"], fish["Type"], fish["Category"], fish["Price"]),
                             ("四条腿鱼", "Fish", -4, 40))
            texture = by_target[fish["Texture"]]
            self.assertEqual(archive.read(prefix + texture["FromFile"]), self.icon.read_bytes())
            details = by_target["Data/Fish"]["Entries"][fish_id].split("/")
            self.assertEqual((details[1], details[5], details[7]), ("40", "900 1600", "rainy"))
            location = by_target["Data/Locations"]
            self.assertEqual(location["TargetField"], ["Beach", "Fish"])
            spawn = location["Entries"][fish_id]
            self.assertEqual((spawn["ItemId"], spawn["Season"], spawn["Chance"]), ("(O)" + fish_id, "Summer", 0.4))
            inventory = by_target["Data/Shops"]
            self.assertEqual(inventory["TargetField"], ["FishShop", "Items"])
            (stock_id, row), = inventory["Entries"].items()
            self.assertEqual(row, {"Id": stock_id, "ItemId": spawn["ItemId"], "Price": 100})

    def test_shop_reference_and_optional_limits(self):
        self.load_fish_case()
        spec = self.plan["tasks"][1]["spec"]
        for ref in ({"from": "willy_stock"}, {"from": "missing"}, {"from": "purple_fish", "id": 1},
                    "(O)fake", f"{MOD}_fish_purple_fish"):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                spec["item_id"] = ref
                checked_assignments(self.plan, self.request, MOD)
        spec["item_id"] = {"from": "purple_fish"}
        for field, value in (("stock", 0), ("day", 29), ("stock", True)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                spec[field] = value
                checked_assignments(self.plan, self.request, MOD)
            spec[field] = None
        for day, stock in ((5, None), (None, 2), (5, 2)):
            with self.subTest(day=day, stock=stock):
                spec.update(day=day, stock=stock)
                _, shop = checked_assignments(self.plan, self.request, MOD)
                row, = shop.patches()[0]["Entries"].values()
                self.assertEqual(row.get("Condition"), "DAY_OF_MONTH 5" if day else None)
                self.assertEqual(row.get("AvailableStock"), stock)

    def test_deadline_and_uncommitted_output(self):
        self.server.replies.append({"delay": 2.5})
        st = self.new("--task-timeout", 1, expected=1, from_file=True)
        self.assertEqual(st["tasks"]["wood"]["kind"], "deadline")
        self.assertEqual(st["tasks"]["talk"]["status"], "succeeded")
        directory = self.root / st["tasks"]["wood"]["attempts"][0]["directory"]
        write_json(directory / "fragment.json", {"changes": [], "files": {}})
        st["tasks"]["wood"]["status"] = "running"
        write_json(self.root / "project.json", st)
        st = self.invoke("resume", *self.api, expected=1)
        self.assertEqual(st["tasks"]["wood"]["status"], "interrupted")
        self.assertFalse(st["tasks"]["craft"]["attempts"])
        self.server.replies.extend([author_reply("wood", self.plan), author_reply("craft", self.plan)])
        st = self.invoke("resume", *self.api, "--retry", "wood")
        self.assertNotEqual(st["tasks"]["wood"]["attempts"][-1]["directory"], directory.relative_to(self.root).as_posix())
        self.assertTrue(st["release"])

    def test_shared_auth_error_pauses_only_model_work(self):
        self.request += "给金枪鱼换图。"
        self.plan["tasks"].append(task("tuna", "skin", {"name": "金枪鱼", "description": "换图。",
                                      "target_id": "tuna"}, "给金枪鱼换图。", icon="icon"))
        self.server.replies.append(401)
        st = self.new(expected=1, from_file=True)
        self.assertEqual(st["tasks"]["talk"]["status"], "succeeded")
        self.assertEqual(st["tasks"]["tuna"]["status"], "blocked")
        self.assertEqual(st["tasks"]["tuna"]["attempts"], [])
        self.assertEqual(st["tasks"]["craft"]["root_causes"], ["wood"])
        self.assertEqual(len(self.server.calls), 1)

    def test_clarification_and_uncovered_goal_preserved(self):
        self.request = "给潘妮添加周一四心对白。"
        self.server.replies.append({"question": "对白写什么？"})
        st = self.new(expected=1, with_icon=False)
        self.assertEqual(st["planner"]["status"], "waiting_input")
        self.invoke("answer", "--text", "再增加自由寻路。")
        self.server.replies.append({"tasks": [self.plan["tasks"][2]],
                                    "uncovered": [{"goal": "再增加自由寻路。", "reason": "当前模块仅支持固定对白。"}]})
        st = self.invoke("resume", *self.api, expected=1)
        self.assertEqual(st["original_request"], self.request)
        self.assertEqual(st["tasks"]["talk"]["status"], "succeeded")
        self.assertEqual(st["plan"]["uncovered"][0]["goal"], "再增加自由寻路。")
        self.assertIsNone(st["release"])

    def test_preflight_rejects_conflicts_cycles_and_false_references(self):
        def validate():
            return checked_assignments(self.plan, self.request, MOD)
        self.plan["tasks"][0]["depends_on"] = ["craft"]
        with self.assertRaisesRegex(ValueError, "成环"):
            validate()
        self.plan["tasks"][0]["depends_on"] = []
        self.plan["tasks"][1]["spec"]["output_id"] = {"from": "talk"}
        with self.assertRaisesRegex(ValueError, "普通物品"):
            validate()
        self.plan["tasks"][1]["spec"]["output_id"] = {"from": "absent"}
        with self.assertRaises(ValueError):
            validate()
        self.request = "时钟。面板。"
        self.plan = {"tasks": [], "uncovered": []}
        for key, goal in (("balance", "时钟。"), ("interface", "面板。")):
            spec = {"name": key, "description": key, **MODULES[key].example}
            self.plan["tasks"].append(task(key, key, spec, goal, runtime="dll"))
        st = self.new(expected=1, from_file=True)
        self.assertIn("冲突", st["planner"]["message"])
        self.assertIn("interface", st["planner"]["message"])
        self.assertFalse(st["tasks"])
        self.assertFalse(self.server.calls)

    def test_contracts_cover_registry_and_project_lock(self):
        for key, module in MODULES.items():
            with self.subTest(module=key):
                c = contract(module)
                self.assertTrue(c["scope"] and (c["write_targets"] or c["companion"]))
                if hasattr(module, "compile"):
                    spec = {"name": key, "description": key, **module.example}
                    single = task(key, key, spec, key, **{slot: slot for slot in c["assets"]})
                    node, = checked_assignments({"tasks": [single], "uncovered": []}, key, MOD)
                    self.assertTrue(list(node.claims()))
        self.root.mkdir()
        with project_lock(self.root):
            with self.assertRaisesRegex(Exception, "已有进程"):
                with project_lock(self.root):
                    self.fail("concurrent writer")
