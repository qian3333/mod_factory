"""从实际 ZIP 读取游戏字段。这里不调用编译器或补丁生成函数。"""
import json
import re
from collections import defaultdict
from hashlib import sha256
from zipfile import BadZipFile, ZipFile

from .content import FORMAT, same_value
from .modules.skin import TARGETS as SKINS
from .provider import strict_json


class Archive:
    def __init__(self, archive, mod_id):
        self.zip = archive
        self.mod_id = mod_id
        self.main = f"[CP] {mod_id}/"
        self.count = 0
        names = archive.namelist()
        self.expect("ZIP 文件名唯一", len(set(names)), len(names))
        self.expect("模组 ID", self.read("manifest.json")["UniqueID"], mod_id)
        cp = self.read("content.json")
        self.expect("内容格式", cp["Format"], FORMAT)
        self.changes = cp["Changes"]
        self.rows = defaultdict(list)
        for patch in self.changes:
            if "FromFile" in patch:
                self.expect("素材 " + patch["FromFile"], self.main + patch["FromFile"] in archive.NameToInfo, True)
            if patch["Action"] == "EditData":
                path = tuple(patch.get("TargetField", ()))
                for key, row in patch.get("Entries", {}).items():
                    self.rows[patch["Target"], path, key].append(row)

    def read(self, name, prefix=None):
        base = self.main if prefix is None else f"[{prefix}] {self.mod_id}/"
        return strict_json(self.zip.read(base + name).decode("utf-8-sig"))

    def expect(self, label, actual, expected):
        self.count += 1
        if not same_value(actual, expected):
            raise ValueError(f"{label} 应为 {expected!r}，包中为 {actual!r}。")

    def one(self, label, values):
        rows = list(values)
        self.expect(label + " 条数", len(rows), 1)
        return rows[0]

    def entry(self, table, key, *path):
        return self.one(f"{table}/{key}", self.rows.get(("Data/" + table, path, key), ()))

    def load(self, target):
        return self.one(target, (p["FromFile"] for p in self.changes
                                 if p["Target"] == target and p["Action"] == "Load"))

    def links(self, references, region, module, pack):
        if not references:
            return
        start, end, documents = region
        parts = [self.changes[start:end], *(self.read(p) for p in documents)]
        if module in ("enemy", "dungeon"):
            areas = self.read("content.json", "FTM")["Monster_Spawn_Settings"]["Areas"]
            parts.extend(a for a in areas if a["UniqueAreaID"] == pack["entry_id"])
        encoded = json.dumps(parts, ensure_ascii=False)
        for link in references:
            pattern = r"(?<![A-Za-z0-9_])" + re.escape(link["id"]) + r"(?![A-Za-z0-9_])"
            self.expect(f"{link['field']} 引用 {link['source']}", bool(re.search(pattern, encoded)), True)

    def stock(self, key, shop, item_id, price):
        row = self.entry("Shops", key, shop, "Items")
        self.expect("商品 ID", row["ItemId"], "(O)" + item_id)
        self.expect("买价", row["Price"], price)
        return row

    def goods(self, key, spec, icon, fish=False):
        obj = self.entry("Objects", key)
        self.expect("显示名称", obj["DisplayName"], spec["name"])
        self.expect("出货价", obj["Price"], spec["price" if fish else "sell_price"])
        self.expect("贴图路径", self.load(obj["Texture"]), icon)
        if fish:
            self.expect("鱼种分类", obj["Category"], -4)
            fields = self.entry("Fish", key).split("/")
            self.expect("钓鱼难度", int(fields[1]), spec["difficulty"])
            self.expect("钓获时段", fields[5], f"{spec['start']} {spec['end']}")
            self.expect("季节", fields[6], spec["season"].lower())
            self.expect("天气", fields[7], spec["weather"])
            for index, field, default in ((2, "movement", "mixed"), (3, "min_size", 8),
                                          (4, "max_size", 24), (12, "min_level", 0)):
                self.expect(field, fields[index], str(spec.get(field, default)))
            self.spawn(key, spec, "Fish", key)
        elif spec["shop_id"] is not None:
            self.stock(key, spec["shop_id"], key, spec["shop_price"])
        else:
            self.expect("未上架物品", any(table == "Data/Shops" and row_key == key
                                         for table, _, row_key in self.rows), False)

    def spawn(self, key, spec, field, item_id):
        row = self.entry("Locations", key, spec["location"], field)
        self.expect("地点条目 ID", row["ItemId"], "(O)" + item_id)
        self.expect("出现季节", row["Season"], spec["season"])
        self.expect("出现概率", row["Chance"], spec["chance"] / 100)

    def encounter(self, key, spec):
        ftm = self.read("content.json", "FTM")
        self.expect("启用刷怪", ftm["MonsterSpawnEnabled"], True)
        areas = ftm["Monster_Spawn_Settings"]["Areas"]
        area = self.one("刷怪区域", (a for a in areas if a["UniqueAreaID"] == key))
        self.expect("刷怪地图", area["MapName"], spec.get("location", key))
        tile = f"{spec['spawn_x']},{spec['spawn_y']}"
        self.expect("刷怪点", area["IncludeCoordinates"], [tile + "/" + tile])
        monster = self.one("怪物", area["MonsterTypes"])
        species = spec.get("monster", "Green_Slime").replace("_", " ")
        rush = spec.get("behavior") == "rush"
        self.expect("怪物种类", monster["MonsterName"], "ModFactoryEncounters.RushSlime" if rush else species.lower())
        for stat, field in (("HP", "health"), ("CurrentHP", "health"), ("Damage", "damage"), ("EXP", "experience")):
            self.expect(stat, monster["Settings"][stat], spec[field])
        if "reward" in spec:
            reward = self.entry("TriggerActions", key + "_clear")
            self.expect("击败目标", reward["Condition"], f'LOCATION_NAME Target {key}, ITEM_ID Target "{species}"')
            self.expect("击败奖励", reward["Actions"], [f"AddMoney {spec['reward']}"])

    def scene(self, key, spec):
        target = "Data/Events/" + spec.get("location", "BusStop")
        event, script = self.one(key, ((name, value) for (table, _, name), rows in self.rows.items()
                                      if table == target and name.split("/")[0] == key for value in rows))
        if "question" in spec:
            self.expect("小游戏问题", spec["question"] in script, True)
            return
        self.expect("开场台词", f'message "{spec["line"]}"' in script.split("/"), True)
        cast = script.split("/")[2].split()[::4]
        expected = ["farmer"] + ([spec["guest"]] if "guest" in spec else []) + [r["npc"] for r in spec.get("cast", ())]
        self.expect("出场人物", cast, expected)
        conditions = event.split("/")
        if "friend" in spec:
            query = f"GameStateQuery PLAYER_FRIENDSHIP_POINTS Current {spec['friend']} {250 * spec['hearts']}"
            self.expect("好感条件", query in conditions, True)
        if "season" in spec:
            self.expect("事件日期", f"GameStateQuery SEASON_DAY {spec['season']} {spec['day']}" in conditions, True)
        if "start" in spec:
            self.expect("事件时段", f"Time {spec['start']} {spec['end']}" in conditions, True)

    def quest(self, key, spec):
        fields = self.entry("Quests", key).split("/")
        self.expect("任务奖励", fields[6], str(spec["reward"]))
        kind = spec.get("kind", "delivery")
        target = fields[4].split()
        if kind == "slay":
            self.expect("讨伐目标", target[:2], [spec["monster"], str(spec["count"])])
        elif kind == "visit":
            self.expect("访问地点", fields[4], spec["destination"])
        else:
            self.expect("交付对象", target[:2], [spec["npc"], "(O)" + spec["item_id"]])
        if "reward_item" in spec:
            self.mail_item(key + "_reward", spec["reward_item"], spec.get("reward_count", 1))
        if "next_quest" in spec:
            self.expect("后续任务", spec["next_quest"] in fields[5].split(), True)

    def mail_item(self, key, item_id, count):
        self.expect("附件", f"%item id (O){item_id} {count} %%" in self.entry("mail", key), True)

    def npc(self, key, spec):
        actor = self.entry("Characters", key)
        self.expect("角色名称", actor["DisplayName"], spec["name"])
        home = actor["Home"][0]
        self.expect("住所地图", home["Location"], spec.get("home_location", "BusStop"))
        self.expect("住所坐标", home["Tile"], {"X": spec["home_x"], "Y": spec["home_y"]})
        dialogue = self.read(self.load("Characters/Dialogue/" + key))
        self.expect("见面台词", dialogue["Introduction"], spec["greeting"])
        for gift in spec.get("gifts", ()):
            self.expect("收礼回应", dialogue["AcceptGift_(O)" + gift["item_id"]], gift["response"])
        routes = self.read(self.load("Characters/schedules/" + key))
        self.expect("日程", bool(routes), True)
        for route in spec.get("routes", ()):
            wanted = [[str(stop["time"]), stop["location"], str(stop["x"]), str(stop["y"]), str(stop["facing"])]
                      for stop in route["stops"]]
            for stop, command in zip(route["stops"], wanted):
                if stop.get("timing") == "arrive":
                    command[0] = "a" + command[0]
            name = route["key"]
            if "day" in route:
                name = (name + "_" if name != "default" else "") + str(route["day"])
            if "min_hearts" in route:
                name += "_" + str(route["min_hearts"])
            self.expect("日程站点 " + name, [step.split() for step in routes[name].split("/")], wanted)

    def task(self, module, spec, pack, assets):
        key = pack.get("entry_id")
        if module == "item":
            if "entries" in spec:
                for name, obj in spec["entries"].items():
                    self.goods(f"{self.mod_id}_Item_{name}", obj, f"assets/item_{name}.png")
            else:
                self.goods(pack["item_id"], spec, pack["icon"])
        elif module == "fish":
            self.goods(key, spec, assets["icon"], fish=True)
        elif module in ("shop", "time_rule"):
            row = self.stock(key, spec["shop"], spec["item_id"], spec["price"])
            self.expect("库存", row.get("AvailableStock"), spec["stock"])
            conditions = set(row["Condition"].split(", ")) if row.get("Condition") else set()
            wanted = set()
            if spec.get("day") is not None:
                wanted.add(f"DAY_OF_MONTH {spec['day']}")
            if "season" in spec:
                wanted.add(f"SEASON {spec['season']}")
            if "start" in spec:
                wanted.add(f"TIME {spec['start']} {spec['end']}")
            self.expect("上架条件", sorted(conditions), sorted(wanted))
        elif module in ("recipe", "cooking"):
            if module == "recipe":
                parts = self.entry("CraftingRecipes", pack["recipe_id"]).split("/")
                self.expect("配方产量", int(parts[2].split()[1]), spec["output_count"])
            else:
                parts = self.entry("CookingRecipes", key).split("/")
                self.expect("食材", sorted(parts[0].split()[::2]), sorted((spec["input_1"], spec["input_2"])))
            self.expect("产物 ID", parts[2].split()[0], spec["output_id"])
        elif module in ("machine", "automation"):
            rule = self.entry("Machines", key, spec.get("machine_id", "(BC)12"), "OutputRules")
            self.expect("加工原料", rule["Triggers"][0]["RequiredItemId"], "(O)" + spec["input_id"])
            self.expect("加工产物", rule["OutputItem"][0]["ItemId"], "(O)" + spec["output_id"])
        elif module in ("map", "dungeon", "enemy"):
            if module != "enemy":
                row = self.entry("Locations", key)
                self.expect("到达点", row["DefaultArrivalTile"], {"X": spec["arrive_x"], "Y": spec["arrive_y"]})
                self.expect("地图文件", self.load("Maps/" + key), assets["map"])
            if module != "map":
                self.encounter(key, spec)
        elif module == "quest":
            self.quest(key, spec)
        elif module == "mail":
            self.mail_item(key, spec["item_id"], spec["count"])
        elif module == "npc":
            self.npc(key, spec)
        elif module in ("event", "festival", "minigame"):
            self.scene(key, spec)
        elif module == "dialogue":
            target = "Characters/Dialogue/" + spec["npc"]
            lines = []
            for p in self.changes:
                if p["Target"] == target:
                    lines.extend(p.get("Entries", {}).values())
                    lines.extend(op["Value"] for op in p.get("TextOperations", ()))
            self.expect("对话对象和台词", any(spec["line"] in line for line in lines), True)
        elif module == "interaction":
            actions = [tile["SetProperties"]["Action"] for p in self.changes if p["Target"] == "Maps/" + spec["location"]
                       for tile in p.get("MapTiles", ()) if tile["Position"] == {"X": spec["x"], "Y": spec["y"]}]
            action = self.one("调查点", actions)
            self.expect("调查动作", ("OpenShop " + spec["shop"] + " " if "shop" in spec else key) in action, True)
        elif module == "forage":
            self.spawn(key, spec, "Forage", spec["item_id"])
        elif module == "crop":
            self.expect("收获物", self.entry("Crops", key)["HarvestItemId"], spec["output_id"])
        elif module == "collection":
            order = self.entry("SpecialOrders", key)
            self.expect("收集数量", int(order["Objectives"][0]["RequiredCount"]), spec["count"])
            self.expect("收集奖励", int(order["Rewards"][0]["Data"]["Amount"]), spec["reward"])
        elif module == "animal":
            self.expect("成熟天数", self.entry("FarmAnimals", key)["DaysToMature"], spec["maturity"])
        elif module == "pet":
            breed = self.entry("Pets", key, "Cat", "Breeds")
            self.expect("领养价格", breed.get("AdoptionPrice"), spec.get("adoption_price"))
        elif module == "weapon":
            weapon = self.entry("Weapons", key)
            self.expect("伤害范围", [weapon["MinDamage"], weapon["MaxDamage"]], [spec["min_damage"], spec["max_damage"]])
        elif module == "furniture":
            self.expect("家具价格", int(self.entry("Furniture", key).split("/")[5]), spec["price"])
        elif module == "building":
            self.expect("建造费用", self.entry("Buildings", key)["BuildCost"], spec["price"])
        elif module == "weather":
            self.expect("天气", self.entry("LocationContexts", key, "Default", "WeatherConditions")["Weather"], spec["weather"])
        elif module == "portrait":
            self.expect("头像文件", self.load("Portraits/" + spec["npc"]), assets["portrait"])
        elif module == "skin":
            target = SKINS[spec["target_id"]]
            edit = self.one("替换贴图", (p for p in self.changes if p["Target"] == target["target"]
                                      and p.get("ToArea") == target["area"]))
            self.expect("贴图文件", edit["FromFile"], pack["icon"])
        elif module == "music":
            self.entry("AudioChanges", key)
            self.expect("音乐地点", any(p.get("Fields", {}).get(spec["location"], {}).get("MusicDefault") == key
                                      for p in self.changes if p["Target"] == "Data/Locations"), True)
        elif module == "skill":
            reward = self.entry("TriggerActions", key + "_reward")
            self.expect("技能奖励", reward["Actions"], [f"AddMoney {spec['reward']}"])
        elif module in ("interface", "balance"):
            config = self.read("config.json", "SMAPI")
            if module == "interface":
                self.expect("面板内容", config["PanelText"], spec["panel_text"])
            else:
                self.expect("时钟比例", config["ClockPercent"], spec["percent"])
        else:
            raise ValueError(f"模块 {module} 缺少发布检查。")


def verify_archive(path, mod_id, tasks, files, *, links=(), regions=None):
    """tasks 只传入已接受的方案、身份和素材路径。检查通过后才可替换正式 ZIP。"""
    owner = "公共文件"
    counts = {}
    try:
        with ZipFile(path) as archive:
            view = Archive(archive, mod_id)
            for name, digest in files.items():
                view.expect(name, sha256(archive.read(name)).hexdigest(), digest)
            for owner, module, spec, pack, assets in tasks:
                before = view.count
                view.task(module, spec, pack, assets)
                if regions is not None:
                    view.links([link for link in links if link["task"] == owner], regions[owner], module, pack)
                counts[owner] = view.count - before
            return {"version": 1, "status": "passed", "checks": view.count, "tasks": counts}
    except (BadZipFile, IndexError, KeyError, TypeError, ValueError, AttributeError) as error:
        raise ValueError(f"ZIP 玩法检查失败（{owner}）。{error}") from error
