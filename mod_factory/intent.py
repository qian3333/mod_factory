from .content import valid_text
from .modules import item
from .skill_catalog import check_skill_matches
from .setting_facts import FIELDS, MONEY_AMOUNT, check_facts, has_number, price_conflict


# 项目需求按买价、出货价提取，三个模块用各自的字段编译。
PROJECT_PRICE_FIELDS = {
    "item": {"shop_price": "shop_price", "sell_price": "sell_price"},
    "fish": {"sell_price": "price"},
    "shop": {"shop_price": "price"},
}


def quote_positions(request, quotes):
    positions = set()
    for quote in dict.fromkeys(quotes):
        start = request.find(quote)
        previous_end = 0
        while start >= 0:
            end = start + len(quote)
            positions.update(i for i in range(max(previous_end, start), end) if request[i].isalnum())
            previous_end = end
            start = request.find(quote, start + 1)
    return positions


def check_goals(goals, request, modules):
    if not isinstance(goals, list) or not goals:
        return ["goals 须列出玩法目标、排除项或需要澄清的问题。"]
    errors = []
    quotes = []
    for i, goal in enumerate(goals, 1):
        label = f"goals[{i - 1}]"
        if not isinstance(goal, dict) or set(goal) != {"quote", "meaning", "kind", "module", "skills", "query"}:
            errors.append(f"{label} 须含 quote、meaning、kind、module、skills 和 query。")
            continue
        quote = goal["quote"]
        if not isinstance(quote, str) or not quote.strip() or quote not in request:
            errors.append(f"{label}.quote 须逐字引用连续的需求原文。")
        else:
            quotes.append(quote)
        if not valid_text(goal["meaning"], 500):
            errors.append(f"{label}.meaning 须解释玩家目标、范围限制、问题或能力缺口。")
        key, kind = goal["module"], goal["kind"]
        if key is not None and (not isinstance(key, str) or key not in modules):
            errors.append(f"{label}.module 须选自给定模块目录。")
            continue
        if kind == "implement":
            if key is None or not goal["skills"]:
                errors.append(f"{label} 须指定实现模块及其至少一个 Skill。")
            registered = modules[key].SKILL_CANDIDATES if key else ()
            errors.extend(check_skill_matches(goal["skills"], registered, f"{label}.skills"))
            if goal["query"] != "" and not valid_text(goal["query"], 240):
                errors.append(f"{label}.query 须为空串或不超过 240 字的资料查询。")
        elif kind not in ("exclude", "clarify", "unsupported") or goal["skills"] != [] or goal["query"] != "":
            errors.append(f"{label} 的非实现目标须使用 exclude、clarify 或 unsupported，skills 为 []，query 为空串。")
    covered = quote_positions(request, quotes)
    for index, char in enumerate(request):
        if char.isalnum() and index not in covered:
            errors.append(f"目标遗漏需求原文 {request[index:index+18]!r}。")
            break
    return errors


def check_project_prices(prices, goals, request):
    eligible = {f"g{i}": g for i, g in enumerate(goals, 1)
                if g["kind"] == "implement" and g["module"] in PROJECT_PRICE_FIELDS}
    covered = {}
    fixed = set()
    errors = []
    for i, fact in enumerate(prices):
        label = f"prices[{i}]"
        if not isinstance(fact, dict):
            return [f"{label} 须为项目价格对象。"]
        field = fact.get("field")
        fields = {"entry", "field", "value", "evidence"}
        if field == "context":
            fields.add("reason")
        goal_id = fact.get("entry")
        if set(fact) != fields or not isinstance(goal_id, str) or goal_id not in eligible:
            errors.append(f"{label} 须指定物品、鱼种或商店实现目标的编号 gN，以及 field、value、evidence。")
            continue
        goal = eligible[goal_id]
        value, evidence = fact["value"], fact["evidence"]
        if (type(value) is not int or value < 0 or not isinstance(evidence, str)
                or not evidence.strip() or evidence not in goal["quote"]):
            errors.append(f"{label} 须写出非负整数及所属目标的连续原文。")
            continue
        if (MONEY_AMOUNT.search(evidence) and not has_number(value, evidence)
                or field in ("shop_price", "sell_price") and price_conflict(field, value, evidence)):
            errors.append(f"{label} 的金额或买卖方向与引句不符。请核对 {value} 的用途。")
            continue
        if field == "context":
            if not valid_text(fact["reason"], 500):
                errors.append(f"{label}.reason 须说明该金额的用途。")
        elif not isinstance(field, str) or field not in PROJECT_PRICE_FIELDS[goal["module"]] or value > 1_000_000:
            errors.append(f"{label}.field 须选该模块支持的固定价格，或用 context 标明其他金额。")
        elif (goal_id, field) in fixed:
            errors.append(f"{goal_id} 的 {field} 重复。请合并相同价格，或为不同商品分开目标。")
        else:
            fixed.add((goal_id, field))
        covered.setdefault(str(value), set()).update(quote_positions(request, [evidence]))

    # 只检查显式金额是否遗漏。买价、出货价、旧价或预算均由模型按上下文判断。
    scope = quote_positions(request, [g["quote"] for g in eligible.values()])
    for match in MONEY_AMOUNT.finditer(request):
        amount = match[1].replace(",", "").lstrip("0") or "0"
        digits = {i for i in range(*match.span(1)) if request[i].isdigit()}
        if not digits.isdisjoint(scope) and not digits.issubset(covered.get(amount, ())):
            errors.append(f"prices 遗漏原文金额 {match[0]!r}。请指定目标、价格用途及引句。")
    return errors


def check_intent(result, request, modules, selected=None):
    required = {"goals", "requirements", "preferences", "prices"}
    if not isinstance(result, dict) or not required <= result.keys() <= required | {"settings"}:
        return ["需求拆解须包含 goals、requirements、preferences 和 prices。用 settings 登记设定引句。"]
    errors = check_goals(result["goals"], request, modules)
    if not errors:
        tracked = any(g["module"] in FIELDS and g["kind"] == "implement" for g in result["goals"])
        if tracked or "settings" in result:
            errors.extend(check_facts(result.get("settings"), result["goals"], len(modules) > 1))
    for field in ("requirements", "preferences"):
        values = result[field]
        if not isinstance(values, list) or not all(valid_text(value, 500) for value in values):
            errors.append(f"{field} 须为单行文本数组。每项限 1 至 500 字。")

    prices = result["prices"]
    if not isinstance(prices, list):
        return errors + ["prices 须为数组。"]
    if len(modules) > 1:
        return errors or check_project_prices(prices, result["goals"], request)
    if set(modules) != {"item"} and prices:
        return errors + ["该单模块入口的 prices 须为空数组。"]
    seen = set()
    for index, price in enumerate(prices):
        label = f"prices[{index}]"
        if not isinstance(price, dict) or set(price) != {"entry", "field", "value", "evidence"}:
            errors.append(f"{label} 须包含 entry、field、value 和 evidence。")
            continue
        entry, field, value, evidence = (price[key] for key in ("entry", "field", "value", "evidence"))
        if entry is not None and (not item.valid_key(entry) or selected is not None and entry != selected):
            errors.append(f"{label}.entry 须为 null 或有效的目标物品键。")
            continue
        if field not in item.PRICE_FIELDS or type(value) is not int or not 0 <= value <= 1_000_000:
            errors.append(f"{label} 须使用 shop_price 或 sell_price。价格须为 0 至 1000000 的整数。")
            continue
        if (not isinstance(evidence, str) or not evidence.strip() or evidence not in request
                or MONEY_AMOUNT.search(evidence) and not has_number(value, evidence) or price_conflict(field, value, evidence)):
            errors.append(f"{label}.evidence 须引用需求中的连续原文。")
        key = (entry if entry is not None else selected, field)
        if key in seen:
            errors.append(f"{label} 重复约束了同一物品的同一价格。")
        seen.add(key)
    return errors


def merge_price_requirements(explicit, prices, selected):
    by_field = {(price["entry"], price["field"]): price for price in explicit}
    for price in prices:
        entry = price["entry"] if price["entry"] is not None else selected
        field = price["field"]
        by_field.setdefault((entry, field), {
            "entry": entry, "field": field, "value": price["value"], "source": "request",
        })
    return list(by_field.values())
