"""分工阶段的原文、初始站位和素材优先级。"""
import unittest
from mod_factory.project_plan import normalize_project_plan, prefer_uploaded_icon
from mod_factory.relations import check_relations, identity_issues
from mod_factory.modules import MODULES
from mod_factory.scene_conditions import opening_issues
from mod_factory.staged_planning import spec_issues
from types import SimpleNamespace
from mod_factory.staged_planning import bind_group_settings
from mod_factory.setting_facts import check_facts


class StageEvidence(unittest.TestCase):
    def test_branch_reply_is_not_the_opening_question(self):
        step = {"actor": "willy", "kind":"say", "text":"你愿意吗？"}
        spec = {"cast":[{"alias":"willy","npc":"Willy"}],"branches":[{"label":"愿意","steps":[step]}]}
        self.assertTrue(opening_issues(spec, ["威利问玩家要不要一起钓鱼。"]))
        self.assertFalse(opening_issues(spec, ["选「愿意」后威利问玩家什么时候出发。"]))
        self.assertFalse(opening_issues(spec, ["不要让威利问玩家要不要去。"]))
        self.assertFalse(opening_issues({**spec,"steps":[step]}, ["威利问玩家要不要一起钓鱼。"]))

    def test_branch_mail_cannot_silently_inherit_event_gates(self):
        gates = dict(after_event="739330",friend="Willy",hearts=2)
        task = dict(id="letter", name="来信", goals=["选「拒绝」后收到信。"],links=[{"field":"after_choice","from":"intro"}])
        source = dict(module="event",spec={**gates, "branches":[dict(outcome="later")]})
        indexed = {"intro":source,"letter":dict(module="mail")}
        spec = dict(name="来信",description="来信说明",letter="下次再来。",after_choice={"from":"intro","outcome":"later"})
        def check(values):
            return spec_issues({"spec":values},task,MODULES["mail"],indexed,"Example.Letters")
        self.assertFalse(check(spec))
        self.assertIn("重复继承",check({**spec,**gates})[0])
        task["goals"] = ["选「拒绝」后，已经看过原版剧情并达到两心才能收到信。"]
        self.assertFalse(check({**spec,**gates}))

    def test_nested_quotes_preserve_distinct_goal_ids(self):
        request = "玩家看过剧情，达到两心。"
        task = dict(id="a", module="event", goals=[request, "玩家看过剧情", "达到两心"], goal_ids=["g1", "g2"], spec={})
        normalize_project_plan({"tasks": [task]}, {"goals": [], "request": request})
        self.assertEqual(task["goals"], [request])
        self.assertEqual(task["goal_ids"], ["g1", "g2"])
        task["goals"].append("达到两心")
        normalize_project_plan({"tasks": [task]}, {"goals": [], "request": request + "达到两心"})
        self.assertEqual(task["goals"], [request, "达到两心"])

    def test_one_named_actor_does_not_share_individual_ownership(self):
        home = "她们住在公交站，阿澜和阿潮各站一格。"
        daily = "阿澜平日去镇上。"
        quote = "阿潮留在家里。"
        review = {"goals": [{"module": "npc", "id": f"g{i}", "decision": "skill_only", "quote": q}
                            for i,q in enumerate([home, daily, quote], 1)]}
        indexed = {"a": {"spec":{"name": "阿澜"}, "goal_ids":["g1","g2"], "goals":[home,daily]},
                   "b": {"spec":{"name": "阿潮"}, "goal_ids":["g3"], "goals":[quote]}}
        facts = [{"goal":"g1","subject":"*"},{"goal":"g2","subject":"阿澜"}]
        for _ in range(2):
            bind_group_settings(indexed, [{"members":["a","b"]}], review, facts)
        self.assertEqual(indexed["b"]["goal_ids"], ["g3","g1"])
        self.assertEqual(indexed["b"]["goals"], [quote,home])

    def test_uploaded_icon_requires_explicit_usage_and_unambiguous_aliases(self):
        tasks = [{"assets":{"icon":"invented"}} for _ in range(2)]
        for aliases, text in [(["icon","extra"], "共用上传的图标"), (["icon"],"不要共用上传的图标"),
                              (["icon"], "使用上传的图标"), (["icon"], "共用上传的图标 invented")]:
            prefer_uploaded_icon(tasks, aliases, text)
            self.assertEqual([t["assets"]["icon"] for t in tasks], ["invented"]*2)
        prefer_uploaded_icon(tasks, ["icon"], "共用随附的图标")
        self.assertEqual([t["assets"]["icon"] for t in tasks], ["icon"]*2)

    def test_dungeon_owns_rewarded_spawn(self):
        entry = "新增矿洞。"
        foe = "洞内生成一只骷髅，首次击败骷髅奖励100金。"
        for phrase, fail in ((foe,True), ("洞内再生成一只蝙蝠，击败蝙蝠不触发奖励。",False)):
            goals = [dict(module="dungeon",kind="implement",quote=entry),dict(module="enemy",kind="implement",quote=phrase)]
            result=check_relations([dict(field="location",producer="g1",consumer="g2",quote=phrase)],goals,entry+phrase)
            self.assertEqual(bool(result), fail)

    def test_misplaced_settings_have_actionable_feedback(self):
        quote = "事件发生在海滩。"
        for module, hint in (("event","没有需要登记"),("quest","monster")):
            errors = check_facts([dict(goal="g1",field="location",value="Beach",quote=quote)],
                                 [dict(module=module,kind="implement",quote=quote)],True)
            self.assertIn(hint,errors[0])
            self.assertIn("空数组",errors[0])

    def test_reward_exclusion_is_not_a_spawn_or_reward_instruction(self):
        quote = "击败蝙蝠不触发这份奖励。"
        target = SimpleNamespace(key="cave", module=MODULES["dungeon"], spec={"monster":"Skeleton"}, goals=[quote])
        self.assertFalse(identity_issues([target]))
        target.spec["monster"] = "Bat"
        self.assertTrue(identity_issues([target]))
        error = check_facts([dict(goal="g1",field="monster",value="Bat",quote="蝙蝠")],
                            [dict(module="dungeon",kind="implement",quote=quote)], True)
        self.assertIn("排除",error[0])

    def test_localized_location_needs_matching_quote(self):
        quote = "海滩垂钓。"
        goals = [dict(module="fish",kind="implement",quote=quote)]
        fact = dict(goal="g1",field="location",value="海滩",quote=quote)
        self.assertFalse(check_facts([fact], goals, True))
        self.assertEqual(fact["value"], "Beach")
        self.assertTrue(check_facts([{**fact,"value":"山区"}], goals, True))

