---
name: content-patcher
description: 编写适用于本项目的 Content Patcher 内容包清单。
---

# 内容包

- `Name` 和 `Description` 取自当前模块方案的 `name` 和 `description`。
- `Author`、`Version`、`UniqueID` 分别取自 `identity.author`、`identity.version`、`identity.mod_id`。
- `MinimumApiVersion` 使用字符串 `4.4.0`。
- `ContentPackFor` 包含 `UniqueID: Pathoschild.ContentPatcher` 和 `MinimumVersion: 2.9.0`。
- `content` 包含字符串 `Format: 2.9.0` 及数组 `Changes`。

[Content Patcher 作者指南](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide.md)
