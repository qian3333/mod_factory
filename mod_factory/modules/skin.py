from ..content import check_fields, frozen_fields
from ..icons import rgba_pixels


KEY = "skin"
PLAN_KEY = "skin"
PLAN_FIELDS = ("name", "description", "target_id")
ICON = "assets/skin.png"
TARGET = "Maps/springobjects"
SPRITES = {"tuna": ("金枪鱼", 130), "pufferfish": ("河豚", 128), "anchovy": ("鳀鱼", 129),
           "sardine": ("沙丁鱼", 131), "wood": ("木材", 388), "stone": ("石头", 390), "amethyst": ("紫水晶", 66)}
TARGETS = {key: {"name": name, "target": TARGET, "area": {"X": index % 24 * 16, "Y": index // 24 * 16,
           "Width": 16, "Height": 16}} for key, (name, index) in SPRITES.items()}
PLAN_CONTEXT = {"targets": TARGETS}
PROMPTS = {"plan": "skin-plan", "author": "skin-author"}
CORE_SKILLS = ("stardew-skins",)
SKILL_CANDIDATES = CORE_SKILLS
EXPORTS = {"texture": (TARGET, "springobjects.png")}
MANUAL_CHECK = "appearance"
MANUAL_LABEL = "人工外观检查"


def identity_fields(mod_id):
    return {}


def check_plan_fields(skin):
    if skin.keys() != set(PLAN_FIELDS):
        return [f"skin 须包含这些字段 {', '.join(PLAN_FIELDS)}。"]
    target = skin.get("target_id")
    if not isinstance(target, str) or target not in TARGETS:
        return ["skin.target_id 须为 targets 清单中的贴图键。"]
    return []


def check_revision(plan, previous, allowed, entry):
    return frozen_fields(plan, previous, allowed, PLAN_KEY)


def asset_specs(skin, pack):
    return {None: {"icon": pack["icon"], "subject": skin}}


def validate_asset(asset):
    if not any(rgba_pixels(asset)[3::4]):
        raise ValueError("皮肤图标至少需要一个可见像素。")


def expected_patch(skin, pack):
    target = TARGETS[skin["target_id"]]
    return {
        "Action": "EditImage", "Target": target["target"], "FromFile": pack["icon"],
        "ToArea": target["area"], "PatchMode": "Replace",
    }


def check_patches(changes, skin, pack):
    if len(changes) != 1:
        return ["皮肤模块须生成一个 EditImage 补丁。"]
    return check_fields(changes[0], expected_patch(skin, pack), "Changes[0]", exact=True)


def check_exports(exports, skin, pack, assets):
    rectangle = TARGETS[skin["target_id"]]["area"]
    area = tuple(rectangle[key] for key in ("X", "Y", "Width", "Height"))
    if rgba_pixels(exports["texture"], area) != rgba_pixels(assets[pack["icon"]]):
        return [f"{TARGET} 的目标区域像素与包内 {pack['icon']} 不一致。"]
    return []
