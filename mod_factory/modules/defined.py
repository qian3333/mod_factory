from dataclasses import dataclass, field
import re
from pathlib import PurePosixPath
from struct import unpack_from
from xml.etree import ElementTree

from ..content import FORMAT, expected_manifest, frozen_fields, same_value, valid_text
from ..icons import read_png, scanlines
from ..provider import strict_json


@dataclass(frozen=True)
class Asset:
    filename: str
    width: int = 0
    height: int = 0

    def path(self, pack):
        return self.filename.replace("assets/", pack.get("asset_dir", "assets") + "/", 1)

    def validate(self, data):
        suffix = PurePosixPath(self.filename).suffix
        if suffix == ".png":
            header, palette_size, _, pixels = read_png(data, 8_000_000)
            if (self.width and header[0] != self.width) or (self.height and header[1] != self.height):
                raise ValueError(f"{self.filename} 须为 {self.width}×{self.height} PNG。")
            scanlines(header, palette_size, pixels)
        elif suffix == ".tmx":
            if len(data) > 2_000_000 or b"<!" in data:
                raise ValueError("TMX 须小于 2 MB。请使用独立地图文件。")
            try:
                root = ElementTree.fromstring(data)
            except ElementTree.ParseError as error:
                raise ValueError("地图须为有效 TMX XML。") from error
            if (root.tag != "map" or root.get("orientation") != "orthogonal" or root.get("infinite") == "1"
                    or any(layer.get("source") for layer in root.findall("tileset"))
                    or root.find("layer[@name='Back']") is None):
                raise ValueError("TMX 须为有限正交地图，须包含 Back 层和内联图块集。")
        elif suffix == ".ogg":
            if not data.startswith(b"OggS") or b"\x01vorbis" not in data[:512] or len(data) > 24_000_000:
                raise ValueError("音频须为不超过 24 MB 的 Ogg Vorbis 文件。")
        elif suffix == ".dll":
            if not is_managed_dll(data):
                raise ValueError("请提供已编译的 ModFactoryRuntime.dll。")
        else:
            raise ValueError(f"未知素材格式 {suffix}。")


@dataclass(frozen=True)
class DefinedModule:
    KEY: str
    title: str
    scope: str
    fields: dict
    patches: object
    example: dict
    request: str
    source: str
    exports: dict = field(default_factory=dict)
    ASSETS: dict = field(default_factory=dict)
    validate: object = lambda plan: []
    generated: object = lambda plan, pack: {}
    validate_assets: object = lambda plan, assets: []
    dependencies: dict = field(default_factory=dict)
    sibling: object = lambda plan, pack: {}
    guide_skill: str = ""
    conditional_dependencies: tuple = ()

    ICON = None
    PROMPTS = {"plan": "defined-plan"}
    MANUAL_CHECK = "play"

    @property
    def PLAN_KEY(self):
        return self.KEY

    @property
    def PLAN_FIELDS(self):
        return ("name", "description", *self.fields.keys())

    @property
    def CORE_SKILLS(self):
        return ("stardew-data-modules",)

    @property
    def SKILL_CANDIDATES(self):
        return (*self.CORE_SKILLS, self.guide_skill) if self.guide_skill else self.CORE_SKILLS

    @property
    def PLAN_CONTEXT(self):
        return {"profile": {
            "key": self.KEY, "title": self.title, "scope": self.scope, "fields": self.fields,
            "required_assets": {key: spec.filename for key, spec in self.ASSETS.items()},
            "conditional_dependencies": self.conditional_dependencies,
            "example": self.example,
        }}

    @property
    def EXPORTS(self):
        return {name: (None, name + ".json") for name in self.exports}

    @property
    def MANUAL_LABEL(self):
        return f"人工{self.title}检查"

    def identity_fields(self, mod_id):
        fields = {"entry_id": f"{mod_id}_{self.KEY}"}
        if self.dependencies:
            fields["dependencies"] = [{"UniqueID": name, "MinimumVersion": version, "IsRequired": True}
                                      for name, version in self.dependencies.items()]
        return fields

    def asset_specs(self, plan, pack):
        return {name: {"icon": spec.path(pack)} for name, spec in self.ASSETS.items()}

    def check_plan_fields(self, plan):
        optional = {name for name, spec in self.fields.items() if spec.get("optional")}
        missing = set(self.PLAN_FIELDS) - optional - plan.keys()
        unknown = plan.keys() - self.PLAN_FIELDS
        if missing or unknown:
            return ([f"{self.KEY} 缺少必填字段 {name}。" for name in sorted(missing)] +
                    [f"{self.KEY} 包含未知字段 {name}。" for name in sorted(unknown)])
        errors = [f"{name} 须使用纯文本。" for name in ("name", "description")
                  if isinstance(plan[name], str) and any(ch in plan[name] for ch in '/"%#$^\\')]
        for name, spec in self.fields.items():
            if name in plan:
                errors.extend(plan_field_errors(plan[name], spec, f"{self.KEY}.{name}"))
        return errors or self.validate(plan)

    def check_revision(self, plan, previous, allowed, entry):
        defaults = {name: None for name, spec in self.fields.items() if spec.get("optional")}
        return frozen_fields({**defaults, **plan}, {**defaults, **previous}, allowed, self.KEY)

    def compile(self, plan, pack):
        return {"manifest": expected_manifest(plan, pack), "content": {"Format": FORMAT, "Changes": self.patches(plan, pack)}}

    def check_patches(self, changes, plan, pack):
        if not same_value(changes, self.patches(plan, pack)):
            return [f"{self.KEY} 补丁须与方案和模块规则一致。"]
        return []

    def export_indices(self, plan):
        return self.exports

    def export_targets(self, plan, pack):
        changes = self.patches(plan, pack)
        return {flag: (changes[index]["Target"], flag + ".json") for flag, index in self.export_indices(plan).items()}

    def check_exports(self, exports, plan, pack, assets):
        changes = self.patches(plan, pack)
        errors = []
        for flag, index in self.export_indices(plan).items():
            patch = changes[index]
            actual = strict_json(exports[flag].decode("utf-8-sig"))
            for key in patch.get("TargetField", ()):
                actual = actual.get(key) if isinstance(actual, dict) else None
            expected = patch.get("Entries", patch.get("Fields", {}))
            for operation in patch.get("TextOperations", ()):
                row = operation["Target"][1]
                if not isinstance(actual, dict) or operation["Value"] not in str(actual.get(row, "")):
                    errors.append(f"{patch['Target']}[{row}] 缺少追加的对话。")
            if isinstance(actual, list):
                moves = patch.get("MoveEntries", ())
                if moves and (not actual or not isinstance(actual[0], dict) or actual[0].get("Id") != moves[0]["ID"]):
                    errors.append(f"{patch['Target']} 未将规则移到列表首位。")
                entries = {}
                for row in actual:
                    if isinstance(row, dict) and isinstance(row.get("Id"), str):
                        if row["Id"] in entries and row["Id"] in expected:
                            errors.append(f"{patch['Target']} 含有重复条目 {row['Id']}。")
                        entries[row["Id"]] = row
                actual = entries
            if not isinstance(actual, dict):
                errors.append(f"{patch['Target']} 缺少预期数据。")
                continue
            for key, value in expected.items():
                if not contains_value(actual.get(key), value):
                    errors.append(f"{patch['Target']}[{key}] 与生成值不一致。")
        return errors


def plan_field_errors(value, spec, path):
    if value is None and spec.get("nullable"):
        return []
    if "rows" in spec or "variants" in spec:
        if not isinstance(value, list) or not spec.get("min_rows", 0) <= len(value) <= spec["max_rows"]:
            return [f"{path} 须为 {spec.get('min_rows', 0)} 至 {spec['max_rows']} 项的数组。"]
        errors = []
        for i, row in enumerate(value):
            fields = spec.get("rows", {})
            if "variants" in spec:
                kind = row.get("kind") if isinstance(row, dict) else None
                if not isinstance(kind, str) or kind not in spec["variants"]:
                    errors.append(f"{path}[{i}].kind 须使用已声明的步骤类型。可选值为 {'、'.join(spec['variants'])}。")
                    continue
                fields = {"kind": enum((kind,)), **spec["variants"][kind]}
            required = {k for k, rule in fields.items() if not rule.get("optional")}
            if not isinstance(row, dict) or not required <= row.keys() <= fields.keys():
                if not isinstance(row, dict):
                    errors.append(f"{path}[{i}] 须为对象。")
                    continue
                if missing := required - row.keys():
                    errors.append(f"{path}[{i}] 须含字段 {'、'.join(sorted(missing))}。")
                if extra := row.keys() - fields.keys():
                    errors.append(f"{path}[{i}] 不支持字段 {'、'.join(sorted(extra))}。可用字段为 {'、'.join(fields)}。")
                continue
            for field in row:
                errors.extend(plan_field_errors(row[field], fields[field], f"{path}[{i}].{field}"))
        return errors
    if spec.get("identifier"):
        valid = isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,31}", value)
    elif "choices" in spec:
        valid = isinstance(value, str) and value in spec["choices"]
    elif "min" in spec:
        valid = type(value) is int and spec["min"] <= value <= spec["max"]
    else:
        valid = valid_text(value, spec["length"]) and not any(symbol in value for symbol in '/"%#$^\\')
    return [] if valid else [f"{path} 不符合 profile.fields 的约束。"]


def enum(choices):
    return {"choices": choices}


def integer(minimum, maximum):
    return {"min": minimum, "max": maximum}


def sentence(limit):
    return {"length": limit}


def optional(spec, description=""):
    return {**spec, "optional": True, **({"description": description} if description else {})}


def entry(target, key, value, *field_path):
    patch = {"Action": "EditData", "Target": target, "Entries": {key: value}}
    if field_path:
        patch["TargetField"] = list(field_path)
    return patch


def load(target, filename):
    return {"Action": "Load", "Target": target, "FromFile": filename}


def contains_value(actual, expected):
    if isinstance(expected, dict):
        return isinstance(actual, dict) and expected.keys() <= actual.keys() and all(
            contains_value(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            contains_value(left, right) for left, right in zip(actual, expected)
        )
    if type(expected) in (int, float):
        return type(actual) in (int, float) and actual == expected
    return same_value(actual, expected)


def is_managed_dll(data):
    if not 512 <= len(data) <= 4_000_000 or data[:2] != b"MZ":
        return False
    pe = unpack_from("<I", data, 60)[0]
    if pe + 256 >= len(data) or data[pe:pe + 4] != b"PE\0\0":
        return False
    if not unpack_from("<H", data, pe + 22)[0] & 0x2000:
        return False
    magic = unpack_from("<H", data, pe + 24)[0]
    if magic not in (0x10B, 0x20B):
        return False
    directories = pe + 24 + (96 if magic == 0x10B else 112)
    return bool(unpack_from("<II", data, directories + 14 * 8)[0])


