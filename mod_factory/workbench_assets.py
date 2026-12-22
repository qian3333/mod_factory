"""素材校验、草稿引用与本地工作区的内容寻址素材库。"""
import base64
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import project
from .modules import MODULES, item
from .modules.defined import Asset
from .project_plan import contract
from .runner import ROOT, read_json, sha256, write_json
from .workbench_art import can_draw
from .workbench_policy import preferences


SAMPLES = ROOT / "examples" / "playtests"
EXAMPLES = {
    "fish": ("07-fish-shop", "一条四条腿的鱼", "钓鱼 · 商店", "four-legged-fish.png", {"icon": "four-legged-fish.png"}),
    "npc": ("03-npc", "遇见制图师阿澜", "村民 · 对话", "alan-portrait.png", {"sprite": "alan-walk.png", "portrait": "alan-portrait.png"}),
    "map": ("05-map", "探索潮痕石室", "地图 · 传送", "room-preview.png", {"map": "tide-room.tmx", "tiles": "tiles.png"}),
}
SAMPLE_FILES = {name for _, _, _, _, files in EXAMPLES.values() for name in files.values()}
FORMATS = {".png", ".tmx", ".ogg", ".dll"}


def asset_slots(state):
    slots = {}
    names = {t["id"]: t["spec"]["name"] for t in (state.get("plan") or {}).get("tasks", [])}
    for key, task in state["tasks"].items():
        module = task["module"]
        for slot, alias in task.get("assets", {}).items():
            spec = contract(MODULES[module])["assets"][slot]
            if alias not in slots:
                slots[alias] = {"alias": alias, "task": key, "module": module, "slot": slot, "spec": spec,
                                "can_draw": can_draw(spec), "used_by": [], "owners": []}
            slots[alias]["used_by"].append(key)
            slots[alias]["owners"].append(names.get(key, key))
            first = slots[alias]["spec"]
            if (first["width"], first["height"], Path(first["file"]).suffix) != (
                    spec["width"], spec["height"], Path(spec["file"]).suffix):
                slots[alias]["can_draw"] = False
                if not first["width"] and spec["width"]:
                    slots[alias].update(task=key, module=module, slot=slot, spec=spec)
    return slots


def blob_path(root, digest):
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("素材摘要无效。")
    return root / "assets" / digest


def missing_slots(root, state):
    slots = asset_slots(state)
    missing = [slot for alias, slot in slots.items() if alias not in state["assets"]]
    unused = state["assets"].keys() - slots.keys()
    for need in missing:
        spec = need["spec"]
        need["candidates"] = []
        for alias in sorted(unused):
            try:
                data = blob_path(root, state["assets"][alias]).read_bytes()
                Asset(spec["file"], spec["width"], spec["height"]).validate(data)
            except (OSError, ValueError):
                continue
            need["candidates"].append(alias)
    return missing


@contextmanager
def staged_files(files, root=None, state=None, *, library=None):
    if not isinstance(files, list) or len(files) > 48:
        raise ValueError("一次最多上传 48 个素材。")
    slots = asset_slots(state) if state else {}
    previous = preferences(root)["sources"] if state else {}
    with tempfile.TemporaryDirectory() as directory:
        paths, sources = [], {}
        for file in files:
            if not isinstance(file, dict) or not item.valid_key(file.get("alias")):
                raise ValueError("素材别名须以小写字母开头，只能包含小写字母、数字或下划线，最多 32 个字符。")
            alias = file["alias"]
            if alias in sources:
                raise ValueError(f"素材别名重复。请修改 {alias}。")
            spec = slots.get(alias, {}).get("spec")
            if "library" in file and library:
                if set(file) != {"alias", "library"}:
                    raise ValueError("素材库引用只能包含素材编号和别名。")
                metadata, data = library(file["library"])
                name, source = metadata["name"], "uploaded"
            elif "existing" in file and state:
                existing = file["existing"]
                if not item.valid_key(existing) or existing not in state["assets"] or not spec:
                    raise ValueError("请选择已有素材和目标素材槽。")
                data = blob_path(root, state["assets"][existing]).read_bytes()
                record = previous.get(existing, {})
                if record.get("sha256") != state["assets"][existing]:
                    record = {}
                name = record.get("name", Path(spec["file"]).name)
                source = record.get("kind", "uploaded")
            elif "sample" in file and file["sample"] in SAMPLE_FILES:
                name, source = file["sample"], "sample"
                data = (SAMPLES / "assets" / name).read_bytes()
            else:
                name, source = file.get("name"), "uploaded"
                encoded = file.get("data")
                if not isinstance(encoded, str) or len(encoded) > 32_000_000:
                    raise ValueError("单个素材最多 24 MB。")
                try:
                    data = base64.b64decode(encoded, validate=True)
                except ValueError:
                    raise ValueError("上传内容无效。请重新选择文件。") from None
            if not isinstance(name, str) or len(name) > 255 or Path(name).suffix.lower() not in FORMATS:
                raise ValueError("请选择 PNG、TMX、OGG 或 DLL 文件。")
            if spec and Path(name).suffix.lower() != Path(spec["file"]).suffix:
                raise ValueError("文件类型与当前素材要求不符。")
            source_spec = spec or {"file": "asset" + Path(name).suffix.lower(), "width": 0, "height": 0}
            Asset(source_spec["file"], source_spec["width"], source_spec["height"]).validate(data)
            path = Path(directory) / alias
            path.write_bytes(data)
            paths.append(f"{alias}={path}")
            sources[alias] = {"kind": source, "name": Path(name).name, "sha256": sha256(data)}
        yield paths, sources


def draft_files(root, previous, files, library=None):
    if not isinstance(files, list) or len(files) > 48:
        raise ValueError("一次最多上传 48 个素材。")
    saved, new, aliases = {}, [], set()
    for file in files:
        alias = file.get("alias") if isinstance(file, dict) else None
        if not item.valid_key(alias) or alias in aliases:
            raise ValueError("请为每份素材填写唯一的英文小写别名。")
        aliases.add(alias)
        if "stored" not in file:
            new.append(file)
            continue
        reference = file["stored"]
        if set(file) != {"alias", "stored"} or not item.valid_key(reference) or reference not in previous:
            raise ValueError("草稿中找不到这份素材。请重新上传。")
        saved[alias] = previous[reference]
    if new:
        with staged_files(new, library=library) as (paths, sources):
            project.import_assets(root, {"assets": {}}, paths)
            saved.update(sources)
    return saved


class AssetLibrary:
    def __init__(self, projects):
        self.projects = projects

    def directory(self):
        root = self.projects / ".library"
        if root.resolve() != root:
            raise ValueError("素材库路径无效。")
        return root

    def entries(self):
        items = []
        for path in self.directory().glob("*.json"):
            if not re.fullmatch("[0-9a-f]{64}", path.stem) or path.is_symlink():
                continue
            try:
                entry = read_json(path)
                if entry["id"] == path.stem and isinstance(entry["name"], str):
                    items.append(entry)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(items, key=lambda e: e.get("created", 0), reverse=True)

    def get(self, key):
        root = self.directory()
        path = blob_path(root, key)
        record = root / (key + ".json")
        if path.resolve() != path or record.resolve() != record:
            raise ValueError("素材路径无效。")
        entry = read_json(record)
        data = path.read_bytes()
        if entry["id"] != key or sha256(data) != key:
            raise ValueError("素材已改变。请重新上传。")
        return entry, data

    def add(self, payload):
        root = self.directory()
        root.mkdir(exist_ok=True)
        with staged_files([payload]) as (paths, sources), project.project_lock(root):
            meta = sources[payload["alias"]]
            digest = meta["sha256"]
            record = root / (digest + ".json")
            if record.exists():
                return self.get(digest)[0]
            if (root / "assets").resolve() != root / "assets":
                raise ValueError("素材目录无效。")
            project.import_assets(root, {"assets": {}}, paths)
            path = blob_path(root, digest)
            entry = {"id": digest, "name": meta["name"], "alias": payload["alias"],
                     "size": path.stat().st_size, "created": path.stat().st_mtime}
            if Path(meta["name"]).suffix.lower() == ".png":
                with path.open("rb") as stream:
                    header = stream.read(24)
                entry.update(width=int.from_bytes(header[16:20], "big"), height=int.from_bytes(header[20:24], "big"))
            write_json(record, entry)
            return entry
