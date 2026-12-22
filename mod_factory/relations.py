"""需求中的对象关系独立于规划器选用的任务 ID。"""
import re

from .modules.recipe import OBJECTS
from .project_plan import PROJECT_EXPORTS, PROJECT_REFERENCES
from .setting_facts import direct_value


def check_relations(relations, goals, request):
    if not isinstance(relations, list):
        return ["relations 须为数组。"]
    by_id = {f"g{i}": g for i, g in enumerate(goals, 1) if g["kind"] == "implement"}
    errors = []
    for i, link in enumerate(relations):
        if (not isinstance(link, dict) or set(link) != {"consumer", "field", "producer", "quote"}
                or not all(isinstance(v, str) and v.strip() for v in link.values())):
            return [f"relations[{i}] 须含 consumer、field、producer 和 quote 四个字符串。"]
        left, right = by_id.get(link["consumer"]), by_id.get(link["producer"])
        if (not left or not right or left is right
                or right["module"] not in PROJECT_REFERENCES.get(left["module"], {}).get(link["field"], ())):
            errors.append(f"relations[{i}] 的目标和字段不匹配。请参考 reference_fields。")
        elif link["quote"] not in request or not (link["quote"] in left["quote"] or left["quote"] in link["quote"]):
            errors.append(f"relations[{i}] 须引用使用方的连续原话。")
    return errors


def cells(value, path):
    if isinstance(value, list):
        for row in value:
            yield from cells(row, path)
    elif not path:
        yield value
    elif isinstance(value, dict) and path[0] in value:
        yield from cells(value[path[0]], path[1:])


def referenced_tasks(task, field):
    return [v["from"] for v in cells(task["spec"], field.split(".")) if isinstance(v, dict) and "from" in v]


def resolved_links(tasks, nodes):
    """用生产任务身份独立算出来源 ID。对照使用方解析结果，保留可追踪的关系。"""
    indexed = {n.key: n for n in nodes}
    links = []
    for task in tasks:
        consumer = indexed[task["id"]]
        for field in PROJECT_REFERENCES.get(task["module"], ()):
            path = field.split(".")
            for raw, actual in zip(cells(task["spec"], path), cells(consumer.spec, path), strict=True):
                if not isinstance(raw, dict):
                    continue
                producer = indexed[raw["from"]]
                expected = producer.pack[PROJECT_EXPORTS[producer.module.KEY][2]]
                if field == "after_choice":
                    expected += ".choice." + raw["outcome"]
                if actual != expected or producer.key not in consumer.depends:
                    raise ValueError(f"{consumer.key}.{field} 未解析为 {producer.key} 的游戏 ID。")
                links.append({"task": consumer.key, "field": field, "source": producer.key, "id": expected})
    return links


def validate_links(links, tasks, nodes, owners):
    """把已承诺的目标关系绑定到实际任务。传入的方案已经通过引用类型检查。"""
    by_id = {t["id"]: t for t in tasks}
    errors, bindings = [], []
    for link in links:
        pair = [[node.key for node in nodes if link[role] in owners.get(node.key, ())]
                for role in ("consumer", "producer")]
        if not all(pair):
            # 未分配的目标由 uncovered 阻止发布。
            continue
        if any(len(ids) != 1 for ids in pair):
            errors.append(f"{link['quote']!r} 对应多个对象。请拆分目标或向玩家确认。")
            continue
        consumer, producer = (ids[0] for ids in pair)
        if producer not in referenced_tasks(by_id[consumer], link["field"]):
            errors.append(f"{consumer}.{link['field']} 须引用 {producer}。请核对原文 {link['quote']!r}。")
        else:
            bindings.append({**link, "task": consumer, "source": producer})
    return bindings, errors


# 可从原话直接核对的指代。保留原版商品、独立任务和未指明产物的配方。
SAME = re.compile(r"同(?:一|款|种)|(?:这|该|上述|刚才的|前面[的]?|新建的|新增的)(?:一|种|个|条|件|物品|商品|鱼)|"
                  r"卖它|出售它|上架它|制作它|\b(?:it|the same|this (?:fish|item))\b", re.I)
STOCK = re.compile(r"上架|商店|鱼店|卖|售|购买|shop|sell|stock", re.I)


def identity_issues(nodes, quotes=None):
    """检查可确定的同一对象约束。兼容没有 relations 的旧模型和手写方案。"""
    errors = []
    original = quotes or {n.key: n.goals for n in nodes}
    for consumer in nodes:
        key = consumer.module.KEY
        if key in ("enemy", "dungeon") or key == "quest" and consumer.spec.get("kind") == "slay":
            for quote in original[consumer.key]:
                species = direct_value("monster", quote).get("value")
                if species and consumer.spec.get("monster", "Green_Slime") != species:
                    errors.append(f"{consumer.key}.monster 须符合原文 {quote!r} 指定的 {species}。")
        if key not in ("shop", "recipe"):
            continue
        field = "item_id" if key == "shop" else "output_id"
        sources = [n for n in nodes if n.module.KEY in PROJECT_REFERENCES[key][field]]
        quote = "\n".join(original[consumer.key])
        if key == "shop" and not STOCK.search(quote):
            continue
        actual = consumer.spec[field]
        named = [n for n in sources if n.spec["name"] in quote and any(n.spec["name"] in q for q in original[n.key])]
        vanilla = [k for k, name in OBJECTS.items() if name in quote and not any(name in n.spec["name"] for n in named)]
        if key == "shop" and vanilla and not named and not SAME.search(quote):
            if len(vanilla) == 1 and actual != vanilla[0]:
                errors.append(f"{consumer.key}.item_id 须指向原文指定的{OBJECTS[vanilla[0]]}。")
            continue
        if not sources:
            continue
        shared = [n for n in sources if set(original[consumer.key]).intersection(original[n.key])]
        matches = named or (sources if SAME.search(quote) else shared if key == "shop" and not vanilla else [])
        if len(matches) == 1:
            source = matches[0]
            expected = source.pack.get("item_id") or source.pack["entry_id"]
            if actual != expected:
                errors.append(f'{consumer.key}.{field} 须引用同一对象 {source.key}。请填写 {{"from":"{source.key}"}}。')
        elif matches and actual in OBJECTS and not vanilla:
            errors.append(f"{consumer.key}.{field} 缺少项目对象引用。请指定来源任务或向玩家确认。")
    return errors
