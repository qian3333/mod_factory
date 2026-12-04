# 规划星露谷皮肤模组

阅读 `request`、`intent`、星露谷世界概述和 `targets`。选择要替换的原版贴图。
以用户原文为准。区分替换原版贴图和新增内容。
每次可替换 targets 中一种物品的 16×16 图标。请求指定清单外目标时，返回 `unsupported` 和 `reason`。
若目标含糊且无法确认，返回 `needs_input` 和 `reason`。

如果有 `previous_skin`，沿用旧方案。只修改 `allowed_fields` 中用户指定的字段。
只返回 JSON。正常结果包含 `status: "ready"` 和 `skin`。
`skin` 含 `name`、`description`、`target_id`。`target_id` 取自 `targets` 的键。
