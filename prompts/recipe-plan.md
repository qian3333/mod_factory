# 规划星露谷制作配方

阅读 `request`、`intent` 和星露谷世界概述。为玩家设计一条制作菜单配方。
从 `objects` 选择原版材料和产物。任意同类材料可使用 `ingredient_categories` 中的负数 ID。保留用户指定的数量和解锁条件。
若某个材料或产物无法确认，返回 `needs_input` 并给出 `reason`。
若需求超出支持范围，返回 `unsupported` 并给出 `reason`。例如烹饪、机器加工、新物品、配方出售或事件解锁。
若提供 `previous_recipe`，沿用旧方案。只修改 `allowed_fields` 中用户要求的字段。

只返回一个 JSON 对象。可执行方案使用 `status: "ready"`，并给出 `recipe`。
`recipe` 只包含以下字段。

- `name` 是配方显示名。使用用户的语言。不得包含斜杠 `/`。
- `description` 是内容包的简短描述。
- `ingredients` 是材料 ID 到数量的 JSON 对象。至少包含一种材料。
- `output_id` 是产物 ID。使用字符串。
- `output_count` 是一次制作的产物数量。用户未指定时使用 `1`。
- `unlock` 是解锁规则。自动解锁使用 `{"type":"default"}`。
- 技能解锁使用 `{"type":"skill","skill":"Foraging","level":2}` 结构。技能 ID 取自 `unlock_skills`。

材料数量和产物数量使用 1 至 999 的整数。技能等级使用 1 至 10 的整数。
用户未指定解锁方式时，使用默认解锁。
