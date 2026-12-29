# 拆解星露谷模组需求

阅读 request、游戏世界概述、modules 的能力边界和 skill_catalog 的说明。先按玩家想看到的变化选择模块和 Skill。比较口语、别称、否定的作用范围和条件。修改已有模组时，结合旧方案、entry 和 allowed_fields。

项目模式下，先读世界概述，再逐项对照 modules 中的 scope 和 skills。只选该模块登记的 Skill。优先选择能解释具体玩法的 Skill。系统会在后续阶段加载所选 Skill 的正文。setting_fields 只列出需要核对原话的设定。完整的方案字段留到规划阶段。

返回含 goals、requirements、preferences、prices、settings 和 relations 的 JSON 对象。所有字段都使用数组。requirements 和 preferences 只接受单行字符串数组，不能放对象。requirements 保留硬性条件、禁止事项、素材、数值和时间。preferences 保留用户明确的偏好。单模块 item 和项目模式按以下规则填写 prices。

项目模式先确定对象，再记录跨目标的引用。reference_fields 列出每个使用方可引用的字段及来源模块。用目标顺序编号 g1、g2。每条关系含 consumer、field、producer 和 quote。quote 逐字摘录使用方原话。例子中 g1 新建鱼，g2 上架这条鱼。写成 {"consumer":"g2","field":"item_id","producer":"g1","quote":"威利出售同一种鱼"}。区分新建对象和原版对象。有多个来源时按对象拆分目标。无法确定时请求澄清。没有跨目标引用或使用单模块入口时填 []。

先核对每个模块会自动生成的内容，避免为同一个对象拆出重复目标。

- 可钓的新鱼只用一个 fish 目标。把命名、图标、出货价和钓获条件一起引用到该目标。fish 已登记物品，不再为它创建 item。上架用 shop 引用 fish。只作为商品或明确不要求钓获的鱼用 item，可另用 shop。不要自行添加钓获地点。
- 读信接任务时，quest 自带任务信。把发信日期、接取时间和任务内容放在同一个 quest 目标中。只有玩家另要一封独立信件时才添加 mail，逐字引用该独立要求。
- dungeon 自带首个刷怪点。把地图、首个怪物的位置和属性、首次击败奖励合并到一个 dungeon 目标。仅为额外的刷怪点分配 enemy，并用 location 引用 dungeon。讨伐委托单独使用 quest。
- 多人共用住所时，分别用 subject 标明每个角色的姓名。每人的 home_tile 只引用自己的站位。共用地图可引用同一句话。
- 任务链由前一个任务通过 next_quest 引用后一个任务。引用原话时保留完成前一任务的条件。玩家问“要不要”表示选择。
- 交付次日寄来的物品谢礼属于 quest。用 reward_item 引用物品，用 reward_count 指定数量。这封感谢信由任务生成，不另建 mail。只有商品本身直接上架时才给该商品登记商店。
- 事件选项自带当场回应、好感变化和持续数天的谈话话题。这些内容都归 event 的同一个目标。只有独立的星期对白才另建 dialogue。选项产生的信件、委托仍按各自的模块拆分。
- 同一条选择分支内，只有首个委托用 after_choice 引用事件。后续委托由首个委托的 next_quest 发放，不重复引用选项。after_choice 的 quote 须从接收方的目标原文中摘录。若选项名称写在上一句，只摘录本句接取委托或收到来信的要求。不要只摘录上一句的选项名称。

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

- 用 settings 登记玩家明确指定且在 setting_fields[模块键] 中列出的字段。先核对目标的模块，再查这个模块的字段。event、mail 没有登记字段。quest 只登记讨伐怪物 monster。事件地点、委托收件人、任务数量、信件附件都保留在 goals 和 requirements 中，留待规划时填写。只含剧情、普通委托和信件时，settings 填 []。
- 每项设定填写 goal、field、value 和 quote。goal 使用 g1、g2 等目标编号。quote 逐字摘录该目标中同时说明设定和取值的原话。同一目标含多个对象时，用 subject 填写原文中的对象名称。
- 玩家写“住在酒吧”时，home_location 可填 Saloon。玩家只写“雨天留在家”时，把这句话交给日程检查。住所地图和格子仍由规划阶段选择。玩家写“威利的鱼店出售”时，商店字段可填 FishShop。只写玩家卖出物品所得的金额时，登记出货价。不要据此填写上架商店或玩家买价。
- 优先从玩家的补充回答提取已经确定的值。若引句提到了设定但取值不明，保留 goal、field、quote，省略 value。玩家未提及的字段留给规划阶段。没有此类设定时返回空数组。
- 多个对象共用同一设定时，subject 可填 `*`。引句须明确说明“都”“每人”等共同范围。
- 项目和单模块 item 的固定价格按下文填写 prices。单模块 fish 用 settings 的 price 登记基础出货价。单模块 shop 用该字段登记玩家买价。NPC 日期、站点、出发和到达要求交给玩法条件检查。

仅转换 value 的格式。quote 保留玩家的原话。纠错时保留已确认的值，逐项处理本轮列出的错误。

| 字段 | value 的格式和作用 |
|---|---|
| season | 用 Spring、Summer、Fall 或 Winter。 |
| fish.weather | 用 sunny、rainy 或 both。只有明确不限天气时才用 both。 |
| start、end | 用游戏时刻整数。“9:00 至 16:00”填 900 和 1600。 |
| chance | 用百分数的整数。“40%”填 40。 |
| shop.day、shop.stock | “每个营业日”用 day=null。“不限量”用 stock=null。 |
| npc.home_tile | 用两个整数的数组。“坐标 4,5”填 [4,5]。 |
| npc.birth_season、npc.birth_day | 生日为夏季17日时，分别填 Summer 和整数 17。共用生日可用 subject="*"。 |
| npc.greeting | 玩家指定初见原话时，quote 包含初见要求和带引号的台词。value 逐字保留引号内的内容和标点。无法确定时省略 value。 |

玩家明确指定常驻地点和站位，且未另设住所时，用 home_location 和 home_tile 登记默认站位。引句要包含常驻要求和站位。临时到访或指定日期的站位交给日程检查。
独立的 shop 目标负责上架时，用 item_id 引用物品。把店名和买价登记在 shop 目标中。不要在 item 目标中重复登记同一次上架。

## 怪物种类

敌人、地牢和讨伐任务使用同一份怪物清单。项目模式从 monster_choices 选择怪物 ID。在 settings 中用 monster 登记玩家指定的种类。将引句绑定到对应目标。清单之外的怪物不得替换成史莱姆。
“击败某种怪物不触发奖励”是排除要求。保留在 requirements，或标为 exclude。dungeon 的 monster 只登记触发奖励的怪物。额外的刷怪点归 enemy。

## 物品价格

项目模式用目标编号关联价格。goals 中第一项目标为 g1，第二项为 g2，以此类推。

只有奖励金额、没有商品买卖或出货价时，prices 填 []。将任务、地牢和活动的奖励保留在 requirements 和相应目标的原文中。

- 每条价格含 entry、field、value、evidence。entry 填所属目标编号。evidence 摘自该目标的 quote。
- item 支持 shop_price 和 sell_price。fish 的 sell_price 指基础出货价。shop 的 shop_price 指门店购买价。不同商品分别建目标。
- 只把明确要求的固定价登记为价格。遇到旧价、上限、备选方案或其他用途的金额，将 field 设为 context，另加 reason 解释用途。保留玩家要求的限制。金额归属影响玩法又无法确定时，标记 clarify。
- 把任务奖励写入 requirements。不要把任务奖励登记为买价或出货价。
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
