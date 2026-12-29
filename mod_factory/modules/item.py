import re

from ..content import check_fields, check_text_fields, frozen_fields, same_value
from ..icons import validate_icon as validate_asset
from ..provider import strict_json


KEY = "item"
PLAN_KEY = "item"
REQUIRED_FIELDS = ("name", "description", "sell_price", "edibility", "shop_id", "shop_price")
CATEGORIES = {"material": 0, "gem": -2, "fish": -4, "mineral": -12, "artisan": -26, "vegetable": -75, "fruit": -79, "flower": -80}
PLAN_FIELDS = (*REQUIRED_FIELDS, "category", "giftable", "trashable")
ICON = "assets/item.png"
PROMPTS = {"plan": "plan", "author": "author"}
CORE_SKILLS = ("stardew-objects",)
SKILL_CANDIDATES = (*CORE_SKILLS, "stardew-shops")
EXPORTS = {"objects": ("Data/Objects", "objects.json"), "shops": ("Data/Shops", "shops.json")}
MANUAL_CHECK = "purchase"
MANUAL_LABEL = "人工购买"
SHOPS = {
    "SeedShop": "皮埃尔的杂货店",
    "Saloon": "星之果实餐吧",
    "AnimalShop": "玛妮的牧场",
    "FishShop": "威利的鱼店",
}
PLAN_DEFAULT_SHOP = "SeedShop"
PLAN_CONTEXT = {"shops": SHOPS, "categories": CATEGORIES, "optional_fields": ["category", "giftable", "trashable"]}
ENTRY_KEY = r"[a-z][a-z0-9_]{0,31}"
PRICE_FIELDS = ("shop_price", "sell_price")


def identity_fields(mod_id):
    return {"item_id": f"{mod_id}_Item", "texture": f"Mods/{mod_id}/Icon"}


def valid_key(key):
    return isinstance(key, str) and bool(re.fullmatch(ENTRY_KEY, key))


def entries(plan):
    return plan.get("entries", {None: plan})


def check_object(obj, label):
    if not isinstance(obj, dict):
        return [f"{label} 须为对象。"]
    errors = []
    missing = set(REQUIRED_FIELDS) - obj.keys()
    unknown = obj.keys() - set(PLAN_FIELDS)
    if missing:
        errors.append(f"{label} 缺少必填字段 {', '.join(sorted(missing))}。")
        if missing & {"shop_id", "shop_price"}:
            errors.append("物品不直接上架时，shop_id 和 shop_price 均须为 null。")
    if unknown:
        errors.append(f"{label} 含未知字段 {', '.join(sorted(unknown))}。")
    if "category" in obj and (not isinstance(obj["category"], str) or obj["category"] not in CATEGORIES):
        errors.append(f"{label}.category 须使用 categories 中的键。")
    for flag in ("giftable", "trashable"):
        if flag in obj and type(obj[flag]) is not bool:
            errors.append(f"{label}.{flag} 须为布尔值。")
    fields = PRICE_FIELDS if obj.get("shop_id") is not None else ("sell_price",)
    for field in fields:
        if field in obj and (type(obj[field]) is not int or not 0 <= obj[field] <= 1_000_000):
            errors.append(f"{label}.{field} 须为 0 至 1000000 的整数。")
    edibility = obj.get("edibility")
    if "edibility" in obj and (type(edibility) is not int or not -300 <= edibility <= 1000):
        errors.append(f"{label}.edibility 须为 -300 至 1000 的整数。")
    shop = obj.get("shop_id")
    if "shop_id" in obj and shop is None and obj.get("shop_price") is not None:
        errors.append(f"{label} 不上架时，shop_id 和 shop_price 均须为 null。")
    elif shop is not None and (not isinstance(shop, str) or shop not in SHOPS):
        errors.append(f"{label}.shop_id 须为 null 或 {', '.join(SHOPS)} 中的一个。")
    return errors


def check_plan_fields(plan):
    if "entries" not in plan:
        return check_object(plan, "item")
    if set(plan) != {"name", "description", "entries"}:
        return ["多物品计划须包含包的 name、description 和 entries。"]
    items = plan["entries"]
    if not isinstance(items, dict) or not items:
        return ["item.entries 须为至少包含一个物品的 JSON 对象。"]
    errors = []
    for key, obj in items.items():
        if not valid_key(key):
            errors.append(f"物品键 {key!r} 须以小写英文字母开头。可使用小写字母、数字和下划线，最多 32 字符。")
            continue
        label = f"item.entries.{key}"
        errors.extend(check_object(obj, label))
        if isinstance(obj, dict):
            errors.extend(check_text_fields(obj, label))
    return errors


def check_revision(plan, previous, allowed, selected):
    defaults = dict.fromkeys(("category", "giftable", "trashable"))
    before, after = entries(previous), entries(plan)
    if before.keys() != after.keys():
        return ["修改现有物品时须保留所有物品键。"]
    if selected not in before:
        return ["请选择来源运行中的物品键。"]
    if selected is None:
        return frozen_fields({**defaults, **plan}, {**defaults, **previous}, allowed, "item")
    errors = []
    for field in ("name", "description"):
        if not same_value(plan[field], previous[field]):
            errors.append(f"item.{field} 超出修改范围。沿用旧值 {previous[field]!r}。")
    for key, obj in before.items():
        errors.extend(frozen_fields({**defaults, **after[key]}, {**defaults, **obj}, allowed if key == selected else (), f"item.entries.{key}"))
    return errors


def price_requirements(raw, selected=None):
    explicit = {}
    for assignment in raw:
        path, separator, value = assignment.partition("=")
        match = re.fullmatch(rf"(?:(?P<key>{ENTRY_KEY})\.)?(?P<field>shop_price|sell_price)", path.strip())
        value = value.strip()
        if not separator or not match or not re.fullmatch(r"[0-9]{1,7}", value) or int(value) > 1_000_000:
            raise ValueError("--require 使用字段=整数或物品键.字段=整数。字段可用 shop_price 或 sell_price。")
        key = match["key"] or selected
        requirement = (key, match["field"])
        if requirement in explicit and explicit[requirement] != int(value):
            raise ValueError(f"--require 中的 {path} 有冲突。")
        explicit[requirement] = int(value)
    return [
        {"entry": key, "field": field, "value": value, "source": "explicit"}
        for (key, field), value in explicit.items()
    ]


def check_requirements(plan, requirements):
    items = entries(plan)
    errors = []
    for fact in requirements:
        key, field, value = fact["entry"], fact["field"], fact["value"]
        if key is None and None not in items and fact["source"] == "request":
            if len(items) == 1:
                key = next(iter(items))
        label = f"item.entries.{key}.{field}" if key is not None else f"item.{field}"
        if key not in items:
            errors.append(f"{label} 无对应物品。多物品计划须使用物品键绑定价格。")
        elif not same_value(items[key][field], value):
            errors.append(f"{label} 须符合用户指定的 {value}，当前为 {items[key][field]!r}。")
    return errors


def asset_specs(plan, pack):
    specs = {}
    for key, obj in entries(plan).items():
        if key is None:
            identity = {field: pack[field] for field in ("item_id", "texture", "icon")}
        else:
            if not valid_key(key):
                raise ValueError("物品键无效。")
            mod_id = pack["mod_id"]
            identity = {"item_id": f"{mod_id}_Item_{key}", "texture": f"Mods/{mod_id}/Items/{key}", "icon": f"assets/item_{key}.png"}
        specs[key] = {**identity, "subject": obj}
    return specs


def object_values(obj, spec):
    return {
        "Name": spec["item_id"], "DisplayName": obj["name"], "Description": obj["description"],
        "Price": obj["sell_price"], "Edibility": obj["edibility"], "Texture": spec["texture"],
        "SpriteIndex": 0, "Type": "Fish" if obj.get("category") == "fish" else "Basic",
        "Category": CATEGORIES[obj.get("category", "material")],
        **({"CanBeGivenAsGift": obj["giftable"]} if "giftable" in obj else {}),
        **({"CanBeTrashed": obj["trashable"]} if "trashable" in obj else {}),
    }


def stock_values(obj, item_id):
    return {"Id": item_id, "ItemId": f"(O){item_id}", "Price": obj["shop_price"]}


def expected_patches(plan, pack):
    objects = {}
    shops = {}
    patches = {}
    for spec in asset_specs(plan, pack).values():
        obj, item_id, texture = spec["subject"], spec["item_id"], spec["texture"]
        patches[(texture, ())] = {"Action": "Load", "Target": texture, "FromFile": spec["icon"]}
        objects[item_id] = object_values(obj, spec)
        if obj["shop_id"] is not None:
            shops.setdefault(obj["shop_id"], {})[item_id] = stock_values(obj, item_id)
    patches[("Data/Objects", ())] = {"Action": "EditData", "Target": "Data/Objects", "Entries": objects}
    for shop, stock in shops.items():
        patches[("Data/Shops", (shop, "Items"))] = {
            "Action": "EditData", "Target": "Data/Shops", "TargetField": [shop, "Items"], "Entries": stock,
        }
    return patches


def check_patches(changes, plan, pack):
    expected = expected_patches(plan, pack)
    errors = []
    seen = set()
    for patch in changes:
        target, fields = patch.get("Target"), patch.get("TargetField", [])
        if not isinstance(target, str) or not isinstance(fields, list) or not all(isinstance(field, str) for field in fields):
            errors.append("补丁的 Target 或 TargetField 无效。")
            continue
        key = (target, tuple(fields))
        label = "/".join([target, *fields])
        if key not in expected or key in seen:
            errors.append(f"出现未允许或重复的补丁目标 {label}。")
            continue
        seen.add(key)
        wanted = expected[key]
        actual_entries = patch.get("Entries")
        if "Entries" in wanted and isinstance(actual_entries, dict) and actual_entries.keys() == wanted["Entries"].keys():
            for item_id, value in wanted["Entries"].items():
                errors.extend(check_fields(actual_entries[item_id], value, f"{label}.Entries.{item_id}", exact=True))
            wanted = {**wanted, "Entries": actual_entries}
        errors.extend(check_fields(patch, wanted, label, exact=True))
    errors.extend(f"缺少补丁 {'/'.join([target, *fields])}。" for target, fields in expected if (target, fields) not in seen)
    return errors


def check_exports(exports, plan, pack, assets, *, separate_listings=()):
    objects = strict_json(exports["objects"].decode("utf-8-sig"))
    shops = strict_json(exports["shops"].decode("utf-8-sig"))
    if not isinstance(objects, dict) or not isinstance(shops, dict):
        return ["Data/Objects 和 Data/Shops 的导出内容须为 JSON 对象。"]
    errors = []
    listing = {}
    for shop_id, shop in shops.items():
        stock = shop.get("Items") if isinstance(shop, dict) else None
        if isinstance(stock, list):
            for row in stock:
                if (isinstance(row, dict) and isinstance(row.get("ItemId"), str)
                        and row.get("Id") not in separate_listings):
                    listing.setdefault(row["ItemId"], []).append((shop_id, row))
    for spec in asset_specs(plan, pack).values():
        obj, item_id = spec["subject"], spec["item_id"]
        errors.extend(check_fields(objects.get(item_id), object_values(obj, spec), f"Data/Objects[{item_id}]"))
        rows = listing.get(f"(O){item_id}", [])
        shop_id = obj["shop_id"]
        if shop_id is None:
            if rows:
                errors.append(f"{item_id} 仅注册，导出数据中不应出现商店条目。")
        elif len(rows) != 1 or rows[0][0] != shop_id:
            errors.append(f"{item_id} 须恰好上架一次，目标商店为 {shop_id}。")
        else:
            errors.extend(check_fields(rows[0][1], stock_values(obj, item_id), f"Data/Shops[{shop_id}].Items[{item_id}]"))
    return errors
