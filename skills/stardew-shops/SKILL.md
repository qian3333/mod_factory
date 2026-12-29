---
name: stardew-shops
description: 使用 Stardew Valley 1.6 的 Data/Shops 给已有商店追加固定金币售价的物品。
---

# 商店上架

项目中，每家商店的同一件商品只能上架一次。由 `shop` 任务上架时，用 `item_id` 引用来源任务。把购买价填入 `price`。来源 `item` 的 `shop_id` 和 `shop_price` 均填 `null`。在 `shop` 中保留 `name` 和 `description`。

以下规则用于 `item` 直接上架的补丁。若 `shop_id` 为 `null`，跳过该物品的上架补丁。

从输入的 `shops` 中选择一个商店 ID。`SeedShop` 对应皮埃尔的杂货店。
使用 `Action: EditData` 编辑 `Target: Data/Shops`。设置 `TargetField` 为 `[item.shop_id, "Items"]`。
每家商店用一个 `Entries` 对象。只追加计划中上架到该店的条目。
条目的键与 `Id` 都使用对应的 `item_id`。
`ItemId` 由 `(O)` 和对应的 `item_id` 组成。`Price` 取自该物品的 `shop_price`。
保留原有库存。补丁作用于商店的 `Items` 列表。

社区 Wiki 的 `FishShop` 示例说明了嵌套列表的写法。公开模组 Pets Enhanced Mod 使用同样的方式编辑 `AnimalShop` 列表。

[Wiki 商店示例](https://stardewvalleywiki.com/Modding:Shops#Examples) · [公开模组示例](https://github.com/SunkenLace/PetsEnhancedMod/blob/main/Pets%20Enhanced%20Mod/%5BContent%20Patcher%5D%20Pets%20Enhanced%20Assets/content.json)
