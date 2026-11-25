import re
import struct
import zlib


SIGNATURE = b"\x89PNG\r\n\x1a\n"


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def validate_icon(data):
    header, palette_size, _, pixels = read_png(data, 512_000, icon=True)
    scanlines(header, palette_size, pixels)


def read_png(data, max_bytes, icon=False):
    if not data.startswith(SIGNATURE) or len(data) > max_bytes:
        raise ValueError(f"文件须为 PNG，且大小不超过 {max_bytes:,} 字节。")
    offset = len(SIGNATURE)
    header = None
    palette_size = 0
    transparency = None
    pixels = bytearray()
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 12 + size
        payload = data[offset + 8 : end - 4]
        if end > len(data) or chunk(kind, payload) != data[offset:end]:
            break
        if header is None:
            if kind != b"IHDR" or size != 13:
                break
            header = struct.unpack(">IIBBBBB", payload)
            width, height = header[:2]
            if icon and (width, height) != (16, 16):
                raise ValueError("物品图标须为 16×16 PNG。")
            if not width or not height or width * height > 4_000_000:
                raise ValueError("PNG 的尺寸无效或超过 400 万像素。")
        elif kind == b"PLTE":
            palette_size = size
        elif kind == b"tRNS":
            transparency = payload
        elif kind == b"IDAT":
            pixels.extend(payload)
        elif kind == b"IEND" and size == 0 and end == len(data):
            if pixels:
                return header, palette_size, transparency, pixels
            break
        offset = end
    raise ValueError("PNG 文件损坏或不完整。")


def scanlines(header, palette_size, pixels):
    width, height, depth, color, compression, filter_method, interlace = header
    formats = {0: (1, {1, 2, 4, 8, 16}), 2: (3, {8, 16}), 3: (1, {1, 2, 4, 8}), 4: (2, {8, 16}), 6: (4, {8, 16})}
    channels, depths = formats.get(color, (0, set()))
    if depth not in depths or compression or filter_method or interlace:
        raise ValueError("请使用标准非交错 PNG。")
    if color == 3 and (palette_size % 3 or not 0 < palette_size <= 3 * (2**depth)):
        raise ValueError("索引色 PNG 的调色板无效。")
    stride = 1 + (width * channels * depth + 7) // 8
    try:
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(pixels, height * stride + 1)
    except zlib.error as error:
        raise ValueError("PNG 的像素数据损坏。") from error
    if not decoder.eof or decoder.unused_data or len(decoded) != height * stride or any(v > 4 for v in decoded[::stride]):
        raise ValueError("PNG 的像素数据不完整或使用了无效的滤波器。")
    return decoded, stride


def paeth(left, above, diagonal):
    estimate = left + above - diagonal
    distance_left = abs(estimate - left)
    distance_above = abs(estimate - above)
    distance_diagonal = abs(estimate - diagonal)
    if distance_left <= distance_above and distance_left <= distance_diagonal:
        return left
    return above if distance_above <= distance_diagonal else diagonal


def rgba_pixels(data, area=None):
    icon = area is None
    header, palette_size, transparency, pixels = read_png(data, 512_000 if icon else 16_000_000, icon)
    width, height, depth, color, _, _, _ = header
    if depth != 8 or color not in (2, 6):
        raise ValueError("皮肤校验需要 8 位 RGB 或 RGBA PNG。")
    x, y, crop_width, crop_height = area or (0, 0, width, height)
    if x + crop_width > width or y + crop_height > height:
        raise ValueError("游戏导出的贴图不包含目标区域。")
    channels = 4 if color == 6 else 3
    transparent_rgb = None
    if transparency is not None:
        if color != 2 or len(transparency) != 6 or any(transparency[index] for index in (0, 2, 4)):
            raise ValueError("PNG 的透明色定义无效。")
        transparent_rgb = transparency[1::2]
    decoded, stride = scanlines(header, palette_size, pixels)
    previous = bytes(stride - 1)
    rgba = bytearray()
    for row_index in range(y + crop_height):
        offset = row_index * stride
        mode = decoded[offset]
        row = bytearray(decoded[offset + 1 : offset + stride])
        if mode:
            for index, value in enumerate(row):
                left = row[index - channels] if index >= channels else 0
                above = previous[index]
                diagonal = previous[index - channels] if index >= channels else 0
                prediction = (left, above, (left + above) // 2, paeth(left, above, diagonal))[mode - 1]
                row[index] = (value + prediction) & 255
        previous = row
        if row_index < y:
            continue
        for index in range(x * channels, (x + crop_width) * channels, channels):
            rgb = row[index : index + 3]
            alpha = row[index + 3] if channels == 4 else 0 if rgb == transparent_rgb else 255
            rgba.extend(rgb if alpha else b"\0\0\0")
            rgba.append(alpha)
    return bytes(rgba)


def render_icon(spec):
    palette = spec.get("palette") if isinstance(spec, dict) else None
    rows = spec.get("rows") if isinstance(spec, dict) else None
    if not isinstance(palette, dict) or not 1 <= len(palette) <= 12:
        raise ValueError("palette 须包含 1 至 12 种颜色。")
    colors = {".": bytes(4)}
    for symbol, color in palette.items():
        if not re.fullmatch(r"[0-9A-Za-z]", symbol) or not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError("颜色键须为单个英文字母或数字。颜色须为 #RRGGBB。")
        colors[symbol] = bytes.fromhex(color[1:]) + b"\xff"
    if not isinstance(rows, list) or len(rows) != 16 or any(
        not isinstance(row, str) or len(row) != 16 or not set(row) <= colors.keys() for row in rows
    ):
        raise ValueError("rows 须包含 16 行。每行须包含 16 个有效符号。")
    if all(set(row) == {"."} for row in rows):
        raise ValueError("图标至少需要一个可见像素。")
    data = b"".join(b"\x00" + b"".join(colors[symbol] for symbol in row) for row in rows)
    header = struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0)
    return SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(data)) + chunk(b"IEND", b"")


def placeholder():
    rows = []
    for y in range(16):
        row = ""
        for x in range(16):
            distance = abs(2 * x - 15) + abs(2 * y - 15)
            row += "." if distance > 12 else "A" if distance > 8 else "B" if y < 7 else "C"
        rows.append(row)
    return render_icon({"palette": {"A": "#334A62", "B": "#BBE9DF", "C": "#64A3A9"}, "rows": rows})
