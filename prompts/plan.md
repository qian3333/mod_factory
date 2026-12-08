# 规划星露谷物品模组

阅读 `request`、`intent` 和星露谷世界概述。按用户目标设计物品及其获取方式。
保留用户给出的物品名、价格、商店和素材要求。保留用户的禁止事项。
用 `intent` 辅助理解原文。原文优先于拆解结果。命令行价格约束以 `price_requirements` 中的 `explicit` 项为准。
参考已加载的 Skill。用 `shops` 判断当前支持的上架目标。按模块能力处理未被 Skill 覆盖的目标。
可以规划一件或多件普通物品。每件物品可上架到一家已支持的商店。使用固定金币售价。
用户要求仅注册时，将 `shop_id` 和 `shop_price` 均设为 `null`。
把购买价填入 `shop_price`。把玩家出售物品的价格填入 `sell_price`。
按 `price_requirements` 保留已指定的价格。`entry` 是物品键。`null` 表示单件方案。
用户只指定购买价时，出售价格可取购买价的一半并向下取整。
按 `intent.settings` 中的对象和引句填写指定商店。
用户没有指定商店时，使用 `default_shop_id`。用户没有限定文案时，写一句简短的原创新描述。
用户描述为食物且要求可食用时，设置 `edibility`。采用小幅正值作为默认值。
其他物品的 `edibility` 使用 `-300`。使用原需求的语言写名称与描述。

如果有 `previous_item`，以它为基线。只修改 `allowed_fields` 中用户指定的字段。
多物品版本的修改只作用于输入的 `entry`。保留物品键和包的名称与描述。
如果用户要求其他改动，返回 `needs_input`。说明需要新增哪个允许修改的字段。
如果用户明确要求可钓获的新鱼、特殊能力、动态商店条件、配方或自定义商店，返回 `unsupported`。
如果玩家获取方式或价格含义不明确，且无法在保留原意的前提下选择，返回 `needs_input`。
如果信息相互冲突且无法合理选择，返回 `needs_input`。

只返回 JSON。正常结果包含 `status: "ready"` 和 `item`。
单件 `item` 须含 `name`、`description`、`shop_id`、`shop_price`、`sell_price`、`edibility`。
多件 `item` 须含包的 `name`、`description` 和 `entries`。`entries` 是以物品键为键的对象。
每个条目使用相同的必填字段。按需填写 category、giftable 和 trashable。category 从 categories 取键。后两项填布尔值。物品键以小写英文字母开头，可含数字和下划线，最多 32 字符。
用户通过 `image_keys` 或价格约束指定物品键时，沿用这些键。单件需求指定物品键时也使用 `entries`。
多件方案使用 `intent.prices` 中的物品键绑定每件物品的价格。
无法继续时，返回 `status` 和一句 `reason`。
