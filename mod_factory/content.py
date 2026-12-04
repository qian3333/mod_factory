import re


FORMAT = "2.9.0"
SMAPI_MINIMUM = "4.4.0"


def valid_mod_id(value):
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}\.[A-Za-z][A-Za-z0-9_-]{0,39}", value))


def identity(module, mod_id, author, version):
    return {
        "mod_id": mod_id,
        "icon": module.ICON,
        "author": author,
        "version": version,
        **module.identity_fields(mod_id),
    }


def same_value(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(same_value(actual[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(same_value(left, right) for left, right in zip(actual, expected))
    return actual == expected


def plan_identity(module, spec, pack):
    dependencies = list(pack.get("dependencies", []))
    for field, value, name, version in getattr(module, "conditional_dependencies", ()):
        if spec.get(field) == value:
            dependencies.append({"UniqueID": name, "MinimumVersion": version, "IsRequired": True})
    return {**pack, "dependencies": dependencies} if dependencies else pack


def valid_text(value, limit):
    return (
        isinstance(value, str)
        and value == value.strip()
        and 1 <= len(value) <= limit
        and value.isprintable()
        and not re.search(r"\{\{|\}\}|\[[A-Za-z]", value)
    )


def check_text_fields(specification, label):
    return [
        f"{label}.{field} 须为 1 至 {limit} 字的单行纯文本。"
        for field, limit in (("name", 80), ("description", 400))
        if not valid_text(specification.get(field), limit)
    ]


def check_plan(module, response, previous=None, allowed=(), entry=None, requirements=None):
    if not isinstance(response, dict):
        return ["规划输出须为 JSON 对象。"]
    status = response.get("status")
    if status in ("needs_input", "unsupported"):
        return [] if valid_text(response.get("reason"), 500) else ["请给出明确的 reason。"]
    if status != "ready":
        return ["status 须为 ready、needs_input 或 unsupported。"]
    key = module.PLAN_KEY
    plan = response.get(key)
    if not isinstance(plan, dict):
        return [f"{key} 须为 JSON 对象。"]
    errors = check_text_fields(plan, key)
    errors.extend(module.check_plan_fields(plan))
    if errors:
        return errors
    if previous is not None:
        errors.extend(module.check_revision(plan, previous, allowed, entry))
    if requirements:
        errors.extend(module.check_requirements(plan, requirements))
    return errors


def frozen_fields(actual, previous, allowed, label):
    return [
        f"{label}.{field} 超出修改范围。沿用旧值 {value!r}。"
        for field, value in previous.items() if field not in allowed and not same_value(actual[field], value)
    ]


def check_fields(actual, expected, location, exact=False):
    if not isinstance(actual, dict):
        return [f"{location} 须为 JSON 对象。"]
    errors = [
        f"{location}.{key} 应为 {value!r}。"
        for key, value in expected.items() if key not in actual or not same_value(actual[key], value)
    ]
    if exact and actual.keys() - expected.keys():
        invalid = ", ".join(sorted(actual.keys() - expected.keys()))
        errors.append(f"{location} 包含不支持的字段 {invalid}。")
    return errors


def expected_manifest(plan, pack):
    manifest = {
        "Name": plan["name"],
        "Description": plan["description"],
        "Author": pack["author"],
        "UniqueID": pack["mod_id"],
        "Version": pack["version"],
        "MinimumApiVersion": SMAPI_MINIMUM,
        "ContentPackFor": {"UniqueID": "Pathoschild.ContentPatcher", "MinimumVersion": FORMAT},
    }
    if pack.get("dependencies"):
        manifest["Dependencies"] = pack["dependencies"]
    return manifest


def check_candidate(module, candidate, plan, pack):
    if not isinstance(candidate, dict) or set(candidate) != {"manifest", "content"}:
        return ["制作输出须只包含 manifest 和 content 两个对象。"]
    errors = check_fields(candidate["manifest"], expected_manifest(plan, pack), "manifest.json", exact=True)
    content = candidate["content"]
    if not isinstance(content, dict) or set(content) != {"Format", "Changes"}:
        return errors + ["content.json 须包含 Format 和 Changes。"]
    if content["Format"] != FORMAT:
        errors.append(f"content.json.Format 应为 {FORMAT}。")
    changes = content["Changes"]
    if not isinstance(changes, list) or not all(isinstance(patch, dict) for patch in changes):
        return errors + ["Changes 须为补丁对象数组。"]
    return errors + module.check_patches(changes, plan, pack)
