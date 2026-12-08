"""按项目的素材槽生成缺少的定尺寸 PNG。"""
import re
import struct
import zlib

from .icons import SIGNATURE, chunk, render_icon
from .modules import MODULES
from .modules.defined import Asset
from .runner import Run, check_icon_spec


def can_draw(spec):
    return spec["file"].endswith(".png") and bool(spec["width"] and spec["height"])


def sheet_layout(module, slot, size):
    if slot == "sprite":
        return {"npc": (16, 32), "animal": (16, 16), "pet": (32, 32)}.get(module, size)
    if module == "portrait" and slot == "portrait":
        return (64, 64)
    return size


def render_sheet(recipe, size, cell):
    if not isinstance(recipe, dict):
        raise ValueError("请返回含 palette、frames 和 layout 的对象。")
    palette, frames, layout = (recipe.get(k) for k in ("palette", "frames", "layout"))
    if not isinstance(palette, dict) or not 1 <= len(palette) <= 24:
        raise ValueError("palette 须包含 1 至 24 种颜色。")
    colors = {}
    for key, value in palette.items():
        if not re.fullmatch(r"[A-Za-z0-9]", key) or not isinstance(value, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
            raise ValueError("调色板使用单个字母或数字作键，颜色使用 #RRGGBB。")
        colors[key] = bytes.fromhex(value[1:]) + b"\xff"
    width, height = size
    cw, ch = cell
    cols, rows = width // cw, height // ch
    if not isinstance(frames, dict) or not 1 <= len(frames) <= cols * rows:
        raise ValueError("frames 须包含布局使用的帧。")
    library = {}
    for name, rectangles in frames.items():
        if not isinstance(rectangles, list) or not 1 <= len(rectangles) <= 512:
            raise ValueError("每帧须包含 1 至 512 个矩形。")
        pixels = [bytearray(cw * 4) for _ in range(ch)]
        for rect in rectangles:
            if not isinstance(rect, list) or len(rect) != 5:
                raise ValueError("矩形须为 [颜色, x, y, 宽, 高]。")
            color, x, y, w, h = rect
            if (not isinstance(color, str) or color not in colors or
                    any(type(v) is not int for v in (x, y, w, h)) or
                    min(x, y) < 0 or min(w, h) < 1 or x + w > cw or y + h > ch):
                raise ValueError(f"矩形颜色无效或超出 {cw}×{ch} 帧边界。")
            for line in pixels[y:y + h]:
                line[4*x:4*(x+w)] = colors[color] * w
        library[name] = pixels
    if not isinstance(layout, list) or len(layout) != rows or any(
        not isinstance(row, list) or len(row) != cols or any(
            not isinstance(name, str) or name not in library for name in row) for row in layout
    ):
        raise ValueError(f"layout 须为 {rows} 行 {cols} 列，每格填写已有的帧名。")
    data = b"".join(b"\0" + b"".join(library[name][y] for name in row) for row in layout for y in range(ch))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(data)) + chunk(b"IEND", b"")


def draw_asset(root, state, need, provider):
    module = MODULES[need["module"]]
    task = next(t for t in state["plan"]["tasks"] if t["id"] == need["task"])
    spec = need["spec"]
    size = (spec["width"], spec["height"])
    run = Run(root / "generated-art", provider, state["retries"], module)
    context = {"request": state["request"], "subject": task["spec"], "asset": need["alias"], "slot": need["slot"]}
    if size == (16, 16):
        data = render_icon(run.ask("icon", context, check_icon_spec, ("pixel-icon",)))
    else:
        cell = sheet_layout(module.KEY, need["slot"], size)
        context.update(width=size[0], height=size[1], frame_width=cell[0], frame_height=cell[1],
                       columns=size[0] // cell[0], rows=size[1] // cell[1], module=module.KEY)

        def check(recipe):
            render_sheet(recipe, size, cell)
            return []

        data = render_sheet(run.ask("project-art", context, check), size, cell)
    Asset(spec["file"], *size).validate(data)
    return data
