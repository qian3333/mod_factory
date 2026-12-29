---
name: stardew-objects
description: 为星露谷物语 1.6 新增普通物品，指定文本、售价、图标和可食用属性。
---

# 新增物品

使用 `Action: EditData` 编辑 `Target: Data/Objects`。
在同一个 `Entries` 对象中登记全部物品。每件物品使用不带类型前缀的物品 ID 作为键。
单件方案从 `identity` 读取物品字段。多件方案从 `item_assets` 读取每件物品的 `item_id`、`texture` 和 `icon`。

每张贴图使用一个 `Action: Load` 补丁。`Target` 取自 `texture`。`FromFile` 取自 `icon`。
物品的 `Texture` 与贴图补丁的 `Target` 使用同一个名字。

| 字段 | 值 |
|---|---|
| `Name` | 对应的 `item_id` |
| `DisplayName` | `item.name` |
| `Description` | `item.description` |
| `Type` | `category` 为 `fish` 时写 `Fish`。其余写 `Basic`。 |
| `Category` | 填写 `category` 时使用 `categories` 对应的整数。省略时写 `0`。 |
| `Price` | `item.sell_price` |
| `Edibility` | `item.edibility`。`-300` 表示不可食用。 |
| `Texture` | 对应的 `texture` |
| `SpriteIndex` | 整数 `0`。素材是一张独立的 16×16 PNG。 |

其他数据引用物品时，使用带类型前缀的 ID。普通物品使用 `(O)` 前缀。

只登记鱼类物品时，将 `category` 设为 `fish`。该类别的编号为 `-4`。需要钓获规则时，用项目的 `fish` 模块登记鱼种。
每个物品都须填写 `shop_id` 和 `shop_price`。物品不上架或另有 `shop` 任务负责上架时，两项均填 `null`。

方案含 `giftable` 时写入布尔字段 `CanBeGivenAsGift`。含 `trashable` 时写入 `CanBeTrashed`。省略相应选项时沿用游戏默认值，并省略对应的导出字段。

[物品字段](https://stardewvalleywiki.com/Modding:Objects) · [物品 ID 与自定义示例](https://stardewvalleywiki.com/Modding:Items)
