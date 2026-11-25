---
name: stardew-skins
description: 用一个 EditImage 补丁替换已支持的原版物品贴图区域。
---

# 替换物品贴图

- `Action` 使用 `EditImage`。
- `Target` 取自目标的 `target`。`ToArea` 取自目标的 `area`。
- `FromFile` 取自 `identity.icon`。素材是一张 16×16 PNG。
- `PatchMode` 使用 `Replace`。保留源图中的透明像素。
- `Changes` 只包含这个补丁。该补丁只改目标区域。

[Content Patcher EditImage 文档](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide/action-editimage.md)
