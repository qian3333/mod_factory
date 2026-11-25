from .content import valid_text
from .modules import item
from .skill_catalog import check_skill_matches


INTENT_LISTS = ("goals", "requirements", "preferences", "ambiguities")


def check_intent(result, request, module, selected, catalog):
    if not isinstance(result, dict) or set(result) != {*INTENT_LISTS, "prices", "skill_matches"}:
        return ["需求拆解须包含 goals、requirements、preferences、ambiguities、prices 和 skill_matches。"]
    errors = check_skill_matches(result["skill_matches"], catalog)
    for field in INTENT_LISTS:
        values = result[field]
        if not isinstance(values, list) or not all(valid_text(value, 500) for value in values):
            errors.append(f"{field} 须为单行文本数组。每项限 1 至 500 字。")
    if not result["goals"] and not result["ambiguities"]:
        errors.append("请提供模组目标，或说明需要澄清的问题。")

    prices = result["prices"]
    if not isinstance(prices, list) or (module is not item and prices):
        return errors + ["prices 须为数组。只有物品模块可提取价格。"]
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
        if not isinstance(evidence, str) or not evidence.strip() or evidence not in request:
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
