from .content import valid_text
from .modules import item
from .relations import check_relations, duplicate_goals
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
    # 恢复只省略了游戏名称前缀的引句。实质性范围、数值及排除要求仍逐字检查。
    for prefix in ("给星露谷物语", "在星露谷物语中", "给星露谷", "在星露谷中"):
        if request.startswith(prefix) and not errors and not any(request.startswith(q) for q in quotes):
            starts = [g for g in goals if request.startswith(prefix + g["quote"])]
            if len(starts) == 1:
                starts[0]["quote"] = prefix + starts[0]["quote"]
                quotes.append(starts[0]["quote"])
            break
    covered = quote_positions(request, quotes)
    for index, char in enumerate(request):
        if char.isalnum() and index not in covered:
            errors.append(f"目标遗漏需求原文 {request[index:index+18]!r}。")
            break
    return errors


def amount_issues(request, scopes, receipts):
    """同一处金额可用于多个目标。每条凭据最多解释一处金额。"""
    amounts = [m for m in MONEY_AMOUNT.finditer(request)
               if any(m.start(1) in positions for positions in scopes.values())]
    choices = []
    for m in amounts:
        amount = m[1].replace(",", "").lstrip("0") or "0"
        digits = {i for i in range(*m.span(1)) if request[i].isdigit()}
        choices.append([i for i, (value, positions) in enumerate(receipts)
                        if str(value) == amount and digits <= positions])

    # 优先分配范围较窄的引句。必要时沿增广路径重新分配，避免依赖模型输出顺序。
    assigned = {}
    errors = []
    for start in sorted(range(len(amounts)), key=lambda i: len(choices[i])):
        queue, parent = [start], {start: None}
        for pos in queue:
            for receipt in choices[pos]:
                if receipt not in assigned:
                    while True:
                        assigned[receipt] = pos
                        if parent[pos] is None:
                            break
                        pos, receipt = parent[pos]
                    break
                other = assigned[receipt]
                if other not in parent:
                    parent[other] = pos, receipt
                    queue.append(other)
            else:
                continue
            break
        else:
            match = amounts[start]
            owners = [g for g, positions in scopes.items() if match.start(1) in positions]
            errors.append(f"prices 遗漏原文金额 {match[0]!r}（第 {match.start()+1} 字，目标 {', '.join(owners)}）。"
                          "请逐项指定目标、价格用途及引句。")
    return errors


def check_project_prices(prices, goals, request):
    implemented = {f"g{i}": g for i, g in enumerate(goals, 1) if g["kind"] == "implement"}
    eligible = {key: g for key, g in implemented.items() if g["module"] in PROJECT_PRICE_FIELDS}
    scopes = {key: quote_positions(request, [goal["quote"]]) for key, goal in eligible.items()}
    receipts = []
    fixed = set()
    errors = []
    for i, fact in enumerate(prices):
        label = f"prices[{i}]"
        if not isinstance(fact, dict):
            errors.append(f"{label} 须为项目价格对象。")
            continue
        field = fact.get("field")
        fields = {"entry", "field", "value", "evidence"}
        if field == "context":
            fields.add("reason")
        goal_id = fact.get("entry")
        goal = implemented.get(goal_id) if isinstance(goal_id, str) else None
        reward = field == "context" and goal and goal["module"] in ("quest", "dungeon", "festival")
        if (reward and "reason" not in fact and isinstance(fact.get("evidence"), str)
                and "奖励" in fact["evidence"]):
            fact["reason"] = "玩法奖励"
        if (set(fact) != fields or not goal or
                goal_id not in eligible and not reward):
            errors.append(f"{label} 须指定物品、鱼种或商店实现目标的编号 gN，以及 field、value、evidence。")
            continue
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
            if goal_id not in eligible:
                # 玩法奖励可作为背景记录。它不能替代任何商品的价格凭据。
                if not any(has_number(value, m[0]) for m in MONEY_AMOUNT.finditer(evidence)):
                    errors.append(f"{label}.evidence 须明确写出任务金额和货币单位。")
                continue
        elif not isinstance(field, str) or field not in PROJECT_PRICE_FIELDS[goal["module"]] or value > 1_000_000:
            errors.append(f"{label}.field 须选该模块支持的固定价格，或用 context 标明其他金额。")
        elif (goal_id, field) in fixed:
            errors.append(f"{goal_id} 的 {field} 重复。请合并相同价格，或为不同商品分开目标。")
        else:
            fixed.add((goal_id, field))
        receipts.append((value, scopes[goal_id] & quote_positions(request, [evidence])))

    # 只检查显式金额是否遗漏。买价、出货价、旧价或预算均由模型按上下文判断。
    # 同一引句可同时描述商品和商店。只要求同类商品分别提交价格凭据。
    for key, goal in eligible.items():
        if any(p[0] == key for p in fixed) or not MONEY_AMOUNT.search(goal["quote"]):
            continue
        if any(eligible[other]["module"] == goal["module"] and eligible[other]["quote"] == goal["quote"]
               for other, _ in fixed):
            errors.append(f"{key} 与其他商品共用金额引句。请分别登记价格或拆分原话。")
    return errors + amount_issues(request, scopes, receipts)


def check_intent(result, request, modules, selected=None):
    required = {"goals", "requirements", "preferences", "prices"}
    if not isinstance(result, dict) or not required <= result.keys() <= required | {"settings", "relations"}:
        return ["需求拆解须包含 goals、requirements、preferences 和 prices。用 settings 登记设定引句。"]
    errors = check_goals(result["goals"], request, modules)
    valid_goals = not errors
    if valid_goals:
        tracked = any(g["module"] in FIELDS and g["kind"] == "implement" for g in result["goals"])
        if tracked or "settings" in result:
            errors.extend(check_facts(result.get("settings"), result["goals"], len(modules) > 1))
        if len(modules) > 1:
            errors.extend(duplicate_goals(result["goals"], request))
            errors.extend(check_relations(result.get("relations", []), result["goals"], request))
    for field in ("requirements", "preferences"):
        values = result[field]
        if not isinstance(values, list) or not all(valid_text(value, 500) for value in values):
            errors.append(f"{field} 须为单行文本数组。每项限 1 至 500 字。")

    prices = result["prices"]
    if not isinstance(prices, list):
        return errors + ["prices 须为数组。"]
    if len(modules) > 1:
        if valid_goals:
            errors.extend(check_project_prices(prices, result["goals"], request))
        return errors
    if result.get("relations", []) != []:
        return errors + ["单模块入口的 relations 须为空数组。"]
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
        if not isinstance(field, str) or field not in item.PRICE_FIELDS or type(value) is not int or not 0 <= value <= 1_000_000:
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
