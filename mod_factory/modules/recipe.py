from ..content import check_fields, frozen_fields
from ..provider import strict_json


KEY = "recipe"
PLAN_KEY = "recipe"
PLAN_FIELDS = ("name", "description", "ingredients", "output_id", "output_count", "unlock")
ICON = None
TARGET = "Data/CraftingRecipes"
PROMPTS = {"plan": "recipe-plan", "author": "recipe-author"}
CORE_SKILLS = ("stardew-crafting-recipes",)
SKILL_CANDIDATES = CORE_SKILLS
EXPORTS = {"recipes": (TARGET, "crafting-recipes.json")}
MANUAL_CHECK = "craft"
MANUAL_LABEL = "人工制作检查"

OBJECTS = {
    "92": "树液", "93": "火把", "322": "木围栏", "323": "石围栏", "325": "大门",
    "330": "黏土", "334": "铜锭", "335": "铁锭", "336": "金锭", "338": "精炼石英",
    "382": "煤炭", "388": "木材", "390": "石头", "709": "硬木", "771": "纤维",
}
UNLOCK_SKILLS = {"Farming": "耕种", "Mining": "采矿", "Fishing": "钓鱼", "Foraging": "采集", "Combat": "战斗"}
INGREDIENT_CATEGORIES = {"-4": "任意鱼", "-5": "任意蛋", "-6": "任意奶", "-75": "任意蔬菜", "-79": "任意水果"}
PLAN_CONTEXT = {"objects": OBJECTS, "ingredient_categories": INGREDIENT_CATEGORIES, "unlock_skills": UNLOCK_SKILLS}


def identity_fields(mod_id):
    return {"recipe_id": f"{mod_id}.CraftingRecipe"}


def check_plan_fields(plan, *, project_outputs=()):
    if plan.keys() != set(PLAN_FIELDS):
        return [f"recipe 须包含这些字段 {', '.join(PLAN_FIELDS)}。"]
    errors = []
    if isinstance(plan["name"], str) and "/" in plan["name"]:
        errors.append("配方名称不得包含斜杠 /。")
    ingredients = plan["ingredients"]
    if not isinstance(ingredients, dict) or not ingredients:
        errors.append("ingredients 须为非空 JSON 对象。键使用原版物品 ID。")
    else:
        for object_id, count in ingredients.items():
            if object_id not in OBJECTS and object_id not in INGREDIENT_CATEGORIES:
                errors.append(f"材料 {object_id!r} 不在支持列表中。")
            if type(count) is not int or not 1 <= count <= 999:
                errors.append(f"材料 {object_id!r} 的数量须为 1 至 999 的整数。")
    output_id, output_count = plan["output_id"], plan["output_count"]
    if not isinstance(output_id, str) or output_id not in OBJECTS and output_id not in project_outputs:
        errors.append("output_id 须为支持列表中的原版物品 ID。")
    if type(output_count) is not int or not 1 <= output_count <= 999:
        errors.append("output_count 须为 1 至 999 的整数。")
    unlock = plan["unlock"]
    if unlock == {"type": "default"}:
        return errors
    if isinstance(unlock, dict) and unlock.keys() == {"type", "skill", "level"} and unlock["type"] == "skill":
        skill, level = unlock["skill"], unlock["level"]
        if not isinstance(skill, str) or skill not in UNLOCK_SKILLS:
            errors.append("unlock.skill 须使用支持列表中的技能 ID。")
        if type(level) is not int or not 1 <= level <= 10:
            errors.append("unlock.level 须为 1 至 10 的整数。")
    else:
        errors.append("unlock 须指定默认解锁或技能等级解锁。")
    return errors


def check_revision(plan, previous, allowed, entry):
    return frozen_fields(plan, previous, allowed, PLAN_KEY)


def asset_specs(plan, pack):
    return {}


def recipe_value(plan):
    ingredients = " ".join(f"{key} {plan['ingredients'][key]}" for key in sorted(plan["ingredients"], key=int))
    output = f"{plan['output_id']} {plan['output_count']}"
    unlock = plan["unlock"]
    rule = "default" if unlock["type"] == "default" else f"s {unlock['skill']} {unlock['level']}"
    return "/".join((ingredients, "Home", output, "false", rule, plan["name"]))


def expected_patch(plan, pack):
    return {"Action": "EditData", "Target": TARGET, "Entries": {pack["recipe_id"]: recipe_value(plan)}}


def check_patches(changes, plan, pack):
    if len(changes) != 1:
        return ["配方模块须生成一个 EditData 补丁。"]
    return check_fields(changes[0], expected_patch(plan, pack), "Changes[0]", exact=True)


def check_exports(exports, plan, pack, assets):
    recipes = strict_json(exports["recipes"].decode("utf-8-sig"))
    return check_fields(recipes, {pack["recipe_id"]: recipe_value(plan)}, TARGET)
