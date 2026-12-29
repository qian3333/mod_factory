from .defined import Asset, DefinedModule, entry, enum, integer, load, optional
from .item import SHOPS
from .recipe import OBJECTS, UNLOCK_SKILLS
from .story import SEASONS, WIKI, time_errors


ICON = {"icon": Asset("assets/icon.png", 16, 16)}
ANIMAL_ASSETS = {"sprite": Asset("assets/animal.png", 64, 96), "shop": Asset("assets/shop.png", 32, 16)}
PET_ASSETS = {"sprite": Asset("assets/cat.png", 128, 256), **ICON}
DAYTIME = {"start": integer(600, 2600), "end": integer(600, 2600)}
PRICE = integer(0, 100000)
ITEM_ID = enum(OBJECTS)
FISH_DEFAULTS = {"movement": "mixed", "min_size": 8, "max_size": 24, "min_level": 0}


def texture(pack, name="Icon"):
    if "asset_dir" in pack:
        return f"Mods/{pack['mod_id']}/{pack['entry_id']}/{name}"
    return f"Mods/{pack['mod_id']}/{name}"


def stock(key, item_id, price, shop="SeedShop", **options):
    return entry("Data/Shops", key, {"Id": key, "ItemId": item_id, "Price": price, **options}, shop, "Items")


def timed_shop_patches(plan, pack):
    key = pack["entry_id"]
    options = {}
    if plan["stock"] is not None:
        options["AvailableStock"] = plan["stock"]
    conditions = []
    if plan.get("day") is not None:
        conditions.append(f"DAY_OF_MONTH {plan['day']}")
    if "start" in plan:
        conditions.append(f"TIME {plan['start']} {plan['end']}")
    if "season" in plan:
        conditions.append(f"SEASON {plan['season']}")
    if conditions:
        options["Condition"] = ", ".join(conditions)
    return [stock(key, f"(O){plan['item_id']}", plan["price"], plan["shop"], **options)]


def object_data(key, name, description, texture_name, price, *, kind="Basic", category=0):
    return {"Name": key, "DisplayName": name, "Description": description, "Texture": texture_name,
            "SpriteIndex": 0, "Type": kind, "Category": category, "Price": price, "Edibility": -300}


def crop_patches(plan, pack):
    key = pack["entry_id"]
    icon = texture(pack)
    seed = object_data(key, plan["name"], plan["description"], icon, plan["price"] // 2, kind="Seeds", category=-74)
    crop = {"Seasons": [plan["season"]], "DaysInPhase": [1, 1, 1, plan["days"] - 3], "RegrowDays": -1,
            "HarvestItemId": plan["output_id"], "HarvestMethod": "Grab", "HarvestMinStack": 1, "HarvestMaxStack": 1,
            "Texture": "TileSheets/crops", "SpriteIndex": 0}
    crop["RegrowDays"] = plan.get("regrow_days", -1)
    crop["HarvestMinStack"] = plan.get("min_harvest", 1)
    crop["HarvestMaxStack"] = plan.get("max_harvest", crop["HarvestMinStack"])
    return [entry("Data/Objects", key, seed), entry("Data/Crops", key, crop), stock(key, f"(O){key}", plan["price"]),
            load(icon, ICON["icon"].path(pack))]


def machine_patches(plan, pack):
    key = pack["entry_id"]
    rule = {"Id": key, "Triggers": [{"Id": key + "_input", "Trigger": "ItemPlacedInMachine",
                                    "RequiredItemId": f"(O){plan['input_id']}", "RequiredCount": plan["input_count"]}],
            "OutputItem": [{"Id": key + "_output", "ItemId": f"(O){plan['output_id']}", "MinStack": plan["count"], "MaxStack": plan["count"]}],
            "MinutesUntilReady": plan["minutes"]}
    if "output_quality" in plan:
        rule["OutputItem"][0]["Quality"] = int(plan["output_quality"])
    patch = entry("Data/Machines", key, rule, plan.get("machine_id", "(BC)12"), "OutputRules")
    if "machine_id" in plan or "output_quality" in plan or not plan["input_id"].isdecimal():
        patch["MoveEntries"] = [{"ID": key, "ToPosition": "Top"}]
    return [patch]


def animal_patches(plan, pack):
    key = pack["entry_id"]
    sprite = texture(pack, "Animal")
    preview = texture(pack, "Shop")
    animal = {"DisplayName": plan["name"], "House": "Coop", "RequiredBuilding": "Coop",
              "ShopTexture": preview, "ShopSourceRect": {"X": 0, "Y": 0, "Width": 32, "Height": 16},
              "ShopDescription": plan["description"], "PurchasePrice": plan["price"] // 2,
              "DaysToMature": plan["maturity"], "DaysToProduce": plan["interval"], "HarvestType": "DropOvernight",
              "ProduceItemIds": [{"ItemId": "176"}], "Texture": sprite, "UseDoubleUniqueAnimationFrames": True}
    animal["ProduceItemIds"][0]["ItemId"] = plan.get("produce_id", "176")
    if "deluxe_id" in plan:
        animal["DeluxeProduceItemIds"] = [{"ItemId": plan["deluxe_id"]}]
    return [entry("Data/FarmAnimals", key, animal), load(sprite, ANIMAL_ASSETS["sprite"].path(pack)),
            load(preview, ANIMAL_ASSETS["shop"].path(pack))]


def animal_errors(plan):
    return ["动物购买价须为偶数。"] if plan["price"] % 2 else []


def pet_patches(plan, pack):
    key = pack["entry_id"]
    sprite = texture(pack, "Pet")
    icon = texture(pack)
    breed = {"Id": key, "Texture": sprite, "IconTexture": icon,
             "IconSourceRect": {"X": 0, "Y": 0, "Width": 16, "Height": 16},
             "CanBeChosenAtStart": True, "CanBeAdoptedFromMarnie": True}
    if "adoption_price" in plan:
        breed["AdoptionPrice"] = plan["adoption_price"]
    if "availability" in plan:
        breed["CanBeChosenAtStart"] = plan["availability"] != "adoption"
        breed["CanBeAdoptedFromMarnie"] = plan["availability"] != "start"
    return [entry("Data/Pets", key, breed, "Cat", "Breeds"), load(sprite, PET_ASSETS["sprite"].path(pack)),
            load(icon, ICON["icon"].path(pack))]


def fish_patches(plan, pack):
    key = pack["entry_id"]
    icon = texture(pack)
    fish = object_data(key, plan["name"], plan["description"], icon, plan["price"], kind="Fish", category=-4)
    values = FISH_DEFAULTS | plan
    details = "/".join((plan["name"], str(plan["difficulty"]), values["movement"],
                        str(values["min_size"]), str(values["max_size"]), f"{plan['start']} {plan['end']}",
                        plan["season"].lower(), plan["weather"], "", "1", "0.6", "0.05", str(values["min_level"]), "false"))
    spawn = {"Id": key, "ItemId": f"(O){key}", "Season": plan["season"], "Chance": plan["chance"] / 100, "Precedence": -10}
    return [entry("Data/Objects", key, fish), entry("Data/Fish", key, details),
            entry("Data/Locations", key, spawn, plan["location"], "Fish"), load(icon, ICON["icon"].path(pack))]


def fish_errors(plan):
    sizes = FISH_DEFAULTS | plan
    if sizes["min_size"] > sizes["max_size"]:
        return ["鱼的最小长度超过最大长度。"]
    if plan["start"] == plan["end"]:
        return ["钓鱼开始时间须早于结束时间。"]
    return time_errors(plan)


def weapon_patches(plan, pack):
    key = pack["entry_id"]
    icon = texture(pack)
    weapon = {"Name": key, "DisplayName": plan["name"], "Description": plan["description"], "Type": 3,
              "Texture": icon, "SpriteIndex": 0, "MinDamage": plan["min_damage"], "MaxDamage": plan["max_damage"], "Speed": plan["speed"]}
    weapon["Type"] = {"sword": 3, "dagger": 1, "club": 2}[plan.get("weapon_type", "sword")]
    if "defense" in plan:
        weapon["Defense"] = plan["defense"]
    return [entry("Data/Weapons", key, weapon), stock(key, f"(W){key}", plan["price"], "AdventureShop"),
            load(icon, ICON["icon"].path(pack))]


def weapon_errors(plan):
    return ["武器最小伤害不得大于最大伤害。"] if plan["min_damage"] > plan["max_damage"] else []


def cooking_patches(plan, pack):
    ingredients = {plan["input_1"]: plan["count_1"], plan["input_2"]: plan["count_2"]}
    pairs = " ".join(f"{key} {ingredients[key]}" for key in sorted(ingredients, key=lambda k: (not k.isdecimal(), int(k) if k.isdecimal() else k)))
    product = plan["output_id"]
    if "servings" in plan:
        product += f" {plan['servings']}"
    unlock = f"s Farming {plan['farming_level']}" if "farming_level" in plan else "default"
    row = f"{pairs}/1 1/{product}/{unlock}/{plan['name']}"
    return [entry("Data/CookingRecipes", pack["entry_id"], row)]


SHOP_FIELDS = {"shop": enum(SHOPS), "item_id": ITEM_ID, "price": PRICE, "stock": integer(1, 999)}
SHOP_EXAMPLE = {"shop": "SeedShop", "item_id": "388", "price": 5, "stock": 10}
PRODUCE = enum({"176": "鸡蛋", "180": "棕色鸡蛋", "442": "鸭蛋", "440": "羊毛", "174": "大鸡蛋", "182": "大棕蛋", "444": "鸭毛"})


def shop_errors(plan):
    if ("start" in plan) != ("end" in plan):
        return ["营业时段须同时指定 start 和 end。"]
    return time_errors(plan) if "start" in plan else []


def crop_errors(plan):
    minimum = plan.get("min_harvest", 1)
    return ["最大收成须至少等于最小收成。"] if plan.get("max_harvest", minimum) < minimum else []


FARM_MODULES = (
    DefinedModule("time_rule", "时间规则", "按时段开放库存，可叠加季节、每季日期。", {**SHOP_FIELDS, **DAYTIME,
                  "day": optional(integer(1, 28)), "season": optional(enum(SEASONS))},
                  timed_shop_patches, {**SHOP_EXAMPLE, "start": 900, "end": 1200},
                  "皮埃尔店 9 点到 12 点以 5 金售卖木材，每天限 10 个。", WIKI + "Game_state_queries", {"shops": 0}, validate=time_errors),
    DefinedModule("shop", "条件商品", "在现有商店出售物品，可叠加季节、日期与时段。项目可引用 item 或 fish。day 为 null 时每个营业日上架，stock 为 null 时不限量。",
                  {**SHOP_FIELDS, "day": {**integer(1, 28), "nullable": True},
                   "stock": {**SHOP_FIELDS["stock"], "nullable": True}, "season": optional(enum(SEASONS)),
                   "start": optional(DAYTIME["start"]), "end": optional(DAYTIME["end"])}, timed_shop_patches, {**SHOP_EXAMPLE, "day": 5},
                  "每季第 5 天皮埃尔店以 5 金出售木材，限购 10 个。", WIKI + "Shops", {"shops": 0}, validate=shop_errors),
    DefinedModule("crop", "作物", "添加一种皮埃尔出售的种子。复用防风草贴图，可配置再生周期、收成区间和产物。",
                  {"season": enum(SEASONS), "days": integer(4, 21), "output_id": enum({"24": "防风草", "192": "土豆", "188": "青豆"}),
                   "price": PRICE, "regrow_days": optional(integer(1, 28)), "min_harvest": optional(integer(1, 99)),
                   "max_harvest": optional(integer(1, 99))}, crop_patches, {"season": "Spring", "days": 4, "output_id": "24", "price": 22},
                  "做一袋春风种子，在春季种植 4 天收获防风草。商店售价 22 金。", WIKI + "Crop_data",
                  {"objects": 0, "crops": 1, "shops": 2}, ICON, validate=crop_errors),
    DefinedModule("machine", "加工机器", "给小桶、罐头瓶或熔炉添加加工规则。指定投入数量、产量、品质和耗时。",
                  {"input_id": enum({key: OBJECTS[key] for key in ("388", "390", "709", "771")}), "input_count": integer(1, 999),
                   "output_id": ITEM_ID, "count": integer(1, 999), "minutes": integer(10, 10080),
                   "machine_id": optional(enum({"(BC)12": "小桶", "(BC)15": "罐头瓶", "(BC)13": "熔炉"})),
                   "output_quality": optional(enum(("0", "1", "2", "4")))}, machine_patches,
                  {"input_id": "388", "input_count": 3, "output_id": "382", "count": 1, "minutes": 40},
                  "给小桶加入消耗 3 个木材、40 游戏分钟后产出 1 个煤炭的规则。", WIKI + "Machines", {"machines": 0}),
    DefinedModule("animal", "畜牧", "新增玛妮出售的棚舍动物。住鸡舍，可配置普通及优质产物。",
                  {"price": integer(2, 100000), "maturity": integer(1, 28), "interval": integer(1, 14),
                   "produce_id": optional(PRODUCE), "deluxe_id": optional(PRODUCE)}, animal_patches,
                  {"price": 900, "maturity": 3, "interval": 1}, "新增一只 900 金的松林鸡，住鸡舍，3 天长大，此后每天产蛋。",
                  WIKI + "Animal_data", {"animals": 0}, ANIMAL_ASSETS, validate=animal_errors),
    DefinedModule("pet", "宠物", "为原版猫增加一个可选择或领养的外观品种。需要宠物动作图和图标。",
                  {"adoption_price": optional(PRICE), "availability": optional(enum(("start", "adoption", "both")))},
                  pet_patches, {}, "添加一个叫雨云猫的猫品种，可在新存档选择或从玛妮处领养。",
                  WIKI + "Pets", {"pets": 0}, PET_ASSETS),
    DefinedModule("fish", "钓鱼", "创建鱼类物品和图标，并设置普通鱼竿的钓获地点、季节、时段和天气。商店可直接引用这条鱼，无需另建同名物品。",
                  {"location": enum({"Beach": "海滩", "Town": "鹈鹕镇河流", "Mountain": "山区湖泊"}), "season": enum(SEASONS),
                   **DAYTIME, "weather": enum({"sunny": "晴天", "rainy": "下雨", "both": "不限天气"}),
                   "difficulty": integer(15, 100), "chance": integer(1, 100), "price": PRICE,
                   "movement": optional(enum(("mixed", "dart", "smooth", "sinker", "floater"))),
                   "min_size": optional(integer(1, 250)), "max_size": optional(integer(1, 250)),
                   "min_level": optional(integer(0, 10))}, fish_patches,
                  {"location": "Beach", "season": "Summer", "start": 900, "end": 1600, "weather": "rainy", "difficulty": 40,
                   "chance": 40, "price": 60}, "新增雨带鱼。夏季雨天上午 9 点到下午 4 点在海滩钓，难度 40，出货价 60 金。",
                  WIKI + "Fish_data", {"objects": 0, "fish-data": 1, "locations": 2}, ICON, validate=fish_errors),
    DefinedModule("weapon", "武器", "使用原版剑、匕首或锤的攻击方式，可配置伤害、速度和防御。用 PNG 指定外观，在探险家公会出售。",
                  {"min_damage": integer(1, 300), "max_damage": integer(1, 300), "speed": integer(-5, 10), "price": PRICE,
                   "weapon_type": optional(enum(("sword", "dagger", "club"))), "defense": optional(integer(0, 50))},
                  weapon_patches, {"min_damage": 8, "max_damage": 12, "speed": 0, "price": 300},
                  "新增山风剑，伤害 8 到 12，在探险家公会卖 300 金。", WIKI + "Weapons", {"weapons": 0, "shops": 1},
                  ICON, validate=weapon_errors),
    DefinedModule("cooking", "烹饪", "用两种食材做菜，可指定份数和耕种解锁等级。",
                  {"input_1": enum({"176": "鸡蛋", "246": "小麦粉", "245": "糖", "184": "牛奶"}), "count_1": integer(1, 999),
                   "input_2": enum({"176": "鸡蛋", "246": "小麦粉", "245": "糖", "184": "牛奶"}), "count_2": integer(1, 999),
                   "output_id": enum({"211": "薄煎饼", "216": "面包", "223": "饼干"}),
                   "servings": optional(integer(1, 99)), "farming_level": optional(integer(1, 10))}, cooking_patches,
                  {"input_1": "176", "count_1": 2, "input_2": "246", "count_2": 1, "output_id": "211"},
                  "新增厨房薄煎饼配方，用 2 个鸡蛋和 1 份小麦粉产出 1 份薄煎饼。", WIKI + "Recipe_data", {"cooking-data": 0},
                  validate=lambda plan: ["选择两种不同的食材。"] if plan["input_1"] == plan["input_2"] else []),
)
