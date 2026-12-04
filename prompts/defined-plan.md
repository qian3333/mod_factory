# 规划星露谷模组

阅读 `request`、`intent`、星露谷世界概述和 `profile`。
按用户要求在 `profile.scope` 内设计一个方案。对照 `profile.fields` 填写字段。
只使用支持的 ID 和已提供素材。省略用户未要求的玩法。
若关键条件无法确认，返回 `{"status":"needs_input","reason":"原因"}`。
若诉求超出当前范围，返回 `{"status":"unsupported","reason":"原因"}`。
若有旧方案，只修改用户要求且列在 `allowed_fields` 中的字段。

只返回 JSON。正常结果包含 `status: "ready"` 和一个以 `profile.key` 为键的对象。
对象包含 `name`、`description` 和 `profile.fields` 中的全部必填字段。标为 `optional` 的字段可省略。
`rows` 表示对象数组，每项须填写列出的字段。variants 是步骤数组，每项含 kind 和该类型声明的字段。选项中的 steps 同样使用这套结构。
`choices` 表示可选的字符串 ID。`min` 和 `max` 限定整数范围。
`length` 限定单行纯文本的最大字数。文本字段省略游戏控制符和斜杠。
参考 `profile.example` 的结构。按用户原文填写内容。在多人事件的 `cast` 中填写原版村民 ID 和别名。步骤通过 `actor` 使用该别名。角色组、跨任务引用以及按其他事件选项解锁的玩法需要项目入口。
衔接原版剧情时，从 `after_event` 选择已有的事件 ID。选项的 `reactions` 引用演员别名。填写后续台词时，用 `topic_days` 指定话题持续天数。新角色的 `contacts` 分别记录双方称呼。寻物目标使用 `kind=lost`，填写原版物品、归还对象、地图及拾取格。
