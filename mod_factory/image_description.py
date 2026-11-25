import re

from .content import valid_text


TEXT_FIELDS = ("subject", "silhouette", "viewpoint", "style")


def check_description(value):
    fields = {*TEXT_FIELDS, "palette", "width", "height", "transparent"}
    if not isinstance(value, dict) or value.keys() != fields:
        return ["图片描述须包含 subject、silhouette、viewpoint、style、palette、width、height 和 transparent。"]
    errors = [f"{field} 须为 1 至 200 字的单行文本。" for field in TEXT_FIELDS if not valid_text(value[field], 200)]
    colors = value["palette"]
    if not isinstance(colors, list) or not 1 <= len(colors) <= 12 or any(
        not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color) for color in colors
    ):
        errors.append("palette 须包含 1 至 12 个 #RRGGBB 颜色。")
    for field in ("width", "height"):
        if type(value[field]) is not int or not 1 <= value[field] <= 2048:
            errors.append(f"{field} 须为 1 至 2048 的整数。")
    if type(value["transparent"]) is not bool:
        errors.append("transparent 须为布尔值。")
    return errors
