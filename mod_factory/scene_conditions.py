"""把玩家指定的事件要求与编译器使用的地图、演员和演出步骤逐项核对。"""
import re

from .content import valid_text
from .modules.defined import plan_field_errors
from .modules.scenes import SCENE_FIELDS, SCENE_LOCATIONS, STEPS, VILLAGERS, scene_cast, step_actor


KINDS = ("event_location", "event_repeat", "event_cast", "event_speech")
QUOTED = re.compile(r"「([^」\n]+)」|『([^』\n]+)』|“([^”\n]+)”|\"([^\"\n]+)\"|‘([^’\n]+)’|(?<![a-z0-9])'([^'\n]+)'(?![a-z0-9])", re.I)
AFTER_CHOICE = re.compile(r"(?:选择|选中|选了|选|\bchooses?|\bpicks?)\s*(?:" + QUOTED.pattern +
                          r")\s*(?:之后|以后|后|时)?\s*[,，:：]?\s*$", re.I)
FIRST = re.compile(r"(?:最先|率先|先|第一个|第一位)(?:开口|说话|发言|说|讲)|第一句(?:台词)?由|"
                   r"\b(?:speaks?|talks?|says?) first\b|\bfirst (?:speaker|to speak)\b", re.I)
LAST = re.compile(r"最后(?:一个|一位)?(?:开口|发言|说话|说)|\b(?:speaks?|talks?) last\b", re.I)
SPEAKING = re.compile(r"开口|发言|说话|各说|\bspeaks?\b", re.I)
ATTENDANCE = re.compile(r"同场|在场|出场|登场|到场|同台|碰面|\b(?:both present|appear together)\b", re.I)
COUNT = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
EACH_SPEAKS = re.compile(r"([两二三四五六七八九十]|\d{1,2})(?:位|名|个)?(?:村民|角色|人|演员)"
                         r"(?:均须|均要|都要|都须|都|分别|各自|各)(?:开口|发言|说话|说)")
REPEAT = re.compile(r"每(?:个存档|档)只.{0,5}一次|(?:只|仅)(?:能|会)?(?:演出|演|播放|触发|发生|看|出现)?一[次遍回]|"
                    r"一次性(?:事件|剧情|活动)|(?:不会|不要|不可|不再|不允许|不能|不可以)(?:重复|再次)(?:播放|触发)|"
                    r"\bonly once\b|\bone[- ](?:shot|time)\b", re.I)
RECUR = re.compile(r"(?<!不)(?:可以|允许|可)(?:重复|再次)(?:触发|播放|演出)|\brepeatable\b", re.I)
SAY_BEFORE = re.compile(r"(?:说(?:出|道)?|问(?:道)?|喊(?:道)?|答(?:道)?|台词(?:是|为)?|"
                        r"\b(?:says?|asks?|replies|line is))\s*[：:,，]?\s*$", re.I)
OFFSTAGE = re.compile(r"(?:旁白|画外音|\bnarrator)\s*(?:最先|先|最后|的)?\s*$|"
                      r"(?:散场后|(?:剧情|事件|演出)结束后|\bafter the (?:scene|event) ends)\s*[,，]?[^，,。；！？.!?;\n]*$", re.I)
PLACES = {alias.casefold(): code for code, aliases in SCENE_LOCATIONS.items() for alias in (code, *aliases)}
AT_PLACE = re.compile(r"(?:来到|进入|走进|回到|在|地点(?:是|为)|场地(?:是|为)|\b(?:at|in|enter)\s+(?:the\s+)?)\s*"
                      r"(?P<place>" + "|".join(re.escape(a) for a in sorted(PLACES, key=len, reverse=True)) + r")(?![a-z])", re.I)
SCENE_BEFORE = re.compile(r"(?:剧情|事件|场景|过场|活动|节庆|会面|碰面|见面|\bscene|\bevent|\bmeet)\s*"
                         r"(?:发生|安排|设定|举办|举行|设|is set|takes place)?\s*$", re.I)
SCENE_AFTER = re.compile(r"\s*(?:\d+\s*[,，]\s*\d+\s*)?(?:碰面|会面|见面|相遇|重逢|触发|上演|举办|举行|播放)")
ACTORS = {alias.casefold(): code for code, label in VILLAGERS.items() for alias in (code, label)}
ACTOR_NAME = r"(?<![a-z])(?:" + "|".join(re.escape(a) for a in sorted(ACTORS, key=len, reverse=True)) + r")(?![a-z])"
NAMED_SPEAKER = re.compile(r"(" + ACTOR_NAME + r")\s*(?:最先|率先|先|最后|第一个|第一位|也要|也|要)?\s*$", re.I)
CAST_LIST = re.compile(r"(?P<names>" + ACTOR_NAME + r"(?:\s*(?:、|和|与|跟|及|,|and)\s*" + ACTOR_NAME +
                       r")*)\s*(?:都|一同|一起|同时)?\s*$", re.I)
NEGATED = re.compile(r"(?:不要|不得|不能|不应|不许|不准|禁止|不)(?:再)?\s*$")
NEGATED_ACTOR = re.compile(r"(?:别让|禁止|不许让|不让|不要让)\s*$")


def opening_issues(spec, quotes):
    """选择前的提问必须由指定村民说出。选项内的回答不能代替开场发言。"""
    if not spec.get("branches"):
        return []
    cast = scene_cast(spec)
    speakers = {cast.get(step_actor(step)) for step in spec.get("steps", ()) if step["kind"] == "say"}
    errors = []
    for quote in quotes:
        narration = QUOTED.sub("…", quote)
        for verb in re.finditer(r"(?:询问|问)玩家", narration):
            required = named_speaker(narration[:verb.start()])
            actor = required.get("actor")
            if (actor and actor not in speakers and required.get("mode") != "silent"
                    and "branch" not in required and not re.search(r"选(?:择)?…", narration[:verb.start()])):
                errors.append(f"请在主线 steps 中用 say 让 {actor} 向玩家提问。question 只显示选项问题。")
    return list(dict.fromkeys(errors))


def named_speaker(prefix):
    negative = NEGATED.search(prefix)
    match = NAMED_SPEAKER.search(prefix[:negative.start()] if negative else prefix)
    required = {}
    if match:
        required["actor"] = ACTORS[match[1].casefold()]
        before = prefix[:match.start()]
        choice = AFTER_CHOICE.search(before)
        if choice:
            required["branch"] = choice[choice.lastindex]
        negative = negative or NEGATED_ACTOR.search(before)
    if negative:
        required["mode"] = "silent"
    return required


def quoted_lines(text):
    for match in QUOTED.finditer(text):
        prefix = text[:match.start()]
        verb = SAY_BEFORE.search(prefix)
        if verb:
            yield match, match[match.lastindex], verb, not OFFSTAGE.search(prefix[:verb.start()])


def cues(text):
    """这些字面线索只检查模型是否遗漏要求。代词、群体和分支归属由模型解释。"""
    for match, line, verb, in_scene in quoted_lines(text):
        if not in_scene:
            continue
        prefix = text[:match.start()]
        required = {"text": line, **named_speaker(prefix[:verb.start()])}
        ending = prefix.rstrip(" ：:,，")
        for pattern, position in ((FIRST, "first"), (LAST, "last")):
            if any(m.end() == len(ending) for m in pattern.finditer(ending)):
                required["position"] = position
        yield match.span(match.lastindex), "event_speech", required
    narration = QUOTED.sub(lambda m: " " * len(m[0]), text)
    for match in AT_PLACE.finditer(narration):
        if (match[0].startswith(("地点", "场地")) or SCENE_BEFORE.search(narration[:match.start()])
                or SCENE_AFTER.match(narration, match.end())):
            yield match.span("place"), "event_location", {"location": PLACES[match["place"].casefold()]}
    for match in ATTENDANCE.finditer(narration):
        prefix = AT_PLACE.sub(" ", narration[:match.start()]).rstrip()
        negated = NEGATED.search(prefix)
        if negated:
            prefix = prefix[:negated.start()]
        actors = CAST_LIST.search(prefix)
        scope = {"mode": "excludes"} if negated else {}
        if actors:
            before = prefix[:actors.start()].rstrip()
            names = [ACTORS[m[0].casefold()] for m in re.finditer(ACTOR_NAME, actors["names"], re.I)]
            if before.endswith(("只有", "只让", "仅有", "仅让")):
                yield match.span(), "event_cast", {"actors": names, "mode": "exact"}
                continue
            if NEGATED_ACTOR.search(before):
                scope = {"mode": "excludes"}
            for name in names:
                yield match.span(), "event_cast", {"participant": name, **scope}
        else:
            yield match.span(), "event_cast", scope
    for match in EACH_SPEAKS.finditer(narration):
        if OFFSTAGE.search(narration[:match.start()]):
            continue
        count = int(match[1]) if match[1].isdigit() else COUNT[match[1]]
        yield match.span(), "event_speech", {"speaker_count": count}
    for pattern, kind, required in ((REPEAT, "event_repeat", {"mode": "once"}), (RECUR, "event_repeat", {"mode": "repeatable"}),
                                    (SPEAKING, "event_speech", {}), (FIRST, "event_speech", {"position": "first"}),
                                    (LAST, "event_speech", {"position": "last"})):
        for match in pattern.finditer(narration):
            if kind == "event_speech" and OFFSTAGE.search(narration[:match.start()]):
                continue
            binding = named_speaker(text[:match.start()]) if kind == "event_speech" else {}
            yield match.span(), kind, {**required, **binding}


def coverage_issues(text, rules, notes):
    for (start, end), kind, required in cues(text):
        def covers(quote):
            # 引句的起点必须使整个线索（含台词标点）落在同一次原文引用内。
            return text.find(quote, max(0, end - len(quote)), start + len(quote)) >= 0

        if any(covers(n["quote"]) for n in notes):
            continue
        checks = [r["expected"] for r in rules if r["kind"] == kind and covers(r["quote"])]
        if kind == "event_cast":
            if required.get("mode") == "exact":
                found = any(c["mode"] == "exact" and set(c["actors"]) - {"farmer"} == set(required["actors"]) for c in checks)
            else:
                modes = ("excludes",) if required.get("mode") == "excludes" else ("includes", "exact")
                found = any(c["mode"] in modes and ("participant" not in required or required["participant"] in c["actors"]) for c in checks)
        elif "speaker_count" in required:
            found = len({c["actor"] for c in checks if c.get("mode") != "silent"}) >= required["speaker_count"]
        else:
            found = any(required.items() <= c.items() and
                        (kind != "event_speech" or c.get("mode") != "silent" or required.get("mode") == "silent")
                        for c in checks)
        if not found:
            return [f"原文 {text[start:end]!r} 缺少对应的 {kind} 检查 {required}。请核对原话，或写明无法检查的原因。"]
    return []


def valid_rule(kind, expected, quote, request, modules):
    def reference(value, vanilla, project_module):
        return valid_text(value, 80) and (value in vanilla or (project_module in modules and value in request))

    if kind == "event_location":
        if set(expected) != {"location"} or not reference(expected["location"], SCENE_LOCATIONS, "map"):
            return ["event_location 须指定受支持的原版地点 ID 或原文中的项目地图名。"]
    elif kind == "event_repeat":
        if set(expected) != {"mode"} or expected["mode"] not in ("once", "repeatable"):
            return ["event_repeat.mode 须为 once 或 repeatable。"]
    elif kind == "event_cast":
        if set(expected) != {"actors", "mode"} or expected["mode"] not in ("includes", "exact", "excludes"):
            return ["event_cast 须含 actors 和 mode。mode 使用 includes、exact 或 excludes。"]
        actors = expected["actors"]
        if (not isinstance(actors, list) or (not actors and expected["mode"] != "exact")
                or not all(a == "farmer" or reference(a, VILLAGERS, "npc") for a in actors)
                or len(set(actors)) != len(actors)):
            return ["actors 须逐人列出原版村民 ID、原文中的项目角色名或 farmer，每人只列一次。"]
    else:
        if not {"actor"} <= expected.keys() <= {"actor", "position", "text", "branch", "mode"}:
            return ["event_speech 须含 actor。可填写 position、text、branch 和 mode。"]
        if expected["actor"] == "farmer" or not reference(expected["actor"], VILLAGERS, "npc"):
            return ["actor 须为能在剧情中发言的原版村民 ID 或原文中的项目角色名。"]
        if (expected.get("mode", "speaks") not in ("speaks", "silent") or
                expected.get("mode") == "silent" and ("text" in expected or "position" in expected)):
            return ["要求某人保持沉默时填 mode=silent，并省略 position 和 text。普通发言可省略 mode。"]
        if expected.get("position", "any") not in ("first", "any", "last"):
            return ["event_speech.position 须为 first、any 或 last。"]
        if "branch" in expected:
            branch = expected["branch"]
            if plan_field_errors(branch, SCENE_FIELDS["branches"]["rows"]["label"], "branch") or branch not in request:
                return ["branch 须逐字采用原文指定的选项文字。"]
        if "text" in expected:
            line = expected["text"]
            if plan_field_errors(line, STEPS["variants"]["say"]["text"], "text") or line not in quote:
                return ["text 须为该引句中的完整可编译台词，保留标点。"]
            spoken = list(quoted_lines(quote))
            if spoken and not any(line == value and in_scene for _, value, _, in_scene in spoken):
                return ["text 须采用角色在本场剧情中说的完整台词，保留标点。"]
    return []


def resolve(name, module, ids):
    vanilla = SCENE_LOCATIONS if module == "map" else VILLAGERS
    project_id = ids.get((module, name))
    if name in vanilla:
        if (module, name) in ids:
            return None, f"{name!r} 同时是原版 ID 和项目名称，无法唯一定位。"
        return name, None
    if project_id is None:
        return None, f"{name!r} 缺少唯一的项目{'地图' if module == 'map' else '角色'} ID。"
    return project_id, None


def speech_difference(expected, spec, cast, ids):
    def lines(steps):
        return [{"actor": cast[step_actor(s)], "text": s["text"]} for s in steps if s["kind"] == "say"]

    main = lines(spec.get("steps", ()))
    branches = {b["label"]: lines(b["steps"]) for b in spec.get("branches", ())}
    actual = {"main": main, "branches": branches}
    actor, error = resolve(expected["actor"], "npc", ids)
    if error:
        return actual, error
    branch = expected.get("branch")
    if branch is not None:
        if branch not in branches:
            return actual, f"缺少原文指定的选项 {branch!r}。方案的选项为 {list(branches)!r}。"
        paths = [(branch, branches[branch])]
    else:
        paths = [(label, main + tail) for label, tail in branches.items()] or [("主线", main)]
    position = expected.get("position", "any")
    for label, spoken in paths:
        if expected.get("mode") == "silent":
            unexpected = next((s for s in spoken if s["actor"] == actor), None)
            if unexpected:
                return actual, f"{label}中 {actor} 应保持沉默，实际说了「{unexpected['text']}」。"
            continue
        candidates = spoken
        if position == "first":
            candidates = spoken[:1]
        elif position == "last":
            candidates = spoken[-1:]
        if any(s["actor"] == actor and ("text" not in expected or s["text"] == expected["text"]) for s in candidates):
            continue
        detail = "、".join(f"{s['actor']}「{s['text']}」" for s in candidates[:4]) or "无人发言"
        wanted = {"first": "第一个发言", "last": "最后发言", "any": "发言"}[position]
        literal = f"并说「{expected['text']}」" if "text" in expected else ""
        return actual, f"{label}中应由 {actor} {wanted}{literal}。实际发言记录为 {detail}。"
    return actual, None


def compare(check, spec, ids):
    kind, expected = check["kind"], check["expected"]
    if kind == "event_location":
        place, error = resolve(expected["location"], "map", ids)
        actual = {"location": spec["location"]}
        if not error and spec["location"] != place:
            error = f"事件地点应为 {place}，方案使用了 {spec['location']}。"
        return actual, error
    if kind == "event_repeat":
        mode = "repeatable" if "cooldown_days" in spec else "once"
        actual = {"mode": mode, "cooldown_days": spec.get("cooldown_days")}
        error = None if mode == expected["mode"] else f"要求 {expected['mode']}，方案为 {mode}，冷却天数为 {actual['cooldown_days']}。"
        return actual, error
    cast = scene_cast(spec)
    if kind == "event_speech":
        return speech_difference(expected, spec, cast, ids)
    present = set(cast.values())
    actual = {"actors": sorted(present)}
    wanted = set()
    for name in expected["actors"]:
        if name == "farmer":
            wanted.add(name)
            continue
        actor, error = resolve(name, "npc", ids)
        if error:
            return actual, error
        wanted.add(actor)
    if "farmer" not in wanted:
        present.discard("farmer")
    if expected["mode"] == "excludes":
        extra = present & wanted
        return actual, f"这些角色应当缺席：{sorted(extra)}。" if extra else None
    missing = wanted - present
    extra = present - wanted if expected["mode"] == "exact" else set()
    if missing or extra:
        return actual, f"出场名单不符。缺少 {sorted(missing)}，额外出场 {sorted(extra)}。"
    return actual, None
