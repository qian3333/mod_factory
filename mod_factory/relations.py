"""需求中的对象关系独立于规划器选用的任务 ID。"""
import re

from .modules.recipe import OBJECTS
from .project_plan import PROJECT_EXPORTS, PROJECT_REFERENCES
from .setting_facts import CLAUSE, MONSTER_NAMES, direct_value, excluded_kill_reward


def primary_spawn(text, quote, species):
    """只拦截地牢和敌人重复认领的同一个刷怪点。多个同种刷怪点交给坐标检查。"""
    if text.count(quote) != 1 or re.search(r"另一|额外|第二|再生成|另加|各(?:生成|刷|放置)|(?:[2-9]\d*|1\d+|[两二三四五六七八九十])\s*只", quote):
        return False
    matches = MONSTER_NAMES[species]
    parts = re.split(r"[。；;！？!?\n]", text)
    spawns = [p for p in parts if matches.search(p) and re.search(r"生成|刷出|刷新|刷怪|放置", p)]
    return (len(spawns) == 1 and spawns[0] in quote
            and any(matches.search(p) and "击败" in p and "奖励" in p and not re.search(r"不|未|无|禁止|别", p)
                    for p in parts))


def duplicate_goals(goals, request):
    """只拦截有明确同一对象证据的跨模块重复目标，交给模型重新拆解。"""
    def names(goal):
        return set(re.findall(r"「[^「」\n]+」|“[^“”\n]+”", goal["meaning"]))

    active = [g for g in goals if g["kind"] == "implement"]
    errors = []
    for goal in active:
        if goal["module"] == "item":
            labels = names(goal)
            if len(labels) != 1:
                continue
            name = next(iter(labels))
            if name in request and any(g["module"] == "fish" and names(g) == labels for g in active):
                errors.append(f"{name} 同时分给了 item 和 fish。钓鱼模块已登记物品、图标和出货价。"
                              "请把同一条可钓鱼的要求归到一个 fish 目标，并重核价格、设定和引用编号。")
        elif goal["module"] == "enemy":
            quote = goal["quote"]
            species = direct_value("monster", quote).get("value")
            if species and any(g["module"] == "dungeon" and primary_spawn(g["quote"], quote, species)
                               for g in active):
                errors.append(f"dungeon 已包含 {species} 的刷怪点。请将这个刷怪点和属性保留在 dungeon 中。"
                              "只为额外的刷怪点分配 enemy，再按新目标编号核对引用和设定。")
        elif goal["module"] == "mail":
            quote = goal["quote"]
            if any(word in quote for word in ("另寄", "另发", "另一封", "独立", "额外", "另外", "再寄", "再发")):
                continue
            if (("任务信" in quote or "读信接任务" in quote)
                    and any(g["module"] == "quest" and quote in g["quote"] for g in active)):
                errors.append("quest 已包含发放任务的信件。请把发信时间和任务条件归到同一个 quest 目标。"
                              "如需另一封独立信件，请为 mail 单独引用对应原话。")
    return errors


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
            if left and right and left["module"] == "dungeon" and right["module"] == "map" and link["field"] == "location":
                errors.append(f"relations[{i}] 的目标和字段不匹配。dungeon 自带地图。请将同一地牢的地图、出入口、"
                              "首个刷怪点和击败奖励合并为一个 dungeon 目标。仅为额外的刷怪点创建 enemy 目标。")
            else:
                errors.append(f"relations[{i}] 的目标和字段不匹配。请参考 reference_fields。")
        elif (left["module"] == "enemy" and right["module"] == "dungeon"
              and (species := direct_value("monster", left["quote"]).get("value"))
              and primary_spawn(request, left["quote"], species)):
            errors.append(f"relations[{i}] 中带击败奖励的 {species} 由地牢自身生成。请把该刷怪点和奖励归入 "
                          f"{link['producer']} 的 dungeon 目标，删除重复的 enemy，再按新目标编号核对设定和引用。")
        elif link["quote"] not in request or not (link["quote"] in left["quote"] or left["quote"] in link["quote"]):
            # 后续任务的条件可以写在紧接前一任务的下一句中。
            successor = (link["field"] in ("next_quest", "next_quests.quest")
                         and left["quote"] + right["quote"] in request
                         and right["quote"].startswith(link["quote"])
                         and re.match(r"完成(?:该任务|此任务|任务)?后", link["quote"]))
            # 选项写在上一句时，任务原文仍须紧跟该选项。不能借用其他分支的引句。
            label = re.match(r"选(?:择)?[「“\"『][^」”\"』]+[」”\"』]", link["quote"])
            choice = (link["field"] == "after_choice" and label and label[0] in right["quote"]
                      and right["quote"] + left["quote"] in request
                      and link["quote"] in right["quote"] + left["quote"]
                      and len(re.findall(r"选(?:择)?[「“\"『]", right["quote"])) == 1)
            if not (successor or choice):
                hint = ("后续任务只通过上一任务的 next_quest 接取。请删除后续任务上重复的 after_choice，"
                        "把选项条件保留在首个委托。" if link["field"] == "after_choice" and
                        left["module"] == "quest" and re.match("完成", left["quote"]) else "")
                errors.append(f"relations[{i}] 须引用使用方的连续原话。{hint}")
        elif (link["field"] in ("next_quest", "next_quests.quest")
              and re.match(r"完成(?:该任务|此任务|任务)?后", left["quote"])
              and right["quote"] + left["quote"] in request and right["quote"] not in left["quote"]):
            if left["quote"].startswith(link["quote"]) and re.match(r"完成(?:该任务|此任务|任务)?后(?:立即)?接", link["quote"]):
                # 玩家按接取顺序描述了相邻的两项委托，数据引用则由前一项指向后续项。
                link["consumer"], link["producer"] = link["producer"], link["consumer"]
            else:
                errors.append(f"relations[{i}] 的任务链方向相反。请将前一任务填入 consumer，将完成后接到的任务填入 producer。")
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
    from .delivery_day import delivery_day_issues

    errors = []
    original = quotes or {n.key: n.goals for n in nodes}
    fish_names = {n.spec["name"] for n in nodes if n.module.KEY == "fish"}
    for consumer in nodes:
        key = consumer.module.KEY
        if key == "quest" and quotes:
            errors.extend(delivery_day_issues(consumer.key, consumer.spec, quotes.get(consumer.key, ())))
        if key == "item" and consumer.spec.get("category") == "fish" and consumer.spec["name"] in fish_names:
            errors.append(f'{consumer.key} 重复登记了鱼种「{consumer.spec["name"]}」。'
                          "fish 已创建鱼类物品和图标。请让商店直接引用 fish。若是两种鱼，请区分名称。")
        if key in ("enemy", "dungeon") or key == "quest" and consumer.spec.get("kind") == "slay":
            for quote in original[consumer.key]:
                if key == "dungeon" and excluded_kill_reward(quote):
                    for part in CLAUSE.split(quote):
                        if not excluded_kill_reward(part):
                            continue
                        excluded = direct_value("monster", part).get("value")
                        if excluded and consumer.spec.get("monster", "Green_Slime") == excluded:
                            errors.append(f"{consumer.key}.monster 原文 {part!r} 排除了 {excluded} 的击败奖励。")
                    quote = "。".join(part for part in CLAUSE.split(quote) if not excluded_kill_reward(part))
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
