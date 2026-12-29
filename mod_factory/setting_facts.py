"""核对模型在规划前从玩家原话摘录的设定。"""
import re

from .content import same_value, valid_text
from .modules.farm import FISH_DEFAULTS
from .modules.monsters import MONSTERS
from .modules.npc import home_location
from .modules.scenes import SCENE_LOCATIONS
from .scene_conditions import QUOTED
from .schedule_evidence import TILE, clock_values, dialogue_spans, number


FIELDS = {
    "item": {"shop_id": "上架商店"},
    "shop": {"shop": "上架商店", "stock": "库存", "day": "每季上架日期", "season": "上架季节",
             "start": "开始营业时刻", "end": "结束营业时刻"},
    "fish": {"location": "钓获地点", "season": "钓获季节", "start": "开始钓获时刻", "end": "结束钓获时刻",
             "weather": "钓获天气", "chance": "地点出现概率（%）", "difficulty": "钓鱼难度",
             "movement": "游动方式", "min_size": "最小长度", "max_size": "最大长度", "min_level": "最低钓鱼等级"},
    "npc": {"home_location": "住所或常驻地图", "home_tile": "住所或常驻格子", "greeting": "初见台词",
            "birth_season": "生日季节", "birth_day": "生日日期"},
    "enemy": {"monster": "刷怪种类", "health": "生命值", "damage": "伤害"},
    "dungeon": {"monster": "击败奖励的怪物种类", "health": "生命值", "damage": "伤害"},
    "quest": {"monster": "讨伐目标种类"},
}
PRICE_LABELS = {"shop_price": "玩家买价（金）", "sell_price": "基础出货价（金）"}
SELLERS = {"SeedShop": ("皮埃尔", "杂货店", "pierre"), "Saloon": ("餐吧", "酒吧", "格斯", "gus"),
           "AnimalShop": ("玛妮", "牧场", "marnie"), "FishShop": ("威利", "鱼店", "鱼铺", "willy")}
PLACES = {**SCENE_LOCATIONS, "Saloon": SELLERS["Saloon"], "SeedShop": SELLERS["SeedShop"],
          "Forest": ("森林",), "ScienceHouse": ("木匠", "木工坊", "罗宾家", "carpenter")}
HOME = re.compile(r"住|家在|家设|家位于|家安排|home|liv(?:e|es|ing)|residen", re.I)
VISIT = re.compile(r"不(?:是)?常驻|不站在|雨天|晴天|星期|周[一二三四五六日天]|临时|偶尔|到访")
TRADE = re.compile(r"上架|商店|鱼店|杂货店|酒吧|餐吧|牧场|卖|售|买|出售|购买|店里|shop|store|sell|sold|buy|stock", re.I)
CLAUSE = re.compile(r"[，,](?!\s*\d)|[。；;！？!?\n]")
DENIED = re.compile(r"不(?:要|许|能|住在|在)|别在|禁止|从不|\b(?:not|never|avoid)\b", re.I)
OPTIONAL = re.compile(r"最好|尽量|例如|比如|可选|或者|随便|优先|偏好|大约|左右|prefer|optional|for example", re.I)
SELL_PRICE = re.compile(r"出货|卖出价|(?:卖给|出售给)(?:商店|店主)|玩家(?:获得|收到)|sell(?:ing)? price|ships? for|shipping", re.I)
BUY_PRICE = re.compile(r"买入|买价|购买|买一|花费|购入|(?:卖给|出售给)玩家|buy(?:ing)? price|purchas|costs?", re.I)
MONEY_AMOUNT = re.compile(r"(?<![0-9.,])([0-9]+(?:,[0-9]{3})*)\s*(?:金币|金|g(?:old)?(?![a-z]))", re.I)
COLLECTIVE = re.compile(r"都|均|共同|两人|两位|每人|全体|她们|他们|双胞胎|\b(?:both|all|each)\b", re.I)
SEASONS = {"Spring": ("春", "春季"), "Summer": ("夏", "夏季"), "Fall": ("秋", "秋季", "autumn"), "Winter": ("冬", "冬季")}
WEATHER = {"sunny": ("晴", "晴天", "无雨", "不下雨"), "rainy": ("雨", "雨天", "rain"),
           "both": ("天气不限", "不限天气", "任何天气", "全天气", "any weather")}
WEATHER_HINT = re.compile(r"天气|雨天|晴天|下雨|无雨|晴朗|晴时|雨时|(?<![a-z])(?:weather|sunny|rain(?:y|ing)?)(?![a-z])", re.I)
MOVEMENTS = {"mixed": ("混合",), "dart": ("窜", "冲刺"), "smooth": ("平滑", "平稳"),
             "sinker": ("下沉",), "floater": ("上浮",)}
MONSTER_ALIASES = {"Green_Slime": "绿色?史莱姆"}
MONSTER_NAMES = {
    key: re.compile(rf"(?<![a-z]){key.replace('_', '[ _]')}s?(?![a-z])|{MONSTER_ALIASES.get(key, label)}", re.I)
    for key, label in MONSTERS.items()
}
EN_NUMBERS = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), range(20)))
EN_NUMBERS.update(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
EN_UNITS = {"hundred": 100, "thousand": 1000, "million": 1_000_000}
EN_WORD = "(?:" + "|".join((*EN_NUMBERS, *EN_UNITS)) + ")"
EN_AMOUNT = re.compile(rf"\b{EN_WORD}(?:[\s-]+(?:and\s+)?{EN_WORD})*\b", re.I)


def mentions(value, aliases, quote):
    if not isinstance(value, str) or value not in aliases:
        return False
    return any(word.casefold() in quote.casefold() for word in (value, *aliases[value]))


def has_number(value, quote):
    # 允许“65g”“三十金”和“1,000 金”。数字边界防止把 130 当成 30。
    if value == 0 and re.search(r"免费|无偿|free\b", quote, re.I):
        return True
    for token in re.findall(r"[0-9]+(?:,[0-9]{3})*|[零〇一二两三四五六七八九十百千万]+", quote):
        if token[0].isascii():
            if (token.replace(",", "").lstrip("0") or "0") == str(value):
                return True
        elif chinese_amount(token) == value:
            return True
    for match in EN_AMOUNT.finditer(quote):
        total = section = 0
        for word in re.findall("[a-z]+", match[0].lower()):
            if word in EN_NUMBERS:
                section += EN_NUMBERS[word]
            elif word == "hundred":
                section = (section or 1) * 100
            elif word in EN_UNITS:
                total += (section or 1) * EN_UNITS[word]
                section = 0
        if total + section == value:
            return True
    return False


def chinese_amount(token):
    total = section = digit = 0
    for ch in token:
        if ch == "万":
            total += (section + digit or 1) * 10000
            section = digit = 0
        elif ch in "十百千":
            section += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[ch]
            digit = 0
        else:
            digit = number(ch) or 0
    return total + section + digit


def opposite_price_role(role, quote):
    expected, other = (BUY_PRICE, SELL_PRICE) if role == "shop_price" else (SELL_PRICE, BUY_PRICE)
    return bool(other.search(quote) and not expected.search(quote))


def price_conflict(role, value, quote):
    clauses = [c for part in CLAUSE.split(quote) for c in part.split("、") if has_number(value, c)]
    # 同一短句含不同金额时，另一处“出货价”不能排除本处的购买价。
    return bool(clauses) and all(opposite_price_role(role, c)
                                 and all(has_number(value, m[0]) for m in MONEY_AMOUNT.finditer(c)) for c in clauses)


def normalize_value(field, value):
    """只统一模型的值。引句和所属目标仍按玩家的原文核对。"""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if field == "birth_season":
        return normalize_value("season", value)
    if field == "birth_day" and re.fullmatch(r"\d{1,2}", text):
        return int(text)
    if field in ("start", "end"):
        if re.fullmatch(r"[0-9]{1,2}[:：][0-5][0-9]", text):
            times = clock_values(text)
            if len(times) == 1:
                return times.pop()
        if re.fullmatch(r"[0-9]{3,4}", text):
            return int(text)
    elif field == "home_tile":
        if (text[:1], text[-1:]) in (("(", ")"), ("（", "）"), ("[", "]")):
            text = text[1:-1].strip()
        match = TILE.fullmatch(text)
        if match:
            return list(map(int, match.groups()))
    elif field in ("season", "weather", "movement", "location", "home_location"):
        aliases = {"season": SEASONS, "weather": WEATHER, "movement": MOVEMENTS,
                   "location": PLACES, "home_location": PLACES}[field]
        matches = [key for key, names in aliases.items()
                   if any(text.casefold() == name.casefold() for name in (key, *names))]
        if len(matches) == 1:
            return matches[0]
    return value


def home_clause(clause, goal):
    if DENIED.search(clause):
        return False
    if HOME.search(clause):
        return True
    # 没有单独住所时，NPC 编译器用 Home 表示常驻站位。一次到访不能当作常驻。
    if "常驻" not in goal or HOME.search(goal) or not re.search(r"常驻|站在|驻点", clause):
        return False
    # 模型可能只截取“站在…”而省去前面的“雨天”。回到完整分句确认。
    parts = [p for p in CLAUSE.split(goal) if not (DENIED.search(p) or VISIT.search(p) or clock_values(p))]
    return any(clause in part for part in parts) and any(
        "常驻" in part and any(mentions(k, PLACES, clause) and mentions(k, PLACES, part) for k in PLACES)
        for part in parts)


INTRO = re.compile(r"(?:(?:初见|初次见面|第一次见面|首次见面)(?:时|的)?\s*(?:逐字|原样|一字不改地?)?"
                   r"(?:说|台词|对白)\s*[是为:：]?|\b(?:first greeting|introduction|first meeting)\s*(?:is|says?)?:?)\s*$", re.I)


def introductions(text):
    """只核对玩家明确指定的初见原话。台词内部的标点、否定词和地点均属于台词。"""
    for line in QUOTED.finditer(text):
        lead = CLAUSE.split(text[:line.start()])[-1]
        intro = INTRO.search(lead)
        if not intro or DENIED.search(lead) or OPTIONAL.search(lead) or re.search(r"别(?:让|在|给|初)", lead):
            continue
        yield intro[0] + line[0], next(part for part in line.groups() if part is not None)


def shared_home_tiles(goal):
    """从同一句的共同住所和各自站位中提取姓名与格子，不跨句套用到出行日程。"""
    for sentence in re.split(r"[。；;！？!?\n]", goal):
        clauses = CLAUSE.split(sentence)
        if not HOME.search(clauses[0]) or DENIED.search(clauses[0]) or VISIT.search(clauses[0]):
            continue
        if not COLLECTIVE.search(clauses[0]) and not re.search(r"\w+[和与、]\w+住", clauses[0]):
            continue
        if not any(mentions(place, PLACES, clauses[0]) for place in PLACES):
            continue
        for part in clauses[1:]:
            match = re.fullmatch(r"\s*([\w·]{1,20})站在\s*[(（]?" + TILE.pattern + r"[）)]?\s*", part)
            if not match or DENIED.search(part) or VISIT.search(part) or clock_values(part):
                break
            name, x, y = match.groups()
            yield name, [int(x), int(y)], part.strip()


def birthday(text):
    match = re.search(r"生日(?:都|均)?(?:设为|在|为|是)?\s*([春夏秋冬])(?:季|天)?\s*第?\s*(\d{1,2})\s*[日天]", text)
    if match and 1 <= int(match[2]) <= 28 and not (DENIED.search(text) or OPTIONAL.search(text)):
        return {"birth_season": next(k for k, names in SEASONS.items() if match[1] in names),
                "birth_day": int(match[2])}
    return {}


def supports(field, value, quote, *, goal=""):
    if field in ("birth_day", "birth_season"):
        return any(field in date and same_value(date[field], value) for date in map(birthday, CLAUSE.split(quote)))
    if field == "greeting":
        return any(line == value and evidence.strip() in quote for evidence, line in introductions(goal or quote))
    if field == "monster":
        return isinstance(value, str) and value in MONSTER_NAMES and MONSTER_NAMES[value].search(quote)
    if field == "home_tile":
        return (isinstance(value, list) and len(value) == 2 and all(type(v) is int for v in value)
                and (any(home_clause(c, goal or quote) and
                         any(list(map(int, m.groups())) == value for m in TILE.finditer(c)) for c in CLAUSE.split(quote))
                     or any(tile == value and part in quote for _, tile, part in shared_home_tiles(goal or quote))))
    if field == "home_location":
        return any(home_clause(c, goal or quote) and mentions(value, PLACES, c) for c in CLAUSE.split(quote))
    if field in ("shop", "shop_id"):
        if value is None:
            return re.search(r"不上架|不出售|没有商店|无商店|not for sale|no shop", quote, re.I)
        return any(TRADE.search(c) and not (DENIED.search(c) or SELL_PRICE.search(c) and not BUY_PRICE.search(c))
                   and mentions(value, SELLERS, c) for c in CLAUSE.split(quote))
    if field in ("day", "stock") and value is None:
        expression = r"每天|每日|每个营业日|every (?:open )?day|daily" if field == "day" else r"不限量|不限购|无限|unlimited"
        return re.search(expression, quote, re.I)
    if field in ("location", "season", "weather", "movement"):
        aliases = {"location": PLACES, "season": SEASONS, "weather": WEATHER, "movement": MOVEMENTS}[field]
        if field == "weather" and value == "both" and not re.search(r"天气|weather", quote, re.I):
            return False
        if field == "weather" and value == "rainy" and re.search(r"无雨|不下雨|非雨天|no rain", quote, re.I):
            return False
        return mentions(value, aliases, quote)
    if type(value) is not int or value < 0:
        return False
    if field in ("start", "end"):
        if not 600 <= value <= 2600 or value % 100 >= 60:
            return False
        times = clock_values(quote)
        if len(times) == 2 and re.search(r"至|到|[-~～]|\bto\b", quote):
            return value == (min(times) if field == "start" else max(times))
        return value in times if times else has_number(value, quote)
    return has_number(value, quote)


def fields_for(module, project):
    fields = FIELDS.get(module, {})
    if not project and module in ("fish", "shop"):
        return {**fields, "price": PRICE_LABELS["sell_price" if module == "fish" else "shop_price"]}
    return fields


def excluded_kill_reward(quote):
    """仅识别明确排除击败奖励的分句。保留其他分句对同种敌人的生成要求。"""
    return bool(re.search(r"(?:击败|击杀|消灭)[^，,。；;！？!?\n]{1,20}?(?:不|不会|不能|不得)(?:触发|发放|获得|给予|给)[^，,。；;！？!?\n]{0,8}奖励", quote))


def check_facts(facts, goals, project):
    """收集所有设定错误。全部通过后，后续规划统一使用规范值。"""
    if not isinstance(facts, list):
        return ["settings 须为数组。"]
    by_id = {f"g{i}": g for i, g in enumerate(goals, 1) if g["kind"] == "implement"}
    seen = {}
    errors, normalized = [], []
    for i, fact in enumerate(facts):
        if not isinstance(fact, dict) or not {"goal", "field", "quote"} <= fact.keys() <= {"goal", "field", "quote", "subject", "value"}:
            errors.append(f"settings[{i}] 须含 goal、field 和 quote。可附 subject 和 value。")
            continue
        goal_id, field, quote, subject = (fact.get(k) for k in ("goal", "field", "quote", "subject"))
        goal = by_id.get(goal_id) if isinstance(goal_id, str) else None
        if (goal and goal["module"] == "npc" and field in ("season", "day")
                and isinstance(quote, str) and birthday(quote)):
            field = fact["field"] = "birth_" + field
        if not goal or not isinstance(field, str):
            errors.append(f"settings[{i}] 的 goal 须指向实现目标，field 须为字符串。")
            continue
        allowed = fields_for(goal["module"], project)
        if field not in allowed:
            hint = (f"只允许 {', '.join(allowed)}。" if allowed else "此模块没有需要登记的设定。")
            errors.append(f"settings[{i}] 的 {goal_id} 属于 {goal['module']}，不支持 {field!r}。{hint}"
                          "请保留需求原话，从 settings 移除该项。没有合规设定时返回空数组。")
            continue
        if not isinstance(quote, str) or not quote.strip() or quote not in goal["quote"]:
            errors.append(f"{goal_id}.{field} 的 quote 须逐字摘录该目标的原文。")
            continue
        if subject == "*" and not COLLECTIVE.search(quote):
            errors.append(f"{goal_id}.{field} 的共同设定须引用适用于所有对象的原话。")
            continue
        if subject not in (None, "*") and (not valid_text(subject, 100) or subject not in goal["quote"]):
            errors.append(f"{goal_id}.{field} 的 subject 须使用该目标中的名称。")
            continue
        if "value" not in fact:
            continue
        if field == "monster" and goal["module"] == "dungeon" and excluded_kill_reward(goal["quote"]):
            if not any(not excluded_kill_reward(part) and supports(field, fact["value"], part)
                       for part in CLAUSE.split(goal["quote"])):
                errors.append(f"{goal_id} 明确排除了这类怪物的击败奖励。请从 settings 删除该条 monster，"
                              "保留排除要求。dungeon.monster 只登记触发奖励的种类。")
                continue
        role = "sell_price" if goal["module"] == "fish" else "shop_price"
        value = normalize_value(field, fact["value"])
        if field == "home_tile" and subject:
            names = {name for name, tile, part in shared_home_tiles(goal["quote"]) if tile == value and part in quote}
            if names and subject not in names:
                errors.append(f"{goal_id}.home_tile 的站位与 {subject} 不符。请逐人核对原文。")
                continue
        if not supports(field, value, quote, goal=goal["quote"]) or field == "price" and price_conflict(role, value, quote):
            errors.append(f"{goal_id}.{field} 的引句无法核对值 {fact['value']!r}。请核对原文和字段格式。")
            continue
        key = (goal_id, subject, field)
        if key in seen and not same_value(seen[key], value):
            errors.append(f"{goal_id}.{field} 的同一对象有两个值。请按对象拆分或澄清需求。")
        seen[key] = value
        normalized.append((fact, value))
    for (goal_id, subject, field), start in seen.items():
        if field == "start" and (goal_id, subject, "end") in seen:
            end = seen[goal_id, subject, "end"]
            if start > end or start == end and by_id[goal_id]["module"] == "fish":
                errors.append(f"{goal_id}.start 和 end 的顺序不正确。请核对起止时刻。")
    if not errors:
        for fact, value in normalized:
            fact["value"] = value
    return errors


def effective_fields(module, spec):
    """每项返回实际值及程序使用的默认规则。只登记本版支持的字段。"""
    values = {f: (spec[f], None) for f in FIELDS.get(module, {}) if f in spec}
    if module in ("enemy", "dungeon") and "monster" not in spec:
        values["monster"] = ("Green_Slime", "旧刷怪方案默认使用绿史莱姆。")
    if module == "npc":
        values["home_location"] = (home_location(spec), None if "home_location" in spec else "NPC 编译器省略住所地图时使用 BusStop。")
        values["home_tile"] = ([spec["home_x"], spec["home_y"]], None)
    if module == "fish":
        for field, value in FISH_DEFAULTS.items():
            values.setdefault(field, (value, "鱼种编译器使用该字段的默认值。"))
    if module == "item":
        values.update((f, (spec[f], None)) for f in PRICE_LABELS if f in spec)
    elif module in ("fish", "shop"):
        values["price"] = (spec["price"], None)
    return values


STAT = {"health": r"生命值|血量|\bhp\b", "damage": r"伤害|\bdamage\b",
        "chance": r"概率|chance", "difficulty": r"难度|difficulty",
        "min_size": r"最小长度|minimum size", "max_size": r"最大长度|maximum size",
        "min_level": r"最低钓鱼等级|最低等级|minimum level", "stock": r"库存|限购|限量|stock"}


def direct_value(field, quote, *, goal=""):
    """只补齐单义的正向要求。模糊指代、否定句和偏好保留原文供复核。"""
    if field in ("birth_day", "birth_season"):
        date = birthday(quote)
        return {"value": date[field]} if field in date else {}
    if field == "greeting":
        lines = [line for evidence, line in introductions(goal or quote) if evidence == quote]
        return {"value": lines[0]} if len(lines) == 1 else {}
    if DENIED.search(quote) or OPTIONAL.search(quote) or re.search(r"别刷|别生成", quote):
        return {}
    aliases = {"monster": MONSTER_NAMES, "shop": SELLERS, "shop_id": SELLERS, "season": SEASONS,
               "location": PLACES, "home_location": PLACES, "weather": WEATHER, "movement": MOVEMENTS}
    if field in aliases:
        if field == "season" and not re.search(r"[春夏秋冬](季|天|日|[0-9一二三四五六七八九十])|[季节]为?[春夏秋冬]|spring|summer|fall|autumn|winter", quote, re.I):
            return {}
        if field == "weather" and not WEATHER_HINT.search(quote):
            return {}
        candidates = [key for key in aliases[field] if supports(field, key, quote, goal=goal)]
        if field == "location" and "Backwoods" in candidates and "Forest" in candidates:
            candidates.remove("Forest")
        if len(candidates) == 1:
            return {"value": candidates[0]}
    elif field == "home_tile" and home_clause(quote, goal or quote):
        tiles = TILE.findall(quote)
        if len(tiles) == 1:
            return {"value": list(map(int, tiles[0]))}
    elif field in ("start", "end"):
        clocks = sorted(clock_values(quote))
        if len(clocks) == 2 and re.search(r"至|到|[-~～]|\bto\b", quote):
            return {"value": clocks[0 if field == "start" else 1]}
    elif field in ("stock", "day") and supports(field, None, quote):
        return {"value": None}
    elif field in STAT:
        numbers = re.findall(rf"(?:{STAT[field]})\s*(?:设为|为|是|[:：=])?\s*(\d+)(?![\d.])", quote, re.I)
        if len(numbers) == 1 and len(numbers[0]) <= 9:
            return {"value": int(numbers[0])}
    return {}


def possible_fields(module, quote):
    """报告明显提到但缺少语义绑定的字段。这里只提示待确认。"""
    if module == "npc":
        for evidence, _ in introductions(quote):
            yield "greeting", evidence
        # 分句后再移除引号会把“我家在森林”等台词误读为住所要求。
        for start, end in reversed(dialogue_spans(quote)):
            quote = quote[:start] + "。" + quote[end:]
    for clause in CLAUSE.split(quote):
        if module == "npc":
            for field in birthday(clause):
                yield field, clause
        if (module in ("enemy", "dungeon", "quest") and not (module == "dungeon" and excluded_kill_reward(clause))
                and any(name.search(clause) for name in MONSTER_NAMES.values())):
            yield "monster", clause
        if module in ("enemy", "dungeon"):
            for field in ("health", "damage"):
                if re.search(STAT[field], clause, re.I):
                    yield field, clause
        if module in ("shop", "item") and TRADE.search(clause) and any(mentions(v, SELLERS, clause) for v in SELLERS):
            yield ("shop" if module == "shop" else "shop_id"), clause
        if module == "npc" and (HOME.search(clause) or home_clause(clause, quote)):
            if any(mentions(v, PLACES, clause) for v in PLACES):
                yield "home_location", clause
            if TILE.search(clause):
                yield "home_tile", clause
        if module in ("fish", "shop"):
            if any(mentions(v, SEASONS, clause) for v in SEASONS):
                yield "season", clause
            if len(clock_values(clause)) >= 2:
                yield "start", clause
                yield "end", clause
        if module == "fish":
            if WEATHER_HINT.search(clause):
                yield "weather", clause
            for field, aliases in (("location", PLACES), ("movement", MOVEMENTS)):
                if any(mentions(v, aliases, clause) for v in aliases):
                    yield field, clause
            for field, marker in (("chance", r"概率|%|chance"), ("difficulty", r"难度|difficulty"),
                                  ("min_level", r"钓鱼等级|fishing level"), ("min_size", r"最小长度|minimum size"),
                                  ("max_size", r"最大长度|maximum size")):
                if re.search(marker, clause, re.I):
                    yield field, clause
        if module == "shop":
            if re.search(r"限购|限量|库存|stock|unlimited", clause, re.I):
                yield "stock", clause
            if re.search(r"每个营业日|每季第|每天|every (?:open )?day", clause, re.I):
                yield "day", clause
