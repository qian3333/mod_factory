---
name: stardew-farm
description: 规划商店日期与时段、农场作物和动物、加工、鱼种、武器和烹饪配方。
---

# 农场与经济

- 区分购买价、基础卖出价和单次产量。核对物品 ID。
- 新鱼的季节写入地点的钓获列表。时间和天气写入鱼种数据。结束时刻不包含在可钓时段内。地点条目的概率只参与一次筛选。[鱼种字段](https://stardewvalleywiki.com/Modding:Fish_data) · [地点的钓获列表](https://stardewvalleywiki.com/Modding:Location_data)
- `fish` 已写入 `Data/Objects`、图标和基础出货价。需要钓获时，同一条鱼只建一个 `fish`，不要再用 `item` 注册。只需鱼类商品时，使用 `item` 的 `category=fish`。
- 项目中用 `shop.item_id` 的 `{"from":"鱼种任务ID"}` 引用同包鱼种。威利的商店 ID 为 `FishShop`。每个营业日上架时填写 `day: null`。不限量时填写 `stock: null`。[商店字段与示例](https://stardewvalleywiki.com/Modding:Shops)
- 确认季节、天气、技能等级和时间窗口。按字段填写模块支持的取值。
- 作物要确认种子、成长时间和收获物。加工要确认原料、数量、时间和产物。
- 现有游戏行为由原版实现。自定义能力按模块的支持范围处理。
