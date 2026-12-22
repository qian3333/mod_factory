"""核对模型在规划前从玩家原话摘录的设定。"""
import re

from .content import same_value, valid_text
from .modules.farm import FISH_DEFAULTS
from .modules.monsters import MONSTERS
from .modules.npc import home_location
from .modules.scenes import SCENE_LOCATIONS
from .schedule_evidence import TILE, clock_values, number


FIELDS = {
    "item": {"shop_id": "上架商店"},
    "shop": {"shop": "上架商店", "stock": "库存", "day": "每季上架日期", "season": "上架季节",
             "start": "开始营业时刻", "end": "结束营业时刻"},
    "fish": {"location": "钓获地点", "season": "钓获季节", "start": "开始钓获时刻", "end": "结束钓获时刻",
             "weather": "钓获天气", "chance": "地点出现概率（%）", "difficulty": "钓鱼难度",
             "movement": "游动方式", "min_size": "最小长度", "max_size": "最大长度", "min_level": "最低钓鱼等级"},
    "npc": {"home_location": "住所地图", "home_tile": "住所格子"},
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
TRADE = re.compile(r"上架|商店|鱼店|杂货店|酒吧|餐吧|牧场|卖|售|买|出售|购买|店里|shop|store|sell|sold|buy|stock", re.I)
CLAUSE = re.compile(r"[，,](?!\s*\d)|[。；;！？!?\n]")
DENIED = re.compile(r"不(?:要|许|能|住在|在)|别在|禁止|从不|\b(?:not|never|avoid)\b", re.I)
SELL_PRICE = re.compile(r"出货|卖出价|(?:卖给|出售给)(?:商店|店主)|玩家(?:获得|收到)|sell(?:ing)? price|ships? for|shipping", re.I)
BUY_PRICE = re.compile(r"买入|买价|购买|买一|花费|购入|(?:卖给|出售给)玩家|buy(?:ing)? price|purchas|costs?", re.I)
MONEY_AMOUNT = re.compile(r"(?<![0-9.,])([0-9]+(?:,[0-9]{3})*)\s*(?:金币|金|g(?:old)?(?![a-z]))", re.I)
COLLECTIVE = re.compile(r"都|均|共同|两人|两位|每人|全体|\b(?:both|all|each)\b", re.I)
SEASONS = {"Spring": ("春",), "Summer": ("夏",), "Fall": ("秋", "autumn"), "Winter": ("冬",)}
WEATHER = {"sunny": ("晴", "无雨", "不下雨"), "rainy": ("雨", "rain"), "both": ("不限", "任何天气", "全天气", "any weather")}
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


def supports(field, value, quote):
    if field == "monster":
        return isinstance(value, str) and value in MONSTER_NAMES and MONSTER_NAMES[value].search(quote)
    if field == "home_tile":
        return (isinstance(value, list) and len(value) == 2 and all(type(v) is int for v in value)
                and any(HOME.search(c) and not DENIED.search(c) and
                        any(list(map(int, m.groups())) == value for m in TILE.finditer(c)) for c in CLAUSE.split(quote)))
    if field == "home_location":
        return any(HOME.search(c) and not DENIED.search(c) and mentions(value, PLACES, c) for c in CLAUSE.split(quote))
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
        if field == "weather" and value == "rainy" and re.search(r"无雨|不下雨|非雨天|no rain", quote, re.I):
            return False
        return mentions(value, aliases, quote)
    if type(value) is not int or value < 0:
        return False
    if field in ("start", "end"):
        return value in clock_values(quote) or has_number(value, quote)
    return has_number(value, quote)


def fields_for(module, project):
    fields = FIELDS.get(module, {})
    if not project and module in ("fish", "shop"):
        return {**fields, "price": PRICE_LABELS["sell_price" if module == "fish" else "shop_price"]}
    return fields


def check_facts(facts, goals, project):
    if not isinstance(facts, list):
        return ["settings 须为数组。"]
    by_id = {f"g{i}": g for i, g in enumerate(goals, 1) if g["kind"] == "implement"}
    seen = {}
    for fact in facts:
        if not isinstance(fact, dict) or not {"goal", "field", "quote"} <= fact.keys() <= {"goal", "field", "quote", "subject", "value"}:
            return ["每条设定须含 goal、field 和 quote。可附 subject 和 value。"]
        goal_id, field, quote, subject = (fact.get(k) for k in ("goal", "field", "quote", "subject"))
        goal = by_id.get(goal_id) if isinstance(goal_id, str) else None
        if not goal or not isinstance(field, str) or field not in fields_for(goal["module"], project):
            return ["settings 的目标编号和字段须对应同一个实现目标。"]
        if not isinstance(quote, str) or not quote.strip() or quote not in goal["quote"]:
            return [f"{goal_id}.{field} 的 quote 须逐字摘录该目标的原文。"]
        if subject == "*" and not COLLECTIVE.search(quote):
            return [f"{goal_id}.{field} 的共同设定须引用适用于所有对象的原话。"]
        if subject not in (None, "*") and (not valid_text(subject, 100) or subject not in goal["quote"]):
            return [f"{goal_id}.{field} 的 subject 须使用该目标中的名称。"]
        if "value" not in fact:
            continue
        role = "sell_price" if goal["module"] == "fish" else "shop_price"
        if not supports(field, fact["value"], quote) or field == "price" and price_conflict(role, fact["value"], quote):
            return [f"{goal_id}.{field} 的引句无法核对值 {fact['value']!r}。请修正引句或省略 value 并保留待确认的原话。"]
        key = (goal_id, subject, field)
        if key in seen and not same_value(seen[key], fact["value"]):
            return [f"{goal_id}.{field} 的同一对象有两个值。请按对象拆分或澄清需求。"]
        seen[key] = fact["value"]
    return []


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
OPTIONAL = re.compile(r"最好|尽量|例如|比如|可选|或者|随便|优先|偏好|大约|左右|prefer|optional|for example", re.I)


def direct_value(field, quote):
    """只补齐单义的正向要求。模糊指代、否定句和偏好保留原文供复核。"""
    if DENIED.search(quote) or OPTIONAL.search(quote) or re.search(r"别刷|别生成", quote):
        return {}
    aliases = {"monster": MONSTER_NAMES, "shop": SELLERS, "shop_id": SELLERS, "season": SEASONS,
               "location": PLACES, "home_location": PLACES, "weather": WEATHER, "movement": MOVEMENTS}
    if field in aliases:
        if field == "season" and not re.search(r"[春夏秋冬](季|天|日|[0-9一二三四五六七八九十])|[季节]为?[春夏秋冬]|spring|summer|fall|autumn|winter", quote, re.I):
            return {}
        if field == "weather" and not re.search(r"天气|雨天|晴天|下雨|无雨|晴朗|晴时|雨时|weather|sunny|rain", quote, re.I):
            return {}
        candidates = [key for key in aliases[field] if supports(field, key, quote)]
        if field == "weather" and "both" in candidates and not re.search(r"天气|weather", quote, re.I):
            candidates.remove("both")
        if field == "location" and "Backwoods" in candidates and "Forest" in candidates:
            candidates.remove("Forest")
        if len(candidates) == 1:
            return {"value": candidates[0]}
    elif field == "home_tile" and HOME.search(quote):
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
    for clause in CLAUSE.split(quote):
        if module in ("enemy", "dungeon", "quest") and any(name.search(clause) for name in MONSTER_NAMES.values()):
            yield "monster", clause
        if module in ("enemy", "dungeon"):
            for field in ("health", "damage"):
                if re.search(STAT[field], clause, re.I):
                    yield field, clause
        if module in ("shop", "item") and TRADE.search(clause) and any(mentions(v, SELLERS, clause) for v in SELLERS):
            yield ("shop" if module == "shop" else "shop_id"), clause
        if module == "npc" and HOME.search(clause):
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
            for field, aliases in (("location", PLACES), ("weather", WEATHER), ("movement", MOVEMENTS)):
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
