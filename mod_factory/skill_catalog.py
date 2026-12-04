from .content import valid_text


def describe_skills(directory, names):
    """Read the name and description from each registered Skill's front matter."""
    catalog = {}
    for name in names:
        path = directory / name / "SKILL.md"
        document = path.read_text(encoding="utf-8-sig")
        header, separator, _ = document[4:].partition("\n---\n")
        if not document.startswith("---\n") or not separator:
            raise ValueError(f"{name}/SKILL.md 缺少元数据块。")
        fields = {}
        for line in header.splitlines():
            key, delimiter, value = line.partition(":")
            if delimiter:
                fields[key.strip()] = value.strip()
        if fields.get("name") != name or not valid_text(fields.get("description"), 500):
            raise ValueError(f"{name}/SKILL.md 须包含匹配的 name 和单行 description。")
        catalog[name] = fields["description"]
    return catalog


def check_skill_matches(matches, catalog, field="skill_matches"):
    if not isinstance(matches, list):
        return [f"{field} 须为数组。"]
    errors = []
    seen = set()
    for index, match in enumerate(matches):
        label = f"{field}[{index}]"
        if not isinstance(match, dict) or set(match) != {"id", "reason"}:
            errors.append(f"{label} 须包含 id 和 reason。")
            continue
        name = match["id"]
        if not isinstance(name, str) or name not in catalog:
            errors.append(f"{label}.id 须选自 skill_catalog。")
        elif name in seen:
            errors.append(f"{label}.id 与已有 Skill ID 重复。")
        else:
            seen.add(name)
        if not valid_text(match["reason"], 500):
            errors.append(f"{label}.reason 须说明该 Skill 对应哪个模组目标。")
    return errors
