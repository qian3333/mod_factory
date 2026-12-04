---
name: stardew-crafting-recipes
description: 添加制作菜单配方，指定原版材料、单个原版产物和默认或技能等级解锁条件。
---

# 新增制作配方

使用 `Action: EditData` 编辑 `Target: Data/CraftingRecipes`。
在 `Entries` 中登记一条配方。键取自 `identity.recipe_id`。
条目的值是按以下顺序组成的字符串。用 `/` 分隔字段。

1. 材料列表。按材料 ID 的数值升序排列。每组写作 `物品ID 数量`。用空格分隔各组。
2. 固定写入 `Home`。
3. 产物。写作 `output_id output_count`。始终写明数量。
4. 固定写入 `false`，表示产物是普通物品。
5. 解锁方式。自动解锁写 `default`。技能解锁写 `s 技能ID 等级`。
6. 配方显示名。取自 `recipe.name`。

从 `objects` 选择原版材料，也可从 `ingredient_categories` 选择任意同类材料。单模块配方也从该表选择产物。
项目输入提供 `project_output` 时，逐字使用该物品 ID 作为产物。使用裸 ID。
配方沿用产物的图标。配方任务只编辑配方数据。

[配方数据参考](https://stardewvalleywiki.com/Modding:Recipe_data)
