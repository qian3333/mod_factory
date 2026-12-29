"""恢复 Wiki 复核时，只有整批通过复查的决定才可以复用。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mod_factory import wiki
from mod_factory.modules import MODULES
from mod_factory.project_worker import Planner
from mod_factory.runner import Run, json_text, read_json, review_guidance, sha256, write_json


class ReviewRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "attempts" / "planner"
        source = {"title": "Modding:NPC data", "url": "fixture", "raw_file": "npc.json", "section": "Fields",
                  "revision": 1, "match": "term", "excerpt": "FriendsAndFamily stores relationships."}
        self.lookup = self.enterContext(patch.object(wiki, "search", return_value={
            "status": "matched", "edition": "fixture", "snapshot": "one", "license": "fixture", "sources": [source]}))
        self.goals = [{"kind": "implement", "module": "npc", "quote": text, "meaning": text, "query": "FriendsAndFamily",
                       "skills": [{"id": MODULES["npc"].SKILL_CANDIDATES[0], "reason": "村民关系。"}]}
                      for text in ("新增一对姐妹。", "不设置其他亲属。")]
        self.accept = {"goal": "g1", "decision": "accept", "reason": "登记姐妹关系。",
                       "citations": [{"id": "g1.1", "quote": "FriendsAndFamily"}]}
        self.exclude = {"goal": "g2", "decision": "exclude", "reason": "排除其他亲属。", "citations": []}

    def review(self, attempt, *replies):
        provider = Mock(model="fixture", events=[])
        provider.complete.side_effect = [json.dumps({"reviews": rows}) for rows in replies] or AssertionError("重复调用模型")
        run = Run(self.root / str(attempt), provider, 1, Planner, resume_scope=(1, "fixture"))
        request = "".join(g["quote"] for g in self.goals)
        result = review_guidance(run.path.parent, request, self.goals, run)
        self.assertEqual(provider.complete.call_count, len(replies))
        return result["goals"]

    def test_reuse_all_decisions_after_model_repairs_only_the_missing_goal(self):
        first = self.review(1, [self.exclude], [self.accept])
        self.assertEqual([g["decision"] for g in first], ["accept", "exclude"])
        self.assertEqual(first[0]["sources"][0]["excerpt"], "FriendsAndFamily")
        self.assertEqual(self.review(2), first)

    def test_changed_wiki_snapshot_requires_new_review(self):
        self.review(1, [self.accept, self.exclude])
        self.lookup.return_value["snapshot"] = "two"
        fresh = self.review(2, [self.accept, self.exclude])
        self.assertEqual(fresh[0]["sources"][0]["snapshot"], "two")

    def test_invalid_cached_batch_cannot_override_fresh_decisions(self):
        self.review(1, [self.accept, self.exclude])
        checkpoint, = self.root.glob("step-*.json")
        invalid = {**self.accept, "citations": [{"id": "g1.1", "quote": "fabricated rule"}]}
        fresh = {**self.exclude, "decision": "skill_only", "reason": "按本轮设定处理。"}
        # 旧版本可能只保存最后一次修正。即使摘要正确，也必须重新核对整批引文和目标。
        for attempt, stale in enumerate(([self.exclude], [invalid, self.exclude]), 2):
            with self.subTest(stale=stale):
                output = {"reviews": stale}
                write_json(checkpoint, {**read_json(checkpoint), "output": output,
                                        "digest": sha256(json_text(output).encode())})
                result = self.review(attempt, [self.accept, fresh])
                self.assertEqual([g["decision"] for g in result], ["accept", "skill_only"])
                self.assertEqual(result[1]["reason"], fresh["reason"])
