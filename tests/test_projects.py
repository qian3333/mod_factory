import copy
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

from mod_factory import __main__ as cli, project
from mod_factory.content import FORMAT
from mod_factory.icons import placeholder
from mod_factory.modules import MODULES
from mod_factory.project import project_lock, setting_status
from mod_factory.project_plan import checked_assignments, contract
from mod_factory.runner import ROOT, read_json, sha256, write_json
from mod_factory.wiki_index import install as install_wiki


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


def project_intent(plan):
    goals = []
    prices = []
    for step in plan["tasks"]:
        module = MODULES[step["module"]]
        for quote in step["goals"]:
            if any(g["quote"] == quote and g["module"] == module.KEY for g in goals):
                continue
            goals.append({"quote": quote, "meaning": step["spec"]["name"], "kind": "implement", "module": module.KEY,
                          "skills": [{"id": module.SKILL_CANDIDATES[-1], "reason": "处理此目标。"}], "query": ""})
            fields = {"item": {"sell_price": "sell_price", "shop_price": "shop_price"},
                      "fish": {"sell_price": "price"}, "shop": {"shop_price": "price"}}
            for role, field in fields.get(module.KEY, {}).items():
                amount = step["spec"].get(field)
                if isinstance(amount, int) and f"{amount}金" in quote.replace(" ", ""):
                    prices.append({"entry": f"g{len(goals)}", "field": role, "value": amount, "evidence": quote})
    goals.extend({"quote": g["goal"], "meaning": g["reason"], "kind": "unsupported", "module": None,
                  "skills": [], "query": ""} for g in plan["uncovered"])
    return {"goals": goals, "requirements": [], "preferences": [], "prices": prices, "settings": []}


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
        self.enterContext(patch.dict(os.environ, {"MOD_FACTORY_WORKSPACE": str(self.root.parent),
                                                  "MOD_FACTORY_WIKI_DIR": str(self.root.parent / "empty-wiki")}))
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

    def test_cavern_merges_two_spawn_points_and_rewards_only_skeletons(self):
        examples = FIXTURE.parent
        self.plan = read_json(examples / "project-cavern.plan.json")
        self.request = (examples / "requests/cavern.txt").read_text(encoding="utf-8").strip()
        state = self.new("--asset", f"cave_map={examples / 'assets/tide-room.tmx'}",
                         "--asset", f"cave_tiles={examples / 'assets/tiles.png'}", from_file=True, with_icon=False)
        self.assertEqual(state["status"], "built")
        with ZipFile(self.root / state["release"]["zip"]) as archive:
            self.assertEqual(archive.namelist().count(f"[FTM] {MOD}/manifest.json"), 1)
            ftm = json.loads(archive.read(f"[FTM] {MOD}/content.json"))
            areas = ftm["Monster_Spawn_Settings"]["Areas"]
            self.assertEqual([a["MonsterTypes"][0]["MonsterName"] for a in areas], ["skeleton", "bat"])
            self.assertEqual(len({a["UniqueAreaID"] for a in areas}), 2)
            self.assertEqual({a["MapName"] for a in areas}, {f"{MOD}_dungeon_cavern"})
            changes = json.loads(archive.read(f"[CP] {MOD}/content.json"))["Changes"]
            triggers = [r for p in changes if p["Target"] == "Data/TriggerActions" for r in p["Entries"].values()
                        if r["Trigger"] == "Spiderbuttons.BETAS_MonsterKilled"]
            self.assertEqual(len(triggers), 1)
            self.assertEqual(triggers[0]["Condition"], f'LOCATION_NAME Target {MOD}_dungeon_cavern, ITEM_ID Target "Skeleton"')
            self.assertEqual(triggers[0]["Actions"], ["AddMoney 100"])
            self.assertTrue(triggers[0]["MarkActionApplied"])
            quest = next(p for p in changes if p["Target"] == "Data/Quests")
            self.assertEqual(next(iter(quest["Entries"].values())).split("/")[4], "Skeleton 1")
        # A resumed project must produce the same release from the verified fragments.
        self.assertEqual(self.invoke("resume")["release"], state["release"])

    def test_settings_use_the_accepted_plan_before_assets_and_survive_resume(self):
        self.request = "把徽章上架到威利的鱼店。出货价 65 金。"
        spec = {"name": "徽章", "description": "一枚徽章。", "shop_id": "FishShop", "sell_price": 65,
                "shop_price": 130, "edibility": -300}
        self.plan = {"tasks": [task("badge", "item", spec, self.request, icon="icon")], "uncovered": []}
        intent = project_intent(self.plan)
        intent["settings"] = [{"goal": "g1", "field": "shop_id", "value": "FishShop", "quote": "上架到威利的鱼店"}]
        wrong = copy.deepcopy(self.plan)
        wrong["tasks"][0]["spec"]["shop_id"] = "SeedShop"
        self.server.replies.extend([intent, wrong, self.plan])
        state = self.new("--retries", 1, with_icon=False, expected=1)
        self.assertIn("badge.shop_id", json.dumps(self.server.calls[-1], ensure_ascii=False))
        self.assertEqual(state["tasks"]["badge"]["status"], "waiting_input")
        source = setting_status(self.root, state)
        fields = source["tasks"]["badge"]["fields"]
        self.assertEqual((fields["shop_id"]["value"], fields["shop_id"]["source"]), ("FishShop", "request"))
        self.assertEqual(fields["shop_id"]["evidence"], [{"goal": "g1", "quote": "上架到威利的鱼店"}])
        self.assertEqual((fields["sell_price"]["source"], fields["shop_price"]["source"]), ("request", "model"))
        self.invoke("asset", "--asset", f"icon={self.icon}")
        built = self.invoke("resume")
        self.assertEqual(len(self.server.calls), 3)
        self.assertEqual(built["tasks"]["badge"]["attempts"][0]["stage"], "compile")
        self.assertEqual(built["setting_sources"], state["setting_sources"])
        release = self.root / built["release"]["zip"]
        with ZipFile(release) as archive:
            self.assertFalse(any("setting-sources" in n for n in archive.namelist()))
        count = len(self.server.calls)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["project", "status", "--project", str(self.root), "--settings"]), 0)
        self.assertIn("上架商店  威利的鱼店（FishShop）  · 玩家原话", output.getvalue())
        self.assertIn("130  · 模型补全", output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["project", "status", "--project", str(self.root)]), 0)
        self.assertEqual(json.loads(output.getvalue())["setting_sources"], source)
        self.assertEqual(self.invoke("resume", *self.api)["release"], built["release"])
        self.assertEqual(len(self.server.calls), count)
        (self.root / source["record"]).write_text("{}", encoding="utf-8")
        self.assertEqual(setting_status(self.root, built)["status"], "unavailable")
        self.assertEqual(sha256(release.read_bytes()), built["release"]["sha256"])

    def test_settings_from_a_supplied_plan_keep_their_origin(self):
        state = self.new(from_file=True, with_icon=False, expected=1)
        source = setting_status(self.root, state)
        fields = source["tasks"]["wood"]["fields"]
        self.assertEqual(fields["shop_id"]["source"], "supplied")
        self.assertNotIn("evidence", fields["shop_price"])

    def test_upstream_and_consumer_failures_resume_and_publish_once(self):
        self.server.replies.extend([project_intent(self.plan), self.plan])
        worker = project.run_worker

        def corrupt_first_result(job, seconds):
            result = worker(job, seconds)
            if job.get("task") in ("wood", "craft") and Path(job["directory"]).name == "1":
                result["digest"] = "0" * 64
            return result

        self.enterContext(patch.object(project, "run_worker", corrupt_first_result))
        state = self.new("--local-compile", expected=1)
        self.assertEqual(state["tasks"]["wood"]["kind"], "integrity")
        self.assertEqual(state["tasks"]["wood"]["status"], "failed")
        self.assertEqual(state["tasks"]["craft"]["status"], "blocked")
        self.assertEqual(state["tasks"]["craft"]["attempts"], [])
        self.assertEqual(state["tasks"]["talk"]["status"], "succeeded")
        self.assertFalse((self.root / "releases").exists())
        prompt = self.server.calls[0]["messages"]
        self.assertIn("星露谷", prompt[0]["content"])
        self.assertEqual(set(json.loads(prompt[1]["content"])["modules"]), set(MODULES))
        self.assertNotIn("wiki_evidence", json.loads(prompt[1]["content"]))
        planner_input = json.loads(self.server.calls[1]["messages"][1]["content"])
        final_evidence = read_json(self.root / "wiki.json")
        self.assertEqual(planner_input["wiki_evidence"], {k: v for k, v in final_evidence.items() if k != "gameplay_conditions"})
        self.assertEqual(planner_input["gameplay_conditions"], {"checks": [], "unverified": []})
        self.assertEqual(final_evidence["gameplay_conditions"]["status"], "not_applicable")
        for key in ("wood", "talk"):
            record = state["tasks"][key]
            evidence = read_json(self.root / record["attempts"][-1]["directory"] / "wiki.json")
            self.assertEqual(evidence["module"], record["module"])
            self.assertEqual(evidence["request"], "\n".join(record["goals"]))
            self.assertEqual(record["attempts"][-1]["stage"], "compile")
            self.assertNotIn("requests", record["attempts"][-1])
        self.invoke("resume", *self.api, "--local-compile", expected=1)
        self.assertEqual(len(self.server.calls), 2)
        state = self.invoke("resume", *self.api, "--local-compile", "--retry", "wood", expected=1)
        original = state["tasks"]["wood"]["digest"]
        self.assertEqual(state["tasks"]["craft"]["status"], "failed")
        state = self.invoke("resume", *self.api, "--local-compile", "--retry", "craft")
        self.assertEqual(len(self.server.calls), 2)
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

    def test_missing_icon_and_prior_service_failure_do_not_stop_local_task(self):
        st = self.new(expected=1, with_icon=False, from_file=True)
        self.assertEqual(st["tasks"]["wood"]["status"], "waiting_input")
        self.assertEqual(st["tasks"]["talk"]["status"], "succeeded")
        self.assertFalse(self.server.calls)
        st = self.invoke("asset", "--asset", f"icon={self.icon}")
        # 旧项目已在 author 阶段耗尽额度。恢复时只需要本地编译。
        st["service_error"] = {"kind": "budget", "message": "模型调用已达项目上限。"}
        st["tasks"]["wood"].update(status="failed", kind="budget", attempts=[{"stage": "author", "status": "failed"}])
        write_json(self.root / "project.json", st)
        resumed = self.invoke("resume", "--retry", "@service")
        self.assertEqual(resumed["status"], "built")
        self.assertEqual(resumed["tasks"]["wood"]["attempts"][-1]["stage"], "compile")
        self.assertFalse(self.server.calls)

    def test_resume_uses_pinned_review_and_drops_unverifiable_evidence(self):
        wood = self.plan["tasks"][0]
        self.request = wood["goals"][0]
        self.plan = {"tasks": [wood], "uncovered": []}
        docs = [("Modding:" + title, i, f'<div class="mw-parser-output">{body}</div>', f'{i}.html')
                for i, (title, body) in enumerate((("Index", "Guide"), ("Shops", "ItemId and Price set shop stock.")), 1)]
        install_wiki(docs, {"edition": "fixture", "source": "fixture"}, Path(os.environ["MOD_FACTORY_WIKI_DIR"]))
        intent = project_intent(self.plan)
        intent["goals"][0]["query"] = "Data/Shops"
        reviewed = {"reviews": [{"goal": "g1", "decision": "accept", "citations": [{"id": "g1.1", "quote": "ItemId and Price"}],
                                 "reason": "核对商品标识与购买价。"}]}
        self.server.replies.extend([intent, reviewed, self.plan])
        state = self.new(expected=1, with_icon=False)
        self.assertEqual(state["tasks"]["wood"]["status"], "waiting_input")
        record = self.root / state["wiki"]["attempt_record"]
        known = read_json(record)["goals"][0]["sources"]
        self.assertEqual(known[0]["excerpt"], "ItemId and Price")
        self.enterContext(patch.dict(os.environ, {"MOD_FACTORY_WIKI_DIR": str(self.root / "missing-index")}))
        (self.root / "wiki.json").write_text("tampered", encoding="utf-8")
        self.invoke("asset", "--asset", f"icon={self.icon}")
        state = self.invoke("resume")
        self.assertEqual(state["status"], "built")
        evidence = read_json(self.root / state["tasks"]["wood"]["attempts"][-1]["directory"] / "wiki.json")
        self.assertEqual(evidence["goals"][0]["sources"], known)
        record.write_bytes(b"tampered")
        replacement = self.root.parent / "replacement.png"
        replacement.write_bytes(placeholder())
        self.invoke("asset", "--asset", f"icon={replacement}")
        state = self.invoke("resume")
        self.assertEqual(state["status"], "built")
        self.assertEqual(state["wiki"]["replay_mode"], "review_unavailable")
        evidence = read_json(self.root / state["tasks"]["wood"]["attempts"][-1]["directory"] / "wiki.json")
        self.assertEqual(evidence["goals"][0]["sources"], [])
        self.assertEqual(evidence["mode"], "review_unavailable")
        self.assertEqual(len(self.server.calls), 3)

    def load_fish_case(self):
        self.request = (FIXTURE.parent / "requests/07-fish-shop.txt").read_text(encoding="utf-8").strip()
        self.plan = read_json(FIXTURE.parent / "project-fish-shop.plan.json")

    def test_wrong_vanilla_item_rejected_before_dispatch_then_repaired(self):
        self.load_fish_case()
        self.request = "威利以100金出售可钓、出货价40金的四条腿鱼。"
        for i, step in enumerate(self.plan["tasks"], 1):
            step.update(goals=[self.request], goal_ids=[f"g{i}"])
        wrong = copy.deepcopy(self.plan)
        wrong["tasks"][1]["spec"]["item_id"] = "388"
        self.server.replies.extend([project_intent(self.plan), wrong, self.plan])
        state = self.new("--retries", 1)
        self.assertIn("purple_fish", str(json.loads(self.server.calls[2]["messages"][1]["content"])["issues"]))
        self.assertEqual(state["tasks"]["willy_stock"]["depends_on"], ["purple_fish"])
        self.assertEqual(state["release"]["archive_audit"]["status"], "passed")
        log = state["planner"]["attempts"][0]["requests"]
        self.assertEqual([e["stage"] for e in log], ["intent", "project-plan", "project-plan"])
        self.assertEqual(log[1]["status"], "validation_failed")

    def test_typed_relation_survives_neutral_wording_and_replanning(self):
        self.load_fish_case()
        a, b = "新增潮鱼。", "给威利新增商品。"
        self.request = a + b
        fish, stock = self.plan["tasks"]
        fish["goals"], stock["goals"] = [a], [b]
        fish["spec"]["name"] = "潮鱼"
        intent = project_intent(self.plan)
        intent["relations"] = [{"consumer": "g2", "field": "item_id", "producer": "g1", "quote": b}]
        wrong = copy.deepcopy(self.plan)
        wrong["tasks"][1]["spec"]["item_id"] = "388"
        self.server.replies.extend([intent, wrong, self.plan])
        state = self.new("--retries", 1, with_icon=False, expected=1)
        self.assertEqual(state["requirements"]["relations"][0]["source"], "purple_fish")
        self.assertIn("willy_stock.item_id", str(json.loads(self.server.calls[2]["messages"][1]["content"])["issues"]))
        self.server.replies.extend([intent, self.plan])
        again = self.invoke("resume", *self.api, "--retry", "@plan", expected=1)
        self.assertEqual(again["revision"], 2)
        self.assertEqual(read_json(self.root / "history/project-r1.json")["plan"], state["plan"])
        self.invoke("asset", "--asset", f"icon={self.icon}")
        self.assertEqual(self.invoke("resume", *self.api)["status"], "built")

    def test_repeated_amount_requires_separate_receipts_and_both_prices(self):
        q1 = "威利的鱼店出售木材，买价100金。"
        q2 = "威利的鱼店出售石头，买价100金。"
        self.request = q1 + q2
        def stock(key, item_id, quote):
            return task(key, "shop", {"name": key, "description": key, "item_id": item_id, "price": 100,
                                      "shop": "FishShop", "stock": None, "day": None}, quote)
        self.plan = {"tasks": [stock("wood", "388", q1), stock("stone", "390", q2)], "uncovered": []}
        intent = project_intent(self.plan)
        for p in intent["prices"]:
            p["evidence"] = "买价100金"
        wrong = copy.deepcopy(self.plan)
        wrong["tasks"][1]["spec"]["price"] = 999
        self.server.replies.extend([{**intent, "prices": intent["prices"][:1]}, intent, wrong, self.plan])
        state = self.new("--retries", 1, with_icon=False)
        self.assertIn("g2", str(json.loads(self.server.calls[1]["messages"][1]["content"])["issues"]))
        self.assertIn("stone", str(json.loads(self.server.calls[3]["messages"][1]["content"])["issues"]))
        with ZipFile(self.root / state["release"]["zip"]) as z:
            changes = json.loads(z.read(f"[CP] {MOD}/content.json"))["Changes"]
            self.assertEqual([next(iter(p["Entries"].values()))["Price"] for p in changes], [100, 100])

    def test_missing_monster_cannot_silently_use_legacy_default(self):
        self.request = "在边远森林 13,9 刷一只骷髅，生命值45。"
        spec = {"name": "森林骷髅", "description": "守卫森林。", **MODULES["enemy"].example}
        self.plan = {"tasks": [task("foe", "enemy", spec, self.request)], "uncovered": []}
        wrong = copy.deepcopy(self.plan)
        spec["monster"] = "Skeleton"
        self.server.replies.extend([project_intent(self.plan), wrong, self.plan])
        state = self.new("--retries", 1, with_icon=False)
        self.assertIn("Skeleton", str(json.loads(self.server.calls[2]["messages"][1]["content"])["issues"]))
        self.assertEqual(setting_status(self.root, state)["tasks"]["foe"]["fields"]["monster"]["source"], "request")
        with ZipFile(self.root / state["release"]["zip"]) as z:
            ftm = json.loads(z.read(f"[FTM] {MOD}/content.json"))
            self.assertEqual(ftm["Monster_Spawn_Settings"]["Areas"][0]["MonsterTypes"][0]["MonsterName"], "skeleton")

    def test_alias_mismatch_rejected_for_both_slots_before_acceptance(self):
        self.request = "新增村民阿澜。"
        spec = {"name": "阿澜", "description": "新来的村民。", **MODULES["npc"].example}
        bad = task("alan", "npc", spec, self.request, sprite="face", portrait="face")
        self.plan = {"tasks": [bad], "uncovered": []}
        with self.assertRaisesRegex(ValueError, r"alan\..*alan\."):
            checked_assignments(self.plan, self.request, MOD)
        state = self.new(from_file=True, with_icon=False, expected=1)
        self.assertIsNone(state["plan"])
        self.assertEqual(state["planner"]["kind"], "preflight")
        self.assertFalse(self.server.calls)

    def test_final_zip_rejects_faulty_compiler_even_when_fragment_check_agrees(self):
        self.load_fish_case()
        from mod_factory import project
        original = project.checked_zip_digest

        def corrupt_zip(path):
            with ZipFile(path) as archive:
                files = {n: archive.read(n) for n in archive.namelist()}
            filename = f"[CP] {MOD}/content.json"
            cp = json.loads(files[filename])
            shop = next(p for p in cp["Changes"] if p["Target"] == "Data/Shops")
            next(iter(shop["Entries"].values()))["ItemId"] = "(O)388"
            files[filename] = json.dumps(cp).encode()
            with ZipFile(path, "w") as archive:
                for name, content in files.items():
                    archive.writestr(name, content)
            return original(path)

        with patch.object(project, "checked_zip_digest", side_effect=corrupt_zip):
            state = self.new(from_file=True, expected=1)
        self.assertEqual(state["status"], "publish_failed")
        self.assertIn("商品 ID", state["publish_error"])
        self.assertFalse(list((self.root / "releases").iterdir()))
        self.assertEqual(self.invoke("resume")["status"], "built")

    def test_shared_sentence_binds_fish_and_shop_prices_through_release(self):
        self.load_fish_case()
        self.request = "威利以100金出售可钓、出货价40金的四条腿鱼。"
        for i, step in enumerate(self.plan["tasks"], 1):
            step.update(goals=[self.request], goal_ids=[f"g{i}"])
        intent = project_intent(self.plan)
        intent["settings"] = [{"goal": "g2", "field": "shop", "value": "FishShop", "quote": "威利以100金出售"}]
        wrong_binding = copy.deepcopy(self.plan)
        wrong_binding["tasks"][0]["goal_ids"] = ["g2"]
        wrong_binding["tasks"][1]["goal_ids"] = ["g1"]
        wrong_price = copy.deepcopy(self.plan)
        wrong_price["tasks"][1]["spec"]["price"] = 1
        self.server.replies.extend([{**intent, "prices": []}, intent, wrong_binding, wrong_price, self.plan])
        state = self.new("--retries", 2, with_icon=False, expected=1)
        issues = [json.loads(call["messages"][1]["content"]).get("issues", []) for call in self.server.calls]
        self.assertIn("遗漏原文金额", " ".join(issues[1]))
        self.assertIn("goal_ids", " ".join(issues[3]))
        self.assertIn("指定的 100", " ".join(issues[4]))
        self.assertEqual(state["tasks"]["purple_fish"]["status"], "waiting_input")
        sources = setting_status(self.root, state)["tasks"]
        fish_fields = sources["purple_fish"]["fields"]
        shop_fields = sources["willy_stock"]["fields"]
        self.assertEqual(fish_fields["price"]["evidence"][0]["goal"], "g1")
        self.assertEqual(shop_fields["price"]["evidence"][0]["goal"], "g2")
        self.assertEqual(shop_fields["shop"]["evidence"], [{"goal": "g2", "quote": "威利以100金出售"}])
        self.assertIn("16×16 PNG", state["tasks"]["purple_fish"]["message"])
        self.assertIsNone(state["release"])
        self.invoke("asset", "--asset", f"icon={self.icon}")
        state = self.invoke("resume", *self.api)
        self.assertEqual(len(self.server.calls), 5)
        for key, goal in (("purple_fish", "g1"), ("willy_stock", "g2")):
            task = state["tasks"][key]
            self.assertEqual(task["goal_ids"], [goal])
            review = read_json(self.root / task["attempts"][0]["directory"] / "wiki.json")
            self.assertEqual([g["id"] for g in review["goals"]], [goal])
        with ZipFile(self.root / state["release"]["zip"]) as archive:
            changes = json.loads(archive.read(f"[CP] {MOD}/content.json"))["Changes"]
        prices = {p["Target"]: next(iter(p["Entries"].values()))["Price"]
                  for p in changes if p["Target"] in ("Data/Shops", "Data/Objects")}
        self.assertEqual(prices, {"Data/Shops": 100, "Data/Objects": 40})

    def test_project_game_session_checks_exported_identity_and_release_hash(self):
        from mod_factory import game
        from mod_factory.runner import RunError
        self.load_fish_case()
        state = self.new(from_file=True)
        fake = self.root.parent / "game"
        patcher = fake / "Patcher"
        patcher.mkdir(parents=True)
        (fake / "StardewModdingAPI.exe").touch()
        (patcher / "ContentPatcher.dll").touch()
        write_json(patcher / "manifest.json", {"UniqueID": "Pathoschild.ContentPatcher", "Version": FORMAT})
        session, _ = game.stage_test(self.root, fake, patcher)
        info = read_json(session / "session.json")
        self.assertEqual(info["zip_sha256"], state["release"]["sha256"])
        cp = read_json(session / "Mods" / f"[CP] {MOD}" / "content.json")
        tables = {}
        for p in cp["Changes"]:
            if p["Action"] != "EditData":
                continue
            table = tables.setdefault(p["Target"], {})
            if "TargetField" in p:
                owner, field = p["TargetField"]
                table[owner] = {field: list(p["Entries"].values())}
            else:
                table.update(p["Entries"])
        for target, name in info["export_files"].items():
            write_json(session / "exports" / name, tables[target])
        args = SimpleNamespace(session=session, play=None, note="离线模拟导出")
        _, evidence, _, _ = game.record_test(self.root, args)
        self.assertEqual(evidence["game_data"], "passed")
        release = read_json(self.root / "project.json")["release"]
        self.assertEqual(release["game_report_sha256"], game.sha256((self.root / release["game_report"]).read_bytes()))
        self.assertEqual(read_json(self.root / "project.json")["release"]["checks"]["game"], "pending")
        tables["Data/Shops"]["FishShop"]["Items"][0]["ItemId"] = "(O)388"
        write_json(session / "exports" / info["export_files"]["Data/Shops"], tables["Data/Shops"])
        args.play = "passed"
        _, evidence, _, _ = game.record_test(self.root, args)
        self.assertEqual(evidence["tasks"]["willy_stock"], "failed")
        self.assertEqual(read_json(self.root / "project.json")["release"]["checks"]["game"], "failed")
        write_json(session / "session.json", {**info, "zip_sha256": "0" * 64})
        with self.assertRaisesRegex(RunError, "版本"):
            game.record_test(self.root, args)

    def test_shared_sentence_keeps_an_unsupported_goal_out_of_the_release(self):
        self.request = "给潘妮写一句问候并让她在玩家回应后自由发挥。"
        talk = self.plan["tasks"][2]
        talk.update(goals=[self.request], goal_ids=["g1"])
        gap = {"goal": self.request, "reason": "当前模块支持固定对白，临场生成回应需要额外实现。", "goal_ids": ["g2"]}
        self.plan = {"tasks": [talk], "uncovered": [gap]}
        wrong = {**self.plan, "uncovered": [{**gap, "goal_ids": ["g99"]}]}
        self.server.replies.extend([project_intent(self.plan), wrong, self.plan])
        state = self.new("--retries", 1, expected=1, with_icon=False)
        repair = json.loads(self.server.calls[-1]["messages"][1]["content"])
        self.assertIn("uncovered.goal_ids", " ".join(repair["issues"]))
        self.assertEqual(state["tasks"]["talk"]["status"], "succeeded")
        self.assertEqual(state["plan"]["uncovered"], [gap])
        self.assertIsNone(state["release"])

    def test_ensemble_planner_packages_cast_consequences_and_assets(self):
        base = FIXTURE.parent
        self.request = (base / "requests/twins.txt").read_text(encoding="utf-8").strip()
        self.plan = read_json(base / "project-twins.plan.json")
        rain = {"kind": "npc_rain", "module": "npc", "subject": "阿澜", "quote": "雨天留在屋内",
                "expected": {"mode": "stay", "location": "home"}}
        monday = {"quote": "春季周一改去公交站", "when": {"season": "spring", "weekday": "Mon"}}
        route = {"kind": "npc_schedule", "module": "npc", "subject": "阿澜"}
        daily = {**route, "quote": "平日去海滩", "expected": {"when": {}, "except": [monday], "mode": "visit", "location": "Beach"}}
        special = {**route, "quote": monday["quote"], "expected": {"when": monday["when"], "mode": "visit", "location": "BusStop"}}
        hearts = {"kind": "event_hearts", "module": "event", "subject": None, "quote": "和威利达到两心后",
                  "expected": {"friend": "Willy", "hearts": 2}}
        people = ["阿澜", "阿潮", "Willy"]
        meeting = {"module": "event", "subject": None, "quote": "双胞胎和威利在公交站碰面"}
        scene_checks = [hearts, {**meeting, "kind": "event_location", "expected": {"location": "BusStop"}},
                        {**meeting, "kind": "event_cast", "expected": {"actors": people, "mode": "includes"}}]
        scene_checks.extend({**meeting, "kind": "event_speech", "quote": "三人各自发言", "expected": {"actor": actor}}
                            for actor in people)
        conditions = {"goals": [{"goal": "g1", "checks": [], "unverified": []},
                                {"goal": "g2", "checks": [rain, daily, special], "unverified": []},
                                {"goal": "g5", "checks": scene_checks, "unverified": []}]}
        self.server.replies.extend([project_intent(self.plan), conditions, self.plan])
        files = {"fish": "four-legged-fish.png", "room": "tide-room.tmx", "tiles": "tiles.png",
                 "alan_walk": "alan-walk.png", "chao_walk": "alan-walk.png",
                 "alan_face": "alan-portrait.png", "chao_face": "alan-portrait.png"}
        args = [arg for alias, file in files.items() for arg in ("--asset", f"{alias}={base / 'assets' / file}")]
        state = self.new(*args, with_icon=False)
        self.assertEqual(len(self.server.calls), 3)
        conditions_input = json.loads(self.server.calls[1]["messages"][1]["content"])
        self.assertEqual([g["id"] for g in conditions_input["goals"]], ["g1", "g2", "g5"])
        context = json.loads(self.server.calls[2]["messages"][1]["content"])
        self.assertIn("twins", context["group_kinds"])
        self.assertIn("cast.npc", context["modules"]["event"]["references"])
        self.assertEqual(len(state["tasks"]), 12)
        self.assertEqual(state["release"]["checks"], {"static": "passed", "game": "pending"})
        with ZipFile(self.root / state["release"]["zip"]) as archive:
            prefix = f"[CP] {MOD}/"
            patches = json.loads(archive.read(prefix + "content.json"))["Changes"]
            def entries(target):
                return {k: v for p in patches if p["Target"] == target for k, v in p.get("Entries", {}).items()}
            alan, chao = (f"{MOD}_npc_{k}" for k in ("alan", "chao"))
            people = entries("Data/Characters")
            self.assertEqual(set(people), {alan, chao})
            self.assertEqual(people[alan]["FriendsAndFamily"], {chao: "双胞胎手足"})
            self.assertEqual(people[chao]["FriendsAndFamily"], {alan: "双胞胎手足"})
            for key in ("alan", "chao"):
                for relative in ("portrait.png", "npc.png", "dialogue.json", "schedule.json"):
                    path = f"assets/content/{key}/{relative}"
                    self.assertIn(path, [p.get("FromFile") for p in patches])
                    self.assertIn(prefix + path, archive.namelist())
            home = f"{MOD}_map_hut"
            self.assertEqual(people[alan]["Home"][0]["Location"], home)
            schedule = json.loads(archive.read(prefix + "assets/content/alan/schedule.json"))
            self.assertEqual(schedule["rain"], f"610 {home} 4 5 2")
            self.assertIn("900 BusStop 22 5", schedule["spring_Mon"])
            fish = f"{MOD}_fish_tidefish"
            self.assertIn(fish, entries("Data/NPCGiftTastes")[alan].split("/")[1].split())
            ((event_key, script),) = entries("Data/Events/BusStop").items()
            self.assertIn("GameStateQuery PLAYER_FRIENDSHIP_POINTS Current Willy 500", event_key)
            for actor in (alan, chao, "Willy"):
                self.assertIn("speak " + actor + " ", script)
            self.assertNotIn("skippable", script)
            triggers, quests = entries("Data/TriggerActions"), entries("Data/Quests")
            self.assertEqual(quests[f"{MOD}_quest_visit"].split("/")[4:6], [home, f"{MOD}_quest_slimes"])
            self.assertEqual(quests[f"{MOD}_quest_slimes"].split("/")[4], "Green_Slime 2")
            self.assertNotIn(f"{MOD}_quest_slimes", triggers)
            talks = [p for p in patches if p["Target"] == "Characters/Dialogue/Willy"]
            self.assertEqual(len(talks), 2)
            for branch, quest in (("survey", "visit"), ("mend", "mend")):
                flag = f"{MOD}_event_meeting.choice.{branch}"
                self.assertEqual(script.count(f"action AddMail Current {flag} received"), 1)
                key = f"{MOD}_quest_{quest}"
                self.assertEqual(triggers[key]["Condition"], f"PLAYER_HAS_MAIL Current {flag}")
                self.assertEqual(triggers[key]["Actions"], [f"AddMail Current {key} tomorrow"])
                (talk,) = [p for p in talks if "HasFlag |contains=" + flag in p["When"]]
                self.assertEqual(talk["TextOperations"][0]["Target"], ["Entries", "Mon"])
            notice = next(p for p in patches if p.get("MapTiles") and p["Target"] == "Maps/" + home)
            notice_id = f"{MOD}_interaction_notice"
            self.assertIn("HasFlag |contains=" + MOD + "_event_meeting.choice.survey", notice["When"])
            self.assertTrue(notice["MapTiles"][0]["SetProperties"]["Action"].startswith(f"MessageOnce {notice_id} "))
            self.assertEqual(triggers[f"{MOD}_mail_postcard"]["Condition"], f"PLAYER_HAS_SEEN_EVENT Current {notice_id}")
        self.assertEqual(self.invoke("resume")["release"], state["release"])

    def test_group_references_and_relationships(self):
        for kind, label in (("couple", "配偶"), ("friends", "好友")):
            plan = read_json(FIXTURE.parent / f"project-{kind}.plan.json")
            request = (FIXTURE.parent / f"requests/{kind}.txt").read_text(encoding="utf-8")
            nodes = checked_assignments(plan, request, MOD)
            ids = {n.pack["entry_id"] for n in nodes}
            self.assertEqual(len(ids), 2 if kind == "couple" else 3)
            for n in nodes:
                self.assertEqual(n.pack["relations"], dict.fromkeys(ids - {n.pack["entry_id"]}, label))
                self.assertFalse(n.depends)

    def test_shoreline_resume_packages_both_outcomes_and_parallel_journal_tasks(self):
        base = FIXTURE.parent
        self.plan = read_json(base / "project-shoreline.plan.json")
        self.request = (base / "requests/shoreline.txt").read_text(encoding="utf-8").strip()
        special_dates = [{"quote": "夏季十七日她去海滩", "when": {"season": "summer", "day": 17}},
                         {"quote": "春季周一和她达到四心后，她去观测屋", "when": {"season": "spring", "weekday": "Mon", "min_hearts": 4}}]
        npc_route = {"kind": "npc_schedule", "module": "npc", "subject": "阿澜"}
        routes = [{**npc_route, "quote": date["quote"], "expected": {"when": date["when"], "location": loc, "mode": "visit"}}
                  for date, loc in zip(special_dates, ("Beach", "观测屋"))]
        routes.append({**npc_route, "quote": "其他普通日留在公交站", "expected": {"when": {}, "except": special_dates,
                                                                                 "location": "BusStop", "mode": "stay"}})
        event_gate = {"quote": "玩家看过威利赠送鱼竿的原版事件后", "reason": "此约束需要核对原版事件 ID 和前置条件。"}
        meeting = {"module": "event", "subject": None, "quote": "阿澜、阿潮和威利在海滩碰面"}
        scene_checks = [{**meeting, "kind": "event_location", "expected": {"location": "Beach"}},
                        {**meeting, "kind": "event_cast", "expected": {"actors": ["阿澜", "阿潮", "Willy"], "mode": "includes"}}]
        conditions = {"goals": [{"goal": "g1", "checks": [], "unverified": []},
                                {"goal": "g2", "checks": routes, "unverified": []},
                                {"goal": "g4", "checks": scene_checks, "unverified": [event_gate]}]}
        self.server.replies.extend([project_intent(self.plan), conditions, self.plan])
        slots = {"room": "tide-room.tmx", "tiles": "tiles.png", "alan_walk": "alan-walk.png",
                 "alan_face": "alan-portrait.png", "chao_walk": "alan-walk.png"}
        args = [arg for alias, file in slots.items() for arg in ("--asset", f"{alias}={base / 'assets' / file}")]
        state = self.new(*args, with_icon=False, expected=1)
        self.assertEqual(state["tasks"]["chao"]["status"], "waiting_input")
        self.assertEqual(state["tasks"]["alan"]["status"], "succeeded")
        self.assertEqual(state["tasks"]["lesson"]["status"], "blocked")
        self.invoke("asset", "--asset", f"chao_face={base / 'assets/alan-portrait.png'}")
        state = self.invoke("resume")
        self.assertEqual(len(self.server.calls), 3)
        self.assertEqual(len(state["tasks"]), 7)
        self.assertEqual(state["release"]["checks"], {"static": "passed", "game": "pending"})
        prefix = f"[CP] {MOD}/"
        alan, chao, event = (MOD + suffix for suffix in ("_npc_alan", "_npc_chao", "_event_lesson"))
        with ZipFile(self.root / state["release"]["zip"]) as archive:
            changes = json.loads(archive.read(prefix + "content.json"))["Changes"]
            def entries(target):
                return {key: value for p in changes if p["Target"] == target and "TargetField" not in p
                        for key, value in p.get("Entries", {}).items()}
            people = entries("Data/Characters")
            self.assertEqual(people[alan]["FriendsAndFamily"], {chao: "双胞胎手足", "Willy": "师父"})
            self.assertNotIn("Willy", people)
            (reciprocal,) = [p for p in changes if p.get("TargetField") == ["Willy", "FriendsAndFamily"]]
            self.assertEqual(reciprocal["Entries"], {alan: "徒弟"})
            (event_key, script), = entries("Data/Events/Beach").items()
            self.assertEqual(event_key, event + "/GameStateQuery PLAYER_HAS_SEEN_EVENT Current 739330")
            help_branch, later_branch = script.split("(break)")[1:]
            for branch, name, days in ((help_branch, "help", 3), (later_branch, "later", 0)):
                topic = event + ".choice." + name + ".talk"
                self.assertIn(f"addConversationTopic {topic} {days}", branch)
                self.assertIn(topic, entries("Characters/Dialogue/Willy"))
                self.assertEqual(topic in entries("Characters/Dialogue/" + alan), name == "help")
            self.assertIn("friendship Willy 25", help_branch)
            self.assertNotIn("friendship", later_branch)
            self.assertNotIn("skippable", script)
            journal = entries("Data/Quests")
            lost = journal[MOD + "_quest_weight"].split("/")
            self.assertEqual(lost[0], "LostItem")
            self.assertEqual(lost[4:7], [f"{alan} (O)334 {MOD}_map_hut 5 4",
                                          f"{MOD}_quest_net {MOD}_quest_level", "80"])
            for child in lost[5].split():
                self.assertIn(child, journal)
                self.assertNotIn(child, entries("Data/TriggerActions"))
            self.assertEqual(entries("Data/TriggerActions")[MOD + "_quest_weight"]["Condition"],
                             f"PLAYER_HAS_MAIL Current {event}.choice.help")
            route = json.loads(archive.read(prefix + "assets/content/alan/schedule.json"))
            self.assertIn("900 Beach 13 39", route["summer_17"])
            self.assertIn(f"900 {MOD}_map_hut 4 5", route["spring_Mon_4"])
            self.assertEqual(route["winter"], route["default"])
        self.assertEqual(self.invoke("resume")["release"], state["release"])

    def test_map_consumers_report_an_unusable_tile(self):
        from mod_factory.project_worker import location_errors

        base = FIXTURE.parent
        plan = read_json(base / "project-twins.plan.json")
        request = (base / "requests/twins.txt").read_text(encoding="utf-8")
        specs = {task["id"]: task["spec"] for task in plan["tasks"]}
        specs["alan"]["routes"][0]["stops"][0].update(x=2, y=2)
        specs["notice"].update(x=3, y=4)
        nodes = checked_assignments(plan, request, MOD)
        data = (base / "assets/tide-room.tmx").read_bytes()
        digest = sha256(data)
        assets = self.root / "assets"
        assets.mkdir(parents=True)
        (assets / digest).write_bytes(data)
        job = {"root": str(self.root), "assets": {"room": digest}}
        by_key = {n.key: n for n in nodes}
        for key in ("alan", "notice"):
            with self.subTest(key=key):
                self.assertIn("Buildings", " ".join(location_errors(job, by_key[key], nodes)))
        plan = read_json(base / "project-shoreline.plan.json")
        request = (base / "requests/shoreline.txt").read_text(encoding="utf-8")
        weight = next(t["spec"] for t in plan["tasks"] if t["id"] == "weight")
        weight.update(find_x=2, find_y=2)
        nodes = checked_assignments(plan, request, MOD)
        weight_node = next(n for n in nodes if n.key == "weight")
        self.assertIn("Buildings", " ".join(location_errors(job, weight_node, nodes)))

    def test_several_fish_in_one_project_have_distinct_assets_and_game_textures(self):
        from copy import deepcopy

        self.load_fish_case()
        original = self.plan["tasks"][0]
        extra = deepcopy(original)
        extra.update(id="second", goals=["再添加一条蓝鱼。"], assets={"icon": "blue"})
        extra["spec"]["name"] = "蓝鱼"
        self.plan["tasks"].append(extra)
        nodes = checked_assignments(self.plan, self.request + extra["goals"][0], MOD)
        fish = [n for n in nodes if n.module.KEY == "fish"]
        self.assertEqual(len({n.asset_paths()["icon"] for n in fish}), 2)
        textures = set()
        for node in fish:
            load, = [p for p in node.patches() if p["Action"] == "Load"]
            self.assertEqual(load["FromFile"], node.asset_paths()["icon"])
            data, = node.patches()[0]["Entries"].values()
            self.assertEqual(data["Texture"], load["Target"])
            textures.add(load["Target"])
        self.assertEqual(len(textures), 2)

    def test_ensemble_rejects_ambiguous_links(self):
        request = (FIXTURE.parent / "requests/twins.txt").read_text(encoding="utf-8")
        for case in ("birthday", "unknown_member", "same_tile", "forged_actor", "missing_alias", "unknown_choice",
                     "shared_dialogue", "repeatable", "unguarded_chain", "wrong_gift", "wrong_map", "not_inspected"):
            plan = read_json(FIXTURE.parent / "project-twins.plan.json")
            spec = {task["id"]: task["spec"] for task in plan["tasks"]}
            if case == "birthday":
                spec["chao"]["birth_day"] = 1
            elif case == "unknown_member":
                plan["groups"][0]["members"][0] = "Willy"
            elif case == "same_tile":
                spec["meeting"]["cast"][1]["x"] = spec["meeting"]["cast"][0]["x"]
            elif case == "forged_actor":
                spec["meeting"]["cast"][1]["npc"] = f"{MOD}_npc_chao"
            elif case == "missing_alias":
                spec["meeting"]["steps"][0]["actor"] = "absent"
            elif case == "unknown_choice":
                spec["mend"]["after_choice"]["outcome"] = "wrong"
            elif case == "shared_dialogue":
                spec["willy_mend"]["after_choice"]["outcome"] = "survey"
            elif case == "repeatable":
                spec["meeting"]["cooldown_days"] = 1
            elif case == "unguarded_chain":
                del spec["visit"]["next_quest"]
            elif case == "wrong_gift":
                spec["alan"]["gifts"][0]["item_id"] = {"from": "chao"}
            elif case == "wrong_map":
                spec["alan"]["routes"][0]["stops"][0]["location"] = {"from": "chao"}
            else:
                del spec["notice"]["mode"]
            with self.subTest(case=case), self.assertRaises(ValueError):
                checked_assignments(plan, request, MOD)

    def test_fish_and_shop_share_game_object_after_missing_icon_is_supplied(self):
        self.load_fish_case()
        self.plan["tasks"].reverse()
        self.server.replies.extend([project_intent(self.plan), self.plan])
        st = self.new(expected=1, with_icon=False)
        self.assertEqual(st["tasks"]["purple_fish"]["status"], "waiting_input")
        shop = st["tasks"]["willy_stock"]
        self.assertEqual(shop["depends_on"], ["purple_fish"])
        self.assertEqual((shop["status"], shop["attempts"]), ("blocked", []))
        self.invoke("asset", "--asset", f"icon={self.icon}")
        st = self.invoke("resume", *self.api)
        self.assertEqual(len(self.server.calls), 2)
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
        runner = subprocess.run

        def timeout_once(cmd, **opts):
            if json.loads(opts["input"])["task"] == "wood":
                raise subprocess.TimeoutExpired(cmd, opts["timeout"])
            return runner(cmd, **opts)

        with patch("mod_factory.project.subprocess.run", side_effect=timeout_once):
            st = self.new("--local-compile", "--task-timeout", 10, expected=1, from_file=True)
        self.assertFalse(self.server.calls)
        self.assertEqual(st["tasks"]["wood"]["kind"], "deadline")
        self.assertEqual(st["tasks"]["talk"]["status"], "succeeded")
        directory = self.root / st["tasks"]["wood"]["attempts"][0]["directory"]
        write_json(directory / "fragment.json", {"changes": [], "files": {}})
        st["tasks"]["wood"]["status"] = "running"
        write_json(self.root / "project.json", st)
        st = self.invoke("resume", *self.api, "--local-compile", expected=1)
        self.assertEqual(st["tasks"]["wood"]["status"], "interrupted")
        self.assertFalse(st["tasks"]["craft"]["attempts"])
        st = self.invoke("resume", *self.api, "--local-compile", "--retry", "wood")
        self.assertNotEqual(st["tasks"]["wood"]["attempts"][-1]["directory"], directory.relative_to(self.root).as_posix())
        self.assertTrue(st["release"])

    def test_only_explicit_project_endpoint_and_model_enable_author(self):
        with patch.dict(os.environ, MOD_FACTORY_BASE_URL=self.api[1], MOD_FACTORY_MODEL=self.api[3]):
            for operation in ("new", "resume"):
                command = ["project", operation, "--project", str(self.root)]
                if operation == "new":
                    command.extend(["--request", self.request])
                for flags in ([], self.api[:2], self.api[2:], self.api, [*self.api, "--local-compile"]):
                    with self.subTest(operation=operation, flags=flags):
                        args = cli.parse_args([*command, *flags])
                        self.assertEqual((args.base_url, args.model), (self.api[1], self.api[3]))
                        self.assertEqual(args.model_author, flags == self.api)

    def test_explicit_author_error_can_resume_locally_with_environment_and_config(self):
        self.server.replies.append(401)
        st = self.new(from_file=True, expected=1)
        self.assertEqual(st["tasks"]["wood"]["attempts"][0]["stage"], "author")
        self.assertEqual(st["service_error"]["kind"], "configuration")
        write_json(cli.MODEL_CONFIG, {"url": self.api[1], "model": self.api[3]})
        with patch.dict(os.environ, MOD_FACTORY_BASE_URL=self.api[1], MOD_FACTORY_MODEL=self.api[3]):
            st = self.invoke("resume", "--retry", "@service")
        self.assertEqual(st["status"], "built")
        self.assertEqual(st["tasks"]["wood"]["attempts"][-1]["stage"], "compile")
        self.assertEqual(len(self.server.calls), 1)

    def test_item_recipe_and_skin_compile_without_sending_model_credentials(self):
        self.request += "给金枪鱼换图。"
        self.plan["tasks"].append(task("tuna", "skin", {"name": "金枪鱼", "description": "换图。",
                                      "target_id": "tuna"}, "给金枪鱼换图。", icon="icon"))
        self.server.replies.append(401)
        with patch("mod_factory.project.subprocess.run", wraps=subprocess.run) as send:
            st = self.new("--local-compile", from_file=True)
        self.assertEqual(st["status"], "built")
        self.assertEqual(send.call_count, 4)
        for call in send.call_args_list:
            self.assertIsNone(json.loads(call.kwargs["input"]).get("provider"))
            self.assertNotIn("MOD_FACTORY_API_KEY", call.kwargs["env"])
        self.assertFalse(self.server.calls)
        self.assertTrue(all(t["attempts"][0]["stage"] == "compile" for t in st["tasks"].values()))
        with ZipFile(self.root / st["release"]["zip"]) as z:
            changes = json.loads(z.read(f"[CP] {MOD}/content.json"))["Changes"]
            skin, = [p for p in changes if p["Action"] == "EditImage"]
            self.assertEqual(skin["Target"], "Maps/springobjects")
            self.assertEqual(z.read(f"[CP] {MOD}/" + skin["FromFile"]), self.icon.read_bytes())

    def test_two_skins_share_an_atlas_but_cannot_replace_the_same_tile(self):
        self.request = "金枪鱼换图。河豚换图。"
        self.plan = {"tasks": [], "uncovered": []}
        for key, name in (("tuna", "金枪鱼"), ("pufferfish", "河豚")):
            spec = {"name": name, "description": "换图。", "target_id": key}
            self.plan["tasks"].append(task(key, "skin", spec, name + "换图。", icon=key))
        duplicate = copy.deepcopy(self.plan)
        duplicate["tasks"][1]["spec"]["target_id"] = "tuna"
        with self.assertRaisesRegex(ValueError, "写入冲突"):
            checked_assignments(duplicate, self.request, MOD)
        second = self.root.parent / "other.png"
        second.write_bytes(placeholder())
        st = self.new("--local-compile", "--asset", f"tuna={self.icon}", "--asset", f"pufferfish={second}",
                      with_icon=False, from_file=True)
        self.assertEqual(st["release"]["archive_audit"]["status"], "passed")
        with ZipFile(self.root / st["release"]["zip"]) as z:
            prefix = f"[CP] {MOD}/"
            changes = json.loads(z.read(prefix + "content.json"))["Changes"]
            self.assertEqual(len(changes), 2)
            images = {p["ToArea"]["X"]: z.read(prefix + p["FromFile"]) for p in changes}
            self.assertEqual(images, {160: self.icon.read_bytes(), 128: second.read_bytes()})
        self.assertFalse(self.server.calls)

    def test_auth_failure_before_planning_still_requires_manual_recovery(self):
        self.server.replies.extend([401, project_intent(self.plan), self.plan])
        st = self.new(expected=1)
        self.assertEqual(st["service_error"]["kind"], "configuration")
        self.invoke("resume", *self.api, expected=1)
        self.assertEqual(len(self.server.calls), 1)
        st = self.invoke("resume", *self.api, "--local-compile", "--retry", "@service")
        self.assertEqual(st["status"], "built")
        self.assertEqual(len(self.server.calls), 3)

    def test_clarification_and_uncovered_goal_preserved(self):
        self.request = "给潘妮添加周一四心对白。"
        self.server.replies.append({"goals": [{"quote": self.request, "meaning": "对白写什么？", "kind": "clarify",
                                               "module": "dialogue", "skills": [], "query": ""}],
                                    "prices": [], "preferences": [], "requirements": []})
        st = self.new(expected=1, with_icon=False)
        self.assertEqual(st["planner"]["status"], "waiting_input")
        self.invoke("answer", "--text", "再增加自由寻路。")
        revised = {"tasks": [self.plan["tasks"][2]],
                   "uncovered": [{"goal": "再增加自由寻路。", "reason": "当前模块仅支持固定对白。"}]}
        self.server.replies.extend([project_intent(revised), revised])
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
                self.assertEqual(c["mode"], "compiled")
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
