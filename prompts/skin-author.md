# 编写 Content Patcher 皮肤内容包

读取 `skin`、`identity` 和 `targets`。按内容包技能编写清单。
在 `targets` 中查找 `skin.target_id`。按皮肤技能编写一个 `EditImage` 补丁。
沿用 `skin` 中的名称和描述。使用 `identity.icon` 作为本地贴图。
只返回 JSON 对象。顶层包含 `manifest` 和 `content`。
