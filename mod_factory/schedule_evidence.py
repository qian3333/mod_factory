"""检查模型是否保留原文中明示的日程条件。模糊的指代和路线范围由模型解释。"""
import re

from .modules.npc import SEASON_KEYS, WEEKDAYS
from .scene_conditions import QUOTED
from .schedule_conditions import days


SEASONS = dict(zip("春夏秋冬", SEASON_KEYS))
WEEK = dict(zip("一二三四五六日", WEEKDAYS))
WEEK["天"] = "Sun"
ENGLISH_WEEK = dict(zip(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"), WEEKDAYS))
NUM = r"(?:\d{1,2}|[零〇一二两三四五六七八九十]{1,3})"
DIGITS = dict(zip("零一二三四五六七八九", range(10)), 两=2, 〇=0)
DATE = re.compile(rf"(?:第\s*)?({NUM})\s*[日号](?!程|常)|\bday\s+(\d{{1,2}})\b", re.I)
HEART = re.compile(rf"({NUM})\s*(?:颗心|心|[- ]?hearts?\b)", re.I)
CLOCK = re.compile(rf"(?P<period>凌晨|午夜|清晨|早上|上午|中午|下午|傍晚|晚上)?\s*(?P<hour>{NUM})"
                   rf"(?:[:：](?P<minute>\d{{2}})|[点时](?:(?P<half>半)|(?P<minutes>{NUM})分?)?|(?=\s*(?:am|pm)\b))"
                   r"\s*(?P<am>am|pm)?", re.I)
WEEKDAY = re.compile(r"(?:周|星期|礼拜)([一二三四五六日天])|(?<![a-z])(mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|"
                     r"thu(?:rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)s?(?![a-z])", re.I)
SEASON = re.compile(r"([春夏秋冬])(?:季|天|月|(?=周|星期|第|[一二三四五六七八九十0-9]))|"
                    r"(?<![a-z])(spring|summer|fall|autumn|winter)(?![a-z])", re.I)
RAIN = re.compile(r"雨天|下雨|落雨|rain(?:y|ing)?\b", re.I)
DRY = re.compile(r"晴天|不下雨|非雨天|不是雨天|dry\b|sunny\b", re.I)
ROUTINE = re.compile(r"平日|平时|普通日|常规日程|日常路线|日常行程|每天|每日|\bevery day\b|\bordinary days?\b|\bnormally\b", re.I)
TRAVEL = re.compile(r"去|回家|回到|出发|返回|动身|留在|待在|待家|在家|去往|前往|到访|抵达|到达|到(?=家|公交站|海滩|镇上|巴士站)|"
                    r"\b(?:visits?|go(?:es)?|stay(?:s)?|leav(?:e|es)|depart(?:s)?|arriv(?:e|es)|returns?|heads?)\b", re.I)
DEPART = re.compile(r"出发|动身|启程|\b(?:leave|leaves|depart|departs|set out)\b", re.I)
ARRIVE = re.compile(r"到达|抵达|到场|到(?=家|公交站|海滩|镇上|巴士站)|\barriv(?:e|es|al)\b", re.I)
SPEECH = re.compile(r"(?:说|问|台词|对白|回应|says?)\s*[是为:：]?\s*$", re.I)
OTHER_TOPIC = re.compile(r"生日|出生|聊天|对话|谈论|送礼|台词|birthday|dialogue", re.I)
SEPARATORS = re.compile(r"[。；！？.!?;\n]+|(?<!\d)[,，]|[,，](?!\d)|(?:然后|随后|接着|再)(?=\s*(?:回|去|出发|于|\d))|\bthen\b", re.I)
TILE = re.compile(r"(?<![\d:：])(\d{1,3})\s*[,，]\s*(\d{1,3})(?![\d:：])")
FACING = re.compile(r"(?:面朝|面向|朝向)([上右下左东南西北])")
FACING_SUFFIX = re.compile(r"\s*(?:(?:到达|抵达|到)(?:了|后|时)?\s*)?(?:面朝|面向|朝向)[上右下左东南西北]")
DIRECTIONS = {"上": 0, "北": 0, "右": 1, "东": 1, "下": 2, "南": 2, "左": 3, "西": 3}
NEGATIVE = re.compile(r"(?:不要|不许|禁止|不得|不能|不再|不)(?:前往|到访|去|回到)|\b(?:never visit|must not visit)", re.I)
PLACES = {"海滩": "Beach", "海边": "Beach", "沙滩": "Beach", "公交站": "BusStop", "公交车站": "BusStop", "巴士站": "BusStop",
          "镇上": "Town", "鹈鹕镇": "Town", "山区": "Mountain", "森林": "Forest", "酒吧": "Saloon", "杂货店": "SeedShop",
          "木匠商店": "ScienceHouse", "家里": "home", "家中": "home", "屋内": "home", "家": "home"}
PLACES.update({value.casefold(): value for value in PLACES.values()})
PLACE = re.compile(r"(?:去|留在|待在|回到|回|在|前往|抵达|到达|到访|到|(?:to|at|for|visit|visits)\s+(?:the\s+)?)\s*"
                   r"(" + "|".join(map(re.escape, sorted(PLACES, key=len, reverse=True))) + r")(?![a-z])", re.I)


def number(text):
    if text.isdecimal():
        return int(text)
    if "十" in text:
        tens, _, units = text.partition("十")
        return 10 * DIGITS.get(tens, 1) + DIGITS.get(units, 0)
    return DIGITS.get(text)


def calendar_hints(text):
    hints = {}
    for m in SEASON.finditer(text):
        season = SEASONS[m[1]] if m[1] else m[2].lower()
        hints.setdefault("season", set()).add("fall" if season == "autumn" else season)
    for m in WEEKDAY.finditer(text):
        day = WEEK[m[1]] if m[1] else ENGLISH_WEEK.get(m[2].lower(), m[2][:3].title())
        hints.setdefault("weekday", set()).add(day)
    for m in DATE.finditer(text):
        hints.setdefault("day", set()).add(number(m[1] or m[2]))
    for m in HEART.finditer(text):
        value = number(m[1])
        if value is None:
            continue
        before, after = text[:m.start()], text[m.end():].lstrip()
        if re.search(r"(?:不到|低于|不足|未满|under|below)\s*$", before, re.I) or after.startswith(("之前", "以前")):
            hints.setdefault("max_hearts", set()).add(value - 1)
        elif re.search(r"(?:最多|至多|不超过|at most)\s*$", before, re.I) or after.startswith("以下"):
            hints.setdefault("max_hearts", set()).add(value)
        else:
            hints.setdefault("min_hearts", set()).add(value)
    if DRY.search(text):
        hints["weather"] = {"dry"}
    elif RAIN.search(text):
        hints["weather"] = {"rain"}
    return hints


def clock_values(text):
    values = set()
    for m in CLOCK.finditer(text):
        hour, minute = number(m["hour"]), number(m["minute"] or m["minutes"] or "0")
        if hour is None or minute is None:
            continue
        if m["half"]:
            minute = 30
        period = (m["period"] or m["am"] or "").lower()
        if hour == 12 and period in ("am", "凌晨", "午夜", "晚上"):
            hour = 24
        elif hour <= 1 and (period in ("am", "凌晨", "午夜") or m["hour"].startswith("0")):
            hour += 24
        elif period in ("pm", "中午", "下午", "傍晚", "晚上") and 1 <= hour < 12:
            hour += 12
        elif hour < 6 and not period:
            continue
        values.add(hour * 100 + minute)
    return values


def rule_issues(expected, quote):
    if "tile" in expected and expected["tile"] not in [list(map(int, m.groups())) for m in TILE.finditer(quote)]:
        return ["日程格子须能在该站引句中核对。请保留实际坐标或将设定记为待确认。"]
    if "facing" in expected:
        explicit = {DIRECTIONS[m[1]] for m in FACING.finditer(quote)}
        directions = {"up": 0, "north": 0, "right": 1, "east": 1, "down": 2, "south": 2, "left": 3, "west": 3}
        for match in re.finditer(r"(?:面朝|朝向|面向|向|朝|fac(?:e[sd]?|ing))\s*(?:the\s+)?([上右下左东南西北0-3]|up|north|right|east|down|south|left|west)", quote, re.I):
            word = match[1].lower()
            explicit.add(int(word) if word.isdecimal() else DIRECTIONS.get(word, directions.get(word)))
        if expected["facing"] not in explicit:
            return ["日程朝向须有该站引句中的方向。请修正朝向或保留待确认的原话。"]
    requested = calendar_hints(quote)
    for key, value in expected["when"].items():
        if (key, value) in (("min_hearts", 0), ("max_hearts", 10)):
            continue
        if key in ("season", "weekday", "day", "min_hearts", "max_hearts") and key in requested and value not in requested[key]:
            return [f"原文没有给出日期条件 {key}={value}。请检查作用范围或保留待确认的原文。"]
    for exception in expected.get("except", ()):
        hints = calendar_hints(exception["quote"])
        scope = exception["when"]
        effective = {"weather": "dry", **expected["when"], **scope}
        if (any(value not in hints.get(k, ()) for k, value in scope.items()) or
                any(effective.get(k) not in values for k, values in hints.items())):
            return ["except 的范围须与自己的引句一致。请逐项保留例外的季节、星期、日期、天气和好感限制。"]
    clocks = clock_values(quote)
    for key in ("depart", "arrive"):
        if key in expected and (clocks and expected[key] not in clocks or
                                not clocks and not re.search(r"点|时|正午|午夜|[:：]|o.clock|noon|midnight|morning|evening", quote, re.I)):
            return [f"{key} 与本条引句中的时刻不符。"]
    return []


def dialogue_spans(text):
    return [m.span() for m in QUOTED.finditer(text) if SPEECH.search(text[:m.start()])]


def movement_clauses(text):
    letters = list(text)
    for start, end in dialogue_spans(text):
        letters[start:end] = " " * (end - start)
    visible = "".join(letters)
    start, prefix = 0, None
    for end in [*SEPARATORS.finditer(visible), None]:
        if end and end[0] in (",", "，") and FACING_SUFFIX.match(visible, end.end()):
            continue
        stop = end.start() if end else len(text)
        clause = visible[start:stop]
        if TRAVEL.search(clause) and not OTHER_TOPIC.search(clause):
            first = prefix if prefix is not None else start
            yield first, stop, visible[first:stop]
        comma = end and end[0] in (",", "，")
        prefix = start if comma and calendar_hints(clause) and not (TRAVEL.search(clause) or OTHER_TOPIC.search(clause)) else None
        start = end.end() if end else stop


def prevents_early_visits(permitted, candidates):
    before = {**permitted["when"], "min_hearts": 0, "max_hearts": permitted["when"]["min_hearts"] - 1}
    subjects = {r["subject"] for r in candidates if r["expected"] == permitted}
    bans = []
    for rule in candidates:
        expected = rule["expected"]
        if rule["subject"] not in subjects or expected["mode"] != "avoid" or expected["location"] != permitted["location"]:
            continue
        if all(expected[k] == permitted.get(k) for k in ("depart", "arrive", "tile", "facing") if k in expected):
            bans.append(({"weather": "dry", **expected["when"]}, [e["when"] for e in expected.get("except", ())]))
    for case in days(before, [e["when"] for e in permitted.get("except", ())]):
        if not any(case.matches(scope) and not any(case.matches(e) for e in exclusions) for scope, exclusions in bans):
            return False
    return True


def has_all_day_stay(timed, candidates, stays):
    subjects = {r["subject"] for r in candidates if r["expected"] == timed}
    for rule in stays:
        e = rule["expected"]
        if rule["subject"] not in subjects or e["location"] != timed["location"]:
            continue
        scope = {"weather": "rain"} if rule["kind"] == "npc_rain" else e["when"]
        if scope == timed["when"] and e.get("except", []) == timed.get("except", []):
            return True
    return False


def coverage_issues(text, rules, notes, all_rules):
    names = {r["subject"] for r in all_rules if r["subject"] not in (None, "*")}
    for start, end, clause in movement_clauses(text):
        hints, clocks = calendar_hints(clause), clock_values(clause)
        tiles = [list(map(int, m.groups())) for m in TILE.finditer(clause)]
        facings = {DIRECTIONS[m[1]] for m in FACING.finditer(clause)}
        ordinary = ROUTINE.search(clause)
        if not (ordinary or clocks or hints.keys() - {"weather"} or hints.get("weather") == {"dry"} or
                (tiles or facings) and ("weather" in hints or "日程" in clause or "路线" in clause)):
            continue
        # 雨天照常或只指定去处时，原有 npc_rain 已负责。具体时刻另查。
        if hints == {"weather": {"rain"}} and not (clocks or tiles or facings):
            continue
        wanted = {PLACES[m[1].casefold()] for m in PLACE.finditer(clause)}
        def cites_action(quote):
            pos = text.find(quote)
            while pos >= 0:
                fragment = text[max(pos, start):min(pos + len(quote), end)]
                if TRAVEL.search(fragment):
                    cited = calendar_hints(fragment)
                    if (all(values <= cited.get(k, set()) for k, values in hints.items()) and
                            clocks <= clock_values(fragment) and wanted <= {PLACES[m[1].casefold()] for m in PLACE.finditer(fragment)}):
                        return True
                pos = text.find(quote, pos + 1)
            return False

        if any(cites_action(n["quote"]) for n in notes):
            continue
        candidates = [r for r in rules if cites_action(r["quote"])]
        named = [n for n in names if n in clause]
        if len(named) == 1:
            candidates = [r for r in candidates if r["subject"] in (None, "*", named[0])]
        choices = [r["expected"] for r in candidates]
        choices = [e for e in choices if all(e["when"].get(k, "dry" if k == "weather" else None) in values
                                            for k, values in hints.items())]
        if ordinary and not (hints.keys() - {"weather"}):
            choices = [e for e in choices if not (e["when"].keys() - {"weather"})]
        if len(wanted) == 1:
            choices = [e for e in choices if e["location"] in wanted]
        negative = NEGATIVE.search(clause)
        if negative:
            choices = [e for e in choices if e["mode"] == "avoid"]
        else:
            choices = [e for e in choices if e["mode"] != "avoid"]
        if not negative and re.search(r"(?:整天|全天|留在|待在|all day)", clause, re.I) and not clocks:
            choices = [e for e in choices if e["mode"] == "stay"]
        if len(clocks) == 1:
            fields = ("depart",) if DEPART.search(clause) else ("arrive",) if ARRIVE.search(clause) else ("depart", "arrive")
            choices = [e for e in choices if any(e.get(k) in clocks for k in fields)]
        if len(tiles) == 1:
            choices = [e for e in choices if e.get("tile") == tiles[0]]
        if len(facings) == 1:
            choices = [e for e in choices if e.get("facing") in facings]
        if clocks and not negative and re.search(r"整天|全天|all day", clause, re.I):
            stays = [r for r in all_rules if r["kind"] in ("npc_rain", "npc_schedule") and r["expected"]["mode"] == "stay"
                     and (r["quote"] in text[start:end] or text[start:end].strip() in r["quote"])]
            if not all(has_all_day_stay(e, candidates, stays) for e in choices):
                return [f"原文 {clause.strip()!r} 同时指定了站点时刻和全天停留。请分别登记两条检查。"]
        if not choices or any(not values <= {c["when"].get(k, "dry" if k == "weather" else None) for c in choices}
                              for k, values in hints.items()):
            return [f"日程原文 {text[start:end].strip()!r} 缺少对应的角色、日期、地点或时刻检查。无法判断时请保留原文及原因。"]
        if re.search(r"才(?:能|会|可)|\bonly after\b", clause, re.I) and len(hints.get("min_hearts", ())) == 1:
            if not all(prevents_early_visits(e, candidates) for e in choices):
                return [f"原文 {clause.strip()!r} 限定了最低好感。请另行检查未达门槛时禁止到访。"]
    return []
