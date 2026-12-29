"""把接受的方案值与同一目标的引句、模块默认规则关联起来。"""
from .content import same_value
from .intent import PROJECT_PRICE_FIELDS
from .modules.item import PLAN_DEFAULT_SHOP, SHOPS
from .modules.npc import route_key, schedule_entries
from .schedule_conditions import days, destination, selected_key, stop_matches
from .schedule_evidence import ARRIVE, DEPART
from .setting_facts import FIELDS, PRICE_LABELS, direct_value, effective_fields, has_number, possible_fields


SOURCE_LABELS = {"request": "玩家原话", "model": "模型补全", "default": "模块默认",
                 "supplied": "传入方案", "previous": "沿用前版", "command": "命令行指定", "unverified": "待确认"}


def row(label, value, source, **details):
    return {"label": label, "value": value, "source": source, "source_label": SOURCE_LABELS[source], **details}


def field_rows(target, mode):
    spec, module = target.spec, target.module
    previous = effective_fields(module, target.previous) if target.previous else {}
    labels = FIELDS[module] | PRICE_LABELS
    if module in ("shop", "fish"):
        labels["price"] = PRICE_LABELS["shop_price" if module == "shop" else "sell_price"]
    fields = {}
    for field, (value, default) in effective_fields(module, spec).items():
        source = mode
        details = {}
        if default:
            source = "default"
            details["rule"] = default
        elif field in previous and previous[field][1] is None and same_value(previous[field][0], value):
            source = "previous"
        if field in ("shop_id", "shop") and value in SHOPS:
            details["display_value"] = SHOPS[value]
        fields[field] = row(labels[field], value, source, **details)
    return fields


def add_quote(record, quote, goal=None):
    receipt = {"quote": quote}
    if goal is not None:
        receipt["goal"] = goal
    receipts = record.setdefault("evidence", [])
    if receipt not in receipts:
        receipts.append(receipt)
    if record["source"] != "command":
        record.update(source="request", source_label=SOURCE_LABELS["request"])


def price_receipt(price):
    quote, value = price["evidence"], price["value"]
    return {"quote": quote, **({"value": value} if has_number(value, quote) else {})}


def linked_stock(intent, facts, producer, quote, shop, goal):
    """显式引用和商店都匹配时，由上架任务负责。前轮提到同一商店不再另建库存。"""
    consumers = {r["consumer"] for r in intent.get("relations", ())
                 if r["producer"] == producer and r["field"] == "item_id"
                 and (quote in r["quote"] or r["quote"] in quote or r["quote"] in goal)}
    return any(f["goal"] in consumers and f["module"] == "shop" and f["field"] == "shop"
               and f.get("value") == shop and (quote in f["quote"] or f["quote"] in quote or f["quote"] in goal)
               for f in facts)


def routed_facts(intent, review, prices=None, *, enforce=False):
    """Wiki 改选模块后，只转交新模块能表达的字段。价格沿用最终复核结果。"""
    goals = {g["id"]: g for g in review["goals"] if g["kind"] == "implement"}
    facts = []
    for fact in intent.get("settings", ()):
        goal = goals.get(fact["goal"])
        if not goal:
            continue
        module, field = goal["module"], fact["field"]
        if field in ("shop", "shop_id") and module in ("shop", "item"):
            field = "shop" if module == "shop" else "shop_id"
        if field in FIELDS.get(module, {}) or field == "price" and module in ("fish", "shop"):
            facts.append({**fact, "module": module, "field": field})
    for goal_id, goal in goals.items():
        for field, quote in possible_fields(goal["module"], goal["quote"]):
            matched = [f for f in facts if f["goal"] == goal_id and f["field"] == field and
                       (f["quote"] in quote or quote in f["quote"])]
            direct = direct_value(field, quote, goal=goal["quote"]) if enforce else {}
            if not matched:
                if (field == "shop_id" and direct.get("value")
                        and linked_stock(intent, facts, goal_id, quote, direct["value"], goal["quote"])):
                    continue
                facts.append({"goal": goal_id, "module": goal["module"], "field": field, "quote": quote, **direct})
            elif direct and len(matched) == 1 and "value" not in matched[0]:
                matched[0].update(quote=quote, **direct)
    if prices is not None:
        for p in prices:
            if p["field"] == "context":
                continue
            module = goals[p["entry"]]["module"]
            facts.append({"module": module, "goal": p["entry"], "field": PROJECT_PRICE_FIELDS[module][p["field"]], **price_receipt(p)})
    return facts


def single_prices(prices, requirements, targets, selected):
    def owner(entry):
        if entry is not None:
            return entry
        return selected or (targets[0].key if len(targets) == 1 else None)

    commands = {(owner(p["entry"]), p["field"]): p for p in requirements if p["source"] == "explicit"}
    facts = []
    for p in prices:
        key = owner(p["entry"]), p["field"]
        if key not in commands or commands[key]["value"] == p["value"]:
            facts.append({"target": key[0], "field": key[1], **price_receipt(p)})
    for (target, field), p in commands.items():
        path = f"{p['entry']}.{field}" if p["entry"] is not None else field
        facts.append({"target": target, "field": field, "value": p["value"], "command": f"--require {path}={p['value']}"})
    return facts


def apply_facts(tasks, targets, facts):
    issues = []
    for fact in facts:
        if "target" in fact:
            owners = [t for t in targets if t.key == fact["target"]]
        else:
            owners = [t for t in targets if t.module == fact["module"] and fact["goal"] in t.goals]
            if fact.get("subject") not in (None, "*"):
                owners = [t for t in owners if fact["subject"] in (t.key, t.spec["name"])]
            if not owners and any(t.module == fact["module"] and fact["goal"] in t.goals for t in targets):
                issues.append(f"{fact['goal']} 的设定 {fact['field']} 缺少对应对象 {fact.get('subject')!r}。请核对分工和名称。")
        ambiguous = len(owners) > 1 and fact.get("subject") != "*"
        if ambiguous and "value" in fact and fact["field"] == "monster":
            issues.append(f"{fact['goal']} 有多个刷怪或讨伐目标。请按怪物拆分目标或注明对象。")
        for target in owners:
            field = fact["field"]
            fields = tasks[target.key]["fields"]
            if "value" not in fact or ambiguous:
                note = {k: fact[k] for k in ("field", "goal", "quote") if k in fact}
                if ambiguous:
                    note["reason"] = "同一目标含多个对象，引句没有指定这一设定属于谁。"
                tasks[target.key]["unverified"].append(note)
                if field in fields and fields[field]["source"] == "model":
                    fields[field].update(source="unverified", source_label=SOURCE_LABELS["unverified"])
            elif field not in fields or not same_value(fields[field]["value"], fact["value"]):
                actual = fields[field]["value"] if field in fields else "未设置"
                issues.append(f"{target.key}.{field} 须符合 {fact.get('quote', '--require')!r} 指定的 {fact['value']!r}。当前值为 {actual!r}。")
            elif "command" in fact:
                fields[field].update(source="command", source_label=SOURCE_LABELS["command"], command=fact["command"])
            else:
                add_quote(fields[field], fact["quote"], fact.get("goal"))
    return issues


STOP_LABELS = {"location": "地点", "tile": "格子", "time": "时刻", "timing": "时刻含义", "facing": "朝向"}


def schedule_fields(spec, entries, mode):
    fields = {}
    routes = {route_key(r): r["stops"] for r in spec.get("routes", ())}
    routes.update((k, spec[k]) for k in ("daily_route", "rain_route") if k in spec)
    scripts = {}
    for key, (origin, script) in entries.items():
        if origin != key:
            rule = f"NPC 编译器复用 {origin} 路线。" if origin else "NPC 编译器按住所地图和住所格子生成日程。"
            fields[f"schedule.{key}"] = row(f"{key} 日程", script, "default", rule=rule)
        if origin:
            scripts[origin] = script
    for origin, stops in routes.items():
        for index, (stop, step) in enumerate(zip(stops, scripts[origin].split("/"))):
            clock, place, x, y, facing = step.split()
            values = {"location": place, "tile": [int(x), int(y)], "time": int(clock.lstrip("a")),
                      "timing": "arrive" if clock.startswith("a") else "depart", "facing": int(facing)}
            for field, value in values.items():
                source = mode
                details = {}
                if field == "timing" and "timing" not in stop:
                    source = "default"
                    details["rule"] = "NPC 编译器把省略的 timing 解释为出发。"
                fields[f"schedule.{origin}.stops[{index}].{field}"] = row(
                    f"{origin} 第 {index + 1} 站{STOP_LABELS[field]}", value, source, **details)
    return fields


def schedule_report(target, task, results, locations, mode):
    spec, fields = target.spec, task["fields"]
    entries = schedule_entries(spec)
    fields.update(schedule_fields(spec, entries, mode))
    if target.previous:
        previous = schedule_fields(target.previous, schedule_entries(target.previous), "previous")
        for path, old in previous.items():
            current = fields.get(path)
            if current and old["source"] == "previous" and current["source"] == mode and same_value(old["value"], current["value"]):
                current.update(source="previous", source_label=SOURCE_LABELS["previous"])
    for check in results:
        if check["task"] != target.key or check["status"] != "passed" or check["kind"] not in ("npc_schedule", "npc_rain"):
            continue
        expected, quote = check["expected"], check["quote"]
        if check["kind"] == "npc_schedule":
            keys = [key for key in entries if key in check["actual"]["routes"]]
        else:
            keys = sorted({selected_key(entries, case) for case in days({"weather": "rain"})})
        task.setdefault("conditions", []).append({"goal": check["goal"], "quote": quote, "kind": check["kind"],
                                                 "expected": expected, "routes": list(keys), "source": "request"})
        if expected["mode"] not in ("visit", "stay"):
            continue
        place, error = destination(expected["location"], spec, locations)
        if error:
            continue
        # “在家”只约束行程。住所的具体地图、坐标需要自己的引句。
        claims = {"location"} if expected["location"] != "home" else set()
        claims.update({"tile", "facing"}.intersection(expected))
        if "arrive" in expected or "depart" in expected:
            claims.add("time")
            if ("arrive" in expected and ARRIVE.search(quote)) or ("depart" in expected and DEPART.search(quote)):
                claims.add("timing")
        for key in keys:
            origin, script = entries[key]
            if origin is None:
                continue
            matching = [i for i, step in enumerate(script.split("/")) if stop_matches(step, expected, place)]
            # visit 只要求有一站符合。重复站点的具体归属无法核对。
            ambiguous = expected["mode"] == "visit" and len(matching) > 1
            if ambiguous:
                note = {"goal": check["goal"], "quote": quote, "reason": f"{origin} 有多个站点符合原话。"}
                if note not in task["unverified"]:
                    task["unverified"].append(note)
            for index in matching:
                for field in claims:
                    record = fields[f"schedule.{origin}.stops[{index}].{field}"]
                    if not ambiguous:
                        add_quote(record, quote, check["goal"])
                    elif record["source"] == "model":
                        record.update(source="unverified", source_label=SOURCE_LABELS["unverified"])


def build_report(targets, facts=(), audit=None, mode="model", *, item_prompt=False):
    audit = audit or {}
    tasks = {}
    locations = {t.spec["name"]: t.game_id for t in targets if t.module == "map" and t.game_id}
    tracked = [t for t in targets if t.module in FIELDS]
    for target in tracked:
        task = tasks[target.key] = {"module": target.module, "name": target.spec["name"],
                                    "fields": field_rows(target, mode), "unverified": []}
        if target.module == "npc":
            schedule_report(target, task, audit.get("results", ()), locations, mode)
            task["unverified"].extend(n for n in audit.get("unverified", ()) if n["goal"] in target.goals)
    issues = apply_facts(tasks, tracked, facts)
    if item_prompt:
        for task in tasks.values():
            fields = task["fields"]
            shop = fields["shop_id"]
            if shop["source"] == "model" and shop["value"] == PLAN_DEFAULT_SHOP:
                shop["planning_rule"] = f"单模块物品提示词指定 {PLAN_DEFAULT_SHOP} 为缺省商店。"
            sell, buy = fields["sell_price"], fields["shop_price"]
            if (sell["source"] == "model" and buy["source"] in ("request", "command") and buy["value"] is not None
                    and sell["value"] == buy["value"] // 2):
                sell["planning_rule"] = "该值符合提示词中买价折半后向下取整的建议。"
    status = "ready" if tasks else "not_applicable"
    if any(t["unverified"] for t in tasks.values()):
        status = "partial"
    return {"schema": 1, "status": status, "tasks": tasks}, issues


def format_report(report):
    if not report.get("tasks"):
        return report.get("reason", "本方案没有可显示的物品、鱼种、商店或 NPC 设定。")
    lines = []
    for key, task in report["tasks"].items():
        lines.append(f"{task['name']}（{task['module']} / {key}）")
        for field, record in task["fields"].items():
            value = record["value"]
            if "display_value" in record:
                value = f"{record['display_value']}（{value}）"
            elif value is None:
                value = {"shop_id": "不上架", "shop_price": "无买价", "stock": "不限量", "day": "每个营业日"}.get(field, "无")
            elif field.endswith(".timing"):
                value = {"depart": "出发", "arrive": "到达"}[value]
            elif field.endswith(".time") or field in ("start", "end"):
                value = f"{value // 100:02d}:{value % 100:02d}"
            evidence = " ".join(f"「{e['quote']}」" for e in record.get("evidence", ()))
            detail = " ".join(s for s in (evidence, record.get("command"), record.get("rule"), record.get("planning_rule")) if s)
            lines.append(f"  {record['label']}  {value}  · {record['source_label']}  {detail}".rstrip())
        for c in task.get("conditions", ()):
            lines.append(f"  日程要求  「{c['quote']}」  · 适用路线 {', '.join(c['routes'])}")
        for note in task["unverified"]:
            field = task["fields"].get(note.get("field"), {}).get("label", note.get("field", "玩法条件"))
            lines.append(f"  待确认  {field}「{note['quote']}」 {note.get('reason', '')}".rstrip())
        lines.append("")
    return "\n".join(lines).rstrip()
