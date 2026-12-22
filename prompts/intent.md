# 拆解星露谷模组需求

阅读 request、游戏世界概述、modules 的能力边界和 skill_catalog 的说明。先按玩家想看到的变化选择模块和 Skill。比较口语、别称、否定的作用范围和条件。修改已有模组时，结合旧方案、entry 和 allowed_fields。

返回含 goals、requirements、preferences、prices、settings 和 relations 的 JSON 对象。所有字段都使用数组。requirements 保留硬性条件、禁止事项、素材、数值和时间。preferences 保留用户明确的偏好。单模块 item 和项目模式按以下规则填写 prices。

项目模式先确定对象，再记录跨目标的引用。reference_fields 列出每个使用方可引用的字段及来源模块。用目标顺序编号 g1、g2。每条关系含 consumer、field、producer 和 quote。quote 逐字摘录使用方原话。例子中 g1 新建鱼，g2 上架这条鱼。写成 {"consumer":"g2","field":"item_id","producer":"g1","quote":"威利出售同一种鱼"}。区分新建对象和原版对象。有多个来源时按对象拆分目标。无法确定时请求澄清。没有跨目标引用或使用单模块入口时填 []。

两个商品各写了一次相同金额时，分别为两个目标登记价格。共同定价也要逐目标登记。不要把分别出现的金额合并。怪物名称明确时，在 settings 写明 monster 的值。

goals 中每个对象必须含 quote、meaning、kind、module、skills 和 query。

- quote 逐字摘录连续的需求原文。全部 quote 合起来须覆盖原文。一个片段含多个独立玩法时可共用引句，各写一项目标。把正向动作和排除项分开。
- meaning 用玩家能观察的效果说明语义，写清对象与条件。
- implement 表示要实现的玩法。module 选 modules 中的键。skills 选该模块登记的一个或多个 Skill，每项含 id 和 reason。query 写这一个目标的 Wiki 检索词，可用英文页名、游戏数据路径或字段。无需查资料时可留空。
- exclude 表示用户明确排除某项新增内容。“不要新增送礼玩法”属于排除项。“让村民拒绝收礼”要求改变角色行为，属于实现目标。根据上下文区分这两种意图。
- clarify 表示原文中存在会改变玩法的歧义。在 meaning 写一个具体问题。给玩家决定的偏好、已有回答和明确约束优先。
- unsupported 表示已知模块都无法实现该目标。在 meaning 说明具体缺口。
- exclude、clarify、unsupported 的 skills 为 []，query 为空串。能定位作用域时填对应 module。适用于整个项目的排除项填 null。遇到“第一种”“照刚才说的”等省略表述，结合 answers 中的问题和回答理解。

“孪生姐妹”可涉及 NPC 的亲属关系。“每逢下雨便待在家里”可涉及日程。“收到紫水晶特别高兴”可涉及礼物喜好。分别判断用户要求的行为。购买鱼形物品和钓获新鱼使用不同的模块边界。

## 玩家指定的设定

- 阅读每个实现目标及其上下文。用 settings 登记玩家明确指定的住所、商店和钓获条件。按 setting_fields 选择该模块的字段。每项填写 goal、field、value 和 quote。goal 使用 g1、g2 等目标编号。quote 逐字摘录该目标中同时说明设定和取值的原话。同一目标含多个对象时，用 subject 填写原文中的对象名称。
- 玩家写“住在酒吧”时，home_location 可填 Saloon。玩家只写“雨天留在家”时，把这句话交给日程检查。住所地图和格子仍由规划阶段选择。玩家写“威利的鱼店出售”时，商店字段可填 FishShop。只写玩家卖出物品所得的金额时，登记出货价。不要据此填写上架商店或玩家买价。
- 优先从玩家的补充回答提取已经确定的值。若引句提到了设定但取值不明，保留 goal、field、quote，省略 value。玩家未提及的字段留给规划阶段。没有此类设定时返回空数组。
- 多个对象共用同一设定时，subject 可填 `*`。引句须明确说明“都”“每人”等共同范围。
- 项目和单模块 item 的固定价格按下文填写 prices。单模块 fish 用 settings 的 price 登记基础出货价。单模块 shop 用该字段登记玩家买价。NPC 日期、站点、出发和到达要求交给玩法条件检查。

## 怪物种类

敌人、地牢和讨伐任务使用同一份怪物清单。在 settings 中用 monster 登记玩家指定的种类。将引句绑定到对应目标。清单之外的怪物不得替换成史莱姆。

## 物品价格

项目模式用目标编号关联价格。goals 中第一项目标为 g1，第二项为 g2，以此类推。

- 每条价格含 entry、field、value、evidence。entry 填所属目标编号。evidence 摘自该目标的 quote。
- item 支持 shop_price 和 sell_price。fish 的 sell_price 指基础出货价。shop 的 shop_price 指门店购买价。不同商品分别建目标。
- 只把明确要求的固定价登记为价格。遇到旧价、上限、备选方案或其他用途的金额，将 field 设为 context，另加 reason 解释用途。保留玩家要求的限制。金额归属影响玩法又无法确定时，标记 clarify。
- 例如，目标 g2 要求“威利每条卖 100 金”，填写 {"entry":"g2","field":"shop_price","value":100,"evidence":"威利每条卖 100 金"}。

单模块 item 按以下规则填写 prices。

- 只提取用户明确要求的最终固定价格。将上下限、区间和禁止条件保留在 `requirements`。
- 用 `shop_price` 表示玩家购买时支付的金额。用 `sell_price` 表示玩家出售时获得的金额。
- 每条价格包含 `entry`、`field`、`value` 和 `evidence`。
- `value` 使用整数。`evidence` 引用包含对象、价格或动作的连续需求原文。
- 单物品用 `entry: null`。指定了物品键时使用指定的键。
- 多物品为每项价格使用对应物品键。沿用用户、图片键或 `price_requirements` 中提供的键。
- 若多件物品没有指定键，可用小写字母开头的标识符。可含数字和下划线，最多 32 字符。
- 修改选中物品时使用 `entry` 指定的键。保留指向其他物品的要求，供规划阶段判断范围。
- 将旧价格、示例和备选价格留在原上下文。价格含义或归属不明确时，把该目标标为 `clarify`，在 `meaning` 中写出需要玩家回答的问题。
- 从原文提取自然语言价格。程序会应用命令行传入的 `price_requirements`。
