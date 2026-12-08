import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from mod_factory import guidance, wiki, wiki_index, wiki_source
from mod_factory.content import identity
from mod_factory.intent import check_intent
from mod_factory.modules import MODULES
from mod_factory.provider import ProviderError
from mod_factory.project_worker import plan_project
from mod_factory.runner import ROOT, Run, build, read_json, review_guidance


def article(title, revision, body):
    html = ('<nav>navigation</nav><div class="mw-parser-output"><script>noise</script>'
            '<h2><span id="Fields">Fields</span><span class="mw-editsection">edit</span></h2>'
            + body + '</div><footer>outside</footer>')
    return "Modding:" + title, revision, html, f"official/{revision}.json"


def route(quote, meaning, query="", *, kind="implement", module="npc"):
    return {"quote": quote, "meaning": meaning, "kind": kind, "module": module, "query": query,
            "skills": [{"id": MODULES[module].SKILL_CANDIDATES[-1], "reason": meaning}] if kind == "implement" else []}


class Provider:
    model = "scripted"

    def __init__(self, *replies):
        self.replies = iter(replies)
        self.calls = []

    def complete(self, system, context):
        self.calls.append((system, context))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply(context) if callable(reply) else reply)


class WikiTests(unittest.TestCase):
    def test_skills_only_skips_cached_text_and_sync(self):
        with patch.dict("os.environ", {"MOD_FACTORY_KNOWLEDGE": "skills-only"}):
            with patch.object(wiki, "open_index", side_effect=AssertionError("read Wiki")):
                self.assertEqual(wiki.search("日程", "npc")["sources"], [])
                self.assertEqual(wiki.status()["status"], "disabled")
            from mod_factory.wiki_index import sync
            with self.assertRaisesRegex(ValueError, "Skill"):
                sync()

    def setUp(self):
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {"MOD_FACTORY_WIKI_DIR": str(self.cache)}))
        self.records = [
            article("Index", 1, "Modding guides"),
            article("NPC data", 2, "<p>FriendsAndFamily stores relationships.</p>"),
            article("Schedule data", 3, "<p>rain2 is a rainy day schedule.</p>"),
            article("Gift taste data", 4, "<table><tr><td>love</td><td>reference IDs</td></tr></table>"),
            article("Shops", 5, "<p>Set Price and ItemId.</p>"),
            article("Fish data", 6, "<p>Weather can be rainy.</p>"),
        ]
        self.meta = {"edition": "fixture", "source": "fixture"}

    def install(self):
        return wiki_index.install(self.records, self.meta, self.cache)

    def test_chinese_topics_and_english_field_retrieve_attributed_sections(self):
        self.assertEqual(wiki.search("村民")["status"], "not_synced")
        info = self.install()
        with patch.object(wiki_source, "download", side_effect=AssertionError("offline")):
            found = wiki.search("双胞胎有雨天日程，最爱紫水晶", "npc")
            self.assertEqual(found["status"], "matched")
            self.assertEqual(found["snapshot"], info["snapshot"])
            pages = {r["title"]: r for r in found["sources"]}
            self.assertEqual(set(pages), {"Modding:NPC data", "Modding:Gift taste data", "Modding:Schedule data"})
            self.assertIn("reference IDs", pages["Modding:Gift taste data"]["excerpt"])
            field, = wiki.search("FriendsAndFamily")["sources"]
            self.assertEqual(field["url"], wiki_source.SITE + "/mediawiki/index.php?oldid=2#Fields")
            self.assertEqual(field["raw_file"], "official/2.json")
            self.assertEqual(field["section"], "Fields")
            self.assertEqual(field["excerpt"], "FriendsAndFamily stores relationships.")
            self.assertEqual(wiki.search("量子纠缠")["status"], "no_match")
            self.assertEqual(wiki.search("量子纠缠", "npc")["status"], "module_reference")
            self.assertEqual(wiki.search("量子纠缠", "dungeon")["status"], "no_match")
            self.assertEqual(wiki.search("Modding:Gift_taste_data")["sources"][0]["match"], "title")
            self.assertEqual(wiki.search("查 Data/Characters 与 Characters/schedules 的字段", limit=2)["sources"][0]["match"], "topic")
            self.assertEqual({r["title"] for r in wiki.search("Data/NPCGiftTastes 和 Data/Characters")["sources"]},
                             {"Modding:NPC data", "Modding:Gift taste data"})
            self.assertEqual(len(wiki.search("商店购买鱼种", limit=1)["sources"]), 1)
            with self.assertRaises(ValueError):
                wiki.search("x", limit=0)

    def test_full_replacement_deduplicates_and_preserves_previous_index_on_failure(self):
        self.records += [article("NPC data", 12, "<p>FriendsAndFamily updated.</p>"),
                         ("Modding:Draft", 0, '<div class="noarticletext">empty</div>', "empty")]
        info = self.install()
        self.assertEqual((info["source_files"], info["pages"], info["aliases"]), (8, 6, 1))
        self.assertEqual(info["unpublished"], ["Modding:Draft"])
        self.assertEqual(wiki.search("FriendsAndFamily")["sources"][0]["revision"], 12)
        original = wiki.db_path(self.cache).read_bytes()
        for broken in ([article("NPC data", 3, "incomplete")],
                       [*self.records, ("Modding:Bad", 20, "<p>login</p>", "bad")]):
            with self.assertRaises(ValueError):
                wiki_index.install(broken, self.meta, self.cache)
            self.assertEqual(wiki.db_path(self.cache).read_bytes(), original)
            self.assertEqual(wiki.status()["snapshot"], info["snapshot"])

    def test_pinned_blobs_are_checked_before_reuse(self):
        body = b"test wiki source"
        digest = hashlib.sha1(b"blob 16\0" + body).hexdigest()
        with patch.object(wiki_source, "mirror_manifest", return_value={"Modding_Index.html": digest}):
            with patch.object(wiki_source, "download", return_value=body) as fetch:
                _, path = next(iter(wiki_source.mirror_files(self.cache)))
                self.assertEqual(list(wiki_source.mirror_files(self.cache))[0][1], path)
                fetch.assert_called_once()
            path.write_bytes(b"corrupt")
            with patch.object(wiki_source, "download", return_value=b"wrong"), self.assertRaises(ValueError):
                list(wiki_source.mirror_files(self.cache))

    def test_official_source_follows_continuation_and_pins_page_revisions(self):
        calls = []
        def reply(url):
            args = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
            calls.append(args)
            if "siprop" in args:
                result = {"query": {"namespaces": {"570": {"id": 570, "name": "Modding"}}}}
            elif args["action"] == "parse":
                title, rev, html, _ = self.records[int(args["oldid"]) - 1]
                result = {"parse": {"title": title, "revid": rev, "text": html}}
            else:
                n = int("gapcontinue" in args)
                title, rev, _, _ = self.records[n]
                result = {"query": {"pages": [{"title": title, "lastrevid": rev}]}}
                if n == 0:
                    result["continue"] = {"continue": "gapcontinue||", "gapcontinue": "NPC_data"}
            return json.dumps(result).encode()
        with patch.object(wiki_source, "download", side_effect=reply), patch.object(wiki_source.time, "sleep"):
            self.assertEqual(wiki_index.sync("official")["pages"], 2)
            self.assertEqual([p["oldid"] for p in calls if "oldid" in p], ["1", "2"])
            self.assertTrue(any(p.get("gapnamespace") == "570" and "gapcontinue" in p for p in calls))
            calls.clear()
            wiki_index.sync("official")
            self.assertFalse(any("oldid" in p for p in calls))
            (self.cache / "official" / "2.json").write_bytes(b"incomplete")
            wiki_index.sync("official")
            self.assertEqual([p["oldid"] for p in calls if "oldid" in p], ["2"])

    def test_single_build_uses_skills_first_then_reviews_ranked_candidates_and_preserves_exclusion(self):
        self.install()
        positive, negative = "阿澜碰上落雨就留在公交站。", "不要新增送礼玩法。"
        goals = [route(positive, "设置阿澜的雨天日程。", "Data/NPCGiftTastes"),
                 route(negative, "保留原有送礼设置。", kind="exclude")]
        intent = {"goals": goals, "requirements": [negative], "prices": [], "preferences": [], "settings": []}
        module = MODULES["npc"]
        spec = {"name": "阿澜", "description": "观察天色。", **module.example,
                "rain_route": [{"time": 610, "stop": "BusStop 22 5", "facing": 2}]}

        def verify(context):
            row, = context["goals"]
            self.assertEqual(row["candidates"][0]["title"], "Modding:Gift taste data")
            self.assertEqual(row["candidates"][0]["ranks"][0]["rank"], 1)
            right = next(c for c in row["candidates"] if c["title"] == "Modding:Schedule data")
            return {"reviews": [{"goal": "g1", "decision": "accept", "reason": "该段说明雨天日程。",
                                 "citations": [{"id": right["id"], "quote": "rain2 is a rainy day schedule."}]}]}

        rain = {"kind": "npc_rain", "module": "npc", "subject": "阿澜", "quote": "落雨就留在公交站",
                "expected": {"mode": "stay", "location": "BusStop"}}
        gifts = {"kind": "forbid_field", "module": "npc", "subject": "*", "quote": negative,
                 "expected": {"field": "gifts", "mode": "preserve"}}
        conditions = {"goals": [{"goal": "g1", "checks": [rain], "unverified": []},
                                {"goal": "g2", "checks": [gifts], "unverified": []}]}
        provider = Provider(intent, {"goal": "g1", "wiki_query": "Characters/schedules rain2"}, verify, conditions,
                            {"status": "ready", "npc": spec})
        run = Run(self.cache, provider, 0, module)
        assets = ROOT / "examples/playtests/assets"
        images = {"sprite": (assets / "alan-walk.png").read_bytes(), "portrait": (assets / "alan-portrait.png").read_bytes()}
        with patch.object(wiki, "search", wraps=wiki.search) as search:
            report = build(run, positive + negative, identity(module, "Demo.Rain", "Demo", "0.1.0"), "uploaded", images)
        self.assertEqual(report["status"], "built", report)
        self.assertEqual(len(provider.calls), 5)
        self.assertNotIn("wiki_evidence", provider.calls[0][1])
        self.assertIn("stardew-story", provider.calls[0][1]["skill_catalog"])
        self.assertIn("# 人物与剧情", provider.calls[1][0])
        self.assertEqual([(g["id"], g["quote"]) for g in provider.calls[3][1]["goals"]],
                         [("g1", positive), ("g2", negative)])
        self.assertFalse(any(negative in call.args[0] for call in search.call_args_list))
        accepted, excluded = read_json(run.path / "wiki.json")["goals"]
        self.assertEqual(excluded["decision"], "exclude")
        self.assertEqual([s["title"] for s in accepted["sources"]], ["Modding:Schedule data"])
        self.assertIn("g1.1", accepted["unused_candidates"])
        planner_input = provider.calls[-1][1]
        self.assertNotIn("reference IDs", json.dumps(planner_input["wiki_evidence"]))
        self.assertNotIn("Data/NPCGiftTastes", json.dumps(planner_input))
        self.assertNotIn("gifts", report["npc"])
        self.assertEqual(read_json(run.path / "wiki-candidates.json")["goals"][0]["lookups"][-1]["query"],
                         "Characters/schedules rain2")

    def test_invalid_or_missing_evidence_degrades_without_fabricating_citations(self):
        self.install()
        goals = [route("添加姊妹。", "登记亲属关系。", "FriendsAndFamily"), route("礼物呢？", "是否改变礼物喜好？", kind="clarify")]
        for ref in ({"id": "g2.1", "quote": "FriendsAndFamily"}, {"id": "g1.1", "quote": "fabricated rule"}):
            with self.subTest(ref=ref):
                provider = Provider({"reviews": [{"goal": "g1", "decision": "accept", "citations": [ref], "reason": "确认。"}]})
                run = Run(self.cache, provider, 0, MODULES["npc"])
                result = review_guidance(run.path, "添加姊妹。礼物呢？", goals, run)
                a, b = result["goals"]
                self.assertEqual((a["decision"], a["sources"], b["decision"]), ("skill_only", [], "clarify"))
        run = Run(self.cache, Provider(ProviderError("timeout", "temporary")), 0, MODULES["npc"])
        self.assertEqual(review_guidance(run.path, goals[0]["quote"], goals[:1], run)["goals"][0]["decision"], "skill_only")
        wiki.db_path(self.cache).write_bytes(b"damaged sqlite database")
        run = Run(self.cache, Provider(), 0, MODULES["npc"])
        evidence = review_guidance(run.path, goals[0]["quote"], goals[:1], run)
        self.assertEqual(evidence["lookup_status"], ["unavailable"])
        self.assertEqual(evidence["goals"][0]["sources"], [])
        self.assertEqual(run.call_number, 0)

    def test_project_review_can_correct_module_and_discard_the_previous_modules_sources(self):
        self.install()
        quote = "给威利的柜台添一个卖一百金的商品。"
        initial = route(quote, "做一条新鱼。", "Fish data", module="fish")
        intent = {"goals": [initial], "requirements": [], "preferences": [], "prices": [], "settings": []}
        module = MODULES["item"]
        skills = [{"id": "stardew-shops", "reason": "用户要求将普通商品上架。"}]
        revise = {"goal": "g1", "decision": "rematch", "reason": "柜台商品可由物品模块直接上架。",
                  "citations": [], "replacement": {"meaning": "增加柜台商品。", "module": "item", "skills": skills}}
        plan = {"tasks": [{"id": "goods", "module": "item", "goals": [quote], "depends_on": [], "assets": {"icon": "icon"},
                           "spec": {"name": "木雕", "description": "一件商品。", "shop_id": "FishShop", "shop_price": 100,
                                    "sell_price": 50, "edibility": -300}}], "uncovered": []}
        job = {"request": quote, "mod_id": "Demo.Story", "assets": {}, "retries": 0}
        prices = [{"entry":"g1", "field":"shop_price", "value":100, "evidence":"卖一百金"}]
        provider = Provider(intent, {"reviews": [revise]}, {"prices": prices}, plan)
        self.assertEqual(plan_project(job, self.cache, provider), plan)
        self.assertNotIn("wiki_evidence", provider.calls[0][1])
        final = provider.calls[-1][1]
        self.assertEqual(final["wiki_evidence"]["prices"], prices)
        self.assertEqual(set(final["modules"]), {module.KEY})
        self.assertIn("# 商店上架", provider.calls[-1][0])
        goal, = final["wiki_evidence"]["goals"]
        self.assertEqual((goal["module"], goal["sources"], goal["review_action"]), ("item", [], "rematch"))
        self.assertEqual(guidance.for_task(final["wiki_evidence"], "fish", [quote])["goals"], [])
        candidates, = read_json(self.cache / "wiki-candidates.json")["goals"]
        self.assertTrue(candidates["candidates"])
        verified, errors = guidance.validated_reviews({"reviews": [revise]}, [candidates], {"fish": MODULES["fish"]})
        self.assertFalse(verified)
        self.assertTrue(errors)

    def test_project_reviewer_honors_an_unresolved_choice(self):
        self.install()
        quote = "给姐妹准备一份心意。"
        goals = [route(quote, "可能是收礼，也可能是回信。", "Data/NPCGiftTastes")]
        choice = {"goal": "g1", "decision": "clarify", "citations": [], "reason": "希望姐妹收到礼物还是寄出回信？"}
        provider = Provider({"goals": goals, "requirements": [], "preferences": [], "prices": [], "settings": []}, {"reviews": [choice]})
        self.assertEqual(plan_project({"request": quote, "assets": {}, "retries": 0, "mod_id": "Demo.Ask"},
                                      self.cache, provider), {"question": choice["reason"]})
        self.assertEqual(len(provider.calls), 2)

    def test_multigoal_review_keeps_negation_and_rejects_second_lookup(self):
        self.install()
        goals = [route(f"第{i}人喜欢礼物。", "设置礼物喜好。", "Data/NPCGiftTastes") for i in range(4)]
        goals.append(route("不要新增送礼。", "设置礼物。", "Data/NPCGiftTastes"))
        request = "".join(g["quote"] for g in goals)
        def no_citations(context):
            return {"reviews": [{"goal": g["id"], "decision": "skill_only", "citations": [], "reason": "采用已选 Skill。"}
                                for g in context["goals"]]}
        exclude = {"reviews": [{"goal": "g5", "decision": "exclude", "citations": [], "reason": "玩家排除了新增送礼。"}]}
        pending = {"goal": "g5", "wiki_query": "Gift taste data"}
        provider = Provider(no_citations, pending, pending, exclude)
        run = Run(self.cache, provider, 1, MODULES["npc"])
        evidence = review_guidance(run.path, request, goals, run)
        self.assertEqual(len(provider.calls[0][1]["goals"]), 4)
        self.assertEqual(len(provider.calls[1][1]["goals"]), 1)
        self.assertEqual(evidence["goals"][-1]["decision"], "exclude")
        self.assertEqual(evidence["goals"][-1]["skills"], [])
        self.assertIn("issues", provider.calls[-1][1])
        self.assertEqual(len(provider.calls), 4)

    def test_invalid_citation_only_degrades_its_goal(self):
        self.install()
        goals = [route("设定姐妹的亲属关系。", "姐妹有亲属关系。", "FriendsAndFamily"),
                 route("不要新增送礼玩法。", "设定送礼。", "Data/NPCGiftTastes")]
        wrong = {"goal": "g1", "decision": "accept", "reason": "查亲属字段。", "citations": [{"id": "g2.1", "quote": "love"}]}
        exclude = {"goal": "g2", "decision": "exclude", "reason": "用户明确排除了新增送礼。", "citations": []}
        run = Run(self.cache, Provider({"reviews": [wrong, exclude]}), 0, MODULES["npc"])
        request = "".join(g["quote"] for g in goals)
        evidence = review_guidance(run.path, request, goals, run)
        related, excluded = evidence["goals"]
        self.assertEqual([related["decision"], excluded["decision"]], ["skill_only", "exclude"])
        self.assertFalse(related["sources"])
        self.assertEqual(guidance.for_task(evidence, "npc", [goals[0]["quote"]])["goals"], [related, excluded])

    def test_review_repair_preserves_a_confirmed_exclusion(self):
        self.install()
        goals = [route("两人是姐妹。", "登记亲属关系。", "FriendsAndFamily"),
                 route("不要新增送礼。", "新增礼物。", "Data/NPCGiftTastes")]
        wrong = {"goal": "g1", "decision": "accept", "reason": "核对字段。", "citations": [{"id": "g1.999", "quote": "x"}]}
        exclude = {"goal": "g2", "decision": "exclude", "reason": "用户排除了送礼玩法。", "citations": []}
        def fix(context):
            row = context["goals"][0]
            candidate = next(c for c in row["candidates"] if c["title"] == "Modding:NPC data")
            return {"reviews": [{**wrong, "citations": [{"id": candidate["id"], "quote": "FriendsAndFamily stores relationships."}]}]}
        run = Run(self.cache, Provider({"reviews": [wrong, exclude]}, fix), 1, MODULES["npc"])
        results = review_guidance(run.path, "".join(g["quote"] for g in goals), goals, run)
        self.assertEqual([g["decision"] for g in results["goals"]], ["accept", "exclude"])
        self.assertEqual(run.call_number, 2)

    def test_project_price_mentions_need_an_explanation(self):
        quote = "旧价150金，威利现在用一百金卖这件商品。"
        goals = [route(quote, "在威利店里卖商品。", module="item")]
        base = {"goals": goals, "requirements": [], "preferences": [], "settings": []}
        price = {"entry": "g1", "field": "shop_price", "value": 100, "evidence": "一百金卖这件商品"}
        old = {"entry": "g1", "field": "context", "value": 150, "evidence": "旧价150金", "reason": "用于说明旧价。"}
        self.assertTrue(check_intent({**base, "prices": [price]}, quote, MODULES))
        self.assertFalse(check_intent({**base, "prices": [price, old]}, quote, MODULES))
        for changed in ({**old, "entry":"g2"}, {**old, "value":99}, {**old, "evidence":"玩家可得150金"}):
            self.assertTrue(check_intent({**base, "prices":[price, changed]}, quote, MODULES))

    def test_project_rejects_task_created_from_an_exclusion(self):
        positive, negative = "给潘妮加一句对白。", "不要新增信件。"
        intent = {"goals": [route(positive, "增加潘妮的对白。", module="dialogue"),
                            route(negative, "保留原有信件。", kind="exclude", module="mail")],
                  "requirements": [negative], "preferences": [], "prices": []}
        def task(key, module, quotes):
            return {"id": key, "module": module, "goals": quotes, "depends_on": [], "assets": {},
                    "spec": {"name": "潘妮的问候", "description": "周一问候玩家。", **MODULES[module].example}}
        first = {"tasks": [task("talk", "dialogue", [positive]), task("letter", "mail", [negative])], "uncovered": []}
        corrected = {"tasks": [task("talk", "dialogue", [positive, negative])], "uncovered": []}
        no_mail = {"kind": "forbid_module", "module": "mail", "subject": "*", "quote": negative, "expected": {}}
        conditions = {"goals": [{"goal": "g2", "checks": [no_mail], "unverified": []}]}
        provider = Provider(intent, conditions, first, corrected)
        job = {"request": positive + negative, "mod_id": "Demo.Dialogue", "assets": {}, "retries": 1}
        self.assertEqual(plan_project(job, self.cache, provider), corrected)
        self.assertTrue(any("letter 缺少已选 mail Skill 的实现目标" in error for error in provider.calls[-1][1]["issues"]))
