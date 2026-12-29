# 编写 Content Patcher 内容包

读取输入中的 `item` 与 `identity`。编写一个独立内容包。
使用技能中的字段和类型。保留规划中的名称、描述、数值和商店。
若提供 `previous_pack`，沿用其中仍适用的字段和 ID。

只返回 JSON 对象。对象含两个键 `manifest` 和 `content`。
在 `manifest` 中写入 `Name`、`Description`、`Author`、`Version`、`UniqueID`、`MinimumApiVersion`、`ContentPackFor`。
逐字复制 `item.name` 到 `manifest.Name`，复制 `item.description` 到 `manifest.Description`。不要改写成模组简介。
在 `content.Changes` 中为每张图写一个贴图补丁。用一个补丁登记全部物品。
每家有新增商品的商店使用一个补丁。仅注册的物品只写入物品补丁。
多物品方案从 `item_assets` 读取每件物品的 ID、贴图和本地素材路径。
单件旧格式从 `identity` 读取同样的字段。补丁只使用技能规定的字段。
