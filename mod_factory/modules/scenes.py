"""将结构化角色、演出步骤与日历条件编译成原版事件。"""
from .defined import entry, enum, integer, optional, sentence
from .progress import GATES, choice_flag, conditions as progress_conditions


VILLAGERS = {"Abigail": "阿比盖尔", "Clint": "克林特", "Gus": "格斯", "Leah": "莉亚", "Lewis": "刘易斯",
             "Marnie": "玛妮", "Penny": "潘妮", "Pierre": "皮埃尔", "Robin": "罗宾", "Willy": "威利",
             **{name: name for name in ("Alex", "Caroline", "Demetrius", "Dwarf", "Elliott", "Emily", "Evelyn",
                "George", "Haley", "Harvey", "Jas", "Jodi", "Kent", "Krobus", "Leo", "Linus", "Maru", "Pam",
                "Sam", "Sandy", "Sebastian", "Shane", "Vincent", "Wizard")}}
SCENE_LOCATIONS = {"BusStop": ("公交站", "巴士站", "公交车站", "巴士车站", "bus stop"),
                   "Town": ("鹈鹕镇", "镇上", "镇中心", "小镇", "Pelican Town"),
                   "Mountain": ("山区", "山上"), "Beach": ("海滩", "沙滩", "海边"),
                   "Backwoods": ("边远森林", "偏远森林", "Backwoods")}
FACING = integer(0, 3)
ACTOR = {"identifier": True, "description": "引用已登记的演员别名。farmer 只用于玩家移动和转向。"}
CAST_ALIAS = {"identifier": True, "description": "村民的独立别名，不能使用 farmer 或 guest。玩家由顶层 x、y 定位。"}
MOVE = {"actor": ACTOR, "dx": integer(-20, 20), "dy": integer(-20, 20), "facing": FACING}
STEPS = {"variants": {"move": MOVE, "face": {"actor": ACTOR, "facing": FACING},
                      "say": {"actor": optional(ACTOR), "text": sentence(220)}, "message": {"text": sentence(220)},
                      "pause": {"ms": integer(1, 10000)}}, "max_rows": 40, "min_rows": 1}
REACTIONS = {"rows": {"actor": ACTOR, "line": optional(sentence(220)), "points": optional(integer(-250, 250))},
             "min_rows": 1, "max_rows": 16}
SCENE_FIELDS = {
    "friend": optional(enum(VILLAGERS)), "hearts": optional(integer(0, 14), "与 friend 的最低好感心数。"),
    **GATES, "cast": optional({"rows": {"alias": CAST_ALIAS, "npc": enum(VILLAGERS), "x": integer(0, 200),
                           "y": integer(0, 200), "facing": FACING}, "min_rows": 1, "max_rows": 16}),
    "location": enum(tuple(SCENE_LOCATIONS)), "x": integer(0, 200), "y": integer(0, 200),
    "line": sentence(240), "guest": optional(enum(VILLAGERS)), "guest_x": optional(integer(0, 200)),
    "guest_y": optional(integer(0, 200)), "steps": optional(STEPS),
    "question": optional(sentence(180)), "branches": optional({"rows": {"label": sentence(60), "steps": STEPS,
                                                                      "outcome": optional({"identifier": True}),
                                                                      "reactions": optional(REACTIONS),
                                                                      "topic_days": optional(integer(0, 28))},
                                                               "min_rows": 2, "max_rows": 4}),
}
RANDOM_FIELDS = {"chance": optional(integer(0, 100), "同一存档、同一剧情每天共用一次抽取结果。"),
                 "cooldown_days": optional(integer(1, 112), "从触发日起，多少天后可再触发。"),
                 "weather": optional(enum(("rainy", "sunny"))), "start": optional(integer(600, 2600)),
                 "end": optional(integer(600, 2600))}


def scene_cast(plan):
    actors = {"farmer": "farmer"}
    if "guest" in plan:
        actors["guest"] = plan["guest"]
    actors.update((member["alias"], member["npc"]) for member in plan.get("cast", ()))
    return actors


def step_actor(step):
    return step.get("actor", "guest" if step["kind"] == "say" else "farmer")


def scene_errors(plan):
    errors = []
    if ("friend" in plan) != ("hearts" in plan):
        errors.append("好感门槛须同时指定 friend 和 hearts。")
    if len({"guest", "guest_x", "guest_y"} & plan.keys()) not in (0, 3):
        errors.append("演出角色须同时指定 guest、guest_x 和 guest_y。")
    if "guest" in plan and (plan["x"], plan["y"]) == (plan["guest_x"], plan["guest_y"]):
        errors.append("玩家和角色须从不同格子开始。")
    aliases = {"farmer", "guest"}
    speakers = {"guest"} if "guest" in plan else set()
    npcs = {plan.get("guest")}
    tiles = {(plan["x"], plan["y"]), (plan.get("guest_x"), plan.get("guest_y"))}
    for member in plan.get("cast", ()):
        tile = (member["x"], member["y"])
        alias = member["alias"]
        if alias == "farmer":
            errors.append("请从 cast 删除 farmer 行。玩家已在顶层 x、y 登记。cast 只列村民，每人一行。")
        elif alias in aliases or member["npc"] in npcs or tile in tiles:
            errors.append("每位演员须有独立的别名、角色和出场格。farmer 和 guest 是保留别名。")
        speakers.add(alias)
        aliases.add(alias)
        npcs.add(member["npc"])
        tiles.add(tile)
    branches = plan.get("branches", [])
    if branches and "question" not in plan:
        errors.append("填写 branches 时，请在 spec.question 中填写向玩家展示的问题。")
    if "question" in plan and not branches:
        errors.append("填写 question 时，请在 spec.branches 中列出玩家可选的分支。")
    if len({b["label"] for b in branches}) != len(branches):
        errors.append("每个分支的 label 须互不重复。")
    outcomes = [b["outcome"] for b in branches if "outcome" in b]
    if outcomes and (len(outcomes) != len(branches) or len(set(outcomes)) != len(outcomes) or "cooldown_days" in plan):
        errors.append("保存选择的事件须一次性触发，每个选项须有独立的 outcome。")
    for branch in branches:
        reactions = branch.get("reactions", [])
        if reactions and "outcome" not in branch:
            errors.append("分支产生好感或交谈回应时须指定 outcome。")
        if any("line" in row for row in reactions) != ("topic_days" in branch):
            errors.append("分支含后续台词时须指定 topic_days。")
        actors = [row["actor"] for row in reactions]
        if len(set(actors)) != len(actors) or not speakers.issuperset(actors):
            errors.append("每条回应须使用已登记的村民演员，每名演员在同一分支只填写一次。")
        if any("line" not in row and not row.get("points") for row in reactions):
            errors.append("角色回应须填写后续台词或非零好感点数。")
    if ("start" in plan) != ("end" in plan):
        errors.append("剧情时段须同时指定 start 和 end。")
    elif "start" in plan and (plan["start"] > plan["end"] or any(plan[f] % 100 >= 60 for f in ("start", "end"))):
        errors.append("剧情时段无效。")
    for steps in [plan.get("steps", []), *(b["steps"] for b in branches)]:
        for step in steps:
            actor = step_actor(step)
            if actor not in speakers and (actor != "farmer" or step["kind"] == "say"):
                errors.append(f"该步骤引用了未声明或不能发言的演员 {actor}。")
            if step["kind"] == "move" and bool(step["dx"]) == bool(step["dy"]):
                errors.append("每个 move 步骤只沿一个方向移动。")
    texts = [plan.get("question", ""), *(b["label"] for b in branches),
             *(s.get("text", "") for b in branches for s in b["steps"])]
    if any("(break)" in t.lower() for t in texts):
        errors.append("分支文本不能包含 (break)。")
    return errors


def step_commands(steps, cast):
    for step in steps:
        kind = step["kind"]
        actor = cast[step_actor(step)]
        if kind == "say":
            yield f'speak {actor} "{step["text"]}"'
        elif kind == "message":
            yield f'message "{step["text"]}"'
        elif kind == "pause":
            yield f'pause {step["ms"]}'
        elif kind == "move":
            yield f'move {actor} {step["dx"]} {step["dy"]} {step["facing"]}'
        else:
            yield f'faceDirection {actor} {step["facing"]}'


def question_command(question, options):
    return "quickQuestion " + "#".join([question, *(label for label, _ in options)]) + "(break)" + \
        "(break)".join("\\".join(commands) for _, commands in options)


def scene_patches(plan, pack):
    event = pack["entry_id"]
    conditions = [event, *(f"GameStateQuery {query}" for query in progress_conditions(plan))]
    if "friend" in plan:
        conditions.append(f"GameStateQuery PLAYER_FRIENDSHIP_POINTS Current {plan['friend']} {250 * plan['hearts']}")
    if "season" in plan:
        conditions.append(f"GameStateQuery SEASON_DAY {plan['season']} {plan['day']}")
    if "start" in plan:
        conditions.append(f"Time {plan['start']} {plan['end']}")
    if "weather" in plan:
        conditions.append(f"Weather {plan['weather']}")
    if "chance" in plan:
        conditions.append(f"GameStateQuery SYNCED_RANDOM day {event} {plan['chance'] / 100:g}")
    cooldown = event + "_cooldown"
    if "cooldown_days" in plan:
        conditions.append(f"GameStateQuery PLAYER_STAT Current {cooldown} 0 0")
    actors = f"farmer {plan['x']} {plan['y']} 2"
    cast = scene_cast(plan)
    if "guest" in plan:
        actors += f" {plan['guest']} {plan['guest_x']} {plan['guest_y']} 2"
    for member in plan.get("cast", ()):
        actors += f" {member['npc']} {member['x']} {member['y']} {member['facing']}"
    camera = f"{plan['x']} {plan['y']}" if {"steps", "branches", "guest", "cast"} & plan.keys() else "-1000 -1000"
    commands = ["none", camera, actors]
    if "cooldown_days" in plan:
        commands.extend([f"action IncrementStat {cooldown} {plan['cooldown_days']}", f"eventSeen {event} false"])
    skippable = ("steps" in plan or "branches" in plan) and not any("outcome" in b for b in plan.get("branches", ()))
    if skippable:
        if "reward" in plan:
            commands.append(f"setSkipActions AddMoney {plan['reward']}")
        commands.append("skippable")
    commands.append(f'message "{plan["line"]}"')
    commands.extend(step_commands(plan.get("steps", []), cast))
    dialogue = []
    if "branches" in plan:
        options = []
        for branch in plan["branches"]:
            actions = list(step_commands(branch["steps"], cast))
            if "outcome" in branch:
                flag = choice_flag(event, branch["outcome"])
                topic_id = flag + ".talk"
                effects = [f"action AddMail Current {flag} received"]
                if "topic_days" in branch:
                    effects.append(f"addConversationTopic {topic_id} {branch['topic_days']}")
                for response in branch.get("reactions", ()):
                    villager = cast[response["actor"]]
                    if response.get("points"):
                        effects.append(f"friendship {villager} {response['points']}")
                    if "line" in response:
                        dialogue.append(entry(f"Characters/Dialogue/{villager}", topic_id, response["line"]))
                actions = effects + actions
            options.append((branch["label"], actions))
        commands.append(question_command(plan["question"], options))
    if "reward" in plan:
        pay = f"action AddMoney {plan['reward']}"
        if skippable:
            commands.extend(["beginSimultaneousCommand", pay, "setSkipActions", "endSimultaneousCommand"])
        else:
            commands.append(pay)
    event_key = "/".join(conditions) if len(conditions) > 1 else event + "/"
    patches = [entry(f"Data/Events/{plan['location']}", event_key, "/".join([*commands, "end"]))]
    if "cooldown_days" in plan:
        patches.append(entry("Data/TriggerActions", cooldown, {"Id": cooldown, "Trigger": "DayStarted",
            "Condition": f"PLAYER_STAT Current {cooldown} 1", "Actions": [f"IncrementStat {cooldown} -1"],
            "MarkActionApplied": False}))
    return patches + dialogue
