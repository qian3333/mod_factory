# 模块首版与统一验收

当前命令行注册了 34 个内容模块。每次 `create` 选择一个模块。各模块当前实现的玩法见下表。表格中的游戏内观察项仍需在测试存档确认。

```powershell
uv --no-cache run python -X utf8 -m mod_factory modules
uv --no-cache run python -X utf8 -m mod_factory modules --module npc
```

模块详情列出字段、示例需求、素材键、尺寸、依赖和验收参数。使用 `--asset 素材键=路径` 导入表中素材。`item` 和 `skin` 继续使用原来的 `--icon` 和 `--item-icon`。

阿澜的组合示例展示了单模块如何协作。NPC 任务登记角色和四心问答，鱼种任务登记奖励物。交付任务按任务 ID 引用两者。雨夜剧情也引用同一位阿澜，用两个回答进入不同结局。每日概率由游戏按事件 ID 和日期抽取。剧情触发后会写入玩家统计，每个新的一天减一，归零后恢复触发资格。[完整方案](../examples/playtests/project-tide-story.plan.json) · [原版事件指令](https://stardewvalleywiki.com/Modding:Event_data) · [游戏状态查询](https://stardewvalleywiki.com/Modding:Game_state_queries) · [触发动作](https://stardewvalleywiki.com/Modding:Trigger_actions)

## 拆任务前怎样确定职责

下方四张表列出所有注册模块当前负责的玩法与写入范围。规划时还要为**这次需求中的每个任务**落实到具体商品、库存行、地图格或文件。两个任务都编辑同一张游戏数据表时，可以各写不同条目。若它们想写同一个条目，规划器应先确认由谁负责。字段、枚举和必需素材以模块代码为准。[注册表](../mod_factory/modules/__init__.py) · [派工与故障处理设计](PROJECT_WORKFLOW.md#派工前检查任务分工)

| 用户想做的事 | 怎样选模块 |
|---|---|
| 在威利店里卖一种新鱼，不需要钓到 | 用 `item` 登记物品，设置 `category="fish"`。此选项只指定物品类别。固定价上架可由 `item` 直接处理。若另派 `shop` 任务上架，将 `item` 的 `shop_id` 和 `shop_price` 都设为 `null`。用 `shop.item_id` 引用物品任务。 |
| 同一种新鱼既能钓又能买 | 用 `fish` 登记鱼种、图标与钓获条件。用 `shop` 上架，设置 `item_id: {"from":"鱼种任务ID"}`。调度器先生成鱼，再生成库存。 |
| 某件商品在指定日、指定时段上架 | 在同一项库存设置季节、日期和起止时间。所有条件同时满足时上架。 |
| 发信让玩家把石头交给罗宾 | `quest` 已生成任务、任务信和投递触发。若另寄一封独立信件，用 `mail`。信件可以带物品附件。 |
| 地牢里刷骷髅和蝙蝠，首次击败骷髅给奖励 | `dungeon` 负责地图、传送、骷髅和奖励。`enemy` 通过 `location.from` 引用地牢并放置蝙蝠。一个 FTM 配置包保存两个刷怪点。 |
| 用相邻箱子给小桶供料 | `automation` 已包含小桶配方。只增加加工规则时选 `machine`。同一条规则只分配给一个任务。 |
| 同一个包既显示 HUD 又改变时钟 | `interface` 与 `balance` 都写 `.Runtime` 附属包及同一个配置文件，当前配置一次选择一种模式。该组合需要专门的运行时适配。 |

## 扩展模块时怎样核对文档

先确定目标游戏版本和所用框架。用 Wiki 核对游戏读取的字段、默认值和生效条件。用框架作者文档核对补丁写法。在用例中保留来源、预期的游戏数据和玩家能观察的结果。

用 `wiki search` 输入玩家需求或英文字段名，可以预览本地候选。自动生成时，模型先按 Skill 分配目标。`wiki-candidates.json` 保存每项查询、候选原文和排名，`wiki.json` 保存复核决定与采用的引文。模块的可生成范围由字段和检查器确定，使用 Farm Type Manager 等扩展时还要核对相应框架的作者文档。 [本地知识库](WIKI_KNOWLEDGE.md)

下表记录星露谷 1.6 中四条腿鱼的字段依据。

| 核对项 | 实现与验收依据 |
|---|---|
| 鱼的身份与价格 | `Data/Objects` 登记一种鱼，保存显示名称、贴图和基础出货价。示例把基础出货价设为 40 金，把购买价设为 100 金。测试分别读取两个字段。[Wiki 物品数据](https://stardewvalleywiki.com/Modding:Objects) · [Wiki 商店数据](https://stardewvalleywiki.com/Modding:Shops) |
| 垂钓条件 | `Data/Locations` 的 `Beach → Fish` 条目指定夏季。`Data/Fish` 的同名键指定雨天、难度和时段。9:00 可以钓，16:00 起不能用普通鱼饵钓到。地点条目的 0.4 是其中一次概率判定，单次抛竿还受其他判定影响。[Wiki 鱼种数据](https://stardewvalleywiki.com/Modding:Fish_data) · [Wiki 地点数据](https://stardewvalleywiki.com/Modding:Location_data) |
| 商店引用 | `Data/Shops` 用 `TargetField: ["FishShop","Items"]` 定位威利的库存列表。库存行有独立的 `Id`，其 `ItemId` 与海滩钓获条目指向同一个 `(O)` 物品。常规营业日不限量时省略 `Condition` 和 `AvailableStock`。[Wiki 商店示例](https://stardewvalleywiki.com/Modding:Shops#Examples) · [Content Patcher 作者的 EditData 说明](https://github.com/Pathoschild/StardewMods/blob/stable/ContentPatcher/docs/author-guide/action-editdata.md) |

自动测试从最终 ZIP 读取四张游戏数据表的补丁，并逐字节核对输入图标。游戏内验收使用测试存档，对照游戏实际加载的数据购买和钓获该鱼。[组合用例与试玩步骤](../examples/playtests/README.md#四条腿鱼既能买又能钓)

## 生成与验收

```powershell
uv --no-cache run python -X utf8 -m mod_factory create --module npc --mod-id Demo.BusStopNpc --request '新增住在公交站 22,5 的栖林。夏季第 7 日出生。对白为今天的风很舒服。' --asset 'sprite=游戏素材目录\npc.png' --asset 'portrait=游戏素材目录\portrait.png'
```

1. 用模块详情中的 `sample_request` 或 `sample_request_file` 发起生成。检查 `intent.json`、`plan.json` 和 `report.json`。
2. 用打印的运行目录启动 SMAPI。需要附加框架时，每个框架传一个 `--dependency-dir`。
3. 按表检查游戏内行为。对有导出参数的模块，执行程序打印的 `patch export` 命令。
4. 用 `record-game` 传入对应的导出文件和人工结果。新模块的人工参数为 `--play passed` 或 `--play failed`。

```powershell
$ModRun = '.\runs\run-替换为实际目录'
$GameDir = 'C:\路径\Stardew Valley'
$ContentPatcherDir = Join-Path $GameDir 'Mods\ContentPatcher'
uv --no-cache run python -X utf8 -m mod_factory launch --run $ModRun --game-dir $GameDir --content-patcher-dir $ContentPatcherDir
uv --no-cache run python -X utf8 -m mod_factory record-game --run $ModRun --characters 'C:\路径\characters.json' --play passed
```

对于只记录人工结果的模块，省略导出参数。报告中的 `game_data` 会保留 `pending`，人工结果单列。ZIP 中有多个模组目录时，测试或安装时使用全部目录。

## 人物、故事和进度

「潮线课」组合演示了新角色与原版村民互认亲友、观看原版剧情后开启新事件、限时话题、选项好感、拾取并归还失物、并行委托，以及按日期和好感选择路线。[七项任务的固定分工](../examples/playtests/project-shoreline.plan.json) · [运行方法](../examples/playtests/README.md#潮线课)

| 模块 | 已实现玩法 | 游戏内观察 | 本模块负责写入 |
|---|---|---|---|
| `npc` | 一次项目可创建多名村民，双向登记双胞胎、夫妻或好友关系。每人独立设置礼物、对白、住所和季节、星期、雨天路线。 | 在不同日期查找成员，比较收礼反应和实际路线。 | 角色资料、贴图、立绘、对白和日程。可引用本包地图和礼物。[组合用例](../examples/playtests/README.md#一次创建双胞胎夫妻或好友) |
| `dialogue` | 给原版或本包村民写星期好感对白。可按看过的事件、玩家选择或调查记录追加台词。 | 走两条分支后分别和威利交谈。 | 使用 `Characters/Dialogue`。条件对白以 `TextOperations` 追加到普通星期键。[对白格式](https://stardewvalleywiki.com/Modding:Dialogue) |
| `event` | 玩家可与 `cast` 中最多 16 名演员同场。演员支持移动、转身、发言。2 至 4 个选项可保存选择，供后续内容读取。可重复的随机剧情支持天气、时段、概率和冷却。 | 分别走两条选择，核对后续对白和任务。 | 写入地点事件。一次性选项写入玩家存档标记。重复剧情通过每日统计处理冷却。 |
| `time_rule` | 商店库存可同时限定季节、每季日期和每日时段。 | 对比时段内外的商品与库存。 | 写入指定商店的同一行库存。 |
| `quest` | 原版交付、到访、讨伐委托。支持寄信、地图会面或完成前一委托后接续。 | 检查触发条件、目标地点或对象、奖励和下一项委托。 | 写入 `Data/Quests`。按发放方式生成信件、投递触发或会面事件。[原版任务字段](https://stardewvalleywiki.com/Modding:Quest_data) |
| `mail` | 按日期、剧情选择、观看或调查记录寄信，可叠加好感条件。 | 满足条件后过夜收信，核对正文和附件。 | 有附件时同时填写 `item_id` 和 `count`。无附件时省略这两个字段。`friend` 和 `hearts` 只设置好感门槛。[信件格式](https://stardewvalleywiki.com/Modding:Mail_data) |
| `festival` | 在指定日期和时段举办一次活动，可编排演员、步骤和分支。 | 日期内触发、日期外不触发、只发一次奖励。 | 写入含日期、时段和结算奖励的地点事件。 |
| `collection` | 罗宾捐赠点的特别订单，可配置持续时间、数量、金币和能否重复。 | 订单出现。提交正确物品及数量后结算。 | `Data/SpecialOrders` 和 `Strings/SpecialOrderStrings`。使用罗宾既有捐赠点。 |

## 物品、农场和经济

| 模块 | 已实现玩法 | 游戏内观察 | 本模块负责写入 |
|---|---|---|---|
| `item` | 物品支持类别、送礼与丢弃规则、可食用属性及固定价上架。 | 核对名称、类别、图标和出货价。若上架，检查购买价。 | 写入 `Data/Objects`、物品贴图及可选的 `Data/Shops` 库存。鱼类物品写入 `Type="Fish"` 和 `Category=-4`，不添加钓获规则。项目中每个任务登记一件物品。 |
| `recipe` | 材料可以是指定物品或整类鱼、蛋、奶、蔬菜、水果。支持默认及技能解锁。 | 解锁、材料消耗、产量。 | 写入制作配方。项目产物可以引用本包物品。 |
| `cooking` | 两种食材烹饪，可设份数和耕种等级解锁条件。 | 在厨房学习和制作。对比消耗及产物。 | 写入厨房配方。项目可引用新食材和产物。 |
| `crop` | 向皮埃尔出售种子，可设置成熟天数、再生周期和每次收成范围。 | 买种、按季节播种、成熟和收获。 | 写入种子、作物、库存和种子图标。项目可引用自定义收获物。 |
| `machine` | 为小桶、罐头瓶或熔炉设置原料、耗时、产量及品质。 | 拒绝测试用的错误原料。用正确原料生产。 | 写入对应机器的加工规则。项目可引用自定义原料与产品。 |
| `shop` | 选择商店、购买价和限购量，可组合季节、日期与时段。 | 检查购买价。指定了日期或库存时，再检查日期和限购。 | 写入一行库存。商品可引用同包物品和鱼。 |
| `animal` | 鸡舍动物可指定成熟天数、产出间隔、普通产物与优质产物。 | 购买入住、成年、产蛋和重载。 | `Data/FarmAnimals` 的新动物、动物贴图和商店预览图。鸡舍与产物用原版内容。 |
| `pet` | 可选择开局、玛妮领养或两者，并指定领养价格。 | 新档选择或玛妮领养。重载后保留外观。 | `Data/Pets` 的猫品种、猫贴图和领养图标。 |
| `fish` | 可配置水域、季节、时段、天气、运动方式、长度范围和最低钓鱼等级。 | 用普通鱼竿检查条件内钓获和条件外排除。 | `Data/Objects` 中的鱼、`Data/Fish`、`Data/Locations` 的钓获条目和鱼图标。 |
| `weapon` | 剑、匕首和锤使用各自的原版攻击行为，可配置速度、防御和伤害。 | 购买、装备、挥砍和伤害区间。 | 写入武器、贴图和公会库存。 |

## 地图、素材和环境

| 模块 | 已实现玩法 | 游戏内观察 | 本模块负责写入 |
|---|---|---|---|
| `map` | 可往返的小地图，可显式允许或禁止种植。 | 能进入、行走和返回，出入口无传送循环。 | `Data/Locations`、新地图资源和两张地图的传送格。每个入口有明确坐标。 |
| `furniture` | 一格装饰，可限定室内或室外并选择销售商店。 | 购买、室内外摆放及读档重载。 | 写入家具、贴图和指定商店库存。 |
| `building` | 罗宾可建造的 3×2 小屋，可指定建造天数、木材和额外建材。 | 菜单显示、耗材、占地、进门和离开。 | `Data/Buildings` 和建筑外观。室内复用原版棚屋。 |
| `interaction` | 地图上的已有建筑层图块支持留言、商店或一次性调查。可按剧情进度开放。 | 调查后换图、过夜，观察后续内容。 | `Maps/*` 的图块动作。`mode=inspect` 使用 `MessageOnce` 登记调查记录。[地图交互](https://stardewvalleywiki.com/Modding:Maps) |
| `forage` | 为指定地图添加季节性采集物，可要求最低采集等级。 | 刷新后在符合条件的地点找到物品。 | `Data/Locations` 中指定地点的 `Forage` 条目。 |
| `weather` | 按日期和概率调整默认区域的晴、雨、风、雷雨或雪。 | 对比指定日期与相邻日期。用普通日期验收。 | `Data/LocationContexts` 中 `Default` 的天气规则，并调整该规则的列表位置。 |
| `skin` | 可替换金枪鱼、河豚、鳀鱼、沙丁鱼、木材、石头和紫水晶的独立图标。一个项目可以同时替换多种物品。每个物品使用独立任务。 | 逐项检查图标。 | 写入 Maps/springobjects 中所选物品的 16×16 区域。两个任务替换同一格时，规划检查会报告冲突。 |
| `portrait` | 替换一个 NPC 的六格立绘，可指定仅在某季生效。 | NPC 对话中的立绘。 | `Portraits/{村民}` 整张立绘。对象限现有村民清单。 |
| `music` | 为原版或项目新地图指定背景音乐，选择循环或单次播放。 | 进入、播放、离开和切换。 | `Data/AudioChanges` 的曲目、音频文件和 `Data/Locations` 中指定地点的 `MusicDefault` 字段。 |

地图素材须为有限正交 TMX。地图使用 16×16 格子、`Back` 层和内联图块集。`Back` 与 `Buildings` 层使用 CSV。图块图片在 TMX 中引用 `tiles.png`。地图最大 64×64 格。

## 运行时扩展

| 模块 | 已实现玩法 | 附加输入或依赖 | 本模块负责写入 |
|---|---|---|---|
| `enemy` | 从 11 种原版怪物中选择种类。指定生成地点、时刻、生命、接触伤害、经验和掉落。 | Farm Type Manager 1.23.0 或以上。 | 沿用怪物原版动作和外观。绿史莱姆另支持自定义冲刺。 |
| `dungeon` | 新增可往返的战斗地图，首次在该地击败指定种类时发奖。 | TMX、图块、Farm Type Manager 1.23.0 和 BETAS 3.3.4 或以上。 | 奖励同时检查击败地点和怪物的游戏名。附加刷怪点按项目任务分别声明。 |
| `skill` | 首次或每日授予指定原版技能经验，达到基础等级后领取一次奖励。 | BETAS 3.3.4 或以上。 | `Data/TriggerActions` 的经验与奖励触发。技能限原版技能。 |
| `automation` | 相邻箱子为小桶、罐头瓶或熔炉供料和收货，可指定成品数量和品质。 | Automate 2.2.4 或以上。 | 写入被选机器的加工规则。相邻箱子的搬运由 Automate 执行。 |
| `interface` | 开关 HUD，可指定进入存档时自动显示。 | 本仓库运行时 DLL。 | SMAPI 附属包的 DLL、清单和 HUD 模式配置。 |
| `balance` | 可调整单人时钟倍率，也可仅在指定地点调整。 | 本仓库运行时 DLL。 | SMAPI 附属包的 DLL、清单和时钟模式配置。与 `interface` 使用相同的附属包 ID 后缀。 |
| `minigame` | 一次活动容纳 1 至 13 道双选题。逐题指定奖励及正确选项位置。 | Content Patcher。 | 写入公交站问答事件及每轮结算分支。 |

先验证敌人的生成、攻击、击败和掉落。地牢额外验证返回路径与重复击败。成长模块验证升级前后与读档。自动化模块测试箱子满载、原料不足和重复加工。界面模块测试开关、窗口切换和返回标题。时钟模块对比游戏时间和实际耗时，并检查菜单与剧情暂停。小游戏分别测试两种答案。

界面和时钟需要先用本地游戏安装编译共享运行时项目。需要 .NET 6 SDK 或有 .NET 6 目标包的 SDK。用 `--asset 'runtime=运行时DLL路径'` 将产物提供给生成命令。

敌人或地牢选择 `behavior: "rush"` 时，生成的主包和 FTM 包都会声明 `ModFactory.Encounters` 依赖。单独编译 `runtime/encounters/ModFactoryEncounters.csproj`，传入同一个 `GamePath`。将它输出的 `manifest.json` 和 `ModFactoryEncounters.dll` 一起放入游戏的 `Mods/ModFactory.Encounters`。多个内容包共用这一份。FTM 负责生成和掉落，行动由宿主端更新。蓄力开始时锁定冲刺方向，遇到阻挡时提前进入冷却。[FTM 自定义怪物接口](https://github.com/Esca-MMC/FarmTypeManager#custom-monster-classes)

```powershell
$GameDir = 'C:\路径\Stardew Valley'
dotnet build .\runtime\ModFactoryRuntime.csproj -c Release "-p:GamePath=$GameDir"
$RuntimeDll = '.\runtime\bin\Release\net6.0\ModFactoryRuntime.dll'
uv --no-cache run python -X utf8 -m mod_factory create --module interface --mod-id Demo.HudNote --request '用 F8 开关今日目标面板。内容为收集木材。' --asset "runtime=$RuntimeDll"
```

框架依赖的文档说明了自动化、刷怪、运行时触发与 SMAPI 接入。时钟模块使用和 TimeSpeed 相同的游戏时间字段。 [Farm Type Manager](https://github.com/Esca-MMC/FarmTypeManager#content-packs) · [BETAS 触发](https://stardew.button.gay/docs/betas/triggers) · [Automate](https://github.com/Pathoschild/StardewMods/blob/stable/Automate/docs/README.md) · [SMAPI](https://github.com/Pathoschild/SMAPI) · [TimeSpeed 源码](https://github.com/cantorsdust/StardewMods/blob/master/TimeSpeed/Framework/TimeHelper.cs)

## 图片描述

可以单独生成和编辑图片描述。程序只写 JSON。生成模组时可用 `--image-description` 关联该文件，图片仍通过现有素材参数导入。

```powershell
uv --no-cache run python -X utf8 -m mod_factory describe-image --request '四条腿的紫色鱼，侧视，16×16，透明背景。' --output .\runs\image-descriptions
```
